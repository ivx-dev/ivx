"""The emulator image's factory base (IVX-PLT-003): the Theia supervisor and services, etcd,
the device's identity, and the software installation agent (Mender client) enrolled in the
local development server.

Order matters within this module: provisioning starts the base, then the agent is accepted.
"""
import time

import pytest

from ivxemu import fleet, pki

# The master role's executor tree (manifest.services.rig): nm, fw and tsync are not started
# at boot (run_on_start false), every other service is. vucm, which Theia before 68018993 has too, is not asked for.
STARTED = ["com", "crypto", "diag", "idsm", "log", "osi", "per", "phm", "rds", "shwa", "sm",
           "ucm"]


def sh(emu, cmd):
    return emu.exec(cmd).stdout.strip()


def pids(emu):
    # busybox pgrep -x does not match these; pidof matches the program name.
    out = sh(emu, "for s in " + " ".join(STARTED) +
             "; do echo $s $(pidof $s); done")
    return dict(line.split(" ", 1) if " " in line else (line, "") for line in out.splitlines())


def test_base_packages(emu):
    out = sh(emu, "rpm -q theia-runtime theia-services theia-rig ivx-etcd mender-update "
                  "mender-auth ivx-update-modules")
    assert "not installed" not in out, out
    assert sh(emu, "getcap /opt/theia/bin/supervisor") .endswith("cap_net_admin,cap_sys_nice=eip")
    assert sh(emu, "systemctl is-active etcd") == "active"
    assert sh(emu, "readlink /opt/theia/current").startswith("releases/runtime-")
    # Mender's own directory and single-file, and ours. None that lays one package alone, or a whole base: neither has a way back.
    has = set(sh(emu, "ls /usr/share/mender/modules/v3").split())
    assert {"ivx-bundle", "theia-release", "theia-swp"} <= has and not {"rpm", "rootfs-image"} & has, has


def test_provision_starts_the_base(emu):
    ident = pki.provision(emu)
    assert ident.startswith("ivx-emu-")
    subj = sh(emu, "openssl x509 -in /etc/theia/pki/device.crt -noout -ext subjectAltName")
    assert f"URI:theia:rig:{ident}" in subj
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        p = pids(emu)
        if all(p.get(s) for s in STARTED):
            break
        time.sleep(2)
    missing = [s for s in STARTED if not p.get(s)]
    assert not missing, f"not running: {missing}\n" + \
        sh(emu, "journalctl -u theia-supervisor -b --no-pager | tail -40")


def test_base_stays_up(emu):
    before = pids(emu)
    time.sleep(15)
    after = pids(emu)
    restarted = [s for s in STARTED if before.get(s) != after.get(s)]
    assert not restarted, f"restarted: {restarted}"
    assert sh(emu, "systemctl is-active theia-supervisor") == "active"


COM = "127.0.0.1:17700"      # the guest's com (7700), forwarded by the VM


def com_call(method, cert=None):
    """One unary com call over TLS, raw bytes in and out (no stubs needed for an empty
    request). cert: (role, cn) of a tool certificate from the emulator CA, or None."""
    import grpc
    ca = pki.ensure_ca().read_bytes()
    if cert:
        key, crt, _ = pki.client_cert(*cert)
        creds = grpc.ssl_channel_credentials(ca, key.read_bytes(), crt.read_bytes())
    else:
        creds = grpc.ssl_channel_credentials(ca)
    with grpc.secure_channel(COM, creds, options=[("grpc.ssl_target_name_override", "localhost")]) as ch:
        f = ch.unary_unary(method, request_serializer=lambda b: b, response_deserializer=lambda b: b)
        return f(b"", timeout=10)


def test_com_serves_mutual_tls(emu):
    import grpc
    # A tool with the fleet's certificate (role operator) may list the machines.
    assert com_call("/services.com.SupervisorView/ListMachines", cert=("operator", "emu-operator"))
    # Without a client certificate the call never reaches com.
    with pytest.raises(grpc.RpcError) as e:
        com_call("/services.com.SupervisorView/ListMachines")
    assert e.value.code() in (grpc.StatusCode.UNAVAILABLE, grpc.StatusCode.UNAUTHENTICATED), e.value


@pytest.fixture(scope="module")
def mender():
    try:
        m = fleet.Mender()
        m.artifacts()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no local Mender server: {e}")
    return m


@pytest.fixture(scope="module")
def device(emu, mender):
    """The guest's Mender device, accepted (the agent's authentication set)."""
    assert sh(emu, "systemctl is-active mender-authd mender-updated").split() == ["active", "active"]
    mac = sh(emu, "cat /sys/class/net/eth0/address")
    dev = mender.wait_device(mac=mac)
    mender.accept(dev)
    deadline = time.monotonic() + 120
    while mender.status(dev["id"]) != "accepted" and time.monotonic() < deadline:
        time.sleep(3)
    return dev["id"]


def test_agent_enrolls(mender, device):
    assert mender.status(device) == "accepted"
    deadline = time.monotonic() + 180
    inv = {}
    while time.monotonic() < deadline:
        inv = mender.inventory(device)
        if inv.get("device_type"):
            break
        time.sleep(5)
    assert inv.get("device_type") == "ivx-emu", inv


LAUNCHER = "ivx-side-launcher-1.0-ivx1"   # artifacts/launcher-1.0-ivx1.mender, uploaded


def test_side_package_through_the_agent(emu, mender, device):
    """A side package (the AGL launcher, as an rpm artifact) installed by the agent."""
    if LAUNCHER not in [a["name"] for a in mender.artifacts()]:
        pytest.skip(f"artifact {LAUNCHER} not uploaded (python -m ivxemu.fleet upload ...)")
    emu.exec("rpm -q launcher && rpm -e launcher")          # a clean start on a kept guest
    # forced: a kept guest may already report this artifact (rpm -e does not tell Mender)
    dep = mender.deploy(LAUNCHER, [device], force=True)
    devs = mender.wait_deployment(dep, timeout=600)
    d = next(x for x in devs if x["id"] == device)
    assert d["status"] == "success", (d["status"], mender.device_log(dep, device) if d.get("log") else "")
    assert sh(emu, "rpm -q --qf '%{VERSION}-%{RELEASE}' launcher").endswith(".ivx1.0"), \
        sh(emu, "rpm -q launcher")
    # Its package enables and starts its unit; the System UI activates its window.
    deadline = time.monotonic() + 30
    while not sh(emu, "pidof launcher") and time.monotonic() < deadline:
        time.sleep(1)
    assert sh(emu, "pidof launcher"), sh(emu, "journalctl -u launcher -b --no-pager | tail -20")
    assert "ivx-system-ui: launcher activated" in sh(emu, "journalctl -b -u ivx-system-ui --no-pager")
    # Leave the guest as found (the other tests expect the bare shell): removing the
    # package stops its unit.
    emu.exec("rpm -e launcher", check=True)
    deadline = time.monotonic() + 30
    while sh(emu, "pidof launcher") and time.monotonic() < deadline:
        time.sleep(1)
    assert not sh(emu, "pidof launcher")
