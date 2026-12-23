"""E09 Databroker: killed with SIGKILL while its clients are connected (a single SIGSEGV from outside does not stop
it: ivx-image), it listens again within 10 s under a new process, its clients come back, and a v2 request as an HMI
makes it, for a signal our stand-in provides, is answered within 10 s of the kill. CONTROL: the same request is
answered before the kill, so a failure after is the restart's. The image's own patch (set_reuse_address) brought it
from 63-75 s to about 3 s (s-63459f43). The 10 s
are a RECOVERY BOUND (ivx-controller, s-223d3b6a): asked about twice a second from the kill on, every refusal kept with
its time and text, the time of the first answer judged and written down. 'Provider ... does not exist' before the
provider has claimed its signals again is the expected state of a restart (ivx-image measured 2.7-4.1 s)."""
import os

from cases import Outcome, check

ID, TITLE = "E09", "Databroker: killed with its clients connected, listening again within 10 s and answering"
TARGETS = {"vm", "board"}
NEEDS = []
SOUND, SCREEN = False, False
SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "e09_databroker.sh")
LISTEN_S, BACK_S, ANSWER_S = 10.0, 15.0, 10.0


def run(ctx):
    t, rec = ctx.target, ctx.rec
    rc, _, _ = t.ssh(rec, "systemctl is-active kuksa-databroker && command -v ivx-flexgw-sim", timeout=20)
    if rc != 0:
        return Outcome.of([], blocked="the image runs no kuksa-databroker, or has no ivx-flexgw-sim")
    t.put(rec, SCRIPT, "/tmp/ivx-e09.sh")
    rc, out, err = t.ssh(rec, "sh /tmp/ivx-e09.sh", timeout=90)
    rec.write("e09.txt", out + err)
    kv = dict(w.split("=", 1) for line in out.splitlines() if not line.startswith("refusal ")
              for w in line.split() if "=" in w)
    refusals = [line.split(" ", 3)[1:] for line in out.splitlines() if line.startswith("refusal ")]

    def secs(k):
        try:
            return float(kv.get(k, ""))
        except ValueError:
            return None
    listen, back = secs("listening_after"), secs("clients_back_after")
    clients = kv.get("clients", "?")
    answered = secs("answered_after")
    refused = "; ".join(f"{r[0]} s: exit {r[1]} {r[2] if len(r) > 2 else ''}".rstrip() for r in refusals) or "none"
    if clients == "0":
        # Not a fault of the Databroker: nothing in this image is connected to it, so nothing can come back. With
        # agl-vss-helper removed (ivx-controller, 23 December) and VEH-P16's one client, the Vehicle Observer, not yet
        # in the image, that is expected.
        return Outcome.of([], blocked="no client is connected to the Databroker in this image: nothing to come back "
                                      "(its one client by VEH-P16 is the Vehicle Observer)")
    return Outcome.of([
        check("CONTROL: a v2 request is answered before the kill", kv.get("request_before") == "0",
              f"exit {kv.get('request_before', '?')}"),
        check(f"its clients are connected when it is killed", clients not in ("?", "0"), f"{clients} connected"),
        check(f"listening again within {LISTEN_S:g} s under a new process",
              listen is not None and listen <= LISTEN_S and kv.get("new_pid") not in (None, kv.get("pid"), "0"),
              f"after {kv.get('listening_after', '?')} s, pid {kv.get('pid', '?')} → {kv.get('new_pid', '?')}"),
        check(f"its {clients} clients back within {BACK_S:g} s", back is not None and back <= BACK_S,
              f"after {kv.get('clients_back_after', '?')} s, {kv.get('clients_now', '?')} now"),
        check(f"a v2 request is answered within {ANSWER_S:g} s of the kill",
              kv.get("request_after") == "0" and answered is not None and answered <= ANSWER_S,
              f"after {kv.get('answered_after', '?')} s, {kv.get('tries', '?')} tries; refused before: {refused}"),
    ])
