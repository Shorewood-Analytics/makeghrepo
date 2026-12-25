"""Serve the packaged web assets and status API on a private Unix socket."""

import json
import os
import signal
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from socketserver import UnixStreamServer
from urllib.parse import urlsplit

from . import status

ASSETS = Path(__file__).parent / "assets"
if not ASSETS.is_dir():
    ASSETS = Path(__file__).resolve().parents[2]  # source checkout

ROUTES = {
    "/index.html": ("web/index.html", "text/html; charset=utf-8"),
    "/app.js": ("web/app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("web/style.css", "text/css; charset=utf-8"),
    "/app.wasm": ("web/app.wasm", "application/wasm"),
    "/openapi.json": ("openapi.json", "application/json"),
}


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def address_string(self) -> str:
        return "unix"

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/api/status":
            content, mime = json.dumps(status()).encode(), "application/json"
        else:
            route = "/index.html" if path in ("/", "/app") else path.removeprefix("/web")
            if route not in ROUTES:
                self.send_error(404)
                return
            file, mime = ROUTES[route]
            content = (ASSETS / file).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


def serve(path: Path) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    old_mask = os.umask(0o077)
    try:
        server = UnixStreamServer(str(path), Handler)
    finally:
        os.umask(old_mask)
    with server:
        socket = path.lstat()
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            if path.exists() and os.path.samestat(path.lstat(), socket):
                path.unlink()
