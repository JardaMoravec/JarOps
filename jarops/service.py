"""Start, stop or restart an allow-listed systemd service on the host."""

from __future__ import annotations

import os
import shutil
import subprocess

from jarops.model import SERVICE_NAME_RE, normalize_service_name
from jarops.observe import DEMO

SERVICE_ACTIONS = ("start", "stop", "restart")


class ServiceControlError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


ServiceRestartError = ServiceControlError


def control_service(
    action: str,
    name: str,
    allowed: list[str],
    demo: bool | None = None,
) -> dict:
    verb = str(action or "").strip().lower()
    if verb not in SERVICE_ACTIONS:
        raise ServiceControlError("invalid service action", 400)
    service = normalize_service_name(name)
    if not SERVICE_NAME_RE.fullmatch(service):
        raise ServiceControlError("invalid service name", 400)
    allowed_names = [normalize_service_name(item) for item in allowed]
    if service not in allowed_names:
        raise ServiceControlError("service is not allowed", 403)

    use_demo = DEMO if demo is None else demo
    if use_demo:
        return {
            "ok": True,
            "service": service,
            "action": verb,
            "source": "demo",
        }

    if os.name == "nt":
        raise ServiceControlError("service control runs on the Linux server, not on Windows", 500)
    if shutil.which("systemctl") is None:
        raise ServiceControlError("systemctl is not available", 500)

    proc = subprocess.run(
        ["systemctl", verb, f"{service}.service"],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or f"systemctl {verb} failed").strip()
        raise ServiceControlError(detail, 500)
    return {
        "ok": True,
        "service": service,
        "action": verb,
        "source": "host",
    }


def restart_service(name: str, allowed: list[str], demo: bool | None = None) -> dict:
    return control_service("restart", name, allowed, demo=demo)
