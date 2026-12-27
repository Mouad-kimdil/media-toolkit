#!/usr/bin/env python3
"""
Make a scanned PDF searchable — the pages keep their look, but their text can be
searched, selected and copied. Can turn the pages dark at the same time.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pdf_files
import scans
from pdf_files import NothingToDo, megabytes, pymupdf
from pdf_dark_mode import DarkMaker, Style, pick_style
from pdf_to_text import find_scans
from text_layer import TextLayer
from ui import ask_yes_no


def check(doc: pymupdf.Document) -> list[int]:
    """The pages that need it."""
    if scanned := find_scans(doc):
        return scanned
    raise NothingToDo("The text in this PDF can already be searched, so there is nothing to do.")


def make_searchable(doc: pymupdf.Document, out: str, languages: tuple[str, ...], style: Style | None = None,
                    keep: bool = True) -> str:
    scanned = check(doc)
    words = scans.read_pages(doc, scanned, languages, scans.read_words, keep)
    if not any(words.values()):
        raise NothingToDo("No text was found in the pictures, so nothing was saved.")
    if style:  # after reading, because dark pages are harder to read
        maker = DarkMaker(doc, style)
        for page in doc:
            maker.darken(page)
    layer = TextLayer(doc)
    for number, lines in words.items():
        layer.add(doc[number], lines)
    doc.save(out, garbage=1, deflate=True)
    found = sum(len(line) for lines in words.values() for line in lines)
    left = f", {len(scanned) - len(words)} pages not read" if len(words) < len(scanned) else ""
    return f"{megabytes(out)}, {found:,} words{left}"


def setup(first: pymupdf.Document, many: bool) -> pdf_files.Convert | None:
    languages = scans.ask_language(skip=False)
    if not scans.prepare(languages):
        return None
    style = pick_style(first) if ask_yes_no("Make the pages dark too?") else None
    return lambda doc, out: make_searchable(doc, out, languages, style, keep=not many)


def main() -> None:
    pdf_files.run("Make a scanned PDF searchable", "The pages keep their look, and their text can be searched and copied.",
                  "_searchable.pdf", setup, check)


if __name__ == "__main__":
    main()
