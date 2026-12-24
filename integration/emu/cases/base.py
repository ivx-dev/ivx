"""The factory step for the rig's own guest. The emulator image carries no device identity, and Theia's supervisor
waits for one (ConditionPathExists=/etc/theia/pki/device.crt): on the image as built it never starts, no plugin's
process runs, and every card of Home says "Starting…" for good (seen on 20261224210027, 24 December). A case that
needs a plugin's process asks for the step here, as the demo tool does before it shows anything (ivxemu.pki.provision:
the key is made in the guest, its certificate is signed on the host, the supervisor is started).

The certificate is signed by a CA of this run alone, made beside the guest's overlay and removed with it: NOT the
machine's development fleet CA, so no ground station and no server of this machine takes the rig's guest for a
device of theirs. Only the rig's own VM gets it; a board has its identity or is BLOCKED."""
import pathlib
import types

from cases import check

SUPERVISOR = "theia-supervisor.service"
CERT = "/etc/theia/pki/device.crt"


class _Guest:
    """What ivxemu.pki.provision needs of a guest, over the target's ssh."""

    def __init__(self, ctx):
        self.ctx = ctx

    def exec(self, command, check=False):
        rc, out, err = self.ctx.target.ssh(self.ctx.rec, command, timeout=120)
        if check and rc:
            raise RuntimeError(f"in the guest: {command[:80]}: {err.strip()[:200]}")
        return types.SimpleNamespace(returncode=rc, stdout=out, stderr=err)

    def put_file(self, path, data, mode="644"):
        rc, _, err = self.ctx.target.ssh(self.ctx.rec, f"cat > {path} && chmod {mode} {path}", stdin=data)
        if rc:
            raise RuntimeError(f"in the guest: {path} not written: {err.strip()[:200]}")


def provision(ctx):
    """The step itself, on the rig's VM: returns the device's id."""
    from ivxemu import pki          # the emulator's own library: used, not copied
    return pki.provision(_Guest(ctx), start=True, pki_dir=pathlib.Path(ctx.target.run_dir) / "pki")


def ensure(ctx):
    """(why the case is BLOCKED or None, [check]): Theia's supervisor runs, after the factory step where the guest is
    the rig's own and has no identity yet."""
    t = ctx.target
    state = t.ssh(ctx.rec, f"systemctl is-active {SUPERVISOR}", timeout=20)[1].strip()
    if state == "active":
        return None, [check("Theia's supervisor runs", True, "as found")]
    has = t.ssh(ctx.rec, f"ls {CERT} 2>/dev/null", timeout=20)[1].strip()
    if has:
        return None, [check("Theia's supervisor runs", False, f"{SUPERVISOR} is {state} though {CERT} is there")]
    if t.kind != "vm":
        return (f"the target has no device identity ({CERT} looked for) and {SUPERVISOR} is {state}: "
                f"the rig gives one only to its own VM"), [check("Theia's supervisor runs", False, state)]
    ident = provision(ctx)
    state = t.ssh(ctx.rec, f"systemctl is-active {SUPERVISOR}", timeout=20)[1].strip()
    ctx.rec.note("target", f"the factory step: identity {ident} from this run's own CA; {SUPERVISOR} {state}")
    return None, [check("Theia's supervisor runs after the factory step (an identity of this run's own CA)",
                        state == "active", f"{SUPERVISOR} {state}; device {ident}")]
