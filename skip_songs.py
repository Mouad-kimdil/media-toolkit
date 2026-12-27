"""Skip the opening and ending songs of anime, with the times people collected at aniskip.com."""

import os
import subprocess
import sys
import time

import arabic_subs
import settings

SERVICE = "https://api.aniskip.com/v2/skip-times"
KINDS = ("op", "ed", "mixed-op", "mixed-ed")
SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skip.lua")
KEEP = 30 * 86400  # how long found times are used before asking again
HOW = {"auto": "automatically", "key": "when I press k", "off": "never"}


def how() -> str:
    chosen = settings.get("skip_songs", "auto")
    return chosen if chosen in HOW else "auto"


def change() -> None:
    """Go to the next way of skipping."""
    ways = list(HOW)
    settings.put("skip_songs", ways[(ways.index(how()) + 1) % len(ways)])


def anime_id(title: arabic_subs.Title) -> int:
    """The number of an anime at MyAnimeList, which the service uses. 0 = unknown, or not an anime."""
    return (title.anilist or {}).get("idMal") or 0


def _file(anime: int, episode: int) -> str:
    return os.path.join(arabic_subs.CACHE_DIR, "songs", f"{anime}-{episode}.txt")


def find(anime: int, episode: int) -> None:
    """Save the times of an episode where skip.lua reads them. Unknown ones are asked again next time."""
    kinds = "&".join(f"types[]={kind}" for kind in KINDS)
    data = arabic_subs.fetch_json(f"{SERVICE}/{anime}/{episode}?{kinds}&episodeLength=0") or {}
    lines = []
    for song in data.get("results") or []:
        first, last = song["interval"]["startTime"], song["interval"]["endTime"]
        if song.get("skipType") in KINDS and 0 <= first < last:
            lines.append(f"{song['skipType']} {first} {last} {song['episodeLength']}\n")
    if lines:
        path = _file(anime, episode)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        temporary = f"{path}.{os.getpid()}"
        with open(temporary, "w", encoding="utf-8") as f:
            f.writelines(lines)
        os.replace(temporary, path)


def arguments(player: str, anime: int, episode: int) -> list[str]:
    """
    Arguments that make the player skip the songs of an episode. The times are looked up meanwhile,
    so that the video starts without waiting. Call it just before starting the player, with this
    process's environment.
    """
    if player == "vlc" or not anime or how() == "off":
        return []
    path = _file(anime, episode)
    if not os.path.isfile(path) or time.time() - os.path.getmtime(path) > KEEP:
        subprocess.Popen([sys.executable, os.path.abspath(__file__), str(anime), str(episode)], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # In a first episode the names often run over the story, so nothing is skipped without asking.
    os.environ.update(TOOLKIT_SKIP=path, TOOLKIT_SKIP_HOW="key" if episode == 1 else how())
    return [f"{'--mpv-' if player == 'iina' else '--'}script={SCRIPT}"]


if __name__ == "__main__":
    find(int(sys.argv[1]), int(sys.argv[2]))
