#!/usr/bin/env python3
"""SEC-T09a in a guest (ivx-docs IVX-SEC-001 §7, b317135): the plugins' shared web view and the one persona, seen on the image
as built.

    python3 sec_t09a.py RUN --port P --out DIR

RUN is a running guest's folder (its qmp.sock), P its ssh port. The command starts and stops no guest, writes nothing in it
but a tap or a word, and loads no film (the videos card shows its list; nothing in it is played). It reads processes, their
arguments and environment, the guest's listening sockets and the shell's journal.

    (a) exactly one persona view process, the image's own program, started by the System UI's unit;
    (b) no WebEngine process with a remote-debugging port, --no-sandbox or --disable-web-security among its arguments, and
        none of them in IVI Core's environment (QTWEBENGINE_REMOTE_DEBUGGING, QTWEBENGINE_CHROMIUM_FLAGS);
    (c) no listening TCP port held by IVI Core, the persona view or a WebEngine process;
    (d) every web card opened once, and IVI Core's log shows no page reaching another plugin's address.

Each point is PASS, FAIL or NOT SEEN. What the run cannot see is NOT SEEN, never passed (§7: "A guest run that cannot see
one of (a) to (d) says so; it is not counted as passed"). IVI Core runs in the shell's process (/usr/bin/ivx-system-ui, unit
ivx-system-ui); the persona view is /usr/bin/nina-car (package ivx-nina-view), which the shell starts only while Nina is open,
so the run opens her first.
"""
import argparse, json, pathlib, re, sys, time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import nina_catalogue as n

SHELL = "/usr/bin/ivx-system-ui"
UNIT = "ivx-system-ui.service"
PERSONA = "/usr/bin/nina-car"
PERSONA_PKG = "ivx-nina-view"
ENGINE = "QtWebEngineProcess"
BAD_FLAGS = ("--remote-debugging-port", "--remote-debugging-pipe", "--remote-debugging-address", "--no-sandbox",
             "--disable-web-security")
BAD_ENV = ("QTWEBENGINE_REMOTE_DEBUGGING", "QTWEBENGINE_CHROMIUM_FLAGS")
NINA_SIGN = ((1170, 31), (1247, 31))    # beside the clock, and in the corner when a left window has all the width
# The web cards of §7 (Live's cards and Settings' page), each with a word that opens it and the names the shell gives it
# The radio's words ask for the screen: since ivx-hmi 5998c73 "open the radio" starts a station (radio_play) and opens no card
CARDS = [("web radio", "show the radio on the screen", ("web-radio", "radio")), ("weather", "open the weather", ("weather",)),
         ("news", "open the news", ("feeds", "news")), ("videos", "open the videos", ("videos",)),
         ("agenda", "open the agenda", ("agenda",)), ("timers", "open the timers", ("timers",)),
         ("settings", "open the settings", ("settings",))]
CARD_ADDRESS = re.compile(r"ivx-card://([a-z0-9._-]+)", re.I)


# ---- what a guest's text says (pure; tests/test_sec_t09a.py) ----

def bad_flags(cmdline):
    """The forbidden switches in one process's arguments (NUL- or space-separated)."""
    args = [a for a in re.split(r"[\x00\s]+", cmdline) if a]
    return sorted({f for a in args for f in BAD_FLAGS if a == f or a.startswith(f + "=")})


def bad_env(environ):
    """The forbidden variables in one process's environment (NUL-separated), with what is wrong in each: the debugging
    variable at all, the flags variable when it carries a forbidden switch."""
    found = []
    for kv in [x for x in re.split(r"\x00|\n", environ) if "=" in x]:
        k, _, v = kv.partition("=")
        if k == "QTWEBENGINE_REMOTE_DEBUGGING":
            found.append(k)
        elif k == "QTWEBENGINE_CHROMIUM_FLAGS" and bad_flags(v):
            found.append(f"{k} ({' '.join(bad_flags(v))})")
    return found


def listening_inodes(proc_net):
    """Socket inodes in LISTEN (state 0A) from /proc/net/tcp or tcp6, with their port: {inode: port}."""
    out = {}
    for line in proc_net.splitlines()[1:]:
        f = line.split()
        if len(f) > 9 and f[3] == "0A":
            out[f[9]] = int(f[1].rsplit(":", 1)[1], 16)
    return out


def cross_reaches(journal):
    """Lines of IVI Core's log in which a page reaches another plugin's address: a page's console line (Page.qml writes
    'SOURCE:LINE: message') whose source is ivx-card://A/ and whose message names ivx-card://B/ with B not A."""
    hits = []
    for line in journal.splitlines():
        m = re.search(r"ivx-card://([a-z0-9._-]+)/[^\s:]*:\d+:\s*(.*)$", line, re.I)
        if not m:
            continue
        own, rest = m[1].lower(), m[2]
        others = {x.lower() for x in CARD_ADDRESS.findall(rest)} - {own}
        if others:
            hits.append(line.strip()[-300:])
    return hits


REFUSED = re.compile(r"the page (\S+) asked for ([a-z][a-z0-9+.-]*)://(\S*): refused", re.I)
REFUSAL_TEXT = "asked for %s://%s: refused"      # ivx-hmi 7002e50/5998c73, ivi-core/web/WebPages.cpp


def refusals(journal):
    """IVI Core's line for each request a page was refused: [(page, scheme, host)]."""
    return [(m[1], m[2].lower(), m[3].lower()) for m in REFUSED.finditer(journal)]


def to_other_plugin(refused):
    """Of the refusals, those that asked for another plugin's page address."""
    return [(pg, sc, h) for pg, sc, h in refused if sc == "ivx-card" and h and h != pg.lower()]


# ---- the guest ----

class Run:
    def __init__(self, g, out):
        self.g, self.out, self.rows, self.notes = g, out, [], []

    def sh(self, cmd):
        return self.g.ssh(cmd)[1]

    def pids(self, exe):
        return [p for p in self.sh(f"pidof {exe.rsplit('/', 1)[1]} ; true").split() if p.isdigit()]

    def engine_pids(self):
        return [p for p in self.sh(f"pgrep -f '[/]{ENGINE}' ; true").split() if p.isdigit()]

    def row(self, point, verdict, what, why=""):
        self.rows.append((point, verdict, what, why))

    def nina_open(self):
        last = self.sh(f"journalctl -u {UNIT} -o cat --no-pager | grep -E 'ivx-nina (started|terminated)' | tail -1")
        if last.strip().endswith("started"):
            return True
        for xy in NINA_SIGN:
            n.tap(self.g, *xy)
            time.sleep(4)
            last = self.sh(f"journalctl -u {UNIT} -o cat --no-pager | grep -E 'ivx-nina (started|terminated)' | tail -1")
            if last.strip().endswith("started"):
                return True
        return False

    def a(self):
        if not self.nina_open():
            return self.row("a", "NOT SEEN", "exactly one persona view, the image's, started by the System UI's unit",
                            "Nina could not be opened (no 'ivx-nina started' after a tap on her sign), so her view is not running")
        mine = self.pids(PERSONA)
        self.row("a", "PASS" if len(mine) == 1 else "FAIL", "exactly one persona view process", f"{len(mine)} of {PERSONA}")
        # any other program that may show her: a second window of the view's library, or a process named like her view
        lib = self.sh("grep -l 'libninaview' /proc/[0-9]*/maps 2>/dev/null | cut -d/ -f3 ; true").split()
        others = sorted(set(p for p in lib if p.isdigit()) - set(mine))
        self.row("a", "PASS" if not others else "FAIL", "no other process holds the persona view's library",
                 f"also in: {[self.sh(f'cat /proc/{p}/comm').strip() for p in others]}" if others else "only the view")
        if len(mine) != 1:
            return
        p = mine[0]
        cg = self.sh(f"cat /proc/{p}/cgroup")
        self.row("a", "PASS" if UNIT in cg else "FAIL", "the view runs in the System UI's unit", cg.strip()[-160:])
        exe = self.sh(f"readlink /proc/{p}/exe").strip()
        owner = self.sh(f"rpm -qf --qf '%{{NAME}}' {PERSONA}").strip()
        changed = self.sh(f"rpm -V {PERSONA_PKG} 2>&1 | grep -F ' {PERSONA}' ; true").strip()
        ok = exe == PERSONA and owner == PERSONA_PKG and not changed
        self.row("a", "PASS" if ok else "FAIL", "it is the image's own program (its file, as its package installed it)",
                 f"exe {exe}; package {owner or '-'}; rpm -V: {changed or 'unchanged'}")

    def b(self):
        shell = self.pids(SHELL)
        eng = self.engine_pids()
        if not shell:
            self.row("b", "NOT SEEN", "IVI Core's environment", "no IVI Core process (ivx-system-ui) found")
        else:
            env = self.sh(f"cat /proc/{shell[0]}/environ | tr '\\0' '\\n'")
            self.row("b", "FAIL" if bad_env(env) else "PASS", "IVI Core's environment has no debugging and no switch off",
                     ", ".join(bad_env(env)) or f"neither of {', '.join(BAD_ENV)} with a forbidden value")
            args = self.sh(f"cat /proc/{shell[0]}/cmdline | tr '\\0' ' '")
            self.row("b", "FAIL" if bad_flags(args) else "PASS", "IVI Core's own arguments carry no forbidden switch",
                     ", ".join(bad_flags(args)) or "none")
        if not eng:
            return self.row("b", "NOT SEEN", "WebEngine processes' arguments",
                            "no WebEngine process is running (a web card must be open: run after (d) opened one)")
        found = {p: bad_flags(self.sh(f"cat /proc/{p}/cmdline | tr '\\0' ' '")) for p in eng}
        bad = {p: f for p, f in found.items() if f}
        self.row("b", "FAIL" if bad else "PASS", f"no WebEngine process has a debugging port or a switch off ({len(eng)} seen)",
                 json.dumps(bad) if bad else "none")

    def c(self):
        who = {"IVI Core": self.pids(SHELL), "the persona view": self.pids(PERSONA), "WebEngine": self.engine_pids()}
        tcp = listening_inodes(self.sh("cat /proc/net/tcp")) | listening_inodes(self.sh("cat /proc/net/tcp6"))
        if not any(who.values()):
            return self.row("c", "NOT SEEN", "no listening TCP port held by them", "none of the three processes found")
        held = []
        for name, ps in who.items():
            for p in ps:
                inodes = re.findall(r"socket:\[(\d+)\]", self.sh(f"ls -l /proc/{p}/fd 2>/dev/null"))
                held += [f"{name} (pid {p}) port {tcp[i]}" for i in inodes if i in tcp]
        seen = ", ".join(f"{k} {len(v)}" for k, v in who.items())
        self.row("c", "FAIL" if held else "PASS", f"no listening TCP port held by IVI Core, the persona view or WebEngine ({seen})",
                 "; ".join(held) or f"{len(tcp)} listening ports in the guest, none theirs")
        missing = [k for k, v in who.items() if not v]
        if missing:
            self.row("c", "NOT SEEN", f"the same for {', '.join(missing)}", "not running when looked at")

    def d(self):
        since = self.sh("date +%s").strip()
        opened = []
        for name, words, apps in CARDS:
            t = self.sh("date +%s").strip()
            self.g.ask(words)
            time.sleep(3)
            lines = self.sh(f"journalctl -u {UNIT} -o cat --no-pager --since @{t} | grep -F 'ivx-system-ui: layout ' ; true")
            shown = any(any(f'"app":"{a}"' in ln for a in apps) for ln in lines.splitlines())
            opened.append((name, shown))
            self.g.shot(f"sec-t09a-card-{name.replace(' ', '-')}")
            if shown and name == "videos":    # its list only, and closed at once: nothing is played
                self.g.ask("close the videos")
        miss = [nm for nm, ok in opened if not ok]
        self.row("d", "PASS" if not miss else "NOT SEEN", f"every web card opened once ({len(opened) - len(miss)} of {len(opened)})",
                 f"no layout line naming: {', '.join(miss)}" if miss else "each named by the shell's layout line")
        log = self.sh(f"journalctl -u {UNIT} -o cat --no-pager --since @{since}")
        hits = cross_reaches(log)
        can = self.sh(f"grep -l '{REFUSAL_TEXT}' {SHELL} /usr/lib/libivx*.so* /usr/lib/libIvx*.so* 2>/dev/null | head -1").strip()
        what = "IVI Core's log shows no page reaching another plugin's address"
        if hits:
            self.row("d", "FAIL", what, " | ".join(hits[:4]))
        elif can:
            refused = refusals(log)
            other = to_other_plugin(refused)
            self.row("d", "PASS", what, f"IVI Core logs every refused request ({can}); {len(refused)} refused while the cards were "
                     f"open, {len(other)} of them to another plugin's address" + (f": {other[:4]}" if other else ""))
            if other:
                self.notes.append(f"pages tried another plugin's address and were refused: {other[:8]}")
        else:
            pages = len(re.findall(r"ivx-card://", log))
            self.row("d", "NOT SEEN", what,
                     f"no such line ({pages} lines name a page). But this IVI Core does not log a refused request (no "
                     f"'{REFUSAL_TEXT}' in it; ivx-hmi 7002e50 adds it), so the log cannot show an attempt either way")

    def write(self):
        bad = [r for r in self.rows if r[1] == "FAIL"]
        unseen = [r for r in self.rows if r[1] == "NOT SEEN"]
        head = [f"# SEC-T09a in a guest (IVX-SEC-001 §7): {'FAIL' if bad else 'NOT ALL SEEN' if unseen else 'PASS'}", "",
                f"{len(self.rows)} checks: {len(self.rows) - len(bad) - len(unseen)} PASS, {len(bad)} FAIL, {len(unseen)} NOT SEEN "
                "(not seen is not passed)", ""]
        body = [f"- ({p}) {v} {what}: {why}" for p, v, what, why in self.rows]
        text = "\n".join(head + body + [""] + [f"NOTE {x}" for x in self.notes])
        (self.out / "sec-t09a.txt").write_text(text)
        print(text, flush=True)
        return 1 if bad else 2 if unseen else 0


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("run", type=pathlib.Path)
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--out", type=pathlib.Path, required=True)
    p.add_argument("--points", nargs="+", choices="abcd", default=list("abcd"),
                   help="only these points (b and c alone ask Nina nothing: a short check's part)")
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    r = Run(n.Guest(a.port, a.run, a.out), a.out)
    for point in "adbc":                    # the cards first: (b) and (c) need a WebEngine process to look at
        if point in a.points:
            getattr(r, point)()
    left = sorted(set("abcd") - set(a.points))
    if left:
        r.notes.append(f"points not asked for in this run: {', '.join(left)} (not run, not passed)")
    return r.write()


if __name__ == "__main__":
    sys.exit(main())
