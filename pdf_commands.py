#!/usr/bin/env python3
"""
The PDF tools in one line and without questions, for scripts and other programs:
toolkit text ~/Books --subfolders --to ~/Texts
Exit code: 0 = done, 1 = something failed, 2 = the command is wrong, 3 = there was nothing to convert.
"""

import argparse
import contextlib
import os
import sys
from collections.abc import Callable

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pdf_files
import pdf_to_epub
import pdf_to_text
import scans
from pdf_dark_mode import STYLES, convert_pdf_to_dark_mode
from searchable_pdf import make_searchable
from ui import typed_path

DONE, FAILED, NOTHING, STOPPED = 0, 1, 3, 130  # 2 comes from argparse
TOOLS = {
    "text": (".txt", "save the text and the pictures"),
    "dark": ("_dark.pdf", "make a dark version"),
    "searchable": ("_searchable.pdf", "make the text of a scanned PDF searchable"),
    "epub": (".epub", "make a book for a phone or e-reader"),
}
LANGUAGES = {name.lower(): codes for name, codes in scans.LANGUAGES.values()}
LOOKS = {style.name.lower().replace(" ", "-"): style for style in STYLES.values()}


def extension(ending: str) -> str:
    return ending[ending.rindex("."):]


def read_command(given: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser("toolkit", description="Without these words, toolkit shows its menu.")
    tools = parser.add_subparsers(dest="tool", required=True)
    for tool, (ending, about) in TOOLS.items():
        options = tools.add_parser(tool, help=about, description=about.capitalize() + ", without any questions.")
        options.add_argument("path", help="a PDF, or a folder of PDFs")
        options.add_argument("--to", metavar="PLACE", help=f"a folder, or a file name that ends in {extension(ending)} "
                                                           "(default: next to each PDF)")
        options.add_argument("--subfolders", action="store_true", help="also the PDFs in the subfolders")
        options.add_argument("--replace", action="store_true", help="make results again that are already there")
        if tool != "dark":
            options.add_argument("--language", type=str.lower, choices=LANGUAGES, required=tool == "searchable",
                                 help="read scanned pages in this language")
        if tool in ("dark", "searchable"):
            options.add_argument("--look", type=str.lower, choices=LOOKS, default="dark-gray" if tool == "dark" else None,
                                 help="default: dark-gray" if tool == "dark" else "make the pages dark too")
    return parser.parse_args(given)


def converter(command: argparse.Namespace) -> pdf_files.Convert:
    if command.tool == "dark":
        return lambda doc, out: convert_pdf_to_dark_mode(doc, out, LOOKS[command.look])
    languages = LANGUAGES.get(command.language, ())
    if command.tool == "searchable":
        return lambda doc, out: make_searchable(doc, out, languages, LOOKS.get(command.look), keep=False)
    convert = pdf_to_text.convert if command.tool == "text" else pdf_to_epub.convert
    return lambda doc, out: convert(doc, out, languages)


def progress_apart(work: Callable) -> Callable:
    """Numbers that count up go to stderr, so the output has only the results."""
    def quiet(*args):
        with contextlib.redirect_stdout(sys.stderr):
            return work(*args)
    return quiet


def convert_file(path: str, to: str, ending: str, replace: bool, convert: pdf_files.Convert) -> int:
    out = os.path.join(os.path.dirname(path), os.path.splitext(os.path.basename(path))[0] + ending)
    if to.lower().endswith(extension(ending)) and not os.path.isdir(to):
        out = to
    elif to:
        out = os.path.join(to, os.path.basename(out))
    if os.path.realpath(out) == os.path.realpath(path):
        print("  That would overwrite the original. Give another name.")
        return FAILED
    if os.path.exists(out) and not replace:
        print(f"  Already there: {out}  (add --replace to make it again)")
        return DONE
    if not pdf_files.writable(os.path.dirname(out) or "."):
        return FAILED
    doc = pdf_files.open_pdf(path, ask_password=False)
    if not doc:
        return FAILED
    with doc:
        return {"made": DONE, "skipped": NOTHING, "failed": FAILED}[pdf_files.convert_one(doc, out, convert)]


def convert_folder(source: str, to: str, ending: str, subfolders: bool, replace: bool, convert: pdf_files.Convert) -> int:
    here, below = pdf_files.pdfs_in(source)
    if below and not subfolders:
        print(f"  Left out: {len(below)} in its subfolders (add --subfolders to convert them)")
    paths = here + below * subfolders
    if not paths:
        print("  There are no PDFs to convert in that folder.")
        return NOTHING
    if not pdf_files.writable(to or source):
        return FAILED
    results = pdf_files.convert_folder(source, paths, to or source, ending, convert, replace)
    if sum(map(len, results.values())) < len(paths):
        return STOPPED
    return FAILED if results["failed"] else DONE if results["made"] or results["there"] else NOTHING


def main() -> int:
    command = read_command(sys.argv[1:])
    sys.stdin = open(os.devnull)  # nobody is there to answer, so nothing may wait for it
    path, to, (ending, _) = typed_path(command.path), typed_path(command.to or ""), TOOLS[command.tool]
    if not os.path.exists(path):
        print(f"  File not found: {path}")
        return FAILED
    if getattr(command, "language", None) and not progress_apart(scans.prepare)(LANGUAGES[command.language]):
        return FAILED
    convert = progress_apart(converter(command))
    if os.path.isdir(path):
        return convert_folder(path, to, ending, command.subfolders, command.replace, convert)
    return convert_file(path, to, ending, command.replace, convert)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n  Stopped.")
        sys.exit(STOPPED)
