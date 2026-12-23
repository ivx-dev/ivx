"""MODULE.bazel names the lock's commits. //sitl:source_lock_test says the same, but only scripts/ci sitl runs it."""
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parent.parent


class ModulePins(unittest.TestCase):
    def test_module_pins(self):
        lock = json.loads((ROOT / "manifests/sources.lock.json").read_text())
        module = (ROOT / "MODULE.bazel").read_text()
        for name, key in {"pero_theia": "theia", "ivx_toolchain": "ivx-toolchain"}.items():
            with self.subTest(module=name):
                found = re.findall(rf'module_name = "{name}",\n    commit = "([0-9a-f]+)"', module)
                self.assertEqual(found, [lock[key]["sha"]])


if __name__ == "__main__":
    unittest.main()
