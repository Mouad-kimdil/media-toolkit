# Media & PDF Toolkit

[![Tests](https://github.com/Mouad-kimdil/media-toolkit/actions/workflows/tests.yml/badge.svg)](https://github.com/Mouad-kimdil/media-toolkit/actions/workflows/tests.yml)

Watch movies, series and anime **with Arabic subtitles**, download videos, and make PDFs nicer to read. One command, a simple menu, no programming knowledge needed. For macOS and Linux.

![Searching for a film, choosing where to watch it, and the film with Arabic subtitles](docs/demo.gif)

- **Arabic subtitles** made by people if they exist, otherwise translated from English on your own computer.
- **Goes on where you stopped**, tells you about new episodes, and skips the opening songs of anime.
- **Your PDFs in dark mode**, as text, searchable, or as an e-book. Scanned and Arabic books work too.
- **No account needed.** Your files and what you watched stay on your computer.

| Click the dark look you like | Choose how subtitles look |
|---|---|
| ![A page of a book in four dark looks](docs/dark-mode.png) | ![Arabic subtitles with four backgrounds](docs/subtitle-look.png) |

---

## Quick start

```bash
git clone https://github.com/Mouad-kimdil/media-toolkit.git
cd media-toolkit
./run.sh
```

On first run, the script creates a virtual environment, installs dependencies, and checks for FFmpeg and a video player. After that it starts right away and only installs something if it is missing. Then you get the main menu:

| # | Option | Description |
|---|--------|-------------|
| 1 | Watch movies / series | Search by name → pick a source → watch or download with Arabic subtitles |
| 2 | Watch anime | Same, with every aired episode; also uses ani-cli |
| w | Watch a link | A video, or the playlist of a whole series, with Arabic subtitles |
| 3 | Download videos | Paste one link, a playlist or a list of links → MP4/MP3 (yt-dlp) |
| 4 | Convert PDF to text | Extract all text to a `.txt` file, with the pictures next to it |
| 5 | Convert PDF to dark | Create a dark-mode version of a PDF |
| 6 | Make scans searchable | Search and copy the text of a scanned PDF |
| 7 | Convert PDF to EPUB | A book for your phone or e-reader, with text that fits the screen |
| 8 | Subtitles for your video | Arabic subtitles for a video file, or a folder of episodes, that you already have |
| 9 | Subtitle look | Choose the size, letters and background once, for every video |
| 0 | Check-up | Try everything the toolkit needs, and fix what is broken |
| l | My list | Series you follow. This line tells you when a new episode is out |
| c | Continue | Go on with the last movie or episode, where you stopped it (shown once you have watched something) |
| h | Watched | Everything you watched, to go on with any of it |
| q | Quit | Exit |

### Start it from anywhere

Run this once:

```bash
./run.sh --install
```

Now `toolkit` works in any terminal, and it can go straight to something:

| Command | What it does |
|---------|--------------|
| `toolkit` | The menu |
| `toolkit book.pdf` | Choose what to do with that PDF |
| `toolkit ~/Books` | The same for a whole folder of PDFs |
| `toolkit film.mkv` | Arabic subtitles for that video, then play it |
| `toolkit "https://…"` | Download that video (keep the quotes; several links work too) |
| `toolkit c` or `toolkit 2` | Go straight to an option of the menu |
| `toolkit text book.pdf` | Convert without any questions, [for scripts](#for-scripts-and-other-programs) |
| `toolkit --check` | Find out what is broken, and fix it |
| `toolkit --update` | Get the newest version of the toolkit and of the programs it uses |

`toolkit --uninstall` removes the command again.

After any tool finishes, you’re asked **“Do something else? (y/n)”** so you can run another without restarting.

---

## What you need

| Requirement | Used for | How to get it |
|-------------|----------|----------------|
| **Python 3.10+** | Everything | `brew install python3` or your distro's package; macOS's built-in 3.9 is too old |
| **FFmpeg** | Video downloads, MP3, some streaming | Script can install it; or `brew install ffmpeg` / `sudo apt install ffmpeg` |
| **Video player** (mpv, VLC or IINA) | Watch movies, Watch anime | The toolkit offers to install one; or see below |
| **aria2** | Downloading anime | The toolkit offers to install it; or `brew install aria2` / `sudo apt install aria2` |
| **mov-cli** | Movies / series from your own sources | Installed by `run.sh` |
| **ani-cli** | One of the anime sources | Optional (see [Installing ani-cli](#installing-ani-cli)) |

You do **not** need to use `pip` or know Python; `./run.sh` handles the environment.

---

## Installing ani-cli (for Watch anime)

ani-cli is a separate program and one of the sources for option **2) Watch anime**.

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

**mpv** plays every source. ani-cli also works with **IINA**, but not with VLC, which most of its sites refuse. VLC can play your own files.

- **macOS:** `brew install mpv`
- **Ubuntu/Debian:** `sudo apt install mpv`
- **Fedora:** `sudo dnf install mpv`

If none is found, the toolkit offers to install one for you.

---

## Usage

### 1) Movies / series and 2) Anime

1. Type a name, in English or Arabic, and pick the title. Every aired episode is listed, or only “Episodes 1–16” if nobody has written down their names.
2. Choose to **watch**, **download**, **save only the Arabic subtitles** (for a video you already have), or **search in the browser**. Ranges such as `1-3` work for downloads and subtitles.
3. Pick a source. They are all searched at once:

| Source | What it has |
|--------|-------------|
| **This computer** | Matching files in `Movies`, `Videos` and `Downloads` |
| **YouTube** | Full-length films and episodes (✓ = verified channel). The channels of Korean broadcasters, such as KBS WORLD TV and [SBS World](https://www.youtube.com/channel/UCC9Z3xWtHUFNu8sZXf67skw), are searched as well. Episodes uploaded in several parts play and download as one video |
| **Internet Archive** | Public feature films and classic series |
| **Official services** | Netflix, Viki, Shahid… that have it in your country, opened in the browser. The free ones come first |
| **Viu** | Korean, Turkish and other Asian series with Arabic subtitles, in the [countries of Viu](https://www.viu.com/llms.txt). Opened in the browser at episode 1 |
| **ani-cli** | Anime (if it lists several results, pick the matching one). If it finds nothing because it is old, the toolkit offers to update it |
| **mov-cli** | Only shown once you add a [source plugin](https://github.com/mov-cli/mov-cli/wiki#plugins), for example for your own Jellyfin or Plex server |

The search also uses the original and the Arabic name of a title (`Çukur 2. Bölüm`, `مسلسل الحفرة الحلقة 2`), because channels rarely use the English one. Videos without ✓ were uploaded by anyone, so only the ones that are as long as the episode really is (its subtitles tell) are listed. That leaves out reactions, recaps and other shows with the same name. Dubs in other languages are left out too, except Arabic ones.

Your country is asked once and kept in `~/.config/media-toolkit/settings.json`.

### Your own links

If you already have a link, choose **w) Watch a link** in the main menu, or **l) I have my own link** below the sources. Any page yt-dlp supports works.

The best thing to paste is the **playlist of a whole series**: the toolkit finds the episode in it, and remembers it, so from then on every episode shows up as “Your list”. You paste it once per season. The lists are kept in `~/.config/media-toolkit/links.json`.

### Picture quality

Below the sources, **v) Picture quality** lets you choose 1080p, 720p or 480p. It is remembered until you change it, and counts for everything that plays in mpv from a website. A smaller picture needs much less internet (720p about half of 1080p), and is a little lighter for the computer. ani-cli asks for the quality itself, and websites in the browser have their own setting.

### Arabic subtitles

They load by themselves, using the first of these that exists:

1. Arabic subtitles made by people (from the video itself or from OpenSubtitles).
2. English subtitles **translated into Arabic on your computer**. The first time, this downloads a translator of about 130 MB. It works without any limit, and these subtitles start with “ترجمة آلية”.
3. Arabic captions generated by the video site.

Only the episode you play is looked up, and everything is kept in `~/.cache/media-toolkit`, so the free subtitle service's limits are hard to reach. In mpv, `j` switches between versions and `z` / `Shift+z` shifts the timing.

Subtitles are often made for another edition and come seconds too early or too late. For YouTube videos in mpv, your own files and downloads, the toolkit **listens to the sound** while the video already plays, picks the version that belongs to it and moves it to fit. That takes about ten seconds, and only the first time. If it can't tell, nothing is changed.

### My list and new episodes

After you pick a series or an anime, choose **5) Put it on my list**. The menu then tells you when a new episode is out, and whether it has Arabic subtitles yet:

```
l) My list      Frieren: episode 5 is new, Arabic subtitles ready
```

Choose **l** to watch it, to see when the next episodes come, or to add and remove series. Anime that hasn't started yet can be added too. The toolkit looks for news when you open the menu, at most every three hours.

### Skipping the songs of anime

The opening and ending songs are skipped by themselves, in mpv and IINA, from every source. Press `k` right after to go back and hear the song. In a first episode the names often run over the story, so there you get “k = skip the opening” instead.

To be asked every time, or to never skip, choose **6) Skip the opening and ending songs** after picking an anime. The times come from [AniSkip](https://aniskip.com), where people collect them, so some episodes don't have any.

### 3) Download videos

1. Choose **3) Download videos**.
2. Choose **single video**, **playlist** (with optional limit) or **several links**.
3. Paste the **URL** (YouTube, Vimeo, etc.). For several, paste one per line, or give a text file with the links; if one fails, the others still download.
4. Choose **MP4** or **MP3**, the quality for a playlist or list, and the **save folder** (default: `~/Downloads`).
5. For a single video, pick the quality (1 = best); then the download runs.

### PDFs: one file or a whole folder

Options 4 to 7 accept a **PDF** or a **folder of PDFs** (type it, or drag it into the terminal). For a folder you answer the questions once. Files that were already converted are skipped, so you can stop with Ctrl+C and go on later, and one damaged file doesn't stop the others.

If there are more PDFs **in its subfolders**, the toolkit asks whether to convert those too. Each result is saved next to its PDF. If you choose another folder, it gets the same subfolders, so files with the same name don't get mixed up.

### 4) Convert PDF to text

1. Choose **4) Convert PDF to text**.
2. Enter the **PDF path** and where to save the `.txt` file (or press Enter to use the same folder as the PDF). An existing file is never replaced without asking, and a locked PDF asks for its password.
3. If the PDF is a **scanned book**, choose its language (Arabic, English or French). The pages are read on your computer with [Tesseract](https://github.com/tesseract-ocr/tesseract), about 1–2 seconds per page. Ctrl+C stops and keeps what was read.

**Pictures** are saved in a folder next to the `.txt` file, and the text says where each one belongs: `[Picture: book_pictures/page 8.png]`. That includes drawn diagrams, and scanned pages you chose not to read. Small icons, page backgrounds, and boxes or tables around text are left out (their words are in the text).

**Links** get their address right after the words: `take bash (https://www.gnu.org/…) as a reference`. A linked picture gets a line of its own: `[Link: https://…]`. An address that the page already prints is not repeated, and links that only jump to another page of the PDF are left out.

**Code, maps and terminal output** keep the spaces at the start of their lines. This goes by the typewriter font they are printed in; normal text is not indented.

Arabic text is saved in the right reading order, with normal letters that you can search for. Limits: text recognition makes some mistakes, and Arabic scans with several columns can come out with the columns mixed.

### 5) Convert PDF to dark mode

1. Choose **5) Convert PDF to dark**.
2. Enter the **PDF path** and the **output path** (or Enter for default `*_dark.pdf` next to the original).
3. Your browser opens with a page of **your PDF in four looks**: dark gray, black, warm and night blue. **Click the one you like** and the whole PDF gets it. (You can also type its number in the terminal.)

Text stays sharp and searchable, photos keep their colours, and scanned pages lose their yellow paper. The page with the pictures is served by your own computer; your PDF is not uploaded anywhere.

### 6) Make scans searchable

1. Choose **6) Make scans searchable**, enter the PDF and choose its language.
2. Say yes to **“Make the pages dark too?”** if you want both at once.

The new `*_searchable.pdf` looks exactly like the original, with invisible text over the words in the pictures, so searching, selecting and copying work, also in Arabic.

### 7) Convert PDF to EPUB

Choose **7) Convert PDF to EPUB** and enter the PDF. The new `.epub` opens in Apple Books, Google Play Books, Kindle (with “Send to Kindle”) and other readers, where you can change the size of the text.

- Lines become paragraphs again, and page numbers and running titles are left out.
- The chapters come from the PDF's own table of contents, or from its biggest headings.
- Photos, diagrams and tables with lines are kept as pictures, and programs keep their layout.
- Arabic books open from right to left. Scanned books are read first, like in option 4 (their pictures are not kept).

A PDF doesn't say what is a heading or a paragraph, so this is recognised by size and position. Books and articles work well; magazines and brochures come out less tidy.

### For scripts and other programs

You never need this yourself: the menu does all of it. But a script can't answer questions, so each PDF tool also works in one line:

```bash
toolkit text book.pdf
toolkit text ~/Books --subfolders --to ~/Texts
toolkit text scan.pdf --language arabic
toolkit dark book.pdf --look black
toolkit searchable scan.pdf --language arabic
toolkit epub book.pdf
```

- `--to` is a folder, or a file name such as `notes.txt`. Without it, each result is saved next to its PDF.
- Results that are already there are kept, unless you add `--replace`.
- Scanned pages are only read if you give the `--language`: `arabic`, `english` or `french`. Otherwise the result says how many were not read.
- The looks are `dark-gray`, `black`, `warm` and `night-blue`.
- The exit code is 0 when it worked, 1 when something failed, 2 when the command is wrong, and 3 when there was nothing to convert.

`toolkit text --help` shows the options. A script can also send its answers to the normal menu, one per line.

### 8) Subtitles for your video

1. Choose **8) Subtitles for your video** and give a video, or a folder with episodes.
2. Confirm which film or series it is. It is guessed from the file name (once per series for a folder).

The subtitles are saved next to the video as `name.ar.srt`, where players find them by themselves. They come from the first of these that works:

1. Arabic subtitles that are already in the video.
2. Arabic subtitles made by people, **moved to fit your file**. Subtitles are often made for another release and are seconds off. The toolkit compares them with the English subtitles in your video, or with the sound, and leaves out those of another film.
3. English subtitles (in the video or found online), translated on your computer.

If the timing can't be checked, it says so. Subtitles stored as pictures (some Blu-ray and DVD copies) can't be translated.

### 9) Subtitle look

Choose **9) Subtitle look** and click the size, the letters and the background you like. The pictures are drawn by the real player, over a dark and a bright scene. From then on every video uses that look, in mpv, VLC and IINA. Choose 9 again to change it or to go back to the player's own look.

### 0) Check-up

Choose **0) Check-up**, or type `toolkit --check`, when something doesn't work. It tries everything for real in a few seconds: plays a test picture in mpv, finds an episode with ani-cli, opens a YouTube video, and asks for subtitles. For each problem it says what to do, and offers to do it for you.

---

## Project structure

| Item | Purpose |
|------|---------|
| **run.sh** | Single entry: sets up venv, deps, FFmpeg check; runs the toolkit. `--install` adds the command `toolkit`. |
| **check_setup.py** | Tells `run.sh` which packages are missing. |
| **check_up.py** | Tries everything, and offers to fix what is broken. |
| **main.py** | Main menu and “Do something else?” loop. |
| **movies.py**, **anime.py** | Movies & series (with mov-cli), anime (with ani-cli). |
| **continue_watching.py**, **history.py** | Continue where you stopped, and the list of what you watched (kept only on this computer). |
| **my_list.py**, **following.py** | The series you follow, and finding their new episodes. |
| **skip_songs.py**, **skip.lua** | Skip the opening and ending songs of anime. |
| **position.py**, **position.lua** | Ask the player where it was stopped. |
| **watch.py**, **picker.py** | The steps and menus both share. |
| **sources.py**, **viu.py** | Finds where a title can be watched. |
| **watch_link.py**, **my_links.py** | Watching your own links, and remembering the playlist of a series. |
| **parts.py** | Opens YouTube videos, and joins an episode that was uploaded in several parts. |
| **arabic_subs.py** | Title and episode lists, Arabic subtitles. |
| **video_subtitles.py**, **sync.py** | Arabic subtitles for your own files, and fitting their timing. |
| **fitting.py**, **fitting.lua** | Fits the subtitles to the sound while a video plays. |
| **choose_look.py**, **subtitle_look.py** | Choosing how subtitles look, and telling the players. |
| **translate.py** | Offline English → Arabic subtitle translation. |
| **players.py**, **player_shim.py** | Find players and start them with the subtitles. |
| **video_download.py** | Video/playlist download (yt-dlp). |
| **pdf_to_text.py** | PDF → text. |
| **figures.py** | Finds the photos and drawings in a PDF, for the text and EPUB tools. |
| **typewriter.py** | Puts back the spaces in code from a PDF. |
| **link_addresses.py** | Finds the addresses behind the links of a PDF. |
| **right_to_left.py** | Puts Arabic text from a PDF in reading order. |
| **scans.py** | Reads scanned pages with Tesseract. |
| **searchable_pdf.py**, **text_layer.py**, **invisible.ttf** | Scanned PDF → searchable PDF. The empty font comes from Tesseract (Apache 2.0). |
| **pdf_commands.py** | The PDF tools in one line and without questions, for scripts. |
| **pdf_files.py** | Shared by the PDF tools: choose files and folders, save the results. |
| **downloads.py** | One-time downloads (translator, scan languages). |
| **pdf_dark_mode.py** | PDF → dark mode. |
| **pdf_to_epub.py**, **epub.py** | PDF → EPUB. |
| **picture_menu.py** | The page where you click a picture to choose. |
| **settings.py** | Remembers small choices, such as the last look. |
| **ui.py** | Shared CLI helpers (prompts, sections). |
| **tools/** | Optional: put ani-cli here (see `tools/README.md`). |
| **tests/** | Offline tests: `venv/bin/python -m unittest discover tests`. GitHub runs them on Linux and Mac after every push. |
| **docs/** | The pictures on this page. |

---

## Troubleshooting

First try `toolkit --check` (or `./run.sh --check`): it finds most of these by itself.

| Issue | What to do |
|-------|------------|
| **“Python 3.10 or newer is required”** | `brew install python3` or your distro’s package. |
| **A title only shows official services, or nothing** | No free source has it. Use one of those services, paste the playlist of the series with **l**, or play your own file with the saved subtitles. |
| **Subtitles are out of sync** | In mpv, wait about ten seconds after the start: YouTube videos and files are fitted to the sound. Otherwise `j` for another version, `z` / `Shift+z` to shift the timing. In VLC: `g` / `h`. |
| **“ani-cli is not installed”** | Install ani-cli (see [Installing ani-cli](#installing-ani-cli)). |
| **“No video player found”** | Install mpv (see [Video player](#video-player-for-movies--anime)). |
| **“FFmpeg not found”** | Say yes when the script offers to install it, or install manually. |
| **An anime song isn't skipped** | Nobody has added the times of that episode yet, or your video is another version of it. |
| **Permission denied on run.sh** | Run `chmod +x run.sh`, then `./run.sh`. |
| **Downloads that used to work now fail**, **ani-cli says “No results found!”** | Sites change often. Get the newest versions with `./run.sh --update`. |
| **Unsupported URL / download fails** | Check the link in a browser; the site may not be supported or may be region-locked. |
| **PDF conversion error** | Ensure the path is correct and the file is a valid PDF. |
| **Sound but a plain blue picture (mpv)** | The graphics can't run a filter that mpv was told to use. The toolkit avoids this on Intel Macs. To fix mpv itself, remove `profile=gpu-hq` and the `ewa_…` lines from `~/.config/mpv/mpv.conf`. |

---

## License and disclaimer

This project is for personal use. Respect the terms of service and copyright of the sites and content you access. The developers are not responsible for how you use this toolkit.

The film in the recording is *Night of the Living Dead* (1968), the book is *Alice's Adventures in Wonderland* with a drawing by John Tenniel. Both are in the public domain.
