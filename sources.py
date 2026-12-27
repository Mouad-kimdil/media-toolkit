"""
Where a movie or an episode can be watched. Everything is searched at the same time:

  this computer      video files in Movies, Videos and Downloads
  YouTube            full-length uploads, also in several parts, including official channels
  Internet Archive   public feature films and classic series
  JustWatch          the official services that have it in your country (opens the browser)
  Viu                one more official service, which JustWatch doesn't know everywhere (opens the browser)
"""

import os
import re
import subprocess
import sys
import unicodedata
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from dataclasses import dataclass
from typing import Callable

import parts
import settings
import video_download
import viu
from arabic_subs import (ARABIC_LETTERS, JUSTWATCH, Captions, Episode, Title, fetch_json, parallel, parse_runtime,
                         simplify, spoken_minutes, subtitles_paused)
from players import VIDEO_EXTENSIONS
from ui import prompt

ARCHIVE = "https://archive.org"
FOLDERS = ("~/Movies", "~/Videos", "~/Downloads")

NOT_THE_REAL_THING = (
    "reaction", "reacts", "react", "abridged", "review", "reviews", "recap", "trailer", "teaser", "explained",
    "mashup", "amv", "gameplay", "parody", "try not to", "soundtrack", "commentary", "fact", "facts", "breakdown", "watching",
    "podcast", "deep dive", "analysis", "ff", "fanfic", "fanfiction", "essayez", "reactions", "after show", "compilation", "variety",
    "inceleme", "incelemesi", "fragman", "fragmanı", "özet", "özeti", "sahne", "sahnesi", "sahneleri", "tanıtım",
    "رد فعل", "ردة فعل", "ردود فعل", "تحليل",
    "avance", "resumen", "reseña", "إعلان", "برومو", "ملخص", "مراجعة", "كواليس", "مشهد", "مشاهد", "لقطات", "أغنية", "أغاني",
)
NOT_THE_REAL_THING_ASIAN = ("예고", "요약", "리뷰", "하이라이트", "몰아보기", "메이킹", "预告", "預告", "花絮", "解说", "解說", "予告",
                            "리액션", "반응", "リアクション", "同時視聴", "反应")
OTHER_CHANNELS = re.compile(r"\b(?:gam(?:ing|es?|er|ers|eplay)|podcasts?|react(?:s|ions?)?|recaps?|reviews?)\b|ゲーム|게임|리뷰|游戏", re.I)
# These are compared with _plain() text: no accents, and one spelling for Arabic letters.
EPISODE_WORDS = r"(?<![^\W\d_])(?:episode|episodio|eps?|e|capitulo|cap|bolum|الحلقه|حلقه|ح)\s*[.#:-]?\s*|#\s*"
EPISODE_AFTER = r"(?<!\d)0*(\d{1,4})\s*\.?\s*(?:bolum|회|화|集|回|話|话)"
SEASON_WORDS = (r"(?<![^\W\d_])(?:season|saison|temporada|الموسم|الجزء|ج|시즌)\s*|第\s*(?=\d+\s*[季期部])"
                r"|(?<![^\W_])s(?=\d{1,2}(?:\b|\s*e))")
OTHER_DUBS = ("hindi", "urdu", "español", "doblado", "dublado", "portuguese", "kiswahili", "swahili", "malay", "indo", "tamil",
              "telugu", "bangla", "tagalog", "russian", "french", "vf", "português", "dub", "dubbed")
# Words that say in which language people speak. "Sub Indo" is something else: the original voices with subtitles.
DUB_WORDS = re.compile(r"\b(?:dub(?:s|bed|bing)?|doblad[oa]|audio latino|dublad[oa]|dublaj\w*|doublage|synchro|lektor|voice ?over|agasobanuye"
                       r"|imetafsiriwa|l[oồ]ng ti[eế]ng|thuy[eế]t minh)\b|พากย์|озвуч|дубляж|दुब|डब|더빙|吹き?替|配音|دوبله", re.I)
VOICES = {
    "hi": r"hindi|हिंदी|हिन्दी", "ur": r"urdu|اردو", "ta": r"tamil|தமிழ்", "te": r"telugu|తెలుగు", "bn": r"bangla|bengali|বাংলা", "id": r"indo(?:nesia\w*)?",
    "ms": r"malay\w*", "tl": r"tagalog|filipino", "sw": r"(?:ki)?swahili", "es": r"español|spanish|castellano", "pt": r"portugu[eê]s\w*",
    "ru": r"russian|русск\w*", "fr": r"french|français\w*|vf", "de": r"german|deutsch", "it": r"italiano?", "pl": r"polish|polski", "tr": r"turkish|türkçe",
    "fa": r"farsi|persian|فارسی", "vi": r"vietnamese", "th": r"thai",
}
SUBTITLES = r"(?:sub(?:title[sd]?|bed|titulad[oa]|s)?|altyaz[ıi]\w*|legendado|cc)"
PATIENCE = 6  # seconds the Internet Archive may take longer than the others; it stalls now and then
ROMAN = {"ii": 2, "iii": 3, "iv": 4}
ARABIC_ORDINALS = ("اول", "ثاني", "ثالث", "رابع", "خامس", "سادس", "سابع", "ثامن", "تاسع", "عاشر")

# How channels name an episode: of the first season, and of later ones. {all} counts through all seasons.
EPISODE_NAMES = {
    "ar": ("{name} الحلقة {number}", "{name} الجزء {season} الحلقة {number}"),
    "tr": ("{name} {number}. Bölüm", "{name} {all}. Bölüm"),
    "ko": ("{name} {number}회", "{name} 시즌{season} {number}회"),
    "zh": ("{name} 第{number}集", "{name} 第{season}季 第{number}集"),
    "ja": ("{name} 第{number}話", "{name} 第{season}期 第{number}話"),
    "es": ("{name} capítulo {number}", "{name} temporada {season} capítulo {number}"),
    "": ("{name} episode {number}", "{name} season {season} episode {number}"),
}
# What surrounds the name in the title of a video. It is cut there.
EDGES = re.compile(
    r"[|｜•♥#《》【】\[\]()«»“”\"]|\s[-–—:]+\s|\b(?:19|20)\d\d\b|s\d{1,2}\s*e\d+|#\s*\d+|第\s*\d+\s*[季期部集話话回]"
    r"|\b(?:season|saison|temporada|episode|épisode|episodio|cap[ií]tulo|ep|eps|الموسم|الجزء|الحلقة|الحلقه|حلقة)(?![^\W\d_])[\s.:#-]*(?:\d+|ال\w+)"
    r"|\d+\s*\.?\s*(?:sezon|b[öo]l[üu]m|회|화|集|回|話|话)", re.I)
AROUND = re.compile(
    r"\b(?:eng(?:lish)?|arabic|indo|sub(?:s|bed|titles?|titled)?|dubbed|full|movies?|film|official|complete|completo|series?|episodes?|all"
    r"|seasons?|playlist|hd|fhd|uhd|4k|\d{3,4}p|izle|tek parça|vostfr|vf|officiel|k-?drama|drama|cc|multi-?sub|tüm|tam|bölümler|bölümleri|sezonlar|مسلسل|المسلسل|الكوري|التركي|الياباني|كوري|تركي|[أا]نمي|مشاهدة|فيلم|كامل|كاملة|الحلقات|حلقات|جميع|مترجم|مترجمة|مدبلج|حصريا|حصرياً)\b", re.I)

# Broadcasters and publishers that put whole episodes on YouTube. Their name helps to find them. Only
# official channels are used from these searches, because the rest is mostly people talking about the episode.
OFFICIAL_SEARCHES = {
    "ko": ("{title} EP.{number} KBS WORLD", "{title} EP{number:02} SBS World", "[Full/K-Drama] {title} EP.{number}"),
    "ja": ("{name} 第{number:02}話 公式", "{title} episode {number} full english subtitle"),
}
OFFICIAL_CHANNELS = ("UCC9Z3xWtHUFNu8sZXf67skw",)  # broadcasters without YouTube's own check mark: SBS World
MOVIE_NAMES = {"ar": "{name} فيلم كامل", "tr": "{name} tek parça", "es": "{name} película completa", "": "{name} full movie"}
LANGUAGES = {
    "TR": "tr", "KR": "ko", "JP": "ja", **dict.fromkeys(("CN", "TW", "HK"), "zh"),
    **dict.fromkeys(("ES", "MX", "AR", "CO", "CL", "PE", "VE"), "es"),
}

PART = re.compile(r"[(\[]\s*(\d)\s*/\s*(\d)\b[^)\]]*[)\]]")  # "(2/4)", "(4/4, FIN)"


@dataclass
class Source:
    label: str
    kind: str  # "play" (our player), "parts" (the same, several links), "file", "browser" or "tool" (ani-cli, mov-cli)
    url: str = ""
    run: Callable | None = None  # for "tool"


# ─── Matching names ──────────────────────────────────────────────────────────

def _plain(text: str) -> str:
    """Lower case, without accents and the many ways to type the same Arabic or Turkish letter."""
    text = unicodedata.normalize("NFKD", text.lower())
    text = re.sub("[\u0300-\u036f\u0640\u064b-\u0655\u0670]", "", text)  # accents, stretched letters, vowel signs
    return unicodedata.normalize("NFC", text).translate(str.maketrans("ةىı", "هيi"))


def _words(text: str) -> str:
    return " " + " ".join(re.findall(r"[^\W_]+", _plain(text).replace("×", " x "))) + " "


def _loose(text: str) -> str:
    """For names that are written in several ways: "Dr. Stranger" and "Doctor Stranger", "The Master's Sun"."""
    return " ".join({"dr": "doctor"}.get(w, w) for w in _words(text).split() if w not in ("the", "a", "an"))


def pieces_of(text: str) -> list[str]:
    """The names in the title of a video, without everything that is usually written around them."""
    pieces = (" ".join(AROUND.sub(" ", piece).split()).strip(" -–—:،,.!?/") for piece in EDGES.split(text))
    return [piece for piece in pieces if re.search(r"[^\W\d_]{2}|[\u3400-\u9fff\uac00-\ud7af]", piece)]


def _place_of_name(text: str, title: Title) -> int:
    """How surely a video is about this title: 0 = it begins with exactly this name, 1 = it has it, 2 = only inside a longer name."""
    wanted = {_words(name) for name in title.names}
    pieces = [_words(piece) for piece in pieces_of(text)]
    return 0 if pieces and pieces[0] in wanted else 1 if wanted & set(pieces) else 2


def is_about(text: str, title: Title) -> bool:
    """A name of one word is often a part of other names: "Stranger" isn't "Dr. Stranger", "The Veil" isn't "Split the Veil"."""
    def is_short(name: str) -> bool:
        if re.search("[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", name):
            return len(simplify(name)) < 4
        return len([word for word in _words(name).split() if word not in ("the", "a", "an")]) < 2

    return _place_of_name(text, title) < 2 or names_match([name for name in title.names if not is_short(name)], text)


def names_match(names: list[str], text: str) -> bool:
    """True if one of the names appears in the text as whole words."""
    for name in names:
        if _words(name).strip() and _words(name) in _words(text):
            return True
        short, whole = simplify(_plain(name)), simplify(_plain(text))
        asian = re.search("[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", name)  # written without spaces
        if len(short) >= (3 if asian else 8) and short in whole:
            return True
    return False


def episode_in(text: str) -> tuple[int | None, set[int]]:
    """Season (None = not mentioned) and episode numbers mentioned in a video name."""
    text = re.sub(rf"(الموسم|الجزء|الحلقه)\s+ال(حادي|{'|'.join(ARABIC_ORDINALS)})[هي]?(\s+عشره?)?(?![^\W_])(?!\s+و)",
                  lambda m: f"{m[1]} {(m[2] in ARABIC_ORDINALS and ARABIC_ORDINALS.index(m[2])) + 1 + 10 * bool(m[3])}",
                  _plain(text))
    short = re.search(r"(?<!\d)(\d{1,2})x(\d{1,3})(?!\d)", text)  # 1x05
    if short:
        return int(short.group(1)), {int(short.group(2))}
    season = re.search(rf"(?:{SEASON_WORDS})0*(\d{{1,2}})|(\d{{1,2}})(?:(?:st|nd|rd|th) season|\s*\.?\s*sezon)", text)
    numbers = {int(n) for n in re.findall(rf"(?:{EPISODE_WORDS})0*(\d{{1,4}})(?!\d)", text)}
    numbers |= {int(n) for n in re.findall(r"(?<=\d)e0*(\d{1,4})(?!\d)", text)}  # s01e05
    numbers |= {int(n) for n in re.findall(EPISODE_AFTER, text)}
    return int(season.group(1) or season.group(2)) if season else None, numbers


def overall_number(title: Title, episode: Episode) -> int:
    """The number of an episode when all seasons are counted together. 0 = unknown."""
    return title.episodes.index(episode) + 1 if episode in title.episodes else 0


def is_wanted(text: str, title: Title, episode: Episode | None) -> bool:
    """Does a video name look like this movie or episode, rather than a clip or reaction?"""
    if not names_match(title.names, text) or names_match(title.rivals, text):
        return False
    own = _words(" ".join(title.names))
    if any(_words(w) in _words(text) and _words(w) not in own for w in NOT_THE_REAL_THING):
        return False
    if any(w in text for w in NOT_THE_REAL_THING_ASIAN):
        return False
    if not episode:
        return True
    season, numbers = episode_in(text)
    if season is None and not title.anilist:  # "Bab Al-Hara 10 - Episode 2", but not "Çukur 2. Bölüm"
        after_name = [re.search(rf"{re.escape(_words(name).rstrip())} ?(\d{{1,2}}|ii|iii|iv) (?!bolum|회|화|集|回|話|话)\D", _words(text))
                      for name in title.names]
        season = next((ROMAN.get(m[1]) or int(m[1]) for m in after_name if m), None)
    if season is None and episode.season > 1 and not title.anilist:  # Turkish series count on: season 2 starts at 27
        return overall_number(title, episode) in numbers
    if episode.number not in numbers:
        return False
    if season is None:
        return True
    return season == episode.season or bool(title.anilist and episode_in(title.name)[0] == season)


def length_fits(minutes: float, title: Title, episode: Episode | None) -> bool:
    """Compare a video's length with the real one, to skip clips and mislabelled uploads."""
    known = title.runtime >= 5 or title.anilist or not episode  # the catalogue has a few series of "1 min"
    if title.runtime and known:
        slack = 0.06 if not episode else 0.15 if title.anilist else 0.3  # an anime is as long as it says
        return title.runtime * (1 - slack) <= minutes <= title.runtime * (1 + slack)
    return minutes >= (15 if episode else 40)


def is_whole(minutes: float, spoken: list[float]) -> bool:
    """Does a video end soon after the last line of the subtitles? `spoken` = spoken_minutes()."""
    return any(-max(2, 0.045 * last) <= minutes - last <= max(3, 0.12 * last) for last in spoken)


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


def _loosely(title: Title) -> Title:
    """The same title, to compare with _loose() names of videos."""
    return Title(_loose(title.name) or title.name, title.kind, runtime=title.runtime, anilist=title.anilist, episodes=title.episodes,
                 other_names=[_loose(n) for n in title.names], rivals=[_loose(n) for n in title.rivals])


def _on_youtube(query: str) -> list[dict]:
    found = video_download.get_video_info(f"ytsearch25:{query}", playlist=True)
    return [v for v in (found or {}).get("entries") or [] if v]


def in_parts(videos: list[dict], title: Title, episode: Episode | None) -> list[list[dict]]:
    """
    Uploads of this movie or episode in several parts. Some parts may be missing. The name may differ a little,
    because a channel, a number of parts and a total length that all fit are already a good sign.
    """
    loose = _loosely(title)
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


def local_queries(title: Title, episode: Episode | None, names: list[tuple[str, str]]) -> list[str]:
    """What to search for under the original and the Arabic name, the way channels of that language write it."""
    if not episode:
        return [MOVIE_NAMES.get(language, MOVIE_NAMES[""]).format(name=name) for name, language in names]
    return [
        EPISODE_NAMES.get(language, EPISODE_NAMES[""])[episode.season > 1].format(
            name=name, season=episode.season, number=episode.number, all=overall_number(title, episode) or episode.number)
        for name, language in names
    ]


def official_queries(title: Title, episode: Episode | None, names: list[tuple[str, str]]) -> list[str]:
    if not episode or episode.season > 1:
        return []
    native = next(((name, language) for name, language in names if language != "ar"), ("", ""))
    return [q.format(title=title.name, name=native[0], number=episode.number) for q in OFFICIAL_SEARCHES.get(native[1], ())]


def is_official(video: dict) -> bool:
    return bool(video.get("channel_is_verified")) or video.get("channel_id") in OFFICIAL_CHANNELS


def _other_dub(video: dict) -> bool:
    about = _words(f"{video.get('title') or ''} {video.get('channel') or ''}")
    return not ARABIC_LETTERS.search(about) and any(_words(language) in about for language in OTHER_DUBS)


def is_foreign_dub(name: str, original: set[str]) -> bool:
    """Does the name of a video say that it has other voices than the `original` languages or Arabic?"""
    if ARABIC_LETTERS.search(name) and not re.search("دوبله|فارسی|اردو", name):
        return False
    voices = "|".join(words for language, words in VOICES.items() if language not in original)
    written = rf"(?:{voices}|eng?(?:lish)?|spa|ind)"
    spoken = re.sub(rf"\b{SUBTITLES}\W*(?:in\W+)?(?:{written}\b\W*)+|(?:\b{written}\W+)+{SUBTITLES}\b", " ", name, flags=re.I)
    own = "|".join(words for language, words in VOICES.items() if language in original)
    if DUB_WORDS.search(spoken) and not (own and re.search(rf"\b(?:{own})\b", spoken, re.I)) and not re.search(r"\barabic\b", spoken, re.I):
        return True
    return bool(re.search(rf"(?<![^\W_])(?:{voices})(?![^\W_])", spoken, re.I))


def _other_year(text: str, title: Title) -> bool:
    """Probably something else with the same name: "Grand Hotel 2016" isn't the series of 2011."""
    years_in = lambda words: {int(y) for y in re.findall(r"(?<!\d)(?:19[3-9]\d|20[0-3]\d)(?!\d)", words)}
    years = years_in(text) - years_in(" ".join(title.names))
    return title.year[:4].isdigit() and bool(years) and all(abs(year - int(title.year[:4])) > 1 for year in years)


def on_youtube(title: Title, episode: Episode | None, names: list[tuple[str, str]] = (), spoken=lambda: None) -> list[Source]:
    """
    `names` are other names to search for, see local_names. `spoken` gives the real length, see spoken_minutes: only
    videos that have it are listed, because names say little about reactions, recaps and shows with the same name.
    If it isn't known (an empty list), only official channels are.
    """
    if not episode:
        queries = [f"{title.name} {title.year} full movie"]
    elif title.anilist:
        queries = [f"{name} episode {episode.number}" for name in title.names[:2]]
    else:
        queries = [f"{title.name} season {episode.season} episode {episode.number}"]
        if episode.season == 1:  # how channels name a series with a single season
            queries += [f"{title.name} EP{episode.number:02} full episode", f"{title.name} episode {episode.number}"]
    queries += local_queries(title, episode, names)
    official = official_queries(title, episode, names)
    found = parallel(_on_youtube, queries + official)
    results = [v for videos in found[:len(queries)] for v in videos]
    results += [v for videos in found[len(queries):] for v in videos if is_official(v)]
    uploads = in_parts(results, title, episode)
    if uploads and not any(all(upload) for upload in uploads):  # look for the missing parts by their own name
        name = next(v["title"] for v in uploads[0] if v)
        uploads = in_parts(results + _on_youtube(PART.sub(" ", name)), title, episode)
    real, unsure = spoken(), set()

    def is_right(video: dict, seconds: float) -> bool:
        if real:
            return is_whole(seconds / 60, real)
        if not length_fits(seconds / 60, title, episode):
            return False
        if real is not None and not (is_official(video) and _place_of_name(PART.sub(" ", video["title"]), title) < 2):
            unsure.add(video["url"])
        return video["url"] not in unsure

    videos = {}
    for v in results:
        name = v.get("title") or ""
        if OTHER_CHANNELS.search(v.get("channel") or ""):
            continue
        if not PART.search(name) and is_wanted(name, title, episode) and is_right(v, v.get("duration") or 0):
            videos[v["url"]] = v
    if episode:
        videos = {url: v for url, v in videos.items() if is_about(v["title"], title)}
        uploads = [upload for upload in uploads if any(v and is_about(PART.sub(" ", v["title"]), title) for v in upload)]
    for upload in uploads:
        seconds = sum(v.get("duration") or 0 for v in upload if v)
        if all(upload) and is_right(upload[0], seconds):
            whole = " ".join(PART.sub(" ", upload[0]["title"]).split())
            links = " ".join(v["url"] for v in upload)
            videos[links] = {**upload[0], "title": whole, "url": links, "duration": seconds, "parts": f" in {len(upload)} parts"}
    # Verified channels first: that's where the rights holders publish. Broadcasters often use several parts.
    # Arabic subtitles go best with the original sound, or an Arabic one.
    def rank(video: dict) -> tuple:
        name = video.get("title") or ""
        place = _place_of_name(name, title) if episode else 0
        other = bool(episode) and episode.season == 1 and _other_year(name, title)
        original = names_match([n for n, language in names if language != "ar"], name)  # few others know it
        return other, not is_official(video) or place == 1, place - original, _other_dub(video), "parts" not in video

    original = {language for _, language in names}
    videos = {url: v for url, v in videos.items() if not is_foreign_dub(v["title"], original)}
    if unsure:
        why = ("the subtitle service is busy, so try again in a few minutes" if subtitles_paused()
               else "there are no subtitles to compare them with")
        print(f"  (Left out {len(unsure)} that couldn't be checked: {why}.)")
    ranked = sorted(videos.values(), key=rank)
    return [
        Source(f"YouTube — {v['title']} ({v['duration'] / 60:.0f} min{v.get('parts', '')}, "
               f"{(v.get('channel') or '?').strip()}{' ✓' if is_official(v) else ''})",
               "parts" if "parts" in v else "play", v["url"])
        for v in ranked[:6]
    ]


def _archive_minutes(runtime: str) -> float:
    parts = re.findall(r"\d+", runtime)
    if ":" not in runtime or len(parts) < 2:
        return float(parse_runtime(runtime))
    numbers = [int(p) for p in parts[:3]]
    return numbers[0] * 60 + numbers[1] if len(numbers) == 3 or numbers[0] < 5 else numbers[0]


def _classic_episodes(title: Title, episode: Episode) -> list[Source]:
    """Episodes of old series, from the archive's own collection of classic television."""
    if title.anilist:
        return []
    name, loose = _loose(title.name), _loosely(title)
    query = f'title:("{name}") AND mediatype:movies AND collection:classic_tv'
    data = fetch_json(f"{ARCHIVE}/advancedsearch.php?q={urllib.parse.quote(query)}&fl[]=identifier&fl[]=title"
                      "&sort[]=downloads+desc&rows=200&output=json")
    found = []
    for item in ((data or {}).get("response") or {}).get("docs") or []:
        text = _loose(f"{item.get('title') or ''} {item['identifier']}")
        same_name = len(simplify(episode.name)) >= 8 and f" {_loose(episode.name)} " in f" {text} "
        if f"{text} ".startswith(f"{name} ") and (same_name or is_wanted(text, loose, episode)):
            found.append(Source(f"Internet Archive — {item.get('title') or text}", "play", item["identifier"]))
    return found[:3]


def on_internet_archive(title: Title, episode: Episode | None) -> list[Source]:
    if episode:
        return _classic_episodes(title, episode)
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
      objectType
      content(country: $country, language: "en") { title originalReleaseYear originalTitle productionCountries externalIds { imdbId } }
      arabic: content(country: $country, language: "ar") { title }
      offers(country: $country, platform: WEB) { monetizationType standardWebURL package { clearName } }
    } }
  }
}
"""
NO_LONGER_FREE = ("Crunchyroll",)  # since 2026, but JustWatch still lists it as free with ads
OFFER_KINDS = {"FREE": "free", "ADS": "free with ads", "FLATRATE": "subscription", "RENT": "rent", "BUY": "buy"}


def on_justwatch(title: Title, country: str) -> list[dict]:
    """What JustWatch knows about a title: its names, and who offers it."""
    if not title.imdb_id:
        return []
    data = fetch_json(JUSTWATCH, {"query": OFFERS, "variables": {"country": country, "name": title.name}})
    nodes = [e["node"] for e in (((data or {}).get("data") or {}).get("popularTitles") or {}).get("edges") or []]

    def number(node: dict) -> str:
        return ((node.get("content") or {}).get("externalIds") or {}).get("imdbId") or ""

    def is_same(node: dict) -> bool:  # it has no IMDb number for some titles
        about, kind = node.get("content") or {}, "MOVIE" if title.kind == "movie" else "SHOW"
        return (not number(node) and node.get("objectType") == kind and _words(about.get("title") or "") == _words(title.name)
                and str(about.get("originalReleaseYear")) == title.year[:4])

    return [n for n in nodes if number(n) == title.imdb_id] or [n for n in nodes if is_same(n)][:1]


def language_of(known: list[dict]) -> str:
    """The original language of what JustWatch knows, if it's one of LANGUAGES."""
    countries = (known[0]["content"].get("productionCountries") or []) if known else []
    return next((LANGUAGES[c] for c in countries if c in LANGUAGES), "")


def local_names(title: Title, known: list[dict]) -> list[tuple[str, str]]:
    """
    The original and the Arabic name of a title, each with its language, from what JustWatch knows. Channels
    rarely use the English name. They are also added to the title, so that their videos are recognised.
    """
    if title.anilist or not known:
        return []
    content = known[0]["content"]
    language = language_of(known)
    names, seen = [], {_words(title.name)}
    original = re.sub(r"\s*\([^)]*\)", "", content.get("originalTitle") or "")  # "주몽 (Jumong)"
    for name, its in ((original, language), ((known[0].get("arabic") or {}).get("title") or "", "ar")):
        if ARABIC_LETTERS.search(name):
            its = "ar"
        elif its == "ar":  # an Arabic name in Latin letters is a guess of the catalogue
            continue
        if _words(name).strip() and _words(name) not in seen:
            seen.add(_words(name))
            names.append((name, its))
            if name not in title.other_names:
                title.other_names.append(name)
    return names


def on_official_services(known: list[dict]) -> list[Source]:
    best = {}
    for node in known:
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


def on_viu(title: Title, episode: Episode | None, known: list[dict], country: str) -> list[Source]:
    """
    Viu has no years, so the language has to be right too. "Moon River" has the original voices, "Qadar Al Arwah - Moon
    River" Arabic ones.
    """
    language = language_of(known)
    listed = any((offer.get("package") or {}).get("clearName") == "Viu" for node in known for offer in node.get("offers") or [])
    if not episode or title.anilist or listed or language not in viu.CATEGORIES:
        return []
    wanted, found = {_loose(name) for name in title.names}, {}
    for series in viu.series(country, language):
        name, season = viu.name_and_season(series["name"])
        original = _loose(name) in wanted
        if season == episode.season and (original or " - " in name and _loose(name.rsplit(" - ", 1)[1]) in wanted):
            found.setdefault(original, series)
    sources = []
    for original in sorted(found, reverse=True):
        if link := viu.first_episode(country, found[original]["id"]):
            price = OFFER_KINDS["ADS" if found[original]["free"] else "FLATRATE"]
            sources.append(Source(f"Viu{'' if original else ' with Arabic voices'} — official, {price} (opens in the browser, at episode 1)",
                                  "browser", link))
    return sources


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
    known = on_justwatch(title, country or "US")
    names = local_names(title, known)
    spoken = ThreadPoolExecutor(1).submit(spoken_minutes, episode.subtitle_id if episode else title.movie_subtitle_id)
    searches = [
        lambda: on_this_computer(title, episode) if not download else [],
        lambda: on_youtube(title, episode, names, spoken.result),
        lambda: on_internet_archive(title, episode),
        lambda: on_official_services(known) if not download else [],
        lambda: on_viu(title, episode, known, country or "US") if not download else [],
    ]

    def attempt(search) -> list[Source]:
        try:
            return search()
        except Exception as e:  # one broken site must not hide the others
            print(f"  (one source failed: {e})")
            return []

    pool = ThreadPoolExecutor(len(searches))
    computer, youtube, archive, services, on_viu_too = [pool.submit(attempt, search) for search in searches]
    found = [*computer.result(), *youtube.result()]
    try:
        found += archive.result(PATIENCE)
    except TimeoutError:
        print("  (The Internet Archive doesn't answer right now, so it was left out.)")
    pool.shutdown(wait=False)
    official = services.result() + on_viu_too.result()
    return found + sorted(official, key=lambda source: "official, free" not in source.label)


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
