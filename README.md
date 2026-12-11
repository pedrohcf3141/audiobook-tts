# Audiobook TTS

Turns a book into an MP3 audiobook, one file per chapter, using [Kokoro](https://github.com/thewh1teagle/kokoro-onnx), a local text-to-speech model that needs no internet connection and no GPU. It also includes a converter from **EPUB and PDF to TXT**.

Everything runs inside Docker. Python, the dependencies, eSpeak, FFmpeg and the voice model are all baked into the image, so the only things you need on your machine are Docker and the book.

## Project layout

```
audiobook-tts/
├── app/
│   ├── audiobook.py
│   ├── convert.py
│   └── privileges.py
├── .claude/agents/
│   ├── code-reviewer.md
│   └── security-reviewer.md
├── Dockerfile
├── docker-compose.yml
├── pyproject.toml
├── uv.lock
└── .env.example
```

- `app/audiobook.py` narrates a `.txt` book and writes the MP3 files.
- `app/convert.py` converts EPUB and PDF files to `.txt`.
- `app/privileges.py` drops root privileges before any file is read.
- `.claude/agents/` holds two [Claude Code](https://docs.claude.com/en/docs/claude-code) review agents (see [Review agents](#review-agents)).
- `docker-compose.yml` defines two services: `audiobook` and `convert`.
- Python dependencies are managed with [uv](https://docs.astral.sh/uv/). The image installs exactly the versions pinned in `uv.lock`, so every build is reproducible.

## Quick start

Create your configuration and a folder for your books, then put the book in it:

```bash
cp .env.example .env
mkdir -p livros
cp ~/Downloads/MyBook.epub livros/
```

Build the image. The first build downloads the voice model (about 350 MB) and takes a few minutes; later builds use the cache.

```bash
docker compose build
```

Convert the book to text, then open the generated `livros/MyBook.txt` and give it a quick review (see [Check the TXT after converting](#check-the-txt-after-converting)):

```bash
docker compose run --rm convert
```

Set `BOOK=MyBook.txt` in `.env` and start the narration:

```bash
docker compose run --rm audiobook
```

The MP3 files are written to a folder named after the book inside `AUDIO_DIR`, for example `audio/MyBook/01_Chapter_1.mp3`, `audio/MyBook/02_Prologo.mp3`, and so on.

## Configuration (.env)

| Variable | Default | Description |
|---|---|---|
| `BOOKS_DIR` | `./livros` | Folder with your books (`.epub`, `.pdf`, `.txt`) |
| `BOOK` | none | File name of the `.txt` inside `BOOKS_DIR` to narrate |
| `AUDIO_DIR` | `./audio` | Where the MP3 files are saved, in one subfolder per book |
| `UID` / `GID` | `1000` | Your user and group IDs (`id -u` and `id -g`); the generated files belong to this user |
| `VOICE_MIX` | `pm_santa:0.65,pm_alex:0.25,bm_george:0.10` | Voice blend as `voice:weight`; weights are normalized automatically |
| `LANGUAGE` | `pt-br` | eSpeak language used to generate phonemes |
| `SPEED` | `0.8` | Speaking speed, where 1.0 is normal |
| `PARAGRAPH_PAUSE` | `1.0` | Pause between paragraphs, in seconds |
| `TITLE_PAUSE` | `1.2` | Pause after the chapter title, in seconds |
| `CHAPTER_WORD` | `Capítulo` | Word spoken before a bare chapter number ("Capítulo 3" instead of "3") |
| `PART_WORD` | `Parte` | Word spoken for each part when the book has no chapters and is split into parts |
| `MP3_BITRATE` | `64k` | MP3 quality; 64k is plenty for a 24 kHz mono voice, and 160k is the format's maximum |
| `INCLUDE_INTRO` | `false` | Also narrate the text before the first chapter as `00_Intro.mp3` |
| `MIN_CHAPTER_CHARS` | `80` | Sections shorter than this are discarded, which removes the table of contents |
| `ORT_THREADS` | all CPU cores | Number of CPU threads used by the voice model |
| `MEM_LIMIT` | `4g` | Memory limit for the container |
| `MAX_EPUB_UNPACKED_MB` | `500` | EPUB files that unpack to more than this are refused |

The file named in `BOOK` must be inside `BOOKS_DIR`. Only its name is used, so `BOOK=MyBook.txt` and `BOOK=./livros/MyBook.txt` point to the same file.

## Resuming

If the narration stops for any reason, just run it again. Chapters that already have an MP3 are skipped. A chapter is only saved under its final name once it is completely encoded, so an interrupted chapter is never mistaken for a finished one and is narrated again from the start.

To redo a chapter, delete its MP3. If you edit the TXT and chapter titles or numbers change, the affected chapters get new file names and are narrated again.

## How chapters are detected

The narrator looks for lines that contain only one of the following, on their own line:

- a number (`1`, `12`)
- `Capítulo 3` or `Chapter 3`, optionally followed by a title (`Capítulo 3 — A Chuva`)
- `Prólogo`, `Epílogo`, `Prologue` or `Epilogue`

A bare number only counts as a chapter if it is `1` or the next number in sequence. That means a stray number line in the middle of a chapter stays as part of the text, and a list of numbers in a table of contents does not break the real chapters.

Text before the first chapter (cover, copyright page, dedication) is skipped unless `INCLUDE_INTRO=true`.

If the book has no recognizable chapters, it is split into parts of about 15,000 characters at paragraph boundaries.

---

## Why plain text

The narrator works with plain text because that gives the best result:

- **Chapter detection:** in a TXT file it is easy to see the chapter titles and fix them by hand if the book uses an unusual format.
- **Paragraphs and pauses:** each block separated by a blank line becomes a paragraph followed by a pause.
- **No junk in the audio:** an EPUB is a bundle of HTML, CSS and metadata, and a PDF has running headers, page numbers and lines broken mid-sentence. Without conversion, the voice would read all of that.
- **Easy to review:** before spending hours narrating, you can delete the table of contents, acknowledgements and ads, and fix words the voice mispronounces.

## Converting EPUB and PDF to TXT

The project's converter runs in the same container. Each `.txt` is saved next to the original, with the same name.

Convert every `.epub` and `.pdf` in `BOOKS_DIR` that does not have a `.txt` yet:

```bash
docker compose run --rm convert
```

Convert specific files:

```bash
docker compose run --rm convert MyBook.epub
docker compose run --rm convert A.pdf B.epub
```

In batch mode, a file that cannot be converted is reported and skipped, and the rest are still converted.

### EPUB

The converter reads the chapters in reading order and keeps every piece of text, including loose text and table cells. Each title and each paragraph becomes its own block. Footnote markers, scripts and the navigation index are removed. The result is usually ready to narrate.

### PDF

The converter rebuilds paragraphs from the lines on each page:

- It joins broken lines and undoes hyphenation (`chu-` + `va` becomes `chuva`).
- It removes running headers and footers that repeat across pages, and page numbers in the margins.
- It detects headings by font size, so a large "1" at the top of a page becomes a chapter title.
- It reads two-column pages column by column.
- It joins paragraphs that continue on the next page.

PDF is a print format, not a text format, so **always review a TXT generated from a PDF**. Footnotes inside the text, captions or complex layouts may need manual cleanup.

A **scanned PDF**, where the pages are images with no selectable text, has no text to extract, and the converter tells you so. Run it through OCR first, for example with `ocrmypdf`:

```bash
docker run --rm -v "$PWD/livros:/data" jbarlow83/ocrmypdf -l por /data/Scanned.pdf /data/Scanned-ocr.pdf
```

### Alternatives

Pandoc (EPUB only):

```bash
docker run --rm -v "$PWD/livros:/data" -u "$(id -u):$(id -g)" pandoc/core MyBook.epub -t plain --wrap=none -o MyBook.txt
```

Calibre:

```bash
ebook-convert MyBook.epub MyBook.txt --txt-output-encoding=utf-8
```

Online converters such as convertEPub also work. The narrator automatically removes the header that convertEPub adds (everything up to `Converted by convertEPub`).

### Check the TXT after converting

Chapter titles should each be on their own line, separated from the text by blank lines:

```
Capítulo 1

First paragraph of the chapter...

Second paragraph...
```

Delete anything you do not want read aloud: table of contents, acknowledgements, ads. Short sections are already discarded, but removing them yourself never hurts.

If the book has no numbered chapters, edit the titles in the TXT into the format above to get real chapters instead of fixed-size parts.

## Voices

Some Kokoro v1.0 voices that work well for Portuguese:

- `pf_dora`: female, Portuguese
- `pm_alex`, `pm_santa`: male, Portuguese
- `bm_george`, `bm_lewis`, `af_heart` and others: English voices, useful only in small amounts in a blend to change the timbre

For a single female voice, set `VOICE_MIX=pf_dora`.

## Performance

The model runs on the CPU and uses every core by default. On a two-core machine it produces about two seconds of audio per second of work; a full book can take several hours, so let it run and rely on resuming if you need to stop.

If the machine becomes sluggish while narrating, set `ORT_THREADS` to fewer cores than you have. Setting more threads than cores makes it slower, not faster.

Audio is streamed straight to the MP3 encoder as it is generated, so memory use stays flat no matter how long a chapter is.

## Security

Books downloaded from the internet are untrusted input, so the container is locked down:

- **No network:** the container has no network access at run time. The network is only used during `docker compose build`.
- **No root:** the container starts as root only to hand the mounted folders to your user, then permanently switches to `UID`/`GID` before reading any file. All capabilities are dropped except the three needed for that switch, and `no-new-privileges` is set.
- **Read-only:** the image filesystem is read-only. The books folder is mounted read-only for narration; only the output folder and `/tmp` are writable.
- **Resource limits:** memory (`MEM_LIMIT`) and process count are capped, and EPUBs that unpack to more than `MAX_EPUB_UNPACKED_MB` are refused, which blocks zip bombs.
- **No symlink tricks:** output files are never written through symbolic links.
- **Pinned supply chain:** the voice model files are verified against SHA-256 checksums at build time, and every Python package is pinned with hashes in `uv.lock`.

The `.gitignore` excludes `.env`, books, audio and model files, so they never end up in the repository.

## Changing dependencies

You only need uv on your machine if you want to change dependencies. Install it with:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Common commands:

```bash
uv add package-name
uv remove package-name
uv lock --upgrade
```

Rebuild the image afterwards with `docker compose build`, and commit `uv.lock` together with `pyproject.toml`.

### Running without Docker

This requires `ffmpeg` on your machine and the model files in the project folder:

```bash
uv sync
BOOKS_DIR=./livros BOOK=MyBook.txt OUTPUT_DIR=./audio \
MODEL_FILE=./kokoro-v1.0.onnx VOICES_FILE=./voices-v1.0.bin \
uv run app/audiobook.py
```

```bash
BOOKS_DIR=./livros uv run app/convert.py MyBook.epub
```

## Review agents

`.claude/agents/` contains two agents for [Claude Code](https://docs.claude.com/en/docs/claude-code):

- `code-reviewer` checks for correctness bugs, performance and maintainability.
- `security-reviewer` checks malicious input files, container privileges, the supply chain and leaks into git.

Open Claude Code in the project folder and ask, for example, "use the security-reviewer agent on the latest changes".

## Troubleshooting

- **`Book file not found`:** `BOOK` must be the name of a `.txt` file inside `BOOKS_DIR`.
- **`permission denied` when running `docker`:** run `sudo usermod -aG docker $USER`, then `newgrp docker`.
- **`Refusing to run as root`:** `UID` in `.env` is set to `0`. Use your own user ID (`id -u`).
- **Build fails on `ADD --checksum`:** the voice model files changed upstream or the download was corrupted. Run the build again; if it keeps failing, check the [kokoro-onnx releases](https://github.com/thewh1teagle/kokoro-onnx/releases).
