import json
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
