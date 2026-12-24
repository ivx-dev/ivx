"""E11 native with the agent absent: with Nina's core stopped, the System UI stays, Home is shown, and the radio is
started and stopped from Home's card as before. M1's gate: "native still usable with agent absent" (IVX
Implementation Roadmap v0.2, section 5, M1), which the ledger has on the host only (S02).

Her core is stopped by systemd, as an operator would; her window's unit too, where the image has one. It must stay
stopped by itself for the case's time: if something starts it again the case fails and names it. Afterwards what was
stopped is started again, and the case says whether it came back: the target is left as it was found. Her window
must say that her core is not there while it is not, and have her again once it is: a window that shows her present
when nobody answers is a mistaken state.

BLOCKED when the image has no web radio (looked for). An image without her core at all is the same case with
nothing to stop, and it says so. NOT_RUN as E10: the button's place not kept, no way to the station."""
import time

from cases import NOT_RUN, Outcome, base, check, her_window, radio
from cases import units as U
from cases.e05_system_ui import read_picture, shows_home

ID, TITLE = "E11", "native with the agent absent: her core stopped, Home stays and the radio plays from its card"
TARGETS = {"vm"}
NEEDS = []
SOUND, SCREEN = True, True
HERS = "nina*.service"
STAYS, BACK = 5, 30                 # s: stopped, it stays so; started again, it runs within this
FOUND = 20                          # s: her window has her again (6 s after a minute away, 3 s after 6 s, seen)


def active(ctx, names):
    if not names:
        return {}
    out = ctx.target.ssh(ctx.rec, "systemctl is-active " + " ".join(names), timeout=20)[1].split()
    return dict(zip(names, out + ["unknown"] * len(names)))


def run(ctx):
    blocked, checks = radio.absent(ctx)
    if blocked:
        return Outcome.of(checks, blocked=blocked)
    blocked, more = base.ensure(ctx)
    checks += more
    if blocked:
        return Outcome.of(checks, blocked=blocked)
    if not all(c["pass"] for c in checks):
        return Outcome.of(checks)
    checks += radio.ready(ctx)
    if not all(c["pass"] for c in checks):
        return Outcome.of(checks)
    units, files = U.read(ctx, [HERS])
    hers = [n for n in U.family(units, files, HERS) if active(ctx, [n]).get(n) == "active"]
    before = radio.ui_state(ctx)
    if hers:
        ctx.target.ssh(ctx.rec, "systemctl stop " + " ".join(hers), timeout=60)
        time.sleep(STAYS)
        now = active(ctx, hers)
        checks.append(check(f"her units stay stopped for {STAYS} s", "active" not in now.values() and
                            "activating" not in now.values(), ", ".join(f"{n} {s}" for n, s in now.items())))
    else:
        checks.append(check("her units stopped", True, f"none runs on this target (looked for {HERS}): absent as found"))
    try:
        after = radio.ui_state(ctx)
        checks.append(check("the System UI kept its process when she left", before == after and
                            "ActiveState=active" in after, f"{before} -> {after}"))
        picture = ctx.target.screen(ctx.rec, "host-without-her")
        wrong = shows_home(*read_picture(picture)) if picture else ["no picture of the guest's display"]
        checks.append(check("the picture is Home", not wrong, "; ".join(wrong) or "Home is the selected entry"))
        if hers and picture:
            told = her_window.read(picture)
            checks.append(check("her window says her core is not there", told["absent"], told["said"]))
        why, more = radio.play_and_stop(ctx)
        checks += more
        still = active(ctx, hers)
        if hers:
            checks.append(check("she stayed away through it", "active" not in still.values(),
                                ", ".join(f"{n} {s}" for n, s in still.items())))
        end = radio.ui_state(ctx)
        checks.append(check("the System UI kept its process through it", before == end, f"{before} -> {end}"))
    finally:
        if hers:
            ctx.target.ssh(ctx.rec, "systemctl start " + " ".join(hers), timeout=60)
            limit, back = time.monotonic() + BACK, {}
            while time.monotonic() < limit:
                back = active(ctx, hers)
                if set(back.values()) == {"active"}:
                    break
                time.sleep(1)
            checks.append(check(f"started again, she runs within {BACK} s (the target as it was found)",
                                set(back.values()) == {"active"}, ", ".join(f"{n} {s}" for n, s in back.items())))
            again = her_window.wait(ctx, lambda r: r["there"], FOUND, "host-she-is-back")
            if again is not None:
                checks.append(check(f"her window has her again within {FOUND} s", again["there"], again["said"]))
    if why:
        return Outcome(NOT_RUN, why, checks)
    return Outcome.of(checks)
