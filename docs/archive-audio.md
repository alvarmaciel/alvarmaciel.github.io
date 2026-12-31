# Audio desde Archive.org en Hugo

Esta guía documenta cómo publicar un post/episodio con audio alojado en Archive.org y que también funcione bien en el RSS de podcast.

## Primero: subir el audio y una imagen opcional a Archive.org

`scripts/upload_episode.py` recibe directamente **MP3, título, descripción y fecha de emisión**.
Podés agregar una imagen con `--image`; si lo omitís, sube solo el audio.
No necesita un borrador: no lee ni modifica archivos de Hugo.
Usa el cliente oficial `internetarchive`, ejecutado con `uv` y Python 3.11+ en un entorno aislado.
Necesita `ffprobe` para validar el MP3. Para las imágenes usa `Pillow==13.0.0`,
que `uv run` instala junto con las dependencias declaradas del script.
`ffprobe` se instala junto con FFmpeg.

### 1. Probar sin subir nada

Desde la raíz del repo:

```bash
uv run scripts/upload_episode.py \
  "$HOME/Music/Lento es normal/ARCHIVO.mp3" \
  --title "Título del episodio" \
  --description "Descripción del episodio." \
  --date 2026-06-03 \
  --image "$HOME/Pictures/imagen.webp"
```

Reemplazá los datos del ejemplo; omití `--image` si querés solo audio.
Sin `--upload`, el comando **no consulta Archive.org, no sube nada ni modifica archivos**.
Muestra metadatos, duración, tamaños y checksums de los archivos.
Si indicás una imagen, muestra además una línea `Imagen: original → resultado` con
formato, dimensiones en píxeles y peso en bytes de ambos, más el nombre del archivo de salida.
Las dimensiones originales son las guardadas en el archivo; las del resultado ya respetan
la orientación EXIF. La comparación no se guarda en el registro de subida ni cambia sus checksums.
No guarda una imagen de previsualización: el resultado sigue en memoria.
La fecha es la de emisión; no se deduce del nombre del archivo.

Usa `mediatype=audio`, la colección Community Audio (`opensource_audio`), idioma español,
autor `Alvar` y tema `Lento es normal`. No asigna una licencia automáticamente.
El identificador por defecto es `lento-es-normal-AA-MM-DD`.
`--identifier IDENTIFICADOR` permite elegir otro; su disponibilidad se comprueba al subir.

### 2. Configurar la cuenta una sola vez

Ejecutá vos, de forma interactiva:

```bash
uvx --from internetarchive==5.13.0 ia configure
```

La herramienta oficial pide tus credenciales y las guarda fuera del repo, normalmente
en `~/.config/internetarchive/ia.ini`. No pegues contraseñas ni claves en el chat
ni en los argumentos. Ver la
[configuración oficial](https://archive.org/developers/internetarchive/configuration.html).

### 3. Confirmar la subida pública

Repetí el comando agregando `--upload`:

```bash
uv run scripts/upload_episode.py \
  "$HOME/Music/Lento es normal/ARCHIVO.mp3" \
  --title "Título del episodio" \
  --description "Descripción del episodio." \
  --date 2026-06-03 \
  --image "$HOME/Pictures/imagen.webp" \
  --upload
```

**Esto publica el MP3 y, si la indicás, la imagen en Archive.org.** No crea ni modifica
nada en `content/`. Devuelve el enlace al ítem y enlaces directos a los archivos.
La imagen se procesa en memoria y se sube como `featured.jpg` o `featured.png`:

- Máximo **1920 px en el lado mayor**, manteniendo proporción y sin recortes.
- No se agrandan imágenes pequeñas; se respeta la orientación EXIF.
- Las imágenes opacas, incluso PNG o WebP, se guardan como **JPEG de calidad 85**.
- Las que tienen transparencia real se guardan como **PNG**, conservando el canal alfa.
- Se conserva el perfil de color, pero no los otros metadatos de la imagen.
- Se exporta una imagen estática: solo el primer fotograma de una animación.

No se agregan plantillas ni textos, no se crean copias locales y los originales quedan intactos.
El peso depende de la imagen: un WebP transparente puede pesar más al convertirse a PNG.
Esto no cambia la portada cuadrada que Hugo genera por separado para el RSS.
Archive.org puede demorar en procesar los archivos y servir los enlaces nuevos.
No hace commit, push ni cambios de credenciales.

Antes del primer envío guarda, junto al MP3, un registro en
`.archive-uploads/IDENTIFICADOR.json`: identificador, metadatos, duración y checksums/tamaños.
No contiene credenciales ni rutas locales. Conservá ese registro para reintentar el mismo comando.
El registro se crea antes de enviar: su existencia sola no confirma que el audio haya sido subido.

- Si la transferencia se corta, reintentá con el mismo audio, imagen y metadatos.
- Si un archivo remoto ya coincide con el registro, no vuelve a enviarlo.
- Agregar o cambiar la imagen después de un primer envío cambia el registro: se rechaza en vez de reemplazar archivos automáticamente.
- Las imágenes optimizadas pueden no coincidir con registros de subidas hechas antes de esta optimización.
  En ese caso se conserva el rechazo seguro: no se sobrescribe el archivo remoto ni se reescribe el registro anterior.
- Rechaza archivos remotos distintos o no verificables y cambios respecto del registro local.
- Rechaza identificadores existentes sin registro local de esa subida, en vez de reemplazarlos.
- Si el ítem todavía no puede consultarse, esperá antes de reintentar.
- No ejecutes subidas del mismo audio en paralelo. No borra originales ni archivos remotos.

Pruebas locales, sin acceder a una cuenta ni subir archivos:

```bash
uv run --no-project --with internetarchive==5.13.0 --with Pillow==13.0.0 \
  python -m unittest discover -s scripts -p 'test_*.py' -v
```

## Después: crear el borrador para Hugo

`scripts/prepare_episode.py` recibe **el identificador de Archive.org**, no el MP3.
Solo crea el borrador cuando vos ejecutás el comando. Consulta los metadatos públicos,
no usa credenciales, no descarga el audio, no sube archivos ni ejecuta Git.
Se puede ejecutar con `uv`; usa Python 3.10+ y solo la biblioteca estándar.
Para validar imágenes necesita `ffprobe`; para convertir WebP, también `ffmpeg`:

```bash
brew install ffmpeg
```

Desde la raíz del repo, después de subir el audio:

```bash
uv run scripts/prepare_episode.py lento-es-normal-26-06-03
```

Usá el identificador real del ítem. Si Archive.org todavía no informa la duración o el
archivo original, el comando se detiene y pide esperar; no inventa datos técnicos.
Se admite un único MP3 original por ítem y se ignoran los derivados y archivos WAV.

Por defecto genera `content/media/lento_es_normal/<titulo-del-episodio>/` con:

- `index.md`, siempre con `draft: true`.
- La imagen original subida a Archive.org, si existe, como `featured.jpg` o `featured.png`.

Las fechas se guardan por separado:

- `emission_date`: fecha de emisión cargada en Archive.org.
- `date`: fecha de publicación del post. Por defecto es el día en que generás el borrador;
  determina el orden entre los últimos posts y el `pubDate` del RSS.

Para indicar otra fecha de publicación al preparar el borrador, agregá
`--publication-date AAAA-MM-DD` al comando. Si terminás publicando otro día, actualizá
`date` en el YAML antes de quitar `draft: true`. No cambies `emission_date` para subir el post en la lista.

El YAML también incluye título y descripción ya cargados en Archive.org, `rss_description`,
duración, `featureimage`, `archive`, `audio` como lista de URLs y `enclosures` con tipo
`audio/mpeg` y tamaño real. Usa **`tags: ["radio"]`** y **`categories: ["lento es normal"]`**,
como los episodios anteriores. Las etiquetas específicas las agregás vos.
Si falta la descripción, deja un TODO editable. No se generan etiquetas temáticas ni texto editorial.

La introducción va antes de `<!--more-->` y es el extracto que muestra Hugo en los listados.
No se agrega un campo `summary` ni se duplica la descripción en el cuerpo.
Si un post solo tiene audio, el corte puede quedar al principio, sin inventar una introducción.

Justo después de `<!--more-->` va el reproductor `archiveaudio`; luego continúa el desarrollo.
Al final del artículo, después del texto y las referencias, van `{{< episodedates >}}`
y `{{< podcastlinks >}}`, en ese orden.
Las fechas muestran «Emitido el … · Publicado el …»; si falta una emisión confirmada,
solo se muestra la publicación. Las fechas y la suscripción no interrumpen el texto;
el reproductor queda disponible entre la introducción y el desarrollo, fuera del extracto.
No se modifican las fechas ni los metadatos del tema.
Para adaptar un borrador existente, reubicá esos shortcodes; no lo regeneres.

El borrador contiene solamente placeholders para introducción y desarrollo, más esos bloques.
`{{< podcastlinks >}}` centraliza los enlaces/badges
habituales de Archive.org, Spotify y RSS. El bloque usa URLs absolutas para que sus
imágenes y el enlace al feed también funcionen fuera del sitio, en lectores RSS.
**No copia la descripción al cuerpo ni redacta un artículo o resumen.**

El preparador no vuelve a optimizar la imagen que descarga: ya fue procesada por el uploader.
No agrega plantillas, textos ni recortes. Copia JPEG y PNG sin recompresión ni cambios de tamaño.
Si usás una imagen WebP local con `--image`, la convierte a PNG estático, preservando dimensiones y transparencia.
Si preferís otra imagen local, podés usar `--image "$HOME/Pictures/imagen.webp"`.
Al terminar informa `Imagen guardada: featured.jpg` o `featured.png` si pudo guardarla.
Si no encuentra una imagen original y no indicás una local, crea el borrador con `featureimage`
vacío y un TODO, y muestra **`ADVERTENCIA: borrador creado SIN IMAGEN`** por la salida de error.
La imagen sigue siendo opcional: no cancela la creación del borrador, no descarga una miniatura
derivada ni inventa una portada. Si ya subiste una imagen, Archive.org puede tardar en incluirla
en sus metadatos; el aviso no confirma por sí solo que siga procesándose.
Si el borrador ya existe, agregá la imagen y completá sus referencias en esa misma carpeta:
no lo regeneres, porque el preparador no sobrescribe carpetas existentes.

No se genera `preview.html` ni una carpeta `preparados/`.
Para revisar el borrador, con Hugo Extended instalado:

```bash
hugo server --buildDrafts
```

Abrí `http://localhost:1313/media/lento_es_normal/titulo-del-episodio/`.
Sin `--buildDrafts`, el borrador queda excluido de la compilación normal.

`--output` permite elegir otra carpeta nueva. Dentro del repo solo se admite la sección
`content/media/lento_es_normal/`; también se permite una ruta externa para pruebas,
pero esa salida externa no aparecerá en Hugo hasta moverla a `content/`.
Si la carpeta ya existe, el comando se niega a sobrescribirla.
Los preparados anteriores no se modifican ni se migran automáticamente.
Ante un error de generación, elimina solo la carpeta nueva que acaba de crear.
Los originales quedan intactos.

**Antes de publicar:** completá los placeholders, revisá título/descripción, etiquetas e imagen.
Los enlaces y el reproductor quedan listos, pero el borrador sigue con `draft: true`.
El script no cambia ese estado ni publica el sitio. El helper manual de abajo sigue disponible
para consultar metadatos, pero no hace falta copiar su salida para este flujo.

Comprobaciones:

```bash
python3 -m unittest discover -s scripts -p 'test_prepare_episode.py' -v
```

## Normalización de los episodios existentes

Los 26 posts usan los mismos shortcodes de fechas y suscripción. Los 25 con audio
conservan su URL original y tienen `archive`, duración y `enclosures` con tamaño
consultado en Archive.org. «Sobre las cookies» conserva su M4A con tipo `audio/mp4`.
Las referencias a portadas apuntan a los archivos existentes; no se modificaron imágenes.
Los posts breves sin introducción o desarrollo no reciben texto nuevo ni un corte artificial.

Se conservaron las fechas de publicación, títulos, descripciones, etiquetas, URLs y estados
`draft` existentes. Los cambios de contenido y metadatos se reflejan en los RSS al publicar;
no se ejecuta ninguna actualización directa en Spotify, Apple Podcasts ni YouTube.

### Fechas pendientes de confirmación

No se completó `emission_date` cuando las fuentes locales y Archive.org discrepan:

| Episodio | Fechas encontradas |
| --- | --- |
| Ama la Libertad | Descripción y archivo: 2026-05-26; Archive.org: 2026-05-16. |
| Emacs magia y liberación | Descripción: 2025-11-29; archivo y Archive.org: 2025-10-29. |
| Psicosis de IA y salud mental | Archivo: 2025-09-24; Archive.org: 2025-09-25. |
| Sobre Libre Pollo | Archivo: 2025-04-23; Archive.org: 2025-04-24. |
| Una vida sin miedo | Descripción y archivo: 2026-04-07; Archive.org: 2026-05-13. |

Además, «Cory Doctorow» conserva `date: 2025-08-15`, aunque el archivo y Archive.org
indican emisión el 2025-08-27: queda pendiente confirmar su fecha de publicación.
«Baja intensidad tecnológica» conserva la aclaración de que el audio se perdió;
no se agregó reproductor, enclosure ni fecha de emisión supuesta.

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
