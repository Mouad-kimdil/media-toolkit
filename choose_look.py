#!/usr/bin/env python3
"""Choose once how subtitles look: size, font and background. Used for every video and player."""

import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pdf_files import pymupdf
from picture_menu import Picture, Step, choose_steps
from players import find_player
from subtitle_look import BACKGROUNDS, FONTS, SIZES, chosen, known, mpv_options, save
from ui import prompt_choice, section

SAMPLE = "لا تقلق يا صديقي، سنعود جميعًا إلى المدينة\nغدًا في الساعة 10:30"
MAC_FONT_FOLDERS = ("/System/Library/Fonts", "/System/Library/Fonts/Supplemental", "/Library/Fonts", "~/Library/Fonts")


def installed_fonts() -> list[str]:
    """Those of our fonts that are on this computer."""
    if sys.platform == "darwin":
        files = {re.sub(r"\W", "", os.path.splitext(f)[0]).lower()
                 for folder in map(os.path.expanduser, MAC_FONT_FOLDERS) if os.path.isdir(folder) for f in os.listdir(folder)}
        return [name for name in FONTS if name.replace(" ", "").lower() in files][:5]
    try:
        listed = subprocess.run(["fc-list", ":lang=ar", "family"], capture_output=True, text=True).stdout
    except OSError:
        return []
    families = {name.strip() for line in listed.splitlines() for name in line.split(",")}
    return [name for name in FONTS if name in families][:5]


def _scene() -> bytes:
    """A film-like picture, dark on one side and bright on the other."""
    x, y = np.linspace(0, 1, 960)[None, :], np.linspace(0, 1, 540)[:, None]
    bright = 1 / (1 + np.exp(-14 * (x - 0.5)))
    hills = y > 0.62 + 0.07 * np.sin(5 * x + 1) + 0.03 * np.sin(17 * x)
    night, day = np.array([18, 26, 48]), np.array([226, 232, 238])
    picture = night + (day - night) * bright[..., None] + 25 * (1 - y)[..., None]
    picture = np.where(hills[..., None], picture * 0.93, picture).clip(0, 255).astype(np.uint8)
    return pymupdf.Pixmap(pymupdf.csRGB, 960, 540, picture.tobytes(), False).tobytes("png")


def draw(mpv: str, looks: list[dict]) -> list[bytes]:
    """The sample text in each look, drawn by the player itself. Empty where that didn't work."""
    with tempfile.TemporaryDirectory() as folder:
        scene, text = os.path.join(folder, "scene.png"), os.path.join(folder, "text.srt")
        with open(scene, "wb") as f:
            f.write(_scene())
        with open(text, "w", encoding="utf-8") as f:
            f.write(f"1\n00:00:00,000 --> 00:00:09,000\n{SAMPLE}\n")

        def one(number: int) -> bytes:
            out = os.path.join(folder, str(number))
            subprocess.run([mpv, "--no-config", "--really-quiet", "--ao=null", "--vo=image", "--vo-image-format=png",
                            f"--vo-image-outdir={out}", "--frames=1", f"--sub-file={text}",
                            *known(mpv, mpv_options(looks[number])), scene], capture_output=True, timeout=30)
            files = os.listdir(out) if os.path.isdir(out) else []
            if not files:
                return b""
            with open(os.path.join(out, files[0]), "rb") as f:
                return f.read()

        known(mpv, [])  # asked once, before the threads start
        with ThreadPoolExecutor(3) as pool:
            return list(pool.map(one, range(len(looks))))


def choose_look(mpv: str | None) -> dict:
    last = chosen() or {}
    fonts = installed_fonts()
    look = {"size": last.get("size", "2"), "font": last.get("font", fonts[0] if fonts else ""),
            "background": last.get("background", "1")}

    def step(name: str, heading: str, options: dict[str, tuple[str, str, str]]) -> Step:
        """`options`: key → (value in the look, name, description)."""
        def pictures(keys: list[str]) -> list[Picture]:
            pngs = draw(mpv, [{**look, name: value} for value, _, _ in options.values()]) if mpv else [b""] * len(options)
            return [Picture(key, title, about, png) for (key, (_, title, about)), png in zip(options.items(), pngs)]

        def picked(key: str) -> None:
            look[name] = options[key][0]

        return Step(heading, "The left side shows a dark scene, the right side a bright one.", pictures, picked,
                    next((key for key, (value, _, _) in options.items() if last and value == last.get(name)), ""),
                    default="2" if name == "size" else "")

    steps = [step("size", "Click the size you like", {k: (k, title, "") for k, (title, _) in SIZES.items()})]
    if len(fonts) > 1:
        steps.append(step("font", "Now the letters", {str(i): (f, f, FONTS[f][0]) for i, f in enumerate(fonts, 1)}))
    steps.append(step("background", "And the background", {k: (k, *about) for k, about in BACKGROUNDS.items()}))
    choose_steps(steps)
    return look


def main() -> None:
    section("Subtitle look")
    print("  Choose it once, and every video uses it (mpv, VLC and IINA).")
    print()
    if chosen():
        print("  1) Choose a new look")
        print("  2) Back to the player's own look")
        choice = prompt_choice("Number (q = back)", ["1", "2", "q"], "1")
        if choice == "q":
            return
        if choice == "2":
            save(None)
            print("  Done.")
            return
    mpv = find_player(("mpv",))
    if not mpv:
        print("  Install mpv to see pictures of the choices.")
    else:
        print("  Drawing the choices…")
    look = choose_look(mpv[1] if mpv else None)
    save(look)
    print(f"  Saved: {SIZES[look['size']][0]}, {look['font'] or 'the usual letters'}, {BACKGROUNDS[look['background']][0]}.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n  Nothing was changed.")
