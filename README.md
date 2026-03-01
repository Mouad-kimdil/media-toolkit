# Media & PDF Toolkit

A single entry point to **watch movies/series**, **watch anime**, **download videos** (YouTube, etc.), and **work with PDFs** (extract text or convert to dark mode). No programming knowledge needed—run one script and follow the menu.

**Platforms:** macOS, Linux

---

## Quick start

```bash
chmod +x run.sh
./run.sh
```

On first run, the script creates a virtual environment, installs dependencies, and checks for FFmpeg and a video player. Then you get the main menu:

| # | Option | Description |
|---|--------|-------------|
| 1 | Watch movies / series | Search by name → stream or download (mov-cli) |
| 2 | Watch anime | Search by name → pick episode → stream or download (ani-cli) |
| 3 | Download videos | Paste URL → single or playlist → MP4/MP3 (yt-dlp) |
| 4 | Convert PDF to text | Extract all text to a `.txt` file |
| 5 | Convert PDF to dark | Create a dark-mode version of a PDF |
| q | Quit | Exit |

After any tool finishes, you’re asked **“Do something else? (y/n)”** so you can run another without restarting.

---

## What you need

| Requirement | Used for | How to get it |
|-------------|----------|----------------|
| **Python 3.8+** | Everything | Pre-installed on most systems; script shows install hints if missing |
| **FFmpeg** | Video downloads, MP3, some streaming | Script can install it; or `brew install ffmpeg` / `sudo apt install ffmpeg` |
| **Video player** (VLC, IINA, or mpv) | Watch movies, Watch anime | Script can install VLC or mpv; or install manually (see below) |
| **mov-cli** | Watch movies / series | Installed automatically by `run.sh` when possible |
| **ani-cli** | Watch anime | You install once (see [Installing ani-cli](#installing-ani-cli)) |

You do **not** need to use `pip` or know Python; `./run.sh` handles the environment.

---

## Installing ani-cli (for Watch anime)

ani-cli is a separate program. Install it once so option **2) Watch anime** works.

**macOS (Homebrew):**
```bash
git clone "https://github.com/pystardust/ani-cli.git" && cd ani-cli
cp ./ani-cli "$(brew --prefix)/bin"
cd .. && rm -rf ani-cli
```

**Linux:** Use your package manager if available (`sudo apt install ani-cli`, `yay -S ani-cli`, etc.), or use the same copy-to-PATH method as above.

**Optional:** You can instead place ani-cli inside this repo so the toolkit finds it without a system install:
```bash
git clone "https://github.com/pystardust/ani-cli.git" tools/ani-cli
```
See `tools/README.md` for details.

---

## Video player (for movies & anime)

The toolkit prefers **VLC**, then **IINA**, then **mpv** (same order on macOS and Linux). Install at least one:

- **macOS:** `brew install --cask vlc` or `brew install --cask iina` or `brew install mpv`
- **Ubuntu/Debian:** `sudo apt install vlc` or `sudo apt install mpv`
- **Fedora:** `sudo dnf install vlc` or `sudo dnf install mpv`

If none is found, the script will offer to install VLC or mpv for you.

---

## Usage

### 1) Watch movies / series

1. Choose **1) Watch movies / series**.
2. Enter a **movie or series name**.
3. Optionally **open in browser** for Arabic subtitles or more sources (opens a Google search; then you return to the main menu).
4. Otherwise choose **Watch now** (stream) or **Download**.
5. If downloading, choose a folder. mov-cli opens—follow its prompts to pick and play or download.

### 2) Watch anime

1. Choose **2) Watch anime**.
2. Have **ani-cli** and a **video player** installed (see above).
3. Choose stream or download, then enter an **anime name**.
4. Optionally **open in browser** for Arabic subtitles or more episodes (Google search; then back to main menu).
5. Pick **quality** and **subtitle preference** (Arabic/English when the stream offers multiple tracks).
6. Choose **episode** (list is shown). ani-cli then runs—pick source if prompted.

**Tip:** If you see only a few episodes for a title, run `ani-cli -U` (or `sudo ani-cli -U` on Linux) to update.

### 3) Download videos

1. Choose **3) Download videos**.
2. Choose **single video** or **playlist** (with optional limit).
3. Paste the **URL** (YouTube, Vimeo, etc.).
4. Choose **MP4** or **MP3** and the **save folder**.
5. For a single video, pick quality; then the download runs.

### 4) Convert PDF to text

1. Choose **4) Convert PDF to text**.
2. Enter the **PDF path** and where to save the `.txt` file (or press Enter to use the same folder as the PDF).

### 5) Convert PDF to dark mode

1. Choose **5) Convert PDF to dark**.
2. Enter the **PDF path** and the **output path** (or Enter for default `*_dark.pdf` next to the original).
3. Optionally set **brightness** and **contrast**, then run the conversion.

---

## Project structure

| Item | Purpose |
|------|---------|
| **run.sh** | Single entry: sets up venv, deps, FFmpeg check; runs the toolkit. |
| **main.py** | Main menu and “Do something else?” loop. |
| **movies.py** | Movies & series (mov-cli). |
| **anime.py** | Anime (ani-cli + AniList search). |
| **video_download.py** | Video/playlist download (yt-dlp). |
| **pdf_to_text.py** | PDF → text. |
| **pdf_dark_mode.py** | PDF → dark mode. |
| **ui.py** | Shared CLI helpers (prompts, sections). |
| **tools/** | Optional: put ani-cli here (see `tools/README.md`). |

---

## Troubleshooting

| Issue | What to do |
|-------|------------|
| **“Python 3 is required”** | Install Python 3.8+ (`brew install python3` or your distro’s package). |
| **“mov-cli is not installed”** | Run `./run.sh` again (it tries to install mov-cli), or `pip install mov-cli` inside the project’s venv. |
| **“ani-cli is not installed”** | Install ani-cli (see [Installing ani-cli](#installing-ani-cli)). |
| **“No video player found”** | Install VLC, IINA, or mpv (see [Video player](#video-player-for-movies--anime)). |
| **“FFmpeg not found”** | Say yes when the script offers to install it, or install manually. |
| **Permission denied on run.sh** | Run `chmod +x run.sh`, then `./run.sh`. |
| **Unsupported URL / download fails** | Check the link in a browser; the site may not be supported or may be region-locked. |
| **PDF conversion error** | Ensure the path is correct and the file is a valid PDF. |
| **Blue screen when playing (mpv)** | The toolkit prefers VLC/IINA when available. Install VLC or IINA and run again. |

---

## License and disclaimer

This project is for personal use. Respect the terms of service and copyright of the sites and content you access. The developers are not responsible for how you use this toolkit.
