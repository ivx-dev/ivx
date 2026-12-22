"""The generated IVX-API graph and descriptors match ivx-docs contract.lock."""
import unittest

from check_contract import manifest
from ivx_sitl.paths import CONTRACT, locate


class ContractLock(unittest.TestCase):
    def test_lock(self):
        generated = manifest(locate(CONTRACT)) + "\n"
        lock = locate("ivx_docs/architecture/interfaces/v0.2/contract.lock").read_text()
        self.assertEqual(generated, lock)


if __name__ == "__main__":
    unittest.main(verbosity=2)
