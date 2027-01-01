import os
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from jarops import updates

DEBIAN = "#1 SMP PREEMPT_DYNAMIC Debian 6.1.190-1 (2026-11-30)"


def newer(left, right):
    return updates_key(left) > updates_key(right)


def updates_key(value):
    return [int(n) for n in re.findall(r"\d+", value)]


@mock.patch.object(updates, "_dpkg_newer", newer)
class UpdatesTest(unittest.TestCase):
    def test_new_kernel_release(self):
        kernels = {"6.1.0-60-amd64": "6.1.190-1", "6.1.0-61-amd64": "6.1.197-1"}
        self.assertEqual(updates._newer_kernel("6.1.0-60-amd64", DEBIAN, kernels), "6.1.0-61-amd64 (6.1.197-1)")

    def test_new_kernel_with_same_release(self):
        kernels = {"6.1.0-60-amd64": "6.1.197-1"}
        self.assertTrue(updates._newer_kernel("6.1.0-60-amd64", DEBIAN, kernels))

    def test_current_kernel_ignores_other_flavors(self):
        kernels = {"6.1.0-60-amd64": "6.1.190-1", "6.1.0-61-rt-amd64": "6.1.197-1"}
        self.assertEqual(updates._newer_kernel("6.1.0-60-amd64", DEBIAN, kernels), "")
        self.assertEqual(updates._newer_kernel("6.6.87.2-microsoft-standard-WSL2", "#1 SMP", {}), "")

    def test_debian_13_and_ubuntu_names(self):
        self.assertEqual(updates.KERNEL_RE.match("6.12.38+deb13-amd64")["flavor"], "amd64")
        kernels = {"6.8.0-45-generic": "6.8.0-45.45", "6.8.0-49-generic": "6.8.0-49.49"}
        self.assertTrue(updates._newer_kernel("6.8.0-45-generic", "#45-Ubuntu SMP", kernels))

    def test_libc_updated_after_boot(self):
        with TemporaryDirectory() as tmp:
            marker = Path(tmp) / "libc6.list"
            marker.write_text("")
            os.utime(marker, (2000, 2000))
            with mock.patch.multiple(updates, DPKG_INFO=Path(tmp), REBOOT_FILE=Path(tmp) / "none"), \
                    mock.patch.object(updates, "_installed_kernels", return_value={}):
                with mock.patch.object(updates, "_boot_time", return_value=1000):
                    self.assertEqual(updates._reboot_state(),
                                     {"rebootRequired": True, "rebootReasons": ["libc6 was updated after boot"]})
                with mock.patch.object(updates, "_boot_time", return_value=3000):
                    self.assertFalse(updates._reboot_state()["rebootRequired"])

    def test_install_allows_new_packages(self):
        with mock.patch.object(updates, "_require_linux_apt"), \
                mock.patch.object(updates, "_upgradable_packages", return_value=[]), \
                mock.patch.object(updates, "reboot_reasons", return_value=[]), \
                mock.patch.object(updates, "_run_apt") as run:
            updates.install_updates(demo=False)
        self.assertIn("--with-new-pkgs", run.call_args[0][0])
