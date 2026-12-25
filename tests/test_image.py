import hashlib
import json
import os
import subprocess as sp
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import fastjsonschema

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_image
import workspace as ws


class Image(unittest.TestCase):
    def test_emulator_sources_reach_no_other_profile(self):
        local = {"meta-ivx-emu", "meta-mender"}
        for name in ws.PROFILES:
            with self.subTest(profile=name):
                selected = ws.sources(ws.manifest(name)).keys()
                self.assertEqual(local & selected, local if name == "emu" else set())
        self.assertFalse({"radxa", "meta-qcom"} & ws.sources(ws.manifest("emu")).keys())

    def test_no_source_is_a_local_path(self):
        for remote in ("file:///srv/meta-ivx", "/srv/meta-ivx"):
            with self.subTest(remote=remote), TemporaryDirectory() as tmp:
                dest = Path(tmp)
                (dest / "emu.yaml").write_bytes((ws.MANIFESTS / "emu.yaml").read_bytes())
                lock = ws.read_json(ws.MANIFESTS / "sources.lock.json")
                lock["meta-ivx"]["remote"] = remote
                (dest / "sources.lock.json").write_text(json.dumps(lock))
                with patch.object(ws, "MANIFESTS", dest), self.assertRaises(fastjsonschema.JsonSchemaException):
                    ws.manifest("emu")

    def test_theia_packages_are_the_recorded_files(self):
        with TemporaryDirectory() as tmp:
            dist = Path(tmp)
            (dist / "rpm").mkdir()
            (dist / "rpm/a.rpm").write_text("a")
            pins = {"files": {"rpm/a.rpm": hashlib.sha256(b"a").hexdigest()}}
            check_image.theia_files(dist, pins)
            (dist / "extra").write_text("x")
            with self.assertRaisesRegex(ValueError, "extra"):
                check_image.theia_files(dist, pins)
            (dist / "extra").unlink()
            (dist / "rpm/a.rpm").write_text("b")
            with self.assertRaisesRegex(ValueError, "a.rpm"):
                check_image.theia_files(dist, pins)
            (dist / "rpm/a.rpm").unlink()
            with self.assertRaisesRegex(ValueError, "a.rpm"):
                check_image.theia_files(dist, pins)
            with self.assertRaisesRegex(ValueError, "no Theia packages"):
                check_image.theia_files(dist / "none", pins)

    def test_settings(self):
        lock = {name: {"sha": name[0] * 40} for name in ("ivx-hmi", "theia", "artheia")}
        with patch.dict(os.environ, {"IVX_SSTATE_MIRRORS": "/a:/b", "DL_DIR": "/d"}, clear=True):
            emu = check_image.settings("emu", Path("/w"), Path("/t"), lock)
            pi4 = check_image.settings("pi4", Path("/w"), None, lock)
        self.assertIn('DL_DIR = "/d"\n', emu)
        self.assertIn('SSTATE_DIR = "/w/sstate-emu"\n', emu)
        self.assertIn('"file://.* file:///a/PATH file://.* file:///b/PATH file://.* https://', emu)
        self.assertIn('THEIA_DIST = "/t"\n', emu)
        self.assertIn("require conf/ivx-emu.inc\n", emu)
        self.assertNotIn("THEIA_DIST", pi4)
        # The lock's commits, not a recipe's own.
        for text in (emu, pi4):
            self.assertIn(f'SRCREV:pn-ivx-hmi = "{"i" * 40}"\n', text)
            self.assertIn(f'SRCREV:pn-ivx-nina-view = "{"i" * 40}"\n', text)
            self.assertIn(f'SRCREV:pn-theia-node = "{"t" * 40}"\n', text)
        self.assertNotIn("ivx-emu.inc", pi4)

    def build(self, tmp, during=None, unfit=(), development=False):
        """A build with a stand-in for BitBake; returns what it would leave beside the image."""
        work = Path(tmp)
        src, layers = work / "lock/src", work / "lock/agl-tree"
        lock, projects = {}, {}
        for base, name, pins in ((src, "meta-ivx", lock), (src, "meta-ivx-bsp", lock), (layers, "oe", projects)):
            path = base / name
            path.mkdir(parents=True)
            ws.git(path, "init", "-q")
            ws.git(path, "remote", "add", "origin", f"https://github.com/ivx-dev/{name}.git")
            (path / "recipe").write_text(name)
            ws.git(path, "add", ".")
            ws.git(path, "-c", "user.name=IVX", "-c", "user.email=test@example.invalid", "commit", "-qm", "test")
            pins[name] = dict(remote=ws.git(path, "remote", "get-url", "origin"), sha=ws.git(path, "rev-parse", "HEAD"))
        profile = dict(setup="s", machine="m", image="i", features=["f"], status="reference")
        out = work / "build-pi4"

        def bitbake(command, check):
            (out / "conf").mkdir()
            for name in ("local.conf", "bblayers.conf"):
                (out / "conf" / name).write_text(name)
            deploy = out / "tmp/deploy/images/m"
            deploy.mkdir(parents=True)
            (deploy / "i-1.manifest").write_text("package 1")
            if during:
                during(src)

        options = SimpleNamespace(recipe=None, sdk=False, development=development)
        real = sp.run
        with patch.dict(os.environ, {"IVX_BUILD_DIR": str(out)}), patch.object(
                check_image.product_check, "built", return_value=list(unfit)), patch.object(
                check_image.sp, "run", side_effect=lambda c, **k: bitbake(c, **k) if c[0] == "bash" else real(c, **k)):
            check_image.build(src, "pi4", options, profile, projects, layers, ws.verify, lock, "a" * 40)
        return ws.read_json(out / "tmp/deploy/images/m/i-1.sources.json"), lock

    def test_record_beside_the_image(self):
        with TemporaryDirectory() as tmp:
            record, lock = self.build(tmp)
        self.assertEqual(record["layers"], lock)
        self.assertEqual(record["ivx"], "a" * 40)
        self.assertEqual(record["manifest"]["name"], "i-1.manifest")

    def test_an_image_without_its_own_list_leaves_no_record(self):
        def image(name, at, latest):
            def during(src):
                deploy = src.parents[1] / "build-pi4/tmp/deploy/images/m"
                os.utime(deploy / "i-1.manifest", (100, 100))
                (deploy / name).write_text("image")
                os.utime(deploy / name, (at, at))
                (deploy / "i.manifest").symlink_to("i-1.manifest")
                (deploy / "i.wic").symlink_to(latest)
            return during
        with TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "half an image.*i-1.manifest.*i-2.wic"):
                self.build(tmp, image("i-2.wic", 200, "i-2.wic"))
            self.assertEqual(list(Path(tmp).rglob("*.sources.json")), [])
        # Its own image, written after the list; and the link of a kind that is no longer made.
        for name, at in ("i-1.wic", 200), ("i-0.wic", 50):
            with TemporaryDirectory() as tmp:
                record, _ = self.build(tmp, image(name, at, name))
            self.assertEqual(record["manifest"]["name"], "i-1.manifest")

    def test_development_material_needs_a_development_image(self):
        with TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "not an image for a car(.|\n)*a key"):
                self.build(tmp, unfit=["a key"])
            self.assertEqual(list(Path(tmp).rglob("*.sources.json")), [])
        with TemporaryDirectory() as tmp:
            record, _ = self.build(tmp, unfit=["a key"], development=True)
        self.assertEqual(record["development"], ["a key"])

    def test_layer_changed_during_the_build_leaves_no_record(self):
        with TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "changed or wrong revision"):
                self.build(tmp, lambda src: (src / "meta-ivx/recipe").write_text("edited"))
            self.assertEqual(list(Path(tmp).rglob("*.sources.json")), [])

    def test_changed_layer_is_refused(self):
        original = check_image.build

        def dirty(src, *rest):
            (src / "meta-ivx/untracked.bb").write_text("x")
            return original(src, *rest)
        with TemporaryDirectory() as tmp, patch.object(check_image, "build", dirty):
            with self.assertRaisesRegex(ValueError, "changed or wrong revision"):
                self.build(tmp)
            self.assertFalse((Path(tmp) / "build-pi4").exists())


if __name__ == "__main__":
    unittest.main()
