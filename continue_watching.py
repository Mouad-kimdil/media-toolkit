#!/usr/bin/env python3
"""Continue the last thing you watched, or pick from the list with the argument "list"."""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import anime
import history
import movies
import watch
from ui import ask_yes_no, prompt_choice, section

SHOWN = 20


def pick() -> dict | None:
    """Let the user choose from what was watched."""
    saved = history.entries()[:SHOWN]
    section("Watched")
    if not saved:
        print("  Nothing yet.")
        return None
    for i, entry in enumerate(saved, 1):
        day = time.strftime("%d %b", time.localtime(entry["time"]))
        print(f"  {i:>2}) {day}  {history.describe(entry)}")
    print()
    choice = prompt_choice("Number to continue, x = clear the list, q = back",
                           [*(str(i) for i in range(1, len(saved) + 1)), "x", "q"], "q")
    if choice == "x" and ask_yes_no("Forget everything that was watched?"):
        history.clear()
        print("  Done.")
    return saved[int(choice) - 1] if choice.isdigit() else None


def main() -> None:
    entry = pick() if "list" in sys.argv[1:] else history.latest()
    if entry:
        watch.resume(entry, anime.tools if entry["title"]["anilist"] else movies.tools)


if __name__ == "__main__":
    main()
