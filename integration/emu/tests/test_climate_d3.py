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


NOW = ('{"stamp": {}, "standIn": true, "zones": [{"name": "driver", "setCelsius": [21.0], "fanPercent": [30], '
       '"airFlow": "HVAC_TO_FACE"}, {"name": "cabin", "recirculation": [false], "power": [true], "maxDefrost": [], '
       '"sync": [false]}]}')


class Now(unittest.TestCase):
    def test_camel_case_repeated_and_absent(self):
        n = C.parse_now("the cabin: " + NOW)
        self.assertEqual(n[("driver", "air_flow")], "HVAC_TO_FACE")
        self.assertIs(n[("cabin", "power")], True)
        self.assertNotIn(("cabin", "max_defrost"), n)       # an empty repeated field: not known
        self.assertNotIn(("cabin", "automatic"), n)

    def test_no_json_is_none(self):
        self.assertIsNone(C.parse_now("the climate is at 21 degrees"))


class Words(unittest.TestCase):
    def test_one_enum_three_spellings(self):
        self.assertEqual({C.same_word(x) for x in ("HVAC_FIXED", "HvacReach_HVAC_FIXED", "FIXED")}, {"FIXED"})
        self.assertEqual(C.same_word("TO_FLOOR"), "TO_FLOOR")
        self.assertIs(C.same_word(True), True)


class Sentences(unittest.TestCase):
    def test_recirculation_shown(self):
        before = C.parse_now(NOW)
        after = dict(before) | {("cabin", "recirculation"): True}
        rows = C.judge_sentence("recirculation", "Recirculation is on.", [call("hvac_recirculation", "ok")], before, after)
        self.assertTrue(all(ok for _, ok, _ in rows), rows)
        rows = C.judge_sentence("recirculation", "Recirculation is on.", [call("hvac_fan", "ok")], before, after)
        self.assertIn(False, [ok for _, ok, _ in rows])         # Climate shows it, but not by its own tool

    def test_feet_need_the_floor(self):
        before = C.parse_now(NOW)
        rows = C.judge_sentence("direction", "Done.", [], before, dict(before))
        self.assertIn(False, [ok for _, ok, _ in rows])
        after = dict(before) | {("driver", "air_flow"): "HvacAirFlow_HVAC_TO_FLOOR"}
        self.assertTrue(all(ok for _, ok, _ in C.judge_sentence("direction", "Done.", [call("hvac_air_flow", "ok")], before, after)))

    def test_power_off_is_false_not_absent(self):
        before = C.parse_now(NOW)
        after = dict(before) | {("cabin", "power"): False}
        self.assertTrue(all(ok for _, ok, _ in C.judge_sentence("power", "It's off.", [call("hvac_power", "ok")], before, after)))

    def test_absent_or_unread_is_not_seen_not_passed(self):
        before = C.parse_now(NOW)
        for after in (dict(before), None):
            rows = C.judge_sentence("maxdefrost", "Clearing it.", [call("hvac_max_defrost", "ok")], before, after)
            self.assertIn(None, [ok for _, ok, _ in rows])
            self.assertNotIn(False, [ok for _, ok, _ in rows])


if __name__ == "__main__":
    unittest.main()
