"""
Where a movie or an episode can be watched. Everything is searched at the same time:

  this computer      video files in Movies, Videos and Downloads
  YouTube            full-length uploads, also in several parts, including official channels
  Internet Archive   public feature films
  JustWatch          the official services that have it in your country (opens the browser)
"""

import os
import re
import subprocess
import sys
import urllib.parse
from dataclasses import dataclass
from typing import Callable

import parts
import settings
import video_download
from arabic_subs import Captions, Episode, Title, fetch_json, parallel, parse_runtime, simplify
from players import VIDEO_EXTENSIONS
from ui import prompt

ARCHIVE = "https://archive.org"
JUSTWATCH = "https://apis.justwatch.com/graphql"
FOLDERS = ("~/Movies", "~/Videos", "~/Downloads")

NOT_THE_REAL_THING = (
    "reaction", "reacts", "react", "abridged", "review", "reviews", "recap", "trailer", "teaser", "explained",
    "mashup", "amv", "gameplay", "parody", "try not to", "soundtrack", "commentary", "fact", "facts", "breakdown", "watching",
)
EPISODE_WORDS = r"(?<![^\W\d_])(?:episode|épisode|episodio|eps?|e|الحلقة|حلقة|第)\s*[.#:-]?\s*|#\s*"
SEASON_WORDS = r"(?<![^\W\d_])(?:season|saison|الموسم)\s*|(?<![^\W_])s(?=\d{1,2}(?:\b|\s*e))"

PART = re.compile(r"[(\[]\s*(\d)\s*/\s*(\d)\b[^)\]]*[)\]]")  # "(2/4)", "(4/4, FIN)"


@dataclass
class Source:
    label: str
    kind: str  # "play" (our player), "parts" (the same, several links), "file", "browser", "link" (ask for one) or "tool" (ani-cli, mov-cli)
    url: str = ""
    run: Callable | None = None  # for "tool"


# ─── Matching names ──────────────────────────────────────────────────────────

def _words(text: str) -> str:
    return " " + " ".join(re.findall(r"[^\W_]+", text.lower().replace("×", " x "))) + " "


def _loose(text: str) -> str:
    """For names that are written in several ways: "Dr. Stranger" and "Doctor Stranger", "The Master's Sun"."""
    return " ".join({"dr": "doctor"}.get(w, w) for w in _words(text).split() if w not in ("the", "a", "an"))


def names_match(names: list[str], text: str) -> bool:
    """True if one of the names appears in the text as whole words."""
    for name in names:
        if _words(name).strip() and _words(name) in _words(text):
            return True
        if len(simplify(name)) >= 8 and simplify(name) in simplify(text):
            return True
    return False


def episode_in(text: str) -> tuple[int | None, set[int]]:
    """Season (None = not mentioned) and episode numbers mentioned in a video name."""
    text = text.lower()
    short = re.search(r"(?<!\d)(\d{1,2})x(\d{1,3})(?!\d)", text)  # 1x05
    if short:
        return int(short.group(1)), {int(short.group(2))}
    season = re.search(rf"(?:{SEASON_WORDS})0*(\d{{1,2}})|(\d{{1,2}})(?:st|nd|rd|th) season", text)
    numbers = {int(n) for n in re.findall(rf"(?:{EPISODE_WORDS})0*(\d{{1,4}})(?!\d)", text)}
    numbers |= {int(n) for n in re.findall(r"(?<=\d)e0*(\d{1,4})(?!\d)", text)}  # s01e05
    return int(season.group(1) or season.group(2)) if season else None, numbers


def is_wanted(text: str, title: Title, episode: Episode | None) -> bool:
    """Does a video name look like this movie or episode, rather than a clip or reaction?"""
    if not names_match(title.names, text) or names_match(title.rivals, text):
        return False
    own = _words(" ".join(title.names))
    if any(f" {w} " in _words(text) and f" {w} " not in own for w in NOT_THE_REAL_THING):
        return False
    if not episode:
        return True
    season, numbers = episode_in(text)
    if episode.number not in numbers:
        return False
    if season is None:  # anime uploads often number through all seasons
        return bool(title.anilist) or episode.season <= 1
    return season == episode.season or bool(title.anilist and episode_in(title.name)[0] == season)


def length_fits(minutes: float, title: Title, episode: Episode | None) -> bool:
    """Compare a video's length with the real one, to skip clips and mislabelled uploads."""
    if title.runtime:
        slack = 0.3 if episode else 0.06
        return title.runtime * (1 - slack) <= minutes <= title.runtime * (1 + slack)
    return minutes >= (15 if episode else 40)


def file_name(title: Title, episode: Episode | None) -> str:
    if not episode:
        return title.name
    if title.anilist:
        return f"{title.name} - Episode {episode.number}"
    return f"{title.name} S{episode.season:02}E{episode.number:02}"


# ─── Each place ──────────────────────────────────────────────────────────────

def on_this_computer(title: Title, episode: Episode | None) -> list[Source]:
    found = []
    for root in map(os.path.expanduser, FOLDERS):
        for folder, subfolders, files in os.walk(root):
            depth = folder[len(root):].count(os.sep)
            subfolders[:] = [] if depth >= 3 else [d for d in subfolders if not d.startswith(".")]
            for name in files:
                if not name.lower().endswith(VIDEO_EXTENSIONS):
                    continue
                stem = os.path.splitext(name)[0]
                # "Show - 05" is common in file names
                stem = re.sub(r" - 0*(\d{1,4})(?=\D|$)", r" - episode \1", stem)
                if is_wanted(stem, title, episode):
                    found.append(Source(f"On this computer — {name}", "file", os.path.join(folder, name)))
    return found[:5]


def _on_youtube(query: str) -> list[dict]:
    found = video_download.get_video_info(f"ytsearch25:{query}", playlist=True)
    return [v for v in (found or {}).get("entries") or [] if v]


def in_parts(videos: list[dict], title: Title, episode: Episode | None) -> list[list[dict]]:
    """
    Uploads of this movie or episode in several parts. Some parts may be missing. The name may differ a little,
    because a channel, a number of parts and a total length that all fit are already a good sign.
    """
    loose = Title(_loose(title.name) or title.name, title.kind, runtime=title.runtime, anilist=title.anilist,
                  other_names=[_loose(n) for n in title.names], rivals=[_loose(n) for n in title.rivals])
    uploads: dict[tuple, dict[int, dict]] = {}
    for video in videos:
        name = video.get("title") or ""
        part = PART.search(name)
        if part and is_wanted(_loose(PART.sub(" ", name)), loose, episode):
            number, count = map(int, part.groups())
            if 1 <= number <= count > 1:
                start = _words(name[:part.start()])  # what comes after the number is not always the same
                uploads.setdefault((video.get("channel_id"), start, count), {}).setdefault(number, video)
    return [[found.get(n) for n in range(1, count + 1)] for (_, _, count), found in uploads.items()]


def on_youtube(title: Title, episode: Episode | None) -> list[Source]:
    if not episode:
        queries = [f"{title.name} {title.year} full movie"]
    elif title.anilist:
        queries = [f"{name} episode {episode.number}" for name in title.names[:2]]
    else:
        queries = [f"{title.name} season {episode.season} episode {episode.number}"]
        if episode.season == 1:  # how channels name a series with a single season
            queries.append(f"{title.name} EP{episode.number:02} full episode")
    results = [v for found in parallel(_on_youtube, queries) for v in found]
    uploads = in_parts(results, title, episode)
    if uploads and not any(all(upload) for upload in uploads):  # look for the missing parts by their own name
        name = next(v["title"] for v in uploads[0] if v)
        uploads = in_parts(results + _on_youtube(PART.sub(" ", name)), title, episode)
    videos = {}
    for v in results:
        minutes = (v.get("duration") or 0) / 60
        name = v.get("title") or ""
        if not PART.search(name) and is_wanted(name, title, episode) and length_fits(minutes, title, episode):
            videos[v["url"]] = v
    for upload in uploads:
        seconds = sum(v.get("duration") or 0 for v in upload if v)
        if all(upload) and length_fits(seconds / 60, title, episode):
            whole = " ".join(PART.sub(" ", upload[0]["title"]).split())
            links = " ".join(v["url"] for v in upload)
            videos[links] = {**upload[0], "title": whole, "url": links, "duration": seconds, "parts": f" in {len(upload)} parts"}
    # Verified channels first: that's where the rights holders publish. Broadcasters often use several parts.
    ranked = sorted(videos.values(), key=lambda v: (not v.get("channel_is_verified"), "parts" not in v))
    return [
        Source(f"YouTube — {v['title']} ({v['duration'] / 60:.0f} min{v.get('parts', '')}, "
               f"{(v.get('channel') or '?').strip()}{' ✓' if v.get('channel_is_verified') else ''})",
               "parts" if "parts" in v else "play", v["url"])
        for v in ranked[:6]
    ]


def _archive_minutes(runtime: str) -> float:
    parts = re.findall(r"\d+", runtime)
    if ":" not in runtime or len(parts) < 2:
        return float(parse_runtime(runtime))
    numbers = [int(p) for p in parts[:3]]
    return numbers[0] * 60 + numbers[1] if len(numbers) == 3 or numbers[0] < 5 else numbers[0]


def on_internet_archive(title: Title, episode: Episode | None) -> list[Source]:
    if episode:
        return []
    name = re.sub(r'["\\]', " ", title.name)
    query = f'title:("{name}") AND mediatype:movies AND collection:feature_films'
    fields = "".join(f"&fl[]={f}" for f in ("identifier", "title", "runtime", "year"))
    data = fetch_json(f"{ARCHIVE}/advancedsearch.php?q={urllib.parse.quote(query)}{fields}"
                      "&sort[]=downloads+desc&rows=15&output=json")
    found = []
    for item in ((data or {}).get("response") or {}).get("docs") or []:
        minutes = _archive_minutes(str(item.get("runtime") or ""))
        same_year = title.year[:4].isdigit() and abs(int(item.get("year") or 0) - int(title.year[:4])) <= 1
        # Many entries miss the length or the year, so one of them has to fit.
        fits = length_fits(minutes, title, None) if minutes else same_year
        if fits and is_wanted(str(item.get("title") or ""), title, None):
            length = f"{minutes:.0f} min" if minutes else str(item["year"])
            found.append(Source(f"Internet Archive — {item['title']} ({length})", "play", item["identifier"]))
    return found[:4]


def archive_file(identifier: str) -> str | None:
    """Direct link to the best video file of an Internet Archive item."""
    data = fetch_json(f"{ARCHIVE}/metadata/{identifier}") or {}
    videos = [f for f in data.get("files") or [] if f.get("name", "").lower().endswith((".mp4", ".mkv", ".webm"))]
    if not videos:
        return None
    best = max(videos, key=lambda f: int(f.get("size") or 0))
    return f"{ARCHIVE}/download/{identifier}/{urllib.parse.quote(best['name'])}"


OFFERS = """
query($country: Country!, $name: String!) {
  popularTitles(country: $country, first: 6, filter: {searchQuery: $name}) {
    edges { node {
      content(country: $country, language: "en") { externalIds { imdbId } }
      offers(country: $country, platform: WEB) { monetizationType standardWebURL package { clearName } }
    } }
  }
}
"""
NO_LONGER_FREE = ("Crunchyroll",)  # since 2026, but JustWatch still lists it as free with ads
OFFER_KINDS = {"FREE": "free", "ADS": "free with ads", "FLATRATE": "subscription", "RENT": "rent", "BUY": "buy"}


def on_official_services(title: Title, country: str) -> list[Source]:
    if not title.imdb_id:
        return []
    data = fetch_json(JUSTWATCH, {"query": OFFERS, "variables": {"country": country, "name": title.name}})
    edges = (((data or {}).get("data") or {}).get("popularTitles") or {}).get("edges") or []
    best = {}
    for node in (e["node"] for e in edges):
        if ((node.get("content") or {}).get("externalIds") or {}).get("imdbId") != title.imdb_id:
            continue
        for offer in node.get("offers") or []:
            kind, service = offer.get("monetizationType"), (offer.get("package") or {}).get("clearName")
            url = str(offer.get("standardWebURL") or "")
            if kind in ("FREE", "ADS") and service in NO_LONGER_FREE:
                kind = "FLATRATE"
            if service and kind in OFFER_KINDS and url.startswith("https://"):
                rank = list(OFFER_KINDS).index(kind)
                if service not in best or rank < best[service][0]:
                    best[service] = (rank, kind, url)
    return [
        Source(f"{service} — official, {OFFER_KINDS[kind]} (opens in the browser)", "browser", url)
        for service, (_, kind, url) in sorted(best.items(), key=lambda b: b[1][0])[:6]
    ]


# ─── All together ────────────────────────────────────────────────────────────

def get_country() -> str:
    """Two-letter country code for official services. Asked once, then remembered."""
    if saved := settings.get("country"):
        return saved
    region = os.environ.get("LANG", "")
    if sys.platform == "darwin":
        region = subprocess.run(["defaults", "read", "-g", "AppleLocale"], capture_output=True, text=True).stdout
    guess = re.search(r"[_@=]([A-Z]{2})\b", region)
    while True:
        answer = prompt("Your country, to find official services there (2 letters, e.g. MA, FR)",
                        guess.group(1) if guess else "US").upper()
        if re.fullmatch(r"[A-Z]{2}", answer):
            break
    settings.put("country", answer)
    return answer


def find_sources(title: Title, episode: Episode | None, country: str, download: bool) -> list[Source]:
    searches = [
        lambda: on_this_computer(title, episode) if not download else [],
        lambda: on_youtube(title, episode),
        lambda: on_internet_archive(title, episode),
        lambda: on_official_services(title, country) if not download else [],
    ]

    def attempt(search) -> list[Source]:
        try:
            return search()
        except Exception as e:  # one broken site must not hide the others
            print(f"  (one source failed: {e})")
            return []

    return [source for found in parallel(attempt, searches) for source in found]


def captions_of(info: dict) -> Captions:
    """The subtitles a video site offers for a video."""
    if "parts" in info:
        return parts.captions(info["parts"], [captions_of(part) for part in info["parts"]])
    def pick(tracks: dict, *languages: str) -> str:
        for language in languages:
            for code, formats in (tracks or {}).items():
                if code.split("-")[0] == language and code != "live_chat":
                    for ext in ("srt", "vtt"):
                        url = next((f["url"] for f in formats if f.get("ext") == ext and f.get("url")), "")
                        if url:
                            return url
        return ""

    manual, automatic = info.get("subtitles") or {}, info.get("automatic_captions") or {}
    return Captions(arabic=pick(manual, "ar"), english=pick(manual, "en") or pick(automatic, "en"),
                    arabic_auto=pick(automatic, "ar"))
