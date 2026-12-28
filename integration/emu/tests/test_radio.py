"""E10 and E11 without a VM: the target is a stand-in that answers the cases' own commands, plays a tone on its
"sound card" while its radio is on, and takes a press. Each check of the two cases is shown to fail when the thing
it names is broken. Also the rig's parts they stand on: the sound read from a WAV, the pointer's scale, the places."""
import json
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
import targets  # noqa: E402
from cases import e10_web_radio as E10  # noqa: E402
from cases import e11_agent_absent as E11  # noqa: E402
from cases import base, her_window, places, radio, sound  # noqa: E402

RATE = 8000


def samples(seconds, level=0.3):
    return [level * math.sin(2 * math.pi * 440 * i / RATE) for i in range(int(seconds * RATE))]


class Rec:
    def __init__(self, d):
        self.dir, self.notes = d, []

    def path(self, name):
        return os.path.join(self.dir, name)

    def note(self, where, text):
        self.notes.append(text)

    def write(self, name, data):
        with open(self.path(name), "w" if isinstance(data, str) else "wb") as f:
            f.write(data)
        return self.path(name)


class Guest:
    """A guest with the radio in it. What is broken in it is said by its fields."""
    kind = "vm"
    image = {"name": "an-image"}

    def __init__(self, clock, **broken):
        self.clock, self.on, self.presses, self.t_on = clock, False, [], None
        self.hers, self.tree = "481", True      # her process, and her file in the supervisor's tree
        self.ui_restarts, self.commands = 0, []
        self.b = dict(radio=True, home=True, mpd=True, net=True, plays=True, stops=True, noisy=False, focus=True,
                      comes_back=False, ui_falls=False, process=True, starts_again=True, pointer=True, home_picture=True,
                      delay=4.0, identity=True, supervisor=True, factory=True, known=True, no_file=False,
                      window_blind=False, window_stuck=False)
        self.b.update(broken)
        self.factory_steps, self.away = 0, False

    # the cases' commands
    def ssh(self, rec, cmd, timeout=60.0, stdin=None, binary_out=False):
        self.commands.append(cmd)
        b = self.b
        if cmd.startswith("ls -d ") and E11.TREE not in cmd:
            return 0, (cmd.split()[2] + "\n") if b["radio"] else "", ""
        if "grep '^ivx-system-ui:'" in cmd:
            shown = "ivx-system-ui: background on Virtual-1 (1280x400)\nivx-system-ui: home shown\n"
            return 0, shown if b["home"] else "", ""
        if cmd.startswith("pgrep -f") and "mpd(" in cmd:
            return 0, "640\n" if b["mpd"] else "", ""
        if cmd.startswith("pgrep -f") and E11.HERS not in cmd:
            return 0, "812\n" if b["process"] and b["supervisor"] else "", ""
        if cmd == "systemctl is-active " + base.SUPERVISOR:
            return (0, "active\n", "") if b["supervisor"] else (3, "inactive\n", "")
        if cmd.startswith("ls " + base.CERT):
            return 0, (base.CERT + "\n") if b["identity"] else "", ""
        if "grep -c '" + radio.KNOWN + "'" in cmd:
            return 0, "5\n" if b["known"] and b["supervisor"] else "0\n", ""
        if cmd.startswith("systemctl show -p ActiveState,MainPID,NRestarts"):
            return 0, f"ActiveState=active\nMainPID=596\nNRestarts={self.ui_restarts}\n", ""
        if cmd.startswith("command -v bash timeout"):
            return 0, "/bin/bash\n/usr/bin/timeout\n", ""
        if "/dev/tcp/" in cmd:
            return (0 if b["net"] else 1), "", ""
        if "grep '^aud.focus '" in cmd:
            n = len(self.presses) if b["focus"] else 0
            return 0, "".join(f"aud.focus rev={i + 1} lease={i + 1} stream=41 granted\n" for i in range(n)), ""
        if cmd.startswith("ls -d " + E11.TREE):
            return 0, E11.TREE + "\n" if self.tree else "", ""
        if cmd == f"pgrep -f '^/usr/bin/{E11.HERS}( |$)'":
            if b["comes_back"] and not self.tree:
                self.hers = "512"                       # something started her again
            return 0, self.hers + "\n" if self.hers else "", ""
        if cmd == f"mv {E11.TREE} {E11.AWAY} && {E11.READ}":
            self.away, self.tree, self.hers = True, False, ""
            if b["ui_falls"]:
                self.ui_restarts += 1
            return 0, "", ""
        if cmd == f"mv {E11.AWAY} {E11.TREE} && {E11.READ}":
            self.away, self.tree, self.hers = b["window_stuck"], True, "530" if b["starts_again"] else ""
            return 0, "", ""
        raise AssertionError("a command the stand-in does not know: " + cmd)

    def press(self, rec, x, y, hold=0.08):
        if not self.b["pointer"]:
            return None
        self.presses.append((x, y))
        if self.on and self.b["stops"]:
            self.on = False
        elif not self.on and self.b["plays"]:
            self.on, self.t_on = True, self.clock.now + self.b["delay"]
        return True

    def speaker_mark(self, rec=None):
        return self.clock.now

    def speaker_since(self, rec, mark, name):
        """The card's output since mark: a tone from the moment the radio gives sound, and nothing at all otherwise
        (QEMU writes only while the card plays)."""
        start = mark if self.b["noisy"] else (max(mark, self.t_on) if self.on else None)
        x = samples(self.clock.now - start) if start is not None and self.clock.now > start else []
        if not x and self.b["no_file"]:
            return None                 # QEMU has not begun its file: the card has played nothing since the boot
        with wave.open(rec.path(name), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(b"".join(struct.pack("<h", int(v * 32767)) for v in x))
        return rec.path(name)

    def screen(self, rec, name):
        data = bytearray(bytes((8, 12, 16)) * (1280 * 400))
        if self.b["home_picture"]:
            for y in range(12, 52):
                data[3 * (y * 1280 + 12):3 * (y * 1280 + 92)] = bytes((222, 121, 90)) * 80
        # her window: her mark, and her picture where the line "Her core is not there" would stand on its dark plate
        x0, y0, x1, y1 = her_window.LINE
        for y in range(25, 45):
            data[3 * (y * 1280 + 940):3 * (y * 1280 + 960)] = bytes((237, 182, 128)) * 20
        if not (self.away and not self.b["window_blind"]):
            for y in range(y0, y1):
                data[3 * (y * 1280 + x0):3 * (y * 1280 + x1)] = bytes((120, 118, 112)) * (x1 - x0)
        return rec.write(name + ".ppm", b"P6\n1280 400\n255\n" + bytes(data))


class Clock:
    def __init__(self):
        self.now = 100.0

    def sleep(self, s):
        self.now += s

    def monotonic(self):
        return self.now


def factory_step(ctx):
    """In place of base.provision (openssl and the emulator's library): the guest has its identity, and its
    supervisor starts unless that is what is broken."""
    g = ctx.target
    g.factory_steps += 1
    g.b["identity"], g.b["supervisor"] = True, g.b["factory"]
    return "ivx-emu-0123456789ab"


def run(case, kept=(640, 200), kind="vm", **broken):
    clock = Clock()
    with tempfile.TemporaryDirectory() as d, \
            mock.patch("time.sleep", clock.sleep), mock.patch("time.monotonic", clock.monotonic), \
            mock.patch.object(places, "where", lambda image, key: kept), \
            mock.patch.object(base, "provision", factory_step):
        guest = Guest(clock, **broken)
        guest.kind = kind
        out = case.run(cases.Context(target=guest, rec=Rec(d), artifacts={}, boot=1, case_id=case.ID))
    return out, guest


def failed(out):
    return [c["check"] for c in out.checks if not c["pass"]]


class Sound(unittest.TestCase):
    def test_heard(self):
        self.assertEqual(sound.heard([], RATE), {"seconds": 0.0, "sound": 0.0, "first": None, "gap": 0.0})
        self.assertIsNone(sound.heard([0.0] * RATE * 2, RATE)["first"])
        self.assertIsNone(sound.heard(samples(2, level=0.01), RATE)["first"])       # under the floor: not sound
        h = sound.heard([0.0] * RATE + samples(3) + [0.0] * RATE + samples(1), RATE)
        self.assertEqual((h["seconds"], h["first"], h["gap"]), (6.0, 1.0, 1.0))
        self.assertAlmostEqual(h["sound"], 4.0, delta=0.11)

    def test_said(self):
        self.assertIn("no recording", sound.said(None))
        self.assertIn("no sound in 2 s", sound.said(sound.heard([0.0] * RATE * 2, RATE)))


class Pointer(unittest.TestCase):
    def test_scale(self):
        at = lambda x, y: [e["data"]["value"] for e in targets.pointer_at(x, y, 1280, 400)]     # noqa: E731
        self.assertEqual(at(0, 0), [0, 0])
        self.assertEqual(at(1279, 399), [0x7fff, 0x7fff])
        self.assertEqual(at(640, 200), [round(640 * 0x7fff / 1279), round(200 * 0x7fff / 399)])
        self.assertEqual([e["data"]["axis"] for e in targets.pointer_at(1, 2, 1280, 400)], ["x", "y"])


class Places(unittest.TestCase):
    def test_where(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json") as f:
            json.dump({"_": "words", "any": {"a": [1, 2], "b": [3, 4]}, "img": {"a": [5, 6], "bad": [1, "2"]}}, f)
            f.flush()
            self.assertEqual(places.where("img", "a", f.name), (5, 6))        # the image's own first
            self.assertEqual(places.where("img", "b", f.name), (3, 4))
            self.assertEqual(places.where("other", "a", f.name), (1, 2))
            self.assertEqual(places.where(None, "a", f.name), (1, 2))
            self.assertIsNone(places.where("img", "c", f.name))
            self.assertIsNone(places.where("img", "bad", f.name))
        self.assertIsNone(places.where("img", "a", "/nonexistent/places.json"))

    def test_kept_file_reads(self):
        with open(places.FILE) as f:
            self.assertIn("any", json.load(f))

    def test_named_cases_are_not_in_the_default_queue(self):
        self.assertEqual([c for c in cases.NAMED if c in cases.ORDER], [])
        self.assertEqual([cases.load(c).ID for c in cases.NAMED], cases.NAMED)


class E10Test(unittest.TestCase):
    def test_pass(self):
        out, guest = run(E10)
        self.assertEqual((out.status, failed(out)), (cases.PASS, []), out.reason)
        self.assertEqual(guest.presses, [(640, 200), (640, 200)])
        self.assertEqual(len(out.checks), 11)

    def test_a_card_that_has_played_nothing_yet_is_quiet_not_unrecorded(self):
        out, guest = run(E10, no_file=True)
        self.assertEqual((out.status, failed(out)), (cases.PASS, []), out.reason)

    def test_blocked_without_the_radio(self):
        out, guest = run(E10, radio=False)
        self.assertEqual(out.status, cases.BLOCKED)
        self.assertIn("looked for", out.reason)
        self.assertEqual(guest.presses, [])

    def test_not_run_without_the_place(self):
        out, guest = run(E10, kept=None)
        self.assertEqual(out.status, cases.NOT_RUN)
        self.assertIn("places.json", out.reason)
        self.assertEqual(guest.presses, [])

    def test_not_run_without_a_pointer(self):
        out, _ = run(E10, pointer=False)
        self.assertEqual(out.status, cases.NOT_RUN)
        self.assertIn("no pointer", out.reason)

    def test_not_run_without_a_way_to_the_station(self):
        out, _ = run(E10, plays=False, net=False)
        self.assertEqual(out.status, cases.NOT_RUN)
        self.assertIn("no way to its station", out.reason)

    def test_fail_when_not_heard_though_the_station_is_reached(self):
        out, _ = run(E10, plays=False)
        self.assertEqual(out.status, cases.FAIL)
        self.assertEqual(failed(out), [f"the radio is heard within {radio.START} s of the press"])

    def test_fail_when_heard_too_late(self):
        out, _ = run(E10, delay=radio.START)
        self.assertEqual(out.status, cases.FAIL)

    def test_fail_when_it_plays_before_anybody_asks(self):
        out, _ = run(E10, noisy=True)
        self.assertIn("quiet before anybody asks", failed(out))

    def test_fail_when_it_does_not_stop(self):
        out, _ = run(E10, stops=False)
        self.assertEqual(failed(out), [f"the same button stops it: quiet from {radio.TAIL:g} s after the press"])

    def test_fail_without_a_turn(self):
        out, _ = run(E10, focus=False)
        self.assertEqual(failed(out), ["the audio service gave a turn after the press"])

    def test_fail_when_home_is_not_shown_or_the_player_is_gone(self):
        out, guest = run(E10, home=False)
        self.assertEqual((failed(out), guest.presses), (["Home is shown"], []))
        out, guest = run(E10, mpd=False)
        self.assertEqual((failed(out), guest.presses), (["its player (mpd) runs"], []))
        out, guest = run(E10, process=False)
        self.assertEqual((failed(out), guest.presses), (["the radio's process runs"], []))


class FactoryStep(unittest.TestCase):
    """The image carries no device identity, and without one Theia's supervisor never starts and no plugin's
    process runs: the rig's own guest gets one, nobody else's target does."""

    def test_the_rigs_guest_gets_its_identity_once(self):
        out, guest = run(E10, identity=False, supervisor=False)
        self.assertEqual((out.status, failed(out)), (cases.PASS, []), out.reason)
        self.assertEqual(guest.factory_steps, 1)
        self.assertIn("after the factory step", " ".join(c["check"] for c in out.checks))

    def test_a_guest_that_has_it_is_left_as_found(self):
        out, guest = run(E10)
        self.assertEqual((out.status, guest.factory_steps), (cases.PASS, 0))

    def test_fail_when_the_supervisor_does_not_start_with_its_identity(self):
        out, guest = run(E10, identity=False, supervisor=False, factory=False)
        self.assertEqual(out.status, cases.FAIL)
        self.assertIn("Theia's supervisor runs after the factory step (an identity of this run's own CA)", failed(out))
        self.assertEqual(guest.presses, [])

    def test_fail_when_it_has_its_identity_and_the_supervisor_is_down(self):
        out, guest = run(E10, supervisor=False)
        self.assertEqual((out.status, failed(out), guest.factory_steps), (cases.FAIL, ["Theia's supervisor runs"], 0))

    def test_a_board_without_identity_is_not_given_one(self):
        out, guest = run(E11, kind="board", identity=False, supervisor=False)
        self.assertEqual((out.status, guest.factory_steps), (cases.BLOCKED, 0))
        self.assertIn("only to its own VM", out.reason)
        self.assertEqual([c for c in guest.commands if c.startswith(f"mv {E11.TREE} ")], [])

    def test_fail_when_ivi_core_does_not_know_the_plugin(self):
        out, guest = run(E10, known=False)
        self.assertEqual((out.status, failed(out)), (cases.FAIL, ["IVI Core knows a plugin's process"]))
        self.assertEqual(guest.presses, [])


class PressRests(unittest.TestCase):
    """A press 50 ms after the first motion of a pointer that never moved is lost in the guest: the pointer is put
    there, rests (longer the first time of a boot), and only then presses."""

    def test_the_pointer_rests_before_it_presses(self):
        sent, slept = [], []

        class Q:
            def command(self, name, events):
                sent.append(events[0]["type"] + (":down" if events[0]["data"].get("down") else ""))

        t = targets.VmTarget.__new__(targets.VmTarget)
        t.vm = mock.Mock()
        t.vm.cfg.display_size = (1280, 400)
        t.vm._q.return_value = Q()
        rec = mock.Mock()
        with mock.patch("time.sleep", slept.append):
            t.press(rec, 346, 159)
            t.press(rec, 346, 159)
        self.assertEqual(sent, ["abs", "btn:down", "btn"] * 2)
        self.assertEqual(slept, [targets.VmTarget.FIRST_REST, 0.08, targets.VmTarget.RESTS, 0.08])
        self.assertGreaterEqual(targets.VmTarget.FIRST_REST, 1.0)
        with self.assertRaises(ValueError):
            t.press(rec, 1280, 10)


class E11Test(unittest.TestCase):
    def test_pass_and_she_is_back(self):
        out, guest = run(E11)
        self.assertEqual((out.status, failed(out)), (cases.PASS, []), out.reason)
        self.assertTrue(guest.hers and guest.tree)
        stop = [i for i, c in enumerate(guest.commands) if c.startswith(f"mv {E11.TREE} ")]
        start = [i for i, c in enumerate(guest.commands) if c.startswith(f"mv {E11.AWAY} ")]
        self.assertTrue(len(stop) == 1 and len(start) == 1 and stop[0] < start[0])
        self.assertEqual(len(guest.presses), 2)

    def test_fail_when_something_starts_her_again(self):
        out, _ = run(E11, comes_back=True)
        self.assertEqual(out.status, cases.FAIL)
        self.assertIn(f"she stays stopped for {E11.STAYS} s", failed(out))

    def test_fail_when_the_system_ui_falls_with_her(self):
        out, _ = run(E11, ui_falls=True)
        self.assertIn("the System UI kept its process when she left", failed(out))

    def test_fail_when_her_window_shows_her_though_her_core_is_stopped(self):
        out, guest = run(E11, window_blind=True)
        self.assertEqual((out.status, failed(out)), (cases.FAIL, ["her window says her core is not there"]))

    def test_fail_when_her_window_does_not_find_her_again(self):
        out, guest = run(E11, window_stuck=True)
        self.assertEqual((out.status, failed(out)), (cases.FAIL, [f"her window has her again within {E11.FOUND} s"]))
        self.assertTrue(guest.hers and guest.tree)

    def test_fail_when_home_is_not_the_picture(self):
        out, _ = run(E11, home_picture=False)
        self.assertEqual(failed(out), ["the picture is Home"])

    def test_fail_when_the_radio_is_not_heard_without_her(self):
        out, guest = run(E11, plays=False)
        self.assertEqual(out.status, cases.FAIL)
        self.assertTrue(guest.hers and guest.tree)          # started again all the same

    def test_fail_when_she_does_not_come_back(self):
        out, _ = run(E11, starts_again=False)
        self.assertEqual(failed(out), [f"started again, she runs within {E11.BACK} s (the target as it was found)"])

    def test_not_run_keeps_her_started_again(self):
        out, guest = run(E11, kept=None)
        self.assertEqual(out.status, cases.NOT_RUN)
        self.assertTrue(guest.hers and guest.tree)

    def test_fail_when_she_runs_outside_the_supervisors_tree(self):
        with mock.patch.object(Guest, "__init__", (lambda f: lambda g, *a, **k: (f(g, *a, **k), setattr(g, "tree", False))[0])(Guest.__init__)):
            out, guest = run(E11)
        self.assertEqual((out.status, failed(out)), (cases.FAIL, ["she runs as a child of the supervisor"]))
        self.assertTrue(guest.hers)

    def test_an_image_without_her(self):
        clock = Clock()
        with tempfile.TemporaryDirectory() as d, \
                mock.patch("time.sleep", clock.sleep), mock.patch("time.monotonic", clock.monotonic), \
                mock.patch.object(places, "where", lambda image, key: (640, 200)):
            guest = Guest(clock)
            guest.hers, guest.tree = "", False
            out = E11.run(cases.Context(target=guest, rec=Rec(d), artifacts={}, boot=1, case_id="E11"))
        self.assertEqual((out.status, failed(out)), (cases.PASS, []), out.reason)
        self.assertFalse([c for c in guest.commands if c.startswith("mv ")])


if __name__ == "__main__":
    unittest.main()
