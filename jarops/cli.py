"""jarops command line."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from jarops.api import (
    configure_from_data,
    ensure_server_token,
    install_updates_remote,
    load_token,
    service_remote,
    serve,
    updates_remote,
)
from jarops.audit import log_event
from jarops.apply import apply_model
from jarops.check import check_model
from jarops.firewall import generate_firewall
from jarops.geo import refresh_geo
from jarops.host import init_host
from jarops.init import init_data
from jarops.logs import pull_logs
from jarops.model import HOST_FILE, load_host, resolve_data_dir
from jarops.nginx import generate_nginx, write_generated
from jarops.syncthing import disable_stun
from jarops.version import check_version, upgrade_command, version_text


def run() -> None:
    raise SystemExit(main())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="jarops", description="Host firewall, nginx and log tool")
    parser.add_argument("--version", action="store_true", help="Show the installed version and commit")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("version", help="Check whether a newer jarops is available on GitHub")

    init_cmd = sub.add_parser("init", help="Create a local data repository, or prepare the Linux server")
    init_cmd.add_argument("--data", default=".", help="Target data repository, default current folder")
    init_cmd.add_argument("--force", action="store_true", help="Overwrite existing demo files")
    init_cmd.add_argument("--host", action="store_true", help="Prepare the Linux server working directory")
    init_cmd.add_argument("--dir", default="/opt/jarops", help="Server working directory for --host, default /opt/jarops")
    init_cmd.add_argument("--url", default="", help="Data repository URL for the GitHub runner")
    init_cmd.add_argument("--token", default="", help="GitHub runner registration token")
    init_cmd.add_argument("--labels", default="", help="Runner labels; default host.name from data when present")

    check = sub.add_parser("check", help="Generate and validate nginx and firewall from data")
    _add_data_arg(check)

    generate = sub.add_parser("generate", help="Write generated nginx and firewall")
    _add_data_arg(generate)
    generate.add_argument("--out", required=True, help="Directory for generated nginx and firewall files")

    apply_cmd = sub.add_parser("apply", help="Apply generated config on the server")
    _add_data_arg(apply_cmd)

    geo_cmd = sub.add_parser("geo-update", help="Refresh geo IP lists from firewall.yaml")
    _add_data_arg(geo_cmd)

    api = sub.add_parser("api", help="Host API for logs, service control and package updates")
    api_sub = api.add_subparsers(dest="api_command", required=True)
    api_serve = api_sub.add_parser("serve", help="Serve the host API on localhost")
    api_serve.add_argument(
        "--data",
        default="",
        help="Data repository for host IP, geo set and restartServices; default JAROPS_DATA or current folder",
    )
    api_serve.add_argument("--host", default="127.0.0.1", help="Bind address, default localhost")
    api_serve.add_argument("--port", type=int, default=9088, help="Bind port, default 9088")
    api_serve.add_argument("--demo", action="store_true", help="Serve demo data without reading the live host")
    api_token = api_sub.add_parser("token", help="Create or print the server API token path")
    api_token.add_argument("--file", default="/etc/jarops/api.token", help="Token file path")

    syncthing = sub.add_parser("syncthing", help="Syncthing host helpers")
    syncthing_sub = syncthing.add_subparsers(dest="syncthing_command", required=True)
    stun = syncthing_sub.add_parser("disable-stun", help="Disable Syncthing STUN keepalives")
    stun.add_argument("--config", action="append", default=[], help="Path to config.xml; repeat for more than one file")

    service = sub.add_parser("service", help="Start, stop or restart an allow-listed host service")
    service_sub = service.add_subparsers(dest="service_command", required=True)
    for action, help_text in (
        ("start", "Start a service through the host API"),
        ("stop", "Stop a service through the host API"),
        ("restart", "Restart a service through the host API"),
    ):
        action_cmd = service_sub.add_parser(action, help=help_text)
        action_cmd.add_argument("name", help="Service name from host.restartServices")
        _add_data_arg(action_cmd, extra="with host.logsUrl")
        action_cmd.add_argument("--url", default="", help="Override host.logsUrl")

    updates = sub.add_parser("updates", help="Check or install host package updates")
    updates_sub = updates.add_subparsers(dest="updates_command", required=True)
    updates_check = updates_sub.add_parser("check", help="List packages that can be installed")
    _add_data_arg(updates_check, extra="with host.logsUrl")
    updates_check.add_argument("--url", default="", help="Override host.logsUrl")
    updates_check.add_argument("--no-refresh", action="store_true", help="Skip apt-get update and use the current package lists")
    updates_install = updates_sub.add_parser("install", help="Install available package updates")
    _add_data_arg(updates_install, extra="with host.logsUrl")
    updates_install.add_argument("--url", default="", help="Override host.logsUrl")

    logs = sub.add_parser("logs", help="Download logs from the server")
    logs_sub = logs.add_subparsers(dest="logs_command", required=True)
    pull = logs_sub.add_parser("pull", help="Download logs to a local folder")
    _add_data_arg(pull, extra="with host.logsUrl")
    pull.add_argument("--url", default="", help="Override host.logsUrl")
    pull.add_argument("--out", default=".server-state", help="Output folder for raw.json and markdown reports")
    pull.add_argument(
        "--only",
        action="append",
        default=[],
        help="Download only selected parts: firewall, nginx, containers, host, updates, commands, apply",
    )

    args = parser.parse_args(argv)
    if args.version:
        print(version_text())
        return 0
    if not args.command:
        parser.error("the following arguments are required: command")
    try:
        if args.command == "version":
            return _version()
        if args.command == "init":
            if args.host:
                return _init_host(Path(args.dir), args.url, args.token, args.labels)
            if args.url or args.token or args.labels:
                raise RuntimeError("--url, --token and --labels belong to jarops init --host")
            return _init(Path(args.data), args.force)
        if args.command == "check":
            return _check(resolve_data_dir(args.data))
        if args.command == "generate":
            return _generate(resolve_data_dir(args.data), Path(args.out))
        if args.command == "apply":
            return _apply(resolve_data_dir(args.data))
        if args.command == "geo-update":
            return _geo_update(resolve_data_dir(args.data))
        if args.command == "api" and args.api_command == "serve":
            return _api_serve(args)
        if args.command == "api" and args.api_command == "token":
            return _api_token(Path(args.file))
        if args.command == "syncthing" and args.syncthing_command == "disable-stun":
            return _syncthing_disable_stun([Path(item) for item in args.config])
        if args.command == "service" and args.service_command in ("start", "stop", "restart"):
            return _service_control(resolve_data_dir(args.data), args.service_command, args.name, args.url)
        if args.command == "updates" and args.updates_command == "check":
            return _updates_check(resolve_data_dir(args.data), args.url, refresh=not args.no_refresh)
        if args.command == "updates" and args.updates_command == "install":
            return _updates_install(resolve_data_dir(args.data), args.url)
        if args.command == "logs" and args.logs_command == "pull":
            return _logs(resolve_data_dir(args.data), args.url, Path(args.out), args.only)
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 1


def _version() -> int:
    result = check_version()
    status = result["status"]
    latest = version_text({"version": result["latestVersion"] or "?", "commit": result["latestCommit"]})
    print(f"installed: {version_text(result)}")
    print(f"latest:    {latest}")
    messages = {
        "current": "jarops is up to date",
        "outdated": "A newer jarops is available",
        "newer": "The installed commit is newer than main on GitHub",
        "diverged": "The installed commit has diverged from main on GitHub",
        "unpublished": "The installed commit is not on GitHub",
        "unknown": "Cannot tell which commit is installed",
    }
    print(messages[status])
    if status in ("outdated", "diverged", "unknown"):
        if result["source"] == "checkout":
            print("Update this checkout with: git pull")
        else:
            print(f"Update with: {upgrade_command()}")
    return 1 if status == "unknown" else 0


def _init_host(host_dir: Path, url: str, token: str, labels: str) -> int:
    result = init_host(host_dir, url=url, token=token, labels=labels)
    print(f"initialized host {result['host']}")
    print(f"config: {result['config']} (filled by apply)")
    print(f"runner user: {result['user']}")
    if result["runner"]:
        print(f"runner: installed with labels {result['labels']}")
        print("Next: push to main or run the workflow in GitHub Actions.")
    else:
        print("runner: skipped; rerun with --url and --token to install it")
    return 0


def _init(data_dir: Path, force: bool) -> int:
    result = init_data(data_dir, force=force)
    print(f"initialized {result['data']}")
    print("sites: " + ", ".join(result["sites"]))
    if result["written"]:
        print("wrote:")
        for item in result["written"]:
            print(f"- {item}")
    if result["check"]:
        print("CHECK FAILED")
        for item in result["check"]:
            print(f"- {item}")
        return 1
    print("CHECK OK")
    return 0


def _check(data_dir: Path) -> int:
    model = load_host(data_dir)
    problems = check_model(model)
    generated = generate_nginx(model)
    print(f"sites: {len(model['sites'])}")
    print(f"generated files: {len(generated)}")
    if problems:
        print("CHECK FAILED")
        for item in problems:
            print(f"- {item}")
        return 1
    print("CHECK OK")
    return 0


def _generate(data_dir: Path, out_dir: Path) -> int:
    model = load_host(data_dir)
    files = generate_nginx(model)
    files["firewall/nftables.conf"] = generate_firewall(model)
    write_generated(files, out_dir)
    print(f"wrote {len(files)} files to {out_dir}")
    return 0


def _apply(data_dir: Path) -> int:
    model = load_host(data_dir)
    problems = check_model(model)
    if problems:
        print("CHECK FAILED, apply aborted", file=sys.stderr)
        for item in problems:
            print(f"- {item}", file=sys.stderr)
        return 1
    result = apply_model(model, data_dir.resolve())
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _geo_update(data_dir: Path) -> int:
    model = load_host(data_dir)
    try:
        result = refresh_geo(model, data_dir.resolve())
    except Exception as exc:
        log_event("geo-update", ok=False, source="cli", target=str(data_dir), detail=str(exc))
        raise
    log_event("geo-update", ok=True, source="cli", target=str(data_dir))
    print(json.dumps(result, ensure_ascii=False))
    return 0


def _add_data_arg(parser, extra: str = "") -> None:
    suffix = f" {extra}" if extra else ""
    parser.add_argument(
        "--data",
        default="",
        help=f"Data repository{suffix}; default JAROPS_DATA or current folder",
    )


def _optional_data_dir(explicit: str) -> Path | None:
    if (explicit or "").strip() or os.environ.get("JAROPS_DATA", "").strip():
        return resolve_data_dir(explicit)
    cwd = Path(".")
    if (cwd / HOST_FILE).is_file():
        return cwd.resolve()
    return None


def _api_serve(args) -> int:
    data_dir = _optional_data_dir(args.data)
    configure_from_data(data_dir, demo=args.demo)
    token = load_token()
    if not token:
        raise RuntimeError("API token missing. Create /etc/jarops/api.token or set JAROPS_API_TOKEN")
    serve(args.host, args.port, token)
    return 0


def _api_token(path: Path) -> int:
    existed = path.is_file() and bool(path.read_text(encoding="utf-8").strip())
    try:
        token = ensure_server_token(path)
    except Exception as exc:
        log_event("api token", ok=False, source="cli", target=str(path), detail=str(exc))
        raise
    if not existed:
        log_event("api token", ok=True, source="cli", target=str(path))
    print(str(path))
    if token:
        print("token ready")
    return 0


def _syncthing_disable_stun(configs: list[Path]) -> int:
    try:
        result = disable_stun(configs or None)
    except Exception as exc:
        log_event("syncthing disable-stun", ok=False, source="cli", detail=str(exc))
        raise
    log_event("syncthing disable-stun", ok=True, source="cli")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _service_control(data_dir: Path, action: str, name: str, url: str) -> int:
    if not url:
        url = str(load_host(data_dir)["host"]["logsUrl"])
    result = service_remote(url, action, name, data_dir=data_dir.resolve())
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _updates_check(data_dir: Path, url: str, refresh: bool) -> int:
    if not url:
        url = str(load_host(data_dir)["host"]["logsUrl"])
    result = updates_remote(url, data_dir=data_dir.resolve(), refresh=refresh)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _updates_install(data_dir: Path, url: str) -> int:
    if not url:
        url = str(load_host(data_dir)["host"]["logsUrl"])
    result = install_updates_remote(url, data_dir=data_dir.resolve())
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _logs(data_dir: Path, url: str, out_dir: Path, only: list[str]) -> int:
    if not url:
        url = str(load_host(data_dir)["host"]["logsUrl"])
    fetched = pull_logs(url, out_dir, data_dir=data_dir.resolve(), only=only)
    print(f"saved {', '.join(fetched)} to {out_dir}")
    return 0

