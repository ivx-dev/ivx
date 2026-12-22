"""Run the pinned ivx-docs protocol tests (profile v0.2: the seventeen carried
traces and one regression test per ruling) against the Bazel-generated contract."""
import sys
import unittest

from ivx_sitl.contract import load

if __name__ == "__main__":
    api = load()
    loader = unittest.defaultTestLoader
    suite = unittest.TestSuite([loader.loadTestsFromTestCase(api.Protocol),
                                loader.loadTestsFromTestCase(api.Rulings)])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(0 if result.wasSuccessful() and result.testsRun == 31 else 1)
