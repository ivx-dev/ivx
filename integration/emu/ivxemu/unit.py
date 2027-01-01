"""ivxemu.unit: a unit's identity, made on this machine before the unit's first start (nobody accepts anything by hand).

    python -m ivxemu.unit make NAME... --ssh-key KEY.pub [--list FILE]     # packs for one unit or for hundreds
    python -m ivxemu.unit make NAME --wifi FOLDER        # and the Wi-Fi of that one board, as its ConnMan kept it
    python -m ivxemu.unit image IMAGE.wic NAME [--out F] # a copy of the image for that unit: write it to the card, nothing else
    python -m ivxemu.unit certify NAME --ssh root@UNIT -i KEY    # after its first start: the certificate for the key that it made for Theia
    python -m ivxemu.unit make NAME --far                # one unit that nobody can reach at its first start: its key for Theia in the pack
    python -m ivxemu.unit announce NAME --key FILE       # after its first start: the public half of the key that it made itself
    python -m ivxemu.unit announce NAME --key FILE --by station    # the same into the register of a real fleet, which lets it in by that

A pack is one tar file: the unit's device id (a UUID), who enters it by SSH, the server's address and certificate. The image's first
start (ivx-unit in meta-ivx-emu) takes it from the boot partition and removes it.

No private key is in it: the unit makes its own in its security zone at its first start, and they never leave it. For Mender's server the
public half (/security-zone/certs/update.pub) is read from the unit and announced with {"device_id": ...}; the server then lets the unit
in at its next call. For Theia the unit's request (/security-zone/certs/device.csr) is read over SSH, the fleet's ground station that
IVXEMU_STATION names has it signed (ivxemu.station; with --local-ca the CA of ivxemu.pki, whose key stays here: no real fleet knows such
a unit), and the certificate is written back, where the zone looks at it and starts Theia (`certify`). So such a pack without a key for
SSH is refused here. Whoever answers at a unit's address could hand over a request of its own: so the pack has a code for this one unit
(`enrol-code`, 128 random bits), the unit puts it into its request, and only a request with it is signed, once. Here only the code's
SHA-256 stays, and goes when the certificate is there. The host key of the first answer is the unit's from then on: compare its fingerprint where that can be done.

A unit that is out of reach at its first start is made by name with --far, once: its pack has a key and a certificate for Theia, made here,
and the file `far`. The unit's zone takes the key in and notes where it came from.

A unit's pack waits here (IVXEMU_UNITS, 0700) until it is on its image, and no longer: `image` reads it back from there and then removes
the pack and the unit's private key from this machine; its id and certificate stay. The image is then the one copy, a secret until the
unit has started; delete it here after that. A card to be written anew without it is another unit, with a new NAME. Two cards with
one pack that run at once are one unit twice. No key is printed.
"""
import argparse
import io
import hashlib
import hmac
import ipaddress
import json
import os
import pathlib
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
import uuid

from ivxemu import fleet, pki, station
from ivxemu.places import place

UNITS = place("IVXEMU_UNITS", "units")
SERVER = os.environ.get("IVXEMU_UNIT_SERVER", "")          # the server's address as the unit sees it
GS_URL = os.environ.get("IVXEMU_GS_URL", "http://localhost:8088")
GS_KEY_FILE = os.environ.get("IVXEMU_GS_KEY_FILE", "")
NAMES = "docker.mender.io s3.docker.mender.io"             # what the server's certificate is made for
PACK = "ivx-unit.tar"
WIFI = r"wifi_[0-9a-f]{12}_([0-9a-f]{2}){1,32}_managed_psk"


def _public(key):
    return pki._openssl("pkey", "-in", str(key), "-pubout").decode()


def public_half(text):
    """The public key in this text as OpenSSL writes it; anything else, and above all a private key, is refused and not repeated."""
    if "PRIVATE" in text or text.count("-----BEGIN") != 1 or "-----BEGIN PUBLIC KEY-----" not in text:
        raise ValueError("not one public key (PEM, BEGIN PUBLIC KEY)")
    try:
        return pki._openssl("pkey", "-pubin", input=text.encode()).decode()
    except Exception:
        raise ValueError("a public key that OpenSSL cannot read") from None


def _tar(files):
    """The same bytes for the same files."""
    files = dict(files)
    files["sums"] = "".join(f"{hashlib.sha256(files[n]).hexdigest()}  {n}\n" for n in sorted(files)).encode()
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w", format=tarfile.USTAR_FORMAT) as t:
        for n in sorted(files):
            i = tarfile.TarInfo(n)
            i.size, i.mode = len(files[n]), 0o600
            t.addfile(i, io.BytesIO(files[n]))
    return out.getvalue()


def signed(ident, csr, by=None, local_ca=False, pki_dir=pki.PKI_DIR):
    """The certificate for a unit's request. by: the station that asks the fleet; without it the one that the environment names. local_ca: a
    unit for this machine's tests alone, by ivxemu.pki's CA. Neither: none, for a real fleet's server would refuse the unit, and only then."""
    if local_ca:
        station.request(csr, ident)
        # Named as the fleet's vault names a unit (the ground station's vault, issue(), role rig), for an image's zone takes no other:
        # CN = the unit, O = perotheia fleet, OU = rig, and the names theia:rig:<id>, <id>, rig.fleet.theia alone.
        return pki.sign_csr(csr, "rig", ident, dns=(ident, "rig.fleet.theia"), pki_dir=pki_dir, subject=f"/CN={ident}/O=perotheia fleet/OU=rig")
    by = by or station.here()
    if not by:
        raise RuntimeError("no station of a fleet here (IVXEMU_STATION): --local-ca makes a unit for this machine's tests, which no fleet knows")
    return by.certificate(ident, csr)


def make(name, server, units=UNITS, pki_dir=pki.PKI_DIR, server_crt=None, by=None, local_ca=False, far=False, ssh=()):
    """The unit's pack, made if it has none; the id and what it has stay when only the server's address is another. Returns its device id.
    ssh: files with the public keys that enter it. far: a unit that nobody reaches at its first start, with its key and certificate for
    Theia (by, local_ca: see signed)."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", name):
        raise ValueError(f"no name for a unit: {name!r} (a-z, 0-9, -)")
    if not re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", server or ""):
        raise ValueError("the server's address as the unit sees it: --server A.B.C.D")
    # As the unit sees it: its own loopback is the unit itself, a link-local address no route of the server's (claudia's
    # guest, 28 December 2026: a page's name that is a tunnel's end here gave 127.0.0.1, and the station heard nothing).
    if ipaddress.ip_address(server).is_loopback or ipaddress.ip_address(server).is_link_local:
        raise ValueError(f"the server's address as the unit sees it, not {server}: that is the unit itself or no route")
    units.mkdir(parents=True, exist_ok=True)
    os.chmod(units, 0o700)
    d = units / name
    old = os.umask(0o077)
    try:
        if not d.exists():
            new = units / f".{name}.new"
            shutil.rmtree(new, ignore_errors=True)
            new.mkdir()
            ident = str(uuid.uuid4())
            if ssh:
                (new / "ssh-keys").write_text(bare_keys(*ssh))
            elif not far:
                raise ValueError("nobody could enter this unit to have its key for Theia certified: --ssh-key KEY.pub")
            if not far:
                code = secrets.token_hex(16)
                (new / "enrol-code").write_text(code + "\n")
                (new / "enrol-code.sha256").write_text(hashlib.sha256(code.encode()).hexdigest() + "\n")
            else:
                pki._openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", str(new / "theia.key"))
                csr = pki._openssl("req", "-new", "-key", str(new / "theia.key"), "-subj", f"/CN={ident}")
                (new / "theia.crt").write_bytes(signed(ident, csr, by, local_ca, pki_dir))
                (new / "far").write_text(ident + "\n")
            (new / "made").write_text(f"{int(time.time())}\n")
            (new / "device-id").write_text(ident + "\n")
            new.rename(d)                                   # whole or not at all
        if not (d / "theia.key").exists() and not (d / "ssh-keys").exists():        # what `forget` leaves
            raise RuntimeError(f"its pack is on its image and no longer here: a new card is a new unit, with another name than {name}")
        if far != (d / "far").exists():
            raise RuntimeError(f"{name} was made {'to be reached' if far else 'with --far'}: a new kind is a new unit, with another name")
        if far and not (d / "theia.key").exists():
            raise RuntimeError(f"{name} has no key for Theia here")
        files = {n: (d / n).read_bytes() for n in ("device-id", "made", *(("theia.key", "theia.crt", "far") if far else ("enrol-code",)))}
        files.update({str(p.relative_to(d)): p.read_bytes() for p in d.glob("wifi/*/settings")})
        if (d / "ssh-keys").exists():
            files["ssh-keys"] = (d / "ssh-keys").read_bytes()
        files["server"] = f"{server} {NAMES}\n".encode()
        files["server.crt"] = pathlib.Path(server_crt or fleet.MENDER_CERT).read_bytes()
        (d / f"{PACK}.new").write_bytes(_tar(files))
        (d / f"{PACK}.new").rename(d / PACK)
    finally:
        os.umask(old)
    return (d / "device-id").read_text().strip()


def wifi(name, folder, units=UNITS):
    """The Wi-Fi networks that ConnMan kept on this very board (FOLDER/<service>/settings; a service is named after the board's own
    wireless address), for the unit's pack; those it had are replaced. The pack then has their passwords. Returns how many."""
    d, new, kept = units / name, units / name / ".wifi.new", {}
    for one in sorted(pathlib.Path(folder).glob("wifi_*/settings")):
        service = one.parent.name
        if not re.fullmatch(WIFI, service):
            raise ValueError("a folder that is no Wi-Fi network with a password")
        lines = one.read_text().splitlines()
        if f"[{service}]" not in lines or not any(line.startswith("Passphrase=") for line in lines):
            raise ValueError("a network's settings are not its own, or have no password")
        # ConnMan removes, at its start, a network that a .config file once brought and that has that file no more.
        kept[service] = "\n".join(line for line in lines if not line.startswith("Config.")) + "\n"
    if not kept:
        raise ValueError(f"no Wi-Fi network in {folder}")
    old = os.umask(0o077)
    try:
        shutil.rmtree(new, ignore_errors=True)
        for service, text in kept.items():
            (new / service).mkdir(parents=True)
            (new / service / "settings").write_text(text)
        shutil.rmtree(d / "wifi", ignore_errors=True)
        new.rename(d / "wifi")
    finally:
        os.umask(old)
    return len(kept)


def bare_keys(*files):
    """The public keys (ed25519) in these files, as a pack has them: a line each, without its comment. One with an option is refused."""
    kept = []
    for f in files:
        for line in filter(None, map(str.strip, pathlib.Path(f).read_text().splitlines())):
            m = re.fullmatch(r"(ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI[A-Za-z0-9+/]{43})(?: [^\n]*)?", line)
            if not m:
                raise ValueError(f"{f} has a line that is no ed25519 public key")
            kept.append(m[1])
    if not kept:
        raise ValueError("no public key")
    return "".join(k + "\n" for k in dict.fromkeys(kept))


def ssh_keys(name, *files, units=UNITS):
    """Who enters this unit by SSH, as root: these public keys, for its pack; those it had are replaced. Without any nobody does, for the
    image has no password and no key. Returns how many."""
    text = bare_keys(*files)
    (units / name / "ssh-keys").write_text(text)
    return text.count("\n")


ZONE_WAITS = "/usr/lib/systemd/system/ivx-zone-theia-cert.path"      # on the unit: the name of the file that it waits for
# What Theia is on the unit: the supervisor's state, whether com runs (it alone needs the certificate), whether the zone refused it.
THEIA_ASKS = "systemctl is-active theia-supervisor; pidof com >/dev/null && echo com-runs; test -e {zone}/device.crt.refused && echo refused; true"
SETTLE = 90.0       # seconds for com to start once its certificate is laid and the zone has looked at it


def theia(ask, zone, settle=None):
    """"active" only when the supervisor is and com runs too; else what is down. ask(command) -> its output. `systemctl is-active
    theia-supervisor` alone proves nothing: the supervisor runs its other services without com, when the zone refuses the certificate."""
    settle = SETTLE if settle is None else settle
    until = time.monotonic() + settle
    while True:
        said = ask(THEIA_ASKS.format(zone=zone)).split()
        supervisor = (said[0] if said else "")[:20] or "not known"
        if supervisor == "active" and "com-runs" in said:
            return "active"
        if "refused" in said:
            return f"down: com, for the zone refused its certificate ({zone}/device.crt.refused)"
        if supervisor not in ("active", "activating", "reloading"):
            return f"down: theia-supervisor is {supervisor}"
        if time.monotonic() >= until:
            return f"down: com does not run (theia-supervisor {supervisor}, {settle:g} s after)"
        time.sleep(1)


def certify(name, dest, key, port=22, units=UNITS, by=None, local_ca=False, pki_dir=pki.PKI_DIR, zone="/security-zone/certs", settle=None):
    """The certificate for the key that the unit made for Theia, laid on the unit: its request read over SSH, judged, signed, written back
    whole. Only a request with the code of this unit's pack is signed, and only once. Asked again it lays the same certificate for the
    same key, when the line was cut, and the fleet is not asked twice. Returns (the host key's fingerprint, what Theia is: see theia)."""
    d = units / name
    if (d / "far").exists():
        raise RuntimeError(f"{name} was made with --far: its certificate was in its pack")
    ident, hosts = (d / "device-id").read_text().strip(), d / "known_hosts"          # the first answer's host key; another one later is refused

    def on(command, give=None):
        # nothing of this machine's own SSH settings: a connection that they share was opened with another key, and nobody looked at the host's
        r = subprocess.run(["ssh", "-F", "/dev/null", "-o", "ControlMaster=no", "-o", "ControlPath=none", "-a", "-x", "-q", "-p", str(port), "-i", str(key), "-o", "IdentitiesOnly=yes", "-o", "IdentityAgent=none", "-o", "BatchMode=yes",
                            "-o", "ConnectTimeout=10", "-o", f"StrictHostKeyChecking={'yes' if hosts.exists() else 'accept-new'}", "-o", f"UserKnownHostsFile={hosts}", "-o", "GlobalKnownHostsFile=/dev/null",
                            "-o", f"HostKeyAlias={name}", "-o", "HostKeyAlgorithms=ssh-ed25519", "-o", "HashKnownHosts=no", dest, command],
                           input=give, stdin=None if give is not None else subprocess.DEVNULL, capture_output=True, timeout=60)
        if r.returncode == 255:
            raise RuntimeError(f"{name} does not let in with this key, or answers with another host key than at first" if hosts.exists() else f"{name} does not answer")
        return r

    def answers():
        said = subprocess.run(["ssh-keygen", "-lf", str(hosts)], capture_output=True, text=True, check=True).stdout.split()
        return said[1], theia(lambda command: on(command).stdout.decode(errors="replace"), zone, settle)
    got = on(f"head -c 5000 {zone}/device.csr")
    if got.returncode or not got.stdout:
        # a unit that found its certificate good has removed the request: started again, it has nothing to ask for
        if (d / "theia.crt").exists() and on(f"head -c 20000 {zone}/device.crt").stdout == (d / "theia.crt").read_bytes():
            return answers()
        raise RuntimeError(f"{name} has no request for Theia's key yet")
    public = station.request(got.stdout, ident)
    crt, kept = d / "theia.crt", d / "enrol-code.sha256"
    if not crt.exists():
        if not kept.exists():
            raise RuntimeError(f"{name} has no enrolment code open here: its pack had none, or it was used")
        if not hmac.compare_digest(hashlib.sha256(station.code_in(got.stdout).encode()).hexdigest(), kept.read_text().strip()):
            raise RuntimeError(f"what answers for {name} does not have the code of its pack: nothing is signed")
        new = d / ".theia.crt.new"
        new.write_bytes(signed(ident, got.stdout, by, local_ca, pki_dir))
        os.chmod(new, 0o600)
        new.rename(crt)                                      # kept before it is laid: a line cut now asks the fleet for nothing twice
    kept.unlink(missing_ok=True)                             # used: from here on only the key that was certified is served
    if pki._openssl("x509", "-in", str(crt), "-noout", "-pubkey") != public:
        raise RuntimeError(f"{name} has made another key than the one that was certified: have {ident} revoked, and make a new unit")
    text = crt.read_bytes()
    # A unit whose zone looks at a certificate before com may use it waits for device.crt.laid, and gives it its name itself (ivx-zone 0.3);
    # one from before waits for device.crt.
    if on(f"umask 022; f={zone}/device.crt; ! grep -q -s -x 'PathExists=.*/device[.]crt[.]laid' {ZONE_WAITS} || f=$f.laid; cat > $f.new && echo '{hashlib.sha256(text).hexdigest()}  '$f.new | sha256sum -c - >/dev/null 2>&1 && "
          "chmod 0644 $f.new && mv -f $f.new $f && sync", text).returncode:
        raise RuntimeError(f"{name} did not take its certificate; ask again, the fleet is not asked twice")
    return answers()


def register(mender, name, key, units=UNITS, new_key=False):
    """The server knows the unit's key: told now, or already. key: the public half that the unit made (PEM). Returns the unit's status there.

    new_key: a unit that the server has accepted with another key has made this one: its call with it is accepted, and the server
    then refuses the former one. Without it such a unit is refused here, for that is also how a stranger with its id would look."""
    ident, key = (units / name / "device-id").read_text().strip(), public_half(key)
    for dev in mender.find(device_id=ident):
        mine = next((a for a in dev["auth_sets"] if a["pubkey"].split() == key.split()), None)
        if mine and mine["status"] in ("accepted", "preauthorized"):
            return mine["status"]
        if any(a is not mine and a["status"] in ("accepted", "preauthorized") for a in dev["auth_sets"]) and not new_key:
            raise RuntimeError(f"{name}: the server has this device id with another key")
        if mine and mine["status"] == "pending":             # it asked before it was announced: the very same id and key
            mender.accept(dict(dev, auth_sets=[mine]))
            return "accepted"
        raise RuntimeError(f"{name}: the server refused this key" if mine else f"{name}: the unit has not asked the server with this key yet")
    mender._req("POST", "/api/management/v2/devauth/devices", {"identity_data": {"device_id": ident}, "pubkey": key})
    return "preauthorized"


def register_gs(name, pubkey, units=UNITS):
    """The same through the ground station, which knows the unit by its device id as "controller id". Its key comes from the file
    that IVXEMU_GS_KEY_FILE names (a line GS_API_KEY=...); it is never printed."""
    if not GS_KEY_FILE:
        raise RuntimeError("the ground station asks for its key: IVXEMU_GS_KEY_FILE names the file")
    lines = pathlib.Path(GS_KEY_FILE).read_text().splitlines()
    key = next((line.partition("=")[2].strip().strip("\"'") for line in lines if line.startswith("GS_API_KEY=")), "")
    if not key:
        raise RuntimeError("the file of IVXEMU_GS_KEY_FILE has no line GS_API_KEY=...")
    ident = (units / name / "device-id").read_text().strip()
    body = {"controller_id": ident, "pubkey": public_half(pubkey), "name": name}
    r = urllib.request.Request(GS_URL.rstrip("/") + "/api/devices/preauthorize", data=json.dumps(body).encode(), method="POST",
                               headers={"Content-Type": "application/json", "X-GS-Key": key})
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            got = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{name}: the ground station says {e.code}: {e.read().decode(errors='replace')[:300]}")
    if got.get("controller_id") != ident:
        raise RuntimeError(f"{name}: the ground station registered another id")
    return got["status"]


def register_station(name, pubkey, units=UNITS, by=None):
    """Into the fleet's register, by the station that asked for the unit's certificate."""
    by = by or station.here()
    if not by:
        raise RuntimeError("no station of a fleet here (IVXEMU_STATION)")
    sha, new = by.update_key((units / name / "device-id").read_text().strip(), public_half(pubkey))
    return f"update key {sha} {'entered' if new else 'was there already'}"


def into(image, name, out=None, units=UNITS):
    """A copy of the image with the unit's pack on its first partition; then the image alone has the pack (forget). Needs mtools, no root, no mount."""
    image = pathlib.Path(image)
    if image.suffix != ".wic":
        raise ValueError("a .wic file is needed: unpack a compressed one, or qemu-img convert -O raw a .vmdk")
    out = pathlib.Path(out or image.with_name(f"{image.stem}-{name}.wic"))
    if out.exists():
        raise FileExistsError(f"{out} is there already")
    table = json.loads(subprocess.run(["/sbin/sfdisk", "-J", str(image)], check=True, capture_output=True).stdout)["partitiontable"]
    at = min(p["start"] for p in table["partitions"]) * table.get("sectorsize", 512)
    new = out.with_name(out.name + ".new")
    old = os.umask(0o077)
    try:
        subprocess.run(["cp", "--sparse=always", "--reflink=auto", "--no-preserve=mode", str(image), str(new)], check=True)
        os.chmod(new, 0o600)
        subprocess.run(["mcopy", "-o", "-i", f"{new}@@{at}", str(units / name / PACK), f"::{PACK}"], check=True)
        back = subprocess.run(["mtype", "-i", f"{new}@@{at}", f"::{PACK}"], check=True, capture_output=True).stdout
        if back != (units / name / PACK).read_bytes():
            raise RuntimeError("the pack on the image is not the pack")
        new.rename(out)
    finally:
        os.umask(old)
        new.unlink(missing_ok=True)
    forget(name, units)
    return out


def issuer(name, units=UNITS):
    """Who signed the unit's certificate, which is in its pack and stays here."""
    said = pki._openssl("x509", "-in", str(units / name / "theia.crt"), "-noout", "-issuer", "-nameopt", "multiline").decode()
    return re.search(r"commonName\s*= (.*)", said)[1]


def known(name, units=UNITS):
    """(its device id, the public half of its Theia key) of a unit that has a certificate, also when its pack is on its image."""
    d = units / name
    if not (d / "theia.crt").exists():
        raise RuntimeError(f"{name} has no certificate yet: `certify`, after its first start")
    return (d / "device-id").read_text().strip(), pki._openssl("x509", "-in", str(d / "theia.crt"), "-noout", "-pubkey").decode()


def forget(name, units=UNITS):
    """No copy of the unit's secrets stays here once its image has them: a far unit's key, the enrolment code, the pack and its Wi-Fi's passwords are written
    over, as far as a disk lets one, and removed. Its id, the time, that it is a far one and its certificate stay, for later calls."""
    d = units / name
    for one in sorted(p for p in d.rglob("*") if p.is_file() and p.relative_to(d).as_posix() not in ("device-id", "made", "theia.crt", "far", "known_hosts", "enrol-code.sha256")):
        with open(one, "r+b") as f:
            f.write(bytes(one.stat().st_size))
            f.flush()
            os.fsync(f.fileno())
        one.unlink()
    shutil.rmtree(d / "wifi", ignore_errors=True)


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m ivxemu.unit", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make", help="packs for units")
    m.add_argument("names", nargs="*")
    m.add_argument("--list", type=pathlib.Path, help="a file with a unit's name on each line")
    m.add_argument("--server", default=SERVER, help="the server's address as the unit sees it (or IVXEMU_UNIT_SERVER)")
    m.add_argument("--wifi", type=pathlib.Path, metavar="FOLDER", help="the networks that ConnMan kept on this one board")
    m.add_argument("--ssh-key", type=pathlib.Path, action="append", default=[], metavar="KEY.pub", help="who enters the unit by SSH, as root (ed25519); may be said again")
    m.add_argument("--far", action="store_true", help="one unit that nobody reaches at its first start: its key for Theia is made here and goes in its pack")
    m.add_argument("--local-ca", action="store_true", help="with --far, for tests on this machine: the certificate from ivxemu.pki's own CA, which no fleet knows")
    c = sub.add_parser("certify", help="the certificate for the key that the unit made for Theia")
    c.add_argument("name")
    c.add_argument("--ssh", required=True, metavar="root@UNIT")
    c.add_argument("-p", "--port", type=int, default=22)
    c.add_argument("-i", "--identity", type=pathlib.Path, required=True, metavar="KEY", help="the private half of a key in the unit's pack")
    c.add_argument("--local-ca", action="store_true", help="for tests on this machine: by ivxemu.pki's own CA, which no fleet knows")
    i = sub.add_parser("image", help="the image for one unit")
    i.add_argument("image", type=pathlib.Path)
    i.add_argument("name")
    i.add_argument("--out", type=pathlib.Path)
    k = sub.add_parser("announce", help="the server told of the key that the unit made")
    k.add_argument("name")
    k.add_argument("--key", required=True, metavar="FILE", help="its public half, /security-zone/certs/update.pub of the unit; - reads it from the input")
    k.add_argument("--by", choices=["mender", "ground-station", "station"], default="mender",
                   help="who tells the server; station: into the fleet's register, by this station of the fleet")
    k.add_argument("--new-key", action="store_true", help="the server has the unit with another key, which this one replaces (--by mender)")
    a = p.parse_args(argv)
    if a.cmd == "announce":
        try:
            text = sys.stdin.read() if a.key == "-" else pathlib.Path(a.key).read_text()
            print(a.name, register(fleet.Mender(), a.name, text, new_key=a.new_key) if a.by == "mender" else
                  register_station(a.name, text, UNITS) if a.by == "station" else register_gs(a.name, text))
        except (ValueError, RuntimeError, OSError) as e:
            print(a.name, "FAILED:", e, file=sys.stderr)
            return 1
        return 0
    if a.cmd == "certify":
        try:
            host, theia = certify(a.name, a.ssh, a.identity, a.port, UNITS, local_ca=a.local_ca)
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as e:
            print(a.name, "FAILED:", e, file=sys.stderr)
            return 1
        print(a.name, "certificate from:", issuer(a.name, UNITS), "host key:", host, "Theia:", theia)
        return 0
    if a.cmd == "image":
        try:
            if not (UNITS / a.name / PACK).exists():
                raise RuntimeError("no pack here: it was never made, or it is on its image already")
            print(into(a.image, a.name, a.out, UNITS))
        except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as e:
            print(a.name, "FAILED:", e, file=sys.stderr)
            return 1
        print(f"the pack of {a.name} is on this image alone: a secret until the unit has started, then delete it here. "
              "Two cards of it that run are one unit twice", file=sys.stderr)
        return 0
    names = a.names + ([n.strip() for n in a.list.read_text().splitlines() if n.strip()] if a.list else [])
    if not names or len(set(names)) != len(names):
        p.error("no unit named, or one twice")
    if a.wifi and len(names) != 1:
        p.error("--wifi is of one board")
    if a.far and (len(names) != 1 or a.list):
        p.error("--far is for one unit, by its name")
    bad = 0
    for n in names:                                         # one that fails does not stop the others; asked again, it goes on
        try:
            if a.wifi:
                make(n, a.server, local_ca=a.local_ca, far=a.far, ssh=a.ssh_key)
                wifi(n, a.wifi)
            ident = make(n, a.server, local_ca=a.local_ca, far=a.far, ssh=a.ssh_key)
            print(n, ident, f"certificate from: {issuer(n, UNITS)}" if a.far else "certificate: after its first start (certify)", flush=True)
        except (ValueError, RuntimeError, OSError) as e:
            bad += 1
            print(n, "FAILED:", e, file=sys.stderr, flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
