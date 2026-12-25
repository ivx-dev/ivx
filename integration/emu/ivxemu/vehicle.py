"""ivxemu.vehicle: vehicle signals into the guest, and the VSS they become.

The Android Emulator's car-data page reaches the guest's VHAL over a pipe. Here the
receiving end is the FlexRay gateway's stand-in in the guest (ivx-flexgw-sim, image
package of meta-ivx-emu), over the virtio-serial port org.ivx.flexgw.0. Signals are
addressed by VSS path: the stand-in publishes them into the KUKSA Databroker as a
provider, the seam where the vehicle's gateway and signal mapper hand over (the mapper is
what changes from platform to platform). It also provides the actuators nobody else
does and reports the HMI's requests. A CAN route (DBC frames on can0, for a CAN-based
mapper) stays for testing such a mapper.

Readback goes to the Databroker directly (forwarded to 127.0.0.1:15555), with the image's
read-only dashboard token: it shows what the Databroker holds, not what was sent.

    FlexGateway   the host end of the link (QEMU's chardev connects to it)
    Vss           Databroker readback (KUKSA v2 GetValues)
    to_py/to_pb   VSS values between Python and ivxemu.v1.Value
"""
import json
import os
import socket
import threading
from pathlib import Path

from .v1 import emulator_pb2 as pb


class GatewayDown(RuntimeError):
    pass


# ---- values -------------------------------------------------------------------------

def to_pb(v):
    if isinstance(v, bool):
        return pb.Value(bool_value=v)
    if isinstance(v, int):
        return pb.Value(int_value=v)
    if isinstance(v, float):
        return pb.Value(double_value=v)
    if isinstance(v, (list, tuple)):
        if all(isinstance(x, bool) for x in v) and v:
            return pb.Value(bools=pb.Bools(values=v))
        if all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v) and v:
            return pb.Value(numbers=pb.Numbers(values=[float(x) for x in v]))
        return pb.Value(strings=pb.Strings(values=[str(x) for x in v]))
    if v is None:
        return pb.Value()
    return pb.Value(string_value=str(v))


def to_py(m):
    k = m.WhichOneof("kind")
    if k is None:
        return None
    v = getattr(m, k)
    return list(v.values) if k in ("strings", "numbers", "bools") else v


def parse_text(s):
    """A value typed by a person or a console: JSON if it parses (true, 42, 1.5, [..]), else the text."""
    try:
        return json.loads(s)
    except ValueError:
        return s


def text(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        return f"{v:.6g}"
    if isinstance(v, list):
        return json.dumps(v)
    return str(v)


# ---- the link to the stand-in ---------------------------------------------------------

STATE_KEYS = ("feed", "period_ms", "published", "errors", "last_error", "broker", "vss", "targets",
              "actuators", "can")


class FlexGateway:
    def __init__(self, port, emit, host="127.0.0.1"):
        self.emit = emit                 # emit(source, kind, detail)
        self.lock = threading.Lock()
        self.conn = None                 # QEMU's chardev connection
        self.guest_open = None           # the guest side of the port (QMP VSERPORT_CHANGE); None: unknown
        self.hello = None                # the stand-in's last hello
        self.last = {}                   # the stand-in's last reported state
        self.vss_cat = None              # (sha256, catalog reply)
        self.dbc_cat = None
        # what the emulator wants, put back after the stand-in restarts
        self.desired_vss = {}
        self.desired_can = {}
        self.feed, self.period_ms = True, 100
        self.provide, self.echo = True, True
        self.error = ""
        self.seq = 0
        self.pending = {}                # seq -> [threading.Event, reply]
        self.listeners = []              # fn(message) for unsolicited messages (actuate)
        self.srv = socket.create_server((host, port), reuse_port=False)
        threading.Thread(target=self._accept, daemon=True, name="flexgw-accept").start()

    # ---- the link -------------------------------------------------------------------
    def _accept(self):
        while True:
            conn, _ = self.srv.accept()
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            with self.lock:
                old, self.conn, self.hello = self.conn, conn, None
            if old:
                old.close()
            self.emit("gateway", "link", {"qemu": "connected"})
            threading.Thread(target=self._read, args=(conn,), daemon=True, name="flexgw-read").start()
            try:
                self._send_raw({"op": "hello", "seq": 0}, conn)
            except GatewayDown:
                pass

    def _read(self, conn):
        buf = b""
        while True:
            try:
                chunk = conn.recv(1 << 20)
            except OSError:
                chunk = b""
            if not chunk:
                break
            buf += chunk
            *lines, buf = buf.split(b"\n")
            for line in lines:
                if line.strip():
                    try:
                        self._on_message(json.loads(line))
                    except ValueError:
                        self.emit("gateway", "garbage", {"line": line[:200].decode("utf-8", "replace")})
        with self.lock:
            if self.conn is conn:
                self.conn, self.hello, self.guest_open = None, None, None
        self.emit("gateway", "link", {"qemu": "disconnected"})

    def _on_message(self, m):
        op, seq = m.get("op"), m.get("seq", 0)
        self.guest_open = True           # it spoke (QEMU's VSERPORT_CHANGE may come later)
        if op in ("hello", "ack", "state"):
            self.last.update({k: m[k] for k in STATE_KEYS if k in m})
        if op == "hello":
            first = self.hello is None or seq == 0
            self.hello = m
            if m.get("protocol", 1) < 2:
                self.error = "the image's ivx-flexgw-sim is protocol 1 (CAN only): rebuild the image"
            self.emit("gateway", "hello", {"protocol": m.get("protocol"), "catalog": m.get("catalog"),
                                          "broker": m.get("broker"), "feed": m.get("feed")})
            if first:
                threading.Thread(target=self._restore, args=(m,), daemon=True).start()
        elif op == "actuate":
            self.last.setdefault("targets", {}).update(m.get("values") or {})
            self.emit("gateway", "actuate", {"values": m.get("values"), "echoed": m.get("echoed")})
            for fn in list(self.listeners):
                fn(m)
        with self.lock:
            p = self.pending.get(seq) if seq else None
        if p:
            p[1] = m
            p[0].set()

    def _restore(self, hello):
        """A stand-in that (re)started publishes nothing: put back what the emulator had set."""
        try:
            if hello.get("feed") != self.feed or hello.get("period_ms") != self.period_ms:
                self.request({"op": "feed", "on": self.feed, "period_ms": self.period_ms})
            act = hello.get("actuators") or {}
            if act.get("provide") != self.provide or act.get("echo") != self.echo:
                self.request({"op": "actuators", "provide": self.provide, "echo": self.echo})
            have = hello.get("vss") or {}
            missing = {k: v for k, v in self.desired_vss.items() if have.get(k) != v}
            if missing:
                self.request({"op": "vss", "values": missing}, timeout=5)
                self.emit("gateway", "restored", {"vss": missing})
            have = ((hello.get("can") or {}).get("values")) or {}
            missing = {k: v for k, v in self.desired_can.items() if have.get(k) != v}
            if missing and hello.get("can"):
                self.request({"op": "set", "values": missing})
                self.emit("gateway", "restored", {"can": missing})
        except GatewayDown as e:
            self.emit("gateway", "error", {"restore": str(e)})

    def _send_raw(self, obj, conn=None):
        conn = conn or self.conn
        if not conn:
            raise GatewayDown("QEMU is not connected to the gateway link (VM not running)")
        try:
            conn.sendall((json.dumps(obj) + "\n").encode())
        except OSError as e:
            raise GatewayDown(f"gateway link: {e}")

    def request(self, obj, timeout=3.0):
        if self.guest_open is False:
            raise GatewayDown("the guest has not opened org.ivx.flexgw.0 (ivx-flexgw-sim not running)")
        with self.lock:
            self.seq += 1
            seq = obj["seq"] = self.seq
            p = self.pending[seq] = [threading.Event(), None]
        try:
            self._send_raw(obj)
            if not p[0].wait(timeout):
                raise GatewayDown("no answer from the gateway stand-in in the guest (ivx-flexgw-sim)")
        finally:
            with self.lock:
                self.pending.pop(seq, None)
        if p[1].get("op") == "error":
            raise GatewayDown(p[1].get("error", "gateway error"))
        return p[1]

    def on_qmp(self, name, data):
        if name == "VSERPORT_CHANGE" and data.get("id") == "flexgwport":
            self.guest_open = bool(data.get("open"))
            if not self.guest_open:
                self.hello = None
            self.emit("gateway", "port", {"guest_open": self.guest_open})

    # ---- what the service offers ------------------------------------------------------
    def connected(self):
        return self.conn is not None and self.hello is not None and self.guest_open is not False

    def _hello(self):
        if not self.hello:
            try:
                self.request({"op": "hello"})
            except GatewayDown:
                pass
        return self.hello or {}

    def vss_catalog(self):
        """The stand-in's catalog reply (leaves: the Databroker's VSS), cached by its sha256."""
        sha = (self._hello().get("catalog") or {}).get("vss_sha256")
        if not self.vss_cat or not sha or self.vss_cat[0] != sha:
            r = self.request({"op": "catalog", "kind": "vss"}, timeout=15)
            self.vss_cat = (r.get("sha256"), r)
        return self.vss_cat[1]

    def leaves(self):
        try:
            return {l["path"]: l for l in self.vss_catalog().get("leaves", [])}
        except GatewayDown:
            return {}

    def dbc_catalog(self):
        sha = (self._hello().get("catalog") or {}).get("dbc_sha256")
        if not self.dbc_cat or self.dbc_cat[0] != sha:
            r = self.request({"op": "catalog", "kind": "dbc"}, timeout=5)
            self.dbc_cat = (r.get("sha256"), r)
        return self.dbc_cat[1]

    def _call(self, obj, kind, detail=None, timeout=3.0):
        self.error = ""
        try:
            r = self.request(obj, timeout=timeout)
        except GatewayDown as e:
            self.error = str(e)
            raise
        self.emit("gateway", kind, detail if detail is not None else {k: v for k, v in obj.items() if k != "seq"})
        return r

    def set_vss(self, values, term_ms=0):
        """With a term the stand-in releases a value by itself when it is not set again in time: whoever feeds a drive
        may die. Such values are not put back after a restart, and no value of theirs is in the trace: it may be a place."""
        if not term_ms:
            r = self._call({"op": "vss", "values": values}, "vss", timeout=5)
            self.desired_vss.update(r.get("accepted") or {})
            self.emit("gateway", "vss.result", {k: r.get(k) for k in ("accepted", "unknown", "rejected", "clamped")})
            return r
        if self._hello().get("protocol", 1) < 3:   # it would keep them for ever, and say nothing of that
            self.error = "the image's ivx-flexgw-sim knows no term (protocol 3): a newer image"
            raise GatewayDown(self.error)
        r = self._call({"op": "vss", "values": values, "term_ms": term_ms}, "vss",
                       {"values": len(values), "term_ms": term_ms}, timeout=5)
        for p in r.get("accepted") or {}:
            self.desired_vss.pop(p, None)
        return r

    def release(self, paths=None, can=False):
        if paths is None:
            self.desired_vss.clear()
        for p in paths or []:
            self.desired_vss.pop(p, None)
        if can:
            self.desired_can.clear()
        return self._call({"op": "release", "all": paths is None, "paths": list(paths or []), "can": can}, "release")

    def set_actuators(self, provide, echo):
        self.provide, self.echo = provide, echo
        return self._call({"op": "actuators", "provide": provide, "echo": echo}, "actuators")

    def set_feed(self, on, period_ms=0):
        self.feed = on
        if period_ms:
            self.period_ms = period_ms
        return self._call({"op": "feed", "on": on, "period_ms": self.period_ms}, "feed")

    def set_can(self, values):
        self.desired_can.update(values)
        r = self._call({"op": "set", "values": values}, "set")
        for k in r.get("unknown", []):
            self.desired_can.pop(k, None)
        self.desired_can.update(r.get("clamped", {}))
        return r

    def raw(self, frame_id, data_hex):
        return self._call({"op": "raw", "id": frame_id, "data": data_hex}, "raw")

    def state(self):
        s = self.last
        broker = s.get("broker") or {}
        act = s.get("actuators") or {}
        can = s.get("can") or {}
        return {"connected": self.connected(), "feed": s.get("feed", self.feed),
                "period_ms": s.get("period_ms", self.period_ms), "published": s.get("published", 0),
                "vss": s.get("vss") or {}, "targets": s.get("targets") or {},
                "broker": bool(broker.get("connected")), "broker_error": broker.get("error", ""),
                "broker_version": broker.get("version", ""), "vss_leaves": broker.get("leaves", 0),
                "provide": act.get("provide", self.provide), "echo": act.get("echo", self.echo),
                "claimed": act.get("claimed", 0), "others": act.get("others") or [],
                "last_error": s.get("last_error", ""), "error": self.error,
                "frames": can.get("frames", 0), "values": can.get("values") or {}, "can": can.get("iface", ""),
                "dbc": can.get("dbc", "")}


class Vss:
    """The KUKSA Databroker in the guest, read with the read-only token the image made for this
    (an image from before 2026-12-23: AGL's published one)."""

    TOKEN = "cat /etc/ivx/vehicle/ivxemu.token 2>/dev/null || cat /etc/xdg/AGL/dashboard/dashboard.token"

    def __init__(self, vm, port=15555):
        self.vm, self.port = vm, port
        self.creds = None                 # (pid, ca bytes, token)
        self.stub = self.channel = None

    def _connect(self):
        import grpc
        from kuksa.val.v2 import val_pb2_grpc
        pid = self.vm.proc.pid if self.vm.proc else 0
        if not self.creds or self.creds[0] != pid:
            rc, out, err = self.vm.exec(f"cat /etc/kuksa-val/CA.pem; echo '@@token'; {self.TOKEN}",
                                        timeout=10)
            if rc != 0 or "@@token" not in out:
                raise RuntimeError(f"cannot read the Databroker's CA/token from the guest: {err.strip() or rc}")
            ca, token = out.split("@@token\n", 1)
            Path(os.path.join(self.vm.cfg.run_dir, "kuksa-ca.pem")).write_text(ca)
            self.creds = (pid, ca.encode(), token.strip())
            self.close()
        if not self.stub:
            self.channel = grpc.secure_channel(f"127.0.0.1:{self.port}", grpc.ssl_channel_credentials(self.creds[1]),
                                               options=[("grpc.ssl_target_name_override", "localhost")])
            self.stub = val_pb2_grpc.VALStub(self.channel)
        return self.stub

    def close(self):
        if self.channel:
            self.channel.close()
        self.stub = self.channel = None

    def get(self, paths):
        """[{path, value, timestamp_ms, available}] (available False: no value published yet)."""
        from kuksa.val.v2 import types_pb2, val_pb2
        try:
            stub = self._connect()
            md = [("authorization", f"Bearer {self.creds[2]}")]
            out = []
            # one GetValues per chunk; a path the Databroker does not know fails the whole call
            for i in range(0, len(paths), 200):
                chunk = list(paths[i:i + 200])
                r = stub.GetValues(val_pb2.GetValuesRequest(signal_ids=[types_pb2.SignalID(path=p) for p in chunk]),
                                   metadata=md, timeout=5)
                for p, dp in zip(chunk, r.data_points):
                    k = dp.value.WhichOneof("typed_value") if dp.HasField("value") else None
                    v = getattr(dp.value, k) if k else None
                    if k and k.endswith("_array"):
                        v = list(v.values)
                    ts = dp.timestamp.seconds * 1000 + dp.timestamp.nanos // 1000000 if dp.HasField("timestamp") else 0
                    out.append({"path": p, "value": v, "available": k is not None, "timestamp_ms": ts})
            return out
        except Exception:
            self.close()
            raise
