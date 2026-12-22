"""The rig's own logic, without a VM: a result over boots, the exit code, unit families, the case outcome.

    python3 -m unittest discover -s integration/emu/tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cases import BLOCKED, FAIL, NOT_RUN, PASS, Outcome, check  # noqa: E402
from cases.units import family  # noqa: E402
from results import aggregate, exit_code  # noqa: E402


class Aggregate(unittest.TestCase):
    def test_three_passes_are_a_pass(self):
        self.assertEqual(aggregate([(PASS, "")] * 3, 3)[0], PASS)

    def test_control_two_boots_are_not_a_pass_of_three(self):
        status, reason, _ = aggregate([(PASS, "")] * 2, 3)
        self.assertEqual(status, NOT_RUN)
        self.assertIn("2 of 3", reason)

    def test_one_failing_boot_fails_with_counts(self):
        status, reason, counts = aggregate([(PASS, ""), (FAIL, "x"), (PASS, "")], 3)
        self.assertEqual(status, FAIL)
        self.assertEqual(counts, {PASS: 2, FAIL: 1})
        self.assertIn("boot 2: x", reason)

    def test_blocked_only_when_every_boot_is(self):
        self.assertEqual(aggregate([(BLOCKED, "absent")] * 3, 3)[:2], (BLOCKED, "absent"))
        self.assertEqual(aggregate([(BLOCKED, "a"), (PASS, ""), (PASS, "")], 3)[0], FAIL)

    def test_not_run_is_never_a_pass(self):
        self.assertEqual(aggregate([(PASS, ""), (NOT_RUN, "no ssh"), (PASS, "")], 3)[0], NOT_RUN)
        self.assertEqual(aggregate([], 3)[0], NOT_RUN)

    def test_exit_code(self):
        self.assertEqual(exit_code([PASS, BLOCKED]), 0)
        self.assertEqual(exit_code([PASS, NOT_RUN]), 1)
        self.assertEqual(exit_code([FAIL]), 1)
        self.assertEqual(exit_code([]), 1)


class Units(unittest.TestCase):
    # As read on agl-ivi-demo-qt-ivx-emu-20261222152314.
    units = {"wireplumber@audio.service": ("loaded", "active", "running"),
             "wireplumber@policy.service": ("loaded", "active", "running")}
    files = {"wireplumber.service": "masked", "wireplumber@.service": "indirect"}

    def test_masked_unit_and_template_file_are_not_the_family(self):
        self.assertEqual(family(self.units, self.files, "wireplumber*.service"),
                         ["wireplumber@audio.service", "wireplumber@policy.service"])

    def test_control_an_unmasked_plain_unit_is(self):
        files = dict(self.files, **{"wireplumber.service": "disabled"})
        self.assertIn("wireplumber.service", family(self.units, files, "wireplumber*.service"))

    def test_not_found_is_an_empty_family(self):
        self.assertEqual(family(self.units, self.files, "agl-compositor*.service"), [])


class Outcomes(unittest.TestCase):
    def test_one_failed_check_fails(self):
        o = Outcome.of([check("a", True), check("b", False, "why")])
        self.assertEqual((o.status, o.reason), (FAIL, "b: why"))

    def test_blocked_wins_over_checks(self):
        self.assertEqual(Outcome.of([check("in image", False)], blocked="absent").status, BLOCKED)


if __name__ == "__main__":
    unittest.main()
