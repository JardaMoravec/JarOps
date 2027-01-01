import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from jarops import certbot, host
from jarops.init import init_data
from jarops.model import load_host

RENEWAL = """version = 2.1.0
archive_dir = /etc/letsencrypt/archive/example.com

# Options used in the renewal process
[renewalparams]
account = abc
authenticator = nginx
installer = nginx
server = https://acme-v02.api.letsencrypt.org/directory
"""


class HostTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root / "src"
        init_data(self.source)

    def test_store_replaces_old_config(self):
        target = self.root / "data"
        host.store_host_data(self.source, target)
        (self.source / "config" / "sites" / "admin.example.com.yaml").unlink()
        host.store_host_data(self.source, target)
        self.assertFalse((target / "config" / "sites" / "admin.example.com.yaml").exists())
        self.assertEqual(load_host(target)["host"]["name"], "example")
        self.assertEqual([p.name for p in target.iterdir()], ["config"])
        self.assertEqual(host.store_host_data(target, target), target)

    def test_config_lives_directly_in_host_dir(self):
        with mock.patch.object(host, "ETC_DIR", self.root):
            self.assertEqual(host.host_data_dir(), Path("/opt/jarops"))
            (self.root / "home").write_text("/srv/custom\n")
            self.assertEqual(host.host_data_dir(), Path("/srv/custom"))

    def test_store_removes_only_empty_legacy_data(self):
        target = self.root / "opt"
        (target / "data" / "config" / "sites").mkdir(parents=True)
        host.store_host_data(self.source, target)
        self.assertEqual([p.name for p in target.iterdir()], ["config"])
        (target / "data").mkdir()
        (target / "data" / "keep").write_text("x")
        host.store_host_data(self.source, target)
        self.assertTrue((target / "data" / "keep").exists())

    def test_store_refuses_git_checkout(self):
        target = self.root / "data"
        (target / ".git").mkdir(parents=True)
        with self.assertRaises(RuntimeError):
            host.store_host_data(self.source, target)

    def test_wrapper_updates_from_fixed_source(self):
        wrapper = host.render_apply_wrapper("/usr/bin/python3")
        self.assertIn(host.JAROPS_SOURCE, wrapper)
        self.assertNotIn("requirements.txt", wrapper)
        self.assertIn('exec /usr/bin/python3 -P -m jarops apply --data "$DATA_DIR"', wrapper)

    def test_ensure_api_writes_unit_and_hides_token(self):
        unit = self.root / "jarops-api.service"
        token = self.root / "etc" / "api.token"
        with mock.patch.multiple(host, API_UNIT=unit, ETC_DIR=token.parent, STATE_DIR=self.root / "state"), \
                mock.patch("jarops.api.TOKEN_FILE", token), \
                mock.patch.dict("os.environ", {"JAROPS_API_TOKEN": ""}), \
                mock.patch.object(host.subprocess, "run") as run:
            result = host.ensure_api(self.source)
        self.assertIn(f"api serve --data {self.source.as_posix()}", unit.read_text())
        self.assertNotIn(token.read_text().strip(), str(result))
        self.assertIn(mock.call(["systemctl", "restart", "jarops-api.service"], check=True), run.call_args_list)


class CertbotTest(unittest.TestCase):
    def test_rewrite_is_stable(self):
        text = certbot.rewrite_renewal(RENEWAL, ["example.com", "www.example.com"])
        self.assertNotIn("nginx", text)
        self.assertIn("authenticator = webroot", text)
        self.assertIn("[[webroot_map]]\nexample.com = /var/www/letsencrypt\n", text)
        self.assertEqual(certbot.rewrite_renewal(text, ["example.com", "www.example.com"]), text)

    def test_migrate_only_managed_usable_certs(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "renewal").mkdir()
            for name in ("example.com", "logs.example.com", "other.org"):
                (root / "renewal" / f"{name}.conf").write_text(RENEWAL)
                (root / "live" / name).mkdir(parents=True)
                (root / "live" / name / "cert.pem").write_text("")
            model = {"sites": [{"file": "example.com"}, {"file": "logs.example.com"}]}
            sans = {"example.com": ["example.com"], "logs.example.com": ["*.example.com"]}
            with mock.patch.multiple(certbot, LETSENCRYPT_ROOT=root, STATE_DIR=root / "state"), \
                    mock.patch.object(certbot, "_cert_domains", lambda cert: sans[cert.parent.name]):
                result = certbot.migrate_renewals(model)
                hook = certbot.install_reload_hook()
            self.assertEqual(result, {"migrated": ["example.com"], "skipped": ["logs.example.com"]})
            self.assertIn("nginx", (root / "renewal" / "other.org.conf").read_text())
            self.assertTrue((root / "state" / "certbot-backup" / "example.com.conf").is_file())
            self.assertIn("systemctl reload nginx", hook.read_text())
