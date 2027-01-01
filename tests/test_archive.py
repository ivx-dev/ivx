"""scripts/archive-build: a finished build as a folder whose sums come last; no build with keys, nothing written over."""
import hashlib
import importlib.machinery
import importlib.util
import json
import shutil
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

FILE = Path(__file__).resolve().parents[1] / "scripts/archive-build"
loader = importlib.machinery.SourceFileLoader("archive_build", str(FILE))
archive = importlib.util.module_from_spec(importlib.util.spec_from_loader("archive_build", loader))
loader.exec_module(archive)

STEM = "agl-x-20270102030405"
NAME = "emu-20270102030405-" + "c" * 12


@unittest.skipUnless(shutil.which("rsync"), "rsync is needed")
class Archive(unittest.TestCase):
    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.at, self.to = self.d / "deploy", self.d / "kept"
        (self.at / f"{STEM}.first-bundle").mkdir(parents=True)
        self.to.mkdir()
        for name, text in ((f"{STEM}.wic.zst", "image"), (f"{STEM}.manifest", "ivx-a x86 1\nivx-secret x86 2\n"), (f"{STEM}.ext4", "not kept"), ("bzImage-1", "kernel"),
                           (f"{STEM}.first-bundle/ivx-a.rpm", "a"), (f"{STEM}.first-bundle/bundle", "list"), (f"{STEM}.first-bundle/x.mender", "signed")):
            (self.at / name).write_text(text)
        (self.at / "bzImage-qemux86-64.bin").symlink_to("bzImage-1")
        (self.d / "lock.json").write_text("{}")
        self.record()

    def record(self, **more):
        said = hashlib.sha256((self.at / f"{STEM}.manifest").read_bytes()).hexdigest()
        (self.at / f"{STEM}.sources.json").write_text(json.dumps({"target": "emu", "keyless": True, "provisioned": False, "local_content": False, "ivx": "c" * 40,
                                                                  "manifest": {"name": f"{STEM}.manifest", "sha256": said}, **more}))

    def run_it(self, *words):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = archive.main([str(self.at / STEM), "--lock", str(self.d / "lock.json"), *words])
        return code, out.getvalue() + err.getvalue()

    def test_a_whole_folder(self):
        (self.d / "sdk.sh").write_text("sdk")
        more = self.d / "round-1"
        more.mkdir()
        (more / "ivx-b.rpm").write_text("b")
        code, said = self.run_it("--to", f"{self.to}/", "--sdk", str(self.d / "sdk.sh"), "--packages", str(more))
        self.assertEqual(code, 0, said)
        kept = self.to / NAME
        files = {str(f.relative_to(kept)) for f in kept.rglob("*") if f.is_file()}
        self.assertEqual(files, {f"{STEM}.wic.zst", f"{STEM}.manifest", f"{STEM}.sources.json", "bzImage-qemux86-64.bin", "lock.json", "sdk/sdk.sh", "SHA256SUMS",
                                 "packages/first-bundle/ivx-a.rpm", "packages/first-bundle/bundle", "packages/round-1/ivx-b.rpm"})
        self.assertFalse([f for f in kept.rglob("*") if f.is_symlink()])
        subprocess.run(["sha256sum", "--check", "--strict", "--quiet", "SHA256SUMS"], cwd=kept, check=True)
        self.assertEqual(len((kept / "SHA256SUMS").read_text().splitlines()), len(files) - 1)

    def test_the_sums_come_last_and_an_unfinished_folder_is_gone_on_with(self):
        real, calls = subprocess.run, []

        def cut(command, **k):
            calls.append(command)
            if len(calls) == 2:
                raise subprocess.CalledProcessError(12, command)
            return real(command, **k)
        with mock.patch.object(archive.subprocess, "run", cut):
            self.assertEqual(self.run_it("--to", f"{self.to}/")[0], 1)
        self.assertTrue((self.to / NAME / f"{STEM}.wic.zst").exists())
        self.assertFalse((self.to / NAME / "SHA256SUMS").exists())
        self.assertEqual(self.run_it("--to", f"{self.to}/")[0], 0)
        self.assertTrue((self.to / NAME / "SHA256SUMS").exists())

    def test_nothing_there_is_written_over(self):
        (self.to / NAME).mkdir()
        (self.to / NAME / "lock.json").write_text("older")
        self.assertEqual(self.run_it("--to", f"{self.to}/")[0], 0)
        self.assertEqual((self.to / NAME / "lock.json").read_text(), "older")

    def test_what_is_refused(self):
        for more, why in (({"keyless": False}, "not built without keys"), ({"provisioned": True}, "not built without keys"), ({"local_content": True}, "--private NAME=WHY"),
                          ({"ivx": "main"}, "no commit"), ({"manifest": {"name": f"{STEM}.manifest", "sha256": "0"}}, "not the list")):
            with self.subTest(more=more):
                self.record(**more)
                code, said = self.run_it("--to", f"{self.to}/")
                self.assertEqual(code, 1)
                self.assertIn(why, said)
        self.record()
        (self.at / f"{STEM}.wic.zst").unlink()
        self.assertIn("not a finished build", self.run_it("--to", f"{self.to}/")[1])
        self.assertEqual(list(self.to.iterdir()), [])

    def test_what_is_not_public_is_named(self):
        self.record(local_content=True)
        self.assertIn("not in this build: ivx-other", self.run_it("--weigh", "--private", "ivx-other=x")[1])
        code, said = self.run_it("--to", f"{self.to}/", "--private", "ivx-secret=its repository is private")
        self.assertEqual(code, 0, said)
        text = (self.to / NAME / "PRIVATE").read_text()
        self.assertIn("Never copy", text)
        self.assertEqual(text.splitlines()[1:], ["ivx-secret: its repository is private"])
        for silent in ("ivx-secret", "ivx-secret= "):
            self.assertIn("no reason for ivx-secret", self.run_it("--weigh", "--private", silent)[1])

    def test_weighing_sends_nothing(self):
        code, said = self.run_it("--weigh")
        self.assertEqual((code, list(self.to.iterdir())), (0, []))
        self.assertRegex(said, f"{NAME}: 7 files")


if __name__ == "__main__":
    unittest.main()
