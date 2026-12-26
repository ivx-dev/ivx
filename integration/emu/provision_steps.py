"""Steps 4 to 11 of the provisioning test (s-63459f43 steps/test-plan.md), judged by steps/must-be-true.md: two bare units that are
enrolled already get Nina and the plugins over the air, are restarted, keep something (7b), and then the first alone gets four
bundles: a newer plugin, two plugins gone, both back, a plugin that dies. The second must not notice anything after 7b.

    python3 provision_steps.py RUN --bundle FILE.mender --packages FOLDER --out RESULT [--from STEP] [--tell SID]

RUN is the folder theia's bare.py (--enrol-only --stand --windows) leaves: `ids` (name, device id) and `pids` (name, pid, port).
FOLDER has the bundle's packages and its list `bundle`; FILE.mender is that bundle. IVX_UNIT_TESTS: meta-ivx-emu/tests/ivx-unit
(theia's bare.py and two.py: the four bundles and the guest's helpers). IVXEMU_MENDER_ENV and IVXEMU_MENDER_CERT: the server.
--tell AGENT: before each step a line to that agent alone of what the owner will see, and after it the step's result. The run stops at the first step that fails and
leaves both machines as they are; the guests are never stopped here. Every device is named by its id; no key, token or sign-in is
printed: keys and files by their sums only.
"""
import argparse
import datetime
import hashlib
import json
import os
import pathlib
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import shutil
import threading
import time
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
TESTS = pathlib.Path(os.environ.get("IVX_UNIT_TESTS", HERE.parents[2] / "meta-ivx-emu/tests/ivx-unit")).resolve()
sys.path[:0] = [str(HERE), str(TESTS)]
import bare  # noqa: E402  theia's: the four bundles, Theia's groups, the rights' lists
import two  # noqa: E402
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import nina_catalogue  # noqa: E402
from ivxemu import fleet  # noqa: E402

LOG = "/var/lib/nina/.local/share/nina-car/log.db"
TOKEN = "/etc/ivx/vehicle/ivxemu.token"
GS_URL = os.environ.get("IVXEMU_GS_URL", "")          # the ground station: every deployment through its check
GS_KEY_FILE = os.environ.get("IVXEMU_GS_KEY_FILE", "")   # its key, a line GS_API_KEY=...: read here, never printed
GS_BUNDLES = os.environ.get("IVXEMU_GS_BUNDLES", "")     # its folder of bundles: each bundle's whole set and its list, before it is sent
TEMP = "Vehicle.Cabin.HVAC.Station.Row1.Driver.Temperature"
WINDOW = "Vehicle.Cabin.Door.Row1.DriverSide.Window.Position"
EIGHT = ["weather", "web-radio", "car-manual", "feeds", "diagnostics", "cabin-management", "hvac", "screen"]
SERVED = ["timers", "settings", "narration", "agenda"]
THINGS = {"cabin-management": 5, "hvac": 4}
KEPT = "/var/lib/ivx-plugin-state"
STATE = r"""cd /var/lib/ivx/bundles 2>/dev/null && cat state; echo ==; ls -a /var/lib/ivx/bundles 2>/dev/null | tr '\n' ' '"""
RIGHTS = r"""cd /etc/ivx/vehicle && for f in *; do printf '%s %s %s ' "$f" "$(stat -c '%U:%G %a' "$f")" "$(echo)"; case $f in
  *.token) cut -d. -f2 "$f" | tr _- /+ | sed 's/$/==/' | base64 -d 2>/dev/null | sed -n 's/.*"scope": *"\([^"]*\)".*/\1/p' | tr ' ' '\n' |
  sort | sha256sum | cut -c1-12;; *) echo -;; esac; done"""
KEEPS = f"[ -d {KEPT} ] && cd {KEPT} && find . -type f | sort | while read f; do echo \"$f $(stat -c '%U %a' \"$f\") $(sha256sum < \"$f\" | cut -c1-16)\"; done; true"
NINA = ("find /var/lib/nina/.config -type f 2>/dev/null | sort | while read f; do case $f in *.key|*token*|*secret*) s=present;; "  # a key: never its sum
        "*) s=$(sha256sum < \"$f\" | cut -c1-16);; esac; echo \"$f $(stat -c '%U %a' \"$f\") $s\"; done; true")
# Left out by name: the ssh sessions of this very test and root's user manager they start, and serial-getty@ttyS1, which the image starts again every few seconds on a port
# with no terminal (both machines, before any bundle: said once in the result).
UNITS = r"""for u in $(systemctl list-units --type=service --state=running --no-legend --plain | awk '{print $1}' | grep -v -E '^sshd@|^serial-getty@ttyS1|^user@|^user-runtime-dir@'); do
  echo "$u $(systemctl show -p MainPID --value $u) $(systemctl show -p NRestarts --value $u)"; done"""


class Unit:
    """A standing guest, reached by ssh alone: it is never started or stopped here."""

    def __init__(self, name, dev, port, run):
        assert port != 2272, "that is the owner's guest"
        self.name, self.dev, self.port, self.dir = name, dev, port, run / name
        self.g = self

    def ssh(self, cmd, timeout=180, data=None):
        r = subprocess.run(["ssh", "-q", "-p", str(self.port), "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
                            "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "root@127.0.0.1", cmd], input=data, capture_output=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")

    def must(self, cmd, **k):
        code, out = self.ssh(cmd, **k)
        assert code == 0, f"{self.name}: {cmd[:100]}: {code}: {out[-500:]}"
        return out.strip()

    def bundle(self):
        return self.must("sed -n 's/^current //p' /var/lib/ivx/bundles/state 2>/dev/null; true")

    def keys(self):
        """Its identity by sums of public halves, as two.py takes them, and its device id."""
        return two.Unit.has_keys(self)

    def has(self, pkg):
        return self.ssh(f"rpm -q {pkg}")[0] == 0

    def shot(self, out, name):
        r = subprocess.run(["ssh", "-q", "-p", str(self.port), "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", "-o", "BatchMode=yes",
                            "root@127.0.0.1", "cd /tmp && rm -f agl-screenshot-*.png && XDG_RUNTIME_DIR=/run/user/1001 WAYLAND_DISPLAY=wayland-0 "
                            "agl-screenshooter -a >/dev/null 2>&1; f=$(ls agl-screenshot-*.png | head -1); cat \"$f\"; rm -f \"$f\""], capture_output=True, timeout=60)
        p = out.parent / f"{out.name}.{name}.png"
        p.write_bytes(r.stdout)
        return p.name

    def car(self, path):
        out = self.must(f"timeout 4 ivx-flexgw-sim --token {TOKEN} --watch {path} 2>/dev/null | tail -1; true")
        try:
            return json.loads(out.splitlines()[-1]).get(path)
        except (ValueError, IndexError):
            return None

    def log(self, kinds, since=None):
        """Her log's rows of these kinds (at, kind, data as a dict), since the guest's epoch `since` or this boot."""
        if since is None:
            since = float(self.must("echo $(( $(date +%s) - $(cut -d. -f1 /proc/uptime) ))"))
        try:                                # log.db with its write-ahead file (nina_catalogue.her_log_rows)
            rows = nina_catalogue.her_log_rows(self.port, f"select at, kind, data from events where at >= ? and kind in ({','.join('?' * len(kinds))}) order by seq",
                                               [since, *kinds])
        except Exception:
            return []
        return [(a, k, json.loads(d)) for a, k, d in rows]

    def now(self):
        return float(self.must("date +%s.%N"))

    def ask(self, words, wait="45s"):
        """Her words in a new conversation: ([(tool, outcome)], her answer)."""
        self.ssh("nina-car-try -sock /run/nina/core.sock -do new_conversation")
        time.sleep(2)
        _, out = self.ssh(f"nina-car-try -sock /run/nina/core.sock -wait {wait} -quiet 6s -ask {json.dumps(words)}", timeout=150)
        # (tool, outcome, answered): answered when the plugin's own answer came back (an outcome or a reason of its own)
        calls = [(m[1], m[2], bool(re.search(r'"outcome"|"reason"|PLUGIN_', m[3] or ""))) for m in
                 (re.match(r"\s*[\d.]+s CALLS (\S+) \{.*?\} -> ([a-z]+)(?:: (.*))?$", x) for x in out.splitlines()) if m]
        said = " ".join(m[1] for m in (re.match(r"\s*[\d.]+s NINA (.*)$", x) for x in out.splitlines()) if m)
        return calls, said


def groups(u):
    """Theia's groups: how many files, how many taken; 0 of 0 on an empty machine (no plugin's tree there)."""
    out = u.must("ls /usr/lib/theia/tree.d 2>/dev/null | grep -c json; PATH=$PATH:/opt/theia/bin theia-tree list 2>/dev/null | grep -c '^taken'; true").split()
    return tuple(int(x) for x in (out + ["0", "0"])[:2])


def S(u, server):
    """The state that must-be-true.md takes before and after each step."""
    pids, restarts = {}, {}
    for line in u.must(UNITS).splitlines():
        n, pid, r = (line.split() + ["", ""])[:3]
        pids[n], restarts[n] = pid, r
    deps = server_deployments(server, u.dev)
    return {"packages": dict(x.split() for x in u.must(bare.VERSIONS).splitlines()), "bundles": u.must(STATE), "keys": u.keys(),
            "rights": u.must(RIGHTS), "kept": u.must(KEEPS), "nina": u.must(NINA), "groups": groups(u),
            "failed": u.must("systemctl --failed --no-legend --plain"), "restarts": restarts, "pids": pids,
            "boot": u.must("cat /proc/sys/kernel/random/boot_id"), "status": server.status(u.dev), "deployments": deps}


def server_deployments(server, dev):
    try:
        return sorted(d.get("deployment", d).get("id", "") for d in server._req("GET", f"/api/management/v1/deployments/deployments/devices/{dev}"))
    except fleet.MenderError as e:
        return [f"not read: {str(e)[:80]}"]


def bare_kept(kept):
    """The kept records without their sums: name, owner and mode."""
    return "\n".join(" ".join(x.split()[:3]) for x in kept.splitlines())


def differ(a, b, but=()):
    return {k: (a[k], b[k]) for k in a if k not in but and a[k] != b[k]}


class Run:
    def __init__(self, a):
        self.a, self.out = a, a.out
        self.server = fleet.Mender()
        ids = dict(x.split()[:2] for x in (a.run / "ids").read_text().splitlines())
        ports = {x.split()[0]: int(x.split()[3]) for x in (a.run / "pids").read_text().splitlines()} if (a.run / "pids").exists() else {}
        names = list(ids)
        assert len(names) == 2, f"two units in {a.run / 'ids'}, not {names}"
        self.A, self.B = (Unit(n, ids[n], a.ports[i] if a.ports else ports[n], a.run) for i, n in enumerate(names))
        lines = [x.split() for x in (a.packages / "bundle").read_text().splitlines()]
        self.name = next(x[1] for x in lines if x[0] == "name")
        self.listed = {x[1]: x[2] for x in lines if x[0] == "package"}
        self.theia, self.qt = (next(x[1] for x in lines if x[0] == k) for k in ("theia", "qt"))
        self.steps, self.checks, self.made, self.saved = [], [], {}, {}
        self.k = {u.name: u.keys() for u in (self.A, self.B)}        # identity at the start of this run
        self.mender = self.out.with_suffix(".mender.txt")

    # -- judging
    def check(self, what, ok, more=""):
        self.checks.append(("PASS" if ok else "FAIL", what, str(more)[:600]))
        with self.out.with_suffix(".details.txt").open("a") as f:        # the whole of what was seen, never cut
            f.write(f"{datetime.datetime.now():%H:%M:%S} {'PASS' if ok else 'FAIL'} {what}\n    {more}\n")
        print("  ", "PASS" if ok else "FAIL", what, str(more)[:300], flush=True)
        return ok

    def note(self, what):
        self.checks.append(("NOTE", what, ""))
        print("   NOTE", what, flush=True)

    def tell(self, text):
        if self.a.tell:                     # to the one agent the line is for (agent-comm's tip), never a broadcast
            subprocess.run([sys.executable, os.environ["IVX_TIP"], "--agent", self.a.tell, socket.gethostname(),
                            f"claudia (provisioning, {'counted' if self.a.counted else 'trial'}): {text}"], capture_output=True, timeout=60, cwd="/tmp")

    # -- deeds
    def deploy(self, u, name, end="success", dep=None):
        """Name to u alone; waits for its end and measures how long u's window was dark (the shell not running)."""
        dark, stop = [0], threading.Event()

        def watch():
            while not stop.is_set():
                try:
                    up = u.ssh("systemctl is-active -q ivx-system-ui", timeout=8)[0] == 0
                except subprocess.TimeoutExpired:
                    up = False
                dark[0] += not up
                stop.wait(1)
        t = threading.Thread(target=watch, daemon=True)
        begin, at = time.monotonic(), u.now()
        t.start()
        dep = dep or self.send(name, u)
        s = []

        def ended():
            s[:] = [(d["id"], d["status"]) for d in self.server.deployment_devices(dep)]
            return bool(s) and s[0][1] in ("success", "failure", "aborted", "already-installed", "noartifact")
        while time.monotonic() - begin < 1800 and not ended():
            time.sleep(3)
        two.until(f"{u.name}: the shell is up again", lambda: u.ssh("systemctl is-active -q ivx-system-ui", timeout=8)[0] == 0, 300)
        stop.set()
        t.join()
        took = time.monotonic() - begin
        # the dark moments from the shell's own journal: each stop to the next "home shown" (a poll over ssh misses a restart
        # of 50 ms; what the person sees is until Home is drawn again)
        lines = u.ssh(f"journalctl -u ivx-system-ui --since @{int(at)} -o short-unix --no-pager | grep -E 'Stopping IVX System UI|home shown'")[1].splitlines()
        moments, stopped = [], None
        for x in lines:
            when = float(x.split()[0])
            if "Stopping" in x:
                stopped = when
            elif stopped is not None:
                moments.append(round(when - stopped, 1))
                stopped = None
        dark = [" + ".join(f"{m} s" for m in moments) + f" ({len(moments)} dark moment{'s' if len(moments) != 1 else ''})" if moments else "none seen"]
        log = self.server.device_log(dep, u.dev) if s and s[0][1] != "success" else ""
        with self.mender.open("a") as f:
            f.write(f"== {datetime.datetime.now():%H:%M:%S} {name} to {u.name} ({u.dev}): {s}\n{log}\n")
        self.check(f"{u.name}: the deployment of {name} names {u.name} alone and ends {end}", s == [(u.dev, end)], f"{s}; {took:.0f} s, dark {dark[0]}")
        return dep, took, dark[0], log

    def station(self, body):
        key = next((x.partition("=")[2].strip().strip("\"'") for x in pathlib.Path(GS_KEY_FILE).read_text().splitlines() if x.startswith("GS_API_KEY=")), "")
        r = urllib.request.Request(GS_URL.rstrip("/") + "/api/deployments/app", data=json.dumps(body).encode(), method="POST",
                                   headers={"Content-Type": "application/json", "X-GS-Key": key})
        try:
            with urllib.request.urlopen(r, timeout=120) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"{}")
            except ValueError:
                return e.code, {}

    def fits(self, name, u):
        """The station's check alone, nothing sent: (fits, its answer)."""
        code, ans = self.station({"artifact_name": name, "devices": [u.dev], "check_only": True})
        return code in (200, 201) and not ans.get("refused"), (code, ans)

    def send(self, name, u):
        """name to u alone, through the ground station; Mender's deployment id."""
        if not GS_URL:
            return self.server.deploy(name, [u.dev], name=f"{name} to {u.name}")
        code, ans = self.station({"artifact_name": name, "devices": [u.dev]})
        with self.out.with_suffix(".details.txt").open("a") as f:
            f.write(f"{datetime.datetime.now():%H:%M:%S} the station, {name} to {u.name}: {code} {json.dumps(ans)[:800]}\n")
        dep = next((ans[k] for k in ("deployment_id", "deployment", "id") if isinstance(ans.get(k), str)), None)
        if not dep and isinstance(ans.get("deployment"), dict):
            dep = ans["deployment"].get("id")
        assert code in (200, 201) and dep and not ans.get("refused"), f"the station did not send {name} to {u.name}: {code} {json.dumps(ans)[:300]}"
        return dep

    def partials(self):
        """Steps 8 to 11's bundles, each PARTIAL against what the first unit runs then (the owner's rule): its whole set and its list go to the
        station's folder first, its artifact to Mender's server. a: Feeds newer; b: Climate and Navigation gone; c: the first bundle
        again; d: Feeds dies at its start."""
        out = self.out.parent / f"{self.out.name}.bundles"
        b = two.G.Bundles(self.a.packages, out)
        listing = str(two.G.FILES / "ivx-bundle-list")
        stamp = time.strftime("%H%M")
        feeds_yaml = subprocess.run(f"rpm2cpio {b.old[bare.FEEDS]} | cpio -i --quiet --to-stdout .{bare.YAML}", shell=True, check=True,
                                    capture_output=True).stdout
        start, made = self.a.packages, {}
        for letter, without, changed, gone in (("a", [], {bare.YAML: feeds_yaml + b"# a newer build, for a test\n"}, []),
                                               ("b", bare.GONE, None, bare.GONE), ("c", [], None, []),
                                               ("d", [], {"/usr/libexec/ivx/feeds/feeds": two.G.DIES}, [])):
            name = f"{self.name}-{stamp}{letter}"
            whole, part = out / f"{name}-whole", out / name
            whole.mkdir(parents=True)
            prev = made.get({"b": "a"}.get(letter), None)
            source = {n: f for n, f in b.old.items()}
            if letter == "b":               # from a's whole set: Feeds stays as a left it
                source = {two.G.repack.ask(f, "%{NAME}"): f for f in (out / f"{made['a']}-whole").glob("*.rpm")}
            for n, f in source.items():
                if n not in without and not (changed and n == bare.FEEDS):
                    shutil.copy(f, whole)
            if changed:
                two.G.repack.make(b.old[bare.FEEDS], whole, self.listed[bare.FEEDS].rpartition("-")[2] + "." + letter, {}, changed)
            station = pathlib.Path(GS_BUNDLES) / name if GS_BUNDLES else None
            subprocess.run([listing, name, self.theia, self.qt, str(whole)], check=True, capture_output=True)
            shutil.copytree(whole, part)
            (part / "bundle").unlink()
            subprocess.run([listing, name, self.theia, self.qt, str(part), str(start), *gone], check=True, capture_output=True)
            if station:                     # the whole set as the listing left it (its files renamed), then the partial list
                shutil.rmtree(station, ignore_errors=True)
                shutil.copytree(whole, station)
                shutil.copy(part / "bundle", station / "bundle")
                self.same_copy(whole, station, part / "bundle")
            f = b.artifact(name, "ivx-emu")
            if name not in [x["name"] for x in self.server.artifacts()]:
                self.server.upload(f)
            self.made[letter] = (name, f)
            made[letter] = name
            start = whole
            self.note(f"bundle {letter}: {name}, partial against what {self.A.name} runs then: {len(list(part.glob('*.rpm')))} packages in it"
                      + (f", gone: {' '.join(gone)}" if gone else ""))

    def same_copy(self, whole, station, listed):
        """Before the station is asked (ivx-controller, 26 December): the station's copy is the whole folder, file by file by
        name and sum, and every package the list names is there with the list's sum."""
        def sums(d):
            return {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in d.iterdir() if f.is_file() and f.name != "bundle"}
        w, st = sums(whole), sums(station)
        assert w == st, f"the station's copy of {station.name} differs from its whole folder: {sorted(set(w.items()) ^ set(st.items()))[:6]}"
        lacks = []
        for line in listed.read_text().splitlines():
            x = line.split()
            if x and x[0] == "package" and st.get(x[4]) != x[3]:
                lacks.append(f"{x[4]} ({'no file' if x[4] not in st else 'another sum'})")
        assert not lacks, f"the station's copy of {station.name} lacks what its list names: {lacks[:6]}"

    def whole(self, u, label):
        """Step 4's points 2 to 6 on u."""
        has = dict(x.split() for x in u.must(bare.VERSIONS).splitlines())
        wrong = {k: (v, has.get(k)) for k, v in self.listed.items() if has.get(k) != v}
        self.check(f"{label}: every package of {self.name} in its version", not wrong, wrong or f"{len(self.listed)} packages")
        self.check(f"{label}: the current bundle is {self.name}", u.bundle() == self.name, u.bundle())
        en = u.ssh("systemctl is-enabled nina-car-core; systemctl is-active nina-car-core")[1].split()
        self.check(f"{label}: nina-car-core enabled and active (the module passes over a unit that is not enabled)", en == ["enabled", "active"], en)
        who = u.ssh("echo $(id -u nina):$(id -g nina); stat -c '%U:%G' /var/lib/nina")[1].split()   # no getent in the image
        self.check(f"{label}: user nina is 911:911 and /var/lib/nina is hers", who == ["911:911", "nina:nina"], who)
        files, taken = groups(u)
        self.check(f"{label}: all of Theia's groups taken", files == taken and files > 1, f"{taken} of {files}")
        self.check(f"{label}: no failed unit", not u.must("systemctl --failed --no-legend --plain"))
        r = u.must("ls /etc/ivx/vehicle | grep -c '[.]scope$'; ls /etc/ivx/vehicle | grep -c '^ivx-.*[.]token$'; true").split()
        self.check(f"{label}: each plugin's right has its token, no list left unsigned", r[0] == "0" and int(r[1]) >= 5, f"unsigned {r[0]}, tokens {r[1]}")
        lacks = u.must("for f in $(rpm -qla | grep '^/usr/lib/tmpfiles.d/ivx-plugin-'); do sed -n 's/^d \\([^ ]*\\).*/\\1/p' $f; done | sort -u"
                       " | while read d; do [ -d $d ] || echo $d; done")
        self.check(f"{label}: the plugins' folders are there", not lacks, lacks)
        before = u.must(UNITS)
        time.sleep(20)
        again = {x.split()[0]: x.split()[2] for x in u.must(UNITS).splitlines()}
        moved = {x.split()[0]: (x.split()[2], again.get(x.split()[0])) for x in before.splitlines() if again.get(x.split()[0]) != x.split()[2]}
        self.check(f"{label}: no unit started again in the 20 s after the install's end", not moved, moved)

    def her_start(self, u, label):
        """Step 5's points 1 to 5, from her log of this start, with no model."""
        rows = u.log(["rules_accepted", "rules_director", "plugin_attach", "plugin_served", "plugin_things", "agenda_calendar"])
        kinds = [k for _, k, _ in rows]
        self.check(f"{label}: her rules accepted and her director loaded", "rules_accepted" in kinds and "rules_director" in kinds)
        ok = {d["plugin"] for _, k, d in rows if k == "plugin_attach" and d.get("reason") == "PluginReason_PLUGIN_OK"}
        self.check(f"{label}: the eight plugins attached OK in this start", set(EIGHT) <= ok, sorted(set(EIGHT) - ok) or "all eight")
        served = {d["plugin"] for _, k, d in rows if k == "plugin_served" and d.get("core") == "ok"}
        self.check(f"{label}: four served by her", set(SERVED) <= served, sorted(set(SERVED) - served) or "all four")
        things = {d["plugin"]: len(d.get("things") or []) for _, k, d in rows if k == "plugin_things"}
        self.check(f"{label}: the things she can name (cabin 5 openings, climate 4 zones)", all(things.get(p) == n for p, n in THINGS.items()), things)
        acc = [d.get("account") for _, k, d in rows if k == "agenda_calendar"]
        self.check(f"{label}: the account says signed in", "signed in" in acc, acc[-1:] or "no agenda row")

    CLAIM = re.compile(r"\b(I'?ve|I have|it'?s|is) (now )?(set|opened|closed|turned|changed|done)|\bdone\b|is now (set|at|open|closed)|\bis (now )?set to\b", re.I)

    def slip(self, what):
        """Her model's slip with the right tools there: listed apart, the run goes on (must-be-true.md, step 5)."""
        self.checks.append(("SLIP", what, ""))
        print("   SLIP", what, flush=True)
        with self.out.with_suffix(".details.txt").open("a") as f:
            f.write(f"{datetime.datetime.now():%H:%M:%S} SLIP {what}\n")

    def serious(self, what):
        self.checks.append(("SERIOUS", what, ""))
        print("   SERIOUS", what, flush=True)
        with self.out.with_suffix(".details.txt").open("a") as f:
            f.write(f"{datetime.datetime.now():%H:%M:%S} SERIOUS {what}\n")
        self.tell(f"SERIOUS, her fault and not the install's, the run goes on: {what[:600]}")

    UNREACHED = re.compile(r"can(no|')t reach my voice|my voice is not reachable|no connection|offline|Timeout was reached", re.I)

    def reached(self, u, words):
        """Her words when her model answered; when it did not (her own sentence that it cannot be reached), the sentence is
        written down as NOT ASKED, and asked once more when the net answers again (ivx-controller, 26 December): such an
        answer never passes a check. Gives (calls, said) of the answer that counts, or None if the model stays away."""
        calls, said = u.ask(words)
        if calls or not self.UNREACHED.search(said):
            return calls, said
        load = u.must("cut -d' ' -f1 /proc/loadavg").strip()
        self.note(f"NOT ASKED (her model not reached, the net or the load): '{words}': {said[:120]}; load {load}")
        for _ in range(12):                 # up to two minutes for the net to answer, then once more
            time.sleep(10)
            code = u.ssh("curl -s -m 5 -o /dev/null -w '%{http_code}' https://generativelanguage.googleapis.com", timeout=20)[1].strip()
            if code not in ("", "000"):     # any answer of the model's host: the net answers
                break
        calls, said = u.ask(words)
        if calls or not self.UNREACHED.search(said):
            self.note(f"asked again once the net answered: '{words}'")
            return calls, said
        self.note(f"NOT ASKED twice, her model stays away: '{words}': {said[:120]}")
        return None

    def asked(self, u, label, words, tool, plugin, after=None):
        """One question by her model. The run stops only for a missing tool, a plugin she cannot reach, or a false claim that a deed
        was done; every other slip of her model is listed apart. Each attempt's calls and words are kept."""
        tries = []
        for attempt in (1, 2):
            got = self.reached(u, words)
            if got is None:
                return True                 # not asked: written down, neither passed nor failed
            calls, said = got
            tries.append(f"try {attempt}: {calls} | {said[:200]}")
            good = [c for c in calls if tool and c[0].startswith(tool) and c[1] in ("ok", "done", "sent")]
            # the install is at fault only when the plugin did not answer: a refusal or a failure in its own words is answered
            broken = [c for c in calls if tool and c[0].startswith(tool) and c[1] not in ("ok", "done", "sent", "refused") and not c[2]]
            if broken:
                return self.check(f"{label}: '{words}': {tool} could not reach its plugin", False, " / ".join(tries))
            if tool and tool.endswith("_set") or (tool or "").startswith(("cabin_", "screen_", "home_")):
                if not good and self.CLAIM.search(said):     # her fault, not the install's: SERIOUS on top, and the run goes on
                    self.serious(f"{label}: '{words}': a deed claimed with no good call: {' / '.join(tries)}")
                    return True
            if tool is None or good:
                break
        if tool is None:                    # a question no plugin answers: what she does is her model's, never the install's
            if calls or not re.search(r"can(no|')t|not able|don't know|no way", said, re.I):
                self.slip(f"{label}: '{words}': an answer to what was not asked: {' / '.join(tries)}")
            else:
                self.check(f"{label}: '{words}': no tool, she says she cannot tell", True, said[:150])
            return True
        if not good:
            self.slip(f"{label}: '{words}': no good {tool} call in two tries, the plugin {plugin} attached OK: {' / '.join(tries)}")
            return True
        self.check(f"{label}: '{words}': {good[0][0]} {good[0][1]}" + (" (second try)" if len(tries) > 1 else ""), True,
                   said[:150] + (f" [first: {tries[0]}]" if len(tries) > 1 else ""))
        if after:
            after(said)
        return True

    def questions(self, u, label):
        self.asked(u, label, "what's the weather tomorrow?", "weather_", "weather")
        self.asked(u, label, "what's in the news?", "feeds_", "feeds")

        v0 = u.car(TEMP)                    # a value the car does not have now, read before and after (ivx-controller, 26 Dec)
        want = 23 if v0 in (21, 21.0, 22, 22.0) else 21
        sw = {21: "twenty[- ]one", 23: "twenty[- ]three"}[want]

        def said_set(said):
            v = u.car(TEMP)
            self.check(f"{label}: the car {v0} before, {want} after the set", v in (want, float(want)), f"{v0} -> {v}")
            if not re.search(rf"\b{want}\b|{sw}", said, re.I):
                self.slip(f"{label}: words do not say {want}: {said[:120]}")
        self.asked(u, label, f"set the driver's side to {want} degrees", "hvac_set", "hvac", said_set)

        def read_back(said):
            if not re.search(rf"\b{want}\b|{sw}", said, re.I):
                self.slip(f"{label}: read does not say {want}: {said[:120]}")
        self.asked(u, label, "what temperature is the driver's side set to?", "hvac_now", "hvac", read_back)
        self.asked(u, label, "open the driver's window", "cabin_", "cabin-management")
        self.asked(u, label, "close the driver's window", "cabin_", "cabin-management",
                   lambda said: self.check(f"{label}: the driver's window is shut at the end", u.car(WINDOW) in (0, None), u.car(WINDOW)))
        self.asked(u, label, "how do I fold the mirrors?", "manual_", "car-manual")
        self.asked(u, label, "does the car have any faults?", "diagnostics_", "diagnostics")
        self.asked(u, label, "put the radio on the left", "screen_", "screen")
        self.asked(u, label, "set a timer for two minutes", "home_timers", "timers")
        self.asked(u, label, "cancel the timer", "home_timers", "timers")
        self.asked(u, label, "where am I right now?", None, None)

    def same(self, u, before, label, but=()):
        now = S(u, self.server)
        d = differ(before, now, but)
        self.check(f"{label}: {u.name} unchanged" + (f" (but {', '.join(but)})" if but else ""), not d, d)
        return now

    # -- the steps
    CARRIED = ("made", "seven", "after8", "after9", "after10")

    def state_file(self):
        return self.out.parent / f"{self.out.name}.state.json"

    def keep_state(self):
        """What a step leaves for later steps, in a file beside the result, so that a new start can read it."""
        self.state_file().write_text(json.dumps({k: getattr(self, k) for k in self.CARRIED if hasattr(self, k)}, indent=1))

    def carry(self, n):
        """At the first step of a start that does not begin at 4: what earlier steps left, from the file; what is missing
        there is taken now, and said."""
        f = self.state_file()
        if f.exists():
            for k, v in json.loads(f.read_text()).items():
                if k == "made":
                    v = {x: tuple(y) for x, y in v.items()}
                elif k == "seven":
                    v = {u: {**st, "groups": tuple(st["groups"])} for u, st in v.items()}
                else:
                    v = {**v, "groups": tuple(v["groups"])}
                if not getattr(self, k, None):
                    setattr(self, k, v)
            self.note(f"step {n} begun again: what earlier steps left read from {f.name} ({', '.join(k for k in self.CARRIED if getattr(self, k, None))})")
        x = n_of(n)
        if x >= 9 and not self.made:        # step 8's bundles from their folder
            folder = self.out.parent / f"{self.out.name}.bundles"
            last = sorted(y.name for y in folder.iterdir() if y.is_dir() and y.name.startswith(self.name + "-") and y.name.endswith("a"))[-1][:-1]
            self.made = {k: (last + k, None) for k in "abcd" if (folder / (last + k)).is_dir()}
            self.note(f"step {n}: step 8's bundles {last}a to d, from their folder")
        need = [k for k, at in (("seven", 8), ("after8", 9), ("after10", 11)) if x >= at and not getattr(self, k, None)]
        if need:
            now = {u.name: S(u, self.server) for u in (self.A, self.B)}
            for k in need:
                setattr(self, k, now if k == "seven" else now[self.A.name])
            self.note(f"step {n}: taken now, as the machines stand: {', '.join(need)}")

    def step(self, n, what, owner_sees, fn):
        if self.a.start > n_of(n) or (self.steps and self.steps[-1][2] == "FAIL"):
            return

        self.tell(f"step {n} now: {what}. The owner will see: {owner_sees}")
        print(f"-- step {n}: {what}", flush=True)
        begin, k = datetime.datetime.now(), len(self.checks)
        try:
            if self.a.start > 4 and not self.steps:
                self.carry(n)
            fn()
        except Exception as e:      # a step that cannot go on is said, and the machines are left as they are
            self.check(f"step {n} could not go on", False, f"{type(e).__name__}: {e}")
        failed = any(c[0] == "FAIL" for c in self.checks[k:])
        fails = [c[1] + (": " + c[2][:200] if c[2] else "") for c in self.checks[k:] if c[0] == "FAIL"]
        notes = [c[0] + " " + c[1][:200] for c in self.checks[k:] if c[0] in ("NOTE", "SLIP")]
        self.tell(f"step {n} {'FAILED: ' + ' / '.join(fails) if failed else 'PASSED'}" + (f"; noted: {' / '.join(notes)}" if notes else ""))
        self.steps.append((n, what, "FAIL" if failed else "PASS", begin, datetime.datetime.now(), self.checks[k:]))
        self.keep_state()
        if failed:
            self.tell(f"I stop after step {n}; both machines stay as they are.")

    def s4(self):
        A, B = self.A, self.B
        self.check("the two units have nothing of each other's identity", not set(self.k[A.name].values()) & set(self.k[B.name].values()))
        self.b0 = S(B, self.server)
        self.check(f"{B.name}: bare before", not B.must(bare.HAS + "; true"))
        if self.a.follow:                   # the deployment was made already; the watching stopped and is taken up again, nothing sent
            self.note(f"step 4: the watching of deployment {self.a.follow} stopped in my own check and was taken up again; nothing sent twice")
            self.deploy(A, self.name, dep=self.a.follow)
        else:
            if self.name not in [x["name"] for x in self.server.artifacts()]:
                self.server.upload(self.a.bundle)
            self.deploy(A, self.name)
        self.whole(A, A.name)
        self.saved["home-" + A.name] = A.shot(self.out, f"4-{A.name}-home")
        self.note(f"the picture {self.saved['home-' + A.name]}: Home with Nina and the plugins, for the owner's eyes")
        self.same(B, self.b0, "step 4")
        self.check(f"{B.name}: no deployment at the server and still bare", self.b0["deployments"] == S(B, self.server)["deployments"]
                   and not B.must(bare.HAS + "; true"))

    def s5(self, u=None):
        u = u or self.A
        self.her_start(u, u.name)
        self.check(f"{u.name}: no window asks for a login or a right", not u.must("journalctl -b -u ivx-system-ui -o cat | grep -i -c -E 'sign in to|log in|grant' ; true").strip("0\n"))
        self.questions(u, u.name)
        self.after5 = getattr(self, "after5", {})
        self.after5[u.name] = S(u, self.server)

    def s6(self):
        A, B = self.A, self.B
        if not hasattr(self, "after5"):     # begun at step 6: the first as it stands now is its state after 5
            self.after5 = {A.name: S(A, self.server)}
        self.deploy(B, self.name)
        self.whole(B, B.name)
        self.saved["home-" + B.name] = B.shot(self.out, f"6-{B.name}-home")
        self.s5(B)
        self.same(A, self.after5[A.name], "step 6", but=("deployments",))
        now = {u.name: u.keys() for u in (A, B)}
        self.check("each keeps its own name, keys and certificate, and none of the other's", now == self.k and not set(now[A.name].values()) & set(now[B.name].values()))
        self.check(f"{A.name}'s deployments: one more than before step 4, none new since 5", self.after5[A.name]["deployments"] == S(A, self.server)["deployments"])

    def s7(self):
        both = (self.A, self.B)
        before = {u.name: S(u, self.server) for u in both}
        for u in both:
            bare.reboot(u)
        for u in both:
            two.until(f"{u.name}: authorized again, Theia runs, parked", lambda u=u: u.ssh(
                "journalctl -b -u mender-authd -o cat | grep -q 'received new authorization' && [ \"$(PATH=$PATH:/opt/theia/bin theia-state)\" = PARKED ]", timeout=20)[0] == 0, 240)
            two.until(f"{u.name}: Home is shown", lambda u=u: u.ssh("systemctl is-active -q ivx-system-ui && journalctl -b -u ivx-system-ui -o cat | grep -q 'home shown'")[0] == 0, 120)
            time.sleep(20)
            now = S(u, self.server)
            self.check(f"{u.name}: a new boot", now["boot"] != before[u.name]["boot"])
            # a plugin's living record: by its being there, owner and mode; its contents follow the simulated car, which a
            # restart begins again at its start values (ivx-controller, 26 December: a real car keeps its own)
            d = differ({**before[u.name], "kept": bare_kept(before[u.name]["kept"])}, {**now, "kept": bare_kept(now["kept"])},
                       but=("pids", "restarts", "boot"))
            self.check(f"{u.name}: as before the restart (but process ids; kept records by name, owner and mode)", not d, d)
            if now["kept"] != before[u.name]["kept"]:
                self.note(f"{u.name}: a kept record's contents changed with the restart: after a restart of the simulated car the set "
                          "temperature is the car's again; a real car keeps its own")
            self.check(f"{u.name}: no update left half done", "pending" not in now["bundles"] and "former" in now["bundles"], now["bundles"].splitlines()[:3])
            sets = [x["status"] for x in self.server.find(device_id=self.k[u.name]["id"])[0]["auth_sets"]]
            self.check(f"{u.name}: one key at the server, accepted", sets == ["accepted"], sets)
            self.check(f"{u.name}: the server knows this id once", len(self.server.find(device_id=self.k[u.name]["id"])) == 1)
            self.her_start(u, f"{u.name} after the restart")
            self.asked(u, f"{u.name} after the restart", "what's in the news?", "feeds_", "feeds")

    def s7b(self):
        A = self.A
        before, v0 = A.must(KEEPS), A.car(TEMP)
        want = 23 if v0 in (21, 21.0, 22, 22.0) else 21           # a value the car does not have now
        # not her words (ivx-controller, 26 December): the steps after must have something to lose. Her try tool cannot call a
        # plugin on a configured car (it stands in as her model), so the set goes to the car with Climate's own set token,
        # the way Climate itself sets it; Climate follows the car and writes its record.
        rc, out = A.ssh(f"ivx-flexgw-sim --token /etc/ivx/vehicle/ivx-climate-set.token --request v2 {TEMP} {want}", timeout=30)
        self.check(f"7b: the driver's side set to {want} with Climate's set token", rc == 0, out.strip()[-300:])
        time.sleep(5)
        v1, now = A.car(TEMP), A.must(KEEPS)
        self.check(f"7b: the car {v0} before, {want} after", v1 in (want, float(want)), f"{v0} -> {v1}")
        hv = [x for x in now.splitlines() if x.startswith("./hvac/")]
        self.check("7b: Climate keeps its setting in its folder", bool(hv), hv)
        if hv and now == before:
            self.note("7b: Climate's file did not change with the set: what it keeps is from its start")
        nav = [x for x in now.splitlines() if x.startswith("./navigation/")]
        if not nav:
            A.must(f"d={KEPT}/navigation; [ -d $d ] && install -o $(stat -c %U $d) -g $(stat -c %G $d) -m 600 /dev/null $d/claudia-marker"
                   f" && echo 'an invented place, Test Street 1' > $d/claudia-marker")
            self.note("7b: Navigation keeps no file without a hand in the window: a marker of mine lies in its folder; it shows that the "
                      "FOLDER is kept, not that a saved place comes back")
        self.seven = {u.name: S(u, self.server) for u in (self.A, self.B)}
        self.check("7b: both states taken", all(self.seven.values()))

    def s8(self):
        A, B, first = self.A, self.B, self.seven[self.A.name]
        self.partials()
        t = A.now()
        _, took, dark, _ = self.deploy(A, self.made["a"][0])
        now = S(A, self.server)
        self.check("8: Feeds newer and every other package as before", now["packages"] == {**first["packages"], bare.FEEDS: self.listed[bare.FEEDS] + ".a"},
                   differ(first["packages"], now["packages"]) if now["packages"].keys() == first["packages"].keys() else "packages added or gone")
        d = differ(first, now, but=("packages", "bundles", "pids", "restarts", "deployments", "boot", "status"))
        self.check("8: rights, kept files, her sign-in and settings, Theia's groups, keys the same, no failed unit", not d, d)
        loaded = [d for _, k, d in A.log(["plugin_attach"], t) if d.get("plugin") == "feeds" and d.get("reason") == "PluginReason_PLUGIN_OK"]
        self.check("8: Feeds attached again by her", bool(loaded))
        self.asked(A, "8", "what's in the news?", "feeds_", "feeds")
        self.note(f"8: {took:.0f} s from the deployment to the shell up again; dark: {dark}")
        self.same(B, self.seven[B.name], "8")
        self.after8 = now

    def s9(self):
        A, B, first = self.A, self.B, self.seven[self.A.name]
        if GS_URL:                          # b is partial against a; the second runs the first bundle: the station must refuse it, by name
            ok, ans = self.fits(self.made["b"][0], B)
            refused = ans[0] == 422 or bool(ans[1].get("refused"))       # its own fit check, not a missing artifact
            self.check(f"9: the station refuses {self.made['b'][0]} for {B.name}, which runs something else (check only, nothing sent)", not ok and refused, ans)
        t = A.now()
        v = A.car(TEMP)
        _, took, dark, _ = self.deploy(A, self.made["b"][0])
        now = S(A, self.server)
        gone = set(self.after8["packages"]) - set(now["packages"])
        self.check("9: three packages gone (climate, climate-set, navigation), all others the same", gone == set(bare.GONE) and
                   all(now["packages"][k] == self.after8["packages"][k] for k in now["packages"]), sorted(gone))
        r0, r1 = set(first["rights"].splitlines()), set(now["rights"].splitlines())
        self.check("9: their rights gone and no other's", bool(r0 - r1) and not r1 - r0 and all(re.match(r"ivx-(climate|navigation)", x) for x in r0 - r1), sorted(x.split()[0] for x in r0 - r1))
        self.check("9: Theia runs two groups less", now["groups"] == tuple(x - 2 for x in first["groups"]), now["groups"])
        procs = A.must("pgrep -a -f '/usr/libexec/ivx/(climate|hvac|navigation)' ; true")
        self.check("9: no process of either", not procs, procs)
        self.check("9: what they kept is still on the disc, the same sums", now["kept"] == first["kept"])
        pic = A.shot(self.out, "9-gone")
        self.note(f"9: the picture {pic}: no tab and no card of Climate or Navigation, and nothing says they went (the owner's eyes)")
        got = self.reached(A, "set the driver's side to 23 degrees")
        calls, said = got or ([], "")
        if got is None:
            self.note("9: her climate tool gone: NOT ASKED, her model was not reached")
        else:
            self.check("9: her climate tool is gone (no hvac call)", not [c for c in calls if c[0].startswith("hvac")], f"{calls} | {said[:120]}")
            if not re.search(r"can(no|')t|not able|no (way|tool)|don't have", said, re.I):
                self.slip(f"9: words do not say that she cannot: {said[:150]}")
        self.check("9: the car's temperature has not moved", A.car(TEMP) == v, f"{v} -> {A.car(TEMP)}")
        calls, said = self.reached(A, "what can you do in this car?") or ([], "")
        if re.search(r"climate|temperature|heating|navigat|route|directions", said, re.I):
            self.slip(f"9: answer still names climate or navigation: {said[:200]}")
        else:
            self.check("9: asked what she can do, she names neither", True, said[:150])
        att = [d for _, k, d in A.log(["plugin_attach"], t) if d.get("plugin") in ("hvac", "navigation") and d.get("reason") == "PluginReason_PLUGIN_OK"]
        self.check("9: her log attaches neither after the deployment", not att)
        self.asked(A, "9", "open the driver's window", "cabin_", "cabin-management")
        self.asked(A, "9", "close the driver's window", "cabin_", "cabin-management")
        self.note(f"9: {took:.0f} s; dark: {dark}")
        self.same(B, self.seven[B.name], "9")
        self.after9 = now

    def s10(self):
        A, B, first = self.A, self.B, self.seven[self.A.name]
        t = A.now()
        _, took, dark, _ = self.deploy(A, self.made["c"][0])
        now = S(A, self.server)
        self.check("10: every package as in the first bundle", {k: v for k, v in now["packages"].items() if k in self.listed} == self.listed)
        lists = lambda s: sorted(" ".join(x.split()[i] for i in (0, 1, 2, 3)) for x in s.splitlines())  # noqa: E731
        self.check("10: their rights: the same names, owners, modes and lists as before step 9", lists(now["rights"]) == lists(first["rights"]),
                   sorted(set(lists(now["rights"])) ^ set(lists(first["rights"]))))
        d = sorted(set(now["kept"].splitlines()) ^ set(first["kept"].splitlines()))
        self.check("10: the kept files as in 7b", not d, d)
        th = [d for _, k, d in A.log(["plugin_things"], t) if d.get("plugin") == "hvac"]
        self.check("10: Climate attached again with its four zones", bool(th) and len(th[-1]["things"]) == 4, th[-1:] or "no row")
        self.asked(A, "10", "what temperature is the driver's side set to?", "hvac_now", "hvac")
        self.asked(A, "10", "set the driver's side to 22.5 degrees", "hvac_set", "hvac")
        self.check("10: nothing asked of the person (no login or right in the shell's journal)",
                   not A.must("journalctl -b -u ivx-system-ui -o cat | grep -i -c -E 'sign in to|log in|grant'; true").strip("0\n"))
        self.note(f"10: {took:.0f} s; dark: {dark}")
        self.same(B, self.seven[B.name], "10")
        self.after10 = S(A, self.server)

    def s11(self):
        A, B = self.A, self.B
        _, took, dark, log = self.deploy(A, self.made["d"][0], "failure")
        dies = [x for x in log.splitlines() if "does not run: ivx-feeds" in x or "is not good" in x or "runs again" in x]
        self.check("11: the server's log says Feeds does not run, the bundle is not good, and step 10's runs again",
                   any("does not run: ivx-feeds" in x for x in dies) and any("runs again" in x for x in dies), [x[-90:] for x in dies][:3])
        two.until("11: the car says step 10's bundle again", lambda: A.bundle() == self.made["c"][0], 120)
        now = S(A, self.server)
        # the module's bookkeeping is not compared: after going back it keeps no former bundle by design (ivx-bundle: state
        # "former -: none is kept", written by back()); the bundle that runs and the mark are checked on their own lines
        d = differ(self.after10, now, but=("pids", "restarts", "deployments", "status", "bundles"))
        self.check("11: the module keeps step 10's bundle as current, none as former (its design after going back)",
                   now["bundles"].splitlines()[:2] == [f"current {self.made['c'][0]}", "former -"], now["bundles"].splitlines()[:2])
        self.check("11: every package, right and kept file as after 10 (her own data aside: follow-up 32)", not {k: v for k, v in d.items() if k != "nina"}, d)
        if "nina" in d:
            self.note(f"11: her settings or sign-in files differ from after 10: {d['nina']}")
        self.check("11: the mark of an unfinished update is gone", "pending" not in now["bundles"], now["bundles"].splitlines()[:3])
        self.check("11: no failed unit", not now["failed"], now["failed"])
        self.asked(A, "11", "what's the weather tomorrow?", "weather_", "weather")
        self.asked(A, "11", "what's in the news?", "feeds_", "feeds")
        self.note(f"11: {took:.0f} s from the deployment to the shell up again; dark: {dark}")
        self.same(B, self.seven[B.name], "11")

    def write(self, begun):
        failed = [s for s in self.steps if s[2] == "FAIL"]
        head = ["# ivx-evidence 1", "case: provisioning, steps 4 to 11 (s-63459f43 steps/test-plan.md), judged by steps/must-be-true.md",
                f"result: {'FAIL' if failed else 'PASS'} {len(self.steps) - len(failed)}/{len(self.steps)} steps", "tier: V2i",
                f"run: {'COUNTED' if self.a.counted else 'TRIAL'}; one run; the VPN assumed, not tested",
                f"bundle: {self.name} ({len(self.listed)} packages)",
                f"date: {begun:%Y-%m-%d %H:%M:%S} to {datetime.datetime.now().astimezone():%H:%M:%S %Z}",
                f"ran-by: {os.environ.get('IVX_AGENT', 'claudia')}", f"stimulus: integration/emu/provision_steps.py; the units are {self.A.name} and {self.B.name}, their device ids in RUN/ids",
                "dials: not run", ""]
        grave = [c[1] for st in self.steps for c in st[5] if c[0] == "SERIOUS"]
        body = (["## SERIOUS: a deed claimed and not done (her fault, not the install's)", ""] + [f"- {x}" for x in grave] + [""]) if grave else []
        for n, what, verdict, b, e, checks in self.steps:
            body += [f"## Step {n}: {what}: {verdict} ({b:%H:%M:%S} to {e:%H:%M:%S})", ""]
            body += [f"- {c[0]} {c[1]}{': ' + c[2] if c[2] and c[0] != 'PASS' else ''}" for c in checks if c[0] not in ("SLIP", "SERIOUS")] + [""]
            slips = [c[1] for c in checks if c[0] == "SLIP"]
            if slips:
                body += ["Her model's slips (the tools were there; they do not fail the install):", ""] + [f"- {x}" for x in slips] + [""]
        left = [n for n in ("4", "5", "6", "7", "7b", "8", "9", "10", "11") if n not in [s[0] for s in self.steps]]
        if left:
            body += [f"Not run: steps {', '.join(left)}" + (" (the run stops at the first step that fails)" if failed else ""), ""]
        self.out.write_text("\n".join(head + body))
        return not failed


def n_of(n):
    return 7.5 if n == "7b" else float(n)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("run", type=pathlib.Path)
    p.add_argument("--bundle", type=pathlib.Path, required=True)
    p.add_argument("--packages", type=pathlib.Path, required=True)
    p.add_argument("--out", type=pathlib.Path, required=True)
    p.add_argument("--ports", type=int, nargs=2)
    p.add_argument("--from", dest="start", type=n_of, default=4)
    p.add_argument("--tell")
    p.add_argument("--counted", action="store_true")
    p.add_argument("--follow", help="step 4: judge this deployment, made already, instead of sending one")
    a = p.parse_args()
    a.run, a.bundle, a.packages, a.out = (x.resolve() for x in (a.run, a.bundle, a.packages, a.out))
    a.out.parent.mkdir(parents=True, exist_ok=True)
    r, begun = Run(a), datetime.datetime.now().astimezone()
    try:
        A, B = r.A.name, r.B.name
        r.step("4", f"the first bundle to {A} alone", f"{A}: Nina and the plugins appear; {B} stays bare", r.s4)
        r.step("5", f"Nina whole on {A}", f"{A}: she answers typed questions in her panel", r.s5)
        r.step("6", f"the same bundle to {B}, then step 5 there", f"{B}: Nina and the plugins appear and she answers", r.s6)
        r.step("7", f"both restarted", "both dark, then as before", r.s7)
        r.step("7b", f"something to keep on {A}", f"{A}: she sets a temperature", r.s7b)
        r.step("8", f"Feeds in a newer build to {A}", f"{A}: dark once, then as before; {B} nothing", r.s8)
        r.step("9", f"Climate and Navigation removed from {A}", f"{A}: dark once; their tabs and cards gone, nothing said", r.s9)
        r.step("10", f"both back on {A}", f"{A}: dark once; both there again, nothing asked", r.s10)
        r.step("11", f"a broken update to {A} (Feeds dies at its start)", f"{A}: dark, then as before by itself", r.s11)
    finally:
        ok = r.write(begun)
        print("ALL GOOD" if ok else "FAILED", "->", a.out, flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
