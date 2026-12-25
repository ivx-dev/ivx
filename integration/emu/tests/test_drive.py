"""The reckoning of a drive (ivxemu/drive.py). Every way here is invented and lies in the open sea."""
import os
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ivxemu import drive as d  # noqa: E402

LAT0, LON0 = 0.5, -20.0
DEG = 111194.92664                       # metres of a degree on the earth of the module


def gpx(points, first="2026-01-01T10:00:{:02d}Z"):
    """points: (metres east, metres north, seconds or None[, height])"""
    out = []
    for east, north, t, *ele in points:
        lat, lon = LAT0 + north / DEG, LON0 + east / DEG / 0.99996192
        inner = (f"<ele>{ele[0]}</ele>" if ele else "")
        if t is not None:
            inner += f"<time>2026-01-01T10:{int(t) // 60:02d}:{t % 60:06.3f}Z</time>"
        out.append(f'<trkpt lat="{lat:.9f}" lon="{lon:.9f}">{inner}</trkpt>')
    return f'<gpx xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>{"".join(out)}</trkseg></trk></gpx>'


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.at = pathlib.Path(self.dir.name)

    def file(self, text, name="a.gpx"):
        (self.at / name).write_text(text)
        return self.at / name

    def drive(self, points, plan="", **how):
        return d.Drive(d.read_gpx(self.file(gpx(points)), how.get("kmh", 50)), d.parse(plan, "s", self.at), **how)

    def east(self, s):
        return (s.values[d.LON] - LON0) * DEG * 0.99996192

    def north(self, s):
        return (s.values[d.LAT] - LAT0) * DEG

    def refused(self, what, make):
        with self.assertRaises(d.Refused) as e:
            make()
        self.assertIn(what, str(e.exception))


STRAIGHT = [(0, 0, 0), (1000, 0, 100)]                    # 10 m/s to the east


class Way(Case):
    def test_straight(self):
        s = self.drive(STRAIGHT).samples
        self.assertEqual(len(s), 101)
        self.assertEqual((s[0].values[d.SPEED], s[0].values[d.MOVING]), (0, False))
        for one in s[1:]:
            self.assertAlmostEqual(self.east(one), 10 * one.t, delta=0.05)
            self.assertAlmostEqual(one.values[d.SPEED], 36, delta=0.02)
            self.assertEqual((one.values[d.HEADING], one.values[d.MOVING], one.values[d.FIX]), (90, True, "TWO_D"))
        self.assertEqual(s[7].values[d.TIME], "2026-01-01T10:00:07.000Z")
        self.assertNotIn(d.ALT, s[0].values)
        self.assertLessEqual({p for one in s for p in one.values}, set(d.SIGNALS))

    def test_bend(self):
        s = self.drive([(0, 0, 0), (100, 0, 10), (100, 100, 30)]).samples
        self.assertEqual([x.values[d.HEADING] for x in s[9:12]], [90, 0, 0])
        self.assertAlmostEqual(s[9].values[d.SPEED], 36, delta=0.05)
        self.assertAlmostEqual(s[11].values[d.SPEED], 18, delta=0.05)

    def test_the_three_never_contradict(self):
        """Place, speed and heading: from the place before, by the heading and the speed, one is where the next says."""
        s = self.drive([(0, 0, 0), (300, 40, 20), (310, 400, 50), (-50, 420, 70)], hz=10).samples
        for a, b in zip(s, s[1:]):
            if a.values[d.HEADING] != b.values[d.HEADING]:
                continue
            there = d.moved((a.values[d.LAT], a.values[d.LON]), b.values[d.SPEED] / 3.6 / 10, b.values[d.HEADING])
            self.assertLess(d.distance_m(there, (b.values[d.LAT], b.values[d.LON])), 0.05)

    def test_without_times(self):
        s = self.drive([(0, 0, None), (990, 0, None)], kmh=72).samples
        self.assertEqual(len(s), 51)
        self.assertAlmostEqual(s[5].values[d.SPEED], 72, delta=0.02)
        self.assertEqual(s[1].values[d.TIME], "2026-01-01T00:00:01.000Z")

    def test_heights(self):
        s = self.drive([(0, 0, 0, 100), (1000, 0, 100, 200)]).samples
        self.assertEqual((s[50].values[d.ALT], s[50].values[d.FIX]), (150, "THREE_D"))

    def test_the_file_stands(self):
        """The same place twice, later: it stands, looks where it came, and goes on."""
        s = self.drive([(0, 0, 0), (100, 0, 10), (100, 0, 20), (100, 100, 30)]).samples
        self.assertEqual([x.values[d.MOVING] for x in s[10:22]], [True] + [False] * 10 + [True])
        self.assertEqual(s[15].values[d.HEADING], 90)

    def test_over_the_meridian(self):
        text = ('<gpx><trk><trkseg><trkpt lat="0" lon="179.999"/><trkpt lat="0" lon="-179.999"/></trkseg></trk></gpx>')
        s = d.Drive(d.read_gpx(self.file(text), 80)).samples
        self.assertLess(s[-1].m, 230)
        self.assertTrue(all(abs(x.values[d.LON]) > 179.9 and x.values[d.HEADING] == 90 for x in s))

    def test_kml_and_route(self):
        kml = '<kml><Placemark><LineString><coordinates>-20,0.5,0 -20,0.51,0</coordinates></LineString></Placemark></kml>'
        self.assertEqual(len(d.read_points(self.file(kml, "a.kml"))), 2)
        rte = '<gpx><wpt lat="1" lon="1"/><rte><rtept lat="0.5" lon="-20"/><rtept lat="0.51" lon="-20"/></rte></gpx>'
        self.assertEqual([p.lat for p in d.read_points(self.file(rte))], [0.5, 0.51])

    def test_begin_later(self):
        x = self.drive(STRAIGHT)
        self.assertEqual((x.first(t=12.5), x.first(m=300)), (13, 30))
        self.refused("over before", lambda: x.first(t=200))

    def test_files_refused(self):
        two = '<trkpt lat="0.5" lon="-20">{}</trkpt><trkpt lat="0.6" lon="-20">{}</trkpt>'
        for what, inner in (("two places", '<trkpt lat="0.5" lon="-20"/>'),
                            ("has no time", two.format("<time>2026-01-01T10:00:00Z</time>", "")),
                            ("not after the one", two.format("<time>2026-01-01T10:00:09Z</time>", "<time>2026-01-01T10:00:00Z</time>")),
                            ("not after the one", two.format(*["<time>2026-01-01T10:00:00Z</time>"] * 2)),
                            ("not on the earth", '<trkpt lat="95" lon="0"/>'), ("not on the earth", '<trkpt lat="nan" lon="0"/>'),
                            ("point 1 is not one", '<trkpt lat="x" lon="0"/>'), ("point 1 is not one", '<trkpt lon="0"/>')):
            with self.subTest(what):
                self.refused(what, lambda: d.read_gpx(self.file(f"<gpx><trk><trkseg>{inner}</trkseg></trk></gpx>")))
        self.refused("no XML", lambda: d.read_points(self.file("hello")))
        self.refused("DOCTYPE", lambda: d.read_points(self.file('<!DOCTYPE a [<!ENTITY b "c">]><gpx/>')))
        self.refused("two places", lambda: d.read_gpx(self.file("<gpx/>")))
        self.refused("No such file", lambda: d.read_points(self.at / "none"))

    def test_a_receivers_times(self):
        one = '<gpx><trk><trkpt lat="0" lon="0"><time>2026-01-01T10:00:00.5Z</time></trkpt>' \
              '<trkpt lat="0.001" lon="0"><time>2026-01-01T12:00:10+02:00</time></trkpt></trk></gpx>'
        self.assertEqual(d.read_gpx(self.file(one)).t[-1], 9.5)


class Faults(Case):
    def on(self, x, name):
        return [s.n for s in x.samples if name in s.events]

    def test_lost(self):
        x = self.drive(STRAIGHT, "at t=20 lost for=5 name=tunnel")
        self.assertEqual(self.on(x, "tunnel"), [20, 21, 22, 23, 24])
        v = x.samples[22].values
        self.assertEqual((v[d.FIX], v[d.LAT], v[d.LON], v[d.HEADING], v[d.TIME], v[d.ACCURACY]), ("NONE", *[None] * 5))
        self.assertEqual((v[d.SPEED], v[d.MOVING]), (36, True))
        self.assertAlmostEqual(self.east(x.samples[25]), 250, delta=0.05)       # it drove on

    def test_gone(self):
        x = self.drive(STRAIGHT, "at t=20 gone for=5")
        s = x.samples[22]
        self.assertEqual(set(s.values), {d.SPEED, d.MOVING})
        self.assertEqual(set(s.silent), {d.LAT, d.LON, d.HEADING, d.TIME, d.ACCURACY, d.FIX})
        self.assertEqual(x.samples[25].silent, ())

    def test_stale(self):
        x = self.drive(STRAIGHT, "at t=20 stale for=5")
        last, s = x.samples[19].values, x.samples[24].values
        self.assertEqual((s[d.LAT], s[d.LON], s[d.TIME], s[d.FIX]), (last[d.LAT], last[d.LON], last[d.TIME], "NONE"))
        self.assertEqual(s[d.SPEED], 36)

    def test_stand(self):
        x = self.drive(STRAIGHT, "at t=20 stand for=30 name=light")
        self.assertEqual(len(x.samples), 131)
        self.assertEqual([x.samples[n].values[d.MOVING] for n in (20, 21, 50, 51)], [True, False, False, True])
        self.assertAlmostEqual(self.east(x.samples[50]), 200, delta=0.05)
        self.assertEqual(x.samples[40].values[d.HEADING], 90)

    def test_creep(self):
        x = self.drive(STRAIGHT, "at m=300 creep for=20 kmh=4")
        self.assertEqual(x.marks, {"creep": 30})
        self.assertAlmostEqual(x.samples[40].values[d.SPEED], 4, delta=0.05)
        self.assertAlmostEqual(x.samples[51].values[d.SPEED], 36, delta=0.05)

    def test_jump(self):
        x = self.drive(STRAIGHT, "at t=20 jump metres=80 bearing=0 for=3")
        self.assertEqual([round(self.north(x.samples[n])) for n in (19, 20, 22, 23)], [0, 80, 80, 0])
        self.assertEqual(x.samples[21].values[d.SPEED], 36)                      # the wheels know nothing of it

    def test_scatter(self):
        x = self.drive(STRAIGHT, "scatter 6\nseed 3")
        off = [((self.east(s) - 10 * s.t) ** 2 + self.north(s) ** 2) ** 0.5 for s in x.samples]
        self.assertAlmostEqual((sum(o * o for o in off) / len(off)) ** 0.5, 6, delta=1.2)
        self.assertEqual({s.values[d.ACCURACY] for s in x.samples}, {6})
        self.assertEqual(x.samples[9].values[d.SPEED], 36)

    def test_leave(self):
        self.file(gpx([(400, 5, 0), (400, 505, 50)]), "b.gpx")
        x = self.drive(STRAIGHT, "at m=400 leave track=b.gpx name=off")
        self.assertEqual(x.marks["off"], 40)
        self.assertAlmostEqual(self.north(x.samples[-1]), 505, delta=1)
        self.assertAlmostEqual(self.east(x.samples[-1]), 400, delta=1)
        self.assertEqual(x.samples[50].values[d.HEADING], 0)
        self.assertAlmostEqual(x.samples[-1].m, 905, delta=1)
        gaps = [d.distance_m(*((s.values[d.LAT], s.values[d.LON]) for s in two)) for two in zip(x.samples, x.samples[1:])]
        self.assertLess(max(gaps), 11)                                          # it leaves, it does not jump

    def test_leave_without_heights(self):
        self.file(gpx([(400, 0, 0), (400, 500, 50)]), "b.gpx")
        x = self.drive([(0, 0, 0, 9), (1000, 0, 100, 9)], "at m=400 leave track=b.gpx")
        self.assertIn(d.ALT, x.samples[39].values)
        self.assertEqual(x.samples[41].silent, (d.ALT, d.HEIGHT_ACCURACY))

    def test_leave_elsewhere(self):
        self.file(gpx([(400, 90, 0), (400, 500, 50)]), "b.gpx")
        self.refused("begins 90 m from", lambda: self.drive(STRAIGHT, "at m=400 leave track=b.gpx"))

    def test_together(self):
        x = self.drive(STRAIGHT, "at t=20 stand for=10\nat t=22 lost for=3\nat t=22 jump metres=5 bearing=0 for=2")
        self.assertEqual(x.samples[23].events, ("stand", "lost", "jump"))
        self.refused("line 2: 'stale' begins while 'lost' of line 1", lambda: self.drive(STRAIGHT, "at t=20 lost for=10\nat t=22 stale for=3"))

    def test_never_reached(self):
        self.refused("line 1: the drive is over", lambda: self.drive(STRAIGHT, "at t=101 lost for=5"))


class Same(Case):
    PLAN = "scatter 4\nseed 9\nat t=20 lost for=5\nat t=30 stand for=5"

    def text(self, **how):
        return "\n".join(s.text() for s in self.drive(STRAIGHT, self.PLAN, **how).samples)

    def test_same(self):
        self.assertEqual(self.text(), self.text())
        self.assertNotEqual(self.text(), self.text(seed=10))

    def test_the_receivers_clock(self):
        s = self.drive(STRAIGHT, epoch=d.EPOCH).samples
        self.assertEqual(s[3].values[d.TIME], "2026-01-01T00:00:03.000Z")

    def test_the_text(self):
        x = self.drive(STRAIGHT, "at t=2 lost for=1\nat t=3 gone for=1")
        self.assertEqual(x.samples[1].text(), "n=1 t=1 m=10.0 on=- Latitude=0.5 Longitude=-19.9999101 Heading=90.0 "
                         "Timestamp=2026-01-01T10:00:01.000Z HorizontalAccuracy=3.0 GNSSReceiver.FixType=TWO_D Speed=36.0 IsMoving=true")
        self.assertIn(" on=lost Latitude=none Longitude=none", x.samples[2].text())
        self.assertIn(" on=gone Speed=36.0 IsMoving=true Latitude=silent", x.samples[3].text())


class Words(Case):
    def test_refused(self):
        for what, line in (("line 2: 'fly' is none of", "\nat t=1 fly for=2"), ("wants for=", "at t=1 lost"), ("wants kmh=", "at t=1 creep for=2"),
                           ("does not belong", "at t=1 lost for=2 metres=3"), ("said twice", "at t=1 lost for=2 for=3"), ("line 1: not 'at", "go"),
                           ("t=SECONDS or m=METRES", "at x=1 lost for=2"), ("is a number", "at t=nan lost for=2"), ("is a number", "at t=1 lost for=-2"),
                           ("given twice", "at t=1 lost for=2 name=a\nat t=9 lost for=2 name=a"), ("a name is", "at t=1 lost for=2 name=ended"),
                           ("'end' is said twice", "end parked\nend ready"), ("the car ends", "end flying"), ("whole number", "seed x"),
                           ("No such file", "at t=1 leave track=none.gpx")):
            with self.subTest(line):
                self.refused(what, lambda: d.parse(line, "s", self.at))

    def test_names(self):
        s = d.parse("at t=1 stand for=2 # a light\nat t=9 stand for=2\nat t=20 stand for=1 name=stand\nend ready", "s")
        self.assertEqual(([e.name for e in s.events], s.end), (["stand-2", "stand-3", "stand"], "ready"))


if __name__ == "__main__":
    unittest.main()
