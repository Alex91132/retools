#!/usr/bin/env bash
# RE Tools: start without the command line (Linux, macOS).
# Finds Python 3.10 or newer, creates a private environment .venv next to this
# file, installs the program there once and starts it in the default browser.
#   bash run.sh            start
#   bash run.sh --check    prepare the environment and show versions, do not start
#   RETOOLS_HEADLESS=1     start without opening the browser (on a remote server)
set -euo pipefail
cd "$(dirname "$0")"

if [ -n "${PYTHON:-}" ]; then
    PY=$PYTHON
else
    PY=
    for c in python3 python; do
        if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
            PY=$c
            break
        fi
    done
fi
if [ -z "$PY" ]; then
    echo "Python 3.10 or newer is not found. Install it (python3) and run again."
    exit 1
fi

if [ ! -x .venv/bin/python ]; then
    echo "Creating the environment..."
    if ! "$PY" -m venv .venv; then
        echo "Could not create the environment. On Ubuntu and Debian install the package python3-venv:"
        echo "    sudo apt install python3-venv"
        exit 1
    fi
fi
VPY=.venv/bin/python

# Install once; again only when pyproject.toml changes.
HASH=$(md5 -q pyproject.toml 2>/dev/null || md5sum pyproject.toml 2>/dev/null | cut -d' ' -f1 || true)
OLD=$(cat .venv/retools-installed.txt 2>/dev/null || true)
if [ -z "$OLD" ] || [ "$OLD" != "$HASH" ]; then
    echo "Installing the program. The first time it takes a few minutes..."
    "$VPY" -m pip install --quiet --upgrade pip
    "$VPY" -m pip install --progress-bar off -e ".[ui]"
    echo "$HASH" > .venv/retools-installed.txt
fi

"$VPY" -c "import retools, streamlit; print('retools', retools.__version__, '- Streamlit', streamlit.__version__)"
if [ "${1:-}" = "--check" ]; then
    exit 0
fi

# By default the program is reachable only from this computer. RETOOLS_HEADLESS=1
# is for a remote server: Streamlit defaults stay, the browser does not open.
# showEmailPrompt false: without it Streamlit stops at its first-run question
# "enter your email" and waits for a key, which looks like a hang.
EXTRA=(--server.address 127.0.0.1)
if [ -n "${RETOOLS_HEADLESS:-}" ]; then
    EXTRA=(--server.headless true)
fi
echo
echo "Starting RE Tools. Press Ctrl+C to stop the program."
"$VPY" -m streamlit run app.py --server.showEmailPrompt false --browser.gatherUsageStats false "${EXTRA[@]}"
