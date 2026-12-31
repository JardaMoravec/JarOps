import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from jarops.firewall import generate_firewall, mail_ports
from jarops.init import init_data
from jarops.model import load_host


class FirewallYamlTest(unittest.TestCase):
    def test_demo_firewall_yaml_loads_generic_policy(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_data(root)
            model = load_host(root)
            raw = model["firewall"]
            self.assertEqual(raw["input"]["publicTcp"], [80, 443])
            self.assertEqual(raw["input"]["ssh"]["from"], ["homeIp", "vpn", "dockerWg"])
            self.assertEqual(mail_ports(raw), [])
            self.assertEqual(raw["geoDrop"]["setName"], "geo_drop")

    def test_demo_generated_rules_match_generic_policy(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_data(root)
            model = load_host(root)
            text = generate_firewall(model)
            for token in (
                "udp dport 51820",
                "ip saddr 203.0.113.20 tcp dport 22",
                "ip saddr 10.8.0.0/24 tcp dport 22",
                "ip saddr 172.27.0.0/16 tcp dport 22",
                "nft-drop-geo:",
                "tcp dport { 80, 443 }",
                "ip daddr 127.0.0.0/8",
                "flags skuid",
                "/etc/nftables.d/geo-drop.nft",
            ):
                self.assertIn(token, text)
            self.assertNotIn("tcp dport 22000", text)
            self.assertNotIn("tcp dport 587", text)


if __name__ == "__main__":
    unittest.main()
