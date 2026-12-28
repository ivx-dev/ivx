"""Run owners' checks before evaluating integration scenarios."""
from contextlib import contextmanager
from pathlib import Path
import datetime
import hashlib
import json
import os
import subprocess as sp
import sys
import tempfile
import uuid

import fastjsonschema

from check_image import plan


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key {key}")
        result[key] = value
    return result


def integration_inputs(root):
    """Validate the replay inputs: schema per file, then one result per event."""
    files = {"fixture": "fixtures/host.json", "scenarios": "scenarios/m0.json",
             "expected": "expected/m0.json"}
    data = {}
    for kind, name in files.items():
        data[kind] = json.loads((root / "integration" / name).read_text(),
                                object_pairs_hook=_unique)
        schema = json.loads((root / "schemas" / f"{kind}.schema.json").read_text())
        fastjsonschema.validate(schema, data[kind])
    for scenario, events in data["scenarios"].items():
        if len(events) != len(data["expected"][scenario]):
            raise ValueError(f"{scenario}: {len(events)} events but "
                             f"{len(data['expected'][scenario])} expected results")
    return data


@contextmanager
def host_record(root, profile):
    """Keep separate per-attempt evidence, including checkout failures."""
    run_id = str(uuid.uuid4())
    reports = root / "reports"
    run = reports / "runs" / run_id
    run.mkdir(parents=True)
    evidence = {
        "run_id": run_id, "profile": profile, "simulator": True,
        "started": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "tiers": ["V0", "V1"], "checks": {"preflight": "FAIL"}, "result": "FAIL",
    }
    try:
        evidence["workspace"] = sp.check_output(
            ["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
        evidence["modified"] = bool(sp.check_output(["git", "status", "--porcelain"], cwd=root))
        yield evidence, run
    except Exception as error:
        evidence["failure_type"] = type(error).__name__
        raise
    finally:
        evidence["finished"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        summary = json.dumps(evidence, indent=2, sort_keys=True) + "\n"
        (run / "host.json").write_text(summary)
        # Keep the original convenience paths in sync with the latest attempt.
        latest = reports / "traces.jsonl"
        if "trace_sha256" in evidence:
            latest.write_bytes((run / "traces.jsonl").read_bytes())
        else:
            latest.unlink(missing_ok=True)
        (reports / "host.json").write_text(summary)


def host(root, src, evidence, run_dir):
    docs = src / "ivx-docs"
    # The replay of the eight M0 traces drives the v0.1 oracle, so they stay
    # byte-identical; the current profile v0.2 is checked beside it.
    api = docs / "architecture/interfaces/v0.1"
    api2 = docs / "architecture/interfaces/v0.2"
    engine = src / "ivx-hmi/experience/attention"
    traces = run_dir / "traces.jsonl"
    evidence["requirements_sha256"] = hashlib.sha256(
        (root / "scripts/requirements.lock").read_bytes()).hexdigest()

    def run(name, command, cwd=root, **kwargs):
        print(f"== {name} ==", flush=True)
        evidence["checks"][name] = "FAIL"
        result = sp.run(command, cwd=cwd, check=True, text=True, **kwargs)
        evidence["checks"][name] = "PASS"
        return result.stdout

    evidence["checks"]["release-inventory"] = "FAIL"
    plan(src, "pi4")
    evidence["checks"]["release-inventory"] = "PASS"
    run("workspace", [sys.executable, "-m", "unittest", "discover", "-s", "tests"])
    run("emulator", [sys.executable, "-m", "unittest", "discover", "-s", "integration/emu/tests"])
    run("invariants-tests", [sys.executable, "-m", "unittest", "discover", "-s", "integration/tests"])
    # The current contract profile gives the check addresses that are deployed (scripts/ci remote).
    run("addresses", [sys.executable, "scripts/check_addresses.py", root, src / "ivx-hmi", api2])
    # The rule that signing applies to a whole bundle's plugin units (check_bundle_units) is ivx-hmi's table, as tree.cmake's is.
    run("bundle-units", [sys.executable, "scripts/check_bundle_units", "--cases", src / "ivx-hmi/plugins/unit_cases.json"])
    run("register", [sys.executable, "validation/check_register.py"], docs)
    # Every id a ledger names is in a register; every PASS names a record that exists (IVX-VAL-002 R1).
    run("trace", [sys.executable, "integration/trace.py", root, docs, src / "ivx-hmi"])
    run("fm", [sys.executable, "research/infotainment/check_radio.py"], docs)
    for repo in ["ivx-device", "meta-ivx", "meta-ivx-bsp"]:
        run(repo, ["scripts/ci", "host"], src / repo)
    env = dict(os.environ, PYTHONPATH=str(src / "artheia"))
    run("protocol", ["sh", "check.sh"], api, env=env)
    run("protocol-v0.2", ["sh", "check.sh"], api2, env=env)
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        # L8 attention selection from the pinned ivx-hmi, with the flags of its
        # //experience/attention BUILD: both tests, then the shared library the
        # replay loads.
        cxx = [os.environ.get("CXX", "c++"), "-std=c++17", "-Wall", "-Wextra", "-Wpedantic", "-Werror"]
        policy = str(engine / "policy.cpp")
        run("l8-build", [*cxx, "-I", str(engine), policy, str(engine / "policy_test.cpp"),
                         "-o", str(out / "policy_test")])
        run("l8-build-fuzz", [*cxx, "-I", str(engine), policy, str(engine / "fuzz.cpp"),
                              str(engine / "fuzz_main.cpp"), "-o", str(out / "fuzz_test")])
        run("l8-policy", [str(out / "policy_test")])
        run("l8-fuzz", [str(out / "fuzz_test")])
        run("l8-library", [*cxx, "-shared", "-fPIC", policy, "-o", str(out / "libivx_policy.so")])
        proto = out / "schema"
        run("generate", [sys.executable, "-m", "artheia.cli", "proto", "emit",
                         "package.art", "--out", proto], api, env=env, stdout=sp.PIPE)
        run("descriptors", ["protoc", f"-I{proto}", f"--descriptor_set_out={out}/model.pb",
                            *sorted(proto.glob("*.proto"))])
        evidence["descriptor_sha256"] = hashlib.sha256((out / "model.pb").read_bytes()).hexdigest()
        evidence["checks"]["inputs"] = "FAIL"
        integration_inputs(root)
        evidence["checks"]["inputs"] = "PASS"
        trace = run("replay", [sys.executable, engine / "replay.py",
                               api, out, root / "integration"], stdout=sp.PIPE,
                    env=dict(os.environ, IVX_POLICY_LIB=str(out / "libivx_policy.so")))
        print(trace, end="")
        traces.write_text(trace)
        evidence["trace_sha256"] = hashlib.sha256(trace.encode()).hexdigest()
        # Independent of the replay and of its expected results.
        run("invariants", [sys.executable, "integration/invariants.py", traces,
                           "integration/scenarios/m0.json"])
    evidence["result"] = "PASS"
