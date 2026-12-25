"""E15 Climate as a plugin of its own: a press on its view and the car is asked for exactly that; the process runs under the
supervisor inside its bound and is the same one afterwards.

Shown by the picture that is kept, and judged by nobody here: that the card and the view show the car's answer. Not shown:
Nina with it (the 45 questions), the full view, a real climate."""
from cases import Outcome, asked, check

ID, TITLE = "E15", "Climate: a press on warmer and cooler, and the car is asked for both front sides and nothing else"
TARGETS = {"vm"}
NEEDS = []
SOUND, SCREEN = False, True

TAB, WARMER, COOLER = "home.tab.climate", "climate.warmer", "climate.cooler"
# In a third of the screen the view has one temperature and sets both zones (the plugin's SimpleView.qml).
SIGNALS = {f"Vehicle.Cabin.HVAC.Station.Row1.{side}.Temperature" for side in ("Driver", "Passenger")}


def run(ctx):
    status, why, checks, process = asked.begin(ctx, "hvac", (TAB, WARMER, COOLER))
    if status:
        return Outcome(status, why, checks)
    pid, car = process.pid(), asked.Car(ctx)
    try:
        checks.append(check("the car's side is there", car.there()))
        got, _ = car.after(TAB)
        checks.append(check("CONTROL: to open the view asks the car for nothing", got == {}, f"{len(got)} signals"))
        up, _ = car.after(WARMER)
        down, _ = car.after(COOLER)
        ctx.target.screen(ctx.rec, "host-climate")
        checks.append(check("warmer: the car is asked for both front temperatures and for nothing else", set(up) == SIGNALS, f"{up}"))
        checks.append(check("cooler: the same two, each lower", set(down) == SIGNALS and all(down[k] < up.get(k, -99) for k in SIGNALS), f"{down}"))
        checks.append(check("the same process", process.pid() == pid, f"{pid}"))
        checks.append(process.inside())
    finally:
        car.close()
    return Outcome.of(checks)
