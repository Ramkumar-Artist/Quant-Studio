#!/usr/bin/env bash
# ---------------------------------------------------------------
#  Quant Studio - Linux / macOS launcher
#  Uses the app's own portable Python in runtime/python - nothing
#  needs to be installed on the machine. First run downloads it
#  (or takes it from wheelhouse/ for offline installs), checks the
#  SHA-256 from runtime.lock, then launcher.py installs dependencies.
#
#    ./start.sh                 open the app
#    ./start.sh --browser       open in the web browser
#    ./start.sh --reset-python  delete runtime/ and set up again
# ---------------------------------------------------------------
set -e
cd "$(dirname "$0")"

if [ "$1" = "--reset-python" ]; then
    echo "[setup] Removing runtime/ ..."
    rm -rf runtime
    shift
fi

PY="runtime/python/bin/python3"

lock() { grep -E "^$1=" runtime.lock | head -n1 | cut -d= -f2-; }

bootstrap() {
    case "$(uname -s)" in
        Linux)  os_tag="unknown-linux-gnu"; os_dir="linux" ;;
        Darwin) os_tag="apple-darwin";      os_dir="darwin" ;;
        *) echo "Unsupported OS: $(uname -s)"; exit 1 ;;
    esac
    machine="$(uname -m)"
    case "$machine" in
        x86_64|amd64)  arch="x86_64" ;;
        arm64|aarch64) arch="aarch64" ;;
        *) echo "Unsupported CPU architecture: $machine"; exit 1 ;;
    esac
    triple="$arch-$os_tag"
    expected="$(lock "$triple")"
    [ -n "$expected" ] || { echo "No portable Python listed for $triple in runtime.lock"; exit 1; }

    name="cpython-$(lock python)+$(lock release)-$triple-install_only.tar.gz"
    bundle="wheelhouse/$os_dir-$machine/python-runtime.tar.gz"
    mkdir -p runtime
    archive="runtime/$name"

    if [ -f "$bundle" ]; then
        echo "[setup] Using offline Python from $bundle"
        cp "$bundle" "$archive"
    else
        url="$(lock base_url)/$(lock release)/${name//+/%2B}"
        echo "[setup] Downloading portable Python $(lock python) ($triple, ~30 MB) ..."
        if command -v curl >/dev/null 2>&1; then curl -fL --progress-bar -o "$archive" "$url"
        elif command -v wget >/dev/null 2>&1; then wget -q --show-progress -O "$archive" "$url"
        else echo "Need curl or wget to download Python"; exit 1; fi
    fi

    if command -v sha256sum >/dev/null 2>&1; then actual="$(sha256sum "$archive" | cut -d' ' -f1)"
    else actual="$(shasum -a 256 "$archive" | cut -d' ' -f1)"; fi
    if [ "$actual" != "$expected" ]; then
        rm -f "$archive"
        echo "Checksum mismatch for $name (expected $expected, got $actual) - download refused."
        exit 1
    fi
    echo "[setup] Checksum OK - extracting ..."
    rm -rf runtime/python
    tar -xzf "$archive" -C runtime
    rm -f "$archive"
    [ -x "$PY" ] || { echo "Extraction failed: $PY missing"; exit 1; }
    echo "[setup] Portable Python ready in runtime/python"
}

[ -x "$PY" ] || bootstrap
exec "$PY" launcher.py "$@"
