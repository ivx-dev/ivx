"""ivxemu.player: plays a drive (ivxemu.drive) into a guest's gateway stand-in, and is told what to do while it plays.

    demo car gpx FILE [SCENARIO]        ivxemu/demo.py: a process of its own for one guest, in the guest's run directory
    Player(gateway, drive, say_car)     the same inside a program: an emulator case

The stand-in in the guest repeats what it was told until it is released, so a player that dies would leave a car that drives for
ever at one place. Therefore: every value has a term (TERM_MS; a stand-in from before protocol 3 knows none and is refused), the
player says the last sample again each second, also while it is paused, and a second process of it does nothing
but wait for its end and, was it no proper one, release the signals and say that the car is parked.

A place is written nowhere here: the log has the file, the number of the sample and the drive's seconds.
"""
import argparse
import ctypes
import fcntl
import os
import pathlib
import re
import signal
import socket
import subprocess
import sys
import threading
import time

from . import drive as d
from .gateway import FlexGateway, GatewayDown

TERM_MS = 3000
AGAIN = 1.0                          # seconds after which the last sample is said again
PATIENCE = 10.0                      # seconds without an answer of the stand-in, then the drive is over
MOST = 50                            # samples a second of the wall's clock
FILES = ("gw.sock", "gpx.sock", "gpx.lock", "gpx.last", "gpx.log")     # in the guest's run directory
EMU = pathlib.Path(__file__).resolve().parent.parent


class Player:
    def __init__(self, gateway, drive, say_car, first=0, rate=1.0, alive=lambda: True, log=lambda text: None):
        if not 0.1 <= rate <= 100 or rate * drive.hz > MOST:
            raise d.Refused(f"--rate is 0.1 to 100, and with --hz not more than {MOST} samples a second")
        self.gw, self.drive, self.say_car, self.alive, self.log = gateway, drive, say_car, alive, log
        self.step = 1 / (rate * drive.hz)
        self.first, self.at = first, first
        self.state, self.car = "none", "-"        # none | playing | paused | ended | stopped
        self.why = ""
        self._stop = self._paused = self._paced = False
        self.changed = threading.Condition()

    # ---- what others ask, from any thread ---------------------------------------------
    def status(self):
        s = self.drive.samples[self.at]
        state = "standing" if self.state == "playing" and self.at > self.first and not s.values[d.MOVING] else self.state
        return (f"state={state} t={s.t:g} sample={s.n} of={len(self.drive.samples) - 1} m={s.m:.0f} "
                f"fault={','.join(s.events) or '-'} car={self.car}")

    def passed(self):
        return [name for name, n in self.drive.marks.items() if n <= self.at and self.state != "none"]

    def pause(self, on=True):
        with self.changed:
            self._paused = on
            self.changed.notify_all()

    def pace(self, rate):
        """So many times faster, from the next sample on."""
        if not 0.1 <= rate <= 100 or rate * self.drive.hz > MOST:
            raise d.Refused(f"the pace is 0.1 to 100, and not more than {MOST} samples a second")
        with self.changed:
            self.step = 1 / (rate * self.drive.hz)
            self._paced = True
            self.changed.notify_all()

    def stop(self):
        with self.changed:
            self._stop = True
            self.changed.notify_all()

    def over(self):
        return self.state in ("ended", "stopped")

    def wait(self, until, timeout=300.0):
        """"ok", "timeout", or "no: why" when it can no longer come."""
        kind, value = parse_until(until)
        last = self.drive.samples[-1]
        if kind == "mark" and value not in self.drive.marks:
            return f"no: the scenario has no '{value}'"
        if kind in "tm" and value > (last.t if kind == "t" else last.m):
            return f"no: the drive is over before: {last.t:g} s, {last.m:.0f} m"
        end = time.monotonic() + timeout
        with self.changed:
            while not reached(kind, value, self.status(), self.passed()):
                if self.over():
                    return f"no: the drive is {self.state}"
                left = end - time.monotonic()
                if left <= 0:
                    return "timeout"
                self.changed.wait(left)
        return "ok"

    # ---- the playing ------------------------------------------------------------------
    def run(self, ready=lambda why: None):
        """Plays to the end, or until stop(). ready("") when the Databroker has the first sample and the car drives, or why not."""
        try:
            others = self.gw.heard(d.SIGNALS)
            if others:
                raise GatewayDown(f"somebody else says {', '.join(others)}: one signal has one provider (listened for a second)")
        except GatewayDown as e:             # nothing was said yet, so nothing is taken back
            self.why = str(e)
            self._change("stopped")
            ready(self.why)
            return self.state
        try:
            self._send(self.drive.samples[self.at])
            self.say_car("driving")
        except Exception as e:  # noqa: BLE001 - whatever it was, nothing stays behind
            self.why = str(e)
            self._finish("stopped", "parked", say=self.car != "-")
            ready(self.why)
            return self.state
        self.car = "driving"
        self._change("playing")
        self.log(f"plays from sample {self.at} of {len(self.drive.samples) - 1}")
        ready("")
        failing = None
        said = time.monotonic()
        due = said + self.step
        while True:
            with self.changed:
                while not self._stop:
                    paused, now = self._paused, time.monotonic()
                    if paused != (self.state == "paused"):
                        self.state = "paused" if paused else "playing"
                        self.log(f"{self.state} at sample {self.at}")
                        due = now + self.step
                        self.changed.notify_all()
                    if self._paced:
                        self._paced, due = False, min(due, now + self.step)
                    until = min(due if not paused and failing is None else now + AGAIN, said + AGAIN)
                    if until <= now:
                        break
                    self.changed.wait(until - now)
                if self._stop:
                    break
            now = time.monotonic()
            if not self.alive():
                self.why = "the guest is gone"
                self._change("stopped")
                self.log(self.why)
                return self.state
            onward = not self._paused and failing is None and now >= due
            if onward and self.at == len(self.drive.samples) - 1:
                self._finish("ended", self.drive.plan.end)
                return self.state
            try:
                self._send(self.drive.samples[self.at + onward])
                failing = None
            except GatewayDown as e:         # the same sample again: none is left out
                failing = failing or now
                self.why = str(e)
                if now - failing > PATIENCE:
                    break
                said = time.monotonic()
                continue
            said = time.monotonic()
            if onward:
                due = max(due + self.step, said)          # late is late: nothing is played in a burst
                with self.changed:
                    self.at += 1
                    self.changed.notify_all()
        self._finish("stopped", "parked")
        return self.state

    def _send(self, sample):
        if sample.silent:
            self.gw.release(list(sample.silent))
        r = self.gw.set_vss(sample.values, TERM_MS)
        wrong = {**{p: "not in the car's set" for p in r.get("unknown") or []}, **(r.get("rejected") or {})}
        if wrong:
            path = sorted(wrong)[0]
            why = "" if path.startswith(d.PLACE) else f": {wrong[path]}"       # a refusal may have the place in its words
            raise GatewayDown(f"{len(wrong)} signals were not taken, {path} the first{why}")

    def _change(self, state):
        with self.changed:
            self.state = state
            self.changed.notify_all()

    def _finish(self, state, car, say=True):
        """The car stands, is said to be CAR, and nobody says its signals any more."""
        for what in (lambda: self.gw.set_vss({d.SPEED: 0.0, d.MOVING: False}, TERM_MS), lambda: say and self.say_car(car),
                     lambda: self.gw.release(list(d.SIGNALS))):
            try:
                what()
            except Exception as e:  # noqa: BLE001 - the next is done all the same
                self.why = self.why or str(e)
                self.log(f"at the end: {e}")
        self.car = car if say else "-"
        self._change(state)
        self.log(f"{state} at sample {self.at}{': ' + self.why if self.why else ''}")


def parse_until(until):
    kind, eq, value = until.partition("=")
    if until == "ended":
        return "ended", None
    if kind in ("t", "m") and re.fullmatch(r"[0-9]+(\.[0-9]+)?", value):
        return kind, float(value)
    if kind == "mark" and value:
        return kind, value
    raise d.Refused("wait for t=SECONDS, m=METRES, mark=NAME or ended")


def reached(kind, value, status, passed):
    now = dict(w.split("=", 1) for w in status.split())
    return {"ended": lambda: now["state"] == "ended", "mark": lambda: value in passed,
            "t": lambda: float(now["t"]) >= value, "m": lambda: float(now["m"]) >= value}[kind]()


# ---- its process ----------------------------------------------------------------------

def ask(run, words, timeout=5.0):
    """What the player of the guest in RUN answers; None when none plays."""
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(timeout)
        try:
            s.connect(str(run / "gpx.sock"))
            s.sendall((words + "\n").encode())
            return s.makefile().readline().strip() or None
        except (FileNotFoundError, ConnectionError):
            return None


def last(run):
    """(status, the marks it passed) of a drive that is over; without one, the status of none."""
    try:
        status, marks = (run / "gpx.last").read_text().splitlines()
        return status, marks.split()
    except (OSError, ValueError):
        return "state=none t=0 sample=0 of=0 m=0 fault=- car=-", []


def wait(run, until, timeout):
    kind, value = parse_until(until)
    answer = ask(run, f"wait {timeout} {until}", timeout + 5)
    if answer is None:
        status, marks = last(run)
        answer = "ok" if reached(kind, value, status, marks) and "state=none" not in status else "no: nothing plays"
    return answer


def end(run, timeout=20.0):
    """No drive plays into the guest in RUN any more. True: one did."""
    if ask(run, "stop") is None:
        return False
    until = time.monotonic() + timeout
    while (run / "gpx.sock").exists() and ask(run, "status") is not None:
        if time.monotonic() > until:
            raise RuntimeError(f"the player does not end: see {run}/gpx.log")
        time.sleep(0.05)
    with open(run / "gpx.lock", "a") as lock:       # and its watcher
        while time.monotonic() < until:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return True
            except OSError:
                time.sleep(0.05)
    raise RuntimeError(f"the player's watcher does not end: see {run}/gpx.log")


def options(p):
    p.add_argument("--rate", type=float, default=1.0, help="so many times faster (0.1 to 100)")
    p.add_argument("--hz", type=int, default=1, help="samples a second of the drive (1 to 10)")
    p.add_argument("--kmh", type=float, default=50.0, help="the speed of a file without times")
    p.add_argument("--seed", type=int, help="instead of the scenario's")
    p.add_argument("--epoch", choices=("file", "now"), default="file",
                   help="the receiver's clock: the file's time, the same at each play, or this machine's at the start")
    begin = p.add_mutually_exclusive_group()
    begin.add_argument("--from", dest="begin", type=float, metavar="T", help="begin at that second of the drive")
    begin.add_argument("--at", type=float, metavar="METRES", help="begin after that way")


def make(a):
    """(the drive, its first sample) of the options"""
    line, plan = d.read_gpx(a.file, a.kmh), d.scenario(a.scenario) if a.scenario else None
    drive = d.Drive(line, plan, a.hz, a.kmh, a.seed)
    first = drive.first(t=a.begin, m=a.at)
    if a.epoch == "now":
        drive = d.Drive(line, plan, a.hz, a.kmh, a.seed, epoch=time.time() - drive.samples[first].t)
    return drive, first


def begin(run, port, argv):
    """Starts the player of the guest in RUN. Returns when the Databroker has the first sample; raises when not."""
    end(run)
    (run / "gpx.last").unlink(missing_ok=True)
    out, into = os.pipe()
    try:
        with open(run / "gpx.log", "a") as log:
            subprocess.Popen([sys.executable, "-B", "-m", "ivxemu.player", str(run), str(port), str(into), *argv], cwd=EMU, stdin=subprocess.DEVNULL,
                             stdout=log, stderr=log, pass_fds=(into,), start_new_session=True)
    finally:
        os.close(into)
    with os.fdopen(out) as answer:
        said = answer.readline().strip()          # "" when it died: nobody holds the pipe then
    if said != "ready":
        raise RuntimeError(said or f"the player ended: see {run}/gpx.log")


def play_to(a):
    """Into a stand-in that listens, beside a Databroker on a developer's machine; in the foreground."""
    host, _, port = (a.to or "").rpartition(":")
    if not host or not port.isdigit():
        raise d.Refused("--to is HOST:PORT")

    def say_car(state):
        if a.car_file:
            file = pathlib.Path(a.car_file)
            lines = file.read_text().splitlines() if file.exists() else []
            new = file.with_name(file.name + ".new")
            new.write_text("\n".join([*(x for x in lines if not x.startswith("car ")), f"car {state}"]) + "\n")
            new.replace(file)                     # its reader never finds half of it
    drive, first = make(a)
    gw = FlexGateway(None, lambda source, kind, detail: None, dial=(host, int(port)), restore=False)
    until = time.monotonic() + PATIENCE
    while not gw.connected():
        if time.monotonic() > until:
            raise GatewayDown(f"no stand-in listens at {a.to}")
        time.sleep(0.05)
    player = Player(gw, drive, say_car, first, a.rate, log=lambda text: print(text, flush=True))
    for s in (signal.SIGINT, signal.SIGTERM):
        signal.signal(s, lambda *_: threading.Thread(target=player.stop).start())
    refused = []
    player.run(refused.append)
    gw.close()
    if refused[0]:
        raise GatewayDown(refused[0])
    return 0


def main(argv=None):
    """RUN PORT READY-FD FILE [SCENARIO] …: the watcher, which starts itself once more as the player (READY-FD first a '+')."""
    from . import demo
    argv = sys.argv[1:] if argv is None else argv
    p = argparse.ArgumentParser(prog="player")
    for name in ("run", "port", "ready", "file"):
        p.add_argument(name)
    p.add_argument("scenario", nargs="?")
    options(p)
    a = p.parse_args(argv)
    run, port, plays = pathlib.Path(a.run), int(a.port), a.ready.startswith("+")
    fd = int(a.ready.lstrip("+"))
    if demo.owners(run, port):
        raise SystemExit("this is the owner's guest: nothing is played into it")
    log = lambda text: print(f"{time.strftime('%H:%M:%S')} {pathlib.Path(a.file).name}: {text}", flush=True)
    cfg = demo.config("", run=run)
    cfg.ssh_port = port
    say_car = lambda state: demo.say_car(cfg, state)
    gateway = lambda: FlexGateway(None, lambda source, kind, detail: None, path=str(run / "gw.sock"), restore=False)

    def linked(gw, seconds=PATIENCE):             # QEMU asks for its host end once a second
        until = time.monotonic() + seconds
        while not gw.connected():
            if time.monotonic() > until or not demo.running(run):
                raise GatewayDown("the guest's gateway stand-in does not answer; a guest that was started before "
                                  "./demo knew 'car gpx' has to be started anew")
            time.sleep(0.05)
        return gw

    if plays:
        return play(a, run, fd, log, say_car, gateway, linked, lambda: bool(demo.running(run)))

    lock = open(run / "gpx.lock", "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.write(fd, b"another drive is just begun for this guest\n")
        return 1
    child = subprocess.Popen([sys.executable, "-B", "-m", "ivxemu.player", a.run, a.port, "+" + str(fd), *argv[3:]], pass_fds=(fd,))
    os.close(fd)
    signal.signal(signal.SIGTERM, lambda *_: child.terminate())
    code = child.wait()
    if code:                                      # it did not say goodbye
        log(f"the player died ({code}): its signals are released and the car is parked")
        (run / "gpx.last").write_text("state=stopped t=0 sample=0 of=0 m=0 fault=- car=parked\n\n")
        for what in (lambda: linked(gateway()).release(list(d.SIGNALS)), lambda: say_car("parked")):
            try:
                what()
            except Exception as e:  # noqa: BLE001
                log(f"after its death: {e}")
        for name in ("gw.sock", "gpx.sock"):
            (run / name).unlink(missing_ok=True)
    return 0


def play(a, run, fd, log, say_car, gateway, linked, alive):
    ctypes.CDLL(None).prctl(1, signal.SIGTERM)    # PR_SET_PDEATHSIG: without its watcher it ends as if stopped
    said = []

    def ready(why):
        if not said:
            said.append(why)
            os.write(fd, (" ".join(why.split()) or "ready").encode() + b"\n")
            os.close(fd)
    try:
        drive, first = make(a)
        gw = linked(gateway())
        player = Player(gw, drive, say_car, first, a.rate, alive, log)
    except (d.Refused, GatewayDown, OSError) as e:
        ready(str(e))
        return 0
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=player.stop).start())
    path = run / "gpx.sock"
    path.unlink(missing_ok=True)
    server = socket.socket(socket.AF_UNIX)
    server.bind(str(path))
    server.listen()
    talks = []

    def talk(conn):
        with conn:
            words = conn.makefile().readline().split()
            if words[:1] == ["wait"] and len(words) == 3:
                answer = player.wait(words[2], float(words[1]))
            elif words == ["status"]:
                answer = player.status()
            elif words in (["pause"], ["resume"], ["stop"]):
                {"pause": player.pause, "resume": lambda: player.pause(False), "stop": player.stop}[words[0]]()
                answer = "ok"
            else:
                answer = "no: status, pause, resume, stop or wait"
            try:
                conn.sendall((answer + "\n").encode())
            except OSError:
                pass

    def listen():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            talks.append(threading.Thread(target=talk, args=(conn,), daemon=True))
            talks[-1].start()
    threading.Thread(target=listen, daemon=True).start()
    player.run(ready)
    (run / "gpx.last").write_text(f"{player.status()}\n{' '.join(player.passed())}\n")
    path.unlink(missing_ok=True)
    server.close()
    for t in talks:                               # who waited hears of the end
        t.join(1)
    (run / "gw.sock").unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
