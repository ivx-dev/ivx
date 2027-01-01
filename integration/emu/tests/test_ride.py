"""How a car rides a route (ivxemu/ride.py). Every way here is invented and lies in the open sea."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ivxemu import drive as d  # noqa: E402
from ivxemu import ride  # noqa: E402

LAT0, LON0 = 0.5, -20.0
M = 1 / 111320.0


def east(n, step=100.0, ele=None):
    return [d.Point(LAT0, LON0 + i * step * M, None if ele is None else ele(i)) for i in range(n)]


def corner():                                      # 500 m east, then 500 m north
    return east(6) + [d.Point(LAT0 + j * 100 / 110540.0, LON0 + 500 * M) for j in range(1, 6)]


def kmh(v):
    return [x * 3.6 for x in v]


class TheRide(unittest.TestCase):
    def test_a_straight_at_top_speed_from_standing_to_standing(self):
        tp, v, s = ride.timed(east(11), ride.Car(kmh=50))
        self.assertAlmostEqual(max(kmh(v)), 50, delta=0.5)
        self.assertEqual((v[0], v[-1]), (0.0, 0.0))
        self.assertTrue(all(b.time > a.time for a, b in zip(tp, tp[1:])))
        self.assertAlmostEqual(s[-1], 1000, delta=10)

    def test_no_faster_than_it_accelerates_or_brakes(self):
        car = ride.Car(kmh=90)
        _, v, s = ride.timed(east(11), car)
        for i in range(1, len(v)):
            ds = s[i] - s[i - 1]
            self.assertLessEqual(v[i] ** 2 - v[i - 1] ** 2, 2 * car.accel * ds + 1e-6)
            self.assertLessEqual(v[i - 1] ** 2 - v[i] ** 2, 2 * car.brake * ds + 1e-6)

    def test_a_corner_is_driven_slower(self):       # control: the straight keeps 50 there
        _, v, s = ride.timed(corner(), ride.Car(kmh=50))
        at = min(range(len(s)), key=lambda i: abs(s[i] - 500))
        self.assertLess(kmh(v)[at], 25)
        _, v2, s2 = ride.timed(east(11), ride.Car(kmh=50))
        self.assertGreater(kmh(v2)[at], 45)

    def test_uphill_gathers_speed_slower(self):
        _, flat, s = ride.timed(east(11), ride.Car(kmh=90))
        _, hill, _ = ride.timed(east(11, ele=lambda i: 8.0 * i), ride.Car(kmh=90))
        reach = lambda v: next(s[i] for i in range(len(v)) if v[i] * 3.6 >= 80)  # noqa: E731
        self.assertGreater(reach(hill), reach(flat) * 1.5)


class FromWhereTheCarIs(unittest.TestCase):
    route = east(11)                                 # 1 km east

    def test_on_the_route_it_rides_on_from_there(self):
        way, (how, _) = ride.from_here(self.route, (LAT0, LON0 + 400 * M))
        self.assertEqual(how, "on")
        self.assertAlmostEqual(way[0].lon, LON0 + 400 * M, delta=3 * M)
        self.assertAlmostEqual(way[-1].lon, self.route[-1].lon, delta=1 * M)

    def test_at_the_end_it_rides_the_way_back(self):  # the owner's case: played again at the destination
        way, (how, _) = ride.from_here(self.route, (self.route[-1].lat, self.route[-1].lon))
        self.assertEqual(how, "back")
        self.assertAlmostEqual(way[0].lon, self.route[-1].lon, delta=3 * M)
        self.assertAlmostEqual(way[-1].lon, LON0, delta=1 * M)

    def test_far_from_it_the_route_as_it_is(self):
        way, (how, m) = ride.from_here(self.route, (LAT0 + 0.02, LON0))
        self.assertEqual((how, way), ("far", self.route))
        self.assertGreater(m, 2000)

    def test_no_place_known_the_route_as_it_is(self):
        for here in (None, (None, None)):
            self.assertEqual(ride.from_here(self.route, here), (self.route, ("start", 0.0)))


if __name__ == "__main__":
    unittest.main()
