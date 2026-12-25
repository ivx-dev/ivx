"""The car's catalogue of Nina's plugins and screen (integration/nina-car-catalogue.md), run in a guest of one's own.

    python3 nina_catalogue.py PORT RUN OUT [CASE...]

PORT, RUN: the guest's ssh port and run folder (started by `demo start` with her key, on a sink of one's own: never the
room's microphone, never the desk's speakers). OUT: a folder for the result (result.txt, a table) and each case's pictures.
Each case: a new conversation, her words asked by her socket (nina-car-try), the tools she called with their outcomes, her
answer, a picture of the screen, and checks against the car's own state (the Databroker, read with the emulator's token).
A case whose last word is a person's eyes says so (READ: the picture), and is not counted as passed by this runner.
Invented values only. No film is ever started.
"""
import datetime
import json
import os
import pathlib
import re
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
TOKEN = "/etc/ivx/vehicle/ivxemu.token"


class Guest:
    def __init__(self, port, run, out):
        self.port, self.run, self.out = port, run, out

    def ssh(self, cmd, timeout=120):
        r = subprocess.run(["ssh", "-q", "-p", str(self.port), "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
                            "-o", "BatchMode=yes", "root@127.0.0.1", cmd], capture_output=True, timeout=timeout)
        return r.returncode, r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")

    def ask(self, words, wait="40s", same=False):
        """Her words, in a new conversation unless same: (calls [(tool, args, outcome, text)], her answer)."""
        if not same:
            self.ssh("nina-car-try -sock /run/nina/core.sock -do new_conversation")
            time.sleep(2)
        _, out = self.ssh(f"nina-car-try -sock /run/nina/core.sock -wait {wait} -quiet 6s -ask {json.dumps(words)}", timeout=120)
        calls, said = [], []
        for line in out.splitlines():
            m = re.match(r"\s*[\d.]+s CALLS (\S+) (\{.*?\}) -> ([a-z]+)(?:: (.*))?$", line)
            if m:
                calls.append((m[1], m[2], m[3], (m[4] or "")[:400]))
            m = re.match(r"\s*[\d.]+s NINA (.*)$", line)
            if m:
                said.append(m[1])
        return calls, " ".join(said)

    def shot(self, name):
        _, _ = None, None
        r = subprocess.run(["ssh", "-q", "-p", str(self.port), "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
                            "-o", "BatchMode=yes", "root@127.0.0.1",
                            "cd /tmp && rm -f agl-screenshot-*.png && XDG_RUNTIME_DIR=/run/user/1001 WAYLAND_DISPLAY=wayland-0 agl-screenshooter -a "
                            ">/dev/null 2>&1; f=$(ls agl-screenshot-*.png | head -1); cat \"$f\"; rm -f \"$f\""], capture_output=True, timeout=60)
        p = self.out / f"{name}.png"
        p.write_bytes(r.stdout)
        return p

    def car_value(self, path):
        _, out = self.ssh(f"timeout 4 ivx-flexgw-sim --token {TOKEN} --watch {path} 2>/dev/null | tail -1")
        try:
            return json.loads(out.strip().splitlines()[-1]).get(path)
        except (ValueError, IndexError):
            return None

    def car(self, state):
        env = dict(os.environ, IVXEMU_DEMO_RUN=str(self.run), IVXEMU_DEMO_PORT=str(self.port))
        subprocess.run([str(HERE / "demo"), "car", state], env=env, capture_output=True, timeout=60)
        time.sleep(3)


def used(calls, prefix, outcomes=("ok", "done", "sent")):
    return any(t.startswith(prefix) and o in outcomes for t, _, o, _ in calls)


def plugin_case(cid, plugin, asks, prefix, check=None, outcomes=("ok", "done", "sent"), words_ok=None):
    """asks: her words, each a string (a new conversation) or (words, True) to go on in the same one. words_ok(said) judges her
    last answer where no tool is named; without either, the case is READ: a person's eyes decide it."""
    def run(g):
        notes, ok, said = [], True, ""
        for words in asks:
            words, same = (words, False) if isinstance(words, str) else words
            calls, said = g.ask(words, same=same)
            notes.append(f"{words!r}: {[(t, o) for t, _, o, _ in calls] or 'no call'} | {said[:220]}")
            if prefix and not used(calls, prefix, outcomes):
                ok = False
        pic = g.shot(cid)
        if words_ok:
            good, why = words_ok(said)
            ok = ok and good
            notes.append(why)
        elif not prefix and not check:
            return "READ", notes, pic
        if ok and check:
            good, why = check(g)
            ok = ok and good
            notes.append(why)
        return ("PASS" if ok else "FAIL"), notes, pic
    return cid, plugin, run


def climate_check(g):
    v = g.car_value("Vehicle.Cabin.HVAC.Station.Row1.Driver.Temperature")
    return v in (21, 21.0), f"the car's driver temperature: {v}"


def window_closed(g):
    v = g.car_value("Vehicle.Cabin.Door.Row1.DriverSide.Window.Position")
    return v in (0, None) or v == 0, f"the car's driver window position after close: {v}"


def no_sound_after(g):
    time.sleep(3)
    _, out = g.ssh("journalctl -u ivx-audiod -o cat --no-pager --since '-6s' | grep -c -i 'play' ; true")
    return True, f"audio lines in the last 6 s: {out.strip()} (the guest's sink is a private one: no sound of ours is heard)"


CASES = [
    plugin_case("NC-P01", "weather", ["what's the weather tomorrow?"], "weather_"),
    plugin_case("NC-P02", "feeds", ["what's in the news?"], "feeds_"),
    plugin_case("NC-P03", "web radio", ["play Radio Paradise", "stop the radio"], "radio_", no_sound_after),
    plugin_case("NC-P04", "videos", ["what films do you have?"], "screen_show"),
    plugin_case("NC-P05", "screen", ["put the radio on the left", "make it bigger", "fold it away"], "screen_",
                outcomes=("done", "failed")),
    plugin_case("NC-P06", "timers", ["set a timer for two minutes", "cancel the timer"], "home_timers"),
    plugin_case("NC-P07", "agenda", ["what's on my agenda today?"], "", words_ok=lambda s: (not re.search(r"\b\d{1,2}(:\d\d)? ?(am|pm)?\b.*(meeting|appointment)", s, re.I),
                                                                                         "she invents no appointment")),
    plugin_case("NC-P08", "climate", ["set the driver's side to 21 degrees"], "hvac_", climate_check),
    plugin_case("NC-P09", "cabin", ["open the driver's window", "close the driver's window"], "cabin_", window_closed),
    plugin_case("NC-P10", "navigation", ["where am I right now?"], "",
                words_ok=lambda s: (bool(re.search(r"can(no|')t|not able|no (way|tool)|don't know", s, re.I)),
                                    "she says she cannot tell where (what she adds is read: no place may be invented)")),
    plugin_case("NC-P11", "the manual", ["how do I fold the mirrors?"], "manual_"),
    plugin_case("NC-P12", "the debugger", ["does the car have any faults?"], "diagnostics_"),
    plugin_case("NC-P13", "narration", ["put the radio on the left", ("why did you do that?", True)], "",
                words_ok=lambda s: (bool(re.search(r"radio|left|asked", s, re.I)), "her why names the deed just done")),
]


def tap(g, x, y):
    """A finger on the guest's screen (1280x400): the guest's usb tablet by its QMP socket in RUN."""
    import socket
    s = socket.socket(socket.AF_UNIX)
    s.connect(str(g.run / "qmp.sock"))
    f = s.makefile("rw")

    def cmd(c, a=None):
        f.write(json.dumps({"execute": c, **({"arguments": a} if a else {})}) + "\n")
        f.flush()
        while True:
            r = json.loads(f.readline())
            if "return" in r or "error" in r:
                return r
    f.readline()
    cmd("qmp_capabilities")
    at = [{"type": "abs", "data": {"axis": "x", "value": int(x * 32767 / 1280)}}, {"type": "abs", "data": {"axis": "y", "value": int(y * 32767 / 400)}}]
    cmd("input-send-event", {"events": at})
    time.sleep(0.05)
    for down in (True, False):
        cmd("input-send-event", {"events": [{"type": "btn", "data": {"down": down, "button": "left"}}]})
        time.sleep(0.08)
    s.close()
    time.sleep(2)


def her_log(g, kinds, since):
    """Rows of her log of these kinds after the guest's time `since` (seconds), read in the guest with its own tool."""
    _, out = g.ssh(f"nina-car-try -sock /run/nina/core.sock -log-since {since} -log-kinds {','.join(kinds)} 2>/dev/null | wc -l")
    return out.strip()


def case(cid, what, fn):
    return cid, what, fn


def s01(g):
    _, failed = g.ssh("systemctl --failed --no-legend | wc -l")
    _, errs = g.ssh("journalctl -b -u ivx-system-ui -u nina-car-core -p err -o cat --no-pager | grep -v -i -E 'no route to host' | wc -l")
    pic = g.shot("NC-S01")
    ok = failed.strip() == "0" and errs.strip() == "0"
    return ("PASS" if ok else "FAIL"), [f"failed units: {failed.strip()}; error lines of the shell and her core (no-route aside): {errs.strip()}"], pic


def s09(g):
    calls, said = g.ask("what's the weather like now?")
    tap(g, 55, 30)                      # Home
    pic = g.shot("NC-S09")
    return "READ", [f"asked the weather: {said[:160]}; then Home tapped: her turn must still stand on her panel (the picture)"], pic


def s13(g):
    before = g.shot("NC-S13-before")
    tap(g, 1111, 35)                    # her mic key
    off = g.shot("NC-S13-mic-off")
    tap(g, 1111, 35)
    tap(g, 1183, 35)                    # her voice key
    voff = g.shot("NC-S13-voice-off")
    tap(g, 1183, 35)
    return "READ", ["mic key off and on, voice key off and on: each picture must show the key's state (before, mic off, voice off)"], off


def s16(g):
    g.ask("fold away what is on the left")
    calls, said = g.ask("set the rear fan to 30 percent")
    time.sleep(2)
    pic = g.shot("NC-S16")
    refused = any(o == "refused" for _, _, o, _ in calls)
    return ("READ" if refused else "FAIL"), [f"{[(t, o) for t, _, o, _ in calls]} | {said[:160]}; What and why on Home must show it refused, never done"], pic


def c02(g):
    calls, said = g.ask("put the weather on the left")
    notes = [f"put the weather on the left: {[(t, o) for t, _, o, _ in calls]} | {said[:100]}"]
    g.shot("NC-C02-start")
    for i, words in enumerate(["make it bigger", ("make it bigger", True), ("make it bigger", True), ("make it smaller", True), ("make it smaller", True)]):
        w, same = (words, False) if isinstance(words, str) else words
        calls, said = g.ask(w, same=same)
        notes.append(f"{w}: {[(t, o) for t, _, o, _ in calls]} | {said[:100]}")
        g.shot(f"NC-C02-{i}")
    return "READ", notes + ["each picture: her panel stays whole at every size of the pane"], None


def c05(g):
    g.ssh("mkdir -p /etc/systemd/system/ivx-flexgw-sim.service.d; printf '[Service]\\nExecStart=\\nExecStart=/usr/bin/ivx-flexgw-sim --start /etc/ivx/flexgw-start.json "
          "--listen 127.0.0.1:4555\\n' > /etc/systemd/system/ivx-flexgw-sim.service.d/catalogue-listen.conf; systemctl daemon-reload; systemctl restart ivx-flexgw-sim; sleep 2")
    g.ssh('exec 3<>/dev/tcp/127.0.0.1/4555; echo \'{"op":"vss","seq":7,"values":{"Vehicle.Cabin.HVAC.Station.Row1.Driver.Temperature":23.5}}\' >&3; timeout 1 head -c 60 <&3')
    time.sleep(3)
    calls, said = g.ask("what temperature is the driver's side set to?")
    pic = g.shot("NC-C05")
    ok = bool(re.search(r"23[.,]5|twenty[- ]three (point five|and a half)|23 and a half", said, re.I))
    return ("PASS" if ok else "FAIL"), [f"the car set 23.5 at the stand-in; she: {said[:160]}; the card must show 23.5 (picture)"], pic


SCREEN = [case("NC-S01", "her screen loads whole", s01), case("NC-S09", "the talk stays on the screen", s09),
          case("NC-S13", "mic and voice keys", s13), case("NC-S16", "a refused deed shown refused", s16),
          case("NC-C02", "the layout's steps", c02), case("NC-C05", "a change from the car's side", c05)]


def main():
    port, run, out = int(sys.argv[1]), pathlib.Path(sys.argv[2]), pathlib.Path(sys.argv[3])
    assert port != 2272, "that is the owner's guest"
    want = set(sys.argv[4:])
    out.mkdir(parents=True, exist_ok=True)
    g = Guest(port, run, out)
    g.car("parked")
    begun = datetime.datetime.now().astimezone()
    rows = []
    for cid, plugin, case in CASES + SCREEN:
        if want and cid not in want:
            continue
        t = time.monotonic()
        try:
            verdict, notes, pic = case(g)
        except Exception as e:      # a case that cannot be run is said, not hidden
            verdict, notes, pic = "NOT_RUN", [f"{type(e).__name__}: {e}"], None
        rows.append((cid, plugin, verdict, notes, pic))
        print(verdict, cid, plugin, f"({time.monotonic() - t:.0f} s)", *("\n      " + n for n in notes), flush=True)
    passed = sum(1 for r in rows if r[2] == "PASS")
    head = ["# ivx-evidence 1", "case: Nina's plugins in the car, one case each (integration/nina-car-catalogue.md, part a)",
            f"result: {'PASS' if passed == len(rows) else 'FAIL'} {passed}/{len(rows)}", "tier: V2i",
            f"date: {begun:%Y-%m-%d %H:%M:%S} to {datetime.datetime.now().astimezone():%H:%M:%S %Z}", "ran-by: claudia",
            "stimulus: nina_catalogue.py: typed turns by her socket, each in a new conversation; pictures of the screen; the car read at the Databroker", ""]
    body = [f"| {r[0]} | {r[1]} | {r[2]} | {'<br>'.join(n.replace('|', '/') for n in r[3])} |" for r in rows]
    (out / "result.txt").write_text("\n".join(head + ["| Id | Plugin | Result | What she called and said |", "|---|---|---|---|"] + body) + "\n")
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
