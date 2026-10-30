"""
Quant Studio - entry point.

    python app.py                       # desktop app in its own window (default)
    python app.py --browser             # open in the web browser instead
    python app.py --server              # just run the server (headless / remote use)
    python app.py --host 0.0.0.0 --port 8080

IP / port: --host/--port  >  QS_HOST / QS_PORT  >  Settings page  >  127.0.0.1:7860.
A port you choose is used exactly (error if busy); the default moves to the
next free port.

Normally started by launcher.py (start.bat / start.sh / start.command), which
installs the dependencies first.
"""

import argparse
import os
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


def fail(msg):
    print(f"\n  ERROR: {msg}\n", file=sys.stderr, flush=True)
    sys.exit(2)


def main():
    parser = argparse.ArgumentParser(description="Quant Studio - AI model quantisation app")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--browser", action="store_true", help="open in the web browser")
    group.add_argument("--server", action="store_true", help="server only, no window")
    group.add_argument("--no-browser", dest="server", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--host", default=None, help="IP to listen on (e.g. 127.0.0.1 or 0.0.0.0)")
    parser.add_argument("--port", type=int, default=None, help="port to listen on")
    args = parser.parse_args()

    sys.path.insert(0, str(ROOT / "quantstudio"))
    import netconfig
    import sysspec

    # Restarted from the app (after an update): wait for the old copy to release the port
    wait_pid = os.environ.pop("QS_WAIT_PID", None)
    if wait_pid:
        import psutil
        for _ in range(100):
            if not psutil.pid_exists(int(wait_pid)):
                break
            time.sleep(0.2)

    # ---- where to listen
    try:
        host, port, strict, source = netconfig.resolve(args.host, args.port)
    except ValueError as e:
        fail(f"Invalid IP/port setting: {e}")
    if not netconfig.port_free(host, port):
        if strict:
            fail(f"Port {port} on {host} is already in use (set via {source}). "
                 "Close the program using it or choose another port in Settings / --port.")
        port = netconfig.next_free_port(host, port)

    # ---- offline detection: must happen before huggingface_hub is imported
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

    def start_server(h, p):
        srv = uvicorn.Server(uvicorn.Config(app, host=h, port=p, log_level="warning"))
        th = threading.Thread(target=srv.run, daemon=True)
        th.start()
        for _ in range(100):
            if srv.started:
                return srv, th
            if not th.is_alive():
                break
            time.sleep(0.1)
        raise RuntimeError(f"Could not start the server on {h}:{p}")

    try:
        desktop.server, _ = start_server(host, port)
    except RuntimeError as e:
        fail(str(e))
    desktop.start_server = start_server
    desktop.host, desktop.port, desktop.online = host, port, online
    desktop.base_url = netconfig.browse_url(host, port)

    print(f"\n  Quant Studio running at http://{host}:{port}  ({'online' if online else 'OFFLINE mode'})", flush=True)
    for url in netconfig.lan_urls(host, port):
        print(f"  Reachable on the network at {url}", flush=True)
    print(flush=True)

    if not args.server and not args.browser:
        try:
            import webview
            desktop.mode = "desktop"
            desktop.window = webview.create_window(
                "Quant Studio", desktop.base_url, width=1480, height=940, min_size=(1000, 640),
                background_color="#09090b", text_select=True)
            # WinForms needs a real .ico; GTK/Qt take a PNG (macOS uses the .app bundle icon)
            icon = ROOT / "assets" / ("icon.ico" if sys.platform == "win32" else "icon.png")
            webview.start(icon=str(icon))
            # Window closed -> shut the server down and exit
            desktop.server.should_exit = True
            time.sleep(0.5)
            return
        except Exception as e:  # noqa: BLE001 - no GUI toolkit: fall back to the browser
            print(f"[desktop] Native window unavailable ({e}) - opening the web browser instead.", flush=True)
            desktop.window = None

    if args.server:
        desktop.mode = "server"
    else:
        desktop.mode = "browser"
        desktop.open_browser()
    # The server can be moved to another IP/port from Settings, so wait on an
    # event instead of a particular server thread
    try:
        while not desktop.quit_event.wait(1.0):
            pass
    except KeyboardInterrupt:
        desktop.server.should_exit = True


if __name__ == "__main__":
    main()
