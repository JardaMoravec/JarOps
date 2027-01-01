import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from jarops.logs import LOG_PARTS, write_snapshot
from jarops.report import render_reports


def drop(time, src="198.51.100.7", kind="geo"):
    return {"time": time, "kind": kind, "src": src, "dst": "192.168.0.2", "proto": "TCP", "dport": "443"}


class ReportTest(unittest.TestCase):
    def test_snapshots_are_dated_and_kept(self):
        now = datetime(2027, 1, 2, 3, 4, 5)
        with TemporaryDirectory() as tmp:
            first = write_snapshot({}, ["apply"], Path(tmp), now)["dir"]
            second = write_snapshot({}, ["apply"], Path(tmp), now)["dir"]
            self.assertEqual(first, Path(tmp) / "2027-01-02" / "03-04-05")
            self.assertNotEqual(first, second)
            self.assertTrue((first / "raw.json").is_file())
            self.assertTrue((first / "md" / "apply.md").is_file())
            self.assertEqual(list(first.glob("*.md")), [])

    def test_empty_data_renders(self):
        reports = render_reports({}, list(LOG_PARTS))
        self.assertEqual(len(reports), 9)
        for name, text in reports.items():
            self.assertIn("## Summary", text, name)

    def test_incidents_are_grouped(self):
        items = [drop("2027-01-01 10:00:00", "8.8.8.8"), drop("2027-01-01 11:00:00", "8.8.8.8")]
        text = render_reports({"incidents": {"items": items}}, ["firewall"])["incidents.md"]
        self.assertIn("| **2** | 🔴 **geo** | `8.8.8.8`", text)
        self.assertIn("TCP 443 (HTTPS)", text)
        self.assertIn("## Activity by hour", text)

    def test_container_attempt_is_alert(self):
        out = {**drop("2027-01-01 10:00:00", "172.18.0.2", "fwd"), "dport": "22", "owner": "container web"}
        inbound = {**out, "owner": "destination container web"}
        text = render_reports({"incidents": {"items": [out]}}, ["firewall"])["overview.md"]
        self.assertIn("Container `web` tried 1 blocked connection: TCP 22 (SSH)", text)
        text = render_reports({"incidents": {"items": [inbound]}}, ["firewall"])["overview.md"]
        self.assertNotIn("tried", text)

    def test_problems_reach_overview(self):
        raw = {
            "applyStatus": {"ok": False, "error": "boom"},
            "host": {"disks": [{"mount": "/", "total": 100, "used": 95, "percent": 95}]},
            "containers": {"items": [{"name": "db", "state": "running", "health": "unhealthy", "status": "Up"}]},
        }
        text = render_reports(raw, ["apply", "host", "containers"])["overview.md"]
        self.assertIn("Problems found", text)
        self.assertIn("Apply failed: boom", text)
        self.assertIn("Disk / is at", text)
        self.assertIn("`db`", text)

    def test_nginx_parsing_and_escaping(self):
        lines = [
            "2027/01/01 10:00:00 [error] 1#1: *5 upstream timed out",
            '1.2.3.4 - - [01/Jan/2027:10:00:01 +0100] "GET /a|b HTTP/1.1" 502 10 "-" "x"',
        ]
        text = render_reports({"nginxLogs": {"lines": lines}}, ["nginx"])["nginx.md"]
        self.assertIn("upstream timed out", text)
        self.assertIn("🔴 **502**", text)
        self.assertIn("`GET /a\\|b`", text)
