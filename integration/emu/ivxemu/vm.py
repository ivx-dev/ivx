"""ivxemu.vm: the emulator's QEMU process.

The guest display is QEMU's own window (GTK, virgl), as the Android Emulator's main
window is its own; the control panel is a separate window of signals. The disk is a
qcow2 overlay on the base image, so a fresh start is a pristine image and snapshots
are possible. The guest's serial console goes to a file the service follows.
"""
import base64
import hashlib
import os
import shutil
import signal
import socket
import subprocess
import threading
import time
from dataclasses import dataclass, field

from .places import place
from .qmp import Qmp, QmpError

VM_DIR = place("IVXEMU_VM", "vm")


def time_zone(link="/etc/localtime"):
    """This machine's time zone by name, "" when it does not say: every guest has it."""
    _, found, name = os.path.realpath(link).partition("/zoneinfo/")
    return name if found and name.replace("/", "").replace("_", "").replace("-", "").replace("+", "").isalnum() else ""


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
    accel: str = "kvm"                              # "tcg": without KVM, slow, no times count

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
        cpu = ["-accel", "tcg,thread=multi", "-cpu", "max"] if c.accel == "tcg" else ["-enable-kvm", "-cpu", "host"]
        a = [c.qemu, "-name", c.name, *cpu, "-machine", "q35",
             "-smp", str(c.cpus), "-m", str(c.memory_mb),
             "-kernel", c.kernel, "-append", f"{c.append}{zone_argument(c.zone)} video={c.display_output}:{w}x{h}@{c.display_hz}",
             "-drive", f"file={c.overlay},if=virtio,format=qcow2",
             "-device", f"{c.gpu},xres={w},yres={h}", "-display", c.display,
             "-device", "qemu-xhci", "-device", "usb-tablet", "-device", "usb-kbd"]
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
                  "-device", f"{'hda-duplex' if c.mic else 'hda-output'},audiodev=snd0"]
        elif c.audio == "silent":
            a += ["-audiodev", "none,id=snd0", "-device", "ich9-intel-hda", "-device", "hda-output,audiodev=snd0"]
        a += ["-device", "virtio-serial-pci,id=vser0",
              "-chardev", (f"socket,id=flexgw,path={c.flexgw_path},reconnect=1" if c.flexgw_path else
                           f"socket,id=flexgw,host=127.0.0.1,port={c.flexgw_port},reconnect=1"),
              "-device", "virtserialport,bus=vser0.0,chardev=flexgw,id=flexgwport,name=org.ivx.flexgw.0"]
        fwd = "".join(f",hostfwd=tcp:127.0.0.1:{h}-:{g}" for h, g in c.forwards.items())
        a += ["-netdev", f"user,id=net0,hostfwd=tcp:127.0.0.1:{c.ssh_port}-:22{fwd}",
              "-device", f"virtio-net-pci,netdev=net0,mac={c.address}",
              "-object", "rng-random,filename=/dev/urandom,id=rng0",
              "-device", "virtio-rng-pci,rng=rng0",
              "-serial", f"file:{c.serial_log}",
              "-qmp", f"unix:{c.qmp_path},server,nowait"]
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
            for p in (c.qmp_path, c.serial_log):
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

    def _attach(self, proc):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and proc.poll() is None:
            if os.path.exists(self.cfg.qmp_path):
                try:
                    q = Qmp(self.cfg.qmp_path, on_event=self._qmp_event)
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
        r = subprocess.run([ssh, "-q", "-S", "none", "-p", str(self.cfg.ssh_port),
                            "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
                            "-o", "ConnectTimeout=5", "-o", "BatchMode=yes",
                            "root@127.0.0.1", command],
                           capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
