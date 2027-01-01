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

    def test_ignore_broadcast_drops_silently_after_accept_rules(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_data(root)
            model = load_host(root)
            self.assertNotIn("pkttype", generate_firewall(model))
            model["firewall"]["log"]["ignoreBroadcast"] = True
            text = generate_firewall(model)
            quiet = text.index("meta pkttype broadcast counter drop")
            self.assertLess(text.index("tcp dport { 80, 443 } counter accept"), quiet)
            self.assertLess(quiet, text.index("nft-drop-in:"))
            self.assertIn("meta pkttype multicast counter drop", text)

    def test_multiple_docker_nets_and_blocked_private(self):
        from jarops.check import check_model
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_data(root)
            host = root / "config" / "host.yaml"
            host.write_text(host.read_text(encoding="utf-8").replace(
                "dockerNets: 172.16.0.0/12", "dockerNets: [172.16.0.0/12, 192.168.32.0/20]"), encoding="utf-8")
            (root / "config" / "firewall.yaml").write_text(
                "forward:\n  internal:\n    - from: dockerNets\n      to: dockerNets\n"
                "  blockPrivate: true\n  outboundUdp: [53, 123]\n  outboundTcp: [53, 443, 587]\n"
                "output:\n  policy: accept\n", encoding="utf-8")
            model = load_host(root)
            self.assertEqual(check_model(model), [])
            text = generate_firewall(model)
            nets = "{ 172.16.0.0/12, 192.168.32.0/20 }"
            chain = text[text.index("chain forward"):]
            block = chain.index("192.168.0.0/16 } counter drop")
            self.assertLess(chain.index(f"ip saddr {nets} ip daddr {nets} counter accept"), block)
            self.assertLess(chain.index("udp dport 53 counter accept"), block)
            self.assertLess(block, chain.index("icmp"))
            self.assertLess(block, chain.index("tcp dport { 53, 443, 587 } counter accept"))
            self.assertNotIn("nfproto ipv6", chain)

    def test_accept_policy_leaves_forward_and_output_open(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_data(root)
            (root / "config" / "host.yaml").write_text(
                """host:
  name: nas
  serverIp: 192.168.0.20
  homeIp: 192.168.0.0/24
  vpn: 10.5.5.0/24
  logsUrl: https://jmoravec.cz
""",
                encoding="utf-8",
            )
            (root / "config" / "firewall.yaml").write_text(
                """input:
  publicUdp: [22000]
  publicTcp: [80, 443, 25, 587, 993, 22000]
  ssh:
    port: 22
    from: [homeIp, vpn]
forward:
  policy: accept
output:
  policy: accept
""",
                encoding="utf-8",
            )
            model = load_host(root)
            text = generate_firewall(model)
            self.assertIn("hook forward priority filter; policy accept;", text)
            self.assertIn("hook output priority filter; policy accept;", text)
            self.assertIn("ip saddr 192.168.0.0/24 tcp dport 22", text)
            self.assertNotIn("nft-drop-fwd:", text)
            self.assertNotIn("nft-drop-out:", text)
            self.assertNotIn("172.16.0.0/12", text)

    def test_drop_forward_keeps_published_app_ports_closed(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_data(root)
            (root / "config" / "host.yaml").write_text(
                """host:
  name: nas
  serverIp: 192.168.0.20
  homeIp: 192.168.0.0/24
  vpn: 10.5.5.0/24
  dockerNets: 172.16.0.0/12
  logsUrl: https://jmoravec.cz
""",
                encoding="utf-8",
            )
            (root / "config" / "firewall.yaml").write_text(
                """input:
  publicUdp: [22000]
  publicTcp: [80, 443, 25, 587, 993, 22000]
  ssh:
    port: 22
    from: [homeIp, vpn]
forward:
  internal:
    - from: dockerNets
      to: dockerNets
  outboundUdp: [53, 123]
  outboundTcp: [53, 80, 443]
  allow:
    - proto: tcp
      port: 22000
    - proto: udp
      port: 21027
      from: [homeIp]
output:
  policy: accept
""",
                encoding="utf-8",
            )
            model = load_host(root)
            text = generate_firewall(model)
            self.assertIn("hook forward priority filter; policy drop;", text)
            self.assertIn("ip daddr 172.16.0.0/12 tcp dport 22000", text)
            self.assertIn("ip saddr 192.168.0.0/24 ip daddr 172.16.0.0/12 udp dport 21027", text)
            self.assertNotIn("tcp dport 8092", text)
            self.assertNotIn("tcp dport 9443", text)
            self.assertIn("nft-drop-fwd:", text)

    def test_accept_policy_with_docker_nets_passes_check(self):
        from jarops.check import check_model

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_data(root)
            (root / "config" / "host.yaml").write_text(
                """host:
  name: nas
  serverIp: 192.168.0.20
  homeIp: 192.168.0.0/24
  vpn: 10.5.5.0/24
  dockerNets: 172.16.0.0/12
  logsUrl: https://logs.example.com
""",
                encoding="utf-8",
            )
            (root / "config" / "firewall.yaml").write_text(
                """input:
  publicTcp: [80, 443]
  ssh:
    port: 22
    from: [homeIp, vpn]
forward:
  policy: accept
output:
  policy: accept
""",
                encoding="utf-8",
            )
            model = load_host(root)
            self.assertEqual(check_model(model), [])
            text = generate_firewall(model)
            self.assertNotIn("172.16.0.0/12", text)

    def test_missing_docker_wg_is_not_written_as_nft_name(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_data(root)
            (root / "config" / "host.yaml").write_text(
                """host:
  name: nas
  serverIp: 192.168.0.20
  homeIp: 192.168.0.0/24
  vpn: 10.5.5.0/24
  logsUrl: https://logs.example.com
""",
                encoding="utf-8",
            )
            model = load_host(root)
            text = generate_firewall(model)
            self.assertNotIn("dockerWg", text)
            self.assertNotIn("dockerNets", text)
            self.assertIn("ip saddr 192.168.0.0/24 tcp dport 22", text)
            self.assertIn("ip saddr 10.5.5.0/24 tcp dport 22", text)


if __name__ == "__main__":
    unittest.main()
