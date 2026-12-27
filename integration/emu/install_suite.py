"""Installing and taking out plugins on a base image, in a guest of one's own: one command, a result file.

    python3 install.py IVX IMAGE.wic.vmdk RUN PORT [--out RESULT] [--keep] [CASE...]

Made on theia's tests/ivx-update-modules (guest.py: the guest, the bundles, the played server, the checks of a whole bundle; repack.py),
taken in and not written again. The image must lay its own bundle (the base does): its packages are read out of the guest, so the
bundles here are the image's own packages under new releases. Everything goes through Mender's client and the image's module
(mender-update install, or the played server); nothing is laid by hand but a test plugin's package inside a bundle, a kept place of
Navigation's (a file in its own form, --places) and Nina's model key taken away (no sentence of hers is asked for).

The cases, one after the other in one guest (the owner's ten, 25 December 2026, as ivx-controller wrote them):
  1 changed   a bundle that changes one plugin (Cabin): in, the plugin in its new build, the others go on
  2 removed   two plugins taken out (Navigation, Weather): gone from the disc, Theia's tree, Nina's tools, their tokens; nothing said
  3 again     the same put in again: there with their rights; what the person kept in them (Navigation's places) is there
  4 new       a NEW plugin the base never had (probe, tests only) with its own rights: runs, reads and sets its signals, no more
  5 dies      a plugin that dies after the install: the former bundle by itself (theia's case)
  6 back      a way back asked for by hand (mender-update rollback): the former bundle, the new one's rights gone
  7 restart   after each of 1 to 4: the same state after a restart (inside 1 to 4)
  8 parked    the car not parked: nothing begins; parked: it does (theia's case)
  9 after     after all of it: Nina's settings and sign-in files and the plugins' kept files as before, nobody asked anything
 10 provision a unit from its first start to enrolled, Theia up, a bundle in: NOT_RUN until the first-start unit and the pack exist
  server      from the played server, with the parked script (theia's case): the server's way for a bundle
"""
import argparse
import getpass
import os
import socket
import datetime
import hashlib
import json
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import time

TESTS = pathlib.Path(os.environ.get("IVX_UPDATE_TESTS", "../meta-ivx-emu/tests/ivx-update-modules"))   # theia's guest.py and repack.py
sys.path.insert(0, str(TESTS))
import guest  # noqa: E402
from ivxemu import shell  # noqa: E402
import repack  # noqa: E402

AT = guest.AT
CABIN = "ivx-plugin-cabin-management"
GONE = ["ivx-plugin-navigation", "ivx-plugin-weather"]
PROBE = "ivx-plugin-probe"
KEPT = "/var/lib/ivx-plugin-state/navigation/places"
SIM = "ivx-flexgw-sim"
MINE = {"read": "Vehicle.Body.Mirrors.DriverSide.IsFolded", "set": "Vehicle.Body.Mirrors.DriverSide.IsHeatingOn"}
NOT_MINE = {"outside": "Vehicle.Body.Lights.Beam.Low.IsOn", "another's": "Vehicle.Cabin.HVAC.Station.Row1.Driver.FanSpeed"}
LOG = "/var/lib/nina/.local/share/nina-car/log.db"
# What must be as it was after all of it (case 9): Nina's own settings and sign-ins, and each plugin's kept files.
KEEP = "/var/lib/nina/.config"

PROBE_FILES = {
    "usr/share/ivx/plugins/probe/plugin.yaml": (0o644, b"name: probe\nid: 99                     # a test plugin of the install suite: in no image, no released bundle, no ledger\n"
                                               b"version: 0.1.0\ncategory: services/test\ndescription: reads one signal of the mirrors and sets another\n"
                                               b"targets: [ivx]\nsystem:\n  folders: [state]\n"),
    "usr/lib/theia/tree.d/ivx-probe.json": (0o644, json.dumps({
        "name": "ivx-probe", "version": "0.1.0", "strategy": "one_for_one", "max_restarts": 3, "max_seconds": 5, "on_limit": "stop_group",
        "children": [{"name": "probe", "type": "worker", "restart": "permanent", "shutdown": 1000, "memory_max_bytes": 33554432,
                      "start_cmd": ["/usr/libexec/ivx/probe/probe"]}]}, indent=2).encode()),
    "usr/libexec/ivx/probe/probe": (0o755, (
        "#!/bin/sh\n# the install suite's test plugin: one read and one set with its own token, said in its log; then it stays\n"
        "T=/etc/ivx/vehicle/ivx-probe.token\n"
        f"echo \"probe: reads: $(timeout 4 {SIM} --token $T --watch {MINE['read']} 2>&1 | tail -1)\"\n"
        f"echo \"probe: sets: $(timeout 4 {SIM} --token $T --request v2 {MINE['set']} true 2>&1 | tail -1)\"\n"
        "exec sleep infinity\n").encode()),
    "etc/ivx/vehicle/ivx-probe.scope": (0o644, f"group:theia\nread:{MINE['read']}\nactuate:{MINE['set']}\n".encode()),
}
DOMAIN_ROW = b"sets Vehicle.Body.Mirrors probe\n"


def build_probe(out):
    """The test plugin's package, built here: a new id, its own scope, nothing of any image."""
    with tempfile.TemporaryDirectory() as t:
        t = pathlib.Path(t)
        for path, (mode, data) in PROBE_FILES.items():
            f = t / "root" / path
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)
            f.chmod(mode)
        dirs = ["/usr/share/ivx/plugins/probe", "/usr/libexec/ivx/probe"]
        spec = ["Name: " + PROBE, "Version: 0.1.0", "Release: t1", "Summary: the install suite's test plugin", "License: MIT",
                "BuildArch: noarch", "AutoReqProv: no", "%description", "tests only", "%install", f"cp -a {t}/root/. %{{buildroot}}/", "%files"]
        spec += [f"%dir %attr(0755,root,root) {d}" for d in dirs]
        spec += [f"%attr({oct(mode)[2:].zfill(4)},root,root) /{path}" for path, (mode, _) in PROBE_FILES.items()]
        (t / "p.spec").write_text("\n".join(spec) + "\n")
        subprocess.run(["rpmbuild", "-bb", "--quiet", "--define", f"_topdir {t}/b", "--define", f"_rpmdir {out}", "--define", "_rpmfilename %{NAME}.rpm",
                        "--define", "_binary_payload w6.gzdio", str(t / "p.spec")], check=True, capture_output=True)
    return out / f"{PROBE}.rpm"


MENDER_LOG = None     # RESULT.mender.txt: every install's whole output


class Suite(guest.Proof):
    def __init__(self, g, work, places):
        self.work, self.results, self.lines, self.places = work, [], [], places
        super().__init__(g, None)

    # ---- what is read in the guest
    def her(self):
        """Nina's log, copied out of the guest: (the last seq, the plugins she has now, what she said after a seq)."""
        d = self.work / "log"
        d.mkdir(exist_ok=True)
        for f in ("log.db", "log.db-wal"):
            (d / f).write_bytes(subprocess.run(["ssh", "-q", *shell.alone(), "-p", str(self.g.port), "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
                                                "-o", "BatchMode=yes", "root@127.0.0.1", f"cat {LOG}-wal 2>/dev/null" if f.endswith("wal") else f"cat {LOG}"],
                                               capture_output=True).stdout)
        return sqlite3.connect(d / "log.db")

    def her_plugins(self):
        has = {}
        for kind, data in self.her().execute("select kind, data from events where kind in ('plugin_attach','plugin_unloaded') order by seq"):
            p = json.loads(data).get("plugin")
            has[p] = kind == "plugin_attach" and json.loads(data).get("reason", "").endswith("PLUGIN_OK")
        return {p for p, on in has.items() if on}

    def her_last(self):
        return self.her().execute("select coalesce(max(seq),0) from events").fetchone()[0]

    def her_said_since(self, seq):
        """Her voice played to the person after seq (sound_voice); tick-said rows are her own narration, not speech."""
        return [d[:160] for (d,) in self.her().execute("select data from events where kind='sound_voice' and seq>?", (seq,))]

    def asks(self, token, what, path, value=None):
        cmd = f"timeout 4 {SIM} --token /etc/ivx/vehicle/{token}.token " + (f"--request v2 {path} {value}" if value is not None else f"--watch {path}")
        return self.g.ssh(cmd + " 2>&1 | tail -1")[1].strip()

    def same(self, now, before, what):
        """kept files: name each one that changed, came or went"""
        diff = sorted(k for k in set(now) | set(before) if now.get(k) != before.get(k))
        assert not diff, f"{what}: " + ", ".join(f"{k} ({'new' if k not in before else 'gone' if k not in now else 'changed'})" for k in diff)

    def sums(self, paths):
        out = self.g.must(f"find {paths} -type f 2>/dev/null | sort | xargs -r sha256sum")
        return dict(line.split()[::-1] for line in out.splitlines())

    def restart(self):
        """the same state after a restart (case 7)"""
        before = self.has()
        self.g.ssh("systemctl reboot", timeout=10)
        time.sleep(8)
        self.g.wait("ssh after the restart", "true", 180)
        self.g.wait("the car is up", "systemctl is-system-running | grep -q -e running -e degraded", 120)
        self.car("parked")
        self.is_whole(self.now)
        assert self.has() == before, "another build after the restart"
        assert self.state()[:2] == ["current", self.now], self.state()
        failed = self.g.must("systemctl --failed --no-legend | wc -l")
        assert failed == "0", f"{failed} failed units after the restart"

    def why(self):
        """the module's own words of a failure, and what the units said then"""
        return self.g.ssh("journalctl -b -o cat --no-pager | grep -E 'ivx-bundle: |does not run|REFUSED|refused' | tail -6; "
                          "journalctl -b -p warning -o cat --no-pager --since '-3min' | grep -v -E 'kernel|APIC' | tail -12")[1]

    def mender(self, name):
        """mender-update install, as a person or the server's order does; on a slow car it may take long: 30 minutes are waited"""
        t = time.monotonic()
        code, out = self.g.ssh(f"mender-update install /var/lib/bundle-test/{name}.mender 2>&1", timeout=1800)
        print(f"      mender-update install {name}: {code}, {time.monotonic() - t:.0f} s", flush=True)
        self.keep(name, code, out)
        return code, out

    def keep(self, name, code, out):
        """the whole output of one install beside the result, and the module's verdict line printed"""
        self.installs = getattr(self, "installs", 0) + 1
        if MENDER_LOG:
            with open(MENDER_LOG, "a") as f:
                f.write(f"===== install {self.installs}: {name}, exit {code}, {time.strftime('%T %Z')}\n{out}\n")
        for line in out.splitlines():
            if "does not run" in line or "REFUSED" in line or "runs again" in line:
                print(f"      the module: {line.strip()[:300]}", flush=True)

    def install(self, name):
        code, out = self.mender(name)
        assert code == 0 and f"{name} runs" in out, self.why() + "\n...\n" + out[-600:]
        self.g.must("mender-update commit")
        self.is_whole(name)
        self.now = name

    # ---- prepare: the base as it is, its own bundle read out of it
    def prepare(self, theia_state):
        g = self.g
        g.on(fresh=True)
        g.must("rm -f /var/lib/nina/.config/fsttm/gemini.key; /opt/theia/bin/theia-tree restart nina_core")
        g.pki.provision(g, pki_dir=g.run / "pki")
        own = g.must(f"sed -n 's/^current //p' {AT}/state")
        assert own and own != "-", "the image lays no bundle of its own: nothing can be installed"
        for f in ("/usr/share/mender/modules/v3/ivx-bundle", "/etc/mender/scripts/Sync_Enter_10_parked", "/etc/kuksa-val/jwt.key"):
            g.must(f"test -s {f}")
        packages = self.work / "packages"
        packages.mkdir()
        subprocess.run(["tar", "-x", "-C", str(packages)], input=subprocess.run(
            ["ssh", "-q", *shell.alone(), "-p", str(g.port), "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", "-o", "BatchMode=yes",
             "root@127.0.0.1", f"tar -C {AT}/{own} -c ."], capture_output=True, check=True).stdout, check=True)
        build_probe(packages)
        self.b = b = guest.Bundles(packages, self.work / "bundles")
        b.theia, b.qt = g.must("rpm -q --qf '%{VERSION}' theia-runtime"), g.must("rpm -q --qf '%{VERSION}' qtbase")
        b.made["image"] = {n: repack.ask(p, "%{VERSION}-%{RELEASE}") for n, p in b.old.items() if n != PROBE}
        assert self.has() == b.made["image"], f"the guest is not its own bundle: {self.has()}"
        cab = "/usr/share/ivx/plugins/cabin-management/plugin.yaml"
        self.cab_file = cab
        self.cab_new = subprocess.run(f"rpm2cpio {b.old[CABIN]} | cpio -i --quiet --to-stdout .{cab}", shell=True, capture_output=True, check=True).stdout
        self.cab_new += b"# changed for the install suite's bundle c1\n"
        dom = "/usr/share/ivx/vehicle-domains"
        rows = subprocess.run(f"rpm2cpio {b.old['ivx-vehicle-domains']} | cpio -i --quiet --to-stdout .{dom}", shell=True, capture_output=True, check=True).stdout
        changed = {CABIN: {cab: self.cab_new}}
        b.make("c1", "c1", without=[PROBE], replace=changed)
        b.make("c2", "c2", without=[PROBE, *GONE], replace=changed)
        b.make("c3", "c3", without=[PROBE], replace=changed)
        b.make("c4", "c4", replace={**changed, "ivx-vehicle-domains": {dom: rows + DOMAIN_ROW}})
        b.make("dies", "c5", replace={**changed, "ivx-vehicle-domains": {dom: rows + DOMAIN_ROW},
                                     "ivx-plugin-feeds": {"/usr/libexec/ivx/feeds/feeds": guest.DIES}})
        b.make("c6", "c6", without=[PROBE], replace=changed)
        b.make("c8", "c8", replace={**changed, "ivx-vehicle-domains": {dom: rows + DOMAIN_ROW}})
        b.make("good", "c9", replace={**changed, "ivx-vehicle-domains": {dom: rows + DOMAIN_ROW}})
        self.up_files = {}
        for pkg, path in (("ivx-plugin-feeds", "/usr/share/ivx/plugins/feeds/plugin.yaml"), ("ivx-plugin-web-radio", "/usr/share/ivx/plugins/web-radio/plugin.yaml"),
                          ("ivx-plugin-hvac", "/usr/share/ivx/plugins/hvac/plugin.yaml")):
            data = subprocess.run(f"rpm2cpio {b.old[pkg]} | cpio -i --quiet --to-stdout .{path}", shell=True, capture_output=True, check=True).stdout
            self.up_files[pkg] = (path, data + b"# a newer build, for the install suite's upgrade\n")
        upgrade = {**changed, "ivx-vehicle-domains": {dom: rows + DOMAIN_ROW}, **{k: {p: d} for k, (p, d) in self.up_files.items()}}
        b.make("up", "c90", replace=upgrade)                 # three plugins in a newer build (a higher release), the rest the same
        device = g.must("sed -n 's/^device_type=//p' /var/lib/mender/device_type /etc/mender/device_type /data/mender/device_type 2>/dev/null | head -1")
        for name in ("c1", "c2", "c3", "c4", "dies", "c6", "c8", "good", "up"):
            g.put(b.artifact(name, device), f"/var/lib/bundle-test/{name}.mender")
        b.made["less"] = b.made["c8"]                        # theia's waits() installs 'less': here it is c8
        g.must("cp /var/lib/bundle-test/c8.mender /var/lib/bundle-test/less.mender")
        self.car("parked")
        self.server = guest.Server(b.out, device)
        self.before9 = self.sums(KEEP)
        self.plugins_at_start = g.must("ls /usr/share/ivx/plugins | sort").split()
        self.seq_at_start = self.her_last()
        self.now = own
        self.b.made[own] = b.made["image"]

    # ---- the cases
    def changed(self):
        """1: a bundle that changes one plugin (Cabin): in, Cabin in its new build, the others go on; and 7 after it"""
        seq = self.her_last()
        self.install("c1")
        assert self.g.must(f"sha256sum < {self.cab_file}").split()[0] == hashlib.sha256(self.cab_new).hexdigest(), "Cabin is not its new build"
        mine = self.her_plugins()
        assert {"cabin-management", "hvac", "weather", "feeds"} <= mine, f"Nina has not every plugin: {sorted(mine)}"
        assert not self.her_said_since(seq), f"she said something: {self.her_said_since(seq)}"
        self.restart()

    def removed(self):
        """2: Navigation and Weather taken out: gone from the disc, Theia's tree, Nina's tools, their tokens; nothing said; and 7"""
        assert self.places, "--places FILE (or IVX_PLACES): a kept place in Navigation's own form, made by its own screen"
        laid = pathlib.Path(self.places).read_bytes()       # Navigation's own form of a kept place; never printed
        self.g.must(f"cat > {KEPT} && chown theia:theia {KEPT} && chmod 600 {KEPT}", data=laid)
        self.kept = self.g.must(f"sha256sum < {KEPT}").split()[0]
        seq = self.her_last()
        self.install("c2")
        tree = self.g.must("PATH=$PATH:/opt/theia/bin; theia-tree list")
        for p, folder, node, token in (("navigation", "navigation", "ivx-navigation", "ivx-navigation"), ("weather", "weather", "ivx-weather", None)):
            assert self.g.ssh(f"test -e /usr/share/ivx/plugins/{folder}")[0], f"{p}'s folder is there"
            assert node not in tree.split(), f"{p} is in Theia's tree"
            assert not token or self.g.ssh(f"test -e /etc/ivx/vehicle/{token}.token")[0], f"{p}'s token is there"
        mine = self.her_plugins()
        assert "weather" not in mine and "cabin-management" in mine, f"Nina's plugins: {sorted(mine)}"
        assert not self.her_said_since(seq), f"she said something: {self.her_said_since(seq)}"
        assert self.g.must(f"sha256sum < {KEPT}").split()[0] == self.kept, "Navigation's kept place changed while it was out"
        self.restart()

    def again(self):
        """3: the same put in again: there with their rights; the kept place there; and 7"""
        self.install("c3")
        assert self.g.must(f"sha256sum < {KEPT}").split()[0] == self.kept, "Navigation's kept place is not what it was"
        seen = self.asks("ivx-navigation", "read", "Vehicle.CurrentLocation.Latitude")
        assert "CurrentLocation" in seen and "denied" not in seen.lower(), f"Navigation cannot read its own: {seen}"
        assert "weather" in self.her_plugins(), "Nina has no weather again"
        self.restart()

    def new(self):
        """4: a NEW plugin the base never had (probe) with its own rights: runs, reads and sets its own signals, no other; and 7"""
        assert self.g.ssh("test -e /etc/ivx/vehicle/ivx-probe.token")[0], "the probe's token is there before"
        self.install("c4")
        self.g.must("stat -c '%U:%G %a' /etc/ivx/vehicle/ivx-probe.token | grep -q -x 'root:theia 640'")
        read, sets = self.asks("ivx-probe", "read", MINE["read"]), self.asks("ivx-probe", "set", MINE["set"], "true")
        assert MINE["read"] in read and "denied" not in read.lower(), f"it cannot read its own: {read}"
        assert sets == "ok", f"it cannot set its own: {sets}"
        for why, path in NOT_MINE.items():
            said = self.asks("ivx-probe", "set", path, "true" if "Lights" in path else "30")
            assert "denied" in said.lower(), f"it may set {why}: {said}"
        logged = self.g.must("journalctl -b -o cat --no-pager | grep '^probe:' | tail -2")
        assert "reads: {" in logged and "sets: ok" in logged, f"its own process: {logged}"
        self.restart()

    def back(self):
        """6: a way back asked for by hand: the former bundle, the probe and its token gone"""
        former = self.now
        code, out = self.mender("c6")
        assert code == 0 and "c6 runs" in out, out[-1500:]
        assert self.g.ssh("test -e /etc/ivx/vehicle/ivx-probe.token")[0], "c6 has no probe, yet its token is there"
        code, out = self.g.ssh("mender-update rollback 2>&1", timeout=1800)
        self.keep("rollback", code, out)
        assert code == 0 and f"{former} runs again" in out, (code, out[-1500:])
        self.is_whole(former)
        assert self.asks("ivx-probe", "set", MINE["set"], "true") == "ok", "the probe has not its right again"

    def after(self):
        """9: after all of it: Nina's settings and sign-in files and the plugins' kept files as before, nobody asked"""
        now = self.sums(KEEP)
        changed = sorted(p for p in set(self.before9) | set(now) if self.before9.get(p) != now.get(p))
        assert not changed, f"Nina's settings or sign-in files changed: {changed[:12]}"
        if getattr(self, "kept", None):                    # a place was kept by case 3 (or the flips) in this run
            assert self.g.must(f"sha256sum < {KEPT}").split()[0] == self.kept, "Navigation's kept place is not what it was"
        else:
            print("      no place was kept in this run (case 3 not run): that part of 9 not judged", flush=True)
        self.is_whole(self.now)                              # the plugins on the disc are those of the bundle now in, no more
        failed = self.g.must("systemctl --failed --no-legend | wc -l")
        assert failed == "0", f"{failed} failed units"
        said = self.her_said_since(self.seq_at_start)
        assert not said, f"she spoke to the person: {said[:3]}"

    def parked(self):
        """8: the car not parked: nothing begins; parked: it does"""
        self.car("ready")
        self.g.must("rm -f /var/lib/bundle-test/said; systemd-run -q --unit e-install -p StandardOutput=file:/var/lib/bundle-test/said "
                    "-p StandardError=inherit mender-update install /var/lib/bundle-test/c8.mender")
        time.sleep(15)
        assert self.has() == self.b.made[self.now] and len(self.state()) == 4, "it began while the car was not parked"
        self.g.must("systemctl is-active e-install")
        self.car("parked")
        self.g.wait("installed", "grep -q 'c8 runs' /var/lib/bundle-test/said", 200)
        self.g.wait("Mender is done", "! systemctl is-active -q e-install", 60)
        self.g.must("mender-update commit")
        self.is_whole("c8")
        self.now = "c8"

    def upgrade(self):
        """U: three plugins (feeds, web radio, climate) from an older build to a newer one: their rights, their kept files and her
        sign-in and settings kept; then back again to the older (the former bundle laid by Mender's way back), the same kept"""
        state = "/var/lib/ivx-plugin-state/feeds /var/lib/ivx-plugin-state/web-radio /var/lib/ivx-plugin-state/hvac"
        kept, mine = self.sums(state), self.sums(KEEP)
        token = self.g.must("sha256sum < /etc/ivx/vehicle/ivx-climate-set.token").split()[0]
        older = self.now
        code, out = self.mender("up")
        assert code == 0 and "up runs" in out, self.why() + "\n...\n" + out[-600:]
        self.is_whole("up")
        for pkg, (path, data) in self.up_files.items():
            assert self.g.must(f"sha256sum < {path}").split()[0] == hashlib.sha256(data).hexdigest(), f"{pkg} is not its newer build"
        self.same(self.sums(state), kept, "a plugin's kept files in the upgrade")
        self.same(self.sums(KEEP), mine, "Nina's settings or sign-in files in the upgrade")
        sets = self.asks("ivx-climate-set", "set", "Vehicle.Cabin.HVAC.Station.Row1.Driver.FanSpeed", "30")
        assert sets == "ok", f"Climate lost its right in the upgrade: {sets}"
        print(f"      the climate's token {'kept' if token == self.g.must('sha256sum < /etc/ivx/vehicle/ivx-climate-set.token').split()[0] else 'made anew'}; it sets: {sets}")
        time.sleep(5)
        after_set = self.sums(state)                                   # what the set itself wrote is the plugin's own state now
        changed = sorted(k for k in set(after_set) | set(kept) if after_set.get(k) != kept.get(k))
        print(f"      written by the climate's set itself: {', '.join(changed) or 'nothing'}", flush=True)
        kept = after_set
        code, out = self.g.ssh("mender-update rollback 2>&1", timeout=1800)   # and back to the older build
        self.keep("rollback", code, out)
        assert code == 0 and f"{older} runs again" in out, (code, self.why(), out[-600:])
        self.is_whole(older)
        self.same(self.sums(state), kept, "a plugin's kept files on the way back")
        self.same(self.sums(KEEP), mine, "Nina's settings or sign-in files on the way back")
        assert self.asks("ivx-climate-set", "set", "Vehicle.Cabin.HVAC.Station.Row1.Driver.FanSpeed", "40") == "ok", "Climate lost its right on the way back"
        time.sleep(5)
        kept = self.sums(state)                                        # the second set's own write
        self.install("up")                                             # the newer one again, kept this time
        self.same(self.sums(state), kept, "a plugin's kept files on the second upgrade")
        self.same(self.sums(KEEP), mine, "Nina's settings or sign-in files on the second upgrade")

    def flip(self):
        """run 4's case 3 again on a slow guest: Navigation and Weather out (c2) and in (c3), up to FLIPS times, until it fails"""
        laid = pathlib.Path(self.places).read_bytes()
        self.g.must(f"cat > {KEPT} && chown theia:theia {KEPT} && chmod 600 {KEPT}", data=laid)
        self.kept = self.g.must(f"sha256sum < {KEPT}").split()[0]
        for i in range(1, self.flips + 1):
            for name in ("c2", "c3"):
                t = time.monotonic()
                code, out = self.mender(name)
                if not (code == 0 and f"{name} runs" in out):
                    raise AssertionError(f"install {i} of {name}, after {time.monotonic() - t:.0f} s: " + self.why() + "\n...\n" + out[-600:])
                self.g.must("mender-update commit")
                self.is_whole(name)
                self.now = name
            print(f"      flip {i}: c2 and c3 in, the kept place {'the same' if self.g.must(f'sha256sum < {KEPT}').split()[0] == self.kept else 'CHANGED'}", flush=True)

    def provision(self):
        """10: from the first start to enrolled, Theia up, a bundle in"""
        raise NotImplementedError("NOT_RUN: the image has no ivx-unit package; theia's tests/ivx-unit/guest.py runs it on an image that has")


ORDER = ["changed", "removed", "again", "new", "dies", "back", "parked", "server_script", "upgrade", "after", "provision"]
NUMBER = {"changed": "1+7", "removed": "2+7", "again": "3+7", "new": "4+7", "dies": "5", "back": "6", "parked": "8", "server_script": "server",
          "after": "9", "provision": "10", "flip": "3-slow", "upgrade": "U"}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("ivx", type=pathlib.Path)
    p.add_argument("image", type=pathlib.Path)
    p.add_argument("run", type=pathlib.Path)
    p.add_argument("port", type=int)
    p.add_argument("--out", type=pathlib.Path)
    p.add_argument("--keep", action="store_true")
    p.add_argument("--places", default=os.environ.get("IVX_PLACES"), help="a kept place in Navigation's own form (its content is never printed)")
    p.add_argument("--cpus", type=int, default=0, help="the guest's processors (a slow car)")
    p.add_argument("--flips", type=int, default=10)
    p.add_argument("cases", nargs="*")
    a = p.parse_intermixed_args()
    global MENDER_LOG
    if a.out:
        MENDER_LOG = a.out.with_suffix(".mender.txt")
        MENDER_LOG.unlink(missing_ok=True)
    assert a.port != 2272, "that is the owner's guest"
    begun = datetime.datetime.now().astimezone()
    rows, bad = [], 0
    with tempfile.TemporaryDirectory(dir=a.run.parent) as t:
        g = guest.Guest(a.ivx, a.image, a.run, a.port)
        if a.cpus:
            g.vm.cfg.cpus = a.cpus
        s = Suite(g, pathlib.Path(t), a.places)
        s.flips = a.flips
        try:
            t0 = time.monotonic()
            s.prepare(None)
            print(f"ready after {time.monotonic() - t0:.0f} s", flush=True)
            for c in a.cases or ORDER:
                t1 = time.monotonic()
                try:
                    getattr(s, c)()
                    rows.append(("PASS", c, "")); print("PASS", NUMBER[c], c, "-", getattr(s, c).__doc__, f"({time.monotonic() - t1:.0f} s)", flush=True)
                except NotImplementedError as e:
                    rows.append(("NOT_RUN", c, str(e))); print("NOT_RUN", NUMBER[c], c, "-", e, flush=True)
                except (AssertionError, subprocess.TimeoutExpired, subprocess.CalledProcessError) as e:
                    bad += 1
                    rows.append(("FAIL", c, str(e)[:1500])); print("FAIL", NUMBER[c], c, "-", getattr(s, c).__doc__, "\n     ", str(e)[:1500], flush=True)
                    if a.out:                               # the guest's whole journal, before its disc goes; a slow guest is waited for
                        for _ in range(5):
                            try:
                                a.out.with_suffix(".journal.txt").write_text(g.ssh("journalctl -b -o short-iso --no-pager", timeout=300)[1])
                                break
                            except subprocess.TimeoutExpired:
                                print("      the journal not read within 300 s; again", flush=True)
                    break
        finally:
            if not a.keep:
                g.vm.stop()
                (a.run / "disk.qcow2").unlink(missing_ok=True)
    if a.out:
        passed = sum(1 for r in rows if r[0] == "PASS")
        head = ["# ivx-evidence 1", "case: installing and taking out plugins on the base image, through Mender's client and the image's module (the owner's ten)",
                f"result: {'FAIL' if bad else 'PASS'} {passed}/{len(rows)}", "tier: V2i", f"image: {a.image.name.removesuffix('.wic.vmdk')}",
                f"date: {begun:%Y-%m-%d %H:%M:%S} to {datetime.datetime.now().astimezone():%H:%M:%S %Z} ({socket.gethostname()})", f"ran-by: {os.environ.get('IVX_AGENT', getpass.getuser())}",
                "stimulus: install.py in a guest of one's own; bundles made of the image's own packages under new releases; the played server", ""]
        a.out.write_text("\n".join(head + [f"{r[0]:8} {NUMBER[r[1]]:7} {r[1]:14} {r[2]}" for r in rows]) + "\n")
    return bad


if __name__ == "__main__":
    sys.exit(main())
