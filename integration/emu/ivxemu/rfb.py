"""ivxemu.rfb: the guest's screen, keyboard and pointer over QEMU's VNC server (RFB 3.8, RFC 6143), by a socket file.

    rfb = Rfb(path, on_size, on_frame, on_closed)       the callbacks come from its own thread
    rfb.start(); rfb.pointer(x, y, LEFT); rfb.key(0x3b, True)

Only what a QEMU on the same machine needs: no password, 32 bits a pixel, uncompressed (a frame of 1280x400 is 2 MB, some
milliseconds of a local socket), and QEMU's key message, which has the key's own number and so no keyboard layout in between.
Python's own library only.
"""
import socket
import struct
import threading

RAW, DESKTOP_SIZE, QEMU_KEYS = 0, -223, -258
LEFT, MIDDLE, RIGHT, WHEEL_UP, WHEEL_DOWN = 1, 2, 4, 8, 16


class RfbError(Exception):
    pass


class Rfb:
    def __init__(self, path, on_size=lambda w, h: None, on_frame=lambda box: None, on_closed=lambda why: None):
        self.path = path
        self.on_size, self.on_frame, self.on_closed = on_size, on_frame, on_closed
        self.width = self.height = 0
        self.pixels = bytearray()       # width * height * 4: blue, green, red, nothing
        self.lock = threading.Lock()    # held while pixels are changed: who draws them takes it
        self.frames = 0
        self.keys_by_number = False     # the server took QEMU_KEYS
        self._sock = None
        self._send = threading.Lock()
        self._closing = False

    # ---- the link -------------------------------------------------------------------
    def start(self):
        threading.Thread(target=self._run, daemon=True, name="rfb").start()
        return self

    def close(self):
        self._closing = True
        if self._sock:
            try:
                self._sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def _run(self):
        why = ""
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(5)
                s.connect(self.path)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 << 20)
                self._sock = s
                self._hello()
                s.settimeout(None)
                while True:
                    self._message()
        except (OSError, RfbError, struct.error) as e:
            why = "" if self._closing else str(e) or type(e).__name__
        self._sock = None
        self.on_closed(why)

    def _read(self, n):
        data = bytearray(n)
        self._into(memoryview(data))
        return data

    def _into(self, view):
        at, n = 0, len(view)
        while at < n:
            got = self._sock.recv_into(view[at:])
            if not got:
                raise RfbError("the screen's link was closed")
            at += got

    def _write(self, data):
        s = self._sock
        if not s:
            return False
        try:
            with self._send:
                s.sendall(data)
            return True
        except OSError:
            return False

    def _hello(self):
        if not self._read(12).startswith(b"RFB 003."):
            raise RfbError("not an RFB server")
        self._write(b"RFB 003.008\n")
        kinds = self._read(self._read(1)[0])
        if 1 not in kinds:
            raise RfbError("the server wants a password")
        self._write(b"\1")
        if struct.unpack(">I", self._read(4))[0]:
            raise RfbError("the server refused")
        self._write(b"\1")               # others may look too
        w, h = struct.unpack(">HH", self._read(4))
        self._read(16)                   # its own pixel format
        self._read(struct.unpack(">I", self._read(4))[0])
        self._write(struct.pack(">B3x4B3H3B3x", 0, 32, 24, 0, 1, 255, 255, 255, 16, 8, 0))
        kinds = (RAW, DESKTOP_SIZE, QEMU_KEYS)
        self._write(struct.pack(f">BxH{len(kinds)}i", 2, len(kinds), *kinds))
        self._size(w, h)
        self._ask(whole=True)

    def _size(self, w, h):
        with self.lock:
            self.width, self.height, self.pixels = w, h, bytearray(w * h * 4)
        self.on_size(w, h)

    def _ask(self, whole=False):
        self._write(struct.pack(">BB4H", 3, not whole, 0, 0, self.width, self.height))

    def _message(self):
        kind = self._read(1)[0]
        if kind == 0:
            self._update()
        elif kind == 1:                  # a colour map: none is used
            self._read(3)
            self._read(6 * struct.unpack(">H", self._read(2))[0])
        elif kind == 3:                  # the guest's clipboard
            self._read(3)
            self._read(struct.unpack(">I", self._read(4))[0])
        elif kind != 2:                  # 2 is the bell
            raise RfbError(f"unknown message {kind}")

    def _update(self):
        self._read(1)
        rects, resized, box = struct.unpack(">H", self._read(2))[0], False, None
        for _ in range(rects):
            x, y, w, h, kind = struct.unpack(">4Hi", self._read(12))
            if kind == RAW:
                if x + w > self.width or y + h > self.height:
                    raise RfbError("a piece outside of the screen")
                data = memoryview(self._read(w * h * 4))
                row, line = w * 4, self.width * 4
                with self.lock:
                    if w == self.width:
                        self.pixels[y * line:(y + h) * line] = data
                    else:
                        for i in range(h):
                            at = (y + i) * line + x * 4
                            self.pixels[at:at + row] = data[i * row:(i + 1) * row]
                box = (x, y, x + w, y + h) if box is None else (min(box[0], x), min(box[1], y), max(box[2], x + w), max(box[3], y + h))
            elif kind == DESKTOP_SIZE:
                self._size(w, h)
                resized = True
            elif kind == QEMU_KEYS:
                self.keys_by_number = True
            else:
                raise RfbError(f"unknown encoding {kind}")
        self._ask(whole=resized)         # the next one is on its way while this one is drawn
        if box:
            self.frames += 1
            self.on_frame((box[0], box[1], box[2] - box[0], box[3] - box[1]))

    # ---- hands ----------------------------------------------------------------------
    def pointer(self, x, y, buttons=0):
        x, y = min(max(int(x), 0), max(self.width - 1, 0)), min(max(int(y), 0), max(self.height - 1, 0))
        return self._write(struct.pack(">BBHH", 5, buttons, x, y))

    def key(self, number, down):
        """number: the key's own (ivxemu.keys), whatever is printed on it."""
        return self.keys_by_number and self._write(struct.pack(">BBHII", 255, 0, down, 0, number))
