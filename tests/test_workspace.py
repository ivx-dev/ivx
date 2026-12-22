import json
import subprocess as sp
import shutil
import unittest
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import fastjsonschema
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import workspace as ws


class Workspace(unittest.TestCase):
    def test_bad_pins(self):
        for bad in ["main", "0123456", "0" * 40, "a" * 39 + "g"]:
            with self.subTest(bad=bad), TemporaryDirectory() as directory:
                dest = Path(directory)
                (dest / "ci.yaml").write_bytes((ws.MANIFESTS / "ci.yaml").read_bytes())
                lock = ws.read_json(ws.MANIFESTS / "sources.lock.json")
                lock["ivx-docs"]["sha"] = bad
                (dest / "sources.lock.json").write_text(json.dumps(lock))
                with patch.object(ws, "MANIFESTS", dest):
                    with self.assertRaises((ValueError, fastjsonschema.JsonSchemaException)):
                        ws.manifest("ci")

    def test_l8_moved_to_hmi(self):
        # ivx-experience is no longer a source: a lock that still names it is refused.
        with TemporaryDirectory() as directory:
            dest = Path(directory)
            (dest / "ci.yaml").write_bytes((ws.MANIFESTS / "ci.yaml").read_bytes())
            lock = ws.read_json(ws.MANIFESTS / "sources.lock.json")
            lock["ivx-experience"] = {"remote": "https://github.com/ivx-dev/ivx-experience.git",
                                      "sha": "881b437029137744d69e8705d6d8e1880665cd3f",
                                      "role": "policy"}
            (dest / "sources.lock.json").write_text(json.dumps(lock))
            with patch.object(ws, "MANIFESTS", dest):
                with self.assertRaises(fastjsonschema.JsonSchemaException):
                    ws.manifest("ci")

    def test_hmi_pin_without_l8(self):
        # An ivx-hmi tree from before the move fails the preflight; one file missing is enough.
        with TemporaryDirectory() as tmp:
            hmi = Path(tmp)
            with self.assertRaisesRegex(ValueError, "predates ivx-m0-close step 1"):
                ws.verify_l8(hmi)
            for name in ws.L8:
                (hmi / name).parent.mkdir(parents=True, exist_ok=True)
                (hmi / name).write_text("")
            ws.verify_l8(hmi)
            (hmi / ws.L8[-1]).unlink()
            with self.assertRaisesRegex(ValueError, "replay.py"):
                ws.verify_l8(hmi)

    def test_locked_hmi_has_l8(self):
        # The locked ivx-hmi commit itself carries L8: checked in the bootstrapped
        # checkout, by commit, so a stale pin fails here and not only at preflight.
        lock = ws.read_json(ws.MANIFESTS / "sources.lock.json")
        hmi = ws.WORK / ws.digest(ws.MANIFESTS / "sources.lock.json") / "src/ivx-hmi"
        if not (hmi / ".git").is_dir():
            self.skipTest("no bootstrapped ivx-hmi checkout")
        for name in ws.L8:
            with self.subTest(name=name):
                sp.run(["git", "-C", str(hmi), "cat-file", "-e", f"{lock['ivx-hmi']['sha']}:{name}"],
                       check=True)

    def test_duplicate_keys(self):
        with self.assertRaises(ValueError):
            yaml.load("target: pi4\ntarget: q6a", Loader=ws.Loader)
        with self.assertRaises(ValueError):
            json.loads('{"sha":"abc","sha":"def"}', object_pairs_hook=ws.unique)

    def test_changed_checkout_is_preserved(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            ws.git(path, "init", "-q")
            ws.git(path, "remote", "add", "origin", "https://github.com/ivx-dev/ivx.git")
            ws.git(path, "-c", "user.name=IVX", "-c", "user.email=test@example.invalid",
                   "commit", "-qm", "test", "--allow-empty")
            lock = dict(remote=ws.git(path, "remote", "get-url", "origin"),
                        sha=ws.git(path, "rev-parse", "HEAD"))
            ws.verify(path, lock)
            (path / "local").write_text("keep")
            with self.assertRaises(ValueError):
                ws.fetch(path, lock)
            self.assertEqual((path / "local").read_text(), "keep")

    def test_profile_parity(self):
        self.assertEqual(ws.sources(ws.manifest("dev")), ws.sources(ws.manifest("ci")))

    def test_image_plan_bootstraps_each_target_before_preflight(self):
        with TemporaryDirectory() as tmp:
            scripts = Path(tmp) / "scripts"
            scripts.mkdir()
            shutil.copy(ws.ROOT / "scripts/ci", scripts)
            for name in ("bootstrap", "build-image"):
                command = scripts / name
                command.write_text('#!/bin/sh\necho "${0##*/} $*"\n')
                command.chmod(0o755)
            calls = sp.check_output([scripts / "ci", "image-plan"], text=True).splitlines()
            self.assertEqual(calls, ["bootstrap pi4", "build-image pi4",
                                     "bootstrap q6a", "build-image q6a", "bootstrap emu", "build-image emu"])

    def test_workflow_pins_in_both_extensions(self):
        with TemporaryDirectory() as tmp:
            owner = Path(tmp)
            directory = owner / ".github/workflows"
            directory.mkdir(parents=True)
            pin = "a" * 40
            workflow = "jobs:\n  test:\n    uses: ivx-dev/.github/.github/workflows/host.yml@"
            (directory / "host.yml").write_text(workflow + pin)
            ws.verify_callers(owner, pin)
            (directory / "other.yaml").write_text(workflow + "main # " + workflow.split()[-1] + pin)
            with self.assertRaisesRegex(ValueError, "lock mismatch"):
                ws.verify_callers(owner, pin)

    def test_failed_preflight_preserves_previous_run(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws.git(root, "init", "-q")
            ws.git(root, "-c", "user.name=IVX", "-c", "user.email=test@example.invalid",
                   "commit", "-qm", "test", "--allow-empty")
            with ws.host_record(root, "ci") as (first, original):
                first.update(result="PASS", trace_sha256="fixture")
                first["checks"]["preflight"] = "PASS"
                (original / "traces.jsonl").write_text("fixture")
            with self.assertRaisesRegex(ValueError, "bad checkout"):
                with ws.host_record(root, "ci"):
                    raise ValueError("bad checkout")
            latest = ws.read_json(root / "reports/host.json")
            self.assertEqual(latest["workspace"], ws.git(root, "rev-parse", "HEAD"))
            self.assertEqual(latest["checks"]["preflight"], "FAIL")
            self.assertEqual(latest["result"], "FAIL")
            self.assertFalse((root / "reports/traces.jsonl").exists())
            self.assertEqual(ws.read_json(original / "host.json"), first)
            self.assertEqual((original / "traces.jsonl").read_text(), "fixture")

    def test_integration_inputs(self):
        import check_host
        root = ws.ROOT
        data = check_host.integration_inputs(root)
        self.assertEqual(len(data["scenarios"]), 8)

        def broken(change):
            with TemporaryDirectory() as tmp:
                copy = Path(tmp)
                shutil.copytree(root / "integration", copy / "integration")
                shutil.copytree(root / "schemas", copy / "schemas")
                change(copy / "integration")
                with self.assertRaises((ValueError, fastjsonschema.JsonSchemaException)):
                    check_host.integration_inputs(copy)

        def edit(name, fn):
            def change(directory):
                path = directory / name
                value = json.loads(path.read_text())
                fn(value)
                path.write_text(json.dumps(value))
            return change

        broken(edit("fixtures/host.json", lambda v: v.update(first_request=0)))
        broken(edit("fixtures/host.json", lambda v: v.update(extra=1)))
        broken(edit("scenarios/m0.json", lambda v: v.pop("08-service-restart")))
        broken(edit("scenarios/m0.json", lambda v: v["01-held-gesture"].append(["teleport"])))
        broken(edit("scenarios/m0.json", lambda v: v["01-held-gesture"].append(["turn", "11"])))
        broken(edit("scenarios/m0.json", lambda v: v["05-ack-only"].append(["advance", -1])))
        broken(edit("scenarios/m0.json", lambda v: v["02-nina-loss"].insert(0, ["offer", "cloud", 42])))
        broken(edit("scenarios/m0.json", lambda v: v.update({"09-extra": [["ack"]]})))
        broken(edit("expected/m0.json", lambda v: v["03-call"].pop()))
        broken(lambda d: (d / "scenarios/m0.json").write_text('{"01-held-gesture": [], "01-held-gesture": []}'))
