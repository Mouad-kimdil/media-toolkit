"""Adds invisible text to pages that are only pictures, so that they can be searched and copied."""

import os
import re
import unicodedata

import pymupdf

from right_to_left import HAS_RTL

FONT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "invisible.ttf")  # the one Tesseract uses
FONT_NAME = "ToolkitInvisible"
TO_UNICODE = b"""/CIDInit /ProcSet findresource begin 12 dict begin begincmap
/CIDSystemInfo <</Registry(Adobe)/Ordering(UCS)/Supplement 0>> def
/CMapName /Adobe-Identity-UCS def /CMapType 2 def
1 begincodespacerange <0000> <FFFF> endcodespacerange
1 beginbfrange <0000> <FFFF> <0000> endbfrange
endcmap CMapName currentdict /CMap defineresource pop end end"""

Word = tuple[str, float, float, float, float]  # text, x0, y0, x1, y1 on the page as it is shown


def as_drawn(word: str) -> str:
    """The letters from left to right. PDF readers expect Arabic words to be stored like that."""
    if not HAS_RTL.search(word):
        return word
    groups = re.findall(r"\d+(?:[.,:/]\d+)*|[A-Za-z]+|.", word)  # numbers and latin letters keep their order
    drawn: list[str] = []
    for group in groups:
        if drawn and unicodedata.category(group[0]) == "Mn":
            drawn[-1] += group  # accents stay behind their letter
        else:
            drawn.append(group)
    return "".join(reversed(drawn)).translate(str.maketrans("()[]{}<>«»", ")(][}{><»«"))


class TextLayer:
    """One invisible font per document, used by all its pages."""

    def __init__(self, doc: pymupdf.Document):
        self.doc = doc
        with open(FONT_FILE, "rb") as f:
            program = self._stream(f.read())
        glyphs = self._stream(b"\x00\x01" * 65536)  # every letter uses the same empty shape
        descriptor = self._object(
            f"<</Type/FontDescriptor/FontName/{FONT_NAME}/Flags 5/FontBBox[0 0 500 1000]/ItalicAngle 0"
            f"/Ascent 1000/Descent -1/CapHeight 1000/StemV 80/FontFile2 {program} 0 R>>")
        letters = self._object(
            f"<</Type/Font/Subtype/CIDFontType2/BaseFont/{FONT_NAME}/CIDToGIDMap {glyphs} 0 R/DW 500"
            f"/CIDSystemInfo<</Registry(Adobe)/Ordering(Identity)/Supplement 0>>/FontDescriptor {descriptor} 0 R>>")
        self.font = self._object(
            f"<</Type/Font/Subtype/Type0/BaseFont/{FONT_NAME}/Encoding/Identity-H"
            f"/DescendantFonts[{letters} 0 R]/ToUnicode {self._stream(TO_UNICODE)} 0 R>>")

    def _object(self, source: str) -> int:
        xref = self.doc.get_new_xref()
        self.doc.update_object(xref, source)
        return xref

    def _stream(self, data: bytes) -> int:
        xref = self._object("<<>>")
        self.doc.update_stream(xref, data)
        return xref

    def add(self, page: pymupdf.Page, lines: list[list[Word]]) -> None:
        """Put the words exactly over their pictures. The words of a line are given in any order."""
        turn = page.derotation_matrix
        box = page.mediabox
        left, top = max(box.x0, page.cropbox.x0), min(box.y1, box.y1 - page.cropbox.y0)

        def to_pdf(x: float, y: float) -> tuple[float, float]:
            point = pymupdf.Point(x, y) * turn
            return left + point.x, top - point.y

        (ox, oy), (rx, ry), (dx, dy) = to_pdf(0, 0), to_pdf(1, 0), to_pdf(0, 1)
        right, up = (rx - ox, ry - oy), (ox - dx, oy - dy)
        commands = ["q BT 3 Tr"]  # 3 = invisible
        for line in lines:
            if not line:
                continue
            bottom, size = max(w[4] for w in line), max(1.0, max(w[4] for w in line) - min(w[2] for w in line))
            line = sorted(line, key=lambda w: w[1])
            for i, (text, x0, _, x1, _) in enumerate(line):
                text = as_drawn(text)
                if i + 1 < len(line):  # the space reaches to the next word
                    text, x1 = text + " ", max(x1, line[i + 1][1])
                codes = text.encode("utf-16-be")
                stretch = 100 * (x1 - x0) / (len(codes) / 2 * 0.5 * size)
                x, y = to_pdf(x0, bottom)
                commands.append(f"/{FONT_NAME} {size:.2f} Tf {stretch:.2f} Tz {right[0]:.0f} {right[1]:.0f} "
                                f"{up[0]:.0f} {up[1]:.0f} {x:.2f} {y:.2f} Tm <{codes.hex()}> Tj")
        commands.append("ET Q")
        page.wrap_contents()
        contents = [*page.get_contents(), self._stream("\n".join(["", *commands, ""]).encode())]
        self.doc.xref_set_key(page.xref, "Contents", "[" + " ".join(f"{x} 0 R" for x in contents) + "]")
        add_resources(self.doc, page, "Font", {FONT_NAME: self.font})


def add_resources(doc: pymupdf.Document, page: pymupdf.Page, category: str, objects: dict[str, int]) -> None:
    """Register named objects in the page's resources, wherever those are stored."""
    kind, value = doc.xref_get_key(page.xref, "Resources")
    parent = page.xref
    while kind == "null":  # inherited from a parent node
        up, node = doc.xref_get_key(parent, "Parent")
        if up != "xref":
            kind, value = "dict", "<<>>"
            break
        parent = int(node.split()[0])
        kind, value = doc.xref_get_key(parent, "Resources")
    if parent != page.xref or value == "<<>>":
        doc.xref_set_key(page.xref, "Resources", value)
    owner, path = (int(value.split()[0]), "") if kind == "xref" else (page.xref, "Resources/")
    kind, value = doc.xref_get_key(owner, path + category)
    owner, path = (int(value.split()[0]), "") if kind == "xref" else (owner, f"{path}{category}/")
    for name, xref in objects.items():
        doc.xref_set_key(owner, path + name, f"{xref} 0 R")
