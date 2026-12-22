"""Set two reproduce.py records side by side (PLT-COM-T06, M0-AC07).

  compare.py <A.json> <B.json> [json out]

Equal is required for the candidate, the heads, the dirty count, the exit
codes, the dependency SHAs, every digest, every host check and every T0x
check's result by name. Times and durations are shown and never compared.
"""
import json
import sys
from pathlib import Path

a, b = (json.loads(Path(p).read_text()) for p in sys.argv[1:3])
rows, diffs = [], []


def same(scope, x, y):
    ok = x == y and x is not None
    rows.append({"scope": scope, "equal": ok, "A": x, "B": y})
    if not ok:
        diffs.append(scope)


for key in ("candidate", "head", "dirty_files", "exit", "dependency_shas", "host_checks"):
    same(key, a.get(key), b.get(key))
for key in sorted(set(a["digests"]) | set(b["digests"])):
    same(f"digest {key}", a["digests"].get(key), b["digests"].get(key))
for key in sorted(set(a["results"]) | set(b["results"])):
    same(f"results {key}", a["results"].get(key), b["results"].get(key))

out = {"A": a["clone"], "B": b["clone"], "candidate": a["candidate"], "equal": not diffs, "differ": diffs,
       "rows": rows, "times": {c["clone"]: c["seconds"] for c in (a, b)}}
if len(sys.argv) > 3:
    Path(sys.argv[3]).write_text(json.dumps(out, indent=1) + "\n")
for r in rows:
    shown = r["A"] if isinstance(r["A"], str) else json.dumps(r["A"])[:70]
    print(f"{'same' if r['equal'] else 'DIFF'}  {r['scope']:28} {shown}")
print(json.dumps({"equal": not diffs, "differ": diffs}))
sys.exit(0 if not diffs else 1)
