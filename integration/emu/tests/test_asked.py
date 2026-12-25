"""E15 to E17 without a VM: what was asked after a press, and the bound."""
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cases import asked, load, places  # noqa: E402


class Asked(unittest.TestCase):
    def car(self, answers):
        """A car that is asked for answers (a list of messages) at each press."""
        car = asked.Car.__new__(asked.Car)
        car.asked = [{"before": 1}]
        target = types.SimpleNamespace(press=lambda *a: car.asked.extend(answers))
        car.ctx = types.SimpleNamespace(target=target, rec=None)
        return car

    def setUp(self):
        self.kept = places.where, places.image_of
        places.where, places.image_of = lambda image, key: (1, 1), lambda t: "x"

    def tearDown(self):
        places.where, places.image_of = self.kept

    def test_only_what_came_after_the_press(self):
        self.assertEqual(self.car([{"a": 1}, {"a": 2, "b": 3}]).after("k", 0), ({"a": 2, "b": 3}, 2))

    def test_nothing_came(self):
        self.assertEqual(self.car([]).after("k", 0), ({}, 0))

    def test_an_empty_message_counts(self):
        self.assertEqual(self.car([{}]).after("k", 0), ({}, 1))

    def inside(self, peak):
        p = asked.Process.__new__(asked.Process)
        p.path, p.bound = "x", 64 << 20
        p.ssh = lambda command: peak
        return p.inside()["pass"]

    def test_the_bound(self):
        self.assertTrue(self.inside("31176"))
        self.assertFalse(self.inside("65536"))
        self.assertFalse(self.inside(""))          # the process is gone: no pass


class Places(unittest.TestCase):
    def test_every_place_is_kept(self):
        for case in ("E15", "E16"):
            m = load(case)
            for key in [v for v in vars(m).values() if isinstance(v, str) and v.split(".")[0] in ("home", "climate", "cabin")]:
                self.assertIsNotNone(places.where("any-image", key), key)


if __name__ == "__main__":
    unittest.main()
