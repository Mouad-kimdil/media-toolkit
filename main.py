#!/usr/bin/env python3
"""
Media & PDF Toolkit — Main entry.
Choose what you want to do: watch movies, watch anime, download videos,
convert PDF to text, or convert PDF to dark mode.
"""

import os
import subprocess
import sys

# Ensure we can import from this directory
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from ui import section, prompt, prompt_choice


def run_python_script(script_name: str) -> None:
    """Run a Python script in this directory."""
    script = os.path.join(SCRIPT_DIR, script_name)
    if not os.path.isfile(script):
        print(f"  Error: {script_name} not found.")
        return
    subprocess.run([sys.executable, script], cwd=SCRIPT_DIR)


def main_menu() -> bool:
    """Show menu and run chosen tool. Returns True if user quit, False if they ran a tool."""
    print()
    print("  ╭─────────────────────────────────────────────────────╮")
    print("  │           Media & PDF Toolkit                        │")
    print("  │  Movies • Anime • Downloads • PDF tools              │")
    print("  ╰─────────────────────────────────────────────────────╯")
    section("What do you want to do?")
    print("  1) Watch movies / series   — Search by name, stream or download")
    print("  2) Watch anime            — Search by name, stream or download")
    print("  3) Download videos        — YouTube, etc. (single or playlist)")
    print("  4) Convert PDF to text    — Extract text from a PDF file")
    print("  5) Convert PDF to dark    — Create a dark-mode version of a PDF")
    print("  q) Quit")
    print()
    choice = prompt("Enter 1–5 or q", "q").strip().lower() or "q"
    if choice == "q":
        print("  Bye.")
        return True
    if choice == "1":
        run_python_script("movies.py")
        return False
    if choice == "2":
        run_python_script("anime.py")
        return False
    if choice == "3":
        run_python_script("video_download.py")
        return False
    if choice == "4":
        run_python_script("pdf_to_text.py")
        return False
    if choice == "5":
        run_python_script("pdf_dark_mode.py")
        return False
    print("  Invalid choice.")
    return main_menu()


if __name__ == "__main__":
    while True:
        if main_menu():
            break
        again = prompt("Do something else? (y/n)", "n").strip().lower()
        if again not in ("y", "yes"):
            print("  Bye.")
            break
