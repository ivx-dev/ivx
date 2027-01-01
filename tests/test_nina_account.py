"""tools/nina_account.py on small disks made here, with files that are nobody's."""
import json
import os
import shutil
import subprocess as sp
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

TOOL = Path(__file__).resolve().parents[1] / "tools/nina_account.py"
os.environ["PATH"] += ":/usr/sbin:/sbin"
MARK = Path("/etc/ivx/keyless")      # the tool reads this one file; no variable moves it
KEYS = "this machine holds no keys (/etc/ivx/keyless): the tool refuses to lay, as test_a_keyless_machine_refuses shows"
LAYOUT = "label: dos\nstart=2048,size=8192,type=c\nstart=10240,size=20480,type=83\nstart=30720,size=40960,type=83\n"


def debugfs(disk, *commands, write=False):
    return sp.run(["debugfs", *(["-w"] if write else []), "-f", "-", disk], input="\n".join(commands) + "\n", capture_output=True, text=True).stdout


@unittest.skipUnless(all(map(shutil.which, ("sfdisk", "mke2fs", "debugfs", "e2fsck", "zstd"))), "no tools for file systems")
class NinaAccount(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.at = Path(self.tmp.name).resolve()
        for name, text in (("src/one/a", "nobody's"), ("src/two/b", "x" * 9000), ("data/ivx/made", "1"), ("data/etcd/k", "y")):
            (self.at / name).parent.mkdir(parents=True, exist_ok=True)
            (self.at / name).write_text(text)
        (self.at / "data/nina").mkdir()
        (self.at / "data/ivx/link").symlink_to("made")
        (self.at / "keyed").mkdir()
        self.list("one/a two/b")
        self.image = self.disk("a.wic")

    def list(self, names):
        (self.at / "list").write_text(json.dumps({"x": {"settings": {"IVX_NINA_FILES": names}}}))

    def disk(self, name, label="data", root=(), nina=("sif /nina uid 911", "sif /nina gid 911", "sif /nina mode 040700")):
        disk = self.at / name
        with disk.open("wb") as f:
            f.truncate(40 << 20)
        sp.run(["sfdisk", "-q", disk], input=LAYOUT, text=True, check=True)
        for part, size, volume, tree in ((10240, 10, "root", None), (30720, 20, label, self.at / "data")):
            fs = self.at / "fs"
            fs.unlink(missing_ok=True)
            with fs.open("wb") as f:
                f.truncate(size << 20)
            sp.run(["mke2fs", "-q", "-t", "ext4", "-L", volume, *(["-d", tree] if tree else []), fs], check=True)
            debugfs(fs, *(nina if tree else root), 'ea_set /nina security.selinux "system_u:object_r:var_lib_t:s0\\000"', write=True)
            with disk.open("r+b") as f:
                f.seek(part * 512)
                f.write(fs.read_bytes())
        return disk

    def run_tool(self, *args, **env):
        return sp.run([sys.executable, TOOL, *map(str, args)], capture_output=True, text=True,
                      env={"PATH": os.environ["PATH"], "IVX_KEYED_DIRS": str(self.at / "keyed"), **env})

    def lay(self, image=None, out="keyed/out.wic", **env):
        return self.run_tool("lay", self.at / "list", self.at / "src", image or self.image, self.at / out, **env)

    def refused(self, why, done, out="keyed/out.wic"):
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(why, done.stderr)
        self.assertFalse((self.at / out).exists())
        self.assertFalse(list(self.at.rglob(".lay.*")))
        for name in ("one", "two"):
            self.assertNotIn(name + "/", done.stdout + done.stderr)

    @unittest.skipIf(MARK.exists(), KEYS)
    def test_laid_and_found(self):
        self.assertEqual(self.run_tool("look", self.image).returncode, 0)
        sp.run(["zstd", "-q", self.image], check=True)
        left = self.at / "keyed/.lay.killed"            # of a run that was killed
        left.mkdir()
        done = self.lay(self.at / "a.wic.zst")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(left.exists())
        out = self.at / "keyed/out.wic"
        self.assertEqual(out.stat().st_mode & 0o777, 0o600)
        was, is_ = self.image.read_bytes(), out.read_bytes()
        self.assertEqual((was[:30720 * 512], was[71680 * 512:]), (is_[:30720 * 512], is_[71680 * 512:]))
        there = f"{out}?offset={30720 * 512}"
        self.assertIn("/040700/911/911/one/", debugfs(there, "ls -p /nina/.config"))
        self.assertIn("/100600/911/911/b/9000/", debugfs(there, "ls -p /nina/.config/two"))
        self.assertIn("nobody's", debugfs(there, "cat /nina/.config/one/a"))
        self.assertIn("var_lib_t", debugfs(there, "ea_get /nina/.config/one/a security.selinux"))
        self.assertNotIn("one", done.stdout)
        self.assertEqual(self.run_tool("look", self.image).returncode, 0)
        self.assertEqual(self.run_tool("look", self.image, out).returncode, 1)
        self.refused("already", self.lay(out, "keyed/again.wic"), "keyed/again.wic")

    def test_found_on_a_system_partition_too(self):
        lie = [f"mkdir {d}" for d in ("/var", "/var/lib", "/var/lib/nina", "/var/lib/nina/.config")] + [f"write {self.at / 'src/one/a'} /var/lib/nina/.config/x"]
        self.assertEqual(self.run_tool("look", self.disk("b.wic", root=lie)).returncode, 1)
        self.assertEqual(self.run_tool("look", self.disk("c.wic", root=lie[:-1])).returncode, 0)      # folders alone are no key

    def test_a_disk_that_cannot_be_looked_at_is_not_clean(self):
        (self.at / "none").write_bytes(bytes(1 << 20))
        sp.run(["sfdisk", "-q", self.at / "none"], input="label: dos\nstart=1024,size=512\n", text=True, check=True)
        self.assertNotEqual(self.run_tool("look", self.at / "none").returncode, 0)

    @unittest.skipUnless(MARK.exists(), "a machine without /etc/ivx/keyless: test_refused sees IVX_KEYLESS refused")
    def test_a_keyless_machine_refuses(self):
        # Nothing in the environment says it: the machine's own mark alone stops the tool.
        self.refused("holds no keys", self.lay())

    @unittest.skipIf(MARK.exists(), KEYS)
    def test_refused(self):
        self.refused("no one data partition", self.lay(self.disk("d.wic", label="other")))
        self.refused("not hers alone", self.lay(self.disk("e.wic", nina=())))
        self.refused("holds no keys", self.lay(IVX_KEYLESS="1"))
        self.refused("no folder of IVX_KEYED_DIRS", self.lay(out="out.wic"), "out.wic")
        self.refused("no folder of IVX_KEYED_DIRS", self.lay(out="keyed/../out.wic"), "out.wic")
        self.refused("no folder of IVX_KEYED_DIRS", self.lay(IVX_KEYED_DIRS=""))
        for names in ("", "../up", "/etc/passwd", 'one/a"x'):
            with self.subTest(names=names):
                self.list(names)
                self.refused("not as expected", self.lay())
        self.list("one/a one/none")
        self.refused("is not there", self.lay())


if __name__ == "__main__":
    unittest.main()
