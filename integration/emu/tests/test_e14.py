"""E14 without a VM: how it judges what a reader was told."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cases import e14_drive as E14  # noqa: E402
from ivxemu import drive as d  # noqa: E402


class Judge(unittest.TestCase):
    def setUp(self):
        self.samples = E14.the_drive().samples
        self.told = [dict(s.values) for s in self.samples]

    def test_all_came(self):
        twice = [u for u in self.told for _ in (0, 1)]                 # the stand-in repeats
        self.assertEqual(E14.arrived(self.samples, twice), ([], 0))
        self.assertGreater(len(self.samples), 80)
        self.assertLessEqual({"tunnel", "gone", "light", "stale"}, {e for s in self.samples for e in s.events})

    def test_one_is_missing(self):
        del self.told[7]
        self.assertEqual(E14.arrived(self.samples, self.told), ([7], 0))

    def test_in_two_halves(self):
        u = self.told[7]
        self.told[7:8] = [{d.LAT: u[d.LAT]}, {k: v for k, v in u.items() if k != d.LAT}]
        self.assertEqual(E14.arrived(self.samples, self.told), ([7], 2))

    def test_another_speed(self):
        self.told[7][d.SPEED] += 0.1
        self.assertEqual(E14.arrived(self.samples, self.told)[0], [7])


if __name__ == "__main__":
    unittest.main()
