import os
import re
import statistics
import sys
import warnings
import zipfile
from collections import Counter

from privileges import drop_privileges, open_new_file, require_writable

BOOKS_DIR = os.environ.get("BOOKS_DIR", "/books")
MAX_EPUB_UNPACKED_MB = int(os.environ.get("MAX_EPUB_UNPACKED_MB", "500"))
SUPPORTED = (".epub", ".pdf")
BLOCK_TAGS = [
    "h1", "h2", "h3", "h4", "h5", "h6", "p", "div", "li", "blockquote", "pre",
    "section", "article", "td", "th", "tr", "dd", "dt", "figcaption", "hr",
]
SENTENCE_END = tuple('.!?:;"»”…)')
MARGIN_RATIO = 0.08
BREAK = "\x00"


class ConversionError(Exception):
    pass


def normalize(text):
    text = text.replace("\xa0", " ").replace("­", "")
    return re.sub(r"\s+", " ", text).strip()


def check_epub_size(path):
    try:
        with zipfile.ZipFile(path) as archive:
            unpacked = sum(info.file_size for info in archive.infolist())
    except zipfile.BadZipFile:
        raise ConversionError(f"Not a valid EPUB (zip) file: {path}")
    if unpacked > MAX_EPUB_UNPACKED_MB * 2**20:
        raise ConversionError(f"EPUB unpacks to {unpacked // 2**20} MB, above the {MAX_EPUB_UNPACKED_MB} MB limit: {path}")


def epub_to_paragraphs(path):
    import ebooklib
    from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning
    from ebooklib import epub

    warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
    warnings.filterwarnings("ignore", category=UserWarning, module="ebooklib")
    warnings.filterwarnings("ignore", category=FutureWarning, module="ebooklib")

    check_epub_size(path)
    book = epub.read_epub(path, options={"ignore_ncx": True})
    paragraphs = []
    for item_id, _ in book.spine:
        item = book.get_item_with_id(item_id)
        if item is None or item.get_type() != ebooklib.ITEM_DOCUMENT:
            continue
        soup = BeautifulSoup(item.get_content(), "lxml")
        for tag in soup(["script", "style", "sup", "nav", "head"]):
            tag.decompose()
        for br in soup.find_all("br"):
            br.replace_with(" ")
        for element in soup.find_all(BLOCK_TAGS):
            element.insert_before(BREAK)
            element.insert_after(BREAK)
        text = (soup.body or soup).get_text("")
        paragraphs.extend(p for p in (normalize(piece) for piece in text.split(BREAK)) if p)
    return paragraphs


def order_columns(lines, width):
    middle = width / 2
    spanning = sum(1 for line in lines if line["x0"] < middle - 10 and line["x1"] > middle + 10)
    left = sum(1 for line in lines if line["x1"] <= middle + 10)
    right = sum(1 for line in lines if line["x0"] >= middle - 10)
    if left >= 3 and right >= 3 and spanning <= 0.2 * len(lines):
        return sorted(lines, key=lambda line: (line["x0"] >= middle - 10, line["y0"]))
    return lines


def pdf_lines(path):
    import pymupdf

    pages = []
    with pymupdf.open(path) as doc:
        for page in doc:
            height = page.rect.height
            lines = []
            for block in page.get_text("dict", sort=True)["blocks"]:
                if block.get("type") != 0:
                    continue
                for line in block["lines"]:
                    spans = [s for s in line["spans"] if s["text"].strip()]
                    if not spans:
                        continue
                    text = normalize("".join(s["text"] for s in line["spans"]))
                    size = max(s["size"] for s in spans)
                    x0, y0, x1, y1 = line["bbox"]
                    lines.append({"text": text, "size": round(size, 1), "x0": x0, "x1": x1,
                                  "y0": y0, "y1": y1, "rel": y0 / height})
            pages.append(order_columns(lines, page.rect.width))
    return pages


def at_edge(line):
    return line["rel"] < MARGIN_RATIO or line["rel"] > 1 - MARGIN_RATIO


def remove_headers_and_page_numbers(pages, body_size):
    edge_counts = Counter()
    for lines in pages:
        edge_counts.update({re.sub(r"\d+", "#", line["text"].lower()) for line in lines if at_edge(line)})
    repeated = {key for key, count in edge_counts.items() if count >= max(3, len(pages) * 0.3)}

    cleaned = []
    for lines in pages:
        kept = []
        for line in lines:
            if at_edge(line):
                if re.sub(r"\d+", "#", line["text"].lower()) in repeated:
                    continue
                is_page_number = re.fullmatch(r"[\divxlcdm]+|-\s*\d+\s*-", line["text"].lower())
                if is_page_number and line["size"] <= body_size + 0.5:
                    continue
            kept.append(line)
        cleaned.append(kept)
    return cleaned


def join_line(paragraph, text):
    if paragraph.endswith("-") and text[:1].islower():
        return paragraph[:-1] + text
    return f"{paragraph} {text}"


def pdf_to_paragraphs(path):
    pages = pdf_lines(path)
    all_lines = [line for lines in pages for line in lines]
    if not all_lines:
        raise ConversionError(f"No text found in {path}. It is probably a scanned PDF and needs OCR first.")

    sizes = Counter()
    for line in all_lines:
        sizes[line["size"]] += len(line["text"])
    body_size = sizes.most_common(1)[0][0]

    pages = remove_headers_and_page_numbers(pages, body_size)
    body_lines = [line for lines in pages for line in lines if abs(line["size"] - body_size) < 0.6]
    if not body_lines:
        body_lines = [line for lines in pages for line in lines]
    if not body_lines:
        return []
    left = Counter(round(line["x0"]) for line in body_lines).most_common(1)[0][0]
    right = sorted(line["x1"] for line in body_lines)[int(len(body_lines) * 0.9)]
    width = max(right - left, 1)
    gaps = []
    for lines in pages:
        for prev, cur in zip(lines, lines[1:]):
            gap = cur["y0"] - prev["y0"]
            if 0 < gap < body_size * 3:
                gaps.append(gap)
    line_gap = statistics.median(gaps) if gaps else body_size * 1.2

    paragraphs = []
    current = ""
    current_heading = False
    last_x1 = right
    for lines in pages:
        prev = None
        for line in lines:
            heading = line["size"] > body_size + 1
            new = (
                not current
                or heading != current_heading
                or (prev is not None and line["y0"] - prev["y0"] > line_gap * 1.6)
                or (not heading and line["x0"] > left + width * 0.03 and line["x0"] < left + width * 0.5)
                or (not heading and current.endswith(SENTENCE_END) and last_x1 < right - width * 0.12)
            )
            if new:
                if current:
                    paragraphs.append(current)
                current = line["text"]
            else:
                current = join_line(current, line["text"])
            current_heading = heading
            last_x1 = line["x1"]
            prev = line
    if current:
        paragraphs.append(current)
    return paragraphs


def convert(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".epub":
        paragraphs = epub_to_paragraphs(path)
    elif ext == ".pdf":
        paragraphs = pdf_to_paragraphs(path)
    else:
        raise ConversionError(f"Unsupported format: {path} (use .epub or .pdf)")

    output = os.path.splitext(path)[0] + ".txt"
    try:
        with open_new_file(output) as f:
            f.write("\n\n".join(paragraphs) + "\n")
    except OSError as error:
        raise ConversionError(f"Cannot write {output}: {error.strerror}")
    print(f"{os.path.basename(path)} -> {os.path.basename(output)} ({len(paragraphs)} paragraphs)")


def resolve(name):
    path = name if os.path.isabs(name) else os.path.join(BOOKS_DIR, name)
    if not os.path.isfile(path):
        sys.exit(f"File not found: {path}")
    return path


def main():
    drop_privileges(BOOKS_DIR)
    require_writable(BOOKS_DIR)
    if len(sys.argv) > 1:
        files = [resolve(name) for name in sys.argv[1:]]
    else:
        files = [
            os.path.join(BOOKS_DIR, name)
            for name in sorted(os.listdir(BOOKS_DIR))
            if name.lower().endswith(SUPPORTED)
            and not os.path.lexists(os.path.join(BOOKS_DIR, os.path.splitext(name)[0] + ".txt"))
        ]
    if not files:
        print(f"Nothing to convert in {BOOKS_DIR}")
        return
    failed = 0
    for path in files:
        try:
            convert(path)
        except ConversionError as error:
            failed += 1
            print(f"Skipped {os.path.basename(path)}: {error}", file=sys.stderr)
    if failed:
        sys.exit(f"{failed} file(s) could not be converted")


if __name__ == "__main__":
    main()
