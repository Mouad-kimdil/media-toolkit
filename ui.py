"""Shared UI helpers for all tools. Works on macOS and Linux terminals."""

import os
import re
import sys


class PipedAnswers:
    """
    Answers sent by a script instead of typed. This takes one line at a time and leaves the others
    for the tool that the menu starts. Python's own stdin takes them all at once.
    """
    def readline(self, size: int = -1) -> str:
        line = b""
        while not line.endswith(b"\n") and (letter := os.read(0, 1)):
            line += letter
        return line.decode("utf-8", "replace")

    def isatty(self) -> bool:
        return False

    def fileno(self) -> int:
        return 0


if not sys.stdin.isatty():
    sys.stdin = PipedAnswers()


def section(title: str) -> None:
    """Print a section header."""
    width = min(60, len(title) + 8)
    line = "─" * width
    print()
    print(line)
    print(f"  {title}")
    print(line)


def box(lines: tuple[str, ...], width: int = 0) -> str:
    """A frame around centred lines, at least `width` wide."""
    width = max(width, *(len(line) + 4 for line in lines))
    rows = ["╭" + "─" * width + "╮", *(f"│{line:^{width}}│" for line in lines), "╰" + "─" * width + "╯"]
    return "\n".join(f"  {row}" for row in rows)


def prompt(text: str, default: str = "") -> str:
    """Prompt with optional default; returns stripped input or default."""
    if default:
        display = f"{text} [{default}]"
    else:
        display = text
    try:
        raw = input(f"  {display}: ").strip()
    except EOFError:
        return default
    return raw if raw else default


def typed_path(answer: str) -> str:
    """
    A path as typed, pasted in quotes, or dragged into the terminal (My\\ Book.pdf).
    Relative ones start from the folder the toolkit was started in.
    """
    path = os.path.expanduser(answer.strip().strip("'\""))
    if not path:
        return ""
    start = os.environ.get("TOOLKIT_FROM", "")
    full = os.path.join(start, path)
    return os.path.normpath(full if os.path.exists(full) else os.path.join(start, re.sub(r"\\(.)", r"\1", path)))


def files_in(folder: str) -> list[str]:
    """All the files of a folder, then those of the folders in it, without the hidden ones."""
    found = []
    for parent, folders, files in os.walk(folder):
        folders[:] = sorted(f for f in folders if not f.startswith("."))
        found += [os.path.join(parent, f) for f in sorted(files) if not f.startswith(".")]
    return found


def prompt_choice(text: str, choices: list[str], default: str = "") -> str:
    """Prompt until user enters one of the choices (or default). Case-insensitive."""
    choices_lower = [c.lower() for c in choices]
    default_lower = default.lower() if default else None
    while True:
        raw = prompt(text, default).strip().lower()
        if not raw and default_lower:
            return default
        if raw in choices_lower:
            return raw
        print(f"  Please enter one of: {', '.join(choices)}")


def ask_yes_no(text: str, default: str = "n") -> bool:
    """Ask a yes/no question."""
    return prompt_choice(f"{text} (y/n)", ["y", "n", "yes", "no"], default) in ("y", "yes")


def ask_folder(text: str, default: str = "~/Downloads") -> str | None:
    """
    Ask for a folder, creating it if needed. Returns None if it can't be created.
    A name like "Movies" means the one in the home folder, not in this project.
    """
    answer = os.path.expanduser(prompt(text, os.path.expanduser(default)).strip("'\""))
    path = os.path.normpath(os.path.join(os.path.expanduser("~"), answer))
    try:
        os.makedirs(path, exist_ok=True)
    except OSError as e:
        print(f"  Can't use that folder: {e}")
        return None
    return path
