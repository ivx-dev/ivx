"""The host end of the vehicle's link, with a guest's stand-in that the test plays."""
import json
import socket
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ivxemu.gateway import FlexGateway, GatewayDown

AT = "Vehicle.CurrentLocation.Latitude"


class Guest:
    def __init__(self, port, protocol):
        self.sock = socket.create_connection(("127.0.0.1", port))
        self.protocol, self.asked = protocol, []
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        try:
            for line in self.sock.makefile("r"):
                m = json.loads(line)
                self.asked.append(m)
                out = {"op": "hello" if m["op"] == "hello" else "ack", "seq": m["seq"], "protocol": self.protocol,
                       "feed": True, "period_ms": 100, "accepted": m.get("values", {})}
                self.sock.sendall((json.dumps(out) + "\n").encode())
        except OSError:
            pass


class Link(unittest.TestCase):
    def setUp(self):
        with socket.create_server(("127.0.0.1", 0)) as s:
            self.port = s.getsockname()[1]
        self.said = []
        self.gateway = FlexGateway(self.port, lambda *a: self.said.append(a))
        self.addCleanup(self.gateway.srv.close)

    def guest(self, protocol):
        g = Guest(self.port, protocol)
        self.addCleanup(g.sock.close)
        for _ in range(250):
            if self.gateway.connected():
                return g
            threading.Event().wait(0.02)
        self.fail("no hello")

    def test_a_term_is_handed_on_and_nothing_of_it_is_kept_or_logged(self):
        g = self.guest(3)
        self.gateway.set_vss({AT: 1.25})
        self.assertEqual(self.gateway.desired_vss, {AT: 1.25})
        self.said.clear()
        self.gateway.set_vss({AT: 42.506}, term_ms=2000)
        self.assertEqual((g.asked[-1]["term_ms"], g.asked[-1]["values"]), (2000, {AT: 42.506}))
        self.assertEqual(self.gateway.desired_vss, {})   # or a stand-in that restarts would be given an old place for ever
        self.assertTrue(self.said)
        self.assertNotIn("42.5", repr(self.said))

    def test_no_link_is_not_an_old_image(self):
        with self.assertRaisesRegex(GatewayDown, "not connected"):
            self.gateway.set_vss({AT: 42.506}, term_ms=2000)

    def test_a_stand_in_without_terms_is_refused(self):
        g = self.guest(2)
        with self.assertRaisesRegex(GatewayDown, "newer image"):
            self.gateway.set_vss({AT: 42.506}, term_ms=2000)
        self.assertFalse([m for m in g.asked if m["op"] == "vss"])
        self.gateway.set_vss({AT: 1.25})             # as before
        self.assertEqual(self.gateway.desired_vss, {AT: 1.25})


if __name__ == "__main__":
    unittest.main()
