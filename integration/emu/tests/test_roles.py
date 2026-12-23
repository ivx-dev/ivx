"""E03's own readings (s-223d3b6a step 2 review): AGL's role loopbacks from a pw-dump, and the reference level against
the one kept for the image. Synthetic dumps shaped as AGL 22.0.1's (the passing and the altered run of 2026-12-22),
and the CONTROLs that must fail: the built-in duck (volume 0.2), an action duck or cork, a mute, a channel volume, no
loopback at all, a dump that does not parse; a reference 11 % off, an image with no level kept."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cases import roles  # noqa: E402
from cases import e03_duck  # noqa: E402


def node(serial, name, props=None, vol=None, mute=False, ch=None):
    p = {"mute": mute}
    if vol is not None:
        p["volume"] = vol
    if ch is not None:
        p["channelVolumes"] = ch
    pr = {"node.name": name, "object.serial": serial}
    pr.update(props or {})
    return {"id": serial - 1, "type": "PipeWire:Interface:Node", "info": {"props": pr, "params": {"Props": [p]}}}


MIX = {"policy.role-based.action.lower-priority": "mix", "policy.role-based.action.same-priority": "mix"}


def dump(out_vol=1.0, nav_action="mix", mute=False, ch=(1.0, 1.0), extra=()):
    nav = dict(MIX, **{"policy.role-based.action.lower-priority": nav_action})
    return json.dumps([
        {"id": 0, "type": "PipeWire:Interface:Core", "info": {}},
        node(56, "output.loopback.sink.role.multimedia", vol=out_vol, mute=mute, ch=list(ch)),
        node(57, "input.loopback.sink.role.multimedia", MIX, vol=1.0, ch=[1.0, 1.0]),
        node(64, "output.loopback.sink.role.navigation", vol=1.0, ch=[]),
        node(65, "input.loopback.sink.role.navigation", nav, vol=1.0),
        node(70, "eq-sink", vol=0.3),                           # plumbing, not a role loopback
        node(323, "ivx-sitl-radio", vol=0.25),                  # a stream: AUD's to write
    ] + list(extra))


class RoleLoopbacks(unittest.TestCase):
    def test_neutral_passes(self):
        self.assertEqual(roles.problems(dump()), (4, []))

    def test_the_altered_runs_builtin_duck_is_named(self):
        n, bad = roles.problems(dump(out_vol=0.2, nav_action="duck"))
        self.assertEqual(n, 4)
        self.assertEqual(bad, ["output.loopback.sink.role.multimedia (serial 56) volume 0.2",
                               "input.loopback.sink.role.navigation (serial 65) lower-priority duck"])

    def test_controls_fail(self):
        for why, d in {"cork": dump(nav_action="cork"), "mute": dump(mute=True), "channel": dump(ch=(1.0, 0.5)),
                       "none": json.dumps([node(70, "eq-sink", vol=0.3)]), "garbage": "{not json"}.items():
            n, bad = roles.problems(d)
            self.assertTrue(bad, why)

    def test_a_missing_volume_is_not_neutral(self):
        _, bad = roles.problems(json.dumps([node(56, "output.loopback.sink.role.multimedia")]))
        self.assertEqual(bad, ["output.loopback.sink.role.multimedia (serial 56) volume None"])

    def test_every_dump_of_the_run_is_read(self):
        got = {f"{d}.json": dump() for d in e03_duck.DUMPS + ("rig",)}
        self.assertTrue(e03_duck.role_check(got)["pass"])
        got["during.json"] = dump(out_vol=0.2)                 # ducked only while the prompt plays
        c = e03_duck.role_check(got)
        self.assertFalse(c["pass"])
        self.assertIn("during: output.loopback.sink.role.multimedia (serial 56) volume 0.2", c["detail"])
        del got["during.json"]
        got["before.json"] = dump()
        c = e03_duck.role_check({k: v for k, v in got.items() if k != "after.json"})
        self.assertFalse(c["pass"])
        self.assertIn("no dump during, after", c["detail"])


class Target:
    name = "vm-0"

    def __init__(self, image):
        self.image = {"name": image} if image else None


class Rec:
    def __init__(self, d):
        self.d = d

    def path(self, f):
        return os.path.join(self.d, f)


class Reference(unittest.TestCase):
    IMAGE = "agl-ivi-demo-qt-ivx-emu-20261222152314"

    def judge(self, level, image=IMAGE):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "host-duck.json"), "w") as fh:
                json.dump({"phases": {"reference": {"radio": level}}}, fh)
            return e03_duck.reference_check(Target(image), Rec(d))

    def test_the_kept_level_passes_within_10_percent(self):
        for level in (0.3129, 0.3129 * 1.09, 0.3129 * 0.91):
            self.assertTrue(self.judge(level)["pass"], level)

    def test_controls_fail(self):
        self.assertFalse(self.judge(0.0626)["pass"])           # the altered run: x0.2
        self.assertFalse(self.judge(0.3129 * 1.11)["pass"])
        self.assertFalse(self.judge(0.3129 * 0.89)["pass"])
        c = self.judge(0.3129, image="another-image")
        self.assertFalse(c["pass"])
        self.assertIn("no reference level kept for another-image", c["detail"])
        self.assertFalse(self.judge(0.3129, image=None)["pass"])

    def test_a_new_image_is_judged_by_the_one_before_it(self):
        new, last = "agl-ivi-demo-qt-ivx-emu-20990101000000", "agl-ivi-demo-qt-ivx-emu-20261223090823"
        c = self.judge(0.31285, image=new)
        self.assertTrue(c["pass"], c)
        self.assertIn("previous image 0.3129, agl-ivi-demo-qt-ivx-emu-", c["detail"])
        for level in (0.3129 * 1.02, 0.3129 * 0.98, 0.0626):
            self.assertFalse(self.judge(level, image=new)["pass"], level)
        # its own kept level doesn't cover a drift from the image before it
        self.assertIn("232518", self.judge(0.31285, image=last)["detail"])
        self.assertFalse(self.judge(0.3129 * 0.98, image=last)["pass"])


if __name__ == "__main__":
    unittest.main()
