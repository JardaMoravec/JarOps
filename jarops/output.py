"""Readable terminal output for command results."""

from __future__ import annotations

import json
import os
import sys

from jarops.report import _is_security, _parse_time, _plural, _time

COLORS = {"green": "32", "yellow": "33", "red": "31", "cyan": "36", "dim": "2", "bold": "1"}


def _use_color(stream=None) -> bool:
    stream = stream or sys.stdout
    if os.environ.get("NO_COLOR") or not stream.isatty():
        return False
    if os.name == "nt":
        import ctypes

        kernel = ctypes.windll.kernel32
        handle = kernel.GetStdHandle(-12 if stream is sys.stderr else -11)
        mode = ctypes.c_uint32()
        # ENABLE_VIRTUAL_TERMINAL_PROCESSING
        return bool(kernel.GetConsoleMode(handle, ctypes.byref(mode))
                    and kernel.SetConsoleMode(handle, mode.value | 4))
    return os.environ.get("TERM") != "dumb"


class Out:
    def __init__(self, color: bool = False):
        self.color = color
        self.lines: list[str] = []

    def c(self, text, style: str) -> str:
        return f"\033[{COLORS[style]}m{text}\033[0m" if self.color else str(text)

    def add(self, *lines: str) -> None:
        self.lines.extend(lines)

    def title(self, mark: str, style: str, text: str) -> None:
        self.add(f"{self.c(mark, style)} {self.c(text, 'bold')}")

    def facts(self, rows: list[tuple]) -> None:
        rows = [(k, v) for k, v in rows if v not in (None, "")]
        width = max((len(k) for k, _ in rows), default=0)
        self.add(*(f"  {self.c(k.ljust(width), 'dim')}  {v}" for k, v in rows))

    def table(self, headers: list[str], rows: list[list]) -> None:
        """Cells are strings or (text, style) pairs."""
        cells = [[(str(v[0]), v[1]) if isinstance(v, tuple) else (str(v or "-"), "") for v in row] for row in rows]
        widths = [max(len(r[i]) for r in [headers] + [[v for v, _ in row] for row in cells])
                  for i in range(len(headers))]

        def line(row):
            parts = []
            for i, (text, style) in enumerate(row):
                padded = text.ljust(widths[i]) if i < len(row) - 1 else text
                parts.append(self.c(padded, style) if style else padded)
            return "  " + "  ".join(parts)

        self.add(line([(h, "dim") for h in headers]),
                 "  " + self.c("  ".join("-" * w for w in widths), "dim"))
        self.add(*(line(row) for row in cells))

    def text(self) -> str:
        return "\n".join(self.lines)


def _packages(out: Out, packages: list[dict]) -> None:
    packages = sorted(packages, key=lambda p: (not _is_security(p), str(p.get("name"))))
    known = any(p.get("current") for p in packages)
    headers = ["TYPE", "PACKAGE"] + (["INSTALLED"] if known else []) + ["VERSION"]
    rows = []
    for p in packages:
        kind = ("security", "yellow") if _is_security(p) else ("regular", "cyan")
        rows.append([kind, p.get("name")] + ([p.get("current")] if known else []) + [p.get("candidate")])
    out.table(headers, rows)


def _reboot(out: Out, result: dict) -> None:
    if result.get("rebootRequired"):
        out.add("", out.c("! The server needs a reboot to finish the updates.", "yellow"))
        for reason in result.get("rebootReasons") or []:
            out.add(f"  {reason}")


def _updates_check(out: Out, result: dict) -> None:
    packages = result.get("packages") or []
    if not packages:
        out.title("OK", "green", "System is up to date")
    else:
        security = sum(1 for p in packages if _is_security(p))
        extra = f" ({security} security)" if security else ""
        out.title("!", "yellow" if security else "cyan", f"{_plural(len(packages), 'update')} available{extra}")
        out.add("")
        _packages(out, packages)
        out.add("", f"Install with: {out.c('jarops updates install', 'bold')}")
    if result.get("refreshed") is False:
        out.add(out.c("Using cached package lists.", "dim"))
    _reboot(out, result)


def _updates_install(out: Out, result: dict) -> None:
    packages = result.get("packages") or []
    remaining = result.get("remaining") or []
    if not packages:
        out.title("OK", "green", "Nothing to install, the system is up to date")
        _reboot(out, result)
        return
    left = {p.get("name") for p in remaining}
    done = [p for p in packages if p.get("name") not in left]
    count = result.get("installed", len(done))
    out.title("!" if remaining else "OK", "yellow" if remaining else "green",
              f"Installed {count} of {_plural(len(packages), 'update')}")
    if done:
        out.add("")
        _packages(out, done)
    if remaining:
        out.add("", out.c(f"Not installed ({len(remaining)}):", "yellow"))
        _packages(out, remaining)
        out.add("", "These updates are on hold or would remove other packages.",
                f"Review them on the server with: {out.c('sudo apt full-upgrade', 'bold')}")
    _reboot(out, result)


def _service(out: Out, result: dict) -> None:
    verb = {"start": "started", "stop": "stopped", "restart": "restarted"}.get(result.get("action"), "done")
    out.title("OK", "green", f"Service {result.get('service')} {verb}")


def _apply(out: Out, result: dict) -> None:
    started, finished = _parse_time(result.get("started")), _parse_time(result.get("finished"))
    took = f" in {(finished - started).total_seconds():.0f}s" if started and finished else ""
    out.title("OK", "green", f"nginx and firewall applied{took}")
    certbot, api = result.get("certbot") or {}, result.get("api") or {}
    out.facts([
        ("Finished", _time(result.get("finished"))),
        ("Source", result.get("data")),
        ("Backup", result.get("backup")),
        ("API", api.get("service")),
        ("Config", f"{api['data']}/config" if api.get("data") else ""),
        ("Token", api.get("tokenFile")),
        ("Certbot", certbot.get("hook")),
    ])
    for key, label, style in (("migrated", "Renewals switched to webroot", "cyan"),
                              ("skipped", "Renewals not switched", "yellow")):
        names = certbot.get(key) or []
        if names:
            out.add("", out.c(f"{label} ({len(names)}):", style), *(f"  {n}" for n in names))


def _geo(out: Out, result: dict) -> None:
    if result.get("skipped"):
        out.title("--", "dim", "Geo update skipped, no geoDrop sources configured")
        return
    out.title("OK", "green", f"Geo lists updated: {result.get('entries', 0):,} networks")
    out.facts([("File", result.get("include"))])


def _stun(out: Out, result: dict) -> None:
    out.title("OK", "green", "Syncthing STUN keepalives disabled")
    for item in result.get("updated") or []:
        out.facts([("Config", item.get("config")), ("Backup", item.get("backup"))])
    out.facts([("Restarted", ", ".join(result.get("restarted") or []))])


LEVELS = {
    "ok": ("OK", "green"), "warn": ("WARN", "yellow"), "bad": ("FAIL", "red"),
    "info": ("INFO", "cyan"), "idle": ("--", "dim"),
}


def _logs(out: Out, result: dict) -> None:
    summary = result["summary"]
    verdict = {"ok": "Everything looks good", "warn": "Some things need attention", "bad": "Problems found"}
    mark, style = LEVELS[summary["level"]]
    host = f"{summary['host']}: " if summary["host"] else ""
    out.title(mark, style, host + verdict[summary["level"]])
    out.add("")
    out.table(["STATE", "AREA", "STATUS"], [[LEVELS[level], title, text] for level, title, text in summary["areas"]])
    if summary["notes"]:
        out.add("", out.c("Needs attention:", "bold"))
        for level, title, text in summary["notes"]:
            mark, style = LEVELS[level]
            out.add(f"  {out.c(mark.ljust(4), style)}  {title}: {text}")
    out.add("", out.c(f"Saved {len(result['files'])} files.", "dim"),
            f"Details: {out.c(result['dir'] / 'md' / 'overview.md', 'bold')}")


def _problems(out: Out, problems: list[str]) -> None:
    out.add(*(f"  {out.c('-', 'red')} {p}" for p in problems))


def _check(out: Out, result: dict) -> None:
    problems = result["problems"]
    if problems:
        out.title("FAIL", "red", result.get("title") or f"Check failed: {_plural(len(problems), 'problem')}")
        _problems(out, problems)
    else:
        out.title("OK", "green", "Check passed")
    if "sites" in result:
        out.facts([("Sites", str(result["sites"])), ("Generated files", str(result["files"]))])


def _generate(out: Out, result: dict) -> None:
    out.title("OK", "green", f"Wrote {_plural(result['files'], 'file')} to {result['dir']}")


def _init(out: Out, result: dict) -> None:
    out.title("OK", "green", f"Initialized {result['data']}")
    out.facts([("Sites", ", ".join(result["sites"]))])
    if result["written"]:
        out.add("", out.c(f"Created files ({len(result['written'])}):", "cyan"), *(f"  {f}" for f in result["written"]))
    out.add("")
    _check(out, {"problems": result["check"]})
    if not result["check"]:
        out.add("Next: replace the demo values in config/ with your own.")


def _init_host(out: Out, result: dict) -> None:
    out.title("OK", "green", f"Server prepared in {result['host']}")
    runner = f"installed, labels {result['labels']}" if result["runner"] else out.c("skipped", "yellow")
    out.facts([("Config", f"{result['config']} (filled by apply)"),
               ("Runner user", result["user"]), ("Runner", runner)])
    out.add("", "Next: push to main or run the workflow in GitHub Actions." if result["runner"]
            else "Next: rerun with --url and --token to install the runner.")


def _version(out: Out, result: dict) -> None:
    mark, style = {"current": ("OK", "green"), "outdated": ("!", "yellow"),
                   "unknown": ("FAIL", "red")}.get(result["status"], ("!", "cyan"))
    out.title(mark, style, result["message"])
    out.facts([("Installed", result["installed"]), ("Latest", result["latest"])])
    if result.get("update"):
        out.add("", f"Update with: {out.c(result['update'], 'bold')}")


def _token(out: Out, result: dict) -> None:
    out.title("OK", "green", "API token is ready" if result["existed"] else "API token created")
    out.facts([("File", result["path"])])


FORMATTERS = {
    "logs": _logs,
    "check": _check,
    "generate": _generate,
    "init": _init,
    "init host": _init_host,
    "version": _version,
    "token": _token,
    "updates check": _updates_check,
    "updates install": _updates_install,
    "service": _service,
    "apply": _apply,
    "geo-update": _geo,
    "stun": _stun,
}


def render(kind: str, result: dict, color: bool = False) -> str:
    out = Out(color)
    FORMATTERS[kind](out, result)
    if result.get("source") == "demo":
        out.add(out.c("(demo data)", "dim"))
    return out.text()


def _print(text: str, stream) -> None:
    encoding = getattr(stream, "encoding", None) or "utf-8"
    print(text.encode(encoding, errors="replace").decode(encoding, errors="replace"), file=stream)


def show_error(exc: Exception) -> None:
    out = Out(_use_color(sys.stderr))
    lines = (str(exc).strip() or type(exc).__name__).splitlines()
    out.title("ERROR", "red", lines[0])
    out.add(*(f"  {line}" for line in lines[1:]))
    _print(out.text(), sys.stderr)


def show(kind: str, result: dict, as_json: bool = False, error: bool = False) -> None:
    if not as_json:
        stream = sys.stderr if error else sys.stdout
        _print(render(kind, result, _use_color(stream)), stream)
        return
    print(json.dumps(result, ensure_ascii=False, indent=2))


def progress(text: str, as_json: bool = False) -> None:
    if not as_json and sys.stderr.isatty():
        print(text, file=sys.stderr, flush=True)
