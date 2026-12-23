"""Architecture invariants over recorded traces, read from the results only.

    invariants.py <traces.jsonl> <scenarios.json>

The six invariants are ivx-codex's (ivx-sitl sitl/m0-host 53f7fab, sitl/ivx_sitl/invariants.py), carried onto the
eight M0 host traces. A trace holds results and no receipt cuts, so each result is read beside its event. Nothing here
imports or runs the code that wrote the trace, and the expected results are not read.

I1  A right-encoder sequence produces at most one routed operation.
I2  An operation names the binding revision the face has applied, and not one withdrawn since.
I3  An operation's sequence lies beyond the input cut of that applied revision.
I4  Tune steps route only under an FM binding, zoom steps only under a map binding.
I5  A tune step expects the currently confirmed state revision.
I6  An acknowledgement never changes the confirmed state revision.

A queued operation shows its request ID only, so it is counted apart and no invariant is claimed for it. A trace the
checker cannot read is an error (I0), and so is an invariant that the whole set exercised on no operation.
"""
from collections import Counter
import json
from pathlib import Path
import sys

RULES = ("I1", "I2", "I3", "I4", "I5", "I6")
# What the replay starts from: the oracle's first decision and receipt (IVX-API v0.1 traces).
BINDING, MODE, CUT, STATE = 41, "radio", 10, 29
# Events that say nothing about the dial or the radio's confirmed state.
OTHER = {"release", "advance", "end_call", "capture", "ring", "late_grant", "pause", "interrupt", "resume_eligible",
         "observe", "read", "deliver_queued"}


def whole(*values):
    return all(isinstance(v, int) and not isinstance(v, bool) for v in values)


def check(events, results):
    """The violations of one trace, and on how many operations each invariant was exercised."""
    violations, count = [], Counter()
    if len(events) != len(results):
        return [f"I0: {len(events)} events but {len(results)} results"], count
    modes, cuts, applied, state, routed = {BINDING: MODE}, {BINDING: CUT}, BINDING, STATE, set()
    for index, (event, result) in enumerate(zip(events, results)):
        name, args = event[0], event[1:]

        def fail(rule, why):
            violations.append(f"{rule} at entry {index} ({json.dumps(event)} gave {json.dumps(result)}): {why}")

        many = result if isinstance(result, list) else []
        if name == "turn":
            if result == "blocked":
                continue
            kind = many[0] if many else None
            if not ((kind == "tune" and len(many) == 4 or kind == "zoom" and len(many) == 3) and whole(*many[1:])):
                fail("I0", "not an operation the checker can read")
                continue
            sequence, revision = many[1:3]
            count.update(("I1", "I2", "I3", "I4"))
            if sequence in routed:
                fail("I1", f"sequence {sequence} routed twice")
            routed.add(sequence)
            if revision != applied:
                fail("I2", f"binding {revision}, the face has applied {applied}")
            if revision in cuts and sequence <= cuts[revision]:
                fail("I3", f"sequence {sequence} is not beyond the cut {cuts[revision]}")
            if modes.get(revision) != ("radio" if kind == "tune" else "map"):
                fail("I4", f"{kind} under a binding for {modes.get(revision)}")
            if kind == "tune":
                count["I5"] += 1
                if many[3] != state:
                    fail("I5", f"expects state {many[3]}, confirmed is {state}")
        elif name == "queue":
            if result != "blocked":
                count["queued"] += 1
        elif name == "offer":
            modes[args[1]] = "radio" if result == "radio" else "map"
        elif name == "apply":
            if result is not None and not whole(result):
                fail("I0", "not a binding revision")
            elif result == args[0]:
                applied, cuts[result] = result, args[1]
            elif result != applied:
                applied = None
        elif name == "confirm":
            if len(many) != 2 or not whole(*many):
                fail("I0", "not a confirmed state")
            else:
                state = many[0]
        elif name == "ack":
            count["I6"] += 1
            if len(many) != 2 or many[1] != state:
                fail("I6", f"confirmed state {state} became {many[1:]}")
        elif name == "expire":
            if many[1:] == [True]:
                state = None
        elif name in ("lose_nina", "switch_profile"):
            if many[1:] == [True]:
                applied = None
        elif name == "restart":
            applied = state = None
        elif name not in OTHER:
            fail("I0", "an event the checker does not know")
    return violations, count


def check_all(scenarios, records):
    """Every scenario's trace, once each; the lines to print and whether all of it holds."""
    lines, good, total, seen = [], True, Counter(), Counter(r.get("scenario") for r in records)
    if seen != Counter(list(scenarios)):
        lines.append(f"FAIL I0: traces {dict(seen)}, scenarios {sorted(scenarios)}")
        good = False
    for record in records:
        name = record.get("scenario")
        if name not in scenarios:
            continue
        violations, count = check(scenarios[name], record["trace"])
        total.update(count)
        good = good and not violations
        shown = " ".join(f"{k}:{count[k]}" for k in (*RULES, "queued") if count[k]) or "no operation"
        lines.append(f"{'FAIL' if violations else 'ok'} {name} ({shown})")
        lines += [f"  {v}" for v in violations]
    lines.append("exercised on: " + ", ".join(f"{k} {total[k]}" for k in RULES)
                 + f"; queued and not checked: {total['queued']}")
    unused = [k for k in RULES if not total[k]]
    if unused:
        lines.append(f"FAIL I0: no operation exercised {', '.join(unused)}")
        good = False
    return lines, good


def main():
    traces, scenarios = map(Path, sys.argv[1:3])
    records = [json.loads(line) for line in traces.read_text().splitlines() if line.strip()]
    lines, good = check_all(json.loads(scenarios.read_text()), records)
    print("\n".join(lines))
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
