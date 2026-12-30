"""
An episode or a movie that a channel uploaded in several parts, played and saved as one video.
A normal YouTube video is played the same way, as one with a single part.
"""

import os
import re
import subprocess
import tempfile
import time
import urllib.request

import players
import settings
import video_download
from arabic_subs import Captions, explain_refusal, joined_subtitle, parallel


def qualities() -> list[int]:
    """What can be chosen for watching, best first. A larger picture only makes a laptop stutter."""
    return [1080, 720, 480] if players.intel_mac() else [1440, 1080, 720, 480]


def quality() -> int:
    """The largest picture to play, such as 720 for 720p."""
    saved = settings.get("watch_quality")
    return next((q for q in qualities() if str(q) == saved), qualities()[0])


def choose_quality(height: int) -> None:
    settings.put("watch_quality", str(height))


def format_for_mpv() -> str:
    """For the pages that mpv opens itself. A video without a known size is played too."""
    return f"bestvideo[height<=?{quality()}]+bestaudio/best[height<=?{quality()}]/best"


def _size(stream: dict) -> float:
    """1080 for every video that sites call 1080p: also a very wide one (1920x804) or one made on a phone (1080x1920)."""
    height, width = stream.get("height") or 0, stream.get("width") or 0
    return max(min(height, width), max(height, width) * 9 / 16) if width else height


def _works(url: str) -> bool:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Range": "bytes=0-99"}), timeout=10):
            return True
    except (OSError, ValueError):
        return False


def ready(infos: list[dict]) -> bool:
    """Wait until the site lets the links be used (a few seconds after giving them), then try them."""
    streams = [stream for part in _streams(infos) for stream in part]
    time.sleep(min(20, max(0, max((s.get("available_at") or 0 for s in streams), default=0) - time.time())))
    return all(parallel(_works, [s["url"] for s in streams]))


def load(urls: list[str]) -> list[dict]:
    """What yt-dlp knows about every part, or nothing if one of them can't be opened."""
    print(f"  Opening {len(urls)} parts…")
    infos = parallel(video_download.get_video_info, urls)
    if all(infos) and not ready(infos):  # YouTube sometimes refuses a new link: ask for other ones, once
        infos = parallel(video_download.get_video_info, urls)
        if all(infos):
            ready(infos)
    for number, (url, info) in enumerate(zip(urls, infos), 1):
        if not info:
            print(f"  Part {number} can't be opened here now. Try again later, or watch that part in your browser: {url}")
    return infos if all(infos) else []


def _giver(stream: dict) -> str:
    """Which of YouTube's own players a link was made for."""
    return "".join(re.findall(r"[?&]c=(\w+)", stream["url"])[:1])


def _picture(info: dict, best: dict) -> dict:
    """
    The best one that is a plain file and not larger than the chosen quality. yt-dlp lists the best last.
    Intel Macs get H.264: newer kinds keep their processor so busy that the video stutters.
    """
    limit = quality()
    fits = lambda f: f.get("protocol", "https") == "https" and _size(f) <= limit * 1.02
    others = [f for f in info.get("formats") or [] if f.get("acodec") == "none" and f.get("height") and fits(f)]
    chosen = best if fits(best) or not others else others[-1]
    easy = [f for f in others if (f.get("vcodec") or "").startswith("avc1")] if players.intel_mac() else []
    return easy[-1] if easy and _size(easy[-1]) >= min(1080, _size(chosen)) else chosen


def _sound(info: dict, picture: dict, other: dict) -> dict:
    """
    The sound for a part: never a dubbed one if there is an original, the same format in every part, and
    if possible made for the same player as the picture (mpv is often refused when they are mixed).
    """
    tracks = [f for f in info.get("formats") or [] if f.get("vcodec") == "none"
              and (f.get("acodec") or "").startswith("mp4a") and "DRC" not in (f.get("format_note") or "")]
    return max(tracks, default=other, key=lambda f: (f.get("language_preference") or -1, f.get("quality") or 0,
                                                     _giver(f) == _giver(picture)))


def _streams(infos: list[dict]) -> list[list[dict]]:
    """The streams to play of every part: picture and sound apart, or together if a part has nothing else."""
    apart = [info.get("requested_formats") or [] for info in infos]
    if all(len(streams) == 2 for streams in apart):
        pictures = [_picture(info, best) for info, (best, _) in zip(infos, apart)]
        return [[picture, _sound(info, picture, sound)] for info, picture, (_, sound) in zip(infos, pictures, apart)]
    together = [[f for f in info.get("formats") or [] if "none" not in (f.get("vcodec"), f.get("acodec"))][-1:]
                for info in infos]
    return together if all(together) else []


def _length(info: dict, stream: dict) -> float:
    exact = re.search(r"[?&]dur=(\d+\.\d+)", stream["url"])  # yt-dlp only gives whole seconds
    return float(exact.group(1)) if exact else float(info["duration"])


def lengths(infos: list[dict]) -> list[float]:
    return [_length(info, streams[0]) for info, streams in zip(infos, _streams(infos))]


def sounds(infos: list[dict]) -> list[str]:
    """The addresses of the sound that is played."""
    return [streams[-1]["url"] for streams in _streams(infos)]


def single(info: dict) -> str:
    """
    The address of a normal YouTube video, or nothing if mpv should open its page itself. That is slower, and YouTube
    often refuses the sound that is chosen then.
    """
    if info.get("extractor_key") != "Youtube" or len(info.get("requested_formats") or []) != 2:
        return ""
    if not ready([info]):
        info = video_download.get_video_info(info["webpage_url"], quiet=True) or {}
        if len(info.get("requested_formats") or []) != 2 or not ready([info]):
            return ""
    if any(stream.get("protocol") != "https" for stream in _streams([info])[0]):
        return ""
    return address([info])


def address(infos: list[dict]) -> str:
    """One address that mpv plays as a single long video. Nothing if the parts can't be put together."""
    streams = _streams(infos)
    if not streams:
        return ""
    tracks = []
    for track in zip(*streams):
        tracks.append("!no_chapters;" + ";".join(f"%{len(stream['url'].encode())}%{stream['url']},length={length}"
                               for stream, length in zip(track, lengths(infos))))
    return "edl://" + ";!new_stream;".join(tracks)


def captions(infos: list[dict], each: list[Captions]) -> Captions:
    """The best kind of subtitles that every part has, put together."""
    for kind in ("arabic", "english", "arabic_auto"):
        links = [getattr(own, kind) for own in each]
        if all(links) and (path := joined_subtitle(links, lengths(infos), arabic=kind != "english")):
            return Captions(**{kind: path})
        if all(links) and kind == "arabic":
            explain_refusal(links[0])
    return Captions()


def _common_formats(infos: list[dict]) -> list[dict]:
    """Formats that every part has, with the size of all parts together. Only equal ones can be joined."""
    every = [{f["format_id"]: f for f in info.get("formats") or []} for info in infos]
    common = []
    for name, stream in every[0].items():
        if all(name in formats for formats in every):
            sizes = [formats[name].get("filesize") or formats[name].get("filesize_approx") for formats in every]
            common.append({**stream, "filesize": sum(sizes) if all(sizes) else None, "filesize_approx": None})
    return common


def save(infos: list[dict], folder: str, name: str) -> bool:
    """Download every part and join them into "<name>.mp4"."""
    target = os.path.join(folder, f"{name}.mp4")
    if os.path.exists(target):
        print("  It's already in that folder.")
        return True
    formats = _common_formats(infos)
    quality = video_download.choose_quality(formats)
    if quality == "best" and (options := video_download.quality_options(formats)):
        quality = options[0]["format_id"]
    with tempfile.TemporaryDirectory(prefix=".parts-", dir=folder) as temporary:
        listing = os.path.join(temporary, "parts.txt")
        with open(listing, "w", encoding="utf-8") as f:
            for number, (info, length) in enumerate(zip(infos, lengths(infos)), 1):
                print(f"\n  Part {number} of {len(infos)}")
                opts = video_download.build_single_video_opts({**info, "formats": formats}, temporary, "mp4", quality)
                opts["outtmpl"] = os.path.join(temporary.replace("%", "%%"), f"{number}.%(ext)s")
                if not video_download.run_download(info["webpage_url"], opts):
                    return False
                f.write(f"file '{number}.mp4'\nduration {length}\n")
        joined = os.path.join(temporary, "joined.mp4")
        done = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-f", "concat", "-i", listing, "-c", "copy",
                               "-movflags", "+faststart", joined])
        if done.returncode == 0:
            os.replace(joined, target)
        return done.returncode == 0
