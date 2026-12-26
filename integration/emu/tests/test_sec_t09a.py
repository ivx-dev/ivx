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
