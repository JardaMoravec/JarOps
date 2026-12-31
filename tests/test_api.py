import json
import os
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from jarops.api import ApiHandler, configure_from_data
from jarops.logs import pull_logs


class ApiReadOnlyTest(unittest.TestCase):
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

    def _request(self, path: str, method: str = "GET", token: str | None = "test-token"):
        headers = {"Accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = Request(self.base + path, headers=headers, method=method)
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

    def test_logs_pull_writes_ide_files(self):
        os.environ["JAROPS_API_TOKEN"] = "test-token"
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            fetched = pull_logs(self.base, out, data_dir=out)
            self.assertIn("raw.json", fetched)
            self.assertIn("overview.md", fetched)
            self.assertTrue((out / "raw.json").is_file())
            self.assertTrue((out / "incidents.md").is_file())
            self.assertTrue((out / "containers.md").is_file())
            self.assertTrue((out / "host.md").is_file())
            raw = json.loads((out / "raw.json").read_text(encoding="utf-8"))
            self.assertEqual(raw["summary"]["source"], "demo")
            self.assertGreater(len(raw["incidents"]["items"]), 100)
            overview = (out / "overview.md").read_text(encoding="utf-8")
            self.assertIn("[Containers](containers.md)", overview)
            self.assertIn("| Time | Kind |", (out / "incidents.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
