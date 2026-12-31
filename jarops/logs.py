"""Download server logs to a local folder for IDE and AI review."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from jarops.api import load_client_token

HUMAN_FILES = (
    "overview.md",
    "incidents.md",
    "firewall.md",
    "containers.md",
    "host.md",
    "nginx.md",
    "updates.md",
    "commands.md",
)
LOG_PARTS = (
    "firewall",
    "nginx",
    "containers",
    "host",
    "updates",
    "commands",
    "apply",
)
PART_FILES = {
    "firewall": ("incidents.md", "firewall.md"),
    "nginx": ("nginx.md",),
    "containers": ("containers.md",),
    "host": ("host.md",),
    "updates": ("updates.md",),
    "commands": ("commands.md",),
    "apply": (),
}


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
        raise RuntimeError(
            "API token missing. Set JAROPS_API_TOKEN or write .jarops/api.token"
        )
    parts = resolve_log_parts(only)
    base = base_url.rstrip("/")
    out_dir.mkdir(parents=True, exist_ok=True)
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
    (out_dir / "raw.json").write_text(
        json.dumps(raw, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    reports = _render_human(raw, parts)
    for name, text in reports.items():
        (out_dir / name).write_text(text, encoding="utf-8")
    fetched = {"raw.json": True, **{name: True for name in reports}}
    return fetched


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
    except HTTPError as exc:
        raise RuntimeError(f"{url} returned HTTP {exc.code}") from exc
    except URLError as exc:
        raise RuntimeError(f"{url} failed: {exc.reason}") from exc


def _render_human(raw: dict, parts: list[str]) -> dict[str, str]:
    reports = {
        "overview.md": _overview(raw, parts),
        "report.md": _overview(raw, parts),
    }
    renderers = {
        "incidents.md": _incidents,
        "firewall.md": _firewall,
        "containers.md": _containers,
        "host.md": _host,
        "nginx.md": _nginx,
        "updates.md": _updates,
        "commands.md": _commands,
    }
    for part in parts:
        for name in PART_FILES[part]:
            reports[name] = renderers[name](raw)
    return reports


def _overview(raw: dict, parts: list[str]) -> str:
    summary = raw.get("summary") or {}
    host = raw.get("host") or {}
    containers = (raw.get("containers") or {}).get("items") or []
    incidents = (raw.get("incidents") or {}).get("items") or []
    apply_status = raw.get("applyStatus") or {}
    by_kind = summary.get("by_kind") or {}
    running = sum(1 for item in containers if item.get("state") == "running")
    lines = [
        "# Server overview",
        "",
        "Human-readable reports from `jarops logs pull`. The raw dump for AI is `raw.json`.",
        "",
        f"- Pulled: {raw.get('pulled') or '-'}",
        f"- Source: {raw.get('url') or '-'}",
        f"- Parts: {', '.join(parts)}",
    ]
    if "host" in parts:
        lines.append(f"- Host: {host.get('hostname') or '-'}")
    if "apply" in parts:
        lines.append(f"- Apply ok: {apply_status.get('ok')}")
    if "firewall" in parts:
        lines.append(f"- Incidents: {len(incidents)}")
        lines.append(
            f"- Drops by chain: input {by_kind.get('in', 0)}, forward {by_kind.get('fwd', 0)}, output {by_kind.get('out', 0)}, geo {by_kind.get('geo', 0)}"
        )
    if "containers" in parts:
        lines.append(f"- Containers: {running} running / {len(containers)} total")
    if "nginx" in parts:
        lines.append(f"- Nginx log lines: {len((raw.get('nginxLogs') or {}).get('lines') or [])}")
    if "updates" in parts:
        lines.append(f"- Package updates: {(raw.get('updates') or {}).get('count', '-')}")
    if "commands" in parts:
        lines.append(f"- Command log entries: {(raw.get('commands') or {}).get('count', '-')}")
    lines.extend(["", "## Reports", ""])
    links = {
        "firewall": (("- [Incidents](incidents.md)", "- [Firewall](firewall.md)")),
        "containers": (("- [Containers](containers.md)",)),
        "host": (("- [Host](host.md)",)),
        "nginx": (("- [Nginx](nginx.md)",)),
        "updates": (("- [Updates](updates.md)",)),
        "commands": (("- [Commands](commands.md)",)),
    }
    for part in parts:
        lines.extend(links.get(part) or ())
    if "firewall" in parts:
        lines.extend(["", "## Recent incidents", ""])
        lines.extend(_incident_table(incidents[:20]))
    lines.append("")
    return "\n".join(lines)


def _incidents(raw: dict) -> str:
    payload = raw.get("incidents") or {}
    items = payload.get("items") or []
    lines = [
        "# Incidents",
        "",
        f"- Total: {payload.get('total', len(items))}",
        f"- Shown: {len(items)}",
        f"- Oldest: {payload.get('incident_oldest') or (items[-1].get('time') if items else '-')}",
        f"- Newest: {payload.get('incident_newest') or (items[0].get('time') if items else '-')}",
        "",
    ]
    lines.extend(_incident_table(items))
    lines.append("")
    return "\n".join(lines)


def _incident_table(items: list[dict]) -> list[str]:
    if not items:
        return ["No incidents."]
    rows = []
    for item in items:
        rows.append(
            [
                item.get("time", ""),
                item.get("kind", ""),
                item.get("src", ""),
                item.get("dst", ""),
                item.get("proto", ""),
                item.get("dport", ""),
                item.get("owner") or "",
            ]
        )
    return _table(["Time", "Kind", "Source", "Destination", "Proto", "Port", "Owner"], rows)


def _firewall(raw: dict) -> str:
    summary = raw.get("summary") or {}
    rules = summary.get("rules") or {}
    lines = [
        "# Firewall",
        "",
        f"- Source: {summary.get('source') or '-'}",
        f"- Geo networks: {summary.get('geo_networks', 0)}",
        f"- Drop packets: {summary.get('drop_packets', 0)}",
        "",
    ]
    if not rules:
        lines.append("No firewall rules.")
        lines.append("")
        return "\n".join(lines)
    for chain in ("input", "forward", "output"):
        data = rules.get(chain) or {}
        lines.extend(
            [
                f"## {chain}",
                "",
                f"Policy: {data.get('policy') or '-'}",
                "",
            ]
        )
        rows = [
            [rule.get("action", ""), rule.get("packets", 0), rule.get("bytes", 0), rule.get("text", "")]
            for rule in data.get("rules") or []
        ]
        lines.extend(_table(["Action", "Packets", "Bytes", "Rule"], rows) if rows else ["No rules."])
        lines.append("")
    return "\n".join(lines)


def _containers(raw: dict) -> str:
    payload = raw.get("containers") or {}
    items = payload.get("items") or []
    lines = [
        "# Containers",
        "",
        f"- Available: {payload.get('available')}",
        f"- Count: {len(items)}",
        "",
    ]
    if payload.get("error"):
        lines.extend([str(payload.get("error")), ""])
    rows = [
        [
            item.get("name", ""),
            item.get("state", ""),
            item.get("health") or "-",
            item.get("image", ""),
            item.get("ports") or "-",
            item.get("networks") or "-",
            item.get("status", ""),
        ]
        for item in items
    ]
    lines.extend(_table(["Name", "State", "Health", "Image", "Ports", "Networks", "Status"], rows) if rows else ["No containers."])
    lines.append("")
    return "\n".join(lines)


def _host(raw: dict) -> str:
    host = raw.get("host") or {}
    memory = host.get("memory") or {}
    swap = host.get("swap") or {}
    lines = [
        "# Host",
        "",
        f"- Hostname: {host.get('hostname') or '-'}",
        f"- Uptime: {host.get('uptime') or '-'}",
        f"- CPU: {host.get('cpu_model') or '-'} ({host.get('cpu_count') or '-'} cores, {host.get('cpu_percent') if host.get('cpu_percent') is not None else '-'}%)",
        f"- Load: {', '.join(str(item) for item in (host.get('load') or [])) or '-'}",
        f"- Memory: {_pct(memory)}",
        f"- Swap: {_pct(swap)}",
        "",
        "## Disks",
        "",
    ]
    disks = host.get("disks") or []
    rows = [
        [disk.get("mount", ""), disk.get("fstype", ""), disk.get("percent", ""), disk.get("used", ""), disk.get("total", "")]
        for disk in disks
    ]
    lines.extend(_table(["Mount", "Type", "Used %", "Used", "Total"], rows) if rows else ["No disks."])
    temps = host.get("temperatures") or []
    lines.extend(["", "## Temperatures", ""])
    if temps:
        lines.extend(_table(["Sensor", "Celsius"], [[item.get("name", ""), item.get("celsius", "")] for item in temps]))
    else:
        lines.append("No temperature sensors.")
    users = ((raw.get("summary") or {}).get("users") or {}).get("items") or []
    lines.extend(["", "## Users", ""])
    login_users = [item for item in users if item.get("login")]
    if login_users:
        lines.extend(
            _table(
                ["Name", "Online", "Sessions", "Last login"],
                [
                    [
                        item.get("name", ""),
                        "yes" if item.get("online") else "no",
                        item.get("sessions") or "-",
                        item.get("last_login") or "-",
                    ]
                    for item in login_users
                ],
            )
        )
    else:
        lines.append("No login users.")
    lines.append("")
    return "\n".join(lines)


def _nginx(raw: dict) -> str:
    payload = raw.get("nginxLogs") or {}
    lines_src = payload.get("lines") or []
    lines = [
        "# Nginx",
        "",
        f"- Source: {payload.get('source') or '-'}",
        f"- Lines: {len(lines_src)}",
        "",
    ]
    if not lines_src:
        lines.append("No nginx log lines.")
        lines.append("")
        return "\n".join(lines)
    lines.append("```")
    lines.extend(lines_src)
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


def _updates(raw: dict) -> str:
    payload = raw.get("updates") or {}
    packages = payload.get("packages") or []
    lines = [
        "# Updates",
        "",
        f"- Source: {payload.get('source') or '-'}",
        f"- Count: {payload.get('count', len(packages))}",
        f"- Reboot required: {payload.get('rebootRequired')}",
        "",
    ]
    rows = [
        [
            item.get("name", ""),
            item.get("current", ""),
            item.get("candidate", ""),
            item.get("suite", ""),
            item.get("arch", ""),
        ]
        for item in packages
    ]
    lines.extend(_table(["Package", "Current", "Candidate", "Suite", "Arch"], rows) if rows else ["No package updates."])
    lines.append("")
    return "\n".join(lines)


def _commands(raw: dict) -> str:
    payload = raw.get("commands") or {}
    items = payload.get("items") or []
    lines = [
        "# Commands",
        "",
        f"- Source: {payload.get('source') or '-'}",
        f"- Count: {payload.get('count', len(items))}",
        "",
    ]
    rows = [
        [
            item.get("time", ""),
            item.get("source", ""),
            item.get("command", ""),
            item.get("target") or "",
            "yes" if item.get("ok") else "no",
            item.get("detail") or "",
        ]
        for item in items
    ]
    lines.extend(
        _table(["Time", "Source", "Command", "Target", "OK", "Detail"], rows) if rows else ["No command log entries."]
    )
    lines.append("")
    return "\n".join(lines)


def _table(headers: list[str], rows: list[list]) -> list[str]:
    out = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        out.append("| " + " | ".join(_cell(value) for value in row) + " |")
    return out


def _cell(value) -> str:
    text = "" if value is None else str(value)
    return text.replace("|", "\\|").replace("\n", " ")


def _pct(block: dict) -> str:
    if not block:
        return "-"
    return f"{block.get('percent', '-')}% ({block.get('used', '-')} / {block.get('total', '-')})"
