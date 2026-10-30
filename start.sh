#!/usr/bin/env bash
# ---------------------------------------------------------------
#  Quant Studio - one-click launcher for Linux / macOS
#  First run: creates .venv and installs dependencies.
#  Extra args are passed to app.py  (e.g. ./start.sh --port 8000)
# ---------------------------------------------------------------
set -e
cd "$(dirname "$0")"

if [ ! -x ".venv/bin/python" ]; then
    echo "[setup] Creating virtual environment in .venv ..."
    python3 -m venv .venv
    source .venv/bin/activate
    python -m pip install --upgrade pip
    if command -v nvidia-smi >/dev/null 2>&1; then
        echo "[setup] NVIDIA GPU detected - installing CUDA build of PyTorch ..."
        pip install torch --index-url https://download.pytorch.org/whl/cu126
    elif [ "$(uname)" = "Darwin" ]; then
        pip install torch
    else
        echo "[setup] No NVIDIA GPU found - installing CPU build of PyTorch ..."
        pip install torch --index-url https://download.pytorch.org/whl/cpu
    fi
    pip install -r requirements.txt
else
    source .venv/bin/activate
fi

python app.py "$@"
