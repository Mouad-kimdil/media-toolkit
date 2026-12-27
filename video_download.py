#!/usr/bin/env python3
"""
Video Downloader — Download single videos or playlists with a simple, guided flow.
Supports macOS and Linux. Uses yt-dlp and FFmpeg.
"""

import logging
import os
import re
import shutil
import signal
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
from ui import ask_folder, box, prompt, prompt_choice, section, typed_path

try:
    import yt_dlp
except ImportError:
    print("Error: yt-dlp is not installed.")
    print("Run ./run.sh to install it.")
    sys.exit(1)


UPDATE_TIP = "  If this happens with every video, update the downloader: ./run.sh --update"


# ─── Format / size helpers ──────────────────────────────────────────────────

def format_filesize(size_bytes):
    if not size_bytes:
        return "Unknown"
    gb = size_bytes / (1024 ** 3)
    mb = size_bytes / (1024 ** 2)
    if gb >= 1:
        return f"{gb:.2f} GB"
    return f"{mb:.2f} MB"


def normalize_url(url: str) -> str:
    """Ensure URL has a scheme."""
    url = url.strip()
    if url and not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url):
        return "https://" + url
    return url


# ─── Download path ───────────────────────────────────────────────────────────

def get_download_path() -> str:
    section("Download location")
    path = None
    while not path:
        path = ask_folder("Folder to save files")
    print(f"  → Using: {path}")
    return path


# ─── Main menu: single vs playlist ───────────────────────────────────────────

def get_playlist_limit() -> int | None:
    """How many videos of a playlist to download. None = all."""
    while answer := prompt("How many videos from playlist? (leave empty for all)"):
        if answer.isdecimal() and int(answer) > 0:
            return int(answer)
        print("  Please enter a number like 10, or nothing for all of them.")
    return None


def get_download_mode() -> dict:
    """Ask user what they want: single video, playlist (all or limit) or several links."""
    section("What do you want to download?")
    print("  1) Single video  — one URL")
    print("  2) Playlist      — entire playlist or first N videos")
    print("  3) Several links — paste a list, they download one after the other")
    print()
    choice = prompt_choice("Enter 1, 2 or 3", ["1", "2", "3"], "1")
    if choice == "2":
        return {"mode": "playlist", "playlist_limit": get_playlist_limit()}
    return {"mode": "several" if choice == "3" else "single"}


# ─── URL ────────────────────────────────────────────────────────────────────

def get_url() -> str:
    """The link to download, or nothing to cancel."""
    section("Video or playlist URL")
    return normalize_url(prompt("Paste the link (YouTube, Vimeo, etc.; Enter = cancel)"))


def links_in(text: str) -> list[str]:
    """The links in a text, or in a text file if it is the path of one."""
    path = typed_path(text)
    if path.lower().endswith(".txt") and os.path.isfile(path):
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            text = f.read()
    return [normalize_url(word) for word in re.split(r"[\s,]+", text) if "." in word]


def get_urls() -> list[str]:
    """Several links, without repeats. Nothing = cancel."""
    section("Video links")
    print("  Paste your links, one per line. A text file with links works too.")
    print("  Press Enter on an empty line to start.")
    urls: dict[str, None] = {}
    while answer := prompt(f"Link {len(urls) + 1}"):
        found = links_in(answer)
        if not found:
            print("  That's not a link.")
        urls.update(dict.fromkeys(found))
    return list(urls)


# ─── Format: video (mp4) or audio (mp3) ──────────────────────────────────────

def get_format_choice() -> str:
    section("Output format")
    print("  • mp4  — video (with picture)")
    print("  • mp3  — audio only (smaller, good for music)")
    return prompt_choice("Format (mp4 or mp3)", ["mp4", "mp3"], "mp4")


# ─── Quality selection ──────────────────────────────────────────────────────

def js_runtimes() -> dict:
    """Installed JavaScript runtimes. yt-dlp needs one to see every YouTube format."""
    return {name: {} for name in ("deno", "node", "bun") if shutil.which(name)}


def base_opts() -> dict:
    """Options for every yt-dlp call."""
    return {"js_runtimes": js_runtimes()} if js_runtimes() else {}


def get_video_info(url: str, playlist: bool = False, playlist_limit=None, quiet: bool = False):
    opts = {**base_opts(), "quiet": True, "no_warnings": True}
    if quiet:
        opts["logger"] = logging.getLogger("yt-dlp")
        opts["logger"].addHandler(logging.NullHandler())
    if playlist:
        opts["extract_flat"] = "in_playlist"  # only list the videos, details come later
        if playlist_limit:
            opts["playlistend"] = playlist_limit
    else:
        opts["noplaylist"] = True
    with yt_dlp.YoutubeDL(opts) as ydl:
        try:
            return ydl.extract_info(url, download=False)
        except yt_dlp.utils.DownloadError as e:
            if quiet:
                return None
            if "Unsupported URL" in str(e):
                print("  This site/link is not supported.")
            else:
                print(f"  Download error: {e}")
            return None
        except Exception as e:
            print(f"  Error: {e}")
            return None


def quality_options(formats: list[dict]) -> list[dict]:
    """One format per resolution, best first. yt-dlp lists formats from worst to best."""
    best = {}
    for f in formats:
        if f.get("vcodec") != "none":
            best[f.get("height") or f["format_id"]] = f
    return sorted(best.values(), key=lambda f: f.get("height") or 0, reverse=True)


def choose_quality(formats: list[dict]) -> str:
    """Return the chosen format id, or "best"."""
    options = quality_options(formats)
    if len(options) < 2:
        return "best"
    section("Choose quality")
    for i, f in enumerate(options, 1):
        name = f"{f['height']}p" if f.get("height") else f.get("format_note") or f["format_id"]
        fps = f" {f['fps']:.0f}fps" if f.get("fps") else ""
        print(f"  {i}) {name}{fps} — {format_filesize(f.get('filesize') or f.get('filesize_approx'))}")
    print()
    choice = prompt_choice("Number of your choice (1 = best)", [str(i) for i in range(1, len(options) + 1)], "1")
    return options[int(choice) - 1]["format_id"]


def choose_max_height(what: str = "whole playlist") -> int | None:
    """Highest resolution to download for many videos. None = no limit."""
    section(f"Choose quality ({what})")
    print("  1) Best available (files can be very large)")
    print("  2) Up to 1080p")
    print("  3) Up to 720p")
    print("  4) Up to 480p")
    choice = prompt_choice("Choose 1–4", ["1", "2", "3", "4"], "2")
    return {"1": None, "2": 1080, "3": 720, "4": 480}[choice]


# ─── Build yt-dlp options ───────────────────────────────────────────────────

def format_opts(fmt: str, video: str = "bestvideo*") -> dict:
    """Options that produce an mp3, or an mp4 from the given video format plus the best audio."""
    if fmt == "mp3":
        return {
            "format": "bestaudio/best",
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }],
        }
    # m4a audio first: other kinds don't play everywhere inside an mp4
    return {
        "format": f"{video}+bestaudio[ext=m4a]/{video}+bestaudio/{video}/best",
        "merge_output_format": "mp4",
    }


def build_single_video_opts(info: dict, download_path: str, fmt: str, format_id: str) -> dict:
    base = {
        **base_opts(),
        "outtmpl": os.path.join(download_path, "%(title)s.%(ext)s"),
        "ignoreerrors": True,
        "noplaylist": True,
    }
    if fmt == "mp4" and format_id != "best":
        selected = next((f for f in info.get("formats") or [] if f["format_id"] == format_id), {})
        if selected.get("acodec") != "none":  # already has sound
            return {**base, "format": format_id}
        return {**base, **format_opts(fmt, format_id)}
    return {**base, **format_opts(fmt)}


def build_playlist_opts(download_path: str, fmt: str, playlist_limit=None, max_height=None) -> dict:
    opts = {
        **base_opts(),
        "outtmpl": os.path.join(download_path, "%(playlist_index)02d - %(title)s.%(ext)s"),
        "ignoreerrors": True,
        **format_opts(fmt, f"bestvideo*[height<={max_height}]" if max_height else "bestvideo*"),
    }
    if playlist_limit:
        opts["playlistend"] = playlist_limit
    return opts


# ─── Run download ───────────────────────────────────────────────────────────

def run_download(url: str, opts: dict) -> bool:
    """Return True only if everything was downloaded."""
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.download([url]) == 0
    except Exception as e:
        print(f"  Error: {e}")
        return False


def download_several(urls: list[str], download_path: str, fmt: str, max_height: int | None) -> None:
    failed, titles = [], set()
    for number, url in enumerate(urls, 1):
        print(f"\n  [{number}/{len(urls)}] {url}")
        info = get_video_info(url)
        if not info:
            failed.append((url, "see the error above"))
            continue
        if info.get("_type") == "playlist":
            failed.append((url, "a playlist, choose 2) Playlist for it"))
            continue
        # two different videos can have the same title
        name = "%(title)s [%(id)s].%(ext)s" if info.get("title") in titles else "%(title)s.%(ext)s"
        titles.add(info.get("title"))
        opts = {**build_playlist_opts(download_path, fmt, max_height=max_height),
                "outtmpl": os.path.join(download_path, name), "noplaylist": True}
        if not run_download(url, opts):
            failed.append((url, "see the error above"))
    print(f"\n  Downloaded {len(urls) - len(failed)} of {len(urls)}. Files saved to: {download_path}")
    if failed:
        print("  Not downloaded:")
        for url, reason in failed:
            print(f"    {url}  ({reason})")
        print(UPDATE_TIP)


def signal_handler(sig, frame):
    print("\n  Download stopped. Already saved files are kept.")
    sys.exit(0)


# ─── Main flow ───────────────────────────────────────────────────────────────

def main():
    signal.signal(signal.SIGINT, signal_handler)

    print()
    print(box(("Video Downloader", "Videos, playlists or a list of links • MP4 or MP3")))

    urls = [url for text in sys.argv[1:] for url in links_in(text)]  # given after the command
    if urls:
        mode_info = {"mode": "several" if len(urls) > 1 else "single"}
    else:
        mode_info = get_download_mode()
        urls = get_urls() if mode_info["mode"] == "several" else [u for u in [get_url()] if u]
    if not urls:
        print("  Cancelled.")
        return
    url = urls[0]
    fmt = get_format_choice()
    max_height = None
    if mode_info["mode"] != "single" and fmt == "mp4":
        max_height = choose_max_height("whole playlist" if mode_info["mode"] == "playlist" else "all videos")
    download_path = get_download_path()
    if mode_info["mode"] == "several":
        section("Download")
        download_several(urls, download_path, fmt, max_height)
        return

    section("Download")
    print(f"  URL:    {url}")
    print(f"  Mode:   {mode_info['mode']}")
    if mode_info.get("playlist_limit"):
        print(f"  Limit:  first {mode_info['playlist_limit']} videos")
    print(f"  Format: {fmt}")
    print(f"  Save to: {download_path}")
    print()

    if mode_info["mode"] == "playlist":
        print("  Fetching playlist info…")
        info = get_video_info(url, playlist=True, playlist_limit=mode_info.get("playlist_limit"))
        if not info:
            print(UPDATE_TIP)
            return
        entries = [e for e in (info.get("entries") or []) if e]
        if not entries:
            print("  No videos found. If you pasted a single video link, choose 1) Single video.")
            return
        print(f"  Found {len(entries)} video(s). Starting download…")
        opts = build_playlist_opts(download_path, fmt, mode_info.get("playlist_limit"), max_height)
        if run_download(url, opts):
            print("  Done. Files saved to:", download_path)
        else:
            print("  Some videos could not be downloaded (see the errors above).")
            print("  The others are in:", download_path)
        return

    # Single video
    print("  Fetching video info…")
    info = get_video_info(url)
    if not info:
        print(UPDATE_TIP)
        return
    if info.get("_type") == "playlist":
        print("  That link is a playlist. Run this again and choose 2) Playlist.")
        return
    format_id = "best"
    if fmt == "mp4" and info.get("formats"):
        format_id = choose_quality(info["formats"])
    opts = build_single_video_opts(info, download_path, fmt, format_id)
    print("  Downloading…")
    if run_download(url, opts):
        print("  Done. File saved to:", download_path)
    else:
        print("  The download failed (see the error above).")
        print(UPDATE_TIP)


if __name__ == "__main__":
    main()
