"""ivxemu.godwit: an emulated Godwit dial, as a USB device of the IVX emulator's guest.

The dial is a vendor-defined USB HID device (TrailCurrent Godwit, dial-common/docs/protocol.md at
c63285a). This process *is* that device for QEMU: it speaks the usbredir protocol (the usb-host side)
to a QEMU `usb-redir` device, so the guest enumerates 303a:4005 "TrailCurrent Godwit Dial Left/Right"
and the head unit's own dial code reads and writes it through hidraw, unchanged.

    qemu ... -device qemu-xhci \
      -chardev socket,id=dialL,host=127.0.0.1,port=4011,reconnect=1 -device usb-redir,chardev=dialL
    DialDevice("left", 4011, log, on_change).start()      # in the control service (ivxemu.service)
    python -m ivxemu.godwit --side left --port 4011 --control /tmp/ivx-dial-left.sock   # alone

QEMU is the socket's client and reconnects: listening plugs the dial in, closing unplugs it (the
reconnect case the protocol's step 1 is about); DialDevice.set_plugged does both.

The dial's state is what the firmware keeps: the 5 ring LEDs, the 5 text fields, the committed face,
received icons, haptic ticks, and standby after 1.5 s without a ring frame (the head unit's heartbeat).
A control socket (JSON lines) drives the knob and reports that state, for the emulator's panel and for
tests: {"turn": n} {"press": true} {"release": true} {"state": true}; every change is pushed as
{"face": ...} etc. to each connected control client.

Not yet emulated: the firmware's CDC-ACM log interface (2 interfaces), so the configuration has the
HID interface only. nina-qt, 2026-12-21.
"""
import argparse, json, os, selectors, socket, struct, sys, threading, time

# --- the dial (dial_protocol.h) ---------------------------------------------------------------------
PROTO_VERSION = 1
REPORT_LEN = 63
IN_EVENT, IN_ICON_REQ, FEATURE_INFO = 0x01, 0x02, 0x03
OUT_RING, OUT_TEXT, OUT_FACE, OUT_ICON_BEGIN, OUT_ICON_DATA, OUT_CONTROL, OUT_HAPTIC = range(0x10, 0x17)
EV_DOWN, EV_UP, EV_TURN = 1, 2, 3
FIELDS = ["label", "value", "unit", "sub", "icon"]
FACE_KEYS = ["flags", "color", "value_px", "icon_px", "pager_count", "pager_on", "backlight",
             "scale", "scale_steps", "scale_pos"]
HEARTBEAT_S = 1.5

# --- USB descriptors (dial_usb.c, HID interface only) ----------------------------------------------
VID, PID, BCD = 0x303A, 0x4005, 0x0100
EP_OUT, EP_IN, EP_SIZE, INTERVAL = 0x03, 0x83, 64, 1


def report_descriptor():
    def rep(rid, usage, n, kind):  # HID_REPORT_ID, HID_USAGE, HID_REPORT_COUNT, Input/Output/Feature(Data,Var,Abs)
        return bytes([0x85, rid, 0x09, usage, 0x95, n, kind, 0x02])
    d = bytes([0x06, 0x00, 0xFF, 0x09, 0x01, 0xA1, 0x01, 0x15, 0x00, 0x26, 0xFF, 0x00, 0x75, 0x08])
    d += rep(IN_EVENT, 0x01, 2, 0x81) + rep(IN_ICON_REQ, 0x02, REPORT_LEN, 0x81)
    d += rep(FEATURE_INFO, 0x03, REPORT_LEN, 0xB1)
    for rid in range(OUT_RING, OUT_HAPTIC + 1):
        d += rep(rid, rid, REPORT_LEN, 0x91)
    return d + bytes([0xC0])


REPORT_DESC = report_descriptor()
DEVICE_DESC = struct.pack("<BBHBBBBHHHBBBB", 18, 1, 0x0200, 0, 0, 0, 64, VID, PID, BCD, 1, 2, 3, 1)
_iface = struct.pack("<BBBBBBBBB", 9, 4, 0, 0, 2, 3, 0, 0, 4)
_hid = struct.pack("<BBHBBBH", 9, 0x21, 0x0111, 0, 1, 0x22, len(REPORT_DESC))
_ep_in = struct.pack("<BBBBHB", 7, 5, EP_IN, 3, EP_SIZE, INTERVAL)
_ep_out = struct.pack("<BBBBHB", 7, 5, EP_OUT, 3, EP_SIZE, INTERVAL)
_body = _iface + _hid + _ep_in + _ep_out
CONFIG_DESC = struct.pack("<BBHBBBBB", 9, 2, 9 + len(_body), 1, 1, 0, 0x80, 50) + _body


def string_desc(s):
    b = s.encode("utf-16-le")
    return bytes([2 + len(b), 3]) + b


# --- usbredir (usbredirproto.h, protocol 0.7) ------------------------------------------------------
HELLO, DEV_CONNECT, DEV_DISCONNECT, RESET, IFACE_INFO, EP_INFO = 0, 1, 2, 3, 4, 5
SET_CONFIG, GET_CONFIG, CONFIG_STATUS, SET_ALT, GET_ALT, ALT_STATUS = 6, 7, 8, 9, 10, 11
START_INT, STOP_INT, INT_STATUS = 15, 16, 17
FILTER_REJECT, FILTER_FILTER, DISCONNECT_ACK = 22, 23, 24
CONTROL_PKT, BULK_PKT, ISO_PKT, INT_PKT = 100, 101, 102, 103
CAP_CONNECT_VERSION, CAP_EP_MAX_PACKET, CAP_64BIT_IDS, CAP_32BIT_BULK_LEN = 1, 4, 5, 6
OK, STALL, INVAL = 0, 4, 2
# QEMU needs ep_info max packet size, 64-bit ids and 32-bit bulk lengths for a device on an XHCI port
MY_CAPS = (1 << CAP_CONNECT_VERSION) | (1 << CAP_EP_MAX_PACKET) | (1 << CAP_64BIT_IDS) | (1 << CAP_32BIT_BULK_LEN)


class Dial:
    def __init__(self, side, log):
        self.side = side
        self.log = log
        self.ring = [[0, 0, 0]] * 5
        self.text = {f: "" for f in FIELDS}
        self.pending = dict(self.text)
        self.face = None
        self.icons = {}
        self.icon_rx = None
        self.haptics = 0
        self.last_ring = 0.0
        self.standby = True
        self.listeners = []
        self.lock = threading.Lock()

    def reset(self):
        """What a power cycle or a replug does: the dial forgets everything the head unit sent."""
        self.ring = [[0, 0, 0]] * 5
        self.text = {f: "" for f in FIELDS}
        self.pending = dict(self.text)
        self.face, self.icon_rx, self.want_icon = None, None, None
        self.icons = {}
        self.standby = True

    def info(self):
        p = bytes([PROTO_VERSION, 0 if self.side == "left" else 1]) + b"ivx-emu-0.1\0crowpanel-1.28"
        return p.ljust(REPORT_LEN, b"\0")

    def state(self):
        return {"side": self.side, "standby": self.standby, "ring": self.ring, "text": self.text,
                "face": self.face, "icons": sorted(self.icons), "haptics": self.haptics}

    def push(self, msg):
        for f in list(self.listeners):
            try:
                f(msg)
            except OSError:
                self.listeners.remove(f)

    def output(self, rid, p):
        """A report from the head unit (interrupt OUT or SET_REPORT), its ID stripped."""
        p = p.ljust(REPORT_LEN, b"\0")
        if rid == OUT_RING:
            self.ring = [list(p[i:i + 3]) for i in range(0, 15, 3)]
            self.last_ring = time.monotonic()
            if self.standby:
                self.standby = False
                self.push({"standby": False})
        elif rid == OUT_TEXT:
            if p[0] < len(FIELDS):
                self.pending[FIELDS[p[0]]] = p[1:].split(b"\0")[0].decode("utf-8", "replace")
        elif rid == OUT_FACE:
            self.text = dict(self.pending)
            self.face = dict(zip(FACE_KEYS, p[:10]))
            self.push({"face": self.face, "text": self.text})
            name = self.text["icon"]
            if name and (name, self.face["icon_px"]) not in self.icons:
                self.want_icon = (name, self.face["icon_px"])
        elif rid == OUT_ICON_BEGIN:
            self.icon_rx = (p[1:].split(b"\0")[0].decode(), p[0], bytearray(p[0] * p[0]))
        elif rid == OUT_ICON_DATA and self.icon_rx:
            name, px, buf = self.icon_rx
            off, n = p[0] | p[1] << 8, p[2]
            buf[off:off + n] = p[3:3 + n]
            if off + n >= len(buf):
                self.icons[(name, px)] = bytes(buf)
                self.icon_rx = None
                self.push({"icon": name, "px": px})
        elif rid == OUT_HAPTIC:
            if p[0]:
                self.haptics += 1
                self.push({"haptic": p[0]})
        elif rid == OUT_CONTROL:
            self.push({"control": p[0]})
        else:
            self.log(f"unknown output report {rid:#x}")

    want_icon = None


class Redir:
    """The usb-host side of usbredir, for one Dial, on one connected socket."""

    def __init__(self, sock, dial, log):
        self.s, self.dial, self.log = sock, dial, log
        self.peer_caps = 0
        self.buf = b""
        self.int_in_on = False
        self.next_id = 1 << 31
        self.id64 = False  # both hellos travel with 32-bit ids; 64-bit after, if both can
        self.wlock = threading.Lock()

    def both(self, cap):
        return (MY_CAPS >> cap) & 1 and (self.peer_caps >> cap) & 1

    def send(self, typ, hdr=b"", data=b"", pid=0):
        with self.wlock:
            head = struct.pack("<IIQ", typ, len(hdr) + len(data), pid) if self.id64 else \
                struct.pack("<III", typ, len(hdr) + len(data), pid & 0xFFFFFFFF)
            self.s.sendall(head + hdr + data)

    def hello(self):
        self.send(HELLO, b"ivx-emu godwit dial 0.1".ljust(64, b"\0") + struct.pack("<I", MY_CAPS))

    def connect(self):
        iface = struct.pack("<I", 1) + bytes([0] + [0] * 31) + bytes([3] + [0] * 31) + bytes(64)
        self.send(IFACE_INFO, iface)
        types, intervals, ifaces, mps = [255] * 32, [0] * 32, [0] * 32, [0] * 32
        for idx in (0, 16):
            types[idx], mps[idx] = 0, 64
        for ep in (EP_OUT, EP_IN):
            idx = ((ep & 0x80) >> 3) | (ep & 0x0F)
            types[idx], intervals[idx], mps[idx] = 3, INTERVAL, EP_SIZE
        ep = bytes(types) + bytes(intervals) + bytes(ifaces)
        if self.both(CAP_EP_MAX_PACKET):
            ep += struct.pack("<32H", *mps)
        self.send(EP_INFO, ep)
        dc = struct.pack("<BBBBHH", 1, 0, 0, 0, VID, PID)  # full speed
        if self.both(CAP_CONNECT_VERSION):
            dc += struct.pack("<H", BCD)
        self.send(DEV_CONNECT, dc)
        self.log("device connected")

    def interrupt_in(self, report):
        if self.int_in_on:
            self.next_id += 1
            self.send(INT_PKT, struct.pack("<BBH", EP_IN, OK, len(report)), report, self.next_id)

    def control(self, pid, hdr, data):
        ep, req, rtype, _, value, index, length = struct.unpack("<BBBBHHH", hdr)
        reply, status = b"", OK
        dtype, didx = value >> 8, value & 0xFF
        product = f"Godwit Dial {self.dial.side.capitalize()}"
        if rtype == 0x80 and req == 6:  # GET_DESCRIPTOR (device)
            reply = {1: DEVICE_DESC, 2: CONFIG_DESC}.get(dtype)
            if dtype == 3:
                strs = {0: bytes([4, 3, 0x09, 0x04]), 1: string_desc("TrailCurrent"),
                        2: string_desc(product), 3: string_desc("1V0E0D1A1L" + ("01" if self.dial.side == "left" else "02"))}
                reply = strs.get(didx)
            if reply is None:
                reply, status = b"", STALL
        elif rtype == 0x81 and req == 6 and dtype == 0x22:  # HID report descriptor
            reply = REPORT_DESC
        elif rtype == 0x81 and req == 6 and dtype == 0x21:
            reply = _hid
        elif rtype == 0x80 and req == 0:  # GET_STATUS
            reply = b"\0\0"
        elif rtype == 0x21 and req == 0x0A:  # SET_IDLE
            pass
        elif rtype == 0xA1 and req == 0x01:  # GET_REPORT
            if dtype == 3 and didx == FEATURE_INFO:
                reply = bytes([FEATURE_INFO]) + self.dial.info()
            else:
                status = STALL
        elif rtype == 0x21 and req == 0x09:  # SET_REPORT (output via control)
            if data:
                self.dial.output(didx or data[0], data[1:] if data[:1] == bytes([didx]) else data)
        else:
            self.log(f"control rtype={rtype:#x} req={req:#x} value={value:#x} stalled")
            status = STALL
        if rtype & 0x80:
            reply = reply[:length]
            self.send(CONTROL_PKT, struct.pack("<BBBBHHH", ep, req, rtype, status, value, index, len(reply)), reply, pid)
        else:
            self.send(CONTROL_PKT, struct.pack("<BBBBHHH", ep, req, rtype, status, value, index, len(data)), b"", pid)

    def packet(self, typ, pid, body):
        if typ == HELLO:
            caps = body[64:68]
            self.peer_caps = struct.unpack("<I", caps)[0] if len(caps) == 4 else 0
            name = body[:64].split(b"\0")[0].decode()
            self.id64 = bool(self.both(CAP_64BIT_IDS))
            self.log(f"peer hello {name!r} caps={self.peer_caps:#x} 64-bit ids={self.id64}")
            self.connect()
        elif typ == CONTROL_PKT:
            self.control(pid, body[:10], body[10:])
        elif typ == SET_CONFIG:
            self.send(CONFIG_STATUS, bytes([OK, body[0]]), pid=pid)
        elif typ == GET_CONFIG:
            self.send(CONFIG_STATUS, bytes([OK, 1]), pid=pid)
        elif typ == SET_ALT:
            self.send(ALT_STATUS, bytes([OK, body[0], body[1]]), pid=pid)
        elif typ == GET_ALT:
            self.send(ALT_STATUS, bytes([OK, body[0], 0]), pid=pid)
        elif typ == START_INT:
            self.int_in_on = body[0] == EP_IN
            self.send(INT_STATUS, bytes([OK if self.int_in_on else INVAL, body[0]]), pid=pid)
        elif typ == STOP_INT:
            self.int_in_on = False
            self.send(INT_STATUS, bytes([OK, body[0]]), pid=pid)
        elif typ == INT_PKT:  # OUT on EP 0x03: [report id, payload...]
            ep, _, n = struct.unpack("<BBH", body[:4])
            data = body[4:4 + n]
            if ep == EP_OUT and data:
                self.dial.output(data[0], data[1:])
            self.send(INT_PKT, struct.pack("<BBH", ep, OK, n), b"", pid)
        elif typ == RESET:
            self.log("reset")
        elif typ in (FILTER_FILTER, FILTER_REJECT, DISCONNECT_ACK):
            pass
        else:
            self.log(f"unhandled usbredir packet {typ}")

    def run(self):
        self.hello()
        while True:
            chunk = self.s.recv(65536)
            if not chunk:
                return
            self.buf += chunk
            while True:
                hs = 16 if self.id64 else 12
                if len(self.buf) < hs:
                    break
                typ, length, pid = struct.unpack("<IIQ" if self.id64 else "<III", self.buf[:hs])
                if len(self.buf) < hs + length:
                    break
                body, self.buf = self.buf[hs:hs + length], self.buf[hs + length:]
                self.packet(typ, pid, body)


class DialDevice:
    """One dial as the control service runs it: the usbredir endpoint QEMU connects to, the
    firmware's timers, and the knob. on_change(state_dict, what) is called on every change."""

    def __init__(self, side, port, log=None, on_change=None):
        self.side, self.port = side, port
        self.log = log or (lambda m: None)
        self.on_change = on_change or (lambda st, what: None)
        self.dial = Dial(side, self.log)
        self.dial.listeners.append(lambda m: self.on_change(self.state(), m))
        self.redir = None
        self.plugged = False
        self._srv = None
        self._conn = None
        self._lock = threading.Lock()

    def state(self):
        st = self.dial.state()
        st.update(plugged=self.plugged, connected=self.redir is not None, port=self.port)
        return st

    def start(self):
        threading.Thread(target=self._ticker, daemon=True, name=f"dial-{self.side}-tick").start()
        self.set_plugged(True)
        return self

    def set_plugged(self, on):
        with self._lock:
            if on and not self.plugged:
                self._srv = socket.create_server(("127.0.0.1", self.port))
                self.plugged = True
                threading.Thread(target=self._serve, args=(self._srv,), daemon=True,
                                 name=f"dial-{self.side}").start()
                self.log(f"plugged: waiting for QEMU on 127.0.0.1:{self.port}")
            elif not on and self.plugged:
                self.plugged = False
                for s in (self._srv, self._conn):
                    if s:
                        try:
                            s.shutdown(socket.SHUT_RDWR)
                        except OSError:
                            pass
                        s.close()
                self._srv = self._conn = None
                self.log("unplugged")
        self.on_change(self.state(), {"plugged": on})
        return self.state()

    def _serve(self, srv):
        while self.plugged and srv is self._srv:
            try:
                conn, _ = srv.accept()
            except OSError:
                return
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self._conn = conn
            self.dial.reset()
            r = Redir(conn, self.dial, self.log)
            self.redir = r
            self.log("QEMU connected")
            self.on_change(self.state(), {"connected": True})
            try:
                r.run()
            except OSError as e:
                self.log(f"link lost: {e}")
            self.redir = None
            self.dial.standby = True
            self.log("QEMU disconnected")
            self.on_change(self.state(), {"connected": False})

    def event(self, kind, arg=0):
        r = self.redir
        if not r or not r.int_in_on:
            return False
        r.interrupt_in(bytes([IN_EVENT, kind, arg & 0xFF]))
        return True

    def turn(self, n):
        ok = True
        while n:
            step = max(-127, min(127, n))
            ok = self.event(EV_TURN, step) and ok
            n -= step
        return ok

    def press(self):
        return self.event(EV_DOWN)

    def release(self):
        return self.event(EV_UP)

    def _ticker(self):  # heartbeat watch and icon requests, as the firmware does
        dial, last_req = self.dial, 0.0
        while True:
            time.sleep(0.1)
            now = time.monotonic()
            if not dial.standby and now - dial.last_ring > HEARTBEAT_S:
                dial.standby = True
                dial.push({"standby": True})
            r = self.redir
            if dial.want_icon and r and now - last_req > 1.0:
                name, px = dial.want_icon
                if (name, px) in dial.icons:
                    dial.want_icon = None
                else:
                    r.interrupt_in(bytes([IN_ICON_REQ, px]) + name.encode()[:REPORT_LEN - 1].ljust(REPORT_LEN - 1, b"\0"))
                    last_req = now


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--side", choices=["left", "right"], required=True)
    ap.add_argument("--port", type=int, required=True, help="TCP port QEMU's usb-redir chardev connects to")
    ap.add_argument("--control", help="unix socket for the panel and tests (JSON lines)")
    a = ap.parse_args()
    log = lambda m: print(f"[dial {a.side}] {m}", file=sys.stderr, flush=True)
    dev = DialDevice(a.side, a.port, log)

    def control_client(conn):
        f = conn.makefile("rwb", buffering=0)
        send = lambda m: f.write((json.dumps(m) + "\n").encode())
        dev.dial.listeners.append(send)
        send(dev.state())
        for line in f:
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if "turn" in m:
                dev.turn(int(m["turn"]))
            if m.get("press"):
                dev.press()
            if m.get("release"):
                dev.release()
            if "plugged" in m:
                dev.set_plugged(bool(m["plugged"]))
            if m.get("state"):
                send(dev.state())

    if a.control:
        if os.path.exists(a.control):
            os.unlink(a.control)
        cs = socket.socket(socket.AF_UNIX)
        cs.bind(a.control)
        cs.listen()
        threading.Thread(target=lambda: [threading.Thread(target=control_client, args=(cs.accept()[0],),
                                                          daemon=True).start() for _ in iter(int, 1)],
                         daemon=True).start()
    dev.start()
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
