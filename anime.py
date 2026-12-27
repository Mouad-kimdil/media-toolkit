#!/usr/bin/env python3
"""Watch anime — Search by name, then stream or download any episode with Arabic subtitles."""

import os
import re
import shutil
import subprocess
import sys
import urllib.request

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
import skip_songs
import watch
from arabic_subs import Episode, Title, describe, get_arabic, load_anime_details, search_anime
from players import ensure_command, ensure_player, new_session, played, player_env
from sources import Source
from ui import ask_yes_no, prompt_choice, section

# Not VLC: most of these sites refuse it, because it can't send the "Origin" header they ask for.
PLAYERS = ("mpv", "iina")
REPO = "https://github.com/pystardust/ani-cli.git"
NEWEST = "https://raw.githubusercontent.com/pystardust/ani-cli/master/ani-cli"


def check_ani_cli() -> str | None:
    """Return path to ani-cli if found in PATH or in tools/ani-cli."""
    path = shutil.which("ani-cli")
    if path:
        return path
    local = os.path.join(SCRIPT_DIR, "tools", "ani-cli", "ani-cli")
    return local if os.path.isfile(local) else None


def ensure_ani_cli() -> str | None:
    """Return the path to ani-cli, offering to put a copy in tools/ani-cli."""
    path = check_ani_cli()
    if path:
        return path
    print("  ani-cli is not installed.")
    if ask_yes_no("Install ani-cli now?"):
        target = os.path.join(SCRIPT_DIR, "tools", "ani-cli")
        subprocess.run(["git", "clone", "--depth", "1", REPO, target])
        path = check_ani_cli()
    if not path:
        print(f"  Install it manually:  git clone {REPO} tools/ani-cli")
    return path


def _version(script: str) -> tuple[int, ...]:
    found = re.search(r'^version_number="([\d.]+)"', script, re.M)
    return tuple(int(n) for n in found[1].split(".") if n) if found else ()


def _read(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def versions(path: str) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """Of the installed ani-cli and of the newest one. Empty = unknown."""
    try:
        with urllib.request.urlopen(NEWEST, timeout=10) as response:
            newest = _version(response.read().decode("utf-8", "replace"))
    except (OSError, ValueError):
        newest = ()
    return _version(_read(path)), newest


def update_ani_cli(path: str) -> bool:
    """
    Offer the newest ani-cli if this one is old. The sites it searches change often, and then
    an old version finds nothing at all. Returns True if it was updated.
    """
    installed, newest = versions(path)
    if not installed or newest <= installed:
        return False
    old, new = (".".join(map(str, v)) for v in (installed, newest))
    print(f"\n  Your ani-cli is old ({old}, the newest is {new}). Old versions stop finding anything")
    print("  when the sites they search change.")
    if not (os.access(path, os.W_OK) and os.access(os.path.dirname(path), os.W_OK)):
        print("  Update it with your package manager, or with: sudo ani-cli -U")
        return False
    if not ask_yes_no("Update it now?", "y"):
        return False
    subprocess.run(["bash", path, "-U"], stdout=subprocess.DEVNULL)
    if _version(_read(path)) <= installed:
        print("  The update didn't work. Try it yourself with: ani-cli -U")
        return False
    print(f"  ani-cli is now version {new}.")
    return True


def pick_quality() -> str:
    section("Quality")
    print("  1) Best available")
    print("  2) 1080p")
    print("  3) 720p")
    print("  4) 480p")
    choice = prompt_choice("Choose 1–4", ["1", "2", "3", "4"], "1")
    return {"1": "best", "2": "1080p", "3": "720p", "4": "480p"}[choice]


def episode_args(picked: list[Episode]) -> list[str]:
    """The -e values for ani-cli. It only knows unbroken ranges, so 1,2,4 becomes '1-2' and '4'."""
    groups: list[list[int]] = []
    for e in picked:
        if groups and e.number == groups[-1][-1] + 1:
            groups[-1].append(e.number)
        else:
            groups.append([e.number])
    return [str(g[0]) if len(g) == 1 else f"{g[0]}-{g[-1]}" for g in groups]


def run_ani_cli(title: Title, picked: list[Episode], folder: str | None, start: float = 0) -> list[tuple]:
    """Returns what was played, see players.played."""
    # ani-cli lists a movie as a show with a single episode
    movie = [Episode(number=1, subtitle_id=title.movie_subtitle_id)]
    picked, episodes = picked or movie, title.episodes or movie
    ani_cli = ensure_ani_cli()
    if not ani_cli or not ensure_command("fzf", "fzf", "ani-cli needs it for its menus."):
        return []
    if folder and "aria2c" in _read(ani_cli) and not ensure_command("aria2c", "aria2", "ani-cli needs it for downloads."):
        return []
    player = None
    if not folder:
        player = ensure_player(PLAYERS)
        if not player:
            return []
    cmd = ["bash", ani_cli, "-q", pick_quality(), *(["-d"] if folder else [])]
    first = picked[0].subtitle_id
    session = new_session()
    env = player_env(session, player, first, {str(e.number): e.subtitle_id for e in episodes}, str(picked[0].number), start,
                     skip_songs.anime_id(title))
    if player:
        env["ANI_CLI_PLAYER"] = player[0]
        print(f"  {describe(get_arabic(first))}")
    print()
    print("  Starting ani-cli. If it lists several results, pick the matching one.")
    print()
    try:
        for numbers in episode_args(picked):
            command = [*cmd, "-e", numbers, title.name]
            failed = subprocess.run(command, cwd=folder or SCRIPT_DIR, env=env).returncode
            if failed and not played(session) and update_ani_cli(ani_cli):
                print("  Trying again…\n")
                subprocess.run(command, cwd=folder or SCRIPT_DIR, env=env)
    except KeyboardInterrupt:
        print("\n  Stopped.")
    return played(session)


def tools(title: Title) -> list[Source]:
    return [Source("ani-cli", "tool", run=lambda *args: run_ani_cli(title, *args))]


if __name__ == "__main__":
    watch.run("anime", search_anime, load_anime_details, tools)
