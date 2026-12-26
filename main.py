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

import history
from ui import box, prompt

TITLE = ("Media & PDF Toolkit", "Movies • Anime • Downloads • PDF tools")
TOOLS = {
    "1": ("Watch movies / series", "Search by name, stream or download", "movies.py"),
    "2": ("Watch anime", "Search by name, stream or download", "anime.py"),
    "3": ("Download videos", "YouTube, etc. (one, a playlist or a list)", "video_download.py"),
    "4": ("Convert PDF to text", "Normal and scanned PDFs", "pdf_to_text.py"),
    "5": ("Convert PDF to dark", "Click the look you want", "pdf_dark_mode.py"),
    "6": ("Make scans searchable", "Search and copy text in scanned PDFs", "searchable_pdf.py"),
}


def run_python_script(script_name: str, *args: str) -> None:
    """Run a Python script in this directory."""
    script = os.path.join(SCRIPT_DIR, script_name)
    if not os.path.isfile(script):
        print(f"  Error: {script_name} not found.")
        return
    subprocess.run([sys.executable, script, *args], cwd=SCRIPT_DIR)


def menu_text() -> str:
    """The menu. All widths are calculated, so everything stays lined up when a text changes."""
    names = max(len(name) for name, _, _ in TOOLS.values())
    line = lambda key, name, about: f"{key}) {name:<{names}}   {about}"
    options = [line(key, name, about) for key, (name, about, _) in TOOLS.items()]
    width = max(map(len, options)) + 2
    watched = []
    if unfinished := history.latest():
        watched.append(line("c", "Continue", history.describe(unfinished, room=width - names - 8)))
    if history.entries():
        watched += [line("h", "Watched", "Go on with something you watched"), ""]
    lines = [*watched, *options, "", "q) Quit"]
    return "\n".join([box(TITLE, width), "", *(f"   {o}".rstrip() for o in lines)])


def main_menu() -> bool:
    """Show the menu and run the chosen tool. Returns True if the user quit."""
    while True:
        print(f"\n{menu_text()}\n")
        choice = prompt(" Your choice", "q").lower()
        if choice == "q":
            print("  Bye.")
            return True
        if choice == "c" and history.latest() or choice == "h" and history.entries():
            run_python_script("continue_watching.py", *(["list"] if choice == "h" else []))
            return False
        if choice in TOOLS:
            run_python_script(TOOLS[choice][2])
            return False
        print("  That's not one of the options.")


if __name__ == "__main__":
    while True:
        if main_menu():
            break
        again = prompt("Do something else? (y/n)", "n").strip().lower()
        if again not in ("y", "yes"):
            print("  Bye.")
            break
