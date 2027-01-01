"""Prepare the Linux server working directory after pip install."""

from __future__ import annotations

import os
import stat
import subprocess
from importlib.resources import files
from pathlib import Path

DEFAULT_HOST_DIR = Path("/opt/jarops")
RUNNER_USER = "github-runner"
STATE_DIR = Path("/var/lib/jarops")
ETC_DIR = Path("/etc/jarops")


def bundled_script_names() -> list[str]:
    root = files("jarops").joinpath("scripts")
    names = sorted(
        item.name
        for item in root.iterdir()
        if item.is_file() and item.name.endswith(".sh")
    )
    if not names:
        raise RuntimeError("Installed jarops package is missing host scripts.")
    return names


def write_host_tree(host_dir: Path) -> dict:
    host_dir = host_dir.resolve()
    scripts_dir = host_dir / "scripts"
    data_dir = host_dir / "data"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "config" / "sites").mkdir(parents=True, exist_ok=True)

    written = []
    root = files("jarops").joinpath("scripts")
    for name in bundled_script_names():
        target = scripts_dir / name
        content = root.joinpath(name).read_bytes().replace(b"\r\n", b"\n")
        target.write_bytes(content)
        mode = target.stat().st_mode
        target.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        written.append(f"scripts/{name}")
    written.append("data/config/sites/")
    return {
        "host": str(host_dir),
        "data": str(data_dir),
        "scripts": str(scripts_dir),
        "written": written,
    }


def resolve_runner_labels(labels: str, data_dir: Path) -> str:
    labels = (labels or "").strip()
    if labels:
        return labels
    host_file = data_dir / "config" / "host.yaml"
    if not host_file.is_file():
        return ""
    from jarops.model import load_host

    name = str(load_host(data_dir).get("host", {}).get("name") or "").strip()
    return name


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

    url = (url or "").strip()
    token = (token or "").strip()
    labels = (labels or "").strip()
    if (url or token or labels) and (not url or not token):
        raise RuntimeError("Runner install needs --url and --token together.")

    host_dir = Path(host_dir or DEFAULT_HOST_DIR)
    result = write_host_tree(host_dir)

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    ETC_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(ETC_DIR, 0o700)

    if subprocess.run(
        ["id", RUNNER_USER],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    ).returncode != 0:
        subprocess.run(
            ["useradd", "--create-home", "--shell", "/bin/bash", RUNNER_USER],
            check=True,
        )

    subprocess.run(
        ["bash", str(Path(result["scripts"]) / "install-sudoers.sh"), "--user", RUNNER_USER],
        check=True,
    )
    result["user"] = RUNNER_USER
    result["runner"] = False

    if url and token:
        labels = resolve_runner_labels(labels, Path(result["data"]))
        if not labels:
            raise RuntimeError("Runner install needs --labels, or host.yaml with name in the data directory.")
        subprocess.run(
            [
                "bash",
                str(Path(result["scripts"]) / "install-runner.sh"),
                "--url",
                url,
                "--token",
                token,
                "--labels",
                labels,
                "--user",
                RUNNER_USER,
            ],
            check=True,
        )
        result["runner"] = True
        result["labels"] = labels
    return result
