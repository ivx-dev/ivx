"""E05 System UI start: the ivx-hmi System UI starts under agl-compositor and shows Home (UI-P06).

BLOCKED while the image holds no System UI, from a checked absence. When it is in the image this case has no check
yet (its unit name comes from ivx, s-223d3b6a need 4): it says so as NOT_RUN instead of passing."""
from cases import NOT_RUN, Outcome, check
from cases.absence import look

ID, TITLE = "E05", "System UI starts under agl-compositor and shows Home (UI-P06)"
TARGETS = {"vm", "board"}
NEEDS = []
SOUND, SCREEN = False, True


def run(ctx):
    # ivx-hmi's executable (system-ui/CMakeLists.txt: ivx-system-ui). Not the emulator's own ivx-shell
    # (meta-ivx-emu: agl-compositor's background and app activation), which is in the image and is not the System UI.
    seen = look(ctx, binaries=["ivx-system-ui"],
                unit_patterns=["*system-ui*.service", "*systemui*.service"],
                paths=["/usr/share/ivx-hmi", "/usr/lib/ivx-hmi"])
    detail = f"looked for {', '.join(seen['looked_for'])}"
    if not seen["found"]:
        return Outcome.of([check("System UI in image", False, "none: " + detail)],
                          blocked=f"ivx-hmi System UI not in the image ({detail})")
    return Outcome(NOT_RUN, f"found {', '.join(seen['found'])}; this case's check is not written yet "
                            f"(unit names from ivx, s-223d3b6a need 4)",
                   [check("System UI in image", True, ", ".join(seen["found"]))])
