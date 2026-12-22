"""The Godwit dials as the head unit sees them: USB enumeration, knob input through hidraw,
the head unit's face reaching the dial, and unplug/replug (the protocol's reconnect case)."""
import threading
import time

import pytest

from ivxemu.client import _wait

HID = "python3 /root/ivxemu/godwit_hid.py"


def lsusb(emu):
    return emu.exec("lsusb").stdout


@pytest.mark.parametrize("side", ["Left", "Right"])
def test_dial_enumerates(emu, side):
    _wait(lambda: f"303a:4005 TrailCurrent Godwit Dial {side}" in lsusb(emu), 15, 0.5, f"dial {side} in lsusb")


def test_knob_input_reaches_the_guest(emu):
    out = {}
    t = threading.Thread(target=lambda: out.update(r=emu.exec(f"{HID} read Left 4", timeout=15)))
    t.start()
    time.sleep(1.5)                       # the reader is up (ssh + python start)
    emu.left.turn(3)
    emu.left.turn(-2)
    emu.left.click()
    t.join()
    lines = out["r"].stdout.split()
    assert lines[0] == "ready", out["r"]
    # report 0x01: kind 3 turn (signed detents), 1 switch down, 2 switch up
    # (0x02 icon requests may interleave: the dial asks for icons it lacks)
    events = [l for l in lines[1:] if l.startswith("01")]
    assert events == ["010303", "0103fe", "010100", "010200"], lines


def test_head_unit_face_reaches_the_dial(emu):
    r = emu.exec(f"{HID} write Left Temp 21.5 C cabin x", timeout=15)
    assert "written" in r.stdout, r
    st = emu.left.state()
    assert (st.label, st.value, st.unit, st.sub) == ("Temp", "21.5", "C", "cabin")
    assert [(c.r, c.g, c.b) for c in st.ring][:3] == [(255, 0, 0), (0, 255, 0), (0, 0, 255)]
    # without the head unit's heartbeat the dial drops to standby after 1.5 s
    emu.left.wait(lambda s: s.standby, timeout=5, what="standby after the heartbeat stops")


def test_unplug_and_replug(emu):
    emu.right.unplug()
    _wait(lambda: "Godwit Dial Right" not in lsusb(emu), 10, 0.5, "the right dial gone from the guest")
    emu.right.plug()
    _wait(lambda: "Godwit Dial Right" in lsusb(emu), 15, 0.5, "the right dial back in the guest")
    assert emu.right.state().label == ""   # a replugged dial has forgotten its face
