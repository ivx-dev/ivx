#!/usr/bin/env python3
"""SEC-T09a in a guest (ivx-docs IVX-SEC-001 §7, b317135): the plugins' shared web view and the one persona, seen on the image
as built.

    python3 sec_t09a.py RUN --port P --out DIR

RUN is a running guest's folder (its qmp.sock), P its ssh port. The command starts and stops no guest, writes nothing in it
but a tap or a word, and loads no film (the videos card shows its list; nothing in it is played). It reads processes, their
arguments and environment, the guest's listening sockets and the shell's journal.

    (a) exactly one persona view process, the image's own program, started by the System UI's unit;
    (b) no WebEngine process with a remote-debugging port, --no-sandbox or --disable-web-security among its arguments, and
        none of them in IVI Core's environment (QTWEBENGINE_REMOTE_DEBUGGING, QTWEBENGINE_CHROMIUM_FLAGS); nothing in either that
        turns the engine's sandbox off, and every page's renderer seen in it (seccomp filter, a user namespace of its own);
    (c) no listening TCP port held by IVI Core, the persona view or a WebEngine process;
    (d) every web card opened once, and IVI Core's log shows no page reaching another plugin's address;
    (i) with --points ... i (revisor's ruling, 26 Dec): the pages' engine looks up no name but the plugins' hosts. Rows: the rule
        (built into IVI Core, which gives it through QTWEBENGINE_CHROMIUM_FLAGS in its own process; no other rule on an engine
        process's command line, no override warning); who sent each DNS question (a runtime nft
        table on the unit logs every port-53 packet with its uid, deleted after); the names, from a capture of the guest's
        network on the host (qemu filter-dump added through RUN/qmp.sock and removed after; it stays in DIR, never published),
        whose control is a name asked as root that must appear; the names joined to their senders by time; and the rule's
        control from ivx-hmi's scripts/probe-pages output (--probe-log). On a board with no QMP the names rows are NOT SEEN.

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
             "--disable-web-security", "--disable-namespace-sandbox", "--disable-seccomp-filter-sandbox", "--no-zygote", "--single-process")
# not --disable-setuid-sandbox: Qt gives it itself, and the sandbox is then the kernel's namespaces, which `isolated` looks at
BAD_ENV = ("QTWEBENGINE_REMOTE_DEBUGGING", "QTWEBENGINE_DISABLE_SANDBOX", "QTWEBENGINE_CHROMIUM_FLAGS")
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
    variable and the one that turns the sandbox off at all (Qt asks only whether it is set), the flags variable when it carries a forbidden switch."""
    found = []
    for kv in [x for x in re.split(r"\x00|\n", environ) if "=" in x]:
        k, _, v = kv.partition("=")
        if k in ("QTWEBENGINE_REMOTE_DEBUGGING", "QTWEBENGINE_DISABLE_SANDBOX"):
            found.append(k)
        elif k == "QTWEBENGINE_CHROMIUM_FLAGS" and bad_flags(v):
            found.append(f"{k} ({' '.join(bad_flags(v))})")
    return found


def unisolated(status, ns, shell_ns):
    """What a page's renderer lacks of its sandbox: status is its /proc/PID/status, ns and shell_ns the links of its and of the
    shell's /proc/PID/ns/user. A value that could not be read is no isolation."""
    m = re.search(r"^Seccomp:\s*(\d+)", status, re.M)
    lacks = [] if m and m[1] == "2" else [f"no seccomp filter (Seccomp: {m[1] if m else 'not read'})"]
    if not all(re.fullmatch(r"user:\[\d+\]", x) for x in (ns, shell_ns)):
        lacks.append("its user namespace or the shell's could not be read")
    elif ns == shell_ns:
        lacks.append("the shell's own user namespace")
    return lacks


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

# ---- (i), IVX-SEC-001 §7 (revisor 26 Dec): the pages' engine looks up no name but the plugins' hosts (ivx-hmi cc430e9: the
# engine gets --host-resolver-rules="MAP * ~NOTFOUND,EXCLUDE <host>..." built from the plugins' manifests).
RULES = re.compile(r'--host-resolver-rules=(?:"([^"\n]*)"|([^\n]+))')   # one argument of /proc's cmdline, NUL read as a newline
CONTROL_ZONE = "example.invalid"


def plugin_hosts(manifests):
    """The hosts every plugin's manifest lists (plugin.yaml 'hosts:', as a block list or inline [a, b]), as one set."""
    hosts = set()
    for text in manifests:
        inside = False
        for line in text.splitlines():
            flow = re.match(r"^hosts:\s*\[([^\]]*)\]", line)
            if flow:
                hosts |= {h.strip().strip("\"'").lower() for h in flow.group(1).split(",") if h.strip()}
                continue
            if re.match(r"^hosts:\s*(#.*)?$", line):
                inside = True
                continue
            if inside:
                m = re.match(r"^\s+-\s*[\"']?([^\"'#\s]+)", line)
                if m:
                    hosts.add(m.group(1).lower())
                elif line.strip() and not line.lstrip().startswith("#"):
                    inside = False
    return hosts


def engine_rules(cmdline):
    """The host resolver rules on one engine process's command line (its arguments one per line, as /proc gives them with the
    NULs made newlines: the rules are one argument with spaces in it), or None when it has none."""
    m = RULES.search(cmdline)
    if not m:
        return None
    return [r.strip() for r in (m.group(1) or m.group(2)).split(",") if r.strip()]


def judge_rules(rules, hosts):
    """What is wrong with one process's rules: they must map every name to not-found and except only listed hosts."""
    if rules is None:
        return ["no --host-resolver-rules: every name may be looked up"]
    wrong = [] if "MAP * ~NOTFOUND" in rules else ["no 'MAP * ~NOTFOUND'"]
    for r in rules:
        if r.startswith("EXCLUDE ") and r[8:].strip().lower() not in hosts:
            wrong.append(f"excepts a host no plugin lists: {r[8:].strip()}")
        elif not r.startswith(("EXCLUDE ", "MAP * ~NOTFOUND")):
            wrong.append(f"another rule: {r}")
    return wrong


OVERRIDE_WARNING = "the pages' engine has names of somebody's"     # ivx-hmi cc430e9, ivi-core/web/WebPages.cpp


def rule_seen(cmdlines, built_in, warnings, hosts):
    """Row 1 of (i). IVI Core gives the engine its rule through QTWEBENGINE_CHROMIUM_FLAGS, set in its own process (qputenv),
    which Chromium's in-process network service reads: it is on no process's command line, and /proc's environ shows only
    the starting one. What can be seen: the rule built into IVI Core, no engine process with a rule of somebody else's on its
    command line, and no warning from IVI Core that one was given. (verdict, why)."""
    other = {p: judge_rules(engine_rules(c), hosts) for p, c in cmdlines.items() if engine_rules(c) is not None}
    other = {p: w for p, w in other.items() if w}
    if other or warnings:
        return "FAIL", (f"a rule of somebody else's: {json.dumps(other)[:300]}" if other else "") + \
            (f" IVI Core warned {warnings} times: '{OVERRIDE_WARNING}'" if warnings else "")
    if not built_in:
        return "FAIL", "IVI Core does not carry the rule ('MAP * ~NOTFOUND' is in none of its files): every name may be looked up"
    same = sum(1 for c in cmdlines.values() if engine_rules(c) is not None)
    return "PASS", (f"the rule is built into IVI Core ({built_in}); {same} of the {len(cmdlines)} engine processes carry it on their "
                    f"command line{' (a utility process)' if same else ''}, none another; no '{OVERRIDE_WARNING}' in IVI Core's log. That it holds is the "
                    f"names' rows")


def dns_questions(pcap):
    """The DNS questions (UDP to port 53, QR 0) in a pcap of Ethernet frames, as [(time, name)], time in the capturer's clock."""
    import struct
    out = []
    if len(pcap) < 24:
        return out
    end = "<" if pcap[:4] in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1") else ">"
    nano = pcap[:4] in (b"\x4d\x3c\xb2\xa1", b"\xa1\xb2\x3c\x4d")
    i = 24
    while i + 16 <= len(pcap):
        sec, frac, incl, _ = struct.unpack(end + "IIII", pcap[i:i + 16])
        f = pcap[i + 16:i + 16 + incl]
        i += 16 + incl
        t = sec + frac / (1e9 if nano else 1e6)
        if len(f) < 14:
            continue
        kind, o = struct.unpack(">H", f[12:14])[0], 14
        if kind == 0x0800 and len(f) >= o + 20 and f[o + 9] == 17:
            o += (f[o] & 0x0F) * 4
        elif kind == 0x86DD and len(f) >= o + 40 and f[o + 6] == 17:
            o += 40
        else:
            continue
        if len(f) < o + 8 + 12 or struct.unpack(">H", f[o + 2:o + 4])[0] != 53:
            continue
        d = f[o + 8:]
        if d[2] & 0x80:                     # an answer, not a question
            continue
        labels, j = [], 12
        while j < len(d) and d[j] and len(labels) < 64:
            labels.append(d[j + 1:j + 1 + d[j]].decode("ascii", "replace"))
            j += d[j] + 1
        if labels:
            out.append((t, ".".join(labels).lower()))
    return out


NFT_PREFIX = "sect09a-dns "
NFT_LINE = re.compile(r"^(\d+\.\d+) .*" + NFT_PREFIX + r".*?DST=(\S+).*?DPT=53\b.*?UID=(\d+)", re.M)


def dns_senders(journal_k):
    """The unit's own log of every packet to port 53 (the nft rule's lines, journalctl -k -o short-unix): [(time, uid, dst)]."""
    return [(float(m[1]), int(m[3]), m[2]) for m in NFT_LINE.finditer(journal_k)]


def join_names(names, senders, offset, engine_uid, before=0.15, after=1.5, tie=0.05):
    """For each name the capture shows, who asked it, in the unit's clock (unit = capture - offset).
    The captured packet is the wire question NEAREST to it in the unit's log (a line whose address is not loopback): its uid
    asked, when that is not root (the image's resolv.conf names 10.0.2.3 first, so a program asks the wire itself: seen
    26 Dec, 0.00 s between a lone asker's line and its packet). When it is root, connman may be forwarding a question asked
    on loopback: then root and the loopback askers nearest before it, within `after`, all count. A tie within `tie` counts
    every uid in it: a tie is held against the engine. (Until 26 Dec any question of the engine's in the 1.5 s before a name
    counted, which gave the engine a name Nina's core asked 0.39 s after the engine's last question.)"""
    def loop(dst):
        return dst.startswith("127.") or dst == "::1"

    def nearest(cands):
        if not cands:
            return []
        best = min(d for d, _ in cands)
        return sorted({uid for d, uid in cands if d <= best + tie})

    out = []
    for t, name in names:
        u = t - offset
        wire = nearest([(abs(ts - u), uid) for (ts, uid, dst) in senders if not loop(dst) and u - after <= ts <= u + before])
        if wire == [0] or 0 in wire:
            fwd = nearest([(u - ts, uid) for (ts, uid, dst) in senders if loop(dst) and u - after <= ts <= u + before])
            near = sorted(set(wire) | set(fwd))
        else:
            near = wire
        out.append((name, near, engine_uid in near))
    return out


def probe_names_line(text):
    """ivx-hmi's scripts/probe-pages, its names part: ('PASS'|'NOT SHOWN'|'FAIL', the line), or (None, '') when absent."""
    for line in text.splitlines():
        if "SP-08" in line:
            return ("PASS" if line.startswith("PASS") else "NOT SHOWN" if line.startswith("NOT SHOWN") else "FAIL"), line.strip()
    return None, ""


def listed(name, hosts):
    """A name is a plugin's host when it is listed, or falls under a listed '*.domain'."""
    name = name.lower().rstrip(".")
    return any(name == h or (h.startswith("*.") and name.endswith(h[1:])) for h in hosts)


def judge_names(names, hosts, own, control):
    """Sort the asked names: the plugins' hosts, the unit's own servers (named apart), the control, and the rest (a fault)."""
    plug = sorted(x for x in names if listed(x, hosts))
    mine = sorted(x for x in names if x not in plug and x in own)
    ctl = sorted(x for x in names if x == control)
    rest = sorted(x for x in names if x not in plug and x not in own and x != control)
    return plug, mine, ctl, rest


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
        if shell:
            self.sandbox(shell[0], eng)

    def sandbox(self, shell, eng):
        """Every page's renderer is in the engine's sandbox, seen on the process and not in its arguments. The renderers alone: the
        engine's other processes and the shell itself are not in it."""
        what = "every page's renderer is isolated (seccomp filter, a user namespace not the shell's)"
        ns = {p: self.sh(f"readlink /proc/{p}/ns/user").strip() for p in [shell, *eng]}
        status = {p: self.sh(f"cat /proc/{p}/status") for p in [shell, *eng]}
        # the control: the shell is not isolated, and the same look must say so of it
        control = unisolated(status[shell], ns[shell], ns[shell])
        if len(control) != 2 or "could not" in control[1]:
            return self.row("b", "NOT SEEN", what, f"the control failed: of the shell itself, which has no sandbox, this look says {control or 'isolated'}")
        pages = [p for p in eng if "--type=renderer" in self.sh(f"cat /proc/{p}/cmdline | tr '\\0' '\\n'").split("\n")]
        if not pages:
            return self.row("b", "NOT SEEN", what, "no renderer is running (a web card must be open)")
        lacks = {p: x for p in pages if (x := unisolated(status[p], ns[p], ns[shell]))}
        self.row("b", "FAIL" if lacks else "PASS", f"{what} ({len(pages)} seen)",
                 json.dumps(lacks) if lacks else f"all; the control, the shell itself: {', '.join(control)}")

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

    # ---- (i): around (d)'s cards. Names from a capture of the guest's network on the host (qemu's filter-dump, added to the
    # running emulator through its QMP socket, removed after: nothing changes in the unit); who sent each question from a runtime
    # nft table on the unit (a log line per port-53 packet with its uid; deleted after). Revisor's ruling, 26 Dec 22:0x.
    NFT = ("nft add table inet sect09a && nft add chain inet sect09a out '{ type filter hook output priority 0; policy accept; }' && "
           "nft add rule inet sect09a out udp dport 53 log prefix '\"" + NFT_PREFIX + "\"' flags skuid && "
           "nft add rule inet sect09a out tcp dport 53 log prefix '\"" + NFT_PREFIX + "\"' flags skuid && echo NFT-ON")

    def i_begin(self, quiet=60):
        files = [f for f in self.sh("ls /usr/share/ivx/plugins/*/plugin.yaml 2>/dev/null").split() if f.endswith(".yaml")]
        self.i_hosts = plugin_hosts([self.sh(f"cat {f}") for f in files])
        self.i_resolv = " ".join(self.sh("grep -h '^nameserver' /etc/resolv.conf ; true").split())
        self.i_engine_uid = (self.sh(f"awk '/^Uid/{{print $2}}' /proc/$(pidof {SHELL.rsplit('/', 1)[1]} | cut -d' ' -f1)/status").strip()
                             or "1001")
        self.i_pcap = self.out / "sec-t09a-dns.pcap"
        self.i_capture = None
        try:
            from ivxemu.qmp import Qmp
            q = Qmp(str(pathlib.Path(self.g.run) / "qmp.sock"))
            q.connect()
            q.command("object-add", **{"qom-type": "filter-dump", "id": "sect09a", "netdev": "net0", "file": str(self.i_pcap)})
            self.i_capture = q
        except Exception as e:              # no QMP (not an emulator, or its socket is held): row 3 is not seen
            self.notes.append(f"(i) no capture of the guest's network: {e}")
        self.i_nft = "NFT-ON" in self.sh(self.NFT + " 2>&1")
        self.i_t0 = float(self.sh("date +%s.%N").strip())
        time.sleep(quiet)                   # the quiet minute: what the unit's own services ask with no card being opened
        self.i_calib = f"sect09a-calib-{int(time.time()) % 100000}.{CONTROL_ZONE}"
        self.sh(f"nslookup {self.i_calib} >/dev/null 2>&1; true")      # asked as root, at a moment both clocks see
        self.i_t1 = float(self.sh("date +%s.%N").strip())

    def i_rule_row(self):
        eng = self.engine_pids()
        what = "the pages' engine is given the rule: names map to not-found but the plugins' hosts"
        if not eng:
            return "NOT SEEN", what, "no WebEngine process"
        cmd = {p: self.sh(f"cat /proc/{p}/cmdline | tr '\\0' '\\n'") for p in eng}
        built = self.sh(f"grep -l 'MAP \\* ~NOTFOUND' {SHELL} /usr/lib/libivx*.so* /usr/lib/libIvx*.so* 2>/dev/null | head -1").strip()
        warned = int(self.sh(f"journalctl -u {UNIT} -o cat --no-pager | grep -cF \"{OVERRIDE_WARNING}\" ; true").strip() or 0)
        verdict, why = rule_seen(cmd, built, warned, self.i_hosts)
        return verdict, what, why

    def i_end(self):
        t2 = float(self.sh("date +%s.%N").strip())
        time.sleep(2)
        if self.i_capture:
            try:
                self.i_capture.command("object-del", id="sect09a")
            finally:
                self.i_capture.close()
        k = self.sh(f"journalctl -k -o short-unix --no-pager --since @{int(self.i_t0)} | grep -F '{NFT_PREFIX}' ; true")
        self.sh("nft delete table inet sect09a 2>/dev/null; true")
        self.row("i", *self.i_rule_row())
        uid = int(self.i_engine_uid)
        senders = dns_senders(k)
        during = [x for x in senders if self.i_t1 <= x[0] <= t2]
        if not self.i_nft:
            self.row("i", "NOT SEEN", "who sent each DNS question (the unit's nft log, per uid)", "the runtime nft table could not be made")
        else:
            by = {}
            for _, u, _ in during:
                by[u] = by.get(u, 0) + 1
            self.row("i", "PASS", "who sent each DNS question while the cards were open (the unit's nft log, per uid)",
                     f"the engine's uid {uid}: {by.get(uid, 0)}; others: {json.dumps({k2: v for k2, v in by.items() if k2 != uid})}; "
                     f"resolv.conf: {self.i_resolv}")
        names = dns_questions(self.i_pcap.read_bytes()) if self.i_pcap.exists() else []
        calib = [t for t, nm in names if nm == self.i_calib]
        mine = [t for t, u, _ in senders if u == 0 and abs(t - self.i_t1) < 30]
        if not calib or not mine:
            return self.row("i", "NOT SEEN", "the capture sees the unit's questions (its control, asked as root)",
                            f"{len(names)} questions captured; the control {self.i_calib} " + ("not in the capture" if not calib else
                            "not in the unit's nft log") + " (not seen is not passed)")
        offset = calib[0] - min(mine, key=lambda t: abs(t - self.i_t1))     # root's question nearest the control's moment
        self.row("i", "PASS", "the capture sees the unit's questions (its control, asked as root)",
                 f"{self.i_calib} captured; clocks: capture - unit = {offset:.3f} s; {len(names)} questions in all")
        quiet = {nm for t, nm in names if self.i_t0 <= t - offset < self.i_t1}
        cards = [(t, nm) for t, nm in names if self.i_t1 <= t - offset <= t2 + 1 and nm != self.i_calib]
        joined = join_names([(t, nm) for t, nm in cards if not listed(nm, self.i_hosts)], senders, offset, uid)
        leak = sorted({nm for nm, near, eng_near in joined if eng_near and nm not in quiet})
        system = sorted({f"{nm} (uids {near or '-'})" for nm, near, eng_near in joined if not eng_near or nm in quiet})
        plug = sorted({nm for _, nm in cards if listed(nm, self.i_hosts)})
        self.row("i", "FAIL" if leak else "PASS", "no name looked up while the cards were open but the plugins' hosts, or the rest of "
                 "the system's", (f"a name no plugin lists, at a question of the engine's uid: {leak[:10]}; " if leak else "") +
                 f"listed hosts: {plug[:10]}; the system's (another uid at its moment, or asked in the quiet minute too): {system[:10]}")
        self.notes.append("(i) the join is by time: connman (root) forwards the engine's question, so the capture shows every name as "
                          "connman's; a name is the asker's whose question is nearest before it (a tie within 50 ms counts every uid in it). connman's cache can "
                          "hide a repeat, but only of a name that somebody asked before.")

    def i_probe(self, path):
        verdict, line = probe_names_line(pathlib.Path(path).read_text()) if path else (None, "")
        self.row("i", verdict if verdict in ("PASS", "FAIL") else "NOT SEEN",
                 "the rule's control: an unlisted name gets not-found with the rule (ivx-hmi scripts/probe-pages, on the host)",
                 line or ("no --probe-log given" if not path else "no SP-08 line in it"))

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
    p.add_argument("--probe-log", help="(i): the output of ivx-hmi's scripts/probe-pages at the bundle's ivx-hmi commit")
    p.add_argument("--points", nargs="+", choices="abcdi", default=list("abcd"),
                   help="only these points (b and c alone ask Nina nothing: a short check's part)")
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    r = Run(n.Guest(a.port, a.run, a.out), a.out)
    if "i" in a.points and "d" not in a.points:
        a.points.append("d")                # (i) watches the resolver while (d) opens the cards
        r.notes.append("(d) run as well: (i) needs its cards")
    for point in "adbc":                    # the cards first: (b) and (c) need a WebEngine process to look at
        if point in a.points:
            if point == "d" and "i" in a.points:
                r.i_begin()
            getattr(r, point)()
            if point == "d" and "i" in a.points:
                r.i_end()
                r.i_probe(a.probe_log)
    left = sorted(set("abcdi") - set(a.points))
    if left:
        r.notes.append(f"points not asked for in this run: {', '.join(left)} (not run, not passed)")
    return r.write()


if __name__ == "__main__":
    sys.exit(main())
