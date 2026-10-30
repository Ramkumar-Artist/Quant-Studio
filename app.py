"""
Quant Studio - entry point.

    python app.py                 # starts on http://127.0.0.1:7860 and opens the browser
    python app.py --port 8000     # custom port
    python app.py --no-browser    # don't open a browser tab
"""

import argparse
import threading
import webbrowser


def main():
    parser = argparse.ArgumentParser(description="Quant Studio - AI model quantisation UI")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=7860)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    import uvicorn
    from quantstudio.server import app

    url = f"http://{args.host}:{args.port}"
    print(f"\n  Quant Studio running at {url}\n")
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()

    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
