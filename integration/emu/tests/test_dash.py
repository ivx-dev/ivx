"""The demo dashboard's page server (ivxemu/dash.py): it answers only by its own names, and its page runs only its own
script. Every way here is invented and lies in the open sea."""
import http.client
import os
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ivxemu import dash  # noqa: E402
from ivxemu import drive as d  # noqa: E402


class FakeDash:
    def __init__(self):
        self.route = [d.Point(0.5, -20.0), d.Point(0.501, -20.0)]
        self.played = 0

    def state(self):
        return {"ok": True}

    def play(self):
        self.played += 1


class OnlyByOurNames(unittest.TestCase):
    def setUp(self):
        self.dash = FakeDash()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), None)
        self.port = self.srv.server_address[1]
        self.srv.RequestHandlerClass = dash.handler(self.dash, self.port)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def ask(self, method, path, host, origin=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        h = {"Host": host}
        if origin:
            h["Origin"] = origin
        c.request(method, path, body=b"{}" if method == "POST" else None, headers=h)
        r = c.getresponse()
        return r.status, r.read(), dict(r.getheaders())

    def test_the_route_by_our_names(self):
        for host in (f"127.0.0.1:{self.port}", f"localhost:{self.port}"):
            code, body, _ = self.ask("GET", "/api/route.gpx", host)
            self.assertEqual(code, 200, host)
            self.assertIn(b"<trkpt", body)

    def test_a_foreign_name_gets_nothing(self):       # the control: DNS rebinding
        for path in ("/", "/api/state", "/api/route.gpx", "/vendor/leaflet/leaflet.js"):
            code, body, _ = self.ask("GET", path, f"other.example:{self.port}")
            self.assertEqual(code, 403, path)
            self.assertNotIn(b"trkpt", body)
        code, _, _ = self.ask("GET", "/api/state", "127.0.0.1:1")             # our name, another port
        self.assertEqual(code, 403)

    def test_a_foreign_name_does_not_drive(self):
        code, _, _ = self.ask("POST", "/api/play", f"other.example:{self.port}", f"http://other.example:{self.port}")
        self.assertEqual((code, self.dash.played), (403, 0))

    def test_a_foreign_origin_does_not_drive(self):
        for origin in (f"http://other.example:{self.port}", f"https://127.0.0.1:{self.port}", "null"):
            code, _, _ = self.ask("POST", "/api/play", f"127.0.0.1:{self.port}", origin)
            self.assertEqual(code, 403, origin)
        self.assertEqual(self.dash.played, 0)

    def test_our_page_drives(self):
        code, _, _ = self.ask("POST", "/api/play", f"127.0.0.1:{self.port}", f"http://localhost:{self.port}")
        self.assertEqual((code, self.dash.played), (200, 1))

    def test_too_large_a_body_is_refused(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.putrequest("POST", "/api/play", skip_host=True)
        c.putheader("Host", f"127.0.0.1:{self.port}")
        c.putheader("Content-Length", str(dash.LARGEST + 1))
        c.endheaders()
        self.assertEqual((c.getresponse().status, self.dash.played), (413, 0))

    def test_the_page_runs_only_its_own_script(self):
        code, page, h = self.ask("GET", "/", f"127.0.0.1:{self.port}")
        self.assertEqual(code, 200)
        p = h["Content-Security-Policy"]
        self.assertIn("default-src 'self'", p)
        self.assertIn("frame-ancestors 'none'", p)
        self.assertIn("img-src 'self' data: https://tile.openstreetmap.org;", p)
        self.assertNotIn("'unsafe-inline'", p.split("script-src")[1].split(";")[0])
        self.assertEqual(page.count(b"<script>"), 1)                        # the one whose hash is in the policy
        self.assertNotRegex(page, rb" on[a-z]+=")                          # no inline handler: the policy would stop it


class OpenedFiles(unittest.TestCase):
    def test_a_gpx_is_read_in_memory(self):              # nothing is written beside the program
        here = os.path.dirname(os.path.abspath(dash.__file__))
        before = set(os.listdir(here)) | set(os.listdir(os.path.dirname(here)))
        box = dash.Dash.__new__(dash.Dash)
        box.route_v = 0
        box.open_gpx(GPX, "an invented way")
        self.assertEqual(len(box.route), 2)
        self.assertEqual(set(os.listdir(here)) | set(os.listdir(os.path.dirname(here))), before)

    def test_a_bad_gpx_is_refused(self):
        with self.assertRaises(d.Refused):
            d.points_of("<!DOCTYPE x><gpx/>", "the GPX file")


GPX = ('<gpx xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg><trkpt lat="0.5" lon="-20.0"/>'
       '<trkpt lat="0.501" lon="-20.0"/></trkseg></trk></gpx>')


class TheGpxNameIsText(unittest.TestCase):
    def test_a_name_is_escaped(self):
        t = dash.gpx_text([d.Point(0.5, -20.0)], name='</name><script>x()</script>&')
        self.assertNotIn("<script>", t)
        self.assertIn("&lt;/name&gt;&lt;script&gt;", t)


if __name__ == "__main__":
    unittest.main()


RAIN, WIPER = "Vehicle.Body.Raindetection.Intensity", "Vehicle.Body.Windshield.Front.Wiping.Mode"


class FakeCar:
    """The gateway as the car has it: a value set is held (its term not kept here), a released path holds nothing."""

    def __init__(self):
        self.held, self.lock = {RAIN: 0, WIPER: "OFF"}, threading.Lock()
        self.sends = []                  # (values, term_ms) in the order the car took them
        self.gate = None                 # (predicate, started, go): a send that matches waits for go

    def connected(self):
        return True

    def set_vss(self, values, term_ms=0):
        gate = self.gate
        if gate and gate[0](values, term_ms):
            self.gate = None
            gate[1].set()
            gate[2].wait(5)
        with self.lock:
            self.held.update(values)
            self.sends.append((dict(values), term_ms))
        return {}

    def release(self, paths):
        with self.lock:
            for p in paths:
                self.held[p] = None
        return {}

    def request(self, m, timeout=None):
        if m["op"] == "read":
            with self.lock:
                return {"values": dict(self.held)}
        return {"state": m.get("state")}


class MomentsSetTheCarBack(unittest.TestCase):
    """What the car held before a moment is set again when it goes, however fast the page is clicked, and what the
    dashboard reads of the car is up to a second old (Dash.tick)."""

    def setUp(self):
        self.car = FakeCar()
        self.dash = dash.Dash(self.car, None, keep=False)
        self.dash.tick()                 # what the car holds, read once: no rain

    def assertAtStart(self):
        self.dash.tick()
        self.assertEqual((self.car.held[RAIN], self.car.held[WIPER]), (0, "OFF"))

    def test_on_off_on_off_fast(self):
        self.dash.moment("rain", True)
        self.dash.tick()                 # read while it rains
        self.dash.moment("rain", False)  # the start set back; read again only a second later
        self.dash.moment("rain", True)
        self.dash.moment("rain", False)
        self.assertAtStart()

    def test_two_moments_that_share_the_rain(self):
        self.dash.moment("rain", True)
        self.dash.tick()
        self.dash.moment("rain", False)
        self.dash.moment("busy", True)
        self.dash.moment("busy", False)
        self.assertAtStart()

    def test_a_release_waits_while_a_renewal_runs(self):
        self.dash.moment("rain", True)
        self.dash.tick()
        started, go = threading.Event(), threading.Event()
        self.car.gate = (lambda values, term: term and values.get(RAIN) == 60, started, go)   # the next renewal
        renewing = threading.Thread(target=self.dash.tick)
        renewing.start()
        self.assertTrue(started.wait(5))
        off = threading.Thread(target=self.dash.moment, args=("rain", False))
        off.start()
        off.join(0.3)                    # the release may not go out while the renewal's value is on its way
        go.set()
        renewing.join(5)
        off.join(5)
        self.assertEqual(self.car.sends[-1][0].get(RAIN), 0, self.car.sends[-3:])
        self.assertAtStart()


class ALongRoute(unittest.TestCase):
    """A route of 40,000 points (a long planned route) and the state the page asks for each second: it answers at once,
    and no longer carries the line, which the page draws from route.gpx (ivx-image, 1 Jan: it answered nothing for
    minutes, min() being worked out again for every point)."""

    def test_the_state_answers_at_once(self):
        import time
        pts = "".join(f'<trkpt lat="{0.5 + i * 1e-5:.6f}" lon="{-20 + (i % 97) * 1e-5:.6f}"/>' for i in range(40000))
        dsh = dash.Dash(FakeCar(), dash.Ways([]), keep=False)
        dsh.open_gpx(f"<gpx><trk><trkseg>{pts}</trkseg></trk></gpx>", "a long made-up drive")
        t0 = time.monotonic()
        for _ in range(2):
            s = dsh.state()
        self.assertLess(time.monotonic() - t0, 1.0)
        self.assertEqual(s["route"]["points"], 40000)
        self.assertNotIn("shape", s["route"])
