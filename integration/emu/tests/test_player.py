"""The player of a drive (ivxemu/player.py) against a stand-in and a guest that are this test's own: no image, no network.
CONTROLs: a player that dies releases and parks; nothing is ever played into the owner's guest."""
import json
import os
import pathlib
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
from ivxemu import demo, drive as d, gateway, player, vm  # noqa: E402
from test_drive import STRAIGHT, gpx  # noqa: E402


class Guest:
    """What a guest has of all this: QEMU's end of the gateway's link, a stand-in behind it, and the line of what the car does."""

    def __init__(self, run):
        self.run, self.car, self.got, self.over, self.others = run, run / "standin", [], False, []
        run.mkdir(exist_ok=True)
        self.car.write_text("area 599 108\ncar parked\n")
        # A process whose command line has the guest's disk is what demo.running() takes for the guest.
        self.process = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(300)", str(run / "disk.qcow2")])
        (run / "pid").write_text(str(self.process.pid))
        threading.Thread(target=self.dial, daemon=True).start()

    def dial(self):
        while not self.over:
            s = socket.socket(socket.AF_UNIX)
            try:
                s.connect(str(self.run / "gw.sock"))
                self.peer = s
                for line in s.makefile():
                    s.sendall((json.dumps(self.answer(json.loads(line))) + "\n").encode())
            except OSError:
                pass
            s.close()
            time.sleep(0.05)

    def answer(self, m):
        self.got.append((time.monotonic(), m))
        a = {"op": "ack", "seq": m["seq"]}
        if m["op"] == "hello":
            a |= {"op": "hello", "protocol": 3}
        if m["op"] == "heard":
            a["heard"] = self.others
        if m["op"] == "vss":
            a |= {"accepted": m["values"], "unknown": [], "rejected": {}}
        return a

    def of(self, op):
        return [m for _, m in self.got if m["op"] == op]

    def end(self):
        self.over = True
        self.process.kill()
        self.process.wait()


SSH = """#!/bin/sh
# the guest's shell: the command is ssh's last argument, its files are the test's
for last; do :; done
[ -e "$RUN/away" ] && exit 255
exec sh -c "$(printf %s "$last" | sed "s#/etc/ivx/vehicle-standin#$RUN/standin#g")"
"""


class Playing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.at = pathlib.Path(tmp.name)
        (self.at / "bin").mkdir()
        (self.at / "bin/ssh").write_text(SSH)
        (self.at / "bin/ssh").chmod(0o755)
        self.file = self.at / "a.gpx"
        self.file.write_text(gpx(STRAIGHT))
        self.guest = self.a_guest("run")

    def a_guest(self, name):
        g = Guest(self.at / name)
        self.addCleanup(g.end)
        self.addCleanup(self.demo, "stop", run=g.run)
        return g

    def demo(self, *words, run=None, port=2399):
        """(exit code, stdout, stderr) of ./demo car gpx WORDS as an agent calls it"""
        env = {**os.environ, "PATH": f"{self.at}/bin:{os.environ['PATH']}", "RUN": str(run or self.guest.run), "IVXEMU_HOME": "/nowhere/ivxemu",
               "IVXEMU_DEMO_RUN": str(run or self.guest.run), "IVXEMU_DEMO_PORT": str(port)}
        r = subprocess.run([str(HERE.parent / "demo"), "car", *(() if words[0] in d.ENDS else ("gpx",)), *map(str, words)], env=env, capture_output=True,
                           text=True, timeout=60)
        return r.returncode, r.stdout.strip(), r.stderr.strip()

    def status(self):
        return dict(w.split("=") for w in self.demo("status")[1].split())

    def players(self):
        r = subprocess.run(["pgrep", "-f", f"ivxemu.player {self.guest.run} "], capture_output=True, text=True)
        return r.stdout.split()

    def test_a_drive_from_beginning_to_end(self):
        (self.at / "s").write_text("at t=30 lost for=10 name=tunnel\nend ready\n")
        code, said, wrong = self.demo(self.file, self.at / "s", "--rate", "50")
        self.assertEqual((code, wrong), (0, ""))
        self.assertIn("car=driving", said)
        self.assertGreaterEqual(len(self.guest.of("vss")), 1)                      # the first sample was there before it returned
        self.assertEqual(self.demo("wait", "mark=tunnel")[0], 0)
        self.assertEqual(self.demo("wait", "m=500")[0], 0)
        self.assertEqual(self.demo("wait", "ended", "--timeout", "20")[0], 0)
        s = self.status()
        self.assertEqual((s["state"], s["sample"], s["of"], s["car"]), ("ended", "100", "100", "ready"))
        self.assertEqual(self.guest.car.read_text(), "area 599 108\ncar ready\n")
        sent = self.guest.of("vss")
        want = [x.values for x in d.Drive(d.read_gpx(self.file), d.scenario(self.at / "s")).samples]
        once = lambda said: [v for i, v in enumerate(said) if not i or v != said[i - 1]]     # said again, or the same in a tunnel
        self.assertEqual(once([m["values"] for m in sent]), once(want) + [{d.SPEED: 0.0, d.MOVING: False}])
        self.assertEqual({m["term_ms"] for m in sent}, {player.TERM_MS})
        self.assertEqual(self.guest.got[-1][1]["op"], "release")
        self.assertEqual(set(self.guest.got[-1][1]["paths"]), set(d.SIGNALS))
        self.assertEqual(self.players(), [])
        self.assertEqual(self.demo("wait", "t=50")[0], 0)                          # it passed it, though it is over
        self.assertEqual(self.demo("wait", "mark=tunnel")[0], 0)
        self.assertEqual(self.demo("wait", "mark=other")[0], 1)

    def test_no_place_is_written(self):
        self.demo(self.file, "--rate", "50")
        self.demo("wait", "ended")
        said = self.demo("status")[1] + (self.guest.run / "gpx.log").read_text() + (self.guest.run / "gpx.last").read_text()
        self.assertNotRegex(said, r"-?(20\.0|19\.9|0\.5)\d")
        self.assertIn("a.gpx: ended at sample 100", said)

    def test_wait_and_its_ends(self):
        self.demo(self.file)
        self.assertEqual(self.demo("wait", "t=90", "--timeout", "0.3")[0], 2)
        self.assertEqual(self.demo("wait", "t=900")[0], 1)
        self.assertEqual(self.demo("wait", "mark=none")[0], 1)
        self.assertEqual(self.demo("wait", "sometime")[0], 1)
        waiting = threading.Thread(target=lambda: self.codes.append(self.demo("wait", "ended")[0]))
        self.codes = []
        waiting.start()
        time.sleep(0.5)
        self.demo("stop")
        waiting.join(5)
        self.assertEqual(self.codes, [1])

    def test_pause_longer_than_the_term(self):
        self.demo(self.file, "--rate", "5")
        self.demo("wait", "t=5")
        self.assertEqual(self.demo("pause")[0], 0)
        time.sleep(0.3)
        n, before = len(self.guest.got), self.status()
        time.sleep(player.TERM_MS / 1000 + 0.5)
        self.assertEqual((before["state"], self.status()), ("paused", before))
        self.assertEqual(self.guest.car.read_text().split()[-1], "driving")
        times = [t for t, m in self.guest.got[n - 1:] if m["op"] == "vss"]
        self.assertLess(max(b - a for a, b in zip(times, times[1:])), 1.5)         # said again, well within it
        self.assertEqual(len({json.dumps(m["values"]) for _, m in self.guest.got[n:]}), 1)
        self.demo("resume")
        self.assertEqual(self.demo("wait", "t=12", "--timeout", "10")[0], 0)

    def test_slower_than_the_term(self):
        self.demo(self.file, "--rate", "0.2")
        time.sleep(3.5)
        times = [t for t, m in self.guest.got if m["op"] == "vss"]
        self.assertLess(max(b - a for a, b in zip(times, times[1:])), 1.5)
        self.assertEqual(self.status()["sample"], "0")

    def test_stop_and_parked(self):
        for last in (("stop",), ("parked",)):
            with self.subTest(last):
                self.demo(self.file)
                self.assertEqual(self.guest.car.read_text().split()[-1], "driving")
                self.assertEqual(self.demo(*last)[0], 0)
                self.assertEqual(self.guest.of("vss")[-1]["values"], {d.SPEED: 0.0, d.MOVING: False})
                self.assertEqual(self.guest.got[-1][1]["op"], "release")
                self.assertEqual((self.guest.car.read_text().split()[-1], self.status()["state"], self.players()), ("parked", "stopped", []))
        self.assertEqual(self.demo("stop")[0], 0)                                  # once more: nothing to do
        self.assertEqual(self.demo("pause")[0], 1)

    def test_the_player_is_killed(self):
        self.demo(self.file)
        watcher, child = sorted(map(int, self.players()))
        n = len(self.guest.got)
        os.kill(child, signal.SIGKILL)
        end = time.monotonic() + 10
        while self.players() and time.monotonic() < end:
            time.sleep(0.05)
        self.assertEqual(self.players(), [])
        self.assertIn("release", [m["op"] for _, m in self.guest.got[n:]])
        self.assertEqual((self.guest.car.read_text().split()[-1], self.status()["state"]), ("parked", "stopped"))

    def test_its_watcher_is_killed(self):
        self.demo(self.file)
        os.kill(min(map(int, self.players())), signal.SIGKILL)
        end = time.monotonic() + 10
        while self.players() and time.monotonic() < end:
            time.sleep(0.05)
        self.assertEqual((self.players(), self.guest.car.read_text().split()[-1], self.guest.got[-1][1]["op"]), ([], "parked", "release"))

    def test_the_guest_ends(self):
        self.demo(self.file)
        self.guest.end()
        end = time.monotonic() + 5
        while self.players() and time.monotonic() < end:
            time.sleep(0.05)
        self.assertEqual(self.players(), [])

    def test_two_guests(self):
        other = self.a_guest("other")
        self.demo(self.file)
        self.assertEqual(self.demo("stop", run=other.run, port=2398)[:2], (0, "nothing plays"))
        self.assertIn("state=none", self.demo("status", run=other.run, port=2398)[1])
        self.assertEqual(self.status()["state"], "playing")
        self.assertEqual(other.got, [])

    def test_a_second_drive_takes_the_place_of_the_first(self):
        self.demo(self.file)
        self.assertEqual(self.demo(self.file, "--from", "50")[0], 0)
        self.assertEqual(len(self.players()), 2)                                   # a player and its watcher
        self.assertGreaterEqual(float(self.status()["t"]), 50)

    def test_somebody_else_provides(self):
        self.guest.others = [d.SPEED]
        code, _, wrong = self.demo(self.file)
        self.assertEqual((code, self.guest.of("vss"), self.guest.car.read_text().split()[-1]), (1, [], "parked"))
        self.assertIn("somebody else says Vehicle.Speed", wrong)

    def test_the_line_cannot_be_said(self):
        (self.guest.run / "away").touch()
        code, _, wrong = self.demo(self.file)
        self.assertEqual((code, self.guest.got[-1][1]["op"]), (1, "release"))
        self.assertIn("was not told", wrong)

    def test_refused_before_anything_is_touched(self):
        (self.at / "s").write_text("at t=900 lost for=1\n")
        for words, what in (((self.at / "none.gpx",), "No such file"), ((self.file, self.at / "s"), "line 1: the drive is over"),
                            ((self.file, "--rate", "50", "--hz", "2"), "not more than 50"), ((self.file, "--from", "900"), "over before")):
            with self.subTest(what):
                code, _, wrong = self.demo(*words)
                self.assertEqual((code, self.guest.got), (1, []))
                self.assertIn(what, wrong)

    def test_never_the_owners_guest(self):
        """By its port, by its run directory, by either half of an own one, and by the player's own process."""
        default = pathlib.Path("/nowhere/ivxemu/demo-run")
        for run, port in ((default, 2272), (self.guest.run, 2272), (default, 2399)):
            for words in ((self.file,), ("stop",), ("pause",), ("status",)):
                with self.subTest((run, port, words)):
                    code, _, wrong = self.demo(*words, run=run, port=port)
                    self.assertEqual((code, "owner's guest" in wrong), (1, True))
            r = subprocess.run([sys.executable, "-m", "ivxemu.player", str(run), str(port), "1", str(self.file)], cwd=HERE.parent, capture_output=True, text=True,
                               env={**os.environ, "IVXEMU_HOME": "/nowhere/ivxemu"})
            self.assertEqual((r.returncode, "owner's guest" in r.stderr), (1, True))
        self.assertEqual(self.guest.got, [])

    def test_the_samples_and_nothing_else(self):
        code, said, _ = self.demo(self.file, "--dry", "--from", "99", run=pathlib.Path("/nowhere/run"))
        self.assertEqual((code, [x.split()[0] for x in said.splitlines()]), (0, ["n=99", "n=100"]))


class Link(unittest.TestCase):
    def line(self, run, port, **kw):
        with mock.patch.object(demo, "PORT", port), mock.patch.dict(os.environ, {"IVXEMU_HOME": "/nowhere/ivxemu"}):
            return " ".join(vm.Vm(demo.config("/images/x.wic.vmdk", run=run, **kw), None).command_line())

    def test_a_guest_dials_a_file_and_the_owners_without_a_window_nobody(self):
        """The owner's window is the car of the owner's guest. The player, which is no part of it, listens at no port."""
        own = self.line(pathlib.Path("/tmp/a/run"), 2399)
        self.assertIn("id=flexgw,path=/tmp/a/run/gw.sock,reconnect=1", own)
        self.assertNotIn("4199", own)
        for run, port in ((pathlib.Path("/nowhere/ivxemu/demo-run"), 2272), (pathlib.Path("/tmp/a/run"), 2272)):
            self.assertIn("id=flexgw,host=127.0.0.1,port=4199,reconnect=1", self.line(run, port, headless=True))
            self.assertIn(f"id=flexgw,path={run}/gw.sock,reconnect=1", self.line(run, port))
        for f in ("player.py", "demo.py", "gateway.py"):
            text = (HERE.parent / "ivxemu" / f).read_text()
            self.assertEqual(text.count("4199"), 1 if f == "demo.py" else 0, f)

    def test_no_place_in_the_events(self):
        """Whoever sends it, the panel too: the rig keeps the events."""
        events = []
        with tempfile.TemporaryDirectory() as t:
            run = pathlib.Path(t) / "run"
            guest = Guest(run)
            gw = gateway.FlexGateway(None, lambda *e: events.append(e), path=str(run / "gw.sock"))
            try:
                end = time.monotonic() + 5
                while not gw.connected() and time.monotonic() < end:
                    time.sleep(0.02)
                gw.set_vss({d.LAT: 0.51234, d.SPEED: 42.5})
                gw.hello = None
                gw._on_message({"op": "hello", "seq": 0, "protocol": 3})           # it started anew: put back
                time.sleep(0.3)
                guest.peer.sendall(b'{"vss": {"Vehicle.CurrentLocation.Latitude": 0.51234\n')
                time.sleep(0.2)
            finally:
                guest.end()
                gw.close()
        text = json.dumps(events)
        self.assertNotIn("0.51234", text)
        for there in ("42.5", "restored", "garbage", "not recorded"):
            self.assertIn(there, text)


class Panel(unittest.TestCase):
    """The panel's route playback went into ivxemu.drive: it says what it said before."""

    def test_as_before(self):
        with tempfile.TemporaryDirectory() as t:
            f = pathlib.Path(t) / "a.gpx"
            for points in ([(0, 0, 0), (1000, 0, 100), (1000, 50, 104)], [(0, 0, None), (300, 0, None), (300, 900, None)]):
                f.write_text(gpx(points))
                pts = [(p.lat, p.lon, p.time) for p in d.read_points(f)]
                line = d.panels_line(d.read_points(f), 80)
                times = [0.0]                                                      # as panel.py had it at e591cec
                for a, b in zip(pts, pts[1:]):
                    times.append(times[-1] + (b[2] - a[2] if a[2] is not None and b[2] > a[2] else d.distance_m(a, b) / (80 / 3.6)))
                for t10 in range(0, int(times[-1] * 10)):
                    now = t10 / 10
                    i = max(j for j in range(len(times)) if times[j] <= now)
                    a, b, k = pts[i], pts[i + 1], (now - times[i]) / (times[i + 1] - times[i])
                    v = d.panels_values(line, now)
                    self.assertAlmostEqual(v[d.LAT], a[0] + (b[0] - a[0]) * k, places=9)
                    self.assertAlmostEqual(v[d.LON], a[1] + (b[1] - a[1]) * k, places=9)
                    self.assertAlmostEqual(v[d.HEADING], d.bearing(a, b), places=6)
                    self.assertAlmostEqual(v[d.SPEED], d.distance_m(a, b) / (times[i + 1] - times[i]) * 3.6, places=6)


class ToAListener(unittest.TestCase):
    def test_play_to(self):
        """Beside a Databroker on a developer's machine: the player dials, and the car's line goes into the file named."""
        got = []
        with tempfile.TemporaryDirectory() as t, socket.create_server(("127.0.0.1", 0)) as srv:
            def serve():
                conn, _ = srv.accept()
                for line in conn.makefile():
                    m = json.loads(line)
                    got.append(m)
                    a = {"op": "hello" if m["op"] == "hello" else "ack", "seq": m["seq"], "protocol": 3, "heard": [], "accepted": m.get("values", {})}
                    conn.sendall((json.dumps(a) + "\n").encode())
            threading.Thread(target=serve, daemon=True).start()
            f, car = pathlib.Path(t) / "a.gpx", pathlib.Path(t) / "car"
            f.write_text(gpx([(0, 0, 0), (100, 0, 10)]))
            car.write_text("car parked\narea none\n")
            r = subprocess.run([str(HERE.parent / "demo"), "car", "gpx", str(f), "--rate", "50", "--to", "127.0.0.1:%d" % srv.getsockname()[1], "--car-file", str(car)],
                               capture_output=True, text=True, timeout=30)
            self.assertEqual((r.returncode, r.stderr), (0, ""))
            self.assertEqual(car.read_text(), "area none\ncar parked\n")
        self.assertEqual([m["op"] for m in got][:3], ["hello", "heard", "vss"])
        self.assertNotIn("actuators", [m["op"] for m in got])                      # it claims nothing on that machine
        self.assertEqual(got[-1]["op"], "release")


if __name__ == "__main__":
    unittest.main()
