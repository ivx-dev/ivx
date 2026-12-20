"""Run owners' checks before evaluating integration scenarios."""
from pathlib import Path
import datetime
import hashlib
import json
import os
import subprocess as sp
import sys
import tempfile
import uuid

from check_image import plan


def host(profile, src, tools, lock_hash):
    root = Path.cwd()
    docs = src / "ivx-docs"
    api = docs / "architecture/interfaces/v0.1"
    engine = src / "ivx-experience"
    reports = root / "reports"
    reports.mkdir(exist_ok=True)
    summary = reports / "host.json"
    traces = reports / "traces.jsonl"
    traces.unlink(missing_ok=True)
    evidence = {
        "workspace": sp.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "modified": bool(sp.check_output(["git", "status", "--porcelain"])),
        "run_id": str(uuid.uuid4()), "simulator": True,
        "requirements_sha256": hashlib.sha256((root / "scripts/requirements.lock").read_bytes()).hexdigest(),
        "started": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "tools": tools, "profile": profile["manifestId"], "source_lock": lock_hash,
        "sources": {name: pin["sha"] for name, pin in profile["repositories"].items()},
        "tiers": ["V0", "V1"], "checks": {}, "result": "FAIL",
    }

    def run(name, command, cwd=root, **kwargs):
        print(f"== {name} ==", flush=True)
        evidence["checks"][name] = "FAIL"
        result = sp.run(command, cwd=cwd, check=True, text=True, **kwargs)
        evidence["checks"][name] = "PASS"
        return result.stdout

    try:
        evidence["checks"]["release-inventory"] = "FAIL"
        plan(src, "pi4")
        evidence["checks"]["release-inventory"] = "PASS"
        run("workspace", [sys.executable, "-m", "unittest", "discover", "-s", "tests"])
        run("register", [sys.executable, "validation/check_register.py"], docs)
        run("fm", [sys.executable, "research/infotainment/check_radio.py"], docs)
        for repo in ["ivx-device", "meta-ivx", "meta-ivx-bsp", "ivx-experience"]:
            run(repo, ["scripts/ci", "host"], src / repo)
        env = dict(os.environ, PYTHONPATH=str(src / "artheia"))
        run("protocol", ["sh", "check.sh"], api, env=env)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            proto = out / "schema"
            run("generate", [sys.executable, "-m", "artheia.cli", "proto", "emit",
                             "package.art", "--out", proto], api, env=env, stdout=sp.PIPE)
            run("descriptors", ["protoc", f"-I{proto}", f"--descriptor_set_out={out}/model.pb",
                                *sorted(proto.glob("*.proto"))])
            evidence["descriptor_sha256"] = hashlib.sha256((out / "model.pb").read_bytes()).hexdigest()
            trace = run("replay", [sys.executable, engine / "simulator/replay.py",
                                   api, out, root / "integration"], stdout=sp.PIPE)
            print(trace, end="")
            traces.write_text(trace)
            evidence["trace_sha256"] = hashlib.sha256(trace.encode()).hexdigest()
        evidence["result"] = "PASS"
    finally:
        evidence["finished"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        summary.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n")
