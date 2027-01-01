"""Load and validate jarops host data."""

from __future__ import annotations

import ipaddress
import os
import re
from pathlib import Path
from urllib.parse import urlparse

from jarops.yaml_lite import load_yaml_file

SERVICE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@-]*$")

HOST_FILE = "config/host.yaml"
REQUIRED_HOST = (
    "name",
    "serverIp",
    "homeIp",
    "vpn",
    "logsUrl",
)


def find_data_file(data_dir: Path) -> Path:
    path = data_dir / HOST_FILE
    if path.is_file():
        return path
    raise FileNotFoundError(f"Missing {HOST_FILE} in {data_dir}")


def resolve_data_dir(explicit: str | None = None) -> Path:
    """Return the data repository path.

    Order: explicit --data, then JAROPS_DATA, then the current folder.
    """
    raw = (explicit or "").strip()
    source = "--data"
    if not raw:
        raw = os.environ.get("JAROPS_DATA", "").strip()
        source = "JAROPS_DATA"
    if not raw:
        raw = "."
        source = "current folder"
    path = Path(raw).expanduser()
    if not (path / HOST_FILE).is_file():
        raise FileNotFoundError(
            f"Missing {HOST_FILE} in {path.resolve()} ({source}).\n"
            "Run jarops from your data repository, pass --data DIR or set JAROPS_DATA.\n"
            "To create a new data repository here, run: jarops init"
        )
    return path.resolve()


def _load_sites_dir(sites_dir: Path) -> list[dict]:
    sites = []
    for path in sorted(sites_dir.glob("*.yaml")):
        raw = load_yaml_file(path)
        if not isinstance(raw, dict):
            raise ValueError(f"{path.name} must be a mapping")
        site = dict(raw)
        site.setdefault("file", path.stem)
        sites.append(site)
    return sites


def _load_firewall(data_root: Path) -> dict:
    firewall_file = data_root / "firewall.yaml"
    if not firewall_file.is_file():
        raise FileNotFoundError(f"Missing config/firewall.yaml in {data_root.parent}")
    raw = load_yaml_file(firewall_file)
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("firewall.yaml must be a mapping")
    if "firewall" in raw and isinstance(raw["firewall"], dict) and len(raw) == 1:
        return raw["firewall"]
    return raw


def load_host(data_dir: Path) -> dict:
    data_dir = data_dir.resolve()
    host_file = find_data_file(data_dir)
    raw = load_yaml_file(host_file)
    if not isinstance(raw, dict):
        raise ValueError("host.yaml must be a mapping")

    host = raw.get("host") if isinstance(raw.get("host"), dict) else raw
    data_root = host_file.parent
    firewall = _load_firewall(data_root)

    sites_dir = data_root / "sites"
    if not sites_dir.is_dir():
        raise FileNotFoundError(f"Missing config/sites in {data_dir}")
    sites = _load_sites_dir(sites_dir)

    if not sites:
        raise ValueError("config/sites needs at least one YAML site file")

    missing = [key for key in REQUIRED_HOST if not host.get(key)]
    if missing:
        raise ValueError("host is missing: " + ", ".join(missing))
    host["restartServices"] = _restart_services(host.get("restartServices"))
    if isinstance(host.get("dockerNets"), list):
        host["dockerNets"] = _network_list(host["dockerNets"])
    geo = firewall.get("geoDrop")
    if geo is not None:
        if not isinstance(geo, dict) or not geo.get("setName") or not geo.get("include"):
            raise ValueError("firewall.geoDrop needs setName and include")
    names = []
    for site in sites:
        if not isinstance(site, dict) or not site.get("file") or not site.get("type"):
            raise ValueError("each site needs file and type")
        names.append(site["file"])
    if len(names) != len(set(names)):
        raise ValueError("site file names must be unique")
    api_site = api_site_from_logs_url(host, sites)
    if api_site:
        sites.append(api_site)
    return {
        "host": host,
        "firewall": firewall,
        "sites": sites,
        "data_dir": data_dir,
    }


def logs_hostname(logs_url: str) -> str:
    host = urlparse(str(logs_url or "")).hostname or ""
    return host.strip().lower()


def site_names(site: dict) -> list[str]:
    names = site.get("names") or [site.get("domain") or site.get("file")]
    return [str(name).strip().lower() for name in names if name]


def api_site_from_logs_url(host: dict, sites: list[dict]) -> dict | None:
    hostname = logs_hostname(str(host.get("logsUrl") or ""))
    if not hostname or hostname.replace(".", "").isdigit():
        return None
    for site in sites:
        if hostname in site_names(site) or str(site.get("file") or "").lower() == hostname:
            return None
    return {
        "file": hostname,
        "type": "proxy",
        "names": [hostname],
        "cert": hostname,
        "upstream": "http://127.0.0.1:9088",
        "admin": True,
        "http11": True,
        "forwarded": False,
        "listenIpv6": True,
        "proxyReadTimeout": 900,  # installing updates can take minutes
        "api": True,
    }


def normalize_service_name(name: str) -> str:
    value = str(name or "").strip()
    if value.endswith(".service"):
        value = value[: -len(".service")]
    return value


def _network_list(raw: list) -> list[str]:
    """Validate IPv4 networks and merge overlaps, which nftables sets reject."""
    try:
        nets = [ipaddress.IPv4Network(str(item)) for item in raw]
    except ValueError as exc:
        raise ValueError(f"invalid host.dockerNets: {exc}") from exc
    return [str(net) for net in ipaddress.collapse_addresses(nets)]


def _restart_services(raw) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("host.restartServices must be a list")
    names = []
    for item in raw:
        name = normalize_service_name(item)
        if not SERVICE_NAME_RE.fullmatch(name):
            raise ValueError(f"invalid restart service name: {item}")
        names.append(name)
    if len(names) != len(set(names)):
        raise ValueError("host.restartServices names must be unique")
    return names
