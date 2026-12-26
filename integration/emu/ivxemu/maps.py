"""ivxemu.maps: what the emulator's Location page knows of the world, from the maps' disk that the guest's navigation reads: its
names, its roads and its map. Nothing is asked of the network but the route engine's program, once (engine.txt).

    maps = Maps(image)                       ivx-maps.img; its files are copied out of it once, into ~/.cache/ivx-emu/maps
    maps.find("strada horea cluj", near)     [Place]: towns, villages, streets, things; no house numbers, the maps have none
    maps.route((46.77, 23.59), place)        Route: the way as Valhalla has it on the same tiles as the guest
    maps.tile(z, x, y)                       a piece of the map, a Mapbox vector tile; b"": there is none

The disk itself is only read (debugfs, which opens it so). Python's own library only; ivxemu/mapview.py draws.
"""
import datetime
import gzip
import json
import math
import os
import pathlib
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import unicodedata
from collections import namedtuple
from dataclasses import dataclass, field
from xml.sax.saxutils import escape

from .drive import Point, Refused, distance_m
from .places import place

FILES = {"search.sqlite": "search.sqlite", "tiles.pmtiles": "tiles.pmtiles", "valhalla.json": "valhalla/valhalla.json",
         "valhalla_tiles.tar": "valhalla/valhalla_tiles.tar"}
ENGINE = "3.9.3"
CREDIT = "© OpenMapTiles © OpenStreetMap contributors"
FASTER, ASIDE = 1.5, 2.2            # m/s²: how a car gains and loses speed, and what it bears in a bend

Place = namedtuple("Place", "name where lat lon")


class NoMaps(RuntimeError):
    pass


# ---- the disk ---------------------------------------------------------------------------

def debugfs(image, command):
    tool = shutil.which("debugfs", path=os.environ.get("PATH", "") + ":/sbin:/usr/sbin")
    if not tool:
        raise NoMaps("debugfs is not here (the package e2fsprogs)")
    r = subprocess.run([tool, "-R", command, str(image)], capture_output=True)
    if r.returncode:
        raise NoMaps(f"the maps' disk cannot be read: {r.stderr.decode(errors='replace').strip()[-200:]}")
    return r.stdout


def files_of(image, cache=None):
    """The folder with the disk's files on this machine; they are copied when they are not there yet."""
    link = debugfs(image, 'stat "/current"').decode(errors="replace")
    name = re.search(r'Fast link dest: "([^"/]+)"', link)
    version = debugfs(image, f'cat "/{name[1]}/version"').decode(errors="replace").strip() if name else ""
    if not re.fullmatch(r"[\w .-]+", version):
        raise NoMaps(f"{pathlib.Path(image).name} is no disk with maps")
    cache = pathlib.Path(cache or pathlib.Path(os.environ.get("XDG_CACHE_HOME") or pathlib.Path.home() / ".cache") / "ivx-emu/maps")
    folder = cache / version.replace(" ", "-")
    if folder.is_dir():
        return folder
    cache.mkdir(parents=True, exist_ok=True)
    new = pathlib.Path(tempfile.mkdtemp(prefix=".new-", dir=cache))
    try:
        for to, of in FILES.items():
            debugfs(image, f'dump "/{name[1]}/{of}" "{new / to}"')
            if not (new / to).exists() or not (new / to).stat().st_size:
                raise NoMaps(f"the maps' disk has no {of}, or there is no room for it in {cache}")
        new.rename(folder)
    except OSError:
        if not folder.is_dir():      # else another window was faster
            raise
    finally:
        shutil.rmtree(new, ignore_errors=True)
    return folder


# ---- the route engine -------------------------------------------------------------------

def engine():
    """Valhalla's program; it is fetched the first time (40 MB). It is of no Python version: the package only carries it."""
    folder = place("IVXEMU_ENGINE", f"valhalla-{ENGINE}")
    program = folder / "valhalla/bin/valhalla_service"
    if not program.exists():
        r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check", "--no-deps", "--require-hashes",
                            "--only-binary=:all:", "--python-version", "3.12", "--implementation", "cp", "--abi", "abi3",
                            "--platform", f"manylinux_2_28_{os.uname().machine}", "--target", str(folder),
                            "-r", str(pathlib.Path(__file__).with_name("engine.txt"))], capture_output=True, text=True)
        if r.returncode or not program.exists():
            raise NoMaps(f"the route engine could not be fetched: {r.stderr.strip()[-200:]}")
    return program


def polyline(text):
    """Google's encoded polyline, 6 digits, as [(latitude, longitude)]."""
    out, at, value, shift = [], [0, 0], 0, 0
    which = 0
    for c in text:
        c = ord(c) - 63
        value |= (c & 31) << shift
        shift += 5
        if c < 32:
            at[which] += ~(value >> 1) if value & 1 else value >> 1
            if which:
                out.append((at[0] / 1e6, at[1] / 1e6))
            which, value, shift = 1 - which, 0, 0
    return out


def driven(shape, speeds, step=12.0):
    """[Point] with the seconds of a car that starts, drives as fast as speeds says for each piece (m/s), is slower in bends, stops."""
    way, most = [shape[0]], []
    for a, b, v in zip(shape, shape[1:], speeds):
        parts = max(1, math.ceil(distance_m(a, b) / step))
        for k in range(1, parts + 1):
            p = (a[0] + (b[0] - a[0]) * k / parts, a[1] + (b[1] - a[1]) * k / parts)
            if distance_m(way[-1], p) > 0.5:
                way.append(p)
                most.append(v)
    if len(way) < 2:
        raise Refused("the car is there already")
    length = [distance_m(a, b) for a, b in zip(way, way[1:])]
    v = [0.0] + [min(a, b) for a, b in zip(most, most[1:])] + [0.0]
    flat = lambda a, b: ((b[1] - a[1]) * math.cos(math.radians(a[0])), b[0] - a[0])
    for i in range(1, len(way) - 1):
        (x1, y1), (x2, y2) = flat(way[i - 1], way[i]), flat(way[i], way[i + 1])
        turned = abs(math.atan2(x1 * y2 - y1 * x2, x1 * x2 + y1 * y2))
        if turned > 0.02:                     # a bend of so many metres to a radian
            v[i] = min(v[i], max(3.0, math.sqrt(ASIDE * (length[i - 1] + length[i]) / 2 / turned)))
    for i in range(1, len(v)):
        v[i] = min(v[i], math.sqrt(v[i - 1] ** 2 + 2 * FASTER * length[i - 1]))
    for i in range(len(v) - 2, -1, -1):
        v[i] = min(v[i], math.sqrt(v[i + 1] ** 2 + 2 * FASTER * length[i]))
    t, out = 0.0, [Point(*way[0], None, 0.0)]
    for p, m, a, b in zip(way[1:], length, v, v[1:]):
        t += m / max(0.5, (a + b) / 2)
        out.append(Point(*p, None, round(t, 2)))
    return out


@dataclass
class Route:
    to: Place
    points: list                                  # [Point], the time in seconds from the start
    metres: float
    seconds: float                                # by the engine; the points' own time is the drive's
    turns: list = field(default_factory=list)     # what the engine says at each manoeuvre


def gpx(points, name):
    """The file's text; the first point's time, where the points have one, is a moment of nobody's."""
    when = lambda s: (datetime.datetime(2026, 1, 1) + datetime.timedelta(seconds=s)).isoformat(timespec="milliseconds") + "Z"
    first = points[0].time
    rows = [f'<trkpt lat="{p.lat:.6f}" lon="{p.lon:.6f}">' + (f"<time>{when(p.time - first)}</time>" if first is not None else "") + "</trkpt>\n"
            for p in points]
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="1.1" creator="IVX emulator" xmlns="http://www.topografix.com/GPX/1/1">\n'
            '<metadata><copyright author="OpenStreetMap contributors"><license>https://opendatacommons.org/licenses/odbl/1-0/</license>'
            f'</copyright></metadata>\n<trk><name>{escape(name)}</name><trkseg>\n{"".join(rows)}</trkseg></trk>\n</gpx>\n')


# ---- the map's file ---------------------------------------------------------------------

def varints(data):
    out, value, shift = [], 0, 0
    for b in data:
        value |= (b & 127) << shift
        shift += 7
        if b < 128:
            out.append(value)
            value = shift = 0
    return out


class Pmtiles:
    """https://github.com/protomaps/PMTiles/blob/main/spec/v3/spec.md, as much as the maps' file has."""

    def __init__(self, path):
        self.file, self.lock, self.leaves = open(path, "rb"), threading.Lock(), {}
        head = self.file.read(127)
        if head[:8] != b"PMTiles\3" or head[97] != 2:
            raise NoMaps(f"{pathlib.Path(path).name} is no map of version 3")
        root, size, _, _, self.leaf, _, self.data = struct.unpack("<7Q", head[8:64])
        self.zipped, self.most = head[98] == 2, head[101]
        self.root = self._directory(root, size)

    def _read(self, at, size):
        with self.lock:
            self.file.seek(at)
            return self.file.read(size)

    def _directory(self, at, size):
        n, *v = varints(gzip.decompress(self._read(at, size)))
        ids, runs, sizes, offsets = v[:n], v[n:2 * n], v[2 * n:3 * n], v[3 * n:4 * n]
        out, tile, place_ = [], 0, 0
        for i in range(n):
            tile += ids[i]
            place_ = offsets[i] - 1 if offsets[i] else place_ + out[-1][2]
            out.append((tile, runs[i], sizes[i], place_))
        return out

    @staticmethod
    def number(z, x, y):
        """On Hilbert's curve, after all the tiles of the zooms before."""
        n, d = (4 ** z - 1) // 3, 0
        s = 1 << z >> 1
        while s:
            rx, ry = int(bool(x & s)), int(bool(y & s))
            d += s * s * (3 * rx ^ ry)
            if not ry:
                if rx:
                    x, y = s - 1 - x, s - 1 - y
                x, y = y, x
            x, y = x & s - 1, y & s - 1
            s >>= 1
        return n + d

    def tile(self, z, x, y):
        want, entries = self.number(z, x, y), self.root
        for _ in range(4):
            low, high = 0, len(entries)
            while low < high:
                middle = (low + high) // 2
                low, high = (middle + 1, high) if entries[middle][0] <= want else (low, middle)
            if not low:
                return b""
            tile, run, size, at = entries[low - 1]
            if run:
                if want >= tile + run:
                    return b""
                data = self._read(self.data + at, size)
                return gzip.decompress(data) if self.zipped else data
            if at not in self.leaves:
                self.leaves[at] = self._directory(self.leaf + at, size)
            entries = self.leaves[at]
        return b""


# ---- all of it --------------------------------------------------------------------------

class Maps:
    def __init__(self, image, cache=None):
        self.folder = files_of(image, cache)
        self.tiles = Pmtiles(self.folder / "tiles.pmtiles")
        self.tile, self.close = self.tiles.tile, self.tiles.file.close

    def find(self, text, near=None, most=8):
        """The best first: how much of the name was asked for, how large the place is, how near."""
        words = re.findall(r"[^\W_]+", text.lower())
        if not words:
            return []
        with sqlite3.connect(f"file:{self.folder / 'search.sqlite'}?immutable=1", uri=True) as db:
            ask = lambda ws: db.execute("select p.name, p.class, p.lat, p.lon, t.name, k.label from names join p on p.id = names.rowid "
                                        "left join p t on t.id = p.town left join kind k on k.id = p.kind where names match ? limit 40000",
                                        (" ".join(f'"{w}"*' for w in ws),)).fetchall()
            rows = ask(words)
            named = [w for w in words if not w[0].isdigit()]
            if not rows and named and named != words:      # a house number
                words, rows = named, ask(named)
        db.close()
        best = []
        for name, kind, lat, lon, town, label in rows:
            if not name:
                continue
            at = (lat / 1e5, lon / 1e5)
            own = re.findall(r"[^\W_]+", plain(name))
            asked = [plain(w) for w in words]
            hit = sum(any(o.startswith(w) for o in own) for w in asked)
            cost = [0, 2, 5, 7, 8, 7, 8][min(kind, 6)] - (8 if own == asked else 3 * hit / len(asked)) + 0.3 * (len(own) - hit)
            cost += math.log2(1 + distance_m(near, at) / 2000) if near else 0
            label = label or {0: "city", 1: "town", 2: "village", 6: "" if town else "street"}.get(kind, "")
            best.append((cost, name, at, " · ".join(x for x in (label, town) if x and x != name)))
        best.sort()
        out = []
        for _, name, at, where in best:                    # one street is many pieces, one station several platforms
            if not any(o.name == name and distance_m((o.lat, o.lon), at) < 700 for o in out):
                out.append(Place(name, where, *at))
                if len(out) == most:
                    break
        return out

    def route(self, start, to):
        """From (latitude, longitude) to a Place, by the engine and the tiles of the guest's navigation."""
        config = json.loads((self.folder / "valhalla.json").read_text())
        for key in ("tile_dir", "traffic_extract", "admin", "landmarks", "timezone", "transit_dir", "transit_feeds_dir", "tile_url"):
            config["mjolnir"].pop(key, None)                 # places of the machine that made it, and the network
        config["mjolnir"]["tile_extract"] = str(self.folder / "valhalla_tiles.tar")
        config.pop("additional_data", None)
        ask = {"locations": [{"lat": start[0], "lon": start[1]}, {"lat": to.lat, "lon": to.lon}], "costing": "auto", "units": "kilometers"}
        with tempfile.NamedTemporaryFile("w", suffix=".json") as file:
            json.dump(config, file)
            file.flush()
            try:
                r = subprocess.run([str(engine()), file.name, "route", json.dumps(ask)], capture_output=True, text=True, timeout=60)
            except subprocess.TimeoutExpired:
                raise NoMaps("the route engine did not answer in a minute") from None
        try:
            leg = json.loads(r.stdout)["trip"]["legs"][0]
        except (ValueError, KeyError):
            raise Refused("there is no way by road from the car to there") from None
        shape, speeds = polyline(leg["shape"]), []
        for m in leg["maneuvers"]:
            v = max(2.0, m["length"] * 1000 / m["time"]) if m["time"] else 5.0
            speeds += [v] * (m["end_shape_index"] - m["begin_shape_index"])
        return Route(to, driven(shape, speeds), leg["summary"]["length"] * 1000, leg["summary"]["time"], [m["instruction"] for m in leg["maneuvers"]])


def plain(text):
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))
