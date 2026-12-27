#!/usr/bin/env python3
"""
Convert PDF to EPUB — a book whose text gets bigger or smaller to fit any screen.

A PDF only knows where letters are. Here the lines are joined to paragraphs, headings are
recognised by their size, page numbers and running titles are left out, and figures are kept
as pictures. Scanned pages are read with text recognition.
"""

import os
import re
import sys
from collections import Counter
from dataclasses import dataclass, field

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pdf_files
import right_to_left
import scans
from epub import STYLES, Book, Chapter, Part
from pdf_files import NothingToDo, megabytes, pymupdf
from pdf_to_text import CONTROL, find_scans, join_split_words
from right_to_left import HAS_RTL

PAGE_NUMBER = re.compile(r"\W*(?:page\s*)?(?:\d{1,4}|[ivxlc]{1,7}|[٠-٩]{1,4})\W*(?:(?:of|/)\s*\d+)?\W*", re.I)
STARTS_ITEM = re.compile(r"(?:[•●▪■◦‣∙*–—-]|\(?\d{1,3}[.)]|\(?[a-z][.)])\s")
ENDS = tuple(".!?:;…。؟؛»”\"")
LEADERS = re.compile(r"(?:\. ?){5,}\s*\w*$")  # Introduction . . . . . . 12
CAPTION = re.compile(r"\W*(?:figure|fig\.?|diagram|الشكل|شكل)\s*[\d٠-٩]", re.I)
OURS = re.compile("[\ue000-\ue0ff]")  # used here as marks, but some fonts store symbols there
BREAK = "\n\ue0ff\n"
MAX_PAGES = 25  # in one file, when no chapters are known


@dataclass
class Line:
    text: str  # with the marks of epub.STYLES inside
    place: pymupdf.Rect
    size: float
    mono: bool = False

    @property
    def plain(self) -> str:
        return OURS.sub("", self.text)


@dataclass
class Page:
    number: int
    rect: pymupdf.Rect
    blocks: list[list[Line]] = field(default_factory=list)
    figures: list[pymupdf.Rect] = field(default_factory=list)
    drawn: list[bool] = field(default_factory=list)  # is the figure a drawing (True) or a photo?


# ─── Reading a page ──────────────────────────────────────────────────────────

def _clean(text: str) -> str:
    return OURS.sub("", CONTROL.sub("", text))


def _styled(spans: list[dict]) -> str:
    """The text of a line, with marks for bold, italic, raised and typewriter letters."""
    parts: list[tuple[tuple[str, ...], str]] = []
    mono = _all_mono(spans)
    for span in spans:
        flags, text = span["flags"], _clean(span["text"])
        style = tuple(name for name, on in (("b", flags & 16), ("i", flags & 2), ("sup", flags & 1),
                                            ("code", flags & 8 and not mono)) if on and text.strip())
        if parts and (parts[-1][0] == style or not text.strip()):
            parts[-1] = (parts[-1][0], parts[-1][1] + text)
        else:
            parts.append((style, text))
    result = ""
    for style, text in parts:
        inner = text.strip()
        start, end = text[:len(text) - len(text.lstrip())], text[len(text.rstrip()):] if inner else ""
        marks = [STYLES[s] for s in style] if inner else []
        result += start + "".join(m[0] for m in marks) + inner + "".join(m[1] for m in reversed(marks)) + end
    return result


def _all_mono(spans: list[dict]) -> bool:
    return all(s["flags"] & 8 for s in spans if s["text"].strip())


def text_blocks(page: pymupdf.Page) -> list[list[Line]]:
    flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES & ~pymupdf.TEXT_PRESERVE_LIGATURES
    blocks = [b["lines"] for b in page.get_text("dict", flags=flags)["blocks"]]
    if any(HAS_RTL.search(s["text"]) for lines in blocks for line in lines for s in line["spans"]):
        return [[Line(_clean(text), place, size) for text, place, size in lines]
                for lines in right_to_left.read_blocks(page)]
    result = []
    for lines in blocks:
        rows: list[Line] = []
        for line in lines:
            spans = [s for s in line["spans"] if s["text"]]
            if line["dir"][0] < 0.99 or not any(s["text"].strip() for s in spans):
                continue  # turned text, such as a stamp in the margin
            sizes = Counter()
            for s in spans:
                sizes[round(s["size"], 1)] += len(s["text"].strip())
            new = Line(_styled(spans), pymupdf.Rect(line["bbox"]), sizes.most_common(1)[0][0], _all_mono(spans))
            last = rows[-1] if rows else None
            if last and min(last.place.y1, new.place.y1) - max(last.place.y0, new.place.y0) > 0.6 * min(
                    last.place.height, new.place.height):  # pieces of the same line
                gap = " " * max(1, round((new.place.x0 - last.place.x1) / (0.6 * new.size))) if new.mono else " "
                last.text, last.place = last.text.rstrip() + gap + new.text.lstrip(), last.place | new.place
                last.mono = last.mono and new.mono
            else:
                rows.append(new)
        if rows:
            result.append(rows)
    return result


def find_figures(page: pymupdf.Page, lines: list[Line]) -> list[tuple[pymupdf.Rect, bool]]:
    """Places of the photos and drawings, and whether each is a drawing."""
    whole, found = page.rect, []
    letters = sum(len(line.plain) for line in lines)
    captions = [line.place for line in lines if CAPTION.match(line.plain)]
    for info in page.get_image_info():
        place = pymupdf.Rect(info["bbox"]) & whole
        if place.is_empty or place.width < 30 or place.height < 30 or place.get_area() < whole.get_area() / 100:
            continue
        if place.get_area() < 0.8 * whole.get_area() or letters < 50:  # otherwise it is the background
            found.append((place, False))
    drawings = page.get_drawings() if len(page.get_bboxlog()) < 20000 else []
    if len(drawings) > 3:
        clusters = [place & whole for place in page.cluster_drawings(drawings=drawings)]
        for place in clusters:
            paths = sum(place.contains(d["rect"]) for d in drawings)
            if place.get_area() > 0.8 * whole.get_area():
                continue
            caption = next((c for c in captions if -5 < c.y0 - place.y1 < 40 and c.x0 < place.x1 and c.x1 > place.x0), None)
            if caption and place.width > 15 and place.height > 10:
                for other in sorted(clusters, key=lambda c: -c.y1):  # boxes stacked above each other
                    if other.x0 < place.x1 and other.x1 > place.x0 and other.height > 5 and 0 <= place.y0 - other.y1 < 20:
                        place = place | other
                for line in lines:  # its labels
                    if place.y0 - 5 < line.place.y0 and line.place.y1 < caption.y0 + 5 and len(line.plain) < 25:
                        place = place | line.place
                found.append((place, True))
            elif place.width > 60 and place.height > 30 and paths > 3:
                found.append((place, True))
    merged: list[tuple[pymupdf.Rect, bool]] = []
    for place, drawn in found:
        for other in [m for m in merged if m[0].intersects(place)]:
            merged.remove(other)
            place, drawn = place | other[0], drawn and other[1]
        merged.append((place, drawn))
    return merged


def read_page(page: pymupdf.Page) -> Page:
    result = Page(page.number, page.rect, text_blocks(page))
    # Giant letters that stick out of the page are decoration.
    result.blocks = [[line for line in block if (line.place & page.rect).get_area() > 0.7 * line.place.get_area()
                      or line.size < 60] for block in result.blocks]
    lines = [line for block in result.blocks for line in block]
    for place, drawn in find_figures(page, lines):
        inside = [line for line in lines if place.contains((line.place.tl + line.place.br) / 2)]
        if sum(len(line.plain) > 30 for line in inside) > 2:  # sentences in a frame or on a photo, so not just labels
            if drawn or place.get_area() > 0.4 * page.rect.get_area():
                continue
            inside = []
        for line in inside:  # labels that stick out a little
            place = place | line.place
        result.figures.append((place + (-3, -3, 3, 3)) & page.rect)
        result.drawn.append(drawn)
        result.blocks = [[line for line in block if line not in inside] for block in result.blocks]
    result.blocks = [block for block in result.blocks if block]
    return result


def scanned_page(page: pymupdf.Page, paragraphs: list) -> Page:
    blocks = []
    for lines in paragraphs:
        block = []
        for words in lines:
            place = pymupdf.Rect(words[0][1:])
            for word in words[1:]:
                place |= word[1:]
            block.append(Line(_clean(" ".join(w[0] for w in words)), place, 0))
        blocks.append(block)
    return Page(page.number, page.rect, blocks)


# ─── From lines to a book ────────────────────────────────────────────────────

def _edges(page: Page) -> list[tuple[Line, float]]:
    """The first and last lines of a page, with the distance to the text next to them."""
    lines = sorted((line for block in page.blocks for line in block), key=lambda line: line.place.y0)
    found = []
    for near, order in ((page.rect.height * 0.13, lines), (page.rect.height * 0.87, lines[::-1])):
        for line in order:
            top = near < page.rect.height / 2
            if line.place.y0 > near if top else line.place.y1 < near:
                break
            others = [o.place for o in lines if (o.place.y0 >= line.place.y1 - 1 if top else o.place.y1 <= line.place.y0 + 1)]
            gap = min((o.y0 - line.place.y1 if top else line.place.y0 - o.y1 for o in others), default=99)
            found.append((line, gap))
    return found


def drop_running_titles(pages: list[Page], body: float) -> None:
    """Remove page numbers, and the titles repeated at the top or bottom of the pages."""
    same = Counter(line.plain.strip() for page in pages for line, _ in _edges(page))
    edges = [(page, line, gap) for page in pages for line, gap in _edges(page)]
    heights = Counter(round(line.place.y0 / 3) for _, line, _ in edges)
    texts = Counter(re.sub(r"\d+", "#", line.plain).strip().lower() for _, line, _ in edges)
    for page, line, gap in edges:
        same_height = sum(heights[round(line.place.y0 / 3) + k] for k in (-1, 0, 1))
        repeated = texts[re.sub(r"\d+", "#", line.plain).strip().lower()] >= 3
        usual_place = same_height >= max(3, len(pages) / 4) and gap > 0.5 * line.place.height
        if line.size > 1.12 * body and same[line.plain.strip()] < 3:
            continue  # a heading
        if PAGE_NUMBER.fullmatch(line.plain.strip()) or repeated or usual_place:
            page.blocks = [[other for other in block if other is not line] for block in page.blocks]
    for page in pages:
        page.blocks = [block for block in page.blocks if block]


def _starts_paragraph(line: Line, last: Line, block: list[Line], rtl: bool) -> bool:
    if line.size and abs(line.size - last.size) > 0.15 * last.size or line.mono != last.mono:
        return True
    if STARTS_ITEM.match(line.plain):
        return True
    left, right = min(li.place.x0 for li in block), max(li.place.x1 for li in block)
    start = (right - line.place.x1) if rtl else (line.place.x0 - left)
    last_start = (right - last.place.x1) if rtl else (last.place.x0 - left)
    left_free = (last.place.x0 - left) if rtl else (right - last.place.x1)
    height = last.place.height
    if line.place.y0 - last.place.y1 > 0.9 * height:
        return True
    ended = last.plain.rstrip().endswith(ENDS)
    return ended and (left_free > 0.15 * (right - left) or start - last_start > 0.6 * height)


def body_size(pages: list[Page]) -> float:
    sizes = Counter()
    for page in pages:
        for block in page.blocks:
            for line in block:
                sizes[line.size] += len(line.plain) * (not line.mono)
    return sizes.most_common(1)[0][0] if sizes else 0


def _code(lines: list[Line]) -> str:
    """Lines of a program, with their indents."""
    left = min(line.place.x0 for line in lines)
    letter = max(0.1, min((line.place.width / max(1, len(line.plain.rstrip())) for line in lines), default=5))
    result, last = [], None
    for line in lines:
        if last and line.place.y0 - last.place.y1 > 0.9 * line.place.height:
            result.append("")
        result.append(" " * round((line.place.x0 - left) / letter) + line.plain.strip())
        last = line
    return "\n".join(result)


def page_parts(page: Page, body: float) -> list[Part]:
    """The paragraphs, headings, programs and figures of a page, in reading order."""
    parts: list[tuple[pymupdf.Rect, Part]] = []
    for block in page.blocks:
        rtl = sum(len(HAS_RTL.findall(line.text)) for line in block) > sum(len(line.plain) for line in block) / 4
        groups: list[list[Line]] = []
        for line in block:
            if not groups or _starts_paragraph(line, groups[-1][-1], block, rtl):
                groups.append([])
            groups[-1].append(line)
        for lines in groups:
            place = pymupdf.Rect(lines[0].place)
            for line in lines:
                place |= line.place
            size, text = lines[0].size, "\n".join(line.text.strip() for line in lines)
            if all(line.mono for line in lines):
                if parts and parts[-1][1].kind == "pre" and place.y0 - parts[-1][0].y1 < 1.5 * lines[0].place.height:
                    before = parts.pop()
                    lines, place = before[1].lines + lines, before[0] | place
                parts.append((place, Part("pre", _code(lines), page.number, lines=lines)))
            elif size > 1.12 * body > 0 and len(text) < 200 and re.search(r"[^\W_]", text):
                over = parts[-1] if parts else None
                if over and over[1].kind == "h" and abs(over[1].size - size) < 0.5 and place.y0 - over[0].y1 < 0.7 * size \
                        and len(over[1].text) + len(text) < 200:  # a heading on two lines
                    text, place = f"{over[1].text}\n{text}", place | over[0]
                    parts.pop()
                parts.append((place, Part("h", text, page.number, rtl, size=size)))
            elif len(text) > 1 or text.isalnum():
                parts.append((place, Part("p", text, page.number, rtl, full=_is_full(lines[-1], page, rtl))))
    for place, drawn in sorted(zip(page.figures, page.drawn), key=lambda f: f[0].y0):
        below = [i for i, (other, _) in enumerate(parts)
                 if other.y0 >= place.y1 - 5 and min(other.x1, place.x1) > max(other.x0, place.x0)]
        parts.insert(below[0] if below else len(parts), (place, Part("img", "", page.number, figure=(place, drawn))))
    return [part for _, part in parts]


def _is_full(line: Line, page: Page, rtl: bool) -> bool:
    """Does the line reach the end of the column, so that the text may go on elsewhere?"""
    middle = (line.place.x0 + line.place.x1) / 2
    column = [li.place for block in page.blocks for li in block if li.place.x0 < middle < li.place.x1]
    left, right = min(p.x0 for p in column), max(p.x1 for p in column)
    free = line.place.x0 - left if rtl else right - line.place.x1
    return len(column) > 1 and free < 0.06 * (right - left)


def join_pages(parts: list[Part]) -> list[Part]:
    """Put paragraphs back together that go on in the next column or on the next page."""
    result: list[Part] = []
    for part in parts:
        text = next((p for p in reversed(result[-3:]) if p.kind != "img"), None)  # a figure may be in between
        if part.kind == "p" and text and text.kind == "p" and text.rtl == part.rtl and not STARTS_ITEM.match(part.text):
            plain = OURS.sub("", text.text).rstrip()
            goes_on = re.match("[\ue000-\ue0ff]*[a-zà-ÿ]", part.text) or part.rtl
            cut = plain.endswith(("-", "\u00ad")) and not part.rtl
            if (text.full or cut) and not plain.endswith(ENDS) and goes_on:
                text.text, text.full = f"{text.text}\n{part.text}", part.full
                continue
        result.append(part)
    texts = [p for p in result if p.kind in "ph"]
    joined = join_split_words(BREAK.join(p.text.rstrip("\u00ad") for p in texts)).split(BREAK)
    for part, text in zip(texts, joined):
        part.text = re.sub(r"\s+", " ", text).strip()
    return result


# ─── Chapters ────────────────────────────────────────────────────────────────

def _key(text: str) -> str:
    return re.sub(r"[\W\d_\ue000-\ue0ff]+", "", text.lower())


def mark_outline(parts: list[Part], outline: list[list]) -> None:
    """Make headings of the places in the book's own table of contents."""
    first_on: dict[int, int] = {}
    for i, part in enumerate(parts):
        first_on.setdefault(part.page, i)
    for level, title, number, *_ in outline:
        page = number - 1
        if not _key(title) and not title.strip() or page < 0:
            continue
        here = [i for i, p in enumerate(parts) if p.page == page and p.kind in ("h", "p") and not p.title]
        match = next((i for i in here if _key(title) and _key(parts[i].text).endswith(_key(title))
                      and len(parts[i].text) < len(title) + 40), None)
        if match is None:  # not found in the text: the top of the page
            later = [i for n, i in first_on.items() if n >= page]
            match = min(later, default=None)
            if match is None or parts[match].title:
                continue
        else:
            parts[match].kind = "h"
        parts[match].title, parts[match].level = title.strip(), level


def mark_headings(parts: list[Part]) -> None:
    """Without a table of contents: the biggest headings that come back are the chapters."""
    sizes = Counter(round(p.size, 0) for p in parts if p.kind == "h")
    levels = [size for size, count in sorted(sizes.items(), reverse=True) if count > 1][:3] or sorted(sizes, reverse=True)[:1]
    for part in parts:
        if part.kind == "h":
            part.level = next((i for i, size in enumerate(levels, 1) if round(part.size, 0) >= size), len(levels) + 1)
            if part.level <= 2:
                part.title = OURS.sub("", part.text)


def split_chapters(parts: list[Part]) -> list[Chapter]:
    titled = Counter(p.level for p in parts if p.title)
    split = 1 if titled[1] > 2 or not titled[2] else 2  # a single level 1 is the title of the book
    chapters: list[Chapter] = []
    for part in parts:
        new = part.title and part.level <= split
        long = not titled and chapters and part.page - chapters[-1].parts[0].page >= MAX_PAGES
        if not chapters or new or long:
            if new and chapters and all(p.kind == "h" for p in chapters[-1].parts):
                chapters[-1].parts.append(part)  # "Part one" directly followed by "Chapter 1"
                continue
            chapters.append(Chapter([]))
        chapters[-1].parts.append(part)
    return chapters


# ─── Converting ──────────────────────────────────────────────────────────────

def is_contents_page(page: Page) -> bool:
    """A printed table of contents. Its page numbers mean nothing in an EPUB, which has its own."""
    lines = [line for block in page.blocks for line in block]
    return len(lines) > 5 and sum(bool(LEADERS.search(line.plain)) for line in lines) > 0.4 * len(lines)


def book_title(doc: pymupdf.Document) -> str:
    title = (doc.metadata or {}).get("title") or ""
    junk = not re.search(r"[^\W\d_]{2}", title) or re.search(r"untitled|^microsoft|\.(docx?|pdf|indd|tex|dvi)$", title, re.I)
    return os.path.splitext(os.path.basename(doc.name or "Book"))[0] if junk else title.strip()


def convert(doc: pymupdf.Document, out: str, languages: tuple[str, ...] | None = None) -> str:
    """`languages` are those of scanned pages; None = ask when there are any."""
    several = languages is not None
    scanned = find_scans(doc)
    if scanned and not several:
        languages = scans.ask_language_for(len(scanned), len(doc))
    read = {}
    if scanned and languages and scans.prepare(languages):
        read = scans.read_pages(doc, scanned, languages, scans.read_paragraphs, keep=not several)
    pages = []
    for page in doc:
        if page.rotation:
            page.remove_rotation()  # only in memory, so that all positions below are simple
        if read.get(page.number):
            pages.append(scanned_page(page, read[page.number]))
        else:
            pages.append(read_page(page))
        if page.number % 10 == 9 or page.number + 1 == len(doc):
            print(f"\r  Page {page.number + 1}/{len(doc)}", end="", flush=True)
    print()
    body = body_size(pages)
    drop_running_titles(pages, body)
    parts = join_pages([part for page in pages if not is_contents_page(page) for part in page_parts(page, body)])
    if not any(part.text for part in parts):
        raise NothingToDo("No text was found, so nothing was saved.")
    outline = doc.get_toc()
    if outline:
        mark_outline(parts, outline)
    if not any(part.title for part in parts):
        mark_headings(parts)
    with Book(out, book_title(doc), (doc.metadata or {}).get("author") or "") as book:
        cover = doc[0].get_pixmap(matrix=pymupdf.Matrix(1, 1) * (1000 / max(1, doc[0].rect.height)), alpha=False)
        book.add_cover(cover.tobytes("jpeg", jpg_quality=85))
        for part in parts:
            if part.kind == "img":
                place, drawn = part.figure
                picture = doc[part.page].get_pixmap(clip=place, dpi=170, alpha=False)
                part.text = book.add_picture(picture.tobytes("png") if drawn else picture.tobytes("jpeg", jpg_quality=82),
                                             "png" if drawn else "jpg")
        chapters = split_chapters(parts)
        book.finish(chapters)
    words = sum(len(part.text.split()) for part in parts if part.kind != "img")
    figures = sum(part.kind == "img" for part in parts)
    return (f"{megabytes(out)}, {len(chapters)} chapter{'s' * (len(chapters) != 1)}, {words:,} words"
            + (f", {figures} picture{'s' * (figures != 1)}" if figures else ""))


def setup(first: pymupdf.Document, many: bool) -> pdf_files.Convert:
    if not many:
        return convert
    print("  Some of them may be scanned books.")
    languages = scans.ask_language()
    return lambda doc, out: convert(doc, out, languages)


def main() -> None:
    pdf_files.run("Convert PDF to EPUB", "Makes a book for your phone or e-reader, with text that fits the screen.", ".epub", setup)


if __name__ == "__main__":
    main()
