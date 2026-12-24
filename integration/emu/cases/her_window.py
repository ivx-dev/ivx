"""What Nina's window shows, read off the picture of the 1280x400 display: whether it is drawn, and whether it says
"Her core is not there" (ivx-hmi nina-qt's line across her picture when her core does not answer). Measured on the
rig's own pictures of agl-ivi-demo-qt-ivx-emu-20261224210027, three boots each:

    her window, her core there        the line's place 19 to 21 % dark     her mark (237, 182, 128), asleep (109, 103, 98)
    her window, her core stopped      77 to 78 % dark                      her mark as it was
    her window not drawn yet          97 % dark                            her mark's place (20, 16, 14)

The places are the image's layout, as E05's are for Home; a layout that moves them shows here as a failed check that
gives the numbers it read."""
from cases.e05_system_ui import read_picture

MARK = (950, 35)                    # the round mark beside her name
LINE = (1012, 190, 1178, 211)       # where "Her core is not there" stands, on its dark plate
DARK, LIT = 48, 80                  # a channel under DARK is the plate's; her mark has one over LIT
ABSENT, THERE = 0.60, 0.40          # of the line's place dark: over ABSENT it is the plate, under THERE her picture


def read(path):
    """{"drawn", "absent", "there", "said"} of the picture at path."""
    w, h, pixel = read_picture(path)
    if (w, h) != (1280, 400):
        return {"drawn": False, "absent": False, "there": False, "said": f"the picture is {w}x{h}, not 1280x400"}
    x0, y0, x1, y1 = LINE
    box = [pixel(x, y) for y in range(y0, y1) for x in range(x0, x1)]
    dark = sum(1 for c in box if max(c) < DARK) / len(box)
    mark = pixel(*MARK)
    drawn = max(mark) > LIT
    return {"drawn": drawn, "absent": drawn and dark > ABSENT, "there": drawn and dark < THERE,
            "said": f"her mark at {MARK} is {mark}, the line's place is {round(100 * dark)} % dark"}


def wait(ctx, want, seconds, name, every=2.0):
    """The first reading within seconds for which want(reading) holds, else the last one; None without a picture."""
    import time
    end, got, n = time.monotonic() + seconds, None, 0
    while True:
        path = ctx.target.screen(ctx.rec, f"{name}-{n}")
        if not path:
            return None
        got, n = read(path), n + 1
        if want(got) or time.monotonic() >= end:
            return got
        time.sleep(every)
