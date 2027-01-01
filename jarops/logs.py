"""Download server logs to a local folder for IDE and AI review."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

from jarops.api import load_client_token
from jarops.errors import MISSING_TOKEN, NETWORK_ERRORS, api_error
from jarops.report import render_reports, summarize

LOG_PARTS = (
    "firewall",
    "nginx",
    "containers",
    "host",
    "updates",
    "commands",
    "apply",
)
def resolve_log_parts(only: list[str] | None = None) -> list[str]:
    if not only:
        return list(LOG_PARTS)
    names: list[str] = []
    for item in only:
        for raw in str(item).split(","):
            part = raw.strip().lower()
            if not part:
                continue
            if part not in LOG_PARTS:
                raise RuntimeError(
                    "unknown logs part: "
                    + part
                    + ". Use: "
                    + ", ".join(LOG_PARTS)
                )
            if part not in names:
                names.append(part)
    if not names:
        raise RuntimeError("logs pull --only needs at least one part")
    return names


def pull_logs(
    base_url: str,
    out_dir: Path,
    timeout: int = 60,
    data_dir: Path | None = None,
    only: list[str] | None = None,
) -> dict:
    token = load_client_token(data_dir)
    if not token:
        raise RuntimeError(MISSING_TOKEN)
    parts = resolve_log_parts(only)
    base = base_url.rstrip("/")
    raw = {
        "pulled": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "url": base,
        "parts": parts,
    }
    if "firewall" in parts or "host" in parts:
        raw["summary"] = _get_json(base + "/api/summary", timeout, token)
    if "firewall" in parts:
        raw["incidents"] = _get_all_incidents(base, timeout, token)
    if "nginx" in parts:
        raw["nginxLogs"] = _get_json(base + "/api/nginx-logs", timeout, token)
    if "apply" in parts:
        raw["applyStatus"] = _get_json(base + "/api/apply-status", timeout, token)
    if "containers" in parts:
        raw["containers"] = _get_json(base + "/api/containers", timeout, token)
    if "host" in parts:
        raw["host"] = _get_json(base + "/api/host", timeout, token)
    if "updates" in parts:
        raw["updates"] = _get_json(base + "/api/updates?refresh=0", timeout, token)
    if "commands" in parts:
        raw["commands"] = _get_json(base + "/api/commands", timeout, token)
    return write_snapshot(raw, parts, out_dir)


def write_snapshot(raw: dict, parts: list[str], out_dir: Path, now: datetime | None = None) -> dict:
    """Store one pull in OUT/YYYY-MM-DD/HH-MM-SS/ without overwriting earlier pulls."""
    now = now or datetime.now()
    day = out_dir / now.strftime("%Y-%m-%d")
    stamp = now.strftime("%H-%M-%S")
    snapshot, index = day / stamp, 1
    while snapshot.exists():
        index += 1
        snapshot = day / f"{stamp}-{index}"
    reports = render_reports(raw, parts)
    (snapshot / "md").mkdir(parents=True)
    (snapshot / "raw.json").write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for name, text in reports.items():
        (snapshot / "md" / name).write_text(text, encoding="utf-8")
    return {"dir": snapshot, "summary": summarize(raw, parts),
            "files": ["raw.json", *(f"md/{name}" for name in reports)]}


def _get_all_incidents(base: str, timeout: int, token: str) -> dict:
    first = _get_json(base + "/api/incidents?page=1", timeout, token)
    items = list(first.get("items") or [])
    pages = int(first.get("pages") or 1)
    for page in range(2, pages + 1):
        payload = _get_json(f"{base}/api/incidents?page={page}", timeout, token)
        items.extend(payload.get("items") or [])
    result = dict(first)
    result["items"] = items
    result["shown"] = len(items)
    result["page"] = 1
    return result


def _get_json(url: str, timeout: int, token: str):
    request = Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "jarops",
            "Authorization": f"Bearer {token}",
        },
        method="GET",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except NETWORK_ERRORS as exc:
        raise api_error(url, exc) from exc
