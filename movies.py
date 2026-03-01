#!/usr/bin/env python3
"""
Movies & series — Search by name, stream or download.
Uses mov-cli and a video player (VLC, IINA, or mpv on macOS and Linux).
"""

import os
import shutil
import subprocess
import sys
import urllib.parse
import webbrowser

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
from ui import section, prompt, prompt_choice


def find_command(*names: str) -> str | None:
    """Return first command found in PATH."""
    for name in names:
        path = shutil.which(name)
        if path:
            return path
    return None


def check_mov_cli() -> tuple[bool, list[str]]:
    """Return (True, [mov-cli, ...]) if available; else (False, [])."""
    cmd = shutil.which("mov-cli")
    if cmd:
        return True, [cmd]
    try:
        r = subprocess.run(
            [sys.executable, "-m", "mov_cli", "--help"],
            capture_output=True,
            timeout=10,
            cwd=SCRIPT_DIR,
        )
        if r.returncode == 0:
            return True, [sys.executable, "-m", "mov_cli"]
    except Exception:
        pass
    return False, []


def check_player() -> str | None:
    """Return full path to first available player. Same order on macOS and Linux: VLC, IINA, mpv."""
    app_paths = []
    if sys.platform == "darwin":
        app_paths = [
            "/Applications/VLC.app/Contents/MacOS/VLC",
            "/Applications/IINA.app/Contents/MacOS/IINA",
            os.path.expanduser("~/Applications/VLC.app/Contents/MacOS/VLC"),
            os.path.expanduser("~/Applications/IINA.app/Contents/MacOS/IINA"),
        ]
    for path in app_paths:
        if path and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return find_command("vlc", "iina", "mpv")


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


def install_player() -> bool:
    """Try to install VLC first (same on macOS and Linux), then mpv. Returns True if one succeeded."""
    if sys.platform == "darwin" and shutil.which("brew"):
        r = subprocess.run(
            ["brew", "install", "--cask", "vlc"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if r.returncode == 0:
            return True
        r = subprocess.run(
            ["brew", "install", "mpv"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        return r.returncode == 0
    if shutil.which("apt-get"):
        r = subprocess.run(
            ["sudo", "apt-get", "install", "-y", "vlc"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if r.returncode == 0:
            return True
        r = subprocess.run(
            ["sudo", "apt-get", "install", "-y", "mpv"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        return r.returncode == 0
    if shutil.which("dnf"):
        r = subprocess.run(
            ["sudo", "dnf", "install", "-y", "vlc"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if r.returncode == 0:
            return True
        r = subprocess.run(
            ["sudo", "dnf", "install", "-y", "mpv"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        return r.returncode == 0
    return False


def main():
    section("Watch movies / series")
    has_mov, mov_cmd = check_mov_cli()
    while not has_mov:
        print("  mov-cli is not installed. It's required to search and play movies/series.")
        ans = prompt_choice("Install mov-cli now? (y/n)", ["y", "n", "yes", "no"], "n").strip().lower()
        if ans in ("y", "yes"):
            print("  Installing mov-cli...")
            if install_mov_cli():
                has_mov, mov_cmd = check_mov_cli()
                if has_mov:
                    print("  mov-cli is ready.")
                    break
            if not has_mov:
                print("  Install manually:  pip install mov-cli -U")
        else:
            return
        if not has_mov:
            print()

    player = check_player()
    while not player:
        print("  No video player found (VLC, IINA, or mpv).")
        ans = prompt_choice("Install VLC or mpv now? (y/n)", ["y", "n", "yes", "no"], "n").strip().lower()
        if ans in ("y", "yes"):
            print("  Installing player (VLC first, then mpv if needed)...")
            if install_player():
                player = check_player()
                if player:
                    print("  Player is ready.")
                    break
            if not player:
                print("  Install manually:  VLC or mpv (e.g. brew install --cask vlc  or  sudo apt install vlc)")
        else:
            return
        if not player:
            print()

    section("Search movies / series")
    search_name = prompt("Movie or series name to search", "").strip()
    if not search_name:
        print("  No name entered. Run again and type a movie or series name.")
        return

    print()
    print("  Tip: For Arabic subtitles or more sources, you can open a site in your browser.")
    open_browser = prompt_choice("Open in browser for Arabic subs / more sources? (y/n)", ["y", "n", "yes", "no"], "n").strip().lower()
    if open_browser in ("y", "yes"):
        query = urllib.parse.quote(f"{search_name} movie series arabic subtitles")
        url = f"https://www.google.com/search?q={query}"
        try:
            webbrowser.open(url)
            print("  Opened Google search. Pick a result that works for you.")
        except Exception:
            print(f"  Could not open browser. Search in your browser: {search_name} movie series arabic subtitles")
        return  # go back to main menu ("Do something else?")

    print()
    print("  Choose: Watch now (stream) or Download to a folder.")
    action = prompt_choice("Watch now or Download?", ["watch", "download", "w", "d"], "watch").strip().lower()
    do_download = action in ("download", "d")

    if do_download:
        section("Download folder")
        default_path = os.path.expanduser("~/Downloads")
        path = prompt("Folder to save to", default_path).strip() or default_path
        path = os.path.expanduser(path)
        if not os.path.isdir(path):
            try:
                os.makedirs(path, exist_ok=True)
            except Exception as e:
                print(f"  Error: {e}")
                return
        os.chdir(path)
        print(f"  Downloads will be saved to: {os.path.abspath(path)}")
        args = list(mov_cmd)
        if do_download:
            try:
                help_out = subprocess.run(args + ["--help"], capture_output=True, text=True, timeout=5)
                if help_out.stdout and ("-d" in help_out.stdout or "download" in help_out.stdout.lower()):
                    args.append("-d")
            except Exception:
                pass
    else:
        args = list(mov_cmd)

    print()
    print("  Opening mov-cli — search for a movie or series, then follow its prompts.")
    print()
    run_cwd = os.getcwd() if do_download else SCRIPT_DIR
    if search_name:
        args.append(search_name)
    try:
        subprocess.run(args, cwd=run_cwd)
    except KeyboardInterrupt:
        print("\n  Stopped.")


if __name__ == "__main__":
    main()
