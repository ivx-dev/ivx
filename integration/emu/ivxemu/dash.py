"""ivxemu.dash: the demo's dashboard on the laptop. It drives the car of a test unit's probe: a drive from the car's planned
route or a GPX file, the car's state and doors, a few moments, and what the car holds, read back; and it says what the car
did by itself (Nina opening the roof). Python's own library and the machine's ssh only; it listens on 127.0.0.1 alone.
    python3 -I -m ivxemu.dash --wifi NAME --cable ADDRESS --key FILE      (the probe, through ssh)
    python3 -I -m ivxemu.dash --standin 127.0.0.1:7799                    (a stand-in of it: ivxemu.probe_standin)
It never sends what a person says or a key, and logs no place: the route stays in the page and in the file it is saved to.
"""
import argparse
import base64
import hashlib
import html
import json
import math
import select
import shlex
import signal
import socket
import subprocess
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import drive as d
from . import ride
from .gateway import FlexGateway, GatewayDown
from .player import Player

HERE = Path(__file__).parent
TERM_MS = 3000          # a moment's values go by themselves when the dashboard dies: the car as at the start
KEEP_S = 1.0            # the moments renewed, and what the car holds read, so often
LIT_S = 8               # a tile the car changed by itself is lit so long
OURS_S = 4              # what the dashboard released is its own doing for so long
CRUISE = 1.3            # a planned route's cruise speed against its mean: the mean has its corners and stops in it
STAND_S = 2.5
LARGEST = 16 << 20      # bytes a POST may carry           # before a drive, the car stands parked at its first point: Navigation has a fix there

# the moments: values laid over the car's; each goes with one button, or all with "the car as at the start"
MOMENTS = {
    "cold": ("A cold cabin", {"Vehicle.Exterior.AirTemperature": -8.0, "Vehicle.Cabin.HVAC.AmbientAirTemperature": 4.0}),
    "rain": ("Rain", {"Vehicle.Body.Raindetection.Intensity": 60, "Vehicle.Body.Windshield.Front.Wiping.Mode": "MEDIUM"}),
    "busy": ("A busy road", {"Vehicle.ADAS.ABS.IsEngaged": True, "Vehicle.ADAS.ESC.IsEngaged": True,
                             "Vehicle.Body.Raindetection.Intensity": 80, "Vehicle.Body.Windshield.Front.Wiping.Mode": "FAST"}),
    "door": ("A door open while driving", {"Vehicle.Cabin.Door.Row2.PassengerSide.IsOpen": True}),
    "tunnel": ("A tunnel, no fix", {d.FIX: "NONE"}),
}

# the Car page, in groups of short names, of what something in the car uses: (group, short, full name, path, unit, watch).
# watch: a change the dashboard did not make is said ("Roof: opened to 40% by the car")
CAR = [
    ("", "Speed", "Speed", d.SPEED, "km/h", False),
    ("Doors", "driver", "Driver's door", "Vehicle.Cabin.Door.Row1.DriverSide.IsOpen", "door", True),
    ("Doors", "passenger", "Passenger's door", "Vehicle.Cabin.Door.Row1.PassengerSide.IsOpen", "door", True),
    ("Doors", "rear left", "Rear left door", "Vehicle.Cabin.Door.Row2.DriverSide.IsOpen", "door", True),
    ("Doors", "rear right", "Rear right door", "Vehicle.Cabin.Door.Row2.PassengerSide.IsOpen", "door", True),
    ("Doors", "trunk", "Trunk", "Vehicle.Body.Trunk.Rear.IsOpen", "door", True),
    ("Doors", "hood", "Hood", "Vehicle.Body.Hood.IsOpen", "door", True),
    ("Windows", "driver", "Driver's window", "Vehicle.Cabin.Door.Row1.DriverSide.Window.Position", "%", True),
    ("Windows", "passenger", "Passenger's window", "Vehicle.Cabin.Door.Row1.PassengerSide.Window.Position", "%", True),
    ("Windows", "rear left", "Rear left window", "Vehicle.Cabin.Door.Row2.DriverSide.Window.Position", "%", True),
    ("Windows", "rear right", "Rear right window", "Vehicle.Cabin.Door.Row2.PassengerSide.Window.Position", "%", True),
    ("Windows", "roof", "Roof", "Vehicle.Cabin.Sunroof.Position", "%", True),
    ("Climate", "outside", "Outside", "Vehicle.Exterior.AirTemperature", "°C", False),
    ("Climate", "cabin", "Cabin", "Vehicle.Cabin.HVAC.AmbientAirTemperature", "°C", True),
    ("Climate", "humidity", "Humidity", "Vehicle.Cabin.HVAC.AmbientAirHumidity", "%", False),
    ("Road", "moving", "Moving", d.MOVING, "", False), ("Road", "fix", "Fix", d.FIX, "", False),
    ("Road", "ABS", "ABS", "Vehicle.ADAS.ABS.IsEngaged", "on", False),
    ("Road", "EBA", "EBA", "Vehicle.ADAS.EBA.IsEngaged", "on", False),
    ("Road", "ESC", "ESC", "Vehicle.ADAS.ESC.IsEngaged", "on", False),
    ("Road", "rain", "Rain", "Vehicle.Body.Raindetection.Intensity", "%", False),
    ("Road", "wiper", "Wiper", "Vehicle.Body.Windshield.Front.Wiping.Mode", "", False),
]
ORDER = {p: i for i, (_, _, _, p, _, _) in enumerate(CAR)}
SHORT = {p: (full, unit, watch) for _, _, full, p, unit, watch in CAR}
# the fixed list: what the dashboard reads, and besides a drive's own signals, all it may send (the Pi's link takes any)
READ = (*(p for _, _, _, p, _, _ in CAR), "Vehicle.Cabin.Seat.Row1.DriverSide.IsOccupied")
MAY_SEND = frozenset(READ) | frozenset(d.SIGNALS)
REST = {d.SPEED: 0.0, d.MOVING: False}    # after a drive the car stands, whatever was read while it drove



def decode(poly, digits=6):
    """An encoded polyline's (lat, lon) pairs."""
    pts, i, lat, lon, f = [], 0, 0, 0, 10 ** digits
    while i < len(poly):
        for which in (0, 1):
            shift = result = 0
            while True:
                b = ord(poly[i]) - 63
                i += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            v = ~(result >> 1) if result & 1 else result >> 1
            if which == 0:
                lat += v
            else:
                lon += v
        pts.append((lat / f, lon / f))
    return pts


def gpx_text(points, name="the planned route"):
    """points: drive.Point; a height where it has one."""
    rows = "".join(f'<trkpt lat="{p.lat:.6f}" lon="{p.lon:.6f}">' + (f"<ele>{p.ele:.1f}</ele>" if p.ele is not None else "")
                   + "</trkpt>" for p in points)
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="1.1" creator="ivxemu.dash" '
            f'xmlns="http://www.topografix.com/GPX/1/1"><trk><name>{html.escape(name)}</name><trkseg>{rows}</trkseg></trk></gpx>\n')


def shape(points):
    """The line's shape in 0..1 (north up, the same scale both ways)."""
    lat0 = sum(p.lat for p in points) / len(points)
    xs = [p.lon * math.cos(math.radians(lat0)) for p in points]
    ys = [p.lat for p in points]
    span = max(max(xs) - min(xs), max(ys) - min(ys)) or 1
    return [[round((x - min(xs)) / span, 4), round(1 - (y - min(ys)) / span, 4)] for x, y in zip(xs, ys)]


def what_it_did(path, was, now):
    """In words, a change the car made by itself: "opened", "shut", "opened to 40%", "now 21 °C"."""
    _, unit, _ = SHORT[path]
    if unit == "door":
        return "opened" if now else "shut"
    if unit == "%":
        if not now:
            return "closed"
        return f"opened to {now:g}%" if (was or 0) < now else f"closed to {now:g}%"
    if unit == "°C":
        return f"now {now:g} °C"
    return f"now {now}"


# ---- the ways to the car ------------------------------------------------------------------

SSH_WORDS = (("Permission denied", "the car does not know this laptop's key"),
             ("Host key verification failed", "the car's key is not the one pinned for it"),
             ("REMOTE HOST IDENTIFICATION HAS CHANGED", "the car's key is not the one pinned for it"),
             ("Could not resolve", "not found"), ("timed out", "no answer"), ("No route", "not reachable"),
             ("refused", "refused"))


class Ways:
    """Tried in their order each time the link is down: Wi-Fi first, then the cable. Called by the gateway's dial; it
    says which way it has, and why each other one failed, in words without an address."""

    def __init__(self, ways, key=None, user="ivx-probe", known=None, alias="ivx-probe-unit"):
        self.ways, self.key, self.user, self.known, self.alias = ways, key, user, known, alias
        self.now, self.why = None, {}
        self.procs = []

    def __call__(self):
        for label, kind, target in self.ways:
            try:
                conn = self._standin(target) if kind == "standin" else self._ssh(label, target)
            except OSError as e:
                conn, self.why[label] = None, self._words(str(e))
            if conn:
                self.now, self.why = label, {}
                return conn
        self.now = None
        time.sleep(2)
        return None

    @staticmethod
    def _words(text):
        return next((w for k, w in SSH_WORDS if k.lower() in text.lower()), "no answer")

    def _standin(self, target):
        host, _, port = target.rpartition(":")
        return socket.create_connection((host, int(port)), timeout=2)

    def _ssh(self, label, host):
        """ssh's stdin and stdout on one end of a socket pair; the gateway gets the other. The probe's forced command
        relays it to the probe's socket. One host key for both ways (HostKeyAlias), pinned on the cable's first use."""
        mine, its = socket.socketpair()
        cmd = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=4", "-o", "ServerAliveInterval=2",
               "-o", "ServerAliveCountMax=2", "-o", "ControlMaster=no", "-o", "ControlPath=none",
               "-o", "ClearAllForwardings=yes", "-o", "ForwardAgent=no", "-o", f"HostKeyAlias={self.alias}",
               "-o", "StrictHostKeyChecking=" + ("accept-new" if label == "cable" else "yes")]
        if self.known:
            cmd += ["-o", f"UserKnownHostsFile={self.known}"]
        if self.key:
            cmd += ["-o", "IdentitiesOnly=yes", "-i", self.key]
        proc = subprocess.Popen(cmd + [f"{self.user}@{host}"], stdin=its, stdout=its, stderr=subprocess.PIPE)
        its.close()
        end = time.monotonic() + 8
        while time.monotonic() < end:                # the probe's hello comes first, unasked
            if select.select([mine], [], [], 0.2)[0]:
                if mine.recv(1, socket.MSG_PEEK):
                    self.procs = [p for p in self.procs if p.poll() is None] + [proc]
                    return mine
                break
            if proc.poll() is not None:
                break
        proc.kill()
        err = proc.communicate(timeout=2)[1].decode(errors="replace")
        mine.close()
        self.why[label] = self._words(err)
        return None


class Mixer:
    """The player's gateway: its samples go out with the moments laid over them, and what was sent is kept for the page.
    A sample, a renewal of the moments and a release are merged and sent one at a time, under the one lock: a renewal
    copied before a release and sent after it would leave the car with a moment's value whose term then runs out."""

    def __init__(self, gw, held=dict):
        self.gw, self.over, self.sent, self.lock = gw, {}, {}, threading.RLock()
        self.held = held                 # what the car holds now, before the dashboard's first value of a path
        self.before = {}                 # path -> what the car held before the dashboard's first value of it
        self.released = {}               # path -> until when its return to the start is the dashboard's doing
        self.set_back = {}               # path -> what its release set again (None: let go)

    def set_vss(self, values, term_ms=0):
        wrong = sorted(p for p in values if p not in MAY_SEND)
        if wrong:
            raise GatewayDown(f"{len(wrong)} signals are not the dashboard's to send, {wrong[0]} the first")
        with self.lock:
            values = {**values, **{p: v for p, v in self.over.items() if p in values}}
            held = self.held() if any(p not in self.before for p in values) else {}
            now = time.monotonic()
            for p in values:             # what was read of the car is up to a second old: a path released since was set back
                was = self.set_back.get(p) if self.released.get(p, 0) > now else held.get(p)
                self.before.setdefault(p, REST.get(p, was))
            self.sent.update(values)
            return self.gw.set_vss(values, term_ms)

    def renew(self, term_ms):
        """The moments sent again, so that their term does not run out while they are on."""
        with self.lock:
            if self.over:
                self.gw.set_vss(dict(self.over), term_ms)

    def heard(self, paths, ms=1000):
        return self.gw.heard(paths, ms)

    def release(self, paths=None, can=False):
        """What the car held before is set again, for good; a path it held nothing for is let go. Releasing alone leaves
        the car with no value: a door that is neither open nor shut (ivx-image, 1 January 2027)."""
        until = time.monotonic() + OURS_S
        with self.lock:
            paths = [p for p in (paths if paths is not None else list(self.sent)) if p not in self.over]
            back = {p: self.before[p] for p in paths if self.before.get(p) is not None}
            gone = [p for p in paths if p not in back]
            for p in paths:
                self.sent.pop(p, None)
                self.before.pop(p, None)
                self.released[p] = until
                self.set_back[p] = back.get(p)
            if back:
                self.gw.set_vss(back)
            return self.gw.release(gone) if gone else {}

    def ours(self, path, value):
        with self.lock:
            return (path in self.sent and self.sent[path] == value) or self.released.get(path, 0) > time.monotonic()


class Probe:
    """The probe's ops: read, car, route (probe_standin.py's lines)."""
    route = True

    def place(self):
        """The probe has no op for the car's place."""
        return None

    def __init__(self, gw):
        self.gw = gw

    def read(self):
        return self.gw.request({"op": "read"}).get("values") or {}

    def car(self, state):
        return self.gw.request({"op": "car", "state": state}).get("state")

    def planned(self):
        """(points, km/h or None), or words why there is none."""
        r = self.gw.request({"op": "route"}, timeout=10)
        if not r.get("planned"):
            return "No route is planned in the car: plan one on its screen, or open a GPX file."
        return [d.Point(la, lo) for la, lo in decode(r["polyline"], r.get("digits", 6))], None


def route_by_command(cmd):
    """A command that prints one line: {"ok":true,"number":N,"points":P,"distance_m":D,"duration_s":S,"parts":[polyline of
    6 digits, ...]}, each part's first point absolute; or {"ok":false,"why":"words"}. (points, km/h), or words why not.
    Nothing of it is logged: it is the owner's own way."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        got = json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return "The car's route could not be read."
    if not got.get("ok"):
        return str(got.get("why") or "The car's route could not be read.")[:200]
    points = []
    for part in got.get("parts") or []:
        pts = decode(part, 6)
        points += pts[1:] if points and pts and pts[0] == points[-1] else pts
    if len(points) < 2:
        return "The car's route has fewer than two points."
    dist, dur = got.get("distance_m") or 0, got.get("duration_s") or 0
    return [d.Point(la, lo) for la, lo in points], (dist / dur * 3.6 if dist > 0 and dur > 0 else None)


class PiToday(Probe):
    """The test Pi until its probe is there (ivx-image, 1 January 2027): its gateway's own lines through a tunnel on this
    PC. No read: the gateway's state, sent once a second, holds what it publishes (its made-up place too: never taken).
    The car's word by ivx-image's script. No route."""
    route = False

    def __init__(self, gw, car_tool, route_command=None):
        super().__init__(gw)
        self.car_tool, self.route_command = car_tool, route_command
        self.route = bool(route_command)

    def planned(self):
        return route_by_command(self.route_command)

    def read(self):
        vss = self.gw.last.get("vss") or {}
        return {p: vss.get(p) for p in READ}

    def place(self):
        """Not taken: the gateway's made-up place is not ours to read (above). The ride starts where the dashboard's
        last drive left the car."""
        return None

    def car(self, state):
        r = subprocess.run([self.car_tool, state], capture_output=True, text=True, timeout=20)
        if r.returncode:
            raise GatewayDown("the car's state was not taken: " + (r.stderr.strip().splitlines() or ["no answer"])[-1][:80])
        return r.stdout.strip()


class Dash:
    def __init__(self, gw, ways, keep=True, link=None):
        self.gw, self.ways = gw, ways
        self.link = link or Probe(gw)
        self.mix = Mixer(gw, lambda: self.held)
        self.route, self.route_name, self.kmh, self.rate = None, "", 50.0, 1.0
        self.route_v = 0
        self.player, self.said = None, ""
        self.moments = set()
        self.car = "parked"
        self.held, self.changed, self.did, self.lit = {}, {}, [], {}
        self.up = False
        if keep:
            threading.Thread(target=self._keep, daemon=True, name="dash-keep").start()

    # ---- once a second: the moments renewed, what the car holds read, what it did by itself said ----------------
    def _keep(self):
        while True:
            self.tick()
            time.sleep(KEEP_S)

    def tick(self, now=None):
        now = now if now is not None else time.time()
        self.up = self.gw.connected()
        if not self.up:
            return
        try:
            self.mix.renew(TERM_MS)
            held = self.link.read()
        except GatewayDown as e:
            self.said, self.up = str(e), False
            return
        for p, v in held.items():
            if p in self.held and self.held[p] != v:
                self.changed[p] = now
                if p in SHORT and SHORT[p][2] and not self.mix.ours(p, v):
                    self.lit[p] = now + LIT_S
                    self.did.insert(0, {"path": p, "words": f"{SHORT[p][0]}: {what_it_did(p, self.held[p], v)} by the car",
                                        "at": time.strftime("%H:%M:%S", time.localtime(now))})
                    del self.did[5:]
        self.held = held

    def moment(self, key, on):
        _, values = MOMENTS[key]
        with self.mix.lock:              # one at a time with a sample or a renewal
            if on:                       # through the mixer: what the car held before is kept, to be set again
                self.mix.set_vss(values, TERM_MS)
                self.moments.add(key)
                self.mix.over.update(values)
            else:
                self.moments.discard(key)
                for p in values:
                    if not any(p in MOMENTS[k][1] for k in self.moments):
                        self.mix.over.pop(p, None)
                self.mix.release([p for p in values if p not in self.mix.over])

    def at_start(self):
        """The car as at the start: no moment, no drive, parked."""
        self.stop()
        end = time.monotonic() + 5
        while self.player and not self.player.over() and time.monotonic() < end:
            time.sleep(0.05)             # its last sample must not come after the start is set
        for k in list(self.moments):
            self.moment(k, False)
        self.mix.release(None)
        self.set_car("parked")

    def set_car(self, state):
        self.car = self.link.car(state) or self.car

    # ---- the drive ----------------------------------------------------------------
    def take_route(self):
        if not self.link.route:
            self.said = "The car gives no route yet: open a GPX file."
            return
        got = self.link.planned()
        if isinstance(got, str):
            self.said = got
            return
        self.route, kmh = got
        self.route_v += 1
        self.route_name = "the car's planned route"
        if kmh:                          # its mean is with corners and stops: the cruise above it
            self.kmh = round(min(max(kmh * CRUISE, 20), 130) / 5) * 5
        km = d.Line(self.route, self.route_name, self.kmh).m[-1] / 1000
        self.said = f"The car's planned route: {km:.1f} km, cruising at {self.kmh:g} km/h."

    def open_gpx(self, text, name):
        self.route = [d.Point(p.lat, p.lon, p.ele) for p in d.points_of(text, "the GPX file")]   # in memory, no file
        self.route_v += 1
        self.route_name = name
        self.said = f"{name}: {len(self.route)} points."

    def play(self):
        if not self.route:
            self.said = "No route yet: take the car's, or open a GPX file."
            return
        if self.player and not self.player.over():
            self.player.pause(False)
            return
        way, (how, m) = ride.from_here(self.route, self.here())           # from where the car is, no jump
        self.said = {"on": "From where the car is.", "back": "The car is at the route's end already: the way back.",
                     "far": f"The car is {m / 1000:.1f} km from the route: it starts at the route's start.",
                     "start": ""}[how]
        timed, _, _ = ride.timed(way, ride.Car(kmh=self.kmh))             # corners, hills, setting off and stopping
        line = d.Line(timed, self.route_name, self.kmh)
        self.player = Player(self.mix, d.Drive(line, kmh=self.kmh), self.set_car, rate=self.rate)
        threading.Thread(target=self._stand_then_drive, args=(self.player,), daemon=True, name="dash-play").start()

    def here(self):
        """The car's place now: the car's own word, else where the dashboard's last drive left it."""
        p = self.link.place() if hasattr(self.link, "place") else None
        if p:
            return p
        if self.player:
            v = self.player.drive.samples[self.player.at].values
            return v.get(d.LAT), v.get(d.LON)
        return None

    def _stand_then_drive(self, player):
        """Parked at the first point for a while, so that Navigation has a fix there, then the drive."""
        first = {**player.drive.samples[0].values, d.SPEED: 0.0, d.MOVING: False}
        try:
            self.set_car("parked")
            end = time.monotonic() + STAND_S
            while time.monotonic() < end and not player._stop:
                self.mix.set_vss(first, TERM_MS)
                time.sleep(0.5)
        except GatewayDown as e:
            self.said = str(e)
            return
        if player._stop:
            player._change("stopped")    # stopped while it stood: it never drove
            return
        player.run(lambda why: setattr(self, "said", why) if why else None)

    def pause(self):
        if self.player:
            self.player.pause(True)

    def stop(self):
        if self.player and not self.player.over():
            self.player.stop()

    def pace(self, rate):
        self.rate = min(max(rate, 0.25), 16)
        if self.player and not self.player.over():
            self.player.pace(self.rate)

    # ---- what the page shows ------------------------------------------------------
    def state(self):
        now = time.time()
        drive = {"state": "none"}
        if self.player:
            s = self.player.drive.samples[self.player.at]
            total = self.player.drive.samples[-1]
            drive = {"state": self.player.state, "t": s.t, "of": total.t, "m": s.m, "total_m": total.m,
                     "at": s.n / max(1, len(self.player.drive.samples) - 1), "kmh": s.values.get(d.SPEED),
                     "pos": [s.values.get(d.LAT), s.values.get(d.LON), s.values.get(d.HEADING)]}
        held, sent = self.held, dict(self.mix.sent)
        paths = [p for p in set(held) | set(sent) if not p.startswith(d.PLACE) or p == d.FIX]
        paths.sort(key=lambda p: (-self.changed.get(p, 0), ORDER.get(p, len(ORDER)), p))
        rows = [{"name": SHORT[p][0] if p in SHORT else p, "unit": SHORT[p][1] if p in SHORT else "",
                 "sent": sent.get(p), "held": held.get(p), "fresh": now - self.changed.get(p, 0) < LIT_S} for p in paths]
        w = self.ways
        return {"link": {"up": self.up, "way": w.now, "why": w.why, "ways": [label for label, _, _ in w.ways],
                         "unit": getattr(self, "unit", "the car")},
                "car": self.car, "values": {p: held.get(p) for p in READ}, "route_op": self.link.route,
                "cards": [[group, short, p, unit] for group, short, _, p, unit, _ in CAR],
                "lit": [p for p, until in self.lit.items() if until > now], "did": self.did,
                "moments": {k: {"name": MOMENTS[k][0], "on": k in self.moments} for k in MOMENTS},
                "route": {"name": self.route_name, "shape": shape(self.route) if self.route else [],
                          "points": len(self.route or []), "v": self.route_v},
                "car_says_place": bool(self.link.place()) if hasattr(self.link, "place") else False,
                "kmh": self.kmh, "rate": self.rate, "drive": drive, "holds": rows, "said": self.said}


def hosts(port):
    """The names the page may be asked by: a page elsewhere that points its own name at 127.0.0.1 (DNS rebinding)
    asks by its own name, and gets nothing (revisor, 1 Jan 2027)."""
    return {f"127.0.0.1:{port}", f"localhost:{port}"}


def csp(page):
    """The page's own script by its hash, scripts and styles from here, OpenStreetMap's tiles, in no frame."""
    i = page.index(b"<script>") + len(b"<script>")
    sha = base64.b64encode(hashlib.sha256(page[i:page.index(b"</script>", i)]).digest()).decode()
    return ("default-src 'self'; script-src 'self' 'sha256-" + sha + "'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: https://tile.openstreetmap.org; connect-src 'self'; frame-ancestors 'none'; "
            "base-uri 'none'; form-action 'none'")


def handler(dash, port):
    allowed = hosts(port)

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):       # nothing of the route or the car in a log
            pass

        def _send(self, code, body, kind="application/json", extra=None):
            data = body if isinstance(body, bytes) else body.encode()
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _ours(self):
            """Asked by one of our names; a POST's Origin, when there, one of them too."""
            if self.headers.get("Host") not in allowed:
                return False
            o = self.headers.get("Origin")
            return self.command != "POST" or o is None or o.removeprefix("http://") in allowed and o.startswith("http://")

        def do_GET(self):
            if not self._ours():
                return self._send(403, "{}")
            if self.path == "/":
                page = (HERE / "dash.html").read_bytes()
                return self._send(200, page, "text/html; charset=utf-8", {"Content-Security-Policy": csp(page)})
            if self.path.startswith("/vendor/"):     # leaflet and leaflet-gpx, beside the page (dash-vendor/README)
                base = (HERE / "dash-vendor").resolve()
                f = (base / self.path.removeprefix("/vendor/").split("?")[0]).resolve()
                kinds = {".js": "text/javascript", ".css": "text/css", ".png": "image/png"}
                if base in f.parents and f.is_file() and f.suffix in kinds:
                    return self._send(200, f.read_bytes(), kinds[f.suffix])
                return self._send(404, "{}")
            if self.path == "/api/state":
                return self._send(200, json.dumps(dash.state()))
            if self.path.split("?")[0] == "/api/route.gpx" and dash.route:
                return self._send(200, gpx_text(dash.route), "application/gpx+xml",
                                  {"Content-Disposition": 'attachment; filename="route.gpx"'})
            return self._send(404, "{}")

        def do_POST(self):
            if not self._ours():
                return self._send(403, "{}")         # another page in the browser neither reads nor drives the car
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._send(400, "{}")
            if not 0 <= length <= LARGEST:
                return self._send(413, "{}")         # a GPX of a long day is some MB; nothing the page sends is more
            body = self.rfile.read(length)
            ask = json.loads(body or b"{}")
            try:
                what = self.path.removeprefix("/api/")
                if what == "route":
                    dash.take_route()
                elif what == "gpx":
                    dash.open_gpx(ask.get("text", ""), ask.get("name", "a GPX file")[:80])
                elif what in ("play", "pause", "stop"):
                    getattr(dash, what)()
                elif what == "pace":
                    dash.pace(float(ask.get("rate", 1)))
                elif what == "kmh":
                    dash.kmh = min(max(float(ask.get("kmh", 50)), 10), 130)
                elif what == "car":
                    dash.set_car(ask.get("state"))
                elif what == "moment":
                    dash.moment(ask.get("key"), bool(ask.get("on")))
                elif what == "start":
                    dash.at_start()
                else:
                    return self._send(404, "{}")
            except (GatewayDown, d.Refused, ValueError, KeyError) as e:
                dash.said = str(e)
            return self._send(200, json.dumps(dash.state()))
    return H


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--wifi", metavar="NAME", help="the unit's name on Wi-Fi (mDNS), tried first")
    p.add_argument("--cable", metavar="ADDRESS", help="the unit's address on the laptop's cable, tried second")
    p.add_argument("--key", metavar="FILE", help="the probe's own private key on this laptop")
    p.add_argument("--known-hosts", metavar="FILE", help="where the unit's host key is pinned")
    p.add_argument("--standin", metavar="HOST:PORT", help="a stand-in of the probe that listens, instead")
    p.add_argument("--pi-today", metavar="HOST:PORT", help="the test Pi's gateway through a tunnel on this PC, until its probe")
    p.add_argument("--car-tool", metavar="FILE", help="with --pi-today: what tells the Pi's made-up car its state")
    p.add_argument("--route-command", metavar="COMMAND", help="with --pi-today: prints the car's planned route as one line")
    p.add_argument("--port", type=int, default=8788, help="the page's port on 127.0.0.1")
    p.add_argument("--no-browser", action="store_true")
    a = p.parse_args(argv)
    ways = [("stand-in", "standin", a.standin)] if a.standin else [("this PC", "standin", a.pi_today)] if a.pi_today else \
        [*([("Wi-Fi", "ssh", a.wifi)] if a.wifi else []), *([("cable", "ssh", a.cable)] if a.cable else [])]
    if not ways:
        p.error("give --wifi and --cable, --standin, or --pi-today with --car-tool")
    if a.pi_today and not a.car_tool:
        p.error("--pi-today needs --car-tool")
    w = Ways(ways, key=a.key, known=a.known_hosts)
    gw = FlexGateway(None, lambda source, kind, detail: None, dial=w, restore=False)
    link = PiToday(gw, a.car_tool, a.route_command and shlex.split(a.route_command)) if a.pi_today else None
    dash = Dash(gw, w, link=link)
    dash.unit = "the Pi" if a.pi_today else "the car"

    def leave(*_):                       # as at the start, parked: nothing else does it on the Pi today
        try:
            dash.at_start()
        finally:
            raise SystemExit(0)
    signal.signal(signal.SIGTERM, leave)
    signal.signal(signal.SIGINT, leave)              # Ctrl-C as well
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), handler(dash, a.port))
    if not a.no_browser:
        webbrowser.open(f"http://127.0.0.1:{a.port}/")
    srv.serve_forever()


if __name__ == "__main__":
    main()
