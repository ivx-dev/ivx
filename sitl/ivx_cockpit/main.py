"""IVX M0 SITL desktop cockpit.

FIXTURE presentation: a single Qt Quick window over the same ivx_sitl.Cabin
loop the headless test drives. Production QML belongs in ivx-hmi; nothing here
is product UI. Wall-clock timers stand in for the face and the radio provider;
the injected protocol clock still moves only on "advance".
"""
import argparse
import os
from pathlib import Path
import sys

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow

from ivx_sitl import cabin as sitl
from ivx_sitl.contract import load
from ivx_sitl.paths import locate
from ivx_sitl.policy import Selector

PROVIDER_MODES = ("confirm", "ack-confirm", "ack-only", "silent")


class Bridge(QObject):
    """Qt adapter: QML stimuli in, Cabin.view() out. Owns only fixture timing."""

    changed = Signal()

    def __init__(self, cabin, face_ms=400, provider_ms=300, idle_ms=700):
        super().__init__()
        self.cabin = cabin
        self.face_ms, self.provider_ms, self.idle_ms = face_ms, provider_ms, idle_ms
        self.provider = "confirm"
        self.withhold = False
        self.delay = False
        self.generation = 0  # Cancels timers scheduled before a reset.
        self.scheduled = 0   # Offered revision with a pending face apply.
        self.idle = QTimer(self, singleShot=True, interval=idle_ms)
        self.idle.timeout.connect(self._idle_release)
        self._view = {}
        self._update()

    # ----------------------------------------------------------------- view
    def _update(self):
        view = self.cabin.view()
        view.update(provider=self.provider, withhold=self.withhold, delay=self.delay)
        self._view = view
        self.changed.emit()
        offer = self.cabin.dial.offer
        if offer is not None and not self.withhold and offer.binding_revision != self.scheduled:
            self.scheduled = offer.binding_revision  # one face apply per offered revision
            self._later(self.face_ms, self._auto_receipt, offer.binding_revision)

    def _get_view(self):
        return self._view

    view = Property("QVariantMap", _get_view, notify=changed)

    def _later(self, ms, fn, *args):
        generation = self.generation
        QTimer.singleShot(ms, lambda: generation == self.generation and fn(*args))

    def _side(self, side):
        return self.cabin.pb.LEFT if side == "left" else self.cabin.pb.RIGHT

    # ------------------------------------------------------- fixture timing
    def _auto_receipt(self, revision):
        d = self.cabin.dial
        if not self.withhold and d.offer is not None and d.offer.binding_revision == revision:
            self.cabin.receipt()
            self._update()

    def _provider(self, request_id, step):
        op = self.cabin.radio.active
        if op is None or op.request_id != request_id:
            return
        if step == "ack":
            self.cabin.ack()
            if self.provider == "ack-confirm":
                self._later(3 * self.provider_ms, self._provider, request_id, "confirm")
        else:
            self.cabin.confirm()
        self._update()

    def _schedule_provider(self, result):
        if not (isinstance(result, list) and result and result[0] == "tune"):
            return
        request_id = self.cabin.last_op.request_id
        if self.provider == "confirm":
            self._later(self.provider_ms, self._provider, request_id, "confirm")
        elif self.provider in ("ack-confirm", "ack-only"):
            self._later(self.provider_ms // 2, self._provider, request_id, "ack")

    def _idle_release(self):
        pb = self.cabin.pb
        if self.cabin.dial.held and not self.cabin.pressed[pb.RIGHT]:
            self.cabin.release(pb.RIGHT)
            self._update()

    # -------------------------------------------------------------- stimuli
    @Slot(str, int)
    def turn(self, side, detents):
        control = self._side(side)
        delayed = side == "right" and self.delay
        result = self.cabin.turn(control, detents, delay=delayed)
        self._schedule_provider(result)
        if side == "right" and not self.cabin.pressed[control]:
            self.idle.start()
        self._update()

    @Slot(str)
    def press(self, side):
        if side == "right":
            self.idle.stop()
        self.cabin.press(self._side(side))
        self._update()

    @Slot(str)
    def release(self, side):
        self.cabin.release(self._side(side))
        self._update()

    @Slot(str)
    def request(self, activity):
        self.cabin.request(activity)
        self._update()

    @Slot()
    def deliver(self):
        self._schedule_provider(self.cabin.deliver())
        self._update()

    @Slot()
    def repeat(self):
        self._schedule_provider(self.cabin.repeat())
        self._update()

    @Slot()
    def receipt(self):
        self.cabin.receipt()
        self._update()

    @Slot()
    def toggleWithhold(self):
        self.withhold = not self.withhold
        self.scheduled = 0  # releasing the hold schedules the apply again
        self._update()

    @Slot()
    def toggleDelay(self):
        self.delay = not self.delay
        self._update()

    @Slot(str)
    def setProvider(self, mode):
        if mode in PROVIDER_MODES:
            self.provider = mode
            self._update()

    @Slot()
    def ack(self):
        self.cabin.ack()
        self._update()

    @Slot()
    def confirm(self):
        self.cabin.confirm()
        self._update()

    @Slot()
    def advance(self):
        self.cabin.advance(100)
        self._update()

    @Slot()
    def reset(self):
        self.generation += 1
        self.scheduled = 0
        self.idle.stop()
        self.cabin.reset()
        self._update()


def build(app_args=None, **timing):
    """Create the application, engine and bridge. Used by main() and the smoke test."""
    app = QGuiApplication.instance() or QGuiApplication(app_args or [sys.argv[0]])
    app.setApplicationName("IVX SITL cockpit")
    bridge = Bridge(sitl.Cabin(load(), Selector()), **timing)
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("sim", bridge)
    engine.load(QUrl.fromLocalFile(str(locate("_main/sitl/ivx_cockpit/qml/Main.qml"))))
    roots = engine.rootObjects()
    if len(roots) != 1 or not isinstance(roots[0], QQuickWindow):
        raise RuntimeError("cockpit QML failed to load one Qt Quick window")
    return app, engine, bridge


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--trace", help="write the JSON-lines trace here on exit")
    args, rest = parser.parse_known_args()
    app, engine, bridge = build([sys.argv[0], *rest])
    code = app.exec()
    if args.trace:
        out = Path(os.environ.get("BUILD_WORKING_DIRECTORY", "."), args.trace)
        out.write_text(bridge.cabin.trace())
        print("trace written to", out)
    del engine
    return code


if __name__ == "__main__":
    sys.exit(main())
