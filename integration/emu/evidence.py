"""Evidence a reviewer can check without the rig: every command with where it ran (host or target), its argv, its
exit code, its duration and its output in files beside it."""
import json
import os
import subprocess
import time


class Recorder:
    """One case on one boot: <dir>/commands.jsonl and cmd-<n>.out/.err beside it."""

    def __init__(self, directory):
        self.dir = directory
        os.makedirs(directory, exist_ok=True)
        self.n = 0
        self.log = open(os.path.join(directory, "commands.jsonl"), "a")

    def path(self, name):
        return os.path.join(self.dir, name)

    def run(self, where, argv, timeout=60.0, stdin=None, binary_out=False):
        """Run argv on the host (where says whether its effect is on the host or the target, through ssh) and
        record it. Returns (exit code, stdout, stderr); a timeout is exit code 124, a missing program 127."""
        self.n += 1
        n = self.n
        t = time.monotonic()
        try:
            r = subprocess.run(argv, input=stdin, capture_output=True, timeout=timeout)
            rc, out, err = r.returncode, r.stdout, r.stderr
        except subprocess.TimeoutExpired as e:
            rc, out, err = 124, e.stdout or b"", (e.stderr or b"") + f"\n[rig] timeout after {timeout}s".encode()
        except FileNotFoundError as e:
            rc, out, err = 127, b"", str(e).encode()
        took = round(time.monotonic() - t, 3)
        prefix = f"{where}-cmd-{n:03d}"
        with open(self.path(prefix + ".out"), "wb") as f:
            f.write(out)
        with open(self.path(prefix + ".err"), "wb") as f:
            f.write(err)
        self.log.write(json.dumps({"n": n, "where": where, "argv": argv, "exit": rc, "seconds": took,
                                   "stdout": prefix + ".out", "stderr": prefix + ".err",
                                   "stdin_bytes": len(stdin) if stdin else 0}) + "\n")
        self.log.flush()
        if binary_out:
            return rc, out, err.decode("utf-8", "replace")
        return rc, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")

    def note(self, where, text):
        """A step that is not a command (a wait, a decision), in the same log."""
        self.n += 1
        self.log.write(json.dumps({"n": self.n, "where": where, "note": text}) + "\n")
        self.log.flush()

    def write(self, name, data):
        mode = "wb" if isinstance(data, (bytes, bytearray)) else "w"
        with open(self.path(name), mode) as f:
            f.write(data)
        return self.path(name)

    def close(self):
        self.log.close()
