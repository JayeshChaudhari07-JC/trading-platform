#!/usr/bin/env python3
"""Static preview server for the JAYU frontend.

Serves this directory with single-page-app fallback so deep links such as
/app/diagnostics work without the FastAPI backend. Development only: it has no
authentication and must not be used to serve production traffic.

    python frontend/dev_server.py --port 8000
"""
import argparse
import http.server
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def do_GET(self):
        if self.path.startswith("/api"):
            body = b'{"detail": "The API is not served by this static preview. Run the FastAPI app to use live data."}'
            self.send_response(503)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        path = self.translate_path(self.path)
        if not os.path.exists(path) or os.path.isdir(path):
            # SPA fallback: any non-asset path returns the shell.
            if not Path(path).suffix or self.path.startswith("/app") or self.path.startswith("/api"):
                self.path = "/index.html"
        return super().do_GET()

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.address_string(), fmt % args), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8000)))
    parser.add_argument("--host", default="0.0.0.0")
    args = parser.parse_args()
    server = http.server.ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"JAYU frontend preview on http://{args.host}:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
