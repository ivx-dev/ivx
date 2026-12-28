"""E06 without a VM, and the reading of Nina's window off a picture: each check of the case is shown to fail when
the thing it names is broken."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cases  # noqa: E402
from cases import e06_nina_window as E06  # noqa: E402
from cases import her_window  # noqa: E402


def picture(drawn=True, absent=False, w=1280, h=400):
    """The display as a PPM: her mark when her window is drawn, and at the line's place its dark plate (her core is
    not there) or her picture."""
    data = bytearray(bytes((20, 16, 14)) * (w * h))
    if drawn and (w, h) == (1280, 400):
        for y in range(25, 45):
            data[3 * (y * w + 940):3 * (y * w + 960)] = bytes((109, 103, 98)) * 20      # asleep: still her mark
        x0, y0, x1, y1 = her_window.LINE
        for y in range(y0, y1):
            if absent:                  # white letters on the plate: a fifth of it is not dark
                data[3 * (y * w + x0):3 * (y * w + x0 + 30)] = bytes((240, 240, 240)) * 30
            else:
                data[3 * (y * w + x0):3 * (y * w + x1)] = bytes((120, 118, 112)) * (x1 - x0)
    return b"P6\n%d %d\n255\n" % (w, h) + bytes(data)


class Rec:
    def __init__(self, d):
        self.dir, self.n = d, 0

    def write(self, name, data):
        path = os.path.join(self.dir, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def note(self, where, text):
        pass


class Guest:
    kind = "vm"

    def __init__(self, clock, **broken):
        self.clock, self.pictures = clock, 0
        self.b = dict(image=True, unit=True, restarts=False, agent=True, started=True, activated=True, process=True,
                      drawn_after=0.0, absent=False, screen=True, size=(1280, 400), restarted_before=False, user="nina")
        self.b.update(broken)
        self.t0 = clock.now

    def ssh(self, rec, cmd, timeout=60.0, stdin=None, binary_out=False):
        b = self.b
        if cmd.startswith("command -v "):
            return 0, ("/usr/bin/" + cmd.split()[2] + "\n") if b["image"] else "", ""
        if "/restarting all of sup=nina$/" in cmd:
            return 0, f"{int(b['agent']) + b['restarted_before']}\n", ""
        if cmd.startswith("systemctl list-unit"):
            return 0, "", ""
        if cmd.startswith("ls -d "):
            return 0, "", ""
        if "pgrep -f '^/usr/bin/nina-car-core( |$)'" in cmd:
            n = 1 if b["restarts"] and self.clock.now > self.t0 + 2 else 0
            return 0, f"{481 + 100 * n} {b['user']}\n" if b["unit"] else "", ""
        if "grep '^ivx-system-ui: ivx-nina '" in cmd:
            return 0, "ivx-system-ui: ivx-nina started\n" if b["started"] else "", ""
        if "grep -F '[#nina_agent] up'" in cmd:
            return 0, "[INFO ] [#nina_agent] up tipc=0xD0495305:0\n" if b["agent"] else "", ""
        if "Activation completed for app_id ivx-nina," in cmd:
            done = "[23:26:45.014] Activation completed for app_id ivx-nina, role POPUP, output Virtual-1\n"
            return 0, done if b["activated"] else "", ""
        if cmd.startswith("pgrep -f '^(/usr/bin/)?nina-car( |$)'"):
            return 0, "1024\n" if b["process"] else "", ""
        raise AssertionError("a command the stand-in does not know: " + cmd)

    def screen(self, rec, name):
        if not self.b["screen"]:
            return None
        self.pictures += 1
        drawn = self.clock.now - self.t0 >= self.b["drawn_after"]
        return rec.write(name + ".ppm", picture(drawn, self.b["absent"], *self.b["size"]))


class Clock:
    def __init__(self):
        self.now = 100.0

    def sleep(self, s):
        self.now += s

    def monotonic(self):
        return self.now


def run(kind="vm", **broken):
    clock = Clock()
    with tempfile.TemporaryDirectory() as d, \
            mock.patch("time.sleep", clock.sleep), mock.patch("time.monotonic", clock.monotonic):
        guest = Guest(clock, **broken)
        guest.kind = kind
        out = E06.run(cases.Context(target=guest, rec=Rec(d), artifacts={}, boot=1, case_id="E06"))
    return out, guest


def failed(out):
    return [c["check"] for c in out.checks if not c["pass"]]


class Reading(unittest.TestCase):
    def read(self, **how):
        with tempfile.NamedTemporaryFile(suffix=".ppm") as f:
            f.write(picture(**how))
            f.flush()
            return her_window.read(f.name)

    def test_her_window_with_her(self):
        r = self.read()
        self.assertEqual((r["drawn"], r["there"], r["absent"]), (True, True, False), r["said"])

    def test_her_window_without_her_core(self):
        r = self.read(absent=True)
        self.assertEqual((r["drawn"], r["there"], r["absent"]), (True, False, True), r["said"])
        self.assertIn("% dark", r["said"])

    def test_a_window_not_drawn_is_neither(self):
        r = self.read(drawn=False)
        self.assertEqual((r["drawn"], r["there"], r["absent"]), (False, False, False), r["said"])

    def test_another_display_is_not_read(self):
        r = self.read(w=800, h=480)
        self.assertEqual((r["drawn"], r["there"]), (False, False))
        self.assertIn("800x480", r["said"])


class E06Test(unittest.TestCase):
    def test_pass(self):
        out, guest = run()
        self.assertEqual((out.status, failed(out)), (cases.PASS, []), out.reason)
        self.assertEqual(len(out.checks), 9)

    def test_blocked_without_her_in_the_image(self):
        out, guest = run(image=False)
        self.assertEqual(out.status, cases.BLOCKED)
        self.assertIn("looked for", out.reason)

    def test_fail_without_her_core(self):
        out, guest = run(unit=False)
        self.assertEqual((out.status, failed(out)), (cases.FAIL, ["her core runs as nina and keeps its process"]))

    def test_fail_when_her_core_is_another_users(self):
        out, guest = run(user="theia")
        self.assertEqual((out.status, failed(out)), (cases.FAIL, ["her core runs as nina and keeps its process"]))

    def test_fail_when_her_core_is_restarted(self):
        out, guest = run(restarts=True)
        self.assertEqual((out.status, failed(out)), (cases.FAIL, ["her core runs as nina and keeps its process"]))

    def test_fail_when_her_core_was_restarted_before_the_case_looked(self):
        out, guest = run(restarted_before=True)
        self.assertEqual((out.status, failed(out)), (cases.FAIL, ["her core was not started again"]))

    def test_fail_when_her_agent_is_not_up(self):
        out, guest = run(agent=False)
        self.assertEqual((out.status, failed(out)), (cases.FAIL, ["her agent's node is up"]))

    def test_fail_when_the_system_ui_did_not_start_her_window(self):
        out, guest = run(started=False)
        self.assertEqual((out.status, failed(out)), (cases.FAIL, ["the System UI started her window"]))

    def test_fail_when_the_compositor_did_not_activate_it(self):
        out, guest = run(activated=False)
        self.assertEqual((out.status, failed(out)), (cases.FAIL, ["the compositor activated her window"]))

    def test_fail_without_its_process(self):
        out, guest = run(process=False)
        self.assertEqual((out.status, failed(out)), (cases.FAIL, ["her window's process runs"]))

    def test_her_window_is_waited_for(self):
        out, guest = run(drawn_after=E06.STAY + 8.0)
        self.assertEqual((out.status, failed(out)), (cases.PASS, []), out.reason)
        self.assertGreater(guest.pictures, 1)

    def test_fail_when_her_window_is_never_drawn(self):
        out, guest = run(drawn_after=1e9)
        self.assertEqual(out.status, cases.FAIL)
        self.assertEqual(failed(out), [f"her window is drawn within {E06.DRAWN} s",
                                       "it does not say her core is not there"])

    def test_fail_when_it_says_her_core_is_not_there(self):
        out, guest = run(absent=True)
        self.assertEqual((out.status, failed(out)), (cases.FAIL, ["it does not say her core is not there"]))

    def test_a_vm_without_a_picture_fails(self):
        out, guest = run(screen=False)
        self.assertEqual((out.status, failed(out)), (cases.FAIL, [f"her window is drawn within {E06.DRAWN} s"]))

    def test_a_board_is_judged_without_a_picture(self):
        out, guest = run(kind="board", screen=False)
        self.assertEqual((out.status, len(out.checks)), (cases.PASS, 7), out.reason)


if __name__ == "__main__":
    unittest.main()
