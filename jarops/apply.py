"""Apply generated nginx and firewall on the Linux host."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from jarops.audit import log_event
from jarops.firewall import generate_firewall
from jarops.geo import refresh_geo
from jarops.nginx import generate_nginx

APPLY_LOG = Path("/var/lib/jarops/last-apply.json")
NGINX_ROOT = Path("/etc/nginx")


def apply_model(model: dict, data_dir: Path) -> dict:
    if os.name == "nt":
        raise RuntimeError("apply runs on the Linux server, not on Windows")
    if os.geteuid() != 0:
        raise RuntimeError("apply needs root")

    started = datetime.now(timezone.utc).isoformat()
    backup = Path(tempfile.mkdtemp(prefix="jarops-backup-"))
    result = {
        "ok": False,
        "started": started,
        "data": str(data_dir),
        "backup": str(backup),
    }
    try:
        generated = generate_nginx(model)
        _ensure_host_packages()
        _backup_tree(NGINX_ROOT, backup / "nginx")
        _install_host_nginx(generated)
        _nginx_test_and_reload()
        refresh_geo(model, data_dir)
        _apply_firewall(generate_firewall(model), backup)
        result["ok"] = True
        result["finished"] = datetime.now(timezone.utc).isoformat()
        _write_status(result)
        log_event("apply", ok=True, source="cli", target=str(data_dir))
        return result
    except Exception as exc:
        result["error"] = str(exc)
        result["finished"] = datetime.now(timezone.utc).isoformat()
        _restore_nginx(backup / "nginx", NGINX_ROOT)
        try:
            _nginx_test_and_reload()
        except Exception as reload_exc:
            result["rollback_error"] = str(reload_exc)
        _write_status(result)
        log_event("apply", ok=False, source="cli", target=str(data_dir), detail=str(exc))
        raise


def _backup_tree(source: Path, dest: Path) -> None:
    if source.exists():
        shutil.copytree(source, dest, dirs_exist_ok=True)


def _restore_nginx(source: Path, dest: Path) -> None:
    if not source.exists():
        return
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(source, dest)


def _install_host_nginx(generated: dict[str, str]) -> None:
    sites_available = NGINX_ROOT / "sites-available"
    sites_enabled = NGINX_ROOT / "sites-enabled"
    snippets = NGINX_ROOT / "snippets"
    html = NGINX_ROOT / "html"
    for path in (sites_available, sites_enabled, snippets, html):
        path.mkdir(parents=True, exist_ok=True)

    wanted_sites = set()
    for relative, content in generated.items():
        text = content.replace("\r\n", "\n")
        if relative == "nginx/nginx.conf":
            (NGINX_ROOT / "nginx.conf").write_text(text, encoding="utf-8", newline="\n")
        elif relative.startswith("nginx/snippets/"):
            (snippets / Path(relative).name).write_text(text, encoding="utf-8", newline="\n")
        elif relative.startswith("nginx/html/"):
            (html / Path(relative).name).write_text(text, encoding="utf-8", newline="\n")
        elif relative.startswith("nginx/sites-available/"):
            name = Path(relative).name
            wanted_sites.add(name)
            (sites_available / name).write_text(text, encoding="utf-8", newline="\n")

    for path in sites_available.iterdir():
        if path.is_file() and path.name not in wanted_sites:
            path.unlink()
    for path in sites_enabled.iterdir():
        path.unlink()
    for name in sorted(wanted_sites):
        (sites_enabled / name).symlink_to(sites_available / name)


def _ensure_host_packages() -> None:
    missing = []
    if shutil.which("nginx") is None:
        missing.append("nginx")
    if shutil.which("nft") is None:
        missing.append("nftables")
    if not missing:
        return
    if shutil.which("apt-get") is None:
        raise RuntimeError(
            "missing host packages and apt-get is not available: " + ", ".join(missing)
        )
    env = os.environ.copy()
    env["DEBIAN_FRONTEND"] = "noninteractive"
    subprocess.run(["apt-get", "update"], check=True, env=env)
    subprocess.run(["apt-get", "install", "-y", *missing], check=True, env=env)
    still_missing = []
    if shutil.which("nginx") is None:
        still_missing.append("nginx")
    if shutil.which("nft") is None:
        still_missing.append("nftables")
    if still_missing:
        raise RuntimeError(
            "package install finished but still missing: " + ", ".join(still_missing)
        )


def _nginx_test_and_reload() -> None:
    if shutil.which("nginx") is None:
        raise RuntimeError("host nginx is not installed")
    subprocess.run(["nginx", "-t"], check=True)
    subprocess.run(["systemctl", "enable", "nginx"], check=False)
    active = subprocess.run(["systemctl", "is-active", "--quiet", "nginx"], check=False)
    if active.returncode == 0:
        subprocess.run(["systemctl", "reload", "nginx"], check=True)
    else:
        subprocess.run(["systemctl", "start", "nginx"], check=True)


def _apply_firewall(rules: str, backup: Path) -> None:
    nft_path = Path("/etc/nftables.conf")
    if nft_path.exists():
        shutil.copy2(nft_path, backup / "nftables.conf")
    tmp = backup / "nftables.generated.conf"
    tmp.write_text(rules, encoding="utf-8", newline="\n")
    subprocess.run(["nft", "-c", "-f", str(tmp)], check=True)
    nft_path.write_text(rules, encoding="utf-8", newline="\n")
    subprocess.run(["nft", "delete", "table", "inet", "filter"], check=False)
    subprocess.run(["nft", "-f", str(nft_path)], check=True)
    subprocess.run(["systemctl", "enable", "nftables"], check=False)


def _write_status(payload: dict) -> None:
    APPLY_LOG.parent.mkdir(parents=True, exist_ok=True)
    APPLY_LOG.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
