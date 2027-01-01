import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock
from urllib.error import HTTPError, URLError

from jarops import __version__, cli, version

OLD = "a" * 40
NEW = "b" * 40


class VersionTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        patcher = mock.patch.object(version, "PACKAGE_DIR", self.root / "jarops")
        patcher.start()
        self.addCleanup(patcher.stop)

    def _dist(self, root):
        dist = mock.Mock()
        dist.locate_file.side_effect = lambda name: root / name
        dist.read_text.return_value = json.dumps({"vcs_info": {"commit_id": OLD}})
        return mock.patch.object(version.metadata, "distribution", return_value=dist)

    def _run(self, argv, latest=NEW, compare="ahead"):
        def fake_get(url, accept):
            if isinstance(latest, Exception):
                raise latest
            if "/commits/" in url:
                return latest
            if url.endswith("pyproject.toml"):
                return '[project]\nversion = "9.9.9"\n'
            if isinstance(compare, Exception):
                raise compare
            return json.dumps({"status": compare})

        out, err = io.StringIO(), io.StringIO()
        with self._dist(self.root), mock.patch.object(version, "_get", side_effect=fake_get), \
                redirect_stdout(out), redirect_stderr(err):
            code = cli.main(argv)
        return code, out.getvalue() + err.getvalue()

    def test_flag_works_offline(self):
        code, out = self._run(["--version"], latest=URLError("offline"))
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), f"jarops {__version__} (aaaaaaa)")

    def test_ignores_metadata_of_another_install(self):
        with self._dist(self.root / "other"):
            self.assertEqual(version.installed()["commit"], "")

    def test_current(self):
        code, out = self._run(["version"], latest=OLD)
        self.assertEqual(code, 0)
        self.assertIn("up to date", out)
        self.assertNotIn("Update with", out)

    def test_outdated(self):
        code, out = self._run(["version"])
        self.assertEqual(code, 0)
        self.assertIn("jarops 9.9.9 (bbbbbbb)", out)
        self.assertIn("newer jarops is available", out)
        self.assertIn("pip install --upgrade", out)

    def test_local_newer(self):
        _, out = self._run(["version"], compare="behind")
        self.assertIn("installed commit is newer", out)
        self.assertNotIn("Update with", out)

    def test_unpublished(self):
        _, out = self._run(["version"], compare=HTTPError("u", 404, "Not Found", None, None))
        self.assertIn("not on GitHub", out)

    def test_network_error(self):
        code, out = self._run(["version"], latest=URLError("offline"))
        self.assertEqual(code, 1)
        self.assertIn("Cannot check GitHub", out)

    def test_command_still_required(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.main([])
