"""Unit states read from the target, by family: the names are what the target has (AGL runs WirePlumber as
wireplumber@<profile>.service instances on the emulator image), and "not found" is told apart from "inactive"."""
import fnmatch


def read(ctx, patterns):
    """{unit: (load, active, sub)} for every unit the target knows matching the patterns, loaded or not, plus the
    unit files (enabled state) by name."""
    pats = " ".join(f"'{p}'" for p in patterns)
    rc, out, _ = ctx.target.ssh(ctx.rec, f"systemctl list-units --all --plain --no-legend --no-pager {pats}")
    units = {}
    for line in out.splitlines():
        f = line.split(None, 4)
        if len(f) >= 4 and "." in f[0]:
            units[f[0]] = (f[1], f[2], f[3])
    rc, out, _ = ctx.target.ssh(ctx.rec, f"systemctl list-unit-files --no-legend --no-pager {pats}")
    files = {}
    for line in out.splitlines():
        f = line.split()
        if len(f) >= 2:
            files[f[0]] = f[1]
    return units, files


def family(units, files, pattern):
    """The units of one family the target means to run: loaded instances and unit files, less a template's own file
    (wireplumber@.service) and less a masked unit (switched off on purpose: the emulator image masks
    wireplumber.service and runs wireplumber@<profile>.service instances)."""
    names = set(n for n in units if fnmatch.fnmatch(n, pattern)) | \
        set(n for n in files if fnmatch.fnmatch(n, pattern) and "@." not in n)
    return sorted(n for n in names if files.get(n) != "masked" and units.get(n, ("",))[0] != "masked")
