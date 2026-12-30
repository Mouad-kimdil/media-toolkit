#!/usr/bin/env python3
"""
Convert PDF to text — Extract all text from a PDF and save to a .txt file.
Scanned pages are read with text recognition. Pictures are saved in a folder next to the
.txt file, and the text says where each one belongs. Links get their address after the words.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import figures
import link_addresses
import pdf_files
import right_to_left
import scans
import typewriter
from pdf_files import NothingToDo, pymupdf

CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f\ufeff]")
MARK = re.compile("\x00(\\d+)\x00")  # the place of a picture. No text has this, because of CONTROL
SPLIT_WORD = re.compile(r"(-?)([^\W\d_]{2,})[-\u2010]\n([^\W\d_]+)(\S*) ?")
USUAL_HYPHEN = re.compile(r"(?:non-(?!sens)|self-(?!ish)|(?:first|third|full|well)-)[^\W\d_]{5,}")
NO_HYPHEN = re.compile("(?:how|what|when|where|who|some|any|every|no|with|there|other|over|under|out|up)-")  # however


# ─── Reading ─────────────────────────────────────────────────────────────────

def page_blocks(page: pymupdf.Page) -> list[tuple[pymupdf.Rect, str]]:
    blocks = typewriter.read_blocks(page)
    if any(right_to_left.HAS_RTL.search(text) for _, text in blocks):
        blocks = [(place, line + "\n") for lines in right_to_left.read_blocks(page) for line, place, _ in lines]
    return [(place, CONTROL.sub("", text)) for place, text in blocks]


def page_text(page: pymupdf.Page) -> str:
    return "".join(text for _, text in page_blocks(page)).strip("\n")


def text_with_marks(blocks: list[tuple[pymupdf.Rect, str]], places: dict[str, pymupdf.Rect]) -> str:
    """The text of a page with the mark of each picture (mark -> place), above the text that is below it."""
    before: dict[int, list[str]] = {}
    for mark, place in sorted(places.items(), key=lambda p: p[1].y0):
        below = (i for i, (other, _) in enumerate(blocks)
                 if other.y0 >= place.y1 - 5 and min(other.x1, place.x1) > max(other.x0, place.x0))
        before.setdefault(next(below, len(blocks)), []).append(mark)
    result = ""
    for i, (_, words) in enumerate([*blocks, (None, "")]):
        for mark in before.get(i, []):
            result = result.rstrip("\n") + f"\n{mark}\n"
        result += words
    return result.strip("\n")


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
    """
    Put words that were cut at the end of a line back together: propos- / als → proposals.
    A PDF doesn't tell which words have a hyphen of their own (platform- / specific), but the rest of
    the text does: there, "platform" and "specific" are words, and "platformspecific" isn't.
    """
    text = re.sub("\u00ad\n(\\S+) ?", r"\1\n", text).replace("\u00ad", "")
    words = {w.lower() for w in re.findall(r"[^\W\d_]+", text)}
    uncut = {w.lower() for w in re.findall(r"[^\W\d_]{3,}", SPLIT_WORD.sub(" ", text))}
    pairs = {p.lower() for p in re.findall(r"(?=\b([^\W\d_]+-[^\W\d_]+))", text)}

    def join(match: re.Match) -> str:
        dash, left, right, rest = match.groups()
        if not right[0].islower():
            return match[0]
        a, b = left.lower(), right.lower()
        pair = f"{a}-{b}"
        has_dash = a + b not in words and (pair in pairs or {a, b} <= uncut and not NO_HYPHEN.match(pair)
                                           or USUAL_HYPHEN.fullmatch(pair))
        keep = has_dash or dash or rest.startswith("-")  # state-of-the-art
        return f"{dash}{left}{'-' if keep else ''}{right}{rest}\n"

    return SPLIT_WORD.sub(join, text)


def find_scans(doc: pymupdf.Document) -> list[int]:
    return [number for number, page in enumerate(doc) if is_scan(page, page_text(page))]


def read_document(doc: pymupdf.Document, languages: tuple[str, ...] | None = None
                  ) -> tuple[str, list[tuple[int, pymupdf.Rect]], int]:
    """
    All the text, the pictures (page number and place), and how many scanned pages were not read.
    MARK shows where the pictures belong in the text.
    `languages` are those of scanned pages; None = ask when there are any.
    """
    several = languages is not None
    texts, blocks, scanned, places = [], [], [], {}
    addresses, links_alone = link_addresses.Addresses(), {}
    repeated = figures.repeated_images(doc)
    for number, page in enumerate(doc):
        addresses.find(page)
        if page.rotation:
            page.remove_rotation()  # only in memory, so that text and pictures have the same positions
        blocks.append(page_blocks(page))
        texts.append("".join(text for _, text in blocks[-1]).strip("\n"))
        if is_scan(page, texts[-1]):
            scanned.append(number)
        else:
            blocks[-1], links_alone[number] = addresses.put_in(page, blocks[-1])
        places[number] = [place for place, _ in figures.find_figures(page, ignore=repeated, frames=False)]
        if number % 20 == 19 or number + 1 == len(doc):
            print(f"\r  Page {number + 1}/{len(doc)}", end="", flush=True)
    print()
    read = {}
    if scanned:
        if not several:
            languages = scans.ask_language_for(len(scanned), len(doc))
        if languages and scans.prepare(languages):
            read = scans.read_pages(doc, scanned, languages, keep=not several)
    if not any(t.strip() for t in texts) and not any(t.strip() for t in read.values()):
        return "", [], len(scanned)
    pictures = []
    for number, page in enumerate(doc):
        whole = page.rect.get_area() * 0.8
        if number in read:
            places[number] = [p for p in places[number] if p.get_area() < whole]  # the page itself is text now
        elif number in scanned:
            places[number] = [page.rect]
        if number in read:
            blocks[number] = [(page.rect, read[number].strip("\n") + "\n")]
        if number in scanned:
            _, links_alone[number] = addresses.put_in(page, blocks[number], scanned=True)
        here = {f"\0{i}\0": place for i, place in enumerate(places[number], len(pictures))}
        pictures += [(number, place) for place in here.values()]
        texts[number] = text_with_marks(blocks[number], here | links_alone[number])
    text = join_split_words("\n\n".join(t for t in texts if t.strip()))
    return addresses.write(text), pictures, len(scanned) - len(read)


# ─── Pictures ────────────────────────────────────────────────────────────────

def save_pictures(doc: pymupdf.Document, pictures: list[tuple[int, pymupdf.Rect]], folder: str) -> list[str]:
    """Returns the file names: page 8.png, page 8 (2).png"""
    names, last, count = [], None, 0
    for number, place in pictures:
        count = count + 1 if number == last else 1
        data, ending = figures.picture_file(doc[number], place)
        names.append(f"page {number + 1}{f' ({count})' if count > 1 else ''}{ending}")
        with open(os.path.join(folder, names[-1]), "wb") as f:
            f.write(data)
        last = number
    return names


def about_pictures(pictures: list[tuple[int, pymupdf.Rect]]) -> str:
    pages = list(dict.fromkeys(str(number + 1) for number, _ in pictures))
    shown = ", ".join(pages[:10]) + (f" and {len(pages) - 10} more" if len(pages) > 10 else "")
    return f"{len(pictures)} picture{'s' * (len(pictures) > 1)} saved, on page{'s' * (len(pages) > 1)} {shown}"


# ─── Main flow ───────────────────────────────────────────────────────────────

def convert(doc: pymupdf.Document, out: str, languages: tuple[str, ...] | None = None) -> str:
    text, pictures, unread = read_document(doc, languages)
    if not text.strip():
        raise NothingToDo(f"No text was found, so nothing was saved{scans.not_read(unread)}.")
    about = f"{len(MARK.sub('', text).split()):,} words"
    if pictures:
        folder = os.path.splitext(out)[0] + "_pictures"
        os.mkdir(folder)
        names = save_pictures(doc, pictures, folder)
        text = MARK.sub(lambda mark: f"[Picture: {os.path.basename(folder)}/{names[int(mark[1])]}]", text)
        about += f"; {about_pictures(pictures)}"
    with open(out, "w", encoding="utf-8", errors="replace") as f:
        f.write(text + "\n")
    return about + scans.not_read(unread)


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
