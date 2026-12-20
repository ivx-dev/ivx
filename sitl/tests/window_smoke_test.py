"""Window smoke check: the cockpit QML loads and reacts to virtual encoder input.

Runs offscreen by default. Set QT_QPA_PLATFORM=xcb and DISPLAY through
--test_env to run the same check on a desktop or under Xvfb.
"""
import os
from pathlib import Path
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.environ["QT_QPA_PLATFORM"] == "offscreen":
    os.environ.setdefault("QT_QUICK_BACKEND", "software")

from PySide6.QtCore import QObject, QPoint, QPointF, Qt
from PySide6.QtGui import QGuiApplication, QWheelEvent
from PySide6.QtTest import QTest

from ivx_cockpit.main import build


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app, cls.engine, cls.sim = build(face_ms=40, provider_ms=40, idle_ms=120)
        cls.win = cls.engine.rootObjects()[0]
        cls.win.show()
        QTest.qWaitForWindowExposed(cls.win)

    @classmethod
    def tearDownClass(cls):
        cls.win.close()
        del cls.engine  # QML first, while the bridge it binds to is alive

    def until(self, check, timeout_ms=3000):
        """Poll the event loop until check() holds; fixture timers are wall-clock."""
        waited = 0
        while not check() and waited < timeout_ms:
            QTest.qWait(10)
            waited += 10
        self.assertTrue(check(), self.sim.cabin.trace())

    def text(self, name):
        item = self.win.findChild(QObject, name)
        self.assertIsNotNone(item, name)
        return item.property("text")

    def wheel(self, x, y, notches):
        pos = QPointF(x, y)
        event = QWheelEvent(pos, QPointF(self.win.mapToGlobal(QPoint(x, y))), QPoint(),
                            QPoint(0, 120 * notches), Qt.NoButton, Qt.NoModifier,
                            Qt.NoScrollPhase, False)
        QGuiApplication.sendEvent(self.win, event)

    def shot(self, name):
        out = os.environ.get("TEST_UNDECLARED_OUTPUTS_DIR")
        image = self.win.grabWindow()
        self.assertFalse(image.isNull())
        self.assertEqual((image.width(), image.height()), (1280, 780))
        if out:
            image.save(str(Path(out, name)))

    def tearDown(self):
        print(self.sim.cabin.trace())  # evidence in test.log

    def test_cockpit(self):
        QTest.qWait(50)
        self.assertEqual(self.text("confirmedFrequency"), "100.9 MHz")
        self.assertIn("FM radio", self.text("foreground"))
        self.shot("01-start.png")

        # Left dial: no binding, visible probe through keys, wheel and press.
        QTest.keyClick(self.win, Qt.Key_D)
        self.wheel(150, 550, -1)
        QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, QPoint(150, 550))
        self.assertEqual(self.sim.view["leftPressed"], True)
        QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, QPoint(150, 550))
        self.assertEqual(self.sim.view["counts"]["probe"], 2)
        self.assertEqual(self.text("leftMode"), "Σ 0")

        # Right dial held: FM step, request navigation mid-gesture, keep FM.
        QTest.keyPress(self.win, Qt.Key_K)
        self.wheel(1130, 550, 1)
        self.until(lambda: self.text("confirmedFrequency") == "101.1 MHz")
        QTest.keyClick(self.win, Qt.Key_N)
        QTest.keyClick(self.win, Qt.Key_L)
        self.until(lambda: self.text("confirmedFrequency") == "101.3 MHz")
        self.assertEqual(self.sim.view["deferredRevision"], 42)
        self.shot("02-held-fm-deferred-map.png")

        # Delay the next turn, end the gesture; the face applies with the cut.
        QTest.keyClick(self.win, Qt.Key_T)
        QTest.keyClick(self.win, Qt.Key_L)
        QTest.keyRelease(self.win, Qt.Key_K)
        self.until(lambda: self.text("rightMode") == "ZOOM")
        self.assertIn("Navigation", self.text("foreground"))
        QTest.keyClick(self.win, Qt.Key_T)
        QTest.keyClick(self.win, Qt.Key_G)
        self.assertEqual(self.sim.view["counts"]["zoom"], 0)
        QTest.keyClick(self.win, Qt.Key_L)
        self.assertEqual(self.sim.view["counts"]["zoom"], 1)
        self.assertEqual(self.sim.view["counts"]["tune"], 2)
        self.assertIn("zoom level 1", self.text("zoomLevel"))
        self.shot("03-map-zoom-after-cut.png")

        # Reset, then an acknowledgement without effect.
        QTest.keyClick(self.win, Qt.Key_Backspace)
        self.assertEqual(self.sim.view["counts"]["tune"], 0)
        QTest.keyClick(self.win, Qt.Key_3)
        QTest.keyClick(self.win, Qt.Key_L)
        self.until(lambda: "ACKNOWLEDGED" in self.text("requestPhase"))
        self.assertEqual(self.text("confirmedFrequency"), "100.9 MHz")
        self.shot("04-ack-without-effect.png")
        QTest.keyClick(self.win, Qt.Key_V)
        self.assertIn("UNCONFIRMED", self.text("requestPhase"))
        self.assertEqual(self.text("confirmedFrequency"), "— unknown —")
        self.shot("05-expired-unknown.png")


if __name__ == "__main__":
    unittest.main(verbosity=2)
