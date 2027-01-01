import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from jarops.apply import _cert_domains, _missing_cert_requests, _with_acme_bootstrap
from jarops.check import check_model
from jarops.init import init_data
from jarops.model import load_host
from jarops.nginx import generate_nginx, render_acme_bootstrap


class ApiSiteTest(unittest.TestCase):
    def test_logs_url_adds_missing_api_vhost(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_data(root)
            (root / "config" / "host.yaml").write_text(
                """host:
  name: nas
  serverIp: 82.150.170.3
  homeIp: 192.168.0.0/24
  vpn: 10.5.5.0/24
  logsUrl: https://jarops.jmoravec.cz
""",
                encoding="utf-8",
            )
            model = load_host(root)
            files = [site["file"] for site in model["sites"]]
            self.assertIn("jarops.jmoravec.cz", files)
            generated = generate_nginx(model)
            text = generated["nginx/sites-available/jarops.jmoravec.cz"]
            self.assertIn("proxy_pass http://127.0.0.1:9088;", text)
            self.assertIn("admin-allow.conf", text)
            self.assertEqual(check_model(model), [])

    def test_default_bootstrap_stays_on_http(self):
        text = render_acme_bootstrap({"file": "default", "type": "default", "cert": "example.com"})
        self.assertIn("listen 80 default_server;", text)
        self.assertNotIn("ssl_certificate", text)
        self.assertNotIn("listen 443", text)

    def test_missing_certs_group_shared_default_name(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_data(root)
            model = load_host(root)
            requests = _missing_cert_requests(model)
            names = {item["cert"]: item["names"] for item in requests}
            self.assertIn("example.com", names)
            self.assertIn("example.com", names["example.com"])
            self.assertIn("www.example.com", names["example.com"])
            self.assertEqual(_cert_domains({"file": "default", "type": "default", "cert": "example.com"}), ["example.com"])
            generated = generate_nginx(model)
            bootstrap = _with_acme_bootstrap(generated, model)
            self.assertNotIn("ssl_certificate", bootstrap["nginx/sites-available/default"])
            self.assertIn("acme-challenge.conf", bootstrap["nginx/sites-available/example.com"])


if __name__ == "__main__":
    unittest.main()
