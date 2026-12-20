"""Bazel-fetched component sources are exactly the commits in sources.lock.json."""
import json
import re
import unittest

from ivx_sitl.paths import locate

REPOS = {"ivx_docs": "ivx-docs", "ivx_experience": "ivx-experience", "artheia": "artheia"}
MODULES = {"pero_theia": "theia", "ivx_toolchain": "ivx-toolchain"}


class SourceLock(unittest.TestCase):
    def setUp(self):
        self.lock = json.loads(locate("_main/manifests/sources.lock.json").read_text())

    def test_locked_commits(self):
        for repo, key in REPOS.items():
            with self.subTest(repo=repo):
                fetched = locate(f"{repo}/LOCKED_SHA").read_text().strip()
                self.assertEqual(fetched, self.lock[key]["sha"])

    def test_module_pins(self):
        # Theia and the toolchain are Bazel modules; each git_override is a
        # second pin that must name the locked remote and commit.
        module = locate("_main/MODULE.bazel").read_text()
        overrides = re.findall(r"git_override\((.*?)\n\)", module, re.S)
        for name, key in MODULES.items():
            with self.subTest(module=name):
                found = [o for o in overrides if f'"{name}"' in o]
                self.assertEqual(len(found), 1, f"one git_override for {name}")
                fields = dict(re.findall(r'(\w+) = "([^"]*)"', found[0]))
                self.assertEqual(fields["commit"], self.lock[key]["sha"])
                self.assertEqual(fields["remote"], self.lock[key]["remote"])

if __name__ == "__main__":
    unittest.main(verbosity=2)
