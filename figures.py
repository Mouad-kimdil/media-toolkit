"""Finds the photos and drawings on the pages of a PDF, and makes picture files of them."""

import html
import re
from typing import NamedTuple

import pymupdf

CAPTION = re.compile(r"\W*(?:figure|fig\.?|diagram|الشكل|شكل)\s*[\d٠-٩]", re.I)
XML_LINE = re.compile(r'<line bbox="([^"]*)"(.*?)</line>', re.S)
XML_LETTER = re.compile(r'<char c="([^"]*)"')


class Line(NamedTuple):
    plain: str
    place: pymupdf.Rect


def text_lines(page: pymupdf.Page) -> list[Line]:
    # The same as page.get_text("dict"), but three times as fast.
    xml = page.get_textpage(flags=pymupdf.TEXTFLAGS_TEXT).extractXML()
    return [Line(html.unescape("".join(XML_LETTER.findall(letters))).strip(), pymupdf.Rect(*map(float, place.split())))
            for place, letters in XML_LINE.findall(xml)]


def lines_inside(place: pymupdf.Rect, lines: list) -> list:
    return [line for line in lines if place.contains((line.place.tl + line.place.br) / 2)]


def has_sentences(lines: list) -> bool:
    return sum(len(line.plain) > 30 for line in lines) > 2


def image_key(info: dict) -> tuple:
    return info["width"], info["height"], info["size"], *(round(v) for v in info["bbox"])


def repeated_images(doc: pymupdf.Document) -> set[tuple]:
    """Images at the same place of many pages: backgrounds and logos."""
    on_pages: dict[tuple, list[int]] = {}
    for page in doc:
        for key in {image_key(info) for info in page.get_image_info()}:
            on_pages.setdefault(key, []).append(page.number)
    repeated = {key: pages for key, pages in on_pages.items() if len(pages) > max(2, len(doc) / 10)}
    looks: dict[tuple, set[bytes]] = {key: set() for key in repeated}
    # Different pictures can have the same size and place, as in slides, so compare a few of them.
    for number in {pages[i] for pages in repeated.values() for i in (0, len(pages) // 2, -1)}:
        for info in doc[number].get_image_info(hashes=True):
            if (key := image_key(info)) in looks:
                looks[key].add(info["digest"])
    return {key for key, different in looks.items() if len(different) == 1}


def _reaches_across(edges: list[tuple[float, float, float]], y: float, place: pymupdf.Rect) -> bool:
    """Do the horizontal edges (left, right, height on the page) at `y` go from one side of the place to the other?"""
    covered, end = 0.0, place.x0
    for left, right, _ in sorted(e for e in edges if abs(e[2] - y) < 3):
        covered += max(0, right - max(left, end))
        end = max(end, right)
    return covered > 0.9 * place.width


def is_frame(drawings: list[dict], place: pymupdf.Rect) -> bool:
    """A box or table around text, and not a diagram or chart: its lines are straight, and it is closed above and below."""
    edges, boxes, other = [], [], pymupdf.Rect()
    for drawing in drawings:
        if not place.contains(drawing["rect"]):
            continue
        for kind, *points in drawing["items"]:
            if kind == "re":
                box = pymupdf.Rect(points[0])
                boxes.append(box)
                edges += [(box.x0, box.x1, box.y0), (box.x0, box.x1, box.y1)]
            elif kind == "l" and abs(points[0].y - points[1].y) < 1:
                edges.append((min(points[0].x, points[1].x), max(points[0].x, points[1].x), points[0].y))
            elif kind != "l" or abs(points[0].x - points[1].x) >= 1:
                other |= drawing["rect"]
    icon = min(other.width, other.height) > 15 and max(other.width, other.height) <= 60
    if not other.is_empty and not icon:  # arrows, or more than an icon
        return False
    heights: dict[int, set[int]] = {}
    for box in boxes:
        heights.setdefault(round(box.y1), set()).add(round(box.height))
    if any(len(different) > 2 for different in heights.values()):  # the bars of a chart
        return False
    return _reaches_across(edges, place.y0, place) and _reaches_across(edges, place.y1, place)


def find_figures(page: pymupdf.Page, lines: list | None = None, ignore: set[tuple] = frozenset(),
                 frames: bool = True) -> list[tuple[pymupdf.Rect, bool]]:
    """
    Places of the photos and drawings, and whether each is a drawing. `lines` are those of the page, with
    `plain` and `place` (None = read them when needed). Frames around sentences are left out, and so are the
    images in `ignore`. Without `frames`, small tables and boxes with a few words are left out too.
    """
    whole = page.rect
    images, found = [], []
    for info in page.get_image_info():
        place = pymupdf.Rect(info["bbox"]) & whole
        if place.is_empty or place.width < 30 or place.height < 30 or place.get_area() < whole.get_area() / 100:
            continue
        if not ignore or image_key(info) not in ignore:
            images.append(place)
    drawings = page.get_drawings() if len(page.get_bboxlog()) < 20000 else []
    clusters = [place & whole for place in page.cluster_drawings(drawings=drawings)] if len(drawings) > 3 else []
    if not images and not any(place.width > 15 and place.height > 10 for place in clusters):
        return []
    if lines is None:
        lines = text_lines(page)
    letters = sum(len(line.plain) for line in lines)
    captions = [line.place for line in lines if CAPTION.match(line.plain)]
    for place in images:
        if place.get_area() < 0.8 * whole.get_area() or letters < 50:  # otherwise it is the background
            found.append((place, False))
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
        elif place.width > 60 and place.height > 30 and paths > 3 and (
                frames or not lines_inside(place, lines) or not is_frame(drawings, place)):
            found.append((place, True))
    merged: list[tuple[pymupdf.Rect, bool]] = []
    for place, drawn in found:
        for other in [m for m in merged if m[0].intersects(place)]:
            merged.remove(other)
            place, drawn = place | other[0], drawn and other[1]
        merged.append((place, drawn))
    return [(place, drawn) for place, drawn in merged
            if not (has_sentences(lines_inside(place, lines)) and (drawn or place.get_area() > 0.4 * whole.get_area()))]


def picture_file(page: pymupdf.Page, place: pymupdf.Rect) -> tuple[bytes, str]:
    """The picture as it looks on the page, and its ending. Drawings are smaller as PNG, photos as JPEG."""
    sharp = max((info["width"] / max(1, pymupdf.Rect(info["bbox"]).width) * 72 for info in page.get_image_info()
                 if pymupdf.Rect(info["bbox"]).intersects(place)), default=0)
    picture = page.get_pixmap(clip=place, dpi=round(min(300, max(170, sharp))), alpha=False)
    png, jpg = picture.tobytes("png"), picture.tobytes("jpeg", jpg_quality=90)
    return (png, ".png") if len(png) < 1.5 * len(jpg) else (jpg, ".jpg")
