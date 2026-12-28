"""E06 Nina's window: her core runs and her window is on the display with her in it (UI-P08).

Her window is nina-qt's (ivx-hmi), started by the System UI as the compositor's client "ivx-nina"; her core is
nina-car-core. The lines this case was first written for (`ivx.persona/1 ready <appId> nopos`, `applied …`) were the
old view's and are printed by nothing in the image any more: what is judged is what the car shows.

PASS: her core runs, a child of Theia's supervisor with her own user, and keeps its process, her agent's node says it is up, the System UI started her window
and the compositor activated it, its process runs, and on the emulator the picture has her window drawn and it does
not say "Her core is not there". The guest is taken as built: her core answers her window by itself.

BLOCKED while the image holds neither her core nor her window, from a checked absence. Not judged: that she hears or
speaks (no key is asked for here), what her window says of her state (here, asleep), her picture itself."""
import time

from cases import Outcome, check, her_window
from cases.absence import look

ID, TITLE = "E06", "Nina's core runs and her window is on the display with her in it (UI-P08)"
TARGETS = {"vm", "board"}
NEEDS = []
SOUND, SCREEN = False, True

CORE, UI, TREE = "nina-car-core", "ivx-system-ui.service", "/usr/lib/theia/tree.d/nina.json"
APP, WINDOW = "ivx-nina", "nina-car"        # the compositor's name for her window, and its process
READY, STAY, DRAWN = 30, 5, 20              # s: her window started; her core keeps its process; her window drawn


def run(ctx):
    ssh = lambda cmd: ctx.target.ssh(ctx.rec, cmd, timeout=20)[1].strip()       # noqa: E731
    seen = look(ctx, binaries=["nina-car-core", "nina-car"], unit_patterns=["nina*.service"],
                paths=[TREE, "/usr/lib/qt6/qml/Nina", "/usr/lib/qml/Nina"])
    detail = f"looked for {', '.join(seen['looked_for'])}"
    if not seen["found"]:
        return Outcome.of([check("Nina's core and view in image", False, "none: " + detail)],
                          blocked=f"nina-car-core and nina-car not in the image ({detail})")
    checks = [check("Nina's core and view in image", True, ", ".join(seen["found"]))]
    # Her processes, one line each: the pid and the user.
    state = lambda: ssh(f"for p in $(pgrep -f '^/usr/bin/{CORE}( |$)'); do echo $p $(stat -c %U /proc/$p); done")        # noqa: E731
    ui = f"journalctl -b --no-pager -o cat _SYSTEMD_INVOCATION_ID=$(systemctl show -p InvocationID --value {UI})"
    end, started = time.monotonic() + READY, ""
    while True:
        started = ssh(f"{ui} | grep '^ivx-system-ui: {APP} '")
        if "started" in started or time.monotonic() >= end:
            break
        time.sleep(1)
    before = state()
    time.sleep(STAY)
    after = state()
    checks.append(check("her core runs as nina and keeps its process", before == after and len(after.splitlines()) == 1 and after.endswith(" nina"),
                        "; ".join(after.splitlines()) or f"no process {CORE}"))
    # Each start says it once. An install starts every group anew, which is no fault: counted from the last of those on.
    starts = ssh(f"journalctl -b --no-pager -o cat _COMM={CORE} + _COMM=supervisor | "
                 "awk '/restarting all of sup=nina$/ {n = 0} /#nina_agent. up/ {n++} END {print n + 0}'")
    checks.append(check("her core was not started again", starts in ("0", "1"), f"{starts} starts since the supervisor started her group"))
    up = ssh(f"journalctl -b --no-pager -o cat _COMM={CORE} | grep -F '[#nina_agent] up'")
    checks.append(check("her agent's node is up", bool(up), up.splitlines()[0][:120] if up
                        else "no '[#nina_agent] up' among her core's own lines"))
    checks.append(check("the System UI started her window", "started" in started,
                        started or f"no '{APP} started' among the System UI's own lines within {READY} s"))
    active = ssh(f"journalctl -b --no-pager -o cat -t agl-compositor | grep -F 'Activation completed for app_id {APP},'")
    checks.append(check("the compositor activated her window", bool(active), active.splitlines()[-1][-90:] if active
                        else f"no 'Activation completed for app_id {APP}' in the compositor's journal"))
    # by its command line: the kernel's short name of the process is not the program's (pgrep -x finds none)
    pid = ssh(f"pgrep -f '^(/usr/bin/)?{WINDOW}( |$)' | head -1")
    checks.append(check("her window's process runs", pid.isdigit(), f"{WINDOW} pid {pid}" if pid
                        else f"no process {WINDOW}"))
    got = her_window.wait(ctx, lambda r: r["there"], DRAWN, "her-window")
    if got is not None:
        checks.append(check(f"her window is drawn within {DRAWN} s", got["drawn"], got["said"]))
        checks.append(check("it does not say her core is not there", got["there"], got["said"]))
    elif ctx.target.kind == "vm":
        checks.append(check(f"her window is drawn within {DRAWN} s", False, "no picture of the guest's display"))
    return Outcome.of(checks)
