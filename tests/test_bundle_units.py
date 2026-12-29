"""scripts/check_bundle_units: a bundle's plugin units, before the fleet key signs it (narrower, never wider; revisor, 28 Dec)."""
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import pathlib
import shutil
import subprocess
import tarfile
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
_loader = importlib.machinery.SourceFileLoader("check_bundle_units", str(ROOT / "scripts/check_bundle_units"))
_spec = importlib.util.spec_from_loader("check_bundle_units", _loader)
units = importlib.util.module_from_spec(_spec)
_loader.exec_module(units)

YAML = b"name: google\nid: 21\nversion: 0.2.0\nsystem:\n  address_families: [netlink]\n"
GOOD = (b"[Service]\nExecStart=/usr/libexec/ivx/google/google\n"
        b"RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX AF_TIPC AF_NETLINK\n")
AGAIN = b"[Service]\nType=oneshot\nExecStart=/usr/bin/systemctl try-restart ivx-google.service\n"
PATH = b"[Path]\nPathChanged=/var/lib/ivx-plugin-state/google/x\nUnit=ivx-google-again@now.service\n"
SYSTEMD = "usr/lib/systemd/system/"

# A phone as the phone's main has it: its program opens no internet; obexd, its helper, opens Bluetooth by system.units.
PHONE_YAML = b"name: phone\nid: 28\nversion: 0.2.0\nsystem:\n  units:\n    ivx-phone-obex.service:\n      address_families: [bluetooth]\n"
PHONE = b"[Service]\nExecStart=/usr/libexec/ivx/phone/phone\nRestrictAddressFamilies=AF_UNIX AF_TIPC\n"
OBEX = b"[Service]\nExecStart=/usr/libexec/bluetooth/obexd --nodetach\nRestrictAddressFamilies=AF_UNIX AF_BLUETOOTH\n"


def google(**more):
    files = {"usr/share/ivx/plugins/google/plugin.yaml": YAML,
             "usr/libexec/ivx/google/google": b"\x7fELF",
             SYSTEMD + "ivx-google.service": GOOD,
             SYSTEMD + "ivx-google-again@.service": AGAIN,
             SYSTEMD + "ivx-google.path": PATH}
    files.update(more)
    return {"ivx-google": {k: v for k, v in files.items() if v is not None}}


def phone(obex_in="ivx-phone-system", yaml=PHONE_YAML, **more):
    out = {"ivx-plugin-phone": {"usr/share/ivx/plugins/phone/plugin.yaml": yaml, "usr/libexec/ivx/phone/phone": b"x"},
           "ivx-phone-system": {SYSTEMD + "ivx-phone.service": PHONE}}
    out.setdefault(obex_in, {})[SYSTEMD + "ivx-phone-obex.service"] = OBEX
    out["ivx-phone-system"].update(more)
    return out


class Packages(unittest.TestCase):
    def test_taken(self):
        self.assertEqual(units.check(google()), [])
        self.assertEqual(units.check(phone()), [])
        # Others' units are not a plugin's: the System UI's own (its programs are under /usr/libexec/ivx/ too), a drop-in of
        # it, a tool in a package named ivx-plugin-tool.
        other = {"ivx-system-ui": {SYSTEMD + "ivx-system-ui.service": b"[Service]\nExecStart=/usr/bin/ivx-system-ui\n",
                                   SYSTEMD + "ivx-system-ui.service.d/pages.conf": b"[Service]\nEnvironment=A=1\n",
                                   SYSTEMD + "ivx-plugind@.service": b"[Service]\nExecStart=/usr/libexec/ivx/ivx-plugind/look\n",
                                   "usr/libexec/ivx/ivx-plugins/x": b"x"},
                 "ivx-plugin-tool": {"usr/bin/ivx-plugin": b"x"}}
        seen = {}
        self.assertEqual(units.check({**google(), **phone(), **other}, seen), [])
        self.assertEqual(sorted(seen), ["ivx-google-again@.service", "ivx-google.path", "ivx-google.service",
                                        "ivx-phone-obex.service", "ivx-phone.service"])

    LOG = b'[Service]\nLogsDirectory=ivx-google\nLogsDirectoryMode=0750\nEnvironment="THEIA_LOGGER=file:/var/log/ivx-google/ivx-google.log;max=1M;keep=4"\n'

    def test_the_generators_log_drop_in(self):
        at = SYSTEMD + "ivx-google.service.d/ivx-log.conf"
        self.assertEqual(units.check(google(**{at: self.LOG})), [])
        for why, packages in (
                ("a line more", google(**{at: self.LOG + b"RestrictAddressFamilies=\n"})),
                ("without a limit", google(**{at: self.LOG.replace(b";max=1M;keep=4", b"")})),
                ("too much", google(**{at: self.LOG.replace(b"max=1M", b"max=17M")})),
                ("too many", google(**{at: self.LOG.replace(b"keep=4", b"keep=5")})),
                ("another's folder", google(**{at: self.LOG.replace(b"LogsDirectory=ivx-google", b"LogsDirectory=ivx-phone")})),
                ("another name", google(**{SYSTEMD + "ivx-google.service.d/x.conf": self.LOG})),
                ("in /etc", google(**{"etc/systemd/system/ivx-google.service.d/ivx-log.conf": self.LOG})),
                ("in another package", {**google(), "ivx-tweaks": {at: self.LOG}})):
            with self.subTest(why):
                self.assertIn("has a drop-in of it", "\n".join(units.check(packages)))

    KEPT = (b'# On the data partition. After ivx-log.conf by name.\n[Service]\nLogsDirectory=\nLogsDirectory=ivx/ivx-google\nLogsDirectoryMode=0700\n'
            b'Environment="THEIA_LOGGER=file:/var/log/ivx/ivx-google/ivx-google.log;max=1M;keep=4"\n')
    WAITS = b"[Unit]\nWants=var-volatile-log-private.mount\nAfter=var-volatile-log-private.mount\n"

    def test_the_rigs_kept_log(self):
        at = SYSTEMD + "ivx-google.service.d/log-kept.conf"
        for good in (self.KEPT, self.WAITS):
            self.assertEqual(units.check({**google(), "theia-rig": {at: good}}), [])
        for why, packages in (
                ("a line more", {**google(), "theia-rig": {at: self.KEPT + b"RestrictAddressFamilies=\n"}}),
                ("a section more", {**google(), "theia-rig": {at: self.WAITS + b"[Service]\nRestrictAddressFamilies=\n"}}),
                ("a line in the comment", {**google(), "theia-rig": {at: b"# x\rRestrictAddressFamilies=\n" + self.KEPT}}),
                ("a comment that goes on", {**google(), "theia-rig": {at: b"# x\\\n" + self.KEPT}}),
                ("open to all", {**google(), "theia-rig": {at: self.KEPT.replace(b"0700", b"0755")}}),
                ("without a limit", {**google(), "theia-rig": {at: self.KEPT.replace(b";max=1M;keep=4", b"")}}),
                ("another's folder", {**google(), "theia-rig": {at: self.KEPT.replace(b"ivx/ivx-google\n", b"ivx/ivx-phone\n")}}),
                ("another name", {**google(), "theia-rig": {SYSTEMD + "ivx-google.service.d/x.conf": self.KEPT}}),
                ("another unit of the plugin", {**google(), "theia-rig": {SYSTEMD + "ivx-google-again@.service.d/log-kept.conf": self.WAITS}}),
                ("in /etc", {**google(), "theia-rig": {"etc/systemd/system/ivx-google.service.d/log-kept.conf": self.KEPT}}),
                ("in the plugin's own package", google(**{at: self.KEPT})),
                ("in another package", {**google(), "ivx-tweaks": {at: self.KEPT}})):
            with self.subTest(why):
                self.assertIn("has a drop-in of it", "\n".join(units.check(packages)))

    def test_refused(self):
        bare = b"[Service]\nExecStart=/usr/libexec/ivx/google/google\n"
        for why, packages, said, listed in (
                ("no line", google(**{SYSTEMD + "ivx-google.service": bare}), "starts a process and needs one line", ()),
                ("~ opens the rest", google(**{SYSTEMD + "ivx-google.service": bare + b"RestrictAddressFamilies=~AF_PACKET\n"}),
                 "empty or with ~", ()),
                ("the program's unit lacks netlink", google(**{SYSTEMD + "ivx-google.service": GOOD.replace(b" AF_NETLINK", b"")}),
                 "lacks AF_NETLINK", ()),
                ("netlink not asked", {"ivx-google": {**google()["ivx-google"], "usr/share/ivx/plugins/google/plugin.yaml":
                                                      b"name: google\nid: 21\nversion: 0.2.0\n"}}, "is wider than plugin.yaml", ()),
                ("bluetooth without system.units", phone(yaml=b"name: phone\nid: 28\nversion: 0.2.0\n"), "is wider than plugin.yaml", ()),
                ("system.units is that unit's alone", phone(**{SYSTEMD + "ivx-phone-more.service":
                                                              OBEX.replace(b"obexd", b"more")}), "ivx-phone-more.service", ()),
                ("bluetooth in a marketplace package", phone(obex_in="ivx-plugin-phone"), "AF_BLUETOOTH only in a package of the car's bundle", ()),
                ("through a shell", google(**{SYSTEMD + "ivx-google.service":
                                              GOOD.replace(b"ExecStart=/usr/libexec/ivx/google/google",
                                                           b"ExecStart=/bin/sh -c 'exec /usr/libexec/ivx/google/google'")}),
                 "through a shell", ()),
                ("a program elsewhere, in the plugin's package", google(**{SYSTEMD + "ivx-google-more.service": b"[Service]\nExecStart=/opt/x/run\n"}),
                 "ivx-google-more.service (ivx-google) starts a process", ()),
                ("ExecStartPost of its own program", google(**{SYSTEMD + "ivx-google-again@.service":
                                                             AGAIN + b"ExecStartPost=/usr/libexec/ivx/google/after\n"}),
                 "ivx-google-again@.service (ivx-google) starts a process", ()),
                ("a drop-in in another package", {**google(), "ivx-tweaks": {
                    SYSTEMD + "ivx-google.service.d/open.conf": b"[Service]\nRestrictAddressFamilies=\n"}},
                 "ivx-tweaks has a drop-in of it", ()),
                ("a drop-in of the template", {**google(), "ivx-tweaks": {
                    "etc/systemd/system/ivx-google-again@now.service.d/x.conf": b"[Service]\nExecStart=\n"}},
                 "has a drop-in of it", ()),
                ("a second copy in /etc", {**google(), "ivx-tweaks": {
                    "etc/systemd/system/ivx-google.service": GOOD.replace(b" AF_NETLINK", b" AF_NETLINK AF_PACKET")}},
                 "is there 2 times", ()),
                ("another package runs its program", {**google(), "ivx-tweaks": {
                    SYSTEMD + "ivx-tweak.service": b"[Service]\nExecStart=/usr/libexec/ivx/google/google --other\n"}},
                 "ivx-tweak.service (ivx-tweaks) starts a process", ()),
                ("a drop-in of a unit of ivx-NAME-system that runs only systemctl", {
                    "ivx-plugin-google": {"usr/share/ivx/plugins/google/plugin.yaml": YAML, "usr/libexec/ivx/google/google": b"x"},
                    "ivx-google-system": {SYSTEMD + "ivx-google.service": GOOD, SYSTEMD + "ivx-google-again@.service": AGAIN},
                    "ivx-tweaks": {SYSTEMD + "ivx-google-again@.service.d/x.conf": b"[Service]\nExecStart=\nExecStart=/bin/x\n"}},
                 "ivx-google-again@.service is a plugin's, and ivx-tweaks has a drop-in of it", ()),
                ("ivx-NAME-system brought, its plugin not", {"ivx-phone-system": phone()["ivx-phone-system"]},
                 "the bundle brings no plugin.yaml of phone to judge it by", ("ivx-plugin-phone", "ivx-phone-system")),
                ("a plugin's files and no plugin.yaml", {"ivx-plugin-ghost": {"usr/libexec/ivx/ghost/ghost": b"x"}},
                 "ivx-plugin-ghost brings the files of the plugin ghost, and no plugin.yaml of it was read", ())):
            with self.subTest(why):
                self.assertIn(said, "\n".join(units.check(packages, listed=listed)))


def rpm(tmp, name, files):
    """A real package of these files, by rpmbuild."""
    stage = tmp / f"stage-{name}"
    stage.mkdir(parents=True, exist_ok=True)
    for path, data in files.items():
        (stage / path).parent.mkdir(parents=True, exist_ok=True)
        (stage / path).write_bytes(data)
    spec = tmp / f"{name}.spec"
    spec.write_text(f"Name: {name}\nVersion: 0.2.0\nRelease: r0\nSummary: x\nLicense: Apache-2.0\nBuildArch: noarch\n"
                    f"AutoReqProv: no\n%description\nx\n%install\nmkdir -p %{{buildroot}}\ncp -a {stage}/. %{{buildroot}}/\n%files\n" + ("/usr\n" if files else ""))
    top = tmp / f"top-{name}"
    subprocess.run(["rpmbuild", "-bb", "--quiet", "--define", f"_topdir {top}", str(spec)], check=True, capture_output=True)
    return next((top / "RPMS").rglob("*.rpm"))


def mender(path, kind, folder):
    """An artifact as this tool's are: version, manifest, header.tar.gz with its payload's type, one data/0000.tar.gz."""
    def gz(add):
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz") as t:
            add(t)
        return out.getvalue()
    def one(t, name, data):
        info = tarfile.TarInfo(name)
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
    header = gz(lambda t: one(t, "header-info", json.dumps({"payloads": [{"type": kind}]}).encode()))
    data = gz(lambda t: [t.add(f, arcname=f.name) for f in sorted(folder.iterdir())])
    with tarfile.open(path, "w") as outer:
        for name, body in (("version", b'{"format":"mender","version":3}'), ("manifest", b""), ("header.tar.gz", header),
                           ("data/0000.tar.gz", data)):
            one(outer, name, body)
    return path


@unittest.skipUnless(all(shutil.which(t) for t in ("rpmbuild", "rpm", "rpm2cpio", "cpio")), "needs rpmbuild, rpm, rpm2cpio and cpio")
class Bundle(unittest.TestCase):
    """Control bundles of real packages, of each kind the signing takes: a damaged one is never a pass."""

    def run_on(self, where):
        before = sorted(p.name for p in where.parent.iterdir())
        digest = hashlib.sha256(where.read_bytes()).hexdigest() if where.is_file() else None
        r = subprocess.run([str(ROOT / "scripts/check_bundle_units"), str(where)], capture_output=True, text=True)
        self.assertEqual(sorted(p.name for p in where.parent.iterdir()), before, "it wrote beside the bundle")
        if digest:
            self.assertEqual(hashlib.sha256(where.read_bytes()).hexdigest(), digest, "it changed the .mender")
        return r.returncode, r.stdout

    def folder(self, tmp, name, packages, listed=None):
        folder = tmp / name
        folder.mkdir()
        lines = []
        for package, files in packages.items():
            shutil.copy(rpm(tmp, package, files), folder / f"{package}.rpm")
        for package in listed or packages:
            lines.append(f"package {package} 0.2.0-r0 {'0' * 64} {package}.rpm")
        (folder / "bundle").write_text("\n".join(lines) + "\n")
        return folder

    def test_bundles(self):
        bare = b"[Service]\nExecStart=/usr/libexec/ivx/google/google\n"
        with tempfile.TemporaryDirectory() as t:
            tmp = pathlib.Path(t)
            for name, packages, code, said in (
                    ("good", google(), 0, "3 units of plugins"),
                    ("bare", google(**{SYSTEMD + "ivx-google.service": bare}), 1, "ivx-google.service (ivx-google) starts a process"),
                    ("phone", phone(), 0, "2 units of plugins")):
                folder = self.folder(tmp, name, packages)
                for where in (folder, mender(tmp / f"{name}.mender", "ivx-bundle", folder)):
                    with self.subTest(name=name, where=where.name):
                        got, out = self.run_on(where)
                        self.assertEqual(got, code, out)
                        self.assertIn(said, out)

            # A partial bundle says what it did not read.
            part = self.folder(tmp, "part", google(), listed=["ivx-google", "ivx-audiod", "ivx-system-ui"])
            got, out = self.run_on(part)
            self.assertEqual((got, "read 1, not brought 2" in out), (0, True), out)

            # Damaged: never a pass.
            cut = self.folder(tmp, "cut", google())
            data = (cut / "ivx-google.rpm").read_bytes()
            (cut / "ivx-google.rpm").write_bytes(data[:len(data) - 300])
            empty = tmp / "empty"
            empty.mkdir()
            (empty / "bundle").write_text("")
            unnamed = self.folder(tmp, "unnamed", google())
            shutil.copy(unnamed / "ivx-google.rpm", unnamed / "other.rpm")
            nolist = tmp / "nolist"
            nolist.mkdir()
            (nolist / "said.txt").write_text("x\n")
            for where, said in ((cut, "not read"), (empty, "names no package"), (unnamed, "does not name: other.rpm"),
                                (mender(tmp / "nolist.mender", "ivx-bundle", nolist), "no list"),
                                (mender(tmp / "odd.mender", "rootfs-image", nolist), "none that this check knows")):
                with self.subTest(damaged=where.name):
                    got, out = self.run_on(where)
                    self.assertEqual(got, 1, out)
                    self.assertIn(said, out)
            # Empty on purpose (Yocto's sub-packages of Qt): taken; an empty plugin's package: refused.
            empty_ok = self.folder(tmp, "empty-ok", {**google(), "qtsvg-qmlplugins": {}})
            got, out = self.run_on(empty_ok)
            self.assertEqual((got, "read 2" in out), (0, True), out)
            empty_plugin = self.folder(tmp, "empty-plugin", {**google(), "ivx-plugin-gone": {}})
            got, out = self.run_on(empty_plugin)
            self.assertEqual((got, "ivx-plugin-gone lists no file" in out), (1, True), out)
            broken = tmp / "broken.mender"
            broken.write_bytes(b"not a tar")
            self.assertEqual(self.run_on(broken)[0], 1)

    def test_what_is_not_brought_is_judged_by_the_lists_sum(self):
        """ivx-phone-system alone changed: the phone's plugin.yaml is read from the store, from the package that the list names."""
        with tempfile.TemporaryDirectory() as t:
            tmp = pathlib.Path(t)
            store, all_ = tmp / "store", phone()
            for name, yaml in (("a-other", b"name: phone\nid: 28\nversion: 0.1.0\n"), ("b-right", PHONE_YAML)):
                (store / name).mkdir(parents=True)
                shutil.copy(rpm(tmp / name, "ivx-plugin-phone", {**all_["ivx-plugin-phone"], "usr/share/ivx/plugins/phone/plugin.yaml": yaml}),
                            store / name / "ivx-plugin-phone.rpm")
            digest = {n: hashlib.sha256((store / n / "ivx-plugin-phone.rpm").read_bytes()).hexdigest() for n in ("a-other", "b-right")}
            for name, digest_, args, code, said in (
                    ("no-store", digest["b-right"], [], 1, "brings no plugin.yaml of phone"),
                    ("right", digest["b-right"], ["--store", str(store)], 0, "by the list's sums: phone"),
                    ("the-lists-is-narrower", digest["a-other"], ["--store", str(store)], 1, "is wider than plugin.yaml"),
                    ("none-has-the-sum", "0" * 64, ["--store", str(store)], 1, "brings no plugin.yaml of phone")):
                folder = self.folder(tmp, name, {"ivx-phone-system": all_["ivx-phone-system"]}, listed=["ivx-phone-system", "ivx-plugin-phone"])
                text = (folder / "bundle").read_text().replace(f"ivx-plugin-phone 0.2.0-r0 {'0' * 64}", f"ivx-plugin-phone 0.2.0-r0 {digest_}")
                (folder / "bundle").write_text(text)
                for where in (folder, mender(tmp / f"{name}.mender", "ivx-bundle", folder)):
                    with self.subTest(name, where=where.name):
                        r = subprocess.run([str(ROOT / "scripts/check_bundle_units"), *args, str(where)], capture_output=True, text=True)
                        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
                        self.assertIn(said, r.stdout)

    def test_marketplace(self):
        with tempfile.TemporaryDirectory() as t:
            tmp = pathlib.Path(t)
            listing = tmp / "listing"
            listing.mkdir()
            (listing / "marketplace.json").write_text('{"plugins": []}\n')
            got, out = self.run_on(mender(tmp / "marketplace.mender", "ivx-marketplace", listing))
            self.assertEqual((got, "a listing" in out), (0, True), out)
            shutil.copy(rpm(tmp, "ivx-plugin-x", {"usr/share/x": b"x"}), listing / "x.rpm")
            self.assertEqual(self.run_on(mender(tmp / "listing-rpm.mender", "ivx-marketplace", listing))[0], 1)

            maps = tmp / "maps"
            maps.mkdir()
            (maps / "maps.json").write_text('{"maps": []}\n')
            got, out = self.run_on(mender(tmp / "maps.mender", "ivx-maps", maps))
            self.assertEqual((got, "a list of maps" in out), (0, True), out)
            self.assertEqual(self.run_on(mender(tmp / "maps-as-listing.mender", "ivx-marketplace", maps))[0], 1)
            (maps / "second.json").write_text("{}")
            self.assertEqual(self.run_on(mender(tmp / "maps-two.mender", "ivx-maps", maps))[0], 1)

            own = {"usr/share/ivx/plugins/weather/plugin.yaml": b"name: weather\nid: 9\nversion: 0.2.1\n",
                   "usr/libexec/ivx/weather/weather": b"x"}
            for name, files, code in (("plain", own, 0), ("unit", {**own, SYSTEMD + "ivx-weather.service": b"[Unit]\n"}, 1),
                                      ("no plugin.yaml", {"usr/libexec/ivx/weather/weather": b"x"}, 1)):
                folder = self.folder(tmp, f"plugin-{name.replace(' ', '-')}", {"ivx-plugin-weather": files})
                with self.subTest(plugin=name):
                    got, out = self.run_on(mender(tmp / f"p-{name.replace(' ', '-')}.mender", "ivx-plugin", folder))
                    self.assertEqual(got, code, out)


@unittest.skipUnless(os.environ.get("IVX_WHOLE_BUNDLE"), "IVX_WHOLE_BUNDLE names no whole bundle (a folder or .mender) to read")
class Whole(unittest.TestCase):
    """A real whole bundle is read to its end: every package, the empty ones of Yocto's too. What it then finds is its own matter."""

    def test_read_whole(self):
        r = subprocess.run([str(ROOT / "scripts/check_bundle_units"), os.environ["IVX_WHOLE_BUNDLE"]], capture_output=True, text=True)
        self.assertNotIn("not read", r.stdout, r.stdout)
        self.assertRegex(r.stdout, r"read [0-9]+, not brought 0")


if __name__ == "__main__":
    unittest.main()
