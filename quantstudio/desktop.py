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
