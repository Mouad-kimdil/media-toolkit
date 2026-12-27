"""Remembers what was watched and where it was stopped. Kept only on this computer."""

import dataclasses
import json
import os
import time

FILE = os.path.expanduser("~/.config/media-toolkit/history.json")
LIMIT = 100  # titles
FINISHED = 0.92  # the rest is usually credits
TOO_SHORT = 30  # seconds; opened by mistake, or just to look


def entries() -> list[dict]:
    """Everything watched, newest first."""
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
            json.dump(saved[:LIMIT], f, ensure_ascii=False)
        os.replace(temporary, FILE)
    except OSError:
        pass  # watching matters more than remembering it


def clear() -> None:
    _save([])


def same(entry: dict, title) -> bool:
    """Is a saved entry about this title?"""
    other = entry["title"]
    if title.anilist or other.get("anilist"):
        return (title.anilist or {}).get("id") == (other.get("anilist") or {}).get("id")
    if title.imdb_id:
        return title.imdb_id == other["imdb_id"]
    return (title.name, title.kind, title.year) == (other["name"], other["kind"], other["year"])


def _key(episode) -> str:
    return f"{episode.season}:{episode.number}" if episode else ""


def watched(title) -> set[str]:
    """Finished episodes of a title, as "season:number"."""
    return next((set(e["watched"]) for e in entries() if same(e, title)), set())


def record(title, episode, name: str, source, position: float = 0, duration: float = 0, finished: bool = False) -> bool:
    """Remember where a movie or an episode was stopped. Returns True if it was watched to the end."""
    finished = finished or bool(duration) and position >= FINISHED * duration
    if duration and not finished and position < TOO_SHORT:
        return False
    saved = entries()
    done = watched(title) | ({_key(episode)} if finished else set())
    episodes = title.episodes
    following = episodes[episodes.index(episode) + 1:][:1] if episode in episodes else []
    entry = {
        "title": {**{f.name: getattr(title, f.name) for f in dataclasses.fields(title)}, "episodes": []},
        "episode": dataclasses.asdict(episode) if episode else None,
        "next": dataclasses.asdict(following[0]) if following else None,
        "name": name, "position": 0 if finished else position, "finished": finished, "watched": sorted(done),
        "source": {"label": source.label, "kind": source.kind, "url": source.url}, "time": time.time(),
    }
    _save([entry, *(e for e in saved if not same(e, title))])
    return finished


def clock(seconds: float) -> str:
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"


def is_open(entry: dict) -> bool:
    """Is there something left to watch?"""
    return not entry["finished"] or bool(entry["next"])


def describe(entry: dict, room: int = 200) -> str:
    """For example "Frieren - Episode 3, at 12:40". Only the title is shortened if there is no room."""
    title = entry["title"]["name"]
    episode = entry["name"].removeprefix(title)
    if entry["finished"]:
        end = f", next: episode {entry['next']['number']}" if entry["next"] else f"{episode}, finished"
    elif entry["position"]:
        end = f"{episode}, at {clock(entry['position'])}"
    else:
        end = f"{episode}, on {entry['source']['label'].split(' — ')[0]}"
    if len(title + end) > room:
        title = title[:max(5, room - len(end) - 1)].rstrip() + "…"
    return title + end


def latest() -> dict | None:
    """What "continue" would play."""
    return next((e for e in entries() if is_open(e)), None)
