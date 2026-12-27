"""
Find titles, their episodes and their Arabic subtitles. No account needed.

  Cinemeta        movie / series catalogue (IMDb ids, episode lists)
  AniList         anime search
  ani.zip         maps an AniList entry to IMDb ids and season/episode numbers
  OpenSubtitles   which subtitles exist for an IMDb id (public Stremio index)

A "subtitle id" is the path that index uses: "movie/tt1375666" or
"series/tt0903747:1:5" (season 1, episode 5).
"""

import hashlib
import json
import math
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone

import translate

CINEMETA = "https://v3-cinemeta.strem.io"
SUBTITLES = "https://opensubtitles-v3.strem.io/subtitles"
ANILIST = "https://graphql.anilist.co"
ANIZIP = "https://api.ani.zip/mappings"

MAX_TITLES = 20
CACHE_DIR = os.path.expanduser("~/.cache/media-toolkit")
KEEP_FOUND, KEEP_NONE = 30 * 86400, 2 * 86400  # how long answers of the index are remembered
MAX_BYTES = 5 * 1024 * 1024
ARABIC_LETTERS = re.compile(r"[\u0620-\u064a]")

_state: dict = {}  # {"limited_until": time, "links": {subtitle id: [time, {language: links}]}}


@dataclass
class Episode:
    number: int
    subtitle_id: str = ""  # empty = unknown to the subtitle index
    season: int = 1
    name: str = ""


@dataclass
class Title:
    name: str
    kind: str  # "movie" or "series"
    imdb_id: str = ""
    year: str = ""
    label: str = ""
    runtime: int = 0  # minutes, of the movie or of one episode; 0 = unknown
    other_names: list[str] = field(default_factory=list)
    rivals: list[str] = field(default_factory=list)  # longer names of other titles, such as sequels
    anilist: dict | None = None  # set for anime
    upcoming: dict | None = None  # the next episode that hasn't aired: {"number": 5, "time": seconds}
    episodes: list[Episode] = field(default_factory=list)

    @property
    def names(self) -> list[str]:
        return [self.name, *self.other_names]

    @property
    def movie_subtitle_id(self) -> str:
        return f"movie/{self.imdb_id}" if self.imdb_id else ""

    @property
    def not_out_yet(self) -> bool:
        """After loading the episodes: is this a series that hasn't begun?"""
        return not self.episodes and bool(self.upcoming or (self.anilist or {}).get("status") == "NOT_YET_RELEASED")


# ─── HTTP ────────────────────────────────────────────────────────────────────

def _fetch(url: str, payload: dict | None = None, timeout: int = 12) -> bytes | None:
    """Return the response body, or None if the service can't be reached (tried twice)."""
    headers = {"User-Agent": "Mozilla/5.0", "Accept": "*/*"}
    body = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    for _ in range(2):
        try:
            req = urllib.request.Request(url, data=body, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read(MAX_BYTES)
        except urllib.error.HTTPError as e:
            if e.code == 429 and url.startswith(SUBTITLES):
                wait = e.headers.get("Retry-After") or ""
                _load_state()["limited_until"] = time.time() + (int(wait) if wait.isdigit() else 600)
            if e.code < 500:
                return None
        except (OSError, ValueError):
            continue
    return None


def fetch_json(url: str, payload: dict | None = None) -> dict | None:
    raw = _fetch(url, payload)
    if raw is None:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def parallel(func, items: list) -> list:
    if not items:
        return []
    with ThreadPoolExecutor(8) as pool:
        return list(pool.map(func, items))


def _aired(date: str | None) -> bool:
    """True unless the date is known to be in the future."""
    if not date:
        return True
    return date[:10] <= datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _seconds(date: str) -> float:
    """The moment of a date like 2023-05-14T01:00:00.000Z. 0 = it can't be read."""
    try:
        return datetime.fromisoformat(date[:10]).replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return 0.0


# ─── Subtitle index ──────────────────────────────────────────────────────────

def _state_file() -> str:
    return os.path.join(CACHE_DIR, "subtitle-index.json")


def _load_state() -> dict:
    """Answers remembered from earlier runs."""
    if not _state:
        try:
            with open(_state_file(), encoding="utf-8") as f:
                saved = json.load(f)
            now = time.time()
            _state["links"] = {i: [t, found] for i, (t, found) in saved["links"].items()
                               if now - t < (KEEP_FOUND if found["ara"] else KEEP_NONE)}
            _state["limited_until"] = float(saved["limited_until"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            _state.update(links={}, limited_until=0.0)
    return _state


def _save_state() -> None:
    """Remember the answers for the next run. Losing them is harmless."""
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        temporary = f"{_state_file()}.{os.getpid()}"
        with open(temporary, "w", encoding="utf-8") as f:
            json.dump(_load_state(), f)
        os.replace(temporary, _state_file())
    except OSError:
        pass


def minutes_blocked() -> int:
    """Minutes until the subtitle index accepts requests from us again. 0 = not blocked."""
    return max(0, math.ceil((_load_state()["limited_until"] - time.time()) / 60))


def subtitle_links(subtitle_id: str, ask_again: float = KEEP_NONE, fresh: bool = False) -> dict[str, list[str]] | None:
    """
    Links to the Arabic and English subtitles for one id. None = couldn't ask.
    If there were no Arabic ones, the answer is used for `ask_again` seconds. `fresh` = ask in any case.
    """
    known = _load_state()["links"]
    if fresh or subtitle_id not in known or not known[subtitle_id][1]["ara"] and time.time() - known[subtitle_id][0] > ask_again:
        data = None if minutes_blocked() else fetch_json(f"{SUBTITLES}/{subtitle_id}.json")
        if data is not None:
            links = {"ara": [], "eng": []}
            for s in data.get("subtitles") or []:
                if s.get("lang") in links and str(s.get("url", "")).startswith("https://"):
                    links[s["lang"]].append(s["url"])
            known[subtitle_id] = [time.time(), links]
        _save_state()
        if data is None:
            return None
    return known[subtitle_id][1]


def fetch_subtitle(url: str, arabic: bool) -> str | None:
    """Download a subtitle (or read one of ours). None if it isn't a subtitle file in the expected language."""
    if os.path.isabs(url):
        with open(url, "rb") as f:
            raw = f.read()
    else:
        raw = _fetch(url)
    if raw is None:
        return None
    for encoding in ("utf-8-sig", "cp1256" if arabic else "cp1252"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        return None
    if "-->" not in text and "[Script Info]" not in text:
        return None
    return text if bool(ARABIC_LETTERS.search(text)) == arabic else None


# ─── Arabic subtitle files ───────────────────────────────────────────────────

@dataclass
class Captions:
    """Subtitles that come with a video itself, so their timing is exact."""
    arabic: str = ""       # link, written by a person
    english: str = ""      # link
    arabic_auto: str = ""  # link, generated


def _write(folder: str, name: str, text: str) -> str:
    os.makedirs(folder, exist_ok=True)
    ext = "ass" if "[Script Info]" in text else "vtt" if text.startswith("WEBVTT") else "srt"
    path = os.path.join(folder, f"{name}.ar.{ext}")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def _folder(key: str) -> str:
    return os.path.join(CACHE_DIR, "subtitles", re.sub(r"[^\w-]+", "-", key)[:80])


def _saved(folder: str, prefix: str) -> list[str]:
    if not os.path.isdir(folder):
        return []
    return sorted(os.path.join(folder, f) for f in os.listdir(folder) if f.startswith(prefix))


def human_arabic(subtitle_id: str, limit: int = 3) -> list[str]:
    """Arabic subtitles made by people, from the index. Kept on disk."""
    folder = _folder(subtitle_id)
    ready = _saved(folder, "arabic-")
    if ready:
        return ready[:limit]
    # A few extra candidates, because some uploads are empty or mislabelled.
    urls = (subtitle_links(subtitle_id) or {}).get("ara", [])[:limit + 3]
    texts = [t for t in parallel(lambda u: fetch_subtitle(u, arabic=True), urls) if t]
    return [_write(folder, f"arabic-{i}", t) for i, t in enumerate(list(dict.fromkeys(texts))[:limit], 1)]


def translated_arabic(key: str, english_urls: list[str], ask: bool) -> list[str]:
    """Arabic translated on this computer from the first usable English subtitle. Kept on disk."""
    folder = _folder(key)
    ready = _saved(folder, "translated")
    if ready or not english_urls:
        return ready
    english = next((t for t in (fetch_subtitle(u, arabic=False) for u in english_urls[:4]) if t), None)
    if not english or not (translate.ensure_ready() if ask else translate.is_ready()):
        return []
    if ask:
        print("  Translating the English subtitles into Arabic…")
    text = translate.translate_subtitle(english)
    return [_write(folder, "translated", text)] if text else []


def get_arabic(subtitle_id: str, captions: Captions | None = None, ask: bool = True) -> list[str]:
    """
    Get Arabic subtitle files, best first: made by people, then translated from English,
    then generated by the video site. `ask` allows questions and messages.
    """
    captions = captions or Captions()
    files = []
    if captions.arabic:
        text = fetch_subtitle(captions.arabic, arabic=True)
        files += [_write(_folder("video-" + _digest(captions.arabic)), "arabic-own", text)] if text else []
    if subtitle_id:
        files += human_arabic(subtitle_id)
    if not files and captions.english:
        files = translated_arabic("video-" + _digest(captions.english), [captions.english], ask)
    if not files and subtitle_id:
        files = translated_arabic(subtitle_id, (subtitle_links(subtitle_id) or {}).get("eng", []), ask)
    if not files and captions.arabic_auto:
        text = fetch_subtitle(captions.arabic_auto, arabic=True)
        files = [_write(_folder("video-" + _digest(captions.arabic_auto)), "generated", text)] if text else []
    return files


def _digest(url: str) -> str:
    return hashlib.sha256(url.split("&expire=")[0].encode()).hexdigest()[:16]


def joined_subtitle(urls: list[str], lengths: list[float], arabic: bool) -> str:
    """One subtitle file for a video in several parts, from the subtitles of each part. Nothing if one is missing."""
    texts = parallel(lambda url: fetch_subtitle(url, arabic), urls)
    if not all(texts):
        return ""
    folder = _folder("video-" + _digest("".join(url.split("&expire=")[0] for url in urls)))
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "parts.srt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(translate.join(texts, lengths))
    return path


def describe(files: list[str]) -> str:
    """Tell the user what kind of Arabic subtitles they are getting."""
    if not files:
        minutes = minutes_blocked()
        if minutes:
            return f"Arabic subtitles: the free service is busy, try again in about {minutes} min."
        return "Arabic subtitles: none found, and no English ones to translate."
    name = os.path.basename(files[0])
    if name.startswith("translated"):
        return "Arabic subtitles: translated from English on this computer."
    if name.startswith("generated"):
        return "Arabic subtitles: generated by the video site (rough)."
    return f"Arabic subtitles: {len(files)} version(s) ready."


# ─── Movies and series ───────────────────────────────────────────────────────

def _search_catalogue(kind: str, query: str) -> list[Title] | None:
    data = fetch_json(f"{CINEMETA}/catalog/{kind}/top/search={urllib.parse.quote(query, safe='')}.json")
    if data is None:
        return None
    return [
        Title(name=m["name"], kind=kind, imdb_id=m["id"], year=str(m.get("releaseInfo") or ""),
              label="Movie" if kind == "movie" else "Series")
        for m in data.get("metas") or []
        if m.get("name") and str(m.get("id", "")).startswith("tt")
    ]


def simplify(name: str) -> str:
    return re.sub(r"[\W_]+", "", name.lower())


def _match_rank(name: str, query: str) -> int:
    """0 for the exact name, higher for looser matches."""
    name, query = simplify(name), simplify(query)
    return 0 if name == query else 1 if name.startswith(query) else 2 if query in name else 3


def search_movies_and_series(query: str) -> list[Title] | None:
    """Search the catalogue. None = the catalogue can't be reached."""
    movies, series = parallel(lambda kind: _search_catalogue(kind, query), ["movie", "series"])
    if movies is None and series is None:
        return None
    return sorted((movies or []) + (series or []), key=lambda t: _match_rank(t.name, query))[:MAX_TITLES]


def parse_runtime(text: str) -> int:
    """Minutes from '148 min' or '2h28min'. 0 = unknown."""
    hours, minutes = re.search(r"(\d+)\s*h", text), re.search(r"(\d+)\s*min", text)
    return (int(hours.group(1)) * 60 if hours else 0) + (int(minutes.group(1)) if minutes else 0)


def load_details(title: Title) -> bool:
    """Fill in the runtime and the aired episodes. False = no episodes could be loaded."""
    data = fetch_json(f"{CINEMETA}/meta/{title.kind}/{title.imdb_id}.json")
    meta = (data or {}).get("meta") or {}
    title.runtime = parse_runtime(str(meta.get("runtime") or ""))
    title.upcoming = None
    videos = meta.get("videos") or [] if title.kind == "series" else []
    title.episodes = sorted(
        (
            Episode(number=v["episode"], season=v["season"], name=v.get("name") or "",
                    subtitle_id=f"series/{title.imdb_id}:{v['season']}:{v['episode']}")
            for v in videos
            if v.get("season") and v.get("episode") and _aired(v.get("released"))
        ),
        key=lambda e: (e.season, e.number),
    )
    future = [v for v in videos if v.get("season") and v.get("episode") and not _aired(v.get("released"))]
    if future:
        first = min(future, key=lambda v: v["released"])
        title.upcoming = {"number": first["episode"], "time": _seconds(first["released"])}
    return title.kind == "movie" or bool(title.episodes)


# ─── Anime ───────────────────────────────────────────────────────────────────

ANIME_FIELDS = ("id idMal format status episodes duration seasonYear nextAiringEpisode { episode airingAt } "
                "title { romaji english }")
ANIME_QUERY = """
query($search: String!) {
  Page(page: 1, perPage: 15) {
    media(search: $search, type: ANIME, format_not_in: [MUSIC], isAdult: false) { %s }
  }
}
""" % ANIME_FIELDS
ANIME_BY_ID = "query($id: Int!) { Media(id: $id) { %s } }" % ANIME_FIELDS


def _imdb_id_by_name(kind: str, names: list[str]) -> str:
    """Look an anime up by its exact name, for entries ani.zip has no IMDb id for."""
    wanted = {simplify(n) for n in names if simplify(n)}
    for name in names:
        for candidate in _search_catalogue(kind, name) or []:
            if simplify(candidate.name) in wanted:
                return candidate.imdb_id
    return ""


def _anime_title(media: dict) -> Title | None:
    names = [n for n in ((media.get("title") or {}).get(k) for k in ("english", "romaji")) if n]
    if not names:
        return None
    label = media.get("format") or "Anime"
    return Title(
        name=names[0], other_names=[n for n in names[1:] if n != names[0]],
        kind="movie" if label == "MOVIE" else "series", year=str(media.get("seasonYear") or ""),
        label=label if label in ("TV", "OVA", "ONA") else label.replace("_", " ").capitalize(),
        runtime=media.get("duration") or 0, anilist=media,
    )


def refresh_anime(title: Title) -> None:
    """Ask AniList again how many episodes have aired."""
    data = fetch_json(ANILIST, {"query": ANIME_BY_ID, "variables": {"id": title.anilist["id"]}}) or {}
    title.anilist = (data.get("data") or {}).get("Media") or title.anilist


def load_anime_details(title: Title) -> bool:
    """Fill in the IMDb id and every aired episode, whether or not it has known subtitles."""
    mapping = fetch_json(f"{ANIZIP}?anilist_id={title.anilist['id']}") or {}
    title.imdb_id = (mapping.get("mappings") or {}).get("imdb_id") or _imdb_id_by_name(title.kind, title.names)
    if title.kind == "movie":
        return True
    listed = {int(k): e for k, e in (mapping.get("episodes") or {}).items() if k.isdigit()}
    upcoming = title.anilist.get("nextAiringEpisode") or {}
    airing = upcoming.get("episode")
    title.upcoming = {"number": airing, "time": upcoming.get("airingAt") or 0} if airing else None
    title.episodes = []
    if title.anilist.get("status") == "NOT_YET_RELEASED":
        return False
    count = airing - 1 if airing else title.anilist.get("episodes")
    for n in range(1, count + 1) if airing or count else sorted(listed):
        info = listed.get(n) or {}
        if not _aired(info.get("airDate")):
            continue
        # Season 0 (specials) is a real value, so only fall back when it's missing.
        season = info["seasonNumber"] if info.get("seasonNumber") is not None else 1
        episode = info["episodeNumber"] if info.get("episodeNumber") is not None else n
        title.episodes.append(Episode(
            number=n, season=season, name=(info.get("title") or {}).get("en") or "",
            subtitle_id=f"series/{title.imdb_id}:{season}:{episode}" if title.imdb_id else "",
        ))
    return bool(title.episodes)


def search_anime(query: str) -> list[Title] | None:
    """Search AniList. None = AniList can't be reached."""
    data = fetch_json(ANILIST, {"query": ANIME_QUERY, "variables": {"search": query}})
    if data is None or not data.get("data"):
        return None
    media = ((data["data"].get("Page") or {}).get("media")) or []
    return [t for t in map(_anime_title, media) if t]
