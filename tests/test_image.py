import hashlib
import base64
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
    def setUp(self):
        # The machine's own mark (/etc/ivx/keyless) is not an input of these tests: a test about a keyless machine says so itself.
        keyless = patch.object(check_image, "KEYLESS", Path("/nonexistent"))
        keyless.start()
        known = patch.object(check_image, "FLEET_TRUST", Path("/nonexistent"))        # nor what it knows of fleets
        known.start()
        self.addCleanup(known.stop)
        self.addCleanup(keyless.stop)
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("IVX_KEYLESS", None)
        os.environ.pop("IVX_FLEET_TRUST", None)

    def test_emulator_sources_reach_no_other_profile(self):
        local = {"meta-ivx-emu", "meta-mender"}
        for name in ws.PROFILES:
            with self.subTest(profile=name):
                selected = ws.sources(ws.manifest(name)).keys()
                self.assertEqual(local & selected, local if name == "emu" else set())
        self.assertFalse({"radxa", "meta-qcom"} & ws.sources(ws.manifest("emu")).keys())

    def test_a_keyless_machine_builds_with_no_keys(self):
        files = {"a": {"path": "/x", "sha": "0", "settings": {"IVX_NINA_FILES": "x/y"}}}
        fine = {"a": {"path": "/x", "sha": "0", "settings": {"IVX_NINA_WAKE": "/w", "BB_NO_NETWORK": "1"}}}
        for env, private, refused in (({"IVX_KEYLESS": "1"}, fine, False), ({"IVX_KEYLESS": "1", "IVX_NINA_WAKE": "/w"}, {}, False), ({"IVX_NINA_PROVISION": "/k"}, files, False),
                                      ({"IVX_KEYLESS": "1", "IVX_NINA_PROVISION": "/not/there"}, {}, True), ({"IVX_KEYLESS": "1"}, files, True),
                                      ({"IVX_KEYLESS": "1"}, {"a": {"settings": {"IVX_NINA_PROVISION:pn-x": "/k"}}}, True)):
            with self.subTest(env=env, private=private), patch.dict(os.environ, env, clear=True), patch.object(check_image, "KEYLESS", Path("/nonexistent")):
                if refused:
                    with self.assertRaisesRegex(ValueError, "without keys"):
                        check_image.keyless(private)
                else:
                    check_image.keyless(private)

    def test_the_environment_cannot_unsay_the_machines_own_mark(self):
        with TemporaryDirectory() as tmp, patch.object(check_image, "KEYLESS", Path(tmp)):
            for value in ("", "0"):
                with self.subTest(value=value), patch.dict(os.environ, {"IVX_KEYLESS": value, "IVX_NINA_PROVISION": "/k"}, clear=True):
                    self.assertRaisesRegex(ValueError, "without keys", check_image.keyless, {})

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
            self.assertIn(f'IVX_PLATFORM_CONFIG = "{Path(check_image.__file__).resolve().parents[1]}/config/platforms"\n', text)
            self.assertIn(f'SRCREV:pn-ivx-hmi = "{"i" * 40}"\n', text)
            self.assertIn(f'SRCREV:pn-ivx-nina-view = "{"i" * 40}"\n', text)
            self.assertIn(f'SRCREV:pn-theia-node = "{"t" * 40}"\n', text)
        self.assertNotIn("ivx-emu.inc", pi4)

    def build(self, tmp, during=None, unfit=(), development=False, lab=False, called="i-1"):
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
            (deploy / f"{called}.manifest").write_text("package 1")
            if during:
                during(src)

        options = SimpleNamespace(recipe=None, sdk=False, development=development, lab=lab)
        real = sp.run
        with patch.dict(os.environ, {"IVX_BUILD_DIR": str(out)}), patch.object(
                check_image.product_check, "built", return_value=list(unfit)), patch.object(
                check_image.sp, "run", side_effect=lambda c, **k: bitbake(c, **k) if c[0] == "bash" else real(c, **k)):
            check_image.build(src, "pi4", options, profile, projects, layers, ws.verify, lock, "a" * 40)
        return ws.read_json(out / f"tmp/deploy/images/m/{called}.sources.json"), lock

    def test_private_plugins(self):
        """A plugin of a repository that is not public: clean, at its commit, and that on its main."""
        with TemporaryDirectory() as tmp:
            repo, file = Path(tmp) / "plugin", Path(tmp) / "private.json"
            repo.mkdir()
            git = lambda *a: ws.git(repo, "-c", "user.name=IVX", "-c", "user.email=test@example.invalid", *a)
            git("init", "-q")
            git("commit", "-q", "--allow-empty", "-m", "one")
            git("update-ref", "refs/remotes/origin/main", "HEAD")

            def build(name, lock_hmi="b" * 40):
                file.write_text(json.dumps({"thing": {"path": str(repo), "sha": sha, "recipes": ["thing-set"], "settings": {"A": "1"},
                                                      "install": "thing thing-set", "local_content": True}}))
                (Path(tmp) / name).mkdir()
                real = check_image.build

                def with_hmi(src, target, options, profile, projects, layers, verify, lock, workspace):
                    return real(src, target, options, profile, projects, layers, verify, {**lock, "ivx-hmi": {"sha": lock_hmi}}, workspace)
                with patch.dict(os.environ, {"IVX_PRIVATE_LAYERS": str(file)}), patch.object(check_image, "build", with_hmi):
                    record, _ = self.build(Path(tmp) / name)
                return record, (Path(tmp) / name / "build-pi4/ivx-local.conf").read_text(), (Path(tmp) / name / "build-pi4/ivx-bblayers.conf").read_text()

            sha = git("rev-parse", "HEAD")
            record, local, layers = build("good")
            self.assertTrue(record["trial"] and record["local_content"])
            self.assertIn(f'SRCREV_thing = "{sha}"\n', local)
            self.assertIn(f'SRCREV_own:pn-thing-set = "{sha}"\n', local)
            self.assertIn('A = "1"\n', local)
            self.assertIn('IMAGE_INSTALL:append = " thing thing-set"\n', local)
            self.assertIn(f'SRCREV_hmi = "{"b" * 40}"\n', local)
            self.assertIn(f"{repo}/yocto", layers)
            (repo / "edited").write_text("x")
            with self.assertRaisesRegex(ValueError, "or changed"):
                build("changed")
            (repo / "edited").unlink()
            old, sha = sha, "0" * 40
            with self.assertRaisesRegex(ValueError, "is not at"):
                build("elsewhere")
            git("commit", "-q", "--allow-empty", "-m", "a branch's commit")
            sha = git("rev-parse", "HEAD")
            with self.assertRaisesRegex(ValueError, "not on its main"):
                build("unlanded")

    def trust(self, folder, ca, release="r", spare="s"):
        """A folder of public files that stand for a CA and two release keys; returns what is known of them by their SHA-256."""
        (folder / "release").mkdir(parents=True)
        said = {}
        for name, kind, text in (("fleet-ca.crt", "CERTIFICATE", ca), ("release/release.pem", "PUBLIC KEY", release), ("release/spare.pem", "PUBLIC KEY", spare)):
            (folder / name).write_text(f"-----BEGIN {kind}-----\n{base64.b64encode(text.encode()).decode()}\n-----END {kind}-----\n")
            said[name] = hashlib.sha256(text.encode()).hexdigest()
        return {"a": {"path": "/x", "sha": "0", "settings": {"IVX_FLEET_TRUST_DIR": str(folder)}}}, said

    def test_a_testers_image_trusts_nothing_of_a_fleet(self):
        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            ours, known = self.trust(d / "ours", "our CA", "our key", "our spare")
            own, _ = self.trust(d / "own", "the tester's CA", "the tester's key", "the tester's spare")
            half, _ = self.trust(d / "half", "the tester's CA", "the tester's key", "our spare")
            fleets = " ".join(known.values())
            self.assertEqual(check_image.trusted(ours), known)
            self.assertEqual(check_image.trusted({}), {})
            for private, lab, fleet, refused in ((own, True, fleets, None), (ours, False, fleets, None), ({}, False, fleets, None), (own, False, "", None),
                                                 (own, False, fleets, "built with --lab"), (ours, True, fleets, "a fleet's own"), (half, True, fleets, "release/spare.pem is a fleet's own"),
                                                 (own, True, "", "does not know"), ({}, True, fleets, "no IVX_FLEET_TRUST_DIR"), (own, True, "abc", "not a SHA-256")):
                with self.subTest(private=private, lab=lab, fleet=fleet), patch.dict(os.environ, {"IVX_FLEET_TRUST": fleet}):
                    if refused:
                        self.assertRaisesRegex(ValueError, refused, check_image.whose, check_image.trusted(private), lab)
                    else:
                        check_image.whose(check_image.trusted(private), lab)
            (d / "known").write_text(fleets + "\n")
            with patch.object(check_image, "FLEET_TRUST", d / "known"), patch.dict(os.environ, {"IVX_FLEET_TRUST": ""}):    # the environment cannot unsay it
                self.assertRaisesRegex(ValueError, "a fleet's own", check_image.whose, check_image.trusted(ours), True)
            self.assertRaisesRegex(ValueError, "named twice", check_image.trusted, {"a": own["a"], "b": ours["a"]})
            (d / "own/fleet-ca.crt").write_text("nothing")
            self.assertRaisesRegex(ValueError, "not one certificate", check_image.trusted, own)

    def test_a_testers_image_says_so_in_its_name(self):
        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            repo = d / "plugin"
            repo.mkdir()
            ws.git(repo, "init", "-q")
            ws.git(repo, "-c", "user.name=IVX", "-c", "user.email=test@example.invalid", "commit", "-q", "--allow-empty", "-m", "one")
            ws.git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
            own, said = self.trust(d / "own", "the tester's CA")
            _, known = self.trust(d / "ours", "our CA", "our key", "our spare")
            own["a"] |= {"path": str(repo), "sha": ws.git(repo, "rev-parse", "HEAD"), "install": ""}
            (d / "private.json").write_text(json.dumps(own))
            real = check_image.build

            def with_hmi(src, target, options, profile, projects, layers, verify, lock, workspace):
                return real(src, target, options, profile, projects, layers, verify, {**lock, "ivx-hmi": {"sha": "b" * 40}}, workspace)

            def build(at, **more):
                (d / at).mkdir()
                with patch.dict(os.environ, {"IVX_PRIVATE_LAYERS": str(d / "private.json"), "IVX_FLEET_TRUST": " ".join(known.values())}), patch.object(check_image, "build", with_hmi):
                    return self.build(d / at, **more)[0]
            record = build("lab", lab=True, called="i-lab-1")
            self.assertEqual((record["lab"], record["fleet_ca"]), (True, said["fleet-ca.crt"]))
            self.assertIn('IMAGE_VERSION_SUFFIX:prepend = "-lab"\n', (d / "lab/build-pi4/ivx-local.conf").read_text())
            self.assertRaisesRegex(ValueError, "does not say", build, "unsaid", lab=True, called="i-1")
            self.assertFalse(list((d / "unsaid").rglob("*.sources.json")))
            self.assertRaisesRegex(ValueError, "built with --lab", build, "foreign")
        with TemporaryDirectory() as tmp, self.assertRaisesRegex(ValueError, "is not one"):
            self.build(tmp, called="i-lab-1")
        with TemporaryDirectory() as tmp:
            record, _ = self.build(tmp)
            self.assertEqual((record["lab"], record["fleet_ca"]), (False, None))
            self.assertNotIn("-lab", (Path(tmp) / "build-pi4/ivx-local.conf").read_text())

    def test_a_board_on_the_bench(self):
        """IVX_BENCH=1: the emulator's layer, Theia and the update client on a board; not on any other build of it."""
        with patch.dict(os.environ, {"IVX_BENCH": "1"}, clear=True):
            text = check_image.settings("pi4", Path("/w"), Path("/t"), {})
            self.assertLessEqual({"meta-ivx-emu", "meta-mender"}, ws.sources(ws.manifest("pi4")).keys())
        self.assertIn("require conf/ivx-pi4.inc\n", text)
        self.assertIn('BB_HASHSERVE_UPSTREAM = ""\n', text)
        self.assertNotIn("automotivelinux", text)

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
