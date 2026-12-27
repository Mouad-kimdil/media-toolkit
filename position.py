"""Start a player at a certain moment, and find out where it was stopped."""

import base64
import json
import os
import secrets
import socket
import subprocess
import sys
import time
import urllib.request

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "position.lua")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def tracking(player: str, file: str, start: float = 0) -> list[str]:
    """
    Arguments that make the player start at `start` seconds and write its position to `file`.
    Call it just before starting the player, with this process's environment.
    """
    if player == "vlc":  # it can't run our script, so a small helper asks it every few seconds
        port, password = _free_port(), secrets.token_urlsafe(12)
        subprocess.Popen([sys.executable, os.path.abspath(__file__), str(port), password, file], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return ["--extraintf=http", "--http-host=127.0.0.1", f"--http-port={port}", f"--http-password={password}",
                *([f"--start-time={start:.0f}"] if start else [])]
    os.environ["TOOLKIT_POSITION"] = file
    prefix = "--mpv-" if player == "iina" else "--"
    return [f"{prefix}script={SCRIPT}", *([f"{prefix}start={start:.0f}"] if start else [])]


def read(file: str) -> tuple[float, float]:
    """(seconds, duration), or zeros if the player didn't report anything."""
    try:
        with open(file, encoding="utf-8") as f:
            position, duration = map(float, f.read().split())
        return position, duration
    except (OSError, ValueError):
        return 0.0, 0.0


def _follow_vlc(port: str, password: str, file: str) -> None:
    """Write down VLC's position until it is closed."""
    login = base64.b64encode(f":{password}".encode()).decode()
    request = urllib.request.Request(f"http://127.0.0.1:{port}/requests/status.json",
                                     headers={"Authorization": f"Basic {login}"})
    connected, failures = False, 0
    while failures < (3 if connected else 60):
        try:
            with urllib.request.urlopen(request, timeout=2) as response:
                status = json.load(response)
            connected, failures = True, 0
            if status.get("time", 0) > 0 and status.get("length", 0) > 0:
                with open(file, "w", encoding="utf-8") as f:
                    f.write(f"{status['time']} {status['length']}")
        except (OSError, ValueError):
            failures += 1
        time.sleep(1)


if __name__ == "__main__":
    _follow_vlc(*sys.argv[1:4])
