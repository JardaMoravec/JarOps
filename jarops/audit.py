"""Append-only audit log of mutating jarops commands on the host."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_LOG = Path("/var/lib/jarops/commands.log")
MAX_LINES = 2000
READ_LIMIT = 200
SECRET_MARKERS = ("bearer ", "password=", "secret=", "token=")


def audit_path() -> Path:
    override = os.environ.get("JAROPS_AUDIT_LOG", "").strip()
    return Path(override) if override else DEFAULT_LOG


def log_event(
    command: str,
    *,
    ok: bool,
    source: str = "cli",
    target: str = "",
    detail: str = "",
    demo: bool = False,
) -> None:
    if demo:
        return
    if os.name == "nt" and not os.environ.get("JAROPS_AUDIT_LOG", "").strip():
        return
    record = {
        "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": source,
        "command": command,
        "ok": bool(ok),
    }
    if target:
        record["target"] = _safe_text(target)
    if detail:
        record["detail"] = _safe_text(detail)[:500]
    path = audit_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        _trim(path)
    except OSError:
        return


def read_events(limit: int = READ_LIMIT, demo: bool = False) -> dict:
    if demo:
        items = [
            {
                "time": "2026-12-30T20:00:00Z",
                "source": "api",
                "command": "service restart",
                "target": "nginx",
                "ok": True,
            }
        ]
        return {"ok": True, "source": "demo", "count": len(items), "items": items}
    path = audit_path()
    items: list[dict] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    for line in lines[-max(1, limit) :]:
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            items.append(item)
    items.reverse()
    return {
        "ok": True,
        "source": "host" if path.is_file() else "missing",
        "count": len(items),
        "items": items,
    }


def _trim(path: Path) -> None:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    if len(lines) <= MAX_LINES:
        return
    path.write_text("\n".join(lines[-MAX_LINES:]) + "\n", encoding="utf-8")


def _safe_text(value: str) -> str:
    text = " ".join(str(value).split())
    lowered = text.lower()
    if any(marker in lowered for marker in SECRET_MARKERS):
        return "[redacted]"
    return text
