#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Create a Hugo podcast draft from an Archive.org item; leave the article unwritten."""

import argparse
from datetime import date
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
from subprocess import CalledProcessError, run
import sys
import unicodedata
import urllib.error
import urllib.request

from archive_metadata import duration_from_seconds, fetch_metadata, pick_image, quote_url, yaml_quote

REPO = Path(__file__).resolve().parent.parent
EPISODES = REPO / "content" / "media" / "lento_es_normal"

# Keep the common player / summary break / subscription links used by the existing episodes.
BODY = """<!-- TODO: escribí la introducción del episodio. -->

<!--more-->

{{< archiveaudio id="__ARCHIVE_ID__" >}}

<!-- TODO: escribí el cuerpo del episodio y agregá sus enlaces o referencias. -->

{{< episodedates >}}

{{< podcastlinks >}}
"""


def filename(file):
    name = file.get("name")
    if (not isinstance(name, str) or not name or name in (".", "..")
            or "/" in name or "\\" in name or any(ord(char) < 32 for char in name)):
        raise ValueError("El archivo de Archive.org debe tener un nombre simple, sin rutas.")
    return name


def normalize_image(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        name, codec = "featured.png", "png"
    elif data.startswith(b"\xff\xd8\xff"):
        name, codec = "featured.jpg", "mjpeg"
    elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        name, codec = "featured.png", "webp"
    else:
        raise ValueError("La imagen debe ser JPEG, PNG o WebP.")
    probe = json.loads(run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                            "-show_entries", "stream=codec_name,width,height", "-of", "json", "pipe:0"],
                           input=data, check=True, capture_output=True).stdout)
    streams = probe.get("streams", [])
    if (not streams or streams[0].get("codec_name") != codec
            or streams[0].get("width", 0) <= 0 or streams[0].get("height", 0) <= 0):
        raise ValueError("No se pudo leer una imagen válida.")
    if codec == "webp":
        # shortcut: export a single frame; add animation support only if needed.
        data = run(["ffmpeg", "-v", "error", "-nostdin", "-i", "pipe:0", "-map", "0:v:0",
                    "-frames:v", "1", "-c:v", "png", "-pix_fmt", "rgba", "-f", "image2pipe", "pipe:1"],
                   input=data, check=True, capture_output=True).stdout
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("La conversión de WebP no produjo un PNG válido.")
    return name, data


def prepare(identifier, image=None, output=None, publication_date=None):
    publication_date = date.fromisoformat(publication_date) if publication_date is not None else date.today()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{4,99}", identifier):
        raise ValueError("Indicá el identificador de Archive.org, no una ruta ni la URL completa.")
    data = fetch_metadata(identifier)
    if not isinstance(data, dict):
        raise ValueError("Archive.org no devolvió metadatos válidos.")
    metadata = data.get("metadata", {})
    if data.get("error") or not isinstance(metadata, dict) or not metadata:
        raise ValueError("Archive.org todavía no devuelve los metadatos del ítem; esperá y reintentá.")
    title = metadata.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Falta un título en los metadatos de Archive.org.")
    title = " ".join(title.split())
    emission_date = date.fromisoformat(str(metadata.get("date", ""))[:10])
    description = metadata.get("description") or "TODO: descripción breve del episodio."
    if not isinstance(description, str):
        raise ValueError("La descripción de Archive.org debe ser un texto.")
    description = " ".join(re.sub(r"<[^>]+>", " ", description).split()) or "TODO: descripción breve del episodio."
    files = data.get("files", [])
    if not isinstance(files, list) or any(not isinstance(file, dict) for file in files):
        raise ValueError("Archive.org no devolvió una lista válida de archivos.")
    # shortcut: one original MP3 per item; add a file selector if multi-audio items are needed.
    audios = [file for file in files if file.get("source") == "original"
              and str(file.get("name", "")).lower().endswith(".mp3")]
    if len(audios) != 1:
        raise ValueError("El ítem debe tener un único MP3 original disponible; no se eligen derivados ni WAV.")
    audio = audios[0]
    audio_name = filename(audio)
    try:
        size = int(audio.get("size") or 0)
        seconds = float(audio.get("length") or "nan")
    except (TypeError, ValueError) as exc:
        raise ValueError("Archive.org todavía no informa tamaño y duración válidos del MP3.") from exc
    if size <= 0 or not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("Archive.org aún no informa tamaño y duración válidos del MP3; esperá y reintentá.")
    slug = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    slug = "-".join(re.findall(r"[a-z0-9]+", slug)) or identifier
    output = Path(output if output is not None else EPISODES / slug).expanduser().resolve()
    if output.is_relative_to(REPO) and not output.is_relative_to(EPISODES.resolve()):
        raise ValueError("Dentro del repo, la salida debe quedar en content/media/lento_es_normal/.")
    if output.exists():
        raise FileExistsError(f"La carpeta ya existe; no se sobrescribe: {output}")

    cover_name, cover_data, image_url = "", None, None
    if image is not None:
        cover_name, cover_data = normalize_image(Path(image).expanduser().read_bytes())
    else:
        selected = pick_image([file for file in files if file.get("source") == "original"])
        if selected:
            image_url = quote_url(identifier, filename(selected))
            image_size = int(selected.get("size") or 0)
            if image_size <= 0:
                raise ValueError("Archive.org aún no informa un tamaño válido para la imagen.")
            with urllib.request.urlopen(image_url, timeout=30) as response:
                downloaded = response.read(image_size + 1)
            if len(downloaded) != image_size:
                raise ValueError("La imagen descargada no coincide con el tamaño informado por Archive.org.")
            if selected.get("md5") and hashlib.md5(downloaded).hexdigest() != selected["md5"]:
                raise ValueError("La imagen descargada no coincide con el checksum de Archive.org.")
            cover_name, cover_data = normalize_image(downloaded)

    audio_url = quote_url(identifier, audio_name)
    fields = {
        "title": title, "date": publication_date.isoformat(), "emission_date": emission_date.isoformat(),
        "description": description,
        "rss_description": description, "duration": duration_from_seconds(seconds), "featureimage": cover_name,
    }
    front_matter = "\n".join(f"{key}: {yaml_quote(value)}" for key, value in fields.items())
    front_matter += '\ndraft: true\n# TODO: agregá las etiquetas específicas del episodio.\ntags: ["radio"]\ncategories: ["lento es normal"]'
    if cover_data is None:
        front_matter += '\n# TODO: agregá una imagen al bundle y completá featureimage.'
    front_matter += f'\narchive:\n  id: {yaml_quote(identifier)}\n  url: {yaml_quote("https://archive.org/details/" + identifier)}'
    if image_url:
        front_matter += f'\n  image: {yaml_quote(image_url)}\nimage: {yaml_quote(image_url)}'
    front_matter += (f'\naudio:\n  - {yaml_quote(audio_url)}\nenclosures:\n  - url: {yaml_quote(audio_url)}'
                     f'\n    type: "audio/mpeg"\n    length: {size}')
    draft = "---\n" + front_matter + "\n---\n\n" + BODY.replace("__ARCHIVE_ID__", identifier)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.mkdir()  # Exclusive creation: never overwrite an existing episode.
    try:
        if cover_data is not None:
            (output / cover_name).write_bytes(cover_data)
        (output / "index.md").write_text(draft, encoding="utf-8")
    except Exception:
        shutil.rmtree(output)
        raise
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("identifier", help="Identificador del ítem ya subido a Archive.org")
    parser.add_argument("--publication-date", help="Fecha de publicación: AAAA-MM-DD; por defecto, hoy. No cambia la fecha de emisión.")
    parser.add_argument("--image", help="Imagen local opcional si no querés usar la subida a Archive.org")
    parser.add_argument("--output", help="Carpeta nueva; por defecto: content/media/lento_es_normal/<titulo>/")
    args = parser.parse_args()
    try:
        output = prepare(**vars(args))
    except CalledProcessError:
        parser.error("No se pudo validar o convertir la imagen. No se creó ningún borrador.")
    except (OSError, ValueError, urllib.error.URLError) as exc:
        parser.error(str(exc))
    print(f"Borrador preparado en: {output}")
    cover = next(output.glob("featured.*"), None)
    if cover is None:
        print("ADVERTENCIA: borrador creado SIN IMAGEN. Archive.org no devolvió una imagen original disponible. "
              "Si ya la subiste, puede seguir procesándose. Agregá la portada al borrador existente; no lo regeneres.",
              file=sys.stderr)
    else:
        print(f"Imagen guardada: {cover.name}")
    if output.is_relative_to(EPISODES.resolve()):
        print("Revisalo con: hugo server --buildDrafts")
        print(f"Ruta: /media/lento_es_normal/{output.relative_to(EPISODES.resolve()).as_posix()}/")
    print("Completá los placeholders y las etiquetas. No se redactó el artículo, no se descargó el MP3 ni se publicó nada.")


if __name__ == "__main__":
    main()
