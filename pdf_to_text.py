#!/usr/bin/env python3
"""
Convert PDF to text — Extract all text from a PDF and save to a .txt file.
"""

import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
from ui import section, prompt

try:
    import fitz  # PyMuPDF
except ImportError:
    print("  PyMuPDF is required. Run:  pip install PyMuPDF")
    sys.exit(1)


def get_pdf_path() -> str | None:
    path = prompt("Path to the PDF file", "").strip().strip("'\"")
    if not path:
        return None
    path = os.path.expanduser(path)
    if not os.path.isfile(path):
        print(f"  File not found: {path}")
        return get_pdf_path()
    if not path.lower().endswith(".pdf"):
        print("  Please choose a PDF file.")
        return get_pdf_path()
    return path


def get_output_path(input_path: str) -> str:
    base_dir = os.path.dirname(input_path)
    base_name = os.path.splitext(os.path.basename(input_path))[0]
    default = os.path.join(base_dir, f"{base_name}.txt")
    out = prompt("Save text to (Enter = same folder)", default).strip().strip("'\"")
    if not out:
        return default
    out = os.path.expanduser(out)
    if os.path.isdir(out):
        out = os.path.join(out, f"{base_name}.txt")
    elif not out.lower().endswith(".txt"):
        out = (out + ".txt") if not out.endswith(".txt") else out
    return out


def main():
    section("Convert PDF to text")
    print("  Extracts all text from the PDF and saves it to a .txt file.")
    print()
    input_path = get_pdf_path()
    if not input_path:
        print("  Cancelled.")
        return
    output_path = get_output_path(input_path)
    out_dir = os.path.dirname(output_path)
    if out_dir and not os.path.isdir(out_dir):
        os.makedirs(out_dir, exist_ok=True)

    print(f"  Reading: {input_path}")
    try:
        doc = fitz.open(input_path)
        chunks = []
        for i in range(len(doc)):
            page = doc[i]
            chunks.append(page.get_text())
        doc.close()
        text = "\n".join(chunks)
    except Exception as e:
        print(f"  Error: {e}")
        return

    with open(output_path, "w", encoding="utf-8", errors="replace") as f:
        f.write(text)
    print(f"  Saved to: {output_path}")


if __name__ == "__main__":
    main()
