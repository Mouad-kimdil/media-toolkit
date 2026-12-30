"""Shared by the PDF tools: choose one PDF or a folder full of them, and convert each."""

import os
import re
import sys
import tempfile
from collections.abc import Callable

try:
    import pymupdf
except ImportError:
    print("  PyMuPDF is required. Run ./run.sh to install it.")
    sys.exit(1)

from ui import ask_yes_no, files_in, prompt, section, typed_path

MADE_HERE = re.compile(r"_(dark|searchable)( \(\d+\))?$")  # don't convert our own results again

# (document, file to write) -> something to say about the result. More files can go next to that file.
Convert = Callable[[pymupdf.Document, str], str]


class NothingToDo(Exception):
    """There is a good reason not to make a file. The message says which."""


# ─── Choosing ────────────────────────────────────────────────────────────────

def open_pdf(path: str, ask_password: bool = True) -> pymupdf.Document | None:
    """Open a PDF, or say why it can't be read."""
    try:
        doc = pymupdf.open(path)
    except Exception:  # PyMuPDF raises several kinds
        print("  This file can't be read as a PDF.")
        return None
    if not doc.is_pdf:
        print("  Please choose a PDF file.")
    elif not doc.needs_pass:
        return doc
    elif not ask_password:
        print("  Locked with a password. Choose this PDF alone in the menu to type it.")
    else:
        while password := prompt("This PDF is locked. Its password (Enter = cancel)"):
            if doc.authenticate(password):
                return doc
            print("  That's not the right password.")
    doc.close()
    return None


def pdfs_in(folder: str) -> tuple[list[str], list[str]]:
    """The PDFs of a folder, and those in its subfolders."""
    paths = [f for f in files_in(folder) if f.lower().endswith(".pdf") and not MADE_HERE.search(os.path.splitext(f)[0])]
    here = [path for path in paths if os.path.dirname(path) == folder]
    return here, paths[len(here):]


def choose_pdfs(folder: str) -> list[str]:
    """Those in the subfolders only if the user wants them."""
    here, below = pdfs_in(folder)
    if not here and not below:
        print("  There are no PDFs to convert in that folder.")
        return []
    print(f"  {len(here)} PDF{'s' * (len(here) != 1)} in this folder" + (f", {len(below)} in its subfolders." if below else "."))
    if below and ask_yes_no(f"Convert {'that one' if len(below) == 1 else 'those'}{' too' if here else ''}?", "y"):
        return here + below
    return here


def choose() -> tuple[str, list[str], pymupdf.Document | None]:
    """
    What was chosen (a PDF or a folder), its PDFs, and the first one that opens.
    A file given after the command is used right away.
    """
    given = sys.argv[1:2]
    while True:
        path = typed_path(given.pop() if given else prompt("PDF file, or a folder of PDFs (Enter = cancel)"))
        if not path:
            return "", [], None
        if os.path.isfile(path):
            if doc := open_pdf(path):
                return path, [path], doc
        elif not os.path.isdir(path):
            print(f"  File not found: {path}")
        else:
            paths = choose_pdfs(path)
            for pdf in paths:
                if doc := open_pdf(pdf, ask_password=False):
                    return path, paths, doc


def choose_output(input_path: str, ending: str) -> str:
    """Where to save one file. Never suggests replacing something."""
    folder, name = os.path.split(os.path.splitext(input_path)[0])
    mark, extension = ending[:ending.rindex(".")], ending[ending.rindex("."):]  # "_dark", ".pdf"
    default, number = os.path.join(folder, f"{name}{ending}"), 2
    while os.path.exists(default):
        default, number = os.path.join(folder, f"{name}{mark} ({number}){extension}"), number + 1
    while True:
        answer = prompt("Save to (Enter = same folder)", default)
        out = typed_path(answer if os.sep in answer else os.path.join(folder, answer))  # just a new name
        if os.path.isdir(out):
            out = os.path.join(out, name + ending)
        elif not out.lower().endswith(extension):
            out += extension
        if os.path.realpath(out) == os.path.realpath(input_path):
            print("  That would overwrite the original. Choose another name.")
        elif os.path.exists(out) and not ask_yes_no(f"{os.path.basename(out)} already exists. Replace it?"):
            continue
        elif writable(os.path.dirname(out) or "."):
            return out


def writable(folder: str) -> bool:
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError as e:
        print(f"  Can't use that folder: {e}")
        return False
    if os.access(folder, os.W_OK):
        return True
    print("  That folder can't be written to. Choose another one.")
    return False


def choose_output_folder(source: str, paths: list[str]) -> str:
    """Where to save the PDFs of the folder `source`. Those of its subfolders get the same subfolders there."""
    while True:
        if all(os.path.dirname(path) == source for path in paths):
            folder = prompt("Save them to (Enter = same folder)", source)
        else:
            folder = prompt("Save them to (Enter = next to each PDF)") or source
        if writable(folder := typed_path(folder)):
            return folder


# ─── Converting ──────────────────────────────────────────────────────────────

def move(path: str, to: str) -> None:
    """Files in a folder that is already there are only replaced if they have the same name."""
    if os.path.isdir(path) and os.path.isdir(to):
        for name in os.listdir(path):
            move(os.path.join(path, name), os.path.join(to, name))
    else:
        os.replace(path, to)


def convert_one(doc: pymupdf.Document, out: str, convert: Convert) -> str:
    """The result only appears once it is complete. Returns "made", "skipped" or "failed"."""
    folder = there = os.path.dirname(os.path.abspath(out))
    while not os.path.isdir(there):
        there = os.path.dirname(there)
    try:
        with tempfile.TemporaryDirectory(prefix=".unfinished-", dir=there) as unfinished:
            about = convert(doc, os.path.join(unfinished, os.path.basename(out)))
            os.makedirs(folder, exist_ok=True)  # not before: maybe there is nothing to save
            for name in sorted(os.listdir(unfinished), key=lambda name: name == os.path.basename(out)):  # the result last
                move(os.path.join(unfinished, name), os.path.join(folder, name))
    except NothingToDo as e:
        print(f"  {e}")
        return "skipped"
    except Exception as e:  # a damaged page, a full disk
        print(f"\n  Error: {e}")
        return "failed"
    print(f"  Saved: {out}  ({about})")
    return "made"


def convert_folder(source: str, paths: list[str], folder: str, ending: str, convert: Convert,
                   replace: bool = False) -> dict[str, list[str]]:
    """Convert the PDFs of the folder `source` into `folder`, with the same subfolders."""
    results: dict[str, list[str]] = {"made": [], "there": [], "skipped": [], "failed": []}
    try:
        for number, path in enumerate(paths, 1):
            name = os.path.relpath(path, source)
            out = os.path.join(folder, os.path.splitext(name)[0] + ending)
            if os.path.exists(out) and not replace:
                results["there"].append(name)
                continue
            print(f"\n  [{number}/{len(paths)}] {name}")
            doc = open_pdf(path, ask_password=False)
            if not doc:
                results["failed"].append(name)
                continue
            with doc:
                results[convert_one(doc, out, convert)].append(name)
    except KeyboardInterrupt:
        print("\n  Stopped. Choose the same folder again to do the rest.")
    there, skipped = len(results["there"]), len(results["skipped"])
    print(f"\n  Converted: {len(results['made'])}" + (f", already there: {there}" if there else "")
          + (f", nothing to do: {skipped}" if skipped else ""))
    if results["failed"]:
        print(f"  Not converted: {', '.join(results['failed'])}")
    return results


def run(title: str, about: str, ending: str, setup: Callable[[pymupdf.Document, bool], Convert | None],
        check: Callable[[pymupdf.Document], object] = lambda doc: None) -> None:
    """
    The whole tool. `setup` gets the first PDF and whether there are more, asks its questions
    once, and returns the function that converts a document (or None = cancelled).
    `check` can raise NothingToDo before a single file gets any questions.
    """
    section(title)
    print(f"  {about}")
    print()
    try:
        source, paths, first = choose()
        if not first:
            print("  Cancelled.")
            return
        with first:
            many = len(paths) > 1
            if not many:
                check(first)
            out = choose_output_folder(source, paths) if many else choose_output(paths[0], ending)
            convert = setup(first, many)
            if not convert:
                print("  Cancelled.")
            elif not many:
                convert_one(first, out, convert)
        if convert and many:
            convert_folder(source, paths, out, ending, convert)
    except NothingToDo as e:
        print(f"  {e}")
    except KeyboardInterrupt:
        print("\n  Stopped.")


def megabytes(path: str) -> str:
    return f"{os.path.getsize(path) / (1024 * 1024):.1f} MB"
