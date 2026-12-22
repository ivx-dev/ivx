"""The emulator package without a guest: its places, and no machine path in this public repository.
CONTROLs: the environment wins over the file; a commented line is not a setting."""
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

EMU = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(EMU))

from ivxemu import vm  # noqa: E402
from ivxemu.places import place  # noqa: E402


class Places(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = pathlib.Path(tmp.name) / "local.env"
        env = {k: v for k, v in os.environ.items() if not k.startswith("IVXEMU_")}
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def get(self):
        return str(place("IVXEMU_PKI", "pki", local_env=self.file))

    def test_default_then_home_then_name_then_environment(self):
        self.assertEqual(self.get(), os.path.expanduser("~/.local/share/ivxemu/pki"))
        self.file.write_text("# IVXEMU_PKI=/commented\nIVXEMU_HOME=/srv/emu\n")
        self.assertEqual(self.get(), "/srv/emu/pki")
        self.file.write_text("IVXEMU_HOME=/srv/emu\nIVXEMU_PKI = /srv/pki\n")
        self.assertEqual(self.get(), "/srv/pki")
        with mock.patch.dict(os.environ, {"IVXEMU_PKI": "/env/pki"}):
            self.assertEqual(self.get(), "/env/pki")

    def test_a_guest_keeps_its_files_in_its_own_run_directory(self):
        cfg = vm.VmConfig(run_dir="/run/one")
        for path in (cfg.overlay, cfg.qmp_path, cfg.speaker_wav, cfg.serial_log):
            self.assertEqual(os.path.dirname(path), "/run/one")

    def test_no_machine_place_in_the_package(self):
        for f in (EMU / "ivxemu").rglob("*"):
            if f.suffix in (".py", ".md", ".proto", ".ini"):
                text = f.read_text(encoding="utf-8")
                for bad in ("/bigdata", "/home/", "192.168."):
                    self.assertNotIn(bad, text, f"{bad} in {f}")


if __name__ == "__main__":
    unittest.main()
