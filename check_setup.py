"""
Prints what requirements.txt asks for and is missing or too old here, without using the internet.
run.sh installs something only if this prints anything.
"""

import os
import sys
from importlib import metadata

from pip._vendor.packaging.requirements import InvalidRequirement, Requirement

REQUIREMENTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "requirements.txt")


def _is_met(wanted: Requirement) -> bool:
    try:
        installed = metadata.version(wanted.name)
    except metadata.PackageNotFoundError:
        return False
    return wanted.specifier.contains(installed, prereleases=True)


def _needed_by_extras(wanted: Requirement) -> list[Requirement]:
    """What an extra adds, such as the packages behind "default" in yt-dlp[default]."""
    needed = [Requirement(line) for line in metadata.requires(wanted.name) or []]
    return [r for r in needed if r.marker and not r.marker.evaluate({"extra": ""})
            and any(r.marker.evaluate({"extra": extra}) for extra in wanted.extras)]


def missing(path: str = REQUIREMENTS) -> list[str]:
    with open(path, encoding="utf-8") as f:
        lines = [line.split(" #")[0].strip() for line in f]
    result = []
    for line in lines:
        if not line or line.startswith(("#", "-")):  # comments and pip options
            continue
        wanted = Requirement(line)
        if not _is_met(wanted) or not all(map(_is_met, _needed_by_extras(wanted))):
            result.append(wanted.name)
    return result


if __name__ == "__main__":
    try:
        print(" ".join(missing()))
    except (InvalidRequirement, OSError) as e:
        sys.exit(f"  requirements.txt can't be read: {e}")
