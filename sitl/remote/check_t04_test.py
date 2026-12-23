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


def second_owner_published(d):
    p = d / "second-owner-names.txt"
    ex = json.loads((d / "inventory.json").read_text())
    radio = next(str(int(e["type_hex"], 16)) for q in ex for e in q["owns"] if e["node"] == "radio")
    lines = p.read_text().splitlines()
    p.write_text("\n".join(lines + [l for l in lines if l.split()[:1] == [radio]]) + "\n")


def second_owner_stayed(d):
    (d / "second-owner-state.txt").write_text("exit=143\n")


def second_owner_answered(d):
    p = d / "t01-trace.jsonl"
    second = int((d / "second-owner.pid").read_text())
    lines = p.read_text().splitlines()
    at = max(i for i, l in enumerate(lines) if '"event":"recv_read"' in l)
    row = json.loads(lines[at])
    row["pid"] = second
    p.write_text("\n".join(lines[:at + 1] + [json.dumps(row, separators=(",", ":"))] + lines[at + 1:]) + "\n")


REFUSED = "a second owner started outside the supervisor is refused (exit 78, endpoint published once, one answers)"
CASES = [
    ("control: the run as recorded", None, None),
    ("two nodes share an address", address_twice,
     "by construction: one address per node in the graph, one node per prototype of the model"),
    ("a program started twice", started_twice,
     "by construction: each program once in the supervisor's tree, and started once by it"),
    ("the second owner published the endpoint too", second_owner_published, REFUSED),
    ("the second owner kept running", second_owner_stayed, REFUSED),
    ("the second owner answered", second_owner_answered, REFUSED),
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
