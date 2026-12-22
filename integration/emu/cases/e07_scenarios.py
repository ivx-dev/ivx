"""E07 M0 scenarios in the guest: the integrated host-path scenarios binary (ivx sitl/native:scenarios, built by the
pinned GCC 15.3 toolchain) runs inside the target and gives the same result as on the build host: S01, S02, S05 and
S06 PASS, the rest NOT_RUN with their milestone. It shows that the composed stack's logic runs unchanged on the
image's userland; it is still one process with in-process mailboxes, so nothing here is transport evidence.

The binary is built for the build host and names its loader /lib64/ld-linux-x86-64.so.2, which the AGL image does
not have; the case runs it through the target's own loader (the image's glibc is newer than the 2.38 it needs) and
records which. A target build through the image's SDK would not need this."""
from cases import Outcome, check

ID, TITLE = "E07", "M0 scenarios: the integrated scenarios binary passes inside the target"
TARGETS = {"vm", "board"}
NEEDS = ["scenarios"]
SOUND = SCREEN = False
LAST = '{"result":"PASS","scope":"integrated-host","run":"S01 S02 S05 S06"}'


def run(ctx):
    tool = ctx.artifacts["scenarios"]
    rc, out, _ = ctx.target.ssh(ctx.rec, "ls /lib/ld-linux-x86-64.so.2 /usr/lib/ld-linux-x86-64.so.2 "
                                         "/lib64/ld-linux-x86-64.so.2 2>/dev/null")
    loaders = out.split()
    if not loaders:
        return Outcome.of([check("the target has a glibc loader", False, "looked in /lib, /usr/lib, /lib64")])
    rc, out, err = ctx.target.ssh(ctx.rec, f"cd /tmp && {loaders[0]} {tool}", timeout=60)
    lines = out.strip().splitlines()
    verdicts = {}
    for line in lines:
        if line.startswith('{"scenario":') and '"result":' in line:
            sid = line.split('"scenario":"', 1)[1].split('"', 1)[0]
            verdicts[sid] = line.split('"result":"', 1)[1].split('"', 1)[0]
    checks = [check(f"exits 0 (through {loaders[0]})", rc == 0, f"exit {rc}; {err.strip()[:200]}"),
              check("last line is the PASS line", bool(lines) and lines[-1] == LAST, (lines or [""])[-1][:200])]
    for sid in ("S01", "S02", "S05", "S06"):
        checks.append(check(f"{sid} PASS", verdicts.get(sid) == "PASS", verdicts.get(sid, "absent")))
    for sid in ("S03", "S04", "S07", "S08"):
        checks.append(check(f"{sid} NOT_RUN", verdicts.get(sid) == "NOT_RUN", verdicts.get(sid, "absent")))
    return Outcome.of(checks)
