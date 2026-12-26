"""How this machine's programs enter a guest by SSH.

An image that is closed (login "pack" in the .sources.json beside it) lets in who has a key that the unit's own pack brought, and nobody
else. A guest of such an image gets a pack with its fresh disk: an identity of this machine's own CA, which no fleet knows, and the public
half of a key that is for guests alone and is kept here (IVXEMU_SSH_KEY, made at the first need). Another guest is entered as before.
"""
import json
import pathlib
import shutil
import subprocess
import tempfile

from . import fleet, pki
from .places import place

KEY = place("IVXEMU_SSH_KEY", "ssh", "id_ed25519")
HOST = "10.0.2.2"                       # this machine as a guest sees it: where the image's own name for the update server leads as well
IMAGES = (".wic.vmdk", ".wic")


def login():
    """The key, when there is one. A guest that asks for none is entered with these too."""
    return ["-i", str(KEY), "-o", "IdentitiesOnly=yes", "-o", "IdentityAgent=none"] if KEY.exists() else []


def alone():
    """For every call: no connection that this machine's SSH settings share, which may be another guest's; and the key."""
    return ["-S", "none", *login()]


def closed(image):
    """Whether this image lets in nobody without a pack's key: said by the list that its build left beside it."""
    for end in IMAGES:
        if str(image).endswith(end):
            try:
                return json.loads(pathlib.Path(str(image).removesuffix(end) + ".sources.json").read_text()).get("login") == "pack"
            except FileNotFoundError:
                return False
    return False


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


def give(disk, folder):
    """A new unit for this fresh disk, in the guest's run directory; its secrets then are on that disk alone."""
    from . import unit                  # it knows the packs, and nothing of guests
    units, name = pathlib.Path(folder) / "unit", "guest"
    shutil.rmtree(units / name, ignore_errors=True)
    crt = fleet.MENDER_CERT if fleet.MENDER_CERT.exists() else pki.PKI_DIR / "ca.crt"       # no update server here: nothing it would trust
    pki.ensure_ca()
    unit.make(name, HOST, units, server_crt=crt, local_ca=True)
    unit.ssh_keys(name, public(), units=units)
    unit.make(name, HOST, units, server_crt=crt, local_ca=True)
    lay(disk, units / name / unit.PACK, unit.PACK)
    unit.forget(name, units)
