"""Mutants of a passing T04 run's evidence: each must fail check_t04.py's
by-construction and inventory checks (the owner's T04 of 23 December 2026).

Usage: check_t04_test.py <report dir of a run> <component.art>
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
run, art = Path(sys.argv[1]), sys.argv[2]


def judge(d):
    subprocess.run([sys.executable, str(HERE / "check_t04.py"), str(d), art], capture_output=True)
    return {c["check"]: c["result"] for c in json.loads((d / "t04.json").read_text())["checks"]}


def address_twice(d):
    ex = json.loads((d / "executor.json").read_text())

    def nodes(n):
        return n.get("nodes", []) + [x for c in n.get("children", []) for x in nodes(c)]
    a, b = nodes(ex)[:2]
    b["tipc_type"], b["tipc_instance"] = a["tipc_type"], a["tipc_instance"]
    (d / "executor.json").write_text(json.dumps(ex))


def started_twice(d):
    p = d / "inventory-ps.txt"
    lines = p.read_text().splitlines()
    row = next(l for l in lines[1:] if len(l.split()) >= 4)
    p.write_text("\n".join(lines + [row]) + "\n")


def second_owner_unseen(d):
    p = d / "second-owner-names.txt"
    seen, out = set(), []
    for l in p.read_text().splitlines():
        key = tuple(l.split()[:2])
        if len(key) == 2 and key[0].isdigit() and key in seen:
            continue
        seen.add(key)
        out.append(l)
    p.write_text("\n".join(out) + "\n")


CASES = [
    ("control: the run as recorded", None, None),
    ("two nodes share an address", address_twice,
     "by construction: one address per node in the graph, one node per prototype of the model"),
    ("a program started twice", started_twice,
     "by construction: each program once in the supervisor's tree, and started once by it"),
    ("the second owner not seen", second_owner_unseen,
     "a second owner that appears outside the supervisor is seen by the inventory (endpoint published twice)"),
]
failed = 0
for name, mutate, must_fail in CASES:
    with tempfile.TemporaryDirectory() as t:
        d = Path(t) / "r"
        shutil.copytree(run, d)
        if mutate:
            mutate(d)
        got = judge(d)
        ok = all(r in ("PASS", "EXPECTED_FAIL") for r in got.values()) if mutate is None else got.get(must_fail) == "FAIL"
    failed += not ok
    print(f"{'PASS' if ok else 'FAIL'}  T04 judge: {name}")
print(json.dumps({"t04_judge_self_test": "PASS" if not failed else "FAIL", "cases": len(CASES), "failed": failed}))
sys.exit(1 if failed else 0)
