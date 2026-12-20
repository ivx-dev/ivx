"""Locate locked inputs in Bazel runfiles. Integration glue, no product logic."""
from pathlib import Path

from python.runfiles import runfiles

_R = runfiles.Create()


def locate(path):
    """Resolve a runfiles path such as 'ivx_docs/LOCKED_SHA' or '_main/sitl/...'."""
    found = _R.Rlocation(path) if _R else None
    if not found or not Path(found).exists():
        raise FileNotFoundError(f"missing runfile {path}; run through Bazel")
    return Path(found)


CONTRACT = "_main/sitl/ivxapi_contract"
ORACLE = "ivx_docs/architecture/interfaces/v0.1/test_protocol.py"
POLICY = "ivx_experience/libivx_policy.so"
