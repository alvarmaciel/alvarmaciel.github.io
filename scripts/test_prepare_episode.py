import base64
from copy import deepcopy
import hashlib
from io import BytesIO, StringIO
import contextlib
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
import urllib.error
import xml.etree.ElementTree as ET
from unittest.mock import Mock, patch

import prepare_episode as episode


IDENTIFIER = "lento-es-normal-26-06-03"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
)
WEBP = base64.b64decode("UklGRiIAAABXRUJQVlA4TBUAAAAvT8AJEAcQ/Y8CBYCE8P+9FtH/1AEA")


def probe(command, **kwargs):
    if command[0] == "ffmpeg":
        return SimpleNamespace(stdout=PNG)
    data = kwargs["input"]
    codec = "webp" if data.startswith(b"RIFF") else "png" if data.startswith(b"\x89PNG") else "mjpeg"
    return SimpleNamespace(stdout=json.dumps({"streams": [{"codec_name": codec, "width": 80, "height": 40}]}))


class PrepareTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.output = self.root / "draft"
        self.image_data = PNG
        self.metadata = {
            "metadata": {"title": "Tecnología de acá: aprender, compartir y construir", "date": "2026-06-03",
                         "description": "Una descripción <b>ya escrita</b> en\n Archive.org.",
                         "subject": ["no-inferir-etiquetas"]},
            "files": [
                {"name": "LENTO ES NORMAL-26-06-03.mp3", "source": "original", "size": "23476787", "length": "1229.15"},
                {"name": "featured.png", "source": "original", "size": str(len(PNG)),
                 "md5": hashlib.md5(PNG).hexdigest()},
                {"name": "derived.mp3", "source": "derivative", "size": "99999999", "length": "1229.15"},
            ],
        }
        patches = [
            patch.object(episode, "fetch_metadata", side_effect=lambda identifier: deepcopy(self.metadata)),
            patch.object(episode.urllib.request, "urlopen", side_effect=lambda *args, **kwargs: BytesIO(self.image_data)),
            patch.object(episode, "run", side_effect=probe),
        ]
        self.fetch, self.download, self.run = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)

    def prepare(self, **kwargs):
        return episode.prepare(IDENTIFIER, output=self.output, **kwargs)

    def test_draft_has_real_yaml_defaults_and_common_snippets_without_article_text(self):
        result = self.prepare(publication_date="2026-08-04")
        self.assertEqual({p.name for p in result.iterdir()}, {"index.md", "featured.png"})
        text = (result / "index.md").read_text()
        header, body = text.split("---\n", 2)[1:]
        self.assertIn("draft: true", header)
        self.assertIn('tags: ["radio"]', header)
        self.assertIn('categories: ["lento es normal"]', header)
        self.assertIn('\ndate: "2026-08-04"\n', header)
        self.assertIn('\nemission_date: "2026-06-03"\n', header)
        self.assertIn('{{< episodedates >}}', body)
        self.assertIn('duration: "20:29"', header)
        self.assertIn('featureimage: "featured.png"', header)
        self.assertIn('description: "Una descripción ya escrita en Archive.org."', header)
        self.assertNotIn('\nsummary:', header)
        self.assertIn('rss_description: "Una descripción ya escrita en Archive.org."', header)
        self.assertNotIn("no-inferir-etiquetas", header)
        self.assertIn("TODO: escribí la introducción", body)
        self.assertIn("TODO: escribí el cuerpo", body)
        self.assertNotIn("Una descripción ya escrita", body)
        self.assertNotIn(self.metadata["metadata"]["title"], body)
        self.assertIn('{{< archiveaudio id="lento-es-normal-26-06-03" >}}', body)
        self.assertEqual(body.count("<!--more-->"), 1)
        self.assertEqual(body.count('{{< podcastlinks >}}'), 1)
        self.assertLess(body.index('TODO: escribí la introducción'), body.index('<!--more-->'))
        self.assertLess(body.index('<!--more-->'), body.index('TODO: escribí el cuerpo'))
        self.assertLess(body.index('TODO: escribí el cuerpo'), body.index('{{< episodedates >}}'))
        self.assertTrue(body.rstrip().endswith('{{< podcastlinks >}}'))
        self.assertLess(body.index('archiveaudio'), body.index('TODO: escribí el cuerpo'))
        self.assertTrue(body.split('<!--more-->', 1)[1].lstrip().startswith(
            '{{< archiveaudio id="lento-es-normal-26-06-03" >}}'))
        self.assertLess(body.index('<!--more-->'), body.index('{{< podcastlinks >}}'))
        self.assertEqual((result / "featured.png").read_bytes(), PNG)
        self.assertNotIn("preview.html", {p.name for p in result.iterdir()})

    def test_publication_defaults_to_today_without_changing_emission_date(self):
        text = (self.prepare() / "index.md").read_text()
        self.assertIn(f'\ndate: "{episode.date.today().isoformat()}"\n', text)
        self.assertIn('\nemission_date: "2026-06-03"\n', text)

    def test_invalid_publication_date_creates_nothing(self):
        for value in ("", "2026-02-30", "ayer"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.prepare(publication_date=value)
            self.assertFalse(self.output.exists())
        self.fetch.assert_not_called()

    @unittest.skipUnless(shutil.which("hugo"), "Requiere Hugo compatible con el sitio")
    def test_hugo_shows_both_dates_and_rss_uses_publication_order_and_date(self):
        site = self.root / "site"
        site.mkdir()
        (site / "hugo.toml").write_text('baseURL = "https://example.org/"\ndefaultContentLanguage = "es"\n'
                                        'timeZone = "UTC"\n[languages.es]\nlocale = "es-AR"\n')
        for relative in ("layouts/shortcodes/episodedates.html", "layouts/shortcodes/archiveaudio.html",
                         "layouts/shortcodes/podcastlinks.html", "layouts/media/lento_es_normal/rss.xml"):
            target = site / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(episode.REPO / relative, target)
        layouts = site / "layouts/_default"
        layouts.mkdir(parents=True)
        (layouts / "single.html").write_text("{{ .Content }}")
        (layouts / "list.html").write_text('{{ range .RegularPagesRecursive.ByDate.Reverse }}'
                                           '<article><h2>{{ .Title }}</h2><div class="article-link__summary">'
                                           '{{ .Summary | plainify }}</div></article>{{ end }}')
        section = site / "content/media/lento_es_normal"
        section.mkdir(parents=True)
        (section / "_index.md").write_text('---\ntitle: "Podcast"\n---\n')
        older = section / "anterior"
        older.mkdir()
        (older / "index.md").write_text('---\ntitle: "Anterior"\ndate: "2026-08-01"\n'
                                         '---\n<!--more-->\n\n{{< episodedates >}}\n')
        self.metadata["files"] = [self.metadata["files"][0]]
        output = episode.prepare(IDENTIFIER, output=section / "nuevo", publication_date="2026-08-04")
        post = output / 'index.md'
        post.write_text(post.read_text().replace('<!-- TODO: escribí la introducción del episodio. -->',
                                                'Una introducción escrita por el autor.').replace(
            '<!-- TODO: escribí el cuerpo del episodio y agregá sus enlaces o referencias. -->',
            'Un desarrollo que continúa la introducción sin interrupciones.'))
        subprocess.run([shutil.which("hugo"), "--source", str(site), "--buildDrafts", "--buildFuture",
                        "--noBuildLock"], check=True, capture_output=True, text=True)
        html = (site / "public/media/lento_es_normal/nuevo/index.html").read_text()
        self.assertIn("Emitido el", html)
        self.assertIn("Publicado el", html)
        self.assertLess(html.index('Una introducción escrita por el autor.'), html.index('Un desarrollo que continúa'))
        self.assertLess(html.index('Una introducción escrita por el autor.'), html.index('<iframe'))
        self.assertLess(html.index('<iframe'), html.index('Un desarrollo que continúa'))
        self.assertLess(html.index('Un desarrollo que continúa'), html.index('Emitido el'))
        self.assertLess(html.index('Emitido el'), html.index('Podcast disponible en:'))
        self.assertIn("3 de junio de 2026", html)
        self.assertIn("4 de agosto de 2026", html)
        self.assertIn('datetime="2026-06-03"', html)
        self.assertIn('datetime="2026-08-04"', html)
        for value in ("Podcast disponible en:", "internet-archive-podcast-badge.svg", "spotify-podcast-badge.svg",
                      "rss-podcast-badge.svg", "https://archive.org/details/@amaciel",
                      "https://open.spotify.com/show/5hJVg8ZiQIfBk8hHxNlpOS", "/media/lento_es_normal/index.xml"):
            self.assertIn(value, html)
        self.assertIn('src="https://example.org/images/rss-podcast-badge.svg"', html)
        self.assertIn('href="https://example.org/media/lento_es_normal/index.xml"', html)
        self.assertEqual(html.count('style="display:block;margin:0;"'), 3)
        self.assertNotIn('</a> |', html)
        listing = (site / "public/media/lento_es_normal/index.html").read_text()
        self.assertIn('Una introducción escrita por el autor.', listing)
        for value in ('Emitido el', 'Publicado el', 'Ver en Archive.org', 'Podcast disponible en:'):
            self.assertNotIn(value, listing)
        legacy = (site / "public/media/lento_es_normal/anterior/index.html").read_text()
        self.assertNotIn("Emitido el", legacy)
        self.assertIn("Publicado el", legacy)
        self.assertIn("1 de agosto de 2026", legacy)
        items = ET.parse(site / "public/media/lento_es_normal/index.xml").findall("channel/item")
        self.assertEqual([item.findtext("title") for item in items],
                         [self.metadata["metadata"]["title"], "Anterior"])
        self.assertEqual(parsedate_to_datetime(items[0].findtext("pubDate")).date().isoformat(), "2026-08-04")
        self.download.assert_not_called()

    def test_audio_is_a_url_list_with_verified_rss_size_and_never_downloaded(self):
        text = (self.prepare() / "index.md").read_text()
        url = "https://archive.org/download/lento-es-normal-26-06-03/LENTO%20ES%20NORMAL-26-06-03.mp3"
        self.assertIn(f'audio:\n  - "{url}"', text)
        self.assertIn(f'enclosures:\n  - url: "{url}"', text)
        self.assertIn('type: "audio/mpeg"', text)
        self.assertIn("length: 23476787", text)
        self.assertNotIn("derived.mp3", text)
        self.fetch.assert_called_once_with(IDENTIFIER)
        self.download.assert_called_once_with("https://archive.org/download/lento-es-normal-26-06-03/featured.png", timeout=30)
        self.assertTrue(all("v:0" in call.args[0] for call in self.run.call_args_list))

    def test_no_overwrite_or_changes_to_existing_drafts(self):
        self.prepare()
        (self.output / "index.md").write_text("My existing work.\n")
        before = {p.name: p.read_bytes() for p in self.output.iterdir()}
        with self.assertRaises(FileExistsError):
            self.prepare()
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.output.iterdir()})
        self.assertEqual(self.download.call_count, 1)

    def test_default_destination_is_content_and_needs_no_local_audio(self):
        repo = self.root / "site"
        episodes = repo / "content/media/lento_es_normal"
        with patch.object(episode, "REPO", repo), patch.object(episode, "EPISODES", episodes):
            output = episode.prepare(IDENTIFIER)
        self.assertEqual(output, episodes / "tecnologia-de-aca-aprender-compartir-y-construir")
        self.assertEqual({p.suffix for p in output.iterdir()}, {".md", ".png"})
        self.assertFalse(list(self.root.rglob("*.mp3")))

    def test_rejects_other_site_directories(self):
        for directory in ("content", "static", "public"):
            with self.subTest(directory=directory), self.assertRaisesRegex(ValueError, "content/media/lento_es_normal"):
                episode.prepare(IDENTIFIER, output=episode.REPO / directory / "do-not-create")
        self.download.assert_not_called()

    def test_missing_image_leaves_an_editable_placeholder(self):
        self.metadata["files"] = [file for file in self.metadata["files"] if file["name"].endswith(".mp3")]
        text = (self.prepare() / "index.md").read_text()
        self.assertIn('featureimage: ""', text)
        self.assertIn("TODO: agregá una imagen", text)
        self.assertIn("archiveaudio", text)
        self.assertEqual({p.name for p in self.output.iterdir()}, {"index.md"})
        self.download.assert_not_called()
        self.run.assert_not_called()

    def test_main_warns_when_archive_has_no_original_image(self):
        self.metadata["files"] = [self.metadata["files"][0]]
        with patch("sys.argv", ["prepare_episode.py", IDENTIFIER, "--output", str(self.output)]):
            with contextlib.redirect_stdout(StringIO()) as output, contextlib.redirect_stderr(StringIO()) as errors:
                episode.main()
        self.assertIn("Borrador preparado", output.getvalue())
        self.assertNotIn("Imagen guardada", output.getvalue())
        self.assertIn("ADVERTENCIA: borrador creado SIN IMAGEN", errors.getvalue())
        self.assertIn("puede seguir procesándose", errors.getvalue())
        self.assertIn("no lo regeneres", errors.getvalue())
        self.assertIn('featureimage: ""', (self.output / "index.md").read_text())
        self.assertEqual({p.name for p in self.output.iterdir()}, {"index.md"})
        self.download.assert_not_called()

    def test_main_confirms_local_image_even_when_archive_has_no_image(self):
        self.metadata["files"] = [self.metadata["files"][0]]
        image = self.root / "local.png"
        image.write_bytes(PNG)
        with patch("sys.argv", ["prepare_episode.py", IDENTIFIER, "--output", str(self.output),
                                "--image", str(image)]):
            with contextlib.redirect_stdout(StringIO()) as output, contextlib.redirect_stderr(StringIO()) as errors:
                episode.main()
        self.assertIn("Imagen guardada: featured.png", output.getvalue())
        self.assertEqual(errors.getvalue(), "")
        self.assertEqual((self.output / "featured.png").read_bytes(), PNG)
        self.assertEqual(image.read_bytes(), PNG)
        self.download.assert_not_called()

    def test_missing_description_is_a_placeholder_only_in_front_matter(self):
        self.metadata["metadata"].pop("description")
        text = (self.prepare() / "index.md").read_text()
        header, body = text.split("---\n", 2)[1:]
        self.assertIn("TODO: descripción breve del episodio.", header)
        self.assertNotIn("TODO: descripción breve del episodio.", body)

    def test_local_image_override_keeps_source_and_skips_remote_image(self):
        image = self.root / "original.jpg"
        jpeg = b"\xff\xd8\xff\xe0original image"
        image.write_bytes(jpeg)
        self.prepare(image=image)
        self.assertEqual((self.output / "featured.jpg").read_bytes(), jpeg)
        self.assertEqual(image.read_bytes(), jpeg)
        self.download.assert_not_called()
        text = (self.output / "index.md").read_text()
        self.assertIn('featureimage: "featured.jpg"', text)
        self.assertNotIn("\nimage:", text)

    def test_webp_is_converted_but_does_not_change_the_uploaded_source(self):
        self.image_data = WEBP
        self.metadata["files"][1] = {"name": "featured.webp", "source": "original", "size": str(len(WEBP)),
                                      "md5": hashlib.md5(WEBP).hexdigest()}
        self.prepare()
        self.assertEqual((self.output / "featured.png").read_bytes(), PNG)
        self.assertEqual(self.image_data, WEBP)
        self.assertIn('"https://archive.org/download/lento-es-normal-26-06-03/featured.webp"',
                      (self.output / "index.md").read_text())

    def test_image_checksum_and_size_must_match(self):
        for changes in [{"size": "10"}, {"md5": "different"}]:
            original = deepcopy(self.metadata["files"][1])
            self.metadata["files"][1].update(changes)
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, "imagen"):
                self.prepare()
            self.assertFalse(self.output.exists())
            self.metadata["files"][1] = original

    def test_unavailable_or_invalid_metadata_creates_nothing(self):
        original = deepcopy(self.metadata)
        cases = [{}, {"error": "not ready"}, {"metadata": []}, [],
                 {**original, "files": None}, {**original, "files": ["bad entry"]}]
        for data in cases:
            self.fetch.side_effect = None
            self.fetch.return_value = data
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.prepare()
            self.assertFalse(self.output.exists())

    def test_missing_audio_data_ambiguous_audio_and_invalid_dates_create_nothing(self):
        original = deepcopy(self.metadata)
        cases = []
        for changes in [{"size": "0"}, {"length": None}, {"length": "nan"}, {"length": "-1"}]:
            data = deepcopy(original)
            data["files"][0].update(changes)
            cases.append(data)
        data = deepcopy(original)
        data["files"].append(dict(data["files"][0], name="second.mp3"))
        cases.append(data)
        data = deepcopy(original)
        data["metadata"]["date"] = "2026-02-30"
        cases.append(data)
        for data in cases:
            self.metadata = data
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.prepare()
            self.assertFalse(self.output.exists())

    def test_unsafe_identifiers_and_remote_names_create_nothing(self):
        for identifier in ("../unsafe", "a", "https://archive.org/details/item", "bad id"):
            with self.subTest(identifier=identifier), self.assertRaises(ValueError):
                episode.prepare(identifier, output=self.output)
        self.fetch.assert_not_called()
        self.metadata["files"][0]["name"] = "../audio.mp3"
        with self.assertRaisesRegex(ValueError, "nombre"):
            self.prepare()
        self.assertFalse(self.output.exists())
        self.download.assert_not_called()

    def test_failed_network_or_conversion_creates_no_draft(self):
        self.download.side_effect = urllib.error.URLError("unavailable")
        with self.assertRaises(urllib.error.URLError):
            self.prepare()
        self.assertFalse(self.output.exists())
        self.download.side_effect = lambda *args, **kwargs: BytesIO(self.image_data)
        self.run.side_effect = subprocess.CalledProcessError(1, ["ffprobe"])
        with self.assertRaises(subprocess.CalledProcessError):
            self.prepare()
        self.assertFalse(self.output.exists())

    def test_failed_write_cleans_only_new_output(self):
        sentinel = self.root / "keep.txt"
        sentinel.write_text("keep")
        with patch.object(Path, "write_text", side_effect=OSError("disk error")):
            with self.assertRaises(OSError):
                self.prepare()
        self.assertFalse(self.output.exists())
        self.assertEqual(sentinel.read_text(), "keep")

    def test_main_accepts_only_archive_id_and_no_mp3_or_content_arguments(self):
        with patch("sys.argv", ["prepare_episode.py", IDENTIFIER, "--output", str(self.output),
                                "--publication-date", "2026-08-04"]):
            with contextlib.redirect_stdout(StringIO()) as output, contextlib.redirect_stderr(StringIO()) as errors:
                episode.main()
        self.assertIn("Borrador preparado", output.getvalue())
        self.assertIn("Imagen guardada: featured.png", output.getvalue())
        self.assertEqual(errors.getvalue(), "")
        self.assertIn("No se redactó el artículo", output.getvalue())
        self.assertIn("no se descargó el MP3", output.getvalue())
        self.assertIn('\ndate: "2026-08-04"\n', (self.output / "index.md").read_text())

    @unittest.skipUnless(all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe")),
                         "Requiere herramientas locales de imagen")
    def test_real_images_keep_original_bytes_and_webp_alpha_without_a_local_mp3(self):
        for extension in ("jpg", "png", "webp"):
            with self.subTest(extension=extension):
                image = self.root / f"original.{extension}"
                if extension == "webp":
                    image.write_bytes(WEBP)
                else:
                    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=80x40",
                                    "-frames:v", "1", "-y", str(image)], check=True)
                original = image.read_bytes()
                output = self.root / extension
                with patch.object(episode, "run", subprocess.run):
                    episode.prepare(IDENTIFIER, image=image, output=output)
                cover = output / ("featured.jpg" if extension == "jpg" else "featured.png")
                if extension == "webp":
                    self.assertEqual(struct.unpack(">II", cover.read_bytes()[16:24]), (80, 40))

                    def rgba(path):
                        return subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-frames:v", "1",
                                               "-f", "rawvideo", "-pix_fmt", "rgba", "pipe:1"],
                                              check=True, capture_output=True).stdout

                    pixels = rgba(image)
                    self.assertLess(min(pixels[3::4]), 255)
                    self.assertEqual(pixels, rgba(cover))
                else:
                    self.assertEqual(cover.read_bytes(), original)
                self.assertEqual(image.read_bytes(), original)
                self.download.assert_not_called()
                self.assertFalse(list(output.glob("*.mp3")))


if __name__ == "__main__":
    unittest.main()
