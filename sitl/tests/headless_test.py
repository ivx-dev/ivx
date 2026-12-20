"""Headless SITL loop: the Cabin composition driven by scripted stimuli.

Checks VAL-IT01 through the applied cut, receipt versus effect and repeatable
traces across resets. Runs the real selector, the generated types and the
ivx-docs oracle; see ivx_sitl.cabin for the fixture boundary.
"""
import json
import os
from pathlib import Path
import unittest

from ivx_sitl import cabin as sitl
from ivx_sitl import invariants
from ivx_sitl.contract import load
from ivx_sitl.paths import locate
from ivx_sitl.policy import Selector

SCENARIOS = json.loads(locate("_main/sitl/scenarios/sitl0.json").read_text())
EXPECTED = json.loads(locate("_main/sitl/expected/sitl0.json").read_text())


def play():
    """Run every scenario on one Cabin, resetting in between."""
    cabin = sitl.Cabin(load(), Selector())
    results, trace, violations = sitl.play(cabin, SCENARIOS)
    return cabin, results, trace, violations


class Headless(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cabin, cls.results, cls.trace, cls.violations = play()
        out = os.environ.get("TEST_UNDECLARED_OUTPUTS_DIR")
        if out:
            Path(out, "sitl0.jsonl").write_text(cls.trace)

    def test_expected_traces(self):
        self.assertEqual(set(SCENARIOS), {k for k in EXPECTED if "/" not in k})
        for name in EXPECTED:
            with self.subTest(name=name):
                self.assertEqual(self.results[name], EXPECTED[name])

    def test_delayed_fm_turn_never_zooms(self):
        r = self.results["01-fm-to-map-cut"]
        self.assertEqual(r[1], ["tune", 11, 41, 29])
        self.assertEqual(r[3], ["map", 42, "deferred"])
        self.assertEqual(r[4], ["tune", 12, 41, 30])   # same held gesture stays FM
        self.assertEqual(r[7], ["blocked", 13])         # offer not yet applied
        self.assertEqual(r[8][2], "ignored")            # old receipt for 41
        self.assertEqual(r[9], ["delayed", 14, 1])
        self.assertEqual(r[10], [42, 14, "applied"])    # cut includes turn 14 in transit
        self.assertEqual(r[11], ["blocked", 14])        # delayed FM turn behind the cut
        self.assertEqual(r[12], ["zoom", 15, 42])       # next fresh turn zooms once
        self.assertEqual(r[13], ["blocked", 15])        # duplicate does not zoom again
        view = self.results["01-fm-to-map-cut/view"]
        self.assertEqual((view["counts"]["tune"], view["counts"]["zoom"], view["zoom"]), (2, 1, 1))

    def test_no_receipt_no_operations(self):
        r = self.results["02-fm-to-map-no-receipt"]
        self.assertEqual(r[9][2], "ignored")  # late receipt after expiry
        self.assertEqual(r[10][0], "blocked")
        counts = self.results["02-fm-to-map-no-receipt/view"]["counts"]
        self.assertEqual((counts["tune"], counts["zoom"]), (2, 0))

    def test_acknowledgement_is_not_effect(self):
        r = self.results["03-ack-without-effect"]
        self.assertEqual(r[0], ["tune", 11, 41, 29])
        self.assertEqual(r[1], [1001, "ACKNOWLEDGED", 29])  # confirmed revision unchanged
        self.assertEqual(r[2], [200, "UNCONFIRMED", False])  # expiry: effect unknown
        view = self.results["03-ack-without-effect/view"]
        self.assertFalse(view["confirmedKnown"])
        r = self.results["04-ack-then-effect"]
        self.assertEqual(r[1], [1001, "ACKNOWLEDGED", 29])
        self.assertEqual(r[2], [1001, "CONFIRMED", 30, 100_700_000])
        self.assertEqual(r[3], ["tune", 12, 41, 30])

    def test_left_probe_has_no_binding(self):
        view = self.results["05-left-probe/view"]
        self.assertEqual(view["counts"], dict(tune=0, zoom=0, blocked=0, denied=0, probe=2))

    def test_reset_repeats_identically(self):
        _, again, trace, _ = play()
        self.assertEqual(again, self.results)
        self.assertEqual(trace, self.trace)

    def test_invariants_hold(self):
        self.assertEqual(self.violations, [])

    def test_invariant_checker_detects_violations(self):
        cabin = sitl.Cabin(load(), Selector())
        sitl.run(cabin, SCENARIOS["01-fm-to-map-cut"])
        log = cabin.log
        index = next(i for i, e in enumerate(log) if e["result"] == ["blocked", 14])
        zoom = next(i for i, e in enumerate(log) if e["result"][:1] == ["zoom"])
        tune = next(i for i, e in enumerate(log) if e["result"][:1] == ["tune"])
        ack = {"t": 100, "event": "ack", "result": [1001, "ACKNOWLEDGED", 30]}
        mutations = {
            "I1": log + [dict(log[zoom])],
            "I2": log[:index] + [{**log[index], "result": ["zoom", 14, 43]}],
            "I3": log[:index] + [{**log[index], "result": ["zoom", 14, 42]}],
            "I4": log[:index] + [{**log[index], "result": ["tune", 16, 42, 31]}],
            "I5": log[:tune] + [{**log[tune], "result": ["tune", 11, 41, 28]}],
            "I6": log[:1] + [ack],
        }
        for rule, mutated in mutations.items():
            with self.subTest(rule=rule):
                self.assertTrue(any(v.startswith(rule) for v in invariants.check(mutated)),
                                invariants.check(mutated))

    def test_generated_types_on_path(self):
        types = {t for line in self.trace.splitlines() for t in json.loads(line).get("types", [])}
        for name in ("RawTurn", "TuneStep", "ZoomStep", "BindingDecision", "FaceRequest",
                     "FaceReceipt", "BindingApplied", "TuneOutcome"):
            self.assertIn("system.ivxapi." + name, types)


if __name__ == "__main__":
    if os.environ.get("IVX_SITL_PRINT"):
        print(json.dumps(play()[1], indent=1))
    else:
        unittest.main(verbosity=2)
