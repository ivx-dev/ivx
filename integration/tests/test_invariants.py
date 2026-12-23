"""Each invariant holds on the reviewed M0 traces and catches one hand-made trace that violates it."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import invariants as inv  # noqa: E402

SCENARIOS = json.loads((ROOT / "scenarios/m0.json").read_text())
TRACES = json.loads((ROOT / "expected/m0.json").read_text())
HELD, NINA, ACK = "01-held-gesture", "02-nina-loss", "05-ack-only"


def rules(name, change=lambda events, trace: None):
    events, trace = copy.deepcopy(SCENARIOS[name]), copy.deepcopy(TRACES[name])
    change(events, trace)
    return {v.split()[0].rstrip(":") for v in inv.check(events, trace)[0]}


def records(change=lambda r: None):
    r = [{"scenario": k, "trace": copy.deepcopy(v)} for k, v in TRACES.items()]
    change(r)
    return r


class InvariantsTest(unittest.TestCase):
    def put(self, name, rule, index, value):
        self.assertEqual(rules(name), set())
        self.assertEqual(rules(name, lambda e, t: t.__setitem__(index, value)), {rule})

    def test_i1_a_sequence_routed_twice(self):
        self.put(HELD, "I1", 10, ["zoom", 15, 42])

    def test_i2_a_binding_not_applied(self):
        # Offered and not applied yet: its mode is known, its receipt has not come.
        self.put(HELD, "I2", 6, ["zoom", 13, 42])

    def test_i2_a_binding_withdrawn_since(self):
        self.put(NINA, "I2", 4, ["zoom", 12, 42])

    def test_i3_a_turn_the_cut_covers(self):
        self.put(HELD, "I3", 8, ["zoom", 14, 42])

    def test_i4_a_zoom_under_the_fm_binding(self):
        self.put(HELD, "I4", 0, ["zoom", 11, 41])

    def test_i4_a_tune_under_the_map_binding(self):
        self.put(HELD, "I4", 9, ["tune", 15, 42, 31])

    def test_i5_an_old_state_expected(self):
        self.put(HELD, "I5", 3, ["tune", 12, 41, 29])

    def test_i6_an_acknowledgement_moves_the_state(self):
        self.put(ACK, "I6", 1, [False, 30])

    def test_i0_what_cannot_be_read_is_not_passed_over(self):
        self.put(HELD, "I0", 0, ["tune", 11, 41])
        self.put(HELD, "I0", 6, "ignored")
        self.assertEqual(rules(HELD, lambda e, t: t.pop()), {"I0"})
        self.assertEqual(rules(HELD, lambda e, t: e.__setitem__(5, ["teleport"])), {"I0"})

    def test_the_whole_set(self):
        lines, good = inv.check_all(SCENARIOS, records())
        self.assertTrue(good, lines)
        self.assertEqual(lines[-1], "exercised on: I1 6, I2 6, I3 6, I4 6, I5 4, I6 1; queued and not checked: 2")

    def test_a_missing_or_doubled_trace_fails(self):
        for change in (lambda r: r.pop(), lambda r: r.append(r[0]), lambda r: r.clear()):
            self.assertFalse(inv.check_all(SCENARIOS, records(change))[1])

    def test_an_invariant_nothing_exercised_fails(self):
        some = {k: v for k, v in SCENARIOS.items() if k != ACK}
        lines, good = inv.check_all(some, records(lambda r: r.pop(list(TRACES).index(ACK))))
        self.assertFalse(good)
        self.assertIn("FAIL I0: no operation exercised I6", lines)

    def test_the_command_fails_and_names_the_entry(self):
        def run(change):
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "traces.jsonl"
                path.write_text("".join(json.dumps(r) + "\n" for r in records(change)))
                return subprocess.run([sys.executable, ROOT / "invariants.py", path, ROOT / "scenarios/m0.json"],
                                      capture_output=True, text=True)
        self.assertEqual(run(lambda r: None).returncode, 0)
        bad = run(lambda r: r[0]["trace"].__setitem__(3, ["tune", 12, 41, 29]))
        self.assertEqual(bad.returncode, 1)
        self.assertIn("I5 at entry 3", bad.stdout)


if __name__ == "__main__":
    unittest.main()
