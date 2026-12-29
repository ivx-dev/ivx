"""The guest's logs on this machine (ivxemu.logcopy, #14): with a stand-in for the guest that runs the same find and tar here,
on a folder that plays /data/ivx-log; and with stand-ins that are cut, unreachable, or send names and links they should not."""
import errno
import getpass
import io
import os
import shutil
import signal
import socket
import pathlib
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from ivxemu import demo, logcopy, shell, vm  # noqa: E402


class Guest:
    """The guest's shell, here: the copy's scripts run as they would in it. cut: tar's output ends after so many bytes."""

    def __init__(self, cut=None):
        self.cut, self.asked = cut, []

    def open(self, script):
        self.asked.append(script)
        if self.cut is not None and "tar -cf" in script:
            script = f"( {script} ) | head -c {self.cut}"
        return subprocess.Popen(["sh", "-c", script], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


class Gone:
    def open(self, script):
        raise logcopy.Unreachable("no connection")


class Says:
    """A guest that answers with what it is given: a listing, and a tar of its own making."""

    def __init__(self, listing, tar):
        self.listing, self.tar = listing, tar

    def open(self, script):
        data = self.tar if "tar -cf" in script else self.listing
        return subprocess.Popen(["sh", "-c", "cat >/dev/null; cat \"$0\"", data], stdin=subprocess.PIPE, stdout=subprocess.PIPE)


class Fails:
    """ssh's own end: the connection broke (255)."""

    def open(self, script):
        return subprocess.Popen(["sh", "-c", "cat >/dev/null; exit 255"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)


def tree(root):
    """{relative path: bytes} of every file below root, and the links as "-> target"."""
    out = {}
    for d, dirs, files in os.walk(root):
        for name in files + [x for x in dirs if os.path.islink(os.path.join(d, x))]:
            p = os.path.join(d, name)
            out[os.path.relpath(p, root)] = f"-> {os.readlink(p)}" if os.path.islink(p) else pathlib.Path(p).read_bytes()
    return out


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.top = pathlib.Path(t.name)
        self.src = self.top / "guest" / "data" / "ivx-log"
        self.src.mkdir(parents=True)
        self.dst = self.top / "run" / "logs"
        self.outside = self.top / "outside"
        self.outside.mkdir()
        (self.outside / "secret").write_text("not a log\n")

    def copy(self, guest=None, source=None):
        return logcopy.Copy(guest or Guest(), self.dst, source=str(source or self.src), timeout=20).pass_()

    def write(self, name, text, mode=0o644):
        p = self.src / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        p.chmod(mode)
        return p


class Copies(Base):
    def test_first_pass_takes_all_then_only_what_changed(self):
        self.write("nina-car-core.log", "one\n")
        self.write("plugins/web_radio.log", "radio\n", mode=0o600)
        self.write("phone/with space.log", "ring\n")
        got = self.copy()
        self.assertEqual((got["state"], got["copied"]), ("ok", 3), got)
        self.assertEqual(tree(self.dst), {"nina-car-core.log": b"one\n", "plugins/web_radio.log": b"radio\n", "phone/with space.log": b"ring\n"})
        self.assertEqual(self.copy()["copied"], 0, "nothing changed: nothing comes again")
        with open(self.src / "nina-car-core.log", "a") as f:
            f.write("two\n")
        got = self.copy()
        self.assertEqual(got["copied"], 1, got)
        self.assertEqual((self.dst / "nina-car-core.log").read_bytes(), b"one\ntwo\n")

    def test_a_full_disk_here_ends_nothing(self):
        self.write("a.log", "one\n")
        self.copy()
        self.write("a.log", "one\ntwo\n")
        with mock.patch.object(logcopy.os, "write", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            got = self.copy()
        self.assertEqual((got["state"], got["error"]), ("not written", "No space left on device"))
        self.assertEqual(tree(self.dst), {"a.log": b"one\n"}, "the old copy is whole and no part is left")
        self.assertEqual(self.copy()["state"], "ok")
        self.assertEqual(tree(self.dst), {"a.log": b"one\ntwo\n"})

    def test_modes_are_this_machines_account_alone(self):
        self.write("root-only/audiod.log", "x\n", mode=0o700)
        (self.src / "root-only").chmod(0o755)
        self.write("open.log", "y\n", mode=0o666)
        self.copy()
        self.assertEqual(stat.S_IMODE(self.dst.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((self.dst / "root-only").stat().st_mode), 0o700)
        for f in ("root-only/audiod.log", "open.log"):
            self.assertEqual(stat.S_IMODE((self.dst / f).stat().st_mode), 0o600, f)

    def test_the_time_is_the_guests(self):
        p = self.write("a.log", "a\n")
        os.utime(p, ns=(1_700_000_000_123_456_789, 1_700_000_000_123_456_789))
        self.copy()
        self.assertEqual((self.dst / "a.log").stat().st_mtime_ns, 1_700_000_000_123_456_789)

    def test_rotated_files_are_followed_and_the_folder_stays_bounded(self):
        self.write("theia.log", "first\n")
        self.copy()
        for n in range(1, 6):                  # five rotations; the guest keeps two old ones
            if (self.src / "theia.log.1").exists():
                (self.src / "theia.log.1").rename(self.src / "theia.log.2")
            (self.src / "theia.log").rename(self.src / "theia.log.1")
            self.write("theia.log", f"round {n}\n")
            got = self.copy()
            self.assertEqual(got["state"], "ok", got)
            self.assertEqual(tree(self.dst), tree(self.src), f"after rotation {n}")
        self.assertEqual(sorted(tree(self.dst)), ["theia.log", "theia.log.1", "theia.log.2"])
        (self.src / "theia.log.2").unlink()
        got = self.copy()
        self.assertEqual(got["removed"], 1, got)
        self.assertNotIn("theia.log.2", tree(self.dst))

    def test_a_folder_that_became_a_file_and_back(self):
        self.write("x/inner.log", "in\n")
        self.copy()
        (self.src / "x/inner.log").unlink()
        (self.src / "x").rmdir()
        self.write("x", "now a file\n")
        self.copy()
        self.assertEqual(tree(self.dst), {"x": b"now a file\n"})


class Quiet(Base):
    def test_unreachable_leaves_the_copy(self):
        self.write("a.log", "a\n")
        self.copy()
        got = self.copy(Gone())
        self.assertEqual(got["state"], "unreachable")
        self.assertEqual(tree(self.dst), {"a.log": b"a\n"})

    def test_no_log_folder_is_no_error_and_removes_nothing(self):
        self.write("a.log", "a\n")
        self.copy()
        got = self.copy(source=self.top / "guest" / "data" / "none")
        self.assertEqual((got["state"], got["error"]), ("no folder", ""))
        self.assertEqual(tree(self.dst), {"a.log": b"a\n"})

    def test_guest_gone_in_the_middle_of_a_copy(self):
        self.write("a.log", "old\n")
        self.copy()
        self.write("a.log", "new " * 20000)
        self.write("b.log", "b " * 20000)
        got = self.copy(Guest(cut=30000))
        self.assertEqual(got["state"], "unreachable", got)
        self.assertIn("cut", got["error"])
        left = tree(self.dst)
        self.assertNotIn(logcopy.PART, " ".join(left), "no half-written file is left")
        self.assertIn(left["a.log"], (b"old\n", (self.src / "a.log").read_bytes()), "a file is the old one or the new one, whole")
        self.assertIn(left.get("b.log", (self.src / "b.log").read_bytes()), ((self.src / "b.log").read_bytes(),))
        got = self.copy()
        self.assertEqual(got["state"], "ok", got)
        self.assertEqual(tree(self.dst), tree(self.src), "the next pass has it all")

    def test_a_listing_that_fails_removes_nothing(self):
        self.write("a.log", "a\n")
        self.copy()
        got = self.copy(Fails())
        self.assertEqual(got["removed"], 0)
        self.assertEqual(tree(self.dst), {"a.log": b"a\n"})

    def _file(self, data):
        p = self.top / f"said-{len(list(self.top.iterdir()))}"
        p.write_bytes(data)
        return str(p)


class NeverOutside(Base):
    def test_links_in_the_guest_are_not_followed(self):
        self.write("a.log", "a\n")
        os.symlink(self.outside / "secret", self.src / "secret.log")
        os.symlink(self.outside, self.src / "elsewhere")
        got = self.copy()
        self.assertEqual(got["state"], "ok", got)
        self.assertEqual(tree(self.dst), {"a.log": b"a\n"}, "neither the link nor what it points at")

    def test_links_in_the_copy_are_not_written_through(self):
        self.write("a.log", "a\n")
        self.write("sub/b.log", "b\n")
        self.dst.mkdir(parents=True)
        os.symlink(self.outside / "secret", self.dst / "a.log")
        os.symlink(self.outside, self.dst / "sub")
        self.copy()
        self.assertEqual((self.outside / "secret").read_text(), "not a log\n")
        self.assertEqual(sorted(os.listdir(self.outside)), ["secret"])
        self.assertEqual(tree(self.dst), {"a.log": b"a\n", "sub/b.log": b"b\n"})
        self.assertFalse(os.path.islink(self.dst / "sub"))

    def test_names_that_climb_are_never_taken(self):
        bad = [b"./../escape", b"/abs", b"./a/../../escape", b"./.", b"./" + logcopy.PART.encode(), b"./ok/..", b"./ok"]
        listing = b"".join(b"f 2 1700000000.0 " + n + b"\0" for n in bad) + b"d 0 1700000000.0 ./ok\0f 2 1700000000.0 ./ok/x\0"
        tar = io.BytesIO()
        with tarfile.open(fileobj=tar, mode="w") as t:
            for name in ("../escape", "/abs", "a/../../escape", "ok/x"):
                info = tarfile.TarInfo(name)
                info.size = 2
                t.addfile(info, io.BytesIO(b"x\n"))
            link = tarfile.TarInfo("ok/x")              # the asked name a second time, as a link out: not taken
            link.type, link.linkname = tarfile.SYMTYPE, str(self.outside / "secret")
            t.addfile(link)
            hard = tarfile.TarInfo("ok/x")
            hard.type, hard.linkname = tarfile.LNKTYPE, "../../outside/secret"
            t.addfile(hard)
        got = self.copy(Says(self._file(listing), self._file(tar.getvalue())))
        self.assertEqual(got["state"], "ok", got)
        self.assertEqual(tree(self.dst), {"ok/x": b"x\n"})
        self.assertFalse((self.top / "run" / "escape").exists())
        self.assertFalse((self.top / "escape").exists())
        self.assertFalse(pathlib.Path("/abs").exists())
        self.assertEqual(sorted(os.listdir(self.outside)), ["secret"])

    def test_each_piece_on_its_own(self):
        """Each guard alone, as the ones before it (the listing's folders, the names asked for, the mirror) hide it."""
        for name in ("..", "../x", "a/..", "a/../b", "a//b", ".", "/abs", "", logcopy.PART, "a/" + logcopy.PART):
            self.assertIsNone(logcopy.parts(name), name)
            self.assertIsNone(logcopy.parts("./" + name), name)
        self.assertEqual(logcopy.parts("./a/..b/c..d"), ["a", "..b", "c..d"])
        self.dst.mkdir(parents=True)
        os.symlink(self.outside, self.dst / "sub")
        root = os.open(self.dst, os.O_RDONLY | os.O_DIRECTORY)
        try:
            member = tarfile.TarInfo("sub/b.log")
            member.size = 3
            logcopy._write(root, ["sub", "b.log"], member, io.BytesIO(b"b\n!"), 1_700_000_000_000_000_000)
            self.assertEqual(sorted(os.listdir(self.outside)), ["secret"], "the link was not gone through")
            self.assertEqual((self.dst / "sub" / "b.log").read_bytes(), b"b\n!"[:3])
            member.size = 10
            with self.assertRaises(logcopy.Cut):
                logcopy._write(root, ["sub", "c.log"], member, io.BytesIO(b"short"), 0)
            self.assertEqual(sorted(os.listdir(self.dst / "sub")), ["b.log"], "nothing of a cut file is left")
        finally:
            os.close(root)

    def test_a_file_not_asked_for_is_not_taken(self):
        listing = self._file(b"f 2 1700000000.0 ./asked\0")
        tar = io.BytesIO()
        with tarfile.open(fileobj=tar, mode="w") as t:
            for name in ("asked", "not-asked"):
                info = tarfile.TarInfo(name)
                info.size = 2
                t.addfile(info, io.BytesIO(b"y\n"))
        self.copy(Says(listing, self._file(tar.getvalue())))
        self.assertEqual(tree(self.dst), {"asked": b"y\n"})

    _file = Quiet._file


class Process(Base):
    def test_it_ends_with_the_guest_and_its_copy_stays(self):
        run = self.dst.parent
        run.mkdir(parents=True, exist_ok=True)
        self.write("a.log", "a\n")
        alive = iter([True, True, False])
        guest = Guest()
        real = logcopy.Copy

        class Here(real):
            def __init__(this, g, folder, **kw):
                super().__init__(guest, folder, source=str(self.src))

        with mock.patch.object(logcopy, "Ssh", return_value=mock.Mock()), mock.patch.object(logcopy, "Copy", Here), \
                mock.patch.object(logcopy, "guest_runs", side_effect=lambda r: next(alive)), \
                mock.patch.object(logcopy, "copier_pid", return_value=0):
            self.assertEqual(logcopy.main([str(run), "--port", "2999", "--every", "0.01"]), 0)
        self.assertEqual(tree(self.dst), {"a.log": b"a\n"})
        self.assertFalse((run / logcopy.PID).exists())
        self.assertEqual(sum("find ." in s for s in guest.asked), 2, "a pass while the guest ran, and none after")

    def test_one_copy_for_a_guest(self):
        run = self.dst.parent
        run.mkdir(parents=True, exist_ok=True)
        with mock.patch.object(logcopy, "copier_pid", return_value=12345), mock.patch.object(logcopy.subprocess, "Popen") as p:
            self.assertEqual(logcopy.launch(run, 2999), 0)
        p.assert_not_called()

    def test_the_ssh_is_one_kept_connection_of_its_own(self):
        with mock.patch.object(logcopy.subprocess, "Popen") as p:
            s = logcopy.Ssh(2999)
            self.addCleanup(s.close)
            s._up = lambda: None
            s.open("true")
        line = p.call_args.args[0]
        self.assertIn("-S", line)
        self.assertEqual(line[line.index("-S") + 1], s.sock)
        self.assertNotIn("none", line[line.index("-S") + 1])
        self.assertIn("ControlMaster=no", line, "a pass never makes a master of its own")
        self.assertEqual(stat.S_IMODE(os.stat(s.dir).st_mode), 0o700)


def parent(proc):
    try:
        return int((proc / "stat").read_text().rsplit(")", 1)[1].split()[1])
    except (OSError, IndexError, ValueError):
        return 0


class RealSsh(Base):
    """The kept connection with a real ssh: an sshd of this test's own on 127.0.0.1, as this account, with keys of its own.
    Skipped where there is no sshd."""

    def setUp(self):
        super().setUp()
        sshd = shutil.which("sshd") or "/usr/sbin/sshd"
        if not os.path.exists(sshd):
            self.skipTest("no sshd here")
        self.keys = self.top / "keys"
        self.keys.mkdir(mode=0o700)
        for k in ("host", "client"):
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(self.keys / k)], check=True)
        shutil.copy(self.keys / "client.pub", self.keys / "authorized_keys")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        (self.keys / "sshd_config").write_text(
            f"Port {self.port}\nListenAddress 127.0.0.1\nHostKey {self.keys / 'host'}\nAuthorizedKeysFile {self.keys / 'authorized_keys'}\n"
            "PasswordAuthentication no\nKbdInteractiveAuthentication no\nUsePAM no\nStrictModes no\n"
            f"PidFile {self.keys / 'sshd.pid'}\n")
        self.sshd_line = [sshd, "-D", "-e", "-f", str(self.keys / "sshd_config")]
        self.sshd = self.serve()
        self.addCleanup(self.stop_serving)
        patch = mock.patch.object(shell, "KEY", self.keys / "client")
        patch.start()
        self.addCleanup(patch.stop)

    def serve(self):
        p = subprocess.Popen(self.sshd_line, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        end = time.monotonic() + 10
        while time.monotonic() < end:
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", self.port)) == 0:
                    return p
            time.sleep(0.05)
        p.kill()
        self.skipTest("this sshd did not start here")

    def stop_serving(self):
        """The listener and every session of it (each has a session of its own): the guest is gone."""
        if self.sshd.poll() is not None:
            return
        family, more = set(), {self.sshd.pid}
        while more:
            family |= more
            more = {int(p.name) for p in pathlib.Path("/proc").iterdir() if p.name.isdigit() and parent(p) in more} - family
        for pid in family:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        self.sshd.wait()

    def test_one_connection_for_every_pass_and_a_guest_that_goes_and_comes(self):
        self.write("a.log", "a\n")
        guest = logcopy.Ssh(self.port, timeout=20, user=getpass.getuser())
        self.addCleanup(guest.close)
        copy = logcopy.Copy(guest, self.dst, source=str(self.src), timeout=20)
        self.assertEqual(copy.pass_()["state"], "ok")
        master = guest.master.pid
        self.write("b.log", "b\n")
        got = copy.pass_()
        self.assertEqual((got["state"], got["copied"]), ("ok", 1), got)
        self.assertEqual(guest.master.pid, master, "the same connection")
        self.assertEqual(tree(self.dst), {"a.log": b"a\n", "b.log": b"b\n"})
        self.stop_serving()
        got = copy.pass_()
        self.assertEqual(got["state"], "unreachable", got)
        self.assertEqual(tree(self.dst), {"a.log": b"a\n", "b.log": b"b\n"}, "the copy stays")
        self.sshd = self.serve()
        self.write("c.log", "c\n")
        got = copy.pass_()
        self.assertEqual((got["state"], got["copied"]), ("ok", 1), got)
        self.assertNotEqual(guest.master.pid, master, "a new connection, once")
        guest.close()
        self.assertFalse(os.path.exists(guest.dir), "nothing of it is left")


class Config(unittest.TestCase):
    def test_on_by_default_and_old_guests_read(self):
        self.assertTrue(vm.VmConfig().logs)
        self.assertEqual(demo.known({"logs": False, "from_a_newer_version": 1, "name": "g"}), {"logs": False, "name": "g"})

    def test_start_launches_it_and_end_ends_it(self):
        for logs in (True, False):
            with self.subTest(logs=logs), tempfile.TemporaryDirectory() as top:
                top = pathlib.Path(top)
                (top / "image.wic").write_bytes(b"")
                (top / "bzImage").write_bytes(b"")
                cfg = vm.VmConfig(image=str(top / "image.wic"), kernel=str(top / "bzImage"), run_dir=str(top / "run"),
                                  accel="tcg", ssh_port=2999, logs=logs)
                fake = mock.Mock()
                fake.proc.pid = 4242
                (top / "run").mkdir()
                with mock.patch.object(logcopy, "launch") as launch, mock.patch.object(demo, "end_guest"), \
                        mock.patch.object(demo, "wait", side_effect=RuntimeError("no guest here")):
                    with self.assertRaises(RuntimeError):
                        demo.start(cfg, vm=fake, said=lambda text: None)
                self.assertEqual(launch.call_args_list, [mock.call(top / "run", 2999)] if logs else [])
        with tempfile.TemporaryDirectory() as run, mock.patch.object(logcopy, "end") as end:
            demo.end_guest(pathlib.Path(run))
        end.assert_called_once_with(pathlib.Path(run))

    def test_the_owners_guest_needs_owner(self):
        with mock.patch.object(demo, "owners", return_value=True), mock.patch.object(logcopy, "launch") as launch:
            self.assertEqual(demo.main(["logs"]), 2)
        launch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
