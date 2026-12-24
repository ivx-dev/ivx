"""E12 the audio service with a real player: mpd, with the web radio as its client, on the image as built, and the
turn taken from it and given back by ivx-audiod. M2's "ivx-audiod with a real player" and S04, "media manually paused
before navigation and call: no unsolicited resume" (s-fd30baf8).

Who asks beside the radio is this case's own: a plugin e12 with the role Navigation, known to the audio service by its
unit as any client is, speaking its socket (ivx-audiod-client, of ivx-hmi audiod/). Its tables are put in for the case
and the service is started again to read them; afterwards they are taken out again.

The levels are read of a 440 Hz tone that mpd plays in place of the station, while the radio's turn stands: a station's
own loudness would say nothing. One prompt lowers it to x0.25 and no further: the car's roles of WirePlumber beside
ours would make it less (a double duck).

What it does not show: a call. The car's configuration has no role for one; the turn that pauses the others
(GAIN_TRANSIENT) stands for it, asked by the same client. Nina's voice, the page's films, a hand: neither.

BLOCKED without the web radio or the audio service in the image. NOT_RUN as E10: no kept place, no way to the station."""
import math
import os
import statistics
import struct
import time
import wave

import wav
from cases import NOT_RUN, Outcome, base, check, places, radio, sound
from cases.absence import look

ID, TITLE = "E12", "the audio service with a real player: lowered once, paused, given back; a pause by hand is kept (S04)"
TARGETS = {"vm"}
NEEDS = ["ivx-audiod-client"]
SOUND, SCREEN = True, True

PLUGIN, TABLE = "/usr/share/ivx/plugins/e12", "/etc/ivx/services.d/e12.yaml"
UNIT = "nina-plugin@e12.service"
TONE, TALK = "/media/e12-tone.wav", "/tmp/ivx-sitl/e12-mpd.py"
DUCK, TOL = 0.25, 0.01              # Navigation over Music (ivx-hmi audio/Policy.cpp), and the reading's room
SETTLE, SPAN = 1.5, 1.0             # s: after a change; then this much is read
START, KEPT = 15, 6.0               # s: a station is heard again within; how long a pause is watched
MUTED = 1.5                         # s: a paused player is silent from then on (the service mutes it after 1 s)

MANIFEST = """name: e12
id: 99
version: 0.1.0
category: tools
targets: [ivx]
needs: [audio-focus/1]
system:
  services:
    - {name: e12, provided_by: image, audio: {role: Navigation}}
"""
SERVICE = "name: e12\\nunit: e12-prompt.service\\nsocket: unix:///run/mpd/socket\\naudio: {role: Navigation}\\n"
# mpd's own protocol; its socket here is a file, and the image has no mpc. A test's tool in the guest, no part of it.
MPD = """import socket, sys
s = socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect("/run/mpd/socket"); f = s.makefile("rwb", 0); f.readline()
for c in sys.argv[1:]:
    f.write(c.encode() + b"\\n")
    while True:
        line = f.readline().decode().strip()
        if line.startswith("ACK") or not line: sys.exit(c + ": " + line)
        if line == "OK": break
        print(line)
"""


def tone(path, seconds=60, rate=48000, peak=0.6):
    one = b"".join(struct.pack("<h", int(32767 * peak * math.sin(2 * math.pi * wav.RADIO_HZ * i / rate))) for i in range(rate))
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(one * seconds)
    return path


def ssh(ctx, cmd, timeout=20):
    return ctx.target.ssh(ctx.rec, cmd, timeout=timeout)


def mpd(ctx, *commands):
    rc, out, err = ssh(ctx, f"python3 -I {TALK} " + " ".join(f"'{c}'" for c in commands))
    return rc, dict(x.split(": ", 1) for x in out.splitlines() if ": " in x), err.strip()


def service_again(ctx):
    """The audio service started anew, so that it reads its tables; how it is after that."""
    ssh(ctx, f"systemctl restart {radio.AUDIO}", 30)
    time.sleep(3)
    return ssh(ctx, f"systemctl is-active {radio.AUDIO}")[1].strip()


def ask(ctx, mode):
    """The turn asked for by the other client, and held until give()."""
    ssh(ctx, f"systemctl reset-failed {UNIT} 2>/dev/null; systemd-run -q --collect --unit {UNIT} /lib/ld-linux-x86-64.so.2 "
             f"{ctx.artifacts['ivx-audiod-client']} --for 60 '{{\"op\":\"RegisterStream\",\"stream\":\"e12\"}}' "
             f"'{{\"op\":\"RequestFocus\",\"stream\":\"e12\",\"mode\":\"{mode}\",\"durationMs\":15000}}'")


def give(ctx):
    ssh(ctx, f"systemctl stop {UNIT}")


def turn(ctx, mode, before):
    """[check]: the service gave that client the turn (its own line, not the client's word)."""
    new = radio.focus(ctx)[before:]
    return check(f"the turn is given to the prompt ({mode})", any(" active GAIN reason" in x for x in new), "; ".join(new[-3:]) or "no new aud.focus line")


def level(ctx, name):
    """The tone's level now, on the recorded card."""
    time.sleep(SETTLE)
    mark = ctx.target.speaker_mark(ctx.rec)
    time.sleep(SPAN)
    path = ctx.target.speaker_since(ctx.rec, mark, name)
    if not path:
        return 0.0
    rate, x = wav.read(path)
    got = [a for _, a, _ in wav.levels(x, rate, 0, len(x) / rate)]
    return statistics.median(got) if got else 0.0


def quiet(ctx, what, seconds, name, wait=0.0):
    time.sleep(wait)
    mark = ctx.target.speaker_mark(ctx.rec)
    time.sleep(seconds)
    h = sound.since(ctx, mark, name)
    return check(what, h is not None and h["first"] is None, sound.said(h))


def heard(ctx, what, name, limit=START):
    mark, end, h = ctx.target.speaker_mark(ctx.rec), time.monotonic() + limit, None
    while time.monotonic() < end:
        time.sleep(1)
        h = sound.since(ctx, mark, name)
        if h and h["sound"] >= 2.0:
            return check(what, True, sound.said(h))
    return check(what, False, sound.said(h))


def run(ctx):
    blocked, checks = radio.absent(ctx)
    if blocked:
        return Outcome.of(checks, blocked=blocked)
    seen = look(ctx, binaries=[], unit_patterns=[], paths=["/usr/bin/ivx-audiod"])
    if not seen["found"]:
        return Outcome.of(checks, blocked="the audio service is not in the image (looked for /usr/bin/ivx-audiod)")
    at = places.where(places.image_of(ctx.target), radio.PLAY)
    if at is None:
        return Outcome(NOT_RUN, f"the place of Home's radio button ({radio.PLAY}) is not kept for this image", checks)
    blocked, more = base.ensure(ctx)
    checks += more
    if blocked or not all(c["pass"] for c in checks):
        return Outcome.of(checks, blocked=blocked)
    checks += radio.ready(ctx)
    if not all(c["pass"] for c in checks):
        return Outcome.of(checks)
    reached, how = radio.way_out(ctx)
    if reached is False:
        return Outcome(NOT_RUN, f"the radio has no way to its station: {how}", checks)
    ctx.target.put(ctx.rec, tone(os.path.join(ctx.rec.dir, "tone.wav")), TONE, mode="0644")
    os.unlink(os.path.join(ctx.rec.dir, "tone.wav"))
    ctx.target.ssh(ctx.rec, f"mkdir -p {PLUGIN} && cat > {PLUGIN}/plugin.yaml", stdin=MANIFEST.encode())
    ctx.target.ssh(ctx.rec, f"cat > {TALK}", stdin=MPD.encode())
    ssh(ctx, f"printf '{SERVICE}' > {TABLE}")
    try:
        checks.append(check("the audio service runs with the case's client in its tables", service_again(ctx) == "active", radio.AUDIO))
        checks += judge(ctx, lambda: ctx.target.press(ctx.rec, *at))
    finally:
        give(ctx)
        ssh(ctx, f"rm -rf {PLUGIN} {TABLE} {TONE} {TALK}")
        checks.append(check("afterwards the audio service runs without them", service_again(ctx) == "active", radio.AUDIO))
    return Outcome.of(checks)


def judge(ctx, press):
    c = []

    def step(one):
        c.append(one)
        return one["pass"]

    press()
    if not step(heard(ctx, "the radio plays: a press on Home's card", "host-1-station.wav", radio.START)):
        return c
    # The level, on a tone in the station's place: the same player, the same stream, the same turn.
    mpd(ctx, "update")
    time.sleep(2)
    rc, _, err = mpd(ctx, "clear", "add e12-tone.wav", "repeat 1", "play")
    full = level(ctx, "host-2-tone.wav")
    if not step(check("the player plays the tone in its place", rc == 0 and full > 0.05, f"440 Hz {full:.4f}; {err}")):
        return c
    n = len(radio.focus(ctx))
    ask(ctx, "GAIN_TRANSIENT_MAY_DUCK")
    low = level(ctx, "host-3-lowered.wav")
    c.append(turn(ctx, "GAIN_TRANSIENT_MAY_DUCK", n))
    c.append(check(f"a prompt lowers the player once: x{DUCK:g}", abs(low / full - DUCK) <= TOL, f"x{low / full:.4f}"))
    give(ctx)
    back = level(ctx, "host-4-back.wav")
    c.append(check("and it has its level back: x1", abs(back / full - 1) <= TOL, f"x{back / full:.4f}"))

    n = len(radio.focus(ctx))
    ask(ctx, "GAIN_TRANSIENT")
    c.append(quiet(ctx, f"the turn that pauses the others: silent from {MUTED:g} s on", 2.0, "host-5-paused.wav", MUTED))
    c.append(turn(ctx, "GAIN_TRANSIENT", n))
    state = mpd(ctx, "status")[1].get("state", "?")
    c.append(check("the player itself has stopped, it is not only muted", state in ("stop", "pause"), f"mpd: {state}"))
    give(ctx)
    c.append(heard(ctx, "nobody paused it by hand: it goes on", "host-6-goes-on.wav"))

    # S04: paused by hand during the interruption, and before it.
    ask(ctx, "GAIN_TRANSIENT")
    time.sleep(MUTED)
    press()
    time.sleep(1)
    give(ctx)
    c.append(quiet(ctx, f"S04, HMI-T12: paused by hand in the interruption, not resumed after it ({KEPT:g} s)", KEPT, "host-7-by-hand-during.wav"))
    press()
    if not step(heard(ctx, "a press, and it plays again", "host-8-again.wav", radio.START)):
        return c
    press()
    time.sleep(radio.TAIL)
    mark = ctx.target.speaker_mark(ctx.rec)
    for mode in ("GAIN_TRANSIENT_MAY_DUCK", "GAIN_TRANSIENT"):  # navigation, then the call
        n = len(radio.focus(ctx))
        ask(ctx, mode)
        time.sleep(2)
        c.append(turn(ctx, mode, n))
        give(ctx)
    time.sleep(KEPT)
    h = sound.since(ctx, mark, "host-9-by-hand-before.wav")
    c.append(check(f"S04: paused by hand before navigation and call, both withdrawn: nothing resumes ({KEPT:g} s)",
                   h is not None and h["first"] is None, sound.said(h)))
    return c
