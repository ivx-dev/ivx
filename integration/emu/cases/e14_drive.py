"""E14 a played drive (ivxemu.player): what the player reckons is what a reader of the Databroker is told, sample by sample and
each sample whole; the car drives from the first sample and is parked again after the last; and a player that is cut off leaves
no car that drives for ever. On the image as built, through its own gateway stand-in; nobody else provides these signals.

The drive is this case's own: invented, in the open sea, 90 s of it with a tunnel, a receiver that goes, a stand and scatter, five
times as fast. What the reader is told is compared in memory: the evidence says how many samples came and never a place.

'The car drives' is what the observer's stand-in says it told State Management (its log), as for ./demo car driving.

BLOCKED on an image whose ivx-flexgw-sim has no --watch (before 26 December). Not shown: that navigation guides by it."""
import json
import subprocess
import threading
import time

from cases import Outcome, base, check
from ivxemu import demo, drive as d, player
from ivxemu.gateway import FlexGateway

ID, TITLE = "E14", "a played drive arrives in the Databroker as sent; the car drives and is parked again"
TARGETS = {"vm"}
NEEDS = []
SOUND, SCREEN = False, False

RATE = 5
PLAN = """seed 14
scatter 4
at t=20 lost for=10 name=tunnel
at t=40 gone for=10
at t=55 stand for=10 name=light
at t=75 stale for=5
"""
HEARD = "/tmp/e14-heard"
WATCH = ("systemd-run -q --unit e14-watch -p StandardOutput=file:%s ivx-flexgw-sim --watch %s" % (HEARD, " ".join(d.SIGNALS)))
SAID = "journalctl -b -u theia-supervisor --no-pager -o cat | grep -o 'STAND-IN: the car is .*'"


def the_drive():
    points, where = [], (0.5, -20.0)
    for i, (metres, towards) in enumerate([(0, 0), (300, 90), (200, 90), (250, 0), (330, 45)]):
        where = d.moved(where, metres, towards)
        points.append(d.Point(*where, 12.0 + i, None))
    return d.Drive(d.Line(points, "e14", 50), d.parse(PLAN, "e14"))


def same(sample, update):
    """The update says all of the sample. A float of the car's set has seven digits."""
    def one(path, value):
        if path not in update:
            return False
        got = update[path]
        return abs(got - value) <= abs(value) * 1e-6 if isinstance(value, float) and got is not None else got == value
    return all(one(*v) for v in sample.values.items())


def arrived(samples, updates):
    """(the numbers of the samples that did not come, in their order and each whole; updates with half a place)"""
    at, missing = 0, []
    for s in samples:
        found = next((i for i in range(at, len(updates)) if same(s, updates[i])), None)
        if found is None:
            missing.append(s.n)
        else:
            at = found
    return missing, sum((d.LAT in u) != (d.LON in u) for u in updates)


def fetch(ctx):
    """The reader's lines, into memory: this command's output is a drive's places, and the evidence has none."""
    t = ctx.target
    r = subprocess.run(["ssh", "-S", "none", *t.ssh_opts, t.dest, f"cat {HEARD}"], capture_output=True, timeout=60)
    lines = r.stdout.decode("utf-8", "replace").splitlines()
    ctx.rec.note("target", f"{HEARD} read, not recorded: {len(lines)} updates, exit {r.returncode}")
    return [json.loads(x) for x in lines if x.startswith("{") and x.endswith("}")]


def run(ctx):
    t, rec = ctx.target, ctx.rec
    rc, _, _ = t.ssh(rec, "systemctl is-active kuksa-databroker && ivx-flexgw-sim --help 2>&1 | grep -q -e --watch", timeout=30)
    if rc != 0:
        return Outcome.of([], blocked="no kuksa-databroker, or an ivx-flexgw-sim that has no --watch (looked for both)")
    blocked, checks = base.ensure(ctx)
    if blocked:
        return Outcome.of(checks, blocked=blocked)

    def said(state, seconds=20):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            last = t.ssh(rec, SAID + " | tail -1", timeout=30)[1].strip()
            if last.endswith("the car is " + state):
                return True
            time.sleep(1)
        return False

    def say_car(state):
        if t.ssh(rec, demo.car_command(state), timeout=20)[0]:
            raise RuntimeError(f"the guest was not told that the car is {state}")
    checks.append(check("CONTROL: before the drive the car is parked", said("parked", 60)))
    t.ssh(rec, "systemctl stop e14-watch 2>/dev/null; systemctl reset-failed e14-watch 2>/dev/null; rm -f " + HEARD, timeout=20)
    gw = FlexGateway(t.vm.cfg.flexgw_port, lambda *event: None, restore=False)
    try:
        until = time.monotonic() + 15
        while not gw.connected() and time.monotonic() < until:
            time.sleep(0.1)
        checks.append(check("the player has the guest's stand-in", gw.connected()))
        if not gw.connected():
            return Outcome.of(checks)
        checks.append(check("CONTROL: before the drive nobody says these signals", gw.heard(d.SIGNALS) == []))
        t.ssh(rec, WATCH, timeout=20)
        time.sleep(1)
        drive = the_drive()
        log = lambda text: rec.note("host", "player: " + text)
        p = player.Player(gw, drive, say_car, rate=RATE, log=log)
        begun = []
        thread = threading.Thread(target=p.run, args=(begun.append,), daemon=True)
        thread.start()
        p.wait("t=1", 20)
        checks.append(check("the car is said to drive while it plays", begun == [""] and said("driving") and not p.over(), begun and begun[0]))
        thread.join(drive.samples[-1].t / RATE + 30)
        checks.append(check("the drive ends by itself", p.state == "ended", p.status()))
        checks.append(check("and the car is parked again", said("parked")))
        updates = fetch(ctx)
        missing, halves = arrived(drive.samples, updates)
        checks.append(check(f"every one of its {len(drive.samples)} samples came to the reader, in order and whole", not missing,
                            f"{len(updates)} updates; not seen: {missing[:20] or 'none'}"))
        checks.append(check("a latitude never came without its longitude", halves == 0, f"{halves} times"))
        checks.append(check("while the receiver is gone the wheels are said alone", any(set(u) == {d.SPEED, d.MOVING} for u in updates)))
        t.ssh(rec, "sleep 1", timeout=20)
        checks.append(check("after its end nobody says anything", len(fetch(ctx)) == len(updates)))

        p = player.Player(gw, drive, say_car, rate=RATE, log=log)
        thread = threading.Thread(target=p.run, daemon=True)
        thread.start()
        p.wait("t=5", 20)
        gw.close()                                    # as if this program had died: no word of goodbye reaches the guest
        time.sleep(player.TERM_MS / 1000 + 1.5)
        n = len(fetch(ctx))
        time.sleep(1)
        checks.append(check("cut off, the stand-in lets its signals go by itself", n > len(updates) and len(fetch(ctx)) == n,
                            f"{n - len(updates)} updates of that drive, none after its term"))
        p.stop()
        thread.join(30)
        checks.append(check("and the car is parked", said("parked")))
    finally:
        gw.close()
        t.ssh(rec, f"systemctl stop e14-watch; rm -f {HEARD}", timeout=20)
    return Outcome.of(checks)
