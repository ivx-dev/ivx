"""ivxemu.vm: the emulator's QEMU process.

The guest's display is QEMU's own window (GTK, virgl), or, with cfg.window, none of QEMU's: the guest keeps the graphics
card and its picture goes to whoever connects to a socket in the run directory (ivxemu.window draws it). The disk is a
qcow2 overlay on the base image, so a fresh start is a pristine image and snapshots
are possible. The guest's serial console goes to a file the service follows.
"""
import base64
import datetime
import hashlib
import ipaddress
import os
import shutil
import signal
import socket
import subprocess
import threading
import time
from dataclasses import dataclass, field

from . import shell
from .places import place
from .qmp import Qmp, QmpError

VM_DIR = place("IVXEMU_VM", "vm")


def time_zone(link="/etc/localtime"):
    """This machine's time zone by name, "" when it does not say: every guest has it."""
    _, found, name = os.path.realpath(link).partition("/zoneinfo/")
    return name if found and name.replace("/", "").replace("_", "").replace("-", "").replace("+", "").isalnum() else ""


def rtc_base(text=None):
    """The guest's hardware clock at its start, for a test of a cold start without a clock (a Pi has none): IVXEMU_RTC_BASE,
    an ISO date or date and time in UTC ("2026-01-01", "2026-01-01T06:00:00"), or with its offset, then turned into UTC
    ("2026-01-01T06:00:00+02:00" is 04:00). "": QEMU's own, this machine's time. Anything
    else is refused, so that a test never runs believing it set a clock it did not."""
    text = os.environ.get("IVXEMU_RTC_BASE", "") if text is None else text
    if not text:
        return ""
    try:
        at = datetime.datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text)  # 3.10 knows no Z
    except ValueError:
        raise SystemExit(f"ivxemu: IVXEMU_RTC_BASE {text!r} is not an ISO date") from None
    if at.tzinfo is not None:
        at = at.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return at.isoformat(timespec="seconds")


@dataclass
class VmConfig:
    image: str = f"{VM_DIR}/ivx-emu.wic"            # base image (raw .wic), never written
    kernel: str = f"{VM_DIR}/bzImage-ivx-emu.bin"
    append: str = ("root=/dev/vda2 rw rootwait console=ttyS0,115200n8 net.ifnames=0 ip=dhcp "
                   "tsc=reliable no_timer_check")     # + video=<output>:<W>x<H>@<Hz> from the display
    # The console display, the same numbers as the image's IVX_DISPLAY_* (weston-ini-conf):
    # the virtio-gpu offers it, the kernel starts in it, the compositor keeps it.
    display_output: str = "Virtual-1"
    display_size: tuple = (1280, 400)
    display_hz: int = 60
    run_dir: str = f"{VM_DIR}/run"                  # overlay, qmp socket, serial log
    memory_mb: int = 4096
    cpus: int = 4
    ssh_port: int = 2222                            # host port forwarded to the guest's 22
    # host ports forwarded to guest services (127.0.0.1 only): Theia com's gRPC (mTLS),
    # the KUKSA Databroker (VSS readback)
    forwards: dict = field(default_factory=lambda: {17700: 7700, 15555: 55555, 14014: 4014})
    dial_ports: dict = field(default_factory=lambda: {"left": 4011, "right": 4012})
    # One address of this machine at which a station reaches the guest's com (7700), as it reaches a board's: the
    # guest's 7700 at that address's 7700 (com_host). Empty: none; every other forward stays on 127.0.0.1.
    com_host: str = ""
    # the FlexRay gateway stand-in's link: virtio-serial port org.ivx.flexgw.0 in the guest,
    # the service's socket on the host (as the Android Emulator's "car" pipe to the VHAL)
    flexgw_port: int = 4013
    flexgw_path: str = ""                           # a socket file instead of the port
    display: str = "gtk,gl=on,zoom-to-fit=off"      # "none" for a headless run (CI)
    gpu: str = "virtio-vga-gl"                      # with display none: virtio-vga
    qemu: str = "qemu-system-x86_64"
    # The guest's sound card (an HDA line out): "wav" writes what it plays to
    # run/speaker.wav (levels measured from outside the guest); "host": this machine's
    # speaker, and with mic its microphone (PulseAudio, the server of the environment);
    # "silent": the card, and nobody hears it; "none": no card.
    audio: str = "wav"
    mic: bool = False
    # What the guest is called on this machine. PulseAudio remembers a stream's volume, mute and device by this name, for
    # all that have it: a guest whose sound somebody may change has another name than the one that is shown.
    name: str = "ivx-emu"
    # The guest's /etc/localtime, by name, for every process in it; its hardware clock stays in UTC. "": the image's own.
    zone: str = field(default_factory=time_zone)
    # The guest's network address, by which the Mender server tells one device from another. "": one of this run
    # directory's own, the same at every start of it. (QEMU gives every guest the same.)
    mac: str = ""
    # A disk with the navigation's maps (a raw image whose file system is labelled ivx-maps), read only. "": none.
    maps: str = ""
    # The bundle that demo.start lays on the disk at its first start (ivxemu.software), its .mender. "": the image has its application.
    bundle: str = ""
    # An image of a zone that makes Theia's key: its certificate is signed by this machine's own CA (ivxemu.pki), when asked for alone.
    local_ca: bool = False
    # A picture for ivxemu.window: RFB (VNC) on a socket file of the run directory, on no port, and a second monitor, so that the
    # window and the commands (demo dial, demo stop) do not wait for each other: a monitor talks with one at a time.
    window: bool = False
    accel: str = "kvm"                              # "tcg": without KVM, slow, no times count
    # The guest's hardware clock at its start (rtc_base, IVXEMU_RTC_BASE), running from there only while the guest runs. "": this
    # machine's time, as QEMU gives it. Off unless asked: for a cold start's test with an old clock.
    rtc: str = field(default_factory=rtc_base)
    # The guest's logs (/data/ivx-log) copied to the run directory's logs/ while it runs, about every 10 s, over its ssh
    # (ivxemu.logcopy): its kernel mounts no share. The copy stays when the guest is off.
    logs: bool = True

    @property
    def address(self):
        own = hashlib.sha256(os.path.realpath(self.run_dir).encode()).digest()
        return self.mac or "52:54:00:" + ":".join(f"{b:02x}" for b in own[:3])

    @property
    def overlay(self):
        return os.path.join(self.run_dir, "disk.qcow2")

    @property
    def qmp_path(self):
        return os.path.join(self.run_dir, "qmp.sock")

    @property
    def screen_path(self):
        return os.path.join(self.run_dir, "screen.sock")

    @property
    def window_qmp_path(self):
        return os.path.join(self.run_dir, "window-qmp.sock")

    @property
    def speaker_wav(self):
        return os.path.join(self.run_dir, "speaker.wav")

    @property
    def serial_log(self):
        return os.path.join(self.run_dir, "serial.log")


def zone_argument(zone):
    """For the kernel's command line: systemd-tmpfiles makes the link before any service starts. (By SMBIOS the image's
    kernel would not pass it on.)"""
    if not zone:
        return ""
    line = base64.b64encode(f"L+ /etc/localtime - - - - ../usr/share/zoneinfo/{zone}\n".encode()).decode()
    return f" systemd.set_credential_binary=tmpfiles.extra:{line}"


class Adopted:
    """As much of a Popen as Vm needs, of a process that is not this one's child."""
    def __init__(self, pid):
        self.pid = pid

    def poll(self):
        try:
            with open(f"/proc/{self.pid}/stat") as f:
                return 0 if f.read().rpartition(")")[2].split()[0] == "Z" else None
        except OSError:
            return 0

    def wait(self, timeout=None):
        end = None if timeout is None else time.monotonic() + timeout
        while self.poll() is None:
            if end is not None and time.monotonic() > end:
                raise subprocess.TimeoutExpired("qemu", timeout)
            time.sleep(0.2)
        return 0


COM_PORT = 7700                                     # Theia com's gRPC (mTLS) in the guest


def com_host(address):
    """The address for the guest's com, if it is one address of this machine's own; else ValueError with a sentence. Not
    every address (0.0.0.0, ::): the guest would be open on every network this machine is on. IPv4 alone: QEMU's user
    network forwards no other."""
    a = (address or "").strip()
    if not a:
        raise ValueError("com_host is empty: name the address of this machine at which the station reaches the guest")
    try:
        ip = ipaddress.ip_address(a)
    except ValueError:
        raise ValueError(f"com_host {a!r} is no address: name one, not a host name") from None
    if ip.is_unspecified:
        raise ValueError(f"com_host {a} is every address of this machine: name the one the station reaches")
    if ip.version != 4:
        raise ValueError(f"com_host {a}: QEMU's user network forwards IPv4 alone")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((a, 0))
        except OSError:
            raise ValueError(f"com_host {a} is not an address of this machine") from None
    return a


class Vm:
    def __init__(self, cfg: VmConfig, emit):
        self.cfg = cfg
        self.emit = emit            # emit(source, kind, detail_dict)
        self.proc = None
        self.qmp = None
        self.state = "off"          # off | starting | running | paused
        self.error = ""
        self.qmp_listeners = []     # fn(name, data) for every QMP event
        self._lock = threading.RLock()

    # ---- lifecycle ---------------------------------------------------------------
    def command_line(self):
        c = self.cfg
        w, h = c.display_size
        # With KVM the guest's kernel takes its wall clock from kvm-clock, which is this machine's time, and never reads the
        # hardware clock: an old clock asked for (rtc) is given without kvm-clock, so that the kernel reads it (claudia's
        # guest, 28 December 2026: with kvm-clock the zone saw today's date under -rtc base=2026-10-27).
        cpu = ["-accel", "tcg,thread=multi", "-cpu", "max"] if c.accel == "tcg" else ["-enable-kvm", "-cpu", "host,-kvmclock" if c.rtc else "host"]
        a = [c.qemu, "-name", c.name, *cpu, "-machine", "q35",
             "-smp", str(c.cpus), "-m", str(c.memory_mb),
             "-kernel", c.kernel, "-append", f"{c.append}{zone_argument(c.zone)} video={c.display_output}:{w}x{h}@{c.display_hz}",
             "-drive", f"file={c.overlay},if=virtio,format=qcow2",
             "-device", f"{c.gpu},xres={w},yres={h}", "-display", c.display,
             "-device", "qemu-xhci", "-device", "usb-tablet", "-device", "usb-kbd"]
        if c.rtc:
            a += ["-rtc", f"base={c.rtc},clock=vm"]
        if c.maps:
            a += ["-drive", f"file={c.maps},if=virtio,format=raw,readonly=on"]
        for side, port in c.dial_ports.items():
            cid = "dial" + side[0].upper()
            a += ["-chardev", f"socket,id={cid},host=127.0.0.1,port={port},reconnect=1",
                  "-device", f"usb-redir,chardev={cid},id={cid}"]
        if c.audio == "wav":
            a += ["-audiodev", f"wav,id=snd0,path={c.speaker_wav}",
                  "-device", "ich9-intel-hda", "-device", "hda-output,audiodev=snd0"]
        elif c.audio == "host":
            # The guest's own samples, not mixed by QEMU: its mixer makes 44.1 kHz of 48 and a steady
            # tone then jumps every two seconds (measured: 10 to 15 in 21 s, 0 this way, also under load).
            a += ["-audiodev", "pa,id=snd0,out.mixing-engine=off,out.latency=60000,in.mixing-engine=off",
                  "-device", "ich9-intel-hda",
                  # QEMU before 7 (Ubuntu 22.04 has 6.2) counts what its sound card has sent as bytes/s * ns in 64 bits: past the
                  # end after 13 h 20 min of one stream, and it stands still. A microphone is listened to without an end, and
                  # it is the clock of the guest's sound: the car went deaf and mute (31 December 2026). Without its timer
                  # QEMU does not count so.
                  "-device", f"{'hda-duplex' if c.mic else 'hda-output'},audiodev=snd0,use-timer=off"]
        elif c.audio == "silent":
            a += ["-audiodev", "none,id=snd0", "-device", "ich9-intel-hda", "-device", "hda-output,audiodev=snd0"]
        a += ["-device", "virtio-serial-pci,id=vser0",
              "-chardev", (f"socket,id=flexgw,path={c.flexgw_path},reconnect=1" if c.flexgw_path else
                           f"socket,id=flexgw,host=127.0.0.1,port={c.flexgw_port},reconnect=1"),
              "-device", "virtserialport,bus=vser0.0,chardev=flexgw,id=flexgwport,name=org.ivx.flexgw.0"]
        fwd = "".join(f",hostfwd=tcp:127.0.0.1:{h}-:{g}" for h, g in c.forwards.items())
        if c.com_host:
            fwd += f",hostfwd=tcp:{com_host(c.com_host)}:{COM_PORT}-:{COM_PORT}"
        a += ["-netdev", f"user,id=net0,hostfwd=tcp:127.0.0.1:{c.ssh_port}-:22{fwd}",
              "-device", f"virtio-net-pci,netdev=net0,mac={c.address}",
              "-object", "rng-random,filename=/dev/urandom,id=rng0",
              "-device", "virtio-rng-pci,rng=rng0",
              "-serial", f"file:{c.serial_log}",
              "-qmp", f"unix:{c.qmp_path},server,nowait"]
        if c.window:
            a += ["-vnc", f"unix:{c.screen_path}", "-qmp", f"unix:{c.window_qmp_path},server,nowait"]
        return a

    def start(self, fresh=False):
        with self._lock:
            if self.proc and self.proc.poll() is None:
                raise RuntimeError("the VM is already running")
            c = self.cfg
            os.makedirs(c.run_dir, exist_ok=True)
            if fresh and os.path.exists(c.overlay):
                os.unlink(c.overlay)
            if not os.path.exists(c.overlay):
                subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2",
                                "-F", "vmdk" if c.image.endswith(".vmdk") else "raw",
                                "-b", os.path.abspath(c.image), c.overlay], check=True)
                os.chmod(c.overlay, 0o600)          # what is in a guest may be a key
                shutil.rmtree(os.path.join(c.run_dir, "unit"), ignore_errors=True)
            if shell.closed(c.image) and not os.path.exists(os.path.join(c.run_dir, "unit")):
                shell.give(c.overlay, c.run_dir, station=shell.of_a_fleet(c.image))    # a disk that never started: the guest lets in this machine's key for guests
            for p in (c.qmp_path, c.serial_log, c.screen_path, c.window_qmp_path):
                if os.path.exists(p):
                    os.unlink(p)
            open(c.serial_log, "w").close()
            log = open(os.path.join(c.run_dir, "qemu.log"), "w")
            self.proc = subprocess.Popen(self.command_line(), stdout=log, stderr=subprocess.STDOUT,
                                         start_new_session=True)
            self.state, self.error = "starting", ""
            self.emit("vm", "start", {"pid": self.proc.pid, "fresh": fresh, "overlay": c.overlay})
            threading.Thread(target=self._attach, args=(self.proc,), daemon=True, name="vm-attach").start()
            threading.Thread(target=self._follow_serial, args=(self.proc,), daemon=True, name="serial").start()

    def adopt(self, pid):
        """A guest that another process started, with cfg.window: this end has its monitor and its serial log, and does not
        end it by leaving."""
        with self._lock:
            self.proc = Adopted(pid)
            self.state, self.error = "starting", ""
            self.emit("vm", "adopt", {"pid": pid})
            threading.Thread(target=self._attach, args=(self.proc,), daemon=True, name="vm-attach").start()
            threading.Thread(target=self._follow_serial, args=(self.proc,), daemon=True, name="serial").start()

    def _attach(self, proc):
        monitor = self.cfg.window_qmp_path if self.cfg.window else self.cfg.qmp_path
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and proc.poll() is None:
            if os.path.exists(monitor):
                try:
                    q = Qmp(monitor, on_event=self._qmp_event)
                    ver = q.connect()
                    self.qmp = q
                    st = q.command("query-status")
                    self.state = "running" if st.get("running") else "paused"
                    self.emit("vm", "qmp", {"qemu": ver.get("qemu", {}), "status": st.get("status")})
                    break
                except (OSError, QmpError):
                    pass
            time.sleep(0.2)
        rc = proc.wait()
        if proc is self.proc:
            self.state, self.qmp = "off", None
            tail = ""
            try:
                with open(os.path.join(self.cfg.run_dir, "qemu.log")) as f:
                    tail = "".join([l for l in f.readlines() if "usb-redir" not in l][-3:]).strip()
            except OSError:
                pass
            self.emit("vm", "exit", {"code": rc, "qemu_log_tail": tail})

    def _qmp_event(self, name, data):
        if name == "STOP":
            self.state = "paused"
        elif name == "RESUME":
            self.state = "running"
        for fn in list(self.qmp_listeners):
            fn(name, data)
        self.emit("qmp", name.lower(), data)

    def _follow_serial(self, proc):
        path = self.cfg.serial_log
        with open(path, "rb") as f:
            buf = b""
            while True:
                chunk = f.read(65536)
                if chunk:
                    buf += chunk
                    *lines, buf = buf.split(b"\n")
                    for line in lines:
                        self.emit("serial", "line", {"text": line.decode("utf-8", "replace").rstrip("\r")})
                    continue
                if proc.poll() is not None:
                    return
                time.sleep(0.1)

    def stop(self, timeout=10):
        with self._lock:
            p = self.proc
            if not p or p.poll() is not None:
                return
            try:
                if self.qmp:
                    self.qmp.command("quit", timeout=5)
            except QmpError:
                pass
            try:
                p.wait(timeout)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()

    def _q(self):
        if not self.qmp:
            raise RuntimeError("the VM is not running")
        return self.qmp

    def key(self, qcode, down):
        """A key into the guest's own keyboard: no device of this machine is made or used."""
        self._q().command("input-send-event", timeout=5, events=[
            {"type": "key", "data": {"down": down, "key": {"type": "qcode", "data": qcode}}}])

    def pause(self):
        self._q().command("stop")

    def resume(self):
        self._q().command("cont")

    def reset(self):
        self._q().command("system_reset")
        self.emit("vm", "reset", {})

    def powerdown(self):
        self._q().command("system_powerdown")

    def save_snapshot(self, name):
        out = self._q().hmp(f"savevm {name}").strip()
        if out:
            raise RuntimeError(out)

    def load_snapshot(self, name):
        out = self._q().hmp(f"loadvm {name}").strip()
        if out:
            raise RuntimeError(out)

    def screenshot(self):
        """The guest's screen as (width, height, format, bytes).

        From the guest's compositor first (agl-screenshooter, PNG): QEMU 6.2 cannot read a
        virgl (GL) scanout. QMP screendump (PPM) when the compositor is not up (boot console).
        The emulator image runs agl-compositor with --debug, which is what authorizes capture."""
        if self.ssh_ready():
            rc, out, err = self.exec(
                "cd /tmp && rm -f agl-screenshot-*.png && XDG_RUNTIME_DIR=/run/user/1001 WAYLAND_DISPLAY=wayland-0 "
                "agl-screenshooter -a >/dev/null 2>&1; f=$(ls agl-screenshot-*.png 2>/dev/null | head -1); "
                "[ -n \"$f\" ] && base64 -w0 \"$f\" && rm -f \"$f\"", timeout=20)
            if rc == 0 and out:
                import base64
                import struct
                png = base64.b64decode(out)
                w, h = struct.unpack(">II", png[16:24])
                return w, h, "png", png
        w, h, ppm = self._screendump()
        return w, h, "ppm", ppm

    def _screendump(self):
        import tempfile
        with tempfile.TemporaryDirectory(dir=self.cfg.run_dir) as d:
            path = os.path.join(d, "screen.ppm")
            self._q().command("screendump", filename=path)
            data = open(path, "rb").read()
        # P6\n<w> <h>\n255\n
        fields = data.split(maxsplit=4)
        return int(fields[1]), int(fields[2]), data

    # ---- guest ---------------------------------------------------------------------
    def ssh_ready(self):
        if self.state not in ("running",):
            return False
        try:
            with socket.create_connection(("127.0.0.1", self.cfg.ssh_port), timeout=0.5) as s:
                s.settimeout(1.0)
                return s.recv(4).startswith(b"SSH-")
        except OSError:
            return False

    def exec(self, command, timeout=30.0):
        ssh = shutil.which("ssh")
        # -S none: a connection shared by the user's ssh settings may still be the guest's before this one.
        r = subprocess.run([ssh, "-q", *shell.alone(), "-p", str(self.cfg.ssh_port),
                            "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
                            "-o", "ConnectTimeout=5", "-o", "BatchMode=yes",
                            "root@127.0.0.1", command],
                           capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
