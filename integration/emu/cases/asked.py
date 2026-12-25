"""What E15 to E17 share: a plugin that comes from a repository of its own is in the image, its process runs under Theia's
supervisor inside its bound, and what a press on its view makes the car be asked is read AT THE CAR'S SIDE, from the gateway's
stand-in: not from the picture and not from the plugin's word. The evidence says how many requests came; the signals are
the standard catalogue's."""
import json
import time

from cases import base, check, places
from cases.absence import look
from ivxemu import demo
from ivxemu.gateway import FlexGateway

KNOWN = "IVI Core knows this plugin now"
SHUT = "pane.close"
READY = 90              # s: Theia, the plugin's process and Home after the factory step
SAID = "journalctl -b -u theia-supervisor --no-pager -o cat | grep -o 'STAND-IN: the car is .*' | tail -1"


def absent(ctx, plugin):
    """(why the case is BLOCKED or None, [check]). plugin: its name on the device."""
    paths = [f"/usr/lib/theia/tree.d/ivx-{plugin}.json", f"/usr/share/ivx/plugins/{plugin}/plugin.yaml"]
    seen = look(ctx, binaries=[], unit_patterns=[], paths=paths)
    here = len(seen["found"]) == len(paths)
    return (None if here else f"the plugin {plugin} is not in the image (looked for {', '.join(paths)})",
            [check(f"the plugin {plugin} is in the image", here, ", ".join(seen["found"]))])


class Process:
    """The plugin's process as its file in Theia's tree names it."""

    def __init__(self, ctx, plugin):
        self.ctx = ctx
        child = json.loads(self.ssh(f"cat /usr/lib/theia/tree.d/ivx-{plugin}.json"))["children"][0]
        self.path, self.node = child["start_cmd"][0], child["nodes"][0]["name"]
        self.bound = child.get("memory_max_bytes") or 0

    def ssh(self, command):
        return self.ctx.target.ssh(self.ctx.rec, command, timeout=30)[1].strip()

    def pid(self):
        return self.ssh(f"pgrep -f '^{self.path}' | head -1")

    def known(self, seconds=READY):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if self.ssh(f"journalctl -b --no-pager -o cat -u {base.SUPERVISOR} | grep -F '[#{self.node}]' | grep -c '{KNOWN}'") not in ("", "0"):
                return True
            time.sleep(1)
        return False

    def inside(self):
        """[check]: what it has used at most, against the bound that its tree file asks for."""
        kb = self.ssh(f"grep VmHWM /proc/{self.pid()}/status | tr -dc 0-9")
        used = int(kb or 0) * 1024
        return check("its process stayed inside its bound", 0 < used < self.bound, f"{used >> 20} of {self.bound >> 20} MB at most")


class Car:
    """The car's side: the gateway's stand-in, as it was started, only listened to."""

    def __init__(self, ctx):
        self.ctx, self.asked = ctx, []
        self.gw = FlexGateway(ctx.target.vm.cfg.flexgw_port, lambda *event: None, restore=False)
        self.gw.listeners.append(lambda m: self.asked.append(m.get("values") or {}))

    def there(self, seconds=15):
        until = time.monotonic() + seconds
        while not self.gw.connected() and time.monotonic() < until:
            time.sleep(0.1)
        return self.gw.connected()

    def say(self, state, seconds=20):
        """Tells the guest that the car is parked, ready or driving, and waits until the observer has told it on."""
        t, rec = self.ctx.target, self.ctx.rec
        if t.ssh(rec, demo.car_command(state), timeout=20)[0]:
            raise RuntimeError(f"the guest was not told that the car is {state}")
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if t.ssh(rec, SAID, timeout=30)[1].strip().endswith("the car is " + state):
                time.sleep(2)           # and the plugin has heard it
                return True
            time.sleep(1)
        return False

    def after(self, key, seconds=4.0):
        """Presses the place kept under key: {signal: the last value asked for} of what came within seconds."""
        n = len(self.asked)
        self.ctx.target.press(self.ctx.rec, *places.where(places.image_of(self.ctx.target), key))
        time.sleep(seconds)
        return {k: v for values in self.asked[n:] for k, v in values.items()}, len(self.asked) - n

    def close(self, shut=SHUT):
        """Shuts the view and leaves the car's side: the next case of this boot finds Home as it starts."""
        self.after(shut, 2)
        self.gw.close()


def begin(ctx, plugin, keys):
    """(Outcome's status words or None, why, [check], Process)"""
    blocked, checks = absent(ctx, plugin)
    if blocked:
        return "BLOCKED", blocked, checks, None
    missing = [k for k in (*keys, SHUT) if places.where(places.image_of(ctx.target), k) is None]
    if missing:
        return "NOT_RUN", f"no place kept for {', '.join(missing)} (cases/places.json)", checks, None
    blocked, more = base.ensure(ctx)
    checks += more
    if blocked:
        return "BLOCKED", blocked, checks, None
    p = Process(ctx, plugin)
    checks.append(check("its process runs and IVI Core knows it", p.known() and p.pid().isdigit(), p.path))
    return None, "", checks, p
