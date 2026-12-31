import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from jarops.syncthing import _set_tag, disable_stun


CONFIG = """<configuration>
    <options>
        <stunKeepaliveStartS>60</stunKeepaliveStartS>
        <listenAddress>default</listenAddress>
    </options>
</configuration>
"""


class SyncthingStunTest(unittest.TestCase):
    def test_set_tag_updates_existing_and_missing_values(self):
        updated = _set_tag(CONFIG, "stunKeepaliveStartS", "0")
        updated = _set_tag(updated, "stunKeepaliveMinS", "0")
        self.assertIn("<stunKeepaliveStartS>0</stunKeepaliveStartS>", updated)
        self.assertIn("<stunKeepaliveMinS>0</stunKeepaliveMinS>", updated)

    def test_disable_stun_rewrites_config_without_restart(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.xml"
            path.write_text(CONFIG, encoding="utf-8")
            result = disable_stun([path], restart=False)
            text = path.read_text(encoding="utf-8")
            self.assertEqual(len(result["updated"]), 1)
            self.assertIn("<stunKeepaliveStartS>0</stunKeepaliveStartS>", text)
            self.assertIn("<stunKeepaliveMinS>0</stunKeepaliveMinS>", text)
            self.assertTrue(Path(result["updated"][0]["backup"]).is_file())


if __name__ == "__main__":
    unittest.main()
