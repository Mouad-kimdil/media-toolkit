#!/usr/bin/env python3
"""My list: the series you follow, and their new episodes."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import anime
import following
import history
import movies
import watch
from arabic_subs import (Title, load_anime_details, load_details, refresh_anime, search_anime,
                         search_movies_and_series)
from picker import pick_episodes, pick_season, pick_title
from ui import prompt_choice, section


def _load(title: Title) -> bool:
    if title.anilist:
        refresh_anime(title)
    return load_anime_details(title) if title.anilist else load_details(title)


def add() -> None:
    what = prompt_choice("1 = a series, 2 = an anime", ["1", "2"], "2")
    title = pick_title("anime" if what == "2" else "series", search_anime if what == "2" else search_movies_and_series)
    if not title:
        return
    if title.kind == "movie":
        print("  Only series can be followed.")
    elif _load(title) or title.not_out_yet:
        following.follow(title)
        print(f"  {title.name} is on your list.")
    else:
        print("  The episode list couldn't be loaded. Try again later.")


def show(entry: dict) -> None:
    """Watch the new episode of a series, or another one."""
    title = Title(**entry["title"])
    new = following.new_episodes(entry)
    options = [("Choose an episode", "choose"), ("Remove it from the list", "remove")]
    if new:
        options = [(f"Watch episode {new[0]['episode']['number']}", "new"), options[0],
                   ("I've seen what is new", "seen"), options[1]]
    section(title.name)
    about = following.describe(entry)
    print(f"  {about[0].upper()}{about[1:]}.\n")
    for i, (text, _) in enumerate(options, 1):
        print(f"  {i}) {text}")
    print()
    choice = prompt_choice("Choose, or q to go back", [*(str(i) for i in range(1, len(options) + 1)), "q"], "1")
    action = options[int(choice) - 1][1] if choice != "q" else ""
    if action == "seen":
        following.seen(title)
    elif action == "remove":
        following.unfollow(title)
        print(f"  {title.name} is no longer on your list.")
    elif action and not _load(title):
        print("  No episode is out yet." if title.not_out_yet else "  The episode list couldn't be loaded. Try again later.")
    elif action:
        number = new[0]["episode"]["number"] if action == "new" else 0
        season = new[0]["episode"]["season"] if action == "new" else 0
        picked = [e for e in title.episodes if e.number == number and (title.anilist or e.season == season)]
        picked = picked or pick_episodes(pick_season(title), allow_range=False, watched=history.watched(title))
        if picked:
            watch.watch(title, picked[0], (anime if title.anilist else movies).tools(title))


def main() -> None:
    while True:
        saved = following.entries()
        section("My list")
        for i, entry in enumerate(saved, 1):
            print(f"  {i:>2}) {entry['title']['name']} — {following.describe(entry)}")
        if not saved:
            print("  Nothing yet. Add a series, and the menu tells you when a new episode is out.")
        print()
        choice = prompt_choice(f"{'Number, ' if saved else ''}a = add a series, {'u = look for news now, ' if saved else ''}q = back",
                               [*(str(i) for i in range(1, len(saved) + 1)), "a", "u", "q"], "q")
        if choice == "q":
            return
        if choice == "a":
            add()
        elif choice == "u":
            print("  Looking for new episodes…")
            following.check(everything=True)
        else:
            show(saved[int(choice) - 1])


if __name__ == "__main__":
    main()
