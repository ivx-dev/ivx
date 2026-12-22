"""The target's own checks, without a target: an artifact's machine (an x86-64 build is never installed on the
aarch64 board).

    python3 -m unittest discover -s integration/emu/tests
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import targets as T  # noqa: E402


def elf(machine, order="little"):
    head = bytearray(b"\x7fELF" + bytes([2, 1 if order == "little" else 2]) + bytes(12))
    head += machine.to_bytes(2, order)
    f = tempfile.NamedTemporaryFile(delete=False)
    f.write(bytes(head) + bytes(44))
    f.close()
    return f.name


class Machine(unittest.TestCase):
    def test_x86_64_and_aarch64(self):
        self.assertEqual(T.elf_machine(elf(0x3E)), "x86_64")
        self.assertEqual(T.elf_machine(elf(0xB7)), "aarch64")
        self.assertEqual(T.elf_machine(elf(0xB7, "big")), "aarch64")

    def test_control_not_a_program_is_none(self):
        f = tempfile.NamedTemporaryFile(delete=False)
        f.write(b"#!/bin/sh\necho hi\n")
        f.close()
        self.assertIsNone(T.elf_machine(f.name))
        self.assertIsNone(T.elf_machine("/nonexistent/aud-graph-check"))

    def test_an_unknown_machine_is_named(self):
        self.assertEqual(T.elf_machine(elf(0x1234)), "machine 0x1234")


if __name__ == "__main__":
    unittest.main()
