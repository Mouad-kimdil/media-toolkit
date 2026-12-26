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


def _menu_page(heading: str, note: str, pictures: list[Picture], last: str, base: str) -> str:
    buttons = "".join(
        f'<button formaction="{base}{p.key}"><strong>{p.key}) {html.escape(p.name)}'
        f'{"<span class=last>last used</span>" if p.key == last else ""}</strong>'
        f'<img src="{base}{p.key}.png" alt="Your page in {html.escape(p.name)}">{html.escape(p.description)}</button>'
        for p in pictures
    )
    body = f'<h1>{html.escape(heading)}</h1><p class="note" dir="auto">{html.escape(note)}</p><form method="post">{buttons}</form>'
    return PAGE.format(heading=html.escape(heading), body=body)


def _done_page(picture: Picture) -> str:
    return PAGE.format(heading="Done", body=f"<h1>{html.escape(picture.name)} it is</h1>"
                       '<p class="note">You can close this tab and go back to the terminal.</p>')


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, heading: str, note: str, pictures: list[Picture], last: str):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.base = f"/{secrets.token_urlsafe(16)}/"  # so no other page can guess the address
        self.url = f"http://127.0.0.1:{self.server_port}{self.base}"
        self.pictures = {p.key: p for p in pictures}
        self.page = _menu_page(heading, note, pictures, last, self.base)
        self.choice = ""
        self.clicked = threading.Event()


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
        """The part of the address after the secret, or None if the secret is wrong."""
        return self.path[len(self.server.base):] if self.path.startswith(self.server.base) else None

    def do_GET(self) -> None:
        item = self._item()
        if item == "":
            self._send(self.server.page.encode())
        elif item and item.endswith(".png") and item[:-4] in self.server.pictures:
            self._send(self.server.pictures[item[:-4]].png, "image/png")
        else:
            self._send(b"Not found", "text/plain", 404)

    def do_POST(self) -> None:
        picture = self.server.pictures.get(self._item() or "")
        if not picture:
            return self._send(b"Not found", "text/plain", 404)
        try:
            self._send(_done_page(picture).encode())
        finally:
            self.server.choice = self.server.choice or picture.key
            self.server.clicked.set()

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
    names = {p.key: p.name for p in pictures}
    default = last if last in names else pictures[0].key
    typed = ", ".join(f"{key} = {name}" for key, name in names.items())
    if not sys.stdin.isatty():
        print(f"  {typed}")
        return prompt_choice("Which one?", list(names), default)
    server = _Server(heading, note, pictures, last)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
    try:
        if _open_browser(server.url):
            print("  Your browser just opened: click the picture you like.")
        else:
            print(f"  Open this address and click the picture you like:\n  {server.url}")
        print(f"  Or type it here: {typed}")
        print(f"  Waiting for your click (Enter = {names[default]}): ", end="", flush=True)
        return _wait(server, list(names), default)
    finally:
        server.shutdown()
        server.server_close()
