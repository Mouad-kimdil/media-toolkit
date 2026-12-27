#!/usr/bin/env python3
"""Check-up: tries everything the toolkit depends on, says what is broken and offers to fix it."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from importlib import metadata

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
import anime
import arabic_subs
import check_setup
import skip_songs
import subtitle_look
import translate
from players import find_player, install_package, picture_options
from ui import ask_yes_no, section

FILM = "movie/tt0063350"  # Night of the Living Dead, which has subtitles in many languages
VIDEO = "https://www.youtube.com/watch?v=jNQXAC9IVRw"  # the first video on YouTube
NO_ANSWER = "Check your connection, or try again later."
PICTURE_TEST = """
mp.observe_property("time-pos", "number", function(_, seconds)
    if seconds and seconds > 1 then
        mp.commandv("screenshot-to-file", mp.get_opt("picture"), "window")
        mp.command("quit")
    end
end)
"""


@dataclass
class Result:
    ok: bool | None  # None = fine without it
    text: str
    advice: str = ""
    fix: Callable[[], object] | None = None


def _run(*command: str, seconds: float = 30, **options) -> subprocess.CompletedProcess | None:
    """None = it can't be started, or takes too long."""
    try:
        return subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=seconds,
                              stdin=subprocess.DEVNULL, **options)
    except (OSError, subprocess.TimeoutExpired):
        return None


def _pip(*packages: str) -> None:
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", *packages])


# ─── The checks ──────────────────────────────────────────────────────────────

def toolkit() -> Result:
    git = lambda *args: _run("git", "-C", SCRIPT_DIR, *args,
                             env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": "ssh -oBatchMode=yes"})
    fetched = git("fetch", "--quiet")
    behind = git("rev-list", "--count", "HEAD..@{upstream}")
    if not fetched or fetched.returncode or not behind or behind.returncode:
        return Result(None, "can't tell if there is a newer version")
    count = int(behind.stdout)
    if count:
        return Result(False, f"a newer version is there ({count} change{'s' * (count > 1)})", "Run: ./run.sh --update")
    return Result(True, "the newest version")


def packages() -> Result:
    missing = check_setup.missing()
    if missing:
        return Result(False, f"missing: {', '.join(missing)}", "Install them.",
                      lambda: _pip("-r", check_setup.REQUIREMENTS))
    return Result(True, "all installed")


def programs() -> Result:
    needed = {"ffmpeg": "ffmpeg", "fzf": "fzf"}
    missing = [package for command, package in needed.items() if not shutil.which(command)]
    if missing:
        return Result(False, f"missing: {', '.join(missing)}", "Install them (ffmpeg is for downloads, fzf for ani-cli).",
                      lambda: [install_package(name) for name in missing])
    if not shutil.which("tesseract"):
        return Result(None, "ffmpeg, fzf (tesseract is offered when you open a scanned book)")
    return Result(True, "ffmpeg, fzf, tesseract")


def _picture_errors(mpv: str, *options: str) -> list[str] | None:
    """Play a test picture in a small window for a second. None = nothing was played."""
    with tempfile.TemporaryDirectory() as folder:
        script, log = os.path.join(folder, "test.lua"), os.path.join(folder, "log.txt")
        with open(script, "w", encoding="utf-8") as f:
            f.write(PICTURE_TEST)
        window = subtitle_look.known(mpv, ["--focus-on=never", "--geometry=640x360", "--no-audio", "--fs=no",
                                           "--save-position-on-quit=no", "--resume-playback=no"])
        _run(mpv, *options, *window, f"--script={script}", f"--script-opts=picture={folder}/picture.png",
             f"--log-file={log}", "av://lavfi:testsrc2=s=320x180:r=24:d=5", seconds=25)
        try:
            with open(log, encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError:
            return None
        if not any(re.search(r"VO: \[(?!null)", line) for line in lines):  # "null" = without a window
            return None
        return [line for line in lines if re.search(r"\]\[[ef]\]\[vo/", line)]


def player() -> Result:
    found = find_player(("mpv", "iina", "vlc"))
    if not found:
        return Result(False, "no video player", "Install mpv.", lambda: install_package("mpv"))
    name, path = found
    if name != "mpv":
        return Result(None, f"{name} (mpv plays more sources)", "Install mpv.", lambda: install_package("mpv"))
    version = _run(path, "--version")
    version = re.search(r"^mpv v?[\d.]+", version.stdout if version else "", re.M)
    version = version[0] if version else "mpv"
    errors = _picture_errors(path, *picture_options(name))
    if errors == []:
        return Result(True, f"{version}, shows a test video")
    problem = f"{version} {'does not play a test video' if errors is None else 'shows a blue or broken picture'}"
    if _picture_errors(path, "--no-config", *picture_options(name)) == []:
        return Result(False, problem, "The reason is a line in ~/.config/mpv/mpv.conf. Remove the lines about video "
                      "(vo, gpu, profile, scale), or rename the file.")
    return Result(False, problem, "Update it: brew upgrade mpv (on Linux: with your package manager).")


def ani_cli() -> Result:
    path = anime.check_ani_cli()
    if not path:
        return Result(None, "not installed (one of the sources for anime)", "Install it.", anime.ensure_ani_cli)
    installed, newest = anime.versions(path)
    if newest > installed:
        old, new = (".".join(map(str, v)) for v in (installed, newest))
        return Result(False, f"{old} is old, the newest is {new}", "Update it.", lambda: anime.update_ani_cli(path))
    with tempfile.TemporaryDirectory() as folder:  # its own history stays as it is
        found = _run("bash", path, "-S", "1", "-e", "1", "one piece", seconds=60,
                     env={**os.environ, "ANI_CLI_PLAYER": "debug", "ANI_CLI_HIST_DIR": folder})
    version = ".".join(map(str, installed))
    if found and "https://" in found.stdout:
        return Result(True, f"{version}, finds episodes")
    return Result(False, f"{version} finds nothing right now", "It is up to date, so its sites have a problem. "
                  "Try again later, or use another source." if newest else NO_ANSWER)


def yt_dlp() -> Result:
    installed = metadata.version("yt-dlp")
    newest = ((arabic_subs.fetch_json("https://pypi.org/pypi/yt-dlp/json") or {}).get("info") or {}).get("version", "")
    import video_download
    working = bool((video_download.get_video_info(VIDEO, quiet=True) or {}).get("formats"))
    number = lambda version: [int(n) for n in re.findall(r"\d+", version)]
    if number(newest) > number(installed):
        return Result(None if working else False, f"{installed}, the newest is {newest}" + ("" if working else ", and YouTube fails"),
                      "Update it.", lambda: _pip("--upgrade", "yt-dlp[default]"))
    if not working:
        return Result(False, f"{installed} can't open YouTube", "It is up to date, so try again later." if newest else NO_ANSWER)
    return Result(True, f"{installed}, opens YouTube")


def subtitles() -> Result:
    minutes = arabic_subs.minutes_blocked()
    if minutes:
        return Result(False, f"the free service is busy, for about {minutes} more minutes", "Wait. Films you watched before still work.")
    links = arabic_subs.subtitle_links(FILM, fresh=True)
    if not links or not links["ara"]:
        return Result(False, "the subtitle service doesn't answer", NO_ANSWER)
    return Result(True, "found for a test film" + (", translator ready" if translate.is_ready() else
                  " (the translator is offered when it's needed)"))


def catalogues() -> Result:
    questions = {
        "films": lambda: arabic_subs.search_movies_and_series("Metropolis"),
        "anime": lambda: arabic_subs.search_anime("Frieren"),
        "anime episodes": lambda: arabic_subs.fetch_json(f"{arabic_subs.ANIZIP}?anilist_id=154587"),
        "opening songs": lambda: arabic_subs.fetch_json(f"{skip_songs.SERVICE}/52299/1?types[]=op&episodeLength=0"),
    }
    silent = [name for name, answer in zip(questions, arabic_subs.parallel(lambda ask: ask(), list(questions.values()))) if not answer]
    if silent:
        return Result(False, f"no answer for: {', '.join(silent)}", NO_ANSWER)
    return Result(True, "films, anime, opening songs")


CHECKS = {"Toolkit": toolkit, "Packages": packages, "Programs": programs, "Player": player, "ani-cli": ani_cli,
          "yt-dlp": yt_dlp, "Subtitles": subtitles, "Catalogues": catalogues}


def safely(check: Callable[[], Result]) -> Result:
    try:
        return check()
    except Exception as e:  # one broken check must not hide the others
        return Result(False, f"the check itself failed: {e}")


def show(name: str, result: Result) -> None:
    mark = {True: "✓", False: "✗", None: "–"}[result.ok]
    print(f"  {mark} {name:<{max(map(len, CHECKS))}}   {result.text}", flush=True)
    if result.advice:
        print(f"    → {result.advice}", flush=True)


def main() -> None:
    section("Check-up")
    print("  A small test window opens for a moment.\n")
    with ThreadPoolExecutor(len(CHECKS)) as pool:
        running = {name: pool.submit(safely, check) for name, check in CHECKS.items()}
        results = {}
        for name, answer in running.items():  # shown in order, as soon as they are there
            results[name] = answer.result()
            show(name, results[name])
    broken = [name for name, result in results.items() if result.ok is False]
    fixable = {name: result.fix for name, result in results.items() if result.fix}
    print()
    print(f"  {len(broken)} of {len(CHECKS)} need attention." if broken else "  Everything works.")
    for name, fix in fixable.items():
        if ask_yes_no(f"{name}: {results[name].advice.rstrip('.')} now?", "y" if name in broken else "n"):
            fix()
            show(name, safely(CHECKS[name]))


if __name__ == "__main__":
    main()
