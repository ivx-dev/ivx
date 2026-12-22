"""ivxemu.console: the emulator console, a text socket for scripts and tests.

As the Android Emulator's console (telnet localhost 5554: "geo fix", "sensor set", ...),
one line per command, answered by lines and then "OK" or "KO: <why>". It drives the same
objects as the gRPC service, so a test in any language (or a person with nc) can set VSS
signals, watch the HMI's actuator requests, turn the dials and run the VM.

    nc localhost 50071
    auth <token from ~/.ivx_emu_console_auth_token>
    vss set Vehicle.Speed 50 Vehicle.Powertrain.Transmission.SelectedGear 127
    vss get Vehicle.Speed
    OK

The token file is made on first start (0600); an empty file means no authentication, as
Android's ~/.emulator_console_auth_token.
"""
import json
import os
import secrets
import shlex
import socket
import socketserver
import threading
import time

from .vehicle import GatewayDown, parse_text, text

TOKEN_FILE = os.path.expanduser("~/.ivx_emu_console_auth_token")

HELP = """\
help [command]                         this list
auth <token>                           the token in ~/.ivx_emu_console_auth_token
vss list [prefix]                      the VSS catalog (path, type, datatype, unit, range)
vss info <path>                        one leaf, with its description and allowed values
vss get <path|prefix.*> ...            what the Databroker holds (value, age)
vss set <path> <value> [<path> <value> ...]   publish through the gateway stand-in
vss release <path> ... | all           stop publishing (the Databroker keeps the last value)
vss targets                            the HMI's last request per actuator
vss actuators [provide on|off] [echo on|off]   the stand-in as the vehicle for free actuators
gateway [status]                       the gateway stand-in
gateway feed on|off [period_ms]        off: gateway loss, nothing is published
can set <signal> <value> ...           CAN route: DBC signals onto can0
can raw <id-hex> <data-hex>            CAN route: one raw frame
dial left|right turn <n> | press | release | click | hold <ms>
vm status | start | start-fresh | stop | pause | resume | reset | power
screenshot <file.png>                  the guest's screen
quit                                   close the connection"""


def ensure_token():
    if not os.path.exists(TOKEN_FILE):
        fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(18) + "\n")
    return open(TOKEN_FILE).read().strip()


class Fail(Exception):
    pass


def on_off(s):
    if s not in ("on", "off"):
        raise Fail(f"on or off, not {s!r}")
    return s == "on"


class Commands:
    def __init__(self, emu):
        self.emu = emu                    # ivxemu.service.Emulator
        self.gw = emu.gateway

    def run(self, words):
        cmd, args = words[0].lower(), words[1:]
        fn = getattr(self, "c_" + cmd.replace("-", "_"), None)
        if not fn:
            raise Fail(f"unknown command {cmd!r}, try 'help'")
        try:
            return fn(args) or []
        except GatewayDown as e:
            raise Fail(str(e))
        except (IndexError, ValueError) as e:
            raise Fail(f"bad arguments ({e}); try 'help {cmd}'")

    def c_help(self, a):
        if a:
            return [l for l in HELP.splitlines() if l.startswith(a[0])] or [f"no command {a[0]!r}"]
        return HELP.splitlines()

    # ---- vss ------------------------------------------------------------------------
    def c_vss(self, a):
        sub, a = a[0], a[1:]
        leaves = self.gw.leaves()
        if sub == "list":
            pre = a[0] if a else ""
            return [self._leaf_line(l) for p, l in sorted(leaves.items()) if p.startswith(pre)]
        if sub == "info":
            l = leaves.get(a[0])
            if not l:
                raise Fail(f"not in the catalog: {a[0]}")
            out = [self._leaf_line(l)]
            if l.get("allowed"):
                out.append("allowed: " + ", ".join(map(text, l["allowed"])))
            if l.get("description"):
                out.append(l["description"])
            return out
        if sub == "get":
            paths = []
            for p in a:
                if p.endswith("*"):
                    paths += [q for q in sorted(leaves) if q.startswith(p[:-1])]
                else:
                    paths.append(p)
            unknown = [p for p in paths if leaves and p not in leaves]
            if unknown:
                raise Fail("not in the catalog: " + ", ".join(unknown))
            try:
                vals = self.emu.vss.get(paths)
            except Exception as e:
                raise Fail(f"Databroker: {e}")
            now = time.time() * 1000
            return [f"{v['path']} = {text(v['value'])}  ({(now - v['timestamp_ms']) / 1000:.1f} s ago)"
                    if v["available"] else f"{v['path']} = (no value)" for v in vals]
        if sub == "set":
            if not a or len(a) % 2:
                raise Fail("vss set <path> <value> [<path> <value> ...]")
            values = {a[i]: parse_text(a[i + 1]) for i in range(0, len(a), 2)}
            r = self.gw.set_vss(values)
            out = [f"clamped {p} = {text(v)}" for p, v in (r.get("clamped") or {}).items()]
            bad = [f"unknown {p}" for p in r.get("unknown") or []]
            bad += [f"rejected {p}: {why}" for p, why in (r.get("rejected") or {}).items()]
            if bad:
                raise Fail("; ".join(bad))
            return out
        if sub == "release":
            self.gw.release(None if a == ["all"] else a)
            return []
        if sub == "targets":
            return [f"{p} = {text(v)}" for p, v in sorted(self.gw.state()["targets"].items())]
        if sub == "actuators":
            st = self.gw.state()
            provide, echo = st["provide"], st["echo"]
            for k, v in zip(a[::2], a[1::2]):
                if k == "provide":
                    provide = on_off(v)
                elif k == "echo":
                    echo = on_off(v)
                else:
                    raise Fail(f"provide or echo, not {k!r}")
            if a:
                self.gw.set_actuators(provide, echo)
            st = self.gw.state()
            return [f"provide {'on' if st['provide'] else 'off'}, echo {'on' if st['echo'] else 'off'}, "
                    f"{st['claimed']} claimed, {len(st['others'])} provided by others"]
        raise Fail(f"vss {sub}? try 'help vss'")

    @staticmethod
    def _leaf_line(l):
        rng = ""
        if l.get("min") is not None or l.get("max") is not None:
            rng = f" [{text(l.get('min')) or ''}..{text(l.get('max')) or ''}]"
        return f"{l['path']} {l['type']} {l['datatype']}{' ' + l['unit'] if l.get('unit') else ''}{rng}"

    # ---- gateway, can ---------------------------------------------------------------
    def c_gateway(self, a):
        if a and a[0] == "feed":
            self.gw.set_feed(on_off(a[1]), int(a[2]) if len(a) > 2 else 0)
        elif a and a[0] != "status":
            raise Fail(f"gateway {a[0]}? try 'help gateway'")
        st = self.gw.state()
        return [f"connected: {'yes' if st['connected'] else 'no'}",
                f"feed: {'on' if st['feed'] else 'off'}, period {st['period_ms']} ms, {st['published']} published",
                f"databroker: {'yes' if st['broker'] else 'no'} {st['broker_version']} {st['broker_error']}".rstrip(),
                f"catalog: {st['vss_leaves']} VSS leaves; publishing {len(st['vss'])}",
                f"actuators: provide {'on' if st['provide'] else 'off'}, echo {'on' if st['echo'] else 'off'}, "
                f"{st['claimed']} claimed",
                f"can: {st['can'] or 'none'} {st['dbc']} ({st['frames']} frames)".rstrip()] + \
               ([f"last error: {st['last_error']}"] if st["last_error"] else [])

    def c_can(self, a):
        if a[0] == "set":
            if len(a) < 3 or len(a) % 2 == 0:
                raise Fail("can set <signal> <value> ...")
            r = self.gw.set_can({a[i]: float(a[i + 1]) for i in range(1, len(a), 2)})
            if r.get("unknown"):
                raise Fail("not in the DBC: " + ", ".join(r["unknown"]))
            return [f"clamped {k} = {v:g}" for k, v in (r.get("clamped") or {}).items()]
        if a[0] == "raw":
            self.gw.raw(int(a[1], 16), bytes.fromhex(a[2] if len(a) > 2 else "").hex())
            return []
        raise Fail(f"can {a[0]}? try 'help can'")

    # ---- dials, vm, screen ----------------------------------------------------------
    def c_dial(self, a):
        d = self.emu.dials.get(a[0])
        if not d:
            raise Fail("dial left or right")
        what = a[1]
        if what == "turn":
            ok = d.turn(int(a[2]))
        elif what == "press":
            ok = d.press()
        elif what == "release":
            ok = d.release()
        elif what in ("click", "hold"):
            ok = d.press()
            time.sleep(int(a[2]) / 1000.0 if what == "hold" else 0.05)
            ok = d.release() and ok
        else:
            raise Fail(f"dial {what}? try 'help dial'")
        self.emu.trace.emit("dial." + d.side, "input", {"console": " ".join(a[1:]), "accepted": ok})
        if not ok:
            raise Fail("not delivered: no reader in the guest (hidraw closed) or the dial is not connected")
        return []

    def c_vm(self, a):
        vm = self.emu.vm
        act = a[0] if a else "status"
        acts = {"start": lambda: vm.start(), "start-fresh": lambda: vm.start(fresh=True), "stop": vm.stop,
                "pause": vm.pause, "resume": vm.resume, "reset": vm.reset, "power": vm.powerdown}
        if act in acts:
            self.emu.trace.emit("control", "vm", {"console": act})
            try:
                acts[act]()
            except Exception as e:
                raise Fail(str(e))
        elif act != "status":
            raise Fail(f"vm {act}? try 'help vm'")
        return [f"state: {vm.state}", f"guest ssh: {'yes' if vm.ssh_ready() else 'no'}"]

    def c_screenshot(self, a):
        from .service import ppm_to_png
        w, h, fmt, img = self.emu.vm.screenshot()
        if fmt == "ppm":
            img = ppm_to_png(img)
        with open(os.path.expanduser(a[0]), "wb") as f:
            f.write(img)
        return [f"{w}x{h} {os.path.abspath(os.path.expanduser(a[0]))}"]


class Console:
    def __init__(self, emu, listen="127.0.0.1:50071"):
        self.cmds = Commands(emu)
        self.token = ensure_token()
        self.emu = emu
        host, port = listen.rsplit(":", 1)
        console = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                console.session(self.rfile, self.wfile, self.client_address)

        class Server(socketserver.ThreadingTCPServer):
            daemon_threads = True
            allow_reuse_address = True
        self.server = Server((host, int(port)), Handler)
        self.address = listen
        threading.Thread(target=self.server.serve_forever, daemon=True, name="console").start()

    def session(self, rfile, wfile, peer):
        def out(*lines):
            wfile.write(("".join(l + "\r\n" for l in lines)).encode())
            wfile.flush()
        authed = not self.token
        if authed:
            out("IVX emulator console: type 'help' for the commands", "OK")
        else:
            out("IVX emulator console: Authentication required",
                "IVX emulator console: type 'auth <auth_token>' to authenticate",
                f"IVX emulator console: you can find your <auth_token> in '{TOKEN_FILE}'", "OK")
        self.emu.trace.emit("console", "open", {"peer": f"{peer[0]}:{peer[1]}"})
        for raw in rfile:
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            try:
                words = shlex.split(line)
            except ValueError as e:
                out(f"KO: {e}")
                continue
            if words[0] in ("quit", "exit"):
                out("OK")
                break
            if words[0] == "auth":
                if len(words) > 1 and secrets.compare_digest(words[1], self.token):
                    authed = True
                    out("OK")
                else:
                    out(f"KO: authentication token does not match {TOKEN_FILE}")
                continue
            if not authed and words[0] != "help":
                out("KO: authenticate first: auth <auth_token>")
                continue
            self.emu.trace.emit("console", "command", {"line": line if words[0] != "auth" else "auth ***"})
            try:
                out(*self.cmds.run(words), "OK")
            except Fail as e:
                out(f"KO: {e}")
            except Exception as e:      # a bug, not the client's fault: say so, keep the session
                out(f"KO: internal error: {type(e).__name__}: {e}")
        self.emu.trace.emit("console", "close", {"peer": f"{peer[0]}:{peer[1]}"})
