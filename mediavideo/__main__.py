import argparse
import os
import sys
import webbrowser

from .server import serve


def main():
    for s in (sys.stdout, sys.stderr):      # Nepali names must not stop a Windows console
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(prog="mediavideo")
    ap.add_argument("--port", type=int, default=int(os.environ.get("MEDIAVIDEO_PORT", 8765)))
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()

    def ready(url, app):
        print(f"\n  MediaVideo is running at  {url}\n  Keep this window open. Close it to stop MediaVideo.\n", flush=True)
        if not a.no_browser:
            webbrowser.open(url)
    sys.stdout.flush()
    code = serve(a.port, ready)
    os._exit(code)


main()
