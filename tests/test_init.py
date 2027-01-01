import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from jarops.check import check_model
from jarops.firewall import generate_firewall
from jarops.host import bundled_script_names, resolve_runner_labels, write_host_tree
from jarops.init import init_data
from jarops.model import load_host
from jarops.nginx import generate_nginx


class InitDemoTest(unittest.TestCase):
    def test_init_writes_demo_repo_and_check_passes(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = init_data(root)
            self.assertTrue((root / "config" / "host.yaml").is_file())
            self.assertTrue((root / "config" / "firewall.yaml").is_file())
            self.assertTrue((root / "config" / "sites" / "example.com.yaml").is_file())
            self.assertTrue((root / "requirements.txt").is_file())
            self.assertEqual(result["check"], [])
            model = load_host(root)
            self.assertEqual(model["host"]["restartServices"], ["nginx", "nftables"])
            self.assertEqual(check_model(model), [])
            generated = generate_nginx(model)
            self.assertIn("nginx/sites-available/admin.example.com", generated)
            self.assertIn("proxy_ssl_verify off;", generated["nginx/sites-available/admin.example.com"])
            self.assertIn("nginx/html/admin-403.html", generated)
            self.assertIn("This page is only available from an allowed network.", generated["nginx/html/admin-403.html"])
            self.assertIn("prefers-color-scheme: dark", generated["nginx/html/admin-403.html"])
            self.assertIn("nginx/sites-available/logs.example.com", generated)
            firewall = generate_firewall(model)
            self.assertIn("tcp dport 22", firewall)
            self.assertIn("nft-drop-geo:", firewall)

    def test_init_refuses_existing_host_without_force(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_data(root)
            with self.assertRaises(RuntimeError):
                init_data(root)

    def test_host_init_writes_scripts_and_data_dirs(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "jarops-host"
            result = write_host_tree(root)
            self.assertTrue((root / "scripts" / "install-sudoers.sh").is_file())
            self.assertTrue((root / "scripts" / "jarops-apply.sh").is_file())
            self.assertTrue((root / "data" / "config" / "sites").is_dir())
            self.assertIn("install-runner.sh", bundled_script_names())
            self.assertEqual(result["data"], str(root.resolve() / "data"))

    def test_runner_labels_come_from_host_name(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_data(root)
            self.assertEqual(resolve_runner_labels("", root), "example")
            self.assertEqual(resolve_runner_labels("nas", root), "nas")


if __name__ == "__main__":
    unittest.main()
