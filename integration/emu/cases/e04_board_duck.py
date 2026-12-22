"""E04 audio duck on the board: E03 on the bench Pi 4, judged the same way (cases/e03_duck.judge). The sound is
recorded from the board's default sink's monitor (BoardTarget: pw-record, a passive tap), not from a VM's card. The
board runs the stock AGL image with no IVX WirePlumber fragment, so its built-in ducking is active there: the result
is recorded as found, and a FAIL with its reason (its ratios) is a result. The tool must be built for the board
(aarch64): the runner does not install another machine's build, and the case is NOT_RUN, saying so."""
from cases.e03_duck import judge

ID, TITLE = "E04", "audio duck on the board: E03 on the Pi 4, recorded as found"
TARGETS = {"board"}
NEEDS = ["aud-graph-check"]
SOUND, SCREEN = True, False


def run(ctx):
    return judge(ctx)
