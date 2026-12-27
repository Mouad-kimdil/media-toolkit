"""
Finds out which Arabic subtitles belong to a video and moves them to when people really speak, by listening to it.
Subtitles are made for one edition of a film, and other editions start later or have other breaks. The video already
plays meanwhile: listening to an hour takes a few seconds.
"""

import json
import os
import shutil
import subprocess
import sys

import arabic_subs
from arabic_subs import parallel

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fitting.lua")
Sound = tuple[list[str], float]  # links or files with the same sound, and how long it is (0 = unknown)


def _folder(video: str, files: list[str]) -> str:
    return arabic_subs.saved_folder("fitted-" + arabic_subs.digest(" ".join([video, *files])))


def needed(files: list[str]) -> bool:
    """Subtitles that came with the video fit already."""
    return bool(files) and not any(os.path.basename(os.path.dirname(f)).startswith("video-") for f in files)


def known(video: str, files: list[str]) -> list[str]:
    """The fitted subtitles from last time, best first. Empty = this video wasn't listened to yet."""
    try:
        with open(os.path.join(_folder(video, files), "order.json"), encoding="utf-8") as f:
            order = json.load(f)
        return order if all(map(os.path.isfile, order)) else []
    except (OSError, ValueError, TypeError):
        return []


def sound_of(infos: list[dict], lengths: list[float], playing: list[str]) -> list[Sound]:
    """
    The smallest sound of every part, in the original language, and the one that is played in case YouTube refuses
    the small one. Empty if there is no sound without the picture.
    """
    sounds = []
    for info, length, played in zip(infos, lengths, playing):
        tracks = [f for f in info.get("formats") or [] if f.get("vcodec") == "none" and f.get("acodec") not in (None, "none")
                  and f.get("protocol") == "https" and f.get("url")]
        if not tracks:
            return []
        smallest = max(tracks, key=lambda f: (f.get("language_preference") or -1, -(f.get("abr") or 999)))
        sounds.append((list(dict.fromkeys([smallest["url"], played])), length))
    return sounds


def start(video: str, files: list[str], sounds: list[Sound], session: str) -> list[str]:
    """Listen in the background. Returns the arguments that make mpv take over the result, with this process's environment."""
    if not sounds or not shutil.which("ffmpeg"):
        return []
    job, done = os.path.join(session, "fitting.json"), os.path.join(session, "fitted.txt")
    with open(job, "w", encoding="utf-8") as f:
        json.dump({"video": video, "files": files, "sounds": sounds, "done": done}, f)
    subprocess.Popen([sys.executable, os.path.abspath(__file__), job], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.environ["TOOLKIT_FITTED"] = done
    return [f"--script={SCRIPT}"]


def _listen(sound: Sound):
    """What is said when, exactly as long as the part. None = it can't be heard."""
    import numpy as np  # these take a moment to load, so only here
    import sync
    links, length = sound
    for link in links:
        speech = sync.speech_signal(link)
        if speech is not None:
            size = int(length * sync.RATE) if length else len(speech)
            return np.pad(speech, (0, max(0, size - len(speech))))[:size]
    return None


def fit(files: list[str], sounds: list[Sound]) -> tuple[list[tuple[str, str]], str]:
    """
    The subtitles as (name, text), the ones that belong to the video first and moved to fit, and what was done.
    Nothing if none of them can be heard in it.
    """
    import sync
    import translate
    if not shutil.which("ffmpeg"):
        return [], ""
    parts = parallel(_listen, sounds)
    if any(part is None for part in parts):
        return [], ""
    texts = []
    for path in files:
        with open(path, encoding="utf-8") as f:
            texts.append(f.read())
    cues = [translate.parse_cues(text, str.strip) for text in texts]
    fits = [sync.best_fit_of_parts(c, parts) if c else sync.Fit(0, 0, 0, 1) for c in cues]
    order = sorted(range(len(files)), key=lambda i: (not fits[i].heard, -fits[i].clarity if fits[i].heard else i))
    best = fits[order[0]]
    if not best.heard:
        return [], ""
    result = []
    for i in order:
        moved = fits[i].heard and not fits[i].is_exact
        result.append((os.path.basename(files[i]).split(".")[0], translate.to_srt(fits[i].move(cues[i])) if moved else texts[i]))
    shifts = [f"{f.shift:+.1f}" for f in getattr(best, "fits", [best])]
    moved = f"moved {' to '.join(dict.fromkeys([shifts[0], shifts[-1]]))} s"
    did = ["another version" if order[0] else "", "" if best.is_exact else moved]
    return result, ", ".join(filter(None, did))


def main() -> None:
    with open(sys.argv[1], encoding="utf-8") as f:
        job = json.load(f)
    found, did = fit(job["files"], job["sounds"])
    if not found:
        return
    folder = _folder(job["video"], job["files"])
    order = [arabic_subs.write_subtitle(folder, f"{number}-{name}", text) for number, (name, text) in enumerate(found, 1)]
    with open(os.path.join(folder, "order.json"), "w", encoding="utf-8") as f:
        json.dump(order, f)
    if did:
        with open(job["done"] + ".new", "w", encoding="utf-8") as f:
            f.write(f"{order[0]}\n{did}\n")
        os.replace(job["done"] + ".new", job["done"])


if __name__ == "__main__":
    main()
