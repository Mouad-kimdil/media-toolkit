#!/usr/bin/env python3
"""
Convert PDF to text — Extract all text from a PDF and save to a .txt file.
Scanned pages are read with text recognition.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pdf_files
import right_to_left
import scans
from pdf_files import NothingToDo, pymupdf

CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f\ufeff]")
SPLIT_WORD = re.compile(r"(-?)([^\W\d_]{2,})[-\u2010]\n([^\W\d_]+)(\S*) ?")


# ─── Reading ─────────────────────────────────────────────────────────────────

def page_text(page: pymupdf.Page) -> str:
    text = page.get_text(flags=pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_PRESERVE_LIGATURES)  # ﬁ becomes fi
    if right_to_left.HAS_RTL.search(text):
        text = right_to_left.read_page(page)
    return CONTROL.sub("", text).strip("\n")


def is_scan(page: pymupdf.Page, text: str) -> bool:
    """True if the words of the page are only in a picture, or stored in a way that can't be read."""
    letters = re.sub(r"\s", "", text)
    if len(letters) > 20:
        return letters.count("\ufffd") > len(letters) / 5
    drawn = page.get_bboxlog()
    size = page.rect.get_area() or 1
    pictures = [pymupdf.Rect(box) & page.rect for kind, box in drawn if kind == "fill-image"]
    shapes = sum(kind == "fill-path" for kind, _ in drawn)  # letters can also be stored as shapes
    return sum(r.get_area() for r in pictures if not r.is_empty) > size / 4 or shapes > 100


def join_split_words(text: str) -> str:
    """Put words that were cut at the end of a line back together: propos- / als → proposals."""
    text = re.sub("\u00ad\n(\\S+) ?", r"\1\n", text).replace("\u00ad", "")
    words = {w.lower() for w in re.findall(r"[^\W\d_]+", text)}
    pairs = {p.lower() for p in re.findall(r"(?=\b([^\W\d_]+-[^\W\d_]+))", text)}

    def join(match: re.Match) -> str:
        dash, left, right, rest = match.groups()
        if not right[0].islower():
            return match[0]
        has_dash = f"{left}-{right}".lower() in pairs and (left + right).lower() not in words
        keep = has_dash or dash or rest.startswith("-")  # state-of-the-art
        return f"{dash}{left}{'-' if keep else ''}{right}{rest}\n"

    return SPLIT_WORD.sub(join, text)


def find_scans(doc: pymupdf.Document) -> list[int]:
    return [number for number, page in enumerate(doc) if is_scan(page, page_text(page))]


def read_document(doc: pymupdf.Document, languages: tuple[str, ...] | None = None) -> str:
    """All the text. `languages` are those of scanned pages; None = ask when there are any."""
    several = languages is not None
    texts, scanned = [], []
    for number, page in enumerate(doc):
        texts.append(page_text(page))
        if is_scan(page, texts[-1]):
            scanned.append(number)
        if number % 20 == 19 or number + 1 == len(doc):
            print(f"\r  Page {number + 1}/{len(doc)}", end="", flush=True)
    print()
    if scanned:
        if not several:
            languages = scans.ask_language_for(len(scanned), len(doc))
        found = scans.read_pages(doc, scanned, languages, keep=not several) if languages and scans.prepare(languages) else {}
        for number, text in found.items():
            texts[number] = text
        if len(found) < len(scanned):
            print(f"  Pages left out because they are pictures: {len(scanned) - len(found)}")
    return join_split_words("\n\n".join(t for t in texts if t.strip()))


# ─── Main flow ───────────────────────────────────────────────────────────────

def convert(doc: pymupdf.Document, out: str, languages: tuple[str, ...] | None = None) -> str:
    text = read_document(doc, languages)
    if not text.strip():
        raise NothingToDo("No text was found, so nothing was saved.")
    with open(out, "w", encoding="utf-8", errors="replace") as f:
        f.write(text + "\n")
    return f"{len(text.split()):,} words"


def setup(first: pymupdf.Document, many: bool) -> pdf_files.Convert:
    if not many:
        return convert
    print("  Some of them may be scanned books.")
    languages = scans.ask_language()
    return lambda doc, out: convert(doc, out, languages)


def main() -> None:
    pdf_files.run("Convert PDF to text", "Extracts all text from the PDF and saves it to a .txt file.", ".txt", setup)


if __name__ == "__main__":
    main()
