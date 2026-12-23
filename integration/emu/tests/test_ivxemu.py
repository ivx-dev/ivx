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

from ivxemu import demo, vm  # noqa: E402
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



class Demo(unittest.TestCase):
    """The command that shows the image to a person. CONTROLs: without the microphone no input device; another
    process with the number in the pid file is not the demo; a file start did not make stays."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run_dir = pathlib.Path(tmp.name) / "run"
        self.run_dir.mkdir()

    def line(self, **kw):
        return " ".join(vm.Vm(demo.config("/images/x.wic.vmdk", run=self.run_dir, **kw), None).command_line())

    def test_window_speaker_and_microphone(self):
        line = self.line()
        for part in ("-enable-kvm", "gtk,gl=on", "virtio-vga-gl", "-audiodev pa,", "hda-duplex", "/images/bzImage"):
            self.assertIn(part, line)
        self.assertNotIn("wav", line)
        self.assertIn("out.mixing-engine=off", line)    # QEMU's mixer makes the sound jump
        self.assertNotIn("hda-duplex", self.line(mic=False))
        self.assertIn("full-screen=on", self.line(full_screen=True))
        self.assertIn("tcg", self.line(tcg=True))
        self.assertNotIn("-enable-kvm", self.line(tcg=True))

    def test_the_clock_has_this_machine_s_time_zone(self):
        link = self.run_dir / "localtime"
        link.symlink_to("/usr/share/zoneinfo/Europe/Bucharest")
        self.assertEqual(demo.time_zone(link), "Europe/Bucharest")
        self.assertEqual(demo.time_zone(self.run_dir / "none"), "")
        with mock.patch.object(demo, "time_zone", return_value="Europe/Bucharest"):
            self.assertIn("systemd.setenv=TZ=Europe/Bucharest", self.line())

    def test_a_virtualbox_machine_is_named_and_kvm_is_not_touched(self):
        found = mock.Mock(returncode=0)
        with mock.patch.object(demo.subprocess, "run", return_value=found), \
             mock.patch("builtins.open", side_effect=AssertionError("KVM was opened")):
            self.assertIn("VirtualBox", demo.kvm_problem())

    def test_another_process_with_the_number_is_not_the_demo(self):
        (self.run_dir / "pid").write_text(str(os.getpid()))
        self.assertEqual(demo.running(self.run_dir), 0)
        with mock.patch.object(demo.os, "kill", side_effect=AssertionError("killed another process")):
            self.assertFalse(demo.stop(self.run_dir))
        self.assertFalse(self.run_dir.exists())

    def test_a_taken_port_is_said_before_anything_starts(self):
        with demo.socket.create_server(("127.0.0.1", 0)) as other:
            cfg = demo.config("/etc/hostname", run=self.run_dir, tcg=True)
            cfg.kernel, cfg.ssh_port = "/etc/hostname", other.getsockname()[1]
            with mock.patch.object(demo, "Vm", side_effect=AssertionError("started")):
                with self.assertRaisesRegex(RuntimeError, "taken"):
                    demo.start(cfg)

    def test_the_key_goes_in_on_input_only(self):
        cfg = demo.config("/images/x.wic.vmdk", run=self.run_dir)
        with mock.patch.object(demo.subprocess, "run") as run:
            demo.give_key(cfg, " SECRET\n")
            self.assertNotIn("SECRET", " ".join(run.call_args.args[0]))
            self.assertEqual(run.call_args.kwargs["input"], b"SECRET\n")
            run.reset_mock()
            for wrong in ("", "two words"):
                with self.assertRaises(RuntimeError):
                    demo.give_key(cfg, wrong)
            run.assert_not_called()

    def test_stop_removes_what_start_made_and_nothing_else(self):
        for name in ("disk.qcow2", "serial.log", "somebody.txt"):
            (self.run_dir / name).write_text("")
        demo.stop(self.run_dir)
        self.assertEqual([f.name for f in self.run_dir.iterdir()], ["somebody.txt"])


if __name__ == "__main__":
    unittest.main()
