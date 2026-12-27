#!/usr/bin/env python3
"""Watch a video or a whole list from a link, with Arabic subtitles."""

import os
import re
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
import anime
import movies
import my_links
import watch
from arabic_subs import Title
from picker import pick_episodes, pick_season
from sources import Source, episode_in
from ui import ask_yes_no, prompt, section
from video_subtitles import Name, find_episode, identify

# What surrounds the name in the title of a video. It is cut there.
EDGES = re.compile(
    r"[|｜•《》【】\[\]()«»“”\"]|\s[-–—:]+\s|\b(?:19|20)\d\d\b|s\d{1,2}\s*e\d+|#\s*\d+|第\s*\d+\s*[季期部集話话回]"
    r"|\b(?:season|saison|temporada|episode|épisode|episodio|cap[ií]tulo|ep|eps|الموسم|الجزء|الحلقة|الحلقه|حلقة)\b[\s.:#-]*(?:\d+|ال\w+)"
    r"|\d+\s*\.?\s*(?:sezon|b[öo]l[üu]m|회|화|集|回|話|话)", re.I)
AROUND = re.compile(
    r"\b(?:eng(?:lish)?|arabic|indo|sub(?:s|bed|titles?|titled)?|dubbed|full|movies?|film|official|complete|completo|series?|episodes?|all"
    r"|seasons?|playlist|hd|fhd|uhd|4k|\d{3,4}p|izle|tek parça|tüm|tam|bölümler|bölümleri|sezonlar|مسلسل|فيلم|كامل|كاملة|الحلقات|حلقات|جميع|مترجم|مترجمة|مدبلج|حصريا|حصرياً)\b", re.I)


def name_of(text: str) -> Name:
    """Title, year, season and episode from the title of a video, such as "ENG SUB《陈情令 The Untamed》EP02"."""
    season, numbers = episode_in(text)
    year = re.search(r"\b(?:19|20)\d\d\b", text)
    pieces = [" ".join(AROUND.sub(" ", piece).split()).strip(" -–—:،,.") for piece in EDGES.split(text)]
    title = next((piece for piece in pieces if re.search(r"[^\W\d_]{2}", piece)), text)
    latin = " ".join(re.findall(r"[a-z][a-z0-9'’:.&-]*", title, re.I))
    if re.search("[\u3400-\u9fff\uac00-\ud7af]", title) and len(latin) > 3:  # both names: the catalogue has the English one
        title = latin
    return Name(title, year[0] if year else "", season, min(numbers) if numbers else None)


def watch_list(info: dict, url: str) -> None:
    """A list: of a series the toolkit knows, or just some videos."""
    videos = my_links.videos_of(info)
    print(f"  {info.get('title') or 'A list'}: {len(videos)} videos")
    title = None
    if ask_yes_no("Is it a series or an anime?", "y"):
        about = name_of(info.get("title") or videos[0]["title"])
        about.episode = about.episode or 1  # so that series come first
        title = identify(about)
    if title and title.episodes:
        picked = pick_episodes(pick_season(title), allow_range=False)
        if picked:
            my_links.remember(title, info.get("webpage_url") or url, picked[0].season)
            source = next(iter(my_links.find(title, picked[0])), None)
            if not source:
                print("  That episode isn't clearly in the list. Which of these is it?")
                video = my_links.choose(videos)
                source = Source(f"Your list — {video['title']}", "play", video["url"]) if video else None
            if source:
                watch.watch(title, picked[0], (anime if title.anilist else movies).tools(title), source)
        return
    while video := my_links.choose(videos):
        watch.watch(Title(video["title"], "movie"), None, [], Source("Your link", "play", video["url"]))


def watch_video(info: dict, url: str) -> None:
    name = info.get("title") or "Video"
    print(f"  {name}")
    title = episode = None
    if ask_yes_no("Is it a film or an episode? Then more Arabic subtitles can be found", "y"):
        about = name_of(name)
        title = identify(about)
        episode = find_episode(title, about, ask=True) if title else None
    if not title or title.kind == "series" and not episode:
        title, episode = Title(name, "movie"), None
    elif episode and episode not in title.episodes:
        title.episodes = [episode]
    tools = (anime if title.anilist else movies).tools(title) if title.imdb_id or title.anilist else []
    watch.watch(title, episode, tools, Source(f"Your link — {name}", "play", info.get("webpage_url") or url))


def main() -> None:
    section("Watch a link")
    print("  A page with a video, or the list (playlist) of a whole series.")
    url = " ".join(sys.argv[1:]) or prompt("Paste the link (Enter = cancel)")
    info = my_links.open_link(url) if url else None
    if info:
        (watch_list if info.get("_type") == "playlist" else watch_video)(info, url)


if __name__ == "__main__":
    main()
