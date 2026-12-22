"""The audit must fail what PLT-COM-T05 forbids. Runs com_deps.py on the
inputs scripts/audit-com gives it (the control must pass), then on copies
broken one way each, every one of which must fail for the right reason.

Usage: com_deps_test.py <out> <src> <ivx root> <bazel deps> <manifest dir> <binaries...>
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
_, src, root, deps, manifests = sys.argv[1:6]
binaries = sys.argv[6:]


def audit(tmp, root=root, deps=deps, manifests=manifests, binaries=binaries):
    out = Path(tmp) / f"out-{len(list(Path(tmp).glob('out-*')))}"
    out.mkdir()
    r = subprocess.run([sys.executable, str(HERE / "com_deps.py"), str(out), src, str(root), str(deps),
                        str(manifests), *map(str, binaries)], capture_output=True, text=True)
    return r.returncode, r.stdout


cases = []
with tempfile.TemporaryDirectory() as tmp:
    t = Path(tmp)
    rc, _ = audit(tmp)
    cases.append(("control: the inputs as given pass", rc == 0))

    gone = [b if Path(b).name != "t02-client" else str(t / "t02-client") for b in binaries]
    rc, text = audit(tmp, binaries=gone)
    cases.append(("a binary it must read is missing (the T02 client)",
                  rc != 0 and "t02-client is missing" in text and "run scripts/ci remote and grpc first" in text))

    clone = t / "ivx"
    subprocess.run(["git", "clone", "-q", "--shared", root, str(clone)], check=True)
    wf = clone / ".github/workflows/remote.yml"
    wf.write_text(wf.read_text().replace("python3-venv rsync iproute2", "python3-venv rsync iproute2 libvsomeip3-dev", 1))
    rc, text = audit(tmp, root=clone)
    cases.append(("a SOME/IP package in the workflow's apt line", rc != 0 and "remote.yml" in text and "vsomeip" in text))

    d = t / "bazel-deps.txt"
    d.write_text(Path(deps).read_text() + "@vsomeip//:vsomeip3\n")
    rc, text = audit(tmp, deps=d)
    cases.append(("a SOME/IP package in Bazel's closure", rc != 0 and "bazel: @vsomeip" in text))

    m = t / "manifests"
    shutil.copytree(manifests, m)
    f = next(p for p in sorted(m.glob("*.json")) if '"binding": "tipc"' in p.read_text())
    f.write_text(f.read_text().replace('"binding": "tipc"', '"binding": "someip"', 1))
    rc, text = audit(tmp, manifests=m)
    cases.append(("a someip binding in the deployment", rc != 0 and "bindings:" in text and "someip" in text))

for name, ok in cases:
    print(f"{'PASS' if ok else 'FAIL'}  audit self-test: {name}")
failed = [n for n, ok in cases if not ok]
print(json.dumps({"audit_self_test": "FAIL" if failed else "PASS", "cases": len(cases), "failed": len(failed)}))
sys.exit(1 if failed else 0)
