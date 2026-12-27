"""SEC-T09a's reading of a guest's text, without a guest (IVX-SEC-001 §7).

    python3 -m unittest discover -s integration/emu/tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sec_t09a as S  # noqa: E402

TCP = """  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode
   0: 0100007F:B3C3 00000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 4711 1 0000000000000000 100 0 0 10 0
   1: 0100007F:0016 0100007F:9C40 01 00000000:00000000 00:00000000 00000000     0        0 4712 1 0000000000000000 20 4 0 10 -1
"""


class Flags(unittest.TestCase):
    def test_bad_switches_found_with_and_without_a_value(self):
        cmd = "/usr/libexec/QtWebEngineProcess\x00--type=renderer\x00--remote-debugging-port=9222\x00--no-sandbox\x00"
        self.assertEqual(S.bad_flags(cmd), ["--no-sandbox", "--remote-debugging-port"])

    def test_a_clean_renderer_and_a_lookalike_pass(self):
        self.assertEqual(S.bad_flags("QtWebEngineProcess --type=renderer --no-sandboxing-note --lang=en"), [])

    def test_env_debugging_at_all_and_flags_only_when_forbidden(self):
        env = "HOME=/home/agl-driver\x00QTWEBENGINE_CHROMIUM_FLAGS=--disable-gpu\x00"
        self.assertEqual(S.bad_env(env), [])
        env += "QTWEBENGINE_REMOTE_DEBUGGING=0.0.0.0:9222\x00"
        self.assertEqual(S.bad_env(env), ["QTWEBENGINE_REMOTE_DEBUGGING"])
        self.assertEqual(S.bad_env("QTWEBENGINE_CHROMIUM_FLAGS=--disable-gpu --disable-web-security"),
                         ["QTWEBENGINE_CHROMIUM_FLAGS (--disable-web-security)"])


    def test_the_sandbox_turned_off_in_every_way(self):
        for f in ("--no-sandbox", "--disable-namespace-sandbox", "--disable-seccomp-filter-sandbox", "--no-zygote", "--single-process"):
            self.assertEqual(S.bad_flags(f"QtWebEngineProcess\x00{f}\x00--type=renderer"), [f])
            self.assertEqual(S.bad_env(f"QTWEBENGINE_CHROMIUM_FLAGS=--lang=en {f}"), [f"QTWEBENGINE_CHROMIUM_FLAGS ({f})"])
        self.assertEqual(S.bad_env("A=1\x00QTWEBENGINE_DISABLE_SANDBOX=1\x00"), ["QTWEBENGINE_DISABLE_SANDBOX"])
        self.assertEqual(S.bad_flags("QtWebEngineProcess --disable-setuid-sandbox"), [])     # Qt's own


class Sandbox(unittest.TestCase):
    IN, OUT = "Name:\tx\nSeccomp:\t2\nSeccomp_filters:\t1\n", "Name:\tx\nSeccomp:\t0\nSeccomp_filters:\t0\n"
    A, B = "user:[4026531837]", "user:[4026532201]"

    def test_isolated(self):
        self.assertEqual(S.unisolated(self.IN, self.B, self.A), [])

    def test_each_half_missing_is_told(self):
        self.assertEqual(S.unisolated(self.OUT, self.B, self.A), ["no seccomp filter (Seccomp: 0)"])
        self.assertEqual(S.unisolated(self.IN, self.A, self.A), ["the shell's own user namespace"])

    def test_what_cannot_be_read_is_not_isolated(self):
        self.assertEqual(len(S.unisolated("", "", self.A)), 2)

    def guest(self, renderer, shell):
        """Point (b)'s look at a guest of one shell (pid 1) and one renderer (pid 2)."""
        r = S.Run(None, None)
        ns, st = {"1": shell[0], "2": renderer[0]}, {"1": shell[1], "2": renderer[1]}

        def sh(cmd):
            pid = cmd.split("/proc/")[1].split("/")[0]
            return ns[pid] if "/ns/user" in cmd else st[pid] if cmd.endswith("/status") else "QtWebEngineProcess\n--type=renderer\n"
        r.sh = sh
        r.sandbox("1", ["2"])
        return r.rows[0][1]

    def test_the_row(self):
        shell = (self.A, self.OUT)
        self.assertEqual(self.guest((self.B, self.IN), shell), "PASS")
        self.assertEqual(self.guest((self.A, self.IN), shell), "FAIL")
        self.assertEqual(self.guest((self.B, self.OUT), shell), "FAIL")
        self.assertEqual(self.guest((self.B, self.IN), (self.A, self.IN)), "NOT SEEN")     # its control cannot fail: it proves nothing
        self.assertEqual(self.guest((self.B, self.IN), ("", self.OUT)), "NOT SEEN")


class Ports(unittest.TestCase):
    def test_only_listening_sockets_with_their_port(self):
        self.assertEqual(S.listening_inodes(TCP), {"4711": 0xB3C3})


class Reaches(unittest.TestCase):
    def test_a_page_naming_another_plugins_address_is_found(self):
        log = ('ivx-system-ui[9]: ivx-card://weather/main.js:12: fetch ivx-card://web-radio/state.json failed\n'
               'ivx-system-ui[9]: ivx-card://weather/main.js:13: loaded ivx-card://weather/icons.svg\n'
               'ivx-system-ui[9]: ivx-system-ui: layout {"left":null}\n')
        hits = S.cross_reaches(log)
        self.assertEqual(len(hits), 1)
        self.assertIn("web-radio", hits[0])

    def test_own_address_and_other_lines_are_not(self):
        self.assertEqual(S.cross_reaches("ivx-card://feeds/app.js:3: ivx-card://feeds/x\nthe page did not load: https://x"), [])


class Refusals(unittest.TestCase):
    def test_refused_lines_and_those_to_another_plugin(self):
        log = ("ivx-system-ui[9]: the page weather asked for ivx-card://web-radio: refused\n"
               "ivx-system-ui[9]: the page weather asked for https://evil.example: refused\n"
               "ivx-system-ui[9]: the page feeds asked for ivx-card://feeds: refused\n"
               "ivx-system-ui[9]: the page feeds: 3 more requests refused within a minute\n")
        r = S.refusals(log)
        self.assertEqual(len(r), 3)
        self.assertEqual(S.to_other_plugin(r), [("weather", "ivx-card", "web-radio")])


if __name__ == "__main__":
    unittest.main()


class CardWords(unittest.TestCase):
    def test_the_radio_is_asked_for_on_the_screen(self):
        """'open the radio' plays a station on 5998c73 and opens no card: the radio's words must ask for the screen."""
        words = dict((name, w) for name, w, _ in S.CARDS)
        self.assertIn("on the screen", words["web radio"])
        self.assertNotIn("open the radio", words.values())


MANIFEST = """name: videos
hosts:                     # what YouTube's player loads
  - www.youtube-nocookie.com
  - "*.googlevideo.com"
  - i.ytimg.com
system:
  services:
    - {name: page}
"""


class Names(unittest.TestCase):
    def test_hosts_are_read_from_the_manifests(self):
        self.assertEqual(S.plugin_hosts([MANIFEST, "name: radio\nview:\n  web: true\n"]),
                         {"www.youtube-nocookie.com", "*.googlevideo.com", "i.ytimg.com"})

    def test_rules_of_cc430e9_pass(self):
        line = '/usr/libexec/QtWebEngineProcess --type=renderer --host-resolver-rules="MAP * ~NOTFOUND,EXCLUDE i.ytimg.com" --lang=en'
        hosts = S.plugin_hosts([MANIFEST])
        self.assertEqual(S.engine_rules(line), ["MAP * ~NOTFOUND", "EXCLUDE i.ytimg.com"])
        self.assertEqual(S.judge_rules(S.engine_rules(line), hosts), [])

    def test_rules_missing_or_wider_fail(self):
        hosts = S.plugin_hosts([MANIFEST])
        self.assertTrue(S.judge_rules(None, hosts))
        self.assertIn("no 'MAP * ~NOTFOUND'", S.judge_rules(["EXCLUDE i.ytimg.com"], hosts))
        self.assertTrue(S.judge_rules(["MAP * ~NOTFOUND", "EXCLUDE tracker.example.com"], hosts))
        self.assertTrue(S.judge_rules(["MAP * ~NOTFOUND", "MAP * 10.0.0.1"], hosts))

    def test_names_are_sorted_and_the_rest_is_a_fault(self):
        hosts = S.plugin_hosts([MANIFEST])
        names = {"i.ytimg.com", "rr3---sn-abc.googlevideo.com", "docker.mender.io", "sec-t09a-1.example.invalid", "evil.example.org"}
        plug, mine, ctl, rest = S.judge_names(names, hosts, {"docker.mender.io"}, "sec-t09a-1.example.invalid")
        self.assertEqual(plug, ["i.ytimg.com", "rr3---sn-abc.googlevideo.com"])
        self.assertEqual((mine, ctl, rest), (["docker.mender.io"], ["sec-t09a-1.example.invalid"], ["evil.example.org"]))
        self.assertFalse(S.listed("googlevideo.com.evil.org", hosts))


def _frame(name, sport=40000, dport=53, answer=False, v6=False):
    import struct
    q = b"".join(bytes([len(x)]) + x.encode() for x in name.split(".")) + b"\0" + b"\0\1\0\1"
    dns = struct.pack(">HHHHHH", 0x1234, 0x8180 if answer else 0x0100, 1, 0, 0, 0) + q
    udp = struct.pack(">HHHH", sport, dport, 8 + len(dns), 0) + dns
    if v6:
        ip = struct.pack(">IHBB", 6 << 28, len(udp), 17, 64) + b"\0" * 32
        return b"\0" * 12 + b"\x86\xdd" + ip + udp
    ip = struct.pack(">BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), 0, 0, 64, 17, 0, b"\x0a\0\2\x0f", b"\x0a\0\2\3")
    return b"\0" * 12 + b"\x08\x00" + ip + udp


def _pcap(frames):
    import struct
    out = struct.pack("<IHHiIII", 0xa1b2c3d4, 2, 4, 0, 0, 65535, 1)
    for t, f in frames:
        out += struct.pack("<IIII", int(t), int((t % 1) * 1e6), len(f), len(f)) + f
    return out


class Capture(unittest.TestCase):
    def test_questions_are_read_and_answers_left_out(self):
        pcap = _pcap([(100.25, _frame("i.ytimg.com")), (100.30, _frame("i.ytimg.com", 53, 40000, answer=True)),
                      (101.5, _frame("sect09a-calib-7.example.invalid", v6=True)), (102.0, _frame("x.example", dport=443))])
        got = S.dns_questions(pcap)
        self.assertEqual([n for _, n in got], ["i.ytimg.com", "sect09a-calib-7.example.invalid"])
        self.assertAlmostEqual(got[0][0], 100.25, places=3)

    def test_the_units_log_gives_the_sender(self):
        k = ("1798300000.120000 qemux86-64 kernel: sect09a-dns IN= OUT=lo SRC=127.0.0.1 DST=127.0.0.1 LEN=60 PROTO=UDP SPT=5353 "
             "DPT=53 LEN=40 UID=1001 GID=1001\n"
             "1798300001.000000 qemux86-64 kernel: sect09a-dns IN= OUT=eth0 SRC=10.0.2.15 DST=10.0.2.3 PROTO=UDP SPT=4000 DPT=53 "
             "UID=0 GID=0\n")
        self.assertEqual(S.dns_senders(k), [(1798300000.12, 1001, "127.0.0.1"), (1798300001.0, 0, "10.0.2.3")])

    def test_join_by_time(self):
        names = [(1000.2, "i.ytimg.com"), (1010.0, "feeds.example")]
        senders = [(900.1, 1001, "127.0.0.1"), (900.2, 0, "10.0.2.3"), (909.9, 0, "10.0.2.3")]
        got = S.join_names(names, senders, offset=100.0, engine_uid=1001)
        self.assertEqual(got, [("i.ytimg.com", [0, 1001], True), ("feeds.example", [0], False)])

    def test_the_probes_names_line(self):
        self.assertEqual(S.probe_names_line("PASS SP-07 x\nPASS SP-08 no name is looked up but the listed hosts', one of them by its *.\n")[0], "PASS")
        self.assertEqual(S.probe_names_line("NOT SHOWN SP-08 which names are looked up: port 53 is not this test's")[0], "NOT SHOWN")
        self.assertEqual(S.probe_names_line("PASS SP-05")[0], None)


class RuleSeen(unittest.TestCase):
    HOSTS = {"i.ytimg.com", "*.googlevideo.com"}

    def test_built_in_and_not_overridden_passes(self):
        v, why = S.rule_seen({"1": "/usr/libexec/QtWebEngineProcess --type=zygote"}, "/usr/bin/ivx-system-ui", 0, self.HOSTS)
        self.assertEqual(v, "PASS")

    def test_not_built_in_fails(self):
        self.assertEqual(S.rule_seen({"1": "QtWebEngineProcess --type=zygote"}, "", 0, self.HOSTS)[0], "FAIL")

    def test_somebody_elses_rule_or_the_warning_fails(self):
        wide = {"1": 'QtWebEngineProcess --host-resolver-rules="MAP * 10.0.0.1"'}
        self.assertEqual(S.rule_seen(wide, "/usr/bin/ivx-system-ui", 0, self.HOSTS)[0], "FAIL")
        self.assertEqual(S.rule_seen({"1": "QtWebEngineProcess"}, "/usr/bin/ivx-system-ui", 2, self.HOSTS)[0], "FAIL")

    def test_the_same_rule_on_a_command_line_is_fine(self):
        same = {"1": 'QtWebEngineProcess --host-resolver-rules="MAP * ~NOTFOUND,EXCLUDE i.ytimg.com"'}
        self.assertEqual(S.rule_seen(same, "/usr/bin/ivx-system-ui", 0, self.HOSTS)[0], "PASS")


class ProcCmdline(unittest.TestCase):
    def test_the_rule_as_one_argument_with_spaces(self):
        """/proc gives the arguments NUL-separated; the rules are one argument with spaces (pi4-nuc-3, 78b6c76, its utility process)."""
        raw = "/usr/libexec/QtWebEngineProcess\0--type=utility\0--host-resolver-rules=MAP * ~NOTFOUND,EXCLUDE i.ytimg.com,EXCLUDE *.googlevideo.com\0--lang=en\0"
        rules = S.engine_rules(raw.replace("\0", "\n"))
        self.assertEqual(rules, ["MAP * ~NOTFOUND", "EXCLUDE i.ytimg.com", "EXCLUDE *.googlevideo.com"])
        self.assertEqual(S.judge_rules(rules, {"i.ytimg.com", "*.googlevideo.com"}), [])


class InlineHosts(unittest.TestCase):
    def test_inline_lists_are_read(self):
        """weather and web-radio write hosts: [a, b] (pi4-nuc-3, 78b6c76)."""
        got = S.plugin_hosts(["name: weather\nhosts: [api.met.no]\n",
                              "name: web-radio\nhosts: [ice2.somafm.com, \"stream.radioparadise.com\", de1.api.radio-browser.info]\nsystem:\n"])
        self.assertEqual(got, {"api.met.no", "ice2.somafm.com", "stream.radioparadise.com", "de1.api.radio-browser.info"})


class RuleSeenWords(unittest.TestCase):
    def test_no_utility_process_named_when_none_carries_it(self):
        _, why = S.rule_seen({"1": "QtWebEngineProcess\n--type=zygote"}, "/usr/bin/ivx-system-ui", 0, {"i.ytimg.com"})
        self.assertIn("0 of the 1", why)
        self.assertNotIn("utility", why)


class NearestAsker(unittest.TestCase):
    """claudia's guest, base 20261226195736, 22:34: www.googleapis.com forwarded 0.00 s after Nina's core asked, the engine's
    last question 0.39 s before: Nina's core's name, not the engine's."""
    def test_the_nearest_asker_owns_the_name(self):
        senders = [(99.61, 1001, ""), (100.0, 911, ""), (100.09, 1001, "")]
        got = S.join_names([(200.0, "www.googleapis.com")], senders, offset=100.0, engine_uid=1001)
        self.assertEqual(got, [("www.googleapis.com", [911], False)])

    def test_a_tie_is_held_against_the_engine(self):
        senders = [(99.98, 1001, ""), (99.99, 911, "")]
        got = S.join_names([(200.0, "x.example")], senders, offset=100.0, engine_uid=1001)
        self.assertEqual(got[0][1], [911, 1001])
        self.assertTrue(got[0][2])

    def test_the_engine_alone_is_the_engine(self):
        got = S.join_names([(200.0, "x.example")], [(99.99, 1001, "")], offset=100.0, engine_uid=1001)
        self.assertTrue(got[0][2])
