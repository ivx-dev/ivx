"""A checked absence: what a BLOCKED case looked for on the target, and found or not."""


def look(ctx, binaries=(), unit_patterns=(), paths=()):
    """{"found": [...], "looked_for": [...]}: binaries on PATH or in /usr/bin and /usr/libexec, unit files matching,
    and paths."""
    found, looked = [], []
    for b in binaries:
        looked.append(f"binary {b}")
        rc, out, _ = ctx.target.ssh(ctx.rec, f"command -v {b} || ls /usr/libexec/{b} /usr/libexec/*/{b} 2>/dev/null")
        if out.strip():
            found.append(out.strip().splitlines()[0])
    for p in unit_patterns:
        looked.append(f"unit {p}")
        rc, out, _ = ctx.target.ssh(ctx.rec, f"systemctl list-unit-files --no-legend --no-pager '{p}'")
        found += [line.split()[0] for line in out.splitlines() if line.strip()]
    for p in paths:
        looked.append(f"path {p}")
        rc, out, _ = ctx.target.ssh(ctx.rec, f"ls -d {p} 2>/dev/null")
        found += out.split()
    return {"found": found, "looked_for": looked}
