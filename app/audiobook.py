import glob
import os
import re
import subprocess
import sys
import unicodedata

import espeakng_loader
import numpy as np
import onnxruntime as rt
from kokoro_onnx import Kokoro
from misaki.espeak import EspeakG2P
from phonemizer.backend.espeak.wrapper import EspeakWrapper

from privileges import drop_privileges, open_new_file, require_writable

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
MP3_BITRATE = os.environ.get("MP3_BITRATE", "64k")
ORT_THREADS = int(os.environ.get("ORT_THREADS") or len(os.sched_getaffinity(0)))
INCLUDE_INTRO = os.environ.get("INCLUDE_INTRO", "false").lower() in ("1", "true", "yes")
MIN_CHAPTER_CHARS = int(os.environ.get("MIN_CHAPTER_CHARS", "80"))
FALLBACK_BLOCK_CHARS = int(os.environ.get("FALLBACK_BLOCK_CHARS", "15000"))
MAX_PHONEMES = 400
SAMPLE_RATE = 24000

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


def load_kokoro():
    options = rt.SessionOptions()
    options.intra_op_num_threads = ORT_THREADS
    options.inter_op_num_threads = 1
    session = rt.InferenceSession(MODEL_FILE, options, providers=["CPUExecutionProvider"])
    return Kokoro.from_session(session, VOICES_FILE)


def load_g2p():
    EspeakWrapper.set_library(espeakng_loader.get_library_path())
    EspeakWrapper.set_data_path(espeakng_loader.get_data_path())
    return EspeakG2P(language=LANGUAGE)


def build_voice(kokoro, spec):
    weighted = []
    for item in spec.split(","):
        name, _, weight = item.strip().partition(":")
        weighted.append((name.strip(), float(weight or 1.0)))
    total = sum(weight for _, weight in weighted)
    if total <= 0:
        sys.exit("VOICE_MIX weights must add up to more than zero")
    return sum(weight / total * kokoro.get_voice_style(name) for name, weight in weighted)


def clean_text(text):
    text = re.sub(r"(?s)^.*?Converted by convertEPub\s*", "", text)
    text = re.sub(r"[*_#]+", "", text)
    text = text.replace("\r\n", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def heading_number(title):
    match = re.search(r"\d+", title)
    return int(match.group()) if match else None


def split_into_blocks(text, size):
    blocks, current = [], ""
    for paragraph in text.split("\n\n"):
        if current and len(current) + len(paragraph) > size:
            blocks.append(current)
            current = paragraph
        else:
            current = f"{current}\n\n{paragraph}" if current else paragraph
    return blocks + ([current] if current else [])


def split_chapters(text):
    parts = re.split(f"({CHAPTER_PATTERN})", text, flags=re.IGNORECASE | re.MULTILINE)
    intro = parts[0].strip()
    sections = []
    expected = None
    for i in range(1, len(parts), 2):
        title = parts[i].strip()
        body = parts[i + 1].strip()
        number = heading_number(title)
        stray_number = title.isdigit() and number != 1 and number != expected
        if stray_number:
            merged = f"{title}\n\n{body}".strip()
            if sections:
                sections[-1][1] = f"{sections[-1][1]}\n\n{merged}"
            else:
                intro = f"{intro}\n\n{merged}".strip()
            continue
        if number is not None:
            expected = number + 1
        sections.append([title, body])

    chapters = [(title, body) for title, body in sections if len(body) >= MIN_CHAPTER_CHARS]
    if not chapters:
        blocks = split_into_blocks(text, FALLBACK_BLOCK_CHARS)
        return [(n, f"{PART_WORD} {n}", block) for n, block in enumerate(blocks, start=1)]

    numbered = [(n, title, body) for n, (title, body) in enumerate(chapters, start=1)]
    if INCLUDE_INTRO and len(intro) >= MIN_CHAPTER_CHARS:
        numbered.insert(0, (0, "", intro))
    return numbered


def slugify(text):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^\w\s-]", "", text).strip()
    return re.sub(r"[\s-]+", "_", text)[:40]


def output_name(index, title):
    if not title:
        return f"{index:02d}_Intro"
    if title.isdigit():
        return f"{index:02d}_Chapter_{title}"
    return f"{index:02d}_{slugify(title) or 'Chapter'}"


def chunk_phonemes(phonemes, limit=MAX_PHONEMES):
    pieces = re.split(r"(?<=[.!?;:,—…])\s+", phonemes.strip())
    words = [w for piece in pieces for w in (piece.split() if len(piece) > limit else [piece])]
    chunks, current = [], ""
    for word in words:
        while len(word) > limit:
            chunks.append(word[:limit])
            word = word[limit:]
        if current and len(current) + 1 + len(word) > limit:
            chunks.append(current)
            current = word
        else:
            current = f"{current} {word}" if current else word
    return chunks + ([current] if current else [])


def to_phonemes(g2p, text):
    result = g2p(text)
    return result[0] if isinstance(result, tuple) else result


def silence(seconds):
    return np.zeros(int(SAMPLE_RATE * seconds), dtype=np.float32).tobytes()


def narrate_chapter(kokoro, g2p, voice, title, body, mp3_path):
    spoken_title = f"{CHAPTER_WORD} {title}" if title.isdigit() else title
    paragraphs = ([spoken_title] if spoken_title else []) + [p.strip() for p in body.split("\n\n") if p.strip()]
    part_path = f"{mp3_path}.part"

    with open_new_file(part_path, binary=True) as output:
        encoder = subprocess.Popen(
            ["ffmpeg", "-loglevel", "error", "-f", "f32le", "-ar", str(SAMPLE_RATE), "-ac", "1",
             "-i", "pipe:0", "-b:a", MP3_BITRATE, "-f", "mp3", "pipe:1"],
            stdin=subprocess.PIPE,
            stdout=output,
        )
        try:
            for position, paragraph in enumerate(paragraphs):
                phonemes = to_phonemes(g2p, paragraph.replace("\n", " ").strip())
                if not phonemes or not phonemes.strip():
                    continue
                for chunk in chunk_phonemes(phonemes):
                    audio, _ = kokoro.create(chunk, voice=voice, speed=SPEED, is_phonemes=True)
                    encoder.stdin.write(audio.astype(np.float32).tobytes())
                is_title = position == 0 and spoken_title
                encoder.stdin.write(silence(TITLE_PAUSE if is_title else PARAGRAPH_PAUSE))
            encoder.stdin.close()
            if encoder.wait() != 0:
                raise RuntimeError(f"ffmpeg failed while encoding {mp3_path}")
        except BaseException:
            encoder.kill()
            encoder.wait()
            os.remove(part_path)
            raise

    os.replace(part_path, mp3_path)


def main():
    drop_privileges(BOOKS_DIR, OUTPUT_DIR)
    book_path = resolve_book_path()
    book_dir = os.path.join(OUTPUT_DIR, slugify(os.path.splitext(os.path.basename(book_path))[0]) or "book")
    require_writable(book_dir)
    for leftover in glob.glob(os.path.join(book_dir, "*.part")):
        os.remove(leftover)

    with open(book_path, "r", encoding="utf-8", errors="replace") as f:
        chapters = split_chapters(clean_text(f.read()))

    print(f"Book: {os.path.basename(book_path)}")
    print(f"Output: {book_dir}")
    print(f"Chapters found: {len(chapters)}")
    print(f"Loading voice model ({ORT_THREADS} threads)...")
    kokoro = load_kokoro()
    g2p = load_g2p()
    voice = build_voice(kokoro, VOICE_MIX)

    total = len(chapters)
    for index, title, body in chapters:
        mp3_path = os.path.join(book_dir, f"{output_name(index, title)}.mp3")
        if os.path.isfile(mp3_path):
            print(f"[{index}/{total}] Already exists, skipping: {os.path.basename(mp3_path)}")
            continue
        print(f"\n[{index}/{total}] Narrating: {title or 'Intro'}")
        narrate_chapter(kokoro, g2p, voice, title, body, mp3_path)
        print(f"Done: {mp3_path}")

    print("\nAudiobook finished!")


if __name__ == "__main__":
    main()
