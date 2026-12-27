"""The look of subtitles that was chosen in choose_look.py, as options for the players."""

import functools
import re
import subprocess

import settings

SIZES = {"1": ("Small", 34), "2": ("Medium", 44), "3": ("Large", 56), "4": ("Very large", 70)}  # on a 720 lines high screen
FONTS = {  # name: (description, how much bigger it has to be to look the same size)
    "Geeza Pro": ("the usual one on a Mac", 1), "Tahoma": ("wide and clear", 0.95), "Muna": ("soft", 1),
    "Al Nile": ("like a book", 1.35), "Waseem": ("like handwriting", 1.35),
    "Noto Sans Arabic": ("plain and clear", 0.95), "Noto Naskh Arabic": ("like a book", 1.05),
    "Noto Kufi Arabic": ("square", 0.9), "Amiri": ("like an old book", 1.25), "DejaVu Sans": ("wide", 0.95),
}
BACKGROUNDS = {
    "1": ("Outline", "Black edges around the letters"),
    "2": ("See-through box", "A box you can still see the film through"),
    "3": ("Black box", "The easiest to read"),
    "4": ("Yellow", "Yellow letters with black edges, no box"),
}


def chosen() -> dict | None:
    """The saved look. None = the players keep their own."""
    look = {part: settings.get(f"subtitle_{part}") for part in ("size", "font", "background")}
    return look if look["size"] in SIZES and look["background"] in BACKGROUNDS else None


def save(look: dict | None) -> None:
    for part in ("size", "font", "background"):
        settings.put(f"subtitle_{part}", look[part] if look else "")


def mpv_options(look: dict) -> list[str]:
    _, size = SIZES[look["size"]]
    options = [f"--sub-font-size={size * FONTS.get(look['font'], ('', 1))[1]:.0f}", "--sub-ass-override=force"]
    if look["font"]:
        options.append(f"--sub-font={look['font']}")
    box = {"2": "#90000000", "3": "#FF000000"}.get(look["background"])
    if box:
        options += ["--sub-border-style=background-box", f"--sub-back-color={box}", "--sub-outline-size=0"]
    else:
        options += ["--sub-border-style=outline-and-shadow", "--sub-outline-size=2.6", "--sub-back-color=#00000000"]
    return options + [f"--sub-color={'#FFFFE040' if look['background'] == '4' else '#FFFFFFFF'}"]


def _vlc_options(look: dict) -> list[str]:
    _, size = SIZES[look["size"]]
    options = [f"--sub-text-scale={size * FONTS.get(look['font'], ('', 1))[1] / 45 * 100:.0f}"]  # its own size is 1/16 of the height
    if look["font"]:
        options.append(f"--freetype-font={look['font']}")
    opacity = {"2": 144, "3": 255}.get(look["background"], 0)
    return options + [f"--freetype-background-opacity={opacity}", f"--freetype-outline-thickness={0 if opacity else 4}",
                      f"--freetype-color={0xFFE040 if look['background'] == '4' else 0xFFFFFF}"]


@functools.cache
def _option_names(path: str) -> set[str]:
    listed = subprocess.run([path, "--no-config", "--list-options"], capture_output=True, text=True).stdout
    return set(re.findall(r"^ --([\w-]+)", listed, re.M))


def known(path: str, options: list[str]) -> list[str]:
    """Leave out what an older mpv doesn't have, because it refuses to start with unknown options."""
    return [o for o in options if o[2:].split("=")[0] in _option_names(path)]


def arguments(player: str, path: str) -> list[str]:
    """Options that give the player the chosen look."""
    look = chosen()
    if not look:
        return []
    if player == "vlc":
        return _vlc_options(look)
    if player == "iina":
        return [f"--mpv-{o[2:]}" for o in mpv_options(look)]
    return known(path, mpv_options(look))
