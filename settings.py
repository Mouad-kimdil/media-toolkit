"""Small choices remembered between runs."""

import json
import os

FILE = os.path.expanduser("~/.config/media-toolkit/settings.json")


def _load() -> dict:
    try:
        with open(FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def get(key: str, default: str = "") -> str:
    return str(_load().get(key) or default)


def put(key: str, value: str) -> None:
    data = {**_load(), key: value}  # read before the file is opened for writing, which empties it
    try:
        os.makedirs(os.path.dirname(FILE), exist_ok=True)
        with open(FILE, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except OSError:
        pass  # it will just be asked again
