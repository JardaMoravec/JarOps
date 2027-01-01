import json
import os
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from jarops.api import (
    ApiHandler,
    configure_from_data,
    install_updates_remote,
    restart_remote,
    service_remote,
    updates_remote,
)
from jarops.logs import pull_logs
from jarops.updates import UPGRADABLE_RE


class ApiHostTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configure_from_data(None, demo=True)
        ApiHandler.token = "test-token"
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), ApiHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _request(
        self,
        path: str,
        method: str = "GET",
        token: str | None = "test-token",
        payload: dict | None = None,
    ):
        headers = {"Accept": "application/json"}
        data = None
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = Request(self.base + path, data=data, headers=headers, method=method)
        with urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read().decode("utf-8"))

    def test_get_requires_token(self):
        with self.assertRaises(HTTPError) as raised:
            self._request("/api/summary", token=None)
        self.assertEqual(raised.exception.code, 401)

    def test_get_summary_containers_and_host(self):
        status, summary = self._request("/api/summary")
        self.assertEqual(status, 200)
        self.assertEqual(summary["source"], "demo")
        _, containers = self._request("/api/containers")
        self.assertTrue(containers["available"])
        _, host = self._request("/api/host")
        self.assertTrue(host["available"])

    def test_write_methods_are_rejected(self):
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            with self.assertRaises(HTTPError) as raised:
                self._request("/api/summary", method=method)
            self.assertEqual(raised.exception.code, 405)

    def test_restart_requires_token(self):
        with self.assertRaises(HTTPError) as raised:
            self._request("/api/service/restart", method="POST", token=None, payload={"name": "nginx"})
        self.assertEqual(raised.exception.code, 401)

    def test_restart_rejects_service_outside_allowlist(self):
        with self.assertRaises(HTTPError) as raised:
            self._request("/api/service/restart", method="POST", payload={"name": "ssh"})
        self.assertEqual(raised.exception.code, 403)

    def test_restart_allowed_service_in_demo(self):
        status, payload = self._request(
            "/api/service/restart",
            method="POST",
            payload={"name": "nginx"},
        )
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["service"], "nginx")
        self.assertEqual(payload["action"], "restart")
        self.assertEqual(payload["source"], "demo")

    def test_start_and_stop_allowed_service_in_demo(self):
        for action in ("start", "stop"):
            status, payload = self._request(
                f"/api/service/{action}",
                method="POST",
                payload={"name": "nginx"},
            )
            self.assertEqual(status, 200)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["service"], "nginx")
            self.assertEqual(payload["action"], action)
            self.assertEqual(payload["source"], "demo")

    def test_stop_rejects_service_outside_allowlist(self):
        with self.assertRaises(HTTPError) as raised:
            self._request("/api/service/stop", method="POST", payload={"name": "ssh"})
        self.assertEqual(raised.exception.code, 403)

    def test_restart_remote_cli_helper(self):
        os.environ["JAROPS_API_TOKEN"] = "test-token"
        result = restart_remote(self.base, "nftables")
        self.assertTrue(result["ok"])
        self.assertEqual(result["service"], "nftables")
        self.assertEqual(result["action"], "restart")

    def test_service_remote_start_helper(self):
        os.environ["JAROPS_API_TOKEN"] = "test-token"
        result = service_remote(self.base, "start", "nginx")
        self.assertTrue(result["ok"])
        self.assertEqual(result["action"], "start")

    def test_updates_check_in_demo(self):
        status, payload = self._request("/api/updates?refresh=0")
        self.assertEqual(status, 200)
        self.assertEqual(payload["source"], "demo")
        self.assertGreaterEqual(payload["count"], 1)
        self.assertEqual(payload["packages"][0]["name"], "nginx")

    def test_updates_install_in_demo(self):
        status, payload = self._request("/api/updates/install", method="POST", payload={})
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["source"], "demo")

    def test_updates_remote_cli_helpers(self):
        os.environ["JAROPS_API_TOKEN"] = "test-token"
        listed = updates_remote(self.base, refresh=False)
        self.assertEqual(listed["packages"][0]["candidate"], "1.22.1-9")
        installed = install_updates_remote(self.base)
        self.assertTrue(installed["ok"])

    def test_commands_log_in_demo(self):
        status, payload = self._request("/api/commands")
        self.assertEqual(status, 200)
        self.assertEqual(payload["source"], "demo")
        self.assertEqual(payload["items"][0]["command"], "service restart")

    def test_upgradable_line_parser(self):
        match = UPGRADABLE_RE.match(
            "nginx/stable 1.22.1-9 amd64 [upgradable from: 1.22.1-8]"
        )
        self.assertIsNotNone(match)
        self.assertEqual(match.group("name"), "nginx")
        self.assertEqual(match.group("current"), "1.22.1-8")

    def test_logs_pull_writes_ide_files(self):
        os.environ["JAROPS_API_TOKEN"] = "test-token"
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            fetched = pull_logs(self.base, out, data_dir=out)
            out = fetched["dir"]
            fetched = fetched["files"]
            self.assertIn("raw.json", fetched)
            self.assertIn("md/overview.md", fetched)
            self.assertTrue((out / "raw.json").is_file())
            self.assertTrue((out / "md/incidents.md").is_file())
            self.assertTrue((out / "md/containers.md").is_file())
            self.assertTrue((out / "md/host.md").is_file())
            self.assertTrue((out / "md/updates.md").is_file())
            self.assertTrue((out / "md/commands.md").is_file())
            raw = json.loads((out / "raw.json").read_text(encoding="utf-8"))
            self.assertEqual(raw["summary"]["source"], "demo")
            self.assertGreater(len(raw["incidents"]["items"]), 100)
            overview = (out / "md/overview.md").read_text(encoding="utf-8")
            self.assertIn("[Containers](containers.md)", overview)
            self.assertIn("| Time | Kind |", (out / "md/incidents.md").read_text(encoding="utf-8"))

    def test_logs_pull_only_firewall(self):
        os.environ["JAROPS_API_TOKEN"] = "test-token"
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            fetched = pull_logs(self.base, out, data_dir=out, only=["firewall"])
            out = fetched["dir"]
            fetched = fetched["files"]
            self.assertIn("md/firewall.md", fetched)
            self.assertIn("md/incidents.md", fetched)
            self.assertNotIn("md/nginx.md", fetched)
            self.assertTrue((out / "md/firewall.md").is_file())
            self.assertTrue((out / "md/incidents.md").is_file())
            self.assertFalse((out / "md/nginx.md").exists())
            raw = json.loads((out / "raw.json").read_text(encoding="utf-8"))
            self.assertEqual(raw["parts"], ["firewall"])
            self.assertIn("summary", raw)
            self.assertIn("incidents", raw)
            self.assertNotIn("nginxLogs", raw)
            self.assertNotIn("containers", raw)


if __name__ == "__main__":
    unittest.main()
