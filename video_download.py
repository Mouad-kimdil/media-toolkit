#!/usr/bin/env python3
"""
Video Downloader — Download single videos or playlists with a simple, guided flow.
Supports macOS and Linux. Uses yt-dlp and FFmpeg.
"""

import os
import re
import signal
import sys

try:
    import yt_dlp
except ImportError:
    print("Error: yt-dlp is not installed.")
    print("Run: pip install yt-dlp")
    sys.exit(1)


# ─── UI helpers (works on macOS/Linux terminals) ─────────────────────────────

def clear_line():
    """Clear current line (for progress/status)."""
    sys.stdout.write("\r\033[K")
    sys.stdout.flush()


def section(title: str) -> None:
    """Print a section header."""
    width = min(60, len(title) + 8)
    line = "─" * width
    print()
    print(line)
    print(f"  {title}")
    print(line)


def prompt(text: str, default: str = "") -> str:
    """Prompt with optional default; returns stripped input or default."""
    if default:
        display = f"{text} [{default}]"
    else:
        display = text
    try:
        raw = input(f"  {display}: ").strip()
    except EOFError:
        return default
    return raw if raw else default


def prompt_choice(text: str, choices: list[str], default: str = "") -> str:
    """Prompt until user enters one of the choices (or default). Case-insensitive."""
    choices_lower = [c.lower() for c in choices]
    default_lower = default.lower() if default else None
    while True:
        raw = prompt(text, default).strip().lower()
        if not raw and default_lower:
            return default
        if raw in choices_lower:
            return raw
        print(f"  Please enter one of: {', '.join(choices)}")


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
    path = prompt("Folder to save files (full path or ~/path)", os.getcwd())
    path = os.path.expanduser(path).strip()
    if not path:
        path = os.getcwd()
    if os.path.exists(path) and os.path.isdir(path):
        print(f"  → Using: {path}")
        return path
    create = prompt_choice("Folder doesn't exist. Create it?", ["y", "n"], "y")
    if create != "y":
        return get_download_path()
    try:
        os.makedirs(path, exist_ok=True)
        print(f"  → Created and using: {path}")
        return path
    except Exception as e:
        print(f"  Error creating folder: {e}")
        return get_download_path()


# ─── Main menu: single vs playlist ───────────────────────────────────────────

def get_download_mode() -> dict:
    """Ask user what they want: single video or playlist (all or limit)."""
    section("What do you want to download?")
    print("  1) Single video  — one URL")
    print("  2) Playlist      — entire playlist or first N videos")
    print()
    choice = prompt("Enter 1 or 2", "1").strip() or "1"
    if choice == "2":
        limit_raw = prompt(
            "How many videos from playlist? (leave empty for all)",
            ""
        ).strip()
        limit = None
        if limit_raw:
            try:
                limit = int(limit_raw)
                if limit < 1:
                    limit = None
            except ValueError:
                pass
        return {"mode": "playlist", "playlist_limit": limit}
    return {"mode": "single"}


# ─── URL ────────────────────────────────────────────────────────────────────

def get_url(mode: str) -> str:
    section("Video or playlist URL")
    url = prompt(
        "Paste the link (YouTube, Vimeo, etc.)",
        ""
    ).strip()
    url = normalize_url(url)
    if not url:
        print("  URL is required.")
        return get_url(mode)
    return url


# ─── Format: video (mp4) or audio (mp3) ──────────────────────────────────────

def get_format_choice() -> str:
    section("Output format")
    print("  • mp4  — video (with picture)")
    print("  • mp3  — audio only (smaller, good for music)")
    return prompt_choice("Format (mp4 or mp3)", ["mp4", "mp3"], "mp4")


# ─── Quality selection (for single video, video format) ──────────────────────

def get_video_info(url: str, playlist_limit=None):
    opts = {"quiet": True, "no_warnings": True}
    if playlist_limit:
        opts["playlistend"] = playlist_limit
    with yt_dlp.YoutubeDL(opts) as ydl:
        try:
            return ydl.extract_info(url, download=False)
        except yt_dlp.utils.DownloadError as e:
            if "Unsupported URL" in str(e):
                print("  This site/link is not supported.")
            else:
                print(f"  Download error: {e}")
            return None
        except Exception as e:
            print(f"  Error: {e}")
            return None


def choose_quality(formats, want_audio_only=False):
    if want_audio_only:
        filtered = [f for f in formats if f.get("vcodec") == "none" and f.get("acodec") != "none"]
    else:
        filtered = [f for f in formats if f.get("vcodec") != "none"]
    if not filtered:
        return "best"
    section("Choose quality (single video)")
    print()
    for i, f in enumerate(filtered):
        size = format_filesize(f.get("filesize") or f.get("filesize_approx"))
        note = f.get("format_note") or ""
        res = f.get("resolution") or ""
        fps = f.get("fps")
        fps_str = f" {fps}fps" if fps else ""
        ext = f.get("ext", "?")
        print(f"  {i + 1}) {note or res or ext} — {ext} — {size}{fps_str}")
    print()
    default_choice = "1"
    while True:
        raw = prompt("Number of your choice", default_choice).strip() or default_choice
        try:
            idx = int(raw)
            if 1 <= idx <= len(filtered):
                return filtered[idx - 1]["format_id"]
        except ValueError:
            pass
        print("  Invalid number. Try again.")


# ─── Build yt-dlp options ───────────────────────────────────────────────────

def build_single_video_opts(info, download_path: str, fmt: str, format_id: str):
    base = {
        "outtmpl": os.path.join(download_path, "%(title)s.%(ext)s"),
        "ignoreerrors": True,
    }
    if fmt == "mp3":
        return {
            **base,
            "format": "bestaudio/best",
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }],
        }
    if format_id == "best":
        return {**base, "format": "best[ext=mp4]/best"}
    selected = next((f for f in info["formats"] if f["format_id"] == format_id), None)
    if selected and selected.get("vcodec") != "none" and selected.get("acodec") == "none":
        return {
            **base,
            "format": f"{format_id}+bestaudio/best",
            "merge_output_format": "mp4",
        }
    return {**base, "format": format_id}


def build_playlist_opts(download_path: str, fmt: str, playlist_limit=None):
    outtmpl = os.path.join(download_path, "%(playlist_index)02d - %(title)s.%(ext)s")
    opts = {
        "outtmpl": outtmpl,
        "ignoreerrors": True,
    }
    if playlist_limit:
        opts["playlistend"] = playlist_limit
    if fmt == "mp3":
        opts["format"] = "bestaudio/best"
        opts["postprocessors"] = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }]
    else:
        opts["format"] = "best[ext=mp4]/best"
    return opts


# ─── Run download ───────────────────────────────────────────────────────────

def run_download(url: str, opts: dict) -> bool:
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])
        return True
    except KeyboardInterrupt:
        return False
    except Exception as e:
        print(f"  Error: {e}")
        return False


def signal_handler(sig, frame):
    print("\n  Download stopped. Already saved files are kept.")
    sys.exit(0)


# ─── Main flow ───────────────────────────────────────────────────────────────

def main():
    signal.signal(signal.SIGINT, signal_handler)

    print()
    print("  ╭──────────────────────────────────────────╮")
    print("  │       Video Downloader                  │")
    print("  │  Single video or playlist • MP4 or MP3  │")
    print("  ╰──────────────────────────────────────────╯")

    mode_info = get_download_mode()
    url = get_url(mode_info["mode"])
    fmt = get_format_choice()
    download_path = get_download_path()

    section("Confirm & download")
    print(f"  URL:    {url}")
    print(f"  Mode:   {mode_info['mode']}")
    if mode_info.get("playlist_limit"):
        print(f"  Limit:  first {mode_info['playlist_limit']} videos")
    print(f"  Format: {fmt}")
    print(f"  Save to: {download_path}")
    print()

    if mode_info["mode"] == "playlist":
        print("  Fetching playlist info…")
        info = get_video_info(url, mode_info.get("playlist_limit"))
        if not info:
            return
        entries = [e for e in (info.get("entries") or []) if e]
        print(f"  Found {len(entries)} video(s). Starting download…")
        opts = build_playlist_opts(download_path, fmt, mode_info.get("playlist_limit"))
        ok = run_download(url, opts)
        if ok:
            print("  Done. Files saved to:", download_path)
        return

    # Single video
    print("  Fetching video info…")
    info = get_video_info(url)
    if not info:
        return
    format_id = "best"
    if fmt == "mp4" and info.get("formats"):
        format_id = choose_quality(info["formats"], want_audio_only=False)
    opts = build_single_video_opts(info, download_path, fmt, format_id)
    print("  Downloading…")
    ok = run_download(url, opts)
    if ok:
        print("  Done. File saved to:", download_path)


if __name__ == "__main__":
    main()
