"""Reproduce the candidate source set outside developer worktrees."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile

from check_host import host
from check_image import image

import fastjsonschema
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORK = Path(os.environ["IVX_WORKSPACE"])
MANIFESTS = ROOT / "manifests"
PROFILES = {"dev": "host", "ci": "host", "pi4": "pi4", "q6a": "q6a"}
VENDOR = {"radxa", "meta-qcom", "firmware-mixin"}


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
    print("Validated four profiles.", versions)
    return versions


def sources(profile):
    lock = profile["repositories"]
    return {k: v for k, v in lock.items() if k not in VENDOR or profile["target"] == "q6a"}


def verify_pins(src, lock):
    for name in ("artheia", "rf-theia"):
        if git(src / "theia", "rev-parse", f"HEAD:{name}") != lock[name]["sha"]:
            raise ValueError(f"Theia gitlink mismatch for {name}")
    workflow = lock[".github"]["sha"]
    for owner in [ROOT, *(src / name for name in ("ivx-device", "meta-ivx", "meta-ivx-bsp", "ivx-experience"))]:
        for file in (owner / ".github/workflows").glob("*.yml"):
            if f"ivx-dev/.github/.github/workflows/host.yml@{workflow}" not in file.read_text():
                raise ValueError(f"Workflow lock mismatch in {file}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["doctor", "bootstrap", "run-host-tests", "build-image"])
    parser.add_argument("profile", choices=PROFILES, nargs="?", default="dev")
    parser.add_argument("--check", action="store_true", help="verify existing checkouts without fetching")
    parser.add_argument("--build", action="store_true", help="explicitly request an image build")
    parser.add_argument("--fetch-layers", action="store_true", help="download locked Pi sources")
    args = parser.parse_args()
    if args.command != "build-image" and (args.fetch_layers or args.build):
        parser.error("image options require build-image")
    if args.check and args.command not in ("doctor", "bootstrap"):
        parser.error("--check applies to doctor or bootstrap")
    if args.command == "run-host-tests":
        for file in ("host.json", "traces.jsonl"):
            (ROOT / "reports" / file).unlink(missing_ok=True)
    tools = doctor()
    profile = manifest(args.profile)
    if args.command == "doctor" and not args.check:
        return
    lock_hash = digest(MANIFESTS / profile["lock"])
    src = WORK / lock_hash / "src"
    for name, item in sources(profile).items():
        if args.command == "bootstrap" and not args.check:
            fetch(src / name, item)
        else:
            verify(src / name, item)
    verify_pins(src, profile["repositories"])
    print("Verified", src, flush=True)
    if args.command == "run-host-tests":
        host(profile, src, tools, lock_hash)
    if args.command == "build-image":
        image(src, profile["target"], args.build, args.fetch_layers, fetch, verify)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, fastjsonschema.JsonSchemaException, yaml.YAMLError,
            sp.CalledProcessError) as error:
        sys.exit(f"ivx: {error}")
