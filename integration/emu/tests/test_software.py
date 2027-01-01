"""ivxemu.software and `demo start`: which software a guest gets, that it is laid once, and that its disk stays."""
import contextlib
import hashlib
import io
import json
import os
import pathlib
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ivxemu import demo, software, vm  # noqa: E402
from ivxemu.places import place  # noqa: E402

OLD, HELD, NEW = "20261226094737", "20261226101427", "20261226150000"


class Software(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = pathlib.Path(tmp.name).resolve()
        self.images, self.bundles, self.run_dir = self.home / "images", self.home / "bundles", self.home / "run"
        for d in (self.images, self.bundles, self.run_dir):
            d.mkdir()
        elsewhere = {"local_env": pathlib.Path("/nowhere"), "environ": {"IVXEMU_HOME": str(self.home)}}
        for where, name, what in ((software, "place", lambda *a: place(*a, **elsewhere)), (demo, "RUN", self.run_dir), (demo, "PORT", 2275),
                                  (demo, "settings", lambda: {}),
                                  # The copy of a guest's logs is a process of its own: it would still write into run/ while that is removed. See test_logcopy.
                                  (demo.logcopy, "launch", lambda run, port: 0)):
            patch = mock.patch.object(where, name, what)
            patch.start()
            self.addCleanup(patch.stop)
        self.whole = self.image("-emu-20261225175304", {"theia-runtime": "0.3.4", "nina-car-core": "1"})

    def image(self, name, packages):
        f = self.images / f"agl{name}.wic.vmdk"
        f.write_text("")
        (self.images / f"agl{name}.manifest").write_text("".join(f"{k} core {v}\n" for k, v in packages.items()))
        return str(f)

    def base(self, stamp, theia="0.3.4"):
        return self.image(f"-emu-bare-{stamp}", {"theia-runtime": theia})

    def bundle(self, stamp, navigation="0.1+git0+bf17cc92fd-r0.0", theia="0.3.4", more="", name=None):
        name = name or f"first-{stamp}"
        d = self.bundles / name
        d.mkdir()
        (d / "bundle").write_text(f"name {name}\ntheia {theia}\nqt 6.12.0\n{more}package ivx-plugin-navigation {navigation} {'0' * 64} n.rpm\n"
                                  f"package nina-wake 1.13.6-r0.0 {'0' * 64} w.rpm\n")
        (d / f"{name}.mender").write_bytes(b"artifact")
        (d / f"{name}.mender.sha256").write_text(f"{hashlib.sha256(b'artifact').hexdigest()}  {name}.mender\n")
        return d

    def chosen(self, *named):
        image, one = software.choose(*named)
        return image, one and one.name

    def test_the_newest_whole_bundle_that_is_not_held_on_its_own_base(self):
        self.assertEqual(self.chosen(), (self.whole, None))                                     # no bundle: yesterday's image
        self.base(OLD), self.base(HELD)
        self.bundle(OLD, "0.1+git0+fe2cc94d4d-r0.0"), self.bundle(HELD, "0.1+git0+95c5ded4e8-r0.0")
        self.assertEqual(self.chosen(), (self.whole, None))                                     # both are held
        self.bundle("20261226130000", "0.1+git0+95c5ded4e8-r0.0")
        self.assertEqual(self.chosen(), (self.whole, None))                                     # a later one with that same Navigation too
        self.bundle(NEW)
        self.assertEqual(self.chosen(), (str(self.images / f"agl-emu-bare-{HELD}.wic.vmdk"), f"first-{NEW}"))   # the newest base of its Theia
        self.base("20261226160000", theia="0.3.5")
        self.assertEqual(self.chosen()[0], str(self.images / f"agl-emu-bare-{HELD}.wic.vmdk"))
        own = self.base(NEW)
        self.base("20261226170000")
        self.assertEqual(self.chosen(), (own, f"first-{NEW}"))

    def test_what_is_no_whole_finished_first_bundle_is_not_seen(self):
        self.base(NEW)
        self.bundle(NEW, name="vm1-20261226-9")                                                 # one car's
        self.bundle("20261226150001", more=f"from first-{HELD} {'0' * 64}\n")                   # a part
        (self.bundle("20261226150002") / "first-20261226150002.mender.sha256").unlink()         # still being made
        self.bundle("20261226150003", theia="0.4.0")                                            # no base has its Theia
        self.assertEqual(self.chosen(), (self.whole, None))

    def test_a_named_bundle_is_taken_and_a_wrong_one_is_refused_in_words(self):
        base, held = self.base(HELD), self.bundle(HELD, "0.1+git0+95c5ded4e8-r0.0")
        for file in (held, held / f"first-{HELD}.mender"):
            self.assertEqual(self.chosen("", str(file)), (base, f"first-{HELD}"))
        self.assertEqual(self.chosen(base, str(held)), (base, f"first-{HELD}"))
        part = self.bundle(NEW, more=f"from first-{HELD} {'0' * 64}\n")
        (held / "other.mender").write_text("")
        for why, *named in (("is a part", "", str(part)), ("has its application already", self.whole, str(held)), ("no list", "", "/nowhere/x.mender"),
                            ("not the bundle of the list", "", str(held / "other.mender")), ("no bundle in", base)):
            with self.assertRaisesRegex(ValueError, why):
                software.choose(*named)

    # ---- the command
    def start(self, *words):
        out = io.StringIO()
        with mock.patch.object(demo, "open_window", return_value="") as opened, contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = demo.main(["start", *words])
        self.said = out.getvalue()
        return code, *(((c := opened.call_args.args)[0], "--fresh" in c) if opened.called else (None, None))

    def lie_there(self, cfg):
        (self.run_dir / "disk.qcow2").write_text("")
        (self.run_dir / software.LAID).write_text(json.dumps({"image": cfg.image, "bundle": cfg.bundle, "name": pathlib.Path(cfg.bundle).stem, "wake": True}))

    def test_a_laid_disk_is_gone_on_with_until_fresh(self):
        base, _ = self.base(NEW), self.bundle(NEW)
        code, cfg, fresh = self.start()
        self.assertEqual((code, cfg.image, pathlib.Path(cfg.bundle).stem, fresh), (0, base, f"first-{NEW}", False))
        self.assertFalse(demo.has_laid(cfg))                    # so start() makes the disk and lays it
        self.lie_there(cfg)
        self.assertTrue(demo.has_laid(cfg))
        newer = self.bundle("20261226180000")
        self.assertEqual(self.start(), (0, cfg, False))
        self.assertIn("first-20261226180000. --fresh takes it", self.said)
        self.assertEqual(self.start("--bundle", str(newer))[:2], (1, None))                     # not thrown away unasked
        self.assertIn("--fresh", self.said)
        self.assertEqual(self.start("--image", self.whole)[:2], (1, None))
        code, cfg, fresh = self.start("--fresh")
        self.assertEqual((code, pathlib.Path(cfg.bundle).stem, fresh), (0, "first-20261226180000", True))

    def test_a_whole_image_starts_as_it_was_built(self):
        self.assertEqual(self.start("--image", self.whole)[2], True)
        (self.run_dir / "disk.qcow2").write_text("")
        with contextlib.redirect_stdout(io.StringIO()):
            demo.stop(self.run_dir)
        self.assertFalse(self.run_dir.exists())

    def test_the_end_keeps_the_laid_disk_only(self):
        cfg = demo.config(self.base(NEW), run=self.run_dir, bundle=self.bundle(NEW) / f"first-{NEW}.mender")
        self.lie_there(cfg)
        for name in ("serial.log", "guest.json", software.LOG):
            (self.run_dir / name).write_text("")
        demo.stop(self.run_dir)
        self.assertEqual({f.name for f in self.run_dir.iterdir()}, {"disk.qcow2", software.LAID, software.LOG})

    def test_the_owners_guest_with_a_bundle_asks_no_update_server(self):
        with mock.patch.object(demo, "owners", return_value=True):
            self.assertIn("systemd.mask=mender-updated.service", demo.config("/i/x", run=self.run_dir, bundle="/b/y.mender").append)
            self.assertNotIn("mask", demo.config("/i/x", run=self.run_dir, bundle="/b/y.mender", update_client=True).append)
            self.assertNotIn("mask", demo.config("/i/x", run=self.run_dir).append)

    # ---- laying
    def lay(self, code=0, module="ivx-bundle: {} runs: 2 of its 2 packages were laid", has="first-" + NEW):
        d = self.bundles / f"first-{NEW}"
        cfg = demo.config(self.base(NEW), run=self.run_dir, bundle=(d if d.exists() else self.bundle(NEW)) / f"first-{NEW}.mender")
        (self.run_dir / "disk.qcow2").write_text("")

        def run(command, **k):
            if "install" in command[-1]:
                return types.SimpleNamespace(returncode=code, stdout=module.format(f"first-{NEW}") + "\n")
            return types.SimpleNamespace(returncode=0, stdout=has + "\n")
        with mock.patch.object(software.subprocess, "run", side_effect=run):
            software.lay(cfg, ["ssh"], lambda text: None)
        return cfg

    def test_only_a_committed_bundle_marks_the_disk(self):
        for why, wrong in (("does not run: feeds", {"code": 1, "module": "ivx-bundle: does not run: feeds"}), ("not committed", {"has": "nothing"})):
            with self.assertRaisesRegex(RuntimeError, why):
                self.lay(**wrong)
            self.assertEqual(software.laid(self.run_dir), {})
        self.assertTrue(demo.has_laid(self.lay()))
        (self.run_dir / software.LAID).unlink()
        (self.bundles / f"first-{NEW}" / f"first-{NEW}.mender").write_bytes(b"cut")
        with self.assertRaisesRegex(RuntimeError, "damaged"):
            self.lay()

    # ---- a laying that failed
    def fails(self, module="ivx-bundle: does not run: ivx-feeds (starts again and again)", state="current nothing\nformer -",
              rpm="package ivx-system-ui is not installed", answers=True, damaged=False):
        """demo.start with a module that says no: (what start gave back or raised, what was waited for, whether the guest was ended)."""
        d = self.bundles / f"first-{NEW}"
        d = d if d.exists() else self.bundle(NEW)
        if damaged:
            (d / f"first-{NEW}.mender").write_bytes(b"cut")
        cfg = demo.config(self.base(NEW), run=self.run_dir, bundle=d / f"first-{NEW}.mender")
        cfg.kernel, cfg.ssh_port = "/etc/hostname", 1
        (self.run_dir / "disk.qcow2").write_text("")
        (self.run_dir / software.LAID).write_text("of an older disk")
        waited, self.told = [], []

        def run(command, **k):
            if "install" in command[-1]:
                return types.SimpleNamespace(returncode=1, stdout=f'severity=info msg="Update Module output (stderr): {module}" \nInstallation failed\n')
            return types.SimpleNamespace(returncode=0, stdout="")

        def sh(cfg, script):
            if not answers:
                raise demo.subprocess.TimeoutExpired("ssh", 90)
            return 1, f"{state}\n{rpm}\n"
        guest = mock.Mock(proc=mock.Mock(pid=2 ** 22 + 1), exec=lambda *a, **k: (0, "", ""))
        with mock.patch.object(software.subprocess, "run", side_effect=run), mock.patch.object(demo, "sh", sh), \
                mock.patch.object(demo.pki, "provision"), mock.patch.object(demo, "kvm_problem", return_value=""), \
                mock.patch.object(demo, "wait", lambda what, *a: waited.append(what)), mock.patch.object(demo, "end_guest") as ended:
            try:
                said = demo.start(cfg, guest, self.told.append, fresh=False)
            except RuntimeError as e:
                said = e
        self.assertEqual(software.laid(self.run_dir), {})
        self.assertFalse((self.run_dir / software.LAID).exists())       # so the next start makes a new disk
        self.assertFalse(demo.has_laid(cfg))
        return said, waited, ended.called

    def test_a_guest_of_a_fleet_without_its_certificate(self):
        """No Theia, no application: it runs, says why, and nothing is laid. Another image's guest is provisioned as before."""
        for fleet, why in ((True, RuntimeError("no station of a fleet here")), (True, None), (False, None)):
            with mock.patch.object(demo.shell, "of_a_fleet", return_value=fleet), mock.patch.object(demo.shell, "gone", return_value=[{}] if fleet else []), \
                    mock.patch.object(demo.shell, "certify", side_effect=why) as certify, mock.patch.object(demo.software, "lay", side_effect=software.lay) as lay:
                said, waited, ended = self.fails()
            self.assertEqual((certify.called, lay.called, ended), (fleet, why is None, False))
            self.assertEqual("has no Theia" in said, why is not None)
            self.assertEqual(any("IT STAYS WITHOUT THEIA: no station of a fleet here" in x for x in self.told), why is not None)
            self.assertEqual(any("1 guest(s) whose disk is gone" in x for x in self.told), fleet)

    def test_this_machines_ca_is_asked_for_and_never_a_way_out(self):
        """Without --local-ca no certificate of this machine's is asked for, also where no station is; with it, an image of another CA does not start."""
        cfg = vm.VmConfig(image=__file__, kernel=__file__, run_dir=str(self.run_dir / "other"), local_ca=True)
        guest = mock.Mock()
        with mock.patch.object(demo.shell, "own_ca", side_effect=RuntimeError("trusts another CA")), self.assertRaisesRegex(RuntimeError, "trusts another CA"):
            demo.start(cfg, guest, lambda text: None)
        guest.start.assert_not_called()
        with mock.patch.object(demo.shell, "of_a_fleet", return_value=True), mock.patch.object(demo.shell, "gone", return_value=[]), \
                mock.patch.object(demo.shell, "certify", side_effect=RuntimeError("no station of a fleet here")) as certify:
            self.fails()
        self.assertEqual([c.kwargs for c in certify.call_args_list], [{"local_ca": False}])

    def test_a_failed_laying_that_left_nothing_goes_on_empty(self):
        said, waited, ended = self.fails()
        self.assertEqual((waited, ended), (["ssh"], False))              # not for Home, the radio or Nina
        self.assertEqual(said, "The software could not be installed (ivx-feeds (starts again and again)). The car runs empty, without any "
                               "software of ours. This software bundle is faulty; tell the team (see bundle.log).")
        self.assertIn("Installation failed", (self.run_dir / software.LOG).read_text())      # all of the module's words
        demo.stop(self.run_dir)
        self.assertEqual([f.name for f in self.run_dir.iterdir() if f.is_file()], [software.LOG])    # and they outlive the guest

    def test_the_logs_of_a_failed_attempt_survive_the_next(self):
        kept = []
        for module, serial, left in (("does not run: first", "one", {"rpm": "ivx-system-ui-0.1-r0.0.core"}), ("does not run: second", "two", {})):
            (self.run_dir / "serial.log").write_text(serial)
            self.fails("ivx-bundle: " + module, **left)
            line, = [text for text in self.told if "failed attempt" in text]
            kept.append(pathlib.Path(line.rpartition(" ")[2]))
            demo.stop(self.run_dir)                                     # the end of the guest, and a new disk for the next
        self.lay()                                                      # and one that is good
        self.assertEqual(len(set(kept)), 2)
        for folder, module, serial in zip(kept, ("does not run: first", "does not run: second"), ("one", "two")):
            self.assertRegex(folder.name, r"^failed-\d{8}-\d{6}(-\d+)?$")
            self.assertIn(module, (folder / software.LOG).read_text())
            self.assertIn(module, (folder / "reason.txt").read_text())
            self.assertEqual((folder / "serial.log").read_text(), serial)

    def test_the_reason_is_the_modules_and_short(self):
        for module, reason in (("ivx-bundle: refused: it is built for theia 9, this car has 0.3.4", "it is built for theia 9, this car has 0.3.4"),
                               ("ivx-bundle: does not run:" + " unit" * 40, ("unit " * 16).strip()), ("no space", "see bundle.log")):
            self.assertIn(f"installed ({reason}). The car", self.fails(module)[0])
        self.assertIn("installed (see bundle.log)", self.fails(damaged=True)[0])
        self.assertIn("damaged", (self.run_dir / software.LOG).read_text())

    def test_a_second_try_is_advised_only_when_it_can_help(self):
        for module, faulty in (("refused: the packages do not go together", True), ("does not run: a.service (starts again and again)", True),
                               ("does not run:" + " long-name.service" * 9 + " b.service (starts again and again)", True),      # past the cut
                               ("does not run: ivx-feeds (keeps falling)", True), ("does not run: ivx-feeds", False),     # a group of Theia's
                               ("does not run: a.service (not up after 300 s)", False), ("refused: 5 KiB are free, 9 are wanted", False), ("?", False)):
            said = self.fails("ivx-bundle: " + module)[0]
            self.assertEqual((demo.TELL in said, demo.AGAIN in said), (faulty, not faulty), said)

    def test_a_script_sees_that_the_car_runs_empty(self):
        self.base(NEW), self.bundle(NEW)
        for note, code in ((f"{demo.EMPTY.format('x')} {demo.AGAIN}", demo.RUNS_EMPTY), (f"{demo.EMPTY.format('x')} {demo.TELL}", demo.RUNS_EMPTY), ("", 0)):
            for name, *words in (("open_window",), ("start", "--headless")):
                with mock.patch.object(demo, name, return_value=note), contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(demo.main(["start", *words]), code)

    def test_a_base_starts_empty_only_when_that_is_said(self):
        base, _ = self.base(NEW), self.bundle(NEW)              # a bundle that is for it lies there

        def headless(*words):
            out = io.StringIO()
            with mock.patch.object(demo, "start", return_value="") as started, contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = demo.main(["start", "--image", *words])
            return code, started.call_args
        code, call = headless(base, "--empty", "--fresh", "--update-client", "--headless")
        self.assertEqual((code, call.args[0].image, call.args[0].bundle, call.kwargs), (0, base, "", {"fresh": True, "empty": True}))
        self.assertNotIn(demo.QUIET, call.args[0].append)
        code, call = headless(base, "--fresh", "--headless")
        self.assertEqual((code, pathlib.Path(call.args[0].bundle).stem, call.kwargs["empty"]), (0, f"first-{NEW}", False))
        for words in ((self.whole, "--fresh", "--headless"), (base, "--headless"), (base, "--fresh"), ("", "--fresh", "--headless"),
                      (base, "--fresh", "--headless", "--bundle", str(self.bundles / f"first-{NEW}"))):
            with mock.patch.object(demo, "open_window", return_value=""):
                self.assertEqual(headless(*words, "--empty"), (1, None), words)

    def test_an_empty_start_waits_for_no_screen_and_lays_nothing(self):
        for empty, waits in ((True, ["ssh"]), (False, ["ssh", "Home", "radio"])):
            cfg = demo.config(self.whole, run=self.run_dir)
            cfg.kernel, cfg.ssh_port, waited = "/etc/hostname", 1, []
            guest = mock.Mock(proc=mock.Mock(pid=2 ** 22 + 1), exec=lambda c, **k: (int("nina-car-try" in c), "", ""))
            with mock.patch.object(demo.pki, "provision"), mock.patch.object(demo, "kvm_problem", return_value=""), mock.patch.object(software, "lay") as lay, \
                    mock.patch.object(demo.shell, "of_a_fleet", return_value=False), mock.patch.object(demo, "wait", lambda what, *a: waited.append(what)):
                self.assertEqual(demo.start(cfg, guest, lambda text: None, empty=empty), "")
            self.assertEqual((waited, lay.called), (waits, False))

    def test_a_failed_laying_that_left_something_ends_the_guest(self):
        for left in ({"rpm": "ivx-system-ui-0.1-r0.0.core"}, {"state": f"current first-{NEW}\nformer nothing"}, {"state": ""},
                     {"rpm": "error: rpmdb: damaged"}, {"answers": False}):
            said, waited, ended = self.fails(**left)
            self.assertIsInstance(said, RuntimeError, left)
            self.assertIn("ivx-feeds", str(said))
            self.assertEqual((waited, ended), (["ssh"], True))


if __name__ == "__main__":
    unittest.main()
