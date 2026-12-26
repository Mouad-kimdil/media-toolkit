#!/usr/bin/env bash
#
# Media & PDF Toolkit — One script to set up and run the toolkit.
# No Python or programming knowledge required. Works on macOS and Linux.
#
# Usage: ./run.sh            start the toolkit (installs only what is missing)
#        ./run.sh --update   also get the newest yt-dlp and mov-cli, if downloads stop working
#

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

UPDATE=""
case "${1:-}" in
    "") ;;
    --update) UPDATE="yes" ;;
    *) echo "  Usage: ./run.sh [--update]"; exit 1 ;;
esac

# ─── 1. Python (only looked for when the environment has to be created) ─────
python_ok() {
    "$1" -c 'import sys; sys.exit(sys.version_info < (3, 10))' &> /dev/null
}

find_python() {
    local cmd
    for cmd in python3.14 python3.13 python3.12 python3.11 python3.10 python3; do
        if command -v "$cmd" &> /dev/null && python_ok "$cmd"; then
            echo "$cmd"
            return
        fi
    done
}

# ─── 2. Virtual environment ─────────────────────────────────────────────────
VENV_DIR="$SCRIPT_DIR/venv"
VENV_PYTHON="$VENV_DIR/bin/python"
# Recreate an environment that no longer works: its Python was removed or is too old, its
# setup was interrupted, or the project folder was moved (its programs have the old path inside).
if [ -d "$VENV_DIR" ]; then
    PIP_PYTHON="$(grep -m1 -o '/.*/bin/python[0-9.]*' "$VENV_DIR/bin/pip" 2> /dev/null || true)"
    if ! python_ok "$VENV_PYTHON" || [ ! -x "$PIP_PYTHON" ]; then
        echo "  The environment no longer works. Recreating it…"
        rm -rf "$VENV_DIR"
    fi
fi
if [ ! -d "$VENV_DIR" ]; then
    PYTHON_CMD="$(find_python)"
    if [ -z "$PYTHON_CMD" ]; then
        echo "  Python 3.10 or newer is required (you have: $(python3 --version 2> /dev/null || echo none))."
        echo "    • macOS:   brew install python3"
        echo "    • Ubuntu:  sudo apt update && sudo apt install python3 python3-venv"
        echo "    • Fedora:  sudo dnf install python3"
        exit 1
    fi
    echo "  Setting things up (one time)…"
    "$PYTHON_CMD" -m venv "$VENV_DIR"
fi

# shellcheck source=/dev/null
source "$VENV_DIR/bin/activate"

# ─── 3. Dependencies ───────────────────────────────────────────────────────
# Use `python -m pip` (not bare `pip`) so a stale console-script shebang
# can never break installs.
PIP=("$VENV_PYTHON" -m pip install --quiet --disable-pip-version-check)
MISSING="$("$VENV_PYTHON" "$SCRIPT_DIR/check_setup.py")" || MISSING="packages"
if [ -n "$MISSING" ]; then
    echo "  Installing what is missing: ${MISSING}…"
    if "${PIP[@]}" -r "$SCRIPT_DIR/requirements.txt"; then
        echo "  Done."
    else
        echo "  That didn't work (no connection?). Some options may not work until the next start."
    fi
fi
if [ -n "$UPDATE" ]; then
    echo "  Updating yt-dlp and mov-cli…"
    if "${PIP[@]}" --upgrade "yt-dlp[default]" mov-cli; then
        echo "  Done."
    else
        echo "  The update didn't work (no connection?). Continuing with what is installed."
    fi
fi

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
fi

# ─── 5. Optional: video player (for Watch movies / Watch anime) ─────────────
PLAYER=""
for p in mpv vlc iina; do
    if command -v "$p" &> /dev/null; then
        PLAYER="$p"
        break
    fi
done
for app in VLC IINA; do
    [ -d "/Applications/$app.app" ] && PLAYER="$app"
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
# Use the venv interpreter explicitly so the toolkit always runs with its
# installed dependencies, regardless of which python created the venv.
"$VENV_PYTHON" "$SCRIPT_DIR/main.py"

deactivate 2>/dev/null || true
