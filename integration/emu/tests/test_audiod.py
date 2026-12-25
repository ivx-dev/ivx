"""E03 and ivx-audiod: the image's audio service writes the same mutes as aud-graph-check's policy, so the tool's 'no
second writer' names its writes when both run (ivx-plugin, ivx-hmi b2a8284). The case stops the service for the
tool's run and starts it again after, whatever the run did. CONTROLs: an image without the service is left alone and
judged as before; a service that will not stop, or does not come back, is a red check."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cases import Context, e03_duck  # noqa: E402


class Rec:
    def __init__(self, d):
        self.d = d

    def path(self, name):
        return os.path.join(self.d, name)

    def write(self, name, text):
        with open(self.path(name), "w") as fh:
            fh.write(text)

    def note(self, where, text):
        pass


class Target:
    """A guest whose ivx-audiod is a state: absent, active or inactive; stubborn: it will not stop; dead: it will
    not start again; boom: the tool's run raises (the connection lost)."""
    name = "vm"
    image = {"name": "test-image"}

    def __init__(self, state="active", stubborn=False, dead=False, boom=False):
        self.state, self.stubborn, self.dead, self.boom = state, stubborn, dead, boom
        self.log = []

    def ssh(self, rec, cmd, timeout=None):
        self.log.append(cmd)
        if "list-unit-files" in cmd:
            return 0, "" if self.state == "absent" else "ivx-audiod.service enabled enabled\n", ""
        if cmd.startswith("systemctl is-active"):
            return 0, self.state + "\n", ""
        if cmd.startswith("systemctl stop") and not self.stubborn:
            self.state = "inactive"
        if cmd.startswith("systemctl start") and not self.dead:
            self.state = "active"
        if "--out" in cmd:
            self.during = self.state
            if self.boom:
                raise OSError("the guest went away")
        return 0, "", ""

    def speaker_mark(self, rec):
        return 0

    def speaker_since(self, rec, mark, name):
        return None

    def get(self, rec, remote, local):
        return 1


def judged(t):
    with tempfile.TemporaryDirectory() as d:
        ctx = Context(target=t, rec=Rec(d), artifacts={"aud-graph-check": "/tmp/ivx-sitl/aud-graph-check"},
                      boot=1, case_id="E03")
        return e03_duck.run(ctx)


def the_check(outcome):
    return [c for c in outcome.checks if c["check"].startswith("ivx-audiod")]


class AudiodTest(unittest.TestCase):
    def test_stopped_for_the_tool_and_started_after(self):
        t = Target()
        c = the_check(judged(t))
        self.assertEqual(t.during, "inactive")
        stop = next(i for i, x in enumerate(t.log) if x.startswith("systemctl stop"))
        tool = next(i for i, x in enumerate(t.log) if "--out" in x)
        start = next(i for i, x in enumerate(t.log) if x.startswith("systemctl start"))
        self.assertLess(stop, tool)
        self.assertLess(tool, start)
        self.assertEqual(t.state, "active")
        self.assertTrue(c and c[0]["pass"], c)

    def test_started_again_when_the_run_fails(self):
        t = Target(boom=True)
        with self.assertRaises(OSError):
            judged(t)
        self.assertEqual(t.state, "active")

    def test_control_no_service_is_left_alone(self):
        t = Target(state="absent")
        self.assertEqual(the_check(judged(t)), [])
        self.assertFalse([x for x in t.log if x.startswith(("systemctl stop", "systemctl start"))])

    def test_control_not_running_is_not_started(self):
        t = Target(state="inactive")
        judged(t)
        self.assertEqual(t.state, "inactive")
        self.assertFalse([x for x in t.log if x.startswith(("systemctl stop", "systemctl start"))])

    def test_will_not_stop_is_red(self):
        c = the_check(judged(Target(stubborn=True)))
        self.assertFalse(c[0]["pass"])
        self.assertIn("before: running", c[0]["detail"])

    def test_does_not_come_back_is_red(self):
        c = the_check(judged(Target(dead=True)))
        self.assertFalse(c[0]["pass"])
        self.assertIn("after: not active", c[0]["detail"])

    def test_waits_for_the_guest_before_anything_else(self):
        t = Target()
        judged(t)
        self.assertEqual(t.log[0], e03_duck.SETTLED)

    def test_control_a_guest_never_calm_is_judged_all_the_same(self):
        class Busy(Target):
            def ssh(self, rec, cmd, timeout=None):
                if cmd == e03_duck.SETTLED:
                    self.log.append(cmd)
                    return 1, "idle 3\n" * e03_duck.SETTLE, ""
                return super().ssh(rec, cmd, timeout)

        t = Busy()
        o = judged(t)
        self.assertTrue([x for x in t.log if "--out" in x])
        self.assertEqual(o.status, "FAIL")     # this stand-in gives no sound: a red check, never NOT_RUN


if __name__ == "__main__":
    unittest.main()
