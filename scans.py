"""Reads the text in pictures of pages (scanned books) with Tesseract, on this computer."""

import csv
import io
import os
import subprocess
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed

import pymupdf

import settings
from downloads import download
from players import ensure_command
from text_layer import Word
from ui import prompt_choice

DPI = 200
FOLDER = os.path.expanduser("~/.cache/media-toolkit/tessdata")
SOURCE = "https://raw.githubusercontent.com/tesseract-ocr/{}/4.1.0/{}.traineddata"
DATA = {  # the larger Arabic file makes about a third of the mistakes of the small one
    "ara": ("tessdata_best", "ab9d157d8e38ca00e7e39c7d5363a5239e053f5b0dbdb3167dde9d8124335896"),
    "eng": ("tessdata_fast", "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"),
    "fra": ("tessdata_fast", "ced037562e8c80c13122dece28dd477d399af80911a28791a66a63ac1e3445ca"),
}
LANGUAGES = {"1": ("Arabic", ("ara", "eng")), "2": ("English", ("eng",)), "3": ("French", ("fra",))}
DIRECTION_MARKS = dict.fromkeys(map(ord, "\u200e\u200f\u202a\u202b\u202c\u202d\u202e\f"))


def ask_language(skip: bool = True, default: str = "") -> tuple[str, ...]:
    """The language of the scanned pages, or nothing to leave them out."""
    print("  Which language are the scanned pages in?")
    for key, (name, _) in LANGUAGES.items():
        print(f"  {key}) {name}")
    if skip:
        print("  s) Don't read them")
    choice = prompt_choice("Number", [*LANGUAGES, *(["s"] if skip else [])], default or settings.get("scan_language", "2"))
    if choice == "s":
        return ()
    settings.put("scan_language", choice)
    return LANGUAGES[choice][1]


def ask_language_for(count: int, total: int) -> tuple[str, ...]:
    """Tell how many pages have only a picture, and ask for their language."""
    if count == total:
        print("  All pages are pictures without text, like a scanned book.")
    else:
        print(f"  {count} of {total} pages have a picture but no text: scanned pages, or just illustrations.")
    return ask_language(default="s" if count < total / 2 else "")  # mostly text, so these are probably illustrations


def not_read(count: int) -> str:
    """What to say about scanned pages that were left out."""
    return f"; {count} page{'s' * (count > 1)} with only a picture not read" if count else ""


def prepare(languages: tuple[str, ...]) -> bool:
    """Make sure Tesseract and the data of these languages are here."""
    if not ensure_command("tesseract", "tesseract", "It reads the text in scanned pages."):
        return False
    try:
        for code in languages:
            path = os.path.join(FOLDER, f"{code}.traineddata")
            if not os.path.isfile(path):
                folder, sha256 = DATA[code]
                download(SOURCE.format(folder, code), path, sha256, "Downloading the language data (one time)")
    except (OSError, ValueError) as e:
        print(f"  The language data couldn't be downloaded: {e}")
        return False
    return True


def _tesseract(png: bytes, languages: tuple[str, ...], *options: str) -> str | None:
    command = ["tesseract", "stdin", "stdout", "-l", "+".join(languages), "--psm", "3", "--tessdata-dir", FOLDER, *options]
    result = subprocess.run(command, input=png, capture_output=True, env={**os.environ, "OMP_THREAD_LIMIT": "1"})
    if result.returncode:
        return None
    return result.stdout.decode("utf-8", "replace").translate(DIRECTION_MARKS)


def read_text(png: bytes, languages: tuple[str, ...]) -> str | None:
    text = _tesseract(png, languages)
    return text if text is None else text.strip()


def read_paragraphs(png: bytes, languages: tuple[str, ...]) -> list[list[list[Word]]] | None:
    """The paragraphs of a page: lines, each a list of words with their place on the page."""
    table = _tesseract(png, languages, "-c", "tessedit_create_tsv=1")
    if table is None:
        return None
    paragraphs: dict[tuple, dict[str, list[Word]]] = {}
    for row in csv.DictReader(io.StringIO(table), delimiter="\t", quoting=csv.QUOTE_NONE):
        if row["level"] == "5" and (row["text"] or "").strip():
            left, top, width, height = (int(row[k]) * 72 / DPI for k in ("left", "top", "width", "height"))
            line = paragraphs.setdefault((row["block_num"], row["par_num"]), {}).setdefault(row["line_num"], [])
            line.append((row["text"].strip(), left, top, left + width, top + height))
    return [list(lines.values()) for lines in paragraphs.values()]


def read_words(png: bytes, languages: tuple[str, ...]) -> list[list[Word]] | None:
    """Just the lines."""
    paragraphs = read_paragraphs(png, languages)
    return None if paragraphs is None else [line for lines in paragraphs for line in lines]


def read_pages(doc: pymupdf.Document, numbers: list[int], languages: tuple[str, ...],
               read_picture: Callable = read_text, keep: bool = True) -> dict:
    """What `read_picture` finds on these pages. Ctrl+C stops early and keeps what was read, if `keep`."""
    drawing = threading.Lock()  # PyMuPDF can only do one thing at a time

    def read(number: int):
        with drawing:
            png = doc[number].get_pixmap(dpi=DPI, colorspace=pymupdf.csGRAY, alpha=False).tobytes("png")
        return read_picture(png, languages)

    found = {}
    start = time.monotonic()
    pool = ThreadPoolExecutor(max(1, (os.cpu_count() or 2) // 2))
    hint = "(Ctrl+C = stop and keep what was read)" if keep else ""
    try:
        jobs = {pool.submit(read, n): n for n in numbers}
        print(f"\r  Reading scanned pages: 0/{len(numbers)} {hint}", end="", flush=True)
        for done, job in enumerate(as_completed(jobs), 1):
            if (result := job.result()) is not None:
                found[jobs[job]] = result
            seconds = (time.monotonic() - start) / done * (len(numbers) - done)
            left = f", about {seconds / 60:.0f} min left" if seconds > 90 else ""
            print(f"\r\033[K  Reading scanned pages: {done}/{len(numbers)}{left}", end="", flush=True)
        print()
    except KeyboardInterrupt:
        if not keep:
            raise
        print("\n  Stopped.")
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
    return found
