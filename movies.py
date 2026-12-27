#!/usr/bin/env python3
"""Watch movies & series — Search by name, then stream or download with Arabic subtitles."""

import importlib.util
import os
import shutil
import subprocess
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
import watch
from arabic_subs import Episode, Title, describe, get_arabic, load_details, search_movies_and_series
from players import ensure_player, new_session, played, player_env
from sources import Source
from ui import ask_yes_no

# mov-cli can't start VLC on macOS.
PLAYERS = ("mpv", "iina") if sys.platform == "darwin" else ("vlc", "mpv")


def check_mov_cli() -> tuple[bool, list[str]]:
    """Return (True, [mov-cli, ...]) if available; else (False, [])."""
    cmd = shutil.which("mov-cli")
    if cmd:
        return True, [cmd]
    # venv-local binary: works even when the venv is not activated.
    # Run it explicitly with the current interpreter so a stale shebang
    # (e.g. after the project folder was renamed) can't break detection.
    local_bin = os.path.join(SCRIPT_DIR, "venv", "bin", "mov-cli")
    if os.path.isfile(local_bin) and os.access(local_bin, os.X_OK):
        try:
            r = subprocess.run(
                [sys.executable, local_bin, "--help"],
                capture_output=True,
                timeout=10,
                cwd=SCRIPT_DIR,
            )
            if r.returncode == 0:
                return True, [sys.executable, local_bin]
        except Exception:
            pass
        # Binary exists but couldn't be executed; fall through to import check.
    # Fallback: is the package importable? NOTE: `python -m mov_cli --help`
    # can never work (mov_cli has no __main__), so check the real entry point.
    try:
        r = subprocess.run(
            [sys.executable, "-c", "from mov_cli.cli.__main__ import app"],
            capture_output=True,
            timeout=10,
            cwd=SCRIPT_DIR,
        )
        if r.returncode == 0:
            if os.path.isfile(local_bin):
                return True, [sys.executable, local_bin]
            return True, [sys.executable, "-c", "from mov_cli.cli.__main__ import app; app()"]
    except Exception:
        pass
    return False, []


def install_mov_cli() -> bool:
    """Try to install mov-cli via pip. Returns True if install succeeded."""
    try:
        r = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--upgrade", "mov-cli"],
            capture_output=True,
            text=True,
            timeout=120,
            cwd=SCRIPT_DIR,
        )
        return r.returncode == 0
    except Exception:
        return False


def ensure_mov_cli() -> list[str]:
    """Return the mov-cli command, offering to install it. Empty list = not available."""
    found, cmd = check_mov_cli()
    if found:
        return cmd
    print("  mov-cli is not installed. It's required to play movies/series.")
    if ask_yes_no("Install mov-cli now?"):
        print("  Installing mov-cli...")
        install_mov_cli()
        found, cmd = check_mov_cli()
    if not found:
        print("  Install it by running ./run.sh again.")
    return cmd


def mov_cli_has_source() -> bool:
    """mov-cli finds nothing by itself. Check that one of its configured plugins is installed."""
    try:
        from mov_cli.config import Config
    except ImportError:
        return shutil.which("mov-cli") is not None  # outside our venv, so we can't look inside
    try:
        plugins = Config().plugins.values()
    except Exception:  # it can't read or create its settings, so it can't find anything either
        return False
    return any(importlib.util.find_spec(p.replace("-", "_")) for p in plugins)


def run_mov_cli(title: Title, picked: list[Episode], folder: str | None, start: float = 0) -> list[tuple]:
    """Returns what was played, see players.played."""
    mov_cmd = ensure_mov_cli()
    player = ensure_player(PLAYERS) if mov_cmd and not folder else None
    if not mov_cmd or not (folder or player):
        return []
    session = new_session()
    by_episode = {f"{e.season}:{e.number}": e.subtitle_id for e in title.episodes}
    print("  Starting mov-cli. Pick the matching result from its list.")
    try:
        for episode in picked or [None]:
            subtitle_id = episode.subtitle_id if episode else title.movie_subtitle_id
            cmd = [*mov_cmd, *(["--player", player[0]] if player else ["--download"])]
            if episode:
                cmd += ["--episode", f"{episode.number}:{episode.season}"]
            if player:
                print(f"  {describe(get_arabic(subtitle_id))}")
            subprocess.run([*cmd, title.name], cwd=folder or SCRIPT_DIR,
                           env=player_env(session, player, subtitle_id, by_episode,
                                          f"{episode.season}:{episode.number}" if episode else "", start))
    except KeyboardInterrupt:
        print("\n  Stopped.")
    return played(session)


def tools(title: Title) -> list[Source]:
    if not mov_cli_has_source():
        return []
    return [Source("mov-cli (your own plugins)", "tool", run=lambda *args: run_mov_cli(title, *args))]


if __name__ == "__main__":
    watch.run("movies / series", search_movies_and_series, load_details, tools)
