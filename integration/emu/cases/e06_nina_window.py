"""E06 Nina's window: her core and her view start; the view prints `ivx.persona/1 ready <appId> nopos` and, placed,
`applied <rev> - - <w> <h> <vis>` (UI-P08; nina-car-tests ivx-wayland.spec reads the same lines on a host).

BLOCKED while the image holds neither, from a checked absence; once they are in the image, NOT_RUN until the
launcher's names are known (s-223d3b6a need 4)."""
from cases import NOT_RUN, Outcome, check
from cases.absence import look

ID, TITLE = "E06", "Nina's core and view start; the view says ready under ivx.persona/1 and is placed (UI-P08)"
TARGETS = {"vm", "board"}
NEEDS = []
SOUND, SCREEN = False, True


def run(ctx):
    seen = look(ctx, binaries=["nina-car-core", "nina-car"],
                unit_patterns=["nina*.service"],
                paths=["/usr/lib/qt6/qml/Nina", "/usr/lib/qml/Nina"])
    detail = f"looked for {', '.join(seen['looked_for'])}"
    if not seen["found"]:
        return Outcome.of([check("Nina's core and view in image", False, "none: " + detail)],
                          blocked=f"nina-car-core and nina-car not in the image ({detail})")
    return Outcome(NOT_RUN, f"found {', '.join(seen['found'])}; this case's check is not written yet "
                            f"(the launcher's names from ivx, s-223d3b6a need 4)",
                   [check("Nina's core and view in image", True, ", ".join(seen["found"]))])
