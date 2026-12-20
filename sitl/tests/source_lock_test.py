"""Bazel-fetched component sources are exactly the commits in sources.lock.json."""
import json
import re
import unittest

from ivx_sitl.paths import locate

REPOS = {"ivx_docs": "ivx-docs", "ivx_experience": "ivx-experience", "artheia": "artheia"}


class SourceLock(unittest.TestCase):
    def setUp(self):
        self.lock = json.loads(locate("_main/manifests/sources.lock.json").read_text())

    def test_locked_commits(self):
        for repo, key in REPOS.items():
            with self.subTest(repo=repo):
                fetched = locate(f"{repo}/LOCKED_SHA").read_text().strip()
                self.assertEqual(fetched, self.lock[key]["sha"])

    def test_theia_module_pin(self):
        # Theia is a Bazel module (pero_theia); its git_override is a second pin
        # that must name the locked remote and commit.
        module = locate("_main/MODULE.bazel").read_text()
        overrides = re.findall(r"git_override\((.*?)\n\)", module, re.S)
        theia = [o for o in overrides if '"pero_theia"' in o]
        self.assertEqual(len(theia), 1, "one git_override for pero_theia")
        fields = dict(re.findall(r'(\w+) = "([^"]*)"', theia[0]))
        self.assertEqual(fields["commit"], self.lock["theia"]["sha"])
        self.assertEqual(fields["remote"], self.lock["theia"]["remote"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
