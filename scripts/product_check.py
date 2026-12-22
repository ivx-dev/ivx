"""What must not be in an image for a car: development credentials, open logins, open ports, Python.

Reads what BitBake recorded about the packages in the image's manifest (their files and
contents) and the image's features. It does not see files made at first boot.

python_users() reads the layers instead: nothing of IVX's own may need Python on a device
(IVX image composition §1), in any image.
"""
import json
import re
import subprocess as sp
import tempfile
from pathlib import Path

OPEN_LOGIN = {"empty-root-password", "allow-empty-password", "debug-tweaks"}
SECRET = re.compile(r"^/etc/.*\.(token|key|p12)$")
LOCAL = re.compile(r"^(/|@|%|~|127\.|localhost\b|\[?::1\]?(:|$))")


PYTHON = re.compile(r"^(lib)?python3")
# AGL's and the distribution's packages that bring Python along when a recipe asks for them.
BRINGS_PYTHON = {"agl-vss-helper", "dnf", "kuksa-can-provider", "kuksa-client", "rpm-build",
                 "packagegroup-agl-kuksa-val-databroker", "udisks2"}
# Theia's parts that run Python, or are for a build machine; a device gets apps as theia-swp.
THEIA_PYTHON = re.compile(r"^theia-(app|framework)$")
THEIA_PYTHON_FILE = re.compile(r"^/usr/share/mender/modules/v3/theia-app$|/seed_defaults\.json$")


def python_users(layers):
    """What the layers' recipes bring to a device that is Python or needs it: ["path: why", ...]."""
    found = []
    for layer in layers:
        for path in sorted(p for p in layer.glob("**/recipes-*/**/*") if p.is_file()):
            name = str(path.relative_to(layer.parent))
            text = path.read_bytes().decode(errors="replace")
            if path.suffix in (".bb", ".bbappend", ".inc", ".bbclass"):
                text = re.sub(r"^\s*#.*$", "", text, flags=re.M).replace("\\\n", " ")
                for variable, operator, value in re.findall(
                        r"^\s*((?:RDEPENDS|RRECOMMENDS|[A-Z_]*IMAGE_INSTALL|PACKAGE_INSTALL)\S*?)\s*"
                        r"(\?\?=|\?=|:=|\+=|=\+|\.=|=\.|=)\s*[\"']([^\"']*)", text, re.M):
                    if ":remove" in variable:
                        continue
                    found += [f"{name}: {variable} has {word}" for word in value.split()
                              if PYTHON.match(word) or word in BRINGS_PYTHON]
            elif path.suffix == ".py" or re.match(r"#!.*\bpython", text):
                found.append(f"{name}: a Python program")
    return found


def listens_beyond_loopback(name, text):
    """Addresses an mpd socket unit or configuration opens to the network."""
    if name.endswith(".socket"):
        values = re.findall(r"^\s*Listen(?:Stream|Datagram)\s*=\s*(\S+)", text, re.M)
    else:
        values = re.findall(r'^\s*bind_to_address\s+"([^"]*)"', text, re.M) or ["any (mpd's default)"]
    return [value for value in values if not LOCAL.match(value)]


def findings(packages, features, files, read):
    """packages: names in the manifest. files(package): its paths. read(package, path): a file's text."""
    found = [f"login without a password: image feature {name}" for name in sorted(OPEN_LOGIN & set(features))]
    python = sorted(package for package in packages if PYTHON.match(package))
    if python:
        found.append(f"Python on the device, {len(python)} packages: {' '.join(python)}")
    for package in sorted(packages):
        paths = files(package)
        if package.startswith("kuksa-certificates-agl"):
            found.append(f"{package}: AGL's public KUKSA development certificates and keys")
        else:
            found += [f"{package}: credential {path}" for path in paths if SECRET.match(path)]
        if THEIA_PYTHON.match(package) or re.match(r"theia-.*-dev$", package):
            found.append(f"{package}: not for a device")
        found += [f"{package}: {path} needs Python" for path in paths if THEIA_PYTHON_FILE.search(path)]
        if package == "mpd":
            for path in paths:
                if path == "/etc/mpd.conf" or path.endswith("/mpd.socket"):
                    found += [f"mpd: {path} listens on {value}"
                              for value in listens_beyond_loopback(path, read(package, path))]
    return found


def built(out, machine, image):
    """findings() of the image that was just built in out."""
    deploy, data = out / "tmp/deploy", out / f"tmp/pkgdata/{machine}/runtime-reverse"
    manifests = [f for f in (deploy / f"images/{machine}").glob(f"{image}*.manifest") if not f.is_symlink()]
    rows = [line.split() for line in max(manifests, key=lambda f: f.stat().st_mtime).read_text().splitlines()]
    arch = {name: arch for name, arch, _ in rows}
    match = re.search(r'^IMAGE_FEATURES="([^"]*)"', (out / "image.env").read_text(errors="replace"), re.M)
    if not match:
        raise ValueError("product check: no IMAGE_FEATURES in image.env")

    def fields(package):
        return dict(line.split(": ", 1) for line in (data / package).read_text().splitlines() if ": " in line)

    def files(package):
        return [path for key, value in fields(package).items() if key.startswith("FILES_INFO")
                for path in json.loads(value)]

    def read(package, path):
        rpms = list((deploy / "rpm" / arch[package]).glob(f"{package}-[0-9]*.{arch[package]}.rpm"))
        if len(rpms) != 1:
            raise ValueError(f"product check: {len(rpms)} packages match {package}")
        with tempfile.TemporaryDirectory() as tmp:
            cpio = sp.run(["rpm2cpio", rpms[0]], check=True, stdout=sp.PIPE).stdout
            sp.run(["cpio", "-id", "--quiet", "--no-absolute-filenames", "." + path], input=cpio, cwd=tmp, check=True)
            return Path(tmp, path.lstrip("/")).read_text()

    return findings(arch, match[1].split(), files, read)
