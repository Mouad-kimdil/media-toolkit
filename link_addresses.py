"""
Finds the web and e-mail addresses that are hidden behind the words and pictures of a PDF.

In the text, a number marks where each address belongs until the text is finished:
"take bash as a reference" → "take bash (https://www.gnu.org/software/bash/) as a reference"
"""

import re
from urllib.parse import unquote

import pymupdf

import right_to_left
import typewriter

USEFUL = re.compile(r"(?:https?|ftp)://.|mailto:.|www\..", re.I)
START = re.compile(r"(?:https?|ftp)://(?:www\.)?|www\.", re.I)
MARK = re.compile("\x01(\\d+)\x01")
MARK_ALONE = re.compile("^\x01(\\d+)\x01$", re.M)

Blocks = list[tuple[pymupdf.Rect, str]]


def _visible(char: str) -> bool:
    return char > " " and not char.isspace() and char not in "\x7f\ufeff"


class _Letters:
    """
    The letters of a page without the spaces between them. Spaces are added and taken out while a
    page is read, but the letters stay the same, so the 20th letter is always the same one.
    """

    def __init__(self, page: pymupdf.Page, blocks: Blocks):
        self.page, self.blocks = page, blocks
        self.places = [(b, i) for b, (_, text) in enumerate(blocks) for i, char in enumerate(text) if _visible(char)]
        self.text = "".join(blocks[b][1][i] for b, i in self.places)
        self.small = "".join(c.lower() if len(c.lower()) == 1 else c for c in self.text)
        drawn = [(c["c"], c["bbox"]) for block in page.get_text("rawdict", flags=typewriter.FLAGS)["blocks"]
                 for line in block.get("lines", ()) for span in line["spans"] for c in span["chars"] if _visible(c["c"])]
        # right-to-left text is put in another order
        self.boxes = [box for _, box in drawn] if "".join(c for c, _ in drawn) == self.text else None

    def touches(self, number: int) -> bool:
        """Is there no space between this letter and the one before it?"""
        if not 0 < number < len(self.places):
            return False
        (block, i), before = self.places[number], self.places[number - 1]
        return before == (block, i - 1)

    def inside(self, place: pymupdf.Rect) -> tuple[int, int] | None:
        """The first and last letter of the words in this place."""
        if self.boxes is None:
            return self._search(place)
        middle = (place.y0 + place.y1) / 2
        columns = [(n, y0, y1) for n, (x0, y0, x1, y1) in enumerate(self.boxes) if place.x0 <= (x0 + x1) / 2 <= place.x1]
        numbers = ([n for n, y0, y1 in columns if place.y0 <= (y0 + y1) / 2 <= place.y1]
                   or [n for n, y0, y1 in columns if y0 <= middle <= y1])  # only the line under the words
        return (numbers[0], numbers[-1]) if numbers else None

    def _search(self, place: pymupdf.Rect) -> tuple[int, int] | None:
        """Without the place of every letter: look for the same words in that line, or take the whole line."""
        middle = pymupdf.Point((place.x0 + place.x1) / 2, (place.y0 + place.y1) / 2)
        line = next((b for b, (area, _) in enumerate(self.blocks) if area.contains(middle)), None)
        numbers = [n for n, (b, _) in enumerate(self.places) if b == line]
        if not numbers:
            return None
        cut_out = self.page.get_textpage(clip=place, flags=right_to_left.FLAGS)
        words = "".join(filter(_visible, right_to_left.read_page(self.page, cut_out)))
        if not words:  # only the space between two words, or a picture
            return None
        first, last = numbers[0], numbers[-1]
        found = [m.start() for m in re.finditer(f"(?={re.escape(words)})", self.text[first:last + 1])]
        if not found:
            return first, last
        area = self.blocks[line][0]
        part = (middle.x - area.x0) / (area.width or 1)
        if right_to_left.HAS_RTL.search(self.text[first:last + 1]):
            part = 1 - part
        start = first + min(found, key=lambda i: abs((i + len(words) / 2) / len(numbers) - part))
        return start, start + len(words) - 1

    def end_of_words(self, first: int, last: int) -> int:
        """The letter that the address comes after: not a full stop, and not in the middle of a word."""
        while last > first:
            char, words = self.text[last], self.text[first:last + 1]
            if char not in ".,;:" and not any(char == b and words.count(a) < words.count(b) for a, b in ("()", "[]", "{}")):
                break
            last -= 1
        while self.text[last].isalnum() and self.touches(last + 1) and self.text[last + 1].isalnum():
            last += 1
        return last

    def has_printed(self, address: str) -> bool:
        """Can the whole address be read on the page?"""
        for form in {address, unquote(address)}:
            words = START.sub("", form, count=1).rstrip("/").lower()
            start = self.small.find(words)
            while start >= 0:
                end = start + len(words)
                longer = self.touches(end) and (self.text[end].isalnum() or self.text[end] in "/?#=&-_" and self.touches(end + 1))
                part = self.touches(start) and (self.text[start - 1].isalnum() or self.text[start - 1] in ".-@")
                if not longer and (not part or self.small[:start].endswith("www.")):
                    return True
                start = self.small.find(words, start + 1)
        return False


class Addresses:
    """The addresses found in a document."""

    def __init__(self) -> None:
        self.found: list[str] = []
        self.seen: set[tuple] = set()
        self.links: dict[int, list[tuple[str, pymupdf.Rect]]] = {}  # page number -> address and place

    def _mark(self, address: str) -> str:
        self.found.append(address)
        return f"\x01{len(self.found) - 1}\x01"

    def find(self, page: pymupdf.Page) -> None:
        """
        Links to other pages of the PDF are left out, and so are those that come back in the same place on
        every page. This has to come before page.remove_rotation(), which loses the links.
        """
        links = self.links[page.number] = []
        for link in page.get_links():
            address = "".join(c for c in link.get("uri", "").strip().replace(" ", "%20") if _visible(c))
            if link["kind"] != pymupdf.LINK_URI or not USEFUL.match(address):
                continue
            if address.lower().startswith("mailto:"):
                address = address[7:].split("?")[0]
            key = (address, *(round(n) for n in link["from"]))
            if address and key not in self.seen:
                self.seen.add(key)
                links.append((address, pymupdf.Rect(link["from"])))

    def put_in(self, page: pymupdf.Page, blocks: Blocks, scanned: bool = False) -> tuple[Blocks, dict[str, pymupdf.Rect]]:
        """
        Marks the place of each address in the text of a page, unless the page prints that address anyway.
        Also returns the marks and places of links that have no words, such as those of a picture. On a
        scanned page all links are like that, because the places of its words are not known.
        """
        if not self.links[page.number]:
            return blocks, {}
        letters = _Letters(page, blocks)
        links = [(address, place, None if scanned else letters.inside(place))
                 for address, place in self.links[page.number] if not letters.has_printed(address)]
        parts: list[tuple[str, int, int]] = []
        for first, last, address in sorted((*words, address) for address, _, words in links if words):
            if parts and parts[-1][0] == address and first <= parts[-1][2] + 1:  # it goes on in the next line
                first, last = parts[-1][1], max(last, parts.pop()[2])
            parts.append((address, first, last))
        texts = [text for _, text in blocks]
        for end, address in sorted(((letters.end_of_words(first, last), address) for address, first, last in parts), reverse=True):
            block, i = letters.places[end]
            texts[block] = texts[block][:i + 1] + self._mark(address) + texts[block][i + 1:]
        with_words = {address for address, *_ in parts}
        alone = {address: place for address, place, words in links if not words and address not in with_words}
        return ([(place, text) for (place, _), text in zip(blocks, texts)],
                {self._mark(address): place for address, place in alone.items()})

    def write(self, text: str) -> str:
        """Put the addresses in the place of their marks."""
        text = MARK_ALONE.sub(lambda mark: f"[Link: {self.found[int(mark[1])]}]", text)
        return MARK.sub(lambda mark: f" ({self.found[int(mark[1])]})", text)
