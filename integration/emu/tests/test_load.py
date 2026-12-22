"""The build machine's load and the sound cases (ivx-image, s-63459f43): at load 85-98 on 32 cores E03 failed 4 of 6
boots on an image that passes when the machine is quieter. So a sound case on the VM is not judged above a limit
(NOT_RUN, saying the load), and a FAIL is not kept when the load rose past it during the case. CONTROLs: a case
without sound, the board, and a load under the limit are judged as before; a PASS under load stays a PASS."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cases as C  # noqa: E402
import run  # noqa: E402


class Target:
    def __init__(self, kind="vm"):
        self.kind = kind

    def speaker_mark(self, rec=None):
        return 0


class Mod:
    TARGETS, NEEDS, SCREEN = {"vm", "board"}, [], False

    def __init__(self, sound=True, status=C.PASS):
        self.SOUND, self.status, self.ran = sound, status, False

    def run(self, ctx):
        self.ran = True
        return C.Outcome(self.status, "the case's own reason")


def judged(loads, mod, target=None, limit=64):
    """run_case with the machine's 1-minute load taken from loads, one per reading."""
    it = iter(loads)
    with tempfile.TemporaryDirectory() as d, \
            mock.patch.object(run.os, "getloadavg", lambda: (next(it), 0.0, 0.0)), \
            mock.patch.object(run, "evidence", lambda *a: None):
        outcome, _ = run.run_case(target or Target(), "E03", mod, 1, d, {}, {}, limit)
        return outcome


class LoadTest(unittest.TestCase):
    def test_a_sound_case_is_not_judged_above_the_limit(self):
        m = Mod()
        o = judged([90.0], m)
        self.assertEqual(o.status, C.NOT_RUN)
        self.assertIn("90.0", o.reason)
        self.assertFalse(m.ran)

    def test_a_fail_under_a_load_that_rose_is_not_kept(self):
        o = judged([30.0, 95.0], Mod(status=C.FAIL))
        self.assertEqual(o.status, C.NOT_RUN)
        self.assertIn("it had failed", o.reason)

    def test_control_a_pass_under_load_stays_a_pass(self):
        self.assertEqual(judged([30.0, 95.0], Mod(status=C.PASS)).status, C.PASS)

    def test_control_under_the_limit_it_is_judged(self):
        self.assertEqual(judged([40.0, 50.0], Mod(status=C.FAIL)).status, C.FAIL)

    def test_control_a_case_without_sound_is_judged(self):
        self.assertEqual(judged([90.0, 90.0], Mod(sound=False, status=C.FAIL)).status, C.FAIL)

    def test_control_the_board_is_judged(self):
        self.assertEqual(judged([90.0, 90.0], Mod(status=C.FAIL), Target("board")).status, C.FAIL)

    def test_the_limit_is_twice_the_cores_unless_set(self):
        self.assertEqual(run.max_load({}), 2.0 * os.cpu_count())
        self.assertEqual(run.max_load({"IVX_EMU_MAX_LOAD": "40"}), 40.0)


if __name__ == "__main__":
    unittest.main()
