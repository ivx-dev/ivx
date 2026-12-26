"""ivxemu.journey: a drive in the emulator's window, from the route to the car that stands again. The window's Location page has
the buttons; everything here is without a screen.

    journey = Journey(gateway, say_car)      the window's simulated car, and who tells the guest "parked" or "driving"
    journey.put(line, name)                  a drive.Line: a route of ivxemu.maps, or a file's
    journey.play(rate=1, repeat=False); pause(); go_on(); pace(4); stop()

It is played by ivxemu.player, so every value has a term and a window that dies leaves no car that drives. When it is over or
stopped the guest hears "parked", and the car goes on to stand where it came to, as it stood somewhere before.

    navigation = Navigation(sh)              the guest's navigation, sh(script) -> (code, what it said)
    navigation.going()                       the Place it guides to now, or None
    navigation.guide(place)                  it guides there, as if a person had chosen it

The plugin has no operation for either. It keeps where it guides to in a file, for a process of it that is killed (ivx-hmi
plugins/common/Kept.h), and case E17 kills it on that ground: so its file is read, and to guide it somewhere the file is
written and its process killed, and it goes on "again" to the place that it finds there. It takes some seconds.
No place is on a command line, in a log or in the trace.
"""
import shlex
import threading
import time

from . import drive as d
from .maps import Place
from .player import Player

HZ = 2                              # samples a second of the drive; ten times as fast that is 20 a second
PACES = (1, 2, 3, 4, 5, 6, 8, 10)


def standing(lat, lon, heading=0.0):
    return {d.LAT: lat, d.LON: lon, d.HEADING: heading, d.FIX: "THREE_D", d.SPEED: 0.0, d.MOVING: False}


class Journey:
    def __init__(self, gateway, say_car, alive=lambda: True, log=lambda text: None):
        self.gw, self.alive, self.log = gateway, alive, log
        self._say = say_car
        self.line, self.name, self.repeat, self.rate = None, "", False, 1
        self.player = self.thread = None
        self.car, self.why = "-", ""        # what the guest was told last, "-": not known; why it stopped by itself
        self.lock = threading.Lock()

    def say_car(self, state):
        self.car = "-"
        self._say(state)
        self.car = state

    def _now(self):
        return self.player.drive.samples[self.player.at].values if self.playing() else {**self.gw.desired_vss, **(self.gw.state().get("vss") or {})}

    def where(self):
        """(latitude, longitude) of the car, or None."""
        now = self._now()
        at = now.get(d.LAT), now.get(d.LON)
        return at if None not in at else None

    def heading(self):
        return self._now().get(d.HEADING) or 0.0

    def place(self, lat, lon, heading=0.0):
        """The car stands there, from one moment to the next."""
        if self.playing():
            raise d.Refused("the car drives: stop it first")
        self.gw.set_vss(standing(lat, lon, heading))

    def put(self, line, name):
        if self.playing():
            raise d.Refused("the car drives: stop it first")
        self.line, self.name = line, name

    def playing(self):
        return self.thread is not None and self.thread.is_alive()

    def status(self):
        """{"state": none, starting, playing, standing, paused or over; "m", "of", "kmh", "t", "seconds", "car", "why"}"""
        line, p = self.line, self.player
        s = {"state": "none", "m": 0.0, "of": line.m[-1] if line else 0.0, "t": 0.0, "seconds": line.t[-1] if line else 0.0, "kmh": 0.0,
             "car": self.car, "why": self.why}
        if self.playing():
            now = p.drive.samples[p.at]
            state = p.status().split()[0].partition("=")[2]
            s |= {"state": state if state in ("playing", "standing", "paused") else "starting", "m": now.m, "t": now.t, "kmh": now.values[d.SPEED]}
        elif p:
            s["state"] = "over"
        return s

    def play(self, rate=1, repeat=False):
        with self.lock:
            if self.playing():
                return
            if not self.line:
                raise d.Refused("there is no route yet")
            self.rate, self.repeat, self.why, self._ends = rate, repeat, "", False
            self.player = self._player()
            self.thread = threading.Thread(target=self._run, daemon=True, name="journey")
            self.thread.start()

    def _player(self):
        return Player(self.gw, d.Drive(self.line, hz=HZ, epoch=time.time()), self.say_car, rate=self.rate, alive=self.alive, log=self.log)

    def _run(self):
        while True:
            p = self.player
            p.run()
            last = p.drive.samples[p.at].values
            rest = standing(last[d.LAT], last[d.LON], last[d.HEADING])
            self.gw.desired_vss.update(rest)            # also when its guest is off: it stands there when it is on again
            try:
                self.gw.set_vss(rest)
            except Exception as e:  # noqa: BLE001 - the guest is gone, most likely
                p.why = p.why or str(e)
            if p.state != "ended":
                self.why = p.why
                if not self.alive():
                    self.car = "-"
                return
            time.sleep(1)                               # it has arrived: seen in the guest before it sets out again
            with self.lock:
                if not self.repeat or self._ends:
                    return
                self.player = self._player()

    def pause(self, on=True):
        if self.playing():
            self.player.pause(on)

    def pace(self, rate):
        with self.lock:
            self.rate = rate
            if self.playing():
                self.player.pace(rate)

    def stop(self, wait=0):
        with self.lock:
            self._ends = True
            if self.playing():
                self.player.stop()
        if wait and self.thread:
            self.thread.join(wait)


# ---- the guest's navigation -------------------------------------------------------------

GOES_ON = "/run/ivx-plugins/navigation/goes-on"
PROCESS = "pgrep -o -f '^/usr/libexec/ivx/navigation/'"


def line_of(place):
    word = lambda text: " ".join(text.split())
    return f"{place.lat:.7f}\t{place.lon:.7f}\t{word(place.name)}\t{word(place.where)}"


def place_of(line):
    try:
        lat, lon, name, *where = line.rstrip("\n").split("\t")
        lat, lon = float(lat), float(lon)
    except ValueError:
        return None
    return Place(name, where[0] if where else "", lat, lon) if abs(lat) <= 90 and abs(lon) <= 180 else None


class Navigation:
    def __init__(self, sh):
        self.sh = sh

    def going(self):
        return place_of(self.sh(f"cat {GOES_ON} 2>/dev/null")[1])

    def guide(self, place):
        now = self.going()
        if now and d.distance_m((now.lat, now.lon), (place.lat, place.lon)) < 5:
            return
        code, _ = self.sh(f"""was=$({PROCESS}) || exit 3
umask 077
printf %s {shlex.quote(line_of(place))} > {GOES_ON}.emu && chown --reference="$(dirname {GOES_ON})" {GOES_ON}.emu || exit 4
mv {GOES_ON}.emu {GOES_ON} && ours=$(stat -c %z {GOES_ON}) && kill -9 "$was" || exit 4
for i in $(seq 60); do
    sleep 0.5
    is=$({PROCESS}) && [ "$is" != "$was" ] && [ -s {GOES_ON} ] && [ "$(stat -c %z {GOES_ON})" != "$ours" ] && exit 0
done
exit 5""")
        if code:
            raise d.Refused({3: "there is no navigation in this guest, or it does not run", 5: "navigation did not begin to guide in 30 s"}
                            .get(code, "navigation could not be told"))
