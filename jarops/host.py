"""Prepare the Linux server after pip install and keep its services in sync."""

from __future__ import annotations

import json
import os
import platform
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

from jarops.audit import log_event
from jarops.model import load_host

DEFAULT_HOST_DIR = Path("/opt/jarops")
RUNNER_USER = "github-runner"
RUNNER_DIR = Path("/opt/actions-runner")
RUNNER_FALLBACK_VERSION = "2.339.1"
STATE_DIR = Path("/var/lib/jarops")
ETC_DIR = Path("/etc/jarops")
APPLY_WRAPPER = Path("/usr/local/sbin/jarops-apply")
SUDOERS_FILE = Path("/etc/sudoers.d/jarops")
API_UNIT = Path("/etc/systemd/system/jarops-api.service")
# The root wrapper updates jarops only from this fixed source.
JAROPS_SOURCE = "jarops @ git+https://github.com/JardaMoravec/JarOps.git@main"


def write_file(path: Path, text: str, mode: int = 0o644) -> None:
    """Replace a file atomically, so a running copy keeps its old content."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def host_data_dir() -> Path:
    """Return the folder that holds the applied config/, /opt/jarops by default."""
    try:
        stored = (ETC_DIR / "home").read_text(encoding="utf-8").strip()
    except OSError:
        stored = ""
    return Path(stored or DEFAULT_HOST_DIR)


def _remove_empty_legacy_data(host_dir: Path) -> None:
    """Drop the empty data/config/sites tree left by jarops 0.2.0."""
    legacy = host_dir / "data"
    for folder in (legacy / "config" / "sites", legacy / "config", legacy):
        try:
            folder.rmdir()
        except OSError:
            return


def render_apply_wrapper(python: str) -> str:
    py = shlex.quote(python)
    return f"""#!/bin/bash
# Written by jarops. The GitHub runner may run only this command with sudo.
set -euo pipefail
DATA_DIR=${{1:-}}
if [ -z "$DATA_DIR" ]; then
  echo "Usage: jarops-apply DATA_DIR" >&2
  exit 1
fi
DATA_DIR=$(cd "$DATA_DIR" && pwd)
cd /
FLAGS=(--quiet --upgrade --disable-pip-version-check)
HELP=$({py} -P -m pip install --help)
if [[ "$HELP" == *--break-system-packages* ]]; then
  FLAGS+=(--break-system-packages)
fi
{py} -P -m pip install "${{FLAGS[@]}}" {shlex.quote(JAROPS_SOURCE)}
exec {py} -P -m jarops apply --data "$DATA_DIR"
"""


def render_sudoers(user: str = RUNNER_USER) -> str:
    return f"{user} ALL=(root) NOPASSWD: /usr/local/sbin/jarops-apply\n"


def render_api_unit(python: str, data_dir: Path) -> str:
    return f"""[Unit]
Description=jarops host API
After=network.target nftables.service docker.service

[Service]
Type=simple
WorkingDirectory=/
ExecStart={python} -P -m jarops api serve --data {data_dir.as_posix()}
Restart=on-failure
RestartSec=2

[Install]
WantedBy=multi-user.target
"""


def _config_files(source: Path) -> list[Path]:
    config = source / "config"
    sites = config / "sites"
    for folder in (config, sites):
        if folder.is_symlink():
            raise RuntimeError(f"{folder} must not be a symlink")
    found = [config / "host.yaml", config / "firewall.yaml", *sorted(sites.glob("*.yaml"))]
    for path in found:
        if path.is_symlink() or not path.is_file():
            raise RuntimeError(f"{path} must be a regular file")
    return found


def store_host_data(source: Path, target: Path) -> Path:
    """Keep a root-owned copy of the applied config for the API and cron."""
    source = source.resolve()
    target.mkdir(parents=True, exist_ok=True)
    target = target.resolve()
    if source == target:
        return target
    if (target / ".git").exists():
        raise RuntimeError(f"{target} is a git checkout; jarops will not overwrite it")

    files = _config_files(source)
    staging = Path(tempfile.mkdtemp(dir=target, prefix=".config-"))
    old = staging.with_name(staging.name + "-old")
    current = target / "config"
    try:
        (staging / "sites").mkdir()
        for path in files:
            dest = staging / path.relative_to(source / "config")
            dest.write_bytes(path.read_bytes())
            dest.chmod(0o644)
        staging.chmod(0o755)
        (staging / "sites").chmod(0o755)
        if current.exists():
            current.rename(old)
        try:
            staging.rename(current)
        except OSError:
            if old.exists():
                old.rename(current)
            raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    shutil.rmtree(old, ignore_errors=True)
    _remove_empty_legacy_data(target)
    return target


def install_apply_wrapper() -> None:
    write_file(APPLY_WRAPPER, render_apply_wrapper(sys.executable), 0o755)


def ensure_api(data_dir: Path) -> dict:
    from jarops.api import TOKEN_FILE, ensure_server_token

    _ensure_state_dirs()
    ensure_server_token(TOKEN_FILE)
    write_file(API_UNIT, render_api_unit(sys.executable, data_dir))
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "enable", API_UNIT.name], check=True)
    subprocess.run(["systemctl", "restart", API_UNIT.name], check=True)
    return {"service": API_UNIT.name, "data": str(data_dir), "tokenFile": str(TOKEN_FILE)}


def _ensure_state_dirs() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    ETC_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(ETC_DIR, 0o700)


def resolve_runner_labels(labels: str, data_dir: Path) -> str:
    labels = (labels or "").strip()
    if labels:
        return labels
    if not (data_dir / "config" / "host.yaml").is_file():
        return ""
    return str(load_host(data_dir).get("host", {}).get("name") or "").strip()


def _runner_version() -> str:
    request = Request(
        "https://api.github.com/repos/actions/runner/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "jarops"},
    )
    try:
        with urlopen(request, timeout=20) as response:
            tag = str(json.load(response).get("tag_name", "")).lstrip("v")
    except (OSError, ValueError):
        return RUNNER_FALLBACK_VERSION
    return tag if re.fullmatch(r"\d+\.\d+\.\d+", tag) else RUNNER_FALLBACK_VERSION


def _runner_arch() -> str:
    machine = platform.machine().lower()
    arch = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}.get(machine)
    if not arch:
        raise RuntimeError(f"Unsupported runner architecture: {machine}")
    return arch


def _download_runner() -> None:
    version = _runner_version()
    url = (
        f"https://github.com/actions/runner/releases/download/v{version}/"
        f"actions-runner-linux-{_runner_arch()}-{version}.tar.gz"
    )
    print(f"Downloading GitHub runner {version}...", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "runner.tar.gz"
        with urlopen(url, timeout=120) as response, archive.open("wb") as out:
            shutil.copyfileobj(response, out)
        subprocess.run(["tar", "xzf", str(archive), "-C", str(RUNNER_DIR)], check=True)


def install_runner(url: str, token: str, labels: str) -> None:
    RUNNER_DIR.mkdir(parents=True, exist_ok=True)
    if (RUNNER_DIR / ".runner").exists():
        raise RuntimeError(f"A GitHub runner is already configured in {RUNNER_DIR}")
    if not (RUNNER_DIR / "config.sh").is_file():
        _download_runner()
    subprocess.run(["chown", "-R", f"{RUNNER_USER}:", str(RUNNER_DIR)], check=True)
    # GitHub refuses to configure the runner as root.
    subprocess.run(
        [
            "runuser", "-u", RUNNER_USER, "--", "./config.sh", "--unattended",
            "--url", url, "--name", socket.gethostname().split(".")[0],
            "--labels", labels, "--replace",
        ],
        cwd=RUNNER_DIR,
        env={**os.environ, "ACTIONS_RUNNER_INPUT_TOKEN": token},
        check=True,
    )
    subprocess.run(["./svc.sh", "install", RUNNER_USER], cwd=RUNNER_DIR, check=True)
    subprocess.run(["./svc.sh", "start"], cwd=RUNNER_DIR, check=True)


def _install_sudoers() -> None:
    SUDOERS_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=SUDOERS_FILE.parent, prefix=".jarops.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(render_sudoers())
        os.chmod(tmp, 0o440)
        subprocess.run(["visudo", "-c", "-q", "-f", tmp], check=True)
        os.replace(tmp, SUDOERS_FILE)
    finally:
        Path(tmp).unlink(missing_ok=True)


def init_host(
    host_dir: Path | None = None,
    url: str = "",
    token: str = "",
    labels: str = "",
) -> dict:
    if os.name == "nt":
        raise RuntimeError("jarops init --host runs on the Linux server.")
    if os.geteuid() != 0:
        raise RuntimeError("Run: sudo jarops init --host")

    url, token, labels = (url or "").strip(), (token or "").strip(), (labels or "").strip()
    host_dir = Path(host_dir or DEFAULT_HOST_DIR).resolve()
    if url or token or labels:
        if not url or not token:
            raise RuntimeError("Runner install needs --url and --token together.")
        labels = resolve_runner_labels(labels, host_dir)
        if not labels:
            raise RuntimeError("Runner install needs --labels, for example --labels nas.")

    try:
        (host_dir / "config").mkdir(parents=True, exist_ok=True)
        _remove_empty_legacy_data(host_dir)
        _ensure_state_dirs()
        write_file(ETC_DIR / "home", f"{host_dir}\n", 0o600)
        if subprocess.run(["id", RUNNER_USER], capture_output=True, check=False).returncode != 0:
            subprocess.run(["useradd", "--create-home", "--shell", "/bin/bash", RUNNER_USER], check=True)
        install_apply_wrapper()
        _install_sudoers()
        if url and token:
            install_runner(url, token, labels)
    except Exception as exc:
        log_event("init --host", ok=False, target=str(host_dir), detail=str(exc))
        raise
    log_event("init --host", ok=True, target=str(host_dir))
    return {
        "host": str(host_dir),
        "config": str(host_dir / "config"),
        "user": RUNNER_USER,
        "runner": bool(url and token),
        "labels": labels,
    }
