"""The emulator's window without a guest: its link to the screen against an RFB server that is played here, the keys, and, where
PySide6 and gRPC are, the window itself on no display. CONTROLs are said where they are."""
import os
import pathlib
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

EMU = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(EMU))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ivxemu import demo, drive, keys, rfb, vm  # noqa: E402

try:
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QToolButton
    from ivxemu import service, window
except ImportError:
    window = None


def until(true, seconds=5):
    end = time.monotonic() + seconds
    while not true():
        if time.monotonic() > end:
            return False
        time.sleep(0.01)
    return True


class Server:
    """As much of QEMU's VNC server as the window meets: a screen of 8 by 4, then what a test sends."""
    def __init__(self, path, password=False):
        self.listener = socket.socket(socket.AF_UNIX)
        self.listener.bind(path)
        self.listener.listen()
        self.got, self.password, self.conn = b"", password, None
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        c, _ = self.listener.accept()
        f = c.makefile("rb")
        c.sendall(b"RFB 003.008\n")
        f.read(12)
        c.sendall(b"\1\2" if self.password else b"\1\1")
        if self.password:
            return
        f.read(1)
        c.sendall(b"\0\0\0\0")
        f.read(1)
        c.sendall(struct.pack(">HH16xI", 8, 4, 4) + b"QEMU")
        self.format, self.encodings = f.read(20), f.read(4 + 3 * 4)
        self.conn = c
        while (more := c.recv(4096)):
            self.got += more

    def rect(self, x, y, w, h, kind=0, data=b""):
        self.conn.sendall(struct.pack(">BxHHHHHi", 0, 1, x, y, w, h, kind) + data)

    def close(self):
        for s in (self.conn, self.listener):
            if s:
                s.close()


class Link(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = tmp.name + "/screen.sock"

    def link(self, **kw):
        server = Server(self.path, **kw)
        self.addCleanup(server.close)
        self.sizes, self.boxes, self.closed = [], [], []
        r = rfb.Rfb(self.path, lambda w, h: self.sizes.append((w, h)), self.boxes.append, self.closed.append).start()
        self.addCleanup(r.close)
        return server, r

    def test_a_piece_goes_where_it_belongs_and_a_new_size_is_a_new_picture(self):
        server, r = self.link()
        self.assertTrue(until(lambda: self.sizes and server.conn))
        red = b"\0\0\xff\0"
        server.rect(2, 1, 3, 2, data=red * 6)
        self.assertTrue(until(lambda: self.boxes))
        self.assertEqual((self.boxes, self.sizes, r.frames), ([(2, 1, 3, 2)], [(8, 4)], 1))
        at = lambda x, y: bytes(r.pixels[(y * r.width + x) * 4:][:4])
        self.assertEqual([at(x, 1) == red for x in range(8)], [2 <= x < 5 for x in range(8)])
        self.assertEqual([at(3, y) == red for y in range(4)], [False, True, True, False])
        server.rect(0, 0, 16, 2, rfb.DESKTOP_SIZE)
        self.assertTrue(until(lambda: len(self.sizes) == 2))
        self.assertEqual((r.width, r.height, len(r.pixels)), (16, 2, 128))
        # A whole picture is asked for after a new size (the byte after the message's number), else only what changed.
        self.assertTrue(until(lambda: server.got.endswith(struct.pack(">BB4H", 3, 0, 0, 0, 16, 2))))
        self.assertIn(struct.pack(">BB4H", 3, 1, 0, 0, 8, 4), server.got)

    def test_a_hand_and_a_key(self):
        server, r = self.link()
        self.assertTrue(until(lambda: self.sizes and server.conn))
        self.assertFalse(r.key(0x1e, True))          # CONTROL: a server that does not know a key's number is told none
        server.rect(0, 0, 0, 0, rfb.QEMU_KEYS)
        self.assertTrue(until(lambda: r.keys_by_number))
        r.pointer(5, 99, rfb.LEFT)                   # outside of the screen: at its edge
        r.key(0x1e, True)
        self.assertTrue(until(lambda: server.got.endswith(struct.pack(">BBHII", 255, 0, 1, 0, 0x1e))))
        self.assertIn(struct.pack(">BBHH", 5, 1, 5, 3), server.got)

    def test_a_link_that_ends_is_said_once(self):
        server, r = self.link()
        self.assertTrue(until(lambda: self.sizes and server.conn))
        server.conn.shutdown(socket.SHUT_RDWR)
        self.assertTrue(until(lambda: self.closed))
        self.assertEqual(len(self.closed), 1)
        self.assertFalse(r.pointer(1, 1))

    def test_a_password_is_not_guessed(self):
        self.link(password=True)
        self.assertTrue(until(lambda: self.closed))
        self.assertIn("password", self.closed[0])


class Keys(unittest.TestCase):
    def test_numbers(self):
        """Against Linux's own table where this machine has it (input-event-codes.h says the codes, atkbd's set 1 the numbers)."""
        for code, number in ((1, 0x01), (30, 0x1e), (59, 0x3b), (65, 0x41), (87, 0x57), (28, 0x1c), (105, 0xcb), (103, 0xc8), (97, 0x9d)):
            self.assertEqual(keys.from_scancode(code + 8), number)
        self.assertIsNone(keys.from_scancode(8 + 240))
        self.assertIsNone(keys.from_scancode(8))
        self.assertEqual([keys.from_character(c) for c in "aA1!z/ "], [(0x1e, False), (0x1e, True), (2, False), (2, True),
                                                                      (0x2c, False), (0x35, False), (0x39, False)])
        self.assertIsNone(keys.from_character("ș"))
        self.assertEqual((keys.F[1], keys.F[7], keys.F[10], keys.F[11]), (0x3b, 0x41, 0x44, 0x57))


class Guest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run_dir = pathlib.Path(tmp.name) / "run"
        self.run_dir.mkdir()

    def test_the_picture_is_on_a_file_and_on_no_port(self):
        line = " ".join(vm.Vm(demo.config("/images/x.wic.vmdk", run=self.run_dir), None).command_line())
        self.assertIn(f"-vnc unix:{self.run_dir}/screen.sock", line)
        self.assertIn(f"-qmp unix:{self.run_dir}/window-qmp.sock,server,nowait", line)
        self.assertNotIn("-vnc", " ".join(vm.Vm(vm.VmConfig(), None).command_line()))       # CONTROL: the rig's guests

    def test_no_gl_the_processor_draws_and_the_window_still_has_the_picture(self):
        """--no-gl: virtio-vga and no egl-headless, where the host's virglrenderer refuses the guest's GL (Ubuntu 24.04's 1.0.0)."""
        line = " ".join(vm.Vm(demo.config("/images/x.wic.vmdk", run=self.run_dir, no_gl=True, cpus=6), None).command_line())
        self.assertIn("-device virtio-vga,xres=", line)
        self.assertNotIn("virtio-vga-gl", line)
        self.assertNotIn("egl-headless", line)
        self.assertIn("-display none", line)
        self.assertIn(f"-vnc unix:{self.run_dir}/screen.sock", line)              # the window is drawn all the same
        self.assertIn("-smp 6 ", line)
        line = " ".join(vm.Vm(demo.config("/images/x.wic.vmdk", run=self.run_dir), None).command_line())
        self.assertIn("-device virtio-vga-gl,", line)                              # CONTROL: the default keeps the graphics card
        self.assertIn("-display egl-headless", line)
        self.assertIn("-smp 4 ", line)

    def test_no_gl_and_cpus_from_the_command_line(self):
        seen = {}

        def config(*a, **kw):
            seen.update(kw)
            raise RuntimeError("seen enough")
        with mock.patch.object(demo, "config", config), mock.patch.object(demo, "owners", return_value=False), \
                mock.patch.object(demo, "running", return_value=False), mock.patch.object(demo, "maps_disk", return_value=""), \
                mock.patch.object(demo, "wanted", return_value=("/images/x.wic.vmdk", "", "", [])), mock.patch("sys.stderr"), mock.patch("sys.stdout"):
            demo.main(["start", "--no-gl", "--cpus", "6"])
            self.assertEqual((True, 6), (seen.get("no_gl"), seen.get("cpus")))
            demo.main(["start"])
            self.assertEqual((False, 4), (seen.get("no_gl"), seen.get("cpus")))      # CONTROL: as before

    def test_a_window_that_comes_later_knows_how_the_guest_was_started(self):
        self.assertEqual(demo.as_started(self.run_dir).image, "")            # one from before that was written
        cfg = demo.config("/images/x.wic.vmdk", run=self.run_dir, maps="/maps/m.img", sound=True)
        with mock.patch.object(demo, "wait", side_effect=RuntimeError("seen enough")), mock.patch.object(demo, "kvm_problem", return_value=""), \
                mock.patch.object(demo.os.path, "exists", return_value=True), mock.patch.object(demo, "end_guest", lambda run: None):
            with self.assertRaisesRegex(RuntimeError, "seen enough"):
                cfg.ssh_port = 1
                demo.start(cfg, mock.Mock(proc=mock.Mock(pid=2 ** 22 + 1)), lambda text: None)
        self.assertEqual(demo.as_started(self.run_dir), cfg)

    def test_another_process_with_the_number_is_not_the_window(self):
        (self.run_dir / "window.pid").write_text(str(os.getpid()))
        self.assertEqual(demo.window_pid(self.run_dir), 0)
        with mock.patch.object(demo.os, "kill", side_effect=AssertionError("killed another process")):
            demo.stop(self.run_dir)

    def test_stop_ends_the_window_too(self):
        window = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "ivxemu.window"])
        self.addCleanup(window.kill)
        threading.Thread(target=window.wait, daemon=True).start()
        (self.run_dir / "window.pid").write_text(str(window.pid))
        self.assertEqual(demo.window_pid(self.run_dir), window.pid)
        demo.stop(self.run_dir)
        self.assertFalse(self.run_dir.exists())
        self.assertTrue(until(lambda: window.poll() is not None))

    def test_a_guest_of_another_process_is_seen_to_end(self):
        other = subprocess.Popen(["sleep", "60"])
        seen = vm.Adopted(other.pid)
        self.assertIsNone(seen.poll())
        with self.assertRaises(subprocess.TimeoutExpired):
            seen.wait(0.1)
        other.kill()
        self.assertTrue(until(lambda: seen.poll() == 0))     # also before its parent has asked for it
        other.wait()

    def test_a_window_with_nothing_to_draw_on_is_not_begun(self):
        with mock.patch.dict(os.environ, clear=True), mock.patch.object(demo.subprocess, "Popen", side_effect=AssertionError("begun")):
            with self.assertRaisesRegex(RuntimeError, "--headless"):
                demo.open_window(demo.config("/images/x.wic.vmdk", run=self.run_dir))


@unittest.skipUnless(window, "PySide6 and gRPC are not here (requirements.txt)")
class TheWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = demo.config("/images/x.wic.vmdk", run=pathlib.Path(tmp.name) / "run")
        cfg.ssh_port = 1                    # nobody's
        self.window = window.Window(cfg)
        self.window.looks.stop()
        self.window.emu.vm.state = "running"                                    # as if a guest ran
        self.window.status(service.pb.Status(state=service.pb.VM_RUNNING))
        self.window.ext.status_listeners.clear()
        self.window.resize(self.window.sizeHint())
        self.window.show()
        self.told = []
        self.window.emu.vm.key = lambda key, down: down and self.told.append(key)
        for dial in self.window.emu.dials.values():
            dial.press_keys = self.window.emu.vm.key
        self.app.processEvents()

    def tearDown(self):
        self.window.server.stop(None)
        with mock.patch.object(QApplication, "quit"):
            self.window.close()

    def keys(self, *wanted):
        ok = until(lambda: (self.app.processEvents(), len(self.told) >= len(wanted))[1])
        time.sleep(0.1)
        self.assertTrue(ok, self.told)
        self.assertEqual(self.told, list(wanted))
        self.told.clear()

    def test_all_of_the_toolbar_is_seen_at_the_height_of_the_screen(self):
        """What was wrong before: 504 pixels of toolbar beside a screen of 400, the second dial at the lower edge."""
        self.assertEqual((self.window.height(), self.window.screen_.width()), (400, 1280))
        bar = self.window.toolbar
        self.assertLessEqual(bar.minimumSizeHint().height(), 400)
        for w in (*bar.dials.values(), *bar.findChildren(QToolButton)):
            self.assertTrue(w.isVisible())
            self.assertTrue(bar.rect().contains(w.geometry()), w.accessibleName())

    def test_no_button_takes_the_keyboard(self):
        screen, bar = self.window.screen_, self.window.toolbar
        self.window.activateWindow()
        screen.setFocus()
        self.assertTrue(until(lambda: (self.app.processEvents(), self.app.focusWidget() is screen)[1]))
        for b in bar.findChildren(QToolButton):
            self.assertEqual(b.focusPolicy(), Qt.NoFocus)
        for b in (bar.louder, bar.larger, *bar.moves["right"], *bar.dials.values()):
            QTest.mouseClick(b, Qt.LeftButton)
            self.assertIs(self.app.focusWidget(), screen)

    def test_a_dial_by_buttons_by_wheel_by_click_and_by_dragging(self):
        bar = self.window.toolbar
        for side, (back, press, forward) in (("left", ("f1", "f2", "f3")), ("right", ("f5", "f6", "f7"))):
            for button, key in zip(bar.moves[side], (back, press, forward)):
                QTest.mouseClick(button, Qt.LeftButton)
                self.keys(key)
            dial = bar.dials[side]
            QTest.mouseClick(dial, Qt.LeftButton)
            self.keys(press)
            for turn, key in ((240, forward), (-120, back)):
                self.app.sendEvent(dial, QWheelEvent(QPointF(40, 40), QPointF(40, 40), QPoint(), QPoint(0, turn), Qt.NoButton,
                                                     Qt.NoModifier, Qt.NoScrollPhase, False))
                self.keys(*[key] * (abs(turn) // 120))
            top, side_ = QPoint(41, 8), QPoint(74, 41)       # a quarter of a turn, 90 degrees of 15 each
            turned = []
            dial.turned.connect(turned.append)
            QTest.mousePress(dial, Qt.LeftButton, Qt.NoModifier, top)
            for at in (QPoint(53, 10), QPoint(65, 18), QPoint(72, 29), side_):
                QTest.mouseMove(dial, at)
            QTest.mouseRelease(dial, Qt.LeftButton, Qt.NoModifier, side_)
            self.assertIn(sum(turned), (5, 6))
            self.keys(*[forward] * sum(turned))              # and no press at its end

    def test_no_page_that_the_guest_has_nothing_for(self):
        """The image has no CAN mapper, and QEMU 6.2 saves no snapshot of a guest with virgl: both were there and answered with an error."""
        names = [self.window.ext.pages.names.item(i).text() for i in range(self.window.ext.pages.names.count())]
        self.assertNotIn("CAN mapper", names)
        self.assertEqual(names[:2] + names[-1:], ["Location", "Car data", "Trace"])
        self.assertTrue(self.window.ext.vm_page.snap.parentWidget().isHidden())

    def test_the_trace_filter_is_for_what_came_already_too(self):
        trace = self.window.ext.trace
        trace.clear()
        for source in ("serial", "dial.left", "vm"):
            trace.add(service.pb.Event(source=source, kind="k", detail_json="{}"))
        shown = lambda: [line.split()[1] for line in trace.out.toPlainText().splitlines()]
        trace.filter.setText("dial")
        self.assertEqual(shown(), ["dial.left"])
        trace.filter.clear()
        trace.hide_serial.setChecked(True)
        self.assertEqual(shown(), ["dial.left", "vm"])

    def test_volume_and_the_panes_size(self):
        bar = self.window.toolbar
        for button, key in ((bar.quieter, "f1"), (bar.louder, "f3"), (bar.smaller, "f8"), (bar.larger, "f9")):
            QTest.mouseClick(button, Qt.LeftButton)
            self.keys(key)

    def test_the_mouse_and_the_typing_reach_the_guest(self):
        said = []
        screen = self.window.screen_
        screen.rfb = mock.Mock(pointer=lambda *a: said.append(a), key=lambda *a: said.append(a))
        screen.rfb.lock = threading.Lock()
        screen.image = window.QImage(1280, 400, window.QImage.Format_RGB32)
        QTest.mousePress(screen, Qt.LeftButton, Qt.NoModifier, QPoint(100, 50))
        QTest.mouseRelease(screen, Qt.LeftButton, Qt.NoModifier, QPoint(110, 50))
        self.assertEqual(said, [(100, 50, 1), (110, 50, 0)])
        said.clear()
        self.window.resize(2560 + window.Toolbar.WIDTH, 800)        # twice as large: the same place of the guest
        self.app.processEvents()
        QTest.mousePress(screen, Qt.RightButton, Qt.NoModifier, QPoint(200, 100))
        self.assertEqual(said, [(100, 50, 4)])
        said.clear()
        QTest.keyClick(screen, Qt.Key_A)
        self.assertEqual(said, [(0x1e, True), (0x1e, False)])
        said.clear()
        QTest.keyPress(screen, Qt.Key_B)
        screen.clearFocus()                                         # a held key is let go when the keyboard goes elsewhere
        QApplication.sendEvent(screen, window.QEvent(window.QEvent.FocusOut)) if (0x30, False) not in said else None
        self.assertEqual(said, [(0x30, True), (0x30, False)])
        screen.rfb = screen.image = None

    def test_the_car_stands_in_the_centre_of_cluj_at_first(self):
        wants = self.window.emu.gateway.desired_vss
        self.assertEqual((wants[drive.LAT], wants[drive.LON], wants[drive.SPEED], wants[drive.MOVING]), (46.7694, 23.5899, 0.0, False))

    def test_the_databroker_of_a_guest_that_runs_is_found(self):
        self.window.cfg.forwards = {40123: 55555}
        self.assertEqual(window.databroker_port("\0".join(self.window.emu.vm.command_line())), 40123)
        self.window.cfg.forwards = {}
        self.assertEqual(window.databroker_port("\0".join(self.window.emu.vm.command_line())), 0)

    def test_the_extended_controls_are_of_this_process(self):
        QTest.mouseClick(self.window.toolbar.more, Qt.LeftButton)
        self.assertTrue(self.window.ext.isVisible())
        pages = self.window.ext.pages
        self.assertEqual((pages.names.item(0).text(), pages.stack.currentWidget()), ("Location", self.window.ext.location))
        self.assertTrue(pages.open("vss"))
        self.assertEqual(type(pages.stack.currentWidget()).__name__, "VssPage")
        self.assertFalse(pages.open("nothing of that name"))

    def test_a_car_that_a_drive_left_driving_stands_when_the_window_has_it(self):
        told = []
        with mock.patch.object(demo, "say_car", lambda cfg, state: told.append(state)):
            for said, then in (("driving", ["parked"]), ("ready", []), ("-", [])):
                with mock.patch.object(demo, "car_said", lambda cfg: said):
                    self.window.car_is()
                self.assertEqual((told, self.window.journey.car), (then, "parked" if then else said))
                told.clear()


if __name__ == "__main__":
    unittest.main()
