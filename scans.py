"""Reads the text in pictures of pages (scanned books) with Tesseract, on this computer."""

import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import pymupdf

import settings
from downloads import download
from players import ensure_command
from ui import prompt_choice

FOLDER = os.path.expanduser("~/.cache/media-toolkit/tessdata")
SOURCE = "https://raw.githubusercontent.com/tesseract-ocr/{}/4.1.0/{}.traineddata"
DATA = {  # the larger Arabic file makes about a third of the mistakes of the small one
    "ara": ("tessdata_best", "ab9d157d8e38ca00e7e39c7d5363a5239e053f5b0dbdb3167dde9d8124335896"),
    "eng": ("tessdata_fast", "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"),
    "fra": ("tessdata_fast", "ced037562e8c80c13122dece28dd477d399af80911a28791a66a63ac1e3445ca"),
}
LANGUAGES = {"1": ("Arabic", ("ara", "eng")), "2": ("English", ("eng",)), "3": ("French", ("fra",))}
DIRECTION_MARKS = dict.fromkeys(map(ord, "\u200e\u200f\u202a\u202b\u202c\u202d\u202e\f"))


def ask_language(count: int, total: int) -> tuple[str, ...]:
    """The language of the pages with only a picture, or nothing to leave them out."""
    if count == total:
        print("  All pages are pictures without text, like a scanned book.")
    else:
        print(f"  {count} of {total} pages have a picture but no text: scanned pages, or just illustrations.")
    print("  Which language should be read in them?")
    for key, (name, _) in LANGUAGES.items():
        print(f"  {key}) {name}")
    print("  s) Skip these pages")
    default = settings.get("scan_language", "2")
    if count < total / 2:  # mostly text, so these are probably illustrations
        default = "s"
    choice = prompt_choice("Number", [*LANGUAGES, "s"], default)
    if choice == "s":
        return ()
    settings.put("scan_language", choice)
    return LANGUAGES[choice][1]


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


def _read_picture(png: bytes, languages: tuple[str, ...]) -> str | None:
    command = ["tesseract", "stdin", "stdout", "-l", "+".join(languages), "--psm", "3", "--tessdata-dir", FOLDER]
    result = subprocess.run(command, input=png, capture_output=True, env={**os.environ, "OMP_THREAD_LIMIT": "1"})
    if result.returncode:
        return None
    return result.stdout.decode("utf-8", "replace").translate(DIRECTION_MARKS).strip()


def read_pages(doc: pymupdf.Document, numbers: list[int], languages: tuple[str, ...]) -> dict[int, str]:
    """The text of these pages. Ctrl+C stops early and keeps what was read."""
    drawing = threading.Lock()  # PyMuPDF can only do one thing at a time

    def read(number: int) -> str | None:
        with drawing:
            png = doc[number].get_pixmap(dpi=200, colorspace=pymupdf.csGRAY, alpha=False).tobytes("png")
        return _read_picture(png, languages)

    texts: dict[int, str] = {}
    start = time.monotonic()
    pool = ThreadPoolExecutor(max(1, (os.cpu_count() or 2) // 2))
    try:
        jobs = {pool.submit(read, n): n for n in numbers}
        print(f"\r  Reading scanned pages: 0/{len(numbers)} (Ctrl+C = stop and keep what was read)", end="", flush=True)
        for done, job in enumerate(as_completed(jobs), 1):
            if (text := job.result()) is not None:
                texts[jobs[job]] = text
            seconds = (time.monotonic() - start) / done * (len(numbers) - done)
            left = f", about {seconds / 60:.0f} min left" if seconds > 90 else ""
            print(f"\r\033[K  Reading scanned pages: {done}/{len(numbers)}{left}", end="", flush=True)
        print()
    except KeyboardInterrupt:
        print("\n  Stopped.")
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
    return texts
