"""Find, install and launch video players. Shared by movies.py and anime.py."""

import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

import position
from ui import ask_yes_no

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SESSION_PREFIX = "media-toolkit-"
VIDEO_EXTENSIONS = (".mp4", ".mkv", ".webm", ".ts", ".m4v", ".mov", ".avi")

MAC_APPS = {
    "vlc": "VLC.app/Contents/MacOS/VLC",
    "iina": "IINA.app/Contents/MacOS/iina-cli",
}


# ─── Find and install ────────────────────────────────────────────────────────

def find_player(names: tuple[str, ...]) -> tuple[str, str] | None:
    """Return (name, full path) of the first installed player, in the given order."""
    for name in names:
        if sys.platform == "darwin" and name in MAC_APPS:
            for root in ("/Applications", os.path.expanduser("~/Applications")):
                path = os.path.join(root, MAC_APPS[name])
                if os.access(path, os.X_OK):
                    return name, path
        path = shutil.which(name)
        if path:
            return name, path
    return None


def install_package(name: str, brew_args: tuple[str, ...] = ()) -> bool:
    """Install a package with brew, apt or dnf, showing its output."""
    if sys.platform == "darwin" and shutil.which("brew"):
        cmd = ["brew", "install", *brew_args, name]
    elif shutil.which("apt-get"):
        cmd = ["sudo", "apt-get", "install", "-y", name]
    elif shutil.which("dnf"):
        cmd = ["sudo", "dnf", "install", "-y", name]
    else:
        return False
    print(f"  Running: {' '.join(cmd)}")
    return subprocess.run(cmd).returncode == 0


def ensure_player(names: tuple[str, ...]) -> tuple[str, str] | None:
    """Return an installed player, offering to install the first of `names`."""
    player = find_player(names)
    if player:
        return player
    print(f"  No supported video player found ({', '.join(names)}).")
    wanted = names[0]
    if ask_yes_no(f"Install {wanted} now?"):
        install_package(wanted, ("--cask",) if wanted in MAC_APPS else ())
        player = find_player(names)
    if not player:
        print(f"  Install {wanted} and try again.")
    return player


def ensure_command(command: str, package: str, reason: str) -> bool:
    """Make sure a command exists, offering to install the package that provides it."""
    if shutil.which(command):
        return True
    print(f"  {command} is not installed. {reason}")
    if ask_yes_no(f"Install {package} now?"):
        install_package(package)
    if shutil.which(command):
        return True
    print(f"  Install {package} and try again.")
    return False


def intel_mac() -> bool:
    return sys.platform == "darwin" and platform.machine() == "x86_64"


def picture_options(player: str) -> list[str]:
    """
    Keep mpv from showing a plain blue picture on Intel Macs. Their graphics can't run its best
    enlarging filters (often chosen in mpv.conf) or its way of measuring HDR brightness.
    Its normal filter (lanczos) needs 13 to 18 ms for a picture on a Retina screen that wants one every
    16.7 ms, so videos stutter. This one looks the same and needs 5 ms.
    Their VP9 decoder freezes with YouTube's videos, so only the reliable ones are used.
    """
    if player == "mpv" and intel_mac():
        return ["--scale=catmull_rom", "--cscale=bilinear", "--dscale=mitchell", "--sigmoid-upscaling=no",
                "--correct-downscaling=no", "--linear-downscaling=no", "--hdr-compute-peak=no", "--hwdec-codecs=h264,hevc"]
    return []


# ─── Play with Arabic subtitles ──────────────────────────────────────────────

def new_session() -> str:
    """Create this run's temp folder, clearing ones left from earlier days."""
    root = tempfile.gettempdir()
    for name in os.listdir(root):
        path = os.path.join(root, name)
        try:
            if name.startswith(SESSION_PREFIX) and time.time() - os.path.getmtime(path) > 2 * 86400:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            continue
    return tempfile.mkdtemp(prefix=SESSION_PREFIX)


def player_env(session: str, player: tuple[str, str] | None, chosen_id: str = "",
               by_episode: dict[str, str] | None = None, chosen_key: str = "", start: float = 0,
               anime: int = 0) -> dict[str, str]:
    """
    Environment that makes ani-cli / mov-cli start `player` through player_shim.py.

    Both tools look the player up on PATH by its plain name, so a small script with
    that name goes first on PATH. It adds the subtitles, then becomes the real player.
    `chosen_id` is the subtitle id to load; `by_episode` maps "5" (ani-cli) or "1:5"
    (mov-cli, season:episode) to ids so that next/previous load the right file.
    `start` is where the chosen episode continues, in seconds. `anime` is for skip_songs.
    """
    env = os.environ.copy()
    # Also expose tools installed in our venv, such as yt-dlp.
    path = [os.path.dirname(sys.executable), env.get("PATH", "")]
    if player:
        name, real_path = player
        config = os.path.join(session, "player.json")
        with open(config, "w", encoding="utf-8") as f:
            json.dump({"player": name, "path": real_path, "chosen": chosen_id, "chosen_key": chosen_key,
                       "by_episode": by_episode or {}, "start": start, "session": session, "anime": anime}, f)
        bin_dir = os.path.join(session, "bin")
        os.makedirs(bin_dir, exist_ok=True)
        shim = os.path.join(bin_dir, name)
        command = [sys.executable, os.path.join(SCRIPT_DIR, "player_shim.py"), config]
        with open(shim, "w", encoding="utf-8") as f:
            f.write(f'#!/bin/sh\nexec {shlex.join(command)} "$@"\n')
        os.chmod(shim, 0o755)
        path.insert(0, bin_dir)
    env["PATH"] = os.pathsep.join(p for p in path if p)
    return env


def position_file(session: str, key: str) -> str:
    return os.path.join(session, f"position-{key.replace(':', '.')}.txt")


def played(session: str) -> list[tuple[str, float, float]]:
    """(episode key, seconds, duration) of everything played in this session, oldest first."""
    files = [os.path.join(session, f) for f in os.listdir(session) if re.match(r"position-.*\.txt$", f)]
    return [(os.path.basename(f)[9:-4].replace(".", ":"), *position.read(f)) for f in sorted(files, key=os.path.getmtime)]


# ─── Downloads ───────────────────────────────────────────────────────────────

def list_videos(folder: str) -> dict[str, float]:
    """Finished videos in a folder, with their modification times."""
    return {
        e.name: e.stat().st_mtime for e in os.scandir(folder)
        if e.is_file() and e.name.lower().endswith(VIDEO_EXTENSIONS)
    }


def new_videos(folder: str, before: dict[str, float]) -> list[str]:
    """Videos added or rewritten since `before` was taken."""
    return sorted(n for n, mtime in list_videos(folder).items() if before.get(n) != mtime)


def safe_filename(name: str) -> str:
    return "".join("-" if c in '/\\:*?"<>|' else c for c in name).strip(" .")


def copy_subtitle(path: str, folder: str, base_name: str) -> str:
    """Save a subtitle as '<base_name>.ar.srt', where players find it by themselves."""
    target = os.path.join(folder, f"{base_name}.ar{os.path.splitext(path)[1]}")
    shutil.copyfile(path, target)
    return target
