#!/usr/bin/env python3
"""
Convert PDF to text — Extract all text from a PDF and save to a .txt file.
Scanned pages are read with text recognition.
"""

import os
import re
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
from ui import ask_yes_no, prompt, section, typed_path

try:
    import pymupdf
except ImportError:
    print("  PyMuPDF is required. Run ./run.sh to install it.")
    sys.exit(1)

import right_to_left
import scans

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


def read_document(doc: pymupdf.Document) -> str:
    texts, scanned = [], []
    for number, page in enumerate(doc):
        texts.append(page_text(page))
        if is_scan(page, texts[-1]):
            scanned.append(number)
        if number % 20 == 19 or number + 1 == len(doc):
            print(f"\r  Page {number + 1}/{len(doc)}", end="", flush=True)
    print()
    if scanned:
        languages = scans.ask_language(len(scanned), len(doc))
        found = scans.read_pages(doc, scanned, languages) if languages and scans.prepare(languages) else {}
        for number, text in found.items():
            texts[number] = text
        if len(found) < len(scanned):
            print(f"  Pages left out because they are pictures: {len(scanned) - len(found)}")
    return join_split_words("\n\n".join(t for t in texts if t.strip()))


# ─── Main flow ───────────────────────────────────────────────────────────────

def open_pdf() -> pymupdf.Document | None:
    """Ask for a PDF until one can be read. Enter cancels."""
    while path := typed_path(prompt("Path to the PDF file (Enter = cancel)")):
        if not os.path.isfile(path):
            print(f"  File not found: {path}")
            continue
        try:
            doc = pymupdf.open(path)
        except Exception:  # PyMuPDF raises several kinds
            print("  This file can't be read as a PDF.")
            continue
        if not doc.is_pdf:
            print("  Please choose a PDF file.")
        elif not doc.needs_pass:
            return doc
        else:
            while password := prompt("This PDF is locked. Its password (Enter = cancel)"):
                if doc.authenticate(password):
                    return doc
                print("  That's not the right password.")
        doc.close()
    return None


def get_output_path(input_path: str) -> str:
    folder, name = os.path.split(os.path.splitext(input_path)[0])
    default, number = os.path.join(folder, f"{name}.txt"), 2
    while os.path.exists(default):  # never suggest replacing a file
        default, number = os.path.join(folder, f"{name} ({number}).txt"), number + 1
    while True:
        out = typed_path(prompt("Save text to (Enter = same folder)", default))
        if os.path.isdir(out):
            out = os.path.join(out, f"{name}.txt")
        elif not out.lower().endswith(".txt"):
            out += ".txt"
        if os.path.exists(out) and not ask_yes_no(f"{os.path.basename(out)} already exists. Replace it?"):
            continue
        out_dir = os.path.dirname(out) or "."
        try:
            os.makedirs(out_dir, exist_ok=True)
        except OSError as e:
            print(f"  Can't use that folder: {e}")
            continue
        if os.access(out if os.path.exists(out) else out_dir, os.W_OK):
            return out
        print("  That folder can't be written to. Choose another one.")


def main():
    section("Convert PDF to text")
    print("  Extracts all text from the PDF and saves it to a .txt file.")
    print()
    doc = open_pdf()
    if not doc:
        print("  Cancelled.")
        return
    with doc:
        output_path = get_output_path(doc.name)
        try:
            text = read_document(doc)
        except Exception as e:  # a damaged page
            print(f"\n  Error: {e}")
            return
    if not text.strip():
        print("  No text was found, so nothing was saved.")
        return
    try:
        with open(output_path, "w", encoding="utf-8", errors="replace") as f:
            f.write(text + "\n")
    except OSError as e:
        print(f"  Couldn't save the text: {e}")
        return
    print(f"  Saved to: {output_path}  ({len(text.split()):,} words)")


if __name__ == "__main__":
    main()
