"""E09 when nothing is connected to the Databroker (agl-vss-helper removed, VEH-P16's Vehicle Observer not yet in the
image): BLOCKED with the reason, never a FAIL of the Databroker. CONTROLs: with clients it is judged as before, a
broken script's output is still a FAIL."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cases as C  # noqa: E402
from cases import e09_databroker as E  # noqa: E402

GOOD = ("request_before=0\npid=100 listening=1 clients={n}\nnew_pid=200 listening_after=2.9 clients_back_after=4.9 "
        "clients_now={n}\nrequest_after=0\n")


class Target:
    def __init__(self, out):
        self.out = out

    def ssh(self, rec, cmd, timeout=0):
        return (0, "", "") if cmd.startswith("systemctl") else (0, self.out, "")

    def put(self, rec, src, dst):
        pass


class Rec:
    def __init__(self, d):
        self.d = d

    def write(self, name, text):
        open(os.path.join(self.d, name), "w").write(text)


class Ctx:
    def __init__(self, out, d):
        self.target, self.rec = Target(out), Rec(d)


def judge(out):
    with tempfile.TemporaryDirectory() as d:
        return E.run(Ctx(out, d))


class E09Test(unittest.TestCase):
    def test_no_client_connected_is_blocked_not_failed(self):
        o = judge(GOOD.format(n=0))
        self.assertEqual(o.status, C.BLOCKED)
        self.assertIn("Vehicle Observer", o.reason)

    def test_control_with_clients_it_is_judged(self):
        self.assertEqual(judge(GOOD.format(n=4)).status, C.PASS)

    def test_control_a_broken_script_still_fails(self):
        self.assertEqual(judge("garbage\n").status, C.FAIL)


if __name__ == "__main__":
    unittest.main()
