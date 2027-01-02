"""wav.py on synthetic sound cards, no VM: step 4's run as QEMU recorded it (s-7f499522: 440 Hz reference 0.3129,
x0.5, ducked x0.125 with the 880 Hz prompt, restored x0.5; the card's sound some 70 ms after the tool's unmute; a
150 ms dip while the tool's pw-dump runs), and the CONTROLs that must fail: not ducked, ducked x0.25, the phases 0.5 s
off the events, a missing event.

    python3 -m unittest discover -s integration/emu/tests
"""
import math
import os
import shutil
import struct
import sys
import tempfile
import unittest
import wave

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import wav  # noqa: E402

RATE = 44100
EVENTS = """\
    0.012 aud.command req=1 node=178 StreamMute=1.0000
    0.012 streams radio=178 navigation=180
    0.017 graph.change node=178 StreamMute=0.0000
    0.017 radio lease active
    1.018 radio client: own channelVolumes 0.5
    2.037 dump before
    2.037 aud.command req=4 node=178 StreamGain=0.2500
    2.047 prompt lease active
    3.070 dump during
    3.070 prompt released
    3.075 graph.change node=178 StreamGain=1.0000
    4.090 dump after
"""
REF = 0.3129


def synth(path, duck=0.125, own=0.5, restored=0.5, shift=0.0, latency=0.07, lead=0.012, dip=True, prompt=0.3126):
    """A stereo 16-bit WAV of the tool's run as the card played it: silence from the card's start (the tool's time
    LEAD) until the radio's unmute plus LATENCY, then the phases at the event times (each later than the events by
    SHIFT, the radio's start aside), the prompt while ducked, and a 150 ms dip in the own phase (the pw-dump)."""
    t0 = 0.017 + latency - lead                    # the radio's first sound in WAV time
    off = t0 - 0.017                               # WAV = tool + off
    edges = [0.017, 1.018 + shift, 2.047 + shift, 3.070 + shift, 4.090 + shift]
    levels = [(REF, 0.0), (REF * own, 0.0), (REF * duck, prompt), (REF * restored, 0.0)]
    n = int((edges[-1] + off + 0.2) * RATE)
    frames = bytearray()
    for i in range(n):
        t = i / RATE
        a = q = 0.0
        for k in range(4):
            if edges[k] + off <= t < edges[k + 1] + off:
                a, q = levels[k]
        if dip and 1.62 + off <= t < 1.77 + off:   # the guest busy with pw-dump
            a *= 0.3
        v = a * math.sin(2 * math.pi * 440 * t) + q * math.sin(2 * math.pi * 880 * t)
        s = max(-32768, min(32767, int(round(v * 32767))))
        frames += struct.pack("<hh", s, s)
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(bytes(frames))
    return path


def failed(res):
    return [c["check"] for c in res["checks"] if not c["pass"]]


class Duck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="wav-test-")

    @classmethod
    def tearDownClass(cls):             # its sounds go with it: 119 folders (710 MB) were left in /tmp by 2 January 2027
        shutil.rmtree(cls.dir, ignore_errors=True)

    def wav(self, name, **kw):
        return synth(os.path.join(self.dir, name + ".wav"), **kw)

    def test_step4_run_passes_with_its_ratios(self):
        res = wav.analyse(self.wav("good"), EVENTS)
        self.assertEqual(failed(res), [], res["checks"])
        self.assertAlmostEqual(res["ratios"]["ducked"], 0.125, delta=0.002)
        self.assertAlmostEqual(res["ratios"]["own"], 0.5, delta=0.002)
        self.assertAlmostEqual(res["ratios"]["restored"], 0.5, delta=0.002)
        self.assertAlmostEqual(res["phases"]["reference"]["radio"], REF, delta=0.002)
        self.assertAlmostEqual(res["offset"], 0.058, delta=0.006)   # 70 ms latency less the card's 12 ms start
        self.assertTrue(res["rows"])

    def test_control_not_ducked_fails(self):
        res = wav.analyse(self.wav("flat", duck=0.5), EVENTS)
        self.assertIn("ducked: x0.125 of the reference", failed(res))

    def test_control_ducked_x025_fails(self):
        res = wav.analyse(self.wav("quarter", duck=0.25), EVENTS)
        self.assertEqual(failed(res), ["ducked: x0.125 of the reference"])
        self.assertAlmostEqual(res["ratios"]["ducked"], 0.25, delta=0.002)

    def test_control_phases_half_a_second_off_the_events_fail(self):
        res = wav.analyse(self.wav("late", shift=0.5), EVENTS)
        self.assertIn("the alignment holds on the prompt's edges", failed(res))
        self.assertEqual(res["ratios"], {}, "no ratio is believed without the alignment")

    def test_control_a_wav_with_no_prompt_fails(self):
        res = wav.analyse(self.wav("noprompt", prompt=0.0), EVENTS)
        self.assertIn("the alignment holds on the prompt's edges", failed(res))

    def test_control_a_missing_event_fails(self):
        res = wav.analyse(self.wav("good2"), EVENTS.replace("prompt released", "prompt gone"))
        self.assertEqual(failed(res), ["phases from the tool's events"])

    def test_the_dip_does_not_move_the_median(self):
        a = wav.analyse(self.wav("dip"), EVENTS)["ratios"]["own"]
        b = wav.analyse(self.wav("nodip", dip=False), EVENTS)["ratios"]["own"]
        self.assertAlmostEqual(a, b, delta=0.002)

    def test_goertzel_is_exact_on_whole_cycles(self):
        x = [0.25 * math.sin(2 * math.pi * 440 * i / RATE) for i in range(2205)]
        self.assertAlmostEqual(wav.tone(x, RATE, 0, 2205, 440), 0.25, places=4)
        self.assertLess(wav.tone(x, RATE, 0, 2205, 880), 1e-4)


class LeavesNothing(unittest.TestCase):
    def test_its_folder_goes_with_it(self):
        Duck.setUpClass()
        made = Duck.dir
        synth(os.path.join(made, "one.wav"), **{})
        self.assertTrue(os.path.isfile(os.path.join(made, "one.wav")))
        Duck.tearDownClass()
        self.assertFalse(os.path.exists(made), "test_wav left its folder behind")


if __name__ == "__main__":
    unittest.main()
