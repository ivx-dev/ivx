"""E03 audio duck: aud-graph-check's 9 checks on the guest's real graph, and the duck read from outside it, from what
the VM's sound card played (wav.py: the phases from the tool's own events, its clock aligned to the WAV and the
alignment proven, each phase against the reference: own x0.5, ducked x0.125, restored x0.5, within 0.01, the prompt
heard only while ducked)."""
import json
import os

import wav
from cases import NOT_RUN, Outcome, check

ID, TITLE = "E03", "audio duck: 9 of 9 checks, and the duck read from the recorded sound card (x0.125)"
TARGETS = {"vm"}                   # the board's is E04 (no sound card recorded from outside)
NEEDS = ["aud-graph-check"]
SOUND, SCREEN = True, False
ENV = "PIPEWIRE_RUNTIME_DIR=/run/pipewire"
OUT = "/tmp/aud-p07"
CHECKS = 9


def run(ctx):
    return judge(ctx)


def judge(ctx):
    """The tool's run and the duck read from the target's recorded sound (E03 on the VM's card, E04 on the board's
    sink monitor): one judgement for both."""
    tool, t, rec = ctx.artifacts["aud-graph-check"], ctx.target, ctx.rec
    mark = t.speaker_mark(rec)
    if mark is None:
        return Outcome(NOT_RUN, f"target {t.name} gave no recording of its sound")
    # a fresh folder: the tool writes into it and does not make it (without it, it exits 0 having written nothing)
    rc, out, err = t.ssh(rec, f"rm -rf {OUT}; mkdir -p {OUT}; {ENV} {tool} --out {OUT}", timeout=120)
    duck = t.speaker_since(rec, mark, "host-duck.wav")
    got = {}
    for f in ("summary.txt", "events.txt", "levels.csv"):
        local = rec.path(f"target-{f}")
        if t.get(rec, f"{OUT}/{f}", local) == 0:
            with open(local, encoding="utf-8", errors="replace") as fh:
                got[f] = fh.read()

    tail = (out.strip().splitlines() or [""])[-1][:200]
    checks = [check("aud-graph-check exits 0", rc == 0, f"exit {rc}; {tail or err.strip()[:200]}")]
    summary = got.get("summary.txt")
    if summary is None:
        checks.append(check(f"{CHECKS} of {CHECKS} tool checks", False, f"no {OUT}/summary.txt"))
    else:
        lines = [ln.strip() for ln in summary.splitlines()]
        passed = [ln for ln in lines if ln.startswith("PASS ")]
        failed = [ln for ln in lines if ln.startswith("FAIL ")]
        checks.append(check(f"{CHECKS} of {CHECKS} tool checks", len(passed) == CHECKS and not failed,
                            f"{len(passed)} PASS, {len(failed)} FAIL" + (f"; first: {failed[0][:120]}" if failed else "")))

    if "events.txt" not in got:
        checks.append(check("the duck from the recorded sound card", False, f"no {OUT}/events.txt"))
    elif not duck or not os.path.exists(duck):
        checks.append(check("the duck from the recorded sound card", False, "no WAV of this case's sound"))
    else:
        res = wav.analyse(duck, got["events.txt"])
        rec.write("host-duck-levels.csv", wav.csv(res))
        rec.write("host-duck.json", json.dumps({k: v for k, v in res.items() if k != "rows"}, indent=1) + "\n")
        checks += res["checks"]
        if res["ratios"]:
            rec.note("host", "ratios against the reference: " + ", ".join(f"{p} x{r}" for p, r in res["ratios"].items())
                     + f"; offset {res['offset']} s")
    ratios = ""
    if os.path.exists(rec.path("host-duck.json")):
        with open(rec.path("host-duck.json")) as fh:
            r = json.load(fh).get("ratios", {})
        ratios = ", ".join(f"{p} x{v}" for p, v in r.items())
    return Outcome.of(checks, reason_ok=ratios)
