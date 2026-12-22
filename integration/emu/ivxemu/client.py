"""ivxemu.client: the emulator as tests see it (a client of the control service).

    from ivxemu.client import Emulator
    emu = Emulator()                       # 127.0.0.1:50070
    emu.start(fresh=True); emu.wait_guest()
    emu.left.turn(3); emu.left.click()
    emu.left.wait(lambda d: d.value == "21.5")
    print(emu.exec("lsusb").stdout)
    with emu.events() as ev: ev.wait(source="serial", text="login:")
    emu.vehicle.set({"Vehicle.Speed": 50.0})            # VSS, through the gateway stand-in
    emu.vehicle.wait_vss("Vehicle.Speed", lambda v: v == 50.0)
    emu.vehicle.wait_target("Vehicle.Cabin.HVAC.Station.Row1.Driver.Temperature")  # the HMI asked
    Console().cmd("vss get Vehicle.Speed")               # the text console (ivxemu.console)
"""
import json
import queue
import threading
import time

import grpc
from google.protobuf import empty_pb2

from .service import DEFAULT_LISTEN
from .v1 import emulator_pb2 as pb
from .v1 import emulator_pb2_grpc as pbg
from .vehicle import to_pb, to_py


class Timeout(AssertionError):
    pass


def _wait(fn, timeout, interval, what):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = fn()
        if last:
            return last
        time.sleep(interval)
    raise Timeout(f"timed out after {timeout} s waiting for {what}")


class Dial:
    def __init__(self, emu, side):
        self.emu, self.side = emu, side

    def state(self):
        return self.emu.stub.GetDial(pb.DialRef(side=self.side))

    def _in(self, **kw):
        st = self.emu.stub.SendDialInput(pb.DialInput(side=self.side, **kw))
        if not st.accepted:
            raise AssertionError(f"dial {pb.Side.Name(self.side)}: input not accepted "
                                 f"(connected={st.connected}; is the guest reading it?)")
        return st

    def turn(self, detents):
        return self._in(turn=detents)

    def press(self):
        return self._in(press=True)

    def release(self):
        return self._in(release=True)

    def click(self):
        return self._in(click=True)

    def hold(self, ms):
        return self._in(hold_ms=ms)

    def plug(self, on=True):
        return self.emu.stub.SetDialPlugged(pb.DialPlug(side=self.side, plugged=on))

    def unplug(self):
        return self.plug(False)

    def wait(self, pred, timeout=10.0, what="the dial's state"):
        """Wait until pred(DialState) is true; returns that state."""
        return _wait(lambda: (lambda s: s if pred(s) else None)(self.state()), timeout, 0.1, what)


class Can:
    """The CAN route (a CAN-based mapper: the frames of the image's DBC on can0)."""

    def __init__(self, emu):
        self.emu = emu

    def catalog(self):
        return self.emu.stub.GetSignalCatalog(empty_pb2.Empty())

    def set(self, values=None, **kw):
        """DBC signals, physical values; returns the GatewayState (unknown, clamped)."""
        return self.emu.stub.SetSignals(pb.SignalUpdate(values={**(values or {}), **kw}))

    def raw(self, frame_id, data):
        return self.emu.stub.SendRawFrame(pb.RawFrame(id=frame_id, data=data))

    def release(self):
        """Stop the CAN route's frames (the mapper keeps the last values)."""
        return self.emu.stub.ReleaseVss(pb.VssPaths(can=True))


class Vehicle:
    """The vehicle as VSS: signals published by the gateway stand-in, read back from the Databroker."""

    GEAR = "Vehicle.Powertrain.Transmission.SelectedGear"
    GEARS = {"P": 126, "R": -1, "N": 0, "D": 127, "1": 1, "2": 2, "3": 3, "4": 4, "5": 5, "6": 6}
    SWITCHES = "Vehicle.Cabin.SteeringWheel.Switches."

    def __init__(self, emu):
        self.emu = emu
        self.can = Can(emu)

    def catalog(self):
        """{path: VssLeaf}: every leaf the Databroker serves."""
        return {l.path: l for l in self.emu.stub.GetVssCatalog(empty_pb2.Empty()).leaves}

    def set(self, values=None, check=True, **kw):
        """Publish VSS values ({path: value}); returns the VssResult. check: fail on unknown/rejected."""
        values = {**(values or {}), **kw}
        r = self.emu.stub.SetVss(pb.VssUpdate(values={k: to_pb(v) for k, v in values.items()}))
        if check and (r.unknown or r.rejected):
            raise AssertionError(f"VSS not published: unknown {list(r.unknown)}, rejected {dict(r.rejected)}")
        return r

    def release(self, *paths):
        """Stop publishing paths (none given: all)."""
        return self.emu.stub.ReleaseVss(pb.VssPaths(paths=list(paths), all=not paths))

    def press(self, switch, ms=200):
        """A momentary steering-wheel switch (VolumeUp or its full path): true, hold, false."""
        path = switch if "." in switch else self.SWITCHES + switch
        self.set({path: True})
        time.sleep(ms / 1000.0)
        return self.set({path: False})

    def gear(self, g):
        return self.set({self.GEAR: self.GEARS[str(g)]})

    def actuators(self, provide=True, echo=True):
        return self.emu.stub.SetActuators(pb.ActuatorRequest(provide=provide, echo=echo))

    def targets(self):
        """{actuator: value} the HMI last requested."""
        return {k: to_py(v) for k, v in self.state().targets.items()}

    def feed(self, on=True, period_ms=0):
        return self.emu.stub.SetGateway(pb.GatewayRequest(feed=on, period_ms=period_ms))

    def state(self):
        return self.emu.stub.GetGateway(empty_pb2.Empty())

    def vss(self, *paths):
        """{path: VssValue} from the Databroker (no paths: every leaf)."""
        return {v.path: v for v in self.emu.stub.GetVss(pb.VssRequest(paths=list(paths))).values}

    def get(self, path):
        """The Databroker's value of path (None when it holds none)."""
        v = self.vss(path)[path]
        return to_py(v.typed) if v.available else None

    def wait_vss(self, path, pred, timeout=10.0):
        """Until the Databroker holds a value of path with pred(value) true; returns the value."""
        def probe():
            v = self.vss(path)[path]
            return (to_py(v.typed),) if v.available and pred(to_py(v.typed)) else None
        return _wait(probe, timeout, 0.2, f"VSS {path}")[0]

    def wait_target(self, path, pred=lambda v: True, timeout=10.0):
        """Until the HMI requested a value of actuator path with pred(value) true; returns it."""
        def probe():
            t = self.targets()
            return (t[path],) if path in t and pred(t[path]) else None
        return _wait(probe, timeout, 0.2, f"an actuation request for {path}")[0]

    def wait_connected(self, timeout=60.0):
        return _wait(lambda: (lambda s: s.connected and s.broker)(self.state()), timeout, 0.5,
                     "the gateway stand-in in the guest and its Databroker")


class Console:
    """The text console (ivxemu.console), as a test in any language would drive it."""

    def __init__(self, address="127.0.0.1:50071", token=None):
        import os
        import socket
        host, port = address.rsplit(":", 1)
        self.sock = socket.create_connection((host, int(port)), timeout=10)
        self.f = self.sock.makefile("rwb")
        self._reply()                    # the banner
        if token is None:
            path = os.path.expanduser("~/.ivx_emu_console_auth_token")
            token = open(path).read().strip() if os.path.exists(path) else ""
        if token:
            self.cmd(f"auth {token}")

    def _reply(self):
        lines = []
        while True:
            l = self.f.readline()
            if not l:
                raise ConnectionError("console closed")
            l = l.decode().rstrip("\r\n")
            if l == "OK":
                return lines
            if l.startswith("KO:"):
                raise AssertionError(f"console: {l[3:].strip()}")
            lines.append(l)

    def cmd(self, line):
        """The lines before OK; AssertionError on KO."""
        self.f.write((line + "\n").encode())
        self.f.flush()
        return self._reply()

    def close(self):
        try:
            self.f.write(b"quit\n")
            self.f.flush()
        except OSError:
            pass
        self.sock.close()


class Events:
    """A live subscription to the trace: the events from now on (replay=True: the recent ones first)."""

    def __init__(self, stub, replay=False):
        self.q = queue.Queue()
        self.call = stub.StreamEvents(pb.StreamRequest(replay=replay))
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        try:
            for ev in self.call:
                self.q.put(ev)
        except grpc.RpcError:
            pass

    def wait(self, source=None, kind=None, text=None, timeout=60.0, since_ms=0):
        """The next event matching source/kind and whose detail contains text."""
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise Timeout(f"no event source={source} kind={kind} text={text!r} in {timeout} s")
            try:
                ev = self.q.get(timeout=left)
            except queue.Empty:
                continue
            if ev.t_ms < since_ms:
                continue
            if source and ev.source != source:
                continue
            if kind and ev.kind != kind:
                continue
            if text and text not in ev.detail_json:
                continue
            return ev

    def close(self):
        self.call.cancel()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class Emulator:
    def __init__(self, address=DEFAULT_LISTEN):
        self.channel = grpc.insecure_channel(address)
        self.stub = pbg.EmulatorStub(self.channel)
        self.left = Dial(self, pb.LEFT)
        self.right = Dial(self, pb.RIGHT)
        self.vehicle = Vehicle(self)

    def status(self):
        return self.stub.GetStatus(empty_pb2.Empty())

    def _vm(self, cmd, fresh=False):
        st = self.stub.SetVm(pb.VmRequest(command=cmd, fresh=fresh))
        if st.error:
            raise RuntimeError(st.error)
        return st

    def start(self, fresh=False):
        return self._vm(pb.VM_START, fresh)

    def stop(self):
        return self._vm(pb.VM_STOP)

    def pause(self):
        return self._vm(pb.VM_PAUSE)

    def resume(self):
        return self._vm(pb.VM_RESUME)

    def reset(self):
        return self._vm(pb.VM_RESET)

    def save_snapshot(self, name="base"):
        st = self.stub.SaveSnapshot(pb.SnapshotRequest(name=name))
        if st.error:
            raise RuntimeError(st.error)

    def load_snapshot(self, name="base"):
        st = self.stub.LoadSnapshot(pb.SnapshotRequest(name=name))
        if st.error:
            raise RuntimeError(st.error)

    def wait_guest(self, timeout=180.0):
        """Until the guest answers ssh (booted far enough for exec)."""
        return _wait(lambda: self.status().guest_ssh, timeout, 1.0, "the guest's ssh")

    def exec(self, command, timeout=30.0, check=False):
        r = self.stub.Exec(pb.ExecRequest(command=command, timeout_ms=int(timeout * 1000)))
        if check and r.exit_code != 0:
            raise AssertionError(f"guest: {command!r} exited {r.exit_code}: {r.stderr.strip()}")
        return r

    def put_file(self, path, data, mode="644"):
        """Write a file in the guest (through exec; fine for scripts and small fixtures)."""
        import base64
        blob = base64.b64encode(data.encode() if isinstance(data, str) else data).decode()
        self.exec(f"mkdir -p $(dirname {path}) && echo {blob} | base64 -d > {path} && chmod {mode} {path}",
                  check=True)

    def screenshot(self, path=None):
        """The guest's screen: (width, height, png bytes); written to path if given."""
        s = self.stub.GetScreenshot(pb.ScreenshotRequest(format="png"))
        if path:
            with open(path, "wb") as f:
                f.write(s.image)
        return s.width, s.height, s.image

    def events(self, replay=False):
        return Events(self.stub, replay)

    def record(self, on=True, path=""):
        return self.stub.SetRecording(pb.RecordingRequest(on=on, path=path))


def detail(ev):
    return json.loads(ev.detail_json or "{}")
