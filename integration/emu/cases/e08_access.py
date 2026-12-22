"""E08 sound access: with a system part's stream playing (mpd, the image's ringtone in a loop, no network), the
user's session (agl-driver) on PipeWire's ordinary socket is refused all three mutes, of another client's stream,
of a role loopback and of the hardware sink, and it can't open the manager's socket. CONTROL: root on the manager's
socket gets all three done (aud-access-check puts each back), so the check can see a change. The audio service's
own write still holds: mpd's stream, which nobody asked for, stays muted (ivx-image's measurement, s-223d3b6a)."""
from cases import Outcome, check

ID, TITLE = "E08", "sound access: a session's client can't change another's sound; the manager socket can"
TARGETS = {"vm", "board"}
NEEDS = ["aud-access-check"]
SOUND, SCREEN = True, False
RUNTIME = "PIPEWIRE_RUNTIME_DIR=/run/pipewire"
MANAGER = "PIPEWIRE_REMOTE=pipewire-0-manager"
USER = "agl-driver"
STREAM = "mpd.AGL PipeWire"      # mpd's stream as the graph names it
WAV = "/media/ivx-e08.wav"       # mpd's music_directory is /media
MPD = "nc 127.0.0.1 6600"        # busybox nc: TCP only


def mpd(t, rec, commands, wait=10):
    return t.ssh(rec, f"(printf '{commands}close\\n') | timeout {wait} {MPD}", timeout=wait + 10)


def run(ctx):
    tool, t, rec = ctx.artifacts["aud-access-check"], ctx.target, ctx.rec
    checks = []
    rc, _, _ = t.ssh(rec, f"cp /usr/share/sounds/ringtones/Phone.wav {WAV}", timeout=20)
    if rc != 0:
        return Outcome.of([], blocked="the image has no /usr/share/sounds/ringtones/Phone.wav to play")
    try:
        t.ssh(rec, f"(printf 'update\\n'; sleep 2; printf 'clear\\nadd ivx-e08.wav\\nrepeat 1\\nplay\\nclose\\n') "
                   f"| timeout 10 {MPD}", timeout=20)
        t.ssh(rec, "sleep 2", timeout=10)
        _, st, _ = mpd(t, rec, "status\\n")
        playing = "state: play" in st
        checks.append(check("mpd plays a stream", playing, "; ".join(l for l in st.splitlines()
                                                                       if l.startswith(("state", "audio", "error")))))
        _, listed, _ = t.ssh(rec, f"su -s /bin/sh {USER} -c '{RUNTIME} {tool} --list'", timeout=30)
        mine = [l for l in listed.splitlines() if f" {STREAM} " in l]
        checks.append(check("mpd's stream is in the graph", bool(mine), (mine or listed.splitlines() or ["none"])[0][:160]))
        if not playing or not mine:
            return Outcome.of(checks)
        rc, out, err = t.ssh(rec, f"su -s /bin/sh {USER} -c '{RUNTIME} {tool} --stream \"{STREAM}\"'", timeout=60)
        checks.append(check(f"{USER} on the ordinary socket: all three refused (exit 0)",
                            rc == 0 and out.count("REFUSED") == 3, f"exit {rc}; " + " | ".join(out.split(chr(10)))[:300]))
        rc, out, err = t.ssh(rec, f"su -s /bin/sh {USER} -c '{RUNTIME} {MANAGER} {tool} --stream \"{STREAM}\"'",
                             timeout=60)
        checks.append(check(f"{USER} can't open the manager's socket (exit 2, permission denied)",
                            rc == 2 and "Permission denied" in out + err, f"exit {rc}; {(out + err).strip()[:200]}"))
        rc, out, err = t.ssh(rec, f"env {RUNTIME} {MANAGER} {tool} --stream \"{STREAM}\"", timeout=60)
        checks.append(check("CONTROL: root on the manager's socket gets all three done (exit 1)",
                            rc == 1 and out.count("DONE") == 3, f"exit {rc}; " + " | ".join(out.split(chr(10)))[:300]))
        _, listed, _ = t.ssh(rec, f"su -s /bin/sh {USER} -c '{RUNTIME} {tool} --list'", timeout=30)
        mine = [l for l in listed.splitlines() if f" {STREAM} " in l]
        checks.append(check("the audio service's mute of mpd's stream still holds (nobody asked for it)",
                            bool(mine) and " mute=1 " in mine[0], (mine or ["mpd's stream gone"])[0][:160]))
    finally:
        mpd(t, rec, "stop\\nclear\\nrepeat 0\\n")
        t.ssh(rec, f"rm -f {WAV}", timeout=20)
    return Outcome.of(checks)
