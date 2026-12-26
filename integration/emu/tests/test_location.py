"""The Location page's parts: the maps' files, the way as a drive, the drive with a car of its own, the guest's Navigation told of a
place; and, where PySide6 is, the page itself. The places are in the open sea, and the maps' files are made here."""
import gzip
import json
import os
import pathlib
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

EMU = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(EMU))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ivxemu import drive as d, journey, maps  # noqa: E402
from ivxemu.maps import Place  # noqa: E402

try:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from ivxemu import location, mapview
    from ivxemu.panel import icon
except ImportError:
    location = None

A, B, C = (0.0, -20.0), (0.0, -19.99), (0.01, -19.99)          # 1.1 km to the east, then as far to the north
HARBOUR = Place("Harbour Street", "Sea Town", *C)


def until(true, seconds=5):
    end = time.monotonic() + seconds
    while not true():
        if time.monotonic() > end:
            return False
        time.sleep(0.005)
    return True


def varint(n):
    out = b""
    while n > 127:
        out, n = out + bytes([n & 127 | 128]), n >> 7
    return out + bytes([n])


def pmtiles(path, tiles):
    """{(z, x, y): bytes} as a file with one leaf below its root."""
    entries, data = [], b""
    for number, content in sorted((maps.Pmtiles.number(*k), v) for k, v in tiles.items()):
        packed = gzip.compress(content)
        entries.append((number, 1, len(packed), len(data)))
        data += packed

    def directory(rows):
        numbers = [r[0] for r in rows]
        flat = [len(rows), *(b - a for a, b in zip([0, *numbers], numbers)), *(r[1] for r in rows), *(r[2] for r in rows), *(r[3] + 1 for r in rows)]
        return gzip.compress(b"".join(map(varint, flat)))
    leaf = directory(entries)
    root = directory([(entries[0][0], 0, len(leaf), 0)])
    at = 127
    head = b"PMTiles\3" + struct.pack("<11Q", at, len(root), 0, 0, at + len(root), len(leaf), at + len(root) + len(leaf), len(data), 1, 1, 1)
    head += bytes([1, 2, 2, 1, 0, 14]) + bytes(25)
    pathlib.Path(path).write_bytes(head + root + leaf + data)


def names(path):
    db = sqlite3.connect(path)
    db.executescript("""create table p(id integer primary key, name text, kind int, class int, lat int, lon int, town int, cell int);
        create table kind(id integer primary key, label text);
        create virtual table names using fts5(name, content='', detail=none, columnsize=0, prefix='2 3', tokenize="unicode61 remove_diacritics 2");
        insert into kind values (1, 'Harbour');""")
    for i, (name, kind, cls, lat, lon, town) in enumerate((("Șeatown", 0, 1, 0, -2000000, 0), ("Harbour Street", 0, 6, 1000, -1999000, 1),
                                                           ("Harbour Street", 0, 6, 1001, -1999000, 1), ("Harbour Street", 0, 6, 900000, -1999000, 0),
                                                           ("Old Harbour", 1, 5, 0, -2000100, 1)), 1):
        db.execute("insert into p values (?,?,?,?,?,?,?,0)", (i, name, kind, cls, lat, lon, town))
        db.execute("insert into names(rowid, name) values (?,?)", (i, name + (" Șeatown" if town else "")))
    db.commit()
    db.close()


class World(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = pathlib.Path(tmp.name)

    def disk(self):
        """A disk as the navigation's is, but small, and the Maps of it."""
        if not (shutil.which("mke2fs", path=os.environ["PATH"] + ":/sbin") and shutil.which("debugfs", path=os.environ["PATH"] + ":/sbin")):
            self.skipTest("e2fsprogs is not here")
        tree = self.tmp / "tree"
        (tree / "sea/valhalla").mkdir(parents=True)
        (tree / "current").symlink_to("sea")
        (tree / "sea/version").write_text("sea 2026-12-24\n")
        names(tree / "sea/search.sqlite")
        pmtiles(tree / "sea/tiles.pmtiles", {(0, 0, 0): b"all", (3, 3, 4): b"some", (14, 7281, 8191): b"one"})
        (tree / "sea/valhalla/valhalla.json").write_text('{"mjolnir": {"tile_dir": "/elsewhere", "tile_url": "https://elsewhere"}}')
        (tree / "sea/valhalla/valhalla_tiles.tar").write_bytes(b"tar")
        image = self.tmp / "maps.img"
        subprocess.run(["mke2fs", "-q", "-t", "ext4", "-L", "ivx-maps", "-d", str(tree), str(image), "8M"], check=True, capture_output=True,
                       env={**os.environ, "PATH": os.environ["PATH"] + ":/sbin"})
        return image, self.open(image)

    def open(self, image):
        m = maps.Maps(image, self.tmp / "cache")
        self.addCleanup(m.close)
        return m

    def test_the_disk_is_read_once_and_never_written(self):
        image, m = self.disk()
        self.assertEqual(sorted(f.name for f in m.folder.iterdir()), sorted(maps.FILES))
        self.assertEqual(m.folder.name, "sea-2026-12-24")
        before = image.read_bytes()
        with mock.patch.object(maps, "debugfs", side_effect=lambda i, c, real=maps.debugfs: self.assertNotIn("dump", c) or real(i, c)):
            self.assertEqual(self.open(image).folder, m.folder)
        self.assertEqual(image.read_bytes(), before)
        (self.tmp / "other.img").write_bytes(bytes(1 << 20))
        with self.assertRaises(maps.NoMaps):
            self.open(self.tmp / "other.img")

    def test_tiles(self):
        _, m = self.disk()
        self.assertEqual([m.tile(*k) for k in ((0, 0, 0), (3, 3, 4), (14, 7281, 8191), (3, 4, 4), (14, 0, 0))], [b"all", b"some", b"one", b"", b""])
        # The first tiles of the curve, as the format's own description has them.
        self.assertEqual([maps.Pmtiles.number(*k) for k in ((0, 0, 0), (1, 0, 0), (1, 0, 1), (1, 1, 1), (1, 1, 0), (2, 0, 0))], [0, 1, 2, 3, 4, 5])

    def test_names(self):
        _, m = self.disk()
        found = lambda text, near=A: [(p.name, p.where) for p in m.find(text, near)]
        self.assertEqual(found("seat")[0], ("Șeatown", "town"))
        self.assertEqual(found("harbour street"), [("Harbour Street", "Șeatown"), ("Harbour Street", "street")])      # its two pieces are one
        self.assertEqual(found("harbour street", (9.0, -20.0))[0], ("Harbour Street", "street"))                       # the nearer one
        self.assertEqual(found("Harbour Street 12, Seatown"), [("Harbour Street", "Șeatown")])
        self.assertEqual(found("old"), [("Old Harbour", "Harbour · Șeatown")])
        self.assertEqual((found("nowhere"), found('" ( *')), ([], []))

    def test_a_way_is_asked_of_the_disks_tiles_and_of_no_network(self):
        _, m = self.disk()
        asked = []

        def run(words, **_):
            asked.append((words[2], json.loads(pathlib.Path(words[1]).read_text()), json.loads(words[3])))
            return mock.Mock(stdout='{"trip": {"summary": {"length": 2.2, "time": 200}, "legs": [{"shape": "%s", "summary": {"length": 2.2, "time": 200}, '
                                    '"maneuvers": [{"time": 100, "length": 1.1, "begin_shape_index": 0, "end_shape_index": 1, "instruction": "Go."}, '
                                    '{"time": 100, "length": 1.1, "begin_shape_index": 1, "end_shape_index": 2, "instruction": "Turn."}, '
                                    '{"time": 0, "length": 0, "begin_shape_index": 2, "end_shape_index": 2, "instruction": "There."}]}]}}'
                                    % polyline6([A, B, C]).replace("\\", "\\\\"))
        with mock.patch.object(maps, "engine", lambda: "/engine"), mock.patch.object(maps.subprocess, "run", run):
            r = m.route(A, HARBOUR)
        action, config, ask = asked[0]
        self.assertEqual((action, config), ("route", {"mjolnir": {"tile_extract": str(m.folder / "valhalla_tiles.tar")}}))
        self.assertEqual([(p["lat"], p["lon"]) for p in ask["locations"]], [A, C])
        self.assertEqual((r.points[0].place, r.points[-1].place, r.metres, len(r.turns)), (A, C, 2200.0, 3))
        with mock.patch.object(maps, "engine", lambda: "/engine"), mock.patch.object(maps.subprocess, "run", lambda *a, **k: mock.Mock(stdout="{}")):
            with self.assertRaisesRegex(d.Refused, "no way"):
                m.route(A, HARBOUR)

    def test_a_drive_has_the_speeds_of_a_car(self):
        points = maps.driven([A, B, C], [50 / 3.6, 50 / 3.6])
        line = d.Line(points)
        v = [line.speed((a + b) / 2) for a, b in zip(line.t, line.t[1:])]
        self.assertLess(max(v), 50.1 / 3.6)
        self.assertGreater(max(v), 49 / 3.6)
        self.assertLess(max(v[0], v[-1]), 5)
        corner = min(range(len(points)), key=lambda i: d.distance_m(points[i].place, B))
        self.assertLess(v[corner], 6)                       # it does not take the corner at 50
        with self.assertRaises(d.Refused):
            maps.driven([A, A], [10])

    def test_what_is_saved_is_read_again(self):
        points = maps.driven([A, B, C], [14, 14])
        file = self.tmp / "way.gpx"
        file.write_text(maps.gpx(points, "Fish & <Chips>"), encoding="utf-8")
        again = d.read_points(file)
        self.assertEqual(len(again), len(points))
        for p, q in zip(points, again):
            self.assertLess(d.distance_m(p.place, q.place), 0.2)
            self.assertAlmostEqual(q.time - again[0].time, p.time, places=2)


def polyline6(points):
    out, was = "", (0, 0)
    for p in points:
        now = tuple(round(c * 1e6) for c in p)
        for a, b in zip(now, was):
            n = (a - b) << 1
            n = ~n if a < b else n
            while n >= 32:
                out, n = out + chr((n & 31 | 32) + 63), n >> 5
            out += chr(n + 63)
        was = now
    return out


class Polyline(unittest.TestCase):
    def test_there_and_back(self):
        way = [(46.769412, 23.589934), (-1.5, 179.999999), (0.0, 0.0)]
        self.assertEqual(maps.polyline(polyline6(way)), way)


class Gateway:
    """The host's end as the drive meets it; what is said is kept in order."""
    def __init__(self):
        self.vss, self.desired_vss, self.told, self.others = {}, journey.standing(*A), [], []

    def state(self):
        return {"vss": dict(self.vss)}

    def heard(self, paths):
        return self.others

    def set_vss(self, values, term_ms=0):
        self.told.append((term_ms, dict(values)))
        self.vss.update(values)
        for p in values:
            self.desired_vss.pop(p, None) if term_ms else self.desired_vss.update({p: values[p]})
        return {}

    def release(self, paths=None):
        self.told.append(("release", tuple(paths)))
        for p in paths:
            self.vss.pop(p, None)


class TheDrive(unittest.TestCase):
    def setUp(self):
        self.gw, self.said = Gateway(), []
        self.journey = journey.Journey(self.gw, self.said.append)
        self.line = d.Line([d.Point(*A, None, 0), d.Point(*B, None, 60), d.Point(*C, None, 120)])
        self.addCleanup(lambda: self.journey.stop(5))
        patch = mock.patch.object(journey.time, "sleep", lambda s, real=time.sleep: real(s / 20))
        patch.start()
        self.addCleanup(patch.stop)

    def state(self, *wanted):
        return until(lambda: self.journey.status()["state"] in wanted)

    def test_it_drives_and_at_the_end_the_car_stands_there_parked(self):
        with self.assertRaises(d.Refused):
            self.journey.play()                                     # there is no route
        self.journey.put(self.line, "the harbour")
        self.assertEqual(self.journey.where(), A)
        self.journey.play(rate=10)
        self.assertTrue(self.state("playing"))
        self.assertEqual((self.said, self.journey.status()["car"]), (["driving"], "driving"))
        with self.assertRaises(d.Refused):
            self.journey.put(self.line, "another")
        with self.assertRaises(d.Refused):
            self.journey.place(*A)
        self.journey.pace(20)
        self.assertTrue(until(lambda: self.journey.status()["m"] > 200))
        self.assertTrue(until(lambda: not self.journey.playing(), 20))
        self.assertEqual((self.said, self.journey.why, self.journey.status()["state"]), (["driving", "parked"], "", "over"))
        drives = [v for term, v in self.gw.told if term == 3000 and v.get(d.MOVING)]
        self.assertGreater(len(drives), 200)
        self.assertTrue(all(v[d.SPEED] > 0 and d.LAT in v for v in drives))
        term, last = self.gw.told[-1]                               # after its signals are let go, the car is said to stand there, for good
        self.assertEqual((term, last), (0, journey.standing(*C, last[d.HEADING])))
        self.assertLess(d.distance_m(self.journey.where(), C), 0.1)
        self.assertEqual(self.gw.desired_vss, last)                 # also after the guest's restart

    def test_pause_and_stop(self):
        self.journey.put(self.line, "the harbour")
        self.journey.play(rate=10)
        self.assertTrue(until(lambda: self.journey.status()["m"] > 100))
        self.journey.pause()
        self.assertTrue(self.state("paused"))
        at = self.journey.status()["m"]
        time.sleep(0.3)
        self.assertEqual((self.journey.status()["m"], self.said), (at, ["driving"]))
        self.journey.pause(False)
        self.assertTrue(until(lambda: self.journey.status()["m"] > at))
        self.journey.stop(5)
        self.assertFalse(self.journey.playing())
        self.assertEqual(self.said, ["driving", "parked"])
        here = self.journey.where()
        self.assertTrue(A[1] < here[1] < B[1] + 1e-6)               # it stands on the way, not at its end
        self.assertEqual(self.gw.vss[d.SPEED], 0.0)

    def test_again_and_again_until_it_is_stopped(self):
        self.journey.put(d.Line([d.Point(*A, None, 0), d.Point(*B, None, 4)]), "a short one")
        self.journey.play(rate=20, repeat=True)
        self.assertTrue(until(lambda: self.said.count("driving") >= 3, 20))
        self.journey.repeat = False
        self.assertTrue(until(lambda: not self.journey.playing(), 10))
        self.assertEqual(self.said[-1], "parked")

    def test_somebody_else_says_the_signals(self):
        self.gw.others = [d.SPEED]
        self.journey.put(self.line, "the harbour")
        self.journey.play()
        self.assertTrue(until(lambda: not self.journey.playing()))
        self.assertIn(d.SPEED, self.journey.why)
        self.assertEqual(self.said, [])


class TheGuestsNavigation(unittest.TestCase):
    """The script runs in this machine's shell, against a process that keeps its file as the plugin does."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = pathlib.Path(tmp.name) / "goes-on"
        plugin = pathlib.Path(tmp.name) / "navigation-plugin"
        plugin.write_text(f"""f={self.file}
had=$(cat $f 2>/dev/null); rm -f $f
[ -z "$had" ] || {{ sleep 0.3; printf '%s' "$had" > $f.new; mv $f.new $f; }}
while :; do sleep 0.1; done
""")
        self.plugin = plugin
        self.ends = False
        self.process = None
        self.supervisor = threading.Thread(target=self.supervise, daemon=True)
        self.supervisor.start()
        self.assertTrue(until(lambda: self.process))
        self.addCleanup(self.end)
        for name, value in (("GOES_ON", str(self.file)), ("PROCESS", f"pgrep -o -f '^sh {plugin}'")):
            patch = mock.patch.object(journey, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.scripts = []

        def sh(script):
            self.scripts.append(script)
            r = subprocess.run(["sh", "-s"], input=script, capture_output=True, text=True)
            return r.returncode, r.stdout
        self.navigation = journey.Navigation(sh)

    def supervise(self):
        while not self.ends:
            self.process = subprocess.Popen(["sh", str(self.plugin)])
            self.process.wait()

    def end(self):
        self.ends = True
        self.process.kill()
        self.supervisor.join(5)

    def test_it_is_given_a_place_and_asked_for_it(self):
        self.assertIsNone(self.navigation.going())
        to = Place("Harbour's \"Street\" $(id)", "Sea\tTown", *C)
        first = self.process.pid
        self.navigation.guide(to)
        self.assertNotEqual(self.process.pid, first)
        self.assertEqual(self.navigation.going(), to._replace(where="Sea Town"))
        same = self.process.pid
        self.navigation.guide(to)                                    # it goes there already: nothing is killed
        self.assertEqual(self.process.pid, same)

    def test_a_guest_without_it(self):
        with mock.patch.object(journey, "PROCESS", "false"), self.assertRaisesRegex(d.Refused, "no navigation"):
            self.navigation.guide(HARBOUR)
        self.assertFalse(self.file.exists())

    def test_a_line_that_is_none(self):
        self.assertEqual([journey.place_of(t) for t in ("", "a\tb\tc", "91\t0\tx", "1\t2")], [None] * 4)


@unittest.skipUnless(location, "PySide6 is not here (requirements.txt)")
class ThePage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.gw, self.said = Gateway(), []
        self.journey = journey.Journey(self.gw, self.said.append)
        self.navigation = mock.Mock(going=lambda: None)
        self.maps = mock.Mock(tile=lambda *a: b"", find=lambda text, near: [HARBOUR] if text.startswith("har") else [],
                              route=lambda start, to: maps.Route(to, maps.driven([start, B, (to.lat, to.lon)], [14, 14]), 2200.0, 200))

        def away(fn, then=None, failed=None):                        # at once, in this thread
            try:
                r = fn()
            except Exception as e:  # noqa: BLE001
                return failed and failed(str(e))
            return then and then(r)
        with mock.patch.object(maps, "Maps", lambda image: self.maps):
            self.page = location.LocationPage(away, self.journey, self.navigation, "/maps.img", icon)
            self.page.resize(1000, 640)
            self.page.show()
        self.app.processEvents()
        self.addCleanup(self.page.close)
        self.addCleanup(lambda: self.journey.stop(5))

    def test_searched_chosen_driven(self):
        page = self.page
        page.show_now()
        self.assertFalse(page.play_.isEnabled())                      # CONTROL: nothing is chosen
        page.search.setText("harbour")
        QTest.keyClick(page.search, Qt.Key_Return)
        self.assertEqual(page.found.item(0).data(Qt.UserRole), HARBOUR)
        page.found.itemClicked.emit(page.found.item(0))
        self.assertIn("2.2 km", page.what.text())
        self.assertGreater(len(page.map.route), 10)
        page.show_now()
        page.pace.setCurrentIndex(page.pace.count() - 1)
        QTest.mouseClick(page.play_, Qt.LeftButton)
        self.navigation.guide.assert_called_once_with(HARBOUR)        # it is told, and only then the car drives
        self.assertTrue(until(lambda: self.journey.status()["state"] == "playing"))
        page.show_now()
        self.assertIn("DRIVING", page.car.text())
        self.assertFalse(page.search.isEnabled())
        QTest.mouseClick(page.pause_, Qt.LeftButton)
        self.assertTrue(until(lambda: self.journey.status()["state"] == "paused"))
        page.show_now()
        QTest.mouseClick(page.play_, Qt.LeftButton)
        self.assertTrue(until(lambda: self.journey.status()["state"] == "playing"))
        QTest.mouseClick(page.stop_, Qt.LeftButton)
        self.assertTrue(until(lambda: not self.journey.playing()))
        page.show_now()
        self.assertIn("PARKED", page.car.text())

    def test_a_click_on_the_map_is_a_place_and_a_drag_is_not(self):
        page = self.page
        view = page.map
        view.show_place(*C, 14)
        middle = QPoint(view.width() // 2, view.height() // 2)
        QTest.mouseClick(view, Qt.LeftButton, Qt.NoModifier, middle)
        self.assertLess(d.distance_m((page.to.lat, page.to.lon), C), 20)
        page.to = None
        QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, middle)
        QTest.mouseMove(view, middle + QPoint(60, 0))
        QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, middle + QPoint(60, 0))
        self.assertIsNone(page.to)

    def test_the_route_that_navigation_has(self):
        QTest.mouseClick(self.page.from_car, Qt.LeftButton)
        self.assertIn("nowhere", self.page.what.text())
        self.navigation.going = lambda: HARBOUR
        QTest.mouseClick(self.page.from_car, Qt.LeftButton)
        self.assertEqual(self.page.to, HARBOUR)
        self.assertTrue(self.page.route)

    def test_saved_and_loaded(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.page.go(HARBOUR)
            whole = self.page.route.m[-1]
            self.page.save(f"{tmp}/way")
            self.page.to = self.page.route = None
            self.page.load(f"{tmp}/way.gpx")
            self.assertAlmostEqual(self.page.route.m[-1], whole, delta=2)
            self.assertFalse(self.page.guide.isChecked())
            self.assertTrue(self.page.kmh.isHidden())
            pathlib.Path(tmp, "bare.gpx").write_text("<gpx><rte><rtept lat='0' lon='-20'/><rtept lat='0' lon='-19.99'/></rte></gpx>")
            self.page.load(f"{tmp}/bare.gpx")
            self.assertFalse(self.page.kmh.isHidden())
            slow = self.page.route.t[-1]
            self.page.kmh.setValue(100)
            self.assertAlmostEqual(self.page.route.t[-1], slow / 2, places=3)
            pathlib.Path(tmp, "none.gpx").write_text("<gpx/>")
            self.page.load(f"{tmp}/none.gpx")
            self.assertEqual(self.page.file, "none.gpx")
            self.assertTrue(self.page.route)

    def test_navigation_that_is_not_there_does_not_keep_the_car(self):
        self.navigation.guide.side_effect = d.Refused("there is no navigation in this guest")
        self.page.go(HARBOUR)
        self.page.show_now()
        QTest.mouseClick(self.page.play_, Qt.LeftButton)
        self.assertTrue(until(lambda: self.journey.status()["state"] == "playing"))
        self.assertIn("no navigation", self.page.what.text())

    def test_a_tile_is_drawn(self):
        t = mapview.Tile()
        layer = t.layers.add(name="transportation", extent=4096, keys=["class"])
        layer.values.add(string_value="motorway")
        layer.features.add(tags=[0, 0], type=2, geometry=[9, 0, 4096, 10, 8192, 0])      # from the left edge to the right, in the middle
        view = mapview.Base(mock.Mock(tile=lambda z, x, y: t.SerializeToString()), self.page.font())
        image = view.draw((0.5 + 0.5 / 16384, 0.5 + 0.5 / 16384), 14, 512, 512)
        self.assertEqual(image.pixelColor(256, 256).name(), "#f0a35e")
        self.assertNotEqual(image.pixelColor(256, 200).name(), "#f0a35e")


if __name__ == "__main__":
    unittest.main()
