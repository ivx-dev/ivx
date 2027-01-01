"""How this machine's programs enter a guest by SSH.

An image that is closed (login "pack" in the .sources.json beside it) lets in who has a key that the unit's own pack brought, and nobody
else. A guest of such an image gets a pack with its fresh disk: an identity, and the public half of a key that is for guests alone and is
kept here (IVXEMU_SSH_KEY, made at the first need). Another guest is entered as before.

What the identity is, the image says too. Older ones: a certificate of this machine's own CA, which no fleet knows. One whose security zone
makes Theia's key itself ("identity": "station") knows its fleet's CA alone: its guest is a unit of that fleet, like a board. After its first
start this machine's station (IVXEMU_STATION, see ivxemu.station) has its key certified; without one it stays without Theia, and says why.

Such a unit stands in the fleet's register until it is revoked, and a deleted disk does not do that. So each is written down here
(IVXEMU_GUESTS), and those whose disk is gone are named:

    python -m ivxemu.shell gone                 # the guests in the fleet's register that no disk has any more: to be revoked there
    python -m ivxemu.shell revoked ID...        # that was done
"""
import hashlib
import json
import os
import pathlib
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import time

from . import fleet, pki, station
from .places import place

GUESTS = place("IVXEMU_GUESTS", "guests")
KEY = place("IVXEMU_SSH_KEY", "ssh", "id_ed25519")
HOST = "10.0.2.2"                       # this machine as a guest sees it: where the image's own name for the update server leads as well
SERVER = os.environ.get("IVXEMU_UNIT_SERVER") or HOST    # another update server for a new guest; its certificate: IVXEMU_MENDER_CERT
IMAGES = (".wic.vmdk", ".wic")


def login():
    """The key, when there is one. A guest that asks for none is entered with these too."""
    return ["-i", str(KEY), "-o", "IdentitiesOnly=yes", "-o", "IdentityAgent=none"] if KEY.exists() else []


def alone():
    """For every call: no connection that this machine's SSH settings share, which may be another guest's; and the key."""
    return ["-S", "none", *login()]


def said(image, what):
    """What the list says that the image's build left beside it."""
    for end in IMAGES:
        if str(image).endswith(end):
            try:
                return json.loads(pathlib.Path(str(image).removesuffix(end) + ".sources.json").read_text()).get(what)
            except FileNotFoundError:
                return None
    return None


def closed(image):
    """Whether this image lets in nobody without a pack's key."""
    return said(image, "login") == "pack"


def of_a_fleet(image):
    """Whether its guests are units of a fleet, certified by a station of it."""
    return said(image, "identity") == "station"


def public():
    """The public half's file; the key is made if there is none."""
    if not KEY.exists():
        KEY.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "ivxemu guests", "-f", str(KEY)], check=True, stdin=subprocess.DEVNULL)
    return KEY.with_name(KEY.name + ".pub")


def first_partition(disk):
    """(its first sector, how many) on this qcow2, whose sectors have 512 bytes."""
    with tempfile.NamedTemporaryFile() as t:
        subprocess.run(["qemu-img", "dd", "-f", "qcow2", "-O", "raw", "bs=512", "count=34", f"if={disk}", f"of={t.name}"], check=True, capture_output=True)
        head = pathlib.Path(t.name).read_bytes()
    number = lambda at, size: int.from_bytes(head[at:at + size], "little")
    if head[512:520] == b"EFI PART":
        size = number(512 + 84, 4)
        parts = [(number(at + 32, 8), number(at + 40, 8) - number(at + 32, 8) + 1) for at in range(1024, len(head) - size + 1, size) if any(head[at:at + 16])]
    else:
        parts = [(number(at + 8, 4), number(at + 12, 4)) for at in range(446, 510, 16) if head[at + 4]]
    if not parts:
        raise RuntimeError(f"{disk} has no partition")
    return min(parts)


def lay(disk, pack, name):
    """The pack onto the disk's first partition, which the guest reads as /boot."""
    start, count = first_partition(disk)
    with tempfile.TemporaryDirectory() as t:                # 0700: the pack has the unit's key
        part = pathlib.Path(t) / "boot"
        subprocess.run(["qemu-img", "dd", "-f", "qcow2", "-O", "raw", "bs=512", f"skip={start}", f"count={start + count}", f"if={disk}", f"of={part}"], check=True, capture_output=True)
        subprocess.run(["mcopy", "-o", "-i", str(part), str(pack), f"::{name}"], check=True, capture_output=True)
        said = subprocess.run(["qemu-io", "-f", "qcow2", "-c", f"write -s {part} {start * 512} {count * 512}", str(disk)], check=True, capture_output=True, text=True).stdout
        if f"wrote {count * 512}/{count * 512} bytes" not in said:
            raise RuntimeError(f"the unit's pack is not on the disk: {said.strip()[:200]}")


def called(folder):
    """The unit's name, one for each run directory: guest-DIRECTORY."""
    own = re.sub("[^a-z0-9]+", "-", pathlib.Path(folder).resolve().name.lower()).strip("-")
    return f"guest-{own}"[:40].rstrip("-")


def give(disk, folder, station=False):
    """A new unit for this fresh disk, in the guest's run directory; its secrets then are on that disk alone. station: see of_a_fleet."""
    from . import unit                  # it knows the packs, and nothing of guests
    units, name = pathlib.Path(folder) / "unit", called(folder)
    shutil.rmtree(units / name, ignore_errors=True)
    crt = fleet.MENDER_CERT if fleet.MENDER_CERT.exists() else pki.PKI_DIR / "ca.crt"       # no update server here: nothing it would trust
    if crt.parent == pki.PKI_DIR:
        pki.ensure_ca()
    if station:
        unit.make(name, SERVER, units, server_crt=crt, ssh=[public()])
    else:
        unit.make(name, SERVER, units, server_crt=crt, local_ca=True, far=True, ssh=[public()])     # far: nobody enrols a guest
    lay(disk, units / name / unit.PACK, unit.PACK)
    unit.forget(name, units)


def own_ca(image):
    """Raises unless this image trusts the CA of this machine (ivxemu.pki), by what its build left beside it: an image of a fleet trusts
    its fleet's alone, and would refuse the certificate."""
    trusts, crt = said(image, "fleet_ca"), pki.PKI_DIR / "ca.crt"
    if not trusts:
        raise RuntimeError("--local-ca: the .sources.json beside this image does not say which CA it trusts (fleet_ca)")
    if not crt.exists():
        raise RuntimeError(f"--local-ca: this machine has no CA of its own yet ({crt})")
    if hashlib.sha256(ssl.PEM_cert_to_DER_cert(crt.read_text().strip())).hexdigest() != trusts:
        raise RuntimeError("--local-ca: this image trusts another CA than this machine's own, and would refuse its certificate. An image "
                           "for this machine is built with its ca.crt (ivxemu/README.md, a tester's machine)")


def certify(folder, port, seconds=60, local_ca=False):
    """Theia's certificate for a guest of a fleet, which has started. Asked again, at each start, the same one is laid and the fleet is not
    asked twice. It raises why there is none, or what of Theia is down with it: the guest then runs without Theia's com."""
    from . import unit
    units = pathlib.Path(folder) / "unit"
    name, until = called(folder), time.monotonic() + seconds
    d = units / name
    ident, had = (d / "device-id").read_text().strip(), (d / "theia.crt").exists()
    if not had and not local_ca and station.here() is None:     # nobody to ask: no fleet's register will hold it, so it is not written down
        raise RuntimeError("no station of a fleet here (IVXEMU_STATION): nobody can certify its key")
    if not had and not local_ca:
        note(ident, name, folder)               # before the fleet is asked: an answer that is lost leaves the unit in its register too
    while True:
        try:
            theia = unit.certify(name, "root@127.0.0.1", KEY, port, units, local_ca=local_ca)[1]
            break
        except RuntimeError as e:
            if not re.search("no request for Theia's key yet|does not answer$", str(e)) or time.monotonic() > until:
                raise
        time.sleep(1)
    if theia != "active":
        raise RuntimeError(f"its certificate is laid, yet Theia is {theia}")
    return ident


def noted():
    return [json.loads(line) for line in GUESTS.read_text().splitlines()] if GUESTS.exists() else []


def note(ident, name, folder):
    if all(g["id"] != ident for g in noted()):
        GUESTS.parent.mkdir(parents=True, exist_ok=True)
        with GUESTS.open("a") as f:
            f.write(json.dumps({"id": ident, "name": name, "folder": str(pathlib.Path(folder).resolve()), "time": int(time.time())}) + "\n")


def gone():
    """The guests that were certified, or asked for it, and that no disk has any more."""
    def lives(g):
        try:
            return (pathlib.Path(g["folder"], "unit", g["name"], "device-id").read_text().strip() == g["id"]
                    and pathlib.Path(g["folder"], "disk.qcow2").exists())
        except FileNotFoundError:
            return False
    return [g for g in noted() if not lives(g)]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv == ["gone"]:
        for g in gone():
            print(g["id"], g["name"], time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(g["time"])), g["folder"])
        return 0
    if argv[:1] == ["revoked"] and argv[1:]:
        if strange := set(argv[1:]) - {g["id"] for g in gone()}:
            print("not a guest whose disk is gone:", *sorted(strange), file=sys.stderr)
            return 1
        new = GUESTS.with_name(GUESTS.name + ".new")
        new.write_text("".join(json.dumps(g) + "\n" for g in noted() if g["id"] not in argv[1:]))
        os.replace(new, GUESTS)
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
