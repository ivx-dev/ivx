"""The owner's unmodified simulator/replay.py over the eight M0 integration scenarios.

replay.py loads build/host/libivx_policy.so beside its own tree, so the test
stages the locked script and the Bazel-built selector in that layout.
"""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from ivx_sitl.paths import CONTRACT, ORACLE, POLICY, locate


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "simulator").mkdir()
        (root / "build/host").mkdir(parents=True)
        shutil.copy(locate("ivx_experience/simulator/replay.py"), root / "simulator/replay.py")
        shutil.copy(locate(POLICY), root / "build/host/libivx_policy.so")
        integration = locate("_main/integration/scenarios/m0.json").parents[1]
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(sys.path))
        trace = subprocess.run(
            [sys.executable, str(root / "simulator/replay.py"), str(locate(ORACLE).parent),
             str(locate(CONTRACT)), str(integration)],
            check=True, text=True, stdout=subprocess.PIPE, env=env).stdout
    print(trace, end="")
    out = os.environ.get("TEST_UNDECLARED_OUTPUTS_DIR")
    if out:
        Path(out, "traces.jsonl").write_text(trace)
    lines = trace.splitlines()
    if len(lines) != 8 or any('"result": "PASS"' not in line for line in lines):
        sys.exit("expected eight passing M0 traces")
    print("trace_sha256", hashlib.sha256(trace.encode()).hexdigest())


if __name__ == "__main__":
    main()
