#!/usr/bin/env python3
"""IVX system tests on the emulator image (and the bench board): one command runs a queue of cases against a named
image build and leaves a checkable result per case (README.md).

    scripts/ci emu --image agl-ivi-demo-qt-ivx-emu-20261222152314 [--cases E01,E02] [--boots 3]
                   [--target vm | board:USER@HOST]
                   [--artifact aud-graph-check=/path/to/aud-graph-check@<ivx-hmi commit>]
"""
import argparse
import datetime
import json
import os
import shutil
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)

import cases as C                     # noqa: E402
from evidence import Recorder         # noqa: E402
from results import aggregate, exit_code  # noqa: E402
import targets as T                   # noqa: E402

# Where this machine keeps the image builds and the built tools: never in this public
# repository. From the environment (IVX_DEPLOY, IVX_ARTIFACTS), or from integration/emu/local.env
# (KEY=VALUE lines, ignored by git), or the flags.
LOCAL_ENV = os.path.join(HERE, "local.env")


def local_env(path=LOCAL_ENV):
    """KEY=VALUE lines of local.env (comments and blank lines skipped); the environment wins over the file."""
    got = {}
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                got[k.strip()] = v.strip()
    return {**got, **{k: v for k, v in os.environ.items() if k in got or k.startswith("IVX_")}}

GUEST_DIR = "/tmp/ivx-sitl"


def find_artifact(name, given, artifacts_dir):
    """An artifact by name: --artifact NAME=PATH@COMMIT, else the newest artifacts/ivx-hmi/<commit>/NAME whose
    NAME.sha256 matches. Returns {name, path, sha256, commit} or {name, missing: reason}."""
    if name in given:
        spec = given[name]
        path, _, commit = spec.rpartition("@") if "@" in spec else (spec, "", "")
        if not os.path.isfile(path):
            return {"name": name, "missing": f"{path} not found"}
        return {"name": name, "path": path, "sha256": T.sha256(path), "commit": commit or "unknown"}
    if not artifacts_dir:
        return {"name": name, "missing": "no --artifact for it, and no IVX_ARTIFACTS (environment or local.env)"}
    base = os.path.join(artifacts_dir, "ivx-hmi")
    found = []
    if os.path.isdir(base):
        for commit in os.listdir(base):
            p = os.path.join(base, commit, name)
            if os.path.isfile(p):
                found.append((os.path.getmtime(p), commit, p))
    for _, commit, p in sorted(found, reverse=True):
        digest = T.sha256(p)
        recorded = open(p + ".sha256").read().split()[0] if os.path.exists(p + ".sha256") else ""
        if recorded != digest:
            return {"name": name, "missing": f"{p}: sha256 file {'absent' if not recorded else 'differs'}"}
        return {"name": name, "path": p, "sha256": digest, "commit": commit}
    return {"name": name, "missing": f"no --artifact {name}=PATH@COMMIT and none in {base}/<commit>/"}


def install(target, rec, arts):
    """Each artifact into the target, checked by its sha256 there, and, for a program, by its machine against the
    target's (an x86-64 build is not installed on the aarch64 board: the cases that need it are NOT_RUN, saying so).
    Returns {name: guest path} of those installed; target.unplaced says why the others are not."""
    placed = {}
    target.unplaced = {}
    rc, _, _ = target.ssh(rec, f"mkdir -p {GUEST_DIR}")
    rc_m, machine, _ = target.ssh(rec, "uname -m")
    machine = machine.strip() if rc_m == 0 else ""
    for a in arts.values():
        if "missing" in a:
            continue
        built = T.elf_machine(a["path"])
        if built and machine and built != machine:
            target.unplaced[a["name"]] = f"{a['name']} is an {built} build, the target is {machine}"
            rec.note("target", target.unplaced[a["name"]] + ": not installed")
            continue
        dest = f"{GUEST_DIR}/{a['name']}"
        rc, _, err = target.put(rec, a["path"], dest)
        rc2, out, _ = target.ssh(rec, f"sha256sum {dest}")
        if rc == 0 and out.split()[:1] == [a["sha256"]]:
            placed[a["name"]] = dest
        else:
            rec.note("target", f"{a['name']} not installed: exit {rc}, sha256 there {out.split()[:1]}")
    return placed


def evidence(target, rec, mod, mark):
    target.ssh(rec, "journalctl -b --no-pager -o short-monotonic > /tmp/ivx-sitl-journal.txt", timeout=60)
    target.get(rec, "/tmp/ivx-sitl-journal.txt", rec.path("target-journal.txt"))
    if mod.SOUND:
        target.ssh(rec, "PIPEWIRE_RUNTIME_DIR=/run/pipewire pw-dump > /tmp/ivx-sitl-pw-dump.json", timeout=30)
        target.get(rec, "/tmp/ivx-sitl-pw-dump.json", rec.path("target-pw-dump.json"))
        if mark is not None:
            target.speaker_since(rec, mark, "host-speaker.wav")
    if mod.SCREEN:
        target.screen(rec, "host-screen")


def max_load(env):
    """Above this 1-minute load of the build machine a sound case on the VM is not judged: its timing is the machine's,
    not the image's (ivx-image, s-63459f43: E03 failed 4 of 6 boots at load 85-98 on 32 cores, on an image that passes
    when the machine is quieter; nina-controller, s-223d3b6a: the host's recording went silent for 2.2 s at load 50-54
    and stayed clean in three boots at 23-30). IVX_EMU_MAX_LOAD, else the cores' count: ivx-controller's ruling of 23
    December, until the highest load with three clean boots is measured."""
    v = env.get("IVX_EMU_MAX_LOAD", "")
    return float(v) if v else 1.0 * (os.cpu_count() or 1)


def judged_load(target, mod, rec, limit, when):
    """The machine's load, recorded; for a sound case on the VM, the reason it is not judged, or None."""
    load = os.getloadavg()[0]
    rec.note("host", f"load {when}: {load:.1f} (1 min), limit {limit:g} for a sound case on the VM")
    if target.kind == "vm" and mod.SOUND and load > limit:
        return (f"the build machine's load {when} the case, {load:.1f} (1 min), is above {limit:g}: "
                f"a sound case's timing is not judged above it (IVX_EMU_MAX_LOAD)")
    return None


def run_case(target, case_id, mod, boot, out, arts, placed, limit=None):
    rec = Recorder(os.path.join(out, case_id, f"boot-{boot}"))
    limit = max_load(os.environ) if limit is None else limit
    try:
        if mod is None:
            return C.Outcome(C.NOT_RUN, "case not written yet"), rec
        if target.kind not in mod.TARGETS:
            return C.Outcome(C.NOT_RUN, f"the case does not run on a {target.kind}"), rec
        missing = [n for n in mod.NEEDS if n not in placed]
        if missing:
            why = "; ".join(arts[n].get("missing") or getattr(target, "unplaced", {}).get(n)
                            or "not installed in the target" for n in missing)
            return C.Outcome(C.NOT_RUN, f"needs {', '.join(missing)}: {why}"), rec
        busy = judged_load(target, mod, rec, limit, "before")
        if busy:
            return C.Outcome(C.NOT_RUN, busy), rec
        mark = target.speaker_mark(rec) if mod.SOUND else None
        ctx = C.Context(target=target, rec=rec, artifacts=placed, boot=boot, case_id=case_id)
        try:
            outcome = mod.run(ctx)
        except Exception:           # noqa: BLE001 (the rig's own error: the case did not run, it did not fail)
            rec.write("rig-error.txt", traceback.format_exc())
            outcome = C.Outcome(C.NOT_RUN, "rig error: " + traceback.format_exc().strip().splitlines()[-1])
        busy = judged_load(target, mod, rec, limit, "after")
        if busy and outcome.status == C.FAIL:  # a FAIL under that load says nothing of the image; a PASS still holds
            outcome = C.Outcome(C.NOT_RUN, busy + f" (it had failed: {outcome.reason})", outcome.checks)
        try:
            evidence(target, rec, mod, mark)
        except Exception:           # noqa: BLE001
            rec.write("evidence-error.txt", traceback.format_exc())
        return outcome, rec
    finally:
        rec.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", required=True, help="image build name in the deploy directory")
    ap.add_argument("--target", default="vm", help="vm (own QEMU per boot) or board:USER@HOST")
    ap.add_argument("--cases", default="", help="default: every case that runs on the target's kind")
    ap.add_argument("--boots", type=int, default=3, help="boots in a row a PASS needs (board: runs, no reboot)")
    ap.add_argument("--artifact", action="append", default=[], metavar="NAME=PATH@COMMIT")
    ap.add_argument("--prepare-timeout", type=int, default=120, metavar="S",
                    help="how long --prepare may take, in seconds (default 120)")
    ap.add_argument("--prepare", default="", help="a shell line run on the target after each boot, before the "
                    "cases: a DELIBERATE ALTERATION (the red demonstration), recorded in run.json")
    env = local_env()
    ap.add_argument("--deploy", default=env.get("IVX_DEPLOY"), help="the image builds (IVX_DEPLOY)")
    ap.add_argument("--artifacts-dir", default=env.get("IVX_ARTIFACTS"), help="the built tools (IVX_ARTIFACTS)")
    ap.add_argument("--maps", default=env.get("IVX_MAPS", ""), metavar="DIR",
                    help="the navigation's maps, a drive on them and a kept place (IVX_MAPS): E17 needs it, the guest gets the disk")
    ap.add_argument("--out", default=os.path.join(ROOT, "reports", "emu"))
    args = ap.parse_args()

    if args.cases:
        case_ids = [c.strip().upper() for c in args.cases.split(",") if c.strip()]
    else:
        kind = "board" if args.target.startswith("board:") else "vm"
        case_ids = [c for c in C.ORDER if C.load(c) is None or kind in C.load(c).TARGETS]
    # E08's control mutes the sound card itself, as root and without softMute: PipeWire applies the card's volume twice from then
    # on (ivx-hmi audio/README.md), and what plays after it in the same boot is some 25 times too quiet. It comes last.
    case_ids.sort(key=lambda c: c == "E08")
    mods = {c: C.load(c) for c in case_ids}
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    given = dict(a.split("=", 1) for a in args.artifact)
    needs = sorted({n for m in mods.values() if m for n in m.NEEDS})
    arts = {n: find_artifact(n, given, args.artifacts_dir) for n in needs}
    run = {"started": stamp, "cases": case_ids, "boots_required": args.boots, "runner": "integration/emu/run.py",
           "runner_commit": T.git_rev(ROOT, own="integration/emu"), "artifacts": list(arts.values()),
           "prepare": args.prepare or None, "deliberate_alteration": bool(args.prepare)}

    per_boot = {c: [] for c in case_ids}
    kept = None
    target, out = None, None
    try:
        if args.target == "vm":
            image = T.resolve_image(args.image, args.deploy)
            out = os.path.join(args.out, f"{stamp}-{image['name']}" + ("-ALTERED" if args.prepare else ""))
            target = T.VmTarget(image, os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "ivx-sitl", stamp), args.maps)
            run["image"] = image
        elif args.target.startswith("board:"):
            target = T.BoardTarget(args.target[len("board:"):])
            out = os.path.join(args.out, f"{stamp}-board-{args.image}" + ("-ALTERED" if args.prepare else ""))
            run["image"] = {"asked": args.image, "note": "the board runs what it runs; its os-release is in "
                            "boots/boot-1"}
        else:
            ap.error("--target is vm or board:USER@HOST")
    except T.NotRunnable as e:
        out = out or os.path.join(args.out, f"{stamp}-{args.image}")
        for c in case_ids:
            per_boot[c] = [(C.NOT_RUN, str(e))]
        run["target_error"] = str(e)
    os.makedirs(out, exist_ok=True)
    if target:
        run["target"] = target.describe()

    for boot in range(1, args.boots + 1) if target else []:
        brec = Recorder(os.path.join(out, "boots", f"boot-{boot}"))
        failed_here = False
        try:
            try:
                target.boot(brec, boot)
            except T.NotRunnable as e:
                for c in case_ids:
                    per_boot[c].append((C.NOT_RUN, f"target not up: {e}"))
                continue
            if args.prepare:
                brec.note("target", "DELIBERATE ALTERATION follows (--prepare)")
                target.ssh(brec, args.prepare, timeout=args.prepare_timeout)
            placed = install(target, brec, arts)
            for c in case_ids:
                outcome, rec = run_case(target, c, mods[c], boot, out, arts, placed, max_load(env))
                per_boot[c].append((outcome.status, outcome.reason))
                failed_here |= outcome.status == C.FAIL
                with open(os.path.join(rec.dir, "outcome.json"), "w") as f:
                    json.dump({"case": c, "boot": boot, "status": outcome.status, "reason": outcome.reason,
                               "checks": outcome.checks}, f, indent=2)
                print(f"boot {boot} {c} {outcome.status} {outcome.reason[:150]}", flush=True)
        finally:
            keep_to = None
            if failed_here:
                keep_to = os.path.join(args.out, "last-failed-overlay")
                if os.path.isdir(keep_to):
                    shutil.rmtree(keep_to)
            got = target.finish(brec, keep_to=keep_to)
            if got:
                kept = got
                with open(os.path.join(keep_to, "FROM"), "w") as f:
                    f.write(f"{out} boot {boot}\n")
            brec.close()

    summary = {}
    for c in case_ids:
        status, reason, counts = aggregate(per_boot[c], args.boots)
        mod = mods[c]
        summary[c] = status
        res = {"case": c, "title": mod.TITLE if mod else "", "target": target.name if target else args.target,
               "status": status, "reason": reason, "counts": counts, "boots_required": args.boots,
               "boots_run": len(per_boot[c]),
               "per_boot": [{"boot": i, "status": s, "reason": r} for i, (s, r) in enumerate(per_boot[c], 1)]}
        if status == C.FAIL and kept:
            res["kept_overlay"] = kept
        os.makedirs(os.path.join(out, c), exist_ok=True)
        with open(os.path.join(out, c, "result.json"), "w") as f:
            json.dump(res, f, indent=2)
    run["finished"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run["summary"] = summary
    run["exit"] = exit_code(list(summary.values()))
    with open(os.path.join(out, "run.json"), "w") as f:
        json.dump(run, f, indent=2)
    print(f"\n{out}")
    for c in case_ids:
        print(f"  {c} {summary[c]}")
    return run["exit"]


if __name__ == "__main__":
    sys.exit(main())
