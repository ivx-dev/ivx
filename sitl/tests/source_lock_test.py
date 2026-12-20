"""Bazel-fetched component sources are exactly the commits in sources.lock.json."""
import json
import unittest

from ivx_sitl.paths import locate

REPOS = {"ivx_docs": "ivx-docs", "ivx_experience": "ivx-experience", "artheia": "artheia", "theia": "theia"}


class SourceLock(unittest.TestCase):
    def test_locked_commits(self):
        lock = json.loads(locate("_main/manifests/sources.lock.json").read_text())
        for repo, key in REPOS.items():
            with self.subTest(repo=repo):
                fetched = locate(f"{repo}/LOCKED_SHA").read_text().strip()
                self.assertEqual(fetched, lock[key]["sha"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
