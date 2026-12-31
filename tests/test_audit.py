import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from jarops.audit import log_event, read_events


class AuditLogTest(unittest.TestCase):
    def setUp(self):
        self._old = os.environ.get("JAROPS_AUDIT_LOG")

    def tearDown(self):
        if self._old is None:
            os.environ.pop("JAROPS_AUDIT_LOG", None)
        else:
            os.environ["JAROPS_AUDIT_LOG"] = self._old

    def test_log_and_read_newest_first(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "commands.log"
            os.environ["JAROPS_AUDIT_LOG"] = str(path)
            log_event("service restart", ok=True, source="api", target="nginx")
            log_event("apply", ok=False, source="cli", detail="nginx -t failed")
            payload = read_events()
            self.assertEqual(payload["count"], 2)
            self.assertEqual(payload["items"][0]["command"], "apply")
            self.assertFalse(payload["items"][0]["ok"])
            self.assertEqual(payload["items"][1]["target"], "nginx")
            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(json.loads(lines[0])["command"], "service restart")

    def test_demo_write_is_skipped(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "commands.log"
            os.environ["JAROPS_AUDIT_LOG"] = str(path)
            log_event("service restart", ok=True, source="api", demo=True)
            self.assertFalse(path.exists())
