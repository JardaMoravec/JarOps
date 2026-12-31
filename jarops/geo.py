"""Download geo IP lists used by firewall.geoDrop."""

from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen

CIDR_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+/[0-9]+$")
BATCH = 300


def refresh_geo(model: dict, data_dir: Path | None = None) -> dict:
    geo = (model.get("firewall") or {}).get("geoDrop") or {}
    sources = list(geo.get("sources") or [])
    if not geo or not sources:
        return {"skipped": True}
    include = Path(geo["include"])
    set_name = geo["setName"]
    min_entries = int(geo.get("minEntries") or 100)
    include.parent.mkdir(parents=True, exist_ok=True)

    cidrs: list[str] = []
    with tempfile.TemporaryDirectory(prefix="jarops-geo-") as tmp:
        tmp_dir = Path(tmp)
        for index, source in enumerate(sources):
            dest = tmp_dir / f"list-{index}.zone"
            _download(str(source), dest)
            found = [line.strip() for line in dest.read_text(encoding="utf-8", errors="replace").splitlines() if CIDR_RE.match(line.strip())]
            if len(found) < min_entries:
                raise RuntimeError(f"geo list {source} is too small ({len(found)} entries)")
            cidrs.extend(found)

    text = _render_elements(set_name, cidrs)
    include.write_text(text, encoding="utf-8", newline="\n")
    include.chmod(0o644)

    listed = subprocess.run(
        ["nft", "list", "set", "inet", "filter", set_name],
        check=False,
        capture_output=True,
        text=True,
    )
    if listed.returncode == 0:
        subprocess.run(["nft", "flush", "set", "inet", "filter", set_name], check=True)
        subprocess.run(["nft", "-f", str(include)], check=True)

    if data_dir is not None and os.name != "nt":
        _write_weekly_update(data_dir)
    return {"entries": len(cidrs), "include": str(include)}


def _download(url: str, dest: Path) -> None:
    with urlopen(url, timeout=60) as response:
        dest.write_bytes(response.read())


def _render_elements(set_name: str, cidrs: list[str]) -> str:
    lines = []
    for index in range(0, len(cidrs), BATCH):
        chunk = cidrs[index : index + BATCH]
        lines.append(f"add element inet filter {set_name} {{ {', '.join(chunk)} }}")
    return "\n".join(lines) + "\n"


def _write_weekly_update(data_dir: Path) -> None:
    script = Path("/etc/cron.weekly/jarops-geo")
    python = sys.executable
    script.write_text(
        "#!/bin/sh\n"
        f"{python} -m jarops geo-update --data {data_dir}\n",
        encoding="utf-8",
        newline="\n",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
