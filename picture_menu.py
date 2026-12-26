"""
A menu made of pictures. It opens as a page in the browser, and clicking a picture chooses it.
The page is served from this computer, to this computer only, and is gone after the click.
"""

import html
import os
import secrets
import select
import sys
import threading
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ui import prompt_choice

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{heading}</title><style>
  :root {{ color-scheme: dark; }}
  body {{ margin: 0; padding: 28px; background: #4a4a4a; color: #fff; font: 16px/1.45 system-ui, sans-serif; }}
  h1 {{ margin: 0; font-size: 24px; }}
  .note {{ margin: 4px 0 24px; color: #e2e2e2; overflow-wrap: anywhere; }}
  form {{ display: grid; gap: 20px; grid-template-columns: repeat(auto-fit, minmax(min(100%, 220px), 1fr)); }}
  button {{ display: flex; flex-direction: column; padding: 12px; border: 0; border-radius: 10px;
           background: #5c5c5c; color: inherit; font: inherit; text-align: start; cursor: pointer; }}
  button:hover, button:focus-visible {{ background: #6b6b6b; outline: 4px solid #fff; }}
  strong {{ font-size: 21px; }}
  .last {{ font-size: 13px; font-weight: 400; margin-inline-start: 8px; padding: 2px 8px; border-radius: 9px; background: #333; }}
  img {{ display: block; width: 100%; height: auto; margin: 10px 0; }}
</style></head><body>{body}</body></html>"""


@dataclass
class Picture:
    key: str
    name: str
    description: str
    png: bytes


@dataclass
class Step:
    """One question. `pictures` gets the keys chosen in the steps before it."""
    heading: str
    note: str
    pictures: Callable[[list[str]], list[Picture]]
    picked: Callable[[str], None] = lambda key: None
    last: str = ""  # the key chosen last time
    default: str = ""


def _menu_page(heading: str, note: str, pictures: list[Picture], last: str, base: str) -> str:
    buttons = "".join(
        f'<button formaction="{base}{p.key}"><strong>{p.key}) {html.escape(p.name)}'
        f'{"<span class=last>last used</span>" if p.key == last else ""}</strong>'
        f'<img src="{base}{p.key}.png" alt="{html.escape(p.name)}">{html.escape(p.description)}</button>'
        for p in pictures
    )
    body = f'<h1>{html.escape(heading)}</h1><p class="note" dir="auto">{html.escape(note)}</p><form method="post">{buttons}</form>'
    return PAGE.format(heading=html.escape(heading), body=body)


def _done_page(name: str) -> str:
    return PAGE.format(heading="Done", body=f"<h1>{html.escape(name)} it is</h1>"
                       '<p class="note">You can close this tab and go back to the terminal.</p>')


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, steps: int):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.secret = f"/{secrets.token_urlsafe(16)}/"  # so no other page can guess the address
        self.url = f"http://127.0.0.1:{self.server_port}{self.secret}"
        self.steps, self.step = steps, -1
        self.ready, self.clicked = threading.Event(), threading.Event()

    def show(self, step: Step, pictures: list[Picture]) -> None:
        """Go to the next question."""
        self.step += 1
        self.base = f"{self.secret}{self.step}/"  # a click on an old page can't answer a new question
        self.pictures = {p.key: p for p in pictures}
        self.page = _menu_page(step.heading, step.note, pictures, step.last, self.base)
        self.choice = ""
        self.clicked.clear()
        self.ready.set()


class _Handler(BaseHTTPRequestHandler):
    server: _Server

    def _send(self, content: bytes, kind: str = "text/html; charset=utf-8", status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def _item(self) -> str | None:
        """The part of the address after the secret and the step, or None if they are wrong."""
        return self.path[len(self.server.base):] if self.path.startswith(self.server.base) else None

    def do_GET(self) -> None:
        self.server.ready.wait(60)  # the next pictures are still being made
        item = "" if self.path == self.server.secret else self._item()
        if item == "":
            self._send(self.server.page.encode())
        elif item and item.endswith(".png") and item[:-4] in self.server.pictures:
            self._send(self.server.pictures[item[:-4]].png, "image/png")
        else:
            self._send(b"Not found", "text/plain", 404)

    def do_POST(self) -> None:
        server = self.server
        picture = server.pictures.get(self._item() or "") if server.ready.is_set() else None
        if not picture:
            if self.path.startswith(server.secret):
                return self._go_on()  # the question was answered in the terminal meanwhile
            return self._send(b"Not found", "text/plain", 404)
        if server.step + 1 < server.steps:
            server.ready.clear()
        server.choice = server.choice or picture.key
        try:
            if server.ready.is_set():
                self._send(_done_page(picture.name).encode())
            else:
                self._go_on()
        finally:
            server.clicked.set()

    def _go_on(self) -> None:
        """Send the browser to the current question."""
        self.send_response(303)
        self.send_header("Location", self.server.secret)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args) -> None:
        pass


def _open_browser(url: str) -> bool:
    if sys.platform != "darwin" and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return False  # no screen, for example over SSH
    try:
        return webbrowser.open(url)
    except webbrowser.Error:
        return False


def _wait(server: _Server, keys: list[str], default: str) -> str:
    """Wait for a click, or for an answer typed in the terminal."""
    while not server.clicked.is_set():
        if not select.select([sys.stdin], [], [], 0.15)[0]:
            continue
        line = sys.stdin.readline()
        answer = line.strip().lower() or default
        if answer in keys:
            return answer
        print(f"  Click a picture, or type one of: {', '.join(keys)}: ", end="", flush=True)
    print(server.pictures[server.choice].name)
    return server.choice


def choose(heading: str, note: str, pictures: list[Picture], last: str) -> str:
    """Show the pictures and return the key of the chosen one. Just Enter means `last`, or the first one."""
    return choose_steps([Step(heading, note, lambda chosen: pictures, last=last)])[0]


def choose_steps(steps: list[Step]) -> list[str]:
    """Ask several questions one after the other, in the same browser tab."""
    chosen: list[str] = []
    server = None
    try:
        for step in steps:
            pictures = step.pictures(chosen)
            names = {p.key: p.name for p in pictures}
            default = next(k for k in (step.last, step.default, pictures[0].key) if k in names)
            typed = ", ".join(f"{key} = {name}" for key, name in names.items())
            if not sys.stdin.isatty() or not all(p.png for p in pictures):
                print(f"  {typed}")
                key = prompt_choice(f"{step.heading.removeprefix('Click ').capitalize()}:", list(names), default)
            else:
                if not server:
                    server = _Server(len(steps))
                    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
                server.show(step, pictures)
                if not chosen:
                    if _open_browser(server.url):
                        print("  Your browser just opened: click the picture you like.")
                    else:
                        print(f"  Open this address and click the picture you like:\n  {server.url}")
                print(f"  Or type it here: {typed}")
                print(f"  Waiting for your click (Enter = {names[default]}): ", end="", flush=True)
                key = _wait(server, list(names), default)
                if len(chosen) + 1 < len(steps):
                    server.ready.clear()
            step.picked(key)
            chosen.append(key)
        return chosen
    finally:
        if server:
            server.shutdown()
            server.server_close()
