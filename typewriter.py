"""
Puts back the spaces in code, maps and terminal output from a PDF.

A PDF often stores no spaces at the start of a line, only where the line begins. In a typewriter
font all letters are equally wide, so the number of missing spaces follows from that place.
"""

import html
import re
from dataclasses import dataclass

import pymupdf

FONT = re.compile(r"mono(?!type)|courier|consol|menlo|monaco|(?<!uni)(?<!bar)code|typewriter|cmtt|fixed|letter ?gothic", re.I)
FLAGS = pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_PRESERVE_LIGATURES  # ﬁ becomes fi
HTML_LINE = re.compile(r'<p style="top:([-\d.]+)pt;left:([-\d.]+)pt;line-height:([\d.]+)pt">(.*?)</p>', re.S)
HTML_PIECE = re.compile(r'<span style="font-family:([^;]*);[^>]*>(.*?)</span>', re.S)
XML_LINE = re.compile(r'<line bbox="([^"]*)" wmode="0" dir="1 0"[^>]*>.*?quad="([^"]*)"|<line ', re.S)


@dataclass
class Row:
    line: int
    left: float
    top: float
    right: float
    bottom: float
    letter: float  # width
    labelled: bool  # is there normal text to the left of it?

    def beside(self, other: "Row") -> bool:
        return min(self.bottom, other.bottom) - max(self.top, other.top) > 0.6 * min(
            self.bottom - self.top, other.bottom - other.top)


def _typed_lines(textpage: pymupdf.TextPage) -> tuple[int, list[Row]]:
    """
    The number of lines on the page, and those that are (nearly) all in a typewriter font. This way of
    reading is very fast, but it doesn't tell where a line ends.
    """
    count, rows, label = 0, [], None
    for count, (top, left, height, inside) in enumerate(HTML_LINE.findall(textpage.extractHTML()), 1):
        row = Row(count - 1, float(left), float(top), 0, float(top) + float(height), 0, False)
        last, label = label, row
        if not FONT.search(inside):
            continue
        pieces = [(bool(FONT.search(font)), len(html.unescape(text).strip())) for font, text in HTML_PIECE.findall(inside)]
        pieces = [(typed, length) for typed, length in pieces if length]
        if pieces and pieces[0][0] and sum(n for typed, n in pieces if typed) >= 0.8 * sum(n for _, n in pieces):
            row.labelled = bool(last and last.beside(row) and last.left < row.left)
            rows.append(row)
            label = None
    return count, rows


def _measure(textpage: pymupdf.TextPage, rows: list[Row], count: int) -> list[Row]:
    """The same rows, with exact places. Turned text is left out."""
    lines = XML_LINE.findall(textpage.extractXML())
    measured = []
    for row in rows if len(lines) == count else []:
        place, first = ([float(n) for n in numbers.split()] for numbers in lines[row.line])
        if place and first and first[2] > first[0]:
            measured.append(Row(row.line, place[0], place[1], place[2], place[3], first[2] - first[0], row.labelled))
    return measured


def _indent(rows: list[Row], texts: list[str]) -> None:
    """Add the missing spaces to lines that belong together."""
    if rows:
        left, letter = min(r.left for r in rows), max(rows, key=lambda r: r.right - r.left).letter
        for r in rows:
            texts[r.line] = " " * round((r.left - left) / letter) + texts[r.line]


def _repair(rows: list[Row], texts: list[str]) -> set[int]:
    """Changes the texts. Returns the lines that became part of another one."""
    joined: set[int] = set()
    group: list[Row] = []
    for row in rows:
        last = group[-1] if group else None
        near = last and not any(texts[i].strip() for i in range(last.line + 1, row.line) if i not in joined)
        if near and row.beside(last) and row.left > last.right - 1:  # the rest of the same row, after a wide space
            texts[last.line] += " " * max(1, round((row.left - last.right) / row.letter)) + texts[row.line]
            last.right = row.right
            joined.add(row.line)
            continue
        if (not near or not -1 < (row.top - last.top) / (row.bottom - row.top) < 4 or last.labelled or row.labelled
                or abs(row.letter / last.letter - 1) > 0.03):  # another piece of code
            _indent(group, texts)
            group = []
        group.append(row)
    _indent(group, texts)
    return joined


def read_blocks(page: pymupdf.Page) -> list[tuple[pymupdf.Rect, str]]:
    """The blocks of text on a page: place and text, in the order of the PDF."""
    textpage = page.get_textpage(flags=FLAGS)
    blocks = [(pymupdf.Rect(b[:4]), b[4]) for b in page.get_text("blocks", textpage=textpage)]
    count, rows = _typed_lines(textpage)
    texts = [line for _, text in blocks for line in text.removesuffix("\n").split("\n")]
    if len(texts) != count or not any(abs(a.left - b.left) > 1 or a.beside(b) for a, b in zip(rows, rows[1:])):
        return blocks
    joined = _repair(_measure(textpage, rows, count), texts)
    result, line = [], 0
    for place, text in blocks:
        end = line + text.removesuffix("\n").count("\n") + 1
        lines = [texts[i] for i in range(line, end) if i not in joined]
        line = end
        if lines:
            result.append((place, "\n".join(lines) + "\n"))
    return result
