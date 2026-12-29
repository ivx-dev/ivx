"""ivxemu.window: the emulator's one window: the car's screen, the toolbar at its side with both dials, and behind "…" the extended
controls. One process, which has the control service (ivxemu.service) and the simulated car in it too.

    ./demo start          opens it and starts the guest (ivxemu/demo.py); ./demo window puts it to a guest that runs already

QEMU has no window: it keeps the graphics card for the guest and gives the picture on a socket file (ivxemu/rfb.py).
No button of the toolbar takes the keyboard: it stays with the car's screen until another field of ours is clicked.
What a control does goes through the service, as a test's call does; only the pointer and the typing go to QEMU directly.
"""
import argparse
import json
import math
import os
import pathlib
import re
import signal
import socket
import subprocess
import sys
import threading
import time

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QToolButton,
                               QVBoxLayout, QWidget)

from . import demo, keys, rfb, service
from .drive import MOVING
from .journey import Journey, Navigation, standing
from .location import LocationPage
from .panel import INK, Panel, icon
from .v1 import emulator_pb2 as pb
from .vm import VmConfig

FACE, BACK, LINE = "#394249", "#2b3238", "#56626b"
START = (46.7694, 23.5899)          # where the simulated car stands at first: the centre of Cluj-Napoca

STYLE = f"""
#toolbar {{ background: {FACE}; }}
#toolbar QLabel {{ color: {INK}; font-size: 11px; }}
#toolbar QToolButton {{ background: transparent; border: none; border-radius: 4px; color: {INK}; font-size: 12px; }}
#toolbar QToolButton:hover {{ background: #4a555e; }}
#toolbar QToolButton:pressed, #toolbar QToolButton:checked {{ background: #1f8a70; }}
#toolbar QToolButton:disabled {{ color: #6d7880; }}
"""


# ---- the car's screen -----------------------------------------------------------------

class Screen(QWidget):
    """The guest's picture, and the mouse and the keyboard into it. The mouse is a finger there; this machine's pointer stays seen."""
    _size, _frame, _closed = Signal(int, int), Signal(), Signal(str)
    link = Signal(bool)

    BUTTONS = ((Qt.LeftButton, rfb.LEFT), (Qt.MiddleButton, rfb.MIDDLE), (Qt.RightButton, rfb.RIGHT))

    def __init__(self, size=(1280, 400)):
        super().__init__()
        self.guest = QSize(*size)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setCursor(Qt.ArrowCursor)
        self.setMinimumSize(320, 100)
        self.rfb = self.image = None
        self.words = ""                       # instead of a picture, or over it
        self.down = {}                        # the keys that are held: Qt's native code or key -> the numbers told to the guest
        self.buttons = self.painted = 0
        self._dirty, self._waits = None, False
        self._size.connect(self._sized)
        self._frame.connect(self._show)
        self._closed.connect(self._gone)

    def sizeHint(self):
        return self.guest

    # ---- the picture
    def open(self, path):
        self.close_link()
        # The callbacks come from its thread: signals bring them over.
        self.rfb = rfb.Rfb(path, self._size.emit, self._came, self._closed.emit).start()

    def close_link(self):
        if self.rfb:
            self.rfb.close()

    def _came(self, box):
        x, y, w, h = box
        with self.rfb.lock:
            one = QRectF(x, y, w, h)
            self._dirty = one if self._dirty is None else self._dirty.united(one)
            if self._waits:
                return                        # the one that is asked for draws this too
            self._waits = True
        self._frame.emit()

    def _sized(self, w, h):
        self.guest = QSize(w, h)
        self.image = None
        self.updateGeometry()
        self.link.emit(True)
        self.update()

    def _gone(self, _why):
        if self.rfb and self.rfb._sock is None:
            self.image = None
            self.link.emit(False)
            self.update()

    def _show(self):
        r = self.rfb
        with r.lock:
            box, self._dirty, self._waits = self._dirty, None, False
            if self.image is None or self.image.width() != r.width or self.image.height() != r.height:
                self.image = QImage(r.pixels, r.width, r.height, r.width * 4, QImage.Format_RGB32) if r.pixels else None
                box = None
        if box is None:
            self.update()
            return
        place = self.place()
        k = place.width() / self.guest.width()
        self.update(QRectF(place.x() + box.x() * k, place.y() + box.y() * k, box.width() * k, box.height() * k)
                    .adjusted(-2, -2, 2, 2).toAlignedRect())

    def place(self):
        """Where the picture is: as large as fits, its sides as the guest has them, never blurred by less than a tenth."""
        k = min(self.width() / self.guest.width(), self.height() / self.guest.height())
        if 1 <= k < 1.1:
            k = 1.0
        w, h = self.guest.width() * k, self.guest.height() * k
        return QRectF(round((self.width() - w) / 2), round((self.height() - h) / 2), w, h)

    def paintEvent(self, event):
        p = QPainter(self)
        place = self.place()
        if self.image is None or not place.contains(QRectF(event.rect())):
            p.fillRect(event.rect(), Qt.black)
        if self.image is not None:
            p.setRenderHint(QPainter.SmoothPixmapTransform, place.width() != self.guest.width())
            with self.rfb.lock:
                p.drawImage(place, self.image)
            self.painted += 1
        if self.words:
            p.setPen(QColor(INK))
            box = QRectF(0, self.height() - 34, self.width(), 34) if self.image is not None else QRectF(self.rect())
            if self.image is not None:
                p.fillRect(box, QColor(0, 0, 0, 170))
            p.drawText(box, Qt.AlignCenter | Qt.TextWordWrap, self.words)

    def say(self, words):
        self.words = words
        self.update()

    def picture(self):
        """A copy of what the guest shows, in its own size; None: nothing."""
        if self.image is None:
            return None
        with self.rfb.lock:
            return self.image.copy()

    # ---- the hands
    def _point(self, at):
        if self.rfb and self.image is not None:
            place = self.place()
            k = place.width() / self.guest.width()
            self.rfb.pointer((at.x() - place.x()) / k, (at.y() - place.y()) / k, self.buttons)

    def mousePressEvent(self, e):
        self.buttons |= dict(self.BUTTONS).get(e.button(), 0)
        self._point(e.position())

    mouseDoubleClickEvent = mousePressEvent

    def mouseReleaseEvent(self, e):
        self.buttons &= ~dict(self.BUTTONS).get(e.button(), 0)
        self._point(e.position())

    def mouseMoveEvent(self, e):
        self._point(e.position())

    def wheelEvent(self, e):
        turn = e.angleDelta().y() or e.angleDelta().x()
        if turn and self.rfb:
            wheel, was = rfb.WHEEL_UP if turn > 0 else rfb.WHEEL_DOWN, self.buttons
            for _ in range(max(1, abs(turn) // 120)):
                self.buttons = was | wheel
                self._point(e.position())
                self.buttons = was
                self._point(e.position())

    def keyPressEvent(self, e):
        if e.isAutoRepeat() or not self.rfb:
            return                            # the guest repeats a held key by itself
        number = keys.from_scancode(e.nativeScanCode()) if e.nativeScanCode() else None
        told = [number] if number else []
        if not told and (known := keys.from_character(e.text())):
            told = [keys.SHIFT] * known[1] + [known[0]]
        elif not told and Qt.Key_F1 <= e.key() <= Qt.Key_F12:
            told = [keys.F[e.key() - Qt.Key_F1 + 1]]
        for one in told:
            self.rfb.key(one, True)
        if told:
            self.down[e.nativeScanCode() or e.key()] = told

    def keyReleaseEvent(self, e):
        if not e.isAutoRepeat():
            self._let_go(e.nativeScanCode() or e.key())

    def _let_go(self, held):
        for number in reversed(self.down.pop(held, [])):
            self.rfb.key(number, False)

    def focusOutEvent(self, e):
        for held in list(self.down):          # their release will not come here
            self._let_go(held)
        super().focusOutEvent(e)

    def focusNextPrevChild(self, _next):
        return False                          # Tab is the guest's

    def event(self, e):
        if e.type() == QEvent.ShortcutOverride:
            e.accept()
            return True
        return super().event(e)


# ---- the toolbar ----------------------------------------------------------------------

def tool(name, tip, fn, text="", repeat=False):
    """A button that leaves the keyboard where it is."""
    b = QToolButton()
    b.setFocusPolicy(Qt.NoFocus)
    b.setToolTip(tip)
    b.setAccessibleName(tip)
    if name:
        b.setIcon(icon(name))
        b.setIconSize(QSize(22, 22))
    b.setText(text)
    b.setFixedHeight(34)
    b.setMinimumWidth(38)
    b.setAutoRepeat(repeat)
    b.setAutoRepeatDelay(400)
    b.setAutoRepeatInterval(120)
    b.clicked.connect(lambda: fn())
    return b


class Dial(QWidget):
    """One of the car's dials. The wheel and a drag round it turn it, a notch each 15 degrees; a click in it presses it."""
    turned, pressed = Signal(int), Signal()
    NOTCH = 15.0

    def __init__(self, name, tip):
        super().__init__()
        self.setFocusPolicy(Qt.NoFocus)
        self.setFixedSize(82, 82)
        self.setToolTip(tip)
        self.setAccessibleName(name)
        self.name, self.angle, self.wheel, self.rest, self.last, self.dragged, self.held = name, 0.0, 0, 0.0, None, False, False

    def turn(self, n):
        self.angle = (self.angle + n * self.NOTCH) % 360
        self.update()
        self.turned.emit(n)

    def _towards(self, at):
        middle = QPointF(self.rect().center())
        return math.degrees(math.atan2(at.y() - middle.y(), at.x() - middle.x()))

    def wheelEvent(self, e):
        self.wheel += e.angleDelta().y() or e.angleDelta().x()
        n = int(self.wheel / 120)
        self.wheel -= n * 120
        if n:
            self.turn(n)
        e.accept()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.last, self.rest, self.dragged, self.held, self.begun = self._towards(e.position()), 0.0, False, True, e.position()
            self.update()

    def mouseMoveEvent(self, e):
        if self.last is None:
            return
        if not self.dragged and (e.position() - self.begun).manhattanLength() < 6:
            return
        now = self._towards(e.position())
        self.rest += (now - self.last + 180) % 360 - 180
        self.last, self.dragged, self.held = now, True, False
        n = int(self.rest / self.NOTCH)
        self.rest -= n * self.NOTCH
        if n:
            self.turn(n)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.last is not None:
            self.last, self.held = None, False
            self.update()
            if not self.dragged:
                self.pressed.emit()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        middle, r = QPointF(self.rect().center()) + QPointF(0.5, 0.5), self.width() / 2 - 2
        p.translate(middle)
        p.save()
        p.rotate(self.angle)
        for i in range(24):
            p.setPen(QPen(QColor(INK if i == 0 else LINE), 3 if i == 0 else 1.5))
            p.drawLine(QPointF(0, -r), QPointF(0, -r + (9 if i == 0 else 5)))
            p.rotate(15)
        p.restore()
        p.setPen(QPen(QColor(LINE), 1.5))
        p.setBrush(QColor("#1f8a70" if self.held else BACK))
        p.drawEllipse(QPointF(0, 0), r - 11, r - 11)
        p.setPen(QColor(INK))
        p.drawText(QRectF(-r, -r, 2 * r, 2 * r), Qt.AlignCenter, self.name)


class Toolbar(QWidget):
    WIDTH = 180

    def __init__(self, window):
        super().__init__()
        self.setObjectName("toolbar")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setStyleSheet(STYLE)
        self.setFixedWidth(self.WIDTH)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)
        grid = QGridLayout()
        grid.setSpacing(4)
        lay.addLayout(grid)
        self.power = tool("power_settings_new", "Power: switches the car's computer off, or on when it is off", window.power)
        self.restart = tool("refresh", "Restart the car's computer", window.restart)
        self.quieter = tool("volume_down", "Volume down (the left dial, turned back)", lambda: window.dial("left", turn=-1), repeat=True)
        self.louder = tool("volume_up", "Volume up (the left dial, turned forward)", lambda: window.dial("left", turn=1), repeat=True)
        self.mute = tool("volume_off", "Mute: this machine does not play the car's sound", window.mute)
        self.mute.setCheckable(True)
        self.shot = tool("photo_camera", "Screenshot, into ~/Pictures/ivx-emu", window.screenshot)
        self.smaller = tool("arrow_back", "The left pane one size smaller (two fingers to the left)", lambda: window.tap("f8"))
        self.larger = tool("arrow_forward", "The left pane one size larger (two fingers to the right)", lambda: window.tap("f9"))
        self.nina = tool("chat", "Write a sentence to Nina", window.nina, text=" Nina")
        self.nina.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.more = tool("more_horiz", "Extended controls: location, the car's data, the guest", window.extended)
        for i, b in enumerate((self.power, self.restart, self.quieter, self.louder, self.mute, self.shot, self.smaller, self.larger)):
            grid.addWidget(b, i // 4, i % 4)
        grid.addWidget(self.nina, 2, 0, 1, 2)
        grid.addWidget(self.more, 2, 2, 1, 2)
        for b in (self.nina, self.more):
            b.setMinimumWidth(80)
        lay.addSpacing(8)
        both = QHBoxLayout()
        both.setSpacing(4)
        lay.addLayout(both)
        self.dials, self.moves = {}, {}
        for side, name in (("left", "Left"), ("right", "Right")):
            one = QVBoxLayout()
            one.setSpacing(4)
            both.addLayout(one)
            d = self.dials[side] = Dial(name, f"The {side} dial: turn it with the mouse wheel or by dragging round it, press it with a click")
            d.turned.connect(lambda n, s=side: window.dial(s, turn=n))
            d.pressed.connect(lambda s=side: window.dial(s, click=True))
            one.addWidget(d)
            row = QHBoxLayout()
            row.setSpacing(1)
            one.addLayout(row)
            back = tool("", f"{name} dial: a notch back", lambda d=d: d.turn(-1), text="◀", repeat=True)
            press = tool("", f"{name} dial: press", lambda s=side: window.dial(s, click=True), text="●")
            forward = tool("", f"{name} dial: a notch forward", lambda d=d: d.turn(1), text="▶", repeat=True)
            self.moves[side] = (back, press, forward)
            for b in self.moves[side]:
                b.setMinimumWidth(26)
                row.addWidget(b)
        lay.addStretch(1)
        self.state = QLabel("")
        self.state.setAlignment(Qt.AlignCenter)
        self.state.setWordWrap(True)
        self.state.setMinimumHeight(44)
        lay.addWidget(self.state)


class Nina(QDialog):
    """A sentence to her, typed, and what she says to it."""
    def __init__(self, window):
        super().__init__(window)
        self.setWindowTitle("Write to Nina")
        self.window_ = window
        lay = QVBoxLayout(self)
        self.line = QLineEdit()
        self.line.setPlaceholderText("a sentence, then Enter")
        self.answer = QPlainTextEdit()
        self.answer.setReadOnly(True)
        lay.addWidget(self.line)
        lay.addWidget(self.answer)
        self.resize(460, 200)
        self.line.returnPressed.connect(self.ask)

    def ask(self):
        words = self.line.text().strip()
        if not words:
            return
        self.line.clear()
        self.window_.rpc.call(lambda s: s.Exec(pb.ExecRequest(command=demo.ask_command(words), timeout_ms=90000)), self.show_answer)

    def show_answer(self, r):
        self.answer.appendPlainText((r.stdout + r.stderr).strip() or ("she got it" if r.exit_code == 0 else "nobody answers: is she in this image?"))


# ---- the window -----------------------------------------------------------------------

class Said(QObject):
    """From the threads that start the guest and that are asked to."""
    word, wish = Signal(str), Signal(str)
    done = Signal(str, str)             # what is to be known, or why it failed


class Window(QWidget):
    def __init__(self, cfg, attach=False, told=lambda word, text="": None):
        super().__init__()
        self.cfg, self.attached, self.told = cfg, attach, told      # told(word, text): the command that opened it
        self.run = pathlib.Path(cfg.run_dir)
        self.run.mkdir(parents=True, exist_ok=True)
        (self.run / "window.pid").write_text(str(os.getpid()))
        self.server, self.emu = service.serve(f"unix:{self.run / 'control.sock'}", cfg, block=False, console=None)
        self.emu.starter = lambda fresh=False: self.said.wish.emit("fresh" if fresh else "start")
        self.emu.restarter = lambda: self.said.wish.emit("restart")
        self.emu.gateway.desired_vss.update(standing(*START))
        self.setWindowTitle(f"IVX emulator - {cfg.name}" + (f", {pathlib.Path(cfg.bundle).stem}" if cfg.bundle else ""))
        self.setStyleSheet(f"Window {{ background: black; }}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.journey = Journey(self.emu.gateway, lambda state: demo.say_car(cfg, state), alive=lambda: self.emu.vm.state in ("running", "paused"))
        self.ext = Panel(f"unix:{self.run / 'control.sock'}", lambda away: LocationPage(
            away, self.journey, Navigation(lambda script: demo.sh(cfg, script)), cfg.maps, lambda name: icon(name, "#394249", "#b0b6ba")))
        self.ext.setWindowTitle("IVX emulator - extended controls")
        self.ext.resize(1180, 720)
        self.rpc = self.ext.rpc
        self.screen_, self.toolbar = Screen(cfg.display_size), Toolbar(self)
        lay.addWidget(self.screen_, 1)
        lay.addWidget(self.toolbar)
        self.ask = None
        self.starting = self.leaving = False
        self.off_asked = 0.0
        self.said = Said()
        self.said.word.connect(self.progress)
        self.said.wish.connect(self.begin)
        self.said.done.connect(self.begun)
        self.ext.status_listeners.append(self.status)
        self.screen_.link.connect(self.linked)
        self.looks = QTimer(self)
        self.looks.timeout.connect(self.look)
        self.looks.start(300)
        self.toolbar.mute.setEnabled(cfg.audio == "host")
        self.passing = QTimer(self)
        self.passing.setSingleShot(True)
        self.passing.timeout.connect(lambda: self.screen_.say(""))
        self.screen_.setFocus()

    def sizeHint(self):
        return QSize(self.cfg.display_size[0] + Toolbar.WIDTH, self.cfg.display_size[1])

    # ---- the guest's life
    def begin(self, how="start"):
        """Takes the guest that runs already, or starts it: "start" with the disk it had, "fresh" as it was built, "restart".

        A restart is QEMU's end and its start: after the reset of QEMU 6.2 with the graphics card the image did not come back
        (26 December: no line more on its console in a minute)."""
        if self.starting:
            return
        self.starting, self.off_asked = True, 0.0
        self.t0 = time.monotonic()
        threading.Thread(target=self._begin, args=(how,), daemon=True, name="start").start()

    def _begin(self, how):
        try:
            if how == "restart":
                self.said.word.emit("the car's computer starts again")
                demo.settle(self.cfg)
                self.emu.vm.stop()
            if self.attached:
                pid = demo.running(self.run)
                self.emu.vss.port = databroker_port(pathlib.Path(f"/proc/{pid}/cmdline").read_text(errors="replace")) or self.emu.vss.port
                self.emu.vm.adopt(pid)
                self.attached = False                 # a later start is this window's own
                self.kept = True
                note = ""
            else:
                self.kept = False
                with socket.socket() as free:         # for the VSS page, which reads the Databroker itself
                    free.bind(("127.0.0.1", 0))
                    self.emu.vss.port = free.getsockname()[1]
                self.cfg.forwards = {self.emu.vss.port: 55555}
                note = demo.start(self.cfg, self.emu.vm, self.said.word.emit, fresh=how == "fresh")
            self.said.done.emit(note, "")
        except Exception as e:  # noqa: BLE001 - said in the window and to the command
            self.said.done.emit("", str(e) or type(e).__name__)

    def progress(self, text):
        at = f"{time.monotonic() - self.t0:5.0f} s  {text}"
        self.told("said", at)
        self.passing.stop()
        self.screen_.say(at.strip())

    def begun(self, note, failed):
        self.starting = False
        if failed:
            self.told("failed", " ".join(failed.split()))
            self.screen_.say(f"It did not start: {failed}")
        else:
            self.told("ready", note)
            self.rpc.away(self.car_is)
            if note.startswith(demo.EMPTY[:20]):
                self.screen_.say(note)                          # it stays: nothing else is on that screen
            else:
                self.pass_by(note or "Ready.")

    def car_is(self):
        """What the guest is told of the car. A drive that ended with its guest or its window left "driving": it stands now."""
        said = demo.car_said(self.cfg)
        if self.journey.playing():
            return
        if said == "driving":
            self.journey.say_car("parked")
        else:
            self.journey.car = said

    def pass_by(self, words, seconds=4):
        self.screen_.say(words)
        self.passing.start(int(seconds * 1000))

    def look(self):
        """The screen's link: made as soon as QEMU has its end, and again after a new start."""
        link = self.screen_.rfb
        if (link is None or link._sock is None) and self.emu.vm.state in ("running", "paused") and os.path.exists(self.cfg.screen_path):
            self.screen_.open(self.cfg.screen_path)

    def linked(self, there):
        if not there and not self.starting and not self.leaving:
            self.screen_.say("The car's computer is off. The power button starts it.")

    def status(self, st):
        running = st.state == pb.VM_RUNNING
        t = self.toolbar
        for b in (t.restart, t.quieter, t.louder, t.shot, t.smaller, t.larger, t.nina, *t.dials.values(), *t.moves["left"], *t.moves["right"]):
            b.setEnabled(running)
        words = {pb.VM_OFF: "off", pb.VM_RUNNING: "running", pb.VM_PAUSED: "paused", pb.VM_STARTING: "starting"}.get(st.state, "-")
        car = st.gateway.vss
        t.state.setText(f"{words}\n" + ("no simulated car" if not st.gateway.connected or MOVING not in car else
                                     "the car drives" if car[MOVING].bool_value else "the car stands"))

    # ---- the toolbar's buttons
    def power(self):
        if self.emu.vm.state == "off":
            self.begin()
        elif self.off_asked:
            self.screen_.say("Its power is cut")
            self.ext.vm_page.vm(pb.VM_STOP, False)
        else:
            self.off_asked = time.monotonic()
            self.screen_.say("The car's computer is told to switch off. Press again to cut its power.")
            self.ext.vm_page.vm(pb.VM_POWERDOWN, False)

    def restart(self):
        self.begin("restart")

    def dial(self, side, **move):
        which = pb.LEFT if side == "left" else pb.RIGHT
        self.rpc.call(lambda s: s.SendDialInput(pb.DialInput(side=which, **move)))

    def tap(self, qcode):
        def keys_():
            try:
                self.emu.vm.key(qcode, True)
                self.emu.vm.key(qcode, False)
            except Exception as e:  # noqa: BLE001 - no guest: the button is for nothing
                self.emu.trace.emit("control", "error", {"key": qcode, "error": str(e)})
        self.rpc.pool.submit(keys_)

    def mute(self):
        on = self.toolbar.mute.isChecked()
        self.rpc.pool.submit(lambda: mute_guest(self.emu.vm.proc.pid if self.emu.vm.proc else 0, on))

    def screenshot(self):
        picture = self.screen_.picture()
        if picture is None:
            return
        folder = pathlib.Path(os.environ.get("IVXEMU_PICTURES") or pathlib.Path.home() / "Pictures/ivx-emu")
        folder.mkdir(parents=True, exist_ok=True)
        file = folder / time.strftime("ivx-emu-%Y%m%d-%H%M%S.png")
        self.pass_by(f"Saved: {file}" if picture.save(str(file)) else f"Not saved: {file}")

    def nina(self):
        self.ask = self.ask or Nina(self)
        self.ask.show()
        self.ask.raise_()
        self.ask.activateWindow()
        self.ask.line.setFocus()

    def extended(self):
        self.ext.show()
        self.ext.raise_()
        self.ext.activateWindow()

    # ---- the end
    def changeEvent(self, e):
        """The extended controls go with it into the task bar and come back with it."""
        if e.type() == QEvent.WindowStateChange:
            if self.isMinimized() and self.ext.isVisible():
                self.ext.hide()
                self.ext_too = True
            elif not self.isMinimized() and getattr(self, "ext_too", False):
                self.ext_too = False
                self.ext.show()
        super().changeEvent(e)

    def closeEvent(self, e):
        """The guest ends with its window; one that was started without a window goes on."""
        if not self.leaving:
            self.leaving = True
            self.hide()
            self.ext.hide()
            self.looks.stop()
            self.ext.timer.stop()
            self.journey.stop(wait=10)                         # a guest that goes on hears that the car is parked
            self.screen_.close_link()
            if self.toolbar.mute.isChecked() and self.emu.vm.proc:
                mute_guest(self.emu.vm.proc.pid, False)       # the desk would remember it for the next guest of this name
            if not getattr(self, "kept", self.attached):
                demo.settle(self.cfg)
                self.emu.vm.stop()
                demo.end_guest(self.run)
            self.emu.gateway.close()
            for name in demo.WINDOWS:
                (self.run / name).unlink(missing_ok=True)
            log = self.run / "window.log"
            if log.exists() and not log.stat().st_size:
                log.unlink()
            if self.run.is_dir() and not any(self.run.iterdir()):
                self.run.rmdir()
        e.accept()
        QApplication.quit()


def databroker_port(line):
    """This machine's port to the guest's Databroker, of QEMU's command line; 0: it has none."""
    found = re.search(r"hostfwd=tcp:127\.0\.0\.1:(\d+)-:55555\b", line)
    return int(found[1]) if found else 0


def mute_guest(pid, on):
    """The guest's stream on this machine's sound server, found by its process: nobody else's is touched."""
    if not pid:
        return False
    said = subprocess.run(["pactl", "-f", "json", "list", "sink-inputs"], capture_output=True, text=True).stdout
    try:
        streams = json.loads(said or "[]")
    except ValueError:
        return False
    own = [s["index"] for s in streams if s.get("properties", {}).get("application.process.id") == str(pid)]
    for index in own:
        subprocess.run(["pactl", "set-sink-input-mute", str(index), "1" if on else "0"])
    return bool(own)


def main(argv=None):
    p = argparse.ArgumentParser(prog="ivxemu.window", description="The emulator's window. ./demo start opens it.")
    p.add_argument("--config", required=True, help="the guest's VmConfig, as JSON")
    p.add_argument("--said", type=int, help="the file descriptor of who opened it, to be told how far it is")
    p.add_argument("--attach", action="store_true", help="the guest runs already")
    p.add_argument("--fresh", action="store_true", help="a new disk; without it the one that is there, when it has the bundle")
    p.add_argument("--full-screen", action="store_true")
    a = p.parse_args(argv)
    fields = json.loads(a.config)
    cfg = VmConfig(**{**demo.known(fields), "display_size": tuple(fields["display_size"])})
    out = os.fdopen(a.said, "w", buffering=1) if a.said else None

    def told(word, text=""):
        nonlocal out
        try:
            if out:
                out.write(f"{word} {text}\n")
                if word != "said":
                    out.close()
        except (OSError, ValueError):
            out = None
        if word != "said":
            out = None
    app = QApplication(["ivx-emulator"])
    app.setApplicationDisplayName("")
    app.setQuitOnLastWindowClosed(False)
    window = Window(cfg, a.attach, told)
    signal.signal(signal.SIGTERM, lambda *_: QTimer.singleShot(0, window.close))
    signal.signal(signal.SIGINT, lambda *_: QTimer.singleShot(0, window.close))
    window.resize(window.sizeHint())     # or Qt makes it no wider than two thirds of the desk
    window.showFullScreen() if a.full_screen else window.show()
    window.begin("fresh" if a.fresh else "start")
    code = app.exec()
    sys.stdout.flush()
    os._exit(code)                       # gRPC's threads and the followers of the guest's log wait for nothing any more


if __name__ == "__main__":
    main()
