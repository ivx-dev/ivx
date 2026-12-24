"""E05 System UI start: the ivx-hmi System UI starts under agl-compositor as its one shell client and shows Home (UI-P06).

BLOCKED while the image holds no System UI, from a checked absence. "Active" is not enough: the unit is active while
the screen is still black. The compositor's word (the client was accepted and drew its first frame) comes from the
System UI's own lines ("background on OUTPUT (WxH)", then "home shown"; ivx-hmi system-ui/AglShell.cpp), and Home itself from the picture."""
import re
import struct
import time
import zlib

from cases import Outcome, check
from cases.absence import look

ID, TITLE = "E05", "System UI starts under agl-compositor and shows Home (UI-P06)"
TARGETS = {"vm", "board"}
NEEDS = []
SOUND, SCREEN = False, True

UNIT, AUDIO = "ivx-system-ui.service", "ivx-audiod.service"
# The image has no wayland-info: the screenshot tool's own trace lists what the compositor offers.
OFFERED = ("cd /tmp && XDG_RUNTIME_DIR=/run/user/1001 WAYLAND_DISPLAY=wayland-0 WAYLAND_DEBUG=client "
           "agl-screenshooter -a 2>&1 | grep -oE 'global\\([0-9]+, \"agl_[a-z_]+\", [0-9]+\\)'; rm -f agl-screenshot-*.png")
OTHER_SHELLS = ["homescreen.service", "ivx-shell.service"]
READY = 30                  # seconds from the case's start to the first frame
STAY = 5                    # seconds it must then keep its process
ACCENT, NEAR = (0xD9, 0x77, 0x57), 24       # Theme.qml's accent (Nina Live's); the emulator's display keeps 5 to 6 bits a colour
# On the 1280x400 surface. Home is the selected launcher entry, so it alone has the accent.
HOME, NEXT_ENTRY, EMPTY = [(20, 32), (85, 32), (52, 14)], (135, 20), (5, 5)


def read_picture(path):
    """(width, height, pixel(x, y)) of the target's picture: the compositor's 8-bit RGB(A) PNG, or QEMU's PPM."""
    with open(path, "rb") as f:
        data = f.read()
    ppm = re.match(rb"P6\s+(\d+)\s+(\d+)\s+255\s", data)
    if ppm:
        w, h, n, rows = int(ppm[1]), int(ppm[2]), 3, data[ppm.end():]
    else:
        w, h, n, rows = unpack_png(data)
    return w, h, lambda x, y: tuple(rows[n * (y * w + x):n * (y * w + x) + 3])


def unpack_png(data):
    """(width, height, bytes a pixel, the rows). The standard library has no PNG reader."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("neither a PNG nor a P6 picture")
    w, h, depth, colour, _, _, interlaced = struct.unpack(">IIBBBBB", data[16:29])
    if depth != 8 or colour not in (2, 6) or interlaced:
        raise ValueError(f"PNG with depth {depth}, colour type {colour}, interlace {interlaced}: not read here")
    n, at, packed = 3 if colour == 2 else 4, 8, b""
    while at < len(data):
        size, kind = struct.unpack(">I4s", data[at:at + 8])
        if kind == b"IDAT":
            packed += data[at + 8:at + 8 + size]
        at += size + 12
    raw, line, rows, up = zlib.decompress(packed), n * w, bytearray(), bytes(n * w)
    for y in range(h):
        how, row = raw[y * (line + 1)], bytearray(raw[y * (line + 1) + 1:(y + 1) * (line + 1)])
        for i in range(line) if how else ():
            a, b, c = (row[i - n], up[i], up[i - n]) if i >= n else (0, up[i], 0)
            if how == 4:
                near = a + b - c
                a = min((abs(near - a), 0, a), (abs(near - b), 1, b), (abs(near - c), 2, c))[2]
            row[i] = (row[i] + (0, a, b, (a + b) // 2, a)[how]) & 255
        rows += row
        up = row
    return w, h, n, bytes(rows)


def shows_home(w, h, pixel):
    """[] when the picture is Home, else what is wrong with it."""
    if (w, h) != (1280, 400):
        return [f"the picture is {w}x{h}, not 1280x400"]
    def accent(p):
        return all(abs(a - b) <= NEAR for a, b in zip(pixel(*p), ACCENT))
    wrong = [f"{p} is {pixel(*p)}, not the accent" for p in HOME if not accent(p)]
    return wrong + [f"{p} has the accent too" for p in (NEXT_ENTRY, EMPTY) if accent(p)]


def run(ctx):
    ssh = lambda cmd: ctx.target.ssh(ctx.rec, cmd, timeout=20)[1].strip()       # noqa: E731
    seen = look(ctx, binaries=["ivx-system-ui"], unit_patterns=["*system-ui*.service"], paths=[])
    detail = f"looked for {', '.join(seen['looked_for'])}"
    if not seen["found"]:
        return Outcome.of([check("System UI in image", False, "none: " + detail)],
                          blocked=f"ivx-hmi System UI not in the image ({detail})")
    own = f"journalctl -b --no-pager -o cat _SYSTEMD_INVOCATION_ID=$(systemctl show -p InvocationID --value {UNIT})"
    state = lambda: ssh(f"systemctl show -p ActiveState,MainPID,NRestarts {UNIT}")             # noqa: E731
    end, lines = time.monotonic() + READY, ""
    while "home shown" not in lines and time.monotonic() < end:
        time.sleep(1)
        lines = ssh(f"{own} | grep '^ivx-system-ui:'")
    before = state()
    time.sleep(STAY)
    after = state()
    checks = [check("the unit runs and was not restarted", before == after and "ActiveState=active" in after
                    and "NRestarts=0" in after, " ".join(after.split()))]
    placed = re.search(r"background on (\S+) \((\d+x\d+)\)", lines)
    checks.append(check("accepted by the compositor, first frame drawn", placed and placed[2] == "1280x400"
                        and "home shown" in lines,
                        "; ".join(lines.splitlines()) or f"no line of its own within {READY} s"))
    others = ssh("systemctl is-active " + " ".join(OTHER_SHELLS)).split()
    checks.append(check("no other shell client", "active" not in others,
                        ", ".join(f"{n} {s}" for n, s in zip(OTHER_SHELLS, others))))
    audio = ssh(f"journalctl -b --no-pager -o cat -u {AUDIO} | grep -E '^(aud.start|port.client)'").splitlines()
    alive = ssh(f"systemctl is-active {AUDIO}")
    checks.append(check("the audio service runs on PipeWire and knows the System UI",
                        alive == "active" and any("backend=pipewire" in x for x in audio)
                        and any(x.startswith("port.client system-ui ") for x in audio),
                        "; ".join([f"{AUDIO} {alive}"] + audio)))
    offered = ssh(OFFERED)
    version = re.search(r'"agl_shell", (\d+)', offered)
    checks.append(check("agl_shell offered at version 3 or later", version and int(version[1]) >= 3,
                        " ".join(offered.split("\n")) or "no agl_ protocol listed"))
    ctx.rec.write("target-compositor.log",
                  ssh("journalctl -b --no-pager -t agl-compositor") + "\n" + offered + "\n")
    ctx.rec.write("target-system-ui.log", ssh(f"journalctl -b --no-pager -u {UNIT} -u {AUDIO}") + "\n")
    picture = ctx.target.screen(ctx.rec, "home")
    if picture:
        wrong = shows_home(*read_picture(picture))
        checks.append(check("the picture is Home", not wrong, "; ".join(wrong) or "Home is the selected entry"))
    elif ctx.target.kind == "vm":
        checks.append(check("the picture is Home", False, "no picture of the guest's display"))
    return Outcome.of(checks)
