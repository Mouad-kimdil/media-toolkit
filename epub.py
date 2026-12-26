"""Writes EPUB books (version 3, with the older table of contents too, for older readers)."""

import hashlib
import html
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone

from right_to_left import HAS_RTL

# Marks for the style of letters inside a text: (start, end). They become tags at the very end.
STYLES = {"b": ("\ue000", "\ue001"), "i": ("\ue002", "\ue003"), "sup": ("\ue004", "\ue005"), "code": ("\ue006", "\ue007")}
TAGS = str.maketrans({mark: f"<{'/' * end}{name}>" for name, marks in STYLES.items() for end, mark in enumerate(marks)})
NOT_ALLOWED = re.compile("[^\t\n\x20-\ud7ff\ue000-\ue007\uf900-\ufffd\U00010000-\U0010ffff]")
CSS = """body { margin: 0 4%; line-height: 1.5; }
p { margin: 0 0 0.7em; }
h1, h2, h3, h4 { line-height: 1.25; margin: 1.4em 0 0.6em; page-break-after: avoid; }
h1 { font-size: 1.6em; } h2 { font-size: 1.35em; } h3 { font-size: 1.15em; } h4 { font-size: 1em; }
pre { white-space: pre-wrap; font-size: 0.85em; line-height: 1.35; margin: 0 0 1em; }
img { max-width: 100%; height: auto; }
div.figure, div.cover { text-align: center; margin: 1em 0; page-break-inside: avoid; }
div.cover { margin: 0; } div.cover img { max-height: 98vh; }
sup { font-size: 0.7em; line-height: 0; }
"""
CONTAINER = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""


@dataclass
class Part:
    kind: str  # "p", "h", "pre" or "img"
    text: str  # for a picture, the name of its file
    page: int = 0
    rtl: bool = False
    size: float = 0
    full: bool = False   # may go on in the next part
    title: str = ""      # set if it is in the table of contents
    level: int = 0
    lines: list = field(default_factory=list)
    figure: tuple | None = None


@dataclass
class Chapter:
    parts: list[Part]


def _escape(text: str) -> str:
    return html.escape(NOT_ALLOWED.sub("", text)).translate(TAGS)


def _is_rtl(text: str) -> bool:
    return len(HAS_RTL.findall(text)) > len(re.findall("[A-Za-zÀ-ÿ]", text))


def _language(text: str) -> str:
    if _is_rtl(text):
        return "ar"
    words = Counter(re.findall(r"[a-z]+", text.lower()))
    return "fr" if words["le"] + words["les"] + words["des"] > words["the"] + words["of"] + words["and"] else "en"


class Book:
    def __init__(self, path: str, title: str, author: str):
        self.title, self.author = title, author
        self.zip = zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED)
        self.zip.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)  # has to be first
        self.zip.writestr("META-INF/container.xml", CONTAINER)
        self.pictures: dict[str, str] = {}  # by content, so that a repeated one is stored once
        self.items: list[str] = []

    def __enter__(self) -> "Book":
        return self

    def __exit__(self, *error) -> None:
        self.zip.close()

    def add_picture(self, data: bytes, extension: str, name: str = "", properties: str = "") -> str:
        digest = hashlib.sha256(data).hexdigest()
        if digest not in self.pictures:
            name = name or f"picture{len(self.pictures) + 1}"
            self.pictures[digest] = f"images/{name}.{extension}"
            self.zip.writestr(f"OEBPS/images/{name}.{extension}", data, zipfile.ZIP_STORED)
            kind = "image/png" if extension == "png" else "image/jpeg"
            self.items.append(f'<item id="{name}" href="images/{name}.{extension}" media-type="{kind}"{properties}/>')
        return self.pictures[digest]

    def add_cover(self, jpeg: bytes) -> None:
        self.add_picture(jpeg, "jpg", "cover", ' properties="cover-image"')

    def _page(self, title: str, body: str, language: str) -> str:
        direction = ' dir="rtl"' if language == "ar" else ""
        return (f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml" '
                f'xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{language}" lang="{language}"{direction}>\n'
                f'<head><title>{_escape(title) or "Book"}</title><link rel="stylesheet" type="text/css" href="style.css"/></head>\n'
                f"<body>\n{body}\n</body>\n</html>")

    def _part(self, part: Part, number: int, book_rtl: bool) -> str:
        name = f' id="p{number}"' if part.title else ""
        if part.kind == "img":
            return f'<div class="figure"{name}><img src="{part.text}" alt="Figure on page {part.page + 1}"/></div>'
        if part.kind == "pre":
            return f'<pre dir="ltr"{name}>{_escape(part.text)}</pre>'
        if part.rtl != book_rtl:
            name += f' dir="{"rtl" if part.rtl else "ltr"}"'
        tag = f"h{min(4, part.level or 4)}" if part.kind == "h" else "p"
        return f"<{tag}{name}>{_escape(part.text)}</{tag}>"

    def finish(self, chapters: list[Chapter]) -> None:
        """Write the chapters, the tables of contents and the list of files."""
        sample = " ".join(p.text for c in chapters for p in c.parts if p.kind in "ph")[:200000]
        language = _language(sample)
        rtl = language == "ar"
        contents: list[tuple[int, str, str]] = []  # (level, title, address)
        number = 0
        for i, chapter in enumerate(chapters, 1):
            file, body = f"chapter{i}.xhtml", []
            for part in chapter.parts:
                number += 1
                if part.title:
                    contents.append((part.level, part.title, f"{file}#p{number}"))
                body.append(self._part(part, number, rtl))
            title = next((p.title for p in chapter.parts if p.title), self.title)
            self.zip.writestr(f"OEBPS/{file}", self._page(title, "\n".join(body), language))
        contents = contents or [(1, self.title, "chapter1.xhtml")]
        self.zip.writestr("OEBPS/style.css", CSS)
        self.zip.writestr("OEBPS/cover.xhtml", self._page(
            self.title, '<div class="cover"><img src="images/cover.jpg" alt="Cover"/></div>', language))
        self.zip.writestr("OEBPS/nav.xhtml", self._page(
            self.title, f'<nav epub:type="toc" id="toc"><h1>{_escape(self.title)}</h1>{self._tree(contents, self._nav_item, "ol")}</nav>', language))
        identifier = "urn:sha256:" + hashlib.sha256((self.title + sample).encode("utf-8", "replace")).hexdigest()
        self.zip.writestr("OEBPS/toc.ncx", (
            '<?xml version="1.0" encoding="UTF-8"?>\n<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
            f'<head><meta name="dtb:uid" content="{identifier}"/></head><docTitle><text>{_escape(self.title)}</text></docTitle>'
            f"<navMap>{self._tree(contents, self._ncx_item, '')}</navMap></ncx>"))
        files = [f"chapter{i}" for i in range(1, len(chapters) + 1)]
        items = [f'<item id="{f}" href="{f}.xhtml" media-type="application/xhtml+xml"/>' for f in ["cover-page", *files]]
        items[0] = items[0].replace("cover-page.xhtml", "cover.xhtml")
        items += ['<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
                  '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
                  '<item id="css" href="style.css" media-type="text/css"/>', *self.items]
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        author = f"<dc:creator>{_escape(self.author)}</dc:creator>" if self.author.strip() else ""
        self.zip.writestr("OEBPS/content.opf", (
            '<?xml version="1.0" encoding="UTF-8"?>\n<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
            f'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">{identifier}</dc:identifier>'
            f"<dc:title>{_escape(self.title)}</dc:title>{author}<dc:language>{language}</dc:language>"
            f'<meta property="dcterms:modified">{now}</meta><meta name="cover" content="cover"/></metadata>'
            f"<manifest>{''.join(items)}</manifest>"
            f'<spine toc="ncx"{" page-progression-direction=" + chr(34) + "rtl" + chr(34) if rtl else ""}>'
            f"{''.join(f'<itemref idref={chr(34)}{f}{chr(34)}/>' for f in ['cover-page', *files])}</spine></package>"))

    @staticmethod
    def _nav_item(title: str, address: str, inside: str, number: int) -> str:
        return f'<li><a href="{address}">{_escape(title)}</a>{inside}</li>'

    @staticmethod
    def _ncx_item(title: str, address: str, inside: str, number: int) -> str:
        return (f'<navPoint id="n{number}" playOrder="{number}"><navLabel><text>{_escape(title)}</text></navLabel>'
                f'<content src="{address}"/>{inside}</navPoint>')

    @staticmethod
    def _tree(contents: list[tuple[int, str, str]], item, tag: str) -> str:
        """Nested lists from the levels of the entries."""
        count = 0

        def build(entries: list[tuple[int, str, str]]) -> str:
            nonlocal count
            result, i = [], 0
            while i < len(entries):
                level, title, address = entries[i]
                count += 1
                number, end = count, i + 1
                while end < len(entries) and entries[end][0] > level:
                    end += 1
                inside = build(entries[i + 1:end]) if end > i + 1 else ""
                result.append(item(title, address, inside, number))
                i = end
            return f"<{tag}>{''.join(result)}</{tag}>" if tag else "".join(result)

        return build(contents)
