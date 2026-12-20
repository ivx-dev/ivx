"""Architecture invariants checked over a Cabin trace (list of log entries).

Independent of the oracle and the Cabin internals: only recorded results are
read, so a regression in either shows up as a violation.

I1  A right-encoder sequence produces at most one routed operation.
I2  An operation names a binding revision the face has applied.
I3  An operation's sequence lies beyond the input cut of that applied revision.
I4  Tune steps route only under an FM binding, zoom steps only under a map binding.
I5  A tune step expects the currently confirmed state revision.
I6  An acknowledgement never changes the confirmed state revision.
"""

INITIAL = {"revision": 41, "mode": "radio", "cut": 10, "state": 29}  # Cabin.reset()


def check(entries):
    """Return a list of violation strings; empty means all invariants hold."""
    violations = []
    state = None
    for index, entry in enumerate(entries):
        event, result = entry["event"], entry["result"]

        def fail(rule, why):
            violations.append(f"{rule} at entry {index} ({event} {result}): {why}")

        if event == "reset":
            state = {"modes": {INITIAL["revision"]: INITIAL["mode"]},
                     "cuts": {INITIAL["revision"]: INITIAL["cut"]},
                     "confirmed": INITIAL["state"], "routed": set()}
            continue
        if state is None:
            fail("I0", "trace does not start with reset")
            state = {"modes": {}, "cuts": {}, "confirmed": None, "routed": set()}
        if event == "request" and result[2] in ("offered", "deferred"):
            state["modes"][result[1]] = result[0]
        elif event == "receipt" and len(result) == 3 and result[2] == "applied":
            state["cuts"][result[0]] = result[1]
        elif event == "confirm" and len(result) == 4 and result[1] == "CONFIRMED":
            state["confirmed"] = result[2]
        elif event == "advance" and not result[2]:
            state["confirmed"] = None  # effect unknown until a fresh snapshot
        elif event == "ack" and len(result) == 3:
            if result[2] is not None and result[2] != state["confirmed"]:
                fail("I6", f"confirmed revision {state['confirmed']} became {result[2]}")
        elif event in ("turn", "deliver", "repeat") and result[0] in ("tune", "zoom"):
            kind, sequence, revision = result[0], result[1], result[2]
            if sequence in state["routed"]:
                fail("I1", f"sequence {sequence} routed twice")
            state["routed"].add(sequence)
            if revision not in state["cuts"]:
                fail("I2", f"revision {revision} was never applied")
            elif sequence <= state["cuts"][revision]:
                fail("I3", f"sequence {sequence} is behind cut {state['cuts'][revision]}")
            expected_mode = "radio" if kind == "tune" else "map"
            if state["modes"].get(revision) != expected_mode:
                fail("I4", f"{kind} under a {state['modes'].get(revision)} binding")
            if kind == "tune" and result[3] != state["confirmed"]:
                fail("I5", f"expected state {result[3]}, confirmed {state['confirmed']}")
    return violations
