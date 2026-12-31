"""jarops command line."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from jarops.api import configure_from_data, ensure_server_token, load_token, serve
from jarops.apply import apply_model
from jarops.check import check_model
from jarops.firewall import generate_firewall
from jarops.geo import refresh_geo
from jarops.init import init_data
from jarops.logs import pull_logs
from jarops.model import load_host
from jarops.nginx import generate_nginx, write_generated
from jarops.syncthing import disable_stun


def run() -> None:
    raise SystemExit(main())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="jarops", description="Host firewall, nginx and log tool")
    sub = parser.add_subparsers(dest="command", required=True)

    init_cmd = sub.add_parser("init", help="Create a local data repository with demo files")
    init_cmd.add_argument("--data", default=".", help="Target data repository")
    init_cmd.add_argument("--force", action="store_true", help="Overwrite existing demo files")

    check = sub.add_parser("check", help="Generate and validate nginx and firewall from data")
    check.add_argument("--data", required=True, help="Path to the data repository")

    generate = sub.add_parser("generate", help="Write generated nginx and firewall")
    generate.add_argument("--data", required=True)
    generate.add_argument("--out", required=True)

    apply_cmd = sub.add_parser("apply", help="Apply generated config on the server")
    apply_cmd.add_argument("--data", required=True)

    geo_cmd = sub.add_parser("geo-update", help="Refresh geo IP lists from firewall.yaml")
    geo_cmd.add_argument("--data", required=True)

    api = sub.add_parser("api", help="Read-only host API")
    api_sub = api.add_subparsers(dest="api_command", required=True)
    api_serve = api_sub.add_parser("serve", help="Serve the read-only API on localhost")
    api_serve.add_argument("--data", default="", help="Data repository for host IP and geo set")
    api_serve.add_argument("--host", default="127.0.0.1")
    api_serve.add_argument("--port", type=int, default=9088)
    api_serve.add_argument("--demo", action="store_true", help="Serve demo data")
    api_token = api_sub.add_parser("token", help="Create or print the server API token path")
    api_token.add_argument("--file", default="/etc/jarops/api.token")

    syncthing = sub.add_parser("syncthing", help="Syncthing host helpers")
    syncthing_sub = syncthing.add_subparsers(dest="syncthing_command", required=True)
    stun = syncthing_sub.add_parser("disable-stun", help="Disable Syncthing STUN keepalives")
    stun.add_argument("--config", action="append", default=[], help="Path to config.xml")

    logs = sub.add_parser("logs", help="Download logs from the server")
    logs_sub = logs.add_subparsers(dest="logs_command", required=True)
    pull = logs_sub.add_parser("pull", help="Download logs to a local folder")
    pull.add_argument("--data", default=".", help="Data repository with host.logsUrl")
    pull.add_argument("--url", default="", help="Override host.logsUrl")
    pull.add_argument("--out", default=".server-state")

    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            return _init(Path(args.data), args.force)
        if args.command == "check":
            return _check(Path(args.data))
        if args.command == "generate":
            return _generate(Path(args.data), Path(args.out))
        if args.command == "apply":
            return _apply(Path(args.data))
        if args.command == "geo-update":
            return _geo_update(Path(args.data))
        if args.command == "api" and args.api_command == "serve":
            return _api_serve(args)
        if args.command == "api" and args.api_command == "token":
            return _api_token(Path(args.file))
        if args.command == "syncthing" and args.syncthing_command == "disable-stun":
            return _syncthing_disable_stun([Path(item) for item in args.config])
        if args.command == "logs" and args.logs_command == "pull":
            return _logs(Path(args.data), args.url, Path(args.out))
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 1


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
    result = refresh_geo(model, data_dir.resolve())
    print(json.dumps(result, ensure_ascii=False))
    return 0


def _api_serve(args) -> int:
    data_dir = Path(args.data).resolve() if args.data else None
    configure_from_data(data_dir, demo=args.demo)
    token = load_token()
    if not token:
        raise RuntimeError("API token missing. Create /etc/jarops/api.token or set JAROPS_API_TOKEN")
    serve(args.host, args.port, token)
    return 0


def _api_token(path: Path) -> int:
    token = ensure_server_token(path)
    print(str(path))
    if token:
        print("token ready")
    return 0


def _syncthing_disable_stun(configs: list[Path]) -> int:
    result = disable_stun(configs or None)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _logs(data_dir: Path, url: str, out_dir: Path) -> int:
    if not url:
        url = str(load_host(data_dir)["host"]["logsUrl"])
    fetched = pull_logs(url, out_dir, data_dir=data_dir.resolve())
    print(f"saved {', '.join(fetched)} to {out_dir}")
    return 0

