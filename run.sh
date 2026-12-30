#!/usr/bin/env bash
#
# Media & PDF Toolkit — One script to set up and run the toolkit.
# No Python or programming knowledge required. Works on macOS and Linux.
#
# Usage: ./run.sh              start the toolkit (installs only what is missing)
#        ./run.sh book.pdf     go straight to a file, a folder or a link
#        ./run.sh text book.pdf   convert without questions, for scripts (also dark, searchable, epub)
#        ./run.sh --update     get the newest toolkit, yt-dlp, mov-cli and ani-cli
#        ./run.sh --check      find out what is broken, and fix it
#        ./run.sh --install    add the command "toolkit", which does all this from any folder
#        ./run.sh --uninstall  remove that command
#

set -e

export TOOLKIT_FROM="$PWD"  # file names in the arguments start from here
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# ─── The command "toolkit" ──────────────────────────────────────────────────
MARK="# Starts the Media & PDF Toolkit"
COMMAND_FOLDERS=(/usr/local/bin /opt/homebrew/bin "$HOME/.local/bin")

installed_command() {  # the path of our command, if it exists
    local folder
    for folder in "${COMMAND_FOLDERS[@]}"; do
        if grep -qs "^$MARK" "$folder/toolkit"; then
            echo "$folder/toolkit"
            return
        fi
    done
}

install_command() {
    local target other folder
    target="$(installed_command)"
    other="$(command -v toolkit || true)"
    if [ -n "$other" ] && [ "$other" != "$target" ]; then
        echo "  Another program called toolkit already exists: $other"
        echo "  Nothing was changed."
        return 1
    fi
    if [ -z "$target" ]; then
        for folder in "${COMMAND_FOLDERS[@]}"; do
            [ "$folder" = "$HOME/.local/bin" ] && mkdir -p "$folder"
            if [ -w "$folder" ] && [ ! -e "$folder/toolkit" ]; then
                target="$folder/toolkit"
                break
            fi
        done
    fi
    if [ -z "$target" ]; then
        echo "  No folder for the command could be written to."
        return 1
    fi
    {
        echo '#!/bin/sh'
        echo "$MARK"
        printf 'script=%q\n' "$SCRIPT_DIR/run.sh"
        echo '[ -f "$script" ] || { echo "  The toolkit was moved. Run ./run.sh --install in its new folder."; exit 1; }'
        echo 'exec bash "$script" "$@"'
    } > "$target"
    chmod +x "$target"
    echo "  Done. Type toolkit in any terminal, or for example: toolkit book.pdf"
    echo "  (The command is $target. To remove it: toolkit --uninstall)"
    case ":$PATH:" in
        *":$(dirname "$target"):"*) ;;
        *) echo "  First add this line to ~/.zshrc or ~/.bashrc and open a new terminal:"
           echo "    export PATH=\"$(dirname "$target"):\$PATH\"" ;;
    esac
}

uninstall_command() {
    local target
    target="$(installed_command)"
    if [ -z "$target" ]; then
        echo "  The command toolkit is not installed."
        return
    fi
    rm "$target"
    echo "  Removed $target. The toolkit itself is still in $SCRIPT_DIR."
}

# ─── The newest version of the toolkit itself ───────────────────────────────
update_toolkit() {
    local old
    if [ ! -e .git ] || ! git rev-parse --quiet --verify '@{upstream}' &> /dev/null; then
        echo "  This copy of the toolkit can't update itself. The newest one is at"
        echo "  https://github.com/Mouad-kimdil/media-toolkit"
        return
    fi
    echo "  Updating the toolkit…"
    old="$(git rev-parse HEAD)"
    if ! git pull --quiet --ff-only; then
        echo "  That didn't work (the reason is above). The toolkit stays as it is."
    elif [ "$old" = "$(git rev-parse HEAD)" ]; then
        echo "  It is already the newest version."
    else
        echo "  Done. What is new:"
        git --no-pager log --no-merges --max-count=15 --format='    • %s' "$old..HEAD"
        cd "$TOOLKIT_FROM"
        TOOLKIT_UPDATED="yes" exec bash "$SCRIPT_DIR/run.sh" --update "$@"  # this file may have changed too
    fi
}

UPDATE=""
case "${1:-}" in
    --update) UPDATE="yes"; shift; [ -n "${TOOLKIT_UPDATED:-}" ] || update_toolkit "$@" ;;
    --check) shift $#; set -- 0 ;;
    --install) install_command; exit ;;
    --uninstall) uninstall_command; exit ;;
    -*) echo "  Usage: ./run.sh [file, folder or link]"
        echo "         ./run.sh text | dark | searchable | epub  PDF or folder  (no questions; --help shows more)"
        echo "         ./run.sh --update | --check | --install | --uninstall"
        exit 1 ;;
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
    unset TOOLKIT_UPDATED
    echo "  Updating yt-dlp and mov-cli…"
    if "${PIP[@]}" --upgrade "yt-dlp[default]" mov-cli; then
        echo "  Done."
    else
        echo "  The update didn't work (no connection?). Continuing with what is installed."
    fi
fi

if [ -n "$UPDATE" ] && command -v ani-cli &> /dev/null; then
    echo "  Updating ani-cli…"
    if ani-cli -U > /dev/null; then
        echo "  Done."
    else
        echo "  That didn't work. If it came from a package manager, update it there."
    fi
fi

case "${1:-}" in
    text | dark | searchable | epub)  # for scripts: these need nothing of what follows, so ask nothing
        "$VENV_PYTHON" "$SCRIPT_DIR/main.py" "$@"
        exit ;;
esac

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
"$VENV_PYTHON" "$SCRIPT_DIR/main.py" "$@"

deactivate 2>/dev/null || true
