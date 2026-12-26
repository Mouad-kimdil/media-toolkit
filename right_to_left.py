"""
Puts Arabic and Hebrew text from a PDF back in reading order.

A PDF only says where each letter is drawn. Programs store the letters of right-to-left text
in different orders, so copying them as stored often gives reversed words or a broken "لا".
Here the order is rebuilt from the position of every letter on the line.
"""

import re
import unicodedata
from dataclasses import dataclass

import pymupdf

RTL = "\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefc"
HAS_RTL = re.compile(f"[{RTL}]")
SHAPES = re.compile("[\ufb1d-\ufdff\ufe70-\ufefc]+")  # letters stored as they look, not as they are typed
STRETCH = re.compile(f"(?<=[{RTL}])\u0640+(?=[{RTL}])")  # the line that makes a word wider: كتـــاب
LAM_ALEF = re.compile("^([اأإآ])(ل)(?=[\u064b-\u0652]*$)")
PERSIAN = re.compile("[پچژگک]")
MAC_LETTERS = str.maketrans({"\ufbfc": "ي", "\ufbfd": "ي", "\ufbfe": "ي", "\ufbff": "ي", "ھ": "ه",
                             "\ufbaa": "ه", "\ufbab": "ه", "\ufbac": "ه", "\ufbad": "ه"})
MIRROR = str.maketrans("()[]{}<>«»‹›", ")(][}{><»«›‹")
OPENING, CLOSING = "([{<«‹", ")]}>»›"
FLAGS = pymupdf.TEXT_PRESERVE_LIGATURES | pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP


@dataclass
class Glyph:
    text: str
    x0: float
    x1: float
    size: float

    @property
    def kind(self) -> str:
        """R for a right-to-left letter, L for another letter, N for a digit, or - for the rest."""
        first = unicodedata.bidirectional(self.text[0])
        return {"R": "R", "AL": "R", "L": "L", "EN": "N", "AN": "N"}.get(first, "-")


def _is_accent(char: str) -> bool:
    return unicodedata.category(char) == "Mn" or "\ufc5e" <= char <= "\ufc63" or "\ufe70" <= char <= "\ufe7f"


class _Letters:
    """
    The letters stored for a line. One drawn shape can hold several (لا): one of them has the
    width of the shape and the others have none. Accents belong to the letter they are drawn on.
    """

    def __init__(self, line: dict):
        self.chars = [(c["c"], c["bbox"][0], c["bbox"][2], span["size"])
                      for span in line["spans"] for c in span["chars"] if not c.get("synthetic")]
        self.wide = {i: Glyph(c, x0, x1, size) for i, (c, x0, x1, size) in enumerate(self.chars)
                     if x1 - x0 >= 0.01 and not _is_accent(c)}
        self.letters = {i: g for i, g in self.wide.items() if not g.text.isspace()}

    def _touches(self, extra: int, letter: int | None) -> bool:
        if letter not in self.letters:
            return False
        char, x0, x1, _ = self.chars[extra]
        g = self.letters[letter]
        if _is_accent(char):
            return g.x0 - 0.3 <= (x0 + x1) / 2 <= g.x1 + 0.3
        return min(abs(g.x0 - x0), abs(g.x1 - x0)) < 0.05

    def extras(self):
        """Letters without a width, with the letters stored just before and after that they touch."""
        for i, (char, *_) in enumerate(self.chars):
            if i in self.wide or char.isspace():
                continue
            previous = next((k for k in range(i - 1, -1, -1) if k in self.wide), None)
            following = next((k for k in range(i + 1, len(self.chars)) if k in self.wide), None)
            yield i, char, [k if self._touches(i, k) else None for k in (previous, following)]

    def _is_forward(self, previous: int, following: int) -> bool:
        return self.letters[following].x0 >= self.letters[previous].x0

    def order_votes(self) -> int:
        """Above 0 if لا shows that extra letters are stored before their shape, below 0 if after."""
        votes = 0
        for _, char, (previous, following) in self.extras():
            if char in "اأإآ" and previous is not None and following is not None \
                    and not self._is_forward(previous, following):
                votes += (self.letters[following].text == "ل") - (self.letters[previous].text == "ل")
        return votes

    def glyphs(self, extras_first: bool) -> list[Glyph]:
        added_after: dict[int, str] = {}
        added_before: dict[int, str] = {}
        for i, char, (previous, following) in self.extras() if self.letters else ():
            if previous is not None and following is not None:  # it touches both
                before = HAS_RTL.match(char) and (self._is_forward(previous, following)
                                                  or extras_first and not _is_accent(char))
            else:
                before = following is not None
            owner = following if before else previous
            if owner is None:
                middle = (self.chars[i][1] + self.chars[i][2]) / 2
                owner = min(self.letters, key=lambda k: max(self.letters[k].x0 - middle, middle - self.letters[k].x1, 0))
            if before:
                added_before[owner] = char + added_before.get(owner, "")
            else:
                added_after[owner] = added_after.get(owner, "") + char
        for k, g in self.letters.items():
            g.text = LAM_ALEF.sub(r"\2\1", g.text + added_before.get(k, "") + added_after.get(k, ""))
        return list(self.wide.values())


def _with_spaces(glyphs: list[Glyph]) -> list[Glyph]:
    """Sort from left to right and add a space where there is a gap."""
    result: list[Glyph] = []
    for g in sorted(glyphs, key=lambda g: (g.x0 + g.x1) / 2):
        if result and g.x0 - result[-1].x1 > 0.18 * g.size and not (g.text + result[-1].text).isspace():
            result.append(Glyph(" ", result[-1].x1, g.x0, g.size))
        result.append(g)
    return result


def _stretches(glyphs: list[Glyph], pattern: str) -> list[tuple[bool, list[Glyph]]]:
    """Cut a line into parts that match the pattern of kinds, and the parts between them."""
    kinds, parts, end = "".join(g.kind for g in glyphs), [], 0
    for match in re.finditer(pattern, kinds):
        parts += [(False, glyphs[end:match.start()]), (True, glyphs[match.start():match.end()])]
        end = match.end()
    return [p for p in parts + [(False, glyphs[end:])] if p[1]]


def _numbers(glyphs: list[Glyph]) -> list[Glyph]:
    """Right-to-left order, in which numbers such as 25.50 still go from left to right."""
    result, i = [], len(glyphs)
    while i > 0:
        start = i - 1
        if glyphs[start].kind == "N":
            while start > 0 and (glyphs[start - 1].kind == "N" or (
                    start > 1 and glyphs[start - 1].text in tuple(".,:/٫٬") and glyphs[start - 2].kind == "N")):
                start -= 1
        result += glyphs[start:i]
        i = start
    return result


def _balance(text: str) -> int:
    """How well the brackets match: every pair counts, every stray bracket counts against."""
    open_ones, score = [], 0
    for char in text:
        if char in OPENING:
            open_ones.append(char)
        elif char in CLOSING:
            if open_ones and OPENING.index(open_ones[-1]) == CLOSING.index(char):
                open_ones.pop()
                score += 1
            else:
                score -= 1
    return score - len(open_ones)


def _read_rtl(glyphs: list[Glyph]) -> str:
    """Read from the right. Words in other alphabets inside keep their own direction."""
    parts = []
    for foreign, part in reversed(_stretches(glyphs, "(?:N[N-]*)?L(?:[LN-]*[LN])?")):
        parts.append((foreign, "".join(g.text for g in (part if foreign else _numbers(part)))))
    as_stored = "".join(text for _, text in parts)
    mirrored = "".join(text if foreign else text.translate(MIRROR) for foreign, text in parts)
    # some programs store the bracket you see, others the one that was typed
    return as_stored if _balance(as_stored) > _balance(mirrored) else mirrored


def _read_line(glyphs: list[Glyph], mostly_rtl: bool) -> str:
    glyphs = _with_spaces(glyphs)
    kinds = [g.kind for g in glyphs]
    if mostly_rtl or kinds.count("R") >= kinds.count("L"):
        text = _read_rtl(glyphs)
    else:
        text = "".join(_read_rtl(part) if rtl else "".join(g.text for g in part)
                       for rtl, part in _stretches(glyphs, "R(?:[RN-]*R)?"))
    return re.sub(" {2,}", " ", text).strip()


def _plain_letters(text: str, persian: bool) -> str:
    """Letters as they are typed, so that searching works."""
    if not persian:
        text = text.translate(MAC_LETTERS)
    text = SHAPES.sub(lambda m: "".join(unicodedata.normalize("NFKC", c).strip() for c in m.group()), text)
    return unicodedata.normalize("NFC", STRETCH.sub("", text))


def _rows(lines: list[dict]) -> list[list[dict]]:
    """Put pieces of the same line back together, but not the lines of columns side by side."""
    rows: list[list[dict]] = []
    for line in lines:
        x0, top, x1, bottom = line["bbox"]
        if rows:
            boxes = [piece["bbox"] for piece in rows[-1]]
            height = min(bottom - top, boxes[0][3] - boxes[0][1])
            shared = min(bottom, boxes[0][3]) - max(top, boxes[0][1])
            gap = max(x0 - max(b[2] for b in boxes), min(b[0] for b in boxes) - x1)
            if shared > 0.6 * height and gap < 1.5 * height:
                rows[-1].append(line)
                continue
        rows.append([line])
    return rows


def _stored_text(line: dict) -> str:
    return "".join(c["c"] for span in line["spans"] for c in span["chars"]).rstrip()


def read_blocks(page: pymupdf.Page, textpage: pymupdf.TextPage | None = None) -> list[list[tuple[str, pymupdf.Rect, float]]]:
    """The blocks of a page that has some right-to-left writing: lines with their place and letter size."""
    stored_blocks = [b.get("lines", []) for b in page.get_text("rawdict", flags=FLAGS, textpage=textpage)["blocks"]]
    extras_first = sum(_Letters(line).order_votes() for lines in stored_blocks for line in lines) > 0
    blocks = []
    for lines in stored_blocks:
        stored = "".join(map(_stored_text, lines))
        mostly_rtl = len(HAS_RTL.findall(stored)) >= len(re.findall("[A-Za-z]", stored)) > 0
        result = []
        for row in _rows(lines):
            if not any(HAS_RTL.search(_stored_text(line)) for line in row) or any(line["dir"][0] < 0.99 for line in row):
                texts = [(_stored_text(line), [line]) for line in row]
            else:
                texts = [(_read_line([g for line in row for g in _Letters(line).glyphs(extras_first)], mostly_rtl), row)]
            for text, pieces in texts:
                place = pymupdf.Rect(pieces[0]["bbox"])
                for piece in pieces[1:]:
                    place |= piece["bbox"]
                result.append((text, place, max(s["size"] for piece in pieces for s in piece["spans"])))
        blocks.append([line for line in result if line[0]])
    persian = any(PERSIAN.search(text) for lines in blocks for text, _, _ in lines)
    return [[(_plain_letters(text, persian), place, size) for text, place, size in lines] for lines in blocks if lines]


def read_page(page: pymupdf.Page, textpage: pymupdf.TextPage | None = None) -> str:
    """The text of a page that has some right-to-left writing."""
    return "\n".join(text for lines in read_blocks(page, textpage) for text, _, _ in lines) + "\n"
