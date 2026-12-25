"""E16 Cabin: what the owner ruled for a car that does not stand parked, read at the car's side. Parked, a press on the door
opens it; driving, standing but not parked, and with nobody left who knows how the car is, NO request reaches the car. The
roof is not barred while driving.

The outcome is judged, at the car's side. By a finger the plugin's own check answers first (its keys go grey), so
vehicle/link's refusal behind it is not reached here: it rests on ivx-hmi's unit tests, and the evidence says so. Not shown: the windows and the seats, a hand in the way, a real car."""
import time

from cases import Outcome, asked, check

ID, TITLE = "E16", "Cabin: a door opens parked; not parked or not known, the car is asked for nothing"
TARGETS = {"vm"}
NEEDS = []
SOUND, SCREEN = False, True

TAB, DOORS, DOOR, TRUNK = "home.tab.cabin", "cabin.doors", "cabin.door.front-left", "cabin.trunk"
ROOF_OPEN, ROOF_CLOSE = "cabin.roof.open", "cabin.roof.close"
IS_OPEN = "Vehicle.Cabin.Door.Row1.DriverSide.IsOpen"
ROOF = "Vehicle.Cabin.Sunroof.Switch"


def run(ctx):
    status, why, checks, process = asked.begin(ctx, "cabin-management", (TAB, DOORS, DOOR, TRUNK, ROOF_OPEN, ROOF_CLOSE))
    if status:
        return Outcome(status, why, checks)
    t, rec, pid, car = ctx.target, ctx.rec, process.pid(), asked.Car(ctx)

    def nothing(state):
        came = [car.after(key)[1] for key in (DOOR, TRUNK)]
        return check(f"{state}: a press on the door and on the trunk, and the car is asked for nothing", came == [0, 0], f"{came} requests")
    try:
        checks.append(check("the car's side is there", car.there()))
        checks.append(check("the car is parked", car.say("parked")))
        opened = [car.after(key)[1] for key in (TAB, DOORS)]
        checks.append(check("CONTROL: to open the view asks the car for nothing", opened == [0, 0], f"{opened} requests"))
        got, _ = car.after(DOOR, 7)
        checks.append(check("parked: the front left door is asked to open", got.get(IS_OPEN) is True, f"{len(got)} signals"))
        got, _ = car.after(DOOR, 7)
        checks.append(check("and to shut again", bool(got) and got.get(IS_OPEN) is not True, sorted(got)))
        checks += [check("the car drives", car.say("driving")), nothing("driving")]
        t.screen(rec, "host-driving")
        got, _ = car.after(ROOF_OPEN, 2)
        checks.append(check("driving: the roof is not barred", ROOF in got, sorted(got)))
        car.after(ROOF_CLOSE, 6)
        checks += [check("the car stands, not parked", car.say("ready")), nothing("standing, not parked")]
        checks.append(check("CONTROL: parked again, the door is asked for", car.say("parked") and car.after(DOOR, 7)[1] > 0))
        car.after(DOOR, 7)
        # Theia's supervisor ends a State Management that does not answer (seen: 8 s after it froze) and starts another, which
        # knows how the car is: the presses are inside that time, and that it was the frozen one to the end is looked at.
        sm = t.ssh(rec, "pidof sm", timeout=20)[1].strip()
        t.ssh(rec, f"kill -STOP {sm}", timeout=20)
        try:
            time.sleep(2.5)                 # Cabin asks twice a second and waits a second at most
            unknown = [car.after(key, 1.5)[1] for key in (DOOR, TRUNK)]
            frozen = t.ssh(rec, f"grep -c '^State:.T' /proc/{sm}/status", timeout=20)[1].strip()
        finally:
            t.ssh(rec, f"kill -CONT {sm} 2>/dev/null; true", timeout=20)
        checks.append(check("CONTROL: State Management was frozen while the keys were pressed", sm.isdigit() and frozen == "1", f"pid {sm}"))
        checks.append(check("nobody knows how the car is: a press on the door and on the trunk, and the car is asked for nothing",
                            unknown == [0, 0], f"{unknown} requests"))
        known = car.say("parked")
        time.sleep(3)
        checks.append(check("CONTROL: it answers again, and the door is asked for", known and car.after(DOOR, 7)[1] > 0))
        checks.append(check("the same process", process.pid() == pid, f"{pid}"))
        checks.append(process.inside())
        rec.note("target", "the plugin's own check came first: vehicle/link's refusal was not reached in this guest")
    finally:
        car.close()
    return Outcome.of(checks)
