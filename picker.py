"""Menus shared by movies and anime."""

import re
import urllib.parse
import webbrowser

import following
import skip_songs
from arabic_subs import Episode, Title, simplify
from ui import prompt, prompt_choice, section

LIST_LIMIT = 60  # longer seasons are shown as a range
NO_NAME = re.compile(r"\s*(?:(?:episode|ep)\b\.?)?\s*#?[\d.]*\s*|\s*tb[ad]\s*", re.I)  # "", "Episode 5", "Episode #1.5", "TBA"


def rival_names(picked: Title, titles: list[Title]) -> list[str]:
    """Names like "Naruto: Shippuden" that must not be mistaken for the picked "Naruto"."""
    own = [simplify(n) for n in picked.names]
    return [n for t in titles if t is not picked for n in t.names
            if simplify(n) not in own and any(o in simplify(n) for o in own if o)]


def pick_title(what: str, search) -> Title | None:
    """Search until the user picks a title. An empty search goes back to the menu."""
    while True:
        section(f"Search {what}")
        query = prompt("Name (Enter = back to menu)").strip()
        if not query:
            return None
        print("  Searching…")
        titles = search(query)
        if titles is None:
            print("  The search service can't be reached. Check your connection and try again.")
            continue
        if not titles:
            print("  Nothing found with that name.")
            continue
        section("Pick a title")
        for i, t in enumerate(titles, 1):
            details = ", ".join(d for d in (t.label, t.year) if d)
            print(f"  {i}) {t.name} ({details})")
        print()
        choices = [str(i) for i in range(1, len(titles) + 1)]
        choice = prompt_choice("Number, or s to search again", [*choices, "s"], "1")
        if choice != "s":
            picked = titles[int(choice) - 1]
            picked.rivals = rival_names(picked, titles)
            return picked


def pick_season(title: Title) -> list[Episode]:
    """Return the episodes of the season the user picks."""
    seasons = sorted({e.season for e in title.episodes})
    season = seasons[0]
    if len(seasons) > 1:
        choices = [str(s) for s in seasons]
        season = int(prompt_choice(f"Season ({choices[0]}–{choices[-1]})", choices, choices[0]))
    return [e for e in title.episodes if e.season == season]


def parse_episodes(raw: str, episodes: list[Episode]) -> list[Episode]:
    """Turn '5' or '1-3' into episodes. Empty list if it isn't valid."""
    first, dash, last = (part.strip() for part in raw.partition("-"))
    if not first.isdigit() or (dash and not last.isdigit()):
        return []
    low, high = int(first), int(last) if dash else int(first)
    return [e for e in episodes if low <= e.number <= high]


def pick_episodes(episodes: list[Episode], allow_range: bool, watched: set[str] = frozenset()) -> list[Episode]:
    """
    Let the user pick from all the episodes. Empty list = go back. `watched` ones get a mark.
    A list only helps with names to read. The catalogue has none for many series: those get one line.
    """
    section("Choose episode")
    if len(episodes) <= LIST_LIMIT and not all(NO_NAME.fullmatch(e.name) for e in episodes):
        for e in episodes:
            mark = "✓ watched" if f"{e.season}:{e.number}" in watched else ""
            print(f"  {e.number}) {e.name}  {mark}".rstrip())
    else:
        first, last = episodes[0].number, episodes[-1].number
        print(f"  Episodes {first}–{last}" if first != last else f"  Episode {first}")
        seen = [e.number for e in episodes if f"{e.season}:{e.number}" in watched]
        if seen:
            print(f"  Last watched: {seen[-1]}")
    print()
    example = "e.g. 5 or 1-3" if allow_range else "e.g. 5"
    while True:
        raw = prompt(f"Episode ({example}, Enter = back)").strip()
        if not raw:
            return []
        picked = parse_episodes(raw, episodes)
        if picked and (len(picked) == 1 or allow_range):
            return picked
        print("  That's not one of the listed episodes.")


def pick_action(title: Title) -> str:
    """Return 'watch', 'download', 'subtitles' or 'browser'. The list and the songs are settled here."""
    while True:
        followed = following.is_followed(title)
        options = ["Watch now", "Download, with the Arabic subtitles",
                   "Save only the Arabic subtitles (for a video you already have)", "Search for it in the browser"]
        if title.kind == "series":
            options.append("Remove it from my list" if followed else "Put it on my list, to hear about new episodes")
        if title.kind == "series" and title.anilist:
            options.append(f"Skip the opening and ending songs: {skip_songs.HOW[skip_songs.how()]} (6 = change)")
        section("What do you want to do?")
        for i, option in enumerate(options, 1):
            print(f"  {i}) {option}")
        choice = prompt_choice(f"Choose 1–{len(options)}", [str(i) for i in range(1, len(options) + 1)], "1")
        if choice == "5":
            (following.unfollow if followed else following.follow)(title)
        elif choice == "6":
            skip_songs.change()
        else:
            return {"1": "watch", "2": "download", "3": "subtitles", "4": "browser"}[choice]


def open_search(text: str) -> None:
    """Open a web search in the browser."""
    if webbrowser.open("https://www.google.com/search?q=" + urllib.parse.quote(text)):
        print("  Opened a web search in your browser.")
    else:
        print(f"  Couldn't open a browser. Search for: {text}")
