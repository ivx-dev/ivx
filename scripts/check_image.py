"""Static checks stay separate from an explicit candidate image build."""
from datetime import datetime, timezone
from pathlib import Path
import base64
import hashlib
import json
import os
import re
import subprocess as sp
import sys

import check_addresses
import product_check
import xml.etree.ElementTree as ET


def plan(src, target):
    if target not in ("pi4", "q6a", "emu"):
        raise ValueError("choose pi4, q6a or emu")
    owner = "meta-ivx-emu" if target == "emu" else "meta-ivx-bsp"
    profile = json.loads((src / f"{owner}/targets/{target}.json").read_text())
    reference = ET.parse(src / "agl/vimba_22.0.1.xml")
    remotes = {r.attrib["name"]: r.attrib["fetch"] for r in reference.findall("remote")}
    projects = json.loads((src / "meta-ivx/release/vimba-22.0.1.json").read_text())
    expected = {}
    for project in reference.findall("project"):
        path = project.attrib["path"]
        if Path(path).is_absolute() or ".." in Path(path).parts:
            raise ValueError(f"unsafe project path {path}")
        expected[path] = remotes[project.get("remote", "agl")] + project.attrib["name"]
    if expected.keys() != projects.keys():
        raise ValueError("upstream project inventory changed")
    for path, url in expected.items():
        pin = projects[path]
        if pin["remote"] != url or not re.fullmatch("[0-9a-f]{40}", pin["sha"]):
            raise ValueError(f"invalid project lock for {path}")
    layers = ["meta-ivx", "meta-ivx-bsp"] + (["meta-ivx-emu"] if target == "emu" else [])
    python = product_check.python_users([src / layer for layer in layers])
    if python:
        raise ValueError("no Python on the device (IVX image composition §1):\n  " + "\n  ".join(python))
    # An image does not begin with a second writer of the vehicle, nor with a token that sets more than its program's.
    writers, _ = check_addresses.check_vehicle(check_addresses.Ledger(check_addresses.LEDGER.read_text()),
                                               [src / name for name in ["ivx-hmi", *layers] if (src / name).is_dir()])
    if writers:
        raise ValueError("what may be set in the vehicle has one writer (manifests/addresses.yaml):\n  " + "\n  ".join(writers))
    if target == "q6a":
        checks = {
            "radxa/conf/layer.conf": 'BBFILE_COLLECTIONS += "qcom"',
            "meta-qcom/conf/layer.conf": 'BBFILE_COLLECTIONS += "qcom"',
            "firmware-mixin/conf/layer.conf": '"lts-linux-firmware-mixin"',
            f"radxa/conf/machine/{profile['machine']}.conf": profile["dtb"],
        }
        for file, evidence in checks.items():
            if evidence not in (src / file).read_text():
                raise ValueError(f"review vendor metadata again at {file}")
    return profile, projects


def theia_files(directory, pins):
    """The hand-made Theia packages are exactly the recorded files, no more and no fewer."""
    if not directory.is_dir():
        raise ValueError(f"no Theia packages at {directory} (IVX_THEIA_DIST)")
    found = {str(f.relative_to(directory)): hashlib.sha256(f.read_bytes()).hexdigest()
             for f in directory.rglob("*") if f.is_file()}
    wrong = sorted(name for name in found.keys() | pins["files"].keys()
                   if found.get(name) != pins["files"].get(name))
    if wrong:
        raise ValueError(f"Theia packages at {directory} differ from the lock: {', '.join(wrong)}")


# Recipes that build our own sources, and the lock's name for each: the lock alone says
# which commit goes into an image; the SRCREV in a recipe is for a build without ivx.
OWN = {"ivx-hmi": "ivx-hmi", "ivx-plugin-tool": "ivx-hmi", "ivx-plugin-tool-native": "ivx-hmi", "ivx-nina-view": "ivx-hmi",
       "theia-node": "theia", "artheia-native": "artheia", "nativesdk-artheia": "artheia"}


def settings(target, work, theia, lock):
    """local.conf lines that belong to the build machine or the lock, not to a layer."""
    env = os.environ.get
    state = env("SSTATE_DIR") or str(work / f"sstate-{target}")
    mirrors = [f"file://.* file://{path}/PATH" for path in env("IVX_SSTATE_MIRRORS", "").split(":") if path]
    if env("IVX_BENCH") != "1":  # it has nothing for the Pi, and the build stands while it is asked
        mirrors.append("file://.* https://download.automotivelinux.org/sstate-mirror/vimba/${DEFAULTTUNE}/PATH")
    values = {
        "DL_DIR": env("DL_DIR") or str(work / "downloads"),
        "SSTATE_DIR": state,
        "BB_HASHSERVE_DB_DIR": "${SSTATE_DIR}",
        "SSTATE_MIRRORS": " ".join(mirrors),
        "BB_NUMBER_THREADS": env("BB_NUMBER_THREADS") or "8",
        "PARALLEL_MAKE": env("PARALLEL_MAKE") or "-j 12",
        "BB_PRESSURE_MAX_MEMORY": "20000",
    }
    if env("IVX_BENCH") == "1":
        values["BB_HASHSERVE_UPSTREAM"] = ""  # 0.12 s for each of up to 2000 steps at each basic piece
    values.update({f"SRCREV:pn-{recipe}": lock[repo]["sha"] for recipe, repo in OWN.items() if repo in lock})
    values["IVX_PLATFORM_CONFIG"] = str(Path(__file__).resolve().parents[1] / "config/platforms")  # of this commit
    if theia:
        values["THEIA_DIST"] = str(theia)
    lines = ["", "# --- ivx scripts/build-image: generated, do not edit ---"]
    lines += [f'{key} = "{value}"' for key, value in values.items()]
    lines.append('INHERIT += "rm_work"')
    if theia:  # with the emulator's layer: its stand-ins, Theia and the update client
        lines.append(f"require conf/ivx-{target}.inc")
        if is_keyless():
            lines.append('IVX_KEYLESS = "1"')
        if env("IVX_NINA_PROVISION"):
            lines.append(f'IVX_NINA_PROVISION = "{env("IVX_NINA_PROVISION")}"')
    return "\n".join(lines) + "\n"


KEYLESS = Path("/etc/ivx/keyless")


def is_keyless():
    """A building machine that holds no account's keys has this file, root's own; the environment can say so too, and cannot unsay it."""
    return KEYLESS.exists() or bool(os.environ.get("IVX_KEYLESS"))


def keyless(private):
    """Such a machine, told of any keys, does not build: it does not matter whether the files are there."""
    if not is_keyless():
        return
    said = [name for name in os.environ if name.startswith("IVX_NINA_") and name != "IVX_NINA_WAKE" and os.environ[name]]
    said += [f"{name}: {key}" for name, p in private.items() for key in p.get("settings", {}) if key.startswith("IVX_NINA_") and key.split(":")[0] != "IVX_NINA_WAKE"]
    if said:
        raise ValueError("this machine builds without keys, and is told of some: " + ", ".join(sorted(said)))


FLEET_TRUST = Path("/etc/ivx/fleet-trust")
TRUSTED = (("fleet-ca.crt", "CERTIFICATE"), ("release/release.pem", "PUBLIC KEY"), ("release/spare.pem", "PUBLIC KEY"))


def trusted(private):
    """What units of this image will trust, from IVX_FLEET_TRUST_DIR of the private settings: {file: the SHA-256 of its one certificate or public
    key, DER}; {}: no folder is named."""
    folders = {value for p in private.values() for key, value in p.get("settings", {}).items() if key.split(":")[0] == "IVX_FLEET_TRUST_DIR"}
    if len(folders) > 1:
        raise ValueError("IVX_FLEET_TRUST_DIR is named twice, and not the same: an image is of one fleet")
    said = {}
    for folder in folders:
        for name, kind in TRUSTED:
            body = re.findall(f"-----BEGIN {kind}-----(.*?)-----END {kind}-----", (Path(folder) / name).read_text(), re.S)
            if len(body) != 1:
                raise ValueError(f"{name} of IVX_FLEET_TRUST_DIR is not one {kind.lower()}")
            said[name] = hashlib.sha256(base64.b64decode(body[0])).hexdigest()
    return said


def whose(trust, lab):
    """An image for a tester's machine (--lab) trusts nothing of a fleet, and an image with a foreign CA is called so. What the fleets'
    units trust is named by the building machine, by its SHA-256 as above: in the file /etc/ivx/fleet-trust and in IVX_FLEET_TRUST; both count."""
    named = (FLEET_TRUST.read_text() if FLEET_TRUST.exists() else "") + " " + os.environ.get("IVX_FLEET_TRUST", "")
    fleets = {word.lower().replace(":", "") for word in named.split()}
    if bad := sorted(word for word in fleets if not re.fullmatch("[0-9a-f]{64}", word)):
        raise ValueError(f"not a SHA-256 among what the fleets trust: {', '.join(bad)}")
    if lab:
        if not trust:
            raise ValueError("--lab: no IVX_FLEET_TRUST_DIR names the tester's own CA")
        if not fleets:
            raise ValueError("--lab: this machine does not know what the fleets trust (/etc/ivx/fleet-trust or IVX_FLEET_TRUST), so it cannot tell that this CA is none of theirs")
        if same := [name for name, digest in trust.items() if digest in fleets]:
            raise ValueError(f"--lab: {', '.join(same)} is a fleet's own, and a tester's image must not trust it")
    elif trust and fleets and trust["fleet-ca.crt"] not in fleets:
        raise ValueError("the CA named is no fleet's: such an image is built with --lab, and has that in its name")


def image(src, target, options, checkout, verify, lock, workspace):
    profile, projects = plan(src, target)
    print(json.dumps(profile, indent=2), flush=True)
    wanted = options.build or options.fetch_layers
    if target == "q6a" or profile["status"] != "reference":
        if wanted:
            raise ValueError("BLOCKED: no qualified AGL composition for this board")
        return
    if not wanted:
        return
    layers = src.parent / "agl-tree"
    for path, pin in sorted(projects.items()):
        (checkout if options.fetch_layers else verify)(layers / path, pin)
    if options.build:
        build(src, target, options, profile, projects, layers, verify, lock, workspace)


def build(src, target, options, profile, projects, layers, verify, lock, workspace):
    work = src.parent.parent
    names = ["meta-ivx", "meta-ivx-bsp"]
    paths = [src / name for name in names]
    theia = pins = None
    # A board on the bench (IVX_BENCH=1) takes the emulator's layer too: the car's stand-ins, Theia, the update client.
    if target == "emu" or os.environ.get("IVX_BENCH") == "1":
        names += ["meta-ivx-emu", "meta-mender"]
        paths += [src / "meta-ivx-emu", src / "meta-mender/meta-mender-core"]
        root = Path(__file__).resolve().parents[1]
        pins = json.loads((root / f"manifests/theia-{target}.json").read_text())
        theia = Path(os.environ.get("IVX_THEIA_DIST") or work / "theia-dist")

    # IVX_PRIVATE_LAYERS: a JSON file of plugins whose repositories are not public: {NAME: {path, sha, recipes, settings, install,
    # local_content}}. Each is a checkout with its own layer in yocto/, clean and at just that commit. The file is not in this repository.
    private = json.loads(Path(os.environ["IVX_PRIVATE_LAYERS"]).read_text()) if os.environ.get("IVX_PRIVATE_LAYERS") else {}
    keyless(private)
    trust, lab = trusted(private), getattr(options, "lab", False)
    whose(trust, lab)
    paths += [Path(p["path"]) / "yocto" for p in private.values()]

    def check():
        for p in private.values():
            git = ["git", "-C", p["path"]]
            if sp.check_output([*git, "rev-parse", "HEAD"], text=True).strip() != p["sha"] or sp.check_output([*git, "status", "--porcelain"], text=True):
                raise ValueError(f"{p['path']} is not at {p['sha']}, or changed")
            # An image is built from the mains alone (the owner, 26 December 2026).
            if sp.run([*git, "merge-base", "--is-ancestor", p["sha"], "refs/remotes/origin/main"], capture_output=True).returncode:
                raise ValueError(f"{p['path']}: {p['sha']} is not on its main")
        for name in names:
            verify(src / name, lock[name])
        for path, pin in sorted(projects.items()):
            verify(layers / path, pin)
        if theia:
            theia_files(theia, pins)

    check()
    out = Path(os.environ.get("IVX_BUILD_DIR") or work / f"build-{target}").resolve()
    out.mkdir(parents=True, exist_ok=True)
    local, extra = out / "ivx-local.conf", out / "ivx-bblayers.conf"
    lines = settings(target, work, theia, lock)
    for name, p in private.items():
        lines += f'IVX_{name.upper()}_GIT = "{p["path"]}/.git"\nIVX_{name.upper()}_PROTOCOL = "file"\nSRCREV_{name} = "{p["sha"]}"\n'
        lines += "".join(f'SRCREV_own:pn-{recipe} = "{p["sha"]}"\n' for recipe in p.get("recipes", []))
        lines += "".join(f'{key} = "{value}"\n' for key, value in p.get("settings", {}).items())
        lines += f'IMAGE_INSTALL:append = " {p["install"]}"\n'
    if lab:
        lines += 'IMAGE_VERSION_SUFFIX:prepend = "-lab"\n'
    if private:
        lines += f'SRCREV_hmi = "{lock["ivx-hmi"]["sha"]}"\n'
    local.write_text(lines)
    extra.write_text('BBLAYERS += "' + " ".join(map(str, paths)) + '"\n')
    if options.recipe:
        request = options.recipe.split()
    elif options.sdk:
        request = [profile["image"], "-c", "populate_sdk"]
    else:
        request = [profile["image"]]
    started = datetime.now(timezone.utc)
    sp.run(["bash", "scripts/bitbake-image", layers, out, profile["setup"], local, extra,
            profile["machine"], request[0], *profile["features"], "--", *request], check=True)  # its settings are read first: of what is built, no more
    # A layer edited while BitBake ran would make the record below untrue.
    check()
    if options.recipe:
        return
    unfit = [] if options.sdk else product_check.built(out, profile["machine"], profile["image"])
    if unfit and target != "emu" and not options.development:
        raise ValueError("not an image for a car (--development builds one for the bench):\n  " + "\n  ".join(unfit))
    record = {
        "trial": bool(private), "local_content": any(p.get("local_content") for p in private.values()), "private": private,  # with these it is for this machine alone, offered to nobody
        "built": started.strftime("%Y-%m-%dT%H:%M:%SZ"), "target": target, "request": request,
        "ivx": workspace,
        "development": unfit,  # why this image must not go into a car
        "layers": {name: lock[name] for name in names},
        "agl": projects,
        "theia": pins,
        # "pack": SSH lets in only who has a key that the unit's own pack brought (meta-ivx-emu, ivx-unit). ivxemu reads it.
        "login": "pack" if theia and (src / "meta-ivx-emu/recipes-ivx/ivx-unit/files/10-ivx-login.conf").exists() else "open",
        # "station": Theia's key is made in the unit's security zone and a station of its fleet has it certified; else a tool brings it. ivxemu reads it.
        "identity": "station" if theia and (src / "meta-ivx-emu/scripts/com-zone-env.py").exists() else "tool",
        # Whose unit it will be: the SHA-256 of the CA certificate that it trusts; lab: no fleet's, a tester's own (--lab). ivxemu reads it.
        "fleet_ca": trust.get("fleet-ca.crt"), "lab": lab,
        # A test account's keys are in this image (meta-ivx-emu): it stays on the machine that built it.
        "keyless": is_keyless(),
        "provisioned": bool(theia) and bool(os.environ.get("IVX_NINA_PROVISION")),
        "configuration": {name: hashlib.sha256((out / "conf" / name).read_bytes()).hexdigest()
                          for name in ("local.conf", "bblayers.conf")},
    }
    deploy = out / "tmp/deploy" / ("sdk" if options.sdk else f"images/{profile['machine']}")
    suffix = ".target.manifest" if options.sdk else ".manifest"
    newest = max((f for f in deploy.glob(f"*{suffix}") if not f.is_symlink()),
                 key=lambda f: f.stat().st_mtime, default=None)
    if newest is None:
        raise ValueError(f"BitBake succeeded but left no manifest in {deploy}")
    # The run after an interrupted one can call itself good and leave an image without its list of packages (seen on
    # 25 December 2026): then the newest list is another image's.
    stem = newest.name[:-len(suffix)]
    if not options.sdk and ("-lab-" in stem) != lab:
        raise ValueError(f"{stem}: its name {'does not say' if lab else 'says'} that it is a tester's image, and it {'is' if lab else 'is not'} one")
    link = next((f.name[:-len(suffix)] for f in deploy.glob(f"*{suffix}") if f.is_symlink() and f.resolve() == newest.resolve()), None)
    others = sorted(f.resolve().name for f in deploy.glob(f"{link}.*") if link and f.is_symlink() and f.exists()
                    and not f.resolve().name.startswith(stem + ".") and f.stat().st_mtime > newest.stat().st_mtime)
    if others:
        raise ValueError(f"half an image: the newest list of packages is {newest.name}, and newer than it are "
                         f"{', '.join(others)}: throw the image's folder away and build it whole")
    record["manifest"] = {"name": newest.name, "sha256": hashlib.sha256(newest.read_bytes()).hexdigest()}
    if is_keyless() and not options.sdk:
        disks = [f for f in deploy.glob(f"{stem}.*") if f.name.endswith((".wic.zst", ".wic", ".wic.vmdk")) and not f.is_symlink()]
        if not disks or sp.run([sys.executable, str(Path(__file__).resolve().parents[1] / "tools/nina_account.py"), "look", *map(str, disks)]).returncode:
            raise ValueError("this machine builds without keys, and the finished image has some or could not be looked at")
    target_file = deploy / (stem + ".sources.json")
    target_file.write_text(json.dumps(record, indent=2) + "\n")
    print("Sources recorded in", target_file, flush=True)
