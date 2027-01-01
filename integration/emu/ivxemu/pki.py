"""ivxemu.pki: the emulator's development fleet PKI, and provisioning a guest's identity.

The emulator image carries no device identity: com serves mutual TLS only (theia-run sets
THEIA_COM_TLS_REQUIRED=1), with the certificate in /etc/theia/pki, so the supervisor unit
waits for it (ConditionPathExists). Provisioning is the factory step that gives the device
its identity and starts the base:

    from ivxemu.client import Emulator
    from ivxemu import pki
    device_id = pki.provision(Emulator())

The device makes its own key (it never leaves the guest); the host signs its CSR with the
emulator's CA. The certificates follow theia's fleet contract (services/com/README.md):
the role in the URI SAN theia:<role>:<id> and in the subject OU (rig for a device, gs or
operator for a tool). This CA is a development CA for emulators only: no real device or
fleet trusts it.

    python -m ivxemu.pki provision          # the running guest
    python -m ivxemu.pki client gs fleet-gs # a tool certificate (key + cert in the PKI dir)
"""
import os
import pathlib
import subprocess
import tempfile

from ivxemu.places import place

PKI_DIR = place("IVXEMU_PKI", "pki")
ORG = "IVX Emulator (development)"
GUEST_PKI = "/etc/theia/pki"
# QEMU user networking: the guest is 10.0.2.15; host tools reach it through forwards.
GUEST_ADDRESSES = ("127.0.0.1", "10.0.2.15")


def _openssl(*args, input=None):
    r = subprocess.run(["openssl", *args], input=input, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(f"openssl {args[0]}: {r.stderr.decode(errors='replace').strip()}")
    return r.stdout


def ensure_ca(pki_dir=PKI_DIR):
    """The CA (created once): ca.key (0600) and ca.crt in pki_dir. Returns ca.crt's path."""
    pki_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(pki_dir, 0o700)
    key, crt = pki_dir / "ca.key", pki_dir / "ca.crt"
    if not crt.exists():
        old = os.umask(0o077)
        try:
            _openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256",
                     "-out", str(key))
        finally:
            os.umask(old)
        _openssl("req", "-x509", "-new", "-key", str(key), "-sha256", "-days", "3650",
                 "-subj", f"/O={ORG}/CN=IVX Emulator Fleet CA",
                 "-addext", "basicConstraints=critical,CA:TRUE",
                 "-addext", "keyUsage=critical,keyCertSign,cRLSign",
                 "-out", str(crt))
    return crt


def sign_csr(csr_pem, role, ident, dns=(), ips=(), days=825, pki_dir=PKI_DIR, subject=None):
    """Sign a CSR for role/ident (theia:<role>:<ident>, OU=<role>); returns the cert PEM. subject: another one than /O=ORG/OU=role/CN=ident."""
    ca = ensure_ca(pki_dir)
    san = [f"URI:theia:{role}:{ident}"] + [f"DNS:{d}" for d in dns] + [f"IP:{i}" for i in ips]
    ext = ("basicConstraints=critical,CA:FALSE\n"
           "keyUsage=critical,digitalSignature,keyEncipherment\n"
           "extendedKeyUsage=serverAuth,clientAuth\n"
           f"subjectAltName={','.join(san)}\n")
    with tempfile.TemporaryDirectory() as t:
        (pathlib.Path(t) / "csr.pem").write_bytes(csr_pem)
        (pathlib.Path(t) / "ext.cnf").write_text(ext)
        return _openssl("x509", "-req", "-in", f"{t}/csr.pem", "-CA", str(ca),
                        "-CAkey", str(pki_dir / "ca.key"), "-CAcreateserial",
                        "-days", str(days), "-sha256", "-extfile", f"{t}/ext.cnf",
                        "-subj", subject or f"/O={ORG}/OU={role}/CN={ident}")


def client_cert(role, cn, pki_dir=PKI_DIR):
    """A tool's certificate (e.g. gs/fleet-gs, operator/<name>): key and cert in pki_dir.
    Returns (key path, cert path, ca path)."""
    ca = ensure_ca(pki_dir)
    key, crt = pki_dir / f"{cn}.key", pki_dir / f"{cn}.crt"
    if not crt.exists():
        old = os.umask(0o077)
        try:
            _openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256",
                     "-out", str(key))
        finally:
            os.umask(old)
        csr = _openssl("req", "-new", "-key", str(key), "-subj", f"/O={ORG}/OU={role}/CN={cn}")
        crt.write_bytes(sign_csr(csr, role, cn, pki_dir=pki_dir))
    return key, crt, ca


def device_id(emu):
    """The guest's device id: ivx-emu-<first 12 hex of /etc/machine-id>."""
    return "ivx-emu-" + emu.exec("cat /etc/machine-id", check=True).stdout.strip()[:12]


def provision(emu, start=True, pki_dir=PKI_DIR):
    """Give the running guest its identity (key made in the guest, cert signed here) and
    start the Theia supervisor. Idempotent: an existing key is kept. Returns the device id."""
    ident = device_id(emu)
    emu.exec(f"set -e; d={GUEST_PKI}; install -d -m 0750 -g theia $d; "
             f"[ -s $d/device.key ] || {{ openssl genpkey -algorithm EC "
             f"-pkeyopt ec_paramgen_curve:P-256 -out $d/device.key; }}; "
             f"chgrp theia $d/device.key; chmod 0640 $d/device.key",
             check=True)
    csr = emu.exec(f"openssl req -new -key {GUEST_PKI}/device.key -subj '/O={ORG}/OU=rig/CN={ident}'",
                   check=True).stdout.encode()
    crt = sign_csr(csr, "rig", ident, dns=("localhost", ident), ips=GUEST_ADDRESSES, pki_dir=pki_dir)
    emu.put_file(f"{GUEST_PKI}/ca.crt", ensure_ca(pki_dir).read_bytes(), mode="644")
    emu.put_file(f"{GUEST_PKI}/device.crt", crt, mode="644")
    emu.exec(f"chgrp theia {GUEST_PKI}/ca.crt {GUEST_PKI}/device.crt", check=True)
    if start:
        emu.exec("systemctl start theia-supervisor", check=True)
    return ident


def main(argv=None):
    import argparse
    p = argparse.ArgumentParser(prog="python -m ivxemu.pki")
    sub = p.add_subparsers(dest="cmd", required=True)
    pv = sub.add_parser("provision", help="give the running guest its identity, start the base")
    pv.add_argument("--address", default=None, help="the control service (default 127.0.0.1:50070)")
    pv.add_argument("--no-start", action="store_true")
    cl = sub.add_parser("client", help="a tool certificate")
    cl.add_argument("role", choices=["rig", "operator", "gs"])
    cl.add_argument("cn")
    a = p.parse_args(argv)
    if a.cmd == "provision":
        from .client import Emulator
        emu = Emulator(a.address) if a.address else Emulator()
        print(provision(emu, start=not a.no_start))
    else:
        for f in client_cert(a.role, a.cn):
            print(f)


if __name__ == "__main__":
    main()
