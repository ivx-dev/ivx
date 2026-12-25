"""E03 audio duck: aud-graph-check's 9 checks on the guest's real graph, and the duck read from outside it, from what
the VM's sound card played (wav.py: the phases from the tool's own events, its clock aligned to the WAV and the
alignment proven, each phase against the reference: own x0.5, ducked x0.125, restored x0.5, within 0.01, the prompt
heard only while ducked). Two readings the rig makes itself (step 2 review), since a ratio against a reference that is
itself ducked passes: AGL's role loopbacks in every pw-dump of the run (cases/roles.py), and the reference's own level
against the one kept for the image before it (levels.json, within 1 %) and its own (within 10 %)."""
import json
import os
import re

import wav
from cases import NOT_RUN, Outcome, check, roles

LEVELS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "levels.json")
REF_TOL = 0.10                     # the reference radio within 10 % of the level kept for its image
# ... and within 1 % of the image before it: a level measured on an image and kept for it can't fail by itself
# (ivx-controller, s-223d3b6a, 23 December). 0.31285 in every unaltered boot measured of the images from 20261222152314
# to 20261223090823. A change beyond it is a finding for the image's maker, never a new level to keep.
PREVIOUS_TOL = 0.01
DUMPS = ("before", "during", "after")  # the tool's own pw-dumps, read here by the rig

ID, TITLE = "E03", "audio duck: 9 of 9 checks, and the duck read from the recorded sound card (x0.125)"
TARGETS = {"vm"}                   # the board's is E04 (no sound card recorded from outside)
NEEDS = ["aud-graph-check"]
SOUND, SCREEN = True, False
# PipeWire's manager socket where the image has one: from 20261222215849 its ordinary socket lets no client change
# another's stream (ivx-image, s-223d3b6a), and the tool must, to show the duck. Older images: the ordinary one.
MANAGER = "/run/pipewire/pipewire-0-manager"
ENV = (f"env PIPEWIRE_RUNTIME_DIR=/run/pipewire "
       f"$([ -S {MANAGER} ] && echo PIPEWIRE_REMOTE=pipewire-0-manager)")
OUT = "/tmp/aud-p07"
CHECKS = 9


AUDIOD = "ivx-audiod"

# The tone's first second falls out of the guest's sound while the guest still starts (its screens and Nina load until
# some seconds after ssh answers): 17 of 18 boots failed so when this case ran first, on images that pass after E02
# (ivx-image, s-5d62e618, 24 December). So the case waits for CALM seconds in a row with the processors at least IDLE
# per cent idle. A guest that is not calm within SETTLE seconds is judged as it is: an image always busy is a finding.
CALM, IDLE, SETTLE = 3, 80, 45
SETTLED = (f"n=0; s=0; read _ a b c d e f g h _ < /proc/stat; t0=$((a+b+c+d+e+f+g+h)); i0=$((d+e)); "
           f"while [ $s -lt {SETTLE} ] && [ $n -lt {CALM} ]; do sleep 1; s=$((s+1)); "
           f"read _ a b c d e f g h _ < /proc/stat; t=$((a+b+c+d+e+f+g+h)); i=$((d+e)); "
           f"p=$((100*(i-i0)/(t-t0+1))); t0=$t; i0=$i; echo idle $p; "
           f"if [ $p -ge {IDLE} ]; then n=$((n+1)); else n=0; fi; done; [ $n -ge {CALM} ]")


def run(ctx):
    return judge(ctx)


def settle(t, rec):
    """Wait until the guest has finished starting; what was seen, for the record. Never a verdict by itself."""
    rc, out, _ = t.ssh(rec, SETTLED, timeout=SETTLE + 30)
    idle = [ln.split()[1] for ln in out.splitlines() if ln.startswith("idle ")]
    rec.note("target", f"{'calm' if rc == 0 else f'NOT calm in {SETTLE} s, judged as it is'} after {len(idle)} s; "
                       f"idle per cent each second: {' '.join(idle)}")
    return rc == 0


def audiod_quiet(t, rec):
    """"absent" (no such unit on this image), "inactive" (there and not running: left so), "stopped" (was running,
    now stopped) or "running" (would not stop)."""
    rc, out, _ = t.ssh(rec, f"systemctl list-unit-files --no-legend --no-pager {AUDIOD}.service")
    if not out.strip():
        return "absent"
    rc, out, _ = t.ssh(rec, f"systemctl is-active {AUDIOD}")
    if out.strip() != "active":
        return "inactive"
    t.ssh(rec, f"systemctl stop {AUDIOD}", timeout=30)
    rc, out, _ = t.ssh(rec, f"systemctl is-active {AUDIOD}")
    return "running" if out.strip() == "active" else "stopped"


def audiod_back(t, rec, was):
    """Started again when it was stopped here; True when it runs as before (or was not running before)."""
    if was in ("absent", "inactive"):
        return True
    if was == "stopped":
        t.ssh(rec, f"systemctl start {AUDIOD}", timeout=30)
    rc, out, _ = t.ssh(rec, f"systemctl is-active {AUDIOD}")
    return out.strip() == "active"


def judge(ctx):
    """The tool's run and the duck read from the target's recorded sound (E03 on the VM's card, E04 on the board's
    sink monitor): one judgement for both."""
    tool, t, rec = ctx.artifacts["aud-graph-check"], ctx.target, ctx.rec
    settle(t, rec)
    mark = t.speaker_mark(rec)
    if mark is None:
        return Outcome(NOT_RUN, f"target {t.name} gave no recording of its sound")
    # the image's audio service writes the same mutes as the tool's policy: beside it, the tool's 'no second writer'
    # names its writes (ivx-plugin, ivx-hmi b2a8284). Stopped for the tool's run, started again after it, whatever
    # the run did; a service that will not stop is a red check, not a run to judge.
    rc_m, _, _ = t.ssh(rec, f"test -S {MANAGER}", timeout=15)
    rec.note("target", "PipeWire socket for the tool: " + ("the manager's (pipewire-0-manager)" if rc_m == 0
                                                         else "the ordinary one (this image has no manager socket)"))
    was = audiod_quiet(t, rec)
    try:
        # a fresh folder: the tool writes into it and does not make it (without it, it exits 0 having written nothing)
        rc, out, err = t.ssh(rec, f"rm -rf {OUT}; mkdir -p {OUT}; {ENV} {tool} --out {OUT}", timeout=120)
        duck = t.speaker_since(rec, mark, "host-duck.wav")
        # the rig's own dump, straight after the tool, beside the tool's three
        t.ssh(rec, f"{ENV} pw-dump > {OUT}/rig.json", timeout=30)
    finally:
        back = audiod_back(t, rec, was)
    got = {}
    for f in ("summary.txt", "events.txt", "levels.csv") + tuple(f"{d}.json" for d in DUMPS + ("rig",)):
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
    checks.append(role_check(got))
    checks.append(reference_check(t, rec))
    if was != "absent":
        checks.append(check(f"{AUDIOD} stopped for the tool and running again after it",
                            was == "stopped" and back, f"before: {was}; after: {'active' if back else 'not active'}"))
    ratios = ""
    if os.path.exists(rec.path("host-duck.json")):
        with open(rec.path("host-duck.json")) as fh:
            r = json.load(fh).get("ratios", {})
        ratios = ", ".join(f"{p} x{v}" for p, v in r.items())
    return Outcome.of(checks, reason_ok=ratios)


def role_check(got):
    """AGL's role loopbacks neutral in every dump of the run: the tool's before, during and after, and the rig's."""
    seen, bad, missing = {}, [], []
    for d in DUMPS + ("rig",):
        text = got.get(f"{d}.json")
        if text is None:
            missing.append(d)
            continue
        n, off = roles.problems(text)
        seen[d] = n
        bad += [f"{d}: {b}" for b in off]
    detail = "; ".join(bad[:4]) + (f" (+{len(bad) - 4})" if len(bad) > 4 else "") if bad else \
        "neutral in " + ", ".join(f"{d} {n}" for d, n in seen.items())
    if missing:
        detail += ("; " if detail else "") + "no dump " + ", ".join(missing)
    return check("AGL's role loopbacks neutral (volume 1.0, action mix) in every dump", not bad and not missing,
                 detail)


def expected_reference(t):
    """The level kept for the target's image, or (None, why)."""
    image = (getattr(t, "image", None) or {}).get("name")
    if not image:
        return None, f"target {t.name} names no image: no reference level kept for it"
    with open(LEVELS) as fh:
        kept = json.load(fh).get(image)
    if not kept:
        return None, f"no reference level kept for {image} in levels.json"
    return kept["reference_440"], image


def previous_reference(t):
    """(level, image) kept for the newest image of the same name built before the target's, or (None, None)."""
    build = re.compile(r"(.+)-(\d{14})")
    this = build.fullmatch((getattr(t, "image", None) or {}).get("name") or "")
    if not this:
        return None, None
    with open(LEVELS) as fh:
        kept = json.load(fh)
    before = [m[0] for m in map(build.fullmatch, kept) if m and m[1] == this[1] and m[2] < this[2]]
    return (kept[max(before)]["reference_440"], max(before)) if before else (None, None)


def reference_check(t, rec):
    """The reference radio's own level, not only the ratios against it."""
    want, image = expected_reference(t)
    prev, prev_image = previous_reference(t)
    name = (f"the reference radio's level within {PREVIOUS_TOL * 100:g} % of the previous image's"
            if prev is not None else f"the reference radio's level within {REF_TOL * 100:g} % of its image's")
    if want is None and prev is None:
        return check(name, False, image)
    try:
        with open(rec.path("host-duck.json")) as fh:
            got = json.load(fh)["phases"]["reference"]["radio"]
    except (OSError, KeyError, ValueError):
        return check(name, False, "no reference level measured")
    good, said = True, [f"440 Hz {got:.4f}"]
    if prev is not None:
        good = abs(got - prev) <= PREVIOUS_TOL * prev
        said.append(f"previous image {prev:.4f}, {prev_image} (x{got / prev:.3f})")
    if want is not None:
        good = good and abs(got - want) <= REF_TOL * want
        said.append(f"kept {want:.4f} for {image} (x{got / want:.3f})")
    return check(name, good, "; ".join(said))
