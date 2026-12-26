"""ivxemu.station: a unit's Theia certificate from its fleet's own ground station, which enters the unit into the fleet's register.

A fleet's ground station serves only the units whose certificate its vault has issued. So the pack maker (ivxemu.unit) is a STATION of the
fleet: it shows its own certificate at the page (TLS on both sides) and signs a run for that one unit, good for an hour; the vault then
signs the unit's request, which the unit made in its own security zone (or the pack maker, for one that nobody reaches). The fleet's CA and its keys stay there.

    IVXEMU_STATION=FOLDER     station.key (0600, made here by ground-station's tools/station.py, never copied), station.crt, ca.crt (the fleet's CA)
    IVXEMU_STATION_PAGE=https://...     the ground station's page
    IVXEMU_STATION_WORKER=NAME          who stands at the station, for the register

    IVXEMU_STATION_FLEET=NAME           the fleet, when its CA is from before fleets had names; else the CA's own name says it

The unit's key for the update server is entered into the same register afterwards (update_key): the ground station lets a unit in at the
update server only with the key that stands there.

A run is a secret for its hour: it is not printed and not written to a file.
"""
import base64
import hashlib
import json
import os
import pathlib
import re
import secrets
import ssl
import stat
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

from ivxemu import pki

FOLDER = os.environ.get("IVXEMU_STATION", "")
PAGE = os.environ.get("IVXEMU_STATION_PAGE", "")
FLEET = os.environ.get("IVXEMU_STATION_FLEET", "")
WORKER = os.environ.get("IVXEMU_STATION_WORKER", "ivxemu")


def _u(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def request(csr, ident):
    """The public half in a unit's own request, when that is what it should be: one request, signed by its key, a P-256 one, for this unit
    and with nothing else in its name. It comes from a board: whatever else it says is not said again."""
    if len(csr) > 4096 or not re.fullmatch(rb"-----BEGIN CERTIFICATE REQUEST-----\n(?:[A-Za-z0-9+/=]{1,76}\n)+-----END CERTIFICATE REQUEST-----\n?", csr):
        raise RuntimeError("the unit's request is no certificate request")
    r = subprocess.run(["openssl", "req", "-verify", "-noout", "-subject", "-nameopt", "RFC2253"], input=csr, capture_output=True)
    if r.returncode or b"verify OK" not in r.stdout + r.stderr:          # openssl may end with 0 after a failure and only says so
        raise RuntimeError("the unit's request is not signed by its own key")
    if [x for x in r.stdout.decode(errors="replace").splitlines() if x.startswith("subject=")] != [f"subject=CN={ident}"]:
        raise RuntimeError("the unit's request is for another unit")
    public = pki._openssl("req", "-noout", "-pubkey", input=csr)
    if b"prime256v1" not in pki._openssl("pkey", "-pubin", "-noout", "-text", input=public):
        raise RuntimeError("the unit's request is for another kind of key: EC P-256 is asked")
    return public


def code_in(csr):
    """The enrolment code that a unit put in its request (challengePassword), or "" when it has none, or more than one."""
    said = pki._openssl("req", "-noout", "-text", "-nameopt", "RFC2253", input=csr).decode(errors="replace")
    got = re.findall(r"^\s*challengePassword\s*:(.*)$", said, re.M)
    return got[0] if len(got) == 1 and re.fullmatch("[0-9a-f]{32}", got[0]) else ""


class Station:
    def __init__(self, folder, page, worker=WORKER, fleet=FLEET):
        self.folder, self.page, self.worker = pathlib.Path(folder), page.rstrip("/"), worker
        self.key, self.crt, self.ca = (self.folder / n for n in ("station.key", "station.crt", "ca.crt"))
        for f in (self.key, self.crt, self.ca):
            if not f.is_file():
                raise RuntimeError(f"no station here: {f} is missing")
        if stat.S_IMODE(self.key.stat().st_mode) & 0o077:
            raise RuntimeError(f"{self.key} can be read by others: 0600 is asked")
        if not self.page.startswith("https://"):
            raise RuntimeError("the ground station's page: IVXEMU_STATION_PAGE=https://...")
        said = pki._openssl("x509", "-in", str(self.ca), "-noout", "-subject", "-nameopt", "multiline").decode()
        own = re.search(r"commonName\s*= perotheia fleet CA(?: (\S+))?\s*$", said, re.M)
        if not own:
            raise RuntimeError(f"{self.ca} is not a fleet's CA")
        if not (own[1] or fleet) or own[1] and fleet and own[1] != fleet:
            raise RuntimeError(f"which fleet: its CA says {own[1] or 'none'}, IVXEMU_STATION_FLEET {fleet or 'none'}")
        self.fleet = own[1] or fleet

    def run(self, ident):
        """The station's word for this one unit: text.signature.certificate."""
        text = json.dumps({"purpose": "provision-run", "fleet": self.fleet, "time": int(time.time()), "nonce": secrets.token_urlsafe(18),
                           "units": [ident], "worker": self.worker}).encode()
        return ".".join(map(_u, (text, pki._openssl("dgst", "-sha256", "-sign", str(self.key), input=text),
                                 pki._openssl("x509", "-in", str(self.crt), "-outform", "DER"))))

    def certificate(self, ident, csr):
        """The certificate for the unit's request (PEM), checked: for the same key, this unit's, of this fleet's CA."""
        public = request(csr, ident)
        got = self.ask("board-certificate", "certificate", ident, csr_pem=csr.decode(), lost="; " + self.orphan(ident))
        crt = str(got.get("cert_pem") or "").encode() if isinstance(got, dict) else b""
        self.check(crt, ident, public)
        return crt

    def ask(self, door, what, ident, lost="", **more):
        """The page's answer at one of its doors for a station, with a run of its own for this one unit."""
        tls = ssl.create_default_context(cafile=str(self.ca))
        tls.load_cert_chain(str(self.crt), str(self.key))
        ask = urllib.request.Request(f"{self.page}/api/pki/{door}", method="POST", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"device_id": ident, "run": self.run(ident), **more}).encode())
        try:
            with urllib.request.urlopen(ask, context=tls, timeout=60) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"the ground station refused the {what} ({e.code}): {e.read().decode(errors='replace')[:300]}") from None
        except (OSError, ValueError) as e:               # a URLError too; and TLS that the page ends after the handshake
            raise RuntimeError(f"the ground station gave no {what}: {getattr(e, 'reason', e)}{lost}") from None

    def update_key(self, ident, public):
        """The unit's own key for the update server (its public half, PEM) into the fleet's register, beside its certificate, which must
        stand there already. Once: another key later comes only with a new certificate. Returns (its SHA-256 as the register has it, whether it
        is new there)."""
        mine = hashlib.sha256(pki._openssl("pkey", "-pubin", "-outform", "DER", input=public.encode())).hexdigest()
        got = self.ask("update-key", "answer about the update key", ident, pubkey_pem=public)
        if not isinstance(got, dict) or (got.get("unit"), got.get("fleet"), got.get("update_key_sha256")) != (ident, self.fleet, mine) or not isinstance(got.get("entered"), bool):
            raise RuntimeError(f"the ground station's answer is not about this unit and this key: look at {ident} in the register")
        return mine, got["entered"]

    def check(self, crt, ident, public):
        with tempfile.TemporaryDirectory() as t:
            f = pathlib.Path(t) / "crt"
            f.write_bytes(crt)
            try:
                if pki._openssl("x509", "-in", str(f), "-noout", "-pubkey") != public:
                    raise RuntimeError("it is for another key")
                said = pki._openssl("x509", "-in", str(f), "-noout", "-subject", "-nameopt", "multiline").decode()
                if re.findall(r"commonName\s*= (.*)", said) != [ident]:
                    raise RuntimeError("it is for another unit")
                pki._openssl("verify", "-CAfile", str(self.ca), str(f))
            except RuntimeError as e:
                raise RuntimeError(f"the ground station's certificate is not taken: {' '.join(str(e).split())}; {self.orphan(ident)}") from None

    @staticmethod
    def orphan(ident):
        """The vault may have entered the unit before the answer was lost or refused: then a unit stands there that nobody has."""
        return f"if {ident} is in the fleet's register, have it revoked there"


def here():
    """The station that the environment names, or None."""
    return Station(FOLDER, PAGE) if FOLDER else None
