"""ivxemu.service: the IVX emulator's control service (gRPC, ivxemu.v1.Emulator).

The one way to drive the emulator: the extended-controls panel and the tests are both
its clients. It owns the QEMU process (ivxemu.vm), the two Godwit dials (ivxemu.godwit),
the guest console and an event trace that can be recorded to JSON lines.

    python -m ivxemu.service [--listen 127.0.0.1:50070] [--console 127.0.0.1:50071] [--start] [--headless] [--no-panel]

The console is a text socket for scripts and tests (ivxemu.console), as the Android
Emulator's console on port 5554.

With --start and a display, the toolbar and extended controls (ivxemu.panel) open too,
as the Android Emulator's toolbar comes with its window.
"""
import argparse
import contextlib
import json
import os
import queue
import subprocess
import sys
import threading
import time
from concurrent import futures

import grpc
from google.protobuf import empty_pb2

from .godwit import DialDevice
from .vehicle import FlexGateway, GatewayDown, Vss, text, to_pb, to_py
from .v1 import emulator_pb2 as pb
from .v1 import emulator_pb2_grpc as pbg
from .vm import Vm, VmConfig

DEFAULT_LISTEN = "127.0.0.1:50070"
DEFAULT_CONSOLE = "127.0.0.1:50071"     # the text console (as Android's on 5554)
SIDES = {pb.LEFT: "left", pb.RIGHT: "right"}
SIDE_ENUM = {v: k for k, v in SIDES.items()}
VM_STATES = {"off": pb.VM_OFF, "running": pb.VM_RUNNING, "paused": pb.VM_PAUSED, "starting": pb.VM_STARTING}


class Trace:
    """The event bus: every subscriber gets every event; a recording writes them all."""

    def __init__(self):
        self.t0 = time.monotonic()
        self.subs = []
        self.lock = threading.Lock()
        self.rec = None
        self.rec_path = ""
        self.history = []          # the last events, for a client that joins late

    def emit(self, source, kind, detail=None):
        ev = pb.Event(t_ms=int((time.monotonic() - self.t0) * 1000), source=source, kind=kind,
                      detail_json=json.dumps(detail or {}, default=str))
        with self.lock:
            self.history = (self.history + [ev])[-500:]
            for q in list(self.subs):
                q.put(ev)
            if self.rec:
                self.rec.write(json.dumps({"t_ms": ev.t_ms, "source": source, "kind": kind,
                                           "detail": detail or {}}, default=str) + "\n")
                self.rec.flush()
        return ev

    def subscribe(self, replay=False):
        q = queue.Queue()
        with self.lock:
            for ev in (self.history if replay else []):
                q.put(ev)
            self.subs.append(q)
        return q

    def unsubscribe(self, q):
        with self.lock:
            if q in self.subs:
                self.subs.remove(q)

    def record(self, on, path):
        with self.lock:
            if self.rec:
                self.rec.close()
                self.rec = None
            if on:
                os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
                self.rec = open(path, "a")
                self.rec_path = path


def ppm_to_png(ppm):
    """P6 to PNG with the standard library only (zlib), so the service needs no imaging package."""
    import struct
    import zlib
    magic, w, h, maxv, pix = ppm.split(maxsplit=4)
    w, h = int(w), int(h)
    pix = pix[:w * h * 3]
    raw = b"".join(b"\0" + pix[y * w * 3:(y + 1) * w * 3] for y in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def dial_msg(st, accepted=False):
    return pb.DialState(
        side=SIDE_ENUM[st["side"]], plugged=st["plugged"], connected=st["connected"],
        standby=st["standby"], ring=[pb.Rgb(r=c[0], g=c[1], b=c[2]) for c in st["ring"]],
        label=st["text"]["label"], value=st["text"]["value"], unit=st["text"]["unit"],
        sub=st["text"]["sub"], icon=st["text"]["icon"],
        face_json=json.dumps(st["face"]) if st["face"] else "", haptics=st["haptics"],
        icons=[f"{n}@{px}" for n, px in st["icons"]], accepted=accepted)


class KeyDial:
    """A dial of the car as the System UI has it in the emulator: the keys that its stand-in reads in the guest (ivx-hmi
    dials/README.md), one for back, one for forward and one for a press. It has no face, so there is no state to show."""
    KEYS = {"left": ("f1", "f2", "f3"), "right": ("f5", "f6", "f7")}
    GAP = 0.03                     # seconds between two notches: the guest is asked for its keys every few milliseconds

    def __init__(self, side, press_keys):
        self.side, self.press_keys, self.lock = side, press_keys, threading.Lock()     # press_keys(qcode, down)

    def _keys(self, *events):
        try:
            for key, down in events:
                self.press_keys(key, down)
            return True
        except Exception:  # noqa: BLE001 - no guest: a turn is for nothing, and is said to be not accepted
            return False

    def turn(self, n):
        key = self.KEYS[self.side][2 if n > 0 else 0]
        with self.lock:
            for _ in range(abs(n)):
                if not self._keys((key, True), (key, False)):
                    return False
                time.sleep(self.GAP)
        return True

    def press(self):
        return self._keys((self.KEYS[self.side][1], True))

    def release(self):
        return self._keys((self.KEYS[self.side][1], False))

    def set_plugged(self, on):
        return self.state()

    def state(self):
        return {"side": self.side, "plugged": True, "connected": True, "standby": False, "ring": [], "haptics": 0, "icons": [],
                "text": dict.fromkeys(("label", "value", "unit", "sub", "icon"), ""), "face": None}


class Emulator(pbg.EmulatorServicer):
    def __init__(self, cfg: VmConfig):
        self.trace = Trace()
        self.starter = None        # who starts (fresh=…) and restarts the guest instead of Vm: a window, which has more to do
        self.restarter = None
        self._ssh = (0.0, False)
        self.vm = Vm(cfg, self.trace.emit)
        self.dials = {}
        for side, port in cfg.dial_ports.items():
            def changed(st, what, side=side):
                self.trace.emit("dial." + side, next(iter(what), "change"), what)
            self.dials[side] = DialDevice(side, port, log=lambda m, s=side: self.trace.emit("dial." + s, "log", {"text": m}),
                                          on_change=changed).start()
        for side in SIDES.values():
            self.dials.setdefault(side, KeyDial(side, self.vm.key))
        self.gateway = FlexGateway(cfg.flexgw_port, self.trace.emit, path=cfg.flexgw_path or None)
        self.vm.qmp_listeners.append(self.gateway.on_qmp)
        self.vss = Vss(self.vm, port=next((h for h, g in cfg.forwards.items() if g == 55555), 15555))
        self.last_error = ""

    def _dial(self, side_enum, ctx):
        side = SIDES.get(side_enum)
        if not side:
            ctx.abort(grpc.StatusCode.INVALID_ARGUMENT, "side must be LEFT or RIGHT")
        return self.dials[side]

    # ---- status / VM ---------------------------------------------------------------
    def guest_ssh(self):
        """Asked every second by whoever shows it, and answered from what was seen in the last ten once it was there."""
        when, ready = self._ssh
        if not ready or self.vm.state != "running" or time.monotonic() - when > 10:
            ready = self.vm.ssh_ready()
            self._ssh = (time.monotonic(), ready)
        return ready

    def status(self):
        v = self.vm
        return pb.Status(state=VM_STATES[v.state], pid=v.proc.pid if v.proc and v.proc.poll() is None else 0,
                         guest_ssh=self.guest_ssh(), image=v.cfg.image, overlay=v.cfg.overlay,
                         error=self.last_error, dials=[dial_msg(d.state()) for d in self.dials.values()],
                         recording=self.trace.rec is not None, recording_path=self.trace.rec_path,
                         gateway=self.gateway_msg())

    def GetStatus(self, req, ctx):
        return self.status()

    def SetVm(self, req, ctx):
        self.last_error = ""
        actions = {pb.VM_START: lambda: (self.starter or self.vm.start)(fresh=req.fresh), pb.VM_STOP: self.vm.stop,
                   pb.VM_PAUSE: self.vm.pause, pb.VM_RESUME: self.vm.resume,
                   pb.VM_RESET: self.restarter or self.vm.reset, pb.VM_POWERDOWN: self.vm.powerdown}
        act = actions.get(req.command)
        if not act:
            ctx.abort(grpc.StatusCode.INVALID_ARGUMENT, "unknown VM command")
        self.trace.emit("control", "vm", {"command": pb.VmCommand.Name(req.command), "fresh": req.fresh})
        try:
            act()
        except Exception as e:  # reported in the status, not as an RPC failure
            self.last_error = str(e)
            self.trace.emit("control", "error", {"command": pb.VmCommand.Name(req.command), "error": str(e)})
        return self.status()

    def SaveSnapshot(self, req, ctx):
        return self._snap(self.vm.save_snapshot, "save", req.name)

    def LoadSnapshot(self, req, ctx):
        return self._snap(self.vm.load_snapshot, "load", req.name)

    def _snap(self, fn, kind, name):
        self.last_error = ""
        try:
            fn(name or "base")
            self.trace.emit("vm", "snapshot", {"kind": kind, "name": name or "base"})
        except Exception as e:
            self.last_error = str(e)
            self.trace.emit("control", "error", {"snapshot": kind, "error": str(e)})
        return self.status()

    # ---- dials ---------------------------------------------------------------------
    def GetDial(self, req, ctx):
        return dial_msg(self._dial(req.side, ctx).state())

    def SendDialInput(self, req, ctx):
        d = self._dial(req.side, ctx)
        ok = True
        detail = {k: getattr(req, k) for k in ("turn", "press", "release", "click", "hold_ms") if getattr(req, k)}
        if req.turn:
            ok = d.turn(req.turn) and ok
        if req.press or req.click or req.hold_ms:
            ok = d.press() and ok
        if req.hold_ms:
            time.sleep(req.hold_ms / 1000.0)
        elif req.click:
            time.sleep(0.05)
        if req.release or req.click or req.hold_ms:
            ok = d.release() and ok
        detail["accepted"] = ok
        self.trace.emit("dial." + d.side, "input", detail)
        return dial_msg(d.state(), accepted=ok)

    def SetDialPlugged(self, req, ctx):
        d = self._dial(req.side, ctx)
        return dial_msg(d.set_plugged(req.plugged))

    # ---- guest ---------------------------------------------------------------------
    def Exec(self, req, ctx):
        timeout = (req.timeout_ms or 30000) / 1000.0
        try:
            rc, out, err = self.vm.exec(req.command, timeout=timeout)
        except Exception as e:
            rc, out, err = -1, "", str(e)
        self.trace.emit("exec", "run", {"command": req.command, "exit": rc})
        return pb.ExecReply(exit_code=rc, stdout=out, stderr=err)

    def GetScreenshot(self, req, ctx):
        try:
            w, h, fmt, img = self.vm.screenshot()
        except Exception as e:
            ctx.abort(grpc.StatusCode.FAILED_PRECONDITION, str(e))
        if fmt == "ppm" and (req.format or "png") == "png":
            fmt, img = "png", ppm_to_png(img)
        self.trace.emit("vm", "screenshot", {"width": w, "height": h, "format": fmt})
        return pb.Screenshot(width=w, height=h, format=fmt, image=img)

    # ---- vehicle -------------------------------------------------------------------
    def gateway_msg(self, reply=None):
        st = self.gateway.state()
        reply = reply or {}
        return pb.GatewayState(
            connected=st["connected"], feed=bool(st["feed"]), period_ms=int(st["period_ms"] or 0),
            frames=int(st["frames"] or 0), values=st["values"], error=st["error"], can=st["can"] or "",
            unknown=reply.get("unknown", []) if "sent" in reply else [],
            clamped=reply.get("clamped", {}) if "sent" in reply else {},
            published=int(st["published"] or 0), vss={k: to_pb(v) for k, v in st["vss"].items()},
            targets={k: to_pb(v) for k, v in st["targets"].items()}, broker=st["broker"],
            broker_error=st["broker_error"] or "", broker_version=st["broker_version"] or "",
            provide=bool(st["provide"]), echo=bool(st["echo"]), claimed=int(st["claimed"] or 0),
            provided_by_others=st["others"], vss_leaves=int(st["vss_leaves"] or 0),
            last_error=st["last_error"] or "", dbc=st["dbc"] or "")

    def _gw(self, ctx, fn, *a):
        try:
            return fn(*a)
        except GatewayDown as e:
            ctx.abort(grpc.StatusCode.UNAVAILABLE, str(e))

    def GetVssCatalog(self, req, ctx):
        c = self._gw(ctx, self.gateway.vss_catalog)
        def leaf(l):
            m = pb.VssLeaf(path=l["path"], type=l["type"], datatype=l["datatype"], unit=l.get("unit") or "",
                           description=l.get("description") or "", allowed=[to_pb(a) for a in l.get("allowed") or []])
            for k in ("min", "max"):
                if isinstance(l.get(k), (int, float)) and not isinstance(l.get(k), bool):
                    setattr(m, k, float(l[k]))
            return m
        return pb.VssCatalog(leaves=[leaf(l) for l in c.get("leaves", [])], sha256=c.get("sha256", ""),
                             broker=c.get("broker", ""))

    def SetVss(self, req, ctx):
        r = self._gw(ctx, self.gateway.set_vss, {k: to_py(v) for k, v in req.values.items()})
        return pb.VssResult(accepted={k: to_pb(v) for k, v in (r.get("accepted") or {}).items()},
                            unknown=r.get("unknown") or [], rejected=r.get("rejected") or {},
                            clamped={k: to_pb(v) for k, v in (r.get("clamped") or {}).items()},
                            state=self.gateway_msg())

    def ReleaseVss(self, req, ctx):
        self._gw(ctx, self.gateway.release, None if req.all else list(req.paths), req.can)
        return self.gateway_msg()

    def SetActuators(self, req, ctx):
        self._gw(ctx, self.gateway.set_actuators, req.provide, req.echo)
        return self.gateway_msg()

    def SetGateway(self, req, ctx):
        self._gw(ctx, self.gateway.set_feed, req.feed, req.period_ms)
        return self.gateway_msg()

    def GetGateway(self, req, ctx):
        return self.gateway_msg()

    def GetVss(self, req, ctx):
        leaves = self.gateway.leaves()
        paths = list(req.paths) or sorted(leaves)
        if not paths:
            ctx.abort(grpc.StatusCode.UNAVAILABLE, "no paths given and no catalog from the gateway stand-in yet")
        if leaves:
            unknown = [p for p in paths if p not in leaves]
            if unknown:
                ctx.abort(grpc.StatusCode.NOT_FOUND, "not in the VSS catalog: " + ", ".join(unknown[:10]))
        try:
            vals = self.vss.get(paths)
        except Exception as e:
            ctx.abort(grpc.StatusCode.UNAVAILABLE, f"Databroker: {getattr(e, 'details', lambda: e)() or e}")
        st = self.gateway.state()
        out = []
        for v in vals:
            m = pb.VssValue(path=v["path"], available=v["available"], value=text(v["value"]) if v["available"] else "",
                            timestamp_ms=v["timestamp_ms"], published=v["path"] in st["vss"])
            if v["available"]:
                m.typed.CopyFrom(to_pb(v["value"]))
            if v["path"] in st["targets"]:
                m.has_target = True
                m.target.CopyFrom(to_pb(st["targets"][v["path"]]))
            out.append(m)
        return pb.VssValues(values=out)

    # CAN route
    def GetSignalCatalog(self, req, ctx):
        c = self._gw(ctx, self.gateway.dbc_catalog)
        return pb.SignalCatalog(dbc=c.get("dbc", ""), dbc_sha256=c.get("sha256", ""), signals=[
            pb.VehicleSignal(name=s["name"], message=s["message"], frame_id=s["frame_id"], unit=s["unit"],
                             min=s["min"] if s["min"] is not None else 0.0,
                             max=s["max"] if s["max"] is not None else 0.0)
            for s in c.get("signals", [])])

    def SetSignals(self, req, ctx):
        r = self._gw(ctx, self.gateway.set_can, dict(req.values))
        return self.gateway_msg(r)

    def SendRawFrame(self, req, ctx):
        self._gw(ctx, self.gateway.raw, req.id, req.data.hex())
        return self.gateway_msg()

    # ---- trace ---------------------------------------------------------------------
    def StreamEvents(self, req, ctx):
        q = self.trace.subscribe(replay=req.replay)
        try:
            while ctx.is_active():
                try:
                    yield q.get(timeout=0.5)
                except queue.Empty:
                    continue
        finally:
            self.trace.unsubscribe(q)

    def SetRecording(self, req, ctx):
        path = req.path or os.path.join(self.vm.cfg.run_dir, time.strftime("trace-%Y%m%d-%H%M%S.jsonl"))
        self.trace.record(req.on, path)
        self.trace.emit("control", "recording", {"on": req.on, "path": path if req.on else ""})
        return self.status()


def serve(listen=DEFAULT_LISTEN, cfg=None, start=False, block=True, console=DEFAULT_CONSOLE):
    """listen: HOST:PORT, or unix:FILE for this user alone"""
    emu = Emulator(cfg or VmConfig())
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=16))
    pbg.add_EmulatorServicer_to_server(emu, server)
    if listen.startswith("unix:"):
        with contextlib.suppress(FileNotFoundError):
            os.unlink(listen[5:])
    server.add_insecure_port(listen)
    if listen.startswith("unix:"):
        os.chmod(listen[5:], 0o600)
    server.start()
    emu.trace.emit("control", "listening", {"address": listen})
    if console:
        from .console import Console
        emu.console = Console(emu, console)
        emu.trace.emit("control", "console", {"address": console})
    if start:
        emu.vm.start()
    if block:
        try:
            server.wait_for_termination()
        except KeyboardInterrupt:
            pass
        finally:
            emu.vm.stop()
    return server, emu


def main():
    ap = argparse.ArgumentParser(description="IVX emulator control service")
    ap.add_argument("--listen", default=DEFAULT_LISTEN)
    ap.add_argument("--console", default=DEFAULT_CONSOLE, help="the text console's address ('' for none)")
    ap.add_argument("--start", action="store_true", help="start the VM at once")
    ap.add_argument("--headless", action="store_true", help="no guest window (CI)")
    ap.add_argument("--no-panel", action="store_true", help="do not open the toolbar and extended controls")
    ap.add_argument("--image")
    ap.add_argument("--kernel")
    ap.add_argument("--run-dir")
    a = ap.parse_args()
    cfg = VmConfig()
    if a.headless:
        cfg.display, cfg.gpu = "none", "virtio-vga"
    for k in ("image", "kernel", "run_dir"):
        if getattr(a, k):
            setattr(cfg, k, getattr(a, k))
    print(f"ivx-emu control service on {a.listen}, console on {a.console or '-'} (image {cfg.image})", flush=True)
    panel = None
    if a.start and not a.headless and not a.no_panel and os.environ.get("DISPLAY"):
        panel = subprocess.Popen([sys.executable, "-m", "ivxemu.panel", "--address", a.listen],
                                 cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        serve(a.listen, cfg, start=a.start, console=a.console)
    finally:
        if panel and panel.poll() is None:
            panel.terminate()


if __name__ == "__main__":
    main()
