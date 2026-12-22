"""The judge must fail what T01 forbids. Runs check_t01.py on the good trace of
this run and on copies broken one way each; every broken copy must FAIL.
Usage: check_t01_test.py <report dir with a passing t01-trace.jsonl>"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
good_dir = Path(sys.argv[1])
good = [json.loads(l) for l in (good_dir / "t01-trace.jsonl").read_text().splitlines() if l.strip()]


def judge(lines, neg_rc=1, noroute="error: 'RadioRef' is not a member"):
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "t01-trace.jsonl").write_text("".join(json.dumps(l) + "\n" for l in lines))
        (d / "noroute-build.log").write_text(noroute)
        r = subprocess.run([sys.executable, str(HERE / "check_t01.py"), str(d), str(neg_rc), "0"],
                           capture_output=True, text=True)
        return r.returncode == 0


def step_of(lines):
    cur, out = None, []
    for l in lines:
        if "step" in l:
            cur = l["step"].split()[0]
        out.append(cur)
    return out


def edit(fn):
    lines = [dict(l) for l in good]
    steps = step_of(lines)
    return [x for x in (fn(l, s) for l, s in zip(lines, steps)) if x is not None]


console1 = next(l for l in good if "step" in l and l["step"].startswith("2"))["pids"]["console"]
mutants = {
    "the Radio answers from the Shell's own process (in-process path)":
        edit(lambda l, s: {**l, "pid": int(console1)} if s == "1" and l.get("node") == "radio" else l),
    "no outcome reaches the Shell":
        edit(lambda l, s: None if s == "1" and l.get("event") == "recv_outcome" else l),
    "the old generation's request is accepted":
        edit(lambda l, s: None if s == "3" and l.get("event") == "refused_stale" else l),
    "the Shell's lines come from the tuner pid":
        edit(lambda l, s: {**l, "pid": 1} if s == "4" and l.get("node") == "shell" else l),
    "killing the tuner restarted the console too":
        edit(lambda l, s: {**l, "pids": {**l["pids"], "console": "1"}}
             if "step" in l and l["step"].startswith("3") else l),
}
# Step 5 with an answer in it: move step 6's delivered lines into step 5.
lines = [dict(l) for l in good]
i5 = next(i for i, l in enumerate(lines) if "step" in l and l["step"].startswith("5"))
answer = next(l for l in lines if l.get("event") == "recv_read_reply")
mutants["something answers while the tuner is held stopped"] = lines[:i5 + 1] + [answer] + lines[i5 + 1:]

failures = []
if not judge(good):
    failures.append("the good trace does not pass")
for name, lines in mutants.items():
    if judge(lines):
        failures.append(f"not caught: {name}")
if judge(good, neg_rc=0, noroute="Build completed successfully"):
    failures.append("not caught: the Shell builds without the route")
for f in failures:
    print("FAIL", f)
print(json.dumps({"judge_self_test": "FAIL" if failures else "PASS",
                  "mutants": len(mutants) + 1, "caught": len(mutants) + 1 - len([f for f in failures if f.startswith("not")])}))
sys.exit(1 if failures else 0)
