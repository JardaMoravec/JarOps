"""List and install host package updates with apt."""

from __future__ import annotations

import os
import platform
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
UPGRADE_CMD = [
    "apt-get", "upgrade", "-y", "--with-new-pkgs",
    "-o", "Dpkg::Options::=--force-confdef", "-o", "Dpkg::Options::=--force-confold",
]
# 6.1.0-61-amd64, 6.12.38+deb13-amd64, 6.8.0-45-generic
KERNEL_RE = re.compile(r"^(?P<abi>\d[\d.]*(?:-\d+)?(?:\+[\w.]+?)?)-(?P<flavor>[a-z].*)$")
DPKG_INFO = Path("/var/lib/dpkg/info")
REBOOT_PACKAGES = ("libc6", "intel-microcode", "amd64-microcode")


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
        **_reboot_state(),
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
    _run_apt(UPGRADE_CMD, timeout=600)
    remaining = _upgradable_packages()
    return {
        "ok": True,
        "source": "host",
        "installed": pending["count"] - len(remaining),
        **_reboot_state(),
        "packages": pending["packages"],
        "remaining": remaining,
    }


def _reboot_state() -> dict:
    reasons = reboot_reasons()
    return {"rebootRequired": bool(reasons), "rebootReasons": reasons}


def reboot_reasons() -> list[str]:
    """Debian does not create /var/run/reboot-required by default, so check packages too."""
    reasons = []
    try:
        kernel = _newer_kernel(platform.release(), platform.version(), _installed_kernels())
    except (OSError, subprocess.TimeoutExpired):
        kernel = ""
    if kernel:
        reasons.append(f"kernel {kernel} is installed but not running")
    booted = _boot_time()
    if booted:
        for name in REBOOT_PACKAGES:
            lists = [DPKG_INFO / f"{name}.list", *DPKG_INFO.glob(f"{name}:*.list")]
            if any(path.is_file() and path.stat().st_mtime > booted for path in lists):
                reasons.append(f"{name} was updated after boot")
    if not reasons and REBOOT_FILE.is_file():
        reasons.append("the system requested a reboot")
    return reasons


def _boot_time() -> int:
    try:
        for line in Path("/proc/stat").read_text().splitlines():
            if line.startswith("btime "):
                return int(line.split()[1])
    except (OSError, ValueError):
        pass
    return 0


def _installed_kernels() -> dict[str, str]:
    proc = subprocess.run(
        ["dpkg-query", "-W", "-f=${db:Status-Abbrev}|${Package}|${Version}\\n", "linux-image-[0-9]*"],
        check=False, capture_output=True, text=True, timeout=30, env=_apt_env(),
    )
    kernels = {}
    for line in (proc.stdout or "").splitlines():
        parts = line.split("|")
        if len(parts) == 3 and parts[0][1:2] == "i" and not parts[1].endswith(("-dbg", "-unsigned")):
            kernels[parts[1].removeprefix("linux-image-")] = parts[2]
    return kernels


def _newer_kernel(release: str, version: str, kernels: dict[str, str]) -> str:
    running = KERNEL_RE.match(release)
    if not running:
        return ""
    same = {name: ver for name, ver in kernels.items()
            if (m := KERNEL_RE.match(name)) and m["flavor"] == running["flavor"]}
    if not same:
        return ""
    newest = ""
    for name in same:
        if not newest or _dpkg_newer(same[name], same[newest]):
            newest = name
    # Debian can ship a new kernel under the same release name.
    debian = re.search(r"\bDebian (\S+)", version)
    current = debian[1] if debian else kernels.get(release, "")
    if current:
        return f"{newest} ({same[newest]})" if _dpkg_newer(same[newest], current) else ""
    return newest if _dpkg_newer(KERNEL_RE.match(newest)["abi"], running["abi"]) else ""


def _dpkg_newer(left: str, right: str) -> bool:
    return subprocess.run(
        ["dpkg", "--compare-versions", left, "gt", right], check=False, capture_output=True, timeout=10,
    ).returncode == 0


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
