"""Read-only host observation: firewall logs, containers and system info."""

from __future__ import annotations

import ipaddress
import json
import os
import platform
import re
import socket
import subprocess
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

try:
    import pwd
except ImportError:
    pwd = None

SERVER_IP = os.environ.get("JAROPS_SERVER_IP", "")
GEO_SET = os.environ.get("JAROPS_GEO_SET", "")
DEMO = os.environ.get("JAROPS_API_DEMO", "") == "1"
INCIDENT_PAGE_SIZE = 100
INCIDENT_LOAD_CAP = 100000
COLLECT_CACHE_S = 20
_COLLECT_CACHE: dict = {"at": 0.0, "data": None}
_DOCKER_ADDR_CACHE: dict = {"at": 0.0, "by_ip": None, "gateways": None}
OWNER_CACHE = Path("/var/lib/jarops/out-owners.json")
SS_PROC_RE = re.compile(r'users:\(\("([^"]+)",pid=(\d+)')
DOCKER_CG_RE = re.compile(r"docker[/-]([0-9a-f]{12,64})")
SERVICE_CG_RE = re.compile(r"/([^/]+\.service)(?:/|$)")


def configure(*, server_ip: str = "", geo_set: str = "", demo: bool | None = None) -> None:
    global SERVER_IP, GEO_SET, DEMO
    if server_ip:
        SERVER_IP = server_ip
    if geo_set:
        GEO_SET = geo_set
    if demo is not None:
        DEMO = demo


def run(cmd: list[str], timeout: int = 12) -> str:
    try:
        proc = subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return ""
    return proc.stdout or ""


DROP_RE = re.compile(
    r"nft-drop-(?P<kind>in|fwd|out|geo):\s+(?P<body>.*)$"
)
FIELD_RE = re.compile(r"\b([A-Z]+)=([^\s]+)")
COUNTER_RE = re.compile(
    r"counter packets (?P<packets>\d+) bytes (?P<bytes>\d+)"
)


def demo_payload() -> dict:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    incidents = [
        {
            "time": now,
            "kind": "in",
            "src": "203.0.113.10",
            "dst": "203.0.113.10",
            "proto": "TCP",
            "sport": "54321",
            "dport": "22",
            "iface": "eth0",
        },
        {
            "time": now,
            "kind": "fwd",
            "src": "198.51.100.20",
            "dst": "172.18.0.4",
            "proto": "TCP",
            "sport": "44112",
            "dport": "5438",
            "iface": "eth0",
        },
        {
            "time": now,
            "kind": "out",
            "src": "203.0.113.10",
            "dst": "192.0.2.88",
            "proto": "TCP",
            "sport": "40122",
            "dport": "8080",
            "iface": "eth0",
            "uid": "1000",
            "owner": "curl · user demo · service demo.service",
        },
        {
            "time": now,
            "kind": "geo",
            "src": "95.215.108.62",
            "dst": "203.0.113.10",
            "proto": "TCP",
            "sport": "51222",
            "dport": "443",
            "iface": "eth0",
        },
    ]
    kinds = ("in", "fwd", "out", "geo")
    for index in range(120):
        kind = kinds[index % 4]
        incidents.append(
            {
                "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "kind": kind,
                "src": "203.0.113.10" if kind == "out" else f"203.0.113.{(index % 50) + 10}",
                "dst": "192.0.2.88" if kind == "out" else "203.0.113.10",
                "proto": "UDP" if index % 2 else "TCP",
                "sport": str(40000 + index),
                "dport": "25" if kind == "out" else "443",
                "iface": "eth0",
                "owner": "curl · user demo · service demo.service" if kind == "out" else "",
            }
        )
    rules = {
        "input": {
            "policy": "drop",
            "rules": [
                {"text": "ct state established,related counter accept", "packets": 184220, "bytes": 99211002, "action": "accept"},
                {"text": "udp dport 51820 counter accept", "packets": 8421, "bytes": 1200441, "action": "accept"},
                {"text": "ip saddr 203.0.113.20 tcp dport 22 counter accept", "packets": 318, "bytes": 40221, "action": "accept"},
                {"text": "tcp dport { 80, 443 } counter accept", "packets": 55210, "bytes": 44100211, "action": "accept"},
                {"text": "limit rate 5/second burst 10 packets log prefix nft-drop-in:", "packets": 0, "bytes": 0, "action": "log"},
                {"text": "counter drop", "packets": 1266, "bytes": 81220, "action": "drop"},
            ],
        },
        "forward": {
            "policy": "drop",
            "rules": [
                {"text": "ct state established,related counter accept", "packets": 220441, "bytes": 188220441, "action": "accept"},
                {"text": "ip saddr 172.16.0.0/12 ip daddr 172.16.0.0/12 counter accept", "packets": 44102, "bytes": 8822001, "action": "accept"},
                {"text": "counter drop", "packets": 904, "bytes": 54012, "action": "drop"},
            ],
        },
        "output": {
            "policy": "drop",
            "rules": [
                {"text": "ct state established,related counter accept", "packets": 190002, "bytes": 120441002, "action": "accept"},
                {"text": "tcp dport { 53, 80, 443 } counter accept", "packets": 12004, "bytes": 2204410, "action": "accept"},
                {"text": "limit rate 5/second burst 10 packets log prefix nft-drop-out: flags skuid", "packets": 0, "bytes": 0, "action": "log"},
                {"text": "counter drop", "packets": 17, "bytes": 1022, "action": "drop"},
            ],
        },
    }
    containers = {
        "available": True,
        "error": "",
        "items": [
            {
                "id": "a5f47b5ec3aa",
                "name": "example-app",
                "image": "example/app:1.0",
                "state": "running",
                "status": "Up 2 hours",
                "health": "",
                "ports": "",
                "networks": "host",
                "created": "2026-12-28 10:12:00 +0100 CET",
                "running_for": "2 hours ago",
            },
            {
                "id": "b81c22d90111",
                "name": "portainer",
                "image": "portainer/portainer-ce",
                "state": "running",
                "status": "Up 5 days (healthy)",
                "health": "healthy",
                "ports": "127.0.0.1:9443->9443/tcp",
                "networks": "bridge",
                "created": "2026-12-20 08:00:00 +0100 CET",
                "running_for": "5 days ago",
            },
            {
                "id": "c19aa0044e02",
                "name": "old-worker",
                "image": "alpine:3.20",
                "state": "exited",
                "status": "Exited (0) 3 days ago",
                "health": "",
                "ports": "",
                "networks": "bridge",
                "created": "2026-12-10 12:00:00 +0100 CET",
                "running_for": "3 weeks ago",
            },
        ],
    }
    users = {
        "available": True,
        "error": "",
        "items": [
            {
                "name": "root",
                "uid": "0",
                "gid": "0",
                "group": "root",
                "groups": "root",
                "gecos": "root",
                "home": "/root",
                "shell": "/bin/bash",
                "login": True,
                "online": True,
                "sessions": "pts/0 from 203.0.113.20",
                "last_login": "2026-12-28 12:10",
            },
            {
                "name": "demo",
                "uid": "1000",
                "gid": "1000",
                "group": "demo",
                "groups": "demo, sudo",
                "gecos": "Demo",
                "home": "/home/demo",
                "shell": "/bin/bash",
                "login": True,
                "online": False,
                "sessions": "",
                "last_login": "2026-12-27 21:04",
            },
            {
                "name": "www-data",
                "uid": "33",
                "gid": "33",
                "group": "www-data",
                "groups": "www-data",
                "gecos": "www-data",
                "home": "/var/www",
                "shell": "/usr/sbin/nologin",
                "login": False,
                "online": False,
                "sessions": "",
                "last_login": "never",
            },
        ],
    }
    enrich_forward_owners(incidents)
    return build_view(
        incidents,
        rules,
        geo_networks=14226,
        source="demo",
        containers=containers,
        users=users,
        host=demo_host(),
    )


def parse_drop_line(line: str) -> dict | None:
    match = DROP_RE.search(line)
    if not match:
        return None
    fields = dict(FIELD_RE.findall(match.group("body")))
    time = line.split(" nft-drop-", 1)[0].strip()
    if "T" in time:
        time = time.replace("T", " ")[:19]
    return {
        "time": time,
        "kind": match.group("kind"),
        "src": fields.get("SRC", ""),
        "dst": fields.get("DST", ""),
        "proto": fields.get("PROTO", ""),
        "sport": fields.get("SPT", ""),
        "dport": fields.get("DPT", ""),
        "iface": fields.get("IN") or fields.get("OUT") or "",
        "uid": fields.get("UID") or fields.get("SKUID") or "",
        "owner": "",
    }


def load_incidents() -> tuple[list[dict], dict]:
    text = run(
        [
            "journalctl",
            "-k",
            "--since",
            "7 days ago",
            "--grep",
            "nft-drop-",
            "-o",
            "short-iso",
            "--no-pager",
        ],
        timeout=90,
    )
    if not text:
        text = run(
            [
                "journalctl",
                "-k",
                "--since",
                "7 days ago",
                "-o",
                "short-iso",
                "--no-pager",
            ],
            timeout=90,
        )
    if not text:
        for path in ("/var/log/kern.log", "/var/log/syslog"):
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
                break
            except OSError:
                continue
    incidents = []
    for line in text.splitlines():
        item = parse_drop_line(line)
        if item:
            incidents.append(item)
    incidents.reverse()
    truncated = len(incidents) > INCIDENT_LOAD_CAP
    incidents = incidents[:INCIDENT_LOAD_CAP]
    return incidents, {
        "incident_truncated": truncated,
        "incident_oldest": incidents[-1]["time"] if incidents else "",
        "incident_newest": incidents[0]["time"] if incidents else "",
    }


def username_for_uid(uid: str) -> str:
    if not uid:
        return ""
    if pwd is None:
        return f"UID {uid}"
    try:
        return pwd.getpwuid(int(uid)).pw_name
    except (KeyError, ValueError, TypeError, OverflowError):
        return f"UID {uid}"


def split_ss_endpoint(value: str) -> tuple[str, str]:
    text = (value or "").strip()
    if text.startswith("["):
        host, _, port = text[1:].partition("]:")
        return host, port
    if text.count(":") == 1:
        host, port = text.split(":", 1)
        return host, port
    if ":" in text:
        host, port = text.rsplit(":", 1)
        return host, port
    return text, ""


def docker_name_map() -> dict[str, str]:
    names: dict[str, str] = {}
    text = run(["docker", "ps", "-a", "--no-trunc", "--format", "{{.ID}} {{.Names}}"], timeout=10)
    for line in text.splitlines():
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        names[parts[0]] = parts[1]
        names[parts[0][:12]] = parts[1]
    return names


def process_origin(pid: str, docker_names: dict[str, str]) -> dict:
    info = {"pid": pid, "comm": "", "user": "", "uid": "", "service": "", "container": ""}
    try:
        status = Path(f"/proc/{pid}/status").read_text(encoding="utf-8", errors="replace")
    except OSError:
        status = ""
    for line in status.splitlines():
        if line.startswith("Name:"):
            info["comm"] = line.split(":", 1)[1].strip()
        elif line.startswith("Uid:"):
            uid = line.split()[1]
            info["uid"] = uid
            info["user"] = username_for_uid(uid)
    try:
        cgroup = Path(f"/proc/{pid}/cgroup").read_text(encoding="utf-8", errors="replace")
    except OSError:
        cgroup = ""
    docker_match = DOCKER_CG_RE.search(cgroup)
    if docker_match:
        cid = docker_match.group(1)
        info["container"] = docker_names.get(cid) or docker_names.get(cid[:12]) or cid[:12]
    service_match = SERVICE_CG_RE.search(cgroup)
    if service_match and not info["container"]:
        info["service"] = service_match.group(1)
    return info


def format_owner(info: dict | None) -> str:
    if not info:
        return ""
    parts = []
    name = info.get("comm") or info.get("service") or ""
    if name:
        parts.append(name)
    user = info.get("user") or ""
    uid = info.get("uid") or ""
    if user:
        parts.append(f"user {user}")
    elif uid:
        parts.append(f"UID {uid}")
    if info.get("service") and info.get("service") != name:
        parts.append(f"service {info['service']}")
    if info.get("container"):
        parts.append(f"container {info['container']}")
    return " · ".join(parts)


def load_socket_owners() -> dict:
    text = run(["ss", "-H", "-tunap"], timeout=8)
    docker_names = docker_name_map()
    by_port: dict[tuple[str, str], dict] = {}
    by_tuple: dict[tuple[str, str, str, str, str], dict] = {}
    proc_cache: dict[str, dict] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 6 or parts[0] not in {"tcp", "udp"}:
            continue
        proto = parts[0].upper()
        local_ip, local_port = split_ss_endpoint(parts[4])
        remote_ip, remote_port = split_ss_endpoint(parts[5])
        match = SS_PROC_RE.search(line)
        if not match or not local_port:
            continue
        pid = match.group(2)
        if pid not in proc_cache:
            origin = process_origin(pid, docker_names)
            if not origin.get("comm"):
                origin["comm"] = match.group(1)
            proc_cache[pid] = origin
        owner = dict(proc_cache[pid])
        by_port[(proto, local_port)] = owner
        if remote_port and remote_port != "*":
            by_tuple[(proto, local_ip, local_port, remote_ip, remote_port)] = owner
    return {"by_port": by_port, "by_tuple": by_tuple}


def owner_cache_key(item: dict) -> str:
    return "|".join(
        [
            item.get("proto") or "",
            item.get("sport") or "",
            item.get("dst") or "",
            item.get("dport") or "",
        ]
    )


def owner_port_key(item: dict) -> str:
    return f"{item.get('proto') or ''}|{item.get('sport') or ''}"


def load_owner_cache() -> dict:
    try:
        raw = json.loads(OWNER_CACHE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return raw if isinstance(raw, dict) else {}


def save_owner_cache(cache: dict) -> None:
    try:
        OWNER_CACHE.parent.mkdir(parents=True, exist_ok=True)
        OWNER_CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    except OSError:
        return


def stable_sport(port: str) -> bool:
    try:
        return 0 < int(port) < 32768
    except ValueError:
        return False


def enrich_outbound_owners(incidents: list[dict]) -> None:
    sockets = load_socket_owners()
    cache = load_owner_cache()
    changed = False
    for item in incidents:
        if item.get("kind") != "out":
            item["owner"] = item.get("owner") or ""
            continue
        owner = None
        tuple_key = (
            item.get("proto") or "",
            item.get("src") or "",
            item.get("sport") or "",
            item.get("dst") or "",
            item.get("dport") or "",
        )
        live = sockets["by_tuple"].get(tuple_key) or sockets["by_port"].get(
            (item.get("proto") or "", item.get("sport") or "")
        )
        if live:
            owner = dict(live)
            cache[owner_cache_key(item)] = owner
            if stable_sport(item.get("sport") or ""):
                cache[owner_port_key(item)] = owner
            changed = True
        elif owner_cache_key(item) in cache:
            owner = cache[owner_cache_key(item)]
        elif stable_sport(item.get("sport") or "") and owner_port_key(item) in cache:
            owner = cache[owner_port_key(item)]
        if item.get("uid"):
            owner = dict(owner or {})
            owner.setdefault("uid", item["uid"])
            owner.setdefault("user", username_for_uid(item["uid"]))
        item["owner"] = format_owner(owner) or "unknown"
    if changed:
        save_owner_cache(cache)


def parse_rules(nft_text: str) -> dict:
    chains: dict[str, dict] = {}
    current = None
    for raw in nft_text.splitlines():
        line = raw.strip()
        if line.startswith("chain "):
            current = line.split()[1]
            chains[current] = {"policy": "drop", "rules": []}
            continue
        if current is None:
            continue
        if line.startswith("type filter"):
            policy = "drop" if "policy drop" in line else "accept"
            chains[current]["policy"] = policy
            continue
        if line in {"}", ""} or line.startswith("table ") or line.startswith("set "):
            if line == "}":
                current = None
            continue
        if line.startswith("flags ") or line.startswith("auto-merge") or line.startswith("type ipv4"):
            continue
        packets = 0
        bytes_ = 0
        counter = COUNTER_RE.search(line)
        if counter:
            packets = int(counter.group("packets"))
            bytes_ = int(counter.group("bytes"))
        action = "other"
        if re.search(r"\baccept\b", line):
            action = "accept"
        elif re.search(r"\bdrop\b", line):
            action = "drop"
        elif " log " in f" {line} " or line.startswith("limit rate"):
            action = "log"
        chains[current]["rules"].append(
            {
                "text": COUNTER_RE.sub("counter", line),
                "packets": packets,
                "bytes": bytes_,
                "action": action,
            }
        )
    return chains


def load_rules() -> tuple[dict, int]:
    text = run(["nft", "list", "table", "inet", "filter"])
    geo_count = 0
    if GEO_SET:
        geo = run(["nft", "list", "set", "inet", "filter", GEO_SET])
        geo_count = len(re.findall(r"\d+\.\d+\.\d+\.\d+", geo))
    return parse_rules(text), geo_count


def container_health(status: str) -> str:
    lowered = status.lower()
    if "(unhealthy)" in lowered:
        return "unhealthy"
    if "(healthy)" in lowered:
        return "healthy"
    if "health: starting" in lowered or "(starting)" in lowered:
        return "starting"
    return ""


def load_containers() -> dict:
    text = run(["docker", "ps", "-a", "--format", "{{json .}}"], timeout=15)
    items = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            raw = json.loads(line)
        except json.JSONDecodeError:
            continue
        status = str(raw.get("Status") or "")
        items.append(
            {
                "id": str(raw.get("ID") or "")[:12],
                "name": str(raw.get("Names") or ""),
                "image": str(raw.get("Image") or ""),
                "state": str(raw.get("State") or "").lower(),
                "status": status,
                "health": container_health(status),
                "ports": str(raw.get("Ports") or ""),
                "networks": str(raw.get("Networks") or ""),
                "created": str(raw.get("CreatedAt") or ""),
                "running_for": str(raw.get("RunningFor") or ""),
            }
        )
    if not items:
        version = run(["docker", "info", "--format", "{{.ServerVersion}}"], timeout=8).strip()
        if not version:
            return {"available": False, "error": "Docker is not available.", "items": []}
    items.sort(key=lambda item: (0 if item["state"] == "running" else 1, item["name"].lower()))
    return {"available": True, "error": "", "items": items}


def load_docker_addresses() -> dict:
    now = time.time()
    cached_ips = _DOCKER_ADDR_CACHE.get("by_ip")
    if cached_ips is not None and now - float(_DOCKER_ADDR_CACHE.get("at") or 0) < COLLECT_CACHE_S:
        return _DOCKER_ADDR_CACHE
    by_ip: dict[str, dict] = {}
    gateways: dict[str, str] = {}
    if DEMO:
        by_ip["172.18.0.4"] = {
            "name": "portainer",
            "network": "bridge",
            "id": "b81c22d90111",
        }
        gateways["172.18.0.1"] = "bridge"
    else:
        ids = run(["docker", "ps", "-q"], timeout=10).split()
        if ids:
            try:
                inspected = json.loads(run(["docker", "inspect", *ids], timeout=20) or "[]")
            except json.JSONDecodeError:
                inspected = []
            if isinstance(inspected, list):
                for item in inspected:
                    if not isinstance(item, dict):
                        continue
                    name = str(item.get("Name") or "").lstrip("/")
                    networks = ((item.get("NetworkSettings") or {}).get("Networks") or {})
                    if not isinstance(networks, dict):
                        continue
                    for network, info in networks.items():
                        if not isinstance(info, dict):
                            continue
                        for key in ("IPAddress", "GlobalIPv6Address"):
                            addr = str(info.get(key) or "").strip()
                            if not addr:
                                continue
                            by_ip[addr] = {
                                "name": name,
                                "network": str(network),
                                "id": str(item.get("Id") or "")[:12],
                            }
        net_ids = run(["docker", "network", "ls", "-q"], timeout=8).split()
        if net_ids:
            try:
                networks = json.loads(run(["docker", "network", "inspect", *net_ids], timeout=15) or "[]")
            except json.JSONDecodeError:
                networks = []
            if isinstance(networks, list):
                for network in networks:
                    if not isinstance(network, dict):
                        continue
                    net_name = str(network.get("Name") or "")
                    for cfg in ((network.get("IPAM") or {}).get("Config") or []):
                        if not isinstance(cfg, dict):
                            continue
                        gateway = str(cfg.get("Gateway") or "").strip()
                        if gateway:
                            gateways[gateway] = net_name
    _DOCKER_ADDR_CACHE["at"] = now
    _DOCKER_ADDR_CACHE["by_ip"] = by_ip
    _DOCKER_ADDR_CACHE["gateways"] = gateways
    return _DOCKER_ADDR_CACHE


def docker_container_for_ip(addr: str) -> dict | None:
    if not addr:
        return None
    found = (load_docker_addresses().get("by_ip") or {}).get(addr)
    return dict(found) if isinstance(found, dict) else None


def docker_gateway_for_ip(addr: str) -> str:
    if not addr:
        return ""
    return str((load_docker_addresses().get("gateways") or {}).get(addr) or "")


def forward_owner_label(item: dict) -> str:
    src = docker_container_for_ip(str(item.get("src") or ""))
    dst = docker_container_for_ip(str(item.get("dst") or ""))
    src_name = (src or {}).get("name") or ""
    dst_name = (dst or {}).get("name") or ""
    if src_name and dst_name:
        return f"container {src_name} -> {dst_name}"
    if src_name:
        return f"container {src_name}"
    if dst_name:
        return f"destination container {dst_name}"
    src_gw = docker_gateway_for_ip(str(item.get("src") or ""))
    dst_gw = docker_gateway_for_ip(str(item.get("dst") or ""))
    if src_gw and dst_gw:
        return f"docker gateway {src_gw} -> {dst_gw}"
    if src_gw:
        return f"docker gateway {src_gw}"
    if dst_gw:
        return f"destination docker gateway {dst_gw}"
    return ""


def enrich_forward_owners(incidents: list[dict]) -> None:
    load_docker_addresses()
    for item in incidents:
        if item.get("kind") != "fwd":
            continue
        label = forward_owner_label(item)
        if label:
            item["owner"] = label


NOLOGIN_SHELLS = {
    "",
    "/bin/false",
    "/usr/bin/false",
    "/bin/sync",
    "/sbin/nologin",
    "/usr/sbin/nologin",
}


def parse_passwd(text: str) -> list[dict]:
    users = []
    for line in text.splitlines():
        parts = line.split(":")
        if len(parts) < 7:
            continue
        shell = parts[6]
        users.append(
            {
                "name": parts[0],
                "uid": parts[2],
                "gid": parts[3],
                "gecos": parts[4],
                "home": parts[5],
                "shell": shell,
                "login": shell not in NOLOGIN_SHELLS,
            }
        )
    return users


def parse_groups(text: str) -> tuple[dict[str, str], dict[str, list[str]]]:
    by_gid: dict[str, str] = {}
    members: dict[str, list[str]] = {}
    for line in text.splitlines():
        parts = line.split(":")
        if len(parts) < 4:
            continue
        name, gid = parts[0], parts[2]
        by_gid[gid] = name
        for member in parts[3].split(","):
            member = member.strip()
            if member:
                members.setdefault(member, []).append(name)
    return by_gid, members


def parse_who(text: str) -> dict[str, list[str]]:
    sessions: dict[str, list[str]] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        user, tty = parts[0], parts[1]
        source = ""
        if "(" in line and line.endswith(')'):
            source = line[line.rfind("(") + 1 : -1]
        label = tty if not source else f"{tty} from {source}"
        sessions.setdefault(user, []).append(label)
    return sessions


def parse_lastlog(text: str) -> dict[str, str]:
    last: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip() or line.lower().startswith("username"):
            continue
        name = line.split()[0]
        rest = line[len(name) :].strip()
        if not rest or "Never logged in" in rest or rest.startswith("**"):
            last[name] = "never"
        else:
            last[name] = rest
    return last


def load_users() -> dict:
    passwd = run(["getent", "passwd"])
    if not passwd.strip():
        try:
            passwd = Path("/etc/passwd").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return {"available": False, "error": "User list is not available.", "items": []}
    groups_text = run(["getent", "group"])
    if not groups_text.strip():
        try:
            groups_text = Path("/etc/group").read_text(encoding="utf-8", errors="replace")
        except OSError:
            groups_text = ""
    by_gid, members = parse_groups(groups_text)
    sessions = parse_who(run(["who"]))
    last_login = parse_lastlog(run(["lastlog"], timeout=15))
    items = []
    for user in parse_passwd(passwd):
        group_names = []
        primary = by_gid.get(user["gid"], user["gid"])
        group_names.append(primary)
        for extra in members.get(user["name"], []):
            if extra not in group_names:
                group_names.append(extra)
        online_sessions = sessions.get(user["name"], [])
        items.append(
            {
                **user,
                "group": primary,
                "groups": ", ".join(group_names),
                "online": bool(online_sessions),
                "sessions": ", ".join(online_sessions),
                "last_login": last_login.get(user["name"], "—"),
            }
        )
    items.sort(
        key=lambda item: (
            0 if item["online"] else 1,
            0 if item["login"] else 1,
            item["name"].lower(),
        )
    )
    return {"available": True, "error": "", "items": items}


def _read_text(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def fmt_bytes(value: int) -> str:
    size = float(max(value, 0))
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            if unit == "B":
                return f"{int(size)} {unit}"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{value} B"


def fmt_duration(seconds: float) -> str:
    total = max(int(seconds), 0)
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    parts = []
    if days:
        parts.append(f"{days} d")
    if hours or days:
        parts.append(f"{hours} h")
    parts.append(f"{minutes} min")
    return " ".join(parts)


_CPU_SAMPLE = {"idle": 0, "total": 0}


def _cpu_times() -> tuple[int, int] | None:
    line = _read_text("/proc/stat").splitlines()
    if not line or not line[0].startswith("cpu "):
        return None
    parts = [int(part) for part in line[0].split()[1:] if part.isdigit()]
    if len(parts) < 5:
        return None
    idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
    return idle, sum(parts)


def cpu_percent() -> float | None:
    sample = _cpu_times()
    if sample is None:
        return None
    idle, total = sample
    previous_idle = _CPU_SAMPLE["idle"]
    previous_total = _CPU_SAMPLE["total"]
    if previous_total <= 0:
        time.sleep(0.12)
        sample = _cpu_times()
        if sample is None:
            return None
        previous_idle, previous_total = idle, total
        idle, total = sample
    _CPU_SAMPLE["idle"] = idle
    _CPU_SAMPLE["total"] = total
    delta_total = total - previous_total
    if delta_total <= 0:
        return None
    return round(100 * (1 - (idle - previous_idle) / delta_total), 1)


def _meminfo(text: str) -> dict[str, int]:
    values: dict[str, int] = {}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        number = rest.strip().split()
        if number and number[0].isdigit():
            values[key] = int(number[0]) * 1024
    return values


def memory_pair(text: str, total_key: str, free_key: str) -> dict:
    values = _meminfo(text)
    total = values.get(total_key, 0)
    free = values.get(free_key, 0)
    used = max(total - free, 0)
    percent = round(100 * used / total, 1) if total else 0
    return {"total": total, "used": used, "percent": percent}


def memory_cached(text: str) -> int:
    values = _meminfo(text)
    return sum(values.get(key, 0) for key in ("Buffers", "Cached", "SReclaimable"))


def load_os() -> str:
    fields = {}
    for line in _read_text("/etc/os-release").splitlines():
        key, _, value = line.partition("=")
        fields[key.strip()] = value.strip().strip("\"'")
    name = fields.get("PRETTY_NAME") or fields.get("NAME") or ""
    if fields.get("ID") == "debian":
        # os-release carries only the major version on Debian.
        point = _read_text("/etc/debian_version").strip()
        major = fields.get("VERSION_ID", "")
        if major and re.fullmatch(rf"{re.escape(major)}\.\d+", point):
            name = re.sub(rf"\b{re.escape(major)}\b", point, name, count=1)
    return name


def load_kernel() -> str:
    kernel = f"{platform.release()} ({platform.machine()})"
    build = re.search(r"\bDebian (\S+)", platform.version())
    return f"{kernel}, Debian {build.group(1)}" if build else kernel


def count_processes() -> int:
    try:
        return sum(1 for entry in os.listdir("/proc") if entry.isdigit())
    except OSError:
        return 0


def load_disks() -> list[dict]:
    text = run(["df", "-PT", "-B1"])
    disks = []
    skip = {"tmpfs", "devtmpfs", "overlay", "squashfs", "efivarfs", "proc", "sysfs", "cgroup2"}
    for line in text.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 7 or parts[1] in skip:
            continue
        try:
            total = int(parts[2])
            used = int(parts[3])
            free = int(parts[4])
        except ValueError:
            continue
        # Like df: space reserved for root is not available.
        usable = used + free
        disks.append(
            {
                "mount": " ".join(parts[6:]),
                "fstype": parts[1],
                "total": total,
                "used": used,
                "free": free,
                "percent": round(100 * used / usable, 1) if usable else 0,
            }
        )
    return disks


def _natural(path: Path) -> list:
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", path.name)]


def _celsius(path: Path) -> float | None:
    raw = _read_text(str(path)).strip()
    if not raw.lstrip("-").isdigit():
        return None
    milli = int(raw)
    if milli <= 0 or milli > 150000:
        return None
    return round(milli / 1000, 1)


def _sensors(chip: Path) -> list[tuple[str, float]]:
    found = []
    for sensor in sorted(chip.glob("temp*_input"), key=_natural):
        value = _celsius(sensor)
        if value is not None:
            label = _read_text(str(sensor.with_name(sensor.name.replace("_input", "_label")))).strip()
            found.append((label, value))
    return found


def load_temperatures(hwmon: Path = Path("/sys/class/hwmon"),
                      thermal: Path = Path("/sys/class/thermal")) -> list[dict]:
    cpu, drives, other = [], [], []
    seen = set()
    chips = [(chip, _read_text(str(chip / "name")).strip() or chip.name)
             for chip in sorted(hwmon.glob("hwmon*"), key=_natural)]
    counts = Counter(name for _, name in chips)
    index: Counter = Counter()
    for chip, name in chips:
        sensors = _sensors(chip)
        if not sensors:
            continue
        seen.add(name)
        index[name] += 1
        suffix = f" {index[name]}" if counts[name] > 1 else ""
        device = chip / "device"
        if name == "nvme":
            # temp1 is the composite value; the other sensors are vendor specific.
            model = _read_text(str(device / "model")).strip()
            label = f"Drive {device.resolve().name}" + (f" ({model})" if model else "")
            drives.append({"name": label, "celsius": sensors[0][1], "kind": "nvme"})
        elif name == "drivetemp":
            blocks = sorted((device / "block").glob("*"))
            model = _read_text(str(device / "model")).strip()
            label = f"Drive {blocks[0].name if blocks else chip.name}" + (f" ({model})" if model else "")
            drives.append({"name": label, "celsius": sensors[0][1], "kind": "drive"})
        elif name in {"coretemp", "k10temp", "zenpower", "cpu_thermal"}:
            for label, value in sensors:
                if label.lower().startswith("package"):
                    text = f"CPU{suffix} package"
                elif label.lower().startswith("core"):
                    text = f"CPU{suffix} {label.lower()}"
                else:
                    text = f"CPU{suffix} {label}".strip()
                cpu.append({"name": text, "celsius": value, "kind": "cpu"})
        else:
            for label, value in sensors:
                other.append({"name": f"{name}{suffix} {label}".strip(), "celsius": value, "kind": "other"})
    for zone in sorted(thermal.glob("thermal_zone*"), key=_natural):
        value = _celsius(zone / "temp")
        name = _read_text(str(zone / "type")).strip() or zone.name
        if value is None or name in seen or (name == "x86_pkg_temp" and cpu):
            continue
        other.append({"name": name, "celsius": value, "kind": "other"})
    drives.sort(key=lambda item: _natural(Path(item["name"])))
    return cpu + drives + other


def load_gpus() -> list[dict]:
    gpus = []
    nvidia = run(
        [
            "nvidia-smi",
            "--query-gpu=name,utilization.gpu,temperature.gpu,memory.used,memory.total",
            "--format=csv,noheader,nounits",
        ],
        timeout=8,
    )
    for line in nvidia.splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) < 5 or parts[0] in {"", "NVIDIA-SMI has failed"}:
            continue
        gpus.append(
            {
                "name": parts[0],
                "util": parts[1] if parts[1] not in {"", "[N/A]"} else "",
                "temp": parts[2] if parts[2] not in {"", "[N/A]"} else "",
                "memory": f"{parts[3]} / {parts[4]} MiB",
            }
        )
    if gpus:
        return gpus
    for line in run(["lspci", "-mm"]).splitlines():
        if "VGA" not in line and "3D" not in line and "Display" not in line:
            continue
        quoted = re.findall(r'"([^"]*)"', line)
        name = " ".join(part for part in quoted[2:4] if part) if len(quoted) >= 3 else line
        gpus.append({"name": name or "GPU", "util": "", "temp": "", "memory": ""})
    return gpus


def load_host() -> dict:
    meminfo = _read_text("/proc/meminfo")
    cpuinfo = _read_text("/proc/cpuinfo")
    if not meminfo and not cpuinfo:
        return {"available": False, "error": "Host status is not available."}
    model = ""
    cpu_count = 0
    for line in cpuinfo.splitlines():
        if line.startswith("model name") and not model:
            model = line.split(":", 1)[1].strip()
        elif line.startswith("processor"):
            cpu_count += 1
    load = _read_text("/proc/loadavg").split()[:3]
    uptime_raw = _read_text("/proc/uptime").split()
    try:
        uptime = fmt_duration(float(uptime_raw[0])) if uptime_raw else "—"
    except ValueError:
        uptime = "—"
    return {
        "available": True,
        "error": "",
        "hostname": socket.gethostname() or "server",
        "os": load_os(),
        "kernel": load_kernel(),
        "time": datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %z"),
        "uptime": uptime,
        "processes": count_processes(),
        "cpu_model": model or "CPU",
        "cpu_count": cpu_count or 1,
        "cpu_percent": cpu_percent(),
        "load": load or ["—", "—", "—"],
        "memory": {**memory_pair(meminfo, "MemTotal", "MemAvailable"), "cached": memory_cached(meminfo)},
        "swap": memory_pair(meminfo, "SwapTotal", "SwapFree"),
        "disks": load_disks(),
        "temperatures": load_temperatures(),
        "gpus": load_gpus(),
    }


def demo_host() -> dict:
    return {
        "available": True,
        "error": "",
        "hostname": "example",
        "os": "Debian GNU/Linux 12.15 (bookworm)",
        "kernel": "6.1.0-61-amd64 (x86_64)",
        "time": datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %z"),
        "uptime": "18 d 6 h 12 min",
        "processes": 142,
        "cpu_model": "AMD EPYC",
        "cpu_count": 2,
        "cpu_percent": 18.4,
        "load": ["0.42", "0.31", "0.28"],
        "memory": {"total": 2 * 1024**3, "used": int(1.2 * 1024**3), "percent": 60.0,
                   "cached": int(0.5 * 1024**3)},
        "swap": {"total": 1024**3, "used": int(0.05 * 1024**3), "percent": 5.0},
        "disks": [
            {"mount": "/", "fstype": "ext4", "total": 40 * 1024**3, "used": 16 * 1024**3, "free": 22 * 1024**3,
             "percent": 42.1}
        ],
        "temperatures": [
            {"name": "CPU package", "celsius": 52.0, "kind": "cpu"},
            {"name": "CPU core 0", "celsius": 51.0, "kind": "cpu"},
            {"name": "Drive nvme0", "celsius": 41.9, "kind": "nvme"},
        ],
        "gpus": [],
    }


def top_counts(items: list[dict], key: str, limit: int = 8) -> list[tuple[str, int]]:
    counter = Counter(item.get(key) or "-" for item in items)
    return counter.most_common(limit)


def build_view(
    incidents: list[dict],
    rules: dict,
    geo_networks: int,
    source: str,
    containers: dict,
    users: dict,
    host: dict,
) -> dict:
    by_kind = Counter(item["kind"] for item in incidents)
    drop_packets = 0
    for chain in rules.values():
        for rule in chain.get("rules", []):
            if rule["action"] == "drop":
                drop_packets += rule["packets"]
    return {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "source": source,
        "geo_networks": geo_networks,
        "incident_count": len(incidents),
        "by_kind": {
            "in": by_kind.get("in", 0),
            "fwd": by_kind.get("fwd", 0),
            "out": by_kind.get("out", 0),
            "geo": by_kind.get("geo", 0),
        },
        "drop_packets": drop_packets,
        "top_src": top_counts(incidents, "src"),
        "top_dport": top_counts(
            [item for item in incidents if item.get("dport")],
            "dport",
        ),
        "incidents": incidents,
        "incident_shown": len(incidents),
        "incident_oldest": incidents[-1]["time"] if incidents else "",
        "incident_newest": incidents[0]["time"] if incidents else "",
        "incident_truncated": False,
        "incident_page_size": INCIDENT_PAGE_SIZE,
        "rules": rules,
        "containers": containers,
        "users": users,
        "host": host,
    }


def incident_matches(item: dict, kind: str, proto: str, text: str) -> bool:
    if kind and item.get("kind") != kind:
        return False
    if proto and (item.get("proto") or "").upper() != proto.upper():
        return False
    query = (text or "").strip().lower()
    if not query:
        return True
    sport = str(item.get("sport") or "")
    dport = str(item.get("dport") or "")
    if query.isdigit():
        return sport == query or dport == query
    haystack = " ".join(
        [
            str(item.get("src") or ""),
            str(item.get("dst") or ""),
            str(item.get("proto") or ""),
            sport,
            dport,
            str(item.get("owner") or ""),
        ]
    ).lower()
    return query in haystack


def page_incidents(incidents: list[dict], kind: str, proto: str, text: str, page: int) -> dict:
    matched = [item for item in incidents if incident_matches(item, kind, proto, text)]
    pages = max(1, (len(matched) + INCIDENT_PAGE_SIZE - 1) // INCIDENT_PAGE_SIZE)
    page = min(max(page, 1), pages)
    start = (page - 1) * INCIDENT_PAGE_SIZE
    return {
        "ok": True,
        "page": page,
        "pages": pages,
        "total": len(incidents),
        "matched": len(matched),
        "shown": len(matched[start : start + INCIDENT_PAGE_SIZE]),
        "page_size": INCIDENT_PAGE_SIZE,
        "items": matched[start : start + INCIDENT_PAGE_SIZE],
    }


def load_nginx_logs(limit: int = 400) -> dict:
    if DEMO:
        return {
            "source": "demo",
            "lines": [
                '127.0.0.1 - - [30/Dec/2026:21:00:00 +0100] "GET / HTTP/1.1" 301 0',
                '203.0.113.20 - - [30/Dec/2026:21:00:01 +0100] "GET /api/summary HTTP/1.1" 200 120',
            ],
        }
    def tail(name: str, count: int) -> list[str]:
        try:
            text = Path("/var/log/nginx", name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []
        return [line for line in text.splitlines() if line.strip()][-count:] if count > 0 else []

    # Keep room for errors, which a busy access log would otherwise push out.
    errors = tail("error.log", limit // 4)
    return {"source": "/var/log/nginx", "lines": errors + tail("access.log", limit - len(errors))}


def lookup_ip(addr: str) -> dict:
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return {"ok": False, "error": "Invalid IP address."}

    hostname = ""
    previous_timeout = socket.getdefaulttimeout()
    try:
        socket.setdefaulttimeout(2)
        hostname = socket.gethostbyaddr(str(ip))[0]
    except OSError:
        hostname = ""
    finally:
        socket.setdefaulttimeout(previous_timeout)

    result = {
        "ok": True,
        "ip": str(ip),
        "version": ip.version,
        "hostname": hostname,
        "scope": "public",
        "country": "",
        "region": "",
        "city": "",
        "org": "",
        "asn": "",
        "note": "",
    }
    if ip.is_loopback:
        result["scope"] = "loopback"
        result["note"] = "Loopback address on this host."
        return result
    local_v4 = ip.version == 4 and (
        ip in ipaddress.ip_network("10.0.0.0/8")
        or ip in ipaddress.ip_network("172.16.0.0/12")
        or ip in ipaddress.ip_network("192.168.0.0/16")
    )
    local_v6 = ip.version == 6 and ip.is_private
    if local_v4 or local_v6 or ip.is_link_local or ip.is_multicast:
        result["scope"] = "private"
        result["note"] = "Private or link-local address."
        if not ip.is_multicast and not ip.is_link_local:
            container = docker_container_for_ip(str(ip))
            gateway = docker_gateway_for_ip(str(ip))
            if container:
                result["scope"] = "docker"
                result["container"] = container.get("name") or ""
                result["network"] = container.get("network") or ""
                result["note"] = "Address of a running Docker container."
                if container.get("name") == "wg-easy":
                    result["note"] = "Address of the wg-easy container. Traffic from it may belong to a VPN client."
            elif gateway:
                result["note"] = f"Gateway of Docker network {gateway}, not a container."
        return result
    if DEMO:
        result["scope"] = "public" if ip.is_global else "demo"
        result.update(
            {
                "hostname": hostname or "demo.example",
                "country": "CZ",
                "region": "Demo",
                "city": "Praha",
                "org": "Demo network",
                "asn": "AS64500",
            }
        )
        return result
    if ip.is_reserved:
        result["scope"] = "private"
        result["note"] = "Reserved address."
        return result

    try:
        req = Request(
            f"https://ipwho.is/{ip}",
            headers={"User-Agent": "jarops", "Accept": "application/json"},
        )
        with urlopen(req, timeout=6) as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace"))
    except (OSError, ValueError, json.JSONDecodeError):
        result["note"] = "Public lookup failed. Reverse DNS is still available."
        return result

    if payload.get("success") is False:
        result["note"] = str(payload.get("message") or "Public lookup is not available.")
        return result

    connection = payload.get("connection") or {}
    result.update(
        {
            "country": str(payload.get("country") or ""),
            "region": str(payload.get("region") or ""),
            "city": str(payload.get("city") or ""),
            "org": str(connection.get("org") or connection.get("isp") or ""),
            "asn": f"AS{connection['asn']}" if connection.get("asn") else "",
        }
    )
    return result


def load_apply_status() -> dict:
    if DEMO:
        return {"ok": True, "source": "demo", "finished": "2026-12-30T20:00:00+00:00"}
    path = Path("/var/lib/jarops/last-apply.json")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"ok": None, "source": "missing"}


def collect() -> dict:
    if DEMO:
        return demo_payload()
    now = time.time()
    cached = _COLLECT_CACHE.get("data")
    if cached and now - float(_COLLECT_CACHE.get("at") or 0) < COLLECT_CACHE_S:
        return cached
    incidents, meta = load_incidents()
    enrich_outbound_owners(incidents)
    enrich_forward_owners(incidents)
    rules, geo_count = load_rules()
    source = "live" if rules else "unavailable"
    data = build_view(
        incidents,
        rules,
        geo_count,
        source,
        load_containers(),
        load_users(),
        load_host(),
    )
    data.update(meta)
    _COLLECT_CACHE["at"] = now
    _COLLECT_CACHE["data"] = data
    return data
