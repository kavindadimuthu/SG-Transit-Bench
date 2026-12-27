"""Serve the explorer locally: python tools/serve.py  ->  http://127.0.0.1:8765/tool/"""
import functools
import http.server
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8765


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,
                      ".js": "text/javascript", ".bin": "application/octet-stream"}

    def end_headers(self):
        # the data and scripts change whenever the pipeline is re-run: always revalidate
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()


if __name__ == "__main__":
    h = functools.partial(Handler, directory=str(ROOT))
    with http.server.ThreadingHTTPServer(("127.0.0.1", PORT), h) as s:
        print(f"SG-Transit-Bench explorer: http://127.0.0.1:{PORT}/tool/", flush=True)
        s.serve_forever()
