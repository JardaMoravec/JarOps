"""Render downloaded server data as markdown reports."""

from __future__ import annotations

import html
import ipaddress
import re
from collections import Counter
from datetime import datetime

# Emoji keep their color in every markdown preview.
OK, WARN, BAD, INFO, IDLE = "🟢", "🟡", "🔴", "🔵", "⚪"
RANK = {IDLE: 0, INFO: 0, OK: 1, WARN: 2, BAD: 3}

KINDS = {
    "in": (INFO, "input"),
    "fwd": (WARN, "forward"),
    "out": (WARN, "output"),
    "geo": (BAD, "geo"),
}
PORT_NAMES = {
    "21": "FTP", "22": "SSH", "23": "Telnet", "25": "SMTP", "53": "DNS", "80": "HTTP",
    "123": "NTP", "137": "NetBIOS", "138": "NetBIOS", "139": "NetBIOS", "143": "IMAP",
    "443": "HTTPS", "445": "SMB", "465": "SMTPS", "587": "SMTP submission", "993": "IMAPS",
    "1900": "SSDP", "3306": "MySQL", "3389": "RDP", "5353": "mDNS", "5355": "LLMNR",
    "5432": "PostgreSQL", "6379": "Redis", "8080": "HTTP alt", "10000": "Webmin",
    "21027": "Syncthing discovery", "22000": "Syncthing", "51820": "WireGuard",
}
PROTO_NAMES = {"1": "ICMP", "2": "IGMP", "58": "ICMPv6"}
ACCESS_RE = re.compile(
    r'^(?P<ip>\S+) \S+ \S+ \[(?P<time>[^\]]+)\] "(?P<req>[^"]*)" (?P<status>\d{3}) (?P<size>\S+)'
    r'(?: "(?P<ref>[^"]*)" "(?P<agent>[^"]*)")?'
)
ERROR_RE = re.compile(r"^(?P<time>\d{4}/\d\d/\d\d \d\d:\d\d:\d\d) \[(?P<level>\w+)\] \S+ (?P<msg>.*)$")
RECENT_LIMIT = 50
GROUP_LIMIT = 100


class Md(str):
    """Markdown that is already escaped."""


def _cell(value) -> str:
    if isinstance(value, Md):
        return str(value)
    if value is None or value == "":
        return "-"
    text = " ".join(str(value).split())
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"([\\|`*_\[\]])", r"\\\1", text)


def _code(value, limit: int = 0) -> str:
    text = " ".join(str(value if value is not None else "").split())
    if not text:
        return "-"
    if limit and len(text) > limit:
        text = text[: limit - 1] + "…"
    return Md("`" + text.replace("`", "'").replace("|", "\\|") + "`")


def _badge(icon: str, text) -> Md:
    return Md(f"{icon} **{_cell(text)}**" if icon in (BAD, WARN) else f"{icon} {_cell(text)}")


def _bold(text) -> Md:
    return Md(f"**{_cell(text)}**")


def _num(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _count(value) -> str:
    number = _num(value)
    return f"{int(number):,}" if number is not None else "-"


def _bytes(value) -> str:
    size = _num(value)
    if size is None:
        return str(value) if value else "-"
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            return f"{int(size)} B" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return "-"


def _level(value, warn: float = 80, bad: float = 90) -> str:
    number = _num(value)
    if number is None:
        return IDLE
    return BAD if number >= bad else WARN if number >= warn else OK


def _worst(levels) -> str:
    return max(levels, key=lambda level: RANK[level], default=OK)


def _bar(part: float, total: float, width: int = 10) -> Md:
    filled = round(width * part / total) if total else 0
    filled = max(0, min(width, filled))
    return Md("`" + "█" * filled + "░" * (width - filled) + "`")


def _share(part: int, total: int) -> Md:
    if not total:
        return Md("-")
    percent = 100 * part / total
    label = "&lt;1%" if 0 < percent < 0.5 else f"{percent:.0f}%"
    return Md(f"{_bar(part, total)} {label}")


def _usage(percent) -> str:
    number = _num(percent)
    if number is None:
        return "-"
    return Md(f"{_badge(_level(number), f'{number:g}%')} {_bar(number, 100)}")


def _table(headers: list[str], rows: list[list], empty: str = "No data.") -> list[str]:
    if not rows:
        return [empty, ""]
    align = ["---:" if h.startswith(">") else "---" for h in headers]
    out = ["| " + " | ".join(h.lstrip(">") for h in headers) + " |", "| " + " | ".join(align) + " |"]
    out += ["| " + " | ".join(_cell(v) for v in row) + " |" for row in rows]
    return out + [""]


def _section(title: str, body: list[str]) -> list[str]:
    return [f"## {title}", "", *body]


def _parse_time(value) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone() if parsed.tzinfo else parsed


def _time(value) -> str:
    parsed = _parse_time(value)
    return parsed.strftime("%Y-%m-%d %H:%M:%S") if parsed else str(value or "-")


def _page(title: str, raw: dict, status: tuple, facts: list[list], body: list[str]) -> str:
    icon, headline, notes = status
    lines = [
        f"# {icon} {title}",
        "",
        f"> **{_cell(headline)}**",
        "",
        f"Pulled {_time(raw.get('pulled'))} · [← Overview](overview.md)",
        "",
    ]
    lines += _attention(notes)
    lines += _section("Summary", _table(["Metric", "Value"], facts))
    return "\n".join(lines + body).rstrip() + "\n"


def _attention(notes: list[tuple]) -> list[str]:
    if not notes:
        return []
    ordered = sorted(notes, key=lambda note: -RANK[note[0]])
    return _section("Needs attention", [f"- {icon} {text}" for icon, text in ordered] + [""])


def _status(notes: list[tuple], headline: str, default: str = OK) -> tuple:
    return (_worst(n[0] for n in notes) if notes else default, headline, notes)


def _plural(count: int, word: str) -> str:
    return f"{count:,} {word}" + ("" if count == 1 else "s")


# ---------- incidents ----------

def _ip(value) -> str:
    try:
        return str(ipaddress.ip_address(str(value)))
    except ValueError:
        return str(value or "")


def _is_local(value) -> bool:
    try:
        ip = ipaddress.ip_address(str(value))
    except ValueError:
        return False
    return not ip.is_global


def _origin(item: dict) -> str:
    return "local" if _is_local(item.get("src")) else "internet"


def _kind(kind) -> Md:
    icon, label = KINDS.get(kind, (IDLE, kind or "?"))
    return _badge(icon, label)


def _service(item: dict) -> str:
    proto = str(item.get("proto") or "")
    proto = PROTO_NAMES.get(proto, proto)
    port = str(item.get("dport") or "")
    if not port:
        return proto or "-"
    name = "QUIC" if proto == "UDP" and port == "443" else PORT_NAMES.get(port)
    return f"{proto} {port}" + (f" ({name})" if name else "")


def _items(raw: dict, key: str) -> list[dict]:
    return (raw.get(key) or {}).get("items") or []


def _period(items: list[dict]) -> str:
    times = sorted(str(i.get("time")) for i in items if i.get("time"))
    return f"{times[0]} → {times[-1]}" if times else "-"


def _group_incidents(items: list[dict]) -> list[dict]:
    groups: dict[tuple, dict] = {}
    for item in items:
        key = (item.get("kind"), _ip(item.get("src")), _ip(item.get("dst")), _service(item))
        time = str(item.get("time") or "")
        group = groups.get(key)
        if group is None:
            group = groups[key] = {**item, "src": key[1], "dst": key[2], "service": key[3],
                                   "count": 0, "first": time, "last": time}
        group["count"] += 1
        group["first"] = min(group["first"], time)
        group["last"] = max(group["last"], time)
    return sorted(groups.values(), key=lambda g: -g["count"])


def _group_table(groups: list[dict]) -> list[str]:
    owner = any(g.get("owner") for g in groups)
    headers = [">Count", "Kind", "Source", "Destination", "Service", "First", "Last"]
    rows = []
    for g in groups:
        row = [_bold(_count(g["count"])), _kind(g.get("kind")), _code(g["src"]), _code(g["dst"]),
               g["service"], g["first"], g["last"]]
        rows.append(row + ([g.get("owner")] if owner else []))
    return _table(headers + (["Owner"] if owner else []), rows, "No incidents.")


def _from_container(item: dict) -> bool:
    """A blocked connection opened by a container towards the outside."""
    if item.get("kind") != "fwd":
        return False
    owner = str(item.get("owner") or "")
    if owner.startswith("container "):
        return "->" not in owner
    iface = str(item.get("iface") or "")
    return not owner.startswith("destination") and (iface == "docker0" or iface.startswith("br-"))


def _container_name(item: dict) -> str:
    owner = str(item.get("owner") or "")
    return owner.removeprefix("container ") if owner.startswith("container ") else _ip(item.get("src"))


def _incidents_status(raw: dict) -> tuple:
    items = _items(raw, "incidents")
    local = sum(1 for i in items if _origin(i) == "local")
    headline = f"{_plural(len(items), 'drop')}, {len(items) - local:,} from the internet"
    attempts: dict[str, Counter] = {}
    for item in items:
        if _from_container(item):
            attempts.setdefault(_container_name(item), Counter())[_service(item)] += 1
    notes = []
    for name, services in sorted(attempts.items(), key=lambda kv: -sum(kv[1].values())):
        listed = ", ".join(s for s, _ in services.most_common(5))
        notes.append((BAD, f"Container {_code(name)} tried {_plural(sum(services.values()), 'blocked connection')}: {_cell(listed)}"))
    return _status(notes, headline, INFO if items else OK)


def _incidents(raw: dict) -> str:
    items = _items(raw, "incidents")
    total = len(items)
    groups = _group_incidents(items)
    local = sum(1 for i in items if _origin(i) == "local")
    facts = [
        ["Logged drops", _bold(_count(total))],
        ["Period", _period(items)],
        ["From the internet", _badge(WARN if total - local else OK, _count(total - local))],
        ["From local networks", _badge(IDLE, _count(local))],
        ["Unique sources", _count(len({i.get("src") for i in items}))],
        ["Distinct flows", _count(len(groups))],
    ]
    body: list[str] = []
    if items:
        kinds = Counter(i.get("kind") for i in items)
        body += _section("By kind", _table(["Kind", ">Drops", "Share"],
                         [[_kind(k), _count(n), _share(n, total)] for k, n in kinds.most_common()]))
        services = Counter(_service(i) for i in items)
        body += _section("Top services", _table(["Service", ">Drops", "Share"],
                         [[s, _count(n), _share(n, total)] for s, n in services.most_common(10)]))
        sources = Counter(_ip(i.get("src")) for i in items)
        body += _section("Top sources", _table(["Source", "Origin", ">Drops", "Share"], [
            [_code(s), _badge(IDLE, "local") if _is_local(s) else _badge(WARN, "internet"),
             _count(n), _share(n, total)] for s, n in sources.most_common(10)]))

        hours = Counter(str(i.get("time") or "")[:13] for i in items)
        if len(hours) > 1:
            peak = max(hours.values())
            body += _section("Activity by hour", _table(["Hour", ">Drops", "Activity"], [
                [f"{h}:00", _count(hours[h]), _bar(hours[h], peak, 20)] for h in sorted(hours, reverse=True)[:24]]))

        suspicious = [g for g in groups if _from_container(g)]
        if suspicious:
            body = _section("Blocked connections from containers", _group_table(suspicious[:GROUP_LIMIT])) + body
        rest = [g for g in groups if not _from_container(g)]
        outside = [g for g in rest if _origin(g) == "internet"]
        inside = [g for g in rest if _origin(g) == "local"]
        for title, part in (("Flows from the internet", outside), ("Flows from local networks", inside)):
            if part:
                more = [f"Showing the top {GROUP_LIMIT} of {len(part):,}. All are in `raw.json`.", ""] \
                    if len(part) > GROUP_LIMIT else []
                body += _section(title, _group_table(part[:GROUP_LIMIT]) + more)

        recent = sorted(items, key=lambda i: str(i.get("time") or ""), reverse=True)[:RECENT_LIMIT]
        rows = [[i.get("time"), _kind(i.get("kind")), _code(_ip(i.get("src"))), _code(_ip(i.get("dst"))),
                 _service(i), i.get("iface")] for i in recent]
        body += _section(f"Latest {len(recent)} drops",
                         _table(["Time", "Kind", "Source", "Destination", "Service", "Interface"], rows))
    else:
        body = ["No incidents.", ""]
    return _page("Incidents", raw, _incidents_status(raw), facts, body)


# ---------- firewall ----------

def _action(rule: dict) -> str:
    text = f" {rule.get('text') or ''} "
    if " log " in text and not text.rstrip().endswith((" drop", " accept")):
        return "log"
    return str(rule.get("action") or "other")


def _action_badge(action: str) -> Md:
    return _badge({"accept": OK, "drop": BAD, "reject": BAD, "log": INFO}.get(action, IDLE), action)


def _chain_sum(chain: dict, action: str) -> int:
    return sum(int(_num(r.get("packets")) or 0) for r in chain.get("rules") or [] if _action(r) == action)


def _firewall_status(raw: dict) -> tuple:
    summary = raw.get("summary") or {}
    rules = summary.get("rules") or {}
    if not rules:
        return _status([(BAD, "No firewall rules are loaded.")], "No rules loaded")
    notes = []
    if (rules.get("input") or {}).get("policy") == "accept":
        notes.append((WARN, "The input chain accepts traffic by default."))
    return _status(notes, f"{_count(summary.get('drop_packets', 0))} packets dropped")


def _firewall(raw: dict) -> str:
    summary = raw.get("summary") or {}
    rules = summary.get("rules") or {}
    chains = [(name, rules.get(name) or {}) for name in ("input", "forward", "output") if name in rules]
    facts = [
        ["Source", summary.get("source")],
        ["Dropped packets", _badge(BAD, _count(summary.get("drop_packets", 0)))],
        ["Accepted packets", _badge(OK, _count(sum(_chain_sum(c, "accept") for _, c in chains)))],
        ["Blocked geo networks", _count(summary.get("geo_networks", 0))],
    ]
    body: list[str] = []
    if chains:
        body += _section("Chains", _table(["Chain", "Default policy", ">Rules", ">Accepted", ">Dropped"], [
            [_bold(name), _action_badge(c.get("policy") or "-"), len(c.get("rules") or []),
             _count(_chain_sum(c, "accept")), _count(_chain_sum(c, "drop"))] for name, c in chains]))
    for name, chain in chains:
        rows = []
        for rule in chain.get("rules") or []:
            action = _action(rule)
            text = re.sub(r"\s*\bcounter\b", "", str(rule.get("text") or "")).strip()
            text = re.sub(rf"\s*\b{re.escape(action)}$", "", text) or "everything else"
            packets = int(_num(rule.get("packets")) or 0)
            counted = action != "log"
            rows.append([
                _action_badge(action),
                (_bold(_count(packets)) if packets else Md(f"{IDLE} 0")) if counted else "-",
                _bytes(rule.get("bytes")) if counted else "-",
                _code(text),
            ])
        body += _section(f"{name.capitalize()} chain", _table(
            ["Action", ">Packets", ">Traffic", "Rule"], rows, "No rules, the default policy applies."))
    return _page("Firewall", raw, _firewall_status(raw), facts, body)


# ---------- containers ----------

def _container_level(item: dict) -> tuple[str, str]:
    state = str(item.get("state") or "unknown")
    health = str(item.get("health") or "")
    if state in ("restarting", "dead") or health == "unhealthy":
        return BAD, health if health == "unhealthy" else state
    if state == "running":
        return (WARN, health) if health and health != "healthy" else (OK, health or "running")
    match = re.search(r"Exited \((\d+)\)", str(item.get("status") or ""))
    if match and match.group(1) not in ("0", "137", "143"):
        return BAD, f"exited ({match.group(1)})"
    return WARN, state


def _containers_status(raw: dict) -> tuple:
    payload = raw.get("containers") or {}
    items = payload.get("items") or []
    if payload.get("available") is False:
        return _status([(WARN, f"Docker is unavailable: {_cell(payload.get('error'))}")], "Docker unavailable")
    running = sum(1 for i in items if i.get("state") == "running")
    notes = []
    for item in items:
        level, label = _container_level(item)
        if level != OK:
            notes.append((level, f"Container {_code(item.get('name'))}: {_cell(item.get('status') or label)}"))
    return _status(notes, f"{running} of {len(items)} running")


def _ports(value) -> str:
    seen: list[str] = []
    for port in str(value or "").split(","):
        port = re.sub(r"^(0\.0\.0\.0|\[::\]|::):", "", port.strip()).replace("/tcp", "")
        if port and port not in seen:
            seen.append(port)
    return ", ".join(seen)


def _containers(raw: dict) -> str:
    items = _items(raw, "containers")
    levels = Counter(_container_level(i)[0] for i in items)
    facts = [
        ["Total", _bold(len(items))],
        ["Running fine", _badge(OK, levels[OK])],
        ["Stopped or starting", _badge(WARN if levels[WARN] else IDLE, levels[WARN])],
        ["Failing", _badge(BAD if levels[BAD] else IDLE, levels[BAD])],
    ]
    ordered = sorted(items, key=lambda i: (-RANK[_container_level(i)[0]], str(i.get("name"))))
    rows = [[_badge(*_container_level(i)), _bold(i.get("name")),
             re.sub(r"\s*\((un)?healthy\)", "", str(i.get("status") or "")),
             _code(_ports(i.get("ports"))), _code(i.get("image")),
             str(i.get("networks") or "").replace(",", ", ")] for i in ordered]
    body = _section("Containers", _table(["State", "Name", "Status", "Ports", "Image", "Networks"],
                                         rows, "No containers."))
    return _page("Containers", raw, _containers_status(raw), facts, body)


# ---------- host ----------

def _host_metrics(host: dict) -> list[tuple]:
    """Return (label, level, value, detail)."""
    metrics = []
    cpu = host.get("cpu_percent")
    if _num(cpu) is not None:
        metrics.append(("CPU", _level(cpu), _usage(cpu), f"{host.get('cpu_model') or '-'}, {host.get('cpu_count') or '-'} cores"))
    for label, key in (("Memory", "memory"), ("Swap", "swap")):
        block = host.get(key) or {}
        if _num(block.get("total")):
            detail = f"{_bytes(block.get('used'))} of {_bytes(block.get('total'))}"
            if _num(block.get("cached")):
                detail += f", {_bytes(block['cached'])} cached"
            metrics.append((label, _level(block.get("percent")), _usage(block.get("percent")), detail))
    for disk in host.get("disks") or []:
        metrics.append((f"Disk {disk.get('mount')}", _level(disk.get("percent")), _usage(disk.get("percent")),
                        f"{_bytes(disk.get('used'))} of {_bytes(disk.get('total'))}"))
    return metrics


TEMP_LIMITS = {"nvme": (70, 80), "drive": (55, 65)}


def _temp_level(temp: dict) -> str:
    return _level(temp.get("celsius"), *TEMP_LIMITS.get(temp.get("kind"), (75, 90)))


def _disk_free(disk: dict):
    if _num(disk.get("free")) is not None:
        return disk["free"]
    return (_num(disk.get("total")) or 0) - (_num(disk.get("used")) or 0)


def _host_status(raw: dict) -> tuple:
    host = raw.get("host") or {}
    if host.get("available") is False:
        return _status([(WARN, f"Host status is unavailable: {_cell(host.get('error'))}")], "Host unavailable")
    notes = [(level, f"{_cell(label)} is at {value} ({_cell(detail)})")
             for label, level, value, detail in _host_metrics(host) if level in (WARN, BAD)]
    temps = host.get("temperatures") or []
    cores = [t for t in temps if t.get("kind") == "cpu"]
    hottest = max(cores, key=lambda t: _num(t.get("celsius")) or 0, default=None)
    for temp in temps:
        if temp.get("kind") == "cpu" and temp is not hottest:
            continue  # one alert covers all cores
        level = _temp_level(temp)
        if level in (WARN, BAD):
            notes.append((level, f"Temperature {_cell(temp.get('name'))} is {_cell(temp.get('celsius'))} °C"))
    memory = (host.get("memory") or {}).get("percent", "-")
    return _status(notes, f"CPU {host.get('cpu_percent', '-')}%, memory {memory}%, up {host.get('uptime') or '-'}")


def _host(raw: dict) -> str:
    host = raw.get("host") or {}
    metrics = _host_metrics(host)
    facts = [
        ["Hostname", _bold(host.get("hostname") or "-")],
        *[[label, host[key]] for label, key in
          (("System", "os"), ("Kernel", "kernel"), ("Server time", "time")) if host.get(key)],
        ["Uptime", host.get("uptime")],
        ["Load (1, 5, 15 min)", " / ".join(str(v) for v in host.get("load") or [])],
        *([["Processes", _count(host["processes"])]] if host.get("processes") else []),
    ] + [[label, Md(f"{value} · {_cell(detail)}")] for label, _, value, detail in metrics if not label.startswith("Disk ")]
    if raw.get("updates"):
        level, headline, _ = _updates_status(raw)
        facts.append(["Updates", Md(f"{level} [{_cell(headline)}](updates.md)")])
    disks = [[_bold(d.get("mount")), d.get("fstype"), _usage(d.get("percent")), _bytes(d.get("used")),
              _bytes(_disk_free(d)), _bytes(d.get("total"))]
             for d in host.get("disks") or []]
    body = _section("Disks", _table(["Mount", "Type", "Usage", ">Used", ">Free", ">Total"], disks, "No disks."))
    temps = [[t.get("name"), _badge(_temp_level(t), f"{t.get('celsius')} °C")]
             for t in host.get("temperatures") or []]
    if temps:
        body += _section("Temperatures", _table(["Sensor", "Temperature"], temps))
    users = [u for u in _items(raw.get("summary") or {}, "users") if u.get("login")]
    users.sort(key=lambda u: (not u.get("online"), str(u.get("name"))))
    rows = [[_bold(u.get("name")), _badge(OK, "online") if u.get("online") else _badge(IDLE, "offline"),
             u.get("sessions"), u.get("last_login")] for u in users]
    body += _section("Users", _table(["Name", "State", "Sessions", "Last login"], rows, "No login users."))
    return _page("Host", raw, _host_status(raw), facts, body)


# ---------- nginx ----------

def _parse_nginx(raw: dict) -> tuple[list[dict], list[dict], list[str]]:
    access, errors, other = [], [], []
    for line in (raw.get("nginxLogs") or {}).get("lines") or []:
        match = ACCESS_RE.match(line)
        if match:
            entry = match.groupdict()
            try:
                entry["time"] = datetime.strptime(entry["time"], "%d/%b/%Y:%H:%M:%S %z").strftime("%Y-%m-%d %H:%M:%S")
            except ValueError:
                pass
            entry["req"] = re.sub(r" HTTP/[\d.]+$", "", entry["req"])
            entry["status"] = int(entry["status"])
            site = re.match(r"https?://([^/]+)", entry.get("ref") or "")
            entry["site"] = site.group(1) if site else ""
            access.append(entry)
            continue
        match = ERROR_RE.match(line)
        if match:
            entry = match.groupdict()
            entry["time"] = entry["time"].replace("/", "-")
            errors.append(entry)
        else:
            other.append(line)
    return access, errors, other


def _http_level(status: int) -> str:
    return BAD if status >= 500 else WARN if status >= 400 else INFO if status >= 300 else OK


def _error_level(level: str) -> str:
    return BAD if level in ("error", "crit", "alert", "emerg") else WARN if level == "warn" else INFO


def _nginx_status(raw: dict) -> tuple:
    access, errors, _ = _parse_nginx(raw)
    server = sum(1 for e in access if e["status"] >= 500)
    client = sum(1 for e in access if 400 <= e["status"] < 500)
    severe = sum(1 for e in errors if _error_level(e["level"]) == BAD)
    notes = []
    if server:
        notes.append((BAD, f"Nginx returned {_plural(server, 'server error')} (5xx)."))
    if severe:
        notes.append((WARN, f"Nginx error log has {_plural(severe, 'error')}."))
    return _status(notes, f"{_plural(len(access), 'request')}, {server} server and {client} client errors")


def _nginx(raw: dict) -> str:
    access, errors, other = _parse_nginx(raw)
    total = len(access)
    classes = Counter(e["status"] // 100 for e in access)
    labels = {1: "1xx info", 2: "2xx success", 3: "3xx redirect", 4: "4xx client error", 5: "5xx server error"}
    facts = [["Requests", _bold(_count(total))], ["Period", _period(access)],
             ["Unique clients", _count(len({e["ip"] for e in access}))],
             ["Traffic sent", _bytes(sum(_num(e["size"]) or 0 for e in access))]]
    facts += [[labels[c], Md(f"{_badge(_http_level(c * 100), _count(classes[c]))} {_share(classes[c], total)}")]
              for c in (2, 3, 4, 5)]
    if errors:
        facts.append(["Error log entries", _badge(_worst(_error_level(e["level"]) for e in errors), len(errors))])

    body: list[str] = []
    if errors:
        body += _section("Error log", _table(["Time", "Level", "Message"], [
            [e["time"], _badge(_error_level(e["level"]), e["level"]), _code(e["msg"], 200)]
            for e in reversed(errors[-RECENT_LIMIT:])]))
    failed = [e for e in access if e["status"] >= 400]
    if failed:
        keys = [(e["status"], e["req"], e["site"]) for e in failed]
        last = dict(zip(keys, failed))
        ordered = sorted(Counter(keys).items(), key=lambda kv: (kv[0][0] < 500, -kv[1]))[:25]
        body += _section("Failed requests", _table(
            ["Status", ">Count", "Request", "Referrer", "Last client", "Last seen"], [
                [_badge(_http_level(k[0]), k[0]), _count(n), _code(k[1], 90), _code(k[2]),
                 _code(last[k]["ip"]), last[k]["time"]] for k, n in ordered]))
    if access:
        clients = Counter(e["ip"] for e in access)
        client_errors = Counter(e["ip"] for e in failed)
        agents = {e["ip"]: e.get("agent") for e in access}
        body += _section("Top clients", _table(["Client", ">Requests", "Share", ">Errors", "User agent"], [
            [_code(ip), _count(n), _share(n, total), _badge(WARN, client_errors[ip]) if client_errors[ip] else "0",
             _code(agents[ip], 50)] for ip, n in clients.most_common(10)]))
        paths = Counter(e["req"] for e in access)
        body += _section("Top requests", _table(["Request", ">Count", "Share"], [
            [_code(r, 90), _count(n), _share(n, total)] for r, n in paths.most_common(10)]))
        recent = access[-RECENT_LIMIT:][::-1]
        body += _section(f"Latest {len(recent)} requests", _table(["Time", "Status", "Client", "Request", ">Size"], [
            [e["time"], _badge(_http_level(e["status"]), e["status"]), _code(e["ip"]), _code(e["req"], 90),
             _bytes(e["size"])] for e in recent]))
    if other:
        body += _section("Other lines", ["````", *[line.replace("````", "'''") for line in other], "````", ""])
    if not body:
        body = ["No nginx log lines.", ""]
    return _page("Nginx", raw, _nginx_status(raw), facts, body)


# ---------- updates ----------

def _is_security(package: dict) -> bool:
    return "security" in str(package.get("suite") or "")


def _updates_status(raw: dict) -> tuple:
    payload = raw.get("updates") or {}
    packages = payload.get("packages") or []
    security = sum(1 for p in packages if _is_security(p))
    notes = []
    if security:
        notes.append((WARN, f"{_plural(security, 'security update')} available."))
    if payload.get("rebootRequired"):
        why = "; ".join(_cell(r) for r in payload.get("rebootReasons") or [])
        notes.append((WARN, f"The server needs a reboot: {why}." if why else "The server needs a reboot."))
    if not packages:
        return _status(notes, "System is up to date")
    return _status(notes, f"{_plural(len(packages), 'update')}, {security} security", INFO)


def _updates(raw: dict) -> str:
    payload = raw.get("updates") or {}
    packages = sorted(payload.get("packages") or [], key=lambda p: (not _is_security(p), str(p.get("name"))))
    security = sum(1 for p in packages if _is_security(p))
    facts = [
        ["Available updates", _bold(len(packages))],
        ["Security", _badge(WARN if security else OK, security)],
        ["Other", _badge(INFO if len(packages) - security else IDLE, len(packages) - security)],
        ["Reboot required", _badge(WARN, "yes") if payload.get("rebootRequired") else _badge(OK, "no")],
    ]
    rows = [[_badge(WARN, "security") if _is_security(p) else _badge(INFO, "regular"), _bold(p.get("name")),
             _code(p.get("current")), _code(p.get("candidate")),
             ", ".join(dict.fromkeys(str(p.get("suite") or "").split(",")))] for p in packages]
    body = _section("Packages", _table(["Type", "Package", "Installed", "Available", "Suite"], rows, "No package updates."))
    if packages:
        body += ["Install them with `jarops updates install`.", ""]
    return _page("Updates", raw, _updates_status(raw), facts, body)


# ---------- commands ----------

def _commands_status(raw: dict) -> tuple:
    items = _items(raw, "commands")
    failed = [i for i in items if not i.get("ok")]
    notes = []
    if items and not items[0].get("ok"):
        notes.append((BAD, f"The latest command {_code(items[0].get('command'))} failed."))
    headline = f"{_plural(len(items), 'command')}, {len(failed)} failed"
    return _status(notes, headline, INFO if failed else OK)


def _commands(raw: dict) -> str:
    items = _items(raw, "commands")
    failed = sum(1 for i in items if not i.get("ok"))
    facts = [
        ["Commands", _bold(len(items))],
        ["Succeeded", _badge(OK, len(items) - failed)],
        ["Failed", _badge(BAD if failed else IDLE, failed)],
        ["Latest", f"{items[0].get('command')} at {_time(items[0].get('time'))}" if items else "-"],
    ]
    rows = [[_badge(OK, "ok") if i.get("ok") else _badge(BAD, "failed"), _time(i.get("time")),
             _bold(i.get("command")), i.get("source"), _code(i.get("target")), i.get("detail")] for i in items]
    body = _section("History", _table(["Result", "Time", "Command", "Source", "Target", "Detail"], rows,
                                      "No command log entries."))
    return _page("Commands", raw, _commands_status(raw), facts, body)


# ---------- apply ----------

def _apply_status(raw: dict) -> tuple:
    status = raw.get("applyStatus") or {}
    if status.get("ok") is None:
        return _status([], "No apply recorded yet", IDLE)
    when = _time(status.get("finished") or status.get("started"))
    notes = []
    if not status.get("ok"):
        notes.append((BAD, f"Apply failed: {_cell(status.get('error') or 'unknown error')}"))
    if status.get("rollback_error"):
        notes.append((BAD, f"Rollback failed: {_cell(status['rollback_error'])}"))
    skipped = (status.get("certbot") or {}).get("skipped") or []
    if skipped:
        notes.append((WARN, f"Certbot renewal was not migrated for {_cell(', '.join(skipped))}."))
    return _status(notes, f"{'Succeeded' if status.get('ok') else 'Failed'} at {when}")


def _apply(raw: dict) -> str:
    status = raw.get("applyStatus") or {}
    started, finished = _parse_time(status.get("started")), _parse_time(status.get("finished"))
    ok = status.get("ok")
    facts = [
        ["Result", _badge(IDLE, "unknown") if ok is None else _badge(OK, "succeeded") if ok else _badge(BAD, "failed")],
        ["Started", _time(status.get("started"))],
        ["Finished", _time(status.get("finished"))],
        ["Duration", f"{(finished - started).total_seconds():.0f} s" if started and finished else "-"],
        ["Source", _code(status.get("data"))],
        ["Backup", _code(status.get("backup"))],
    ]
    body: list[str] = []
    api = status.get("api") or {}
    if api:
        body += _section("API", _table(["Setting", "Value"], [
            ["Service", _code(api.get("service"))], ["Data", _code(api.get("data"))],
            ["Token file", _code(api.get("tokenFile"))]]))
    certbot = status.get("certbot") or {}
    if certbot:
        rows = [[_badge(WARN, "skipped"), c] for c in certbot.get("skipped") or []]
        rows += [[_badge(OK, "migrated to webroot"), c] for c in certbot.get("migrated") or []]
        body += _section("Certificates", [f"Renewal hook: {_code(certbot.get('hook'))}", ""] + _table(
            ["Renewal", "Certificate"], rows, "No certificate renewals needed changes."))
    return _page("Last apply", raw, _apply_status(raw), facts, body)


# ---------- overview ----------

REPORTS = {
    "apply": [("apply.md", "Last apply", _apply_status, _apply)],
    "host": [("host.md", "Host", _host_status, _host)],
    "containers": [("containers.md", "Containers", _containers_status, _containers)],
    "nginx": [("nginx.md", "Nginx", _nginx_status, _nginx)],
    "firewall": [("firewall.md", "Firewall", _firewall_status, _firewall),
                 ("incidents.md", "Incidents", _incidents_status, _incidents)],
    "updates": [("updates.md", "Updates", _updates_status, _updates)],
    "commands": [("commands.md", "Commands", _commands_status, _commands)],
}


def _overview(raw: dict, parts: list[str]) -> str:
    rows, notes = [], []
    for part, reports in REPORTS.items():
        if part not in parts:
            continue
        for name, title, status, _ in reports:
            icon, headline, found = status(raw)
            link = f"[{title}]({name})"
            rows.append([Md(icon), Md(f"**{link}**"), headline])
            notes += [(level, f"{link}: {text}") for level, text in found]
    overall = _worst(n[0] for n in notes)
    verdict = {OK: "Everything looks good", WARN: "Some things need attention", BAD: "Problems found"}[overall]
    hostname = (raw.get("host") or {}).get("hostname")
    lines = [
        f"# {overall} Server overview" + (f": {_cell(hostname)}" if hostname else ""),
        "",
        f"> **{verdict}**" + (f" ({len(notes)})" if notes else ""),
        "",
        f"Pulled {_time(raw.get('pulled'))} from {_cell(raw.get('url'))} · [raw data](../raw.json)",
        "",
    ]
    lines += _section("Summary", _table(["", "Area", "Status"], rows))
    lines += _attention(notes)
    if "firewall" in parts:
        suspicious = _group_incidents([i for i in _items(raw, "incidents") if _from_container(i)])
        if suspicious:
            lines += _section("Blocked connections from containers", _group_table(suspicious[:10]))
    if "host" in parts:
        metrics = _host_metrics(raw.get("host") or {})
        if metrics:
            lines += _section("Resources", _table(["Resource", "Usage", "Detail"],
                                                  [[m[0], m[2], m[3]] for m in metrics]))
    if "firewall" in parts:
        items = _items(raw, "incidents")
        if items:
            services = Counter(_service(i) for i in items)
            lines += _section("Most blocked services", _table(["Service", ">Drops", "Share"], [
                [s, _count(n), _share(n, len(items))] for s, n in services.most_common(5)]))
            outside = _group_incidents([i for i in items if _origin(i) == "internet"])[:5]
            if outside:
                lines += _section("Top blocked flows from the internet", _group_table(outside))
    lines.append(f"{OK} ok · {INFO} info · {WARN} warning · {BAD} problem · {IDLE} inactive")
    return "\n".join(lines) + "\n"


def _plain(text: str) -> str:
    text = re.sub(r"`[█░]+`\s*", "", text)
    text = re.sub(f"[{OK}{WARN}{BAD}{INFO}{IDLE}] ?", "", text).replace("**", "").replace("`", "")
    return html.unescape(re.sub(r"\\(.)", r"\1", text))


def summarize(raw: dict, parts: list[str]) -> dict:
    """Plain-text version of the overview for the terminal."""
    names = {OK: "ok", WARN: "warn", BAD: "bad", INFO: "info", IDLE: "idle"}
    areas, notes = [], []
    for part, reports in REPORTS.items():
        if part in parts:
            for _, title, status, _ in reports:
                icon, headline, found = status(raw)
                areas.append((names[icon], title, headline))
                notes += [(level, title, _plain(text)) for level, text in found]
    notes.sort(key=lambda n: -RANK[n[0]])
    return {
        "host": (raw.get("host") or {}).get("hostname") or "",
        "level": names[_worst(n[0] for n in notes)],
        "areas": areas,
        "notes": [(names[level], title, text) for level, title, text in notes],
    }


def render_reports(raw: dict, parts: list[str]) -> dict[str, str]:
    reports = {"overview.md": _overview(raw, parts)}
    for part in parts:
        for name, _, _, render in REPORTS[part]:
            reports[name] = render(raw)
    return reports
