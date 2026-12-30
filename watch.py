"""The flow shared by movies.py and anime.py: pick a title, pick a source, watch or download it."""

import os
import re
import subprocess
import webbrowser

import arabic_subs
import fitting
import following
import history
import my_links
import parts
import position
import skip_songs
import subtitle_look
import video_download
from arabic_subs import (Captions, Episode, Title, describe, get_arabic, load_anime_details, load_details,
                         refresh_anime)
from picker import open_search, pick_action, pick_episodes, pick_season, pick_title
from player_shim import subtitle_args
from players import (copy_subtitle, ensure_command, ensure_player, list_videos, new_session, new_videos,
                     picture_options, player_env, position_file, safe_filename)
from sources import Source, archive_file, captions_of, file_name, find_sources, get_country
from ui import ask_folder, ask_yes_no, prompt_choice, section


def pick_source(title: Title, episode: Episode | None, tools: list[Source], download: bool) -> Source | None:
    country = "" if download else get_country()
    name = file_name(title, episode)
    print(f"  Looking for {name} everywhere…")
    sources = my_links.find(title, episode) + find_sources(title, episode, country, download)
    paid = [s for s in sources if s.kind == "browser" and "free" not in s.label]  # last, so that Enter never picks one
    sources = [s for s in sources if s not in paid] + tools
    default = "1" if sources else "q"
    sources += paid
    while True:
        section(f"Where to {'download' if download else 'watch'} {name}")
        if not any(s.kind != "browser" for s in sources):
            print("  Nothing was found that plays here.")
        for i, s in enumerate(sources, 1):
            print(f"  {i}) {s.label}")
        print()
        print("  l) I have my own link" + (" (this episode, or the list of the whole series)" if episode else ""))
        if not download:
            print(f"  v) Picture quality: {parts.quality()}p")
        choice = prompt_choice("Number (q = back)", [*map(str, range(1, len(sources) + 1)), "l", *("v" * (not download)), "q"], default)
        if choice == "q":
            return None
        if choice == "v":
            pick_quality()
            continue
        if choice != "l":
            return sources[int(choice) - 1]
        if own := my_links.ask(title, episode):
            return own


def pick_quality() -> None:
    """The picture quality for watching. It is remembered."""
    section("Picture quality")
    options = parts.qualities()
    for i, height in enumerate(options, 1):
        print(f"  {i}) {height}p" + (" (best)" if i == 1 else ""))
    print("\n  A smaller one needs much less internet (720p about half), and a little less of your computer.")
    now = options.index(parts.quality()) + 1
    parts.choose_quality(options[int(prompt_choice("Number", [str(i) for i in range(1, len(options) + 1)], str(now))) - 1])


def resolve(source: Source) -> tuple[str, dict]:
    """Turn a source into something playable: (link or path, details from yt-dlp)."""
    if source.kind == "file":
        return source.url, {}
    if source.kind == "parts":
        infos = parts.load(source.url.split())
        target = parts.address(infos) if infos else ""
        return (target, {"parts": infos}) if target else ("", {})
    if not source.url.startswith("http"):  # an Internet Archive item
        url = archive_file(source.url)
        if not url:
            print("  That item has no playable video file. Pick another one.")
        return url or "", {}
    info = my_links.just_opened.pop(source.url, None) or video_download.get_video_info(source.url)
    return (source.url, info) if info else ("", {})


def beside(video: str) -> list[str]:
    """Arabic subtitles saved next to a video. They were made to fit it."""
    base = os.path.splitext(video)[0]
    return [path for ending in (".srt", ".ass", ".vtt") if os.path.isfile(path := f"{base}.ar{ending}")]


def listen(source: Source, info: dict, files: list[str], session: str) -> list[str]:
    """Find out in the background which subtitles fit, where the sound can be had quickly."""
    if not fitting.needed(files) or source.kind == "file" and beside(source.url):
        return []
    videos = info.get("parts") or [info] if info else []
    if source.kind == "file":
        sounds = [([source.url], 0)]
    else:
        sounds = fitting.sound_of(videos, parts.lengths(videos), parts.sounds(videos))
    return fitting.start(source.url, files, sounds, session)


def play(source: Source, subtitle_id: str, start: float = 0, anime: tuple[int, int] = (0, 0)) -> tuple[float, float] | None:
    """
    Play in our own player with Arabic subtitles, from `start` seconds. `anime` is its number and episode for skip_songs.
    Returns (stopped at, duration), or None if nothing was played.
    """
    target, info = resolve(source)
    if not target:
        return None
    player = ensure_player(("mpv", "vlc") if source.kind == "file" else ("mpv",))
    if not player:
        return None
    files = beside(target) if source.kind == "file" else []
    files = files or get_arabic(subtitle_id, captions_of(info) if info else Captions())
    fitted = fitting.known(source.url, files)
    print(f"  {describe(fitted or files)}")
    target = parts.single(info) or target
    name, path = player
    session = new_session()
    listening = [] if fitted or name != "mpv" else listen(source, info, files, session)
    files = fitted or files
    stopped = position_file(session, "")
    cmd = [path, *picture_options(name), *subtitle_args(name, files), *subtitle_look.arguments(name, path),
           *position.tracking(name, stopped, start), *skip_songs.arguments(name, *anime), *listening, target]
    if name == "mpv":
        # YouTube needs a JavaScript runtime to offer every quality
        cmd += [f"--ytdl-raw-options-append=js-runtimes={r}" for r in list(video_download.js_runtimes())[:1]]
        cmd.append(f"--ytdl-format={parts.format_for_mpv()}")
        if target.startswith("edl://"):  # that is no title for a window
            cmd.append(f"--force-media-title={source.label.removeprefix('YouTube — ')}")
        print("  Keys: j = next subtitle, z / Shift+z = shift its timing, f = full screen, q = quit.", flush=True)
    else:
        cmd.append("--play-and-exit")
    subprocess.run(cmd, env=player_env(session, None))
    return position.read(stopped)


def remember_played(title: Title, source: Source, played: list[tuple]) -> None:
    """Write down what was watched in ani-cli or mov-cli."""
    for key, seconds, duration in played:
        *season, number = key.split(":")
        episode = next((e for e in title.episodes if str(e.number) == number and season in ([], [str(e.season)])), None)
        if duration and (episode or title.kind == "movie"):
            history.record(title, episode, file_name(title, episode), source, seconds, duration)


def offer_to_follow(title: Title) -> None:
    """More episodes are coming: offer to tell about them."""
    if (title.upcoming or title.not_out_yet) and not following.is_followed(title):
        if ask_yes_no("Put it on your list, so that the menu tells you when a new episode is out?", "y"):
            following.follow(title)
            print("  Done.")


def watch(title: Title, episode: Episode | None, tools: list[Source], source: Source | None = None,
          start: float = 0) -> None:
    """Watch, and offer the next episode at the end. `source` and `start` continue something."""
    while True:
        source = source or pick_source(title, episode, tools, download=False)
        if not source:
            return
        name = file_name(title, episode)
        if source.kind == "tool":  # ani-cli and mov-cli have their own next / previous menu
            played = source.run([episode] if episode else [], None, start)
            if played:
                remember_played(title, source, played)
                return
            print("\n  Pick another source, or q to go back.")
            source = None
            continue
        if source.kind == "browser":
            webbrowser.open(source.url)
            print("  Opened in your browser. Choose Arabic in the service's own subtitle menu if it has it.")
            history.record(title, episode, name, source)
        else:
            stopped = play(source, episode.subtitle_id if episode else title.movie_subtitle_id, start,
                           (skip_songs.anime_id(title), episode.number if episode else 1))
            if stopped == (0, 0):
                print("  The video didn't start. Try another source, or q to go back.")
            if not stopped or stopped == (0, 0):
                source = None
                continue
            finished = history.record(title, episode, name, source, *stopped)
            if stopped[1] and not finished:
                if stopped[0] >= history.TOO_SHORT:
                    print(f"  Stopped at {history.clock(stopped[0])}. To go on later, choose c in the main menu.")
                return
        if not episode:
            return
        index = title.episodes.index(episode) + 1
        if index == len(title.episodes):
            print("  That was the last episode.")
            offer_to_follow(title)
            return
        following = title.episodes[index]
        if not ask_yes_no(f"Continue with {file_name(title, following)}?", "y"):
            return
        if source.kind == "browser":
            history.record(title, episode, name, source, finished=True)
        episode, source, start = following, None, 0


def resume(entry: dict, make_tools) -> None:
    """Continue something from the history, with the next episode if the last one was finished."""
    title = Title(**entry["title"])
    print(f"  {history.describe(entry)}")
    picked = entry["next"] if entry["finished"] else entry["episode"]
    episode = Episode(**picked) if picked else None
    if entry["finished"] and not episode:
        print("  You watched this to the end. Playing it again.")
        episode = Episode(**entry["episode"]) if entry["episode"] else None
    if episode:
        if title.anilist:
            refresh_anime(title)  # new episodes may have aired
        loaded = load_anime_details(title) if title.anilist else load_details(title)
        same = [e for e in title.episodes if (e.season, e.number) == (episode.season, episode.number)]
        if loaded and same:
            episode = same[0]
        else:  # no connection: a file on this computer can still be played
            title.episodes = [episode]
    tools = make_tools(title)
    if entry["finished"]:
        watch(title, episode, tools)
        return
    source = Source(**entry["source"])
    if source.kind == "tool":
        source = next((t for t in tools if t.label == source.label), None)
    elif source.kind == "file" and not os.path.isfile(source.url):
        print(f"  {source.url} is no longer there.")
        source = None
    watch(title, episode, tools, source, max(0, entry["position"] - 5))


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
                print("  Nothing was downloaded.")
            return
        url, info = resolve(source)
        if not url:
            continue
        name = safe_filename(file_name(title, episode))
        if "parts" in info:
            saved = parts.save(info["parts"], folder, name)
        else:
            quality = video_download.choose_quality(info["formats"]) if info.get("formats") else "best"
            opts = video_download.build_single_video_opts(info, folder, "mp4", quality)
            opts["outtmpl"] = os.path.join(folder, name.replace("%", "%%") + ".%(ext)s")
            saved = video_download.run_download(url, opts)
        if not saved:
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
    if fitting.needed(files):
        found, did = fitting.fit(files, [([os.path.join(folder, file)], 0)])
        if did:
            print(f"  Fitted to the sound: {did}.")
        if found:
            files = [arabic_subs.write_subtitle(new_session(), *found[0])]
    if files:
        print(f"  Saved: {copy_subtitle(files[0], folder, os.path.splitext(file)[0])}")


def run(what: str, search, load, make_tools) -> None:
    """`make_tools(title)` returns the extra command-line tools that can play a title."""
    title = pick_title(what, search)
    if not title:
        return
    if not load(title):
        if title.not_out_yet:
            print("  No episode is out yet.")
            offer_to_follow(title)
        else:
            print("  The episode list couldn't be loaded. Try again later.")
        return
    action = pick_action(title)
    if action == "browser":
        open_search(f"{title.name} {title.year} arabic subtitles")
        return
    picked: list[Episode | None] = [None]
    if title.kind == "series":
        picked = pick_episodes(pick_season(title), allow_range=action != "watch", watched=history.watched(title))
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
