"""The emulator package without a guest: its places, and no machine path in this public repository.
CONTROLs: the environment wins over the file; a commented line is not a setting."""
import base64
import dataclasses
import contextlib
import io
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

EMU = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(EMU))

from ivxemu import software, demo, logcopy, vm  # noqa: E402
from ivxemu.places import place, settings  # noqa: E402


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

    def test_a_guest_has_a_network_address_of_its_own(self):
        card = lambda **c: next(a for a in vm.Vm(vm.VmConfig(**c), None).command_line() if "netdev=net0" in a and "virtio" in a)
        one, two = vm.VmConfig(run_dir="/run/one"), vm.VmConfig(run_dir="/run/two")
        self.assertRegex(one.address, "^52:54:00(:[0-9a-f]{2}){3}$")
        self.assertEqual(one.address, vm.VmConfig(run_dir="/run/one/").address)
        self.assertNotEqual(one.address, two.address)
        self.assertEqual(dataclasses.replace(one, run_dir="/run/two").address, two.address)
        self.assertTrue(card(run_dir="/run/one").endswith("mac=" + one.address))
        self.assertTrue(card(mac="52:54:00:7e:1a:01").endswith("mac=52:54:00:7e:1a:01"))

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
        line = self.line(sound=True)
        for part in ("-enable-kvm", "-display egl-headless", "-vnc unix:", "virtio-vga-gl", "-audiodev pa,", "hda-output", "/images/bzImage"):
            self.assertIn(part, line)
        self.assertNotIn("wav", line)
        self.assertIn("out.mixing-engine=off", line)    # QEMU's mixer makes the sound jump
        self.assertNotIn("hda-duplex", line)
        self.assertIn("hda-duplex", self.line(mic=True))
        self.assertRegex(self.line(mic=True), r"hda-duplex,\S*use-timer=off")   # else its sound ends after 13 h 20 min
        self.assertNotIn("gtk", line)                   # QEMU opens no window of its own beside ours
        self.assertIn("tcg", self.line(tcg=True))
        self.assertNotIn("-enable-kvm", self.line(tcg=True))

    def test_words_are_found_in_the_log_files_of_this_start_alone(self):
        """The radio's words went from the journal to Theia's files, and a healthy car was switched off for want of them (31
        December 2026). CONTROLs: a line from before the start, and words that nobody wrote."""
        folder = self.run_dir / "log" / "x"
        folder.mkdir(parents=True)
        (folder / "a.log").write_text("2000-01-01T00:00:00.000Z [INFO ] old words\n2999-01-01T00:00:00.000Z [INFO ] new words\n")
        found = lambda words: subprocess.run(["sh", "-c", "journalctl() { :; }; " + demo.logged(words, "u").replace(logcopy.SOURCE, str(folder.parent))]).returncode == 0
        self.assertEqual([True, False, False], [found("new words"), found("old words"), found("no words")])

    def test_the_maps_are_a_second_disk_that_nobody_writes(self):
        self.assertIn("file=/maps/ivx-maps.img,if=virtio,format=raw,readonly=on", self.line(maps="/maps/ivx-maps.img"))
        self.assertNotIn("readonly", self.line())

    def test_the_clock_has_this_machine_s_time_zone(self):
        link = self.run_dir / "localtime"
        link.symlink_to("/usr/share/zoneinfo/Europe/Berlin")
        self.assertEqual(vm.time_zone(link), "Europe/Berlin")
        self.assertEqual(vm.time_zone(self.run_dir / "none"), "")

    def test_an_old_clock_is_given_only_when_asked(self):
        # a cold start without a clock (a Pi's): the hardware clock at an old date, running only with the guest. CONTROL:
        # not asked, QEMU's own (no -rtc); a word that is no date is refused, not ignored
        rtc = lambda **c: [a for a in vm.Vm(vm.VmConfig(**c), None).command_line() if a.startswith("base=")]
        self.assertEqual(rtc(rtc="2026-01-01T00:00:00"), ["base=2026-01-01T00:00:00,clock=vm"])
        self.assertEqual(rtc(rtc=""), [])
        self.assertNotIn("-rtc", vm.Vm(vm.VmConfig(rtc=""), None).command_line())
        # with KVM the old clock is read only without kvm-clock (this machine's time). CONTROL: not asked, kvm-clock stays
        cpu = lambda **c: (a := vm.Vm(vm.VmConfig(**c), None).command_line())[a.index("-cpu") + 1]
        self.assertEqual(cpu(rtc="2026-01-01T00:00:00"), "host,-kvmclock")
        self.assertEqual(cpu(rtc=""), "host")
        self.assertEqual(cpu(rtc="2026-01-01T00:00:00", accel="tcg"), "max")
        with mock.patch.dict(os.environ, {"IVXEMU_RTC_BASE": "2026-01-01"}):
            self.assertEqual(vm.VmConfig().rtc, "2026-01-01T00:00:00")
        # an offset is turned into UTC, not dropped (revisor's nit on be44fd3)
        self.assertEqual(vm.rtc_base("2026-01-01T06:00:00+02:00"), "2026-01-01T04:00:00")
        self.assertEqual(vm.rtc_base("2026-01-01T01:00:00+02:00"), "2025-12-31T23:00:00")
        self.assertEqual(vm.rtc_base("2026-01-01T06:00:00Z"), "2026-01-01T06:00:00")
        with mock.patch.dict(os.environ, {"IVXEMU_RTC_BASE": ""}):
            self.assertEqual(vm.VmConfig().rtc, "")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("IVXEMU_RTC_BASE", None)
            self.assertEqual(vm.VmConfig().rtc, "")
        with mock.patch.dict(os.environ, {"IVXEMU_RTC_BASE": "last winter"}), self.assertRaises(SystemExit):
            vm.VmConfig()

    def test_a_guest_gets_the_zone_as_its_localtime(self):
        line = vm.Vm(vm.VmConfig(zone="Europe/Berlin"), None).command_line()
        value = line[line.index("-append") + 1].partition("tmpfiles.extra:")[2].split()[0]
        self.assertEqual(base64.b64decode(value).decode(),
                         "L+ /etc/localtime - - - - ../usr/share/zoneinfo/Europe/Berlin\n")
        self.assertNotIn("credential", " ".join(vm.Vm(vm.VmConfig(zone=""), None).command_line()))
        with mock.patch.object(vm.os.path, "realpath", return_value="/usr/share/zoneinfo/Asia/Tokyo"):
            self.assertEqual(vm.VmConfig().zone, "Asia/Tokyo")

    def test_a_virtualbox_machine_is_named_and_kvm_is_not_touched(self):
        found = mock.Mock(returncode=0)
        with mock.patch.object(demo.subprocess, "run", return_value=found), \
             mock.patch("builtins.open", side_effect=AssertionError("KVM was opened")):
            self.assertIn("VirtualBox", demo.kvm_problem())

    def test_car_changes_the_one_line_and_heard_writes_the_seat(self):
        with tempfile.TemporaryDirectory() as d:
            file = pathlib.Path(d, "standin")
            real = subprocess.run
            run = lambda command, **kw: real(["sh", "-c", command[-1]], stdout=subprocess.DEVNULL)
            seat = pathlib.Path(d, "heard-from")
            with mock.patch.object(demo, "CAR", str(file)), mock.patch.object(demo, "HEARD", str(seat)), mock.patch.object(demo, "running", return_value=1), \
                 mock.patch.object(demo.subprocess, "run", side_effect=run):
                file.write_text("area 599 108\ncar parked\n")
                self.assertEqual(demo.main(["car", "driving"]), 0)
                self.assertEqual(file.read_text(), "area 599 108\ncar driving\n")
                file.write_text("area none\n")
                self.assertNotEqual(demo.main(["car", "driving"]), 0)
                self.assertEqual(demo.main(["heard", "rear"]), 0)
                self.assertEqual(seat.read_text(), "rear\n")

    def test_a_dial_is_its_stand_in_s_keys_in_an_agent_s_guest_only(self):
        asked = []
        class Monitor:
            def __init__(self, path):
                asked.append(path)
            def connect(self):
                pass
            def close(self):
                pass
            def command(self, name, timeout, events):
                asked.extend((name, e["data"]["key"]["data"], e["data"]["down"]) for e in events)
        with mock.patch.object(demo, "Qmp", Monitor), mock.patch.object(demo, "running", return_value=1):
            with mock.patch.object(demo, "owners", return_value=True):
                self.assertEqual(demo.main(["dial", "right", "forward"]), 2)
            self.assertEqual(asked, [])
            with mock.patch.object(demo, "owners", return_value=False):
                self.assertEqual(demo.main(["dial", "right", "forward", "2", "--gap", "0"]), 0)
        self.assertEqual(asked[1:], [("input-send-event", "f7", True), ("input-send-event", "f7", False)] * 2)
        self.assertEqual(demo.DIAL["left", "press"], "f2")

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

    def call(self, *argv, run=None, port=2272, terminal=False, home="/nowhere/ivxemu"):
        """(exit code, whether a guest was started or ended, what was said) of the command."""
        env = {"IVXEMU_HOME": home, **({"IVXEMU_DEMO_RUN": str(run)} if run else {})}
        out = io.StringIO()
        with mock.patch.dict(os.environ, env), mock.patch.object(demo, "PORT", port), \
             mock.patch.object(demo, "RUN", pathlib.Path(run or f"{home}/demo-run")), \
             mock.patch.object(demo, "place", lambda *a, **k: place(*a, **{**k, "local_env": pathlib.Path("/nowhere")})), \
             mock.patch.object(demo, "settings", lambda: settings(pathlib.Path("/nowhere"))), \
             mock.patch.object(software, "place", lambda *a, **k: place(*a, **{**k, "local_env": pathlib.Path("/nowhere")})), \
             mock.patch.object(demo, "open_window", return_value="") as start, mock.patch.object(demo, "stop") as stop, \
             mock.patch.object(demo.sys, "stdin", mock.Mock(isatty=lambda: terminal)), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = demo.main(list(argv))
        cfg = start.call_args.args[0] if start.called else None
        self.mic, self.audio, self.name = (cfg.mic, cfg.audio, cfg.name) if cfg else (None, None, None)
        self.append, self.cfg = (cfg.append, cfg) if cfg else (None, None)
        return code, start.called or stop.called, out.getvalue()

    def test_the_owners_guest_is_not_touched_by_a_script(self):
        for command in ("start", "stop"):
            code, touched, said = self.call(command)
            self.assertEqual((code, touched), (2, False))
            self.assertIn(f"demo {command} --owner", said)
            # Half an own guest, and the owner's directory by its name, are the owner's too.
            self.assertEqual(self.call(command, run=self.run_dir)[:2], (2, False))
            self.assertEqual(self.call(command, port=2275)[:2], (2, False))
            self.assertEqual(self.call(command, run="/nowhere/x/../ivxemu/demo-run", port=2275)[:2], (2, False))
            # CONTROLs: the word, a person at a terminal, an own guest.
            self.assertEqual(self.call(command, "--owner")[:2], (0, True))
            self.assertEqual(self.call(command, terminal=True)[:2], (0, True))
            self.assertEqual(self.call(command, run=self.run_dir, port=2275)[:2], (0, True))

    def test_a_guest_not_the_owners_asks_no_update_server(self):
        """ivx-controller, 25 December: an agent's guest asked the showing's Mender server from boot. Its update client is
        masked from the kernel's command line, before anything runs. CONTROLs: the owner's guest's line is as it was;
        --update-client keeps the client for a guest that is to take an update."""
        masks = ("systemd.mask=mender-authd.service", "systemd.mask=mender-updated.service")
        self.assertEqual(self.call("start", run=self.run_dir, port=2275)[:2], (0, True))
        for m in masks:
            self.assertIn(m, self.append)
            self.assertIn(m, " ".join(vm.Vm(self.cfg, None).command_line()))  # on the guest's kernel line
        self.assertEqual(self.call("start", "--update-client", run=self.run_dir, port=2275)[:2], (0, True))
        self.assertEqual(self.append, vm.VmConfig.append)
        self.assertEqual(self.call("start", "--owner")[:2], (0, True))
        self.assertEqual(self.append, vm.VmConfig.append)

    def test_only_the_owners_guest_hears_the_room(self):
        """And only with the wake word: without it she would listen to all that is said there, all the time."""
        with tempfile.TemporaryDirectory() as home:
            image = pathlib.Path(home, "images/x-emu-20270101000000.wic.vmdk")
            image.parent.mkdir()
            image.write_text("")
            for wake, hears, *start in ((True, True), (True, False, "--no-mic"), (False, False), (False, True, "--mic")):
                image.with_name("x-emu-20270101000000.manifest").write_text("nina-wake core 1.13\n" if wake else "nina-car-core core 0.1\n")
                code, _, said = self.call("start", "--owner", *start, home=home)
                self.assertEqual((code, self.mic, self.cfg.image), (0, hears, str(image)))
                self.assertEqual("no wake word" in said, not wake and not start)
        for hears, *start in ((False,), (False, "--owner"), (False, "--no-mic"), (True, "--mic")):
            self.assertEqual(self.call("start", *start, run=self.run_dir, port=2275)[:2], (0, True))
            self.assertIs(self.mic, hears)

    def test_only_the_owners_guest_is_heard_and_has_the_name_that_the_desk_remembers(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("PULSE_SINK", None)
            self.call("start", "--owner")
            self.assertEqual((self.audio, self.name), ("host", "ivx-emu"))
            for audio, *start in (("silent",), ("host", "--sound"), ("host", "--mic")):
                self.call("start", *start, run=self.run_dir, port=2275)
                self.assertEqual((self.audio, self.name), (audio, "ivx-emu-2275"))
            os.environ["PULSE_SINK"] = "private"
            self.call("start", run=self.run_dir, port=2275)
            self.assertEqual(self.audio, "host")
        silent = self.line()
        self.assertIn("-audiodev none,", silent)
        self.assertIn("hda-output", silent)     # the car has its sound card all the same
        self.assertNotIn("-audiodev pa", silent)

    def test_her_core_is_there_only_if_it_stays_the_same_process(self):
        def stays(*seen):       # what pgrep says, one after the other, and the last for good
            seen, clock = list(seen), iter(range(1000))
            say = lambda *_, **__: (0, seen.pop(0) if len(seen) > 1 else seen[0], "")
            with mock.patch.object(demo.time, "sleep"), mock.patch.object(demo.time, "monotonic", side_effect=lambda: next(clock)):
                return demo.core_stays(mock.Mock(exec=say), 20)
        runs, none = "%d\n", ""
        self.assertTrue(stays(runs % 7))
        self.assertTrue(stays(none, runs % 7, runs % 8, runs % 8))        # slow, and begun anew once
        self.assertFalse(stays(none))
        self.assertFalse(stays(*(runs % n for n in range(1, 99))))              # ends at every start: 20261225134756

    def test_stop_says_which_guest_it_ends(self):
        name = b"/images/ivx-x.wic.vmdk"
        (self.run_dir / "disk.qcow2").write_bytes(
            b"QFI\xfb\0\0\0\3" + (20).to_bytes(8, "big") + len(name).to_bytes(4, "big") + name)
        (self.run_dir / "pid").write_text("1")
        with mock.patch.object(demo, "running", return_value=1):
            code, _, said = self.call("stop", run=self.run_dir, port=2275)
        self.assertEqual(code, 0)
        self.assertRegex(said, rf"ending the guest in {self.run_dir}, ivx-x.wic.vmdk, running since \d")

    def test_stop_removes_what_start_made_and_nothing_else(self):
        for name in ("disk.qcow2", "serial.log", "somebody.txt"):
            (self.run_dir / name).write_text("")
        demo.stop(self.run_dir)
        self.assertEqual([f.name for f in self.run_dir.iterdir()], ["somebody.txt"])


if __name__ == "__main__":
    unittest.main()
