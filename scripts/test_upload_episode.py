import base64
import contextlib
from io import BytesIO, StringIO
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

from internetarchive.item import Item
from PIL import Image, ImageCms
from requests import RequestException

import upload_episode as uploader


PROBE = {"streams": [{"codec_name": "mp3"}], "format": {"duration": "1229.1"}}


def encoded_image(mode, size, color, format, **options):
    output = BytesIO()
    Image.new(mode, size, color).save(output, format=format, **options)
    return output.getvalue()


PNG = encoded_image("RGBA", (80, 40), (20, 40, 60, 64), "PNG", optimize=True)
JPEG = encoded_image("RGB", (80, 40), (20, 40, 60), "JPEG", quality=95)
WEBP = base64.b64decode("UklGRiIAAABXRUJQVlA4TBUAAAAvT8AJEAcQ/Y8CBYCE8P+9FtH/1AEA")


def probe_command(command, **kwargs):
    return SimpleNamespace(stdout=json.dumps(PROBE))


class UploadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.audio = self.root / "LENTO ES NORMAL 03-06-26.mp3"
        self.audio.write_bytes(b"local audio")
        self.inputs = dict(audio=self.audio, title="Tecnología de acá", description="Descripción del episodio.",
                           emission_date="2026-06-03")
        self.receipt_path = self.root / ".archive-uploads/lento-es-normal-26-06-03.json"
        self.project = self.root / "site"
        self.project.mkdir()
        self.item = SimpleNamespace(exists=False, error=None, files=[], upload=Mock())
        self.item.upload.side_effect = lambda files, **kwargs: [SimpleNamespace(status_code=200) for _ in files]
        self.session = SimpleNamespace(access_key="test-access", secret_key="test-secret",
                                       get_item=Mock(return_value=self.item))
        for name, value in [("run", Mock(side_effect=probe_command)),
                            ("get_session", Mock(return_value=self.session))]:
            patcher = patch.object(uploader, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        network = patch("requests.sessions.Session.send", side_effect=AssertionError("Real network is forbidden in tests"))
        network.start()
        self.addCleanup(network.stop)

    def plan(self, **changes):
        return uploader.plan_upload(**(self.inputs | changes))

    def argv(self, upload=False):
        args = ["upload_episode.py", str(self.audio), "--title", self.inputs["title"],
                "--description", self.inputs["description"], "--date", self.inputs["emission_date"]]
        return args + (["--upload"] if upload else [])

    def remote_file(self, plan):
        return {"name": self.audio.name, **plan["receipt"]["files"][self.audio.name]}

    def test_preview_works_without_content_and_is_offline_and_read_only(self):
        with contextlib.chdir(self.project), patch("sys.argv", self.argv()):
            with contextlib.redirect_stdout(StringIO()) as output:
                uploader.main()
        self.assertIn("Solo previsualización local", output.getvalue())
        self.assertNotIn("Imagen:", output.getvalue())
        uploader.get_session.assert_not_called()
        self.assertFalse(self.receipt_path.parent.exists())
        self.assertEqual(list(self.project.iterdir()), [])
        self.assertEqual(self.audio.read_bytes(), b"local audio")

    def test_plan_uses_arguments_and_only_audio(self):
        plan = self.plan()
        self.assertEqual(plan["receipt"]["identifier"], "lento-es-normal-26-06-03")
        self.assertEqual(plan["receipt"]["duration"], "20:29")
        metadata = plan["receipt"]["metadata"]
        self.assertEqual(metadata["mediatype"], "audio")
        self.assertEqual(metadata["collection"], "opensource_audio")
        self.assertEqual(metadata["date"], "2026-06-03")
        self.assertEqual(metadata["title"], self.inputs["title"])
        self.assertEqual(metadata["description"], self.inputs["description"])
        self.assertEqual(metadata["subject"], ["Lento es normal"])
        self.assertEqual(plan["files"], {self.audio.name: self.audio})
        self.assertIsNone(plan["image_preview"])
        self.assertNotIn("image_preview", plan["receipt"])
        self.assertEqual(plan["receipt_path"], self.receipt_path)
        custom = self.plan(identifier="lento-mi-identificador")
        self.assertEqual(custom["receipt_path"].name, "lento-mi-identificador.json")

    def test_success_uploads_only_audio_and_prints_links_without_creating_hugo(self):
        with contextlib.chdir(self.project), patch("sys.argv", self.argv(upload=True)):
            with contextlib.redirect_stdout(StringIO()) as output:
                uploader.main()
        args, kwargs = self.item.upload.call_args
        self.assertEqual(args[0], {self.audio.name: str(self.audio)})
        self.assertTrue(kwargs["verify"])
        self.assertFalse(kwargs["delete"])
        self.assertTrue(kwargs["validate_identifier"])
        self.assertIn("https://archive.org/details/lento-es-normal-26-06-03", output.getvalue())
        self.assertIn("https://archive.org/download/lento-es-normal-26-06-03/LENTO%20ES%20NORMAL%2003-06-26.mp3", output.getvalue())
        self.assertEqual(list(self.project.iterdir()), [])
        self.assertEqual(self.audio.read_bytes(), b"local audio")
        receipt_text = self.receipt_path.read_text()
        self.assertNotIn(str(self.root), receipt_text)
        self.assertNotIn("test-secret", receipt_text)
        self.assertNotIn("test-access", receipt_text)
        self.assertEqual(uploader.get_session.call_args.kwargs["config"]["general"],
                         {"secure": True, "host": "archive.org"})

    def test_optional_image_preview_is_offline_and_does_not_create_files(self):
        image = self.root / "image.png"
        image.write_bytes(PNG)
        with contextlib.chdir(self.project), patch("sys.argv", self.argv() + ["--image", str(image)]):
            with contextlib.redirect_stdout(StringIO()) as output:
                uploader.main()
        self.assertIn("featured.png", output.getvalue())
        uploader.get_session.assert_not_called()
        self.assertFalse(self.receipt_path.parent.exists())
        self.assertEqual(list(self.project.iterdir()), [])
        self.assertEqual(image.read_bytes(), PNG)

    def test_image_preview_reports_original_and_optimized_dimensions_and_bytes(self):
        image = self.root / "large.png"
        for mode, color, expected_format, expected_name in [
            ("RGB", "blue", "JPEG", "featured.jpg"),
            ("RGBA", (20, 40, 60, 64), "PNG", "featured.png"),
        ]:
            with self.subTest(mode=mode):
                original = encoded_image(mode, (4000, 2000), color, "PNG")
                image.write_bytes(original)
                _, optimized = uploader.image_for_upload(image)
                with patch("sys.argv", self.argv() + ["--image", str(image)]):
                    with contextlib.redirect_stdout(StringIO()) as output:
                        uploader.main()
                self.assertIn(
                    f"Imagen: PNG 4000x2000 px, {len(original)} bytes"
                    f" → {expected_format} 1920x960 px, {len(optimized)} bytes ({expected_name}).",
                    output.getvalue(),
                )
                receipt, _ = json.JSONDecoder().raw_decode(output.getvalue())
                self.assertNotIn("image_preview", receipt)
                self.assertEqual(receipt["files"][expected_name], uploader.fingerprint(optimized))
                self.assertEqual(image.read_bytes(), original)
                self.assertFalse(self.receipt_path.parent.exists())
                self.assertEqual(list(self.project.iterdir()), [])
        uploader.get_session.assert_not_called()

    def test_jpeg_png_and_webp_images_are_supported_without_modifying_sources(self):
        image = self.root / "chosen image.bin"
        for data, expected_name, expected_format in [(PNG, "featured.png", "PNG"),
                                                     (JPEG, "featured.jpg", "JPEG"),
                                                     (WEBP, "featured.png", "PNG")]:
            with self.subTest(expected_name=expected_name, source=data[:4]):
                image.write_bytes(data)
                plan = self.plan(image=image)
                optimized = plan["files"][expected_name]
                with Image.open(BytesIO(optimized)) as result:
                    self.assertEqual(result.format, expected_format)
                    self.assertEqual(result.size, (80, 40))
                self.assertEqual(set(plan["files"]), {self.audio.name, expected_name})
                self.assertEqual(plan["receipt"]["files"][expected_name], uploader.fingerprint(optimized))
                self.assertEqual(image.read_bytes(), data)
        uploader.get_session.assert_not_called()
        self.assertFalse(self.receipt_path.parent.exists())

    def test_large_images_fit_1920_without_cropping_or_upscaling(self):
        image = self.root / "image.png"
        for size, expected in [((4000, 2000), (1920, 960)), ((2000, 4000), (960, 1920)),
                               ((80, 40), (80, 40))]:
            with self.subTest(size=size):
                original = encoded_image("RGB", size, "blue", "PNG")
                image.write_bytes(original)
                name, optimized = uploader.image_for_upload(image)
                self.assertEqual(name, "featured.jpg")
                with Image.open(BytesIO(optimized)) as result:
                    self.assertEqual(result.size, expected)
                    self.assertEqual(result.width * size[1], result.height * size[0])
                self.assertEqual(image.read_bytes(), original)

    def test_opaque_jpeg_and_png_use_jpeg_quality_85(self):
        image = self.root / "image.bin"
        reference = encoded_image("RGB", (80, 40), "blue", "JPEG", quality=85)
        with Image.open(BytesIO(reference)) as expected:
            tables = expected.quantization
        for original in (JPEG, encoded_image("RGB", (80, 40), "blue", "PNG")):
            with self.subTest(source=original[:4]):
                image.write_bytes(original)
                name, optimized = uploader.image_for_upload(image)
                self.assertEqual(name, "featured.jpg")
                with Image.open(BytesIO(optimized)) as result:
                    self.assertEqual(result.format, "JPEG")
                    self.assertEqual(result.quantization, tables)
                    self.assertEqual(result.size, (80, 40))
                self.assertEqual(image.read_bytes(), original)

    def test_large_transparent_image_is_resized_as_png(self):
        image = self.root / "transparent.png"
        original = encoded_image("RGBA", (4000, 2000), (20, 40, 60, 64), "PNG")
        image.write_bytes(original)
        name, optimized = uploader.image_for_upload(image)
        self.assertEqual(name, "featured.png")
        with Image.open(BytesIO(optimized)) as result:
            self.assertEqual(result.format, "PNG")
            self.assertEqual(result.size, (1920, 960))
            self.assertEqual(result.getchannel("A").getextrema(), (64, 64))
        self.assertEqual(image.read_bytes(), original)

    def test_palette_transparency_is_preserved(self):
        image = self.root / "palette.png"
        source = Image.new("P", (32, 16), 0)
        source.putpalette([255, 0, 0] + [0, 0, 0] * 255)
        source.save(image, transparency=0)
        original = image.read_bytes()
        name, optimized = uploader.image_for_upload(image)
        self.assertEqual(name, "featured.png")
        with Image.open(BytesIO(optimized)) as result:
            self.assertEqual(result.size, (32, 16))
            self.assertEqual(result.getchannel("A").getextrema(), (0, 0))
        self.assertEqual(image.read_bytes(), original)

    def test_exif_orientation_is_applied_without_modifying_source(self):
        image = self.root / "rotated.jpg"
        exif = Image.Exif()
        exif[274] = 6
        Image.new("RGB", (80, 40), "blue").save(image, exif=exif)
        original = image.read_bytes()
        name, optimized = uploader.image_for_upload(image)
        self.assertEqual(name, "featured.jpg")
        with Image.open(BytesIO(optimized)) as result:
            self.assertEqual(result.size, (40, 80))
            self.assertIsNone(result.getexif().get(274))
        self.assertEqual(image.read_bytes(), original)

    def test_color_profiles_and_cmyk_mode_are_preserved(self):
        image = self.root / "profiled.jpg"
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        original = encoded_image("RGB", (80, 40), "blue", "JPEG", icc_profile=profile)
        image.write_bytes(original)
        _, optimized = uploader.image_for_upload(image)
        with Image.open(BytesIO(optimized)) as result:
            self.assertEqual(result.info["icc_profile"], profile)
        self.assertEqual(image.read_bytes(), original)
        original = encoded_image("CMYK", (80, 40), (0, 128, 255, 0), "JPEG")
        image.write_bytes(original)
        _, optimized = uploader.image_for_upload(image)
        with Image.open(BytesIO(optimized)) as result:
            self.assertEqual(result.mode, "CMYK")
            self.assertEqual(result.size, (80, 40))
        self.assertEqual(image.read_bytes(), original)

    def test_animated_webp_exports_only_first_frame(self):
        image = self.root / "animated.webp"
        first = Image.new("RGBA", (16, 8), (255, 0, 0, 64))
        second = Image.new("RGBA", (16, 8), (0, 0, 255, 64))
        first.save(image, format="WEBP", save_all=True, append_images=[second], lossless=True, duration=50)
        original = image.read_bytes()
        name, optimized = uploader.image_for_upload(image)
        self.assertEqual(name, "featured.png")
        with Image.open(BytesIO(optimized)) as result:
            self.assertEqual(result.n_frames, 1)
            self.assertEqual(result.getpixel((0, 0)), (255, 0, 0, 64))
        self.assertEqual(image.read_bytes(), original)

    def test_old_image_receipt_is_never_silently_rewritten(self):
        image = self.root / "old.jpg"
        image.write_bytes(JPEG)
        previous = self.plan(image=image)["receipt"]
        previous["files"]["featured.jpg"] = uploader.fingerprint(JPEG)
        self.receipt_path.parent.mkdir()
        self.receipt_path.write_text(json.dumps(previous))
        before = self.receipt_path.read_bytes()
        with self.assertRaisesRegex(ValueError, "no coinciden"):
            uploader.upload(self.plan(image=image))
        self.item.upload.assert_not_called()
        self.assertEqual(self.receipt_path.read_bytes(), before)
        self.assertEqual(image.read_bytes(), JPEG)

    def test_upload_with_image_sends_audio_and_image_and_prints_both_links(self):
        image = self.root / "image.png"
        image.write_bytes(PNG)
        with patch("sys.argv", self.argv(upload=True) + ["--image", str(image)]):
            with contextlib.redirect_stdout(StringIO()) as output:
                uploader.main()
        files = self.item.upload.call_args.args[0]
        self.assertEqual(files[self.audio.name], str(self.audio))
        self.assertEqual(files["featured.png"].getvalue(), PNG)
        self.assertEqual(len(files), 2)
        self.assertIn("Imagen: https://archive.org/download/lento-es-normal-26-06-03/featured.png", output.getvalue())
        self.assertEqual(image.read_bytes(), PNG)
        self.assertEqual(list(self.project.iterdir()), [])

    def test_official_sdk_accepts_mixed_audio_path_and_image_buffer(self):
        image = self.root / "image.png"
        image.write_bytes(PNG)
        self.item.upload.side_effect = lambda files, **kwargs: Item.upload(
            SimpleNamespace(upload_file=Mock(return_value=SimpleNamespace(status_code=200))), files, **kwargs)
        uploader.upload(self.plan(image=image))
        self.assertEqual(self.item.upload.call_count, 1)

    def test_partial_upload_with_image_resumes_only_missing_image(self):
        image = self.root / "image.png"
        image.write_bytes(PNG)
        plan = self.plan(image=image)

        def interrupted(files, **kwargs):
            self.item.exists = True
            self.item.files = [self.remote_file(plan)]
            raise RequestException("interrupted after audio")

        self.item.upload.side_effect = interrupted
        with self.assertRaises(RequestException):
            uploader.upload(plan)
        self.item.upload.side_effect = lambda files, **kwargs: [SimpleNamespace(status_code=200) for _ in files]
        uploader.upload(self.plan(image=image))
        files = self.item.upload.call_args.args[0]
        self.assertEqual(set(files), {"featured.png"})
        self.assertEqual(files["featured.png"].getvalue(), PNG)

    def test_changed_or_added_image_does_not_silently_replace_a_previous_upload(self):
        uploader.upload(self.plan())
        self.item.upload.reset_mock()
        image = self.root / "image.png"
        image.write_bytes(PNG)
        with self.assertRaisesRegex(ValueError, "no coinciden"):
            uploader.upload(self.plan(image=image))
        self.item.upload.assert_not_called()

    def test_bad_image_and_failed_conversion_never_start_an_upload(self):
        image = self.root / "image.png"
        image.write_bytes(b"not an image")
        for path in [image, self.root / "missing.png"]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.plan(image=path)
        image.write_bytes(WEBP)

        with patch.object(Image.Image, "save", side_effect=OSError("conversion failed")):
            with self.assertRaisesRegex(ValueError, "procesar"):
                self.plan(image=image)
        uploader.get_session.assert_not_called()
        self.assertFalse(self.receipt_path.parent.exists())
        self.assertEqual(image.read_bytes(), WEBP)

    def test_existing_hugo_content_is_untouched(self):
        content = self.project / "content/media/lento_es_normal"
        content.mkdir(parents=True)
        post = content / "existing.md"
        post.write_text("Existing post and notes.\n")
        with contextlib.chdir(self.project):
            uploader.upload(self.plan())
        self.assertEqual(list(content.iterdir()), [post])
        self.assertEqual(post.read_text(), "Existing post and notes.\n")

    def test_missing_credentials_does_not_access_item_or_write_receipt(self):
        self.session.secret_key = None
        with self.assertRaisesRegex(ValueError, "credenciales"):
            uploader.upload(self.plan())
        self.session.get_item.assert_not_called()
        self.item.upload.assert_not_called()
        self.assertFalse(self.receipt_path.parent.exists())

    def test_existing_unknown_item_is_never_overwritten(self):
        self.item.exists = True
        with self.assertRaisesRegex(ValueError, "ya existe"):
            uploader.upload(self.plan())
        self.item.upload.assert_not_called()
        self.assertFalse(self.receipt_path.parent.exists())

    def test_remote_errors_are_not_treated_as_free_identifiers(self):
        self.item.error = "item pending or unavailable"
        with self.assertRaisesRegex(ValueError, "consultar"):
            uploader.upload(self.plan())
        self.item.upload.assert_not_called()
        self.assertFalse(self.receipt_path.parent.exists())

    def test_interrupted_but_accepted_upload_resumes_without_resending_audio(self):
        plan = self.plan()

        def interrupted(files, **kwargs):
            self.item.exists = True
            self.item.files = [self.remote_file(plan)]
            raise RequestException("interrupted")

        self.item.upload.side_effect = interrupted
        with self.assertRaises(RequestException):
            uploader.upload(plan)
        self.assertTrue(self.receipt_path.exists())
        self.item.upload.reset_mock()
        uploader.upload(self.plan())
        self.item.upload.assert_not_called()

    def test_interrupted_upload_can_retry_missing_audio(self):
        self.item.upload.side_effect = RequestException("interrupted")
        with self.assertRaises(RequestException):
            uploader.upload(self.plan())
        self.item.exists = True
        self.item.upload.side_effect = lambda files, **kwargs: [SimpleNamespace(status_code=200)]
        uploader.upload(self.plan())
        self.assertEqual(self.item.upload.call_args.args[0], {self.audio.name: str(self.audio)})

    def test_matching_completed_upload_is_idempotent(self):
        plan = self.plan()
        uploader.upload(plan)
        self.item.exists = True
        self.item.files = [self.remote_file(plan)]
        self.item.upload.reset_mock()
        completed = self.receipt_path.read_bytes()
        uploader.upload(self.plan())
        self.item.upload.assert_not_called()
        self.assertEqual(self.receipt_path.read_bytes(), completed)

    def test_changed_local_audio_or_metadata_block_resume(self):
        plan = self.plan()
        self.receipt_path.parent.mkdir()
        self.receipt_path.write_text(json.dumps(plan["receipt"]))
        for changes in [{"title": "Otro título"}, {"description": "Otra descripción"}]:
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, "no coinciden"):
                uploader.upload(self.plan(**changes))
        self.audio.write_bytes(b"different local audio")
        with self.assertRaisesRegex(ValueError, "no coinciden"):
            uploader.upload(self.plan())
        self.item.upload.assert_not_called()

    def test_conflicting_remote_audio_is_never_overwritten(self):
        plan = self.plan()
        self.receipt_path.parent.mkdir()
        self.receipt_path.write_text(json.dumps(plan["receipt"]))
        self.item.exists = True
        for changes in [{"md5": "different"}, {"size": 999}]:
            self.item.files = [self.remote_file(plan) | changes]
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, "remoto"):
                uploader.upload(plan)
        self.item.upload.assert_not_called()

    def test_failed_response_is_not_reported_as_success(self):
        self.item.upload.side_effect = None
        self.item.upload.return_value = [SimpleNamespace(status_code=500)]
        with self.assertRaisesRegex(ValueError, "confirmó"):
            uploader.upload(self.plan())
        self.assertTrue(self.receipt_path.exists())

    def test_audio_changes_during_transfer_are_reported(self):
        def change_audio(files, **kwargs):
            self.audio.write_bytes(b"changed during upload")
            return [SimpleNamespace(status_code=200)]

        self.item.upload.side_effect = change_audio
        with self.assertRaisesRegex(ValueError, "cambió"):
            uploader.upload(self.plan())
        self.assertEqual(list(self.project.iterdir()), [])

    def test_rejects_bad_identifiers_empty_metadata_invalid_dates_and_wrong_audio(self):
        for changes in [{"identifier": "../unsafe"}, {"identifier": "a"}, {"identifier": "bad id"},
                        {"title": " "}, {"description": " "}, {"emission_date": "2026-02-30"},
                        {"audio": self.project}, {"audio": self.root / "missing.mp3"}]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.plan(**changes)
        uploader.run.side_effect = None
        for probe in [{"streams": []}, {"streams": [{"codec_name": "aac"}]},
                      {"streams": [{"codec_name": "mp3"}], "format": {"duration": "nan"}},
                      {"streams": [{"codec_name": "mp3"}], "format": {"duration": "-1"}}]:
            uploader.run.return_value = SimpleNamespace(stdout=json.dumps(probe))
            with self.subTest(probe=probe), self.assertRaises(ValueError):
                self.plan()
        uploader.get_session.assert_not_called()
        self.assertFalse(self.receipt_path.parent.exists())

    def test_configuration_errors_do_not_print_credentials(self):
        uploader.get_session.side_effect = ValueError("DO NOT PRINT test-secret")
        with patch("sys.argv", self.argv(upload=True)):
            with contextlib.redirect_stderr(StringIO()) as errors, contextlib.redirect_stdout(StringIO()):
                with self.assertRaises(SystemExit):
                    uploader.main()
        self.assertNotIn("test-secret", errors.getvalue())
        self.assertIn("configuración", errors.getvalue())
        self.item.upload.assert_not_called()

    def test_network_errors_do_not_print_credentials(self):
        self.item.upload.side_effect = RequestException("DO NOT PRINT test-secret")
        with patch("sys.argv", self.argv(upload=True)):
            with contextlib.redirect_stderr(StringIO()) as errors, contextlib.redirect_stdout(StringIO()):
                with self.assertRaises(SystemExit):
                    uploader.main()
        self.assertNotIn("test-secret", errors.getvalue())
        self.assertIn("comunicación", errors.getvalue())

    @unittest.skipUnless(all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe")),
                         "Requiere herramientas locales de audio")
    def test_real_cli_preview_needs_only_mp3_and_arguments(self):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1",
                        "-y", str(self.audio)], check=True)
        command = [sys.executable, str(Path(uploader.__file__)), *self.argv()[1:]]
        result = subprocess.run(command, cwd=self.project, check=True, capture_output=True, text=True)
        self.assertIn("Solo previsualización local", result.stdout)
        self.assertFalse(self.receipt_path.parent.exists())
        self.assertEqual(list(self.project.iterdir()), [])

    @unittest.skipUnless(all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe")),
                         "Requiere herramientas locales de audio e imagen")
    def test_real_cli_images_and_webp_transparency_without_writing_outputs(self):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1",
                        "-y", str(self.audio)], check=True)
        for extension in ("jpg", "png", "webp"):
            with self.subTest(extension=extension):
                image = self.root / f"image.{extension}"
                if extension == "webp":
                    image.write_bytes(WEBP)
                else:
                    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=80x40",
                                    "-frames:v", "1", "-y", str(image)], check=True)
                original = image.read_bytes()
                command = [sys.executable, str(Path(uploader.__file__)), *self.argv()[1:], "--image", str(image)]
                result = subprocess.run(command, cwd=self.project, check=True, capture_output=True, text=True)
                receipt, _ = json.JSONDecoder().raw_decode(result.stdout)
                self.assertEqual(len(receipt["files"]), 2)
                if extension == "webp":
                    with patch.object(uploader, "run", subprocess.run):
                        name, converted = uploader.image_for_upload(image)
                    self.assertEqual(name, "featured.png")
                    self.assertEqual(struct.unpack(">II", converted[16:24]), (80, 40))

                    def rgba(data):
                        return subprocess.run(["ffmpeg", "-v", "error", "-i", "pipe:0", "-frames:v", "1",
                                               "-f", "rawvideo", "-pix_fmt", "rgba", "pipe:1"],
                                              input=data, check=True, capture_output=True).stdout

                    pixels = rgba(original)
                    self.assertLess(min(pixels[3::4]), 255)
                    self.assertEqual(pixels, rgba(converted))
                    self.assertEqual(receipt["files"][name], uploader.fingerprint(converted))
                else:
                    name, optimized = uploader.image_for_upload(image)
                    self.assertEqual(name, "featured.jpg")
                    self.assertEqual(receipt["files"][name], uploader.fingerprint(optimized))
                    with Image.open(BytesIO(optimized)) as result:
                        self.assertEqual(result.size, (80, 40))
                        self.assertEqual(result.format, "JPEG")
                self.assertEqual(image.read_bytes(), original)
                self.assertFalse(self.receipt_path.parent.exists())
                self.assertEqual(list(self.project.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
