import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from jarops import observe
from jarops.report import render_reports


def write(root: Path, files: dict) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n", encoding="utf-8")


class ObserveHostTest(unittest.TestCase):
    def test_disk_free_excludes_reserved_space(self):
        out = "Filesystem Type 1-blocks Used Available Capacity Mounted on\n/dev/sda1 ext4 100 50 45 53% /\n"
        with mock.patch.object(observe, "run", return_value=out):
            disk = observe.load_disks()[0]
        self.assertEqual(disk["free"], 45)
        self.assertEqual(disk["percent"], 52.6)

    def test_os_includes_debian_point_release(self):
        files = {
            "/etc/os-release": 'PRETTY_NAME="Debian GNU/Linux 12 (bookworm)"\nVERSION_ID="12"\nID=debian\n',
            "/etc/debian_version": "12.15\n",
        }
        with mock.patch.object(observe, "_read_text", side_effect=lambda p: files.get(p, "")):
            self.assertEqual(observe.load_os(), "Debian GNU/Linux 12.15 (bookworm)")

    def test_cached_memory(self):
        text = "Buffers: 1 kB\nCached: 2 kB\nSwapCached: 9 kB\nSReclaimable: 3 kB\n"
        self.assertEqual(observe.memory_cached(text), 6 * 1024)

    def test_temperatures_from_hwmon(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, {
                "hwmon/hwmon0/name": "acpitz",
                "hwmon/hwmon0/temp1_input": "27800",
                "hwmon/hwmon1/name": "nvme",
                "hwmon/hwmon1/temp1_input": "41850",
                "hwmon/hwmon1/temp2_input": "60000",
                "hwmon/hwmon1/device/model": "Disk  ",
                "hwmon/hwmon2/name": "coretemp",
                "hwmon/hwmon2/temp1_input": "58000",
                "hwmon/hwmon2/temp1_label": "Package id 0",
                "hwmon/hwmon2/temp2_input": "57000",
                "hwmon/hwmon2/temp2_label": "Core 0",
                "hwmon/hwmon2/temp10_input": "56000",
                "hwmon/hwmon2/temp10_label": "Core 8",
                "thermal/thermal_zone0/type": "acpitz",
                "thermal/thermal_zone0/temp": "27800",
                "thermal/thermal_zone1/type": "x86_pkg_temp",
                "thermal/thermal_zone1/temp": "58000",
            })
            temps = observe.load_temperatures(root / "hwmon", root / "thermal")
        self.assertEqual([t["name"] for t in temps],
                         ["CPU package", "CPU core 0", "CPU core 8", "Drive device (Disk)", "acpitz"])
        self.assertEqual(temps[3]["kind"], "nvme")

    def test_report_shows_new_fields(self):
        host = observe.demo_host()
        host["temperatures"] = [
            {"name": "CPU core 0", "celsius": 80.0, "kind": "cpu"},
            {"name": "CPU core 1", "celsius": 82.0, "kind": "cpu"},
            {"name": "Drive nvme0", "celsius": 72.0, "kind": "nvme"},
        ]
        raw = {"host": host, "updates": {"packages": []}}
        text = render_reports(raw, ["host", "updates"])["host.md"]
        for expected in ("12.15", "6.1.0-61-amd64", "| Server time |", "| Processes | 142 |",
                         "cached", "22.0 GiB", "(updates.md)"):
            self.assertIn(expected, text)
        self.assertIn("Temperature CPU core 1 is 82.0", text)
        self.assertNotIn("Temperature CPU core 0", text)
        self.assertIn("Temperature Drive nvme0 is 72.0", text)
