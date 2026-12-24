"""Whether the recorded sound card played, read from outside the guest (the VM's WAV, as E03 reads its duck): in
blocks of 0.1 s, a block is sound when its peak is over the floor (wav.py's own, 0.02 of full scale). QEMU writes the
card's output only while the card plays, so a card that played nothing leaves no samples at all. Stdlib only."""
import wav

BLOCK = 0.1


def heard(x, rate, floor=wav.ONSET_FLOOR, block=BLOCK):
    """Of mono samples in [-1, 1]: how long they are, how much of it is sound, when the first sound is (None: none),
    and the longest silence after it, all in seconds."""
    n = max(1, int(rate * block))
    loud = [max((abs(v) for v in x[i:i + n]), default=0.0) > floor for i in range(0, len(x), n)]
    out = {"seconds": round(len(x) / rate, 2), "sound": round(sum(loud) * block, 2), "first": None, "gap": 0.0}
    if True in loud:
        at = loud.index(True)
        out["first"] = round(at * block, 2)
        run = gap = 0
        for b in loud[at:]:
            run = 0 if b else run + 1
            gap = max(gap, run)
        out["gap"] = round(gap * block, 2)
    return out


def since(ctx, mark, name):
    """heard() of what the target's sound card played since mark, kept as name; None when it records none (its mark
    is None)."""
    if mark is None:
        return None
    path = ctx.target.speaker_since(ctx.rec, mark, name)
    if not path:                    # the card has played nothing yet: QEMU has not begun its file
        return heard([], 1)
    rate, x = wav.read(path)
    return heard(x, rate)


def said(h):
    if h is None:
        return "no recording of the sound card"
    if h["first"] is None:
        return f"no sound in {h['seconds']:g} s of the card's output"
    return (f"{h['sound']:g} s of sound in {h['seconds']:g} s, the first at {h['first']:g} s, "
            f"longest silence after it {h['gap']:g} s")
