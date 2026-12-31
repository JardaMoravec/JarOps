import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from jarops.cli import main
from jarops.init import init_data
from jarops.model import resolve_data_dir


class DataDirTest(unittest.TestCase):
    def setUp(self):
        self._cwd = Path.cwd()
        self._env = os.environ.get("JAROPS_DATA")

    def tearDown(self):
        os.chdir(self._cwd)
        if self._env is None:
            os.environ.pop("JAROPS_DATA", None)
        else:
            os.environ["JAROPS_DATA"] = self._env

    def _in_dir(self, path: Path):
        os.chdir(path)

    def test_explicit_path_wins_over_env_and_cwd(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            other = root / "other"
            init_data(root / "explicit")
            init_data(other)
            init_data(root / "cwd")
            try:
                self._in_dir(root / "cwd")
                os.environ["JAROPS_DATA"] = str(other)
                self.assertEqual(resolve_data_dir(str(root / "explicit")), (root / "explicit").resolve())
            finally:
                os.chdir(self._cwd)

    def test_env_wins_over_cwd(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_data(root / "env")
            init_data(root / "cwd")
            try:
                self._in_dir(root / "cwd")
                os.environ["JAROPS_DATA"] = str(root / "env")
                self.assertEqual(resolve_data_dir(), (root / "env").resolve())
            finally:
                os.chdir(self._cwd)

    def test_cwd_is_default(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_data(root)
            try:
                self._in_dir(root)
                os.environ.pop("JAROPS_DATA", None)
                self.assertEqual(resolve_data_dir(), root.resolve())
            finally:
                os.chdir(self._cwd)

    def test_missing_data_dir_is_an_error(self):
        with TemporaryDirectory() as tmp:
            try:
                self._in_dir(Path(tmp))
                os.environ.pop("JAROPS_DATA", None)
                with self.assertRaises(FileNotFoundError):
                    resolve_data_dir()
            finally:
                os.chdir(self._cwd)

    def test_check_without_data_uses_cwd(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_data(root)
            try:
                self._in_dir(root)
                os.environ.pop("JAROPS_DATA", None)
                self.assertEqual(main(["check"]), 0)
            finally:
                os.chdir(self._cwd)
