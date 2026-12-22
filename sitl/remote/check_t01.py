"""Judge PLT-COM-T01 from the receivers' trace (sitl/remote/t01-steps.sh).

Usage: check_t01.py <report dir> <exit code of the no-route build> <instance>
Writes <report dir>/t01.json and prints it; exit 0 only on PASS. Every check
reads lines written by the process that RECEIVED the message; the sender's
'written' line is never counted as delivery.
"""
import json
import sys
from pathlib import Path

CONFIRMED, DENIED, OK, STALE = 9, 4, 1, 2

out, neg_rc, instance = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
lines = [json.loads(l) for l in (out / "t01-trace.jsonl").read_text().splitlines() if l.strip()]

# A mark records the supervisor's children when it is written, before the
# step's action; a step is judged by the children at its END, the next mark's.
steps, cur = {}, None
for l in lines:
    if "step" in l:
        if cur:
            steps[cur]["pids"] = dict(l["pids"])
        cur = l["step"].split()[0]
        steps[cur] = {"pids": {}, "lines": []}
    elif cur:
        steps[cur]["lines"].append(l)
inits = [l for l in lines if l.get("event") == "init"]

checks = []


def check(name, ok, detail=""):
    checks.append({"check": name, "result": "PASS" if ok else "FAIL", "detail": detail})


def ev(step, node, event, **match):
    return [l for l in steps.get(step, {}).get("lines", [])
            if l.get("node") == node and l.get("event") == event
            and all(l.get(k) == v for k, v in match.items())]


def chain(step, label):
    """One turn: the read call, its reply, the tune, the change and outcome."""
    s = steps.get(step)
    if not s:
        check(f"{label}: step ran", False)
        return None
    sup = s["pids"]
    shell_pid, radio_pid = int(sup.get("console", 0)), int(sup.get("tuner", 0))
    read = ev(step, "radio", "recv_read")
    reply = ev(step, "shell", "recv_read_reply")
    tune = ev(step, "radio", "recv_tune")
    change = ev(step, "shell", "recv_change")
    outcome = ev(step, "shell", "recv_outcome", phase=CONFIRMED, reason=OK)
    ok = bool(read and reply and tune and change and outcome)
    check(f"{label}: read call answered across processes, tune confirmed",
          ok, f"recv_read {len(read)}, recv_read_reply {len(reply)}, recv_tune {len(tune)}, "
              f"recv_change {len(change)}, recv_outcome CONFIRMED {len(outcome)}")
    if not ok:
        return None
    # The receivers are the supervisor's two children, two different pids.
    check(f"{label}: Radio's lines from the supervisor's tuner pid",
          all(l["pid"] == radio_pid for l in read + tune), f"tuner {radio_pid}")
    check(f"{label}: Shell's lines from the supervisor's console pid",
          all(l["pid"] == shell_pid for l in reply + change + outcome), f"console {shell_pid}")
    check(f"{label}: two processes", shell_pid != radio_pid and shell_pid and radio_pid,
          f"console {shell_pid}, tuner {radio_pid}")
    session = reply[-1]["session"]
    check(f"{label}: the answer is the live Radio's", session == radio_pid
          and change[-1]["session"] == radio_pid and outcome[-1]["session"] == radio_pid,
          f"session {session}")
    # Order on the one connection: change before outcome, both after the tune.
    check(f"{label}: change before outcome, after the tune",
          tune[-1]["t_ns"] < change[-1]["t_ns"] < outcome[-1]["t_ns"])
    return sup


s1 = chain("1", "1 baseline")
s2 = chain("2", "2 after the tuner was killed")
if s1 and s2:
    check("2: only the tuner restarted (new tuner pid, same console pid)",
          s2["tuner"] != s1["tuner"] and s2["console"] == s1["console"],
          f"tuner {s1['tuner']} -> {s2['tuner']}, console {s1['console']} = {s2['console']}")
    check("2: the Shell's old connection failed, then the new generation answered",
          bool(ev("2", "shell", "read_failed")), "read_failed then recv_read_reply")

old = ev("3", "radio", "recv_tune", request=9001)
refused = ev("3", "shell", "recv_outcome", request=9001, phase=DENIED, reason=STALE)
check("3: a request for the old generation is refused STALE by the new one",
      bool(old and ev("3", "radio", "refused_stale", request=9001) and refused)
      and inits and old[0]["session"] == inits[0]["session"] != refused[0]["session"],
      f"request 9001 for session {old[0]['session'] if old else '?'}")

s4 = chain("4", "4 after the console was killed")
if s2 and s4:
    check("4: only the console restarted",
          s4["console"] != s2["console"] and s4["tuner"] == s2["tuner"],
          f"console {s2['console']} -> {s4['console']}, tuner {s2['tuner']} = {s4['tuner']}")

s5 = steps.get("5", {"lines": [], "pids": {}})
radio5 = [l for l in s5["lines"] if l.get("node") == "radio"]
delivered5 = [l for l in s5["lines"] if l.get("event") in ("recv_read_reply", "recv_change", "recv_outcome")]
check("5: tuner held stopped by the supervisor", s5["pids"].get("tuner") == "—", str(s5["pids"]))
check("5: with no peer the Shell fails, nothing answers, no local path",
      bool(ev("5", "shell", "no_route_to_radio")) and not radio5 and not delivered5,
      f"radio lines {len(radio5)}, deliveries {len(delivered5)}")

s6 = chain("6", "6 tuner started again")
if s4 and s6:
    check("6: a new tuner generation", s6["tuner"] not in (s4["tuner"], "—"), f"tuner {s6['tuner']}")

check("route removed: the Shell cannot be built (no generated route, no fallback)",
      neg_rc != 0 and "RadioRef" in (out / "noroute-build.log").read_text(),
      f"bazel exit {neg_rc}")

passed = all(c["result"] == "PASS" for c in checks)
report = {"test": "PLT-COM-T01", "result": "PASS" if passed else "FAIL", "scope": "host, AF_TIPC",
          "supervisor_instance": instance, "checks": checks}
(out / "t01.json").write_text(json.dumps(report, indent=1) + "\n")
for c in checks:
    print(f"{c['result']:4}  {c['check']}  {c['detail']}")
print(json.dumps({"test": report["test"], "result": report["result"],
                  "checks": len(checks), "failed": sum(c["result"] != "PASS" for c in checks)}))
sys.exit(0 if passed else 1)
