"""Reproduce the candidate source set outside developer worktrees."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile

from check_host import host, host_record
from check_image import image

import fastjsonschema
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORK = Path(os.environ["IVX_WORKSPACE"])
MANIFESTS = ROOT / "manifests"
PROFILES = {"dev": "host", "ci": "host", "pi4": "pi4", "q6a": "q6a", "emu": "emu"}
# Sources only one target needs.
ONLY = {"radxa": "q6a", "meta-qcom": "q6a", "firmware-mixin": "q6a",
        "meta-ivx-emu": "emu", "meta-mender": "emu"}


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key {key}")
        result[key] = value
    return result


class Loader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        return unique(self.construct_pairs(node, deep=deep))


def read_json(path):
    return json.loads(path.read_text(), object_pairs_hook=unique)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def manifest(name):
    config = yaml.load((MANIFESTS / f"{name}.yaml").read_text(), Loader=Loader)
    if set(config) != {"formatVersion", "manifestId", "target", "lock"}:
        raise ValueError(f"{name}: invalid profile keys")
    config["repositories"] = read_json(MANIFESTS / "sources.lock.json")
    schema = read_json(ROOT / "schemas/manifest.schema.json")
    fastjsonschema.validate(schema, config)
    if config["manifestId"] != name or config["target"] != PROFILES[name]:
        raise ValueError(f"{name}: profile and target disagree")
    for repo, item in config["repositories"].items():
        if item["sha"] == "0" * 40 or ".." in item["remote"]:
            raise ValueError(f"invalid source {repo}")
    return config


def git(path, *args):
    return sp.check_output(["git", "-C", str(path), *args], text=True).strip()


def verify(path, lock):
    if (path.is_symlink() or not (path / ".git").is_dir()
            or git(path, "remote", "get-url", "origin") != lock["remote"]
            or git(path, "rev-parse", "HEAD") != lock["sha"]
            or git(path, "status", "--porcelain", "--untracked-files=all")):
        raise ValueError(f"missing, changed or wrong revision at {path}. "
                         "Run bootstrap in a clean IVX_WORKSPACE. No checkout was reset.")


def fetch(path, lock):
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            stage = Path(tmp) / "checkout"
            git(path.parent, "init", "-q", str(stage))
            git(stage, "remote", "add", "origin", lock["remote"])
            git(stage, "fetch", "--quiet", "--no-tags", "--depth=1", "origin", lock["sha"])
            git(stage, "checkout", "-q", "--detach", lock["sha"])
            verify(stage, lock)
            stage.rename(path)
    verify(path, lock)
    print(path.name, lock["sha"], flush=True)


def doctor():
    if sys.version_info < (3, 10):
        raise ValueError("Python 3.10+ required")
    versions = {"python": sys.version.split()[0]}
    for program in ["git", "cmake", "ninja", "c++", "protoc"]:
        versions[program] = sp.check_output([program, "--version"], text=True).splitlines()[0]
    for name in PROFILES:
        manifest(name)
    print(f"Validated {len(PROFILES)} profiles.", versions)
    return versions


def sources(profile):
    lock = profile["repositories"]
    wanted = {profile["target"]} | ({"emu"} if os.environ.get("IVX_BENCH") == "1" else set())  # a board with the emulator's layer
    return {k: v for k, v in lock.items() if ONLY.get(k, profile["target"]) in wanted}


def verify_callers(owner, workflow):
    directory = owner / ".github/workflows"
    found = set()
    for file in sorted(directory.glob("*")):
        if file.suffix not in {".yml", ".yaml"}:
            continue
        jobs = yaml.load(file.read_text(), Loader=Loader)["jobs"]
        for job in jobs.values():
            uses = job.get("uses", "")
            if uses.startswith("ivx-dev/.github/.github/workflows/host.yml"):
                if uses != f"ivx-dev/.github/.github/workflows/host.yml@{workflow}":
                    raise ValueError(f"Workflow lock mismatch in {file}")
                found.add(job.get("with", {}).get("mode", "host"))
    required = {"host"}
    if owner == ROOT:
        required.add("image-plan")
    if required - found:
        raise ValueError(f"Missing workflow modes at {owner}: {sorted(required - found)}")


def verify_pins(src, lock):
    for name in ("artheia", "rf-theia"):
        if git(src / "theia", "rev-parse", f"HEAD:{name}") != lock[name]["sha"]:
            raise ValueError(f"Theia gitlink mismatch for {name}")
    owners = ["ivx-device", "meta-ivx", "meta-ivx-bsp", "ivx-toolchain", "ivx-hmi"]
    for owner in [ROOT, *(src / name for name in owners)]:
        verify_callers(owner, lock[".github"]["sha"])


# L8 attention selection lives in ivx-hmi since ivx-m0-close step 1; an
# ivx-hmi pin from before that move has none of these files.
L8 = ("experience/attention/policy.hpp", "experience/attention/policy.cpp",
      "experience/attention/policy_test.cpp", "experience/attention/fuzz.cpp",
      "experience/attention/fuzz_main.cpp", "experience/attention/replay.py")


def verify_l8(hmi):
    missing = [name for name in L8 if not (hmi / name).is_file()]
    if missing:
        raise ValueError(f"ivx-hmi at {hmi} has no L8 attention selection ({', '.join(missing)}): "
                         "the pin predates ivx-m0-close step 1")


def prepare(args, evidence=None):
    tools = doctor()
    profile = manifest(args.profile)
    if args.command == "doctor" and not args.check:
        return
    lock_hash = digest(MANIFESTS / profile["lock"])
    src = WORK / lock_hash / "src"
    selected = sources(profile)
    if evidence is not None:
        evidence.update(tools=tools, source_lock=lock_hash,
                        sources={name: pin["sha"] for name, pin in selected.items()})
    for name, item in selected.items():
        if args.bootstrap or (args.command == "bootstrap" and not args.check):
            fetch(src / name, item)
        else:
            verify(src / name, item)
    verify_pins(src, profile["repositories"])
    verify_l8(src / "ivx-hmi")
    print("Verified", src, flush=True)
    return src, profile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["doctor", "bootstrap", "run-host-tests", "build-image"])
    parser.add_argument("profile", choices=PROFILES, nargs="?", default="dev")
    parser.add_argument("--check", action="store_true", help="verify existing checkouts without fetching")
    parser.add_argument("--build", action="store_true", help="explicitly request an image build")
    parser.add_argument("--fetch-layers", action="store_true", help="download the locked AGL projects")
    parser.add_argument("--sdk", action="store_true", help="with --build: the image's SDK instead of the image")
    parser.add_argument("--development", action="store_true",
                        help="with --build: accept development credentials, open logins and ports (bench only)")
    parser.add_argument("--lab", action="store_true",
                        help="with --build: an image of no fleet, for one tester's machine: -lab- in its name, and it trusts nothing of a fleet (IVX_FLEET_TRUST)")
    parser.add_argument("--recipe", help="with --build: one recipe instead of the image")
    parser.add_argument("--bootstrap", action="store_true", help="fetch the host sources before testing")
    args = parser.parse_args()
    if args.bootstrap and args.command != "run-host-tests":
        parser.error("--bootstrap requires run-host-tests")
    if args.command != "build-image" and (args.fetch_layers or args.build):
        parser.error("image options require build-image")
    if (args.sdk or args.recipe or args.development or args.lab) and not args.build:
        parser.error("--sdk, --recipe, --development and --lab require --build")
    if args.lab and (args.sdk or args.recipe):
        parser.error("--lab is for an image")
    if args.sdk and args.recipe:
        parser.error("choose --sdk or --recipe")
    if args.check and args.command not in ("doctor", "bootstrap"):
        parser.error("--check applies to doctor or bootstrap")
    if args.command == "run-host-tests":
        with host_record(ROOT, args.profile) as (record, run_dir):
            expected = os.environ.get("IVX_EXPECTED_SHA") or os.environ.get("GITHUB_SHA")
            if expected and (record["workspace"] != expected or record["modified"]):
                raise ValueError("Expected a clean integration checkout at " + expected)
            src, _ = prepare(args, record)
            record["checks"]["preflight"] = "PASS"
            host(ROOT, src, record, run_dir)
        return
    workspace = None
    if args.build:
        # The build configuration comes from this checkout, so it is a source too.
        if git(ROOT, "status", "--porcelain", "--untracked-files=all"):
            raise ValueError("an image is built from a committed ivx checkout: commit or remove local changes")
        workspace = git(ROOT, "rev-parse", "HEAD")
    prepared = prepare(args)
    if args.command == "build-image":
        src, profile = prepared
        image(src, profile["target"], args, fetch, verify, profile["repositories"], workspace)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, fastjsonschema.JsonSchemaException, yaml.YAMLError,
            sp.CalledProcessError) as error:
        sys.exit(f"ivx: {error}")
