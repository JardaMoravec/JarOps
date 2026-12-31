import unittest

from jarops.yaml_lite import load_yaml


class YamlLiteTest(unittest.TestCase):
    def test_admin_allow_keeps_ipv6(self):
        data = load_yaml(
            """
host:
  adminAllow:
    - 127.0.0.1
    - ::1
    - 10.8.0.0/24
sites:
  - file: example.com
    names: [example.com, "*.example.com"]
"""
        )
        self.assertEqual(data["host"]["adminAllow"][1], "::1")
        self.assertEqual(data["sites"][0]["names"][1], "*.example.com")

    def test_load_split_data_dir(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from jarops.model import load_host

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config" / "sites").mkdir(parents=True)
            (root / "config" / "host.yaml").write_text(
                """
host:
  name: example
  serverIp: 203.0.113.10
  homeIp: 203.0.113.20
  vpn: 10.8.0.0/24
  dockerNets: 172.16.0.0/12
  dockerWg: 172.27.0.0/16
  wgPort: 51820
  logsUrl: https://logs.example.com
""",
                encoding="utf-8",
            )
            (root / "config" / "firewall.yaml").write_text(
                "dockerMailTcp: [587]\n",
                encoding="utf-8",
            )
            (root / "config" / "sites" / "example.com.yaml").write_text(
                """
file: example.com
type: proxy
names: [example.com]
upstream: http://127.0.0.1:8080
""",
                encoding="utf-8",
            )
            model = load_host(root)
            self.assertEqual(model["host"]["name"], "example")
            self.assertEqual(model["host"]["restartServices"], [])
            self.assertEqual(model["firewall"]["dockerMailTcp"], [587])
            self.assertEqual(model["sites"][0]["file"], "example.com")


if __name__ == "__main__":
    unittest.main()
