"""Syncthing host helpers."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

STUN_TAGS = ("stunKeepaliveStartS", "stunKeepaliveMinS")
DEFAULT_CONFIGS = (
    Path("/root/.local/state/syncthing/config.xml"),
    Path("/root/.config/syncthing/config.xml"),
    Path("/var/lib/syncthing/.local/state/syncthing/config.xml"),
    Path("/var/lib/syncthing/.config/syncthing/config.xml"),
    Path("/var/lib/syncthing/config.xml"),
)


def disable_stun(configs: list[Path] | None = None, restart: bool = True) -> dict:
    if restart:
        if os.name == "nt":
            raise RuntimeError("syncthing disable-stun runs on the Linux server, not on Windows")
        if hasattr(os, "geteuid") and os.geteuid() != 0:
            raise RuntimeError("syncthing disable-stun needs root")

    found = [path.resolve() for path in (configs or find_configs()) if path.is_file()]
    if not found:
        raise RuntimeError("Syncthing config.xml not found")

    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    updated = []
    for path in found:
        backup = path.with_name(f"{path.name}.bak-stun-{stamp}")
        shutil.copy2(path, backup)
        text = path.read_text(encoding="utf-8")
        for tag in STUN_TAGS:
            text = _set_tag(text, tag, "0")
        path.write_text(text, encoding="utf-8")
        updated.append({"config": str(path), "backup": str(backup)})

    restarted = _restart_syncthing() if restart else []
    if restart and not restarted:
        raise RuntimeError("Syncthing was not restarted. Restart the service, otherwise STUN stays on.")
    return {"updated": updated, "restarted": restarted}


def find_configs() -> list[Path]:
    found: list[Path] = []

    def add(path: Path) -> None:
        resolved = path if path.suffix == ".xml" else path / "config.xml"
        if resolved.is_file() and resolved not in found:
            found.append(resolved)

    proc_root = Path("/proc")
    if proc_root.is_dir():
        for proc in proc_root.iterdir():
            if not proc.name.isdigit():
                continue
            try:
                cmd = (proc / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "replace")
            except OSError:
                continue
            if "syncthing" not in cmd:
                continue
            parts = cmd.split()
            home = ""
            config = ""
            for index, part in enumerate(parts):
                if part in {"--home", "-home"} and index + 1 < len(parts):
                    home = parts[index + 1]
                elif part.startswith("--home="):
                    home = part.split("=", 1)[1]
                elif part in {"--config", "-config"} and index + 1 < len(parts):
                    config = parts[index + 1]
                elif part.startswith("--config="):
                    config = part.split("=", 1)[1]
            if config:
                add(Path(config))
            if home:
                add(Path(home))

    for path in DEFAULT_CONFIGS:
        add(path)
    home_root = Path("/home")
    if home_root.is_dir():
        for path in home_root.glob("*/.local/state/syncthing/config.xml"):
            add(path)
        for path in home_root.glob("*/.config/syncthing/config.xml"):
            add(path)
    return found


def _set_tag(text: str, tag: str, value: str) -> str:
    pattern = rf"<{tag}>[^<]*</{tag}>"
    replacement = f"<{tag}>{value}</{tag}>"
    if re.search(pattern, text):
        return re.sub(pattern, replacement, text, count=1)
    if "</options>" not in text:
        raise RuntimeError(f"Syncthing config is missing </options>: {tag}")
    return text.replace("</options>", f"    <{tag}>{value}</{tag}>\n</options>", 1)


def _restart_syncthing() -> list[str]:
    restarted: list[str] = []
    units = subprocess.run(
        ["systemctl", "list-units", "--type=service", "--all", "--no-legend", "syncthing*.service"],
        check=False,
        capture_output=True,
        text=True,
    )
    for line in units.stdout.splitlines():
        unit = line.split()[0] if line.split() else ""
        if not unit:
            continue
        subprocess.run(["systemctl", "restart", unit], check=True)
        restarted.append(unit)

    if shutil.which("docker"):
        listed = subprocess.run(
            ["docker", "ps", "--format", "{{.Names}} {{.Image}}"],
            check=False,
            capture_output=True,
            text=True,
        )
        for line in listed.stdout.splitlines():
            name = line.split()[0] if line.split() else ""
            if name and "syncthing" in line.lower():
                subprocess.run(["docker", "restart", name], check=True, capture_output=True)
                restarted.append(name)
    return restarted
