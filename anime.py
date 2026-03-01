#!/usr/bin/env python3
"""
Watch anime — Search by name, pick anime and episode, then stream or download.
Uses AniList to show results and episode list, then ani-cli with a chosen player.
"""

import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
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


def check_player() -> str | None:
    """Return full path to first available player. Same order on macOS and Linux: VLC, IINA, mpv."""
    # Preferred order on both platforms: VLC, IINA, mpv (avoids mpv blue-screen / stream issues)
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


def check_ani_cli() -> str | None:
    """Return path to ani-cli if found in PATH or in tools/ani-cli."""
    path = shutil.which("ani-cli")
    if path:
        return path
    local = os.path.join(SCRIPT_DIR, "tools", "ani-cli", "ani-cli")
    if os.path.isfile(local):
        return local
    return None


def install_ani_cli() -> bool:
    """Try to install ani-cli. Returns True if install succeeded."""
    if sys.platform == "darwin" and shutil.which("brew"):
        clone_dir = os.path.join(SCRIPT_DIR, ".ani-cli-tmp")
        try:
            r = subprocess.run(
                ["git", "clone", "--depth", "1", "https://github.com/pystardust/ani-cli.git", clone_dir],
                capture_output=True,
                text=True,
                timeout=60,
                cwd=SCRIPT_DIR,
            )
            if r.returncode != 0:
                print(f"  git clone failed: {r.stderr or r.stdout}")
                return False
            brew_prefix = subprocess.run(
                ["brew", "--prefix"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if brew_prefix.returncode != 0:
                print("  brew --prefix failed.")
                return False
            bin_dir = brew_prefix.stdout.strip() + "/bin"
            script_src = os.path.join(clone_dir, "ani-cli")
            if not os.path.isfile(script_src):
                print("  ani-cli script not found in clone.")
                return False
            shutil.copy(script_src, os.path.join(bin_dir, "ani-cli"))
            os.chmod(os.path.join(bin_dir, "ani-cli"), 0o755)
            return True
        finally:
            if os.path.isdir(clone_dir):
                shutil.rmtree(clone_dir, ignore_errors=True)
    if shutil.which("apt-get"):
        r = subprocess.run(["sudo", "apt-get", "update", "-qq"], capture_output=True, timeout=60)
        if r.returncode == 0:
            r = subprocess.run(["sudo", "apt-get", "install", "-y", "ani-cli"], capture_output=True, text=True, timeout=120)
            return r.returncode == 0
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


def search_anilist(query: str) -> list[dict]:
    """Search AniList for anime. Returns list of {title, episodes, id}."""
    url = "https://graphql.anilist.co"
    q = """
    query($search: String!) {
      Page(page: 1, perPage: 10) {
        media(search: $search, type: ANIME) {
          id
          title { romaji english }
          episodes
        }
      }
    }
    """
    body = json.dumps({"query": q, "variables": {"search": query}}).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode())
    except (urllib.error.URLError, json.JSONDecodeError, OSError):
        return []
    try:
        items = data.get("data", {}).get("Page", {}).get("media") or []
        out = []
        for m in items:
            title = (m.get("title") or {}).get("english") or (m.get("title") or {}).get("romaji") or "?"
            out.append({"id": m.get("id"), "title": title, "episodes": m.get("episodes")})
        return out
    except Exception:
        return []


def main():
    section("Watch anime")
    ani_cli = check_ani_cli()
    while not ani_cli:
        print("  ani-cli is not installed. It's required to search and play anime.")
        ans = prompt_choice("Install ani-cli now? (y/n)", ["y", "n", "yes", "no"], "n").strip().lower()
        if ans in ("y", "yes"):
            print("  Installing ani-cli...")
            if install_ani_cli():
                ani_cli = check_ani_cli()
                if ani_cli:
                    print("  ani-cli is ready.")
                    break
            if not ani_cli:
                print("  You can install manually:")
                print("    macOS: git clone https://github.com/pystardust/ani-cli.git && cd ani-cli && cp ./ani-cli \"$(brew --prefix)/bin\"")
                print("    Linux: sudo apt install ani-cli   or   yay -S ani-cli")
        else:
            return
        if not ani_cli:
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

    # Force ani-cli to use the player we have. Use full path so app-bundle players (VLC, IINA) work.
    player_name = os.path.basename(player)
    env = os.environ.copy()
    env["ANI_CLI_PLAYER"] = player  # full path so /Applications/VLC.app/... is used
    # Avoid blue screen with mpv (audio but no video): software decode + safe video output
    mpv_extra = []
    if player_name == "mpv":
        mpv_extra.append("--hwdec=no")
        if sys.platform == "darwin":
            # macOS: gpu/gpu-next often show blue screen with streams; try libmpv first
            mpv_extra.append("--vo=libmpv,gpu")

    action = prompt_choice("Watch now (stream) or Download?", ["watch", "download", "w", "d"], "watch").strip().lower()
    do_download = action in ("download", "d")

    section("Search anime")
    search = prompt("Anime name to search", "").strip()
    if not search:
        print("  No search term entered. Run again and type an anime name.")
        return

    print("  Searching...")
    results = search_anilist(search)
    if not results:
        print("  No results (or network error). You can still run ani-cli with your search.")
        chosen_title = search
        episodes_hint = None
    else:
        section("Pick an anime")
        for i, r in enumerate(results, 1):
            ep_str = f" — {r['episodes']} ep" if r.get("episodes") else ""
            print(f"  {i}) {r['title']}{ep_str}")
        print()
        while True:
            raw = prompt("Enter number (1–%d)" % len(results), "1").strip() or "1"
            try:
                idx = int(raw)
                if 1 <= idx <= len(results):
                    chosen = results[idx - 1]
                    chosen_title = chosen["title"]
                    episodes_hint = chosen.get("episodes")
                    break
            except ValueError:
                pass
            print("  Invalid number.")
        print(f"  Selected: {chosen_title}")

    # Optional: open in browser for Arabic subs or more episodes (ani-cli uses one backend; some titles have few eps)
    print()
    print("  Tip: If you see only a few episodes, run 'ani-cli -U' to update. For Arabic subtitles")
    print("  or more sources, you can open a site in your browser (e.g. Anime4Up).")
    open_browser = prompt_choice("Open in browser for Arabic subs / more episodes? (y/n)", ["y", "n", "yes", "no"], "n").strip().lower()
    if open_browser in ("y", "yes"):
        # Open Google search only – anime4up and similar sites often show white/blank; search finds working links
        query = urllib.parse.quote(f"{chosen_title} anime arabic subtitles")
        url = f"https://www.google.com/search?q={query}"
        try:
            webbrowser.open(url)
            print("  Opened Google search. Pick a result that works for you (e.g. AniWatch, Animix).")
        except Exception:
            print(f"  Could not open browser. Search in your browser: {chosen_title} anime arabic subtitles")
        return  # go back to main menu ("Do something else?")

    # Quality
    section("Quality")
    print("  1) Best available")
    print("  2) 1080p")
    print("  3) 720p")
    print("  4) 480p")
    q_choice = prompt("Choose 1–4", "1").strip() or "1"
    quality_map = {"1": "best", "2": "1080p", "3": "720p", "4": "480p"}
    quality = quality_map.get(q_choice, "best")

    # Subtitle preference (mpv uses --slang; applies when stream has multiple tracks)
    section("Subtitles")
    print("  Choose preferred subtitle language (when the stream offers multiple tracks).")
    print("  Note: ani-cli streams often have English only; for Arabic, use 'Open in browser' above.")
    print("  1) Prefer Arabic")
    print("  2) Prefer English")
    print("  3) Arabic first, then English")
    print("  4) English first, then Arabic")
    print("  5) No preference")
    sub_choice = prompt("Choose 1–5", "5").strip() or "5"
    if sub_choice == "1":
        mpv_extra.append("--slang=ar")
    elif sub_choice == "2":
        mpv_extra.append("--slang=en")
    elif sub_choice == "3":
        mpv_extra.append("--slang=ar,en")
    elif sub_choice == "4":
        mpv_extra.append("--slang=en,ar")
    # 5 = no preference: no --slang

    if mpv_extra and player_name == "mpv":
        env["ANI_CLI_MPV_FLAGS"] = " ".join(mpv_extra)

    download_dir = None
    if do_download:
        section("Download folder")
        default_path = os.path.expanduser("~/Downloads")
        path = prompt("Folder to save episodes", default_path).strip() or default_path
        path = os.path.expanduser(path)
        if not os.path.isdir(path):
            try:
                os.makedirs(path, exist_ok=True)
            except Exception as e:
                print(f"  Error: {e}")
                return
        download_dir = os.path.abspath(path)
        print(f"  Episodes will be saved to: {download_dir}")

    # Episode selection: show full list of episode numbers, then user picks
    section("Choose episode")
    if episodes_hint:
        n = int(episodes_hint)
        # Show all episode numbers: 1 - 2 - 3 - ... (wrap every 15 for readability)
        ep_list = " - ".join(str(i) for i in range(1, n + 1))
        if len(ep_list) > 70:
            # Multiple lines, e.g. "  1 - 2 - 3 - ... - 13 - 14 - 15"
            per_line = 15
            for start in range(1, n + 1, per_line):
                end = min(start + per_line - 1, n)
                line = " - ".join(str(i) for i in range(start, end + 1))
                print(f"  {line}")
        else:
            print(f"  {ep_list}")
        print()
        ep_input = prompt("Enter episode number or range (e.g. 5 or 1-3)", "").strip()
        if not ep_input:
            print("  Please enter an episode number or range.")
            return
    else:
        print("  No episode count available. Enter episode or range (e.g. 5 or 1-3),")
        print("  or leave empty to choose inside ani-cli.")
        ep_input = prompt("Episode", "").strip()

    # Build ani-cli args: ani-cli -q QUALITY [-d] [-e EP] "TITLE"
    args = [ani_cli, "-q", quality]
    if do_download:
        args.append("-d")
    if ep_input:
        args.extend(["-e", ep_input])
    args.append(chosen_title)

    run_dir = download_dir or SCRIPT_DIR
    if os.path.isfile(ani_cli):
        cmd = ["bash", ani_cli] + args[1:]
    else:
        cmd = args

    print()
    print("  Starting playback...")
    print()
    try:
        subprocess.run(cmd, cwd=run_dir, env=env)
    except KeyboardInterrupt:
        print("\n  Stopped.")


if __name__ == "__main__":
    main()
