"""ivxemu.station: a unit's certificate from its fleet. A stand-in for the ground station checks the run and the request as the real one does."""
import base64
import hashlib
import http.server
import json
import os
import pathlib
import ssl
import subprocess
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
        self.assertEqual(self.fleet.ca.read_bytes(), got["theia-ca.crt"])
        self.assertEqual((self.d / "units/car-1/theia.crt").read_bytes(), got["theia.crt"])
        openssl("verify", "-CAfile", self.fleet.ca, self.d / "units/car-1/theia.crt")
        self.assertFalse((self.d / "pki").exists())                  # the emulator's own CA had no part in it
        self.assertEqual(ident, self.make("car-1", None))            # asked again: the same pack, with the fleet's CA still
        with tarfile.open(self.d / "units/car-1/ivx-unit.tar") as t:
            self.assertEqual(got["theia-ca.crt"], t.extractfile("theia-ca.crt").read())
        self.assertEqual(1, len(self.fleet.register))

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


if __name__ == "__main__":
    unittest.main()
