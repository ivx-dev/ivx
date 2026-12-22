"""One clean clone of a candidate, every M0 mode, one record (PLT-COM-T06, M0-AC07).

  reproduce.py <name> <candidate sha> <base dir> [modes...]

Clones https://github.com/ivx-dev/ivx.git into <base>/<name>/ivx and checks the
candidate out. The clone has its own IVX_WORKSPACE (<base>/<name>/work), so it
also gets its own Bazel output bases and Theia workspace. IVX_EXPECTED_SHA is
the candidate, and DISPLAY and WAYLAND_DISPLAY are unset. Each mode runs in
turn (default: sitl host remote grpc audit per). The record goes to
<base>/<name>.json: exit codes, digests, and each check's result by name.
The results are by name only, because pids, times and request ids differ
between runs. compare.py sets two records side by side.
"""
import datetime
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

name, candidate, base = sys.argv[1], sys.argv[2], Path(sys.argv[3]).resolve()
modes = sys.argv[4:] or ["sitl", "host", "remote", "grpc", "audit", "per"]
REMOTE = "https://github.com/ivx-dev/ivx.git"
home = base / name
clone, work = home / "ivx", home / "work"
if clone.exists():
    raise SystemExit(f"{clone} exists: a clean run starts from nothing")
home.mkdir(parents=True)
work.mkdir()
logs = home / "logs"
logs.mkdir()


def sh(*cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw).stdout.strip()


def sha(path):
    p = Path(path)
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None


started = datetime.datetime.now(datetime.timezone.utc)
sh("git", "clone", "-q", REMOTE, str(clone))
sh("git", "-C", str(clone), "checkout", "-q", "--detach", candidate)
head = sh("git", "-C", str(clone), "rev-parse", "HEAD")
env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
env.update(IVX_WORKSPACE=str(work), IVX_EXPECTED_SHA=candidate)

exits, seconds = {}, {}
for mode in modes:
    t = datetime.datetime.now()
    with open(logs / f"{mode}.log", "w") as log:
        exits[mode] = subprocess.run(["nice", "scripts/ci", mode], cwd=clone, env=env, stdout=log,
                                     stderr=subprocess.STDOUT).returncode
    seconds[mode] = round((datetime.datetime.now() - t).total_seconds())
    print(f"{name} {mode} exit {exits[mode]} in {seconds[mode]} s", flush=True)

R = clone / "reports"


def load(rel):
    p = R / rel
    return json.loads(p.read_text()) if p.is_file() else None


def results(report, key="check"):
    return {c[key]: c["result"] for c in (report or {}).get("checks", [])}


host = load("host.json") or {}
native = clone / "bazel-bin/sitl/native/stack"
digests = {
    "source_lock": sha(clone / "manifests/sources.lock.json"),
    "module_lock": sha(clone / "MODULE.bazel.lock"),
    "api_descriptor": host.get("descriptor_sha256"),
    "contract_model": sha(clone / "bazel-bin/sitl/ivxapi_contract/model.pb"),
    "fc_descriptor": sha(clone / "bazel-bin/sitl/native/fc.pb"),
    "legacy_traces": host.get("trace_sha256"),
    "native_trace": sha(R / "sitl/trace.jsonl"),
    "native_scenarios": sha(R / "sitl/scenarios.jsonl"),
    "native_executable": sha(native.resolve()) if native.exists() else None,
}
t05 = load("audit/t05.json") or {}
record = {
    "clone": name,
    "candidate": candidate,
    "head": head,
    "dirty_files": len(sh("git", "-C", str(clone), "status", "--porcelain", "--untracked-files=no").splitlines()),
    "environment": f"fresh clone from {REMOTE}, own IVX_WORKSPACE and Bazel output base, IVX_EXPECTED_SHA set, "
                   "DISPLAY and WAYLAND_DISPLAY unset",
    "commands": [f"scripts/ci {m}" for m in modes],
    "exit": exits,
    "seconds": seconds,
    "started": started.isoformat(timespec="seconds"),
    "finished": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
    "dependency_shas": host.get("sources"),
    "digests": digests,
    "host_checks": host.get("checks"),
    "results": {
        "T01": results(load("remote/t01.json")),
        "T04": results(load("remote/t04.json")),
        "T02": results(load("grpc/t02.json")),
        "T05": {"result": t05.get("result"), "problems": t05.get("problems")},
        "T07": results(load("per/t07.json")),
        "T07_findings": {f["finding"]: f["seen"] for f in (load("per/t07.json") or {}).get("findings", [])},
        "T07_negative": results(load("per/t07-mutant-mem.json")),
    },
}
(base / f"{name}.json").write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
print(json.dumps({"clone": name, "head": head, "exit": exits}))
sys.exit(1 if any(exits.values()) else 0)
