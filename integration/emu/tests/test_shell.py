"""ivxemu.shell: a guest of a closed image gets a pack with this machine's key for guests; another guest gets nothing."""
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

from ivxemu import fleet, pki, shell, station, unit, vm

MiB = 1 << 20


@unittest.skipUnless(all(map(shutil.which, ("qemu-img", "qemu-io", "mcopy", "mformat", "sfdisk", "ssh-keygen"))), "QEMU's tools, mtools and sfdisk are needed")
class Shell(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = pathlib.Path(t.name)
        for where, what, value in ((shell, "KEY", self.d / "ssh/id"), (shell, "GUESTS", self.d / "home/guests"), (pki, "PKI_DIR", self.d / "pki"), (fleet, "MENDER_CERT", self.d / "none.crt")):
            p = mock.patch.object(where, what, value)
            p.start()
            self.addCleanup(p.stop)
        ensure = pki.ensure_ca                          # its default folder was taken when it was defined
        for name, new in (("ensure_ca", lambda d=None: ensure(self.d / "pki")),):
            p = mock.patch.object(pki, name, new)
            p.start()
            self.addCleanup(p.stop)
        sign = pki.sign_csr
        p = mock.patch.object(pki, "sign_csr", lambda *a, **k: sign(*a, **{**k, "pki_dir": self.d / "pki"}))
        p.start()
        self.addCleanup(p.stop)

    def image(self, label, login, **more):
        raw = self.d / f"{label}.raw"
        with raw.open("wb") as f:
            f.truncate(24 * MiB)
        subprocess.run(["sfdisk", "-q", str(raw)], input=f"label: {label}\nstart=2048, size=16384\nstart=20480, size=16384\n", text=True, check=True, capture_output=True)
        subprocess.run(["mformat", "-i", f"{raw}@@{2048 * 512}", "-T", "16384", "-h", "4", "-s", "32", "::"], check=True, capture_output=True)
        with raw.open("r+b") as f:
            f.seek(20480 * 512)
            f.write(b"the system" * 1000)
        image = self.d / f"{label}.wic.vmdk"
        subprocess.run(["qemu-img", "convert", "-O", "vmdk", str(raw), str(image)], check=True)
        if login:
            (self.d / f"{label}.sources.json").write_text(json.dumps({"login": login, **more}))
        return image, raw

    def test_this_machines_own_ca_is_taken_by_an_image_that_trusts_it_alone(self):
        image = self.d / "x.wic.vmdk"
        beside = self.d / "x.sources.json"
        beside.write_text("{}")
        self.assertRaisesRegex(RuntimeError, "does not say which CA", shell.own_ca, image)
        beside.write_text(json.dumps({"fleet_ca": "0" * 64}))
        self.assertRaisesRegex(RuntimeError, "no CA of its own yet", shell.own_ca, image)
        pki.ensure_ca()
        self.assertRaisesRegex(RuntimeError, "trusts another CA", shell.own_ca, image)
        said = subprocess.run(["openssl", "x509", "-in", str(self.d / "pki/ca.crt"), "-noout", "-fingerprint", "-sha256"], capture_output=True, text=True, check=True).stdout
        beside.write_text(json.dumps({"fleet_ca": said.strip().split("=")[1].replace(":", "").lower()}))
        shell.own_ca(image)

    def test_a_guest_certified_here_stands_in_no_fleets_list(self):
        run = self.d / "run"
        (run / "unit" / shell.called(run)).mkdir(parents=True)
        (run / "unit" / shell.called(run) / "device-id").write_text("an-id\n")
        for local in (False, True):
            # --local-ca asks no station: with none named it is not refused (with one, see test_a_guest_of_a_fleet)
            with self.subTest(local=local), mock.patch.object(unit, "certify", return_value=("SHA256:x", "active")) as certify, \
                    mock.patch.object(shell, "note") as note, mock.patch.object(station, "here", (lambda: None) if local else object):
                self.assertEqual("an-id", shell.certify(run, 2299, local_ca=local))
                self.assertEqual((certify.call_args.kwargs["local_ca"], note.called), (local, not local))

    def start(self, image, run, fresh=False):
        """Vm.start up to the moment when QEMU would begin."""
        guest = vm.Vm(vm.VmConfig(image=str(image), run_dir=str(run)), lambda *a: None)
        with mock.patch.object(guest, "command_line", side_effect=EOFError), self.assertRaises(EOFError):
            guest.start(fresh=fresh)
        return pathlib.Path(guest.cfg.overlay)

    def pack(self, overlay):
        raw = self.d / "back.raw"
        subprocess.run(["qemu-img", "convert", "-O", "raw", str(overlay), str(raw)], check=True)
        got = subprocess.run(["mtype", "-i", f"{raw}@@{2048 * 512}", f"::{unit.PACK}"], capture_output=True)
        if got.returncode:
            return None, raw.read_bytes()
        with tarfile.open(fileobj=io.BytesIO(got.stdout)) as t:
            return {m.name: t.extractfile(m).read() for m in t.getmembers()}, raw.read_bytes()

    def test_the_update_server_is_this_machine_unless_another_is_named(self):
        for named, want in ((None, "10.0.2.2"), ("", "10.0.2.2"), ("192.0.2.7", "192.0.2.7")):
            env = {k: v for k, v in os.environ.items() if k != "IVXEMU_UNIT_SERVER"} | ({} if named is None else {"IVXEMU_UNIT_SERVER": named})
            got = subprocess.run([sys.executable, "-c", "from ivxemu import shell; print(shell.SERVER)"], env=env, cwd=pathlib.Path(__file__).resolve().parents[1],
                                 capture_output=True, text=True, check=True).stdout.strip()
            self.assertEqual(got, want)

    def test_a_closed_image(self):
        for label in ("gpt", "dos"):
            with self.subTest(label):
                image, raw = self.image(label, "pack")
                was, run = image.read_bytes(), self.d / f"run-{label}"
                disk = self.start(image, run)
                has, whole = self.pack(disk)
                self.assertEqual(" ".join(shell.public().read_text().split()[:2]) + "\n", has["ssh-keys"].decode())
                self.assertEqual(b"10.0.2.2 " + unit.NAMES.encode() + b"\n", has["server"])
                before = raw.read_bytes()
                self.assertEqual((before[:2048 * 512], before[18432 * 512:]), (whole[:2048 * 512], whole[18432 * 512:]))     # nothing beside that partition
                self.assertEqual(was, image.read_bytes())
                self.assertEqual({"device-id", "made", "theia.crt", "far"}, {p.name for p in (run / f"unit/guest-run-{label}").iterdir()} - {"ssh-keys"})   # no secret stays
                self.start(image, run)                                      # the same disk again: the same unit
                self.assertEqual(has["device-id"], self.pack(disk)[0]["device-id"])
                self.start(image, run, fresh=True)                          # a new disk: a new one, the key for guests stays
                new = self.pack(disk)[0]
                self.assertNotEqual(has["device-id"], new["device-id"])
                self.assertEqual(has["ssh-keys"], new["ssh-keys"])
        self.assertEqual(0o600, shell.KEY.stat().st_mode & 0o777)
        self.assertEqual(["-S", "none", "-i", str(shell.KEY)], shell.alone()[:4])

    def test_control_another_image(self):
        for login in ("open", ""):
            image, _ = self.image("gpt", login)
            run = self.d / f"run{login}"
            self.assertIsNone(self.pack(self.start(image, run))[0])
            self.assertFalse((run / "unit").exists())
        self.assertFalse(shell.KEY.exists())
        self.assertEqual(["-S", "none"], shell.alone())

    def test_no_station_no_register(self):
        """With no station named nobody is asked: the guest stands in no fleet's register, so it is not written down as if it did."""
        image, _ = self.image("gpt", "pack", identity="station")
        run = self.d / "run"
        self.pack(self.start(image, run))

        def certify(name, dest, key, port, units, local_ca=False):  # as unit.signed says it, with no station
            raise RuntimeError("no station of a fleet here (IVXEMU_STATION): --local-ca makes a unit for this machine's tests, which no fleet knows")
        with mock.patch.object(unit, "certify", certify), mock.patch.object(shell.time, "sleep"), mock.patch.object(station, "here", lambda: None):
            with self.assertRaisesRegex(RuntimeError, "no station of a fleet here"):
                shell.certify(run, 2299)
        self.assertEqual(([], []), (shell.noted(), shell.gone()))

    def test_certified_yet_com_down(self):
        """Its certificate laid, and com does not run: the starter says so, and not that Theia starts."""
        image, _ = self.image("gpt", "pack", identity="station")
        run = self.d / "run"
        self.pack(self.start(image, run))

        def certify(name, dest, key, port, units, local_ca=False):
            (units / name / "theia.crt").write_text("x")
            return "SHA256:x", "down: com, for the zone refused its certificate (/security-zone/certs/device.crt.refused)"
        with mock.patch.object(unit, "certify", certify), mock.patch.object(shell.time, "sleep"), mock.patch.object(station, "here", object):
            with self.assertRaisesRegex(RuntimeError, "^its certificate is laid, yet Theia is down: com, for the zone refused"):
                shell.certify(run, 2299)

    def test_a_guest_of_a_fleet(self):
        """Its key is made in its zone: nothing of a key in the pack. It is certified as it is there, and is known here until it is revoked."""
        image, _ = self.image("gpt", "pack", identity="station")
        run = self.d / "Claudia's run"
        has = self.pack(disk := self.start(image, run))[0]
        self.assertEqual({"device-id", "made", "enrol-code", "ssh-keys", "server", "server.crt", "sums"}, set(has))
        d, ident = run / "unit/guest-claudia-s-run", has["device-id"].decode().strip()
        self.assertEqual({"device-id", "made", "enrol-code.sha256"}, {p.name for p in d.iterdir()})
        asked, answers = [], [RuntimeError("guest-x does not answer"), RuntimeError("guest-x has no request for Theia's key yet"), ("SHA256:x", "active")]

        def certify(name, dest, key, port, units, local_ca=False):
            asked.append((name, dest, key, port, units))
            got = answers.pop(0)
            if isinstance(got, Exception):
                raise got
            (units / name / "theia.crt").write_text("x")
            return got
        with mock.patch.object(unit, "certify", certify), mock.patch.object(shell.time, "sleep"), mock.patch.object(station, "here", object):
            self.assertEqual(ident, shell.certify(run, 2299))
            self.assertEqual([("guest-claudia-s-run", "root@127.0.0.1", shell.KEY, 2299, run / "unit")] * 3, asked)
            self.assertEqual([ident], [g["id"] for g in shell.noted()])
            answers += [("SHA256:x", "active")]
            shell.certify(run, 2299)                                        # the next start: the same guest, once in the list
            self.assertEqual([ident], [g["id"] for g in shell.noted()])
            self.assertEqual([], shell.gone())
            self.start(image, run, fresh=True)                              # its disk is another now
            self.assertEqual([ident], [g["id"] for g in shell.gone()])
            answers += [RuntimeError("the ground station gave no certificate: timed out")]
            with self.assertRaisesRegex(RuntimeError, "gave no certificate"):
                shell.certify(run, 2299)
        self.assertEqual(2, len(shell.noted()))                             # the lost answer's too: it may be in the register
        new = (d / "device-id").read_text().strip()
        with mock.patch("sys.stderr"):
            self.assertEqual(1, shell.main(["revoked", new]))               # it lives: not taken off the list
        self.assertEqual(0, shell.main(["revoked", ident]))
        self.assertEqual([new], [g["id"] for g in shell.noted()])
        disk.unlink()                                                       # deleted by hand
        self.assertEqual([new], [g["id"] for g in shell.gone()])
        shutil.rmtree(run)
        self.assertEqual([new], [g["id"] for g in shell.gone()])

