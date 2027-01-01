"""ivxemu.probe_standin: a stand-in of the Pi's probe (ivx-flexgw-sim behind ssh), for the dashboard's tests and pictures.
Python's own library only. It speaks the gateway's lines (gateway.py) and the probe's three more:
  read   the values as the Databroker holds them (here: as this stand-in holds them), so sent and held are not confused
  route  the planned route: number, points, polyline (6 digits); a made-up one, or none
  car    parked | ready | driving, as the unit's State Management is told
and one of its own, never the probe's: as_car, the car changing a value by itself (Nina opening the roof), for tests.
It holds no place of anyone: its route is made up, near 0, 0.
    python3 -I -m ivxemu.probe_standin --listen 127.0.0.1:7799 [--no-route]
"""
import argparse
import json
import math
import socket
import threading
import time

# the signals something in the car uses (nina-car's rules, the plugins), with what a parked car says at the start
START = {
    "Vehicle.Speed": 0.0, "Vehicle.IsMoving": False,
    "Vehicle.CurrentLocation.Latitude": None, "Vehicle.CurrentLocation.Longitude": None,
    "Vehicle.CurrentLocation.Heading": None, "Vehicle.CurrentLocation.GNSSReceiver.FixType": "NONE",
    "Vehicle.CurrentLocation.Altitude": None, "Vehicle.CurrentLocation.Timestamp": None,
    "Vehicle.CurrentLocation.HorizontalAccuracy": None, "Vehicle.CurrentLocation.VerticalAccuracy": None,
    "Vehicle.Cabin.Door.Row1.DriverSide.IsOpen": False, "Vehicle.Cabin.Door.Row1.PassengerSide.IsOpen": False,
    "Vehicle.Cabin.Door.Row2.DriverSide.IsOpen": False, "Vehicle.Cabin.Door.Row2.PassengerSide.IsOpen": False,
    "Vehicle.Body.Trunk.Rear.IsOpen": False, "Vehicle.Body.Hood.IsOpen": False,
    "Vehicle.Cabin.Door.Row1.DriverSide.Window.Position": 0, "Vehicle.Cabin.Door.Row1.PassengerSide.Window.Position": 0,
    "Vehicle.Cabin.Door.Row2.DriverSide.Window.Position": 0, "Vehicle.Cabin.Door.Row2.PassengerSide.Window.Position": 0,
    "Vehicle.Cabin.Sunroof.Position": 0,
    "Vehicle.Exterior.AirTemperature": 12.0, "Vehicle.Cabin.HVAC.AmbientAirTemperature": 19.0,
    "Vehicle.Cabin.HVAC.AmbientAirHumidity": 45.0,
    "Vehicle.ADAS.ABS.IsEngaged": False, "Vehicle.ADAS.EBA.IsEngaged": False, "Vehicle.ADAS.ESC.IsEngaged": False,
    "Vehicle.Body.Raindetection.Intensity": 0, "Vehicle.Body.Windshield.Front.Wiping.Mode": "OFF",
    "Vehicle.Cabin.Seat.Row1.DriverSide.IsOccupied": True,
}
CARS = ("parked", "ready", "driving")
READ = tuple(p for p in START if not p.startswith("Vehicle.CurrentLocation.") or p.endswith("FixType"))


def encode(points, digits=6):
    """An encoded polyline (Google's form) of (lat, lon) pairs."""
    out, last = [], (0, 0)
    f = 10 ** digits
    for lat, lon in points:
        now = (round(lat * f), round(lon * f))
        for v in (now[0] - last[0], now[1] - last[1]):
            v = ~(v << 1) if v < 0 else v << 1
            while v >= 0x20:
                out.append(chr((0x20 | (v & 0x1F)) + 63))
                v >>= 5
            out.append(chr(v + 63))
        last = now
    return "".join(out)


def made_up_route():
    """A made-up way of about 4 km near 0, 0: nobody's place."""
    pts = []
    for i in range(61):
        k = i / 60
        pts.append((0.002 + 0.03 * k + 0.002 * math.sin(k * 7), 0.004 + 0.012 * math.sin(k * 3.1) + 0.006 * k))
    return pts


class Standin:
    def __init__(self, route=True):
        self.lock = threading.Lock()
        self.held = dict(START)
        self.terms = {}                  # path -> monotonic deadline
        self.car = "parked"
        self.route = made_up_route() if route else None
        self.published = 0

    def expire(self):
        now = time.monotonic()
        with self.lock:
            for p, t in list(self.terms.items()):
                if t < now:
                    self.held[p] = START.get(p)
                    del self.terms[p]

    def answer(self, m):
        op, seq = m.get("op"), m.get("seq", 0)
        self.expire()
        with self.lock:
            if op == "hello":
                return {"op": "hello", "seq": seq, "protocol": 3, "feed": True, "period_ms": 100,
                        "broker": {"connected": True, "leaves": len(START), "version": "stand-in"},
                        "catalog": {"vss": len(START), "vss_sha256": "standin"}, "vss": {},
                        "actuators": {"provide": True, "echo": True}}
            if op == "catalog":
                return {"op": "catalog", "seq": seq, "sha256": "standin",
                        "leaves": [{"path": p, "type": type(v).__name__} for p, v in START.items()]}
            if op == "vss":
                values, term = m.get("values") or {}, m.get("term_ms") or 0
                accepted = {p: v for p, v in values.items() if p in START}
                for p, v in accepted.items():
                    self.held[p] = v
                    if term:
                        self.terms[p] = time.monotonic() + term / 1000
                    else:
                        self.terms.pop(p, None)
                self.published += len(accepted)
                return {"op": "ack", "seq": seq, "accepted": accepted, "rejected": {}, "clamped": {},
                        "unknown": [p for p in values if p not in START]}
            if op == "release":
                paths = list(START) if m.get("all") else m.get("paths") or []
                for p in paths:
                    self.held[p] = START.get(p)
                    self.terms.pop(p, None)
                return {"op": "ack", "seq": seq}
            if op == "read":             # its own fixed list: it is asked for no path
                return {"op": "read", "seq": seq, "values": {p: self.held.get(p) for p in READ}}
            if op == "route":
                if not self.route:
                    return {"op": "route", "seq": seq, "planned": False}
                return {"op": "route", "seq": seq, "planned": True, "number": 1, "points": len(self.route),
                        "polyline": encode(self.route), "digits": 6}
            if op == "car":
                if "state" in m and m["state"] not in CARS:
                    return {"op": "error", "seq": seq, "error": "car is parked, ready or driving"}
                self.car = m.get("state", self.car)
                return {"op": "car", "seq": seq, "state": self.car}
            if op == "as_car":           # the stand-in's alone, for tests and pictures: the car changes it by itself
                self.held.update({p: v for p, v in (m.get("values") or {}).items() if p in START})
                return {"op": "ack", "seq": seq}
            if op in ("heard",):
                return {"op": "heard", "seq": seq, "heard": []}
            if op in ("feed", "actuators", "state"):
                return {"op": "state", "seq": seq, "published": self.published}
            return {"op": "error", "seq": seq, "error": f"unknown op {op}"}


def serve(conn, standin):
    buf = b""
    conn.sendall((json.dumps(standin.answer({"op": "hello", "seq": 0})) + "\n").encode())
    while True:
        chunk = conn.recv(1 << 16)
        if not chunk:
            return
        buf += chunk
        *lines, buf = buf.split(b"\n")
        for line in lines:
            if line.strip():
                conn.sendall((json.dumps(standin.answer(json.loads(line))) + "\n").encode())


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--listen", default="127.0.0.1:7799")
    p.add_argument("--no-route", action="store_true")
    a = p.parse_args(argv)
    host, _, port = a.listen.rpartition(":")
    standin = Standin(route=not a.no_route)
    srv = socket.create_server((host, int(port)))
    while True:
        conn, _ = srv.accept()
        threading.Thread(target=serve, args=(conn, standin), daemon=True).start()


if __name__ == "__main__":
    main()
