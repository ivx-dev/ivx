"""Where each pin of the candidate sits upstream.

Our repositories (ivx-dev, perotheia) must have the pinned commit on their
default branch. A third-party pin must be on a named upstream branch or tag;
the script names it. It also checks the shared workflow's pin in the callers
and the Bazel module pins against the lock.

  check_pins.py <ivx root> <json out> [cache dir]

A third-party pin that is no ref's tip is looked up in a blobless bare clone
made in the cache dir.

Needs gh (GitHub's compare API) and git (ls-remote for the others).
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

if len(sys.argv) < 3:
    print("usage: check_pins.py <ivx root> <json out> [cache dir]", file=sys.stderr)
    sys.exit(2)
root, out = Path(sys.argv[1]), Path(sys.argv[2])
cache = Path(sys.argv[3]) if len(sys.argv) > 3 else None
# IVX_PINS_LOCK: another lock to judge (the negative test gives one with an unmerged pin).
lock = json.loads(Path(os.environ.get("IVX_PINS_LOCK", root / "manifests/sources.lock.json")).read_text())
OURS = ("ivx-dev/", "perotheia/")
rows, problems = [], []


def gh(path):
    r = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    return json.loads(r.stdout) if r.returncode == 0 else None


def github(slug, sha):
    repo = gh(f"repos/{slug}")
    if repo is None:
        return None, "the GitHub API did not answer"
    branch = repo["default_branch"]
    cmp = gh(f"repos/{slug}/compare/{branch}...{sha}")
    if cmp is None:
        return None, f"{sha[:12]} is not known to {slug}"
    # "behind" or "identical": the pinned commit is an ancestor of the branch's head.
    if cmp["status"] in ("behind", "identical"):
        return branch, f"on {branch} ({cmp['status']}, {cmp['behind_by']} commits behind its head)"
    # Not on the default branch: name the branches whose head contains it.
    # Long-lived names (no slash) first: a topic branch also contains what it was cut from.
    for b in sorted(gh(f"repos/{slug}/branches?per_page=100") or [], key=lambda b: ("/" in b["name"], b["name"])):
        c = gh(f"repos/{slug}/compare/{b['name']}...{sha}")
        if c and c["status"] in ("behind", "identical"):
            return f"branch {b['name']}", f"not on {branch}; on branch {b['name']}"
    return None, f"not on {branch} ({cmp['status']}) nor on any branch"


def other(remote, sha):
    r = subprocess.run(["git", "ls-remote", remote], capture_output=True, text=True, timeout=120)
    refs = [line.split("\t")[1] for line in r.stdout.splitlines() if line.startswith(sha)]
    if refs:
        named = sorted(x.removesuffix("^{}") for x in refs)
        return named[0], "the tip of " + ", ".join(named)
    if cache is None:
        return None, "not the tip of any upstream branch or tag (ancestry not checked without a clone)"
    bare = cache / re.sub(r"[^A-Za-z0-9]+", "_", remote)
    if not bare.exists():
        subprocess.run(["git", "clone", "-q", "--bare", "--filter=blob:none", remote, str(bare)], check=True)
    else:
        subprocess.run(["git", "-C", str(bare), "fetch", "-q", "--tags", "origin", "+refs/heads/*:refs/heads/*"],
                       check=True)
    contains = []
    for kind in ("branch", "tag"):
        r = subprocess.run(["git", "-C", str(bare), kind, "--contains", sha, "--format=%(refname:short)"],
                           capture_output=True, text=True)
        contains += [f"{kind} {x}" for x in r.stdout.split()]
    if contains:
        contains.sort(key=lambda x: ("/" in x, x))
        return contains[0], "contained in " + ", ".join(contains[:4]) + (" ..." if len(contains) > 4 else "")
    return None, "in no upstream branch or tag"


for name, entry in lock.items():
    sha, remote = entry["sha"], entry["remote"]
    m = re.match(r"https://github\.com/([^/]+/[^/]+?)(\.git)?$", remote)
    ref, how = github(m.group(1), sha) if m else other(remote, sha)
    ours = bool(m) and m.group(1).startswith(OURS)
    ok = ref is not None and (not ours or not ref.startswith("branch "))
    rows.append({"name": name, "sha": sha, "remote": remote, "ours": ours, "ref": ref, "where": how, "ok": ok})
    if not ok:
        problems.append(f"{name} {sha[:12]}: {how}")

# The shared workflow's pin in every caller, and the Bazel module pins, equal the lock.
for wf in sorted((root / ".github/workflows").glob("*.yml")):
    for pin in re.findall(r"uses: ivx-dev/\.github/[^@]+@([0-9a-f]{40})", wf.read_text()):
        if pin != lock[".github"]["sha"]:
            problems.append(f"{wf.name}: the shared workflow at {pin[:12]}, the lock has {lock['.github']['sha'][:12]}")
module = (root / "MODULE.bazel").read_text()
for name in ("ivx-toolchain", "theia"):
    if lock[name]["sha"] not in module:
        problems.append(f"MODULE.bazel does not pin {name} at the lock's {lock[name]['sha'][:12]}")

head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
out.write_text(json.dumps({"candidate": head, "pins": rows, "problems": problems}, indent=1) + "\n")
for r in rows:
    print(f"{'ok ' if r['ok'] else 'BAD'}  {r['name']:15} {r['sha'][:12]}  {r['where']}")
for p in problems:
    print("PROBLEM ", p)
print(json.dumps({"pins": len(rows), "problems": len(problems)}))
sys.exit(1 if problems else 0)
