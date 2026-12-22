import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from product_check import findings, listens_beyond_loopback

SOCKET = "[Socket]\nListenStream=%t/mpd/socket\n"
CLEAN = {"base-files": {"/etc/hosts": ""},
         "openssl-conf": {"/etc/ssl/openssl.cnf": ""},
         "mpd": {"/etc/mpd.conf": 'bind_to_address "/run/mpd/socket"\n',
                 "/usr/lib/systemd/system/mpd.socket": SOCKET}}


def check(packages, features=("ssh-server-openssh", "allow-root-login")):
    return findings(packages, features, lambda p: list(packages[p]), lambda p, f: packages[p][f])


class ProductCheck(unittest.TestCase):
    def test_clean_image(self):
        self.assertEqual(check(CLEAN), [])

    def test_each_kind_is_found(self):
        cases = {
            "KUKSA": {"kuksa-certificates-agl-server": {"/etc/kuksa-val/Server.key": ""}},
            "credential /etc/x/x.token": {"x": {"/etc/x/x.token": ""}},
            "listens on 6600": {"mpd": {"/usr/lib/systemd/system/mpd.socket": SOCKET + "ListenStream=6600\n"}},
            "listens on any": {"mpd": {"/etc/mpd.conf": 'bind_to_address "any"\n'}},
            "mpd's default": {"mpd": {"/etc/mpd.conf": '# bind_to_address "/run/x"\n'}},
        }
        for expected, packages in cases.items():
            with self.subTest(expected):
                found = check({**CLEAN, **packages})
                self.assertEqual(len(found), 1, found)
                self.assertIn(expected, found[0])

    def test_open_logins(self):
        for feature in ("empty-root-password", "allow-empty-password", "debug-tweaks"):
            with self.subTest(feature):
                self.assertEqual(len(check(CLEAN, [feature])), 1)

    def test_addresses(self):
        text = "ListenStream=%s\n"
        for value, remote in (("127.0.0.1:6600", False), ("[::1]:6600", False), ("/run/mpd", False),
                              ("6600", True), ("0.0.0.0:6600", True), ("[::]:6600", True), ("192.168.1.2:6600", True)):
            with self.subTest(value):
                self.assertEqual(bool(listens_beyond_loopback("mpd.socket", text % value)), remote)


if __name__ == "__main__":
    unittest.main()
