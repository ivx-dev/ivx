"""E18 The car's screen as a part of a larger monitor: the System UI has the compositor's activation-area, black around it.

The guest's display stays as it is and the area is made smaller than it, which is the same thing to the compositor. The
picture says it, not the setting: a bench image once had the setting and no program that read it (26 December 2026)."""
import time

from cases import BLOCKED, Outcome, check
from cases.e05_system_ui import ACCENT, NEAR, read_picture

ID, TITLE = "E18", "The car's screen as a part of a larger monitor, black around it"
TARGETS = {"vm"}
NEEDS = []
SOUND, SCREEN = False, True

AREA = (1024, 320, 128, 40)         # width, height, x, y; of 1280x400
DARK = 8                            # a channel up to this is black; the theme's background is lighter
HOME = [(20, 32), (85, 32)]         # Home's launcher entry has the accent (E05), counted from the area's corner
INI = "/etc/xdg/weston/weston.ini"
PLACE = f"cp $(readlink -f {INI}) /run/e18.ini && sed -i '/^activation-area/d; s/^transform=.*/&\\nactivation-area=%dx%d+%d,%d/' $(readlink -f {INI})" % AREA
BACK = f"[ ! -f /run/e18.ini ] || {{ cat /run/e18.ini > $(readlink -f {INI}); rm /run/e18.ini; }}"


def outside(w, h, pixel, area=AREA, step=3):
    """How many of the looked-at points outside of the area are not black."""
    aw, ah, ax, ay = area
    return sum(1 for y in range(0, h, step) for x in range(0, w, step)
               if not (ax <= x < ax + aw and ay <= y < ay + ah) and max(pixel(x, y)) > DARK)


def wrong_inside(pixel, area=AREA):
    """[] when Home begins at the area's corner and its picture goes to all four sides of it."""
    aw, ah, ax, ay = area
    bad = [f"no accent at {p} of the area" for p in HOME if any(abs(a - b) > NEAR for a, b in zip(pixel(ax + p[0], ay + p[1]), ACCENT))]
    sides = {"left": [(ax, ay + i) for i in range(0, ah, 4)], "right": [(ax + aw - 1, ay + i) for i in range(0, ah, 4)],
             "top": [(ax + i, ay) for i in range(0, aw, 4)], "bottom": [(ax + i, ay + ah - 1) for i in range(0, aw, 4)]}
    return bad + [f"nothing is drawn at its {side} side" for side, points in sides.items()
                  if sum(max(pixel(*p)) > DARK for p in points) < len(points) / 2]


def run(ctx):
    t, rec = ctx.target, ctx.rec
    ssh = lambda cmd: t.ssh(rec, cmd, timeout=40)[1].strip()        # noqa: E731

    def anew(name):
        """The compositor is started again (the System UI with it); the picture when Home is there."""
        ssh("systemctl restart agl-compositor")
        until = time.monotonic() + 40
        while time.monotonic() < until and "home shown" not in ssh(
                "journalctl --no-pager -o cat _SYSTEMD_INVOCATION_ID=$(systemctl show -p InvocationID --value ivx-system-ui) | grep '^ivx-system-ui:'"):
            time.sleep(1)
        time.sleep(6)               # her window comes after Home
        path = t.screen(rec, name)
        return read_picture(path) if path else None

    first = t.screen(rec, "whole")
    if not first:
        return Outcome(BLOCKED, "no picture of the guest")
    w, h, pixel = read_picture(first)
    checks = [check("CONTROL: before, the picture fills the display", (w, h) == (1280, 400) and outside(w, h, pixel) > 1000,
                    f"{w}x{h}, {outside(w, h, pixel)} points outside of the area are drawn")]
    try:
        ssh(PLACE)
        seen = anew("part")
        out = outside(*seen) if seen else -1
        checks.append(check("outside of the area all is black", out == 0, f"{out} points are not"))
        bad = wrong_inside(seen[2]) if seen else ["no picture"]
        checks.append(check("inside, Home begins at the area's corner and fills it", not bad, "; ".join(bad)))
    finally:
        ssh(BACK)
        seen = anew("whole-again")
    checks.append(check("without the setting it fills the display again", seen and outside(*seen) > 1000, "" if seen else "no picture"))
    return Outcome.of(checks, "the area %dx%d+%d,%d holds the whole System UI" % AREA)
