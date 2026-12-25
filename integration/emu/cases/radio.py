"""What E10 and E11 share: the web radio of the image (ivx-hmi plugins/web_radio: its process under Theia's
supervisor, mpd as its player, its turn asked of ivx-audiod, its card on Home), started and stopped as a person does,
by a press on Home's card, and judged from outside the guest by what the sound card played."""
import time

from cases import base, check, places, sound
from cases.absence import look

UI, AUDIO = "ivx-system-ui.service", "ivx-audiod.service"
PROCESS = "/usr/libexec/ivx/web-radio/web_radio"
FOLDER = "/usr/share/ivx/plugins/web-radio"
PLAY = "home.radio.play"            # one button: play, and stop while it plays (qml/Buttons.qml, web-radio.play)
# The first of the radio's five stations (radio/Stations.cpp): a public stream. Without a way to it from the guest
# the radio cannot be judged, and the case says so instead of failing the image.
STATION = ("ice2.somafm.com", 443)
READY, START, ENOUGH = 60, 40, 3.0  # s: Home and the radio there; from the press to the sound; how much is heard
KNOWN = "IVI Core knows this plugin now"    # the supervisor's journal, once a plugin's process is attached
TAIL, QUIET = 2.0, 3.0              # s: what the player may still give after a stop; then this long without sound
BEFORE = 3.0                        # s listened to before anybody asks


def absent(ctx):
    """(why the case is BLOCKED or None, [check]): the radio's process and folder, looked for on the target."""
    seen = look(ctx, binaries=[], unit_patterns=[], paths=[PROCESS, FOLDER])
    detail = f"looked for {', '.join(seen['looked_for'])}"
    if len(seen["found"]) < 2:
        return (f"the web radio is not in the image ({detail}; found {', '.join(seen['found']) or 'neither'})",
                [check("the web radio in the image", False, "absent: " + detail)])
    return None, [check("the web radio in the image", True, ", ".join(seen["found"]))]


def ui_state(ctx):
    return " ".join(ctx.target.ssh(ctx.rec, f"systemctl show -p ActiveState,MainPID,NRestarts {UI}", timeout=20)[1].split())


def ready(ctx):
    """[check]: Home is shown, the radio's process runs and is known to IVI Core, its player runs: waited for,
    READY s at most, since a plugin's process starts after the System UI."""
    ssh = lambda cmd: ctx.target.ssh(ctx.rec, cmd, timeout=20)[1].strip()        # noqa: E731
    own = f"journalctl -b --no-pager -o cat _SYSTEMD_INVOCATION_ID=$(systemctl show -p InvocationID --value {UI})"
    end = time.monotonic() + READY
    while True:
        lines = ssh(f"{own} | grep '^ivx-system-ui:'")
        radio = ssh(f"pgrep -f '^{PROCESS}' | head -1")
        known = ssh(f"journalctl -b --no-pager -o cat -u {base.SUPERVISOR} | grep -c '{KNOWN}'")
        player = ssh("pgrep -f '^(/usr/bin/)?mpd( |$)' | head -1")
        if ("home shown" in lines and radio.isdigit() and known not in ("", "0") and player.isdigit()) \
                or time.monotonic() >= end:
            break
        time.sleep(1)
    return [check("Home is shown", "home shown" in lines, "; ".join(lines.split("\n")[-3:]).strip()
                  or f"no line of the System UI's own within {READY} s"),
            check("the radio's process runs", radio.isdigit(), f"pid {radio}" if radio else f"no process {PROCESS}"),
            check("IVI Core knows a plugin's process", known not in ("", "0"),
                  f"'{KNOWN}' {known or 0} times in the supervisor's journal"),
            check("its player (mpd) runs", player.isdigit(), f"pid {player}" if player else "no process mpd")]


def way_out(ctx):
    """(True, False or None when it cannot be told; how it was looked for): a connection from the guest to the
    first station's server."""
    host, port = STATION
    rc, out, _ = ctx.target.ssh(ctx.rec, "command -v bash timeout", timeout=20)
    if len(out.split()) < 2:
        return None, "the guest has no bash with timeout to try a connection with"
    rc, _, err = ctx.target.ssh(ctx.rec, f"timeout 8 bash -c '</dev/tcp/{host}/{port}'", timeout=20)
    return rc == 0, f"a connection from the guest to {host}:{port}: " + ("made" if rc == 0 else f"none (exit {rc})")


def focus(ctx):
    """The audio service's own lines of who has a turn, this boot."""
    out = ctx.target.ssh(ctx.rec, f"journalctl -b --no-pager -o cat -u {AUDIO} | grep '^aud.focus '", timeout=20)[1]
    return [x for x in out.splitlines() if x.strip()]


def play_and_stop(ctx):
    """(why it could not be judged or None, [check]): quiet before anybody asks; a press on Home's card and the radio
    is heard; the audio service gave it a turn; the same button and it is quiet."""
    why, checks = play(ctx)
    if why or not checks or "heard within" in checks[-1]["check"]:   # not heard: nothing to stop
        return why, checks
    return None, checks + stop(ctx)


def play(ctx, quiet_first=True, name="host-playing.wav"):
    """(why it could not be judged or None, [check]): (quiet before anybody asks;) a press on Home's card and the
    radio is heard; the audio service gave it a turn. The radio is left playing when the last check passed."""
    t, checks = ctx.target, []
    at = places.where(places.image_of(t), PLAY)
    if at is None:
        return (f"the place of Home's radio button ({PLAY}) is not kept for this image (cases/places.json): "
                f"whoever has pressed it in a guest says where it is"), checks
    mark = t.speaker_mark(ctx.rec)
    if mark is None:
        return "this target records no sound card", checks
    if quiet_first:
        time.sleep(BEFORE)
        h = sound.since(ctx, mark, "host-before.wav")
        checks.append(check("quiet before anybody asks", h is not None and h["first"] is None, sound.said(h)))
    turns = len(focus(ctx))
    mark = t.speaker_mark(ctx.rec)
    if not t.press(ctx.rec, *at):
        return "this target has no pointer the rig can move", checks
    end, h = time.monotonic() + START, None
    while time.monotonic() < end:
        time.sleep(2)
        h = sound.since(ctx, mark, name)
        if h and h["sound"] >= ENOUGH:
            break
    if not h or h["sound"] < ENOUGH:
        reached, how = way_out(ctx)
        if reached is False:
            return f"the radio gave no sound and the guest has no way to its station: {how}", checks
        checks.append(check(f"the radio is heard within {START} s of the press", False, f"{sound.said(h)}; {how}"))
        t.screen(ctx.rec, "host-not-heard")
        return None, checks
    checks.append(check(f"the radio is heard within {START} s of the press", True, sound.said(h)))
    new = focus(ctx)[turns:]
    checks.append(check("the audio service gave a turn after the press", bool(new),
                        "; ".join(new[-2:]) or "no new aud.focus line of ivx-audiod"))
    return None, checks


def stop(ctx):
    """[check]: the same button, and the card is quiet."""
    t, checks = ctx.target, []
    t.press(ctx.rec, *places.where(places.image_of(t), PLAY))
    time.sleep(TAIL)
    mark = t.speaker_mark(ctx.rec)
    time.sleep(QUIET)
    h = sound.since(ctx, mark, "host-stopped.wav")
    checks.append(check(f"the same button stops it: quiet from {TAIL:g} s after the press",
                        h is not None and h["first"] is None, sound.said(h)))
    return checks
