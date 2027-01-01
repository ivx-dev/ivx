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
