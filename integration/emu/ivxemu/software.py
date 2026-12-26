"""ivxemu.software: which software the demo's guest gets, and how it comes onto its disk.

Since 26 December 2026 an image of the car is a base without the application (`...-bare-STAMP.wic.vmdk`), and the application with all
of its plugins is one bundle (`first-STAMP/`: its list `bundle`, its Mender artifact and that one's sum). The bundle is laid once, on the
disk of the guest's first start, by the update module that every unit has (`mender-update install`, then `commit`), from a file and with
no server. The disk stays, and later starts go on with it.

One guest has one bundle: the shell and the plugins' views are native code of one build, so nothing here puts two together.
"""
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import time
from dataclasses import dataclass

from .places import place

IMAGE = ".wic.vmdk"
STATE = "/var/lib/ivx/bundles/state"
LAID = "software.json"                  # in the run directory: what was laid on the disk beside it, whole and committed
LOG = "bundle.log"                      # and what the update module said
WAKE = "nina-wake"                      # the package with which she hears her name in the car itself

# Not what a person gets who names nothing: up to this bundle Navigation crashes when its window is made wider, or is older still.
LAST_HELD = "first-20261226101427"
HELD = {"ivx-plugin-navigation": "95c5ded"}


@dataclass(frozen=True)
class Bundle:
    folder: pathlib.Path
    name: str
    theia: str
    packages: dict                      # name: version

    @property
    def artifact(self):
        return self.folder / f"{self.name}.mender"

    def held(self):
        return self.name <= LAST_HELD or any(build in self.packages.get(p, "") for p, build in HELD.items())


def bundle(path):
    """The bundle of that folder, or of that .mender with its list beside it. ValueError: what it lacks."""
    path = pathlib.Path(path).expanduser().resolve()
    folder = path if path.is_dir() else path.parent
    try:
        lines = [line.split() for line in (folder / "bundle").read_text(encoding="utf-8").splitlines()]
    except OSError:
        raise ValueError(f"{path}: no list `bundle` beside it") from None
    one = {word: rest[0] for word, *rest in filter(None, lines) if word in ("name", "theia", "from") and rest}
    if "name" not in one or "theia" not in one:
        raise ValueError(f"{folder}: its list does not say its name and its Theia")
    if "from" in one:
        raise ValueError(f"{one['name']} is a part, for a car that has {one['from']}: a guest's first bundle is a whole one")
    found = Bundle(folder, one["name"], one["theia"], {x[1]: x[2] for x in lines if x[:1] == ["package"] and len(x) == 5})
    for file in ([path] if path.is_file() and path.suffix == ".mender" else [found.artifact]) + [pathlib.Path(f"{found.artifact}.sha256")]:
        if not file.is_file():
            raise ValueError(f"{found.name}: no {file.name}")
    if path.is_file() and path != found.artifact:
        raise ValueError(f"{path.name} is not the bundle of the list beside it, {found.name}")
    return found


def bundles(folder):
    """The whole first bundles there, the newest first. One that is being made has no sum yet, and is none."""
    got = []
    for one in pathlib.Path(folder).glob("first-*/bundle"):
        try:
            got.append(bundle(one.parent))
        except ValueError:
            pass
    return sorted(got, key=lambda b: b.name, reverse=True)


def images(folder, bare):
    """The images there, the newest first: the bases, or the whole ones."""
    named = re.compile(r"-emu(-bare)?-(\d{14})" + re.escape(IMAGE) + "$")
    got = [(m[2], f) for f in pathlib.Path(folder).glob("*" + IMAGE) if (m := named.search(f.name)) and bool(m[1]) == bare]
    return [f for _, f in sorted(got, reverse=True)]


def packages(image):
    """name: version, of the manifest beside an image; none when there is none."""
    try:
        lines = pathlib.Path(str(image).removesuffix(IMAGE) + ".manifest").read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    return {x[0]: x[2] for line in lines if len(x := line.split()) == 3}


def base_for(one, folder):
    """The base that a bundle was made for: the one of its own stamp, else the newest with its Theia."""
    bases = [f for f in images(folder, bare=True) if packages(f).get("theia-runtime") == one.theia]
    own = [f for f in bases if f.name.endswith(one.name.removeprefix("first-") + IMAGE)]
    return (own or bases or [None])[0]


def is_bare(image):
    return "-bare-" in os.path.basename(str(image))


def choose(named_image="", named_bundle=""):
    """(image, bundle or None): what was named; else the newest whole bundle that is not held, on its base; else the newest whole image."""
    at, of = place("IVXEMU_IMAGES", "images"), place("IVXEMU_BUNDLES", "bundles")
    if named_bundle:
        one = bundle(named_bundle)
        if named_image and not is_bare(named_image):
            raise ValueError(f"{os.path.basename(named_image)} has its application already: a bundle is for a base (-bare-)")
        image = named_image or base_for(one, at)
        if not image:
            raise ValueError(f"no base in {at} has Theia {one.theia}, which {one.name} is built for")
        return str(image), one
    if named_image and not is_bare(named_image):
        return str(named_image), None
    for one in bundles(of):
        if not one.held() and (image := named_image or base_for(one, at)) and packages(image).get("theia-runtime") == one.theia:
            return str(image), one
    if named_image:
        raise ValueError(f"{os.path.basename(named_image)} is a base without the application, and no bundle in {of} is for it: --bundle FILE")
    whole = images(at, bare=False)
    return str(whole[0] if whole else place("IVXEMU_DEMO_IMAGE", "demo", "ivx-demo.wic.vmdk")), None


def hears_her_name(image, one=None):
    return WAKE in (one.packages if one else packages(image))


FAULTY = ("the packages do not go together", "starts again and again", "keeps falling")      # the module's words for what no second try mends


def why_not(run):
    """(the module's reason in bundle.log, short: what does not run, or why it was refused; whether the bundle itself is faulty)."""
    try:
        found = re.search(r"(?:does not run|refused): *(.+)", (pathlib.Path(run) / LOG).read_text(errors="replace"))
    except OSError:
        found = None
    reason = found[1].strip(' "') if found else ""
    return reason[:80].strip() or f"see {LOG}", any(words in reason for words in FAULTY)


def keep_failed(run, why):
    """The folder with the logs of a laying that failed, named by its time: the next attempt has its own logs in the places of these."""
    run, stamp = pathlib.Path(run), time.strftime("failed-%Y%m%d-%H%M%S")
    folder, n = run / stamp, 1
    while folder.exists():
        folder, n = run / f"{stamp}-{n + 1}", n + 1
    folder.mkdir(mode=0o700)
    (folder / "reason.txt").write_text(f"{why}\n")
    for name in (LOG, "serial.log", "qemu.log"):
        if (run / name).exists():
            shutil.copyfile(run / name, folder / name)
    return folder


# ---- on the guest's disk ---------------------------------------------------------------

def laid(run):
    """What the disk in that run directory has: {"image", "bundle", "name", "wake"}; {}: nothing that a later start goes on with."""
    run = pathlib.Path(run)
    try:
        got = json.loads((run / LAID).read_text())
        return got if (run / "disk.qcow2").exists() and {"image", "bundle", "name", "wake"} <= set(got) else {}
    except (OSError, ValueError, TypeError):
        return {}


def lay(cfg, ssh, said):
    """The bundle onto the running guest's disk, by its own update module. RuntimeError: what the module said."""
    one, run = bundle(cfg.bundle), pathlib.Path(cfg.run_dir)
    size = one.artifact.stat().st_size
    said(f"its software is laid, once: {one.name}, {size / 1e6:.0f} MB, {len(one.packages)} packages")
    digest = hashlib.sha256()
    with open(one.artifact, "rb") as f:
        while piece := f.read(1 << 20):
            digest.update(piece)
    if digest.hexdigest() != pathlib.Path(f"{one.artifact}.sha256").read_text().split()[0]:
        raise RuntimeError(f"{one.artifact.name} is damaged: its sum is another")
    there = "/var/lib/ivx-emu.mender"
    with open(one.artifact, "rb") as f:
        subprocess.run([*ssh, f"cat > {there}"], stdin=f, check=True, timeout=600)
    try:
        r = subprocess.run([*ssh, f"mender-update install {there} 2>&1; code=$?; rm -f {there}; exit $code"], capture_output=True, text=True,
                           timeout=1800)
    except subprocess.TimeoutExpired as e:
        (run / LOG).write_bytes(e.stdout or b"")            # what it said until then
        raise
    (run / LOG).write_text(r.stdout)
    module = [line.partition("ivx-bundle: ")[2] for line in r.stdout.splitlines() if "ivx-bundle: " in line]
    if r.returncode or not any(line.startswith(f"{one.name} runs") for line in module):
        raise RuntimeError(f"{one.name} was not laid: {' / '.join(module) or r.stdout.strip()[-400:] or f'code {r.returncode}'}")
    end = subprocess.run([*ssh, f"mender-update commit >/dev/null 2>&1; sync; sed -n 's/^current //p' {STATE}"], capture_output=True,
                         text=True, timeout=120).stdout.strip()
    if end != one.name:
        raise RuntimeError(f"{one.name} was laid and not committed: the guest has {end or 'nothing'}")
    (run / LAID).write_text(json.dumps({"image": cfg.image, "bundle": cfg.bundle, "name": one.name, "wake": WAKE in one.packages}))
    said(f"{one.name} is there. Later starts go on with this disk")
