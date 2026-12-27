"""The series you follow: finds out when new episodes are there. Kept only on this computer."""

import dataclasses
import json
import os
import subprocess
import sys
import time
from datetime import date, datetime

import history
from arabic_subs import (Episode, Title, load_anime_details, load_details, parallel, refresh_anime,
                         subtitle_links)

FILE = os.path.expanduser("~/.config/media-toolkit/following.json")
CHECK_EVERY, AFTER_FAILING = 3 * 3600, 600
ASK_AGAIN = 3 * 3600  # subtitles of a new episode often come some hours later
SUBTITLES_FOR = 3  # new episodes per series; the subtitle service limits how much can be asked
PATIENCE = 2.5  # seconds the menu waits for news


def entries() -> list[dict]:
    """Everything followed, in the order it was added."""
    try:
        with open(FILE, encoding="utf-8") as f:
            saved = json.load(f)
        return [e for e in saved if isinstance(e, dict) and "title" in e]
    except (OSError, ValueError, TypeError):
        return []


def _save(saved: list[dict]) -> None:
    try:
        os.makedirs(os.path.dirname(FILE), exist_ok=True)
        temporary = f"{FILE}.{os.getpid()}"
        with open(temporary, "w", encoding="utf-8") as f:
            json.dump(saved, f, ensure_ascii=False)
        os.replace(temporary, FILE)
    except OSError as e:
        print(f"  The list can't be saved: {e}")


def _place(title: Title, episode: Episode) -> list[int]:
    """What episodes are ordered by. The season of a new anime episode is often corrected later."""
    return [0 if title.anilist else episode.season, episode.number]


def is_followed(title: Title) -> bool:
    return any(history.same(e, title) for e in entries())


def follow(title: Title) -> None:
    """Add a series whose episodes are loaded. Those count as known; later ones are new."""
    entry = {
        "title": {**{f.name: getattr(title, f.name) for f in dataclasses.fields(title)}, "episodes": []},
        "known": _place(title, title.episodes[-1]) if title.episodes else [0, 0], "new": [], "checked": time.time(),
    }
    _save([*(e for e in entries() if not history.same(e, title)), entry])


def unfollow(title: Title) -> None:
    _save([e for e in entries() if not history.same(e, title)])


def seen(title: Title) -> None:
    """The new episodes are no longer new, for example because they were watched somewhere else."""
    saved = entries()
    for entry in saved:
        if history.same(entry, title) and entry["new"]:
            entry["known"], entry["new"] = _place(title, Episode(**entry["new"][-1]["episode"])), []
    _save(saved)


def new_episodes(entry: dict) -> list[dict]:
    """What came out since, after the last one you watched: {"episode": …, "subtitles": …}."""
    title = Title(**entry["title"])
    watched = [_place(title, Episode(season=int(s), number=int(n)))
               for s, n in (key.split(":") for key in history.watched(title))]
    last = max(watched, default=[0, 0])
    return [n for n in entry["new"] if _place(title, Episode(**n["episode"])) > last]


# ─── Looking for news ────────────────────────────────────────────────────────

def _subtitles(episode: Episode) -> str:
    """"arabic", "english" (can be translated), "none", or "" if it's not known."""
    links = subtitle_links(episode.subtitle_id, ASK_AGAIN) if episode.subtitle_id else {"ara": [], "eng": []}
    return "" if links is None else "arabic" if links["ara"] else "english" if links["eng"] else "none"


def _check(entry: dict) -> dict:
    """The entry with what is new. If the services can't be reached, it is asked again soon."""
    title = Title(**entry["title"])
    if title.anilist:
        refresh_anime(title)
    if not (load_anime_details(title) if title.anilist else load_details(title)) and not title.not_out_yet:
        return {**entry, "checked": time.time() - CHECK_EVERY + AFTER_FAILING}
    new = [{"episode": dataclasses.asdict(e), "subtitles": ""} for e in title.episodes if _place(title, e) > entry["known"]]
    for n in new[:SUBTITLES_FOR]:
        n["subtitles"] = _subtitles(Episode(**n["episode"]))
    title.episodes = []
    return {**entry, "title": dataclasses.asdict(title), "checked": time.time(), "new": new}


def check(everything: bool = False) -> None:
    """Ask for new episodes of all series that weren't asked about lately."""
    due = [e for e in entries() if everything or time.time() - e["checked"] > CHECK_EVERY]
    results = parallel(_check, due)
    if results:
        saved = entries()  # again, because the list may have been changed meanwhile
        for i, entry in enumerate(saved):
            title = Title(**entry["title"])
            saved[i] = next((r for r in results if history.same(r, title) and r["known"] == entry["known"]), entry)
        _save(saved)


def check_in_background() -> None:
    """Start looking for news if it is time to, and give it a moment, so that the menu can show it."""
    if any(time.time() - e["checked"] > CHECK_EVERY for e in entries()):
        looking = subprocess.Popen([sys.executable, os.path.abspath(__file__)], start_new_session=True,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            looking.wait(PATIENCE)
        except subprocess.TimeoutExpired:
            pass  # it goes on, and the next menu shows what it found


# ─── Telling about it ────────────────────────────────────────────────────────

SUBTITLE_NEWS = {"arabic": ", Arabic subtitles ready", "english": ", Arabic by translation",
                 "none": ", no subtitles yet", "": ""}


def _day(seconds: float) -> str:
    """For example "tomorrow at 17:30". Some series only have a day, which is stored as midnight."""
    when = datetime.fromtimestamp(seconds)
    days = (when.date() - date.today()).days
    if days in (0, 1):
        return ("today", "tomorrow")[days] + (f" at {when:%H:%M}" if seconds % 86400 else "")
    return f"on {when:%a %d %b}" + (f" {when.year}" if days > 300 else "")


def describe(entry: dict) -> str:
    """For example "episode 5 is new, Arabic subtitles ready"."""
    new = new_episodes(entry)
    if new:
        first, last = new[0]["episode"]["number"], new[-1]["episode"]["number"]
        what = f"episode {first} is new" if len(new) == 1 else f"{len(new)} new episodes ({first}–{last})"
        return what + SUBTITLE_NEWS[new[0]["subtitles"]]
    upcoming = entry["title"].get("upcoming")
    if upcoming and upcoming["time"] > time.time():
        return f"episode {upcoming['number']} comes {_day(upcoming['time'])}"
    return "nothing new" if any(entry["known"]) or entry["new"] else "not out yet"


def summary(room: int = 200) -> str:
    """One line for the menu."""
    saved = entries()
    news = [(e["title"]["name"], describe(e)) for e in saved if new_episodes(e)]
    if not news:
        return "Series you follow, nothing new" if saved else "Hear about new episodes of a series"
    if len(news) == 1:
        name, what = news[0]
        if len(name) + len(what) + 2 > room:
            what = what.split(",")[0]
        if len(name) + len(what) + 2 > room:
            name = name[:max(5, room - len(what) - 3)].rstrip() + "…"
        return f"{name}: {what}"
    text = f"New episodes: {', '.join(name for name, _ in news)}"
    return text if len(text) <= room else text[:room - 1].rstrip(" ,") + "…"


if __name__ == "__main__":
    check()
