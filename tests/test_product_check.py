import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from product_check import findings, listens_beyond_loopback, python_users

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
            "theia-framework: not for a device": {"theia-framework": {}},
            "theia-services-dev: not for a device": {"theia-services-dev": {}},
            "theia-app needs Python": {"theia-rig": {"/usr/share/mender/modules/v3/theia-app": ""}},
            "seed_defaults.json needs Python": {"x": {"/opt/theia/config/seed_defaults.json": ""}},
            "mpd's default": {"mpd": {"/etc/mpd.conf": '# bind_to_address "/run/x"\n'}},
        }
        for expected, packages in cases.items():
            with self.subTest(expected):
                found = check({**CLEAN, **packages})
                self.assertEqual(len(found), 1, found)
                self.assertIn(expected, found[0])

    def test_python_is_one_finding(self):
        found = check({**CLEAN, "python3-core": {}, "libpython3.14-1.0": {}, "pythonic-font": {}})
        self.assertEqual(found, ["Python on the device, 2 packages: libpython3.14-1.0 python3-core"])

    def layer(self, files):
        with TemporaryDirectory() as tmp:
            for name, text in files.items():
                path = Path(tmp) / "meta-x" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
            return python_users([Path(tmp) / "meta-x"])

    def test_a_layer_without_python(self):
        self.assertEqual(self.layer({
            "recipes-a/a/a.bb": 'DEPENDS = "python3-native"\ninherit python3native\n# RDEPENDS:${PN} = "python3-core"\n'
                                'RDEPENDS:${PN} = "bash mpd"\nIMAGE_INSTALL:remove = "kuksa-client"\n',
            "recipes-a/a/files/run": "#!/bin/sh\nexec a\n",
            "scripts/ci": "#!/usr/bin/env python3\n"}), [])

    def test_python_in_a_layer(self):
        for name, text in {
                "recipes-a/a/a.bb": 'RDEPENDS:${PN} = "bash \\\n    python3-json"\n',
                "recipes-a/a/b.bbappend": 'RRECOMMENDS:${PN}:append = " kuksa-client"\n',
                "dynamic-layers/q/recipes-a/i/i.bbappend": 'IMAGE_INSTALL:append = " python3-core"\n',
                "recipes-a/i/w.bb": 'RDEPENDS:${PN} ?= "python3"\n',
                "recipes-a/a/files/tool.py": "pass\n",
                "recipes-a/a/files/tool": "#!/usr/bin/env python3\n"}.items():
            with self.subTest(name):
                self.assertEqual(len(self.layer({name: text})), 1)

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
