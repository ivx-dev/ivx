"""ivxemu.station: a unit's certificate from its fleet. A stand-in for the ground station checks the run and the request as the real one does."""
import base64
import getpass
import hashlib
import http.server
import json
import os
import pathlib
import shutil
import socket
import ssl
import subprocess
import unittest.mock
import sys
import tarfile
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ivxemu import station, unit  # noqa: E402


def openssl(*a, input=None):
    return subprocess.run(["openssl", *map(str, a)], input=input, capture_output=True, check=True).stdout


def key(f):
    openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", f)
    os.chmod(f, 0o600)
    return f


class Fleet:
    """A CA with the name of a fleet's, and its page."""
    def __init__(self, d, name, named=True):
        d.mkdir()
        self.d, self.name, self.ca, self.register, self.answer, self.keys = d, name, d / "ca.crt", [], None, {}
        openssl("req", "-x509", "-new", "-key", key(d / "ca.key"), "-days", 2, "-subj", f"/O=perotheia fleet/CN=" + f"perotheia fleet CA {name if named else ''}".strip(),
                "-addext", "basicConstraints=critical,CA:TRUE", "-out", self.ca)

    def sign(self, csr, subject, san):
        (self.d / "csr").write_bytes(csr)
        (self.d / "ext").write_text(f"subjectAltName={san}\nextendedKeyUsage=clientAuth,serverAuth\n")
        return openssl("x509", "-req", "-in", self.d / "csr", "-CA", self.ca, "-CAkey", self.d / "ca.key", "-CAcreateserial", "-days", 2,
                       "-subj", subject, "-extfile", self.d / "ext")

    def station(self, d):
        d.mkdir(mode=0o700)
        csr = openssl("req", "-new", "-key", key(d / "station.key"), "-subj", "/CN=packs")
        (d / "station.crt").write_bytes(self.sign(csr, "/O=perotheia fleet/OU=station/CN=packs", "URI:theia:station:packs"))
        (d / "ca.crt").write_bytes(self.ca.read_bytes())
        return d

    def asked(self, body, door="board-certificate"):
        """(code, answer) as the vault gives them"""
        more = {"board-certificate": "csr_pem", "update-key": "pubkey_pem"}[door]
        text, sig, crt = (base64.urlsafe_b64decode(x + "=" * (-len(x) % 4)) for x in body["run"].split("."))
        (self.d / "s.der").write_bytes(crt)
        (self.d / "s.sig").write_bytes(sig)
        openssl("x509", "-inform", "DER", "-in", self.d / "s.der", "-out", self.d / "s.crt")
        openssl("verify", "-CAfile", self.ca, self.d / "s.crt")
        (self.d / "s.pub").write_bytes(openssl("x509", "-in", self.d / "s.crt", "-noout", "-pubkey"))
        openssl("dgst", "-sha256", "-verify", self.d / "s.pub", "-signature", self.d / "s.sig", input=text)
        run, ident = json.loads(text), body["device_id"]
        assert set(run) == {"purpose", "fleet", "time", "nonce", "units", "worker"} and set(body) == {"device_id", more, "run"}
        assert (run["purpose"], run["fleet"], run["units"]) == ("provision-run", self.name, [ident]) and abs(run["time"] - time.time()) < 60, run
        if door == "update-key":
            sha = hashlib.sha256(openssl("pkey", "-pubin", "-outform", "DER", input=body["pubkey_pem"].encode())).hexdigest()
            if ident not in self.register:
                return 409, {"detail": "no such active unit"}
            if self.keys.get(ident, sha) != sha:
                return 409, {"detail": "changes only by its renewal"}
            new = self.keys.setdefault(ident, None) is None
            self.keys[ident] = sha
            return 200, {"unit": ident, "fleet": self.name, "update_key_sha256": sha, "entered": new, "station": "packs"}
        assert b"CN = " + ident.encode() in openssl("req", "-noout", "-verify", "-subject", input=body["csr_pem"].encode())
        self.register.append(ident)
        return 200, {"ca_pem": self.ca.read_text(), "cert_pem": self.sign(body["csr_pem"].encode(), f"/O=perotheia fleet/OU=rig/CN={ident}", f"URI:theia:rig:{ident}").decode()}

    def open(self):
        me = self
        csr = openssl("req", "-new", "-key", key(self.d / "page.key"), "-subj", "/CN=page")
        (self.d / "page.crt").write_bytes(self.sign(csr, "/CN=page", "IP:127.0.0.1"))

        class Page(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                try:
                    assert self.path.startswith("/api/pki/")
                    code, got = me.answer(body) if me.answer else me.asked(body, self.path.removeprefix("/api/pki/"))
                except (AssertionError, KeyError, subprocess.CalledProcessError) as e:
                    code, got = 422, {"detail": str(e)}
                out = json.dumps(got).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *a):
                pass
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(self.d / "page.crt", self.d / "page.key")
        tls.load_verify_locations(self.ca)
        tls.verify_mode = ssl.CERT_REQUIRED                         # as the page: no certificate of the fleet, no answer
        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
        self.http.handle_error = lambda *a: None
        self.http.socket = tls.wrap_socket(self.http.socket, server_side=True)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        return f"https://127.0.0.1:{self.http.server_address[1]}"


class Stations(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = pathlib.Path(t.name)
        (self.d / "server.crt").write_text("a certificate\n")
        self.fleet = Fleet(self.d / "main", "main")
        self.page = self.fleet.open()
        self.addCleanup(self.fleet.http.server_close)
        self.addCleanup(self.fleet.http.shutdown)
        self.at = self.fleet.station(self.d / "station")

    def make(self, name, by, **more):
        more.setdefault("far", True)                                 # certified at once, here: what these tests are about; certify's are below
        return unit.make(name, "192.0.2.10", units=self.d / "units", pki_dir=self.d / "pki", server_crt=self.d / "server.crt", by=by, **more)

    def refused(self, words, by):
        with self.assertRaisesRegex(RuntimeError, words) as e:
            self.make("car-9", by)
        self.assertNotIn("PRIVATE", str(e.exception))
        self.assertFalse((self.d / "units/car-9").exists())          # whole or not at all

    def test_a_unit_of_the_fleet(self):
        ident = self.make("car-1", station.Station(self.at, self.page))
        self.assertEqual([ident], self.fleet.register)
        self.assertEqual("perotheia fleet CA main", unit.issuer("car-1", self.d / "units"))
        with tarfile.open(self.d / "units/car-1/ivx-unit.tar") as t:
            got = {n: t.extractfile(n).read() for n in t.getnames()}
        self.assertNotIn("theia-ca.crt", got)                        # the image has its fleet's
        self.assertEqual(ident + "\n", got["far"].decode())
        self.assertEqual((self.d / "units/car-1/theia.crt").read_bytes(), got["theia.crt"])
        openssl("verify", "-CAfile", self.fleet.ca, self.d / "units/car-1/theia.crt")
        self.assertFalse((self.d / "pki").exists())                  # the emulator's own CA had no part in it
        self.assertEqual(ident, self.make("car-1", None))            # asked again: the same pack, with the fleet's CA still
        with tarfile.open(self.d / "units/car-1/ivx-unit.tar") as t:
            self.assertEqual(got["theia.crt"], t.extractfile("theia.crt").read())
        self.assertEqual(1, len(self.fleet.register))

    def test_a_unit_of_this_machines_ca_is_named_as_the_fleets_vault_names_one(self):
        # A tester's image (-lab-) trusts this machine's CA, and its zone (meta-ivx, ivx-zone) still takes for Theia only a
        # certificate named as the vault names a unit: this subject and these names, nothing else; read as the zone reads them.
        ident = self.make("car-3", None, local_ca=True)
        crt = self.d / "units/car-3/theia.crt"
        self.assertEqual(f"subject=OU=rig,O=perotheia fleet,CN={ident}",
                         openssl("x509", "-in", crt, "-noout", "-subject", "-nameopt", "RFC2253").decode().strip())
        self.assertEqual(f"URI:theia:rig:{ident}, DNS:{ident}, DNS:rig.fleet.theia",
                         openssl("x509", "-in", crt, "-noout", "-ext", "subjectAltName").decode().splitlines()[1].strip())
        openssl("verify", "-CAfile", self.d / "pki/ca.crt", crt)

    def test_its_update_key_into_the_register(self):
        by, units = station.Station(self.at, self.page), self.d / "units"
        a, b = (openssl("pkey", "-in", key(self.d / k), "-pubout").decode() for k in "ab")
        ident = self.make("car-1", by)
        sha = hashlib.sha256(openssl("pkey", "-pubin", "-outform", "DER", input=a.encode())).hexdigest()
        self.assertEqual(f"update key {sha} entered", unit.register_station("car-1", a, units, by))
        self.assertEqual(f"update key {sha} was there already", unit.register_station("car-1", a, units, by))
        with self.assertRaisesRegex(RuntimeError, "409.*only by its renewal"):       # CONTROL: another key does not take its place
            unit.register_station("car-1", b, units, by)
        self.assertEqual({ident: sha}, self.fleet.keys)
        with self.assertRaises(ValueError) as e:                                      # CONTROL: a private key goes nowhere
            unit.register_station("car-1", (self.d / "a").read_text(), units, by)
        self.assertNotIn("PRIVATE", str(e.exception))
        self.make("car-2", None, local_ca=True)                                      # CONTROL: a unit that the fleet does not know
        with self.assertRaisesRegex(RuntimeError, "409.*no such"):
            unit.register_station("car-2", b, units, by)
        good = {"unit": ident, "fleet": "main", "update_key_sha256": sha, "entered": True}
        for wrong in ({"unit": "x"}, {"fleet": "other"}, {"update_key_sha256": "0" * 64}, {"entered": "yes"}):
            self.fleet.answer = lambda _, w=wrong: (200, {**good, **w})
            with self.assertRaisesRegex(RuntimeError, "not about this unit"):
                unit.register_station("car-1", a, units, by)
        with self.assertRaisesRegex(RuntimeError, "no station"):
            unit.register_station("car-1", a, units)

    def test_control_without_the_station_the_fleet_does_not_know_it(self):
        self.refused("no station of a fleet", None)                  # not unasked
        self.assertFalse((self.d / "pki").exists())
        self.make("car-2", None, local_ca=True)
        self.assertEqual("IVX Emulator Fleet CA", unit.issuer("car-2", self.d / "units"))
        self.assertEqual([], self.fleet.register)
        with self.assertRaises(subprocess.CalledProcessError):
            openssl("verify", "-CAfile", self.fleet.ca, self.d / "units/car-2/theia.crt")

    def test_what_is_not_taken(self):
        by, other = station.Station(self.at, self.page), Fleet(self.d / "other", "other")
        self.fleet.answer = lambda b: (403, {"detail": "not this unit"})
        self.refused("403.*not this unit", by)
        self.fleet.answer = lambda b: (200, {"cert_pem": ""})
        self.refused("not taken.*if [0-9a-f-]{36} is in the fleet's register", by)
        csr = openssl("req", "-new", "-key", key(self.d / "k"), "-subj", "/CN=x")
        self.fleet.answer = lambda b: (200, {"cert_pem": self.fleet.sign(csr, f"/CN={b['device_id']}", "DNS:x").decode()})
        self.refused("another key", by)
        self.fleet.answer = lambda b: (200, {"cert_pem": self.fleet.sign(b["csr_pem"].encode(), "/CN=x", "DNS:x").decode()})
        self.refused("another unit", by)
        self.fleet.answer = lambda b: (200, {"cert_pem": other.sign(b["csr_pem"].encode(), f"/CN={b['device_id']}", "DNS:x").decode()})
        self.refused("not taken", by)

    def test_another_fleets_station_or_page(self):
        other = Fleet(self.d / "other", "other")
        at = other.station(self.d / "others")
        self.refused("no certificate.*if [0-9a-f-]{36} is", station.Station(at, self.page))       # the page is not of its fleet
        (at / "ca.crt").write_bytes(self.fleet.ca.read_bytes())
        self.refused("no certificate", station.Station(at, self.page))       # nor it of the page's
        self.assertEqual([], self.fleet.register)

    def test_a_ca_from_before_fleets_had_names(self):
        old = Fleet(self.d / "old", "main", named=False)
        page = old.open()
        self.addCleanup(old.http.server_close)
        self.addCleanup(old.http.shutdown)
        at = old.station(self.d / "olds")
        self.assertRaisesRegex(RuntimeError, "which fleet", station.Station, at, page)
        self.assertEqual([self.make("car-1", station.Station(at, page, fleet="main"))], old.register)
        self.assertRaisesRegex(RuntimeError, "which fleet", station.Station, self.at, self.page, fleet="other")

    def test_a_station_that_is_not_whole(self):
        os.chmod(self.at / "station.key", 0o640)
        self.assertRaisesRegex(RuntimeError, "0600", station.Station, self.at, self.page)
        os.chmod(self.at / "station.key", 0o600)
        self.assertRaisesRegex(RuntimeError, "https", station.Station, self.at, "http://127.0.0.1")
        (self.at / "station.crt").unlink()
        self.assertRaisesRegex(RuntimeError, "missing", station.Station, self.at, self.page)


SSHD = shutil.which("sshd") or shutil.which("sshd", path="/usr/sbin:/sbin")


@unittest.skipUnless(SSHD, "no SSH server here")
class Certified(Stations):
    """The key that the unit made: its request is read over SSH and its certificate laid there. The unit's shell is a real one."""
    def setUp(self):
        super().setUp()
        self.zone, self.by = self.d / "zone", station.Station(self.at, self.page)
        self.zone.mkdir()
        for k in ("mine", "another", "host", "host2"):
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(self.d / k)], check=True)
        self.answer("host")
        self.ident = self.make("car-1", None, far=False, ssh=[self.d / "mine.pub"])
        with tarfile.open(self.d / "units/car-1/ivx-unit.tar") as t:                  # what the card alone has
            self.code = t.extractfile("enrol-code").read().decode().strip()
        unit.forget("car-1", self.d / "units")

    def answer(self, host):
        if getattr(self, "sshd", None):
            self.sshd.terminate()
            self.sshd.wait()
        else:
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                self.port = s.getsockname()[1]
        (self.d / "conf").write_text(f"Port {self.port}\nListenAddress 127.0.0.1\nHostKey {self.d / host}\nPidFile none\nStrictModes no\nUsePAM no\n"
                                     f"PasswordAuthentication no\nAuthorizedKeysFile {self.d}/mine.pub\n" + getattr(self, "forced", ""))
        self.sshd = subprocess.Popen([SSHD, "-D", "-f", str(self.d / "conf")], stderr=subprocess.DEVNULL)
        self.addCleanup(self.sshd.wait)
        self.addCleanup(self.sshd.terminate)
        for _ in range(100):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", self.port)) == 0:
                    return
            time.sleep(0.05)
        self.fail("the SSH server does not start")

    def request(self, cn=None, *form, k="zone.key", code=None, attributes=None):
        f = self.d / k
        if not f.exists():
            openssl("genpkey", *(form or ("-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256")), "-out", f)
        said = f"challengePassword={self.code if code is None else code}" if attributes is None else attributes
        # the name stands in the file too: with -subj openssl leaves the attributes out, and says nothing
        name = "\n".join(f"{i}.{part}" for i, part in enumerate((cn or f"/CN={self.ident}")[1:].split("/")))
        (self.d / "req.cnf").write_text(f"[req]\nprompt=no\ndistinguished_name=n\nattributes=a\n[n]\n{name}\n[a]\n{said}\n")
        csr = openssl("req", "-new", "-key", f, "-config", self.d / "req.cnf")
        (self.zone / "device.csr").write_bytes(csr)
        return csr

    def certify(self, name="car-1", key="mine", **more):
        return unit.certify(name, f"{getpass.getuser()}@127.0.0.1", self.d / key, self.port, self.d / "units", more.pop("by", self.by), pki_dir=self.d / "pki", zone=str(self.zone), **more)

    def unit_says(self, supervisor, com=False, refused=False):
        """What the unit's own systemctl and pidof answer: a shell of this machine, with those two in front."""
        b = self.d / "unit-bin"
        b.mkdir(exist_ok=True)
        (b / "systemctl").write_text(f"#!/bin/sh\necho {supervisor}\n")
        (b / "pidof").write_text("#!/bin/sh\n" + ('[ "$1" = com ] && echo 4242\n' if com else "exit 1\n"))
        for f in b.iterdir():
            f.chmod(0o755)
        (self.zone / "device.crt.refused").unlink(missing_ok=True)
        if refused:
            (self.zone / "device.crt.refused").write_text("set aside by the zone")
        self.forced = f'ForceCommand PATH={b}:$PATH; eval "$SSH_ORIGINAL_COMMAND"\n'
        self.answer("host")

    def test_theia_is_active_only_when_com_runs(self):
        """The supervisor runs its other services without com when the zone does not take the certificate: active says nothing alone."""
        self.request()
        with unittest.mock.patch.object(unit, "SETTLE", 0.3, create=True):
            self.unit_says("active")
            self.assertEqual("down: com does not run (theia-supervisor active, 0.3 s after)", self.certify()[1])
            self.unit_says("active", refused=True)
            self.assertEqual(f"down: com, for the zone refused its certificate ({self.zone}/device.crt.refused)", self.certify()[1])
            self.unit_says("failed")
            self.assertEqual("down: theia-supervisor is failed", self.certify()[1])
            self.unit_says("active", com=True)
            self.assertEqual("active", self.certify()[1])       # CONTROL: each time laid again, the fleet asked once
        self.assertEqual([self.ident], self.fleet.register)

    def no(self, words, **more):
        with self.assertRaisesRegex(RuntimeError, words):
            self.certify(**more)
        self.assertEqual([], [p.name for p in self.zone.iterdir() if p.name != "device.csr"])

    def test_the_units_own_key(self):
        self.make("car-3", None, far=False, ssh=[self.d / "mine.pub"])
        with tarfile.open(self.d / "units/car-3/ivx-unit.tar") as t:
            self.assertEqual(["device-id", "enrol-code", "made", "server", "server.crt", "ssh-keys", "sums"], sorted(t.getnames()))
            self.assertNotEqual(self.code, t.extractfile("enrol-code").read().decode().strip())
        self.assertEqual([], self.fleet.register)                    # a pack alone enters nobody
        self.request()
        host, _ = self.certify()
        self.assertIn(host, subprocess.run(["ssh-keygen", "-lf", str(self.d / "host.pub")], capture_output=True, text=True).stdout)
        laid = self.zone / "device.crt"
        self.assertEqual(([self.ident], 0o644), (self.fleet.register, laid.stat().st_mode & 0o777))
        self.assertEqual(openssl("pkey", "-in", self.d / "zone.key", "-pubout"), openssl("x509", "-in", laid, "-noout", "-pubkey"))
        openssl("verify", "-CAfile", self.fleet.ca, laid)
        self.assertEqual(sorted(["device.crt", "device.csr"]), sorted(p.name for p in self.zone.iterdir()))
        laid.unlink()
        self.certify()                                               # again: laid again, and the fleet is not asked twice
        self.assertTrue(laid.exists())
        self.assertEqual([self.ident], self.fleet.register)

    def test_laid_to_be_looked_at(self):
        """A unit whose zone looks at the certificate first gets it under the name that it waits for; device.crt is the zone's to write."""
        waits, was = self.d / "waits", unit.ZONE_WAITS
        self.addCleanup(setattr, unit, "ZONE_WAITS", was)
        unit.ZONE_WAITS = str(waits)
        self.request()
        for text, name in (("[Path]\nPathExists=/security-zone/certs/device.crt.laid\n", "device.crt.laid"),
                           ("[Path]\nPathExists=/security-zone/certs/device.crt\n", "device.crt")):      # CONTROL: one from before
            waits.write_text(text)
            self.certify()
            self.assertEqual(sorted([name, "device.csr"]), sorted(p.name for p in self.zone.iterdir()))
            openssl("verify", "-CAfile", self.fleet.ca, self.zone / name)
            (self.zone / name).unlink()

    def test_started_again_with_its_certificate(self):
        """The unit removes its request once its certificate is good (ivx-zone): at the next start there is nothing to ask."""
        self.request()
        host, _ = self.certify()
        (self.zone / "device.csr").unlink()
        self.assertEqual(host, self.certify()[0])
        self.assertEqual(([self.ident], ["device.crt"]), (self.fleet.register, [p.name for p in self.zone.iterdir()]))
        laid = self.zone / "device.crt"
        for other in (b"another certificate\n", None):               # CONTROL: neither with one that is not ours, nor with none
            laid.write_bytes(other) if other else laid.unlink()
            with self.assertRaisesRegex(RuntimeError, "no request for Theia's key yet"):
                self.certify()

    def test_control_a_shared_connection_is_not_used(self):
        """This machine's SSH settings may share connections: then one that is open serves whoever comes, with any key."""
        real, shared, tools = shutil.which("ssh"), self.d / "shared", self.d / "tools"
        tools.mkdir()
        (self.d / "settings").write_text(f"Host *\nControlMaster auto\nControlPath {shared}\n")
        (tools / "ssh").write_text(f'#!/bin/sh\nexec {real} -F {self.d / "settings"} "$@"\n')
        (tools / "ssh").chmod(0o755)
        to = ["-p", str(self.port), "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", "-o", "IdentityAgent=none", "-o", "StrictHostKeyChecking=no",
              "-o", "UserKnownHostsFile=/dev/null", "-q", f"{getpass.getuser()}@127.0.0.1"]
        self.request()
        with unittest.mock.patch.dict(os.environ, PATH=f"{tools}:{os.environ['PATH']}"):
            master = subprocess.Popen(["ssh", "-i", str(self.d / "mine"), "-N", *to], stdin=subprocess.DEVNULL)
            self.addCleanup(master.wait)
            self.addCleanup(master.terminate)
            for _ in range(100):
                if shared.exists():
                    break
                time.sleep(0.05)
            self.assertEqual(0, subprocess.run(["ssh", "-i", str(self.d / "another"), *to, "true"]).returncode)      # it does serve another key
            self.no("does not answer|does not let in", key="another")
            self.assertEqual([], self.fleet.register)
            self.certify()                                           # and with its own key it enters by itself, and sees the host's key
        self.assertIn("ssh-ed25519", (self.d / "units/car-1/known_hosts").read_text())

    def test_control_what_a_unit_may_not_ask(self):
        self.no("no request")
        for cn in ("/CN=another", f"/O=x/CN={self.ident}", f"/CN={self.ident}/CN=x"):
            self.request(cn)
            self.no("another unit")
        self.request(None, "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048", k="rsa")
        self.no("another kind of key")
        self.request(None, "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-384", k="p384")
        self.no("another kind of key")
        good = self.request()
        der = bytearray(openssl("req", "-outform", "DER", input=good))
        der[-1] ^= 1                                                 # its signature is another
        lines = base64.encodebytes(bytes(der)).decode().replace("\n", "")
        torn = "-----BEGIN CERTIFICATE REQUEST-----\n" + "".join(lines[i:i + 64] + "\n" for i in range(0, len(lines), 64)) + "-----END CERTIFICATE REQUEST-----\n"
        for bad, words in ((torn.encode(), "not signed"), (good + good, "no certificate request"), (b"x" * 6000, "no certificate request"),
                           (good + openssl("pkey", "-in", self.d / "zone.key"), "no certificate request")):
            (self.zone / "device.csr").write_bytes(bad)
            self.no(words)
        self.assertEqual([], self.fleet.register)

    def test_control_the_code_of_the_pack(self):
        here = b"".join(p.read_bytes() for p in (self.d / "units/car-1").rglob("*") if p.is_file())
        self.assertNotIn(self.code.encode(), here)                   # this machine cannot say it any more
        for wrong in (dict(attributes=""), dict(code="0" * 32), dict(code=self.code[:-1]), dict(code=self.code.upper() + "x"),
                      dict(attributes=f"unstructuredName={self.code}")):
            self.request(**wrong)
            with self.assertRaisesRegex(RuntimeError, "does not have the code") as e:
                self.certify()
            self.assertNotIn(self.code, str(e.exception))
        self.assertEqual([], self.fleet.register)
        self.request()
        self.fleet.answer = lambda b: (503, {"detail": "not now"})
        self.no("503")                                               # nothing was signed: the code is not used
        self.fleet.answer = None
        self.certify()
        self.assertEqual([self.ident], self.fleet.register)
        self.assertFalse((self.d / "units/car-1/enrol-code.sha256").exists())
        (self.d / "units/car-1/theia.crt").unlink()                  # CONTROL: the right code once more, and no certificate here
        (self.zone / "device.crt").unlink()
        self.no("no enrolment code open")
        self.assertEqual([self.ident], self.fleet.register)

    def test_control_who_answers(self):
        self.request()
        self.no("does not let in", key="another")
        self.certify()
        (self.zone / "device.crt").unlink()
        self.answer("host2")                                         # somebody else at the unit's address
        self.no("another host key")

    def test_control_another_key_than_the_certified_one(self):
        self.request()
        self.certify()
        (self.zone / "device.crt").unlink()
        self.request(k="second.key")
        self.no("another key.*revoked")
        self.assertEqual([self.ident], self.fleet.register)

    def test_control_not_without_somebody_to_ask(self):
        self.request()
        self.no("no station of a fleet", by=None)
        self.certify(by=None, local_ca=True)
        self.assertEqual(("IVX Emulator Fleet CA", []), (unit.issuer("car-1", self.d / "units"), self.fleet.register))

    def test_control_a_far_unit_is_not_asked(self):
        self.make("car-2", self.by)
        self.no("--far", name="car-2")
        with self.assertRaisesRegex(RuntimeError, "another name"):   # nor does one kind become the other
            self.make("car-2", self.by, far=False, ssh=[self.d / "mine.pub"])
        self.make("car-4", None, far=False, ssh=[self.d / "mine.pub"])
        with self.assertRaisesRegex(RuntimeError, "another name"):
            self.make("car-4", self.by)


# the inherited tests are Stations' own and run there
for _n in [n for n in dir(Stations) if n.startswith("test_")]:
    setattr(Certified, _n, None)


if __name__ == "__main__":
    unittest.main()
