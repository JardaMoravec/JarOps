"""Show the installed jarops version and compare it with GitHub."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import sysconfig
import tomllib
from importlib import metadata
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from jarops import __version__
from jarops.host import JAROPS_SOURCE

REPO = "JardaMoravec/JarOps"
BRANCH = "main"
PACKAGE_DIR = Path(__file__).resolve().parent
SHA_RE = re.compile(r"[0-9a-f]{40}")


def installed() -> dict:
    """Return the running version, its commit and how it was installed."""
    info = {"version": __version__, "commit": "", "source": "unknown"}
    root = PACKAGE_DIR.parent
    if (root / ".git").exists() and (root / "pyproject.toml").is_file():
        info["source"] = "checkout"
        try:
            result = subprocess.run(
                ["git", "-C", str(root), "rev-parse", "HEAD"],
                capture_output=True, text=True, timeout=10, check=True,
            )
            sha = result.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            sha = ""
    else:
        try:
            dist = metadata.distribution("jarops")
            if Path(dist.locate_file("jarops")).resolve() != PACKAGE_DIR:
                return info
            direct = json.loads(dist.read_text("direct_url.json") or "{}")
            sha = str(direct.get("vcs_info", {}).get("commit_id", ""))
        except (metadata.PackageNotFoundError, ValueError, AttributeError):
            sha = ""
        if SHA_RE.fullmatch(sha):
            info["source"] = "pip"
    if SHA_RE.fullmatch(sha):
        info["commit"] = sha
    return info


def version_text(info: dict | None = None) -> str:
    info = info or installed()
    commit = info["commit"][:7] or "unknown commit"
    return f"jarops {info['version']} ({commit})"


def _get(url: str, accept: str) -> str:
    request = Request(url, headers={"Accept": accept, "User-Agent": "jarops"})
    with urlopen(request, timeout=15) as response:
        return response.read().decode("utf-8")


def _latest_commit() -> str:
    try:
        sha = _get(
            f"https://api.github.com/repos/{REPO}/commits/{BRANCH}",
            "application/vnd.github.sha",
        ).strip()
    except OSError as exc:
        raise RuntimeError(f"Cannot check GitHub for a newer jarops: {exc}") from exc
    if not SHA_RE.fullmatch(sha):
        raise RuntimeError("Cannot check GitHub for a newer jarops: unexpected response")
    return sha


def _latest_version(sha: str) -> str:
    try:
        text = _get(f"https://raw.githubusercontent.com/{REPO}/{sha}/pyproject.toml", "text/plain")
        return str(tomllib.loads(text)["project"]["version"])
    except (OSError, ValueError, KeyError):
        return ""


def _compare(local: str, latest: str) -> str:
    """Describe the latest commit relative to the installed one."""
    if local == latest:
        return "current"
    if not local:
        return "unknown"
    try:
        data = json.loads(_get(
            f"https://api.github.com/repos/{REPO}/compare/{local}...{latest}?per_page=1",
            "application/vnd.github+json",
        ))
    except HTTPError as exc:
        if exc.code == 404:
            return "unpublished"
        raise RuntimeError(f"Cannot compare jarops commits on GitHub: {exc}") from exc
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"Cannot compare jarops commits on GitHub: {exc}") from exc
    return {
        "ahead": "outdated",
        "behind": "newer",
        "diverged": "diverged",
        "identical": "current",
    }.get(data.get("status"), "unknown")


def check_version() -> dict:
    info = installed()
    latest = _latest_commit()
    status = _compare(info["commit"], latest)
    latest_version = info["version"] if status == "current" else _latest_version(latest)
    return {**info, "latestCommit": latest, "latestVersion": latest_version, "status": status}


def upgrade_command() -> str:
    if os.name == "nt":
        python = f'& "{sys.executable}"' if " " in sys.executable else sys.executable
        return f'{python} -m pip install --upgrade "{JAROPS_SOURCE}"'
    flags = "--upgrade"
    system = sys.prefix == sys.base_prefix
    if system and (Path(sysconfig.get_path("stdlib")) / "EXTERNALLY-MANAGED").is_file():
        flags += " --break-system-packages"
    prefix = "sudo " if system and os.geteuid() != 0 else ""
    return f'{prefix}{sys.executable} -m pip install {flags} "{JAROPS_SOURCE}"'
