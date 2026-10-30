"""
Quant Studio - entry point.

    python app.py                 # desktop app in its own window (default)
    python app.py --browser       # open in the web browser instead
    python app.py --server        # just run the server (headless / remote use)
    python app.py --port 8000     # custom port (default: 7860, or the next free one)

Normally started by launcher.py (start.bat / start.sh / start.command), which
installs the dependencies first.
"""

import argparse
import os
import socket
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# Started without a console (Windows shortcut -> pythonw): send output to a log file
if sys.stdout is None or sys.stderr is None:
    (ROOT / "data").mkdir(exist_ok=True)
    _log = open(ROOT / "data" / "app.log", "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or _log
    sys.stderr = sys.stderr or _log


def free_port(host, preferred):
    for port in [preferred] + list(range(preferred + 1, preferred + 50)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex((host, port)) != 0:
                return port
    return preferred


def main():
    parser = argparse.ArgumentParser(description="Quant Studio - AI model quantisation app")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--browser", action="store_true", help="open in the web browser")
    group.add_argument("--server", action="store_true", help="server only, no window")
    group.add_argument("--no-browser", dest="server", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=7860)
    args = parser.parse_args()

    # ---- offline detection: must happen before huggingface_hub is imported
    sys.path.insert(0, str(ROOT / "quantstudio"))
    import sysspec
    # QS_OFFLINE=1 forces offline mode (air-gapped machines, or to test it)
    online = os.environ.get("QS_OFFLINE") != "1" and sysspec.internet_ok("huggingface.co", timeout=2.0)
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    if not online:
        # No network: never wait on Hugging Face - local models keep working
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"

    import uvicorn
    from quantstudio import desktop
    from quantstudio.server import app

    port = free_port(args.host, args.port)
    url = f"http://{args.host}:{port}"
    desktop.base_url, desktop.online = url, online

    server = uvicorn.Server(uvicorn.Config(app, host=args.host, port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)
    print(f"\n  Quant Studio running at {url}  ({'online' if online else 'OFFLINE mode'})\n", flush=True)

    if args.server:
        desktop.mode = "server"
        thread.join()
        return

    if not args.browser:
        try:
            import webview
            desktop.mode = "desktop"
            desktop.window = webview.create_window(
                "Quant Studio", url, width=1480, height=940, min_size=(1000, 640),
                background_color="#09090b", text_select=True)
            # WinForms needs a real .ico; GTK/Qt take a PNG (macOS uses the .app bundle icon)
            icon = ROOT / "assets" / ("icon.ico" if sys.platform == "win32" else "icon.png")
            webview.start(icon=str(icon))
            # Window closed -> shut the server down and exit
            server.should_exit = True
            thread.join(timeout=5)
            return
        except Exception as e:  # noqa: BLE001 - no GUI toolkit: fall back to the browser
            print(f"[desktop] Native window unavailable ({e}) - opening the web browser instead.", flush=True)
            desktop.window = None

    desktop.mode = "browser"
    desktop.open_browser()
    try:
        thread.join()
    except KeyboardInterrupt:
        server.should_exit = True


if __name__ == "__main__":
    main()
