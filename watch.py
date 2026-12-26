"""The flow shared by movies.py and anime.py: pick a title, pick a source, watch or download it."""

import os
import re
import subprocess
import webbrowser

import video_download
from arabic_subs import Captions, Episode, Title, describe, get_arabic
from picker import open_search, pick_action, pick_episodes, pick_season, pick_title
from player_shim import subtitle_args
from players import (copy_subtitle, ensure_command, ensure_player, list_videos, new_session, new_videos,
                     player_env, safe_filename)
from sources import Source, archive_file, captions_of, file_name, find_sources, get_country
from ui import ask_folder, ask_yes_no, prompt, prompt_choice, section


def pick_source(title: Title, episode: Episode | None, tools: list[Source], download: bool) -> Source | None:
    country = "" if download else get_country()
    name = file_name(title, episode)
    print(f"  Looking for {name} everywhere…")
    sources = find_sources(title, episode, country, download) + tools
    sources.append(Source("Paste a link (a page or a video address)", "link"))
    section(f"Where to {'download' if download else 'watch'} {name}")
    for i, s in enumerate(sources, 1):
        print(f"  {i}) {s.label}")
    print()
    choice = prompt_choice("Number (q = back)", [*map(str, range(1, len(sources) + 1)), "q"], "1")
    return None if choice == "q" else sources[int(choice) - 1]


def resolve(source: Source) -> tuple[str, dict]:
    """Turn a source into something playable: (link or path, details from yt-dlp)."""
    if source.kind == "file":
        return source.url, {}
    if source.kind == "link":
        url = prompt("Paste the link").strip()
        url = video_download.normalize_url(url) if url else ""
    elif not source.url.startswith("http"):  # an Internet Archive item
        url = archive_file(source.url)
        if not url:
            print("  That item has no playable video file. Pick another one.")
        return url or "", {}
    else:
        url = source.url
    info = video_download.get_video_info(url) if url else None
    if info and info.get("_type") == "playlist":
        print("  That link is a list of videos. Paste the link of a single one.")
        info = None
    return (url, info) if info else ("", {})


def play(source: Source, subtitle_id: str) -> bool:
    """Play in our own player with Arabic subtitles. False = nothing was played."""
    target, info = resolve(source)
    if not target:
        return False
    player = ensure_player(("mpv", "vlc") if source.kind == "file" else ("mpv",))
    if not player:
        return False
    files = get_arabic(subtitle_id, captions_of(info) if info else Captions())
    print(f"  {describe(files)}")
    name, path = player
    cmd = [path, *subtitle_args(name, files), target]
    if name == "mpv":
        # YouTube needs a JavaScript runtime to offer every quality
        cmd += [f"--ytdl-raw-options-append=js-runtimes={r}" for r in list(video_download.js_runtimes())[:1]]
        print("  Keys: j = next subtitle, z / Shift+z = shift its timing, f = full screen, q = quit.", flush=True)
    else:
        cmd.append("--play-and-exit")
    subprocess.run(cmd, env=player_env(new_session(), None))
    return True


def watch(title: Title, episode: Episode | None, tools: list[Source]) -> None:
    while True:
        source = pick_source(title, episode, tools, download=False)
        if not source:
            return
        if source.kind == "tool":  # ani-cli and mov-cli have their own next / previous menu
            source.run([episode] if episode else [], None)
            return
        if source.kind == "browser":
            webbrowser.open(source.url)
            print("  Opened in your browser. Choose Arabic in the service's own subtitle menu if it has it.")
        elif not play(source, episode.subtitle_id if episode else title.movie_subtitle_id):
            continue  # let the user pick another source
        if not episode:
            return
        position = title.episodes.index(episode) + 1
        if position == len(title.episodes):
            print("  That was the last episode.")
            return
        following = title.episodes[position]
        if not ask_yes_no(f"Continue with {file_name(title, following)}?", "y"):
            return
        episode = following


def download(title: Title, picked: list[Episode | None], tools: list[Source], folder: str) -> None:
    if not ensure_command("ffmpeg", "ffmpeg", "It's needed for downloads."):
        return
    for i, episode in enumerate(picked):
        source = pick_source(title, episode, tools, download=True)
        if not source:
            return
        before = list_videos(folder)
        if source.kind == "tool":
            source.run([e for e in picked[i:] if e], folder)  # takes the remaining ones in one go
            by_number = {e.number: e.subtitle_id for e in picked if e}
            for file in new_videos(folder, before):
                match = re.search(r"(?:Episode |EP)(\d+)\.\w+$", file)
                finish(folder, file, by_number.get(int(match.group(1)), "") if match else title.movie_subtitle_id)
            if not new_videos(folder, before):
                print("  Nothing was downloaded. If ani-cli found no source, update it with: ani-cli -U")
            return
        url, info = resolve(source)
        if not url:
            continue
        quality = video_download.choose_quality(info["formats"]) if info.get("formats") else "best"
        opts = video_download.build_single_video_opts(info, folder, "mp4", quality)
        name = safe_filename(file_name(title, episode))
        opts["outtmpl"] = os.path.join(folder, name.replace("%", "%%") + ".%(ext)s")
        if not video_download.run_download(url, opts):
            print("  The download failed (see the error above).")
            continue
        for file in new_videos(folder, before) or [f for f in list_videos(folder) if os.path.splitext(f)[0] == name]:
            finish(folder, file, episode.subtitle_id if episode else title.movie_subtitle_id,
                   captions_of(info) if info else None)


def finish(folder: str, file: str, subtitle_id: str, captions: Captions | None = None) -> None:
    """Put the Arabic subtitles next to a downloaded video."""
    files = get_arabic(subtitle_id, captions)
    print(f"  Saved: {os.path.join(folder, file)}")
    print(f"  {describe(files)}")
    if files:
        print(f"  Saved: {copy_subtitle(files[0], folder, os.path.splitext(file)[0])}")


def run(what: str, search, load, make_tools) -> None:
    """`make_tools(title)` returns the extra command-line tools that can play a title."""
    title = pick_title(what, search)
    if not title:
        return
    if not load(title):
        print("  The episode list couldn't be loaded. Try again later.")
        return
    action = pick_action()
    if action == "browser":
        open_search(f"{title.name} {title.year} arabic subtitles")
        return
    picked: list[Episode | None] = [None]
    if title.kind == "series":
        picked = pick_episodes(pick_season(title), allow_range=action != "watch")
        if not picked:
            return
    tools = make_tools(title)
    if action == "watch":
        watch(title, picked[0], tools)
        return
    section("Save folder")
    folder = ask_folder("Folder to save to")
    if not folder:
        return
    if action == "download":
        download(title, picked, tools, folder)
        return
    for episode in picked:
        files = get_arabic(episode.subtitle_id if episode else title.movie_subtitle_id)
        name = safe_filename(file_name(title, episode))
        print(f"  {name} — {describe(files)}")
        if files:
            print(f"  Saved: {copy_subtitle(files[0], folder, name)}")
