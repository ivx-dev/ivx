"""A unit's pack (ivxemu.unit): made once and kept, without a key for the server, on the first partition of the unit's image; and the
public half of the key that the unit made itself, announced to the server.
CONTROLs: another key under the same id is refused; a private key is not announced; an image that is there is not written over; no key is printed."""
import contextlib
import http.server
import io
import json
import os
import pathlib
import stat
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ivxemu import unit  # noqa: E402


class Server:
    """Mender's device list, as deviceauth's v2 calls show it."""
    def __init__(self):
        self.devices = []

    def find(self, device_id):
        return [d for d in self.devices if d["identity_data"] == {"device_id": device_id}]

    def _req(self, method, path, body):
        assert (method, path) == ("POST", "/api/management/v2/devauth/devices"), (method, path)
        self.devices.append({"identity_data": body["identity_data"], "auth_sets": [{"pubkey": body["pubkey"], "status": "preauthorized"}]})


    def accept(self, dev):
        for a in self.find(**dev["identity_data"])[0]["auth_sets"]:          # one is accepted, and the server refuses the others
            a["status"] = "accepted" if a["pubkey"] == dev["auth_sets"][0]["pubkey"] else "rejected"


def a_key(*form):
    """(private, public) of a key as a unit makes one in its zone."""
    key = subprocess.run(["openssl", "genpkey", *(form or ("-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256"))], capture_output=True, check=True).stdout
    return key.decode(), subprocess.run(["openssl", "pkey", "-pubout"], input=key, capture_output=True, check=True).stdout.decode()


class Unit(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = pathlib.Path(t.name)
        (self.d / "server.crt").write_text("a certificate\n")
        self.place = dict(local_ca=True, far=True, units=self.d / "units", pki_dir=self.d / "pki", server_crt=self.d / "server.crt")

    def make(self, name="car-1", server="192.0.2.10"):
        return unit.make(name, server, **self.place)

    def test_a_server_the_unit_cannot_reach(self):
        for server in ("127.0.0.1", "127.3.2.1", "169.254.10.1"):
            with self.subTest(server=server), self.assertRaisesRegex(ValueError, "the unit itself or no route"):
                self.make(server=server)
        self.assertFalse((self.d / "units/car-1").exists())          # nothing is made of a refused one
        self.make(server="192.0.2.10")                               # CONTROL: one it reaches is taken

    def test_a_boards_wifi(self):
        self.make()
        service = "wifi_020000000001_" + "Invented".encode().hex() + "_managed_psk"
        said = f"[{service}]\nName=Invented\nFavorite=true\nAutoConnect=true\nPassphrase=not-a-real-one\n"
        kept = self.d / "kept" / service
        kept.mkdir(parents=True)
        (kept / "settings").write_text(said + "Config.file=x\nConfig.ident=service_x\n")
        self.assertEqual(unit.wifi("car-1", self.d / "kept", units=self.place["units"]), 1)
        a = self.make()
        with tarfile.open(self.d / "units/car-1/ivx-unit.tar") as t:
            self.assertEqual(t.extractfile(f"wifi/{service}/settings").read().decode(), said)     # ConnMan would remove one with Config.file
            self.assertIn(f"  wifi/{service}/settings\n", t.extractfile("sums").read().decode())
        self.assertEqual(stat.S_IMODE((self.d / f"units/car-1/wifi/{service}/settings").stat().st_mode), 0o600)
        self.assertEqual(a, self.make())
        self.make("car-2")                                           # another unit has none of it
        self.assertNotIn(b"wifi", (self.d / "units/car-2/ivx-unit.tar").read_bytes())
        (kept / "settings").write_text(said.replace(service, "wifi_x"))
        for bad in (self.d / "kept", self.d / "nothing"):            # CONTROL: refused, and what the unit had stays
            with self.assertRaises(ValueError):
                unit.wifi("car-1", bad, units=self.place["units"])
        self.assertEqual((self.d / f"units/car-1/wifi/{service}/settings").read_text(), said)

    def test_who_enters_by_ssh(self):
        self.make()
        self.assertNotIn(b"ssh-keys", (self.d / "units/car-1/ivx-unit.tar").read_bytes())        # nobody, when nobody was named
        for kind in ("ed25519", "ecdsa"):
            subprocess.run(["ssh-keygen", "-q", "-t", kind, "-N", "", "-C", "somebody at home", "-f", str(self.d / kind)], check=True)
        pub = (self.d / "ed25519.pub").read_text()
        self.assertEqual(unit.ssh_keys("car-1", self.d / "ed25519.pub", units=self.place["units"]), 1)
        self.make()
        with tarfile.open(self.d / "units/car-1/ivx-unit.tar") as t:
            self.assertEqual(t.extractfile("ssh-keys").read().decode(), " ".join(pub.split()[:2]) + "\n")      # no comment goes along
            self.assertIn("  ssh-keys\n", t.extractfile("sums").read().decode())
        (self.d / "option.pub").write_text('command="id" ' + pub)
        (self.d / "none.pub").write_text("\n")
        for bad in ("ed25519", "ecdsa.pub", "option.pub", "none.pub"):                 # CONTROL: a private key, another kind, an option, nothing
            with self.assertRaises(ValueError) as e:
                unit.ssh_keys("car-1", self.d / bad, units=self.place["units"])
            self.assertNotIn("PRIVATE", str(e.exception))
        self.assertEqual((self.d / "units/car-1/ssh-keys").read_text(), " ".join(pub.split()[:2]) + "\n")

    def test_a_unit_that_makes_its_own_keys(self):
        near = dict(self.place, far=False, local_ca=False)
        with self.assertRaisesRegex(ValueError, "nobody could enter"):         # CONTROL: its request could not be read
            unit.make("car-1", "192.0.2.10", **near)
        self.assertFalse((self.d / "units/car-1").exists())
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(self.d / "k")], check=True)
        a = unit.make("car-1", "192.0.2.10", ssh=[self.d / "k.pub"], **near)
        self.assertEqual(a, unit.make("car-1", "192.0.2.11", **near))
        pack = (self.d / "units/car-1/ivx-unit.tar").read_bytes()
        self.assertNotIn(b"PRIVATE", pack)
        self.assertNotIn(b"theia", pack)
        with self.assertRaisesRegex(RuntimeError, "no certificate yet"):
            unit.known("car-1", self.d / "units")
        unit.forget("car-1", self.d / "units")
        with self.assertRaisesRegex(RuntimeError, "another name"):   # CONTROL: no second card of one unit
            unit.make("car-1", "192.0.2.10", ssh=[self.d / "k.pub"], **near)

    def test_a_unit_keeps_its_identity(self):
        a = self.make()
        pack = self.d / "units/car-1/ivx-unit.tar"
        first = pack.read_bytes()
        self.assertEqual((a, first), (self.make(), pack.read_bytes()))
        self.assertNotEqual(a, self.make("car-2"))
        self.assertEqual(a, self.make(server="192.0.2.11"))          # only the address is another
        with tarfile.open(pack) as t:
            got = {m.name: t.extractfile(m).read().decode() for m in t}
        self.assertEqual(sorted(got), ["device-id", "far", "made", "server", "server.crt", "sums", "theia.crt", "theia.key"])
        self.assertEqual(got["server"], "192.0.2.11 docker.mender.io s3.docker.mender.io\n")
        self.assertNotIn("PRIVATE", got["theia.crt"])
        self.assertEqual(got["far"], a + "\n")
        text = subprocess.run(["openssl", "x509", "-noout", "-text"], input=got["theia.crt"], capture_output=True, text=True).stdout
        self.assertIn(f"URI:theia:rig:{a}", text)
        subprocess.run(["openssl", "verify", "-CAfile", str(self.d / "pki/ca.crt"), str(self.d / "units/car-1/theia.crt")], check=True, capture_output=True)
        self.assertEqual(stat.S_IMODE((self.d / "units").stat().st_mode), 0o700)
        for f in (self.d / "units/car-1").iterdir():
            self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600, f)

    def test_a_pack_of_before_loses_the_key_for_the_server(self):
        self.make()
        (self.d / "units/car-1/mender.pem").write_text(a_key()[0])
        self.make()
        with tarfile.open(self.d / "units/car-1/ivx-unit.tar") as t:
            self.assertNotIn("mender.pem", t.getnames())

    def test_the_server_is_told_once(self):
        s, key = Server(), a_key()[1]
        self.make()
        self.assertEqual(["preauthorized"] * 2, [unit.register(s, "car-1", key, self.d / "units") for _ in range(2)])
        self.assertEqual(1, len(s.devices))
        self.assertRaises(RuntimeError, unit.register, s, "car-1", a_key()[1], self.d / "units")
        self.assertEqual(1, len(s.devices))

    def test_a_unit_that_asked_before_it_was_announced(self):
        s, key, units = Server(), a_key()[1], self.d / "units"
        s.devices.append({"identity_data": {"device_id": self.make()}, "auth_sets": [{"pubkey": key, "status": "pending"}]})
        self.assertRaises(RuntimeError, unit.register, s, "car-1", a_key()[1], units)       # CONTROL: another's key does not let it in
        self.assertEqual("pending", s.devices[0]["auth_sets"][0]["status"])
        self.assertEqual("accepted", unit.register(s, "car-1", key, units))
        s.devices[0]["auth_sets"][0]["status"] = "rejected"
        self.assertRaises(RuntimeError, unit.register, s, "car-1", key, units)

    def test_a_unit_with_a_new_key(self):
        s, old, new, units = Server(), a_key()[1], a_key()[1], self.d / "units"
        s.devices.append({"identity_data": {"device_id": self.make()}, "auth_sets": [{"pubkey": old, "status": "accepted"}]})
        with self.assertRaisesRegex(RuntimeError, "not asked"):
            unit.register(s, "car-1", new, units, new_key=True)
        s.devices[0]["auth_sets"].append({"pubkey": new, "status": "pending"})
        with self.assertRaisesRegex(RuntimeError, "another key"):            # CONTROL: never unasked
            unit.register(s, "car-1", new, units)
        with self.assertRaisesRegex(RuntimeError, "not asked"):              # CONTROL: nor for a third key
            unit.register(s, "car-1", a_key()[1], units, new_key=True)
        self.assertEqual("accepted", unit.register(s, "car-1", new, units, new_key=True))
        self.assertEqual(["rejected", "accepted"], [a["status"] for a in s.devices[0]["auth_sets"]])
        self.assertEqual("accepted", unit.register(s, "car-1", new, units))

    def test_only_a_public_key_is_announced(self):
        s, (private, public) = Server(), a_key()
        self.make()
        for bad in (private, public + private, "", "a key", public + public, public.replace("M", "!")):
            with self.assertRaises(ValueError) as no:
                unit.register(s, "car-1", bad, self.d / "units")
            self.assertNotIn(private.splitlines()[1], str(no.exception))
        self.assertEqual([], s.devices)

    def test_the_ground_station_tells_the_server(self):
        asked = []

        class Station(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                asked.append((self.path, self.headers["X-GS-Key"], json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                ok = asked[-1][1] == "k"
                self.send_response(200 if ok else 401)
                self.end_headers()
                self.wfile.write(json.dumps({"controller_id": asked[-1][2]["controller_id"], "status": "preauthorized"} if ok else {}).encode())

            def log_message(self, *a):
                pass

        s = http.server.HTTPServer(("127.0.0.1", 0), Station)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        ident, pub = self.make(), a_key()[1]
        key = self.d / "key"
        with mock.patch.multiple(unit, GS_URL=f"http://127.0.0.1:{s.server_port}/", GS_KEY_FILE=str(key)):
            key.write_text("# a comment\nGS_API_KEY=k\n")
            self.assertEqual("preauthorized", unit.register_gs("car-1", pub, self.d / "units"))
            self.assertRaises(ValueError, unit.register_gs, "car-1", a_key()[0], self.d / "units")
            self.assertEqual(1, len(asked))
            key.write_text("GS_API_KEY=wrong\n")
            with self.assertRaises(RuntimeError) as no:
                unit.register_gs("car-1", pub, self.d / "units")
            key.write_text("wrong\n")
            self.assertRaises(RuntimeError, unit.register_gs, "car-1", pub, self.d / "units")
        self.assertNotIn("wrong", str(no.exception))
        self.assertEqual(("/api/devices/preauthorize", ident), (asked[0][0], asked[0][2]["controller_id"]))
        self.assertEqual(pub, asked[0][2]["pubkey"])
        with mock.patch.object(unit, "GS_KEY_FILE", ""):
            self.assertRaises(RuntimeError, unit.register_gs, "car-1", pub, self.d / "units")

    def test_bad_names_and_addresses(self):
        for name, server in (("../x", "192.0.2.10"), ("", "192.0.2.10"), ("car-1", ""), ("car-1", "192.0.2.10 evil")):
            self.assertRaises(ValueError, self.make, name, server)

    def base(self):
        img = self.d / "base.wic"
        with open(img, "wb") as f:
            f.truncate(24 << 20)
        subprocess.run(["/sbin/sfdisk", "-q", str(img)], input="label: gpt\nstart=2048,size=20480,type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7\nsize=8192\n", text=True, check=True)
        subprocess.run(["mformat", "-i", f"{img}@@1048576", "-T", "20480", "-h", "16", "-s", "63"], check=True)
        return img

    @unittest.skipUnless(shutil.which("mformat") and shutil.which("mcopy"), "mtools is not here")
    def test_the_image_of_a_unit(self):
        img = self.base()
        ident, before, pack = self.make(), img.read_bytes(), (self.d / "units/car-1/ivx-unit.tar").read_bytes()
        public = unit._public(self.d / "units/car-1/theia.key")
        out = unit.into(img, "car-1", units=self.d / "units")
        self.assertEqual(("base-car-1.wic", 0o600, before), (out.name, stat.S_IMODE(out.stat().st_mode), img.read_bytes()))
        self.assertEqual((ident, public), unit.known("car-1", self.d / "units"))
        self.assertEqual(pack,
                         subprocess.run(["mtype", "-i", f"{out}@@1048576", "::ivx-unit.tar"], capture_output=True, check=True).stdout)
        self.assertRaises(FileExistsError, unit.into, img, "car-1", units=self.d / "units")

    @unittest.skipUnless(shutil.which("mformat") and shutil.which("mcopy"), "mtools is not here")
    def test_the_image_has_the_one_copy_of_its_secrets(self):
        img, units, out, err = self.base(), self.d / "units", io.StringIO(), io.StringIO()
        ident = self.make()
        self.make("car-2")
        (units / "car-1/mender.pem").write_text("a key of before\n")
        (units / "car-1/wifi/some").mkdir(parents=True)
        (units / "car-1/wifi/some/settings").write_text("Passphrase=x\n")
        pack, other = (units / "car-1/ivx-unit.tar").read_bytes(), sorted(p.name for p in (units / "car-2").iterdir())
        image = lambda: unit.main(["image", str(img), "car-1"])  # noqa: E731
        with mock.patch.object(unit, "UNITS", units), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            with mock.patch.object(unit.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "mcopy")):
                self.assertEqual(1, image())                         # not on the image: nothing is removed
            self.assertEqual(pack, (units / "car-1/ivx-unit.tar").read_bytes())
            self.assertTrue((units / "car-1/theia.key").exists())
            self.assertEqual(0, image())
            self.assertEqual(pack, subprocess.run(["mtype", "-i", f"{self.d / 'base-car-1.wic'}@@1048576", "::ivx-unit.tar"], capture_output=True, check=True).stdout)
            self.assertEqual(["device-id", "far", "made", "theia.crt"], sorted(p.name for p in (units / "car-1").rglob("*")))
            self.assertEqual(other, sorted(p.name for p in (units / "car-2").iterdir()))
            (self.d / "base-car-1.wic").unlink()
            self.assertEqual(1, image())                             # and not an image without a pack, or with a new one
        with self.assertRaisesRegex(RuntimeError, "another name"):
            self.make()
        self.assertEqual(ident, (units / "car-1/device-id").read_text().strip())
        self.assertIn("on its image already", err.getvalue())

    def test_the_command_prints_no_key_and_goes_on(self):
        s, out, err, (private, public) = Server(), io.StringIO(), io.StringIO(), a_key()
        (self.d / "list").write_text("car-1\nBAD\ncar-2\n")
        whole, told = unit.make, unit.register
        with mock.patch.object(unit.fleet, "Mender", lambda: s), mock.patch.object(unit, "make", lambda n, a, local_ca, far, ssh: whole(n, a, **dict(self.place, local_ca=local_ca, far=far, ssh=ssh))), \
                mock.patch.object(unit, "UNITS", self.d / "units"), \
                mock.patch.object(unit, "register", lambda m, n, k, new_key: told(m, n, k, self.d / "units", new_key)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(self.d / "k")], check=True)
            self.assertEqual(1, unit.main(["make", "--ssh-key", str(self.d / "k.pub"), "--list", str(self.d / "list"), "--server", "192.0.2.10"]))
            with self.assertRaises(SystemExit):                      # never many of them at once
                unit.main(["make", "--far", "--local-ca", "car-3", "car-4", "--server", "192.0.2.10"])
            self.assertEqual([], s.devices)                          # a pack alone tells the server nothing
            for text, rc in ((public, 0), (private, 1)):
                (self.d / "update.pub").write_text(text)
                self.assertEqual(rc, unit.main(["announce", "car-1", "--key", str(self.d / "update.pub")]))
            with mock.patch.object(unit.sys, "stdin", io.StringIO(public)):
                self.assertEqual(0, unit.main(["announce", "car-1", "--key", "-"]))
        self.assertEqual(["car-1", "car-2", "car-1", "car-1"], [line.split()[0] for line in out.getvalue().splitlines()])
        self.assertEqual(1, len(s.devices))
        self.assertNotIn("KEY-----", out.getvalue() + err.getvalue())


if __name__ == "__main__":
    unittest.main()
