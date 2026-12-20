"""Run the pinned ivx-docs protocol tests against the Bazel-generated descriptors."""
import sys
import unittest

from ivx_sitl.contract import load

if __name__ == "__main__":
    api = load()
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(api.Protocol)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(0 if result.wasSuccessful() and result.testsRun == 17 else 1)
