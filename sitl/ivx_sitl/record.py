"""Record a SITL evidence run: scenario traces plus the identity of every input.

bazel run //sitl:record [-- --scenarios FILE --expected FILE --out DIR]

Writes <out>/runs/<run_id>/{sitl.json,traces.jsonl} and mirrors the latest
attempt in <out>/sitl.json and <out>/traces.jsonl, following the host.json
convention of scripts/run-host-tests. Exit status 1 when an invariant in
ivx_sitl.invariants is violated, a trace differs from the expected file,
a reset does not repeat it or a fetched source differs from the lock.
"""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import uuid

from ivx_sitl import cabin as sitl
from ivx_sitl.contract import load
from ivx_sitl.paths import CONTRACT, POLICY, locate
from ivx_sitl.policy import Selector

LOCKED = {"ivx-docs": "ivx_docs", "ivx-experience": "ivx_experience", "artheia": "artheia"}


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def workspace_identity(root):
    try:
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
        dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=root))
        return head, dirty
    except (OSError, subprocess.CalledProcessError):
        return None, None


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scenarios", help="scenario JSON (default: sitl/scenarios/sitl0.json)")
    parser.add_argument("--expected", help="expected results JSON (default: sitl/expected/sitl0.json)")
    parser.add_argument("--out", default="reports/sitl", help="evidence directory, relative to the workspace")
    args = parser.parse_args()
    root = Path(os.environ.get("BUILD_WORKSPACE_DIRECTORY", "."))
    cwd = Path(os.environ.get("BUILD_WORKING_DIRECTORY", "."))
    scenarios_path = cwd / args.scenarios if args.scenarios else locate("_main/sitl/scenarios/sitl0.json")
    expected_path = cwd / args.expected if args.expected else locate("_main/sitl/expected/sitl0.json")
    scenarios = json.loads(Path(scenarios_path).read_text())
    expected = json.loads(Path(expected_path).read_text())

    run_id = str(uuid.uuid4())
    started = datetime.datetime.now(datetime.timezone.utc).isoformat()
    cabin = sitl.Cabin(load(), Selector())
    results, trace, violations = sitl.play(cabin, scenarios)
    again, trace_again, _ = sitl.play(cabin, scenarios)
    mismatches = sorted(k for k in set(expected) | set(results) if expected.get(k) != results.get(k))
    head, dirty = workspace_identity(root)
    lock = json.loads(locate("_main/manifests/sources.lock.json").read_text())
    contract = locate(CONTRACT)
    evidence = {
        "run_id": run_id, "tier": "V1", "simulator": True, "started": started,
        "finished": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "workspace": head, "modified": dirty,
        "source_lock": sha256(locate("_main/manifests/sources.lock.json")),
        "sources": {key: locate(f"{repo}/LOCKED_SHA").read_text().strip()
                    for key, repo in LOCKED.items()},
        "sources_match_lock": all(locate(f"{repo}/LOCKED_SHA").read_text().strip()
                                  == lock[key]["sha"] for key, repo in LOCKED.items()),
        "descriptor_sha256": sha256(contract / "model.pb"),
        "policy_sha256": sha256(locate(POLICY)),
        "scenarios": Path(scenarios_path).name,
        "scenarios_sha256": sha256(scenarios_path),
        "expected_sha256": sha256(expected_path),
        "trace_sha256": hashlib.sha256(trace.encode()).hexdigest(),
        "repeatable": trace == trace_again and results == again,
        "mismatches": mismatches,
        "violations": violations,
        "python": platform.python_version(),
        "host": f"{platform.system()} {platform.machine()}",
    }
    evidence["result"] = "PASS" if (not mismatches and not violations and evidence["repeatable"]
                                    and evidence["sources_match_lock"]) else "FAIL"
    out = root / args.out
    run_dir = out / "runs" / run_id
    run_dir.mkdir(parents=True)
    summary = json.dumps(evidence, indent=2, sort_keys=True) + "\n"
    for directory in (run_dir, out):
        (directory / "sitl.json").write_text(summary)
        (directory / "traces.jsonl").write_text(trace)
    print(summary, end="")
    print("evidence:", run_dir)
    return 0 if evidence["result"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
