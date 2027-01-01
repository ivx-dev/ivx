"""ivxemu.demo: the IVX image in a window, to show it to a person. One command starts it, one ends it.

    integration/emu/demo start [--fresh] [--bundle FILE] [--full-screen]     the emulator's window (ivxemu/window.py), and the guest in it
    integration/emu/demo window         the window again, to a guest that runs without one (start --headless)
    integration/emu/demo key [< FILE]   Nina's key: typed or pasted here, not shown, kept in the guest only
    integration/emu/demo say "..."      a sentence to Nina, typed: when speaking does not work
    integration/emu/demo crash          the radio's process is killed: it comes back by itself
    integration/emu/demo car driving    or parked, or ready: what the car is said to do. The panel's gear does not say it
    integration/emu/demo dial right forward 3   or left; back, press: the car's dials, as its stand-in in the image has them
    integration/emu/demo car gpx FILE [SCENARIO] [--rate N]    a drive is played into the car's signals (ivxemu/README.md);
                                        and car gpx status | wait UNTIL | pause | resume | stop
    integration/emu/demo heard rear     or driver, passenger, unknown: whose words the next ones are taken for
    integration/emu/demo status
    integration/emu/demo stop           the guest ends, and her key with its disk

With nothing set this is the owner's guest. Not typed at a terminal, start and stop refuse it without --owner: an agent
sets IVXEMU_DEMO_RUN and IVXEMU_DEMO_PORT, both, to a run directory and a port of its own. IVXEMU_COM_HOST: one address of
this machine at which a station reaches the guest's com (7700), as it reaches a board's (vm.com_host); without it none.

A guest of its own beside the shared emulator: own run directory, own ports. Its software is the newest whole bundle, laid
at the first start on a base image by the unit's own update module (ivxemu/software.py); later starts go on with that disk,
--fresh begins anew, --bundle FILE takes another (FILE.mender or its folder). A whole image (--image) starts from
the image as it was built each time. The window takes the mouse as a finger, and closing it ends the guest; the owner's
guest is heard on this machine's speaker and hears the room by its microphone, unless --no-mic or its software has no
wake word (package nina-wake): one without it would listen to the room all the time. Any other guest is
silent unless --sound, and deaf unless --mic; PULSE_SINK and PULSE_SOURCE in the environment name other devices than
the desk's, and a guest with a PULSE_SINK has its sound there. stop ends the guest and removes what start made, but not a
disk with a laid bundle: what is in it stays, Nina's key too, until --fresh.
A guest that is not the owner's asks no update server: its update client (mender-authd, mender-updated) is masked on
its kernel's command line, unless --update-client (a guest that is to take an update); so is the owner's, with a bundle.

Images are looked for in the folder IVXEMU_IMAGES (each with its .manifest, and beside them the kernel, bzImage-qemux86-64.bin),
bundles in IVXEMU_BUNDLES: in the environment or in local.env, else images/ and bundles/ in IVXEMU_HOME (ivxemu/places.py).
--image, or IVXEMU_DEMO_IMAGE, names one image. --tcg runs without KVM and --headless without a window: to try it, not to show it.
The window needs PySide6 and gRPC (requirements.txt): a Python that has them, or, the first time, one made for it.
"""
import argparse
import fcntl
import getpass
import json
import os
import pathlib
import shlex
import signal
import socket
import subprocess
import sys
import threading
import time
import types
from dataclasses import asdict

from ivxemu import drive, logcopy, pki, player, shell, software
from ivxemu.places import place, settings
from ivxemu.qmp import Qmp, QmpError
from ivxemu.vm import Vm, VmConfig

RUN = place("IVXEMU_DEMO_RUN", "demo-run")
OWNERS_PORT = 2272
PORT = int(os.environ.get("IVXEMU_DEMO_PORT", OWNERS_PORT))     # the guest's ssh; a second demo needs its own, and its own run
KVM_CREATE_VM = 0xAE01
KEY = "/var/lib/nina/.config/fsttm/gemini.key"
ASK = "nina-car-try -sock /run/nina/core.sock"
CAR = "/etc/ivx/vehicle-standin"    # read again each time by the observer's stand-in, which tells State Management
# ivx-dials-standin in the emulator's image reads these keys (ivx-hmi dials/README.md). No other dial reaches the System UI.
DIAL = {("left", "back"): "f1", ("left", "press"): "f2", ("left", "forward"): "f3",
        ("right", "back"): "f5", ("right", "press"): "f6", ("right", "forward"): "f7"}
HEARD = "/etc/ivx/heard-from"       # read again by the audio service at each question of Nina's core; no file: the driver


# The update client of a guest that is not the owner's: masked from its first moment (ivx-controller, 25 December: a guest
# of an agent's asked the showing's Mender server from boot, 07:19 to 07:22, until it was stopped by hand), unless the guest
# is to take an update (--update-client). The owner's guest is not touched.
UPDATE_CLIENT = ("mender-authd.service", "mender-updated.service")
QUIET = " " + " ".join(f"systemd.mask={u}" for u in UPDATE_CLIENT)


def maps_disk(named=""):
    """The disk with the navigation's maps: the one named, or what this machine keeps for every start; "": it has none."""
    if named:
        return str(pathlib.Path(named).resolve(strict=True))
    kept = pathlib.Path(os.environ.get("IVX_MAPS") or pathlib.Path.home() / ".local/share/ivxemu/maps") / "ivx-maps.img"
    return str(kept.resolve()) if kept.exists() else ""


def config(image, run=RUN, headless=False, tcg=False, mic=False, sound=False, update_client=False, maps="", bundle="", no_gl=False, cpus=4):
    # No window of QEMU's own: ours draws the guest's screen. egl-headless keeps the graphics card for the guest all the same.
    # no_gl: the processor draws (virtio-vga), as in a headless guest, where the host's virglrenderer refuses the guest's GL.
    gl = not (headless or no_gl)
    display = "egl-headless" if gl else "none"
    quiet = {} if owners(run) and not bundle or update_client else {"append": VmConfig.append + QUIET}
    return VmConfig(image=str(image), kernel=str(pathlib.Path(image).parent / "bzImage-qemux86-64.bin"), **quiet,
                    run_dir=str(run), display=display, window=True, gpu="virtio-vga-gl" if gl else "virtio-vga", cpus=cpus,
                    ssh_port=PORT, forwards={}, dial_ports={}, flexgw_port=4199, mic=mic,
                    # Every guest that dials a port finds whoever listens there: each has its gateway's host end in its own
                    # run directory. The owner's has it for its window, which is the car there; without one it goes on as it was,
                    # and nobody listens at its port.
                    flexgw_path="" if owners(run) and headless else str(pathlib.Path(run) / "gw.sock"),
                    audio="host" if sound or mic else "silent", name="ivx-emu" if owners(run) else f"ivx-emu-{PORT}",
                    accel="tcg" if tcg else "kvm", maps=str(maps), bundle=str(bundle),
                    com_host=os.environ.get("IVXEMU_COM_HOST", ""))


def kvm_problem():
    """Why KVM cannot be used now, or "". VirtualBox and KVM cannot have the processor at the same time."""
    if subprocess.run(["pgrep", "-x", "VirtualBoxVM|VBoxHeadless"], capture_output=True).returncode == 0:
        return "a VirtualBox machine is running and has the processor's virtualization: shut it down first"
    try:
        with open("/dev/kvm", "rb+", buffering=0) as kvm:
            os.close(fcntl.ioctl(kvm, KVM_CREATE_VM, 0))
    except OSError as e:
        return f"KVM does not work here: {e.strerror}"
    return ""


def running(run=RUN):
    """The process id of the demo's guest, or 0. A number that another process has by now is not it."""
    try:
        pid = int((run / "pid").read_text())
        line = pathlib.Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except (OSError, ValueError):
        return 0
    return pid if str(run / "disk.qcow2").encode() in b" ".join(line) else 0


def owners(run=None, port=None):
    """Whether this is the guest that a person gets who sets nothing. Half an own guest (the directory or the port) is not
    an own one."""
    run, port = run or RUN, port or PORT
    default = place("IVXEMU_DEMO_RUN", "demo-run",
                    environ={k: v for k, v in os.environ.items() if k != "IVXEMU_DEMO_RUN"})
    return port == OWNERS_PORT or run.resolve() == default.resolve()


def which(run=RUN):
    """The running guest in words: its run directory, its image and since when it runs."""
    image = "an unknown image"
    try:
        with open(run / "disk.qcow2", "rb") as disk:    # the overlay's header names the image it lies on
            head = disk.read(20)
            at, size = int.from_bytes(head[8:16], "big"), int.from_bytes(head[16:20], "big")
            if head[:4] == b"QFI\xfb" and at and 0 < size < 1024:
                disk.seek(at)
                image = os.path.basename(disk.read(size).decode(errors="replace"))
    except OSError:
        pass
    since = time.strftime("%d %B %H:%M", time.localtime((run / "pid").stat().st_mtime))
    with_ = f" with {got['name']}" if (got := software.laid(run)) else ""
    return f"the guest in {run}, {image}{with_}, running since {since}"


def ssh(cfg):
    return ["ssh", "-q", *shell.alone(), "-p", str(cfg.ssh_port), "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
            "-o", "BatchMode=yes", "root@127.0.0.1"]


def give_key(cfg, key):
    """Nina's key goes to the guest on ssh's input: on no command line, in no file and no log of this machine."""
    if not key.strip() or len(key.split()) != 1:
        raise RuntimeError("that is not a key: nothing was changed")
    d = os.path.dirname(KEY)
    subprocess.run([*ssh(cfg), f"umask 077; mkdir -p {d} && cat > {KEY} && chown -R nina:nina {d} && "
                               "/opt/theia/bin/theia-tree restart nina_core"], input=key.strip().encode() + b"\n", check=True)


def car_command(state):
    """What the car is said to do: the one line that the observer's stand-in reads."""
    return f"sed -i 's/^car .*/car {state}/' {CAR} && grep '^car {state}$' {CAR}"


def ask_command(words):
    """A sentence to Nina, in the guest."""
    return f"{ASK} -wait 60s -ask {shlex.quote(words)}"      # its own 20 s are short when she first looks for her voice in vain


def say_car(cfg, state):
    r = subprocess.run([*ssh(cfg), car_command(state)], stdout=subprocess.DEVNULL)
    if r.returncode:
        raise RuntimeError(f"the guest was not told that the car is {state}")


def sh(cfg, script):
    """(its code, what it wrote): a script in the guest, given on ssh's input, so that none of its words is on a command line."""
    r = subprocess.run([*ssh(cfg), "sh -s"], input=script, capture_output=True, text=True, timeout=90)
    return r.returncode, r.stdout


def car_said(cfg):
    """What the guest is told of the car now: parked, driving, ready, or "-"."""
    said = sh(cfg, f"sed -n 's/^car //p' {CAR}")[1].split()
    return said[0] if len(said) == 1 and said[0] in drive.ENDS else "-"


class Guest:
    """What pki.provision needs of a guest, over ssh."""
    def __init__(self, vm):
        self.vm = vm

    def exec(self, command, check=False):
        rc, out, err = self.vm.exec(command, timeout=120)
        if check and rc:
            raise RuntimeError(f"in the guest: {command}: {err.strip()}")
        return types.SimpleNamespace(returncode=rc, stdout=out, stderr=err)

    def put_file(self, path, data, mode="644"):
        subprocess.run([*ssh(self.vm.cfg), f"cat > {path} && chmod {mode} {path}"], input=data, check=True)


def logged(words, unit):
    """The guest's command that finds these words since it was switched on: in the journal of a unit, or, since 28 December 2026, in
    the files of Theia's log service, whose lines begin with their time (UTC)."""
    return (f"journalctl -b -u {unit} --no-pager | grep -qF '{words}' || "
            "{ on=$(date -u -d @$(sed -n 's/^btime //p' /proc/stat) +%Y-%m-%dT%H:%M:%S); "
            f"find {logcopy.SOURCE} -name '*.log' -exec grep -hF '{words}' {{}} + | awk -v on=\"$on\" 'substr($0, 1, 19) >= on {{ f = 1 }} END {{ exit !f }}'; }}")


class Late(RuntimeError):
    """The guest runs, and something of it did not say in time that it is there."""


def wait(what, true, seconds, vm):
    end = time.monotonic() + seconds
    while not true():
        if vm.proc.poll() is not None:
            log = pathlib.Path(vm.cfg.run_dir, "qemu.log").read_text(errors="replace")
            raise RuntimeError(f"the guest ended: {log.strip()[-600:]}")
        if time.monotonic() > end:
            raise Late(f"no {what} after {seconds} s")
        time.sleep(0.5)


def start(cfg, vm=None, said=None, fresh=True, empty=False):
    """The guest as a person is to find it. vm: the one that its window made for it; said: who hears how far it is; not fresh: with the
    disk it had, as a car that is switched on again. With a bundle: a disk that has not just this one, whole, is made anew.
    empty: a base with nothing laid on it, which gets its first bundle from its update server."""
    run = pathlib.Path(cfg.run_dir)
    fresh = fresh or bool(cfg.bundle) and not has_laid(cfg)
    if running(run):
        return "the demo runs already"
    for f in (cfg.image, cfg.kernel):
        if not os.path.exists(f):
            raise RuntimeError(f"not there: {f}")
    if cfg.local_ca:
        shell.own_ca(cfg.image)                            # before anything starts
    if cfg.accel == "kvm" and (why := kvm_problem()):
        raise RuntimeError(why)
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", cfg.ssh_port)) == 0:
            raise RuntimeError(f"port {cfg.ssh_port} is taken: another demo runs, started from elsewhere")
    slow = 6 if cfg.accel == "tcg" else 1
    t0 = time.monotonic()
    said = said or (lambda text: print(f"{time.monotonic() - t0:5.0f} s  {text}", flush=True))
    vm = vm or Vm(cfg, lambda *event: None)
    if fresh:
        for name in (software.LAID, software.LOG):          # first: a disk without the mark is not gone on with
            (run / name).unlink(missing_ok=True)
    vm.start(fresh=fresh)
    (run / "pid").write_text(str(vm.proc.pid))
    (run / "guest.json").write_text(json.dumps(asdict(cfg)))
    if cfg.logs:
        logcopy.launch(run, cfg.ssh_port)                   # it waits for the guest's ssh by itself
    try:
        said("the guest starts")
        wait("ssh", lambda: vm.ssh_ready() and vm.exec("true")[0] == 0, 180 * slow, vm)       # 46 s with the machine at twice its cores
        if QUIET in cfg.append and not ok_now(vm, f"! systemctl is-active -q {' '.join(UPDATE_CLIENT)}"):
            vm.exec(f"systemctl stop {' '.join(UPDATE_CLIENT)}; systemctl mask --runtime {' '.join(UPDATE_CLIENT)}")
            said("its update client ran, though masked: stopped now")
        if not shell.of_a_fleet(cfg.image):
            pki.provision(Guest(vm))
        else:
            try:
                shell.certify(run, cfg.ssh_port, local_ca=cfg.local_ca)
            except (RuntimeError, OSError, subprocess.SubprocessError) as e:
                said(f"IT STAYS WITHOUT THEIA: {e}")
                return "The guest runs, and has no Theia and so no application: the line above says why. The next start asks again."
            finally:
                if left := shell.gone():
                    said(f"{len(left)} guest(s) whose disk is gone still stand in the fleet's register: python -m ivxemu.shell gone")
        said("it has its identity, Theia starts")
        if empty:
            said("Ready, and empty: its first bundle is for its update server to send.")
            return ""
        if cfg.bundle and fresh:
            try:
                software.lay(cfg, ssh(cfg), said)
            except Exception as e:
                try:
                    said(f"The logs of this failed attempt are kept in {software.keep_failed(run, e)}")
                except OSError as no:
                    said(f"The logs of this failed attempt could not be kept: {no}")
                if not isinstance(e, RuntimeError) or not is_empty(cfg):
                    raise
                if not (run / software.LOG).exists():           # it failed before the module was asked
                    (run / software.LOG).write_text(f"{e}\n")
                reason, faulty = software.why_not(run)
                return f"{EMPTY.format(reason)} {TELL if faulty else AGAIN}"    # the disk is not marked: the next start lays it on a new one
        ok = lambda command: vm.exec(command, timeout=120)[0] == 0
        wait("Home", lambda: ok(logged("home shown", "ivx-system-ui")), 60 * slow, vm)
        said("Home is on the screen")
        wait("radio", lambda: ok(logged("IVI Core knows this plugin now", "theia-supervisor")), 60 * slow, vm)
        said("the radio is there")
        # An image without her has no such program.
        if ok("command -v nina-car-try"):
            wait("Nina's window", lambda: ok(logged("ivx-nina started", "ivx-system-ui")), 60 * slow, vm)
            if cfg.mic:
                wait("Nina's microphone", lambda: ok(f"{ASK} -do 'mic on'"), 30 * slow, vm)
            if not core_stays(vm, 60 * slow):
                said("NINA'S CORE DOES NOT RUN in this image: her window is there, and nobody answers in it. "
                     "Why: journalctl -b _COMM=nina-car-core")
                said("Ready, without Nina.")
                return ""
            said("Nina is there, and has her key" if ok(f"test -s {KEY}") else
                 "Nina is there. She talks once she has her key: demo key")
        said("Ready.")
    except Late as e:
        if fresh:
            end_guest(run)
            raise
        said(f"{e}. It stays on: its disk is one that was in use")     # a person's car is not switched off for a line not found
        return f"The car runs, but: {e}."
    except BaseException:
        end_guest(run)
        raise
    return ""


# ---- its window -----------------------------------------------------------------------

WINDOWS = ("window.pid", "control.sock", "gw.sock", "kuksa-ca.pem")     # what the window has in the run directory, beside its log
NEEDS = "import PySide6.QtWidgets, PySide6.QtSvg, grpc, google.protobuf"


def window_python(make=True):
    """A Python that has what the window needs: this one, .venv beside this package, or one of its own, made once."""
    own = place("IVXEMU_VENV", "venv")
    emu = pathlib.Path(__file__).resolve().parent.parent
    for python in (sys.executable, emu / ".venv/bin/python", own / "bin/python"):
        if os.path.exists(python) and subprocess.run([python, "-c", NEEDS], capture_output=True).returncode == 0:
            return str(python)
    if not make:
        return ""
    print(f"The window's Python is made, once, in {own}: some 350 MB, from the network", flush=True)
    subprocess.run([sys.executable, "-m", "venv", str(own)], check=True)
    subprocess.run([str(own / "bin/python"), "-m", "pip", "install", "-q", "-r", str(emu / "requirements.txt")], check=True)
    return str(own / "bin/python")


def known(fields):
    """What a VmConfig of this version has, of a guest.json or a --config that another version may have written."""
    return {k: v for k, v in fields.items() if k in VmConfig.__dataclass_fields__}


def as_started(run=RUN):
    """The configuration that the running guest was started with: a window that is put to it starts it again as it was."""
    try:
        fields = json.loads((run / "guest.json").read_text())
        return VmConfig(**{**known(fields), "display_size": tuple(fields["display_size"])})
    except (OSError, ValueError, KeyError, TypeError):
        return config("")


def window_pid(run=RUN):
    """The process of the guest's window, or 0. A number that another process has by now is not it."""
    try:
        pid = int((run / "window.pid").read_text())
        line = pathlib.Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except (OSError, ValueError):
        return 0
    return pid if b"ivxemu.window" in line else 0


def open_window(cfg, *words):
    """The window's process is one for itself and stays when this command is done, which is when the guest is ready."""
    run = pathlib.Path(cfg.run_dir)
    if window_pid(run):
        raise RuntimeError("its window is open already")
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY") or os.environ.get("QT_QPA_PLATFORM")):
        raise RuntimeError("no display here to open a window on: demo start --headless")
    python = window_python()
    run.mkdir(parents=True, exist_ok=True)
    out, into = os.pipe()
    with open(run / "window.log", "w") as log:
        window = subprocess.Popen([python, "-B", "-m", "ivxemu.window", "--config", json.dumps(asdict(cfg)), "--said", str(into), *words],
                                  cwd=pathlib.Path(__file__).resolve().parent.parent, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                  pass_fds=(into,), start_new_session=True)
    os.close(into)
    threading.Thread(target=window.wait, daemon=True).start()
    try:
        with os.fdopen(out) as said:
            for line in said:
                word, _, text = line.rstrip("\n").partition(" ")
                if word == "ready":
                    return "" if not text else text
                if word == "failed":
                    raise RuntimeError(text)
                print(text, flush=True)
    except KeyboardInterrupt:
        window.terminate()
        raise
    raise RuntimeError(f"the window closed: {(run / 'window.log').read_text(errors='replace').strip()[-600:] or 'by hand'}")


def has_laid(cfg):
    got = software.laid(cfg.run_dir)
    return bool(got) and (got["image"], got["bundle"]) == (cfg.image, cfg.bundle)


EMPTY = ("The software could not be installed ({}). The car runs empty, without any software of ours.")
AGAIN = "Try again: demo stop, then demo start."
TELL = f"This software bundle is faulty; tell the team (see {software.LOG})."
RUNS_EMPTY = 4                      # `start`'s exit code then: the car runs, and a script is not to take it for a good start


def is_empty(cfg):
    """Whether the guest itself says that nothing of a bundle is in it: its module's state, and rpm. No answer is no."""
    try:
        said = sh(cfg, f"cat {software.STATE}; LC_ALL=C rpm -q ivx-system-ui 2>&1")[1].splitlines()
    except (OSError, subprocess.SubprocessError):
        return False
    return "current nothing" in said and "package ivx-system-ui is not installed" in said


def settle(cfg):
    """What a guest whose disk is kept has not written yet is written: its end is a cut of its power."""
    if software.laid(cfg.run_dir):
        try:
            subprocess.run([*ssh(cfg), "-o", "ConnectTimeout=3", "sync"], capture_output=True, timeout=15)
        except (OSError, subprocess.TimeoutExpired):
            pass


def wanted(a):
    """(the image, the bundle's artifact or "", whether it hears her name, what is to be said) of `start`'s words. ValueError: why not."""
    named = a.image or settings().get("IVXEMU_DEMO_IMAGE", "")
    got = {} if a.fresh else software.laid(RUN)
    if got:
        if named and os.path.realpath(named) != os.path.realpath(got["image"]) or a.bundle and software.bundle(a.bundle).name != got["name"]:
            raise ValueError(f"the disk in {RUN} has {got['name']} on {os.path.basename(got['image'])}: "
                             "add --fresh to begin anew with the other (what is in that disk goes)")
        since = time.strftime("%d %B %H:%M", time.localtime((RUN / software.LAID).stat().st_mtime))
        said = [f"Its software: {got['name']}, on the disk of {since}. --fresh begins anew"]
        try:
            newest = software.choose()[1]
        except ValueError:
            newest = None
        if newest and newest.name > got["name"]:
            said.append(f"There is a newer one: {newest.name}. --fresh takes it")
        return got["image"], got["bundle"], got["wake"], said
    if a.empty:
        if not (named and software.is_bare(named) and a.fresh and a.headless) or a.bundle:
            raise ValueError("--empty goes with --image BASE (-bare-), --fresh and --headless, and with no --bundle")
        return os.path.abspath(named), "", False, [f"Its software: none, the base {os.path.basename(named)} alone"]
    image, one = software.choose(named, a.bundle)
    image = os.path.abspath(image)
    if one is None:
        return image, "", software.hears_her_name(image), [f"Its software: the image {os.path.basename(image)}, whole"]
    said = [f"Its software: {one.name}, on {os.path.basename(image)}"]
    if one.held():
        said.append("This one is held back from who names none: its Navigation crashes when its window is made wider, or is older")
    return image, str(one.artifact), software.hears_her_name(image, one), said


def core_stays(vm, seconds, stays=6):
    """Whether her core runs and is still the same process a while later: one that ends at every start is `active` in between."""
    def process():
        code, out = vm.exec("pgrep -o -f '^/usr/bin/nina-car-core( |$)'", timeout=30)[:2]
        return out.strip() if code == 0 and out.strip().isdigit() else "0"
    until = time.monotonic() + seconds
    while True:
        one = process()
        if one != "0":
            time.sleep(stays)
            if process() == one:
                return True
        if time.monotonic() >= until:
            return False
        time.sleep(1)


def ok_now(vm, command):
    return vm.exec(command, timeout=30)[0] == 0


def dial(side, move, times=1, gap=0.12, run=RUN):
    """The keys go into the guest's own keyboard by its monitor: no device of this machine is made or used."""
    q = Qmp(str(run / "qmp.sock"))
    try:
        q.connect()
        for n in range(times):
            if n:
                time.sleep(gap)
            for down in (True, False):
                q.command("input-send-event", timeout=5, events=[
                    {"type": "key", "data": {"down": down, "key": {"type": "qcode", "data": DIAL[side, move]}}}])
    finally:
        q.close()       # or the next one waits: the monitor talks with one at a time


def stop(run=RUN):
    """The guest ends, and its window with it. A disk with a laid bundle stays."""
    window, pid = window_pid(run), running(run)
    if window and window != os.getpid():
        os.kill(window, signal.SIGTERM)          # it ends its guest as when it is closed by hand
        end = time.monotonic() + 20
        while window_pid(run) and time.monotonic() < end:
            time.sleep(0.1)
        if window_pid(run):
            os.kill(window, signal.SIGKILL)
    end_guest(run)
    for name in (*WINDOWS, "window.log"):
        (run / name).unlink(missing_ok=True)
    if run.is_dir() and not any(run.iterdir()):
        run.rmdir()
    return bool(pid)


def end_guest(run=RUN):
    pid = running(run)
    logcopy.end(run)                                        # its copy, logs/, stays
    try:
        player.end(run)
    except (OSError, RuntimeError) as e:
        print(f"demo: {e}", file=sys.stderr)
    if pid:
        settle(as_started(run))
        try:
            q = Qmp(str(run / "qmp.sock"))
            q.connect()
            q.command("quit", timeout=5)
        except (OSError, QmpError):
            pass
        end = time.monotonic() + 10
        while running(run) and time.monotonic() < end:
            time.sleep(0.2)
        if running(run):
            os.kill(pid, signal.SIGKILL)
    # Only what start made: a directory that holds anything else stays.
    kept = WINDOWS if window_pid(run) else ()       # its window goes on, and starts a guest again
    if software.laid(run):
        kept = (*kept, "disk.qcow2", software.LAID)
    for name in ("disk.qcow2", "qmp.sock", "window-qmp.sock", "screen.sock", "serial.log", "qemu.log", "pid", "guest.json", logcopy.LOG,
                 software.LAID, *player.FILES, *WINDOWS):
        if name not in kept:
            (run / name).unlink(missing_ok=True)
    if run.is_dir() and not any(run.iterdir()):
        run.rmdir()
    return bool(pid)


def play(a):
    """demo car gpx …: 0 done, 1 refused or it cannot come, 2 the wait's time is over."""
    try:
        if a.dry:
            for sample in (made := player.make(a))[0].samples[made[1]:]:
                print(sample.text())
            return 0
        if a.to or a.car_file:
            return player.play_to(a)
        if owners():
            raise drive.Refused("this is the owner's guest: nothing is played into it. An agent's guest has its own run directory "
                                "and port (IVXEMU_DEMO_RUN and IVXEMU_DEMO_PORT, both)")
        if a.file == "status":
            print(player.ask(RUN, "status") or player.last(RUN)[0])
        elif a.file == "stop":
            print("stopped" if player.end(RUN) else "nothing plays")
        elif a.file == "wait":
            answer = player.wait(RUN, a.scenario or "", a.timeout)
            if answer != "ok":
                print(f"demo: {answer}", file=sys.stderr)
            return {"ok": 0, "timeout": 2}.get(answer, 1)
        elif a.file in ("pause", "resume"):
            if player.ask(RUN, a.file) is None:
                raise drive.Refused("nothing plays")
        elif not running():
            raise drive.Refused("it does not run: demo start")
        elif window_pid():
            raise drive.Refused("this guest has a window, and the window has the car: play the file there (Extended controls, Location)")
        else:
            made = player.make(a)             # what is wrong with the files is said before anything is touched
            player.Player(None, made[0], None, made[1], a.rate)
            words = [str(pathlib.Path(f).resolve()) for f in (a.file, a.scenario) if f]
            for name, value in (("--rate", a.rate), ("--hz", a.hz), ("--kmh", a.kmh), ("--seed", a.seed), ("--epoch", a.epoch),
                                ("--from", a.begin), ("--at", a.at)):
                if value is not None:
                    words += [name, str(value)]
            player.begin(RUN, PORT, words)
            print(player.ask(RUN, "status") or player.last(RUN)[0])
    except (drive.Refused, RuntimeError, OSError) as e:
        print(f"demo: {e}", file=sys.stderr)
        return 1
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="demo", description="The IVX image in a window, to show it.")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start")
    s.add_argument("--fresh", action="store_true", help="a new disk, with the newest software: what was in the old one goes, Nina's key too")
    s.add_argument("--bundle", default="", metavar="FILE", help="this software (FILE.mender, or its folder) and not the newest")
    s.add_argument("--image", default="", help="this image: a whole one, or the base for the bundle")
    s.add_argument("--empty", action="store_true",
                   help="the base of --image with nothing laid on it: its first bundle is to come from its update server (--update-client). stop removes its disk")
    s.add_argument("--full-screen", action="store_true")
    hears = s.add_mutually_exclusive_group()
    hears.add_argument("--mic", action="store_true", help="a guest that is not the owner's gets the microphone too, or one without the wake word")
    hears.add_argument("--no-mic", action="store_true", help="the owner's guest does not get it")
    s.add_argument("--sound", action="store_true", help="a guest that is not the owner's is heard too")
    s.add_argument("--headless", action="store_true")
    s.add_argument("--no-gl", action="store_true", help="the window over a guest that the processor draws (virtio-vga), not the host's graphics card: where its virglrenderer refuses the guest's GL")
    s.add_argument("--cpus", type=int, default=4, metavar="N", help="the guest's processors (4)")
    s.add_argument("--no-logs", action="store_true", help="its logs are not copied to the run directory's logs/ while it runs")
    s.add_argument("--tcg", action="store_true")
    s.add_argument("--local-ca", action="store_true",
                   help="Theia's certificate is signed by this machine's own CA (ivxemu.pki) and no station is asked: for a tester's image (-lab-), which trusts that CA")
    s.add_argument("--update-client", action="store_true",
                   help="a guest that is not the owner's keeps its update client (Mender): one that is to take an update")
    s.add_argument("--maps", default="", metavar="FILE",
                   help="the disk with the navigation's maps (its label is ivx-maps), read only; without it ivx-maps.img of the folder "
                        "IVX_MAPS or ~/.local/share/ivxemu/maps, when there is one")
    sub.add_parser("key")
    sub.add_parser("crash")
    knob = sub.add_parser("dial")
    knob.add_argument("side", choices=("left", "right"))
    knob.add_argument("move", choices=("back", "forward", "press"))
    knob.add_argument("times", nargs="?", type=int, default=1)
    knob.add_argument("--gap", type=float, default=0.12, help="seconds between two notches")
    car = sub.add_parser("car").add_subparsers(dest="state", required=True)
    for state in drive.ENDS:
        car.add_parser(state)
    gpx = car.add_parser("gpx", description="FILE [SCENARIO], or status, wait UNTIL, pause, resume, stop")
    gpx.add_argument("file", help="a GPX track, or status, wait, pause, resume, stop")
    gpx.add_argument("scenario", nargs="?", help="a scenario (ivxemu/drive.py); after wait: t=S, m=M, mark=NAME or ended")
    gpx.add_argument("--dry", action="store_true", help="print the samples and send nothing")
    gpx.add_argument("--timeout", type=float, default=300.0, help="of wait, in seconds")
    gpx.add_argument("--to", metavar="HOST:PORT", help="into no guest but a stand-in that listens there (ivx-flexgw-sim --listen), "
                                                       "until its end or Ctrl-C")
    gpx.add_argument("--car-file", metavar="FILE", help="with --to: the file of a vehicle-standin that is told of the car, too")
    player.options(gpx)
    heard = sub.add_parser("heard")
    heard.add_argument("seat", choices=("driver", "passenger", "rear", "unknown"))
    say = sub.add_parser("say")
    say.add_argument("text")
    sub.add_parser("status")
    lg = sub.add_parser("logs", description="The running guest's /data/ivx-log copied to its run directory's logs/ while it runs, "
                                            "about every 10 s; for a guest that was started without it. It ends with the guest.")
    lg.add_argument("--stop", action="store_true", help="the copy ends; what it copied stays")
    w = sub.add_parser("window")
    w.add_argument("--full-screen", action="store_true")
    e = sub.add_parser("stop")
    for command in (s, e, lg):
        command.add_argument("--owner", action="store_true", help="the owner's guest is meant, though no person types this")
    a = p.parse_args(argv)
    if a.cmd == "logs" and owners() and not a.owner:
        print("demo: this is the owner's guest: its logs are copied only with demo logs --owner", file=sys.stderr)
        return 2
    if a.cmd in ("start", "stop") and owners() and not a.owner and not sys.stdin.isatty():
        print("demo: this is the owner's guest; an agent's guest has its own run directory and port (IVXEMU_DEMO_RUN and "
              f"IVXEMU_DEMO_PORT, both); to {'end' if a.cmd == 'stop' else 'start'} the owner's: demo {a.cmd} --owner",
              file=sys.stderr)
        return 2
    if a.cmd == "car" and a.state == "gpx":
        return play(a)
    if a.cmd == "stop":
        if running(RUN):
            print("ending " + which(RUN), flush=True)
        print("ended" if stop(RUN) else "it was not running")
        if got := software.laid(RUN):
            print(f"Its disk with {got['name']} is kept: the next start goes on with it, start --fresh begins anew")
    elif a.cmd in ("key", "say", "crash", "car", "heard", "dial"):
        if not running():
            print("demo: it does not run: demo start", file=sys.stderr)
            return 1
        if a.cmd == "dial":
            if owners():
                print("demo: the owner's guest is not turned from here", file=sys.stderr)
                return 2
            try:
                dial(a.side, a.move, a.times, a.gap)
            except (OSError, QmpError) as e:
                print(f"demo: {e}", file=sys.stderr)
                return 1
            print(f"{a.side} dial: {a.move}, {a.times}")
            return 0
        cfg = config("")
        if a.cmd == "say":
            return subprocess.run([*ssh(cfg), ask_command(a.text)]).returncode
        if a.cmd == "crash":
            return subprocess.run([*ssh(cfg), "kill -9 $(pidof web_radio) && echo the radio was killed"]).returncode
        if a.cmd == "car":
            try:
                player.end(RUN)               # one says what the car does, never two
                say_car(cfg, a.state)
            except (OSError, RuntimeError) as e:
                print(f"demo: {e}", file=sys.stderr)
                return 1
            print(f"car {a.state}")
            return 0
        if a.cmd == "heard":
            return subprocess.run([*ssh(cfg), f"echo {a.seat} > {HEARD} && cat {HEARD}"]).returncode
        try:
            give_key(cfg, getpass.getpass("Nina's key (not shown): ") if sys.stdin.isatty() else sys.stdin.read())
        except (RuntimeError, subprocess.SubprocessError) as e:
            print(f"demo: {e}", file=sys.stderr)
            return 1
        print("Nina has her key and starts again")
    elif a.cmd == "logs":
        if a.stop:
            print(f"{'the copy ended' if logcopy.end(RUN) else 'no copy ran'}; what it copied stays in {RUN / logcopy.FOLDER}")
            return 0
        if not running():
            print("demo: it does not run: demo start", file=sys.stderr)
            return 1
        pid = logcopy.launch(RUN, as_started().ssh_port)
        print(f"{'the copy starts' if pid else 'the copy runs already'}: {RUN / logcopy.FOLDER}, about every {logcopy.EVERY:.0f} s, "
              f"until the guest ends; its own log: {RUN / logcopy.LOG}")
        return 0
    elif a.cmd == "status":
        print("runs" if running() else "does not run")
        return 0 if running() else 3
    elif a.cmd == "window":
        try:
            if not running():
                raise RuntimeError("it does not run: demo start")
            if not (RUN / "screen.sock").exists():
                raise RuntimeError("this guest was started without a screen for our window: start it anew")
            print(open_window(as_started(), "--attach", *["--full-screen"] * a.full_screen))
        except (RuntimeError, OSError, subprocess.SubprocessError) as e:
            print(f"demo: {e}", file=sys.stderr)
            return 1
    else:
        try:
            if running(RUN):
                raise RuntimeError("the demo runs already: demo window, or demo stop")
            image, bundle, wake, words = wanted(a)
            hears = owners() and not a.no_mic
            if hears and not wake and not a.mic:
                hears = False
                words.append(f"Its microphone is off: this software has no wake word ({software.WAKE}) and would listen to the room all the time. "
                             "--mic turns it on")
            print("\n".join(words), flush=True)
            cfg = config(image, run=RUN, headless=a.headless, tcg=a.tcg, mic=a.mic or hears, bundle=bundle,
                         sound=a.sound or owners() or bool(os.environ.get("PULSE_SINK")), update_client=a.update_client,
                         maps=maps_disk(a.maps), no_gl=a.no_gl, cpus=a.cpus)
            cfg.logs, cfg.local_ca = not a.no_logs, a.local_ca
            fresh = a.fresh or not bundle
            note = start(cfg, fresh=fresh, empty=a.empty) if a.headless else open_window(cfg, *["--fresh"] * fresh, *["--full-screen"] * a.full_screen)
            print(note)
            if note.startswith(EMPTY[:20]):
                return RUNS_EMPTY
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as e:
            print(f"demo: {e}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
