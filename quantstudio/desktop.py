"""
Desktop-shell state shared between app.py and the API: which mode we run in,
the local URL, the native window (for folder dialogs) and the running server
(so the Settings page can move it to another IP / port).
"""

import threading
import time
import webbrowser

mode = "browser"      # "desktop" (native window) | "browser" | "server"
host = "127.0.0.1"
port = 7860
base_url = "http://127.0.0.1:7860"
online = True
window = None         # pywebview window when mode == "desktop"
start_server = None   # set by app.py: (host, port) -> (uvicorn.Server, thread)
server = None
quit_event = threading.Event()


def info():
    from .netconfig import lan_urls
    return {"mode": mode, "url": base_url, "host": host, "port": port, "online": online,
            "native_dialogs": window is not None, "lan_urls": lan_urls(host, port)}


def open_browser():
    webbrowser.open(base_url)


def pick_folder():
    """Native folder picker (desktop mode only). Returns a path or None."""
    if window is None:
        return None
    import webview
    folder_dialog = getattr(getattr(webview, "FileDialog", None), "FOLDER", None) or webview.FOLDER_DIALOG
    result = window.create_file_dialog(folder_dialog)
    if not result:
        return None
    return result[0] if isinstance(result, (list, tuple)) else result


def save_dialog(filename, file_types=()):
    """Native 'Save as' dialog (desktop mode only). Returns the chosen path or None."""
    if window is None:
        return None
    import webview
    save = getattr(getattr(webview, "FileDialog", None), "SAVE", None) or webview.SAVE_DIALOG
    result = window.create_file_dialog(save, save_filename=filename, file_types=tuple(file_types))
    if not result:
        return None
    return result[0] if isinstance(result, (list, tuple)) else result


def quit_app():
    """Close the window / stop the server shortly after the HTTP reply is sent."""
    def stop():
        time.sleep(0.6)
        if window is not None:
            window.destroy()
        if server is not None:
            server.should_exit = True
        quit_event.set()
    threading.Thread(target=stop, daemon=True).start()


def restart():
    """Start a fresh copy via launcher.py (installs new deps after an update), then quit."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    env = dict(os.environ, QS_WAIT_PID=str(os.getpid()))
    kwargs = {"cwd": str(root), "env": env}
    if os.name == "nt":
        has_console = sys.stdout is not None and getattr(sys.stdout, "isatty", lambda: False)()
        kwargs["creationflags"] = (subprocess.CREATE_NEW_CONSOLE if has_console else subprocess.CREATE_NO_WINDOW) \
            | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen([sys.executable, str(root / "launcher.py"), *sys.argv[1:]], **kwargs)
    quit_app()


def rebind(new_host, new_port):
    """
    Start listening on new_host:new_port, point the window there and stop the
    old server a moment later (so the HTTP response that asked for it gets out).
    """
    global server, host, port, base_url
    from .netconfig import browse_url

    if (new_host, new_port) == (host, port):
        return base_url
    new_server, _ = start_server(new_host, new_port)
    old = server
    server, host, port = new_server, new_host, new_port
    base_url = browse_url(new_host, new_port)

    def switch():
        time.sleep(1.0)
        if window is not None:
            window.load_url(base_url)
        time.sleep(1.0)
        if old is not None:
            old.should_exit = True

    threading.Thread(target=switch, daemon=True).start()
    return base_url
