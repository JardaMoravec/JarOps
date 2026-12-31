"""Host API. GET for observation, POST for service control and package updates."""

from __future__ import annotations

import hmac
import json
import os
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from jarops.audit import log_event, read_events
from jarops.model import load_host
from jarops.observe import (
    collect,
    configure,
    load_apply_status,
    load_nginx_logs,
    lookup_ip,
    page_incidents,
)
from jarops.service import SERVICE_ACTIONS, ServiceControlError, control_service
from jarops.updates import UpdatesError, install_updates, list_updates

TOKEN_FILE = Path("/etc/jarops/api.token")
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9088
DEMO_RESTART_SERVICES = ["nginx", "nftables"]
SERVICE_PATHS = {action: f"/api/service/{action}" for action in SERVICE_ACTIONS}
RESTART_PATH = SERVICE_PATHS["restart"]
UPDATES_PATH = "/api/updates"
UPDATES_INSTALL_PATH = "/api/updates/install"
COMMANDS_PATH = "/api/commands"
POST_PATHS = tuple(SERVICE_PATHS.values()) + (UPDATES_INSTALL_PATH,)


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
    restart_services: list[str] = []
    if data_dir is not None:
        model = load_host(data_dir)
        server_ip = str(model["host"].get("serverIp") or "")
        geo_set = str((model["firewall"].get("geoDrop") or {}).get("setName") or "")
        restart_services = list(model["host"].get("restartServices") or [])
    elif demo:
        restart_services = list(DEMO_RESTART_SERVICES)
    configure(server_ip=server_ip, geo_set=geo_set, demo=demo)
    ApiHandler.restart_services = restart_services
    ApiHandler.demo = demo


def service_remote(
    base_url: str,
    action: str,
    name: str,
    data_dir: Path | None = None,
    timeout: int = 30,
) -> dict:
    verb = str(action or "").strip().lower()
    if verb not in SERVICE_PATHS:
        raise RuntimeError("invalid service action")
    return _api_request(
        base_url.rstrip("/") + SERVICE_PATHS[verb],
        data_dir=data_dir,
        timeout=timeout,
        method="POST",
        payload={"name": name},
    )


def restart_remote(base_url: str, name: str, data_dir: Path | None = None, timeout: int = 30) -> dict:
    return service_remote(base_url, "restart", name, data_dir=data_dir, timeout=timeout)


def updates_remote(
    base_url: str,
    data_dir: Path | None = None,
    timeout: int = 180,
    refresh: bool = True,
) -> dict:
    flag = "1" if refresh else "0"
    return _api_request(
        base_url.rstrip("/") + f"{UPDATES_PATH}?refresh={flag}",
        data_dir=data_dir,
        timeout=timeout,
        method="GET",
    )


def install_updates_remote(base_url: str, data_dir: Path | None = None, timeout: int = 600) -> dict:
    return _api_request(
        base_url.rstrip("/") + UPDATES_INSTALL_PATH,
        data_dir=data_dir,
        timeout=timeout,
        method="POST",
        payload={},
    )


def _api_request(
    url: str,
    data_dir: Path | None,
    timeout: int,
    method: str,
    payload: dict | None = None,
) -> dict:
    token = load_client_token(data_dir)
    if not token:
        raise RuntimeError(
            "API token missing. Set JAROPS_API_TOKEN or write .jarops/api.token"
        )
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {
        "Accept": "application/json",
        "User-Agent": "jarops",
        "Authorization": f"Bearer {token}",
    }
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = Request(url, data=body, headers=headers, method=method)
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(detail)
            message = parsed.get("error") or detail
        except json.JSONDecodeError:
            message = detail or f"HTTP {exc.code}"
        raise RuntimeError(f"{url} returned HTTP {exc.code}: {message}") from exc
    except URLError as exc:
        raise RuntimeError(f"{url} failed: {exc.reason}") from exc


class ApiHandler(BaseHTTPRequestHandler):
    token = ""
    restart_services: list[str] = []
    demo = False

    def log_message(self, format: str, *args) -> None:
        return

    def _reject_write(self) -> None:
        self._send_json({"ok": False, "error": "write not allowed"}, 405)

    def do_POST(self) -> None:
        if not self._authorized():
            self._send_json({"ok": False, "error": "unauthorized"}, 401)
            return
        parsed = urlparse(self.path)
        if parsed.path not in POST_PATHS:
            self._reject_write()
            return
        command = parsed.path
        target = ""
        try:
            if parsed.path in SERVICE_PATHS.values():
                payload = self._read_json()
                action = parsed.path.rsplit("/", 1)[-1]
                target = str(payload.get("name") or "")
                command = f"service {action}"
                result = control_service(
                    action,
                    target,
                    self.restart_services,
                    demo=self.demo,
                )
            else:
                self._read_json(required=False)
                command = "updates install"
                result = install_updates(demo=self.demo)
        except (ServiceControlError, UpdatesError) as exc:
            log_event(command, ok=False, source="api", target=target, detail=str(exc), demo=self.demo)
            self._send_json({"ok": False, "error": str(exc)}, exc.status)
            return
        except ValueError as exc:
            log_event(command, ok=False, source="api", target=target, detail=str(exc), demo=self.demo)
            self._send_json({"ok": False, "error": str(exc)}, 400)
            return
        log_event(command, ok=True, source="api", target=target, demo=self.demo)
        self._send_json(result)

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
        if path in POST_PATHS:
            self._send_json({"ok": False, "error": "use POST"}, 405)
            return
        if path == UPDATES_PATH:
            refresh = (query.get("refresh") or ["1"])[0] != "0"
            try:
                payload = list_updates(refresh=refresh, demo=self.demo)
            except UpdatesError as exc:
                if refresh:
                    log_event("updates check", ok=False, source="api", detail=str(exc), demo=self.demo)
                self._send_json({"ok": False, "error": str(exc)}, exc.status)
                return
            if refresh:
                log_event("updates check", ok=True, source="api", demo=self.demo)
            self._send_json(payload)
            return
        if path == COMMANDS_PATH:
            self._send_json(read_events(demo=self.demo))
            return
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

    def _read_json(self, required: bool = True) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError as exc:
            raise ValueError("invalid Content-Length") from exc
        if length <= 0:
            if required:
                raise ValueError("JSON body is required")
            return {}
        if length > 4096:
            raise ValueError("JSON body is too large")
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("invalid JSON body") from exc
        if not isinstance(payload, dict):
            raise ValueError("JSON body must be an object")
        return payload

    def _send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        path = urlparse(self.path).path
        allow = "POST" if path in POST_PATHS else "GET"
        self.send_header("Allow", allow)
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
