"""Turn API connection failures into short messages with advice."""

from __future__ import annotations

import json
import socket
import ssl
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit

TOKEN_HINT = "Copy /etc/jarops/api.token from the server to .jarops/api.token in the data repository."
MISSING_TOKEN = f"API token is missing.\n{TOKEN_HINT}"
NETWORK_ERRORS = (OSError, HTTPException, ValueError)


def _api_message(exc: HTTPError) -> str:
    """Return the error sent by the jarops API, ignoring HTML pages from nginx."""
    try:
        payload = json.loads(exc.read(65536).decode("utf-8", errors="replace"))
    except (OSError, ValueError, HTTPException, AttributeError, KeyError):
        return ""
    return str(payload.get("error") or "") if isinstance(payload, dict) else ""


def _http_error(exc: HTTPError, host: str, path: str) -> str:
    code = exc.code
    message = _api_message(exc)
    tag = f"(HTTP {code})"
    if code == 401:
        return f"{host} rejected the API token {tag}.\n{TOKEN_HINT}"
    if code == 403:
        if message:
            return f"{host} refused the request: {message} {tag}.\nAllowed services are listed in host.restartServices in config/host.yaml."
        return f"Access to {host} is denied {tag}.\nConnect from an allowed network or add your address to host.adminAllow."
    if code in (502, 503):
        return f"The jarops API on {host} is not responding {tag}.\nCheck it on the server: sudo systemctl status jarops-api"
    if code == 504:
        return f"{host} took too long to answer {tag}.\nThe operation may still be running on the server."
    if code in (404, 405) and not message or message == "not found":
        return f"{host} does not offer {path} {tag}.\nCheck host.logsUrl and whether jarops on the server is up to date."
    if message:
        return f"{host} reported an error {tag}:\n{message}"
    return f"{host} returned an unexpected response for {path} {tag}."


def api_error(url: str, exc: Exception) -> RuntimeError:
    parts = urlsplit(url)
    host = parts.netloc or url
    if isinstance(exc, HTTPError):
        return RuntimeError(_http_error(exc, host, parts.path))
    if isinstance(exc, ValueError):
        return RuntimeError(f"{host} did not answer like a jarops API.\nCheck host.logsUrl in config/host.yaml.")
    reason = exc.reason if isinstance(exc, URLError) else exc
    if isinstance(reason, TimeoutError):
        return RuntimeError(f"{host} did not answer in time.\nCheck the connection and try again.")
    if isinstance(reason, socket.gaierror):
        return RuntimeError(f"Cannot find {host}.\nCheck your internet connection and host.logsUrl.")
    if isinstance(reason, ssl.SSLError):
        return RuntimeError(f"Secure connection to {host} failed: {getattr(reason, 'reason', None) or reason}\n"
                            "Check the certificate on the server.")
    return RuntimeError(f"Cannot connect to {host}: {reason}\nCheck that the server is running and reachable.")
