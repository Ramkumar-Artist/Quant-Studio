"""
Desktop-shell state shared between app.py and the API: which mode we run in,
the local URL, and the native window (for folder dialogs).
"""

import webbrowser

mode = "browser"      # "desktop" (native window) | "browser" | "server"
base_url = "http://127.0.0.1:7860"
online = True
window = None         # pywebview window when mode == "desktop"


def info():
    return {"mode": mode, "url": base_url, "online": online, "native_dialogs": window is not None}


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
