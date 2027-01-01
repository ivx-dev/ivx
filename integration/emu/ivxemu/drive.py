"""ivxemu.drive: a drive written as GPX, reckoned into the car's signals. It sends nothing (ivxemu.player does) and reads no clock.

    line = read_gpx(path)                          the points, with times when the file has them
    drive = Drive(line, scenario(path), hz=1)      every sample of it, before the first is sent
    drive.samples[i].values                        {VSS path: value; None: the signal has no value}

The same file, scenario, hz and seed are the same samples to the byte. The place, the speed and the heading are one reckoning:
the speed is the way made along the line since the last sample, the heading is the line's.

A scenario is a text file, a line each, # begins a remark:

    seed 7
    scatter 4                               the receiver's scatter in metres, over the whole drive
    at t=60   lost for=20 name=tunnel       no fix: FixType NONE and no place; the wheels go on
    at t=200  gone for=15                   the receiver itself is gone: nobody says its signals
    at t=300  stale for=10                  FixType NONE, and the last place repeated
    at t=140  jump metres=80 bearing=90 for=5
    at t=95   stand for=30 name=light
    at m=300  creep for=20 kmh=4
    at m=1200 leave track=wrong.gpx         the car takes another way: it must begin where the car is
    end parked                              or ready, or driving

t is the drive's seconds, every stand in it; m is metres along the way driven. What is wrong in it is refused with its line's number.
"""
import bisect
import datetime
import hashlib
import math
import pathlib
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

PLACE = "Vehicle.CurrentLocation."
LAT, LON, ALT = PLACE + "Latitude", PLACE + "Longitude", PLACE + "Altitude"
HEADING, TIME = PLACE + "Heading", PLACE + "Timestamp"
ACCURACY, HEIGHT_ACCURACY = PLACE + "HorizontalAccuracy", PLACE + "VerticalAccuracy"
FIX = PLACE + "GNSSReceiver.FixType"
SPEED, MOVING = "Vehicle.Speed", "Vehicle.IsMoving"
RECEIVER = (LAT, LON, ALT, HEADING, TIME, ACCURACY, HEIGHT_ACCURACY, FIX)
SIGNALS = (*RECEIVER, SPEED, MOVING)

EPOCH = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc).timestamp()    # of a file without times
GOOD, GOOD_HEIGHT = 3.0, 5.0       # metres: what a receiver in the open says of itself
NEAR = 30.0                        # metres between the car and the beginning of the way it takes instead
LONGEST = 24 * 3600                # seconds of a drive
BIGGEST = 64 << 20                 # bytes of a file
EARTH = 6371000.0


class Refused(ValueError):
    """The file or the scenario is not played. Says why, and never a place."""


# ---- on the earth -------------------------------------------------------------------

def distance_m(a, b):
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH * math.asin(math.sqrt(min(1.0, h)))


def bearing(a, b):
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dl = math.radians(b[1] - a[1])
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def between(a, b, k):
    """The place at the part k of the way from a to b, also over the 180th meridian."""
    east = (b[1] - a[1] + 180) % 360 - 180
    return a[0] + (b[0] - a[0]) * k, (a[1] + east * k + 180) % 360 - 180


def moved(place, metres, towards):
    north, east = metres * math.cos(math.radians(towards)), metres * math.sin(math.radians(towards))
    lat = place[0] + math.degrees(north / EARTH)
    lon = place[1] + math.degrees(east / (EARTH * max(0.01, math.cos(math.radians(place[0])))))
    return max(-90.0, min(90.0, lat)), (lon + 180) % 360 - 180


# ---- the file -----------------------------------------------------------------------

@dataclass(frozen=True)
class Point:
    lat: float
    lon: float
    ele: float = None
    time: float = None              # seconds since 1970

    @property
    def place(self):
        return self.lat, self.lon


def read_points(path):
    """The points of a GPX file's first track (all its segments), else of its first route; of a KML file's first line."""
    path = pathlib.Path(path)
    try:
        if path.stat().st_size > BIGGEST:
            raise Refused(f"{path.name}: larger than {BIGGEST >> 20} MB")
        data = path.read_bytes()
    except OSError as e:
        raise Refused(f"{path.name}: {e.strerror}") from None
    return points_of(data, path.name)


def points_of(data, label="the file"):
    """read_points on a file's bytes (or text), in memory: LABEL names it in a refusal."""
    if isinstance(data, str):
        data = data.encode()
    if len(data) > BIGGEST:
        raise Refused(f"{label}: larger than {BIGGEST >> 20} MB")
    try:
        if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
            raise Refused(f"{label}: has a DOCTYPE, which no track needs")
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise Refused(f"{label}: is no XML: {e}") from None
    name = lambda el: el.tag.rsplit("}", 1)[-1]
    points = []
    try:
        whole = next((e for e in root.iter() if name(e) == "trk"), None) or next((e for e in root.iter() if name(e) == "rte"), None)
        for el in whole.iter() if whole is not None else ():
            if name(el) not in ("trkpt", "rtept"):
                continue
            has = {name(c): (c.text or "").strip() for c in el}
            when = has.get("time")
            if when:
                # Python 3.10 reads three or six digits after the second and no Z, a receiver writes what it likes.
                when = re.sub(r"\.(\d+)", lambda f: "." + f[1][:6].ljust(6, "0"), when.replace("Z", "+00:00"))
                moment = datetime.datetime.fromisoformat(when)
                when = (moment if moment.tzinfo else moment.replace(tzinfo=datetime.timezone.utc)).timestamp()
            points.append(Point(float(el.attrib["lat"]), float(el.attrib["lon"]),
                                float(has["ele"]) if has.get("ele") else None, when if when else None))
        if whole is None:
            line = next((e for e in root.iter() if name(e) == "coordinates" and len((e.text or "").split()) > 1), None)
            for word in line.text.split() if line is not None else ():
                lon, lat = map(float, word.split(",")[:2])
                points.append(Point(lat, lon))
    except (KeyError, ValueError):
        raise Refused(f"{label}: point {len(points) + 1} is not one: a latitude, a longitude and what it has beside them") from None
    for i, p in enumerate(points, 1):
        if not (abs(p.lat) <= 90 and abs(p.lon) <= 180 and math.isfinite(p.ele or 0)):
            raise Refused(f"{label}: point {i} is not on the earth")
    return points


class Line:
    """A way with a time and the metres so far at each point."""

    def __init__(self, points, name="the track", kmh=50.0):
        timed = [p.time is not None for p in points]
        if any(timed) and not all(timed):
            raise Refused(f"{name}: point {timed.index(False) + 1} has no time, others have one")
        if not (math.isfinite(kmh) and 0 < kmh <= 400):
            raise Refused("the speed of a file without times is over 0 and up to 400 km/h")
        self.name, self.points, self.t, self.m = name, [], [], []
        self.begins = points[0].time if points and all(timed) else EPOCH
        for i, p in enumerate(points, 1):
            if not self.points:
                self.points, self.t, self.m = [p], [0.0], [0.0]
                continue
            way = distance_m(self.points[-1].place, p.place)
            t = p.time - self.begins if timed[0] else self.t[-1] + way / (kmh / 3.6)
            if t < self.t[-1] or t == self.t[-1] and way > 0:
                raise Refused(f"{name}: the time of point {i} is not after the one before it")
            if t > self.t[-1]:
                self.points.append(p)
                self.t.append(t)
                self.m.append(self.m[-1] + way)
        if len(self.points) < 2 or not self.m[-1]:
            raise Refused(f"{name}: a way has two places at least")
        self.high = all(p.ele is not None for p in self.points)

    def _at(self, t):
        t = min(max(t, 0.0), self.t[-1])
        i = min(bisect.bisect_right(self.t, t), len(self.t) - 1) - 1
        return i, (t - self.t[i]) / (self.t[i + 1] - self.t[i])

    def metres(self, t):
        i, k = self._at(t)
        return self.m[i] + (self.m[i + 1] - self.m[i]) * k

    def place(self, t):
        i, k = self._at(t)
        a, b = self.points[i], self.points[i + 1]
        return between(a.place, b.place, k), a.ele + (b.ele - a.ele) * k if self.high else None

    def speed(self, t):
        i, _ = self._at(t)
        return (self.m[i + 1] - self.m[i]) / (self.t[i + 1] - self.t[i])

    def heading(self, t):
        """The way's direction there; where it stands, the one it came with; before it ever moved, the one it goes with."""
        i, _ = self._at(t)
        moves = lambda j: self.m[j + 1] > self.m[j]
        j = next((j for j in range(i, -1, -1) if moves(j)), None)
        if j is None:
            j = next(j for j in range(i, len(self.m) - 1) if moves(j))
        return bearing(self.points[j].place, self.points[j + 1].place)

    def time_at(self, metres):
        i = min(max(bisect.bisect_right(self.m, metres), 1), len(self.m) - 1) - 1
        way = self.m[i + 1] - self.m[i]
        return self.t[-1] if metres >= self.m[-1] else self.t[i] + (self.t[i + 1] - self.t[i]) * (metres - self.m[i]) / way


def panels_line(points, kmh):
    """The line of a route that the panel plays: where two points have no rising times, the way between them is driven at kmh."""
    timed, t = [], 0.0
    for a, b in zip([None, *points], points):
        if a is not None:
            way = distance_m(a.place, b.place)
            rising = a.time is not None and b.time is not None and b.time > a.time
            t += b.time - a.time if rising else way / (kmh / 3.6)
        timed.append(Point(b.lat, b.lon, None, t))
    return Line(timed, "the route")


def panels_values(line, t):
    """What the panel says at the second t of it: the place, the heading and the speed of that piece of the way."""
    (lat, lon), _ = line.place(t)
    return {LAT: lat, LON: lon, HEADING: line.heading(t), SPEED: line.speed(t) * 3.6, MOVING: True}


def read_gpx(path, kmh=50.0):
    return Line(read_points(path), pathlib.Path(path).name, kmh)


# ---- the scenario -------------------------------------------------------------------

KINDS = {"lost": ("for",), "gone": ("for",), "stale": ("for",), "stand": ("for",), "creep": ("for", "kmh"),
         "jump": ("metres", "bearing", "for"), "leave": ("track",)}
NEVER_AT_ONCE = ({"lost", "gone", "stale"}, {"stand", "creep"}, {"jump"})
ENDS = ("parked", "ready", "driving")


@dataclass
class Event:
    line: int
    kind: str
    by: str                          # "t" or "m"
    at: float
    name: str
    args: dict
    track: list = None               # the points of the way it takes
    begins: int = None               # the samples it is over, begins <= n < ends
    ends: int = None


@dataclass
class Scenario:
    events: list = field(default_factory=list)
    seed: int = 0
    scatter: float = 0.0
    end: str = "parked"


def scenario(path):
    path = pathlib.Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise Refused(f"{path.name}: cannot be read: {getattr(e, 'strerror', None) or 'it is no text'}") from None
    return parse(text, path.name, path.parent)


def parse(text, name="the scenario", folder=pathlib.Path(".")):
    s, said, unnamed = Scenario(), set(), []
    for nr, whole in enumerate(text.splitlines(), 1):
        def no(why):
            raise Refused(f"{name}, line {nr}: {why}")

        def number(word, low, high, what):
            try:
                v = float(word)
            except ValueError:
                v = math.nan
            if not low <= v <= high:
                no(f"{what} is a number from {low:g} to {high:g}")
            return v
        words = whole.split("#", 1)[0].split()
        if not words:
            continue
        if words[0] in ("seed", "scatter", "end"):
            if len(words) != 2:
                no(f"'{words[0]}' has one word after it")
            if words[0] in said:
                no(f"'{words[0]}' is said twice")
            said.add(words[0])
            if words[0] == "seed":
                if not re.fullmatch(r"[0-9]{1,18}", words[1]):
                    no("the seed is a whole number")
                s.seed = int(words[1])
            elif words[0] == "scatter":
                s.scatter = number(words[1], 0, 1000, "the scatter")
            elif words[1] not in ENDS:
                no(f"the car ends {', '.join(ENDS)}")
            else:
                s.end = words[1]
            continue
        if words[0] != "at" or len(words) < 3:
            no("not 'at t=SECONDS WHAT …', 'at m=METRES WHAT …', 'seed', 'scatter' or 'end'")
        by, _, at = words[1].partition("=")
        if by not in ("t", "m"):
            no("'at' is followed by t=SECONDS or m=METRES")
        kind = words[2]
        if kind not in KINDS:
            no(f"'{kind}' is none of {', '.join(KINDS)}")
        args = {}
        for word in words[3:]:
            key, eq, value = word.partition("=")
            if not eq or key not in (*KINDS[kind], "name") or key in args:
                no(f"'{word}' does not belong to '{kind}', or is said twice")
            args[key] = value
        if missing := [k for k in KINDS[kind] if k not in args]:
            no(f"'{kind}' wants {'= and '.join(missing)}=")
        called = args.pop("name", None)
        for key, (low, high) in {"for": (0.1, LONGEST), "kmh": (0.1, 400), "metres": (0.1, 100000), "bearing": (0, 360)}.items():
            if key in args:
                args[key] = number(args[key], low, high, f"{key}=")
        e = Event(nr, kind, by, number(at, 0, 1e7, f"{by}="), called, args)
        if called is None:
            unnamed.append(e)
        elif not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}", called) or called == "ended":
            no("a name is letters, digits, _ and -, and not 'ended'")
        elif any(called == other.name for other in s.events):
            no(f"the name '{called}' is given twice")
        if kind == "leave":
            e.track = read_points(folder / args["track"])
        s.events.append(e)
    taken = {e.name for e in s.events}
    for e in unnamed:                 # stand, stand-2, …
        e.name = next(n for n in (e.kind, *(f"{e.kind}-{i}" for i in range(2, len(s.events) + 2))) if n not in taken)
        taken.add(e.name)
    return s


# ---- the drive ----------------------------------------------------------------------

@dataclass(frozen=True)
class Sample:
    n: int
    t: float                         # seconds of the drive
    m: float                         # metres along the way driven
    values: dict                     # VSS path -> value; None: it has none now
    silent: tuple                    # paths that nobody says now
    events: tuple                    # the names of what is on

    def text(self):
        short = lambda p: p.removeprefix(PLACE).removeprefix("Vehicle.")
        word = lambda v: "none" if v is None else str(v).lower() if isinstance(v, bool) else v
        shown = [f"{short(p)}={word(v)}" for p, v in self.values.items()]
        return " ".join([f"n={self.n} t={self.t:g} m={self.m:.1f} on={','.join(self.events) or '-'}", *shown,
                         *(f"{short(p)}=silent" for p in self.silent)])


def scatter(seed, n, metres):
    """How far off the place is said at the sample n, as (metres, towards): normal in both directions, `metres` in the mean
    square. From a hash, so that it is the same with every Python."""
    h = hashlib.sha256(f"{seed}:{n}".encode()).digest()
    u, v = (int.from_bytes(h[i:i + 7], "big") / (1 << 56) for i in (0, 8))
    return metres * math.sqrt(-math.log(1.0 - u)), 360.0 * v


class Drive:
    def __init__(self, line, plan=None, hz=1, kmh=50.0, seed=None, epoch=None):
        """epoch: what the receiver's clock says at the first sample (seconds since 1970) instead of the file's time."""
        if hz not in range(1, 11):
            raise Refused("the samples are 1 to 10 a second")
        self.plan, self.hz = plan or Scenario(), hz
        self.seed = self.plan.seed if seed is None else seed
        self.samples, self.marks, self._said = [], {}, set()
        self._reckon(line, kmh, line.begins if epoch is None else epoch)

    def _reckon(self, line, kmh, begins):
        hz, dt = self.hz, 1 / self.hz
        high = line.high
        waiting = list(self.plan.events)
        on = []
        tau = before = 0.0            # where on the line the car is, in the line's own seconds; metres before this line
        last_m = speed = 0.0
        heading, fix = line.heading(0), None
        n = 0
        while True:
            t = n / hz
            if t > LONGEST:
                raise Refused("the drive is longer than a day")
            if n:                     # by what was on since the last sample
                creeps = next((e for e in on if e.kind == "creep"), None)
                if any(e.kind == "stand" for e in on):
                    pass
                elif creeps:
                    tau = max(tau, line.time_at(line.metres(tau) + creeps.args["kmh"] / 3.6 * dt))
                else:
                    tau = min(tau + dt, line.t[-1])
            on = [e for e in on if n < e.ends]
            m = before + line.metres(tau)
            speed = (m - last_m) / dt if n else 0.0
            for e in [e for e in waiting if (t if e.by == "t" else m) >= e.at - 1e-9]:
                waiting.remove(e)
                e.begins, e.ends = n, n + 1 if e.kind == "leave" else n + max(1, round(e.args["for"] * hz))
                self.marks[e.name] = n
                for other in on:
                    if any({e.kind, other.kind} <= group for group in NEVER_AT_ONCE):
                        raise Refused(f"line {e.line}: '{e.kind}' begins while '{other.name}' of line {other.line} is on")
                on.append(e)
                if e.kind == "leave":
                    line, before, tau = self._other(e, line, tau, speed, kmh), m, 0.0
                    high = high and line.high
            place, ele = line.place(tau)
            if speed > 0 or not n:
                heading = line.heading(tau)
            fix = self._say(n, t, m, place, ele if high else None, heading, speed, begins + t, on, fix)
            last_m = m
            if tau >= line.t[-1] and not any(e.kind == "stand" for e in on):
                break
            n += 1
        if waiting:
            e = waiting[0]
            raise Refused(f"line {e.line}: the drive is over ({t:g} s, {m:.0f} m) before {e.by}={e.at:g}")

    def _other(self, e, line, tau, speed, kmh):
        """The line from where the car is into the way it takes instead, at the speed it has."""
        here, ele = line.place(tau)
        name = pathlib.Path(e.args["track"]).name
        way = Line(e.track, name, kmh)
        gap = distance_m(here, way.points[0].place)
        if gap > NEAR:
            raise Refused(f"line {e.line}: {name} begins {gap:.0f} m from where the car is then; {NEAR:g} m at most")
        points = [Point(p.lat, p.lon, p.ele, t) for p, t in zip(way.points, way.t)]
        if gap > 0.5:
            there = gap / max(speed, 2.0)
            points = [Point(*here, ele, 0.0)] + [Point(p.lat, p.lon, p.ele, p.time + there) for p in points]
        return Line(points, name)

    def _say(self, n, t, m, place, ele, heading, speed, moment, on, fix):
        kinds = {e.kind: e for e in on}
        if jump := kinds.get("jump"):
            place = moved(place, jump.args["metres"], jump.args["bearing"])
        if self.plan.scatter:
            place = moved(place, *scatter(self.seed, n, self.plan.scatter))
        when = datetime.datetime.fromtimestamp(round(moment, 3), datetime.timezone.utc)
        now = {LAT: round(place[0], 7), LON: round(place[1], 7), HEADING: round(heading, 1) % 360,
               TIME: when.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
               ACCURACY: max(GOOD, self.plan.scatter), FIX: "THREE_D" if ele is not None else "TWO_D"}
        if ele is not None:
            now |= {ALT: round(ele, 1), HEIGHT_ACCURACY: max(GOOD_HEIGHT, self.plan.scatter)}
        if "gone" in kinds:
            now = {}
        elif "lost" in kinds:
            now = {p: None for p in now} | {FIX: "NONE"}
        elif "stale" in kinds:
            now = (fix or {p: None for p in now}) | {FIX: "NONE"}
        else:
            fix = now
        self._said |= now.keys()      # a height that the other way has not, too
        silent = tuple(p for p in RECEIVER if p in self._said and p not in now)
        kmh = round(speed * 3.6, 2)
        self.samples.append(Sample(n, round(t, 3), round(m, 1), {**now, SPEED: kmh, MOVING: kmh > 0}, silent,
                                   tuple(e.name for e in on)))
        return fix

    def first(self, t=None, m=None):
        """The sample to begin with: the first at that second, or after those metres."""
        at = next((s.n for s in self.samples if (t is None or s.t >= t) and (m is None or s.m >= m)), None)
        if at is None:
            raise Refused(f"the drive is over before that: {self.samples[-1].t:g} s, {self.samples[-1].m:.0f} m")
        return at
