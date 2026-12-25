#!/usr/bin/env python3
"""The trace from a design's test id to its recorded run (IVX-VAL-002 R1 and R7).

  trace.py ROOT DOCS [HMI] [--matrix OUT] [--write-baseline]

ROOT is this repository; DOCS is ivx-docs at the lock's pin; HMI is ivx-hmi at the lock's pin (labels and files
named in a ledger are looked for there and here). Reads the registers through ivx-docs' own
validation/check_register.py, the ledgers integration/g*.md, the evidence headers (integration/evidence/README.md)
and integration/trace-baseline.json.

Fails (exit 1, one line per problem, naming the ledger, the line and the row) on:
  - an id a ledger names that no register has;
  - a row marked PASS that names no record: neither a test target nor a file that exists, nor a rig case, a golden
    trace, a hosted run or a record of a subject (a subject's file is counted apart, and only the rows in the
    baseline may rest on one);
  - a label or a file a PASS row names that does not exist at the pins: a BUILD file without the target, an
    evidence file taken away;
  - two statuses for one id in one tier;
  - an evidence file without the header that is not in the baseline;
  - a header that lacks a required key.
NOT_RUN, BLOCKED and an id that is simply not built yet are states, never a failure. Prints the table of
IVX-VAL-002 section 4 for the ids the ledgers carry. --matrix writes integration/matrix.md for the ids of
integration/m6-subset.md (when it exists): one row an id, one column a tier, the cell a status and where it stands.
"""
from pathlib import Path
import json
import re
import sys

STATES = ("NOT_RUN", "NOT_REACHED", "BLOCKED", "PASS", "FAIL", "RUN")
FAMILIES = r"(?:AI|API|AUD|CON|EXP|HMI|INF|PLT|SEC|VEH|PLT-COM|PLT-OTA)-T"
ID = re.compile(r"\b(" + FAMILIES + r"|VAL-IT|M0-AC)(\d{2})\b|\bSW T([1-7])\b")
MORE = re.compile(r"\s*(?:,\s*|\s+to\s+|\s*–\s*|\s+and\s+)(?:T|IT|AC)?(\d{2})\b")
LABEL = re.compile(r"(@[\w-]+)?//([\w./-]*):([\w.-]+)")
LINK = re.compile(r"\]\(([^)#\s]+)\)")
CODE = re.compile(r"`([^`]+)`")
RIG = re.compile(r"\bE(0[1-9]|1[0-4])\b")
GOLDEN = re.compile(r"\bS0([1-8])\b")
HOSTED = re.compile(r"github\.com/ivx-dev/[\w-]+/actions/runs/\d+|\brun \d{9,}")
SUBJECT = re.compile(r"\bs-[0-9a-f]{8}\b")
HEADER_KEYS = ("result", "tier", "commits", "date", "ran-by", "stimulus")


def registers(docs):
    """Every id of the current registers, as check_register.py reads them (a test's fixture gives ids.txt instead)."""
    if (docs / "ids.txt").exists():
        return set((docs / "ids.txt").read_text().split("\n")) - {""}
    sys.path.insert(0, str(docs / "validation"))
    import check_register as cr
    found = set()
    docmap = cr.baseline()

    def series(doc, prefix):
        return {prefix + n for n in re.findall(r"^\| " + re.escape(prefix) + r"(\d+)(?: · [^|]+)? \|", doc, re.M)}
    found |= {"SW T" + n for n in re.findall(r"^\| T([1-7])(?: · [^|]+)? \|", docmap["SW"], re.M)}
    for family in cr.COUNTS:
        found |= series(docmap[family], family + "-T")
    found |= series((docs / "design/IVX-PLT/IVX_Communication_and_Process_Deployment_v0.1.md").read_text(), "PLT-COM-T")
    found |= series((docs / "design/IVX-PLT/IVX_Image_Composition_and_OTA_v0.1.md").read_text(), "PLT-OTA-T")
    found |= series(docmap["VAL"], "VAL-IT")
    found |= {f"M0-AC{n:02d}" for n in range(1, 8)}  # IVX-IMP §5.0, closed with M0
    return found


def ids_in(text):
    """Ids with their written ranges expanded: 'AUD-T01 to T05, T07' is six."""
    out = []
    for m in ID.finditer(text):
        if m[3]:
            out.append("SW T" + m[3])
            continue
        prefix, first = m[1], int(m[2])
        out.append(f"{prefix}{first:02d}")
        rest, last = text[m.end():], first
        while (n := MORE.match(rest)):
            number = int(n[1])
            ranged = re.match(r"\s*(?:to|–)", rest)
            for k in (range(last + 1, number + 1) if ranged and number > last else [number]):
                out.append(f"{prefix}{k:02d}")
            last, rest = number, rest[n.end():]
    return list(dict.fromkeys(out))


def status_of(cell):
    plain = cell.replace("*", "").replace("not run", "NOT_RUN").replace("NOT RUN", "NOT_RUN")
    for word in re.findall(r"\b[A-Z_]{3,}\b", plain):
        if word in STATES:
            return word
    return None


def tier_of(header, cell):
    h, c = header.lower(), cell.lower()
    if "image" in h or "rig" in h or "on the rig" in c or "in a guest" in c:
        return "V2i"
    if h.startswith("host") or "local" in h or "remote" in h or "candidate" in h or "on the host" in c:
        return "V1"
    return "?"


def ledger_rows(path):
    """(line, name, cells, header) for each row of each table."""
    header = None
    for number, line in enumerate(path.read_text().splitlines(), 1):
        if not line.startswith("|"):
            header = None
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if all(re.fullmatch(r":?-+:?", c) for c in cells if c):
            continue
        if header is None:
            header = cells
            continue
        yield number, cells[0], cells, header


class Pins:
    def __init__(self, root, hmi):
        self.roots = [r for r in (root, hmi) if r]

    def label(self, repo, package, name):
        if repo:  # an external module of a repository: looked for under its folder of the same name
            pass
        for r in self.roots:
            build = next((r / package / b for b in ("BUILD.bazel", "BUILD") if (r / package / b).is_file()), None)
            if build and re.search(r"""name\s*=\s*["']""" + re.escape(name) + r"""["']""", build.read_text()):
                return True
            if build:
                text = build.read_text()
                # made by a macro: the name itself, or a macro's first word that the name begins with
                # (node_plugin("hvac", …) makes hvac_test, hvac_own_test, …)
                if re.search(r"""["']""" + re.escape(name) + r"""["']""", text):
                    return True
                if any(name.startswith(w + "_") for w in re.findall(r"""\w+\(\s*["'](\w+)["']""", text)):
                    return True
        return False

    def file(self, rel, base):
        rel = rel.split("#")[0]
        if re.match(r"\w+://", rel):
            return True
        return any((r / rel).exists() for r in self.roots) or (base / rel).exists()


def records(row, cells, base, pins, aliases):
    """What a row names, by kind; a missing label or file is returned as a problem."""
    text = " | ".join(cells)
    found, missing = set(), []
    for alias, label in aliases.items():
        if re.search(r"`" + re.escape(alias) + r"`|\b" + re.escape(alias) + r"\b", text):
            text += " " + label
    for m in LABEL.finditer(text):
        if m[1]:  # @module//…: a module of ivx-hmi's own (its plugins); named, its own CI runs it
            found.add("label")
        elif pins.label(None, m[2], m[3]):
            found.add("label")
        else:
            missing.append(f"test target //{m[2]}:{m[3]} not found at the pins")
    on_subject = bool(SUBJECT.search(text))
    for rel in LINK.findall(text):  # a link must lead somewhere
        if rel.startswith(("http", "#")) or re.fullmatch(r"g\d\.md", rel):
            continue  # a pointer to another ledger is not a record
        if pins.file(rel, base):
            found.add("file")
        else:
            missing.append(f"file {rel} does not exist")
    for rel in CODE.findall(text):  # a path in backticks counts when it exists here or in ivx-hmi
        if "/" not in rel or " " in rel or rel.startswith(("//", "@", "./")):
            continue
        if pins.file(rel, base):
            found.add("file")
        elif rel.startswith("evidence/") and not on_subject:
            missing.append(f"file {rel} does not exist")  # an evidence file of ours taken away
        # else: a file of a subject's (s-… evidence/…, steps/…), or a word that only looks like a path
    if RIG.search(text):
        found.add("rig case")
    if GOLDEN.search(text):
        found.add("golden trace")
    if HOSTED.search(text):
        found.add("hosted run")
    if SUBJECT.search(text):
        found.add("subject")
    return found, missing


def evidence_headers(root):
    out, plain = {}, []
    for f in sorted((root / "integration/evidence").rglob("*.txt")):
        lines = f.read_text(errors="replace").splitlines()
        if not lines or lines[0].strip() != "# ivx-evidence 1":
            plain.append(str(f.relative_to(root)))
            continue
        head = {}
        for line in lines[1:]:
            if not line.strip():
                break
            key, _, value = line.partition(":")
            head.setdefault(key.strip(), []).append(value.strip())
        out[str(f.relative_to(root))] = head
    return out, plain


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    matrix_out = argv[argv.index("--matrix") + 1] if "--matrix" in argv else None
    if matrix_out in args:
        args.remove(matrix_out)
    if len(args) < 2:
        print(__doc__.split("\n\n")[0], file=sys.stderr)
        return 2
    root, docs = Path(args[0]).resolve(), Path(args[1]).resolve()
    hmi = Path(args[2]).resolve() if len(args) > 2 else None
    known = registers(docs)
    baseline_file = root / "integration/trace-baseline.json"
    baseline = json.loads(baseline_file.read_text()) if baseline_file.exists() else {}
    pins = Pins(root, hmi)
    problems, on_subject, unreferenced, seen = [], [], [], {}
    named = set()
    for ledger in sorted((root / "integration").glob("g[0-9].md")):
        text = ledger.read_text()
        aliases = dict(re.findall(r"`(\w+)` below is `(//[^`]+)`", text))
        for number, name, cells, header in ledger_rows(ledger):
            where = f"{ledger.name}:{number} '{name[:50]}'"
            for i in ids_in(" | ".join(cells)):
                named.add(i)
                if i not in known:
                    problems.append(f"{where}: {i} is in no register")
            states = [(header[k] if k < len(header) else "", c, status_of(c)) for k, c in enumerate(cells[1:], 1)]
            for head, cell, state in states:
                if not state:
                    continue
                for i in ids_in(name):
                    seen.setdefault((i, tier_of(head, cell)), {}).setdefault(state, where)
            if not any(s == "PASS" for _, _, s in states):
                continue
            found, missing = records(name, cells, ledger.parent, pins, aliases)
            problems += [f"{where}: {m}" for m in missing]
            key = f"{ledger.name}|{name}"
            if found - {"subject"}:
                continue
            if found == {"subject"}:
                on_subject.append(key)
                if key not in baseline.get("recorded_on_a_subject", []):
                    problems.append(f"{where}: a PASS recorded on a subject, not filed here: file it in evidence/")
            else:
                unreferenced.append(key)
                if key not in baseline.get("pass_without_a_named_record", []):
                    problems.append(f"{where}: a PASS that names no record")
    for (i, t), states in sorted(seen.items()):
        # Two statuses of one tier contradict when two different rows give them; one row may tell its own history.
        if t != "?" and "PASS" in states and any(states[s] != states["PASS"] for s in {"NOT_RUN", "FAIL", "BLOCKED"} & set(states)):
            problems.append(f"{i} at {t}: " + " and ".join(f"{s} ({w})" for s, w in states.items()))
    heads, plain = evidence_headers(root)
    for f in plain:
        if f not in baseline.get("unheadered_evidence", []):
            problems.append(f"{f}: evidence without the header (integration/evidence/README.md)")
    for f, head in heads.items():
        lacking = [k for k in HEADER_KEYS if k not in head] + ([] if ("ids" in head or "case" in head) else ["ids or case"])
        if lacking:
            problems.append(f"{f}: header lacks {', '.join(lacking)}")
        for i in ids_in(" ".join(head.get("ids", []))):
            named.add(i)
            if i not in known:
                problems.append(f"{f}: {i} is in no register")
            state = next((status_of(r) for r in head.get("result", []) if i in r), None)
            if state:
                seen.setdefault((i, head.get("tier", ["?"])[0]), {}).setdefault(state, f)
    for kind in ("recorded_on_a_subject", "pass_without_a_named_record", "unheadered_evidence"):
        now = {"recorded_on_a_subject": on_subject, "pass_without_a_named_record": unreferenced,
               "unheadered_evidence": plain}[kind]
        gone = sorted(set(baseline.get(kind, [])) - set(now))
        if gone:
            print(f"baseline: {len(gone)} of {kind} no longer stand: take them out of trace-baseline.json")
    families = {}
    for i in known:
        families.setdefault(re.sub(r"\d+$", "", i) if not i.startswith("SW") else "SW T", []).append(i)
    passed = {i for (i, _), s in seen.items() if "PASS" in s}
    print(f"{'family':<12}{'defined':>8}{'in a record':>12}{'PASS':>6}")
    for fam in sorted(families):
        group = families[fam]
        print(f"{fam:<12}{len(group):>8}{len(set(group) & named):>12}{len(set(group) & passed):>6}")
    print(f"{'all':<12}{len(known):>8}{len(known & named):>12}{len(known & passed):>6}")
    print(f"PASS rows recorded on a subject: {len(on_subject)}; PASS rows naming no record: {len(unreferenced)}; "
          f"evidence files without the header: {len(plain)} (each list only shrinks)")
    if matrix_out:
        Path(matrix_out).write_text(make_matrix(root, known, seen))
    elif (root / "integration/matrix.md").exists() and \
            (root / "integration/matrix.md").read_text() != make_matrix(root, known, seen):
        problems.append("integration/matrix.md is not what the ledgers and m6-subset.md give: "
                        "run trace.py ROOT DOCS HMI --matrix integration/matrix.md and commit it")
    if "--write-baseline" in argv:  # only to begin the lists; afterwards they are only shortened by hand
        baseline_file.write_text(json.dumps({"recorded_on_a_subject": sorted(on_subject),
                                             "pass_without_a_named_record": sorted(unreferenced),
                                             "unheadered_evidence": sorted(plain)}, indent=1) + "\n")
        print(f"wrote {baseline_file.relative_to(root)}")
        return 0
    for p in problems:
        print("PROBLEM " + p)
    print(f"trace: {len(problems)} problems")
    return 1 if problems else 0


def make_matrix(root, known, seen):
    subset_file = root / "integration/m6-subset.md"
    ids = re.findall(r"^\| ((?:SW T\d|[A-Z0-9-]+-(?:T|IT)\d{2})) \|", subset_file.read_text(), re.M) if subset_file.exists() \
        else sorted(known)
    tiers = ["V1", "V2i", "V3", "V5", "V7", "?"]  # "?": the ledger's column does not say the tier
    lines = ["# The acceptance matrix (generated by integration/trace.py --matrix; do not edit)", "",
             "| Id | " + " | ".join(tiers) + " |", "|---|" + "---|" * len(tiers)]
    for i in ids:
        row = [" ".join(f"{s} ({w.split(':')[0]})" for s, w in seen.get((i, t), {}).items()) or "NOT_RUN" for t in tiers]
        lines.append(f"| {i} | " + " | ".join(row) + " |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
