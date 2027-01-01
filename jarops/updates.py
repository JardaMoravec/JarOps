"""List and install host package updates with apt."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

from jarops.observe import DEMO

UPGRADABLE_RE = re.compile(
    r"^(?P<name>\S+)/(?P<suite>\S+)\s+(?P<candidate>\S+)\s+(?P<arch>\S+)"
    r"(?:\s+\[upgradable from:\s+(?P<current>[^\]]+)\])?"
)
REBOOT_FILE = Path("/var/run/reboot-required")


class UpdatesError(Exception):
    def __init__(self, message: str, status: int = 500):
        super().__init__(message)
        self.status = status


def list_updates(refresh: bool = True, demo: bool | None = None) -> dict:
    use_demo = DEMO if demo is None else demo
    if use_demo:
        packages = [
            {
                "name": "nginx",
                "suite": "stable",
                "current": "1.22.1-8",
                "candidate": "1.22.1-9",
                "arch": "amd64",
            }
        ]
        return {
            "ok": True,
            "source": "demo",
            "refreshed": refresh,
            "count": len(packages),
            "rebootRequired": False,
            "packages": packages,
        }

    _require_linux_apt()
    if refresh:
        _run_apt(["apt-get", "update"], timeout=120)
    packages = _upgradable_packages()
    return {
        "ok": True,
        "source": "host",
        "refreshed": refresh,
        "count": len(packages),
        "rebootRequired": REBOOT_FILE.is_file(),
        "packages": packages,
    }


def install_updates(demo: bool | None = None) -> dict:
    pending = list_updates(refresh=True, demo=demo)
    use_demo = DEMO if demo is None else demo
    if use_demo:
        return {
            "ok": True,
            "source": "demo",
            "installed": pending["count"],
            "rebootRequired": False,
            "packages": pending["packages"],
        }

    _require_linux_apt()
    _run_apt(["apt-get", "upgrade", "-y"], timeout=600)
    remaining = _upgradable_packages()
    return {
        "ok": True,
        "source": "host",
        "installed": pending["count"] - len(remaining),
        "rebootRequired": REBOOT_FILE.is_file(),
        "packages": pending["packages"],
        "remaining": remaining,
    }


def _require_linux_apt() -> None:
    if os.name == "nt":
        raise UpdatesError("package updates run on the Linux server, not on Windows")
    if shutil.which("apt-get") is None:
        raise UpdatesError("apt-get is not available")


def _apt_env() -> dict[str, str]:
    env = os.environ.copy()
    env["DEBIAN_FRONTEND"] = "noninteractive"
    env["APT_LISTCHANGES_FRONTEND"] = "none"
    env["LC_ALL"] = "C"  # the parser expects the English "upgradable from"
    return env


def _run_apt(cmd: list[str], timeout: int) -> str:
    proc = subprocess.run(
        cmd,
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=_apt_env(),
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "apt-get failed").strip()
        raise UpdatesError(detail)
    return proc.stdout or ""


def _upgradable_packages() -> list[dict]:
    proc = subprocess.run(
        ["apt", "list", "--upgradable"],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
        env=_apt_env(),
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "apt list failed").strip()
        raise UpdatesError(detail)
    packages = []
    for line in (proc.stdout or "").splitlines():
        match = UPGRADABLE_RE.match(line.strip())
        if not match:
            continue
        packages.append(
            {
                "name": match.group("name"),
                "suite": match.group("suite"),
                "current": match.group("current") or "",
                "candidate": match.group("candidate"),
                "arch": match.group("arch"),
            }
        )
    return packages
