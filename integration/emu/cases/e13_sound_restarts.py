"""E13 the sound's restarts (AUD-T24, AUD-T25, AUD-T26): with the web radio playing, PipeWire is restarted, then the
WirePlumber instances, then the audio service is killed. IVX-AUD's table: "AUD-T24 PipeWire restart | Re-register and
reconcile", "AUD-T25 WirePlumber restart | No stale graph policy", "AUD-T26 Audio daemon crash | Conservative capture
state and native recovery"; and what reconciling is: "After a backend restart every lease is suspended until the
snapshot is reconciled" (:183), "Resume only if the same source/session is still selected, user intent remains playing,
content is valid and focus is granted" (:148), "PipeWire/WirePlumber restarts | Invalidate backend state, re-register
streams and reapply policy before admission" (:277).

For each, in turn: the units come back and none failed; the audio service has its clients again (the System UI, and
her core where she runs); while the card is quiet no turn is held for it (no `aud.focus ... active` after the act); and
the radio that the person left playing is heard again by itself. Where it is not, a press on Home's card must bring it
back, so the next act starts as the first did. Seen first by hand in claudia's guest of 20261225022009, 3 rounds of
each: everything came back but the radio, 9 of 9 (ivx s-fd30baf8, steps/aud-t24-26.md): today this case FAILS there.

What it does not show: Nina's voice heard (her model is not asked: her core's reconnection is what is judged), a call,
capture (no microphone in the rig's guest), the board. BLOCKED and NOT_RUN as E10."""
import time

from cases import NOT_RUN, Outcome, base, check, radio, sound

ID, TITLE = "E13", "the sound's restarts: PipeWire, WirePlumber, the audio service; the radio left playing comes back"
TARGETS = {"vm"}
NEEDS = []
SOUND, SCREEN = True, True
AUDIO = radio.AUDIO
ACTS = [("AUD-T24", "PipeWire restarted", "systemctl restart pipewire.service"),
        ("AUD-T25", "WirePlumber restarted", "systemctl restart 'wireplumber@*.service'"),
        ("AUD-T26", "the audio service killed", f"kill -KILL $(systemctl show -p MainPID --value {AUDIO})")]
UNITS = ["pipewire.service", "wireplumber@policy.service", "wireplumber@audio.service", AUDIO, "mpd.service",
         radio.UI]
HERS = "nina-car-core"              # her process
SETTLE = 20                         # s: the units and the audio service's clients back
BACK = 30                           # s: the radio heard again by itself, from the units back
ENOUGH = 2.0                        # s of sound that count as heard again


def journal(ctx, since):
    out = ctx.target.ssh(ctx.rec, f"journalctl -u {AUDIO} --since '{since}' --no-pager -o cat", timeout=20)[1]
    return [x for x in out.splitlines() if x.strip()]


def units_back(ctx):
    """(all active, what each said, failed units of those) waited for SETTLE s."""
    end, said = time.monotonic() + SETTLE, {}
    while True:
        out = ctx.target.ssh(ctx.rec, "systemctl is-active " + " ".join(UNITS), timeout=20)[1].split()
        said = dict(zip(UNITS, out + ["unknown"] * len(UNITS)))
        if set(said.values()) == {"active"} or time.monotonic() >= end:
            break
        time.sleep(1)
    failed = ctx.target.ssh(ctx.rec, "systemctl --failed --no-legend --plain " + " ".join(UNITS), timeout=20)[1].split()
    return set(said.values()) == {"active"}, said, [u for u in failed if u.endswith(".service")]


def run(ctx):
    blocked, checks = radio.absent(ctx)
    if blocked:
        return Outcome.of(checks, blocked=blocked)
    blocked, more = base.ensure(ctx)
    checks += more
    if blocked or not all(c["pass"] for c in checks):
        return Outcome.of(checks, blocked=blocked)
    checks += radio.ready(ctx)
    if not all(c["pass"] for c in checks):
        return Outcome.of(checks)
    t = ctx.target
    hers = t.ssh(ctx.rec, f"pgrep -f '^/usr/bin/{HERS}( |$)'", timeout=20)[1].strip() != ""
    why, more = radio.play(ctx)
    checks += more
    if why:
        return Outcome(NOT_RUN, why, checks)
    if not all(c["pass"] for c in checks):
        return Outcome.of(checks)
    for tid, what, act in ACTS:
        since = t.ssh(ctx.rec, "date '+%F %T'", timeout=20)[1].strip()
        t.ssh(ctx.rec, act, timeout=60)
        ok, said, failed = units_back(ctx)
        checks.append(check(f"{tid} {what}: its units active again within {SETTLE} s, none failed", ok and not failed,
                            ", ".join(f"{u} {s}" for u, s in said.items()) + (f"; failed: {', '.join(failed)}"
                                                                               if failed else "")))
        end, lines = time.monotonic() + SETTLE, []
        want = ["port.client system-ui"] + (["port.client Nina"] if hers else [])
        while time.monotonic() < end:
            lines = journal(ctx, since)
            if all(any(w in x for x in lines) for w in want) or tid == "AUD-T25":
                break
            time.sleep(1)
        if tid != "AUD-T25":        # WirePlumber alone: the audio service keeps its process and its clients
            got = [w for w in want if any(w in x for x in lines)]
            checks.append(check(f"{tid} the audio service has its clients again within {SETTLE} s"
                                + (" (the System UI, her core)" if hers else " (the System UI; her core not running)"),
                                got == want, ", ".join(got) or "none of " + ", ".join(want)))
        mark = t.speaker_mark(ctx.rec)
        end, h = time.monotonic() + BACK, None
        while time.monotonic() < end:
            time.sleep(2)
            h = sound.since(ctx, mark, f"host-{tid}-after.wav")
            if h and h["sound"] >= ENOUGH:
                break
        again = bool(h and h["sound"] >= ENOUGH)
        checks.append(check(f"{tid} the radio left playing is heard again by itself within {BACK} s "
                            "(IVX-AUD :183 suspended until reconciled, :148 resumed while the person's intent is playing)",
                            again, sound.said(h)))
        if not again:
            held = [x for x in journal(ctx, since) if x.startswith("aud.focus ") and " active " in x]
            checks.append(check(f"{tid} while it is quiet no turn is held for it", not held,
                                "; ".join(held[-2:]) or "no aud.focus ... active since the act"))
            t.screen(ctx.rec, f"host-{tid}-quiet")
            why, more = radio.play(ctx, quiet_first=False, name=f"host-{tid}-pressed.wav")
            checks += [dict(c, check=f"{tid} a press brings it back: " + c["check"]) for c in more]
            if why or not all(c["pass"] for c in more):
                return Outcome(NOT_RUN, why, checks) if why else Outcome.of(checks)
    checks += radio.stop(ctx)
    return Outcome.of(checks)
