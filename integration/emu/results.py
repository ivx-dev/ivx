"""One case's result over its boots. A PASS is every required boot passing; any failing boot is a FAIL with the
counts; BLOCKED only when every boot was blocked; a case that could not run on some boot is NOT_RUN, never PASS."""
from collections import Counter

from cases import BLOCKED, FAIL, NOT_RUN, PASS


def aggregate(per_boot, required):
    """per_boot: [(status, reason)] in boot order. Returns (status, reason, counts)."""
    counts = Counter(s for s, _ in per_boot)
    n = len(per_boot)
    tally = ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
    first = {}
    for i, (s, r) in enumerate(per_boot, 1):
        first.setdefault(s, f"boot {i}: {r}")
    if counts[FAIL]:
        return FAIL, f"{counts[FAIL]} of {n} boots failed ({tally}); first: {first[FAIL]}", dict(counts)
    if counts[PASS] and counts[BLOCKED]:
        return FAIL, f"inconsistent: passed on some boots, blocked on others ({tally})", dict(counts)
    if counts[NOT_RUN]:
        return NOT_RUN, f"{counts[NOT_RUN]} of {n} boots could not run it ({tally}); first: {first[NOT_RUN]}", \
            dict(counts)
    if counts[BLOCKED] == n and n:
        return BLOCKED, per_boot[0][1], dict(counts)
    if counts[PASS] == n and n >= required:
        return PASS, f"{n} of {n} boots", dict(counts)
    return NOT_RUN, f"only {n} of {required} boots ran ({tally})", dict(counts)


def exit_code(statuses):
    """0 when every case passed or is blocked (its reason checked on the target); 1 otherwise."""
    return 0 if statuses and all(s in (PASS, BLOCKED) for s in statuses) else 1
