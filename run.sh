#!/usr/bin/env bash
# RE Tools: start without the command line (Linux, macOS).
# Everything is done by launch.py next to this file: it creates the environment .venv,
# installs the program there once and starts it in the default browser.
#   bash run.sh            start
#   bash run.sh --check    prepare the environment and show versions, do not start
#   RETOOLS_HEADLESS=1     server mode: listen on all interfaces, do not open the browser
#   PYTHON=python3.11      which Python 3.10 or newer to use; by default python3, then python
cd "$(dirname "$0")" || exit 1

if [ -n "${PYTHON:-}" ]; then
    PY=$PYTHON
else
    PY=
    for c in python3 python; do
        if command -v "$c" >/dev/null 2>&1; then
            PY=$c
            break
        fi
    done
fi
if [ -z "$PY" ]; then
    echo "Python 3.10 or newer is not found. Install it (python3) and run again."
    exit 1
fi
exec "$PY" launch.py "$@"
