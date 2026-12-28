"""E11 native with the agent absent: with Nina's core stopped, the System UI stays, Home is shown, and the radio is
started and stopped from Home's card as before. M1's gate: "native still usable with agent absent" (IVX
Implementation Roadmap v0.2, section 5, M1), which the ledger has on the host only (S02).

Her core is a child of Theia's supervisor, which would start her again at once: so her file is taken out of its tree,
and the tree is read again. She must stay stopped for the case's time: if something starts her the case fails.
Afterwards her file is put back, and the case says whether she came back: the target is left as it was found. Her window
must say that her core is not there while it is not, and have her again once it is: a window that shows her present
when nobody answers is a mistaken state.

BLOCKED when the image has no web radio (looked for). An image without her core at all is the same case with
nothing to stop, and it says so. NOT_RUN as E10: the button's place not kept, no way to the station."""
import time

from cases import NOT_RUN, Outcome, base, check, her_window, radio
from cases.e05_system_ui import read_picture, shows_home

ID, TITLE = "E11", "native with the agent absent: her core stopped, Home stays and the radio plays from its card"
TARGETS = {"vm"}
NEEDS = []
SOUND, SCREEN = True, True
HERS = "nina-car-core"              # her process
TREE = "/usr/lib/theia/tree.d/nina.json"
AWAY = "/usr/lib/theia/nina.json.e11"        # beside the folder, on the same disk: a rename, and still there after a crash
READ = "/opt/theia/bin/theia-tree reload"
STAYS, BACK = 5, 30                 # s: stopped, it stays so; started again, it runs within this
FOUND = 20                          # s: her window has her again (6 s after a minute away, 3 s after 6 s, seen)


def running(ctx):
    """Her processes' numbers, "" when she is not there."""
    return " ".join(ctx.target.ssh(ctx.rec, f"pgrep -f '^/usr/bin/{HERS}( |$)'", timeout=20)[1].split())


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
    tree = ctx.target.ssh(ctx.rec, f"ls -d {TREE} 2>/dev/null", timeout=20)[1].strip()
    hers = running(ctx)
    if bool(tree) != bool(hers):
        return Outcome.of(checks + [check("she runs as a child of the supervisor", False, f"{TREE}: {'there' if tree else 'not there'}; "
                                          f"process: {hers or 'none'}")])
    before = radio.ui_state(ctx)
    if hers:
        ctx.target.ssh(ctx.rec, f"mv {TREE} {AWAY} && {READ}", timeout=60)
        time.sleep(STAYS)
        now = running(ctx)
        checks.append(check(f"she stays stopped for {STAYS} s", not now, f"process {now}" if now else "no process"))
    else:
        checks.append(check("she is stopped", True, f"no {HERS} and no {TREE} on this target: absent as found"))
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
        still = running(ctx)
        if hers:
            checks.append(check("she stayed away through it", not still, f"process {still}" if still else "no process"))
        end = radio.ui_state(ctx)
        checks.append(check("the System UI kept its process through it", before == end, f"{before} -> {end}"))
    finally:
        if hers:
            ctx.target.ssh(ctx.rec, f"mv {AWAY} {TREE} && {READ}", timeout=60)
            limit, back = time.monotonic() + BACK, ""
            while time.monotonic() < limit and not back:
                back = running(ctx)
                if not back:
                    time.sleep(1)
            checks.append(check(f"started again, she runs within {BACK} s (the target as it was found)",
                                bool(back), f"process {back}" if back else "no process"))
            again = her_window.wait(ctx, lambda r: r["there"], FOUND, "host-she-is-back")
            if again is not None:
                checks.append(check(f"her window has her again within {FOUND} s", again["there"], again["said"]))
    if why:
        return Outcome(NOT_RUN, why, checks)
    return Outcome.of(checks)
