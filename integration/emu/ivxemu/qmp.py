"""ivxemu.qmp: a small QEMU Machine Protocol client (JSON over a unix socket).

command() sends one command and waits for its answer; asynchronous QEMU events
(STOP, RESUME, RESET, SHUTDOWN, DEVICE_DELETED, ...) go to on_event(name, data).
"""
import itertools
import json
import socket
import threading


class QmpError(Exception):
    pass


class Qmp:
    def __init__(self, path, on_event=None):
        self.path = path
        self.on_event = on_event or (lambda name, data: None)
        self._sock = None
        self._ids = itertools.count(1)
        self._waiting = {}
        self._lock = threading.Lock()
        self.closed = threading.Event()

    def connect(self, timeout=5.0):
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(timeout)
        s.connect(self.path)
        self._file = s.makefile("rwb", buffering=0)
        greeting = json.loads(self._file.readline())
        if "QMP" not in greeting:
            raise QmpError(f"not a QMP greeting: {greeting}")
        s.settimeout(None)
        self._sock = s
        threading.Thread(target=self._reader, daemon=True, name="qmp").start()
        self.command("qmp_capabilities")
        return greeting["QMP"].get("version", {})

    def _reader(self):
        try:
            for line in self._file:
                msg = json.loads(line)
                if "event" in msg:
                    self.on_event(msg["event"], msg.get("data", {}))
                    continue
                slot = self._waiting.pop(msg.get("id"), None)
                if slot:
                    slot[1] = msg
                    slot[0].set()
        except (OSError, ValueError):
            pass
        finally:
            self.closed.set()
            for ev, _ in list(self._waiting.values()):
                ev.set()

    def command(self, name, timeout=30.0, **arguments):
        if self.closed.is_set():
            raise QmpError("QMP connection closed")
        cid = next(self._ids)
        slot = [threading.Event(), None]
        self._waiting[cid] = slot
        msg = {"execute": name, "id": cid}
        if arguments:
            msg["arguments"] = arguments
        with self._lock:
            self._file.write((json.dumps(msg) + "\n").encode())
        if not slot[0].wait(timeout):
            self._waiting.pop(cid, None)
            raise QmpError(f"{name}: no answer in {timeout} s")
        ans = slot[1]
        if ans is None:
            raise QmpError(f"{name}: QMP connection closed")
        if "error" in ans:
            raise QmpError(f"{name}: {ans['error'].get('desc', ans['error'])}")
        return ans.get("return")

    def hmp(self, line, timeout=60.0):
        """A human-monitor command (savevm/loadvm have no QMP command in QEMU 6.2)."""
        out = self.command("human-monitor-command", timeout=timeout, **{"command-line": line})
        return out or ""

    def close(self):
        if self._sock:
            try:
                self._sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self._sock.close()
