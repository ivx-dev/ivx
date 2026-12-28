"""E13 without a VM: test_radio's stand-in guest, which also takes the three acts on its sound and says what its units
and its audio service then do. Each check of the case is shown to fail when the thing it names is broken; and today's
guest (the radio does not come back by itself) fails it on that alone."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import test_radio as T  # noqa: E402
from cases import FAIL, NOT_RUN, PASS  # noqa: E402
from cases import e13_sound_restarts as E13  # noqa: E402


class Sound(T.Guest):
    """A guest whose sound can be restarted. resumes: the radio is heard again by itself after an act; down: a unit
    that stays down; failed: one that systemd calls failed; lost: a client that does not come back; holds: a turn held
    for the radio while it is quiet."""

    def __init__(self, clock, resumes=True, down=None, failed=None, lost=None, holds=False, **broken):
        super().__init__(clock, **broken)
        self.resumes, self.down, self.failed, self.lost, self.holds = resumes, down, failed, lost, holds
        self.acts, self.log = [], []

    def ssh(self, rec, cmd, timeout=60.0, stdin=None, binary_out=False):
        if cmd == "date '+%F %T'":
            self.log = []
            return 0, "2026-12-25 09:00:00\n", ""
        if any(cmd == a for _, _, a in E13.ACTS):
            self.acts.append(cmd)
            self.on = self.resumes
            self.t_on = self.clock.now + 3
            for who in ("system-ui", "Nina"):
                if who != self.lost and "wireplumber" not in cmd:
                    self.log.append(f"port.client {who} connection=1")
            if self.holds:
                self.log.append("aud.focus rev=9 lease=1 stream=2 active GAIN reason=none corr=0")
            return 0, "", ""
        if cmd.startswith("systemctl is-active " + E13.UNITS[0]):
            return 0, "".join(("inactive" if u == self.down else "active") + "\n" for u in E13.UNITS), ""
        if cmd.startswith("systemctl --failed"):
            return 0, (f"{self.failed} loaded failed failed x\n" if self.failed else ""), ""
        if cmd == f"pgrep -f '^/usr/bin/{E13.HERS}( |$)'":
            return 0, "481\n", ""
        if cmd.startswith(f"journalctl -u {E13.AUDIO} --since"):
            return 0, "".join(x + "\n" for x in self.log), ""
        if cmd.startswith("journalctl -b") and "aud.focus" in cmd:      # radio.focus: a turn at each press
            return 0, "".join(f"aud.focus rev={i + 1} lease={i + 1} stream=41 granted\n"
                              for i in range(len(self.presses))), ""
        return super().ssh(rec, cmd, timeout, stdin, binary_out)


def run(**kw):
    guest = {}

    def make(clock, **broken):
        guest["g"] = Sound(clock, **{**kw, **broken})
        return guest["g"]
    orig, T.Guest = T.Guest, make
    try:
        out, _ = T.run(E13)
    finally:
        T.Guest = orig
    return out, guest["g"]


class E13Case(unittest.TestCase):
    def test_all_come_back(self):
        out, g = run()
        self.assertEqual(out.status, PASS, T.failed(out))
        self.assertEqual(g.acts, [a for _, _, a in E13.ACTS])
        self.assertFalse(g.on)      # stopped at the end, as found

    def test_today_the_radio_does_not_come_back(self):
        out, g = run(resumes=False)
        self.assertEqual(out.status, FAIL)
        self.assertEqual(T.failed(out), [f"{t} the radio left playing is heard again by itself within {E13.BACK} s "
                                         "(IVX-AUD :183 suspended until reconciled, :148 resumed while the person's "
                                         "intent is playing)" for t, _, _ in E13.ACTS])
        self.assertEqual(len(g.acts), 3)        # a press brought it back each time, and the next act was done

    def test_controls(self):
        for kw, word in [(dict(down="mpd.service"), "units active again"), (dict(failed="ivx-audiod.service"), "none failed"),
                         (dict(lost="Nina"), "has its clients again"), (dict(lost="system-ui"), "has its clients again"),
                         (dict(resumes=False, holds=True), "no turn is held")]:
            out, _ = run(**kw)
            self.assertEqual(out.status, FAIL, kw)
            self.assertTrue(any(word in c for c in T.failed(out)), (kw, T.failed(out)))

    def test_not_heard_at_all_is_not_run_or_fail_as_e10(self):
        out, g = run(plays=False, net=False)
        self.assertEqual(out.status, NOT_RUN)
        self.assertEqual(g.acts, [])


if __name__ == "__main__":
    unittest.main()
