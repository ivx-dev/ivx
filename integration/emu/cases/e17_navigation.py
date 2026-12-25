"""E17 Navigation as a plugin: it guides on a played drive, says so when the position is gone in a tunnel, and goes on by itself
after its process was killed.

The view in the left third is read off the rig's picture by its colours: the red End button is there while it guides; the
turn's sign is coloured while the car's position is good and grey while it is not. Which turn, and whether it is the right one, is
judged by nobody here. The maps, the drive and the kept place come from a folder of the machine that runs this (README, "The
maps"): no place is in this case, and none in its evidence but the pictures, which stay in reports/.

Known of the plugin on 20261225154459 and not judged: a car that turned round on its own route is not told so. Not shown: the
search by hand (the wide view; seen in a guest), a voice, a real receiver."""
import os
import threading
import time

from cases import NOT_RUN, Outcome, asked, check
from cases.e05_system_ui import read_picture
from ivxemu import demo, drive as d, player

ID, TITLE = "E17", "Navigation: guidance on a played drive, a tunnel, and its process killed on the way"
TARGETS = {"vm"}
NEEDS = []
SOUND, SCREEN = False, True

TAB, WHERE, FIRST, START = "home.tab.navigation", "navigation.where-to", "navigation.first-place", "navigation.start"
END, SIGN, SHUT = "navigation.end", "navigation.sign", "navigation.close"
KEPT = "/var/lib/ivx-plugin-state/navigation/places"
TUNNEL, LONG = 45, 20               # s of the drive: the fix is lost, and for how long
PLAN = f"seed 17\nat t={TUNNEL} lost for={LONG} name=tunnel\n"


def colours(path, end, sign):
    """{"guides", "sure"} of the picture: the End button is red, the turn's sign has a colour."""
    _, _, pixel = read_picture(path)
    r, g, b = pixel(*end)
    s = pixel(*sign)
    return {"guides": r > 200 and g < 120 and b < 120, "sure": max(s) - min(s) > 100, "said": f"End {(r, g, b)}, the turn's sign {s}"}


def differ(one, other):
    """How many points of the turn's and the arrival's words are another in the two pictures."""
    a, b = read_picture(one)[2], read_picture(other)[2]
    return sum(1 for y in [*range(110, 210, 2), *range(325, 350, 2)] for x in range(170, 370, 2) if max(abs(i - j) for i, j in zip(a(x, y), b(x, y))) > 60)


def run(ctx):
    t, rec = ctx.target, ctx.rec
    status, why, checks, process = asked.begin(ctx, "navigation", (TAB, WHERE, FIRST, START, END, SIGN, SHUT))
    if status:
        return Outcome(status, why, checks)
    folder = getattr(t, "maps", "")
    if not folder:
        return Outcome(NOT_RUN, "no maps for the guest: --maps DIR or IVX_MAPS", checks)
    at = {k: asked.places.where(asked.places.image_of(t), k) for k in (WHERE, FIRST, START, END, SIGN)}

    def look(want, seconds, name):
        """The first picture within seconds for which want(colours) holds, else the last one."""
        until = time.monotonic() + seconds
        while True:
            path = t.screen(rec, name)
            seen = colours(path, at[END], at[SIGN]) if path else {"guides": False, "sure": False, "said": "no picture"}
            if want(seen) or time.monotonic() >= until:
                return seen
            time.sleep(1)

    checks.append(check("the maps' disk is mounted, read only", process.ssh("grep -c ' /data/maps ext4 ro,' /proc/mounts") == "1"))
    with open(os.path.join(folder, "places"), "rb") as f:
        t.ssh(rec, f"cat > {KEPT} && chown theia:theia {KEPT} && chmod 600 {KEPT}", stdin=f.read(), timeout=20)
    before = process.pid()
    process.ssh(f"kill -9 {before}")                # it reads its kept places as it starts
    checks.append(check("a killed process is there again", another(process, before)))
    time.sleep(3)

    drive = d.Drive(d.read_gpx(os.path.join(folder, "drive.gpx")), d.parse(PLAN, "e17"))
    car = asked.Car(ctx)
    p = player.Player(car.gw, drive, lambda state: t.ssh(rec, demo.car_command(state), timeout=20), log=lambda text: None)
    thread = threading.Thread(target=p.run, daemon=True)

    def now():
        return drive.samples[p.at].t
    try:
        checks.append(check("the car's side is there", car.there()))
        car.after(TAB)
        seen = look(lambda s: False, 0, "host-before")
        checks.append(check("CONTROL: nobody is guided before", not seen["guides"], seen["said"]))
        thread.start()
        p.wait("t=4", 20)
        for key, pause in ((WHERE, 2), (FIRST, 5), (START, 3)):
            t.press(rec, *at[key])
            time.sleep(pause)
        seen = look(lambda s: s["guides"] and s["sure"], 10, "host-guides")
        checks.append(check("it guides, and knows where the car is", seen["guides"] and seen["sure"], seen["said"]))
        checks.append(check("CONTROL: that was before the tunnel", not p.over() and now() < TUNNEL, f"at {now()} s"))
        p.wait(f"t={TUNNEL + 1}", 60)
        seen = look(lambda s: not s["sure"], 10, "host-tunnel")
        checks.append(check("in the tunnel it guides on and does not say that it knows", seen["guides"] and not seen["sure"], f"{seen['said']}, at {now()} s"))
        p.wait(f"t={TUNNEL + LONG + 1}", 60)
        seen = look(lambda s: s["sure"], 10, "host-out")
        checks.append(check("out of it, it knows again within 10 s", seen["guides"] and seen["sure"], f"{seen['said']}, at {now()} s"))
        before = process.pid()
        process.ssh(f"kill -9 {before}")
        checks.append(check("killed while it guides, its process is there again", another(process, before)))
        time.sleep(5)                               # what stood there before is gone by then
        seen = look(lambda s: s["guides"] and s["sure"], 10, "host-again")
        checks.append(check("and it guides on by itself within 15 s", seen["guides"] and seen["sure"], f"{seen['said']}, at {now()} s"))
        time.sleep(12)                              # over 100 m of the drive
        later = look(lambda s: True, 0, "host-later")
        moved = differ(rec.path("host-again.png"), rec.path("host-later.png"))
        checks.append(check("and what it says goes on with the drive", later["guides"] and later["sure"] and moved > 20, f"{moved} points of the text changed"))
        checks.append(check("CONTROL: the drive was still played", not p.over(), f"at {now()} s"))
        checks.append(process.inside())
        rec.note("target", "not judged: which turn it says; a car that turned round on its own route is not told so")
    finally:
        p.stop()
        if thread.ident:
            thread.join(30)
        t.press(rec, *at[END])
        car.close(SHUT)
    return Outcome.of(checks)


def another(process, before, seconds=15):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        now = process.pid()
        if now.isdigit() and now != before:
            return True
        time.sleep(0.5)
    return False
