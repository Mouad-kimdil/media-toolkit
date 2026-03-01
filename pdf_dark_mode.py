#!/usr/bin/env python3
"""
Convert PDF to dark mode — Create a dark-background version of a PDF
with readable text. Uses PyMuPDF.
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


def convert_pdf_to_dark_mode(input_path: str, output_path: str, brightness: float = 0.08, contrast: float = 1.4) -> bool:
    try:
        doc = fitz.open(input_path)
        total = len(doc)
        print(f"  Processing {total} page(s)...")
        for page_num in range(total):
            page = doc[page_num]
            print(f"  Page {page_num + 1}/{total}")
            mat = fitz.Matrix(3.0, 3.0)
            pix = page.get_pixmap(matrix=mat, alpha=False, annots=True)
            for y in range(pix.height):
                for x in range(pix.width):
                    pixel = pix.pixel(x, y)
                    if len(pixel) >= 3:
                        r, g, b = pixel[0], pixel[1], pixel[2]
                        if r + g + b > 600:
                            new_r = int(brightness * 255)
                            new_g = int(brightness * 255)
                            new_b = int(brightness * 255)
                        else:
                            new_r = min(255, int((255 - r) * contrast))
                            new_g = min(255, int((255 - g) * contrast))
                            new_b = min(255, int((255 - b) * contrast))
                        if len(pixel) == 4:
                            pix.set_pixel(x, y, (new_r, new_g, new_b, pixel[3]))
                        else:
                            pix.set_pixel(x, y, (new_r, new_g, new_b))
            page.clean_contents()
            page.insert_image(page.rect, pixmap=pix)
            pix = None
        doc.save(output_path, garbage=4, deflate=True, clean=True, pretty=True)
        doc.close()
        return True
    except Exception as e:
        print(f"  Error: {e}")
        return False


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
    default = os.path.join(base_dir, f"{base_name}_dark.pdf")
    out = prompt("Save dark-mode PDF to (or Enter for default)", default).strip().strip("'\"")
    if not out:
        return default
    out = os.path.expanduser(out)
    if os.path.isdir(out):
        out = os.path.join(out, f"{base_name}_dark.pdf")
    elif not out.lower().endswith(".pdf"):
        out = out + ".pdf" if not out.endswith(".pdf") else out
    out_dir = os.path.dirname(out)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    return out


def main():
    section("Convert PDF to dark mode")
    print("  Creates a dark-background version of your PDF for easier reading at night.")
    print()
    input_path = get_pdf_path()
    if not input_path:
        print("  Cancelled.")
        return
    output_path = get_output_path(input_path)
    section("Quality (optional)")
    print("  Background brightness: 0.05–0.2 (default 0.08)")
    print("  Text contrast: 1.0–2.0 (default 1.4)")
    print()
    try:
        b = prompt("Brightness", "0.08").strip() or "0.08"
        c = prompt("Contrast", "1.4").strip() or "1.4"
        brightness = float(b)
        contrast = float(c)
    except ValueError:
        brightness, contrast = 0.08, 1.4
        print("  Using defaults: 0.08, 1.4")
    print()
    print("  Converting…")
    if convert_pdf_to_dark_mode(input_path, output_path, brightness, contrast):
        size_mb = os.path.getsize(output_path) / (1024 * 1024)
        print(f"  Saved: {output_path}  ({size_mb:.1f} MB)")
    else:
        print("  Conversion failed.")


if __name__ == "__main__":
    main()
