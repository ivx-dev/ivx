"""E02 audio hook: with no audio service running, a stream nobody registered is muted by the image's WirePlumber
hook (aud-graph-check --hook-check, exit 0)."""
from cases import Outcome, check

ID, TITLE = "E02", "audio hook: an unregistered stream is muted (aud-graph-check --hook-check)"
TARGETS = {"vm", "board"}
NEEDS = ["aud-graph-check"]
SOUND, SCREEN = True, False
ENV = "PIPEWIRE_RUNTIME_DIR=/run/pipewire"


def run(ctx):
    tool = ctx.artifacts["aud-graph-check"]
    rc, out, err = ctx.target.ssh(ctx.rec, f"{ENV} {tool} --hook-check", timeout=60)
    tail = (out.strip().splitlines() or [""])[-1][:200]
    return Outcome.of([check("aud-graph-check --hook-check exits 0", rc == 0,
                             f"exit {rc}; {tail or err.strip()[:200]}")])
