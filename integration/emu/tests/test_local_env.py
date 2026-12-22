"""Machine places come from the environment or the ignored local.env, never from the code (ivx-dev/ivx is public).
CONTROLs: the environment wins over the file; with neither, a VM run refuses in words."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import run  # noqa: E402
import targets as T  # noqa: E402


class LocalEnv(unittest.TestCase):
    def test_the_file_then_the_environment(self):
        with tempfile.NamedTemporaryFile("w", suffix=".env", delete=False) as fh:
            fh.write("# a comment\n\nIVX_DEPLOY=/from/file\nIVX_EMU = /emu/file\n")
        try:
            with mock.patch.dict(os.environ, {"IVX_EMU": "/emu/env"}, clear=False):
                got = run.local_env(fh.name)
            self.assertEqual(got["IVX_DEPLOY"], "/from/file")
            self.assertEqual(got["IVX_EMU"], "/emu/env")
        finally:
            os.unlink(fh.name)

    def test_unset_places_refuse_in_words(self):
        with self.assertRaises(T.NotRunnable) as e:
            T.resolve_image("any", None)
        self.assertIn("IVX_DEPLOY", str(e.exception))
        with self.assertRaises(T.NotRunnable) as e:
            T.VmTarget({"name": "x"}, "/tmp", None)
        self.assertIn("IVX_EMU", str(e.exception))
        self.assertIn("IVX_ARTIFACTS", run.find_artifact("aud-graph-check", {}, None)["missing"])

    def test_no_machine_place_in_the_code(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for f in ("run.py", "targets.py", "README.md"):
            text = open(os.path.join(here, f), encoding="utf-8").read()
            for bad in ("/bigdata", "/home/", "192.168."):
                self.assertNotIn(bad, text, f"{bad} in {f}")


if __name__ == "__main__":
    unittest.main()
