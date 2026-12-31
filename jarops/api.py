"""Read-only host API. GET only, token required."""

from __future__ import annotations

import hmac
import json
import os
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from jarops.model import load_host
from jarops.observe import (
    collect,
    configure,
    load_apply_status,
    load_nginx_logs,
    lookup_ip,
    page_incidents,
)

TOKEN_FILE = Path("/etc/jarops/api.token")
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9088
WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")


def client_token_paths(data_dir: Path | None = None) -> list[Path]:
    paths = []
    if data_dir is not None:
        paths.append(data_dir / ".jarops" / "api.token")
    paths.append(Path.home() / ".jarops" / "api.token")
    return paths


def load_token(path: Path | None = None) -> str:
    env = os.environ.get("JAROPS_API_TOKEN", "").strip()
    if env:
        return env
    token_path = path or TOKEN_FILE
    try:
        return token_path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def load_client_token(data_dir: Path | None = None) -> str:
    env = os.environ.get("JAROPS_API_TOKEN", "").strip()
    if env:
        return env
    for path in client_token_paths(data_dir):
        try:
            token = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if token:
            return token
    return ""


def ensure_server_token(path: Path = TOKEN_FILE) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    token = load_token(path)
    if token:
        return token
    token = secrets.token_urlsafe(32)
    path.write_text(token + "\n", encoding="utf-8")
    path.chmod(0o600)
    return token


def configure_from_data(data_dir: Path | None, demo: bool = False) -> None:
    server_ip = ""
    geo_set = ""
    if data_dir is not None:
        model = load_host(data_dir)
        server_ip = str(model["host"].get("serverIp") or "")
        geo_set = str((model["firewall"].get("geoDrop") or {}).get("setName") or "")
    configure(server_ip=server_ip, geo_set=geo_set, demo=demo)


class ApiHandler(BaseHTTPRequestHandler):
    token = ""

    def log_message(self, format: str, *args) -> None:
        return

    def _reject_write(self) -> None:
        self._send_json({"ok": False, "error": "read-only API"}, 405)

    def do_POST(self) -> None:
        self._reject_write()

    def do_PUT(self) -> None:
        self._reject_write()

    def do_PATCH(self) -> None:
        self._reject_write()

    def do_DELETE(self) -> None:
        self._reject_write()

    def do_GET(self) -> None:
        if not self._authorized():
            self._send_json({"ok": False, "error": "unauthorized"}, 401)
            return
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        if path == "/api/summary":
            self._send_json(collect())
            return
        if path == "/api/incidents":
            try:
                page = int((query.get("page") or ["1"])[0])
            except ValueError:
                page = 1
            self._send_json(
                page_incidents(
                    collect().get("incidents") or [],
                    (query.get("kind") or [""])[0],
                    (query.get("proto") or [""])[0],
                    (query.get("q") or [""])[0],
                    page,
                )
            )
            return
        if path == "/api/ip":
            addr = (query.get("addr") or [""])[0]
            self._send_json(lookup_ip(addr))
            return
        if path == "/api/nginx-logs":
            self._send_json(load_nginx_logs())
            return
        if path == "/api/apply-status":
            self._send_json(load_apply_status())
            return
        if path == "/api/containers":
            self._send_json(collect().get("containers") or {"available": False, "items": []})
            return
        if path == "/api/host":
            self._send_json(collect().get("host") or {"available": False})
            return
        self._send_json({"ok": False, "error": "not found"}, 404)

    def _authorized(self) -> bool:
        expected = self.token or ""
        if not expected:
            return False
        header = self.headers.get("Authorization", "")
        given = ""
        if header.lower().startswith("bearer "):
            given = header[7:].strip()
        if not given:
            given = (self.headers.get("X-Jarops-Token") or "").strip()
        if not given or len(given) != len(expected):
            return False
        return hmac.compare_digest(given, expected)

    def _send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Allow", "GET")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def serve(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, token: str = "") -> None:
    if not token:
        raise RuntimeError("API token is missing")
    ApiHandler.token = token
    server = ThreadingHTTPServer((host, port), ApiHandler)
    print(f"jarops API on http://{host}:{port}", flush=True)
    server.serve_forever()
