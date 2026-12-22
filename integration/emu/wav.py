"""The duck read from outside the guest: what the VM's sound card played (QEMU's WAV), judged against the phases
aud-graph-check itself logged. Stdlib only.

The tool plays a 440 Hz radio and, while the prompt is granted, an 880 Hz prompt. Its events.txt gives each phase's
start in its own clock (seconds since it started):

    reference  radio lease active                      -> radio client: own channelVolumes 0.5
    own        radio client: own channelVolumes 0.5    -> prompt lease active
    ducked     prompt lease active                     -> prompt released
    restored   prompt released                         -> dump after (else the last event)

**Phase boundaries come from those event times, never from the levels.** A guard band (default 0.15 s) is cut from
both ends of every phase. Within it, the levels are taken in 50 ms windows, so 440 Hz and 880 Hz both fit a whole
number of cycles and neither leaks into the other's bin. Each phase's level is its median, so the pw-dump's dip
(about 150 ms, while the tool's dump runs) does not move it.

**The clock alignment, stated and proven.** QEMU writes the card's output only while the card plays, so the WAV's
time 0 is not the tool's. The offset is taken from one anchor:
- the radio's first sound in the WAV (the first 5 ms block over the silence floor);
- against the event at which the tool unmutes it ("radio lease active").

It is then proven on two edges that the anchor does not use:
- the prompt's 880 Hz onset in the WAV must fall within `align_tol` (0.1 s) of "prompt lease active" plus the offset;
- its end must fall within the same of "prompt released" plus the offset.

These edges are found in 25 ms blocks hopped by 5 ms, at half the prompt's peak. A WAV whose phases do not sit where
the events say (a shift, another run's sound) fails there, before any ratio is believed.

The judgement (the reviewer's rule, s-223d3b6a step 1 review item 1). Each phase's 440 Hz median is judged against
the reference phase's:
- own 0.5 -> 0.5;
- ducked -> 0.125;
- restored -> 0.5;
each within 0.01. The 880 Hz prompt must be present in the ducked phase (at least half the reference radio) and
absent from the other three (under 5 % of it).
"""
import array
import math
import statistics
import struct
import sys
import wave

RADIO_HZ, PROMPT_HZ = 440.0, 880.0
WINDOW = 0.050                  # the level windows (s): 22 and 44 whole cycles
EDGE_BLOCK, EDGE_HOP = 0.025, 0.005
ONSET_BLOCK, ONSET_FLOOR = 0.005, 0.02
EXPECTED = {"own": 0.5, "ducked": 0.125, "restored": 0.5}
RATIO_TOL = 0.01
PRESENT, ABSENT = 0.5, 0.05     # the prompt's median against the reference radio's
MIN_WINDOWS = 5
PHASES = ("reference", "own", "ducked", "restored")
MARKS = {"reference": "radio lease active", "own": "radio client: own channelVolumes 0.5",
         "ducked": "prompt lease active", "restored": "prompt released", "end": "dump after"}


def read(path):
    """(rate, mono samples in [-1, 1]): 16-bit PCM, the channels averaged."""
    with wave.open(path, "rb") as w:
        ch, width, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if width != 2:
        raise ValueError(f"{path}: {8 * width}-bit samples, want 16-bit PCM")
    a = array.array("h")
    a.frombytes(raw[:len(raw) // (2 * ch) * 2 * ch])
    if sys.byteorder == "big":
        a.byteswap()
    if ch == 1:
        return rate, [s / 32768.0 for s in a]
    return rate, [sum(a[i:i + ch]) / (32768.0 * ch) for i in range(0, len(a), ch)]


def tone(x, rate, start, n, hz):
    """The peak amplitude of HZ in x[start:start+n] (Goertzel; exact when the block holds whole cycles)."""
    k = 2.0 * math.cos(2.0 * math.pi * hz / rate)
    s1 = s2 = 0.0
    for v in x[start:start + n]:
        s1, s2 = v + k * s1 - s2, s1
    power = s1 * s1 + s2 * s2 - k * s1 * s2
    return 2.0 * math.sqrt(max(power, 0.0)) / n


def events(text):
    """events.txt -> [(seconds, what)]."""
    out = []
    for line in text.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) == 2:
            try:
                out.append((float(parts[0]), parts[1].strip()))
            except ValueError:
                continue
    return out


def phases(evs):
    """{phase: (start, end)} in the tool's clock, from its events; raises ValueError naming a missing one."""
    at = {}
    for t, what in evs:
        for key, mark in MARKS.items():
            if what == mark and key not in at:
                at[key] = t
    missing = [MARKS[k] for k in PHASES if k not in at]
    if missing:
        raise ValueError("events.txt lacks " + ", ".join(repr(m) for m in missing))
    end = at.get("end", evs[-1][0] if evs else None)
    bounds = [at[p] for p in PHASES] + [end]
    if any(b2 <= b1 for b1, b2 in zip(bounds, bounds[1:])):
        raise ValueError(f"phases out of order in events.txt: {bounds}")
    return {p: (bounds[i], bounds[i + 1]) for i, p in enumerate(PHASES)}


def first_sound(x, rate, floor=ONSET_FLOOR):
    """The start (s) of the first 5 ms block whose peak is over the floor, or None."""
    n = max(1, int(rate * ONSET_BLOCK))
    for i in range(0, len(x), n):
        if max(abs(v) for v in x[i:i + n]) > floor:
            return i / rate
    return None


def prompt_edges(x, rate):
    """(onset, end) of the 880 Hz prompt (s; block centres at half its peak), or (None, None) with no prompt."""
    n, hop = int(rate * EDGE_BLOCK), int(rate * EDGE_HOP)
    amps = [(i / rate + EDGE_BLOCK / 2, tone(x, rate, i, n, PROMPT_HZ)) for i in range(0, len(x) - n + 1, hop)]
    peak = max((a for _, a in amps), default=0.0)
    if peak < ONSET_FLOOR:
        return None, None
    on = [t for t, a in amps if a >= peak / 2]
    return on[0], on[-1]


def levels(x, rate, start, end):
    """[(t, 440 Hz, 880 Hz)] for the 50 ms windows wholly inside [start, end) (WAV seconds)."""
    n = int(round(rate * WINDOW))
    out = []
    i = max(0, int(math.ceil(start * rate)))
    while i + n <= min(len(x), int(end * rate)):
        out.append((i / rate, tone(x, rate, i, n, RADIO_HZ), tone(x, rate, i, n, PROMPT_HZ)))
        i += n
    return out


def analyse(wav_path, events_text, guard=0.15, align_tol=0.1):
    """The judgement: {"checks": [{"check", "pass", "detail"}], "offset", "phases": {name: {...}}, "ratios",
    "rows": [(phase, t, a440, a880)]}. Every check is there even when an earlier one failed, except those that need
    what is missing (named in the failing check)."""
    res = {"checks": [], "offset": None, "phases": {}, "ratios": {}, "rows": []}

    def check(name, ok, detail):
        res["checks"].append({"check": name, "pass": bool(ok), "detail": detail})
        return ok

    try:
        ph = phases(events(events_text))
    except ValueError as e:
        check("phases from the tool's events", False, str(e))
        return res
    check("phases from the tool's events", True,
          ", ".join(f"{p} {a:.3f}-{b:.3f}" for p, (a, b) in ph.items()))
    try:
        rate, x = read(wav_path)
    except (OSError, EOFError, ValueError, wave.Error) as e:
        check("the recorded sound card", False, f"{wav_path}: {e}")
        return res
    check("the recorded sound card", bool(x), f"{len(x) / rate:.2f} s at {rate} Hz")

    onset = first_sound(x, rate)
    if not check("the radio's first sound (the alignment's anchor)", onset is not None,
                 "none over the floor" if onset is None else f"at {onset:.3f} s in the WAV"):
        return res
    off = onset - ph["reference"][0]
    res["offset"] = round(off, 4)
    p_on, p_end = prompt_edges(x, rate)
    want_on, want_end = ph["ducked"][0] + off, ph["ducked"][1] + off
    if p_on is None:
        check("the alignment holds on the prompt's edges", False, "no 880 Hz prompt anywhere in the WAV")
        return res
    ok = abs(p_on - want_on) <= align_tol and abs(p_end - want_end) <= align_tol
    if not check("the alignment holds on the prompt's edges", ok,
                 f"offset {off:+.3f} s (WAV = tool + offset); prompt on at {p_on:.3f} s (events say {want_on:.3f}), "
                 f"off at {p_end:.3f} s (events say {want_end:.3f}); tolerance {align_tol} s"):
        return res

    med = {}
    for p, (a, b) in ph.items():
        rows = levels(x, rate, a + off + guard, b + off - guard)
        res["rows"] += [(p, round(t, 3), round(r, 5), round(q, 5)) for t, r, q in rows]
        if len(rows) < MIN_WINDOWS:
            check(f"{p}: windows inside the guard band", False,
                  f"{len(rows)} of at least {MIN_WINDOWS} ({a:.3f}-{b:.3f} s, guard {guard} s, WAV {len(x) / rate:.2f} s)")
            continue
        med[p] = (statistics.median(r for _, r, _ in rows), statistics.median(q for _, _, q in rows))
        res["phases"][p] = {"windows": len(rows), "radio": round(med[p][0], 5), "prompt": round(med[p][1], 5),
                            "from": round(a + off + guard, 3), "to": round(b + off - guard, 3)}
    if "reference" not in med or med["reference"][0] < ONSET_FLOOR:
        check("the reference radio", False, "no reference level to judge against" if "reference" not in med
              else f"reference radio {med['reference'][0]:.4f}, under the floor {ONSET_FLOOR}")
        return res
    ref = med["reference"][0]
    check("the reference radio", True, f"440 Hz {ref:.4f}")
    for p, want in EXPECTED.items():
        if p not in med:
            continue
        r = med[p][0] / ref
        res["ratios"][p] = round(r, 4)
        check(f"{p}: x{want} of the reference", abs(r - want) <= RATIO_TOL,
              f"x{r:.4f} (440 Hz {med[p][0]:.4f} / {ref:.4f}); want {want} ± {RATIO_TOL}")
    for p in PHASES:
        if p not in med:
            continue
        q = med[p][1] / ref
        if p == "ducked":
            check("ducked: the prompt is heard", q >= PRESENT, f"880 Hz {med[p][1]:.4f} = x{q:.3f} of the reference "
                  f"radio; want at least x{PRESENT}")
        else:
            check(f"{p}: no prompt", q <= ABSENT, f"880 Hz {med[p][1]:.4f} = x{q:.3f} of the reference radio; "
                  f"want at most x{ABSENT}")
    return res


def csv(res):
    """The levels, one window a line."""
    return "phase,t_wav_s,radio_440,prompt_880\n" + "".join(f"{p},{t},{r},{q}\n" for p, t, r, q in res["rows"])


if __name__ == "__main__":          # python3 wav.py speaker.wav events.txt
    import json
    with open(sys.argv[2]) as f:
        r = analyse(sys.argv[1], f.read())
    print(json.dumps({k: v for k, v in r.items() if k != "rows"}, indent=1))
    sys.exit(0 if all(c["pass"] for c in r["checks"]) else 1)
