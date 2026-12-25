#!/usr/bin/env python3
"""The nightly runs, collected by hand (IVX-VAL-002 R3): for each scheduled workflow, its last scheduled runs as GitHub
has them, and whether a night was missed. No workflow writes to main; a person runs this and commits the page.

    nightly.py [--out integration/nightly.md] [--runs FILE.json]

--runs reads {"repo|workflow": [run, ...]} instead of asking gh (the test does so); a run is gh's JSON
(createdAt, conclusion, databaseId)."""
import argparse, datetime as dt, json, subprocess, sys

# (repository, workflow's name as GitHub shows it, hours between two scheduled runs, the day its schedule came in)
NIGHTLIES = [
    ("ivx-dev/ivx", "IVX remote (PLT-COM-T01, T02, T04, T05, T07)", 24, "2026-12-25"),
    ("ivx-dev/ivx", "IVX image-preflight", 24 * 7, "2026-12-20"),
    ("ivx-dev/ivx-hmi", "IVX host", 24, "2026-12-25"),
    ("ivx-dev/ivx-hmi", "IVX L8 fuzz (outside the pinned toolchain)", 24, "2026-12-22"),
]
SLACK_H = 6  # GitHub starts a scheduled run late at times; later than this is a missed night


def asked(repo, workflow):
    out = subprocess.run(["gh", "run", "list", "-R", repo, "--event", "schedule", "--workflow", workflow, "--limit", "7",
                          "--json", "createdAt,conclusion,databaseId"], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def when(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def judge(runs, every_h, since, now):
    """One line's verdict: 'ok', 'missed', 'failed' or 'not yet' (its first night has not come)."""
    runs = sorted(runs, key=lambda r: r["createdAt"], reverse=True)
    began = dt.datetime.fromisoformat(since).replace(tzinfo=dt.timezone.utc)
    due = dt.timedelta(hours=every_h + SLACK_H)
    if not runs:
        return "not yet" if now - began < due else "missed"
    last = runs[0]
    if now - when(last["createdAt"]) > due:
        return "missed"
    if last.get("conclusion") not in ("success", None, ""):
        return "failed"
    return "ok"


def page(table, now):
    rows = ["# The nightly runs", "",
            f"Collected by hand with `integration/nightly.py` at {now:%Y-%m-%d %H:%M} UTC. A night is missed when the last scheduled run",
            f"is older than its interval and {SLACK_H} hours; 'not yet' is a schedule whose first night has not come.", "",
            "| Repository | Workflow | Every | Verdict | Last scheduled runs (UTC, result, run) |", "|---|---|---|---|---|"]
    for (repo, wf, every_h, _), runs, verdict in table:
        last = "; ".join(f"{r['createdAt'][:16].replace('T', ' ')} {r.get('conclusion') or 'running'} {r['databaseId']}"
                         for r in sorted(runs, key=lambda r: r["createdAt"], reverse=True)[:3]) or "none"
        every = "a week" if every_h == 168 else f"{every_h} h"
        rows.append(f"| {repo} | {wf} | {every} | **{verdict}** | {last} |")
    return "\n".join(rows) + "\n"


def main(argv=None, now=None):
    a = argparse.ArgumentParser()
    a.add_argument("--out")
    a.add_argument("--runs")
    o = a.parse_args(argv)
    now = now or dt.datetime.now(dt.timezone.utc)
    given = json.load(open(o.runs)) if o.runs else None
    table = []
    for n in NIGHTLIES:
        runs = given.get(f"{n[0]}|{n[1]}", []) if given is not None else asked(n[0], n[1])
        table.append((n, runs, judge(runs, n[2], n[3], now)))
    text = page(table, now)
    if o.out:
        open(o.out, "w").write(text)
    else:
        sys.stdout.write(text)
    bad = [f"{n[0]} {n[1]}: {v}" for n, _, v in table if v in ("missed", "failed")]
    for b in bad:
        print("NIGHTLY", b, file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
