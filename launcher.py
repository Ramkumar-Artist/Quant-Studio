"""
Quant Studio launcher - checks the system, installs the right dependencies
once, then starts the desktop app. Standard library only.

The app runs on its own portable Python in runtime/python (put there by
start.bat / start.sh, pinned in runtime.lock) - no system Python, no .venv.

    start.bat | ./start.sh                  # check spec -> install if needed -> open app window
    ... --browser                           # open in the web browser instead of a window
    ... --reinstall                         # re-detect hardware, reinstall PyTorch + packages
    ... --build-offline-bundle              # save Python + every wheel to wheelhouse/ for offline installs
    ... --shortcut                          # (re)create the desktop / start-menu shortcut

First run (online): picks the PyTorch build that matches the hardware
(NVIDIA CUDA / AMD ROCm / Apple MPS / CPU), installs it into runtime/python
together with requirements.txt and records the result in
runtime/quantstudio-install.json.

Every later run: only reads that file - no pip, no internet. If a
wheelhouse/<os>-<arch>/ bundle exists the first install is done fully offline.
"""

import argparse
import datetime
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / "runtime"
MARKER = RUNTIME / "quantstudio-install.json"
WHEELHOUSE = ROOT / "wheelhouse"
LOG_FILE = ROOT / "data" / "launcher.log"
IS_WIN = platform.system() == "Windows"

sys.path.insert(0, str(ROOT / "quantstudio"))
import sysspec  # noqa: E402  (stdlib-only module, importable before installing anything)

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ------------------------------------------------------------------ utils
def log(msg=""):
    line = str(msg)
    if sys.stdout:
        print(line, flush=True)
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}  {line}\n")


def runtime_python(windowed=False):
    """The bundled portable Python (runtime/python)."""
    if IS_WIN:
        return RUNTIME / "python" / ("pythonw.exe" if windowed else "python.exe")
    return RUNTIME / "python" / "bin" / "python3"


def read_lock():
    lock = {}
    for line in (ROOT / "runtime.lock").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            lock[k.strip()] = v.strip()
    return lock


def ensure_runtime():
    """Make sure we run on the bundled Python; re-launch under it if needed."""
    py = runtime_python()
    if not py.exists():
        starter = "start.bat" if IS_WIN else "./start.sh"
        raise SystemExit(f"[setup] The portable Python is missing ({py}).\n"
                         f"        Start the app with {starter} - it sets up runtime/python first.")
    home = (RUNTIME / "python").resolve()
    if home not in Path(sys.executable).resolve().parents:
        # Started with some other Python: hand over to the bundled one
        windowed = IS_WIN and sys.stdout is None
        sys.exit(subprocess.call([str(runtime_python(windowed)), str(ROOT / "launcher.py"), *sys.argv[1:]]))


def run(cmd, quiet=False):
    """Run a command, streaming output to the console (and the log when windowless)."""
    log("$ " + " ".join(str(c) for c in cmd))
    if sys.stdout and not quiet:
        return subprocess.call([str(c) for c in cmd])
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        return subprocess.call([str(c) for c in cmd], stdout=f, stderr=subprocess.STDOUT,
                               creationflags=NO_WINDOW)


def pip(*args):
    return run([runtime_python(), "-m", "pip", *args, "--disable-pip-version-check"])


def req_hash():
    return hashlib.sha256((ROOT / "requirements.txt").read_bytes()).hexdigest()[:16]


def bundle_tag():
    # Matches the folder names start.bat / start.sh look for (the Python version is pinned)
    return f"{platform.system().lower()}-{platform.machine().lower()}"


def read_marker():
    try:
        return json.loads(MARKER.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def probe_torch():
    """Ask the runtime which torch it has and whether an accelerator works."""
    code = ("import json,torch;mps=getattr(torch.backends,'mps',None);"
            "print(json.dumps({'version':torch.__version__,'cuda':torch.cuda.is_available(),"
            "'mps':bool(mps and mps.is_available())}))")
    try:
        out = subprocess.run([str(runtime_python()), "-c", code], capture_output=True, text=True,
                             timeout=180, creationflags=NO_WINDOW)
        return json.loads(out.stdout.strip().splitlines()[-1])
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------ install
def ensure_pip():
    ok = subprocess.run([str(runtime_python()), "-m", "pip", "--version"], capture_output=True,
                        creationflags=NO_WINDOW).returncode == 0
    if not ok:
        log("[setup] Adding pip to the portable Python ...")
        if run([runtime_python(), "-m", "ensurepip", "--upgrade"]) != 0:
            raise SystemExit("[setup] Could not set up pip in runtime/python")


def install_torch_online(spec):
    for tag, index in sysspec.torch_candidates(spec):
        log(f"[setup] Trying PyTorch build: {tag}")
        args = ["install", "torch"] + (["--index-url", index] if index else [])
        if pip(*args) != 0:
            log(f"[setup] {tag} not available for this platform, trying next ...")
            continue
        info = probe_torch()
        if not info:
            continue
        wants_gpu = tag.startswith(("cu", "rocm"))
        if wants_gpu and not info["cuda"]:
            log(f"[setup] {tag} installed but the GPU is not usable with it - trying next ...")
            pip("uninstall", "-y", "torch")
            continue
        log(f"[setup] PyTorch {info['version']} OK (cuda={info['cuda']}, mps={info['mps']})")
        return tag, info
    raise SystemExit("[setup] Could not install any PyTorch build. Check your internet connection.")


def install(spec, online):
    ensure_pip()
    bundle = WHEELHOUSE / bundle_tag()
    if (bundle / "bundle.json").exists():
        meta = json.loads((bundle / "bundle.json").read_text(encoding="utf-8"))
        log(f"[setup] Installing OFFLINE from {bundle} (torch build {meta['torch_tag']})")
        local = ["--no-index", "--find-links", str(bundle)]
        if pip("install", *local, "torch") != 0 or pip("install", *local, "-r", ROOT / "requirements.txt") != 0:
            raise SystemExit("[setup] Offline install failed - the bundle is incomplete for this machine.")
        tag, info = meta["torch_tag"], probe_torch()
    else:
        if not online:
            raise SystemExit(
                "[setup] First-time setup needs internet once (about 3 GB of downloads).\n"
                f"        Or copy an offline bundle into {bundle} (see README: offline install).")
        pip("install", "--upgrade", "pip")
        tag, info = install_torch_online(spec)
        log("[setup] Installing app dependencies ...")
        if pip("install", "-r", ROOT / "requirements.txt") != 0:
            raise SystemExit("[setup] pip install -r requirements.txt failed - see the messages above.")

    marker = {
        "installed": datetime.datetime.now().isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "python_runtime": str(runtime_python()),
        "os": spec["os"], "arch": spec["arch"],
        "accelerator": spec["accelerator"],
        "torch_tag": tag,
        "torch_version": (info or {}).get("version"),
        "cuda_ok": (info or {}).get("cuda"),
        "mps_ok": (info or {}).get("mps"),
        "requirements_hash": req_hash(),
        "offline_bundle": (bundle / "bundle.json").exists(),
    }
    MARKER.write_text(json.dumps(marker, indent=2), encoding="utf-8")
    log("[setup] Installation complete - from now on the app starts fully offline.")
    return marker


def python_archive_info():
    """Name, URL and pinned SHA-256 of this machine's portable Python build."""
    lock = read_lock()
    arch = {"amd64": "x86_64", "x86_64": "x86_64", "arm64": "aarch64", "aarch64": "aarch64"}[platform.machine().lower()]
    os_tag = {"Windows": "pc-windows-msvc", "Linux": "unknown-linux-gnu", "Darwin": "apple-darwin"}[platform.system()]
    triple = f"{arch}-{os_tag}"
    name = f"cpython-{lock['python']}+{lock['release']}-{triple}-install_only.tar.gz"
    url = f"{lock['base_url']}/{lock['release']}/{name.replace('+', '%2B')}"
    return name, url, lock[triple]


def build_offline_bundle(marker):
    """Save the portable Python and every wheel for this platform into wheelhouse/<os>-<arch>/."""
    out = WHEELHOUSE / bundle_tag()
    out.mkdir(parents=True, exist_ok=True)
    name, url, sha = python_archive_info()
    target = out / "python-runtime.tar.gz"
    log(f"[bundle] Downloading portable Python {name}")
    urllib.request.urlretrieve(url, target)
    if hashlib.sha256(target.read_bytes()).hexdigest() != sha:
        target.unlink()
        raise SystemExit("[bundle] Python archive checksum mismatch - refusing to bundle it")
    tag = marker["torch_tag"]
    index = None if tag == "default" else sysspec.TORCH_INDEX.format(tag=tag)
    log(f"[bundle] Downloading wheels for {bundle_tag()} (torch {tag}) into {out}")
    if pip("download", "torch", "-d", out, *(["--index-url", index] if index else [])) != 0:
        raise SystemExit("[bundle] torch download failed")
    if pip("download", "-r", ROOT / "requirements.txt", "pip", "-d", out) != 0:
        raise SystemExit("[bundle] requirements download failed")
    (out / "bundle.json").write_text(json.dumps({"torch_tag": tag, "created": marker["installed"]}), encoding="utf-8")
    size = sum(p.stat().st_size for p in out.iterdir()) / 1e9
    log(f"[bundle] Done: {size:.1f} GB. Copy the project folder (with wheelhouse/, without runtime/) to an"
        f" offline {platform.system()} {platform.machine()} machine and run the start script - no internet needed.")


# ------------------------------------------------------------------ shortcuts
def create_shortcut():
    icon_png, icon_ico = ROOT / "assets" / "icon.png", ROOT / "assets" / "icon.ico"
    system = platform.system()
    try:
        if system == "Windows":
            desktop = Path(os.environ.get("USERPROFILE", Path.home())) / "Desktop"
            programs = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            for folder in (desktop, programs):
                if not folder.exists():
                    continue
                lnk = folder / "Quant Studio.lnk"
                ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{lnk}');"
                      f"$s.TargetPath='{runtime_python(windowed=True)}';$s.Arguments='\"{ROOT / 'launcher.py'}\"';"
                      f"$s.WorkingDirectory='{ROOT}';$s.IconLocation='{icon_ico}';"
                      "$s.Description='Quant Studio - AI model quantization';$s.Save()")
                subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True,
                               creationflags=NO_WINDOW)
                log(f"[shortcut] {lnk}")
        elif system == "Linux":
            entry = ("[Desktop Entry]\nType=Application\nName=Quant Studio\n"
                     "Comment=Quantize AI models and chat with them\n"
                     f'Exec="{runtime_python()}" "{ROOT / "launcher.py"}"\nPath={ROOT}\n'
                     f"Icon={icon_png}\nTerminal=false\nCategories=Development;Science;\n")
            apps = Path.home() / ".local" / "share" / "applications"
            apps.mkdir(parents=True, exist_ok=True)
            targets = [apps / "quantstudio.desktop"]
            if (Path.home() / "Desktop").exists():
                targets.append(Path.home() / "Desktop" / "quantstudio.desktop")
            for t in targets:
                t.write_text(entry, encoding="utf-8")
                t.chmod(0o755)
                log(f"[shortcut] {t}")
        elif system == "Darwin":
            app = Path.home() / "Applications" / "Quant Studio.app" / "Contents"
            (app / "MacOS").mkdir(parents=True, exist_ok=True)
            (app / "Resources").mkdir(parents=True, exist_ok=True)
            exe = app / "MacOS" / "QuantStudio"
            exe.write_text(f'#!/bin/bash\ncd "{ROOT}"\nexec "{runtime_python()}" "{ROOT / "launcher.py"}"\n')
            exe.chmod(0o755)
            shutil.copy(ROOT / "assets" / "icon.icns", app / "Resources" / "icon.icns")
            (app / "Info.plist").write_text(
                '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0"><dict>'
                "<key>CFBundleName</key><string>Quant Studio</string>"
                "<key>CFBundleExecutable</key><string>QuantStudio</string>"
                "<key>CFBundleIdentifier</key><string>com.quantstudio.app</string>"
                "<key>CFBundleIconFile</key><string>icon</string>"
                "<key>CFBundlePackageType</key><string>APPL</string></dict></plist>\n")
            log(f"[shortcut] {app.parent}")
    except Exception as e:  # noqa: BLE001 - a missing shortcut must not block the app
        log(f"[shortcut] skipped: {e}")


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser(description="Quant Studio launcher")
    ap.add_argument("--reinstall", action="store_true", help="re-detect hardware and reinstall packages")
    ap.add_argument("--reset-python", action="store_true", help=argparse.SUPPRESS)  # handled by the start scripts
    ap.add_argument("--build-offline-bundle", action="store_true")
    ap.add_argument("--shortcut", action="store_true", help="create desktop / start-menu shortcut")
    ap.add_argument("--no-shortcut", action="store_true")
    ap.add_argument("--setup-only", action="store_true", help="install but don't start the app")
    args, app_args = ap.parse_known_args()

    ensure_runtime()
    log("=" * 60)
    log(" Quant Studio - system check")
    log("=" * 60)
    spec = sysspec.detect(ROOT)
    for line in sysspec.summary_lines(spec):
        log(" " + line)
    for note in sysspec.recommend(spec)["notes"]:
        log(" * " + note)
    log(f" Python  : bundled {platform.python_version()} ({runtime_python().parent})")
    if (ROOT / ".venv").exists():
        log(" * The old .venv folder is no longer used - you can delete it to free disk space.")

    if args.reinstall and MARKER.exists():
        log("[setup] Reinstalling packages for this machine ...")
        pip("uninstall", "-y", "torch")
        MARKER.unlink()

    marker = read_marker()
    first_install = marker is None
    online = None
    if first_install:
        online = sysspec.internet_ok()
        log(f"[setup] First run - internet: {'yes' if online else 'NO'}")
        marker = install(spec, online)
    else:
        log(f"[setup] Installed: torch {marker.get('torch_version')} ({marker.get('torch_tag')}) "
            f"on {marker.get('installed')} - starting offline, no downloads.")
        if marker.get("requirements_hash") != req_hash():
            log("[setup] requirements.txt changed since install.")
            if sysspec.internet_ok():
                if pip("install", "-r", ROOT / "requirements.txt") == 0:
                    marker["requirements_hash"] = req_hash()
                    MARKER.write_text(json.dumps(marker, indent=2), encoding="utf-8")
            else:
                log("[setup] Offline - keeping the installed packages.")
        if marker.get("accelerator") != spec["accelerator"]:
            log(f"[setup] Hardware changed ({marker.get('accelerator')} -> {spec['accelerator']}). "
                "Run 'launcher.py --reinstall' once online to get the matching PyTorch build.")

    if args.build_offline_bundle:
        build_offline_bundle(marker)
        return 0
    if args.shortcut or (first_install and not args.no_shortcut):
        create_shortcut()
    if args.setup_only:
        return 0

    windowed = IS_WIN and sys.stdout is None          # started from the shortcut (pythonw)
    env = dict(os.environ, QS_LAUNCHER="1")
    log("[app] Starting Quant Studio ...")
    cmd = [str(runtime_python(windowed)), str(ROOT / "app.py"), *app_args]
    if windowed:
        return subprocess.call(cmd, env=env, cwd=ROOT, creationflags=NO_WINDOW)
    return subprocess.call(cmd, env=env, cwd=ROOT)


if __name__ == "__main__":
    sys.exit(main())
