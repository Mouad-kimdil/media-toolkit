#!/usr/bin/env python3
"""
Arabic subtitles for a video you already have, or for a folder of episodes.
They are saved next to the video, where players find them by themselves.
"""

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import anime
import movies
import sync
import translate
import watch
from arabic_subs import (ARABIC_LETTERS, Episode, Title, describe, fetch_subtitle, human_arabic, load_anime_details,
                         load_details, parallel, search_anime, search_movies_and_series, simplify, subtitle_links)
from picker import pick_episodes, pick_season
from players import VIDEO_EXTENSIONS, ensure_command
from sources import Source, episode_in
from ui import ask_yes_no, prompt, section, typed_path

SUBTITLE_EXTENSIONS = (".srt", ".ass", ".ssa", ".vtt")
TEXT_CODECS = ("subrip", "ass", "ssa", "webvtt", "mov_text", "text")
SEASON_FOLDER = re.compile(r"(?:season|saison|s|الموسم)[\s._-]*(\d+)", re.I)
JUNK = r"\b(?:\d{3,4}p|4k|uhd|blu-?ray|b[dr]rip|web(?:-?dl|-?rip)?|hdtv|dvd(?:rip)?|x26[45]|h ?26[45]|hevc|aac|multi|proper|remux|complete|batch)\b"


# ─── What the file name says ─────────────────────────────────────────────────

@dataclass
class Name:
    title: str
    year: str = ""
    season: int | None = None
    episode: int | None = None


def read_name(path: str) -> Name:
    """Title, season and episode from names like "Show.S01E02.1080p.mkv" or "[Group] Show - 05 [720p].mkv"."""
    folder, file = os.path.split(os.path.abspath(path))
    text = re.sub(r"[\[{].*?[\]}]", " ", re.sub(r"[._]+", " ", os.path.splitext(file)[0]))
    season, numbers = episode_in(text)
    ends = [m.start() for m in (
        re.search(r"\bs\d{1,2} ?e\d|\b\d{1,2}x\d{1,3}\b|\b(?:season|episode|ep|الموسم|الحلقة|حلقة)\b ?\d", text, re.I),
        re.search(JUNK, text, re.I)) if m]
    if re.fullmatch(r"\s*\d{1,3}\s*", text) and SEASON_FOLDER.fullmatch(os.path.basename(folder)):  # Season 1/03.mkv
        numbers = {int(text)}
        ends.append(0)
    loose = re.search(r" - (\d{1,4})(?:v\d)?(?= |$)", text)  # how anime files are usually numbered
    if loose and not numbers:
        numbers = {int(loose[1])}
        ends.append(loose.start())
    years = [m for m in re.finditer(r"\b(?:19|20)\d\d\b", text) if m.start() > 0]
    if years and not numbers:
        ends.append(years[-1].start())
    title = re.sub(r"[\s(-]+$", "", text[:min(ends, default=len(text))]).strip()
    if numbers and not title:  # "S01E02.mkv" inside "Show/Season 1"
        while found := SEASON_FOLDER.fullmatch(os.path.basename(folder)):
            season = int(found[1]) if season is None else season
            folder = os.path.dirname(folder)
        title = read_name(os.path.join(folder, os.path.basename(folder) + ".x")).title
    return Name(title, years[-1][0] if years else "", season, min(numbers) if numbers else None)


# ─── Subtitles the video already has ─────────────────────────────────────────

@dataclass
class Own:
    arabic: str = ""
    english: str = ""
    pictures: bool = False  # subtitles stored as pictures can't be read


def _text_of(video: str, stream: int) -> str:
    result = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", video, "-map", f"0:{stream}", "-f", "ass", "-"],
                            capture_output=True)
    return result.stdout.decode("utf-8", "replace")


def _is_english(text: str) -> bool:
    words = re.findall(r"[a-z']+", text.lower())
    return sum(w in ("the", "you", "and", "is", "it", "what", "to") for w in words) > len(words) / 12


def own_subtitles(video: str) -> Own:
    """Arabic and English subtitles inside the video, or in files next to it."""
    own, texts = Own(), []
    base = os.path.splitext(os.path.basename(video))[0]
    folder = os.path.dirname(video) or "."
    for name in sorted(os.listdir(folder)):
        rest = name[len(base):]
        if name.startswith(base) and rest.lower().endswith(SUBTITLE_EXTENSIONS) and re.match(r"[. _-]", rest):
            with open(os.path.join(folder, name), "rb") as f:
                raw = f.read()
            texts.append(raw.decode("utf-8-sig") if _is_utf8(raw) else raw.decode("cp1256", "replace"))
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "s", "-of", "json", "-show_entries",
                            "stream=index,codec_name:stream_tags=language,title", video], capture_output=True)
    try:
        streams = json.loads(probe.stdout or "{}").get("streams") or []
    except ValueError:
        streams = []
    for stream in streams:
        language = (stream.get("tags") or {}).get("language", "und").lower()[:2]
        if stream.get("codec_name") not in TEXT_CODECS:
            own.pictures = True
        elif language in ("ar", "en", "un"):
            texts.append(_text_of(video, stream["index"]))
    for text in texts:
        cues = translate.parse_cues(text)
        if len(ARABIC_LETTERS.findall(text)) > 50:
            if len(cues) > len(translate.parse_cues(own.arabic)):
                own.arabic = text
        elif _is_english(text) and len(cues) > len(translate.parse_cues(own.english)):  # not just the signs
            own.english = text
    return own


def _is_utf8(raw: bytes) -> bool:
    try:
        raw.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


# ─── Making the Arabic subtitles ─────────────────────────────────────────────

@dataclass
class Result:
    text: str = ""
    about: str = ""


def _translated(english: list[translate.Cue]) -> str:
    if not translate.ensure_ready():
        return ""
    print("  Translating the English subtitles into Arabic…")
    return translate.translate_subtitle(translate.to_srt(english)) or ""


def _best_version(versions: list[str], timing: list[translate.Cue]) -> tuple[str, str]:
    """The version that belongs to this film, moved to fit `timing`, and what was done. Empty if none does."""
    reference = sync.cue_signal(timing, int((timing[-1][1] + 60) * sync.RATE))
    fits = [(sync.best_fit(translate.parse_cues(v), reference), v) for v in versions]
    fit, text = max(fits, key=lambda f: f[0].score, default=(None, ""))
    if not fit or not fit.same_film:
        return "", ""
    if fit.is_exact:
        return text, "made by people, the timing fits your video"
    how = f"moved {fit.shift:+.1f} s" + (" and changed in speed" if fit.speed != 1 else "")
    return translate.to_srt(fit.move(translate.parse_cues(text))), f"made by people, {how} to fit your video"


def _timing_from_sound(video: str, texts: list[str]) -> tuple[int, list[translate.Cue]]:
    """Which of the subtitles can be heard in the video, and its cues at the right time. -1 = none."""
    print("  Comparing the subtitles with the sound…")
    speech = sync.speech_signal(video)
    if speech is None or not texts:
        return -1, []
    versions = [translate.parse_cues(t) for t in texts]
    fits = [sync.best_fit(v, speech) for v in versions]
    best = max(range(len(texts)), key=lambda i: fits[i].clarity)
    return (best, fits[best].move(versions[best])) if fits[best].heard else (-1, [])


def make_arabic(video: str, subtitle_id: str) -> Result:
    """The best Arabic subtitles for this very file."""
    print("  Looking in the video…")
    own = own_subtitles(video)
    if own.arabic:
        return Result(own.arabic, "from the video itself")
    arabic = []
    for path in human_arabic(subtitle_id) if subtitle_id else []:
        with open(path, encoding="utf-8") as f:
            arabic.append(f.read())
    own_english = translate.parse_cues(own.english)
    if len(own_english) > 20:  # the best case: these say exactly when something is said
        text, how = _best_version(arabic, own_english)
        return Result(text, how) if text else Result(_translated(own_english), "translated from the English ones in your video")
    urls = (subtitle_links(subtitle_id) or {}).get("eng", [])[:4] if subtitle_id else []
    english = [t for t in parallel(lambda u: fetch_subtitle(u, arabic=False), urls) if t]
    if not arabic and not english:
        reason = "The subtitles in this video are pictures, which can't be translated." if own.pictures else describe([])
        return Result("", reason)
    heard, timing = _timing_from_sound(video, arabic + english)
    if timing:
        text, how = _best_version(arabic, timing)
        if text:
            return Result(text, how)
        if heard < len(arabic):  # the Arabic one that was heard
            return Result(translate.to_srt(timing), "made by people, moved to fit your video")
        return Result(_translated(timing), "translated from English, moved to fit your video")
    warning = "the timing couldn't be checked; if it is off, use z / Shift+z in mpv or g / h in VLC"
    if arabic:
        return Result(arabic[0], f"made by people, {warning}")
    return Result(_translated(translate.parse_cues(english[0])), f"translated from English, {warning}")


# ─── Which film or episode is it? ────────────────────────────────────────────

def candidates(query: str, name: Name) -> list[Title] | None:
    """Titles that fit the file name, best first. None = no connection."""
    found = search_movies_and_series(query)
    # Anime files often count through all seasons, which only the anime list understands.
    anime = search_anime(query) if name.episode is not None and name.season is None else []
    if found is None and anime is None:
        return None
    kind = "movie" if name.episode is None else "series"
    titles = [t for t in [*(anime or []), *(found or [])] if t.kind == kind] or [*(anime or []), *(found or [])]
    return sorted(titles, key=lambda t: (simplify(query) not in map(simplify, t.names),
                                         bool(name.year) and not t.year.startswith(name.year)))[:8]


def identify(name: Name) -> Title | None:
    """Ask which title it is. None = not in the list."""
    query = name.title
    while True:
        titles = candidates(query, name)
        if titles is None:
            print("  The search service can't be reached, so only the subtitles in the video can be used.")
            return None
        section("Which one is it?")
        for i, t in enumerate(titles, 1):
            print(f"  {i}) {t.name} ({', '.join(d for d in (t.label, t.year) if d)})")
        if not titles:
            print(f"  Nothing found for “{query}”.")
        print("  n) None of these")
        print()
        answer = prompt("Number, or type another name", "1" if titles else "n")
        if answer.lower() == "n":
            return None
        if answer.isdecimal() and 1 <= int(answer) <= len(titles):
            title = titles[int(answer) - 1]
            if not (load_anime_details(title) if title.anilist else load_details(title)):
                print("  The episode list couldn't be loaded.")
            return title
        query = answer


def find_episode(title: Title, name: Name, ask: bool) -> Episode | None:
    """The episode a file name means. Asks if the name doesn't say."""
    if title.kind == "movie":
        return None
    season = 1 if name.season is None else name.season
    for e in title.episodes:
        if e.number == name.episode and (title.anilist or e.season == season):
            return e
    if name.episode is not None and title.imdb_id and not title.anilist:
        return Episode(name.episode, f"series/{title.imdb_id}:{season}:{name.episode}", season)
    if ask and title.episodes:
        return next(iter(pick_episodes(pick_season(title), allow_range=False)), None)
    return None


# ─── Main flow ───────────────────────────────────────────────────────────────

def saved_subtitle(video: str) -> str:
    """The Arabic subtitle file next to a video, if there is one."""
    base = os.path.splitext(video)[0]
    return next((base + ".ar" + e for e in SUBTITLE_EXTENSIONS if os.path.isfile(base + ".ar" + e)), "")


def handle(video: str, title: Title | None, episode: Episode | None) -> bool:
    """Make and save the subtitles of one video."""
    subtitle_id = ""
    if title:
        subtitle_id = episode.subtitle_id if episode else title.movie_subtitle_id if title.kind == "movie" else ""
    result = make_arabic(video, subtitle_id)
    if not result.text:
        print("  " + (result.about if result.about.endswith(".") else "The translation didn't work."))
        return False
    extension = ".ass" if "[Script Info]" in result.text else ".vtt" if result.text.startswith("WEBVTT") else ".srt"
    target = os.path.splitext(video)[0] + ".ar" + extension
    try:
        with open(target, "w", encoding="utf-8") as f:
            f.write(result.text)
    except OSError as e:
        print(f"  Couldn't save the subtitles: {e}")
        return False
    print(f"  Saved: {target}")
    print(f"  ({result.about})")
    return True


def one_video(video: str) -> None:
    old = saved_subtitle(video)
    title = episode = None
    if not old or ask_yes_no(f"{os.path.basename(old)} is already there. Make a new one and replace it?"):
        name = read_name(video)
        title = identify(name)
        episode = find_episode(title, name, ask=True) if title else None
        if old:
            os.rename(old, old + ".old")
        made = handle(video, title, episode)
        if old:  # only gone once there is something better
            os.remove(old + ".old") if made else os.rename(old + ".old", old)
        if not made and not old:
            return
    if not ask_yes_no("Play it now?", "y"):
        return
    if not title or (title.kind == "series" and not episode):
        title, episode = Title(os.path.splitext(os.path.basename(video))[0], "movie"), None
    elif episode and episode not in title.episodes:
        title.episodes = [episode]
    tools = (anime if title.anilist else movies).tools(title)
    watch.watch(title, episode, tools, Source(f"This computer — {os.path.basename(video)}", "file", video))


def many_videos(videos: list[str]) -> None:
    groups: dict[str, list[tuple[str, Name]]] = {}
    for video in videos:
        name = read_name(video)
        groups.setdefault(simplify(name.title) + name.year, []).append((video, name))
    titles = {}
    for key, files in groups.items():
        print(f"\n  {files[0][1].title}: {len(files)} video{'s' * (len(files) > 1)}")
        titles[key] = identify(files[0][1])
    made, failed = 0, []
    for key, files in groups.items():
        title = titles[key]
        for video, name in files:
            print(f"\n  {os.path.basename(video)}")
            if handle(video, title, find_episode(title, name, ask=False) if title else None):
                made += 1
            else:
                failed.append(os.path.basename(video))
    print(f"\n  Subtitles made: {made}")
    if failed:
        print(f"  Not made: {', '.join(failed)}")


def videos_in(folder: str) -> list[str]:
    """All the videos of a folder and the folders in it, such as Season 1."""
    return sorted(os.path.join(parent, f) for parent, _, files in os.walk(folder) for f in files
                  if f.lower().endswith(VIDEO_EXTENSIONS) and not f.startswith("."))


def main() -> None:
    section("Arabic subtitles for your video")
    print("  Finds them, or translates the English ones, and fits them to your file.")
    print()
    if not ensure_command("ffmpeg", "ffmpeg", "It reads the subtitles and the sound of the video."):
        return
    given = sys.argv[1:2]
    while path := typed_path(given.pop() if given else prompt("Video file, or a folder of videos (Enter = cancel)")):
        if os.path.isdir(path):
            videos = videos_in(path)
            todo = [v for v in videos if not saved_subtitle(v)]
            print(f"  {len(videos)} videos" + (f", {len(videos) - len(todo)} already have them." if len(todo) < len(videos) else "."))
            if todo:
                many_videos(todo)
            return
        if os.path.isfile(path) and path.lower().endswith(VIDEO_EXTENSIONS):
            one_video(path)
            return
        print("  That's not a video." if os.path.isfile(path) else f"  File not found: {path}")
    print("  Cancelled.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n  Stopped.")
