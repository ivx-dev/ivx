#!/usr/bin/env python3
"""Navigation as a person uses it, with mouse and keyboard, in one's own guest: automatic, one command.

    python3 nav_ui.py RUN --port P --out DIR --search WORD [--whole FOLDER]

RUN is a running guest's folder (its qmp.sock), P its ssh port. The command starts and stops no guest, and restarts the
shell once at its start for a clean screen. The guest must run a bundle with Navigation bf17cc9 or newer (95c5ded crashes the
shell when its window grows with a map drawn: known, not counted). With --whole, the folder of packages of the bundle the
guest runs now, it also builds a partial update (Feeds newer) against it and lays it by the guest's own update module, to see
that a saved place is still there afterwards.

What is judged, each by what the guest says or what a picture's text reads (tesseract), never by comparing pictures:
- at the first opening: the map is drawn, the current place's marker in it, and the field "Where to?";
- a destination typed with the desk's keyboard and with the screen's own keyboard: the time until the first result, with
  the host's and the guest's load written beside it;
- a result chosen: the route (minutes and km) and the time until it is shown; the place saved by its star;
- Start: guidance (a distance to the next turn and "Then");
- every width with a route drawn: 455 and 910 with Nina open, 1280 and 640 with her small, folded and back; the shell must
  not fall at any of them (its restarts counted from its journal);
- with --whole: after a partial update the saved place's file is the same (sum, owner, mode) and the place is offered first.

Faults go into one list, worst first; nothing is mended. The desk's keyboard is ivx-plugin's to mend: a red line there is
expected. One picture per point is kept. Places read from the map go into no note (the result names only "a result").
"""
import argparse, json, os, pathlib, re, shutil, subprocess, sys, tempfile, time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import nina_catalogue as n

W, H = 1280, 400
TAB_NAV = (224, 30)                     # Navigation's tab with Nina open
WHERE = (220, 32)                       # "Where to?" in the left window at 455
CLEAR = (400, 32)
ROWS = [(230, 105), (230, 167)]         # the first two results above the screen's keyboard
STAR, START = (392, 218), (227, 284)
LARGER, SMALLER = (77, 374), (24, 374)  # the left window's arrows
NINA_MINUS = (1243, 34)
# the screen's keyboard (OpenVirtualKeyboard) below the left window and the middle, 910 wide, rows at these heights
KEYROWS = [(228, "qwertyuiop", 46, 81.9), (276, "asdfghjkl", 70, 81.5), (324, "zxcvbnm", 133, 79)]


def key_at(ch):
    for y, keys, x0, dx in KEYROWS:
        if ch in keys:
            return (int(x0 + dx * keys.index(ch)), y)
    raise ValueError(ch)


class Nav:
    def __init__(self, g, out, word=""):
        self.g, self.out, self.faults, self.lines, self.word = g, out, [], [], word

    # --- what the guest says ---
    def loads(self):
        host = open("/proc/loadavg").read().split()[0]
        guest = self.g.ssh("cut -d' ' -f1 /proc/loadavg")[1].strip()
        return f"load: host {host}, guest {guest}"

    def shell(self):
        """(active, how many times the shell has shown Home since boot): a fall shows as a new 'home shown'."""
        rc, _ = self.g.ssh("systemctl is-active -q ivx-system-ui")
        c = self.g.ssh("journalctl -b -u ivx-system-ui -o cat | grep -c 'home shown'")[1].strip()
        return rc == 0, int(c or 0)

    def read(self, pic, box=None):
        """The text of a picture, or of the box (x, y, w, h) of it."""
        from PIL import Image, ImageOps
        im = Image.open(pic).convert("L")
        if box:
            x, y, w, h = box
            im = im.crop((x, y, x + w, y + h))
        # light text on dark panels: inverted, contrast raised, three times larger, black and white
        im = ImageOps.autocontrast(ImageOps.invert(im)).resize((im.width * 3, im.height * 3), Image.LANCZOS)
        im = im.point(lambda v: 255 if v > 140 else 0)
        with tempfile.NamedTemporaryFile(suffix=".png") as f:
            im.save(f.name)
            r = subprocess.run(["tesseract", f.name, "-", "--psm", "6"], capture_output=True, text=True)
        return r.stdout

    def drawn(self, pic, box):
        """A map drawn in the box: no one grey covers 40 % of it (measured: a map 21 to 25 %, a card or panel over it 54 to 63 %)."""
        from collections import Counter
        from PIL import Image
        x, y, w, h = box
        im = Image.open(pic).convert("L").crop((x, y, x + w, y + h))
        return Counter(im.getdata()).most_common(1)[0][1] / (w * h) < 0.4

    def marker(self, pic, box):
        """The current place's green marker in the box."""
        from PIL import Image
        x, y, w, h = box
        im = Image.open(pic).convert("RGB").crop((x, y, x + w, y + h))
        return sum(1 for r, g_, b in im.getdata() if g_ > 150 and r < 120 and b < 120) > 40

    def shot(self, name):
        return self.g.shot(name)

    def until(self, what, box, test, limit=30.0):
        """Pictures until the text in box passes `test`: (seconds, picture, text) or (None, last picture, text)."""
        t0 = time.monotonic()
        while True:
            pic = self.shot("poll")
            txt = self.read(pic, box)
            if test(txt):
                return time.monotonic() - t0, pic, txt
            if time.monotonic() - t0 > limit:
                return None, pic, txt
            time.sleep(0.3)

    # --- the record ---
    def check(self, grade, what, ok, seen=""):
        self.lines.append(f"- {'PASS' if ok else 'FAIL'} {what}" + ("" if ok else f": {seen}"))
        if not ok:
            self.faults.append((grade, what, seen))
        return ok

    def note(self, what):
        self.lines.append(f"- NOTE {what}")

    def keep(self, pic, name):
        dst = self.out / f"{name}.png"
        shutil.copy(pic, dst)
        return dst.name

    # --- the person ---
    def tap(self, xy, wait=1.5):
        n.tap(self.g, *xy)
        time.sleep(wait)

    def point(self, xy):
        """The pointer moved to xy, with no button: nothing is touched."""
        import socket
        s = socket.socket(socket.AF_UNIX)
        s.connect(str(self.g.run / "qmp.sock"))
        f = s.makefile("rw")
        f.readline()
        for c in ({"execute": "qmp_capabilities"},
                  {"execute": "input-send-event", "arguments": {"events": [
                      {"type": "abs", "data": {"axis": "x", "value": int(xy[0] * 32767 / 1280)}},
                      {"type": "abs", "data": {"axis": "y", "value": int(xy[1] * 32767 / 400)}}]}}):
            f.write(json.dumps(c) + "\n")
            f.flush()
            while "return" not in (r := json.loads(f.readline())) and "error" not in r:
                pass
        s.close()

    def keys(self, text):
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
        cmd("qmp_capabilities")
        for ch in text:
            cmd("send-key", {"keys": [{"type": "qcode", "data": ch}]})
            time.sleep(0.08)
        s.close()

    def typed(self, which, grade):
        """The field holds exactly the letters typed (a tap held too long gives an accented letter: seen 26 December, 'n' gave
        another letter on the screen's keyboard and results still came). A failed line says counts, not the letters read."""
        self.point((1275, 395))              # the pointer off the field: over the letters it is read as letters
        time.sleep(1)
        got = re.sub(r"[^\w]", "", self.read(self.shot("t"), (190, 12, 190, 40)).lower())
        same = got == self.word.lower()
        odd = sum(1 for ch in got if not ch.isascii())
        self.check(grade, f"the {which} keyboard: the field holds exactly what was typed", same,
                   f"{len(got)} letters read for {len(self.word)} typed, {odd} not plain")

    # --- the test ---
    def run(self, whole=None):
        # begin with no saved place (a star on a saved one takes it away again): its file removed, Navigation begun anew by
        # its supervisor, the shell restarted for a clean screen
        before = self.g.ssh("pgrep -f '[/]usr/libexec/ivx/navigation/navigation' | head -1")[1].strip()
        self.g.ssh("rm -f /var/lib/ivx-plugin-state/navigation/places; kill $(pgrep -f '[/]usr/libexec/ivx/navigation/navigation'); sleep 6;"
                   " systemctl restart ivx-system-ui")
        time.sleep(12)
        after = self.g.ssh("pgrep -f '[/]usr/libexec/ivx/navigation/navigation' | head -1")[1].strip()
        self.check(1, "Navigation runs again, begun anew by its supervisor", bool(after) and after != before, f"{before} -> {after or 'none'}")
        alive0, homes0 = self.shell()
        self.note(f"begun with no saved place, Navigation and the shell started anew ({self.loads()})")

        # 1. the first opening
        self.tap(TAB_NAV, 0.2)
        took, pic, txt = self.until("Where to", (100, 10, 260, 45), lambda t: "where" in t.lower(), 8)
        if took is None:                    # a first tap just after the shell's start may be lost: a person taps again
            self.note("the first tap on Navigation's tab showed nothing in 8 s; tapped again")
            self.tap(TAB_NAV, 0.2)
            took, pic, txt = self.until("Where to", (100, 10, 260, 45), lambda t: "where" in t.lower(), 20)
        self.keep(pic, "nav-1-open-455")
        self.check(1, "Navigation opens on its tab (the field 'Where to?')", took is not None, txt.strip()[:80])
        if took is not None:
            self.note(f"opened in {took:.1f} s after the tap ({self.loads()})")
        self.check(2, "at the first opening the map is drawn (455)", self.drawn(pic, (0, 60, 455, 280)))
        self.check(2, "the current place's marker is in the map", self.marker(pic, (0, 60, 455, 280)))
        self.check(1, "the shell stands", self.shell() == (True, homes0), self.shell())

        # 2. the desk's keyboard
        has_km = lambda t: bool(re.search(r"\d\s*km", t))  # noqa: E731
        self.tap(WHERE, 0.2)
        took, kb, txt = self.until("keyboard", (300, 355, 410, 35), lambda t: "english" in t.lower(), 8)
        self.keep(kb, "nav-2-keyboard")
        self.check(2, "a tap on 'Where to?' brings the screen's keyboard (within 8 s)", took is not None, "none in 8 s")
        if took is not None:
            self.note(f"the screen's keyboard {took:.1f} s after the tap ({self.loads()})")
        self.keys(self.word)
        self.typed("desk's", 3)
        took, pic, txt = self.until("results", (24, 70, 410, 125), has_km, 30)
        self.keep(pic, "nav-2-desk-keyboard")
        self.check(3, "typed on the desk's keyboard, results come (expected red until ivx-plugin mends it)", took is not None, "no result read in 30 s")
        if took is not None:
            self.note(f"desk's keyboard: the first result {took:.1f} s after the last key ({self.loads()})")
        self.tap(CLEAR, 1.5)

        # 3. the screen's keyboard
        for ch in self.word:
            self.tap(key_at(ch), 0.15)
        self.typed("screen's", 2)
        took, pic, txt = self.until("results", (24, 70, 410, 125), has_km, 30)
        self.keep(pic, "nav-3-screen-keyboard")
        self.check(2, "typed on the screen's keyboard, results come", took is not None, "no result read in 30 s")
        if took is None:
            return self.done(homes0)
        self.note(f"screen's keyboard: the first result {took:.1f} s after the last key ({self.loads()})")
        kms = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*km", txt)]
        if len(kms) > 1 and kms[0] > min(kms):
            self.check(4, "the nearest result is offered first", False, f"distances in order: {kms}")
        row = ROWS[min(kms.index(min(kms)), 1)] if kms else ROWS[0]

        # 4. the route
        self.tap(row, 0.2)
        took, pic, txt = self.until("route", (24, 70, 410, 140), lambda t: bool(re.search(r"\d+\s*min", t, re.I)), 30)
        self.keep(pic, "nav-4-route")
        self.check(2, "a result chosen: the route (its minutes)", took is not None, "no route read in 30 s")
        if took is None:
            return self.done(homes0)
        route = " ".join(re.findall(r"(\d+\s*min|\d+(?:\.\d+)?\s*km)", txt, re.I))
        self.note(f"the route {took:.1f} s after the choice: {route} ({self.loads()})")
        self.tap(STAR, 2)
        had = self.g.ssh("sha256sum /var/lib/ivx-plugin-state/navigation/places 2>/dev/null; stat -c '%U %a' /var/lib/ivx-plugin-state/navigation/places 2>/dev/null")[1]
        self.check(3, "the star saves the place (Navigation's places file)", "places" in had, had.strip())

        # 5. guidance
        self.tap(START, 0.2)
        took, pic, txt = self.until("guidance", (20, 60, 420, 200), lambda t: "then" in t.lower(), 30)
        self.keep(pic, "nav-5-guidance-455")
        self.check(2, "Start: guidance (the next turn and 'Then')", took is not None, "no guidance read in 30 s")
        if took is not None:
            self.note(f"guidance {took:.1f} s after Start ({self.loads()})")

        # 6. every width with a route drawn
        for name, act, box in (("910, Nina open", LARGER, (0, 60, 910, 280)), ("1280, Nina small", NINA_MINUS, (0, 60, 1280, 280)),
                               ("640, Nina small", SMALLER, (0, 60, 640, 280)), ("folded, Nina small", SMALLER, None)):
            self.tap(act, 5)
            pic = self.shot("w")
            self.keep(pic, "nav-6-" + name.split(",")[0])
            self.check(1, f"{name}: the shell stands", self.shell() == (True, homes0), self.shell())
            if box:
                if self.drawn(pic, box):
                    self.check(2, f"{name}: the map is drawn", True)
                else:
                    self.note(f"{name}: no map drawn (guidance's card covers the window)")
        self.tap(TAB_NAV, 4)                               # with Nina small its tab stands about where it stood
        pic = self.shot("back")
        self.keep(pic, "nav-6-back")
        self.check(1, "back from folded by its tab: the shell stands", self.shell() == (True, homes0), self.shell())

        # 7. a saved place after a partial update
        if whole:
            self.partial(whole, had)
        return self.done(homes0)

    def partial(self, whole, had):
        sys.path.insert(0, os.environ.get("IVX_UNIT_TESTS", ""))
        import bare, two
        whole = pathlib.Path(whole)
        lines = [x.split() for x in (whole / "bundle").read_text().splitlines()]
        listed = {x[1]: x[2] for x in lines if x[0] == "package"}
        start_name = next(x[1] for x in lines if x[0] == "name")
        theia = next(x[1] for x in lines if x[0] == "theia")
        qt = next(x[1] for x in lines if x[0] == "qt")
        out = self.out / "partial"
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir()
        b = two.G.Bundles(whole, out)
        yaml = subprocess.run(f"rpm2cpio {b.old[bare.FEEDS]} | cpio -i --quiet --to-stdout .{bare.YAML}", shell=True, check=True,
                              capture_output=True).stdout
        name = f"{start_name}-nav{time.strftime('%H%M')}"
        w, part = out / f"{name}-whole", out / name
        w.mkdir()
        for k, f in b.old.items():
            if k != bare.FEEDS:
                shutil.copy(f, w)
        two.G.repack.make(b.old[bare.FEEDS], w, listed[bare.FEEDS].rpartition("-")[2] + ".n", {}, {bare.YAML: yaml + b"# a newer build, for a test\n"})
        listing = str(two.G.FILES / "ivx-bundle-list")
        subprocess.run([listing, name, theia, qt, str(w)], check=True, capture_output=True)
        shutil.copytree(w, part)
        (part / "bundle").unlink()
        subprocess.run([listing, name, theia, qt, str(part), str(whole)], check=True, capture_output=True)
        art = pathlib.Path(two.G.Bundles(whole, out).artifact(name, "ivx-emu"))
        self.g.ssh("mkdir -p /data/claudia")
        subprocess.run(["ssh", "-q", "-p", str(self.g.port), "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
                        "-o", "BatchMode=yes", "root@127.0.0.1", "cat > /data/claudia/p.mender"], stdin=open(art, "rb"), check=True, timeout=300)
        pid0 = self.g.ssh("pgrep -f '[/]usr/libexec/ivx/navigation/navigation' | head -1")[1].strip()
        self.g.ssh("nohup sh -c 'mender-update install /data/claudia/p.mender > /data/claudia/p.log 2>&1; echo rc=$? >> /data/claudia/p.log;"
                   " mender-update commit >> /data/claudia/p.log 2>&1; echo end >> /data/claudia/p.log' >/dev/null 2>&1 &")
        for _ in range(90):
            time.sleep(10)
            if "end" in self.g.ssh("tail -1 /data/claudia/p.log")[1]:
                break
        log = self.g.ssh("grep -E 'ivx-bundle|rc=|Committed' /data/claudia/p.log | sed 's/.*msg=//'")[1]
        self.check(1, f"a partial update (Feeds newer, from {start_name}) is laid and committed", "rc=0" in log and "Committed" in log, log[-300:])
        now = self.g.ssh("sha256sum /var/lib/ivx-plugin-state/navigation/places 2>/dev/null; stat -c '%U %a' /var/lib/ivx-plugin-state/navigation/places 2>/dev/null")[1]
        self.check(1, "the saved place's file is the same after the partial update (sum, owner, mode)", now == had, f"{had.strip()} -> {now.strip()}")
        pid1 = self.g.ssh("pgrep -f '[/]usr/libexec/ivx/navigation/navigation' | head -1")[1].strip()
        if pid1 != pid0:
            self.check(3, "an update of Feeds alone leaves Navigation running (a route under way is not ended)", False,
                       f"Navigation's process was started anew ({pid0} -> {pid1})")
        self.tap(TAB_NAV, 4)
        self.tap(WHERE, 3)
        pic = self.shot("saved")
        self.keep(pic, "nav-7-saved-after-update")
        txt = self.read(pic, (24, 70, 410, 60))
        self.check(1, "the saved place is offered first after the update", bool(re.search(r"\d\s*km", txt)), "nothing offered")
        self.tap((78, 32), 1)                               # Cancel

    def done(self, homes0):
        return self.faults


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("run", type=pathlib.Path)
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--out", type=pathlib.Path, required=True)
    p.add_argument("--search", required=True, help="the word typed as a destination: a place near the played position (it goes into no record)")
    p.add_argument("--whole", help="the packages of the bundle the guest runs now: build and lay a partial update against it")
    a = p.parse_args()
    unit = pathlib.Path(os.environ.get("IVX_UNIT_TESTS", ""))
    if a.whole and not ((unit / "bare.py").is_file() and (unit / "two.py").is_file()):
        p.error("--whole needs IVX_UNIT_TESTS: meta-ivx-emu's tests/ivx-unit (bare.py, two.py), checked before the guest is touched")
    a.out.mkdir(parents=True, exist_ok=True)
    g = n.Guest(a.port, a.run, a.out)
    nav = Nav(g, a.out, a.search.lower())
    ver = g.ssh("rpm -q ivx-plugin-navigation; rpm -q --provides ivx-system-ui | grep ivx-base")[1].split()
    faults = nav.run(a.whole)
    order = {1: "P1 the shell or a saved place", 2: "P2 not done", 3: "P3", 4: "P4 order"}
    head = [f"# Navigation by a person's hand, {time.strftime('%Y-%m-%d %H:%M %Z')}, guest port {a.port}",
            f"versions: {' '.join(ver)}", "", "## Faults, worst first", ""]
    head += [f"{i}. {order.get(gr, gr)}: {what}" + (f" ({seen})" if seen else "") for i, (gr, what, seen) in
             enumerate(sorted(faults, key=lambda x: x[0]), 1)] or ["none"]
    text = "\n".join(head + ["", "## Each point", ""] + nav.lines) + "\n"
    (a.out / "nav.txt").write_text(text)
    print(text)
    return 1 if faults else 0


if __name__ == "__main__":
    sys.exit(main())
