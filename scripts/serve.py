#!/usr/bin/env python3
"""
Lightweight Zero-Dependency Local Web Server for the Shem MiShmuel Interactive Sefer App.
Serves `web/` at `/` and `data/` at `/data/` with UTF-8 JSON MIME headers.
"""

from __future__ import annotations

import http.server
import socketserver
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"
DATA_DIR = ROOT / "data"
STATIC_ASSET_EXTS = {
    ".js",
    ".mjs",
    ".css",
    ".json",
    ".svg",
    ".ico",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".webmanifest",
    ".html",
    ".htm",
    ".txt",
    ".xml",
    ".map",
    ".woff",
    ".woff2",
}


class SeferRequestHandler(http.server.SimpleHTTPRequestHandler):
    def translate_path(self, path: str) -> str:
        clean = unquote(path.split("?", 1)[0].split("#", 1)[0])
        if clean == "/data" or clean.startswith("/data/"):
            rel = clean[len("/data") :].lstrip("/")
            target = (DATA_DIR / rel).resolve()
            if not target.is_relative_to(DATA_DIR.resolve()):
                return str((DATA_DIR / "__forbidden__").resolve())
            return str(target)
        rel = clean.lstrip("/") or "index.html"
        target = (WEB_DIR / rel).resolve()
        if not target.is_relative_to(WEB_DIR.resolve()):
            return str((WEB_DIR / "__forbidden__").resolve())
        if not target.exists() and Path(rel).suffix.lower() not in STATIC_ASSET_EXTS:
            return str((WEB_DIR / "index.html").resolve())
        return str(target)

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def guess_type(self, path: str) -> str:
        if path.endswith(".json"):
            return "application/json; charset=utf-8"
        if path.endswith(".webmanifest"):
            return "application/manifest+json; charset=utf-8"
        if path.endswith(".svg"):
            return "image/svg+xml"
        if path.endswith(".ico"):
            return "image/x-icon"
        if path.endswith(".png"):
            return "image/png"
        if path.endswith(".js"):
            return "application/javascript; charset=utf-8"
        if path.endswith(".css"):
            return "text/css; charset=utf-8"
        if path.endswith(".html"):
            return "text/html; charset=utf-8"
        return super().guess_type(path)


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", port), SeferRequestHandler) as httpd:
        print(f"Shem MiShmuel Web UI serving at http://localhost:{port}")
        sys.stdout.flush()
        httpd.serve_forever()


if __name__ == "__main__":
    main()
