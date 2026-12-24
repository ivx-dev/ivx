"""PLT-COM-T07: PER on the locked Theia with etcd away at boot, a write while
it is away, a restart of PER and its resynchronisation; and beside each of
PER's answers what IVX's own reader of permissions (config/KeptConfig.h, by
config/replay.cc) lets be used of it: "fail closed for permissions and
mappings".

Each step records what PER answered; the checks say which of T07's words that
answer meets. Nothing in the car keeps a permission in PER yet: see README.md.

Starts its own per and etcd; run it in a private network namespace (TIPC
names and ports are per namespace), as scripts/sitl-per does:
  IVX_CONFIG_REPLAY=<//config:replay> run_t07.py <per binary> <etcd binary> <theia root> <report dir> [mem]

With "mem" PER runs on its in-memory store (THEIA_PER_BACKEND=mem): writes
are accepted and lost with the process, which the checks must catch (exit 1).
"""
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

per_bin, etcd_bin, theia, out = (Path(a).resolve() for a in sys.argv[1:5])
from artheia.gen_server.probe import ArtheiaContext  # noqa: E402  (PYTHONPATH: the locked artheia)

NODE, NEVER = "ivx_t07", "ivx_t07_never_written"
PORT = 2379
# PerReply and ConfigSnapshot status (Theia's package.art): 1 a CAS conflict, 4 the store did not answer.
CONFLICT, UNAVAILABLE = 1, 4
tmp = Path(tempfile.mkdtemp(prefix="t07."))
steps, checks, findings = [], [], []


def step(name, **seen):
    steps.append({"step": name, "t": round(time.time(), 3), **seen})
    print(f"step  {name}: {json.dumps(seen, default=str)[:220]}", flush=True)


def check(name, ok, detail=""):
    """One of T07's words, met or not."""
    checks.append({"check": name, "result": "PASS" if ok else "FAIL", "detail": detail})


def finding(name, seen, detail, why):
    """What PER does that T07's words do not decide, recorded for the M1 PER class: `seen` says whether the
    behaviour was observed on this run (so a Theia change shows up as `seen: false`)."""
    findings.append({"finding": name, "seen": bool(seen), "detail": detail, "why": why})


b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731


def etcd_up():
    log = open(tmp / "etcd.log", "a")
    p = subprocess.Popen([str(etcd_bin), "--data-dir", str(tmp / "etcd-data"),
                          "--listen-client-urls", f"http://127.0.0.1:{PORT}",
                          "--advertise-client-urls", f"http://127.0.0.1:{PORT}",
                          "--listen-peer-urls", "http://127.0.0.1:2380"], stdout=log, stderr=log)
    for _ in range(100):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=1).read()
            return p
        except OSError:
            time.sleep(0.1)
    raise SystemExit("etcd did not start: " + (tmp / "etcd.log").read_text()[-800:])


def etcd_req(path, body):
    r = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=json.dumps(body).encode())
    return json.loads(urllib.request.urlopen(r, timeout=3).read())


def etcd_get(node):
    got = etcd_req("/v3/kv/range", {"key": b64(f"/theia/config/{node}".encode())})
    kv = (got.get("kvs") or [None])[0]
    if not kv:
        return None
    digest, _, config = base64.b64decode(kv["value"]).partition(b"\0")
    return {"config": config, "digest": digest.decode(), "mod_rev": int(kv["mod_revision"])}


def etcd_put(node, digest, config):
    etcd_req("/v3/kv/put", {"key": b64(f"/theia/config/{node}".encode()), "value": b64(digest + b"\0" + config)})


per_log = open(tmp / "per.log", "a")
env = dict(os.environ, THEIA_NETGRAPH=str(theia / "services/per/test/per_netgraph.json"))
env.pop("THEIA_PER_BACKEND", None)
mutant = sys.argv[5] if len(sys.argv) > 5 else ""
if mutant == "mem":
    env["THEIA_PER_BACKEND"] = "mem"
elif mutant:
    raise SystemExit(f"unknown mutant {mutant!r}")


def per_up():
    return subprocess.Popen([str(per_bin)], stdout=per_log, stderr=per_log, env=env, cwd=tmp)


def wait_connected(since, timeout=40):
    """Until per's log, past offset `since`, says it reached etcd."""
    t = time.time()
    while time.time() - t < timeout:
        if ": connected" in (tmp / "per.log").read_text()[since:]:
            return round(time.time() - t, 1)
        time.sleep(0.2)
    return None


def answer(reply):
    """What a reader learns from a ConfigSnapshot: the value, its revision and whether the store answered."""
    return {k: reply.get(k) for k in ("config", "digest", "mod_rev", "status")}


def as_bytes(v):
    return v if isinstance(v, (bytes, bytearray)) else (v or "").encode()


class Reader:
    """IVX's reader, given each answer as it came: (its state, the value it lets be used or None)."""
    def __init__(self):
        self.p = subprocess.Popen([os.environ["IVX_CONFIG_REPLAY"], "d1"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def tell(self, line):
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()
        state, _, value = self.p.stdout.readline().strip().partition(" ")
        return state, None if value == "-" else value

    def get(self, reply):
        if reply is None:
            return self.tell("get none")
        return self.tell(f"get {reply.get('status') or 0} {int(reply.get('mod_rev') or 0)} {reply.get('digest') or '-'} "
                         f"{as_bytes(reply.get('config')).decode() or '-'}")

    def put(self, reply):
        return self.tell(f"put {reply.get('status') or 0} {int(reply.get('mod_rev') or 0)}")


def closed(name, got, state=None):
    """IVX's half: nothing may be used now."""
    step("IVX " + name, reader=got)
    check(f"IVX fails closed: {name}", got[1] is None and state in (None, got[0]), f"{got[0]}, value {got[1]!r}")


def has(name, got, value):
    step("IVX " + name, reader=got)
    check(f"IVX's reader has the value: {name}", got == ("Proven", value), f"{got[0]}, value {got[1]!r}")


reader = Reader()
ctx = ArtheiaContext(str(theia / "system/services/per/package.art"), proto_root=str(theia / "platform/proto"))
per = per_up()
e = None
probe = ctx.probe_external(0x800100FF, 0, name="test_sub").start()
try:
    # A: no etcd at boot.
    time.sleep(3)
    alive = per.poll() is None
    step("A1 per started with no etcd", per_pid=per.pid, alive=alive)
    check("etcd unavailable at boot: per stays up", alive, f"pid {per.pid}")
    check("per says it is degraded while etcd does not answer",
          "not answering" in (tmp / "per.log").read_text() or "unreachable" in (tmp / "per.log").read_text())

    away_read = probe.call("PerClient", "GetConfig", timeout=5, target_node=NODE, want_digest="")
    step("A2 a read while etcd is away", reply=answer(away_read))
    closed("etcd unavailable at boot", reader.get(away_read), "Away")
    check("a read while etcd is away says the store is unavailable, not that the key is absent",
          away_read.get("status", 0) == UNAVAILABLE, f"status {away_read.get('status', 0)}")
    away_put = probe.call("PerClient", "PutConfig", timeout=5, target_node=NODE, config=b"written-while-away",
                          digest="d1", expect_rev=0)
    step("A3 a write while etcd is away", reply=away_put)
    closed("a write while etcd is away", reader.put(away_put))
    check("a write while etcd is away is not accepted (status non-zero)", away_put.get("status", 0) != 0,
          f"status {away_put.get('status')}, message {away_put.get('message')!r}")
    check("that refusal says the store is unavailable, not that the revision is wrong",
          away_put.get("status", 0) == UNAVAILABLE, f"status {away_put.get('status', 0)}")
    finding("a write refused because etcd is away is answered as a compare-and-set conflict",
            away_put.get("status", 0) == CONFLICT,
            f"status {away_put.get('status')}, message {away_put.get('message')!r}",
            "a caller that retries on a conflict after reading again cannot tell an outage from a lost race")

    # B: etcd comes up.
    mark = len((tmp / "per.log").read_text())
    e = etcd_up()
    took = wait_connected(mark, 8 if mutant else 40)
    step("B0 etcd started late", per_connected_after_s=took)
    check("etcd started late: per reaches it", took is not None, f"{took} s")
    back = etcd_get(NODE)
    after = probe.call("PerClient", "GetConfig", timeout=5, target_node=NODE, want_digest="")
    step("B1 etcd up: is the outage's write anywhere?", etcd=back, per_reply_mod_rev=after.get("mod_rev"))
    closed("the store answers, and nobody ever wrote it", reader.get(after), "Absent")
    check("the write made while etcd was away is not durable: not in etcd, not served",
          back is None and not as_bytes(after.get("config")) and int(after.get("mod_rev") or 0) == 0)
    never = probe.call("PerClient", "GetConfig", timeout=5, target_node=NEVER, want_digest="")
    same = answer(never) == answer(away_read)
    step("B2 a key never written, etcd up", reply=answer(never))
    check("a key never written reads as answered and absent", never.get("status", 0) == 0
          and not as_bytes(never.get("config")) and int(never.get("mod_rev") or 0) == 0,
          f"status {never.get('status', 0)}, mod_rev {never.get('mod_rev')}")
    finding("a read while etcd is away is answered exactly as a key that was never written", same,
            "both: empty config, empty digest, mod_rev 0" if same else
            f"status {away_read.get('status', 0)} against {never.get('status', 0)}",
            "fail closed: a reader of permissions or mappings that treats absent as 'no grant' is safe, one that "
            "treats absent as 'defaults apply' is not; PER's reply alone does not say which case it is")

    put1 = probe.call("PerClient", "PutConfig", timeout=5, target_node=NODE, config=b"durable-1", digest="d1",
                      expect_rev=0)
    stored = etcd_get(NODE)
    step("B3 a write with etcd up", reply=put1, etcd=stored)
    closed("a write that was accepted and not read back", reader.put(put1), "Unread")
    has("the write read back", reader.get(probe.call("PerClient", "GetConfig", timeout=5, target_node=NODE, want_digest="d1")), "durable-1")
    check("a write with etcd up is durable: in etcd at the revision per gave",
          put1.get("status") == 0 and stored is not None and stored["config"] == b"durable-1"
          and stored["mod_rev"] == int(put1.get("mod_rev") or -1),
          f"per rev {put1.get('mod_rev')}, etcd rev {stored and stored['mod_rev']}")

    probe.arm_cast("ConfigUpdated")
    probe.call("PerClient", "WatchConfig", timeout=5, target_node=NODE, subscriber_node="test_sub", want_digest="")

    # C: per restarted; the key changed in etcd meanwhile.
    old = per.pid
    per.kill()
    per.wait(10)
    try:
        silent = probe.call("PerClient", "GetConfig", timeout=2, target_node=NODE, want_digest="d1")
    except Exception as x:  # noqa: BLE001 (whatever it is, there is no answer)
        step("C0 a read while per is gone", raised=repr(x)[:160])
        silent = None
    closed("a call without a reply, per is gone", reader.get(silent), "Away")
    etcd_put(NODE, b"d1", b"changed-while-per-was-down")
    truth = etcd_get(NODE)
    probe.stop()  # its connection went with the old per
    mark = len((tmp / "per.log").read_text())
    per = per_up()
    wait_connected(mark, 8 if mutant else 40)
    time.sleep(0.5)
    # The same subscriber address, not registered with the new per.
    probe = ctx.probe_external(0x800100FF, 0, name="test_sub").start()
    probe.arm_cast("ConfigUpdated")
    resync = probe.call("PerClient", "GetConfig", timeout=5, target_node=NODE, want_digest="")
    step("C1 per killed, the key changed in etcd, per started again", old_pid=old, new_pid=per.pid,
         etcd=truth, per_reply={k: resync.get(k) for k in ("config", "mod_rev")})
    if mutant == "mem":     # its writes were lost with it, and it answers "never written"
        closed("PER came back without what it had accepted", reader.get(resync), "Rewound")
    else:
        has("resynchronised after PER's restart", reader.get(resync), "changed-while-per-was-down")
    check("restart: a new per process", per.poll() is None and per.pid != old, f"{old} -> {per.pid}")
    check("resynchronisation verified: the new per serves etcd's value at etcd's revision",
          as_bytes(resync.get("config")) == truth["config"] and int(resync.get("mod_rev") or 0) == truth["mod_rev"],
          f"rev {resync.get('mod_rev')} against etcd {truth['mod_rev']}")

    def pushed(timeout):
        try:
            return as_bytes(probe.await_cast("ConfigUpdated", timeout=timeout).get("config"))
        except TimeoutError as x:
            return repr(x)

    etcd_put(NODE, b"d1", b"after-restart-1")
    got = pushed(5)
    step("C2 a change after the restart, the subscriber not registered again", pushed=got)
    finding("per keeps no subscription across its restart, and tells no subscriber it restarted",
            got != b"after-restart-1", f"no push within 5 s: {got!r}" if got != b"after-restart-1" else "pushed",
            "a subscriber that only waits for ConfigUpdated holds an old value until it registers again; "
            "it has to learn of per's restart from elsewhere (the supervisor)")
    probe.arm_cast("ConfigUpdated")
    probe.call("PerClient", "WatchConfig", timeout=5, target_node=NODE, subscriber_node="test_sub", want_digest="")
    got1 = pushed(10)
    step("C3 the subscriber registers again (want_digest empty)", pushed=got1)
    if not mutant:
        closed("ConfigUpdated is an invalidation, no value", reader.tell("changed"), "Unread")
        has("the fresh snapshot after it", reader.get(probe.call("PerClient", "GetConfig", timeout=5, target_node=NODE, want_digest="d1")), "after-restart-1")
    check("registering again after the restart delivers the value changed meanwhile", got1 == b"after-restart-1",
          repr(got1))
    probe.arm_cast("ConfigUpdated")
    etcd_put(NODE, b"d1", b"after-restart-2")
    got2 = pushed(10)
    step("C4 another change", pushed=got2)
    check("the watch is live again after registering", got2 == b"after-restart-2", repr(got2))

    per.terminate()
    try:
        check("per stops cleanly on SIGTERM", per.wait(10) == 0)
    except subprocess.TimeoutExpired:
        check("per stops cleanly on SIGTERM", False, "not within 10 s")
finally:
    probe.stop()
    for p in (per, e):
        if p and p.poll() is None:
            p.kill()

name = "t07" + (f"-mutant-{mutant}" if mutant else "")
(out / f"{name}-per.log").write_text((tmp / "per.log").read_text())
# What T07 asks, and which checks answer it.
report = {"test": "PLT-COM-T07", "part": "the locked Theia's per with a real etcd, and IVX's reader (config/KeptConfig.h) on its answers",
          "not_run": ["a permission or a mapping of the car kept in PER: the car keeps none there yet",
                      "per's in-memory fallback when the etcd client cannot be made (read in the code only)",
                      "per under the supervisor (T01's workspace has no services; this run starts per alone)"],
          "per": str(per_bin.name), "etcd": str(etcd_bin.name), "steps": steps, "checks": checks,
          "findings": findings}
report["mutant"] = mutant or None
(out / f"{name}.json").write_text(json.dumps(report, indent=1, default=str) + "\n")
for c in checks:
    print(f"{c['result']:4}  {c['check']}  {c['detail']}")
for f in findings:
    print(f"{'SEEN' if f['seen'] else 'GONE'}  finding: {f['finding']}  {f['detail']}")
fails = sum(c["result"] != "PASS" for c in checks)
print(json.dumps({"test": "PLT-COM-T07", "checks": len(checks), "pass": len(checks) - fails,
                  "fail": fails, "findings_seen": sum(f["seen"] for f in findings)}))
sys.exit(1 if fails else 0)
