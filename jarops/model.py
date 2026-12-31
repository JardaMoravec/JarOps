"""Load and validate jarops host data."""

from __future__ import annotations

from pathlib import Path

from jarops.yaml_lite import load_yaml_file

HOST_FILE = "config/host.yaml"
REQUIRED_HOST = (
    "name",
    "serverIp",
    "homeIp",
    "vpn",
    "dockerNets",
    "dockerWg",
    "wgPort",
    "logsUrl",
)


def find_data_file(data_dir: Path) -> Path:
    path = data_dir / HOST_FILE
    if path.is_file():
        return path
    raise FileNotFoundError(f"Missing {HOST_FILE} in {data_dir}")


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
    return {
        "host": host,
        "firewall": firewall,
        "sites": sites,
        "data_dir": data_dir,
    }
