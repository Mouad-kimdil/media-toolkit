"""
Starts the real video player with Arabic subtitles added.

ani-cli and mov-cli run this in place of the player (see players.player_env):
    player_shim.py <player.json> <arguments meant for the player...>
"""

import json
import os
import re
import subprocess
import sys

import skip_songs
import subtitle_look
from arabic_subs import Captions, get_arabic
from players import picture_options, position_file
from position import tracking

PREPARE = "--prepare"


def current_episode(by_episode: dict, args: list[str]) -> str | None:
    """Key of the episode about to play, read from the window title. None = not mentioned."""
    text = " ".join(args)
    season_episode = re.search(r"\bS(\d+) EP(\d+)\b", text)  # mov-cli
    episode = re.search(r"Episode (\d+)(?![\d.])", text)     # ani-cli
    if by_episode and season_episode:
        return ":".join(season_episode.groups())
    if by_episode and episode:
        return episode.group(1)
    return None


def following(key: str) -> str:
    """'5' → '6' and '1:5' → '1:6'."""
    *season, number = key.split(":")
    return ":".join([*season, str(int(number) + 1)])


def english_from(args: list[str]) -> str:
    """The English subtitle link that ani-cli passes along with some streams."""
    for arg in args:
        if found := re.match(r"(?:--(?:mpv-)?sub-files?=|:input-slave=)(https(?:://|\\://).+)", arg):
            link = found[1].replace("\\:", ":")
            if arg.startswith(":"):  # VLC gets the subtitles and the sound in one option: subtitles#sound
                link = link.split("#")[0]
                if not re.search(r"\.(?:vtt|srt|ass)\b", link):
                    continue
            return link
    return ""


def without_english(args: list[str], english: str) -> list[str]:
    """VLC shows only one subtitle, so the English one makes room for the Arabic one."""
    return [a.replace(f"{english}#", "").replace(english, "") if a.startswith(":input-slave=") else a for a in args]


def subtitle_args(player: str, files: list[str]) -> list[str]:
    if not files:
        return []
    if player == "vlc":  # accepts a single subtitle file
        return [f"--sub-file={files[0]}", "--sub-language=ar"]
    prefix = "--mpv-" if player == "iina" else "--"
    return [f"{prefix}sub-file={f}" for f in files] + [f"{prefix}slang=ar,ara"]


def main() -> None:
    if sys.argv[1] == PREPARE:
        get_arabic(sys.argv[2], ask=False)
        return
    with open(sys.argv[1], encoding="utf-8") as f:
        config = json.load(f)
    args = sys.argv[2:]
    files, extra = [], []
    key = None
    try:
        by_episode = config["by_episode"]
        key = current_episode(by_episode, args)
        subtitle_id = config["chosen"] if key is None else by_episode.get(key, "")
        english = english_from(args)
        files = get_arabic(subtitle_id, Captions(english=english), ask=False)
        if files and english:
            args = without_english(args, english)
        upcoming = by_episode.get(following(key), "") if key else ""
        if upcoming:  # so that "next" starts without waiting for a translation
            subprocess.Popen([sys.executable, os.path.abspath(__file__), PREPARE, upcoming], start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:  # never let a subtitle problem stop playback
        print(f"Arabic subtitles skipped: {e}", file=sys.stderr)
    try:
        playing = config["chosen_key"] if key is None else key
        start, config["start"] = config["start"] if playing == config["chosen_key"] else 0, 0
        with open(sys.argv[1], "w", encoding="utf-8") as f:
            json.dump(config, f)  # only the first time continues in the middle
        extra = tracking(config["player"], position_file(config["session"], playing), start)
        if playing.isdigit():
            extra += skip_songs.arguments(config["player"], config["anime"], int(playing))
    except OSError as e:
        print(f"The position won't be remembered: {e}", file=sys.stderr)
    # exec, so that whoever started us controls the real player process.
    # Ours go first: mpv shows the first subtitle file, and ani-cli may add an English one.
    os.execv(config["path"], [config["path"], *picture_options(config["player"]), *subtitle_args(config["player"], files),
                               *subtitle_look.arguments(config["player"], config["path"]), *extra, *args])


if __name__ == "__main__":
    main()
