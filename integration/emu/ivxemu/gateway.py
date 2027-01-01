"""ivxemu.gateway: the host end of the link to the FlexRay gateway's stand-in in the guest (ivxemu.vehicle says what it is for).
Python's own library only: ./demo runs without the emulator's packages.
"""
import json
import os
import socket
import threading
import time
from pathlib import Path


class GatewayDown(RuntimeError):
    pass


def unplaced(values):
    """For the events, which a rig keeps as evidence: that a place was said, and never which."""
    return {k: "not recorded" if k.startswith("Vehicle.CurrentLocation.") else v for k, v in (values or {}).items()}


# ---- the link to the stand-in ---------------------------------------------------------

STATE_KEYS = ("feed", "period_ms", "published", "errors", "last_error", "broker", "vss", "targets",
              "actuators", "can")


class FlexGateway:
    BROKER_AGAIN = 1.0                   # seconds

    def __init__(self, port, emit, host="127.0.0.1", path=None, dial=None, restore=True):
        """path: a socket file instead of the port, for a guest of its own. dial: (host, port) of a stand-in that listens
        itself (its --listen): beside a Databroker on a developer's machine, or on a rig; or a function that connects. restore False: what the stand-in
        provides, echoes and repeats stays as it was started; else it is made to be what this end wants."""
        self.restore = restore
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
        self.closed = False
        self.srv = None
        if dial:
            threading.Thread(target=self._dial, args=(dial,), daemon=True, name="flexgw-dial").start()
            return
        if path:
            Path(path).unlink(missing_ok=True)
            self.srv = socket.socket(socket.AF_UNIX)
            self.srv.bind(path)
            os.chmod(path, 0o600)
            self.srv.listen()
        else:
            self.srv = socket.create_server((host, port), reuse_port=False)
        threading.Thread(target=self._accept, daemon=True, name="flexgw-accept").start()

    # ---- the link -------------------------------------------------------------------
    def close(self):
        self.closed = True
        for s in (self.srv, self.conn):
            if s:
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                s.close()

    def _dial(self, to):
        """to: (host, port), or a function that gives a connected socket or None (the dashboard's ssh, ivxemu.dash)."""
        while not self.closed:
            try:
                conn = to() if callable(to) else socket.create_connection(to, timeout=2)
            except OSError:
                conn = None
            if conn is None:
                time.sleep(0.2)
                continue
            conn.settimeout(None)
            self._linked(conn, join=True)

    def _accept(self):
        while not self.closed:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            self._linked(conn)

    def _linked(self, conn, join=False):
        """A peer's connection: the newest counts."""
        if conn.family != socket.AF_UNIX:
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        with self.lock:
            old, self.conn, self.hello = self.conn, conn, None
        if old:
            old.close()
        self.emit("gateway", "link", {"qemu": "connected"})
        reader = threading.Thread(target=self._read, args=(conn,), daemon=True, name="flexgw-read")
        reader.start()
        try:
            self._send_raw({"op": "hello", "seq": 0}, conn)
        except GatewayDown:
            pass
        if join:
            reader.join()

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
                        self.emit("gateway", "garbage", {"bytes": len(line)})     # it may have a place in it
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
            if first and self.restore:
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
        """A stand-in that (re)started publishes nothing: put back what the emulator had set. As the guest starts it is there
        before the Databroker, and until it has the Databroker's catalog every path is unknown to it: that is waited for."""
        conn = self.conn
        ready = lambda broker: broker.get("connected", True) and broker.get("leaves", 1)
        while not ready(hello.get("broker") or {}):
            time.sleep(self.BROKER_AGAIN)
            if self.closed or self.conn is not conn:
                return                   # the next one's hello comes here too
            try:
                hello = self.request({"op": "hello"})
            except GatewayDown:
                pass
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
                self.emit("gateway", "restored", {"vss": unplaced(missing)})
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
            r = self._call({"op": "vss", "values": values}, "vss", {"op": "vss", "values": unplaced(values)}, timeout=5)
            self.desired_vss.update(r.get("accepted") or {})
            self.emit("gateway", "vss.result", {"unknown": r.get("unknown"),
                                                **{k: unplaced(r.get(k)) for k in ("accepted", "rejected", "clamped")}})
            return r
        if not self._hello():
            self.request({"op": "hello"})          # says why there is no link
        if self._hello().get("protocol", 1) < 3:   # it would keep them for ever, and say nothing of that
            self.error = "the image's ivx-flexgw-sim knows no term (protocol 3): a newer image"
            raise GatewayDown(self.error)
        r = self._call({"op": "vss", "values": values, "term_ms": term_ms}, "vss",
                       {"values": len(values), "term_ms": term_ms}, timeout=5)
        for p in r.get("accepted") or {}:
            self.desired_vss.pop(p, None)
        return r

    def heard(self, paths, ms=1000):
        """Those of paths that somebody else publishes; None: a stand-in that cannot say it (before 26 December)."""
        try:
            return self.request({"op": "heard", "paths": list(paths), "ms": ms}, timeout=ms / 1000 + 5).get("heard")
        except GatewayDown as e:
            if "unknown op" in str(e):
                return None
            raise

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
