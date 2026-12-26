"""ivxemu.panel: the emulator's toolbar and extended controls (signals only).

As in the Android Emulator: a narrow toolbar docked beside the guest's display window
(power, volume, voice, the two rotary knobs, screenshot, "..." for more), and an
extended-controls window with a list of pages: Location, Car data, Steering wheel, Motion
sensors (all VSS, published through the FlexRay gateway's stand-in into the Databroker), VSS
(every leaf of the catalog and the HMI's actuator requests, as Android's VHAL properties
page), CAN mapper (the image's DBC route), Rotary (the Godwit dials), VM, Guest and Trace.
Every control is a call to the control service (ivxemu.service) that tests can make too; the
emulator's window (ivxemu.window) has a Location page of its own. Plain controls and plain readback; no rendering of the dials' faces.

    python -m ivxemu.panel [--address 127.0.0.1:50070] [--extended] [--no-dock]
"""
import argparse
import collections
import json
import os
import pathlib
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import grpc
from google.protobuf import empty_pb2
from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPainter, QPixmap, QTextCursor
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QDial,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QPlainTextEdit,
                               QPushButton, QRadioButton, QScrollArea, QSlider, QSpinBox, QStackedWidget, QTableWidget,
                               QTableWidgetItem, QToolButton, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from . import drive
from .service import DEFAULT_LISTEN
from .v1 import emulator_pb2 as pb
from .v1 import emulator_pb2_grpc as pbg
from .vehicle import parse_text, text, to_pb, to_py

SIDES = [("Left", pb.LEFT), ("Right", pb.RIGHT)]


class Bridge(QObject):
    """Results and events from worker threads, delivered on the GUI thread."""
    done = Signal(object, object)        # callback, result
    event = Signal(object)               # pb.Event
    link = Signal(bool, str)             # connected to the service?


class Rpc:
    def __init__(self, address, bridge):
        self.channel = grpc.insecure_channel(address)
        self.stub = pbg.EmulatorStub(self.channel)
        self.bridge = bridge
        self.pool = ThreadPoolExecutor(max_workers=4)

    def call(self, fn, then=None, err=None):
        def run():
            try:
                r = fn(self.stub)
                self.bridge.link.emit(True, "")
            except grpc.RpcError as e:
                why = e.details() or str(e.code())
                if err:            # the service answered: the request failed, not the link
                    self.bridge.done.emit(err, why)
                else:
                    self.bridge.link.emit(False, why)
                return
            if then:
                self.bridge.done.emit(then, r)
        self.pool.submit(run)

    def away(self, fn, then=None, err=None):
        """fn in another thread, its result to then on the GUI's; why it failed to err. Nothing of the service."""
        def run():
            try:
                r = fn()
            except Exception as e:  # noqa: BLE001 - said on the page
                r, to = str(e) or type(e).__name__, err
            else:
                to = then
            if to:
                try:
                    self.bridge.done.emit(to, r)
                except RuntimeError:             # the window is gone
                    pass
        self.pool.submit(run)

    def follow_events(self):
        def run():
            while True:
                try:
                    for ev in self.stub.StreamEvents(pb.StreamRequest(replay=True)):
                        self.bridge.event.emit(ev)
                except grpc.RpcError as e:
                    try:
                        self.bridge.link.emit(False, e.details() or str(e.code()))
                    except RuntimeError:         # the window is gone
                        return
                threading.Event().wait(1.0)
        threading.Thread(target=run, daemon=True).start()


ICONS = pathlib.Path(__file__).resolve().parent / "icons"
INK = "#d5dadd"


def icon(name, ink=INK, off="#6d7880"):
    """One of Google's Material icons (icons/LICENSE)."""
    svg = (ICONS / f"{name}.svg").read_text()
    drawn = QIcon()
    for mode, colour in ((QIcon.Normal, ink), (QIcon.Disabled, off)):
        picture = QPixmap(48, 48)
        picture.fill(Qt.transparent)
        p = QPainter(picture)
        QSvgRenderer(svg.replace("<svg ", f'<svg fill="{colour}" ', 1).encode()).render(p)
        p.end()
        drawn.addPixmap(picture, mode)
    return drawn


def button(text, fn):
    b = QPushButton(text)
    b.clicked.connect(fn)
    return b


class VmPage(QWidget):
    def __init__(self, rpc, snapshots=True):
        super().__init__()
        self.rpc = rpc
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        for text, cmd, fresh in [("Start", pb.VM_START, False), ("Start fresh", pb.VM_START, True),
                                 ("Stop", pb.VM_STOP, False), ("Pause", pb.VM_PAUSE, False),
                                 ("Resume", pb.VM_RESUME, False), ("Reset", pb.VM_RESET, False),
                                 ("Power button", pb.VM_POWERDOWN, False)]:
            row.addWidget(button(text, lambda _=False, c=cmd, f=fresh: self.vm(c, f)))
        lay.addLayout(row)
        shots = QWidget()
        snap = QHBoxLayout(shots)
        snap.setContentsMargins(0, 0, 0, 0)
        self.snap = QLineEdit("base")
        snap.addWidget(QLabel("Snapshot"))
        snap.addWidget(self.snap)
        snap.addWidget(button("Save", lambda: self.snapshot(True)))
        snap.addWidget(button("Load", lambda: self.snapshot(False)))
        lay.addWidget(shots)
        shots.setVisible(snapshots)
        form = QFormLayout()
        self.f = {k: QLabel("-") for k in ("state", "pid", "guest ssh", "image", "overlay", "error")}
        for k, w in self.f.items():
            w.setTextInteractionFlags(Qt.TextSelectableByMouse)
            form.addRow(k, w)
        lay.addLayout(form)
        lay.addStretch(1)

    def snapshot(self, save):
        req = pb.SnapshotRequest(name=self.snap.text())
        self.rpc.call(lambda s: (s.SaveSnapshot if save else s.LoadSnapshot)(req), self.show)

    def vm(self, cmd, fresh):
        self.rpc.call(lambda s: s.SetVm(pb.VmRequest(command=cmd, fresh=fresh)), self.show)

    def show(self, st):
        self.f["state"].setText(pb.VmState.Name(st.state))
        self.f["pid"].setText(str(st.pid or "-"))
        self.f["guest ssh"].setText("yes" if st.guest_ssh else "no")
        self.f["image"].setText(st.image)
        self.f["overlay"].setText(st.overlay)
        self.f["error"].setText(st.error or "-")


class Knob(QWidget):
    """A rotary encoder: drag or wheel the dial, one notch a detent (sent batched), and its push button."""

    NOTCHES = 24

    def __init__(self, turn, click, size=110, press_text="push"):
        super().__init__()
        self.turn = turn
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.dial = QDial()
        self.dial.setRange(0, self.NOTCHES - 1)
        self.dial.setWrapping(True)
        self.dial.setNotchesVisible(True)
        self.dial.setFixedSize(size, size)
        self.dial.setToolTip("turn: drag or mouse wheel, one notch = one detent")
        self.last = 0
        self.pending = 0
        self.dial.valueChanged.connect(self._moved)
        self.flush = QTimer(self)
        self.flush.setSingleShot(True)
        self.flush.timeout.connect(self._flush)
        lay.addWidget(self.dial, alignment=Qt.AlignHCenter)
        lay.addWidget(button(press_text, click))

    def _moved(self, v):
        d = (v - self.last) % self.NOTCHES
        if d > self.NOTCHES // 2:
            d -= self.NOTCHES
        self.last = v
        self.pending += d
        self.flush.start(60)

    def _flush(self):
        n, self.pending = self.pending, 0
        if n:
            self.turn(n)


class DialBox(QGroupBox):
    def __init__(self, rpc, title, side):
        super().__init__(f"Dial {title}")
        self.rpc, self.side = rpc, side
        lay = QVBoxLayout(self)

        conn = QHBoxLayout()
        self.plugged = QCheckBox("plugged")
        self.plugged.setChecked(True)
        self.plugged.clicked.connect(lambda on: rpc.call(
            lambda s: s.SetDialPlugged(pb.DialPlug(side=side, plugged=on)), self.show))
        conn.addWidget(self.plugged)
        self.conn = QLabel("-")
        conn.addWidget(self.conn)
        conn.addStretch(1)
        lay.addLayout(conn)

        self.knob = Knob(lambda n: self.send(turn=n), lambda: self.send(click=True))
        lay.addWidget(self.knob, alignment=Qt.AlignHCenter)

        grid = QGridLayout()
        grid.addWidget(button("◀ 1", lambda: self.send(turn=-1)), 0, 0)
        grid.addWidget(button("1 ▶", lambda: self.send(turn=1)), 0, 1)
        self.detents = QSpinBox()
        self.detents.setRange(-127 * 8, 127 * 8)
        self.detents.setValue(5)
        grid.addWidget(self.detents, 0, 2)
        grid.addWidget(button("Turn", lambda: self.send(turn=self.detents.value())), 0, 3)
        grid.addWidget(button("Press", lambda: self.send(press=True)), 1, 0)
        grid.addWidget(button("Release", lambda: self.send(release=True)), 1, 1)
        grid.addWidget(button("Click", lambda: self.send(click=True)), 1, 2)
        self.hold = QSpinBox()
        self.hold.setRange(50, 10000)
        self.hold.setValue(1000)
        self.hold.setSuffix(" ms")
        grid.addWidget(self.hold, 2, 2)
        grid.addWidget(button("Hold", lambda: self.send(hold_ms=self.hold.value())), 2, 3)
        lay.addLayout(grid)

        form = QFormLayout()
        self.f = {}
        for k in ("standby", "ring", "label", "value", "unit", "sub", "icon", "face", "haptics", "icons", "last input"):
            w = QLabel("-")
            w.setTextInteractionFlags(Qt.TextSelectableByMouse)
            w.setWordWrap(True)
            self.f[k] = w
            form.addRow(k, w)
        lay.addLayout(form)
        lay.addStretch(1)

    def send(self, **kw):
        self.rpc.call(lambda s: s.SendDialInput(pb.DialInput(side=self.side, **kw)),
                      lambda st, kw=kw: self.show(st, kw))

    def refresh(self):
        self.rpc.call(lambda s: s.GetDial(pb.DialRef(side=self.side)), self.show)

    def show(self, st, sent=None):
        self.plugged.setChecked(st.plugged)
        self.conn.setText("connected" if st.connected else ("waiting for QEMU" if st.plugged else "unplugged"))
        self.f["standby"].setText("yes" if st.standby else "no")
        self.f["ring"].setText("  ".join(f"#{c.r:02x}{c.g:02x}{c.b:02x}" for c in st.ring))
        for k in ("label", "value", "unit", "sub", "icon"):
            self.f[k].setText(getattr(st, k) or "-")
        self.f["face"].setText(st.face_json or "-")
        self.f["haptics"].setText(str(st.haptics))
        self.f["icons"].setText(", ".join(st.icons) or "-")
        if sent is not None:
            self.f["last input"].setText(f"{json.dumps(sent)} → {'delivered' if st.accepted else 'not delivered: no reader in the guest (hidraw closed) or not connected'}")


class DialsPage(QWidget):
    """Android's car rotary page, for the IVX's two Godwit dials (USB HID, the guest's own driver)."""

    def __init__(self, rpc):
        super().__init__()
        lay = QHBoxLayout(self)
        self.boxes = {side: DialBox(rpc, title, side) for title, side in SIDES}
        for b in self.boxes.values():
            lay.addWidget(b)


class GuestPage(QWidget):
    def __init__(self, rpc):
        super().__init__()
        self.rpc = rpc
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        self.cmd = QLineEdit("lsusb; ls /dev/hidraw*")
        self.cmd.returnPressed.connect(self.run)
        row.addWidget(QLabel("root@guest$"))
        row.addWidget(self.cmd)
        row.addWidget(button("Run", self.run))
        lay.addLayout(row)
        self.out = QPlainTextEdit()
        self.out.setReadOnly(True)
        lay.addWidget(self.out)

    def run(self):
        c = self.cmd.text()
        self.out.appendPlainText(f"$ {c}")
        self.rpc.call(lambda s: s.Exec(pb.ExecRequest(command=c, timeout_ms=30000)), self.show)

    def show(self, r):
        text = r.stdout + (r.stderr and f"[stderr]\n{r.stderr}")
        self.out.appendPlainText(text.rstrip() + f"\n[exit {r.exit_code}]")


class TracePage(QWidget):
    def __init__(self, rpc):
        super().__init__()
        self.rpc = rpc
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("show only sources containing… (e.g. dial, vm, serial)")
        self.hide_serial = QCheckBox("hide serial")
        self.all = collections.deque(maxlen=20000)
        self.filter.textChanged.connect(self.again)
        self.hide_serial.toggled.connect(self.again)
        self.rec = QCheckBox("record")
        self.rec.clicked.connect(lambda on: rpc.call(lambda s: s.SetRecording(pb.RecordingRequest(on=on)), self.recorded))
        self.rec_path = QLabel("")
        row.addWidget(self.filter)
        row.addWidget(self.hide_serial)
        row.addWidget(self.rec)
        row.addWidget(self.rec_path)
        lay.addLayout(row)
        self.out = QPlainTextEdit()
        self.out.setReadOnly(True)
        self.out.setMaximumBlockCount(20000)
        self.out.setLineWrapMode(QPlainTextEdit.NoWrap)
        lay.addWidget(self.out)
        lay.addWidget(button("Clear", self.clear))

    def clear(self):
        self.all.clear()
        self.out.clear()

    def recorded(self, st):
        self.rec.setChecked(st.recording)
        self.rec_path.setText(st.recording_path if st.recording else "")

    def add(self, ev):
        self.all.append((ev.source, f"{ev.t_ms / 1000:9.3f}  {ev.source:<10} {ev.kind:<12} {ev.detail_json}"))
        if self.wanted(ev.source):
            self.out.appendPlainText(self.all[-1][1])

    def wanted(self, source):
        return self.filter.text().strip() in source and not (self.hide_serial.isChecked() and source == "serial")

    def again(self):
        """What came already, by the filter that is set now."""
        self.out.setPlainText("\n".join(line for source, line in self.all if self.wanted(source)))
        self.out.moveCursor(QTextCursor.End)
        self.out.horizontalScrollBar().setValue(0)


# ---- the vehicle (Android: Car data, VHAL properties, Location, Virtual sensors) ---------
#
# Every control is a VSS path: the gateway stand-in publishes it into the Databroker, the
# seam every platform shares (only the signal mapper below it changes).

GEARS = [("P", 126), ("R", -1), ("N", 0), ("D", 127)] + [(str(n), n) for n in range(1, 7)]
SWITCHES = "Vehicle.Cabin.SteeringWheel.Switches."


class VehicleLink(QObject):
    """Sends VSS values to the gateway stand-in (batched per 80 ms); tells pages the catalog and the state."""
    catalog = Signal(object)          # {path: VssLeaf}
    state = Signal(object)            # pb.GatewayState
    failed = Signal(str)

    def __init__(self, rpc):
        super().__init__()
        self.rpc = rpc
        self.leaves = {}
        self.sha = ""
        self.views = {}               # path -> [fn(value)]: controls showing what the stand-in publishes
        self.pending = {}
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._flush)

    def load_catalog(self):
        self.rpc.call(lambda s: s.GetVssCatalog(empty_pb2.Empty()), self._got_catalog, self.failed.emit)

    def _got_catalog(self, cat):
        self.leaves = {l.path: l for l in cat.leaves}
        self.sha = cat.sha256
        self.catalog.emit(self.leaves)

    def set(self, values, now=False):
        self.pending.update(values)
        if now:
            self._flush()
        elif not self.timer.isActive():
            self.timer.start(80)

    def _flush(self):
        vals, self.pending = self.pending, {}
        if vals:
            req = pb.VssUpdate(values={k: to_pb(v) for k, v in vals.items()})
            self.rpc.call(lambda s: s.SetVss(req), self._done, self.failed.emit)

    def release(self, paths=None):
        self.rpc.call(lambda s: s.ReleaseVss(pb.VssPaths(paths=paths or [], all=not paths)),
                      self.state.emit, self.failed.emit)

    def show_bus(self, values):
        for path, v in values.items():
            if path in self.pending:
                continue
            for fn in self.views.get(path, []):
                fn(to_py(v))

    def _done(self, r):
        msgs = [f"unknown: {p}" for p in r.unknown] + [f"rejected {p}: {why}" for p, why in r.rejected.items()]
        msgs += [f"limited {p} = {text(to_py(v))}" for p, v in r.clamped.items()]
        self.failed.emit("; ".join(msgs))
        self.state.emit(r.state)

    def press(self, path, ms=150):
        path = path if "." in path else SWITCHES + path
        self.set({path: True}, now=True)
        QTimer.singleShot(ms, lambda: self.set({path: False}, now=True))

    def feed(self, on, period_ms=0):
        self.rpc.call(lambda s: s.SetGateway(pb.GatewayRequest(feed=on, period_ms=period_ms)),
                      self.state.emit, self.failed.emit)

    def actuators(self, provide, echo):
        self.rpc.call(lambda s: s.SetActuators(pb.ActuatorRequest(provide=provide, echo=echo)),
                      self.state.emit, self.failed.emit)


def leaf_text(l):
    rng = ""
    if l.HasField("min") or l.HasField("max"):
        rng = f", {l.min if l.HasField('min') else ''}…{l.max if l.HasField('max') else ''}"
    return f"{l.path} ({l.type}, {l.datatype}{', ' + l.unit if l.unit else ''}{rng})"


def tag(widget, veh, path, show=None):
    """Mark a control with its VSS path; disabled when this platform's catalog has no such leaf.
    show(value) puts the published value into the control (a checkbox by default)."""
    widget.setProperty("vss", path)
    if show is None and isinstance(widget, QCheckBox):
        show = lambda v, w=widget: w.setChecked(bool(v))
    if show:
        veh.views.setdefault(path, []).append(show)

    def apply(leaves, w=widget, p=path):
        l = leaves.get(p)
        w.setEnabled(l is not None)
        w.setToolTip((leaf_text(l) + (f"\n{l.description}" if l.description else "")) if l
                     else f"{p}: not in this platform's VSS catalog")
    veh.catalog.connect(apply)
    return widget


class SignalSlider(QWidget):
    """A slider and a spin box for one numeric VSS leaf."""

    def __init__(self, veh, path, lo, hi, step=1.0, decimals=0, unit="", integer=None):
        super().__init__()
        self.veh, self.path, self.k = veh, path, 1 / step
        self.integer = decimals == 0 if integer is None else integer
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(int(lo * self.k), int(hi * self.k))
        self.spin = QDoubleSpinBox()
        self.spin.setRange(lo, hi)
        self.spin.setDecimals(decimals)
        self.spin.setSingleStep(step)
        self.spin.setSuffix(f" {unit}" if unit else "")
        self.spin.setKeyboardTracking(False)
        self.slider.valueChanged.connect(lambda v: self.spin.setValue(v / self.k))
        self.spin.valueChanged.connect(self._changed)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.spin)
        tag(self, veh, path, self.show)

    def show(self, v):
        if v is None or self.slider.isSliderDown() or self.spin.hasFocus():
            return
        for w in (self.spin, self.slider):
            w.blockSignals(True)
        self.spin.setValue(float(v))
        self.slider.setValue(int(round(float(v) * self.k)))
        for w in (self.spin, self.slider):
            w.blockSignals(False)

    def _changed(self, v):
        self.slider.blockSignals(True)
        self.slider.setValue(int(round(v * self.k)))
        self.slider.blockSignals(False)
        self.veh.set({self.path: int(round(v)) if self.integer else float(v)})


class Choice(QComboBox):
    """A string VSS leaf with allowed values."""

    def __init__(self, veh, path, values):
        super().__init__()
        self.veh, self.path = veh, path
        self.addItems(values)
        self.setCurrentIndex(-1)
        self.activated.connect(lambda i: veh.set({path: self.itemText(i)}, now=True))
        tag(self, veh, path, lambda v: v is not None and self.setCurrentText(str(v)))
        veh.catalog.connect(self._allowed)

    def _allowed(self, leaves):
        l = leaves.get(self.path)
        if l and l.allowed:
            cur = self.currentText()
            self.clear()
            self.addItems([str(to_py(a)) for a in l.allowed])
            self.setCurrentText(cur) if cur else self.setCurrentIndex(-1)


def checks(veh, items, cols=3):
    w = QWidget()
    h = QGridLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    for i, (label, path) in enumerate(items):
        c = tag(QCheckBox(label), veh, path)
        c.clicked.connect(lambda on, p=path: veh.set({p: bool(on)}, now=True))
        h.addWidget(c, i // cols, i % cols)
    return w


class CarDataPage(QWidget):
    def __init__(self, veh):
        super().__init__()
        self.veh = veh
        outer = QVBoxLayout(self)

        gw = QGroupBox("Gateway (the FlexRay gateway's stand-in in the guest → KUKSA Databroker)")
        g = QHBoxLayout(gw)
        self.feed = QCheckBox("feeding")
        self.feed.setChecked(True)
        self.feed.setToolTip("off: the gateway publishes nothing (gateway loss); on: resumes")
        self.period = QSpinBox()
        self.period.setRange(10, 5000)
        self.period.setValue(100)
        self.period.setSuffix(" ms cycle")
        self.period.setToolTip("what was set is published again every cycle, as a gateway repeats its frames")
        self.feed.clicked.connect(lambda on: veh.feed(on, self.period.value()))
        self.period.editingFinished.connect(lambda: veh.feed(self.feed.isChecked(), self.period.value()))
        self.gw = QLabel("-")
        self.gw.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.gw.setWordWrap(True)
        g.addWidget(self.feed)
        g.addWidget(self.period)
        g.addWidget(button("Release all", lambda: veh.release()))
        g.addWidget(self.gw, 1)
        outer.addWidget(gw)

        cols = QHBoxLayout()
        outer.addLayout(cols)

        drive = QGroupBox("Driving")
        f = QFormLayout(drive)
        f.addRow("Power", Choice(veh, "Vehicle.LowVoltageSystemState", ["LOCK", "OFF", "ACC", "ON", "START"]))
        gears = QHBoxLayout()
        self.gears = QButtonGroup(self)
        for text_, val in GEARS:
            b = QRadioButton(text_)
            self.gears.addButton(b, val + 1)        # ids must be >= -1; R is -1
            gears.addWidget(b)
        self.gears.idClicked.connect(lambda i: veh.set({"Vehicle.Powertrain.Transmission.SelectedGear": i - 1}, now=True))
        gbox = QWidget()
        gbox.setLayout(gears)

        def show_gear(v):
            b = self.gears.button(int(v) + 1) if v is not None else None
            if b:
                b.setChecked(True)
        f.addRow("Gear", tag(gbox, veh, "Vehicle.Powertrain.Transmission.SelectedGear", show_gear))
        f.addRow("Speed", SignalSlider(veh, "Vehicle.Speed", 0, 250, 0.5, 1, "km/h"))
        f.addRow("Engine", SignalSlider(veh, "Vehicle.Powertrain.CombustionEngine.Speed", 0, 8000, 50, 0, "rpm"))
        f.addRow("Accelerator", SignalSlider(veh, "Vehicle.Chassis.Accelerator.PedalPosition", 0, 100, 1, 0, "%"))
        f.addRow("Brake pedal", SignalSlider(veh, "Vehicle.Chassis.Brake.PedalPosition", 0, 100, 1, 0, "%"))
        f.addRow("Steering", SignalSlider(veh, "Vehicle.Chassis.SteeringWheel.Angle", -540, 540, 1, 0, "°"))
        f.addRow("Indicators", checks(veh, [("◀ left", "Vehicle.Body.Lights.DirectionIndicator.Left.IsSignaling"),
                                            ("hazard", "Vehicle.Body.Lights.Hazard.IsSignaling"),
                                            ("right ▶", "Vehicle.Body.Lights.DirectionIndicator.Right.IsSignaling")]))
        f.addRow("Lights", checks(veh, [("low beam", "Vehicle.Body.Lights.Beam.Low.IsOn"),
                                        ("high beam", "Vehicle.Body.Lights.Beam.High.IsOn"),
                                        ("front fog", "Vehicle.Body.Lights.Fog.Front.IsOn")]))
        f.addRow("", checks(veh, [("parking brake", "Vehicle.Chassis.ParkingBrake.IsEngaged"),
                                  ("moving", "Vehicle.IsMoving")]))
        f.addRow("Odometer", SignalSlider(veh, "Vehicle.TraveledDistance", 0, 999999, 1, 0, "m"))
        cols.addWidget(drive, 3)

        body = QGroupBox("Body, energy, cabin, telltales")
        b = QFormLayout(body)
        b.addRow("Doors open", checks(veh, [("front L", "Vehicle.Cabin.Door.Row1.DriverSide.IsOpen"),
                                            ("front R", "Vehicle.Cabin.Door.Row1.PassengerSide.IsOpen"),
                                            ("rear L", "Vehicle.Cabin.Door.Row2.DriverSide.IsOpen"),
                                            ("rear R", "Vehicle.Cabin.Door.Row2.PassengerSide.IsOpen")], cols=2))
        b.addRow("Belted", checks(veh, [("driver", "Vehicle.Cabin.Seat.Row1.DriverSide.IsBelted"),
                                        ("passenger", "Vehicle.Cabin.Seat.Row1.PassengerSide.IsBelted")]))
        b.addRow("Fuel", SignalSlider(veh, "Vehicle.Powertrain.FuelSystem.RelativeLevel", 0, 100, 1, 0, "%"))
        b.addRow("", checks(veh, [("fuel low", "Vehicle.Powertrain.FuelSystem.IsFuelLevelLow")]))
        b.addRow("Battery", SignalSlider(veh, "Vehicle.Powertrain.TractionBattery.StateOfCharge.Displayed",
                                         0, 100, 0.5, 1, "%"))
        b.addRow("Range", SignalSlider(veh, "Vehicle.Powertrain.Range", 0, 1000000, 1000, 0, "m"))
        b.addRow("Outside", SignalSlider(veh, "Vehicle.Exterior.AirTemperature", -40, 60, 0.5, 1, "°C"))
        b.addRow("Cabin", SignalSlider(veh, "Vehicle.Cabin.HVAC.AmbientAirTemperature", -40, 60, 0.5, 1, "°C"))
        b.addRow("Coolant", SignalSlider(veh, "Vehicle.Powertrain.CombustionEngine.EngineCoolant.Temperature",
                                         -40, 150, 1, 0, "°C", integer=False))
        b.addRow("Telltales", checks(veh, [("ABS", "Vehicle.ADAS.ABS.IsError"), ("ESC", "Vehicle.ADAS.ESC.IsError"),
                                           ("ESC active", "Vehicle.ADAS.ESC.IsEngaged"), ("TCS", "Vehicle.ADAS.TCS.IsError"),
                                           ("EBD", "Vehicle.ADAS.EBD.IsError"),
                                           ("lane dep.", "Vehicle.ADAS.LaneDepartureDetection.IsError")]))
        cols.addWidget(body, 2)

        self.msg = QLabel("")
        self.msg.setWordWrap(True)
        outer.addWidget(self.msg)
        outer.addWidget(QLabel("Hover a control for its VSS path. Every leaf of the catalog is on the VSS page; "
                               "actuator requests from the HMI are there too."))
        outer.addStretch(1)
        veh.state.connect(self.show_state)
        veh.failed.connect(self.msg.setText)

    def show_state(self, st):
        self.veh.show_bus(st.vss)
        self.feed.setChecked(st.feed)
        if st.period_ms and not self.period.hasFocus():
            self.period.setValue(st.period_ms)
        db = (f"Databroker {st.broker_version}" if st.broker else f"Databroker NOT reached {st.broker_error}")
        self.gw.setText(("connected" if st.connected else "NOT connected") + f" · {db} · {st.vss_leaves} leaves"
                        f" · publishing {len(st.vss)} · {st.published} published"
                        + (f" · {st.error}" if st.error else "") + (f" · last refused: {st.last_error}" if st.last_error else ""))


class SteeringWheelPage(QWidget):
    """The steering-wheel switches of the catalog: on while the button is held."""

    def __init__(self, veh):
        super().__init__()
        self.veh = veh
        self.lay = QGridLayout(self)
        self.lay.addWidget(QLabel("waiting for the VSS catalog…"), 0, 0)
        veh.catalog.connect(self.build)

    def build(self, leaves):
        while self.lay.count():
            w = self.lay.takeAt(0).widget()
            if w:
                w.deleteLater()
        paths = sorted(p for p, l in leaves.items() if p.startswith(SWITCHES) and l.datatype == "boolean")
        for i, p in enumerate(paths):
            b = tag(QPushButton(p[len(SWITCHES):]), self.veh, p)
            b.pressed.connect(lambda p=p: self.veh.set({p: True}, now=True))
            b.released.connect(lambda p=p: self.veh.set({p: False}, now=True))
            self.lay.addWidget(b, i // 4, i % 4)
        n = len(paths) // 4 + 1
        self.lay.addWidget(QLabel(f"{SWITCHES}*: a switch is on while its button is held."
                                  if paths else "this platform's catalog has no steering-wheel switches"), n, 0, 1, 4)
        self.lay.setRowStretch(n + 1, 1)


def quiet(w, v):
    """Set a spin box without sending its value."""
    if v is None:
        return
    w.blockSignals(True)
    w.setValue(v)
    w.blockSignals(False)


LAT, LON, HEADING = drive.LAT, drive.LON, drive.HEADING


class LocationPage(QWidget):
    """A point, or a GPX/KML route played back: where the service is another process (python -m ivxemu.panel). The emulator's window
    has ivxemu/location.py instead."""

    def __init__(self, veh):
        super().__init__()
        self.veh = veh
        lay = QVBoxLayout(self)
        pt = QGroupBox("Location (GNSS)")
        f = QHBoxLayout(pt)
        self.lat, self.lon, self.head = QDoubleSpinBox(), QDoubleSpinBox(), QDoubleSpinBox()
        for w, lo, hi in ((self.lat, -90, 90), (self.lon, -180, 180), (self.head, 0, 360)):
            w.setRange(lo, hi)
            w.setDecimals(6 if w is not self.head else 1)
        self.lat.setValue(48.137154)
        self.lon.setValue(11.576124)
        for label, w, path in (("lat", self.lat, LAT), ("lon", self.lon, LON), ("heading", self.head, HEADING)):
            f.addWidget(QLabel(label))
            f.addWidget(tag(w, veh, path, lambda v, w=w: w.hasFocus() or quiet(w, v)))
        f.addWidget(button("Send", lambda: veh.set({LAT: self.lat.value(), LON: self.lon.value(),
                                                    HEADING: self.head.value(),
                                                    "Vehicle.CurrentLocation.GNSSReceiver.FixType": "THREE_D"}, now=True)))
        lay.addWidget(pt)

        route = QGroupBox("Route playback")
        r = QGridLayout(route)
        self.file = QLabel("no route loaded")
        r.addWidget(button("Load GPX/KML…", self.load), 0, 0)
        r.addWidget(self.file, 0, 1, 1, 3)
        self.speed = QDoubleSpinBox()
        self.speed.setRange(1, 250)
        self.speed.setValue(50)
        self.speed.setSuffix(" km/h (no times in the file)")
        self.mult = QSpinBox()
        self.mult.setRange(1, 100)
        self.mult.setSuffix("× speed")
        self.with_speed = QCheckBox("also send the vehicle speed")
        self.with_speed.setChecked(True)
        r.addWidget(self.speed, 1, 0)
        r.addWidget(self.mult, 1, 1)
        r.addWidget(self.with_speed, 1, 2)
        r.addWidget(button("Play", self.play), 2, 0)
        r.addWidget(button("Stop", self.stop), 2, 1)
        self.pos = QLabel("-")
        r.addWidget(self.pos, 2, 2, 1, 2)
        lay.addWidget(route)
        lay.addStretch(1)
        self.points, self.timer = [], QTimer(self)
        self.timer.timeout.connect(self.tick)

    def load(self):
        path, _ = QFileDialog.getOpenFileName(self, "Route", os.path.expanduser("~"), "Routes (*.gpx *.kml)")
        if not path:
            return
        try:
            self.points = drive.read_points(path)
        except drive.Refused as e:
            self.file.setText(f"cannot read {e}")
            return
        self.file.setText(f"{os.path.basename(path)}: {len(self.points)} points")

    def play(self):
        if len(self.points) < 2:
            self.file.setText("load a route with at least two points first")
            return
        try:
            self.line, self.t0 = drive.panels_line(self.points, self.speed.value()), time.monotonic()
        except drive.Refused as e:
            self.file.setText(str(e))
            return
        self.timer.start(200)

    def stop(self):
        self.timer.stop()
        if self.with_speed.isChecked():
            self.veh.set({"Vehicle.Speed": 0.0, "Vehicle.IsMoving": False}, now=True)

    def tick(self):
        t = (time.monotonic() - self.t0) * self.mult.value()
        line, pts = self.line, self.points
        if t >= line.t[-1]:
            self.veh.set({LAT: pts[-1].lat, LON: pts[-1].lon})
            self.stop()
            self.pos.setText("route finished")
            return
        v = drive.panels_values(line, t)
        if not self.with_speed.isChecked():
            v = {p: v[p] for p in (LAT, LON, HEADING)}
        lat, lon = v[LAT], v[LON]
        self.veh.set(v)
        self.lat.setValue(lat)
        self.lon.setValue(lon)
        self.pos.setText(f"{line.metres(t):.0f}/{line.m[-1]:.0f} m · {t:.0f}/{line.t[-1]:.0f} s")


class MotionPage(QWidget):
    """Android's Virtual sensors: the IMU."""

    def __init__(self, veh):
        super().__init__()
        lay = QVBoxLayout(self)
        imu = QGroupBox("Motion sensors (IMU)")
        g = QGridLayout(imu)
        for i, (path, unit) in enumerate([("Vehicle.Acceleration.Longitudinal", "m/s²"),
                                          ("Vehicle.Acceleration.Lateral", "m/s²"),
                                          ("Vehicle.Acceleration.Vertical", "m/s²"),
                                          ("Vehicle.AngularVelocity.Roll", "°/s"),
                                          ("Vehicle.AngularVelocity.Pitch", "°/s"),
                                          ("Vehicle.AngularVelocity.Yaw", "°/s")]):
            w = QDoubleSpinBox()
            w.setRange(-1000, 1000)
            w.setDecimals(2)
            w.setSuffix(" " + unit)
            w.setKeyboardTracking(False)
            w.valueChanged.connect(lambda v, p=path: veh.set({p: float(v)}))
            g.addWidget(QLabel(path.split(".", 1)[1]), i % 3, (i // 3) * 2)
            g.addWidget(tag(w, veh, path, lambda v, w=w: w.hasFocus() or quiet(w, v)), i % 3, (i // 3) * 2 + 1)
        lay.addWidget(imu)
        lay.addStretch(1)


class ValueEditor(QWidget):
    """An input for one VSS leaf, by its datatype: a checkbox, a list of the allowed values,
    a number in the leaf's range, or text (arrays as JSON)."""

    def __init__(self):
        super().__init__()
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.w, self.leaf = None, None

    def set_leaf(self, leaf, current=None):
        if self.w:
            self.w.deleteLater()
        self.leaf = leaf
        dt = leaf.datatype
        if leaf.allowed and not dt.endswith("[]"):
            w = QComboBox()
            w.addItems([text(to_py(a)) for a in leaf.allowed])
            if current is not None:
                w.setCurrentText(text(current))
        elif dt == "boolean":
            w = QCheckBox("true")
            w.setChecked(bool(current))
        elif dt in ("float", "double") or dt.startswith(("int", "uint")):
            w = QDoubleSpinBox()
            ints = not dt.startswith(("float", "double"))
            lim = {"int8": 2**7, "int16": 2**15, "uint8": 2**8, "uint16": 2**16}.get(dt, 1e12)
            lo = leaf.min if leaf.HasField("min") else (0 if dt.startswith("uint") else -lim)
            hi = leaf.max if leaf.HasField("max") else lim - (1 if ints else 0)
            w.setRange(lo, hi)
            w.setDecimals(0 if ints else 3)
            if leaf.unit:
                w.setSuffix(" " + leaf.unit)
            if current is not None:
                w.setValue(float(current))
        else:
            w = QLineEdit(text(current) if current is not None else "")
            w.setPlaceholderText('JSON array, e.g. ["A", "B"]' if dt.endswith("[]") else "text")
        self.w = w
        self.lay.addWidget(w, 1)

    def value(self):
        w, dt = self.w, self.leaf.datatype
        if isinstance(w, QComboBox):
            return parse_text(w.currentText()) if dt != "string" else w.currentText()
        if isinstance(w, QCheckBox):
            return w.isChecked()
        if isinstance(w, QDoubleSpinBox):
            return w.value() if dt in ("float", "double") else int(round(w.value()))
        return parse_text(w.text()) if dt.endswith("[]") else w.text()


class VssPage(QWidget):
    """Android's VHAL properties page: every VSS leaf the Databroker serves, its value, the HMI's
    requests; set any of them through the gateway stand-in."""

    COLS = ["VSS path", "type", "datatype", "unit", "value", "HMI request", "updated"]

    def __init__(self, rpc, veh):
        super().__init__()
        self.rpc, self.veh = rpc, veh
        self.items = {}
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("filter paths… (e.g. HVAC, Door, Speed)")
        self.filter.textChanged.connect(self.apply_filter)
        self.kind = QComboBox()
        self.kind.addItems(["all", "sensor", "actuator", "attribute", "published by the emulator", "requested by the HMI"])
        self.kind.currentIndexChanged.connect(self.apply_filter)
        self.auto = QCheckBox("live")
        self.auto.setChecked(True)
        self.auto.setToolTip("read the visible rows from the Databroker twice a second")
        self.status = QLabel("")
        row.addWidget(self.filter, 2)
        row.addWidget(self.kind)
        row.addWidget(self.auto)
        row.addWidget(button("Reload catalog", veh.load_catalog))
        lay.addLayout(row)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(len(self.COLS))
        self.tree.setHeaderLabels(self.COLS)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.setUniformRowHeights(True)
        self.tree.currentItemChanged.connect(self.select)
        lay.addWidget(self.tree, 1)

        ed = QGroupBox("Set")
        e = QGridLayout(ed)
        self.sel = QLabel("select a leaf")
        self.sel.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.sel.setWordWrap(True)
        self.editor = ValueEditor()
        e.addWidget(self.sel, 0, 0, 1, 4)
        e.addWidget(self.editor, 1, 0, 1, 2)
        e.addWidget(button("Publish", self.publish), 1, 2)
        e.addWidget(button("Release", self.release), 1, 3)
        lay.addWidget(ed)

        act = QGroupBox("Actuators: the emulator as the vehicle")
        a = QHBoxLayout(act)
        self.provide = QCheckBox("provide the actuators no other provider claims")
        self.provide.setToolTip("the HMI's requests for them come to the emulator (KUKSA v2 provider)")
        self.echo = QCheckBox("echo: the vehicle follows every request")
        self.provide.clicked.connect(lambda: veh.actuators(self.provide.isChecked(), self.echo.isChecked()))
        self.echo.clicked.connect(lambda: veh.actuators(self.provide.isChecked(), self.echo.isChecked()))
        self.act = QLabel("-")
        self.act.setWordWrap(True)
        a.addWidget(self.provide)
        a.addWidget(self.echo)
        a.addWidget(self.act, 1)
        lay.addWidget(act)
        lay.addWidget(self.status)

        self.published, self.targets = {}, {}
        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: self.isVisible() and self.auto.isChecked() and self.refresh())
        self.timer.start(500)
        self.busy = False
        veh.catalog.connect(self.build)
        veh.state.connect(self.show_state)

    def build(self, leaves):
        self.tree.clear()
        self.items = {}
        branches = {}

        def branch(path):
            if path in branches:
                return branches[path]
            parent, _, name = path.rpartition(".")
            it = QTreeWidgetItem([name or path])
            (branch(parent).addChild(it) if parent else self.tree.addTopLevelItem(it))
            branches[path] = it
            return it
        for p in sorted(leaves):
            l = leaves[p]
            parent, _, name = p.rpartition(".")
            it = QTreeWidgetItem([name, l.type, l.datatype, l.unit, "", "", ""])
            it.setData(0, Qt.UserRole, p)
            it.setToolTip(0, leaf_text(l) + (f"\n{l.description}" if l.description else ""))
            branch(parent).addChild(it)
            self.items[p] = it
        for p, it in branches.items():
            it.setFirstColumnSpanned(True)
        if "Vehicle" in branches:
            branches["Vehicle"].setExpanded(True)
        self.status.setText(f"{len(leaves)} leaves (catalog {self.veh.sha[:12]})")
        self.apply_filter()

    def apply_filter(self):
        f = self.filter.text().strip().lower()
        kind = self.kind.currentText()
        shown = 0
        for p, it in self.items.items():
            l = self.veh.leaves[p]
            ok = f in p.lower()
            if kind in ("sensor", "actuator", "attribute"):
                ok = ok and l.type == kind
            elif kind.startswith("published"):
                ok = ok and p in self.published
            elif kind.startswith("requested"):
                ok = ok and p in self.targets
            it.setHidden(not ok)
            shown += ok
        # hide branches with nothing visible below; expand them while filtering
        def walk(it):
            if it.childCount() == 0:
                return not it.isHidden()
            vis = False
            for i in range(it.childCount()):
                vis |= walk(it.child(i))
            it.setHidden(not vis)
            if f or kind != "all":
                it.setExpanded(vis)
            return vis
        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i))
        if f or kind != "all":
            self.status.setText(f"{shown} of {len(self.items)} leaves")

    def visible_paths(self):
        out = []
        vp = self.tree.viewport().rect()
        it = self.tree.itemAt(vp.topLeft())
        while it is not None and self.tree.visualItemRect(it).top() <= vp.bottom():
            p = it.data(0, Qt.UserRole)
            if p:
                out.append(p)
            it = self.tree.itemBelow(it)
        cur = self.tree.currentItem()
        if cur is not None and cur.data(0, Qt.UserRole) and cur.data(0, Qt.UserRole) not in out:
            out.append(cur.data(0, Qt.UserRole))
        return out[:300]

    def refresh(self):
        paths = self.visible_paths()
        if self.busy or not paths:
            return
        self.busy = True
        self.rpc.call(lambda s: s.GetVss(pb.VssRequest(paths=paths)), self.show, self.failed)

    def failed(self, why):
        self.busy = False
        self.status.setText(why)

    def show(self, r):
        self.busy = False
        now = time.time() * 1000
        for v in r.values:
            it = self.items.get(v.path)
            if not it:
                continue
            it.setText(4, (v.value if v.available else "—") + ("  ⟳" if v.published else ""))
            it.setText(5, text(to_py(v.target)) if v.has_target else "")
            it.setText(6, f"{(now - v.timestamp_ms) / 1000:.1f} s ago" if v.available and v.timestamp_ms else "")

    def select(self, it, _prev=None):
        p = it.data(0, Qt.UserRole) if it else None
        l = self.veh.leaves.get(p) if p else None
        if not l:
            return
        allowed = ", ".join(text(to_py(a)) for a in l.allowed)
        self.sel.setText(leaf_text(l) + (f"\nallowed: {allowed}" if allowed else "") +
                         (f"\n{l.description}" if l.description else ""))
        cur = it.text(4).replace("  ⟳", "")
        self.editor.set_leaf(l, parse_text(cur) if cur not in ("", "—") else None)

    def publish(self):
        if self.editor.leaf is None:
            return
        try:
            v = self.editor.value()
        except ValueError as e:
            self.status.setText(str(e))
            return
        self.veh.set({self.editor.leaf.path: v}, now=True)

    def release(self):
        if self.editor.leaf is not None:
            self.veh.release([self.editor.leaf.path])

    def show_state(self, st):
        self.published = dict(st.vss)
        self.targets = {k: to_py(v) for k, v in st.targets.items()}
        for w, on in ((self.provide, st.provide), (self.echo, st.echo)):
            w.blockSignals(True)
            w.setChecked(on)
            w.blockSignals(False)
        last = ", ".join(f"{p.rsplit('.', 2)[-2]}.{p.rsplit('.', 1)[-1]} = {text(v)}"
                         for p, v in list(self.targets.items())[-3:])
        self.act.setText(f"{st.claimed} provided here, {len(st.provided_by_others)} by other providers"
                         f" · {len(self.targets)} requested" + (f" · last: {last}" if last else ""))
        self.act.setToolTip("provided by others: " + ", ".join(st.provided_by_others) if st.provided_by_others else "")


class CanPage(QWidget):
    """The CAN route: the frames of the image's DBC on can0, for a CAN-based mapper (AGL's
    kuksa-can-provider). Not the vehicle's interface: its mapping is this image's."""

    def __init__(self, rpc):
        super().__init__()
        self.rpc = rpc
        lay = QVBoxLayout(self)
        self.info = QLabel("-")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["DBC signal", "message", "id", "unit", "range"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.itemSelectionChanged.connect(lambda: self.sig.setText(
            self.table.item(self.table.currentRow(), 0).text() if self.table.currentRow() >= 0 else ""))
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.sig, self.val = QLineEdit(), QLineEdit()
        self.sig.setPlaceholderText("DBC signal")
        self.val.setPlaceholderText("physical value")
        row.addWidget(self.sig)
        row.addWidget(self.val)
        row.addWidget(button("Set", self.set_one))
        self.fid, self.data = QLineEdit(), QLineEdit()
        self.fid.setPlaceholderText("frame id (hex)")
        self.data.setPlaceholderText("data (hex)")
        row.addWidget(self.fid)
        row.addWidget(self.data)
        row.addWidget(button("Send frame", self.send_raw))
        row.addWidget(button("Load DBC", self.load))
        lay.addLayout(row)
        self.status = QLabel("")
        lay.addWidget(self.status)

    def load(self):
        self.rpc.call(lambda s: s.GetSignalCatalog(empty_pb2.Empty()), self.show, self.status.setText)

    def show(self, cat):
        self.info.setText(f"{cat.dbc} · {len(cat.signals)} signals. The image's CAN mapper decides what "
                          f"becomes VSS; the VSS page shows the result.")
        self.table.setRowCount(len(cat.signals))
        for i, s in enumerate(cat.signals):
            for j, t in enumerate((s.name, s.message, f"0x{s.frame_id:X}", s.unit, f"{s.min:g}…{s.max:g}")):
                self.table.setItem(i, j, QTableWidgetItem(t))

    def set_one(self):
        try:
            vals = {self.sig.text().strip(): float(self.val.text())}
        except ValueError:
            self.status.setText("the value must be a number")
            return
        def done(st):
            self.status.setText("not in the DBC: " + ", ".join(st.unknown) if st.unknown else
                                f"sent ({st.frames} frames on {st.can})")
        self.rpc.call(lambda s: s.SetSignals(pb.SignalUpdate(values=vals)), done, self.status.setText)

    def send_raw(self):
        try:
            fid, data = int(self.fid.text(), 16), bytes.fromhex(self.data.text())
        except ValueError:
            self.status.setText("frame id and data are hex")
            return
        self.rpc.call(lambda s: s.SendRawFrame(pb.RawFrame(id=fid, data=data)),
                      lambda st: self.status.setText(f"frame sent ({st.frames} frames)"), self.status.setText)


# ---- the toolbar (Android's emulator toolbar, docked beside the guest's window) ----------

def tool(text, tip, fn):
    b = QToolButton()
    b.setText(text)
    b.setToolTip(tip)
    b.setMinimumSize(44, 34)
    b.clicked.connect(fn)
    return b


class Toolbar(QMainWindow):
    QEMU_TITLE = "QEMU (ivx-emu)"

    def __init__(self, address, dock=True, extended=False):
        super().__init__()
        self.setWindowTitle("IVX emulator")
        self.ext = Panel(address)
        self.rpc, self.veh = self.ext.rpc, self.ext.veh
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(3)
        grid = QGridLayout()
        grid.setSpacing(3)
        items = [
            ("⏻", "Power: start the VM when it is off, else the power button (ACPI)", self.power),
            ("⟲", "Reset the VM (hardware reset)", lambda: self.vm(pb.VM_RESET)),
            ("🔊", "Volume up (steering-wheel switch)", lambda: self.veh.press("VolumeUp")),
            ("🔉", "Volume down (steering-wheel switch)", lambda: self.veh.press("VolumeDown")),
            ("🔇", "Mute (steering-wheel switch)", lambda: self.veh.press("VolumeMute")),
            ("🎤", "Voice (steering-wheel switch)", lambda: self.veh.press("Voice")),
            ("⏮", "Previous (steering-wheel switch)", lambda: self.veh.press("Previous")),
            ("⏭", "Next (steering-wheel switch)", lambda: self.veh.press("Next")),
            ("📷", "Screenshot (~/Pictures/ivx-emu)", self.screenshot),
            ("💾", "Save the snapshot named on the VM page", lambda: self.ext.vm_page.snapshot(True)),
        ]
        for i, (t, tip, fn) in enumerate(items):
            grid.addWidget(tool(t, tip, fn), i // 2, i % 2)
        lay.addLayout(grid)
        for title, side in SIDES:
            box = QGroupBox(title)
            bl = QVBoxLayout(box)
            bl.setContentsMargins(2, 2, 2, 2)
            bl.addWidget(Knob(lambda n, s=side: self.dial(s, turn=n), lambda s=side: self.dial(s, click=True),
                              size=72, press_text="push"))
            lay.addWidget(box)
        lay.addWidget(tool("⋯", "Extended controls", self.show_ext))
        self.state = QLabel("-")
        self.state.setWordWrap(True)
        self.state.setAlignment(Qt.AlignHCenter)
        lay.addWidget(self.state)
        lay.addStretch(1)
        self.setCentralWidget(w)
        self.setFixedWidth(104)
        self.ext.status_listeners.append(self.on_status)
        self.dock_timer = QTimer(self)
        self.dock_timer.timeout.connect(self.dock)
        if dock:
            self.dock_timer.start(1000)
        if extended:
            self.show_ext()

    def on_status(self, st):
        vm = {pb.VM_OFF: "VM off", pb.VM_RUNNING: "running", pb.VM_PAUSED: "paused",
              pb.VM_STARTING: "starting"}.get(st.state, "-")
        gw = ("gateway ✓" if st.gateway.connected else "gateway ✗") + ("\nVSS ✓" if st.gateway.broker else "\nVSS ✗")
        self.state.setText(f"{vm}\n{gw}")

    def vm(self, cmd, fresh=False):
        self.ext.vm_page.vm(cmd, fresh)

    def power(self):
        st = self.ext.last_status
        self.vm(pb.VM_START if not st or st.state == pb.VM_OFF else pb.VM_POWERDOWN)

    def dial(self, side, **kw):
        self.rpc.call(lambda s: s.SendDialInput(pb.DialInput(side=side, **kw)),
                      lambda st: self.ext.dials.boxes[side].show(st, kw))

    def screenshot(self):
        d = os.path.expanduser("~/Pictures/ivx-emu")
        def save(s):
            os.makedirs(d, exist_ok=True)
            path = os.path.join(d, time.strftime("ivx-emu-%Y%m%d-%H%M%S.png"))
            with open(path, "wb") as f:
                f.write(s.image)
            self.state.setText(f"saved {os.path.basename(path)}")
        self.rpc.call(lambda s: s.GetScreenshot(pb.ScreenshotRequest(format="png")), save,
                      lambda why: self.state.setText(why))

    def show_ext(self):
        self.ext.show()
        self.ext.raise_()
        self.ext.activateWindow()

    def dock(self):
        """Stay beside the guest's window (X11: xdotool), as Android's toolbar does."""
        try:
            wid = subprocess.run(["xdotool", "search", "--name", "^" + self.QEMU_TITLE.replace("(", r"\(")
                                  .replace(")", r"\)")], capture_output=True, text=True, timeout=2).stdout.split()
            if not wid:
                return
            geo = subprocess.run(["xdotool", "getwindowgeometry", "--shell", wid[0]], capture_output=True,
                                 text=True, timeout=2).stdout
        except (OSError, subprocess.TimeoutExpired):
            self.dock_timer.stop()
            return
        g = dict(l.split("=", 1) for l in geo.split() if "=" in l)
        x, y = int(g["X"]) + int(g["WIDTH"]) + 8, int(g["Y"])
        if (self.x(), self.y()) != (x, y) and abs(self.x() - x) + abs(self.y() - y) > 4:
            self.move(x, y)


class Pages(QWidget):
    """The pages as Android's extended controls have them: their names in a list at the left, the page beside it."""

    def __init__(self):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.names, self.stack = QListWidget(), QStackedWidget()
        self.names.setFixedWidth(180)
        self.names.setIconSize(QSize(22, 22))
        self.names.setStyleSheet("QListWidget { background: #394249; color: #d5dadd; border: none; outline: none; font-size: 13px; }"
                                 "QListWidget::item { padding: 9px 12px; } QListWidget::item:hover { background: #4a555e; }"
                                 "QListWidget::item:selected { background: #1f8a70; color: white; }")
        self.names.currentRowChanged.connect(self.stack.setCurrentIndex)
        lay.addWidget(self.names)
        lay.addWidget(self.stack, 1)

    def add(self, name, picture, page):
        self.stack.addWidget(page)
        self.names.addItem(QListWidgetItem(icon(picture), name))
        if self.names.count() == 1:
            self.names.setCurrentRow(0)

    def open(self, begins):
        for i in range(self.names.count()):
            if self.names.item(i).text().lower().startswith(begins.lower()):
                self.names.setCurrentRow(i)
                return True
        return False


class Panel(QMainWindow):
    """The extended-controls window."""

    def __init__(self, address, location=None):
        """location(away): the Location page of who has the car in this process."""
        super().__init__()
        self.setWindowTitle(f"IVX emulator — extended controls ({address})")
        self.bridge = Bridge()
        self.rpc = Rpc(address, self.bridge)
        self.bridge.done.connect(lambda fn, r: fn(r))
        self.bridge.event.connect(self.on_event)
        self.bridge.link.connect(self.on_link)
        self.veh = VehicleLink(self.rpc)
        self.status_listeners, self.last_status, self.gw_connected = [], None, False
        self.vm_page, self.dials = VmPage(self.rpc, snapshots=not location), DialsPage(self.rpc)
        self.guest, self.trace = GuestPage(self.rpc), TracePage(self.rpc)
        self.car, self.can = CarDataPage(self.veh), CanPage(self.rpc)
        self.location = location(self.rpc.away) if location else LocationPage(self.veh)
        self.pages = Pages()
        for name, picture, page in (("Location", "my_location", self.location), ("Car data", "directions_car", self.car),
                                    ("Steering wheel", "apps", SteeringWheelPage(self.veh)), ("Motion sensors", "toys", MotionPage(self.veh)),
                                    ("VSS", "list", VssPage(self.rpc, self.veh)), ("CAN mapper", "settings_ethernet", self.can),
                                    ("Rotary", "album", self.dials), ("VM", "computer", self.vm_page), ("Guest", "dvr", self.guest),
                                    ("Trace", "search", self.trace)):
            if location and page is self.can:           # the window's guests have no CAN mapper, as they have no snapshots (a disk of
                continue                                # theirs is kept anyway, and QEMU 6.2 saves none of a guest with virgl)
            self.pages.add(name, picture, page)
        self.setCentralWidget(self.pages)
        self.statusBar().showMessage("connecting…")
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(1000)
        self.poll()
        self.rpc.follow_events()

    def poll(self):
        self.rpc.call(lambda s: s.GetStatus(empty_pb2.Empty()), self.on_status)

    def on_status(self, st):
        self.last_status = st
        self.vm_page.show(st)
        for d in st.dials:
            self.dials.boxes[d.side].show(d)
        self.trace.recorded(st)
        self.veh.state.emit(st.gateway)      # every vehicle page follows the stand-in's state
        if st.gateway.connected and not self.gw_connected:
            self.veh.load_catalog()          # a (re)started gateway: its catalog may have changed
            if st.gateway.can:
                self.can.load()
        self.gw_connected = st.gateway.connected
        for fn in self.status_listeners:
            fn(st)

    def on_event(self, ev):
        self.trace.add(ev)
        if ev.source.startswith("dial.") and ev.kind != "log":
            self.dials.boxes[pb.LEFT if ev.source == "dial.left" else pb.RIGHT].refresh()

    def on_link(self, ok, why):
        self.statusBar().showMessage("service: connected" if ok else f"service: {why}")


def main():
    ap = argparse.ArgumentParser(description="IVX emulator toolbar and extended controls")
    ap.add_argument("--address", default=DEFAULT_LISTEN)
    ap.add_argument("--extended", action="store_true", help="open the extended controls at once")
    ap.add_argument("--no-dock", action="store_true", help="do not follow the guest's window")
    ap.add_argument("--no-toolbar", action="store_true", help="only the extended controls")
    ap.add_argument("--page", help="open the extended controls on this page (e.g. VSS)")
    a, rest = ap.parse_known_args()
    app = QApplication([sys.argv[0]] + rest)
    if a.no_toolbar:
        w = ext = Panel(a.address)
        w.resize(1040, 700)
        w.show()
    else:
        w = Toolbar(a.address, dock=not a.no_dock, extended=a.extended or bool(a.page))
        ext = w.ext
        w.ext.resize(1040, 700)
        w.show()
    if a.page:
        ext.pages.open(a.page)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
