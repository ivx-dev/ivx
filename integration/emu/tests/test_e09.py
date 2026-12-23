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
        "clients_now={n}\nrefusal 0.31 1 ivx-flexgw-sim: refused pid=7\n"
        "refusal 2.90 1 ivx-flexgw-sim: Provider for vss_id 233 does not exist\n"
        "request_after=0 answered_after=3.40 tries=4\n")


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

    def test_an_answer_found_by_asking_again_is_kept_with_its_time(self):
        o = judge(GOOD.format(n=4))
        detail = [c for c in o.checks if "answered within" in c["check"]][0]["detail"]
        self.assertIn("after 3.40 s, 4 tries", detail)
        self.assertIn("2.90 s: exit 1 ivx-flexgw-sim: Provider for vss_id 233 does not exist", detail)

    def test_an_answer_past_the_bound_fails(self):
        self.assertEqual(judge(GOOD.format(n=4).replace("after=3.40", "after=10.00")).status, C.PASS)
        self.assertEqual(judge(GOOD.format(n=4).replace("after=3.40", "after=10.01")).status, C.FAIL)

    def test_a_refusals_text_sets_no_value(self):
        o = judge(GOOD.format(n=4).replace("refused pid=7", "refused pid=200 request_after=0")
                  .replace("request_after=0 answered_after=3.40", "request_after=1 answered_after=none"))
        self.assertEqual([c["check"] for c in o.checks if not c["pass"]],
                         ["a v2 request is answered within 10 s of the kill"])

    def test_no_answer_within_the_time_fails(self):
        out = GOOD.format(n=4).replace("request_after=0 answered_after=3.40 tries=4",
                                       "request_after=1 answered_after=none tries=31")
        self.assertEqual(judge(out).status, C.FAIL)

    def test_control_a_broken_script_still_fails(self):
        self.assertEqual(judge("garbage\n").status, C.FAIL)


if __name__ == "__main__":
    unittest.main()
