"""E12 without a VM: a stand-in of the guest whose player obeys the turn, or does not. Each check of the case is shown
to fail when the thing it names is broken."""
import math
import os
import struct
import sys
import tempfile
import unittest
import wave
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cases  # noqa: E402
from cases import e12_player_focus as E12  # noqa: E402
from cases import base, places, radio  # noqa: E402
from tests.test_radio import Clock, Rec  # noqa: E402

RATE = 8000


class Guest:
    kind, image = "vm", {"name": "an-image"}

    def __init__(self, clock, **broken):
        self.clock, self.on, self.asked, self.lines, self.log = clock, False, None, [], [(0.0, 0.0)]
        self.byhand, self.files, self.level = False, set(), 0.5
        self.b = dict(audiod=True, net=True, duck=0.25, back=1.0, pauses=True, stops=True, turn=True, resumes=True, keeps=True,
                      keeps_before=True, after="active", tone=True)
        self.b.update(broken)

    def now(self, level):
        self.log.append((self.clock.now, level))

    def ssh(self, rec, cmd, timeout=60.0, stdin=None, binary_out=False):
        b = self.b
        if cmd.startswith("ls -d "):
            there = b["audiod"] or "ivx-audiod" not in cmd
            return 0, cmd.split()[2] + "\n" if there else "", ""
        if "/dev/tcp/" in cmd:
            return 0 if b["net"] else 1, "", ""
        if cmd.startswith("command -v"):
            return 0, "/bin/bash\n/usr/bin/timeout\n", ""
        if "aud.focus" in cmd:
            return 0, "\n".join(self.lines), ""
        if "systemd-run" in cmd:
            assert "'{\"op\":\"RegisterStream\",\"stream\":\"e12\"}'" in cmd, cmd
            self.asked = "duck" if "MAY_DUCK" in cmd else "pause"
            if b["turn"]:
                self.lines.append("aud.focus rev=9 lease=2 stream=3 active GAIN reason=none corr=0")
            if self.on:
                self.now(self.level * b["duck"] if self.asked == "duck" else 0.0 if b["pauses"] else self.level)
            return 0, "", ""
        if cmd == f"systemctl stop {E12.UNIT}":
            if self.asked and self.on:
                self.now(self.level * b["back"] if self.asked == "duck" or b["resumes"] else 0.0)
            elif self.asked and self.byhand and not b["keeps" if self.asked == "pause" and self.during else "keeps_before"]:
                self.now(self.level)
            self.asked = None
            return 0, "", ""
        if "e12-mpd.py" in cmd and "python3" in cmd:
            if "status" in cmd:
                return 0, "state: " + ("stop" if b["stops"] else "play") + "\n", ""
            if "'play'" in cmd:
                return (0, "", "") if b["tone"] else (1, "", "ACK no such song")
            return 0, "", ""
        if cmd.startswith("systemctl is-active"):
            return 0, ("active" if any(E12.PLUGIN in f for f in self.files) else b["after"]) + "\n", ""
        if cmd.startswith("mkdir -p " + E12.PLUGIN):
            self.files.add(E12.PLUGIN)
        if cmd.startswith("rm -rf " + E12.PLUGIN):
            self.files.clear()
        return 0, "", ""

    def put(self, rec, local, remote, mode="0755"):
        return 0, "", ""

    def press(self, rec, x, y, hold=0.08):
        self.on = not self.on
        self.byhand, self.during = not self.on, self.asked is not None
        self.now(self.level if self.on and not self.asked else 0.0)
        return True

    def speaker_mark(self, rec=None):
        return self.clock.now

    def speaker_since(self, rec, mark, name):
        x, t = [], mark
        while t < self.clock.now - 1e-9:
            level = [v for at, v in self.log if at <= t + 1e-9][-1]
            x += [level * math.sin(2 * math.pi * 440 * i / RATE) for i in range(RATE // 20)] if level else []
            t += 0.05
        with wave.open(rec.path(name), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(b"".join(struct.pack("<h", int(v * 32767)) for v in x))
        return rec.path(name)


def run(**broken):
    clock = Clock()
    with tempfile.TemporaryDirectory() as d, mock.patch("time.sleep", clock.sleep), \
            mock.patch("time.monotonic", clock.monotonic), mock.patch.object(E12, "tone", lambda p: open(p, "w").close() or p), \
            mock.patch.object(radio, "ready", lambda ctx: []), mock.patch.object(base, "ensure", lambda ctx: (None, [])), \
            mock.patch.object(places, "where", lambda image, key: broken.pop("kept", (640, 200))):
        guest = Guest(clock, **{k: v for k, v in broken.items() if k != "kept"})
        ctx = cases.Context(target=guest, rec=Rec(d), artifacts={"ivx-audiod-client": "/tmp/x"}, boot=1, case_id="E12")
        return E12.run(ctx), guest


class E12Test(unittest.TestCase):
    def red(self, *words, **broken):
        out, guest = run(**broken)
        failed = [c["check"] for c in out.checks if not c["pass"]]
        self.assertEqual(out.status, cases.FAIL)
        self.assertEqual(len(failed), len(words), failed)
        for name, word in zip(failed, words):
            self.assertIn(word, name)
        self.assertEqual(guest.files, set())         # taken out again, whatever it found

    def test_pass_and_everything_is_taken_out(self):
        out, guest = run()
        self.assertEqual((out.status, guest.files), (cases.PASS, set()), out.reason)
        self.assertEqual(len(out.checks), 17)

    def test_a_double_duck_is_red(self):
        self.red("lowers the player once", duck=0.0625)

    def test_the_level_not_given_back(self):
        self.red("has its level back", back=0.9)

    def test_a_player_that_plays_on_or_is_only_muted(self):
        self.red("silent from", pauses=False)
        self.red("has stopped", stops=False)

    def test_not_resumed_though_nobody_paused_it(self):
        self.red("it goes on", resumes=False)

    def test_s04_an_unsolicited_resume(self):
        self.red("in the interruption", keeps=False)
        self.red("before navigation and call", keeps_before=False)

    def test_no_turn_given(self):
        self.red(*["the turn is given"] * 4, turn=False)

    def test_the_service_is_not_back(self):
        self.red("afterwards", after="failed")

    def test_no_tone(self):
        self.red("plays the tone", tone=False)

    def test_blocked_and_not_run(self):
        self.assertEqual(run(audiod=False)[0].status, cases.BLOCKED)
        self.assertEqual(run(net=False)[0].status, cases.NOT_RUN)
        self.assertEqual(run(kept=None)[0].status, cases.NOT_RUN)


if __name__ == "__main__":
    unittest.main()
