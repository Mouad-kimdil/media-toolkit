#!/usr/bin/env python3
"""
Convert PDF to dark mode — Create a dark version of a PDF that is easy to read at night.

The pages are not turned into pictures. Each one gets a few colour layers on top, using the
PDF format's own blend modes, so text stays sharp and searchable, the file stays small and
even long books take seconds.
"""

import os
import sys
from dataclasses import dataclass

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pdf_files
import settings
from pdf_files import megabytes, pymupdf
from picture_menu import Picture, choose
from text_layer import add_resources
from ui import section

Color = tuple[float, float, float]  # red, green, blue from 0 to 1


@dataclass
class Style:
    name: str
    description: str
    background: Color
    text: Color


def _rgb(code: str) -> Color:
    return tuple(int(code[i:i + 2], 16) / 255 for i in (0, 2, 4))


STYLES = {
    "1": Style("Dark gray", "soft contrast, good for long reading (recommended)", _rgb("1e1e1e"), _rgb("dcdcdc")),
    "2": Style("Black", "pure black, saves battery on OLED screens", _rgb("000000"), _rgb("d0d0d0")),
    "3": Style("Warm", "brown and cream, the least blue light before sleep", _rgb("211b14"), _rgb("e6d5b0")),
    "4": Style("Night blue", "dark blue with cool white text", _rgb("0f1b2b"), _rgb("cfdcec")),
}

LAYERS = {"ToolkitDodge": "ColorDodge", "ToolkitInvert": "Difference", "ToolkitScale": "Multiply", "ToolkitLift": "Screen"}
WHITE = (1.0, 1.0, 1.0)


# ─── Looking at a page ───────────────────────────────────────────────────────

def _merge(rects: list[pymupdf.Rect]) -> list[pymupdf.Rect]:
    """Join pictures that touch, because one photo is often stored in several strips."""
    merged: list[pymupdf.Rect] = []
    for rect in rects:
        rect = pymupdf.Rect(rect)
        while True:
            touching = [m for m in merged if (m + (-2, -2, 2, 2)).intersects(rect)]
            if not touching:
                break
            for m in touching:
                merged.remove(m)
                rect |= m
        merged.append(rect)
    return merged


def _is_photo(gray: np.ndarray, fills_page: bool) -> bool:
    """Tell photos from scanned pages and diagrams, which are mostly paper."""
    if fills_page:  # a scan can be yellowish or have shadows
        return (gray > 140).mean() < 0.7
    paper = 200 + np.bincount(gray.ravel(), minlength=256)[200:].argmax()
    flat = (abs(gray.astype(int) - paper) <= 12).mean()
    return (gray > 170).mean() < 0.8 and flat < 0.5


def _ink(page: pymupdf.Page) -> float:
    """How dark the letters of a scanned page are: 0 is black, faded ink is higher."""
    area = page.rect
    middle = area + (area.width / 4, area.height / 4, -area.width / 4, -area.height / 4)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), clip=middle, colorspace=pymupdf.csGRAY, alpha=False)
    darkest = np.percentile(np.frombuffer(pix.samples, np.uint8), 1) / 255
    return min(float(darkest), 0.4) if darkest < 0.5 else 0.0  # otherwise there is too little text to tell


@dataclass
class Look:
    photos: list[pymupdf.Rect]  # these keep their own colours
    paper: Color = WHITE  # the paper and ink of a scanned page
    ink: float = 0.0
    already_dark: bool = False


def look_at(page: pymupdf.Page) -> Look:
    """Find out what is on an unrotated page."""
    look = Look([])
    zoom = min(1.0, 1500 / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csRGB, alpha=False)
    view = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3)
    gray = (view @ np.array([0.299, 0.587, 0.114], np.float32)).astype(np.uint8)
    outside_photos = np.ones(gray.shape, bool)
    images = [pymupdf.Rect(i["bbox"]) & page.rect for i in page.get_image_info()]
    for rect in _merge([r for r in images if not r.is_empty][:500]):
        if rect.width < 40 or rect.height < 40:
            continue  # icons and symbols
        shown = (rect * zoom).round() & pix.irect
        part = np.s_[shown.y0:shown.y1, shown.x0:shown.x1]
        if not gray[part].size:
            continue
        fills_page = rect.get_area() > 0.8 * page.rect.get_area()
        if _is_photo(gray[part], fills_page):
            look.photos.append(rect)
            outside_photos[part] = False
        elif fills_page:
            bright = view[part][gray[part] > 140]
            look.paper = tuple(max(0.5, float(c) / 255) for c in np.percentile(bright, 33, axis=0))
            look.ink = _ink(page)
    rest = gray[outside_photos]
    look.already_dark = bool(rest.size) and (rest < 90).mean() > 0.5
    return look


# ─── Changing a page ─────────────────────────────────────────────────────────

def _layers(area: pymupdf.Rect, photos: list[pymupdf.Rect], paper: Color, ink: float, style: Style) -> bytes:
    """PDF drawing commands that map white to the background and black to the text colour."""
    box = lambda r: f"{r.x0:.2f} {r.y0:.2f} {r.width:.2f} {r.height:.2f} re"
    fill = lambda state, color: f"/{state} gs {' '.join(f'{c:.4f}' for c in color)} rg {box(area)} f"
    commands = ["q"]
    if photos:  # paint everywhere except on the photos
        commands.append(" ".join([box(area), *map(box, photos), "W* n"]))
    if paper != WHITE:
        commands.append(fill("ToolkitDodge", tuple(1 - 0.97 * p for p in paper)))
    commands.append(fill("ToolkitInvert", WHITE))
    if ink:  # make faded letters as bright as printed ones
        commands.append(fill("ToolkitDodge", (ink, ink, ink)))
    commands += [
        fill("ToolkitScale", tuple((t - b) / (1 - b) for t, b in zip(style.text, style.background))),
        fill("ToolkitLift", style.background),
        "Q",
    ]
    return "\n".join(commands).encode()


class DarkMaker:
    """Applies a style to the pages of one document. Identical layers are stored once."""

    def __init__(self, doc: pymupdf.Document, style: Style):
        self.doc, self.style = doc, style
        self.streams: dict[bytes, int] = {}
        self.states = {name: self._object(f"<</Type/ExtGState/BM/{mode}/ca 1/CA 1>>") for name, mode in LAYERS.items()}

    def _object(self, source: str) -> int:
        xref = self.doc.get_new_xref()
        self.doc.update_object(xref, source)
        return xref

    def _stream(self, data: bytes) -> int:
        if data not in self.streams:
            self.streams[data] = self._object("<<>>")
            self.doc.update_stream(self.streams[data], data)
        return self.streams[data]

    def darken(self, page: pymupdf.Page) -> None:
        rotation = page.rotation
        page.set_rotation(0)  # so that all positions below are simple
        look = look_at(page)
        if not look.already_dark:
            self._cover(page, look)
        page.set_rotation(rotation)

    def _cover(self, page: pymupdf.Page, look: Look) -> None:
        area = pymupdf.Rect(page.mediabox)
        # PDF coordinates start at the bottom, the ones above at the top left of the visible part
        left, top = max(area.x0, page.cropbox.x0), min(area.y1, area.y1 - page.cropbox.y0)
        photos = [pymupdf.Rect(left + r.x0, top - r.y1, left + r.x1, top - r.y0) for r in look.photos]
        page.wrap_contents()
        sheet = f"q 1 1 1 rg {area.x0:.2f} {area.y0:.2f} {area.width:.2f} {area.height:.2f} re f Q\n"
        contents = [self._stream(sheet.encode()), *page.get_contents(),
                    self._stream(b"\n" + _layers(area, photos, look.paper, look.ink, self.style))]
        self.doc.xref_set_key(page.xref, "Contents", "[" + " ".join(f"{x} 0 R" for x in contents) + "]")
        self.doc.xref_set_key(page.xref, "Group", "<</S/Transparency/CS/DeviceRGB/I true>>")
        add_resources(self.doc, page, "ExtGState", self.states)


def convert_pdf_to_dark_mode(doc: pymupdf.Document, output_path: str, style: Style) -> str:
    maker, total = DarkMaker(doc, style), len(doc)
    for number, page in enumerate(doc, 1):
        maker.darken(page)
        if number % 10 == 0 or number == total:
            print(f"\r  Page {number}/{total}", end="", flush=True)
    print()
    doc.save(output_path, garbage=1, deflate=True)
    return megabytes(output_path)


# ─── Preview ─────────────────────────────────────────────────────────────────

def sample_page(doc: pymupdf.Document) -> int:
    """A typical page: the fullest one out of a few spread over the document."""
    step = max(1, len(doc) // 12)
    pages = list(range(0, len(doc), step))
    return max(pages, key=lambda n: (len(doc[n].get_text()) + 500 * bool(doc[n].get_images()), n > 0))


def make_previews(doc: pymupdf.Document) -> list[Picture]:
    """One page of the document in every style."""
    pictures = []
    number = sample_page(doc)
    zoom = 900 / max(1, doc[number].rect.width)
    for key, style in STYLES.items():
        with pymupdf.open() as single:
            single.insert_pdf(doc, from_page=number, to_page=number)
            DarkMaker(single, style).darken(single[0])
            with pymupdf.open("pdf", single.tobytes()) as dark:
                pix = dark[0].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        pictures.append(Picture(key, style.name, style.description, pix.tobytes("png")))
    return pictures


def pick_style(doc: pymupdf.Document) -> Style:
    section("Choose a look")
    print("  Preparing a page of your PDF in each look…")
    choice = choose("Click the look you want", os.path.basename(doc.name), make_previews(doc),
                    last=settings.get("dark_style"))
    settings.put("dark_style", choice)
    return STYLES[choice]


# ─── Main flow ───────────────────────────────────────────────────────────────

def setup(first: pymupdf.Document, many: bool) -> pdf_files.Convert:
    style = pick_style(first)
    print("\n  Converting…")
    return lambda doc, out: convert_pdf_to_dark_mode(doc, out, style)


def main() -> None:
    pdf_files.run("Convert PDF to dark mode", "Photos keep their colours. Text, diagrams and scanned pages turn dark.",
                  "_dark.pdf", setup)


if __name__ == "__main__":
    main()
