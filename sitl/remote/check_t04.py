"""Judge PLT-COM-T04 and write the process inventory (sitl/remote/t04-steps.sh).

Usage: check_t04.py <report dir> <component.art>
Writes <report dir>/inventory.json and t04.json, prints the checks. A check
the platform is known not to meet is EXPECTED_FAIL with the reason; if it
starts to pass, that is reported too (UNEXPECTED_PASS) so the gap can be
closed. Exit 0 when every check is PASS or EXPECTED_FAIL.
"""
import json
import re
import sys
from pathlib import Path

CONFIRMED, OK, DENIED, STALE = 9, 1, 4, 2
out, art = Path(sys.argv[1]), Path(sys.argv[2])
# Requirements this platform does not meet yet, and where it is recorded.
# Theia e99e18e0 did not restart a child started again after a hold; fixed in
# Theia bfa3cb40 (fix/rig-shutdown-and-permissions, s-e6ae0573). None open.
KNOWN_GAPS = {}
# PLT-COM-T04 since ivx-docs 32be9dd (the owner's decision of 23 December 2026): a duplicate owner is
# prevented by construction (one address per node in the graph, each program started once by the
# supervisor) and seen by the inventory if one appears. It is no longer refused at run time; step 9
# starts one outside the supervisor so that the inventory can be shown to see it.

executor = json.loads((out / "executor.json").read_text())
lines = [json.loads(l) for l in (out / "t01-trace.jsonl").read_text().splitlines() if l.strip()]


def leaves(node, parents=()):
    if "children" in node:
        for c in node["children"]:
            yield from leaves(c, parents + (node,))
    else:
        yield node, parents


def names(path):
    """{(type, instance): count} from `tipc nametable show`."""
    pub = {}
    for l in path.read_text().splitlines()[1:]:
        f = l.split()
        if len(f) >= 3 and f[0].isdigit():
            key = (int(f[0]), int(f[1]))
            pub[key] = pub.get(key, 0) + 1
    return pub


def ps(path):
    rows = {}
    for l in path.read_text().splitlines()[1:]:
        f = l.split()
        if len(f) >= 4:
            rows[f[2]] = {"pid": f[0], "state": f[3]}
    return rows


# The model: which process owns which node, and which connects cross processes.
text = art.read_text()
comps = {m.group(1): re.findall(r"prototype\s+\w+\s+(\w+)", m.group(2))
         for m in re.finditer(r"composition\s+(\w+)\s*\{(.*?)\n\}", text, re.S)}
cluster = re.search(r"cluster\s+\w+\s*\{(.*?)\n\}", text, re.S).group(1)
proc_of_comp = {inst: comp for comp, inst in re.findall(r"composition\s+(\w+)\s+(\w+)", cluster)}
owner = {node: inst for inst, comp in proc_of_comp.items() for node in comps.get(comp, [])}
cross = [(a, ap, b, bp) for a, ap, b, bp in
         re.findall(r"connect\s+(\w+)\.(\w+)\s+to\s+(\w+)\.(\w+)", cluster)]

live_ps = ps(out / "inventory-ps.txt")
live_names = names(out / "inventory-names.txt")
instance = int(json.loads((out / "t01.json").read_text())["supervisor_instance"])

inventory = []
for leaf, parents in leaves(executor):
    proc = leaf["name"]
    sup = parents[-1]
    cmd = (out / f"inventory-{proc}-cmdline.txt")
    endpoints = []
    for n in leaf.get("nodes", []):
        t = int(n["tipc_type"], 16)
        inst = int(n["tipc_instance"]) + instance
        endpoints.append({"node": n["name"], "endpoint": f"{t}:{inst}", "type_hex": n["tipc_type"],
                          "published": live_names.get((t, inst), 0)})
    # What this process sends to another one: its nodes' ports wired by the
    # cluster to a node the other process owns.
    deps = sorted(f"{a}.{ap} -> {b}.{bp} ({owner.get(b)})" for a, ap, b, bp in cross if owner.get(a) == proc)
    inventory.append({
        "process": proc,
        "executable": leaf["start_cmd"][0],
        "argv": cmd.read_text().strip() if cmd.exists() else None,
        "pid": live_ps.get(proc, {}).get("pid"),
        "state": live_ps.get(proc, {}).get("state"),
        "supervisor": f"{sup['name']} ({sup['strategy']}, {sup['max_restarts']} in {sup['max_seconds']} s)",
        "restart": leaf["restart"],
        "shutdown_ms": leaf["shutdown"],
        "owns": endpoints,
        "ready": live_ps.get(proc, {}).get("state") == "running" and all(e["published"] == 1 for e in endpoints),
        "calls_out_to": deps,
    })
(out / "inventory.json").write_text(json.dumps(inventory, indent=1) + "\n")

checks = []


def check(name, ok, detail=""):
    if name in KNOWN_GAPS:
        result = "UNEXPECTED_PASS" if ok else "EXPECTED_FAIL"
        detail = f"{detail}; {KNOWN_GAPS[name]}" if not ok else detail
    else:
        result = "PASS" if ok else "FAIL"
    checks.append({"check": name, "result": result, "detail": detail})


every_node = [n for ns in comps.values() for n in ns]
check("inventory: every node of the model has exactly one owning process",
      sorted(every_node) == sorted(e["node"] for p in inventory for e in p["owns"])
      and len(set(every_node)) == len(every_node),
      ", ".join(f"{p['process']}: {[e['node'] for e in p['owns']]}" for p in inventory))
check("inventory: every endpoint published once, every process running (ready)",
      all(p["ready"] for p in inventory),
      ", ".join(f"{p['process']} {p['state']}" for p in inventory))
check("inventory: each process was started with its endpoints' addresses",
      all(p["argv"] and all(f"{e['node']}={e['type_hex']}:{instance}" in p["argv"] for e in p["owns"])
          for p in inventory), "; ".join(f"{p['argv']}" for p in inventory))
check("inventory: the cross-process routes are the cluster's connects",
      len(cross) == 8 and all(owner.get(a) != owner.get(b) for a, _, b, _ in cross), f"{len(cross)} connects")

steps, cur = {}, None
for l in lines:
    if "step" in l:
        if cur:
            steps[cur]["pids"] = dict(l["pids"])
        cur = l["step"].split()[0]
        steps[cur] = {"pids": {}, "start": dict(l["pids"]), "lines": []}
    elif cur:
        steps[cur]["lines"].append(l)


def ev(step, node, event, **match):
    return [l for l in steps.get(step, {}).get("lines", [])
            if l.get("node") == node and l.get("event") == event
            and all(l.get(k) == v for k, v in match.items())]


sh = steps.get("h", {"pids": {}, "start": {}})
check("a child started again after a hold is restarted when it crashes",
      str(sh["pids"].get("tuner", "—")).isdigit() and sh["pids"].get("tuner") != sh["start"].get("tuner"),
      f"tuner {sh['start'].get('tuner')} killed, then {sh['pids'].get('tuner')}")

s7 = steps.get("7", {"lines": [], "pids": {}, "start": {}})
sent = ev("7", "shell", "sent_tune")
crash = ev("7", "radio", "crash_after_dispatch")
req = sent[0]["request"] if sent else None
check("7: the request was dispatched and received, then the Radio died",
      bool(sent and crash and crash[0]["request"] == req
           and ev("7", "radio", "recv_tune", request=req)), f"request {req}")
check("7: the supervisor restarted the tuner only",
      s7["pids"].get("tuner") not in (None, s7["start"].get("tuner"))
      and s7["pids"].get("console") == s7["start"].get("console"),
      f"tuner {s7['start'].get('tuner')} -> {s7['pids'].get('tuner')}, console {s7['pids'].get('console')}")
# Request ids restart with each Shell process, so "this request" is its id
# from this Shell, after it was sent.
check("7: no outcome ever arrives for the dispatched request",
      bool(sent) and not [l for l in lines if l.get("event") == "recv_outcome" and l.get("request") == req
                          and l["pid"] == sent[0]["pid"] and l["t_ns"] > sent[0]["t_ns"]],
      f"request {req} from Shell {sent[0]['pid'] if sent else '?'}")

unknown = ev("8", "shell", "outcome_unknown")
read8 = ev("8", "radio", "recv_read")
reply8 = ev("8", "shell", "recv_read_reply")
done8 = ev("8", "shell", "recv_outcome", phase=CONFIRMED, reason=OK)
new_tuner = int(s7["pids"].get("tuner", "0") or 0) if str(s7["pids"].get("tuner", "")).isdigit() else 0
check("8: the next turn synchronises afresh with the new generation first",
      bool(read8 and reply8 and read8[0]["pid"] == new_tuner and reply8[0]["session"] == new_tuner
           and reply8[0]["t_ns"] < min(l["t_ns"] for l in ev("8", "radio", "recv_tune") or [{"t_ns": 0}])),
      f"read by {read8[0]['pid'] if read8 else '?'}")
check("8: the lost request is recorded as outcome unknown, never as done, and not sent again",
      bool(unknown and unknown[0]["request"] == req and unknown[0]["session"] != new_tuner)
      and not [l for l in lines if l.get("event") == "recv_tune" and l.get("request") == req
               and l.get("pid") == new_tuner], f"request {req}")
check("8: the new generation confirms the next request", bool(done8 and done8[0]["session"] == new_tuner))
stale = [l for l in lines if l.get("event") == "recv_outcome" and l.get("phase") == DENIED and l.get("reason") == STALE]
check("fencing: a request made for an old generation is refused STALE (T01 step 3)", bool(stale),
      f"{len(stale)} refused")

sup9 = steps.get("9", {"start": {}})["start"].get("tuner")
ended = (out / "second-owner-state.txt").read_text().strip() if (out / "second-owner-state.txt").exists() else ""
second = (out / "second-owner.pid").read_text().strip() if (out / "second-owner.pid").exists() else ""
radio_type = next(int(e["type_hex"], 16) for p in inventory for e in p["owns"] if e["node"] == "radio")
pub9 = names(out / "second-owner-names.txt").get((radio_type, instance), 0) if (out / "second-owner-names.txt").exists() else 0
answered = sorted({l["pid"] for l in ev("9", "radio", "recv_read")})
# By construction: the graph the supervisor is given has one address per node and one entry per program.
graph = [(n["name"], n["tipc_type"], int(n["tipc_instance"])) for leaf, _ in leaves(executor)
         for n in leaf.get("nodes", [])]
addresses = [(t, i) for _, t, i in graph]
prototypes = sorted(n for nodes in comps.values() for n in nodes)
check("by construction: one address per node in the graph, one node per prototype of the model",
      len(set(addresses)) == len(addresses) and sorted(n for n, _, _ in graph) == prototypes,
      f"{len(graph)} nodes, {len(set(addresses))} distinct addresses; model prototypes {prototypes}")
programs = [leaf["name"] for leaf, _ in leaves(executor)]
started = [l.split()[2] for l in (out / "inventory-ps.txt").read_text().splitlines()[1:] if len(l.split()) >= 4]
check("by construction: each program once in the supervisor's tree, and started once by it",
      len(set(programs)) == len(programs) and sorted(started) == sorted(programs),
      f"tree {sorted(programs)}, supervisor's children {sorted(started)}")
# 78 is Theia's "address taken" (platform/runtime/include/ExitCode.hh).
check("a second owner started outside the supervisor is refused (exit 78, endpoint published once, one answers)",
      ended == "exit=78" and pub9 == 1 and [str(a) for a in answered] == [str(sup9)],
      f"second owner pid {second} {ended}, Radio endpoint published {pub9}x, reads answered by "
      f"{answered} (supervisor's tuner {sup9})")

bad = [c for c in checks if c["result"] in ("FAIL", "UNEXPECTED_PASS")]
gaps = [c for c in checks if c["result"] == "EXPECTED_FAIL"]
result = "FAIL" if bad or gaps else "PASS"
report = {"test": "PLT-COM-T04", "result": result, "scope": "host, AF_TIPC, one supervisor",
          "known_gaps": [c["check"] for c in gaps], "checks": checks}
(out / "t04.json").write_text(json.dumps(report, indent=1) + "\n")
for c in checks:
    print(f"{c['result']:15} {c['check']}  {c['detail']}")
print(json.dumps({"test": "PLT-COM-T04", "result": result, "checks": len(checks),
                  "known_gaps": len(gaps), "unexpected": len(bad)}))
sys.exit(1 if bad else 0)
