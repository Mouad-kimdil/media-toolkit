#!/usr/bin/env python3
"""Watch anime — Search by name, then stream or download any episode with Arabic subtitles."""

import os
import shutil
import subprocess
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
import watch
from arabic_subs import Episode, Title, describe, get_arabic, load_anime_details, search_anime
from players import ensure_command, ensure_player, new_session, played, player_env
from sources import Source
from ui import ask_yes_no, prompt_choice, section

# VLC first: mpv has shown a blue picture with some of these streams.
PLAYERS = ("vlc", "iina", "mpv")
REPO = "https://github.com/pystardust/ani-cli.git"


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
    if folder and not ensure_command("aria2c", "aria2", "ani-cli needs it for downloads."):
        return []
    player = None
    if not folder:
        player = ensure_player(PLAYERS)
        if not player:
            return []
    cmd = ["bash", ani_cli, "-q", pick_quality(), *(["-d"] if folder else [])]
    first = picked[0].subtitle_id
    session = new_session()
    env = player_env(session, player, first, {str(e.number): e.subtitle_id for e in episodes}, str(picked[0].number), start)
    if player:
        env["ANI_CLI_PLAYER"] = player[0]
        print(f"  {describe(get_arabic(first))}")
    print()
    print("  Starting ani-cli. If it lists several results, pick the matching one.")
    print()
    try:
        for numbers in episode_args(picked):
            subprocess.run([*cmd, "-e", numbers, title.name], cwd=folder or SCRIPT_DIR, env=env)
    except KeyboardInterrupt:
        print("\n  Stopped.")
    return played(session)


def tools(title: Title) -> list[Source]:
    return [Source("ani-cli", "tool", run=lambda *args: run_ani_cli(title, *args))]


if __name__ == "__main__":
    watch.run("anime", search_anime, load_anime_details, tools)
