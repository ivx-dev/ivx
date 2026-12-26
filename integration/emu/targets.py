"""Where a case runs: a throwaway emulator VM of a named image build, or the bench board by address.

A case only calls the target's exec/put/get; the ssh options are the target's (the emulator's guest takes root with no
password and no key, the AGL demo image's development setting; a later image with a key is a target option, never a
case change)."""
import fcntl
import hashlib
import os
import shutil
import socket
import subprocess
import time

from ivxemu import shell
from ivxemu import vm as ivm

HERE = os.path.dirname(os.path.abspath(__file__))

SLOTS = 8                 # PORTS.md: slot N takes ssh 2240+N and the gateway link 4090+N
SSH_BASE, GATEWAY_BASE = 2240, 4090


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def git_rev(path, own=None):
    """HEAD, "+modified" when tracked files differ (and, for own, a subdirectory, when any file in it is new)."""
    try:
        rev = subprocess.run(["git", "-C", path, "rev-parse", "HEAD"], capture_output=True, text=True,
                             check=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", path, "status", "--porcelain", "--untracked-files=no"],
                               capture_output=True, text=True).stdout.strip()
        if own:
            dirty += subprocess.run(["git", "-C", path, "status", "--porcelain", "--", own],
                                    capture_output=True, text=True).stdout.strip()
        return rev + ("+modified" if dirty else "")
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "unknown"


ELF_MACHINES = {0x3E: "x86_64", 0xB7: "aarch64", 0x28: "arm", 0x03: "i686"}


def elf_machine(path):
    """The machine an ELF program is built for, in uname -m's words; None for anything else (a script, data)."""
    try:
        with open(path, "rb") as f:
            head = f.read(20)
    except OSError:
        return None
    if len(head) < 20 or head[:4] != b"\x7fELF":
        return None
    order = "little" if head[5] == 1 else "big"
    return ELF_MACHINES.get(int.from_bytes(head[18:20], order), f"machine 0x{int.from_bytes(head[18:20], order):x}")


def pointer_at(x, y, w, h):
    """QMP's events that put an absolute pointer at pixel (x, y) of a w x h display: each axis runs 0 to 0x7fff
    over the display, both ends included."""
    def axis(v, n):
        return max(0, min(0x7fff, round(v * 0x7fff / max(1, n - 1))))
    return [{"type": "abs", "data": {"axis": "x", "value": axis(x, w)}},
            {"type": "abs", "data": {"axis": "y", "value": axis(y, h)}}]


class NotRunnable(Exception):
    """The target could not be brought up: every case it would run is NOT_RUN with this reason."""


class Target:
    kind = "?"
    name = "?"
    ssh_opts = []
    dest = ""

    def ssh(self, rec, command, timeout=60.0, stdin=None, binary_out=False):
        return rec.run("target", ["ssh", "-S", "none", *self.ssh_opts, self.dest, command], timeout=timeout, stdin=stdin,
                       binary_out=binary_out)

    def put(self, rec, local, remote, mode="0755"):
        with open(local, "rb") as f:
            data = f.read()
        return self.ssh(rec, f"cat > {remote} && chmod {mode} {remote}", stdin=data)

    def get(self, rec, remote, local, timeout=60.0):
        rc, out, err = self.ssh(rec, f"cat {remote}", timeout=timeout, binary_out=True)
        if rc == 0:
            with open(local, "wb") as f:
                f.write(out)
        return rc

    def screen(self, rec, name):
        return None

    def press(self, rec, x, y, hold=0.08):
        """A press and release at (x, y) of the display. None: this target has no pointer the rig can move."""
        return None

    unplaced = {}

    def speaker_mark(self, rec=None):
        """None: this target records no sound card."""
        return None

    def describe(self):
        return {"kind": self.kind, "name": self.name}


class BoardTarget(Target):
    """The bench board by address: normal host-key checking (accepted on first use), the person's ssh set-up."""
    kind = "board"

    def __init__(self, dest):
        self.dest = dest
        self.name = f"board:{dest}"
        self.ssh_opts = ["-o", "StrictHostKeyChecking=accept-new", "-o", "BatchMode=yes",
                         "-o", "ConnectTimeout=8"]

    def boot(self, rec, boot_n):
        rc, out, err = self.ssh(rec, "uname -a; cat /etc/os-release | head -3", timeout=20)
        if rc != 0:
            raise NotRunnable(f"board {self.dest} does not answer over ssh (exit {rc}): {err.strip()[:200]}")
        rec.note("host", f"board boot {boot_n}: no reboot; the board as it runs")

    def finish(self, rec, keep_to=None):
        return None

    # The board's sound: what its default sink plays, recorded from that sink's monitor in the target (pw-record,
    # a passive tap: no null sink, nothing changed on the board). The level there is before the sink's own volume;
    # the ratios a case judges are the same.
    REC = ("export PIPEWIRE_RUNTIME_DIR=/run/pipewire; "
           "S=$(wpctl inspect @DEFAULT_AUDIO_SINK@ | sed -n 's/.*node.name = \"\\(.*\\)\"/\\1/p'); "
           "F=$(mktemp /tmp/ivx-sitl-rec-XXXXXX.wav); "
           "nohup pw-record --target \"$S\" -P '{ stream.capture.sink = true }' --rate 44100 --channels 2 "
           "--format s16 \"$F\" >/dev/null 2>&1 & P=$!; sleep 0.5; "
           "kill -0 $P && echo \"$P $F $S\"")

    def speaker_mark(self, rec=None):
        """A recording of the default sink's monitor, started now: {pid, file, sink}, or None if it did not start."""
        if rec is None:
            return None
        rc, out, err = self.ssh(rec, self.REC, timeout=20)
        parts = out.split()
        if rc != 0 or len(parts) < 3:
            rec.note("target", f"no recording of the sink's monitor (exit {rc}): {err.strip()[:200]}")
            return None
        rec.note("target", f"recording {parts[2]}'s monitor into {parts[1]} (pid {parts[0]})")
        return {"pid": parts[0], "file": parts[1], "sink": parts[2]}

    def speaker_since(self, rec, mark, name="speaker.wav"):
        """Stop the recording MARK started and bring its WAV here as NAME."""
        if not mark:
            return None
        pid, f = mark["pid"], mark["file"]
        self.ssh(rec, f"kill -INT {pid}; for i in $(seq 50); do kill -0 {pid} 2>/dev/null || break; sleep 0.1; done",
                 timeout=20)
        out = rec.path(name)
        rc = self.get(rec, f, out)
        self.ssh(rec, f"rm -f {f}", timeout=20)
        if rc != 0:
            rec.note("target", f"the recording {f} could not be fetched (exit {rc})")
            return None
        rec.note("target", f"{name}: the board's {mark['sink']} monitor")
        return out


def resolve_image(name, deploy):
    """The image by build name: <deploy>/<name>.wic.vmdk, its real file (a short name is a link to a stamped
    build: the stamped name is recorded), the kernel built beside it."""
    if not deploy:
        raise NotRunnable("where the image builds are is not set: IVX_DEPLOY (environment or integration/emu/local.env) or --deploy")
    vmdk = os.path.join(deploy, name + ".wic.vmdk")
    if not os.path.exists(vmdk):
        raise NotRunnable(f"image {name!r} not found as {vmdk}")
    real = os.path.realpath(vmdk)
    kernel = os.path.realpath(os.path.join(deploy, "bzImage-qemux86-64.bin"))
    if not os.path.exists(kernel):
        raise NotRunnable(f"no kernel beside the image ({kernel})")
    return {"name": os.path.basename(real)[:-len(".wic.vmdk")], "asked": name, "vmdk": real,
            "kernel": kernel, "kernel_sha256": sha256(kernel)}


def take_slot(lock_dir):
    """A free slot: its lock held for the run, its ports not listening on 127.0.0.1."""
    os.makedirs(lock_dir, exist_ok=True)
    for n in range(SLOTS):
        f = open(os.path.join(lock_dir, f"slot-{n}.lock"), "w")
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            continue
        if all(port_free(p) for p in (SSH_BASE + n, GATEWAY_BASE + n)):
            return n, f
        f.close()
    raise NotRunnable(f"no free slot of {SLOTS} (PORTS.md)")


def port_free(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


class VmTarget(Target):
    """Its own QEMU per boot through the emulator's own library (ivxemu.vm, used, not copied): a fresh qcow2 overlay
    over the image (read only, never written), headless, the sound card written to speaker.wav, the slot's ssh port,
    no forwards and no dials, the gateway link on the slot's port where nothing listens. The shared ivxemu.service
    and its run directory are never touched."""
    kind = "vm"

    # A rig's guest asks no Mender server to take it: each start has a new key, and each was one more request on the
    # server of this machine, beside the car's own.
    NO_FLEET = " systemd.mask=mender-authd.service"

    def __init__(self, image, run_root, maps=""):
        self.image = image
        self.maps = maps                # a local folder (README, "The maps"), or ""
        self.name = f"vm:{image['name']}"
        self.run_root = run_root
        self.slot, self._slot_lock = take_slot(os.path.join(os.path.dirname(run_root), "slots"))
        self.port = SSH_BASE + self.slot
        self.dest = "root@127.0.0.1"
        self.ssh_opts = [*shell.login(), "-p", str(self.port), "-o", "StrictHostKeyChecking=no",
                         "-o", "UserKnownHostsFile=/dev/null", "-o", "LogLevel=ERROR",
                         "-o", "ConnectTimeout=5", "-o", "BatchMode=yes"]
        self._ivm = ivm
        self.vm = None
        self.run_dir = None

    def describe(self):
        return {"kind": self.kind, "name": self.name, "image": self.image, "slot": self.slot,
                "ssh_port": self.port, "emulator": "integration/emu/ivxemu",
                "emulator_commit": git_rev(HERE, own="ivxemu")}

    def boot(self, rec, boot_n, timeout=240):
        self._moved = False
        self.run_dir = os.path.join(self.run_root, f"boot-{boot_n}")
        os.makedirs(self.run_dir, exist_ok=True)
        cfg = self._ivm.VmConfig(image=self.image["vmdk"], kernel=self.image["kernel"], run_dir=self.run_dir,
                                 ssh_port=self.port, forwards={}, dial_ports={},
                                 flexgw_port=GATEWAY_BASE + self.slot, display="none", gpu="virtio-vga",
                                 audio="wav", maps=os.path.join(self.maps, "ivx-maps.img") if self.maps else "")
        cfg.append += self.NO_FLEET
        rc, _, err = rec.run("host", ["qemu-img", "create", "-q", "-f", "qcow2", "-F", "vmdk", "-b",
                                      self.image["vmdk"], cfg.overlay])
        if rc != 0:
            raise NotRunnable(f"qemu-img could not make the overlay: {err.strip()[:200]}")
        events = open(os.path.join(self.run_dir, "vm-events.jsonl"), "a")

        def emit(source, kind, detail):
            if source != "serial":
                import json
                events.write(json.dumps({"t": round(time.time(), 3), "source": source, "kind": kind,
                                         "detail": detail}) + "\n")
                events.flush()

        self.vm = self._ivm.Vm(cfg, emit)
        rec.note("host", "qemu: " + " ".join(self.vm.command_line()))
        self.vm.start(fresh=False)
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            if self.vm.proc.poll() is not None:
                raise NotRunnable(f"QEMU exited ({self.vm.proc.returncode}) before the guest answered; "
                                  f"see {self.run_dir}/qemu.log")
            if self.vm.ssh_ready():
                break
            time.sleep(1)
        else:
            raise NotRunnable(f"no ssh from the guest within {timeout}s")
        rec.note("host", f"ssh answered after {time.monotonic() - t0:.1f}s on port {self.port}")
        rc, out, _ = self.ssh(rec, "systemctl is-system-running --wait", timeout=180)
        rec.note("target", f"system state: {out.strip()} (exit {rc})")

    def speaker_mark(self, rec=None):
        """Where the recorded sound card stands now (bytes); QEMU writes only while the guest's card plays."""
        p = self.vm.cfg.speaker_wav
        return os.path.getsize(p) if os.path.exists(p) else 0

    def speaker_since(self, rec, mark, name="speaker.wav"):
        """What the sound card played since mark, as a WAV of its own. QEMU fills in its header's sizes only when
        it closes the file, so the format is read from its header and the data taken as it stands."""
        import struct
        import wave
        p = self.vm.cfg.speaker_wav
        with open(p, "rb") as f:
            head = f.read(44)
            if len(head) < 44 or head[:4] != b"RIFF" or head[12:16] != b"fmt ":
                rec.note("host", f"speaker.wav has no WAV header ({len(head)} bytes)")
                return None
            channels, rate = struct.unpack("<HI", head[22:28])
            bits = struct.unpack("<H", head[34:36])[0]
            f.seek(max(mark, 44))
            data = f.read()
        frame = channels * bits // 8
        data = data[:len(data) // frame * frame]
        out = rec.path(name)
        with wave.open(out, "wb") as w:
            w.setnchannels(channels)
            w.setsampwidth(bits // 8)
            w.setframerate(rate)
            w.writeframes(data)
        rec.note("host", f"{name}: {len(data) // frame} frames at {rate} Hz x{channels}, from byte {max(mark, 44)}")
        return out

    FIRST_REST, RESTS = 1.0, 0.2    # s between the pointer's arrival and the press: its first of a boot, and after
    _moved = False

    def press(self, rec, x, y, hold=0.08):
        """A press and release at (x, y) of the guest's display, by QEMU's own pointer events on the guest's USB
        tablet: the device the window's mouse moves when a person sits there. No hand, and it says so."""
        w, h = self.vm.cfg.display_size
        if not (0 <= x < w and 0 <= y < h):
            raise ValueError(f"({x}, {y}) is not on the {w}x{h} display")
        q = self.vm._q()            # the emulator library keeps no pointer of its own
        # The pointer goes there first and rests, as a hand's does: a press 50 ms after the first motion of a
        # pointer that never moved in this boot is lost (2 of 2 boots of 20261224210027); a second after it, it
        # takes (README, "A press").
        rest = self.RESTS if self._moved else self.FIRST_REST
        q.command("input-send-event", events=pointer_at(x, y, w, h))
        self._moved = True
        time.sleep(rest)
        q.command("input-send-event", events=[{"type": "btn", "data": {"down": True, "button": "left"}}])
        time.sleep(hold)
        q.command("input-send-event", events=[{"type": "btn", "data": {"down": False, "button": "left"}}])
        rec.note("host", f"pointer put at ({x}, {y}) of {w}x{h}, pressed {rest:g} s later for {hold:g} s "
                         f"(QMP input-send-event, no hand)")
        return True

    def screen(self, rec, name):
        try:
            w, h, fmt, data = self.vm.screenshot()
        except Exception as e:      # noqa: BLE001 (evidence only: a failed screenshot is noted, not fatal)
            rec.note("host", f"screenshot failed: {e}")
            return None
        path = rec.write(f"{name}.{fmt}", data)
        rec.note("host", f"screenshot {w}x{h} {fmt} -> {os.path.basename(path)}")
        return path

    def finish(self, rec, keep_to=None):
        """Stop the VM (QMP quit, then kill) and remove its run directory; the overlay moves to keep_to first when a
        failure needs it. Returns the kept overlay's path or None."""
        kept = None
        if self.vm:
            self.vm.stop(timeout=15)
            rec.note("host", f"VM stopped (exit {self.vm.proc.returncode if self.vm.proc else '-'})")
        if self.run_dir and os.path.isdir(self.run_dir):
            if keep_to:
                os.makedirs(keep_to, exist_ok=True)
                kept = os.path.join(keep_to, "disk.qcow2")
                shutil.move(self.vm.cfg.overlay, kept)
            for f in ("qemu.log", "serial.log", "vm-events.jsonl"):
                p = os.path.join(self.run_dir, f)
                if os.path.exists(p):
                    shutil.copy(p, rec.path(f"host-{f}"))
            shutil.rmtree(self.run_dir)
        self.vm, self.run_dir = None, None
        return kept
