#!/usr/bin/env python3
"""The layout tips' cases (ivx-docs IVX-HMI 20.11c, the owner's word of 26 December 2026): where a plugin opens, judged by
the rectangles that ivx-system-ui reports and by the view's name, never by comparing pictures. One picture per case is kept
for the owner's eyes.

    python3 layout_cases.py RUN --port P --out DIR [--case 1 2 ...] [--nina open small] [--films]

RUN is a running guest's folder (its qmp.sock); P its ssh port. The command starts and stops no guest. It is a person with
a finger and keys: taps by the guest's usb tablet, two fingers on the left pane by F8 and F9 of the dials' stand-in
(ivx-hmi dials/README.md), and a word to Nina by her own try tool. F8 and F9 prove the step, not the hand: case 6 plays two
real fingers (Ctrl and a drag, which the stand-in turns into a two-finger touch) on the left window and on Nina.

The report (ivx-plugin, 26 December): journalctl -u ivx-system-ui, the newest line after the opening that begins
"ivx-system-ui: layout ", then JSON on the same line:
    {"left": {"app", "step", "rect"} | null, "middle": {"app", "rect", "view"?} | null, "nina": {"open", "rect" | null}}
rect is x, y, width, height on the 1280x400 screen, measured. The view's name is the property `view` of the plugin's root
item ("simple" | "full"); without it the key is missing.

Until the placing is built (ivx-hmi main) the cases are red, and that is right: no line is written yet.

Films: case 3 and 8 need one of Nina's own stored films, case 5 only the placing of a YouTube film; each for a few seconds,
then stopped and closed. The owner said yes on 26 December (by ivx-controller), in one's own guest without a window or
sound. A film is loaded only with --films (the standing rule is that nobody loads a film; it is lifted only by the owner's
word). Without it cases 3 and 5 are NOT RUN, and case 3r has the radio on the left, which by design v2 (26 December) a tip
'full' folds away while it plays on, and which is back when Climate is closed.
"""
import argparse, json, os, pathlib, sys, time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import nina_catalogue as n

W = 1280
NINA = 370
CLIMATE = ("hvac", "climate")           # the plugin's name as the shell gives it
NAV = ("navigation",)
RADIO = ("web-radio", "radio")
TOP = 62                                # the tabs above the middle

# Where the Home cards are, per Nina's size: measured from Home's picture of the base image; when the cards move, a miss
# shows as "Climate did not open" and in the case's picture.
CARD = {"open": {"climate": (680, 166), "radio": (230, 166)},
        "small": {"climate": (956, 166), "radio": (323, 166)}}
NINA_SMALL = (1243, 34)                 # her minus, with her open
NINA_OPEN = (1170, 31)                  # her sign, with her small and the left free (beside the clock; 0b84125)
NINA_SIGN_BESIDE_CLOCK = (1170, 31)
NINA_SIGN_CORNER = (1247, 31)           # her sign when a left window has all the width
HOME_TAB = (67, 30)
# Where a finger holds Climate's driver temperature in its full view, per Nina's size (measured on the built image)
HOLD = {"open": (150, 230), "small": (200, 230)}
# The left window's own corner button (its fold, the mirror of Nina's) and its cross, per Nina's size and the window's step
# (measured on the built image: until then these are the design's places, the top corners of the left window)
CORNER = {("open", 1): (430, 20), ("small", 1): (615, 20), ("open", 2): (885, 20), ("small", 2): (1255, 20)}
CROSS = {("open", 1): (400, 20), ("small", 1): (585, 20), ("open", 2): (855, 20), ("small", 2): (1225, 20)}
TEMP = "Vehicle.Cabin.HVAC.Station.Row1.Driver.Temperature"


class Fail(Exception):
    pass


class Stop(Exception):
    """The guest is to be kept as it is: the run ends at once."""


# The oracle: revisor's model of 20.11e (ivx-docs design/IVX-HMI/layout-model/layout_model.py), the owner's choice of
# 26 December. Each act of a case is also given to the model as its event; after each act the shell's line is compared
# with the model's screen. The model is read from --model or IVX_LAYOUT_MODEL; without it these checks are not made.
SHELL_TO_MODEL = {"navigation": "nav", "hvac": "climate", "climate": "climate", "web-radio": "radio", "radio": "radio",
                  "videos": "film", "youtube": "film", "cabin-management": "cabin", "cabin": "cabin", "weather": "weather",
                  "home": "home"}
WORD_EVENTS = (("show the navigation", ("open", "nav")), ("open the climate", ("open", "climate")),
               ("close the climate", ("close", "climate")), ("play the radio", ("open", "radio")),
               ("put the radio on the left", ("open", "radio")), ("stop the radio", ("close", "radio")),
               ("show the weather", ("open", "weather")), ("close the weather", ("close", "weather")),
               ("open the cabin", ("open", "cabin")), ("close the cabin", ("close", "cabin")),
               ("play one of your own films", ("open", "film")), ("youtube film", ("open", "film")),
               ("stop the film", ("close", "film")), ("end the route", ("close", "nav")),
               ("fold away what is on the left", ("corner", None)))
ACT_EVENTS = (("climate's card", ("open", "climate")), ("(f9)", ("left", 1)), ("(f8)", ("left", -1)),
              ("to the right on the left window", ("left", 1)), ("to the left on the left window", ("left", -1)),
              ("to the right on nina", ("nina", 0)), ("on her sign", ("nina", 1)), ("corner button", ("corner", None)),
              ("its cross", ("close", "HOLDER")), ("making nina small", ("nina", 0)), ("making nina open", ("nina", 1)))


def load_model(path):
    if not path or not pathlib.Path(path).is_file():
        return None
    import importlib.util
    spec = importlib.util.spec_from_file_location("layout_model", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.CAST.setdefault("cabin", dict(m.CAST["climate"]))         # the product's list: Cabin is a full view, as Climate
    return m


def shown_of(line):
    """The shell's line in the model's terms: (holder, left width, top, middle width, nina width)."""
    left, mid, nina = line.get("left") or {}, line.get("middle") or {}, line.get("nina") or {}
    return (SHELL_TO_MODEL.get(left.get("app"), left.get("app")) if left else None, rect(left)[2] if left else 0,
            SHELL_TO_MODEL.get(mid.get("app"), mid.get("app")) if mid else None, rect(mid)[2] if mid else 0,
            rect(nina)[2] if nina and nina.get("rect") else 0)


class Layout:
    def __init__(self, g):
        self.g = g

    def now(self):
        return float(self.g.ssh("date +%s.%N")[1].strip())

    def line(self, since=None, wait=8.0):
        """The newest layout line written after `since` (host clock of the guest); None if none came in `wait` seconds."""
        end = time.time() + wait
        while True:
            q = f"--since @{since:.3f}" if since else "-n 400"
            _, out = self.g.ssh(f"journalctl -u ivx-system-ui {q} -o cat --no-pager | grep '^ivx-system-ui: layout ' | tail -1")
            out = out.strip()
            if out:
                try:
                    return json.loads(out[len("ivx-system-ui: layout "):])
                except ValueError:
                    raise Fail(f"a layout line that is not JSON: {out[:200]}")
            if time.time() > end:
                return None
            time.sleep(0.5)

    def first(self, since, wait=8.0, burst=1.5):
        """The layout the act gave: the first line after `since` and those within `burst` seconds of it, the last of them;
        never a later line (a way back after T comes ten seconds later and is another event). None if none came."""
        end = time.time() + wait
        while True:
            _, out = self.g.ssh(f"journalctl -u ivx-system-ui --since @{since:.3f} -o short-unix --no-pager | grep 'ivx-system-ui: layout '")
            rows = []
            for row in out.strip().splitlines():
                try:
                    ts = float(row.split()[0])
                    rows.append((ts, json.loads(row[row.index("ivx-system-ui: layout ") + len("ivx-system-ui: layout "):])))
                except (ValueError, IndexError):
                    continue
            if rows:
                t0 = rows[0][0]
                if time.time() > end or (self.now() - t0) > burst:
                    return [r for ts, r in rows if ts - t0 <= burst][-1]
            elif time.time() > end:
                return None
            time.sleep(0.5)

    def count(self, since):
        """How many layout lines the shell wrote after `since`."""
        out = self.g.ssh(f"journalctl -u ivx-system-ui --since @{since:.3f} -o cat --no-pager | grep -c '^ivx-system-ui: layout '")[1]
        return int(out.strip() or 0)

    def settled(self, since, what):
        got = self.line(since)
        if got is None:
            raise Fail(f"no layout line after {what} (the report is not on this image yet, or nothing changed)")
        return got


def width(nina_open):
    return W - NINA if nina_open else W


def app(win):
    return (win or {}).get("app")


def rect(win):
    return (win or {}).get("rect")


def back_s(line):
    """T, the seconds the way back waits, as the shell says it (top level of the line); None when it does not say."""
    return (line or {}).get("back_s")


def always(before, after, checks, opened):
    """Always true (ivx-controller): nothing overlaps, the width is filled, no opening removes a window or changes Nina."""
    rs = [(k, rect(after.get(k))) for k in ("left", "middle", "nina") if rect(after.get(k))]
    for i, (a, ra) in enumerate(rs):
        for b, rb in rs[i + 1:]:
            ov = min(ra[0] + ra[2], rb[0] + rb[2]) - max(ra[0], rb[0])
            ovy = min(ra[1] + ra[3], rb[1] + rb[3]) - max(ra[1], rb[1])
            checks.append((f"{a} and {b} do not overlap", ov <= 0 or ovy <= 0, f"{ra} {rb}"))
    filled = sum(r[2] for k, r in rs)
    checks.append(("the width is filled", filled == W, f"{filled} of {W}: {dict(rs)}"))
    checks.append(("Nina unchanged by the opening", after.get("nina") == before.get("nina"), f"{before.get('nina')} -> {after.get('nina')}"))
    checks.append(("the line says T (back_s)", isinstance(back_s(after), (int, float)), "no back_s"))
    if app(before.get("left")) and opened != "fold":
        checks.append((f"{app(before['left'])} still on the left", app(after.get("left")) == app(before["left"]), f"{after.get('left')}"))


def middle_is(after, apps, w, x, view, checks, what="Climate"):
    m = after.get("middle")
    checks.append((f"{what} in the middle", app(m) in apps, f"{m}"))
    if m and rect(m):
        r = rect(m)
        checks.append((f"{what} is {w} wide at x {x}", (r[0], r[2]) == (x, w), f"{r}"))
    if view:
        checks.append((f"{what} shows its {view} view", (m or {}).get("view") == view, f"view {(m or {}).get('view', 'not said')}"))


class Cases:
    def __init__(self, g, out, films, model=None):
        self.g, self.out, self.films, self.L = g, out, films, Layout(g)
        self.notes = []
        self.M, self.ms, self.agree_checks = model, None, []

    def model(self, ev):
        """Give the model the event of an act (unknown acts are not given; a refused event changes nothing there)."""
        if not self.M or self.ms is None or ev is None:
            return
        if ev[1] == "HOLDER":
            ev = (ev[0], self.M.phi(self.ms)["holder"])
        n = self.M.step(self.ms, ev)
        self.ms = n if n is not None else self.ms

    def agree(self, line, what):
        """The shell's line against the model's screen after `what`."""
        if not self.M or self.ms is None or not line:
            return
        e = self.M.phi(self.ms)
        lw, mw, nw = e["rect"]
        want = (e["holder"] if e["left"] else None, lw, e["top"] if mw else None, mw, nw)
        got = shown_of(line)
        self.agree_checks.append((f"after {what}: the screen is the model's (20.11e)", got == want,
                                  f"shell {got}, model {want} (holder, left w, top, middle w, nina w)"))

    # --- a person's means ---
    def tap(self, xy):
        n.tap(self.g, *xy)

    def _key(self, qcode):
        import socket
        s = socket.socket(socket.AF_UNIX)
        s.connect(str(self.g.run / "qmp.sock"))
        f = s.makefile("rw")
        f.readline()
        for c in ({"execute": "qmp_capabilities"}, {"execute": "send-key", "arguments": {"keys": [{"type": "qcode", "data": qcode}]}}):
            f.write(json.dumps(c) + "\n")
            f.flush()
            while "return" not in (r := json.loads(f.readline())) and "error" not in r:
                pass
        s.close()
        time.sleep(1.5)

    def swipe(self, x1, x2, y=230):
        """Two real fingers: Ctrl held and the tablet dragged, which the dials' stand-in plays as two fingers on its own touch
        screen (ivx-hmi dials/README.md, Drag.hh), recognised from movement by the shell like any hand."""
        import socket
        s = socket.socket(socket.AF_UNIX)
        s.connect(str(self.g.run / "qmp.sock"))
        f = s.makefile("rw")
        f.readline()

        def cmd(c, a=None):
            f.write(json.dumps({"execute": c, **({"arguments": a} if a else {})}) + "\n")
            f.flush()
            while "return" not in (r := json.loads(f.readline())) and "error" not in r:
                pass

        def ev(*e):
            cmd("input-send-event", {"events": list(e)})

        def at(x):
            ev({"type": "abs", "data": {"axis": "x", "value": int(x * 32767 / W)}},
               {"type": "abs", "data": {"axis": "y", "value": int(y * 32767 / 400)}})
        cmd("qmp_capabilities")
        ev({"type": "key", "data": {"down": True, "key": {"type": "qcode", "data": "ctrl"}}})
        time.sleep(0.1)
        at(x1)
        ev({"type": "btn", "data": {"down": True, "button": "left"}})
        for i in range(1, 21):
            time.sleep(0.02)
            at(x1 + (x2 - x1) * i / 20)
        time.sleep(0.08)
        ev({"type": "btn", "data": {"down": False, "button": "left"}})
        ev({"type": "key", "data": {"down": False, "key": {"type": "qcode", "data": "ctrl"}}})
        s.close()
        time.sleep(2)

    def word(self, words):
        calls, said = self.g.ask(words)
        low = words.lower()
        self.model(next((ev for k, ev in WORD_EVENTS if k in low), None))
        return calls, said

    def act(self, what, fn, may_stay=False):
        """Do `fn` and give the layout before and the one that settled after it. With may_stay (a swipe) no new line means
        nothing changed, which the case then judges; otherwise it stops the case."""
        before = self.L.line() or {}
        t = self.L.now()
        fn()
        if not what.startswith("'"):                     # a word gives its event in word()
            low = what.lower()
            self.model(next((ev for k, ev in ACT_EVENTS if k in low), None))
        after = self.L.first(t)
        if after is None:                                # nothing moved: the screen is as it was, and is judged so
            after = before
            if not may_stay:
                self.notes.append(f"no layout line after {what}: taken as unchanged")
        self.agree(after, what)
        return before, after

    # --- the screen to begin from ---
    def nina_shown(self):
        """Nina open or small by the guest's own words: the shell writes 'ivx-nina started' when she is opened and 'ivx-nina
        terminated' when she is made small (her process runs only while she is open; 0b84125). The layout line does not follow
        her own minus and sign on that build (run 1, 26 December), so this is the witness, and the line is compared with it."""
        out = self.g.ssh("journalctl -u ivx-system-ui -o cat --no-pager | grep -E '^ivx-system-ui: ivx-nina (started|terminated)' | tail -1")[1]
        return out.strip().endswith("started")

    def clean(self, nina):
        """Home, nothing on the left, Nina as asked. The left by the shell's report; Nina by the screen (see nina_shown), and
        a line that disagrees with the screen is written down as such."""
        # nothing open, as the model begins: the shell started anew (Nina's size outlives it, 0b84125); the plugins' own
        # processes go on, their places in the layout do not
        self.g.ssh("systemctl restart ivx-system-ui")
        time.sleep(14)
        if self.L.line() is None:
            raise Fail("no layout line to begin from (the report is not on this image yet)")
        want = nina == "open"
        if self.nina_shown() != want:
            left = (self.L.line() or {}).get("left")
            t = self.L.now()
            self.tap(NINA_SMALL if not want else (NINA_SIGN_BESIDE_CLOCK if not left else NINA_SIGN_CORNER))
            time.sleep(4)
            if self.nina_shown() != want:
                if want:                                  # her sign refused: keep the guest as it is (ivx-controller)
                    sign = self.g.ssh(f"journalctl -u ivx-system-ui --since @{t:.3f} -o cat --no-pager | grep -c \"Nina's sign:\"")[1].strip()
                    raise Stop(f"her sign did not open her; lines 'Nina's sign:' after the tap: {sign or 0}. The run stops "
                               "here and nothing more is touched, for ivx-plugin to look")
                raise Fail(f"Nina is not {nina} on the screen after the tap")
        said = ((self.L.line() or {}).get("nina") or {}).get("open")
        if said != want:
            self.notes.append(f"the newest layout line says Nina open={said}, the screen shows her {nina}")
        if self.L.line().get("left"):
            raise Fail(f"the left is not free: {self.L.line().get('left')}")
        if self.M:
            self.ms = self.M.init()
            if not want:
                self.ms = self.M.run([("nina", 0)], self.ms)

    def left_with(self, words, apps, step=1):
        before, after = self.act(f"'{words}'", lambda: self.word(words))
        if app(after.get("left")) not in apps:
            raise Fail(f"{apps[0]} is not on the left after '{words}': {after.get('left')}")
        while (after.get("left") or {}).get("step") != step:
            k = "f9" if (after["left"].get("step") or 1) < step else "f8"
            _, after = self.act(f"two fingers ({k}) to step {step}", lambda: self._key(k))
        return after

    # --- the cases; each gives a list of (what, ok, seen) ---
    def c1(self, nina):
        """Left free, a tap on Climate's card on Home: the middle, all the width, the full view."""
        self.clean(nina)
        w = width(nina == "open")
        before, after = self.act("'open the climate'", lambda: self.word("open the climate"))
        c = []
        middle_is(after, CLIMATE, w, 0, "full", c)
        c.append(("the left stays free", not after.get("left"), f"{after.get('left')}"))
        always(before, after, c, "climate")
        return c

    def c2(self, nina):
        """Navigation on the left: the same tap gives Climate half in the middle, its simple view; navigation stays with its size."""
        self.clean(nina)
        w = width(nina == "open")
        nav = self.left_with("show the navigation on the left", NAV, 1)
        self.tap(HOME_TAB)
        before, after = self.act("'open the climate'", lambda: self.word("open the climate"))
        c = []
        middle_is(after, CLIMATE, w // 2, w // 2, "simple", c)
        c.append(("navigation keeps its place and size", rect(after.get("left")) == rect(nav.get("left")),
                  f"{rect(nav.get('left'))} -> {rect(after.get('left'))}"))
        always(before, after, c, "climate")
        return c

    def c3(self, nina, film=True):
        """A film on the left: as 2; then two fingers fold it, Climate has all the width, the full view, not closed."""
        if film and not self.films:
            return None
        self.clean(nina)
        w = width(nina == "open")
        if film:
            self.left_with("play one of your own films on the left", ("videos",), 1)
        else:
            self.left_with("put the radio on the left", RADIO, 1)
        self.tap(HOME_TAB)
        before, after = self.act("'open the climate'", lambda: self.word("open the climate"))
        c = []
        what = "the film" if film else "the radio"
        middle_is(after, CLIMATE, w // 2, w // 2, "simple", c)
        always(before, after, c, "climate")
        b2, a2 = self.act(f"two fingers folding {what} (f8)", lambda: self._key("f8"))
        c.append((f"{what} folded away", not a2.get("left"), f"{a2.get('left')}"))
        middle_is(a2, CLIMATE, w, 0, "full", c, "Climate after the fold")
        c.append(("Climate was not closed by the fold", app(a2.get("middle")) in CLIMATE, f"{a2.get('middle')}"))
        always(b2, a2, c, "fold")
        self.word("stop the film and close it")          # a few seconds only (the owner's word, 26 December)
        return c

    def c3r(self, nina):
        """The radio on the left (design v2, ivx-controller's answer to hvac's Q1, 26 December): a tip 'full' folds it, it plays
        on, Climate has all the width and its full view; Climate closed, the radio is back on the left."""
        self.clean(nina)
        w = width(nina == "open")
        radio = self.left_with("put the radio on the left", RADIO, 1)
        self.tap(HOME_TAB)
        before, after = self.act("'open the climate'", lambda: self.word("open the climate"))
        c = []
        c.append(("the radio folded away for Climate's tip", not after.get("left"), f"{after.get('left')}"))
        fo = after.get("folded") or {}
        c.append(("the line says the radio is folded and goes on (folded: app, active)", fo.get("app") in RADIO and fo.get("active") is True, f"{fo or 'no folded field'}"))
        middle_is(after, CLIMATE, w, 0, "full", c)
        c.append(("Nina unchanged by the opening", after.get("nina") == before.get("nina"), f"{before.get('nina')} -> {after.get('nina')}"))
        b2, a2 = self.act("'close the climate'", lambda: self.word("close the climate"))
        c.append(("Climate closed", app(a2.get("middle")) not in CLIMATE, f"{a2.get('middle')}"))
        c.append(("the radio back on the left as it was", (a2.get("left") or {}).get("app") in RADIO and rect(a2.get("left")) == rect(radio.get("left")),
                  f"{radio.get('left')} -> {a2.get('left')}"))
        always(b2, {**a2}, c, "fold")
        return c

    def c3w(self, nina):
        """The radio at 2 (all the width) and a tap on Climate's card (ivx-docs 2b21636): the radio says on_full: fold, so it is
        folded, not stepped to 1: Climate has all the width and its full view; Climate closed, the radio is back at 2."""
        self.clean(nina)
        w = width(nina == "open")
        radio = self.left_with("put the radio on the left", RADIO, 2)
        before, after = self.act("'open the climate'", lambda: self.word("open the climate"))
        c = [("the radio at 2 folded away for Climate's tip (on_full: fold), not stepped to 1", not after.get("left"), f"{after.get('left')}")]
        fo = after.get("folded") or {}
        c.append(("the line says the radio is folded and goes on (folded: app, active)", fo.get("app") in RADIO and fo.get("active") is True, f"{fo or 'no folded field'}"))
        middle_is(after, CLIMATE, w, 0, "full", c)
        c.append(("Nina unchanged by the opening", after.get("nina") == before.get("nina"), f"{before.get('nina')} -> {after.get('nina')}"))
        b2, a2 = self.act("'close the climate'", lambda: self.word("close the climate"))
        c.append(("the radio back as it was, at 2", (a2.get("left") or {}).get("app") in RADIO and (a2.get("left") or {}).get("step") == 2,
                  f"{radio.get('left')} -> {a2.get('left')}"))
        return c

    def c7(self, nina):
        """A finger that is down (20.11c): a finger held on Climate's temperature while a word to Nina opens Navigation. No layout
        line may come before the finger lifts, and the temperature sends nothing new; after the lift the layout follows."""
        self.clean(nina)
        self.act("'open the climate'", lambda: self.word("open the climate"))
        v0 = self.g.car_value(TEMP)
        self.press(HOLD[nina], True)
        t = self.L.now()
        try:
            self.word("show the navigation on the left")
            time.sleep(4)
            early = self.L.line(t, wait=1)
        finally:
            self.press(HOLD[nina], False)
        c = [("no layout line while the finger is down", early is None, f"{early}")]
        late = self.L.line(t, wait=10)
        c.append(("the layout follows when the finger lifts (navigation on the left)", app((late or {}).get("left")) in NAV, f"{late}"))
        time.sleep(3)
        count = self.L.count(t)
        c.append(("exactly one layout line after the lift (ivx-hmi UI-PR-10)", count == 1, f"{count} lines"))
        v1 = self.g.car_value(TEMP)
        c.append(("the temperature under the finger sent nothing new", v1 == v0, f"{v0} -> {v1}"))
        return c

    def press(self, xy, down):
        """A finger put down (or lifted) at xy by the guest's tablet, without the other half of a tap."""
        import socket
        s = socket.socket(socket.AF_UNIX)
        s.connect(str(self.g.run / "qmp.sock"))
        f = s.makefile("rw")
        f.readline()
        for cmd in ({"execute": "qmp_capabilities"},
                    {"execute": "input-send-event", "arguments": {"events": [
                        {"type": "abs", "data": {"axis": "x", "value": int(xy[0] * 32767 / W)}},
                        {"type": "abs", "data": {"axis": "y", "value": int(xy[1] * 32767 / 400)}}]}},
                    {"execute": "input-send-event", "arguments": {"events": [{"type": "btn", "data": {"down": down, "button": "left"}}]}}):
            f.write(json.dumps(cmd) + "\n")
            f.flush()
            while "return" not in (r := json.loads(f.readline())) and "error" not in r:
                pass
        s.close()

    def c8(self, nina):
        """A film on the left and Navigation opened (tip 'left'): Navigation takes the left, the film moves to the middle and plays
        on; it does not begin anew (its starts the same before and after the move). Only with --films."""
        if not self.films:
            return None
        self.clean(nina)
        w = width(nina == "open")
        film = self.left_with("play one of your own films on the left", ("videos",), 1)
        n0 = (film.get("left") or {}).get("starts")
        before, after = self.act("'show the navigation'", lambda: self.word("show the navigation"))
        c = [("Navigation takes the left", app(after.get("left")) in NAV, f"{after.get('left')}")]
        middle_is(after, ("videos",), w // 2, w // 2, None, c, "the film")
        n1 = (after.get("middle") or {}).get("starts")
        c.append(("the film did not begin anew (starts the same)", isinstance(n0, int) and n0 == n1, f"{n0} -> {n1}"))
        always(before, {**after}, c, "fold")
        self.word("stop the film and close it")
        return c

    # 20.11d, priorities for the left (ivx-docs eb91eb6): navigation 1, the radio and a film 2, others none. An opening never
    # takes the left from the same or a higher priority; a higher one with tip 'left' takes it and the former goes to the middle.
    def plays(self, win):
        """The plugin's own word that it goes on, on its window in the line (active), as the folded field has it."""
        return (win or {}).get("active") is True

    def c9(self, nina):
        """The owner's case: navigation on the left at its container, the radio asked for: navigation exactly where and as it
        was; the radio's card opened in the middle (W/2) and playing."""
        self.clean(nina)
        w = width(nina == "open")
        nav = self.left_with("show the navigation on the left", NAV, 1)
        before, after = self.act("'play the radio'", lambda: self.word("play the radio"))
        c = [("navigation exactly where and as it was", after.get("left") == nav.get("left"), f"{nav.get('left')} -> {after.get('left')}")]
        middle_is(after, RADIO, w // 2, w // 2, None, c, "the radio's card")
        c.append(("the radio plays in the middle (active)", self.plays(after.get("middle")), f"{after.get('middle')}"))
        always(before, after, c, "radio")
        self.word("stop the radio")
        return c

    def c10(self, nina):
        """The radio on the left, navigation started: navigation takes the left (priority 1 over 2); the radio goes to the
        middle as its card and plays on."""
        self.clean(nina)
        w = width(nina == "open")
        self.left_with("play the radio on the left", RADIO, 1)
        before, after = self.act("'show the navigation'", lambda: self.word("show the navigation"))
        c = [("navigation takes the left", app(after.get("left")) in NAV, f"{after.get('left')}")]
        middle_is(after, RADIO, w // 2, w // 2, None, c, "the radio's card")
        c.append(("the radio plays on in the middle (active)", self.plays(after.get("middle")), f"{after.get('middle')}"))
        c.append(("Nina unchanged by the opening", after.get("nina") == before.get("nina"), f"{before.get('nina')} -> {after.get('nina')}"))
        self.word("stop the radio")
        return c

    def c11(self, nina):
        """A film on the left, the radio asked for: the same priority, who was first stays: the film stays on the left, the
        radio's card in the middle. Only with --films."""
        if not self.films:
            return None
        self.clean(nina)
        w = width(nina == "open")
        film = self.left_with("play one of your own films on the left", ("videos",), 1)
        before, after = self.act("'play the radio'", lambda: self.word("play the radio"))
        c = [("the film stays on the left", app(after.get("left")) == app(film.get("left")) and rect(after.get("left")) == rect(film.get("left")),
              f"{film.get('left')} -> {after.get('left')}")]
        middle_is(after, RADIO, w // 2, w // 2, None, c, "the radio's card")
        always(before, after, c, "radio")
        self.word("stop the radio")
        self.word("stop the film and close it")
        return c

    def c12(self, nina):
        """Navigation at all the width (2), the radio asked for: navigation steps to its container for the opened card (cause a),
        and takes the width again after the way-back time T (back_s, read from the line) with nothing touched."""
        self.clean(nina)
        w = width(nina == "open")
        self.left_with("show the navigation on the left", NAV, 2)
        before, after = self.act("'play the radio'", lambda: self.word("play the radio"))
        c = [("navigation stepped to its container (1)", app(after.get("left")) in NAV and (after.get("left") or {}).get("step") == 1, f"{after.get('left')}")]
        middle_is(after, RADIO, w // 2, w // 2, None, c, "the radio's card")
        t = back_s(after)
        c.append(("the line says T (back_s)", isinstance(t, (int, float)), "no back_s"))
        if isinstance(t, (int, float)):
            back = self.L.line(self.L.now(), wait=t + 8)
            self.model(("quiet", None))
            self.agree(back, f"T ({t} s) untouched")
            c.append((f"navigation takes all the width again after T ({t} s), untouched", app((back or {}).get("left")) in NAV
                      and (back or {}).get("left", {}).get("step") == 2, f"{back}"))
        self.word("stop the radio")
        return c

    # Every opening, with navigation on the left at 1 and at 2: it stays on the screen (ivx-docs fcb6a3e: only the person's own
    # corner button, the cross or the end of the route take it off). (the word, the word that closes it again, films only)
    OPENINGS = (("open the climate", "close the climate", False), ("play the radio", "stop the radio", False),
                ("show the weather", "close the weather", False), ("open the cabin", "close the cabin", False),
                ("play one of your own films", "stop the film and close it", True),
                ("play a short YouTube film about the sea", "stop the film and close it", True))

    def c13(self, nina):
        """No opening takes navigation off the screen: for every opening, with navigation at its container and at all the width,
        it is on the left afterwards, at the step it had or at 1 (cause a), never folded or ended."""
        c = []
        for step in (1, 2):
            for words, close, film in self.OPENINGS:
                if film and not self.films:
                    continue
                self.clean(nina)
                self.left_with("show the navigation on the left", NAV, step)
                _, after = self.act(f"'{words}' with navigation at {step}", lambda: self.word(words))
                left = after.get("left") or {}
                c.append((f"navigation at {step} stays on the screen for '{words}'", app(left) in NAV and left.get("step") in (1, step),
                          f"{after.get('left')}"))
                self.word(close)
        return c

    def c14(self, nina):
        """Navigation off the screen only by the person's hand (ivx-docs fcb6a3e, the owner's word of 26 December):
        - its corner button folds it; it 'returns': with Home not touched it is back by itself after T, at the step it had;
        - its cross ends it: nothing of it on the left nor folded, and nothing else takes the left;
        - the end of the route, asked for by the person ('end the route'), takes it off as the cross does.
        A route ended by arriving needs the played car at the place; that is not in this case."""
        c = []
        for step in (1, 2):
            self.clean(nina)
            had = self.left_with("show the navigation on the left", NAV, step)
            _, a1 = self.act(f"navigation's corner button at {step}", lambda: self.tap(CORNER[(nina, step)]))
            fo = a1.get("folded") or {}
            c.append((f"the corner button at {step} folds navigation", not a1.get("left") and app(fo) in NAV, f"left {a1.get('left')}, folded {fo}"))
            t = back_s(a1)
            if isinstance(t, (int, float)):
                back = self.L.line(self.L.now(), wait=t + 8)
                self.model(("quiet", None))
                self.agree(back, f"T ({t} s) untouched")
                c.append((f"navigation folded at {step} is back by itself after T ({t} s), at the step it had",
                          app((back or {}).get("left")) in NAV and rect((back or {}).get("left")) == rect(had.get("left")), f"{(back or {}).get('left')}"))
            else:
                c.append(("the line says T (back_s)", False, "no back_s"))
        for how, act in (("its cross", lambda n=nina: self.tap(CROSS[(n, 1)])), ("'end the route'", lambda: self.word("end the route"))):
            self.clean(nina)
            self.left_with("show the navigation on the left", NAV, 1)
            _, a2 = self.act(how, act)
            fo = a2.get("folded") or {}
            c.append((f"{how} takes navigation off: not on the left, not folded", app(a2.get("left")) not in NAV and app(fo) not in NAV,
                      f"left {a2.get('left')}, folded {fo}"))
            c.append((f"nothing else takes the left after {how}", not a2.get("left"), f"{a2.get('left')}"))
        return c

    def c4(self, nina):
        """Navigation at 2 (all the width), Climate opened by a word: navigation steps to 1, Climate half in the middle."""
        self.clean(nina)
        w = width(nina == "open")
        self.left_with("show the navigation on the left", NAV, 2)
        before, after = self.act("'open the climate'", lambda: self.word("open the climate"))
        c = []
        c.append(("navigation stepped to 1", (after.get("left") or {}).get("step") == 1 and app(after.get("left")) in NAV, f"{after.get('left')}"))
        middle_is(after, CLIMATE, w // 2, w // 2, "simple", c)
        always({**before, "left": after.get("left")}, after, c, "climate")
        return c

    def c6(self, nina):
        """The hand itself (the owner's complaint was the swipe): two real fingers, sideways, on the left window and on Nina.
        Left window: right is one step larger, left one smaller, and back where it began. Nina: right makes her small; on her
        sign, left opens her again. Nina is only swiped in the run that begins with her open."""
        self.clean(nina)
        c = []
        start = self.left_with("show the navigation on the left", NAV, 1)
        lw = rect(start["left"])[2]
        b, a1 = self.act("two fingers to the right on the left window", lambda: self.swipe(lw * 0.3, lw * 0.9), may_stay=True)
        c.append(("the left window is one step larger by the hand", (a1.get("left") or {}).get("step") == 2, f"{a1.get('left')}"))
        lw2 = rect(a1.get("left"))[2] if rect(a1.get("left")) else lw
        b2, a2 = self.act("two fingers to the left on the left window", lambda: self.swipe(lw2 * 0.9, lw2 * 0.3), may_stay=True)
        c.append(("and one smaller again: back where it began", a2.get("left") == start.get("left") and a2.get("nina") == start.get("nina"),
                  f"{start.get('left')} -> {a2.get('left')}"))
        if nina == "open":
            b3, a3 = self.act("two fingers to the right on Nina", lambda: self.swipe(960, 1240), may_stay=True)
            time.sleep(2)
            c.append(("Nina is small by the hand (the screen)", not self.nina_shown(), "her panel still shown"))
            c.append(("the layout line follows: Nina small", (a3.get("nina") or {}).get("open") is False, f"{a3.get('nina')}"))
            sign = NINA_SIGN_CORNER if (a3.get("left") or {}).get("step") == 2 else NINA_SIGN_BESIDE_CLOCK
            b4, a4 = self.act("two fingers to the left on her sign", lambda: self.swipe(sign[0], sign[0] - 280, sign[1]), may_stay=True)
            time.sleep(2)
            c.append(("Nina is open again by the hand (the screen)", self.nina_shown(), "her panel not shown"))
            c.append(("the layout line follows: Nina open again", a4.get("nina") == start.get("nina"), f"{a4.get('nina')}"))
            c.append(("navigation kept its place through Nina's swipes", app(a4.get("left")) in NAV, f"{a4.get('left')}"))
        return c

    def c5(self, nina):
        """A YouTube film: with navigation on the left it opens in the middle; with the left free, on the left."""
        if not self.films:
            return None
        c = []
        w = width(nina == "open")
        self.clean(nina)
        self.left_with("show the navigation on the left", NAV, 1)
        before, after = self.act("'play a YouTube film'", lambda: self.word("play a short YouTube film about the sea"))
        middle_is(after, ("youtube", "videos"), w // 2, w // 2, None, c, "the film")
        c.append(("the line counts the film's starts (starts)", isinstance((after.get("middle") or {}).get("starts"), int), f"{after.get('middle')}"))
        c.append(("navigation stays on the left", app(after.get("left")) in NAV, f"{after.get('left')}"))
        always(before, after, c, "film")
        time.sleep(3)
        self.word("stop the film and close it")          # only the placing is asked for: a few seconds, then closed
        self.clean(nina)
        before, after = self.act("'play a YouTube film'", lambda: self.word("play a short YouTube film about the sea"))
        c.append(("with the left free the film opens on the left", app(after.get("left")) in ("youtube", "videos"), f"{after.get('left')}"))
        always(before, after, c, "film")
        time.sleep(3)
        self.word("stop the film and close it")
        return c


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("run", type=pathlib.Path)
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--out", type=pathlib.Path, required=True)
    p.add_argument("--case", nargs="*", default=["1", "2", "3", "3r", "3w", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "14"])
    p.add_argument("--nina", nargs="*", default=["open", "small"])
    p.add_argument("--films", action="store_true", help="load films (only by the owner's word)")
    p.add_argument("--model", default=os.environ.get("IVX_LAYOUT_MODEL"),
                   help="revisor's layout_model.py (ivx-docs design/IVX-HMI/layout-model/), the oracle; or IVX_LAYOUT_MODEL")
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    g = n.Guest(a.port, a.run, a.out)
    model = load_model(a.model)
    cs = Cases(g, a.out, a.films, model)
    lines, red = [f"# Layout tips (20.11c to 20.11e): {time.strftime('%Y-%m-%d %H:%M %Z')}, guest port {a.port}",
                  f"films: {'loaded (by the owner word)' if a.films else 'not loaded; 3 and 5 NOT RUN, 3r stands in'}",
                  f"oracle: {'the model of 20.11e, ' + str(a.model) if model else 'NONE: the screens are not compared with the model'}", ""], 0
    for cid in a.case:
        for nina in a.nina:
            name = f"case {cid}, Nina {nina}"
            try:
                checks = getattr(cs, "c" + cid)(nina)
            except Stop as e:
                lines += [f"## {name}: STOPPED", f"- {e}", ""]
                (a.out / "layout.txt").write_text("\n".join(lines) + "\n")
                print("\n".join(lines[-3:]))
                return 2
            except Fail as e:
                checks = [("could not go on", False, str(e))]
            except Exception as e:                        # a fault of this command, said as such
                checks = [("this command failed", False, f"{type(e).__name__}: {e}")]
            if checks is not None:
                checks = checks + cs.agree_checks
            cs.agree_checks, cs.ms = [], None
            if checks is None:
                lines.append(f"## {name}: NOT RUN (films not loaded)")
                continue
            pic = g.shot(f"case{cid}-nina-{nina}")
            bad = [c for c in checks if not c[1]]
            red += bool(bad)
            lines.append(f"## {name}: {'RED' if bad else 'GREEN'}  (picture {pic.name})")
            lines += [f"- {'PASS' if ok else 'FAIL'} {what}" + ("" if ok and "(20.11e)" not in what else f": {seen}") for what, ok, seen in checks]
            lines += [f"- NOTE {x}" for x in dict.fromkeys(cs.notes)]
            cs.notes.clear()
            lines.append("")
            print("\n".join(lines[-len(checks) - 3:]), flush=True)
            (a.out / "layout.txt").write_text("\n".join(lines) + "\n")      # after each case: a stop keeps what was seen
    lines.append(f"{red} red.")
    (a.out / "layout.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines[-1:]))
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main())
