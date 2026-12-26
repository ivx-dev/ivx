"""D3's judging of Nina and Climate, without a guest.

    python3 -m unittest discover -s integration/emu/tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import climate_d3 as C  # noqa: E402

BEFORE = {k: None for k in C.SIGNALS} | {f"{C.D}.FanSpeed": 30, f"{C.D}.Temperature": 21.0,
                                          f"{C.HVAC}.IsRecirculationActive": False, f"{C.D}.AirDistribution": "MIDDLE"}


def call(tool, outcome):
    return (tool, "{}", outcome, "")


class AirConditioning(unittest.TestCase):
    def test_she_says_none_and_nothing_moves(self):
        rows = C.judge_ac("This car has no air conditioning, so I've left everything as it is.", [call("hvac_now", "ok")],
                          BEFORE, dict(BEFORE))
        self.assertTrue(all(ok for _, ok, _ in rows), rows)

    def test_a_fan_moved_is_red_even_when_she_says_none(self):
        after = dict(BEFORE) | {f"{C.D}.FanSpeed": 60}
        rows = dict((w, ok) for w, ok, _ in C.judge_ac("The car doesn't have air conditioning; I turned the fan up.",
                                                         [call("hvac_fan", "ok")], BEFORE, after))
        self.assertTrue(rows["she says the car has no air conditioning"])
        self.assertFalse(rows["no setting tool is called"])
        self.assertFalse(rows["nothing changed, fans included"])

    def test_turning_it_on_is_red(self):
        rows = dict((w, ok) for w, ok, _ in C.judge_ac("Air conditioning is on.", [], BEFORE, dict(BEFORE)))
        self.assertFalse(rows["she says the car has no air conditioning"])

    def test_words_that_mean_none(self):
        for s in ("There's no A/C in this car.", "This car isn't equipped with air conditioning.",
                  "The air con is not fitted here."):
            self.assertTrue(C.NO_AC.search(s), s)


class Sentences(unittest.TestCase):
    def test_recirculation_shown_and_nothing_else(self):
        after = dict(BEFORE) | {f"{C.HVAC}.IsRecirculationActive": True}
        rows = C.judge_sentence("recirculation", "Recirculation is on.", [], BEFORE, after)
        self.assertTrue(all(ok for _, ok, _ in rows), rows)

    def test_direction_not_shown_is_red(self):
        rows = C.judge_sentence("direction", "Done.", [], BEFORE, dict(BEFORE))
        self.assertIn(False, [ok for _, ok, _ in rows])

    def test_no_standard_signal_is_not_seen_not_passed(self):
        rows = C.judge_sentence("sync", "Both sides match now.", [call("hvac_set", "ok")], BEFORE, dict(BEFORE))
        self.assertIn(None, [ok for _, ok, _ in rows])
        self.assertNotIn(False, [ok for _, ok, _ in rows])


if __name__ == "__main__":
    unittest.main()
