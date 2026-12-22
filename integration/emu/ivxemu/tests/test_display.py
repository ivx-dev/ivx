"""The console display, one geometry end to end (IVX_DISPLAY_* in the image; on the car the
DSI panel's device-tree node gives the same numbers):

  panel / virtio-gpu  ->  kernel mode (video=)  ->  compositor output (weston.ini mode)
  ->  shell layout (usable area)  ->  what is on the screen (the shell's background, pixels)

Any link drifting from the others is what made the emulator jump to AGL's portrait demo
layout (1920x1080 rotate-90, 216 px panels)."""
import re
import struct

import pytest

from ivxemu.client import _wait

from ivxemu.vm import VmConfig

_C = VmConfig()
(W, H), HZ, OUTPUT = _C.display_size, _C.display_hz, _C.display_output


def log(emu, unit, pattern):
    """The last line of this boot matching pattern, from a unit (or a syslog tag: "-t name")."""
    sel = unit if unit.startswith("-t ") else f"-u {unit}"
    return emu.exec(f"journalctl -b {sel} --no-pager -o cat | grep -E '{pattern}' | tail -1").stdout.strip()


def test_kernel_mode(emu):
    assert f"video={OUTPUT}:{W}x{H}@{HZ}" in emu.exec("cat /proc/cmdline").stdout


def test_compositor_config(emu):
    ini = emu.exec("cat /etc/xdg/weston/weston.ini").stdout
    outputs = re.findall(r"\[output\]\n((?:[^\[\n].*\n?)*)", ini)
    ours = [o for o in outputs if f"name={OUTPUT}" in o]
    assert len(ours) == 1, ini
    assert f"mode={W}x{H}@{HZ}" in ours[0] and "transform=normal" in ours[0], ours[0]


def test_compositor_mode(emu):
    line = log(emu, "-t agl-compositor", ", current,")
    assert line.startswith(f"{W}x{H}@{HZ}.0"), line


def test_shell_layout(emu):
    assert emu.exec("systemctl is-active ivx-shell").stdout.strip() == "active"
    assert emu.exec("systemctl is-active homescreen").stdout.strip() != "active"
    assert log(emu, "-t agl-compositor", "Usable area").endswith(f"Usable area: {W}x{H}+0,0")
    assert log(emu, "ivx-shell", "background on").endswith(f"background on {OUTPUT} ({W}x{H})")


def test_screen(emu):
    import io

    from PIL import Image
    w, h, png = emu.screenshot()
    assert (w, h) == (W, H)
    im = Image.open(io.BytesIO(png)).convert("RGB")
    assert im.size == (W, H)
    # the shell's background (#101418, dithered) reaches every edge: no client-side frame
    # (a light title bar), no panel strip
    near_bg = lambda p: all(abs(c - r) <= 12 for c, r in zip(p, (16, 20, 24)))
    edges = [(x, y) for x in range(0, W, 8) for y in (0, 1, H - 2, H - 1)] + \
            [(x, y) for y in range(0, H, 8) for x in (0, 1, W - 2, W - 1)]
    off = [(xy, im.getpixel(xy)) for xy in edges if not near_bg(im.getpixel(xy))]
    assert not off, off[:5]
