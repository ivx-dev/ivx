"""PLT-COM-T05's audit: do the M0 candidate's direct and transitive
dependencies include SOME/IP or ara::com? (scripts/audit-com runs it.)

This is the dependency audit only. That no unauthorised command, capture or
vehicle write happens is shown by the negative tests (sitl/native S01-S08 and
the contract profiles), separately, and is not counted here.

Four sides, each reported with what was looked at:
  sources   tracked code and build files of the locked trees, every match
            classified (no Markdown: the design documents discuss SOME/IP);
  bazel     every label in Bazel's deps(//...) of ivx;
  binaries  the built executables: their shared-library closure (ldd, or
            readelf's NEEDED when ldd cannot load one) and dynamic symbols;
  bindings  every 'binding' of the generated deployment manifests.

Usage: com_deps.py <out dir> <src dir> <ivx root> <bazel deps file> <manifest dir> [binaries...]
"""
import json
import re
import subprocess
import sys
from pathlib import Path

out, src, ivx, bazel_deps, manifests = (Path(a) for a in sys.argv[1:6])
binaries = [Path(b) for b in sys.argv[6:]]
PAT = re.compile(r"some/?ip|vsomeip|commonapi|ara::com\b|ara/com\b|ara_com\b", re.I)
CODE = re.compile(r"\.(cc|cpp|c|h|hh|hpp|py|bazel|bzl|art|proto|cmake|txt|bb|bbappend|toml|cfg|in|sh|j2|yml|yaml|json)$"
                  r"|MODULE\.bazel$|CMakeLists\.txt$")
# What a match is, when it is known not to be a SOME/IP or ara::com dependency:
# (tree, file, None for any line or a pattern every matching line must fit, why).
KNOWN = [
    ("ivx", re.compile(r"^sitl/audit/com_deps\.py$"), None,
     "This audit: its patterns, docstring and explanations."),
    ("ivx", re.compile(r"^sitl/audit/com_deps_test\.py$"), None,
     "This audit's own test: it writes the forbidden names into a copy of the tree to show they are caught."),
    ("ivx", re.compile(r"^integration/evidence/[^/]+/(hosted/)?t05\.json$"), None,
     "This audit's own report, archived as G0 evidence: the matches it found and their explanations."),
    ("ivx", re.compile(r"^\.github/workflows/remote\.yml$"),
     re.compile(r"^- name: The SOME/IP and ara::com dependency audit \(PLT-COM-T05\)$"),
     "The workflow step that runs this audit, by its name only."),
    ("theia", re.compile(r"^services/com/"), None,
     "Theia's own com Functional Cluster (its TIPC to gRPC bridge): ara::com is its C++ namespace and the name "
     "of its gRPC edge in comments; no SOME/IP. Not in the M0 candidate's closure (see bazel and binaries)."),
    ("theia", re.compile(r"^system/services/com/package\.art$"), None,
     "The com Functional Cluster's model: a comment naming the ara::com service-discovery offer its gRPC edge "
     "mirrors."),
    ("theia", re.compile(r"^testing/scenarios/_selftest/fc_regen_stability/fc_regen_lib\.py$"), None,
     "Theia's code-regeneration self-test: the com Functional Cluster's C++ namespace (ara::com) as test data."),
    ("theia", re.compile(r"^services/rds/"), None,
     "Theia's rds service: a comment comparing its resolution of {service, instance, event} with ara::com's. "
     "Not in the M0 candidate's closure."),
    ("artheia", re.compile(r"^artheia/manifest/deployment\.py$"), None,
     "Artheia's deployment model: a binding option named someip beside tipc (default), dds and ipc, and a comment. "
     "No generator implements it (see bindings)."),
]
TREES = [("ivx", ivx, None), ("ivx-hmi", src / "ivx-hmi", None),
         ("ivx-docs", src / "ivx-docs", re.compile(r"^architecture/interfaces/")),
         ("theia", src / "theia", None), ("artheia", src / "artheia", None), ("rf-theia", src / "rf-theia", None)]

report = {"test": "PLT-COM-T05", "scope": "the M0 candidate (ivx and its locked sources), host build",
          "patterns": PAT.pattern, "sides": {}}
problems = []

# sources
srcs = {}
for name, root, only in TREES:
    rev = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    files = subprocess.run(["git", "-C", str(root), "ls-files"], capture_output=True, text=True).stdout.split("\n")
    files = [f for f in files if f and CODE.search(f) and (only is None or only.search(f))]
    hits = []
    for f in files:
        p = root / f
        if p.is_symlink() or not p.is_file():
            continue
        try:
            text = p.read_text(errors="ignore")
        except OSError:
            continue
        lines = [(i + 1, l.strip()[:160]) for i, l in enumerate(text.splitlines()) if PAT.search(l)]
        if not lines:
            continue
        why = next((w for t, r, only_lines, w in KNOWN if t == name and r.search(f)
                    and (only_lines is None or all(only_lines.search(l) for _, l in lines))), None)
        hits.append({"file": f, "lines": len(lines), "first": lines[0], "known": why})
        if why is None:
            problems.append(f"sources: {name}/{f}:{lines[0][0]} {lines[0][1]}")
    srcs[name] = {"revision": rev, "files_scanned": len(files), "files_matching": len(hits),
                  "unexplained": [h["file"] for h in hits if not h["known"]],
                  "explained": sorted({h["known"] for h in hits if h["known"]}),
                  "matches": hits}
report["sides"]["sources"] = srcs

# bazel
labels = [l.strip() for l in bazel_deps.read_text().splitlines() if l.strip()]
repos = sorted({l.split("//")[0] for l in labels if l.startswith("@")})
bad = [l for l in labels if PAT.search(l) or re.search(r"pero_theia//services/com\b", l)]
log = bazel_deps.with_name("bazel-query.log")
unloaded = sorted({f"{m.group(1)} (from {m.group(2)})" for m in re.finditer(
    r"No repository visible as '([^']+)' from repository '([^']+)'", log.read_text())}) if log.exists() else []
report["sides"]["bazel"] = {"query": "deps(//...) --keep_going", "labels": len(labels),
                            "external_repositories": repos, "matching": bad, "not_loaded": unloaded}
problems += [f"bazel: {l}" for l in bad]


# binaries
def closure(b):
    r = subprocess.run(["ldd", str(b)], capture_output=True, text=True)
    # ldd's closure is the host loader's; a binary built for the SDK's loader
    # (the native stack) gets a warning there instead, and its ELF is read.
    if r.returncode == 0 and "not a dynamic" not in r.stdout and "not found" not in r.stdout + r.stderr:
        return "ldd", sorted({l.split()[0] for l in r.stdout.splitlines() if l.strip()})
    r = subprocess.run(["readelf", "-dW", str(b)], capture_output=True, text=True)
    return "readelf NEEDED", sorted(re.findall(r"\(NEEDED\).*\[(.*?)\]", r.stdout))


bins = []
for b in binaries:
    # Every binary given is one the audit must read: a missing one is a
    # problem, never a smaller audit.
    if not b.is_file():
        problems.append(f"binaries: {b.name} is missing ({b}): run scripts/ci remote and grpc first")
        bins.append({"binary": b.name, "path_kind": b.parent.name, "missing": True})
        continue
    how, libs = closure(b)
    syms = subprocess.run(f"readelf -W --dyn-syms '{b}' | c++filt", shell=True, capture_output=True, text=True).stdout
    sym_hits = sorted({m.group(0) for m in re.finditer(r"\S*(?:ara::com|someip|commonapi)\S*", syms, re.I)})
    lib_hits = [l for l in libs if PAT.search(l)]
    bins.append({"binary": b.name, "path_kind": b.parent.name, "closure": how, "libraries": libs,
                 "matching_libraries": lib_hits, "matching_symbols": sym_hits[:20]})
    problems += [f"binaries: {b.name} links {l}" for l in lib_hits]
    problems += [f"binaries: {b.name} exports {s}" for s in sym_hits[:5]]
report["sides"]["binaries"] = bins

# bindings
found = {}
for f in sorted(manifests.glob("*.json")):
    for m in re.finditer(r'"binding":\s*"([^"]*)"', f.read_text()):
        found[m.group(1)] = found.get(m.group(1), 0) + 1
report["sides"]["bindings"] = {"manifests": str(manifests.name), "bindings": found}
if not found:
    problems.append(f"bindings: none found in {manifests}: run scripts/ci remote and grpc first")
elif set(found) - {"tipc"}:
    problems.append(f"bindings: {found}")

report["result"] = "PASS" if not problems else "FAIL"
report["problems"] = problems
(out / "t05.json").write_text(json.dumps(report, indent=1) + "\n")
for name, s in srcs.items():
    print(f"sources  {name:9} {s['revision'][:8]}  {s['files_scanned']:5} files, {s['files_matching']} matching, "
          f"{len(s['unexplained'])} unexplained")
print(f"bazel    {len(labels)} labels in deps(//...), {len(repos)} external repositories, {len(bad)} matching, "
      f"not loaded: {unloaded}")
for b in bins:
    if b.get("missing"):
        print(f"binary   {b['binary']:12} MISSING")
        continue
    print(f"binary   {b['binary']:12} {len(b['libraries']):3} libraries ({b['closure']}), "
          f"{len(b['matching_libraries'])} matching, {len(b['matching_symbols'])} matching symbols")
print(f"bindings {found}")
for p in problems:
    print("PROBLEM ", p)
print(json.dumps({"test": "PLT-COM-T05", "result": report["result"], "problems": len(problems)}))
sys.exit(0 if not problems else 1)
