import io
import json
import unittest
from contextlib import redirect_stdout
from unittest import mock

from jarops import cli
from jarops.output import FORMATTERS, render

LIB = {"name": "libfoo", "suite": "stable-security", "current": "", "candidate": "1.1"}
KERNEL = {"name": "linux-image-amd64", "suite": "stable", "current": "", "candidate": "6.1"}


class OutputTest(unittest.TestCase):
    def test_check_table(self):
        text = render("updates check", {"packages": [KERNEL, LIB], "refreshed": True})
        self.assertIn("2 updates available (1 security)", text)
        self.assertNotIn("INSTALLED", text)
        self.assertLess(text.index("libfoo"), text.index("linux-image"))
        self.assertIn("up to date", render("updates check", {"packages": []}))

    def test_install_separates_remaining(self):
        text = render("updates install", {"installed": 1, "packages": [LIB, KERNEL],
                                          "remaining": [KERNEL], "rebootRequired": True})
        self.assertIn("Installed 1 of 2 updates", text)
        self.assertEqual(text.count("linux-image-amd64"), 1)
        self.assertLess(text.index("Not installed (1)"), text.index("linux-image-amd64"))
        self.assertIn("reboot", text)

    def test_all_formatters_accept_empty(self):
        for kind in ("updates check", "updates install", "service", "apply", "geo-update", "stun"):
            self.assertTrue(render(kind, {}, color=True))

    def test_cli_json_flag(self):
        result = {"ok": True, "packages": []}
        with mock.patch.object(cli, "updates_remote", return_value=result), \
                mock.patch.object(cli, "resolve_data_dir"):
            for extra, check in (([], lambda s: self.assertIn("up to date", s)),
                                 (["--json"], lambda s: self.assertEqual(json.loads(s), result))):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    self.assertEqual(cli.main(["updates", "check", "--url", "http://x", *extra]), 0)
                check(buf.getvalue())


class MoreOutputTest(unittest.TestCase):
    def _error(self, code, body):
        from urllib.error import HTTPError
        from jarops.errors import api_error
        return str(api_error("https://h.example/api/x", HTTPError("u", code, "m", None, io.BytesIO(body))))

    def test_http_errors(self):
        self.assertIn(".jarops/api.token", self._error(401, b'{"error": "unauthorized"}'))
        denied = self._error(403, b"<html>nope</html>")
        self.assertIn("adminAllow", denied)
        self.assertNotIn("<html>", denied)
        self.assertIn("restartServices", self._error(403, b'{"error": "service is not allowed"}'))
        self.assertIn("systemctl status jarops-api", self._error(502, b"<html></html>"))
        self.assertIn("apt broke", self._error(500, b'{"error": "apt broke"}'))

    def test_network_errors(self):
        import socket
        from urllib.error import URLError
        from jarops.errors import api_error
        self.assertIn("Cannot find h", str(api_error("https://h/x", URLError(socket.gaierror()))))
        self.assertIn("in time", str(api_error("https://h/x", TimeoutError())))

    def test_logs_summary(self):
        from pathlib import Path
        from jarops.report import summarize
        raw = {"host": {"hostname": "nas", "disks": [{"mount": "/a_b", "total": 10, "used": 9, "percent": 95}]}}
        text = render("logs", {"summary": summarize(raw, ["host"]), "files": ["raw.json"], "dir": Path("out")})
        self.assertIn("nas: Problems found", text)
        self.assertIn("Disk /a_b is at 95% (9 B of 10 B)", text)
        self.assertIn("overview.md", text)

    def test_simple_outputs(self):
        self.assertIn("Check failed: 1 problem", render("check", {"problems": ["x"], "sites": 1, "files": 2}))
        self.assertIn("skipped", render("init host", {"host": "h", "config": "c", "user": "u", "runner": False}))
        self.assertIn("a.yaml", render("init", {"data": "d", "sites": ["s"], "written": ["a.yaml"], "check": []}))
        self.assertIn("created", render("token", {"path": "p", "existed": False}))
