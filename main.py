#!/usr/bin/env python3
"""
Media & PDF Toolkit — Main entry.
Shows the menu, or goes straight to a file, folder or link given after the command.
"""

import os
import subprocess
import sys

# Ensure we can import from this directory
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import following
import history
from players import VIDEO_EXTENSIONS
from ui import box, files_in, prompt, prompt_choice, typed_path

TITLE = ("Media & PDF Toolkit", "Movies • Anime • Downloads • PDF tools")
TOOLS = {
    "1": ("Watch movies / series", "Search by name, stream or download", "movies.py"),
    "2": ("Watch anime", "Search by name, stream or download", "anime.py"),
    "w": ("Watch a link", "A video or a whole playlist, in Arabic", "watch_link.py"),
    "3": ("Download videos", "YouTube, etc. (one, a playlist or a list)", "video_download.py"),
    "4": ("Convert PDF to text", "Normal and scanned PDFs", "pdf_to_text.py"),
    "5": ("Convert PDF to dark", "Click the look you want", "pdf_dark_mode.py"),
    "6": ("Make scans searchable", "Search and copy text in scanned PDFs", "searchable_pdf.py"),
    "7": ("Convert PDF to EPUB", "A book that fits your phone", "pdf_to_epub.py"),
    "8": ("Subtitles for your video", "Arabic, for a file you already have", "video_subtitles.py"),
    "9": ("Subtitle look", "Size, letters and background, by clicking", "choose_look.py"),
    "0": ("Check-up", "Find out what is broken, and fix it", "check_up.py"),
}
PDF_TOOLS = ("4", "5", "6", "7")
VIDEO_TOOLS = ("8",)
COMMANDS = ("text", "dark", "searchable", "epub")  # the PDF tools without questions, for scripts


def run_python_script(script_name: str, *args: str) -> int:
    """Run a Python script in this directory. Returns its exit code."""
    script = os.path.join(SCRIPT_DIR, script_name)
    if not os.path.isfile(script):
        print(f"  Error: {script_name} not found.")
        return 1
    with subprocess.Popen([sys.executable, script, *args], cwd=SCRIPT_DIR) as tool:
        while True:
            try:
                return tool.wait()
            except KeyboardInterrupt:
                pass  # the tool got the same Ctrl+C, and may still save what it has


def menu_text() -> str:
    """The menu. All widths are calculated, so everything stays lined up when a text changes."""
    names = max(len(name) for name, _, _ in TOOLS.values())
    line = lambda key, name, about: f"{key}) {name:<{names}}   {about}"
    options = [line(key, name, about) for key, (name, about, _) in TOOLS.items()]
    width = max(map(len, options)) + 2
    room = width - names - 8
    yours = []
    if unfinished := history.latest():
        yours.append(line("c", "Continue", history.describe(unfinished, room)))
    if history.entries():
        yours.append(line("h", "Watched", "Go on with something you watched"))
    yours.append(line("l", "My list", following.summary(room)))
    lines = [*yours, "", *options, "", "q) Quit"]
    return "\n".join([box(TITLE, width), "", *(f"   {o}".rstrip() for o in lines)])


def run_choice(choice: str) -> bool:
    """Run what belongs to a key of the menu. False = there is nothing for it."""
    if choice == "l":
        run_python_script("my_list.py")
    elif choice == "c" and history.latest() or choice == "h" and history.entries():
        run_python_script("continue_watching.py", *(["list"] if choice == "h" else []))
    elif choice in TOOLS:
        run_python_script(TOOLS[choice][2])
    else:
        return False
    return True


def main_menu() -> bool:
    """Show the menu and run the chosen tool. Returns True if the user quit."""
    while True:
        following.check_in_background()
        print(f"\n{menu_text()}\n")
        choice = prompt(" Your choice", "q").lower()
        if choice == "q":
            print("  Bye.")
            return True
        if run_choice(choice):
            return False
        print("  That's not one of the options.")


def is_link(text: str) -> bool:
    return "://" in text or text.lower().startswith("www.")


def tools_for(path: str) -> tuple[str, ...]:
    """Keys of the tools that can do something with a file or folder."""
    names = [name.lower() for name in (files_in(path) if os.path.isdir(path) else [path])]
    return (PDF_TOOLS * any(name.endswith(".pdf") for name in names)
            + VIDEO_TOOLS * any(name.endswith(VIDEO_EXTENSIONS) for name in names))


def open_directly(given: list[str]) -> None:
    """What was typed after the command: links, a file, a folder, or a key of the menu."""
    if all(map(is_link, given)):
        run_python_script("video_download.py", *given)
        return
    path = typed_path(given[0])
    if given[0] in COMMANDS and (len(given) > 1 or not os.path.exists(path)):
        sys.exit(run_python_script("pdf_commands.py", *given))
    if len(given) > 1:
        print("  Please give one file or folder (or several links) at a time.")
    elif not os.path.exists(path):
        if not run_choice(given[0].lower()):
            print(f"  File not found: {path}")
    elif not (keys := tools_for(path)):
        print("  The toolkit can open PDFs, videos, folders of them, and links to videos.")
    elif len(keys) == 1:
        run_python_script(TOOLS[keys[0]][2], path)
    else:
        print(f"\n  {os.path.basename(path)}\n")
        for i, key in enumerate(keys, 1):
            print(f"  {i}) {TOOLS[key][0]}")
        choice = prompt_choice("What do you want to do? (q = quit)", [*map(str, range(1, len(keys) + 1)), "q"], "q")
        if choice != "q":
            run_python_script(TOOLS[keys[int(choice) - 1]][2], path)


def main() -> None:
    if sys.argv[1:]:
        open_directly(sys.argv[1:])
        return
    while not main_menu():
        if prompt("Do something else? (y/n)", "n").lower() not in ("y", "yes"):
            print("  Bye.")
            break


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n  Bye.")
