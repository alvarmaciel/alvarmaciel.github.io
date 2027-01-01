#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["internetarchive==5.13.0", "Pillow==13.0.0"]
# ///
"""Preview an MP3 and optional image upload; --upload sends them without touching Hugo."""

import argparse
from datetime import date
import hashlib
from io import BytesIO
import json
import math
from pathlib import Path
import re
from subprocess import CalledProcessError, run

from internetarchive import get_session
from PIL import Image, ImageOps
from requests import RequestException

from archive_metadata import duration_from_seconds, quote_url


def fingerprint(source):
    if isinstance(source, bytes):
        return {"md5": hashlib.md5(source).hexdigest(), "size": len(source)}
    with source.open("rb") as stream:
        digest = hashlib.file_digest(stream, "md5").hexdigest()
    return {"md5": digest, "size": source.stat().st_size}


def image_for_upload(image):
    image = Path(image).expanduser().resolve()
    if not image.is_file():
        raise ValueError("La imagen no existe.")
    try:
        with Image.open(image) as source:
            if source.format not in ("JPEG", "PNG", "WEBP"):
                raise ValueError("La imagen debe ser JPEG, PNG o WebP.")
            # shortcut: export the first frame only; add animation support if needed.
            picture = ImageOps.exif_transpose(source)
        transparent = picture.convert("RGBA").getchannel("A").getextrema()[0] < 255
        if transparent and picture.mode not in ("RGBA", "LA"):
            picture = picture.convert("RGBA")
        elif not transparent and picture.mode not in ("RGB", "L", "CMYK"):
            picture = picture.convert("RGB")
        picture.thumbnail((1920, 1920), Image.Resampling.LANCZOS)
        profile = picture.info.get("icc_profile")
        picture.info.clear()
        output = BytesIO()
        if transparent:
            picture.save(output, format="PNG", optimize=True, icc_profile=profile)
            name = "featured.png"
        else:
            picture.save(output, format="JPEG", quality=85, optimize=True, icc_profile=profile)
            name = "featured.jpg"
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError("No se pudo leer o procesar una imagen JPEG, PNG o WebP válida.") from exc
    return name, output.getvalue()


def plan_upload(audio, title, description, emission_date, identifier=None, image=None):
    title = " ".join(title.split())
    description = description.strip()
    if not title or not description:
        raise ValueError("El título y la descripción no pueden estar vacíos.")
    emission_date = date.fromisoformat(emission_date)
    identifier = identifier or f"lento-es-normal-{emission_date:%y-%m-%d}"
    if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{4,99}", identifier):
        raise ValueError("El identificador debe tener 5–100 letras, números, puntos, guiones o guiones bajos.")
    audio = Path(audio).expanduser().resolve()
    if not audio.is_file() or audio.suffix.lower() != ".mp3":
        raise ValueError("Elegí un único archivo MP3 existente.")
    if "\\" in audio.name or any(ord(char) < 32 for char in audio.name):
        raise ValueError("El nombre del MP3 no puede contener barras invertidas ni caracteres de control.")
    result = run(["ffprobe", "-v", "error", "-select_streams", "a:0",
                             "-show_entries", "stream=codec_name:format=duration", "-of", "json", str(audio)],
                            check=True, capture_output=True, text=True)
    probe = json.loads(result.stdout)
    if not probe.get("streams") or probe["streams"][0].get("codec_name") != "mp3":
        raise ValueError("El archivo no contiene audio MP3.")
    seconds = float(probe.get("format", {}).get("duration", "nan"))
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("No se pudo obtener una duración válida del MP3.")
    metadata = {
        "mediatype": "audio", "collection": "opensource_audio", "title": title,
        "description": description, "date": emission_date.isoformat(), "creator": "Radio San Javier",
        "language": "spa", "subject": ["Lento es normal"],
    }
    files = {audio.name: audio}
    image_preview = None
    if image is not None:
        image = Path(image).expanduser()
        name, data = image_for_upload(image)
        files[name] = data
        with Image.open(image) as original, Image.open(BytesIO(data)) as optimized:
            image_preview = (
                f"Imagen: {original.format} {original.width}x{original.height} px, {image.stat().st_size} bytes"
                f" → {optimized.format} {optimized.width}x{optimized.height} px, {len(data)} bytes ({name})."
            )
    receipt = {"identifier": identifier, "metadata": metadata,
               "duration": duration_from_seconds(seconds),
               "files": {name: fingerprint(source) for name, source in files.items()}}
    return {"audio": audio, "files": files, "receipt": receipt, "image_preview": image_preview,
            "receipt_path": audio.parent / ".archive-uploads" / f"{identifier}.json"}


def upload(plan):
    try:
        session = get_session(config={"general": {"secure": True, "host": "archive.org"}})
    except (OSError, ValueError) as exc:
        raise ValueError("No se pudo cargar la configuración de Archive.org. Revisá la configuración con ia configure; no compartas credenciales.") from exc
    if not session.access_key or not session.secret_key:
        raise ValueError("Configurá tus credenciales fuera del repo: uvx --from internetarchive==5.13.0 ia configure")
    identifier = plan["receipt"]["identifier"]
    item = session.get_item(identifier, request_kwargs={"timeout": 30})
    if item.error:
        raise ValueError("Archive.org no permite consultar este identificador; no se intentó modificarlo.")
    receipt_path = plan["receipt_path"]
    if receipt_path.exists():
        if json.loads(receipt_path.read_text(encoding="utf-8")) != plan["receipt"]:
            raise ValueError("Los archivos, los metadatos o el identificador no coinciden con la subida anterior. No se reemplazó nada.")
    elif item.exists:
        raise ValueError("Ese identificador ya existe y no tiene un registro local de esta subida. No se reemplazó nada.")
    remote = {file["name"]: file for file in item.files}
    pending = {}
    for name, source in plan["files"].items():
        expected = plan["receipt"]["files"][name]
        if name in remote:
            if remote[name].get("md5") != expected["md5"] or str(remote[name].get("size")) != str(expected["size"]):
                raise ValueError(f"El archivo remoto {name} es distinto o no se pudo verificar. No se reemplazó nada.")
        else:
            pending[name] = BytesIO(source) if isinstance(source, bytes) else str(source)
    # shortcut: run only one upload command per audio at a time; add locking if parallel uploads are needed.
    if not receipt_path.exists():
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        with receipt_path.open("x", encoding="utf-8") as target:
            json.dump(plan["receipt"], target, ensure_ascii=False, indent=2)
            target.write("\n")
    if pending:
        responses = item.upload(pending, metadata=plan["receipt"]["metadata"], verify=True,
                                checksum=False, delete=False, validate_identifier=True, retries=3,
                                request_kwargs={"timeout": (15, 300)})
        if len(responses) != len(pending) or any(not 200 <= response.status_code < 300 for response in responses):
            raise ValueError("No se confirmó la subida de todos los archivos. Reintentá el mismo comando.")
    if fingerprint(plan["audio"]) != plan["receipt"]["files"][plan["audio"].name]:
        raise ValueError("El audio local cambió durante la subida. Revisá Archive.org antes de reintentar.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", help="Un único archivo MP3 original")
    parser.add_argument("--title", required=True, help="Título del episodio")
    parser.add_argument("--description", required=True, help="Descripción del episodio")
    parser.add_argument("--date", dest="emission_date", required=True, help="Fecha de emisión: AAAA-MM-DD")
    parser.add_argument("--identifier", help="Identificador de Archive.org; por defecto: lento-es-normal-AA-MM-DD")
    parser.add_argument("--image", help="Imagen JPEG, PNG o WebP: máximo 1920 px; JPEG calidad 85 o PNG con transparencia")
    parser.add_argument("--upload", action="store_true", help="Confirmar la subida pública del MP3 y la imagen opcional")
    args = parser.parse_args()
    try:
        plan = plan_upload(args.audio, args.title, args.description, args.emission_date,
                           identifier=args.identifier, image=args.image)
        print(json.dumps(plan["receipt"], ensure_ascii=False, indent=2))
        if plan["image_preview"] is not None:
            print(plan["image_preview"])
        if not args.upload:
            print("Solo previsualización local: no se consultó Archive.org, no se subió nada ni se modificaron archivos.")
            print("La disponibilidad del identificador se comprueba al ejecutar con --upload.")
            return
        print("Subiendo a Archive.org; los archivos serán públicos. No se creará contenido de Hugo.")
        upload(plan)
    except RequestException as exc:
        status = exc.response.status_code if exc.response is not None else "sin respuesta"
        parser.error(f"Falló la comunicación con Archive.org ({status}). Puede haber archivos ya subidos; revisá y reintentá el mismo comando. No compartas credenciales.")
    except CalledProcessError:
        parser.error("No se pudo leer el audio o procesar la imagen. No se intentó subir nada.")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    except Exception as exc:
        # Do not print SDK exceptions or HTTP headers that could contain credentials.
        parser.error(f"Falló la operación ({type(exc).__name__}). Revisá Archive.org antes de reintentar; no se modificó Hugo.")
    identifier = plan["receipt"]["identifier"]
    print(f"Subida confirmada: https://archive.org/details/{identifier}")
    for name in plan["files"]:
        label = "Audio" if name == plan["audio"].name else "Imagen"
        print(f"{label}: {quote_url(identifier, name)}")
    print(f"Registro local: {plan['receipt_path']}")
    print("Archive.org puede tardar en procesar los archivos. No se creó ni modificó nada en Hugo; no se hizo commit ni push.")


if __name__ == "__main__":
    main()
