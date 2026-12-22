"""PLT-COM-T02: connectivity to a gRPC endpoint of the pinned upstream schema.

Runs the C++ client against the simulated endpoint (sim_radio.py) on a unix
socket, through: connection and typed read, a typed write read back, a
stream, a bounded deadline on a stalled read, the endpoint killed, and a new
endpoint found again on the same channel. Judges the two receivers' traces
(the endpoint's receipts, the client's responses and errors), then checks the
judge on copies of the trace broken one way each.

Usage: run_t02.py <client binary> <stubs dir> <work dir> <report dir> <upstream.json>
Exit 0 only on PASS.
"""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

client_bin, stubs, work, out, upstream = (Path(a) for a in sys.argv[1:6])
here = Path(__file__).resolve().parent
sock = work / "radio.sock"
endpoint_trace = out / "t02-endpoint.jsonl"
client_trace = out / "t02-client.jsonl"
for f in (endpoint_trace, client_trace):
    f.write_text("")
OK, DEADLINE_EXCEEDED, UNAVAILABLE = 0, 4, 14
STALL_MS, DEADLINE_MS = 2000, 300

now = lambda: time.clock_gettime_ns(time.CLOCK_BOOTTIME)  # noqa: E731
marks = []
client_lines = []


def mark(name):
    marks.append({"step": name, "t_ns": now()})


def lines_of(path):
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def wait(pred, timeout=5.0, what=""):
    t = time.monotonic() + timeout
    while time.monotonic() < t:
        if pred():
            return True
        time.sleep(0.02)
    print(f"timeout: {what}", file=sys.stderr)
    return False


def endpoint():
    p = subprocess.Popen([sys.executable, str(here / "sim_radio.py"), str(stubs), str(sock), str(endpoint_trace)])
    wait(lambda: any(l["event"] == "listening" and l["pid"] == p.pid for l in lines_of(endpoint_trace)),
         10, "endpoint listening")
    return p


client = subprocess.Popen([str(client_bin), f"unix:{sock}"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True, bufsize=1)


def read_client():
    with client_trace.open("a") as f:
        for l in client.stdout:
            f.write(l)
            f.flush()
            client_lines.append(json.loads(l))


threading.Thread(target=read_client, daemon=True).start()


def send(cmd, expect, timeout=5.0):
    n = len([l for l in client_lines if l["event"] in expect])
    client.stdin.write(cmd + "\n")
    client.stdin.flush()
    wait(lambda: len([l for l in client_lines if l["event"] in expect]) > n, timeout, cmd)


READ = ("recv_GetFrequencyResponse", "read_failed")
a = endpoint()
mark("1 connect and read")
send("read 1000", READ)
mark("2 a typed write, read back")
send("set 101300000 1000", ("recv_SetFrequencyResponse", "set_failed"))
send("read 1000", READ)
mark("3 a stream")
send("watch", ("recv_StatusResponse", "stream_ended"))
mark("4 a deadline on a stalled read")
send(f"read {DEADLINE_MS} {STALL_MS}", READ)
time.sleep(STALL_MS / 1000)  # let the endpoint finish the stalled call
mark("5 the endpoint killed")
a.kill()
a.wait()
wait(lambda: any(l["event"] == "stream_ended" for l in client_lines), 5, "stream end")
send(f"read {DEADLINE_MS}", READ)
mark("6 a new endpoint, the same channel")
b = endpoint()
t_new = time.monotonic()
while time.monotonic() - t_new < 5:
    send("read 1000", READ)
    if client_lines and client_lines[-1]["event"] == "recv_GetFrequencyResponse":
        break
    time.sleep(0.1)
send("watch", ("recv_StatusResponse",))
mark("end")
client.stdin.write("quit\n")
client.stdin.flush()
client.wait(timeout=5)
b.terminate()
b.wait(timeout=5)
time.sleep(0.2)

lock = json.loads(upstream.read_text())


def judge(endp, cli, marks):
    trace = sorted(endp + cli, key=lambda l: l["t_ns"])
    bounds = [(m["step"].split()[0], m["t_ns"], n["t_ns"]) for m, n in zip(marks, marks[1:])]

    def in_step(k):
        lo, hi = next((lo, hi) for s, lo, hi in bounds if s == k)
        return [l for l in trace if lo <= l["t_ns"] < hi]

    def ev(k, side, event, **m):
        return [l for l in in_step(k) if l["side"] == side and l["event"] == event
                and all(l.get(x) == v for x, v in m.items())]

    checks = []

    def check(name, ok, detail=""):
        checks.append({"check": name, "result": "PASS" if ok else "FAIL", "detail": detail})

    listening = [l for l in endp if l["event"] == "listening"]
    pa = listening[0]["pid"] if listening else None
    pb_ = listening[1]["pid"] if len(listening) > 1 else None
    cpid = {l["pid"] for l in cli}

    got = ev("1", "client", "recv_GetFrequencyResponse", code=OK)
    rec = ev("1", "endpoint", "recv_GetFrequency")
    check("1: connection and a typed read, answered", bool(got and rec and rec[0]["pid"] == pa
          and rec[0]["t_ns"] < got[0]["t_ns"] and got[0]["frequency"] == 101100000),
          f"endpoint {pa} received, client got {got[0]['frequency'] if got else '?'}")
    sw = ev("2", "endpoint", "recv_SetFrequency", frequency=101300000)
    sr = ev("2", "client", "recv_SetFrequencyResponse", code=OK, frequency=101300000)
    rb = ev("2", "client", "recv_GetFrequencyResponse", code=OK, frequency=101300000)
    check("2: a typed write received by the endpoint and read back", bool(sw and sr and rb))
    st = ev("3", "endpoint", "recv_GetStatusEvents")
    se = ev("3", "client", "recv_StatusResponse", frequency=101300000)
    check("3: a stream opened and its event received", bool(st and se))
    to = ev("4", "client", "read_failed", code=DEADLINE_EXCEEDED)
    stall = ev("4", "endpoint", "recv_GetFrequency", stall_ms=STALL_MS)
    check(f"4: the stalled read ends at its deadline ({DEADLINE_MS} ms), DEADLINE_EXCEEDED",
          bool(to and stall and DEADLINE_MS <= to[0]["elapsed_ms"] < DEADLINE_MS + 250),
          f"elapsed {to[0]['elapsed_ms'] if to else '?'} ms; the endpoint had received it, stalling {STALL_MS} ms")
    check("4: the deadline is the client's; no late answer is taken",
          not ev("4", "client", "recv_GetFrequencyResponse"))
    end = ev("5", "client", "stream_ended", code=UNAVAILABLE)
    down = ev("5", "client", "read_failed", code=UNAVAILABLE)
    check("5: the client sees the endpoint gone: its stream ends UNAVAILABLE, a read fails UNAVAILABLE",
          bool(end and down) and not ev("5", "endpoint", "recv_GetFrequency"),
          f"read failed after {down[0]['elapsed_ms'] if down else '?'} ms")
    ok6 = ev("6", "client", "recv_GetFrequencyResponse", code=OK)
    rec6 = ev("6", "endpoint", "recv_GetFrequency")
    tries = len(ev("6", "client", "read_failed"))
    check("6: a new endpoint process is found again on the same channel",
          bool(ok6 and rec6 and pb_ and pb_ != pa and all(l["pid"] == pb_ for l in rec6)
               and len(cpid) == 1 and len([l for l in cli if l["event"] == "channel"]) == 1),
          f"endpoint {pa} -> {pb_}, client {sorted(cpid)}, {tries} failed reads first, "
          f"{(ok6[0]['t_ns'] - next(l['t_ns'] for l in endp if l['pid'] == pb_)) / 1e6 if ok6 and pb_ else '?'} ms "
          f"after it listened")
    check("6: the new endpoint's state is its own (the client assumes nothing carried over)",
          bool(ok6 and ok6[0]["frequency"] == 101100000), f"read {ok6[0]['frequency'] if ok6 else '?'}")
    check("6: the stream reopened on the new endpoint",
          bool(ev("6", "endpoint", "recv_GetStatusEvents") and ev("6", "client", "recv_StatusResponse")))
    return checks


endp, cli = lines_of(endpoint_trace), lines_of(client_trace)
checks = judge(endp, cli, marks)

# The judge must fail what T02 forbids.
mutants = {
    "the endpoint never received the first read": (
        [l for l in endp if not (l["event"] == "recv_GetFrequency" and l["t_ns"] < marks[1]["t_ns"])], cli),
    "the stalled read ended UNAVAILABLE, not at its deadline": (
        endp, [{**l, "code": UNAVAILABLE} if l["event"] == "read_failed" and l["code"] == DEADLINE_EXCEEDED else l
               for l in cli]),
    "the stalled read took the endpoint's 2 s": (
        endp, [{**l, "elapsed_ms": STALL_MS} if l["event"] == "read_failed" and l["code"] == DEADLINE_EXCEEDED
               else l for l in cli]),
    "the same endpoint process answered after the kill": (
        [{**l, "pid": endp[0]["pid"]} for l in endp], cli),
    "a new client channel was made to reconnect": (
        endp, cli + [{**next(l for l in cli if l["event"] == "channel"), "t_ns": marks[5]["t_ns"] + 1}]),
}
caught = sum(any(c["result"] == "FAIL" for c in judge(e, c_, marks)) for e, c_ in mutants.values())

passed = all(c["result"] == "PASS" for c in checks) and caught == len(mutants)
report = {"test": "PLT-COM-T02", "result": "PASS" if passed else "FAIL",
          "endpoint": "unix:radio.sock (simulated; not AGL's service)",
          "protocol": {k: lock[k] for k in ("schema", "repository", "revision", "path", "sha256")},
          "checks": checks, "judge_self_test": f"{caught} of {len(mutants)} broken traces caught",
          "steps": marks}
(out / "t02.json").write_text(json.dumps(report, indent=1) + "\n")
for c in checks:
    print(f"{c['result']:4}  {c['check']}  {c['detail']}")
print(json.dumps({"test": "PLT-COM-T02", "result": report["result"], "checks": len(checks),
                  "failed": sum(c["result"] != "PASS" for c in checks),
                  "judge_self_test": report["judge_self_test"]}))
sys.exit(0 if passed else 1)
