import os
import re
import subprocess
import sys
import unicodedata

import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro
from misaki.espeak import EspeakG2P

from fileowner import fix_owner, prepare_dir

BOOKS_DIR = os.environ.get("BOOKS_DIR", "/books")
BOOK = os.environ.get("BOOK", "")
OUTPUT_DIR = os.environ.get("OUTPUT_DIR", "/data/output")
MODEL_FILE = os.environ.get("MODEL_FILE", "/models/kokoro-v1.0.onnx")
VOICES_FILE = os.environ.get("VOICES_FILE", "/models/voices-v1.0.bin")
VOICE_MIX = os.environ.get("VOICE_MIX", "pm_santa:0.65,pm_alex:0.25,bm_george:0.10")
LANGUAGE = os.environ.get("LANGUAGE", "pt-br")
SPEED = float(os.environ.get("SPEED", "0.8"))
PARAGRAPH_PAUSE = float(os.environ.get("PARAGRAPH_PAUSE", "1.0"))
TITLE_PAUSE = float(os.environ.get("TITLE_PAUSE", "1.2"))
CHAPTER_WORD = os.environ.get("CHAPTER_WORD", "Capítulo")
PART_WORD = os.environ.get("PART_WORD", "Parte")
MP3_BITRATE = os.environ.get("MP3_BITRATE", "192k")
MIN_CHAPTER_CHARS = int(os.environ.get("MIN_CHAPTER_CHARS", "400"))
FALLBACK_BLOCK_CHARS = int(os.environ.get("FALLBACK_BLOCK_CHARS", "15000"))

CHAPTER_PATTERN = (
    r"^[ \t]*(?:"
    r"(?:Chapter|Cap[íi]tulo)[ \t]+\d+(?:[ \t]*[-–—:.][^\n]{0,80})?"
    r"|Prologue|Pr[óo]logo"
    r"|Epilogue|Ep[íi]logo"
    r"|\d{1,3}"
    r")[ \t]*$"
)


def resolve_book_path():
    if not BOOK:
        sys.exit("Set BOOK to the name of the .txt file inside the books folder")
    path = os.path.join(BOOKS_DIR, os.path.basename(BOOK))
    if not os.path.isfile(path):
        sys.exit(f"Book file not found: {path}")
    return path


def build_voice(kokoro, spec):
    voice = None
    for item in spec.split(","):
        name, _, weight = item.strip().partition(":")
        style = float(weight or 1.0) * kokoro.get_voice_style(name.strip())
        voice = style if voice is None else voice + style
    return voice


def clean_text(text):
    text = re.sub(r"(?s)^.*?Converted by convertEPub\s*", "", text)
    text = re.sub(r"[*_#]+", "", text)
    text = text.replace("\r\n", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def split_chapters(text):
    parts = re.split(f"({CHAPTER_PATTERN})", text, flags=re.IGNORECASE | re.MULTILINE)
    if len(parts) > 1:
        chapters = []
        for i in range(1, len(parts), 2):
            title = parts[i].strip()
            body = parts[i + 1].strip() if i + 1 < len(parts) else ""
            if len(body) > MIN_CHAPTER_CHARS:
                chapters.append((title, body))
        if chapters:
            return chapters
    blocks = [text[i:i + FALLBACK_BLOCK_CHARS] for i in range(0, len(text), FALLBACK_BLOCK_CHARS)]
    return [(f"{PART_WORD} {n}", block) for n, block in enumerate(blocks, start=1)]


def slugify(text):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^\w\s-]", "", text).strip()
    return re.sub(r"[\s-]+", "_", text)[:40]


def output_name(index, title):
    if title.isdigit():
        return f"{index:02d}_Chapter_{title}"
    return f"{index:02d}_{slugify(title) or 'Chapter'}"


def already_done(index):
    prefix = f"{index:02d}_"
    return any(f.startswith(prefix) and f.endswith(".mp3") for f in os.listdir(OUTPUT_DIR))


def to_phonemes(g2p, text):
    result = g2p(text)
    return result[0] if isinstance(result, tuple) else result


def narrate_chapter(kokoro, g2p, voice, title, body):
    spoken_title = f"{CHAPTER_WORD} {title}" if title.isdigit() else title
    paragraphs = [spoken_title] + [p.strip() for p in body.split("\n\n") if p.strip()]
    chunks = []
    sample_rate = 24000
    for position, paragraph in enumerate(paragraphs):
        phonemes = to_phonemes(g2p, paragraph.replace("\n", " ").strip())
        if not phonemes or not phonemes.strip():
            continue
        audio, sample_rate = kokoro.create(phonemes, voice=voice, speed=SPEED, is_phonemes=True)
        chunks.append(audio)
        pause = TITLE_PAUSE if position == 0 else PARAGRAPH_PAUSE
        chunks.append(np.zeros(int(sample_rate * pause), dtype=np.float32))
    return chunks, sample_rate


def encode_mp3(wav_path, mp3_path):
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", wav_path, "-b:a", MP3_BITRATE, mp3_path],
        check=True,
    )
    os.remove(wav_path)
    fix_owner(mp3_path)


def main():
    book_path = resolve_book_path()
    prepare_dir(OUTPUT_DIR)

    with open(book_path, "r", encoding="utf-8", errors="replace") as f:
        chapters = split_chapters(clean_text(f.read()))

    print(f"Book: {os.path.basename(book_path)}")
    print(f"Chapters found: {len(chapters)}")
    print("Loading voice model...")
    kokoro = Kokoro(MODEL_FILE, VOICES_FILE)
    voice = build_voice(kokoro, VOICE_MIX)
    g2p = EspeakG2P(language=LANGUAGE)

    total = len(chapters)
    for index, (title, body) in enumerate(chapters, start=1):
        if already_done(index):
            print(f"[{index}/{total}] Already exists, skipping")
            continue

        print(f"\n[{index}/{total}] Narrating: {title}")
        chunks, sample_rate = narrate_chapter(kokoro, g2p, voice, title, body)
        if not chunks:
            continue

        base = output_name(index, title)
        wav_path = os.path.join(OUTPUT_DIR, f"{base}.wav")
        mp3_path = os.path.join(OUTPUT_DIR, f"{base}.mp3")
        sf.write(wav_path, np.concatenate(chunks), sample_rate)
        encode_mp3(wav_path, mp3_path)
        print(f"Done: {mp3_path}")

    print("\nAudiobook finished!")


if __name__ == "__main__":
    main()
