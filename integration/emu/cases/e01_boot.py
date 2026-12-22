"""E01 boot: the image boots headless; PipeWire, WirePlumber and the compositor run; AGL's audiomixer service is
disabled and inactive (the IVX audio service is the only one that sets volumes)."""
from cases import Outcome, check
from cases import units as U

ID, TITLE = "E01", "boot: pipewire, wireplumber, agl-compositor active; agl-service-audiomixer disabled, inactive"
TARGETS = {"vm", "board"}
NEEDS = []
SOUND = SCREEN = False

RUNNING = [("pipewire", "pipewire.service"), ("wireplumber", "wireplumber*.service"),
           ("agl-compositor", "agl-compositor*.service")]
OFF = ("agl-service-audiomixer", "agl-service-audiomixer.service")


def run(ctx):
    units, files = U.read(ctx, [p for _, p in RUNNING] + [OFF[1]])
    checks = []
    for label, pattern in RUNNING:
        names = U.family(units, files, pattern)
        if not names:
            checks.append(check(f"{label} active", False, f"unit not found ({pattern})"))
            continue
        states = {n: units.get(n, ("not-loaded", "inactive", "dead")) for n in names}
        inactive = {n: s for n, s in states.items() if s[1] != "active"}
        checks.append(check(f"{label} active", not inactive,
                            ", ".join(f"{n} {s[1]}/{s[2]}" for n, s in states.items())))
    label, name = OFF
    if name not in units and name not in files:
        checks.append(check(f"{label} disabled and inactive", False, f"unit not found ({name})"))
    else:
        enabled = files.get(name, "?")
        active = units.get(name, ("-", "inactive", "dead"))[1]
        checks.append(check(f"{label} disabled and inactive", enabled == "disabled" and active == "inactive",
                            f"{name} {enabled}, {active}"))
    return Outcome.of(checks)
