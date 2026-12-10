import os
import re
import statistics
import sys
from collections import Counter

from fileowner import fix_owner, prepare_dir

BOOKS_DIR = os.environ.get("BOOKS_DIR", "/books")
SUPPORTED = (".epub", ".pdf")
BLOCK_TAGS = ["h1", "h2", "h3", "h4", "h5", "h6", "p", "div", "li", "blockquote", "pre"]
SENTENCE_END = tuple('.!?:;"»”…)')
MARGIN_RATIO = 0.08


def normalize(text):
    text = text.replace("\xa0", " ").replace("­", "")
    return re.sub(r"\s+", " ", text).strip()


def epub_to_paragraphs(path):
    import warnings

    import ebooklib
    from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning
    from ebooklib import epub

    warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
    warnings.filterwarnings("ignore", category=UserWarning, module="ebooklib")
    warnings.filterwarnings("ignore", category=FutureWarning, module="ebooklib")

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
        leaves = [el for el in soup.find_all(BLOCK_TAGS) if not el.find(BLOCK_TAGS)]
        if not leaves:
            leaves = [soup.body or soup]
        for el in leaves:
            text = normalize(el.get_text(""))
            if text:
                paragraphs.append(text)
    return paragraphs


def pdf_lines(path):
    import pymupdf

    doc = pymupdf.open(path)
    pages = []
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
        pages.append(lines)
    return pages


def remove_headers_and_page_numbers(pages, body_size):
    edge_counts = Counter()
    for lines in pages:
        seen = set()
        for line in lines:
            if line["rel"] < MARGIN_RATIO or line["rel"] > 1 - MARGIN_RATIO:
                seen.add(re.sub(r"\d+", "#", line["text"].lower()))
        edge_counts.update(seen)
    repeated = {key for key, count in edge_counts.items() if count >= max(3, len(pages) * 0.3)}

    cleaned = []
    for lines in pages:
        kept = []
        for line in lines:
            at_edge = line["rel"] < MARGIN_RATIO or line["rel"] > 1 - MARGIN_RATIO
            key = re.sub(r"\d+", "#", line["text"].lower())
            if at_edge and key in repeated:
                continue
            if re.fullmatch(r"[\divxlcdm]+|-\s*\d+\s*-", line["text"].lower()) and line["size"] <= body_size + 0.5:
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
        sys.exit(f"No text found in {path}. It is probably a scanned PDF and needs OCR first.")

    sizes = Counter()
    for line in all_lines:
        sizes[line["size"]] += len(line["text"])
    body_size = sizes.most_common(1)[0][0]

    pages = remove_headers_and_page_numbers(pages, body_size)
    body_lines = [line for lines in pages for line in lines if abs(line["size"] - body_size) < 0.6]
    if not body_lines:
        body_lines = [line for lines in pages for line in lines]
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
    for lines in pages:
        prev = None
        for line in lines:
            heading = line["size"] > body_size + 1
            new = (
                not current
                or heading != current_heading
                or (prev is not None and line["y0"] - prev["y0"] > line_gap * 1.6)
                or (not heading and line["x0"] > left + width * 0.03)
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
        sys.exit(f"Unsupported format: {path} (use .epub or .pdf)")

    output = os.path.splitext(path)[0] + ".txt"
    with open(output, "w", encoding="utf-8") as f:
        f.write("\n\n".join(paragraphs) + "\n")
    fix_owner(output)
    print(f"{os.path.basename(path)} -> {os.path.basename(output)} ({len(paragraphs)} paragraphs)")


def resolve(name):
    path = name if os.path.isabs(name) else os.path.join(BOOKS_DIR, name)
    if not os.path.isfile(path):
        sys.exit(f"File not found: {path}")
    return path


def main():
    prepare_dir(BOOKS_DIR)
    if len(sys.argv) > 1:
        files = [resolve(name) for name in sys.argv[1:]]
    else:
        files = [
            os.path.join(BOOKS_DIR, name)
            for name in sorted(os.listdir(BOOKS_DIR))
            if name.lower().endswith(SUPPORTED)
            and not os.path.exists(os.path.join(BOOKS_DIR, os.path.splitext(name)[0] + ".txt"))
        ]
    if not files:
        print(f"Nothing to convert in {BOOKS_DIR}")
        return
    for path in files:
        convert(path)


if __name__ == "__main__":
    main()
