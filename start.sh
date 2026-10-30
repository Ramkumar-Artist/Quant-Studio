#!/usr/bin/env bash
# ---------------------------------------------------------------
#  Quant Studio - Linux / macOS launcher
#  Finds a suitable Python and runs launcher.py, which checks the
#  system, installs dependencies on the first run and opens the app.
#  Extra args are passed through  (e.g. ./start.sh --browser)
# ---------------------------------------------------------------
cd "$(dirname "$0")" || exit 1

# Already installed: use the app's own Python (works fully offline)
if [ -x ".venv/bin/python" ]; then
    exec .venv/bin/python launcher.py "$@"
fi

PY=""
for cand in python3.12 python3.13 python3.11 python3.10 python3 python; do
    if command -v "$cand" >/dev/null 2>&1 && \
       "$cand" -c 'import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,13) else 1)' 2>/dev/null; then
        PY="$cand"; break
    fi
done

if [ -z "$PY" ]; then
    echo "Python 3.10 - 3.13 was not found."
    if [ "$(uname)" = "Darwin" ]; then
        echo "Install it with:  brew install python@3.12   (or from https://www.python.org/downloads/)"
    else
        echo "Install it with:  sudo apt install python3.12 python3.12-venv   (or your distro's package manager)"
    fi
    exit 1
fi

exec "$PY" launcher.py "$@"
