# Audio desde Archive.org en Hugo

Esta guía documenta cómo publicar un post/episodio con audio alojado en Archive.org y que también funcione bien en el RSS de podcast.

## Preparar un episodio local, antes de subirlo

`scripts/prepare_episode.py` prepara **un único MP3** sin transcribir, subir archivos,
modificar el sitio ni ejecutar Git. Requiere Python 3.10+ y las herramientas locales:

```bash
brew install ffmpeg librsvg harfbuzz fontconfig
```

Space Grotesk y JetBrains Mono están incluidas en `scripts/podcast/fonts/`, con sus
licencias OFL. No hace falta instalarlas en macOS ni se descargan al ejecutar el script.
La plantilla elegida está en `scripts/podcast/cover.svg`; los SVG de Pictures no se modifican.
Las fuentes provienen de [Google Fonts](https://github.com/google/fonts/tree/main/ofl)
(`spacegrotesk` y `jetbrainsmono`).

Ejemplo desde la raíz del repo:

```bash
python3 scripts/prepare_episode.py \
  "$HOME/Music/Lento es normal/LENTO_ES_NORMAL-26-05-26.mp3" \
  --title "Ama la Libertad" \
  --description "Una reflexión sobre libertad, servidores propios y herramientas para compartir." \
  --date 2026-05-26 \
  --image content/media/lento_es_normal/ama_la_libertad/featured.jpg
```

La fecha es **la de emisión**, indicada por vos, no deducida del nombre del MP3.
La imagen debe ser JPEG o PNG; se recorta al centro de la franja de la portada.
El título se ajusta a una o dos líneas; si no entra de forma legible, se pide acortarlo.

Por defecto genera, junto al audio, `preparados/2026-05-26-ama-la-libertad/`:

- `featured.png`: portada oscura con dial, de 3000 × 3000 px.
- `index.md`: borrador Hugo (`draft: true`) con título, descripción, fecha y duración.
- `preview.html`: vista previa sencilla de los materiales, no una réplica del tema Hugo.
  Incluye tamaño del audio y un reproductor que referencia el MP3 original, sin copiarlo.

Abrí el HTML desde Finder o con:

```bash
open "$HOME/Music/Lento es normal/preparados/2026-05-26-ama-la-libertad/preview.html"
```

`--output /ruta/a/una/carpeta-nueva` permite elegir otra carpeta **fuera del repo**.
Si ya existe, el comando se niega a sobrescribirla. Ante un error de generación, elimina
solo la carpeta nueva que acaba de crear. Los originales quedan intactos.
Para reproducir el audio en la vista previa, el MP3 debe seguir en su ubicación original.

**Todavía no es un episodio listo para publicar:** faltan los enlaces reales de
Archive.org, los campos `audio`/`enclosures` y el reproductor definitivo. No se inventan
URLs ni se modifica el RSS. Una vez subido, el helper de abajo permite obtener esos datos.
No copies `preview.html` a `content/`; es solo una revisión local.

Comprobaciones:

```bash
python3 -m unittest discover -s scripts -p 'test_prepare_episode.py' -v
```

## 1. ID de Archive.org

Si la URL es:

```txt
https://archive.org/details/mi-audio-2026
```

El ID es:

```txt
mi-audio-2026
```

La metadata está en:

```txt
https://archive.org/metadata/mi-audio-2026
```

## 2. Usar el script helper

Desde la raíz del repo:

```bash
python3 scripts/archive_metadata.py mi-audio-2026
```

También podés pasarle un Markdown que ya tenga `archive.id`:

```bash
python3 scripts/archive_metadata.py content/media/lento_es_normal/mi-episodio/index.md
```

El script imprime YAML listo para copiar al front matter:

- `image`
- `archive`
- `duration`
- `audio`
- `enclosures`
- `tags`
- shortcode para el reproductor

## 3. Front matter recomendado

```yaml
---
title: "Título del episodio"
date: 2026-07-17T18:00:00-03:00
description: "Descripción visible."
rss_description: "Descripción para RSS."
draft: false
duration: "51:26"
image: "https://archive.org/download/ID/imagen.jpg"
archive:
  id: "ID"
  url: "https://archive.org/details/ID"
  image: "https://archive.org/download/ID/imagen.jpg"
audio:
  - "https://archive.org/download/ID/audio.mp3"
enclosures:
  - url: "https://archive.org/download/ID/audio.mp3"
    type: "audio/mpeg"
    length: 123456789
tags:
  - "tecnología"
  - "radio"
---

{{< archiveaudio id="ID" >}}
```

## 4. Diferencia entre `audio`, `enclosures` y `duration`

### `audio`

Debe ser una lista simple de URLs:

```yaml
audio:
  - "https://archive.org/download/ID/audio.mp3"
```

No usar objetos dentro de `audio`, porque algunos temas Hugo usan `.Params.audio` para OpenGraph y esperan strings.

Evitar:

```yaml
audio:
  - url: "https://archive.org/download/ID/audio.mp3"
    type: "audio/mpeg"
```

### `enclosures`

Contiene metadata para RSS/podcast:

```yaml
enclosures:
  - url: "https://archive.org/download/ID/audio.mp3"
    type: "audio/mpeg"
    length: 123456789
```

`length` es el tamaño del archivo en bytes.

En Archive.org sale de:

```txt
files[].size
```

### `duration`

Es la duración del episodio:

```yaml
duration: "51:26"
```

En Archive.org sale de:

```txt
files[].length
```

Ese valor está en segundos y el script lo convierte a `MM:SS` o `H:MM:SS`.

## 5. Reproductor embebido

Para mostrar el reproductor de Archive.org dentro del post:

```md
{{< archiveaudio id="ID" >}}
```

También se puede ajustar altura:

```md
{{< archiveaudio id="ID" height="80" >}}
```

## 6. RSS de Lento es normal

El RSS custom está en:

```txt
layouts/media/lento_es_normal/rss.xml
```

El template usa preferentemente:

```yaml
enclosures:
```

Si no existe, usa como fallback:

```yaml
audio:
```

Esto permite que episodios viejos sigan funcionando y que episodios nuevos tengan `length` y `type` correctos para podcast clients.
