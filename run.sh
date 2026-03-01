#!/usr/bin/env bash
#
# Media & PDF Toolkit — One script to set up and run the toolkit.
# No Python or programming knowledge required. Works on macOS and Linux.
#
# Usage: ./run.sh   (or: bash run.sh)
#

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo ""
echo "  Media & PDF Toolkit — Setup & Run"
echo "  ─────────────────────────────────"
echo ""

# ─── 1. Check Python 3 ───────────────────────────────────────────────────────
if ! command -v python3 &> /dev/null; then
    echo "  Python 3 is required but not installed."
    echo ""
    echo "  Install it:"
    echo "    • macOS:   Install Xcode Command Line Tools, or: brew install python3"
    echo "    • Ubuntu:  sudo apt update && sudo apt install python3 python3-venv"
    echo "    • Fedora:  sudo dnf install python3"
    echo ""
    exit 1
fi

PYTHON_CMD="python3"
for v in 3.12 3.11 3.10 3.9 3.8; do
    if command -v "python${v}" &> /dev/null; then
        PYTHON_CMD="python${v}"
        break
    fi
done

echo "  Using: $PYTHON_CMD"
echo ""

# ─── 2. Virtual environment ─────────────────────────────────────────────────
VENV_DIR="$SCRIPT_DIR/venv"
if [ ! -d "$VENV_DIR" ]; then
    echo "  Creating environment (one-time setup)…"
    "$PYTHON_CMD" -m venv "$VENV_DIR"
    echo "  Done."
    echo ""
fi

# shellcheck source=/dev/null
source "$VENV_DIR/bin/activate"

# ─── 3. Dependencies ───────────────────────────────────────────────────────
REQ_FILE="$SCRIPT_DIR/requirements.txt"
echo "  Installing/updating dependencies…"
pip install --quiet --upgrade pip
if [ -f "$REQ_FILE" ]; then
    pip install --quiet -r "$REQ_FILE"
else
    pip install --quiet --upgrade yt-dlp PyMuPDF
fi
# Optional: for "Watch movies" (user can skip if not needed)
pip install --quiet --upgrade mov-cli 2>/dev/null || true
echo "  Dependencies ready."
echo ""

# ─── 4. FFmpeg (for video/audio downloads and some streaming) ───────────────
install_ffmpeg() {
    case "$(uname -s)" in
        Linux*)
            if command -v apt-get &> /dev/null; then
                echo "  Installing FFmpeg (Ubuntu/Debian)…"
                sudo apt-get update -qq && sudo apt-get install -y ffmpeg
            elif command -v dnf &> /dev/null; then
                echo "  Installing FFmpeg (Fedora)…"
                sudo dnf install -y ffmpeg
            elif command -v yum &> /dev/null; then
                echo "  Installing FFmpeg (RHEL/CentOS)…"
                sudo yum install -y ffmpeg
            else
                echo "  Please install FFmpeg manually."
                return 1
            fi
            ;;
        Darwin*)
            if command -v brew &> /dev/null; then
                echo "  Installing FFmpeg (macOS)…"
                brew install ffmpeg
            else
                echo "  Install Homebrew from https://brew.sh then: brew install ffmpeg"
                return 1
            fi
            ;;
        *)
            echo "  Install FFmpeg manually for your system."
            return 1
            ;;
    esac
    return 0
}

if ! command -v ffmpeg &> /dev/null; then
    echo "  FFmpeg not found (needed for downloads and some streaming)."
    read -r -p "  Install FFmpeg now? [Y/n] " ans
    case "${ans:-y}" in
        [yY]|[yY][eE][sS]) install_ffmpeg || true ;;
        *) echo "  Skipped. Install later if needed." ;;
    esac
    echo ""
else
    echo "  FFmpeg found."
    echo ""
fi

# ─── 5. Optional: video player (for Watch movies / Watch anime) ─────────────
PLAYER=""
for p in mpv vlc iina; do
    if command -v "$p" &> /dev/null; then
        PLAYER="$p"
        break
    fi
done
if [ -z "$PLAYER" ]; then
    echo "  No video player found (mpv, vlc, or iina)."
    echo "  Install one to use 'Watch movies' or 'Watch anime':"
    echo "    macOS:   brew install mpv   OR   brew install --cask iina"
    echo "    Ubuntu: sudo apt install mpv"
    echo ""
fi

# ─── 6. Optional: ani-cli (for Watch anime) ─────────────────────────────────
ANI_CLI_DIR="$SCRIPT_DIR/tools/ani-cli"
if ! command -v ani-cli &> /dev/null && [ ! -f "$ANI_CLI_DIR/ani-cli" ]; then
    echo "  ani-cli not found. Optional: needed for 'Watch anime'."
    echo "  To install later: see README (Watch anime section)."
    echo ""
fi

# ─── 7. Run the toolkit ─────────────────────────────────────────────────────
echo "  Starting Media & PDF Toolkit…"
echo ""
"$PYTHON_CMD" "$SCRIPT_DIR/main.py"

deactivate 2>/dev/null || true
