"""Your own links. The list of a whole series is pasted once, and then used for all its episodes."""

import json
import os
import re

import video_download
from arabic_subs import Episode, Title, parallel
from sources import Source, episode_in, overall_number
from ui import prompt

FILE = os.path.expanduser("~/.config/media-toolkit/links.json")
LONGEST = 500  # videos of a list
SHOWN = 40
just_opened: dict[str, dict] = {}  # what was behind a link, so that playing it doesn't open it a second time


def _key(title: Title) -> str:
    return f"anilist:{title.anilist['id']}" if title.anilist else title.imdb_id or f"{title.name} {title.year}".strip()


def _load() -> dict:
    try:
        with open(FILE, encoding="utf-8") as f:
            saved = json.load(f)
        return saved if isinstance(saved, dict) else {}
    except (OSError, ValueError):
        return {}


def remember(title: Title, url: str, season: int) -> None:
    """Use this list for the other episodes of the season too."""
    saved = _load()
    others = [link for link in saved.get(_key(title)) or [] if link["season"] != season]
    saved[_key(title)] = [{"url": url, "season": season}, *others]
    try:
        os.makedirs(os.path.dirname(FILE), exist_ok=True)
        with open(f"{FILE}.new", "w", encoding="utf-8") as f:
            json.dump(saved, f, ensure_ascii=False)
        os.replace(f"{FILE}.new", FILE)
    except OSError:
        pass  # it will just be asked again


def videos_of(info: dict | None) -> list[dict]:
    """The videos of a list that can be opened."""
    return [v for v in (info or {}).get("entries") or [] if v and v.get("url") and v.get("title")]


def the_right_one(videos: list[dict], title: Title, episode: Episode, season: int) -> dict | None:
    """The video of an episode in a list that was pasted for `season`."""
    about = [(video, *episode_in(video["title"])) for video in videos]
    overall = overall_number(title, episode) if episode.season > 1 and not title.anilist else 0
    fits = [video for video, its_season, numbers in about if its_season is None and overall in numbers]  # counted through
    fits = fits or [video for video, its_season, numbers in about
                    if episode.number in numbers and episode.season == (its_season or season)]
    if fits:
        return max(fits, key=lambda video: video.get("duration") or 0)  # rather than its trailer
    if not any(numbers for _, _, numbers in about) and episode.season == season and episode.number <= len(videos):
        return videos[episode.number - 1]  # no numbers in the names, so the order has to do
    return None


def find(title: Title, episode: Episode | None) -> list[Source]:
    """The episode in the lists that were pasted for this title."""
    links = _load().get(_key(title)) or [] if episode else []
    lists = parallel(lambda link: video_download.get_video_info(link["url"], playlist=True, playlist_limit=LONGEST, quiet=True), links)
    for link, info in zip(links, lists):
        if video := the_right_one(videos_of(info), title, episode, link["season"]):
            return [Source(f"Your list — {video['title']}", "play", video["url"])]
    return []


def choose(videos: list[dict]) -> dict | None:
    """Let the user pick from a list of videos."""
    for number, video in enumerate(videos[:SHOWN], 1):
        print(f"  {number}) {video['title']}")
    if len(videos) > SHOWN:
        print(f"  … and {len(videos) - SHOWN} more, up to number {len(videos)}")
    while answer := prompt("Number (Enter = back)"):
        if answer.isdecimal() and 1 <= int(answer) <= len(videos):
            return videos[int(answer) - 1]
        print("  That's not one of the numbers.")
    return None


def open_link(url: str) -> dict | None:
    """What is behind a link: a video, or a list with "entries". None (after saying why) if it can't be opened."""
    print("  Opening the link…")
    url = video_download.normalize_url(url)
    if "v=" in url or "youtu.be/" in url:  # copied while a mix or "watch later" was playing: only the video is meant
        url = re.sub(r"(?<=[?&])list=(?:RD|WL|LL)[^&]*&?", "", url)
    info = video_download.get_video_info(url, playlist=True, playlist_limit=LONGEST)
    if info and info.get("_type") == "playlist" and not videos_of(info):
        print("  There are no videos behind that link.")
        return None
    if info and info.get("_type") != "playlist":
        just_opened[info.get("webpage_url") or url] = info
    return info


def ask(title: Title, episode: Episode | None) -> Source | None:
    """Ask for a link to this title. In a list, the right video is looked up."""
    print("  Paste the link of this video. The link of a whole list (playlist) is even better: the")
    print("  toolkit finds the episode in it, and remembers it for the next ones.")
    url = prompt("Link (Enter = back)")
    info = open_link(url) if url else None
    if not info:
        return None
    if info.get("_type") != "playlist":
        return Source(f"Your link — {info.get('title') or url}", "play", info.get("webpage_url") or url)
    videos = videos_of(info)
    video = the_right_one(videos, title, episode, episode.season) if episode else None
    if episode:
        remember(title, info.get("webpage_url") or url, episode.season)
        print(f"  Remembered: a list of {len(videos)} videos.")
    if not video:
        print("  Which of these is it?")
        video = choose(videos)
    return Source(f"Your list — {video['title']}", "play", video["url"]) if video else None
