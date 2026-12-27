"""Download a file once and check that it is the expected one."""

import hashlib
import os
import urllib.request


def download(url: str, path: str, sha256: str, label: str) -> None:
    """Save the file, showing progress. Raises OSError or ValueError if that fails."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    partial = path + ".part"
    digest = hashlib.sha256()
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=30) as response, open(partial, "wb") as f:
        total, done, shown = int(response.headers.get("Content-Length") or 0), 0, -1
        while chunk := response.read(1 << 18):
            f.write(chunk)
            digest.update(chunk)
            done += len(chunk)
            if total and done * 100 // total > shown:
                shown = done * 100 // total
                print(f"\r  {label}… {shown}%", end="", flush=True)
    print()
    if digest.hexdigest() != sha256:
        os.remove(partial)
        raise ValueError("the downloaded file is damaged or has changed")
    os.replace(partial, path)
