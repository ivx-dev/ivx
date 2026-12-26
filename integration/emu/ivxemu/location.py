"""ivxemu.location: the Location page of the emulator's window, as Android's emulator has one: where the car is, a place to go to, the
way there, and the drive played. The place is searched for, clicked on the map, or the one that the guest's Navigation goes to.

A screen for ivxemu.maps (names, ways, the map), ivxemu.journey (the drive, the guest's Navigation) and ivxemu.mapview.
"""
import os
import pathlib
import re

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QProgressBar, QPushButton, QToolButton, QVBoxLayout, QWidget)

from . import drive, maps
from .journey import PACES
from .mapview import MapView


def length(metres):
    return f"{metres / 1000:.1f} km" if metres >= 1000 else f"{metres:.0f} m"


def lasting(seconds):
    minutes = round(seconds / 60)
    return f"{minutes // 60} h {minutes % 60:02d} min" if minutes >= 60 else f"{minutes} min" if minutes else f"{seconds:.0f} s"


class LocationPage(QWidget):
    def __init__(self, away, journey, navigation, image, icon):
        """away(fn, then, failed): fn in another thread, its result or its words here. image: the maps' disk, "": none."""
        super().__init__()
        self.away, self.journey, self.navigation, self.image = away, journey, navigation, image
        self.maps = self.to = self.route = None
        self.asked = 0                       # the newest question: a late answer to another is not wanted
        lay = QHBoxLayout(self)
        self.map = MapView()
        self.map.chosen.connect(self.clicked)
        lay.addWidget(self.map, 1)
        side = QWidget()
        side.setFixedWidth(330)
        lay.addWidget(side)
        col = QVBoxLayout(side)
        col.setContentsMargins(0, 0, 0, 0)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Where to? A town, a street, a place")
        self.search.setClearButtonEnabled(True)
        self.search.returnPressed.connect(self.look)
        self.waits = QTimer(self)
        self.waits.setSingleShot(True)
        self.waits.timeout.connect(self.look)
        self.search.textEdited.connect(lambda: self.waits.start(350))
        col.addWidget(self.search)
        self.found = QListWidget()
        self.found.setMinimumHeight(120)
        self.found.itemClicked.connect(lambda item: self.go(item.data(Qt.UserRole)))
        self.found.itemActivated.connect(lambda item: self.go(item.data(Qt.UserRole)))
        col.addWidget(self.found, 1)
        self.from_car = QPushButton("The route that Navigation has now")
        self.from_car.setToolTip("where the car's Navigation guides to, from where the car is")
        self.from_car.clicked.connect(self.take)
        col.addWidget(self.from_car)

        self.what = QLabel("No route yet. Search, or click on the map.")
        self.what.setWordWrap(True)
        self.what.setMinimumHeight(52)
        col.addWidget(self.what)
        files = QHBoxLayout()
        self.load_, self.save_, self.put_ = QPushButton("Load GPX/KML…"), QPushButton("Save GPX…"), QPushButton("Car there")
        self.put_.setToolTip("puts the car at the chosen place at once, without a drive")
        for b, fn in ((self.load_, self.load), (self.save_, self.save), (self.put_, self.jump)):
            b.clicked.connect(lambda _=False, fn=fn: fn())
            files.addWidget(b)
        col.addLayout(files)
        self.kmh = QDoubleSpinBox()
        self.kmh.setRange(5, 200)
        self.kmh.setValue(50)
        self.kmh.setSuffix(" km/h, for a file without times")
        self.kmh.hide()
        self.kmh.valueChanged.connect(lambda: self.show_file())
        col.addWidget(self.kmh)

        self.guide = QCheckBox("Navigation in the car guides there")
        self.guide.setChecked(True)
        self.guide.setToolTip("At Play the car's Navigation is given the place too. Without it the car only drives.")
        col.addWidget(self.guide)
        row = QHBoxLayout()
        self.play_, self.pause_, self.stop_ = QToolButton(), QToolButton(), QToolButton()
        for b, name, tip, fn in ((self.play_, "play_arrow", "Play the drive", self.play), (self.pause_, "pause", "Pause: the car's signals stay as they are", self.pause),
                                 (self.stop_, "stop", "Stop: the car stands where it is", self.stop)):
            b.setIcon(icon(name))
            b.setIconSize(QSize(28, 28))
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.clicked.connect(lambda _=False, fn=fn: fn())
            row.addWidget(b)
        self.pace = QComboBox()
        for n in PACES:
            self.pace.addItem(f"x{n}", n)
        self.pace.setToolTip("so many times faster than a car")
        self.pace.currentIndexChanged.connect(lambda: self.journey.pace(self.pace.currentData()))
        self.repeat = QToolButton()
        self.repeat.setIcon(icon("repeat"))
        self.repeat.setIconSize(QSize(22, 22))
        self.repeat.setCheckable(True)
        self.repeat.setToolTip("Again from the start when it is over")
        self.repeat.toggled.connect(lambda on: setattr(self.journey, "repeat", on))
        row.addWidget(self.pace)
        row.addWidget(self.repeat)
        row.addStretch(1)
        col.addLayout(row)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setMaximumHeight(8)
        col.addWidget(self.bar)
        self.now = QLabel("")
        self.now.setWordWrap(True)
        self.now.setMinimumHeight(52)
        col.addWidget(self.now)
        self.car = QLabel("")
        self.car.setAlignment(Qt.AlignCenter)
        self.car.setMinimumHeight(30)
        col.addWidget(self.car)

        self.corner = QWidget(self.map)
        grid = QGridLayout(self.corner)
        grid.setContentsMargins(8, 8, 0, 0)
        for i, (text, tip, fn) in enumerate((("+", "nearer", lambda: self.map.zoom_by(1)), ("−", "farther", lambda: self.map.zoom_by(-1)),
                                             ("", "to the car, and with it", self.map.follow))):
            b = QToolButton()
            b.setText(text)
            b.setToolTip(tip)
            b.setFixedSize(30, 30)
            if not text:
                b.setIcon(icon("my_location"))
            b.clicked.connect(lambda _=False, fn=fn: fn())
            grid.addWidget(b, i, 0)
        self.corner.adjustSize()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.show_now)
        self.timer.start(250)
        self.opened = False
        self.show_now()

    # ---- the maps
    def showEvent(self, e):
        super().showEvent(e)
        self.open()

    def open(self):
        if self.opened:
            return
        self.opened = True
        if not self.image:
            self.map.say("This guest has no maps (demo start --maps FILE). A drive can be loaded from a GPX or KML file.")
            self.search.setEnabled(False)
            return
        self.map.say("The maps are made ready …")
        self.away(lambda: maps.Maps(self.image), self.have, lambda why: self.map.say(f"No maps: {why}"))

    def have(self, m):
        self.maps = m
        self.map.open(m)
        at = self.journey.where()
        if at and not self.route:
            self.map.show_car(at)
            self.map.follow()

    # ---- where to
    def look(self):
        text = self.search.text().strip()
        if not self.maps or len(text) < 2:
            self.found.clear()
            return
        self.asked += 1
        mine, near = self.asked, self.journey.where()

        def show(places):
            if mine != self.asked:
                return
            self.found.clear()
            for p in places:
                item = QListWidgetItem(p.name + (f"\n{p.where}" if p.where else ""))
                item.setData(Qt.UserRole, p)
                self.found.addItem(item)
            if not places:
                self.found.addItem("nothing of that name")
        self.away(lambda: self.maps.find(text, near), show, self.said)

    def clicked(self, lat, lon):
        if not self.journey.playing():
            self.go(maps.Place("the place on the map", "", lat, lon))

    def take(self):
        def got(place):
            if place:
                self.go(place)
            else:
                self.said("Navigation in the car guides nowhere now.")
        self.away(self.navigation.going, got, self.said)

    def go(self, place):
        """The way from the car to there is worked out and shown."""
        if place is None:
            return
        if self.journey.playing():
            return self.said("The car drives: stop it first.")
        start = self.journey.where()
        self.to, self.route = place, None
        self.map.show_destination((place.lat, place.lon))
        if not self.maps or not start:
            return self.said("There are no maps to find a way with." if not self.maps else "The car is nowhere yet: is the guest running?")
        self.said(f"{place.name}: the way is worked out …")
        self.asked += 1
        mine = self.asked

        def have(route):
            if mine == self.asked and not self.journey.playing():
                self.put(route.points, place.name)
                self.said(f"To <b>{escaped(place.name)}</b>: {length(route.metres)}, {lasting(route.points[-1].time)}")
        self.away(lambda: self.maps.route(start, place), have, lambda why: mine == self.asked and self.said(why))

    def put(self, points, name):
        self.points, self.route = points, drive.panels_line(points, self.kmh.value())
        self.journey.put(self.route, name)
        self.map.show_route([p.place for p in points])
        self.map.show_destination(points[-1].place)
        self.kmh.hide()
        self.guide.setChecked(True)

    def jump(self):
        if not self.to:
            return self.said("Choose a place first.")
        at = self.to.lat, self.to.lon

        def there(_):
            self.route = None                # it began where the car was
            self.map.show_route([])
            self.map.show_place(*at, 15)
            self.said("The car stands there. Where to?")
        self.away(lambda: self.journey.place(*at), there, self.said)

    # ---- files
    def load(self, path=""):
        path = path or QFileDialog.getOpenFileName(self, "A drive", os.path.expanduser("~"), "Drives (*.gpx *.kml)")[0]
        if not path:
            return
        try:
            points = drive.read_points(path)
            self.file = pathlib.Path(path).name
            self.put(points, self.file)
        except drive.Refused as e:
            return self.said(str(e))
        self.to = maps.Place(self.file, "", *points[-1].place)
        self.guide.setChecked(False)         # a drive of somebody's is not the way that Navigation would take
        self.kmh.setVisible(any(p.time is None for p in points))
        self.show_file()

    def show_file(self):
        if self.route and not self.journey.playing():
            self.route = drive.panels_line(self.points, self.kmh.value())
            self.journey.put(self.route, self.file)
            self.said(f"<b>{escaped(self.file)}</b>: {length(self.route.m[-1])}, {lasting(self.route.t[-1])}")

    def save(self, path=""):
        if not self.route:
            return self.said("There is no route to save yet.")
        name = re.sub(r"[^\w-]+", "-", self.journey.name).strip("-") or "route"
        path = path or QFileDialog.getSaveFileName(self, "Save the route", os.path.expanduser(f"~/{name}.gpx"), "GPX (*.gpx)")[0]
        if not path:
            return
        path = path if path.lower().endswith(".gpx") else path + ".gpx"
        points = [drive.Point(p.lat, p.lon, p.ele, t) for p, t in zip(self.route.points, self.route.t)]
        try:
            pathlib.Path(path).write_text(maps.gpx(points, self.journey.name), encoding="utf-8")
        except OSError as e:
            return self.said(f"Not saved: {e.strerror}")
        self.said(f"Saved: {escaped(path)}")

    # ---- the drive
    def play(self):
        if self.journey.status()["state"] == "paused":
            return self.journey.pause(False)
        if self.journey.playing():
            return
        if not self.route:
            return self.said("Choose where to first.")
        rate, again, to = self.pace.currentData(), self.repeat.isChecked(), self.to
        self.map.follow()

        def begin():
            words = ""
            if self.guide.isChecked() and to:
                try:
                    self.journey.place(*self.route.points[0].place, self.route.heading(0))     # or it would be guided from elsewhere
                    self.navigation.guide(to)
                except Exception as e:  # noqa: BLE001 - the car drives all the same
                    words = str(e)
            self.journey.play(rate, again)
            return words
        self.play_.setEnabled(False)
        self.began = True
        if self.guide.isChecked():
            self.now.setText("Navigation in the car is given the place …")

        def ended(words):
            self.began = False
            if words:
                self.said(words)
        self.away(begin, ended, ended)

    began = False

    def pause(self):
        self.journey.pause(self.journey.status()["state"] != "paused")

    def stop(self):
        self.journey.stop()

    # ---- what is so
    def said(self, words):
        self.what.setText(words)

    def show_now(self):
        s, playing = self.journey.status(), self.journey.playing()
        busy = playing or self.began
        for w in (self.search, self.found, self.from_car, self.load_, self.put_, self.kmh, self.guide):
            w.setEnabled(not busy and (w is not self.search or bool(self.image)))
        self.play_.setEnabled(bool(self.route) and (not busy or s["state"] == "paused"))
        self.pause_.setEnabled(playing)
        self.stop_.setEnabled(playing)
        self.save_.setEnabled(bool(self.route))
        self.bar.setValue(round(100 * s["m"] / s["of"]) if playing and s["of"] else 0)
        if playing:
            words = {"starting": "It sets out …", "playing": "It drives", "standing": "It stands on the way", "paused": "Held, with its speed"}.get(s["state"], "")
            self.now.setText(f"{words}: {length(s['m'])} of {length(s['of'])}, {s['kmh']:.0f} km/h\nof the drive {lasting(s['t'])} of {lasting(s['seconds'])}")
        elif s["state"] == "over" and not self.began:
            self.now.setText(f"It stopped: {s['why']}" if s["why"] else "The drive is over.")
        driving = s["car"] == "driving"
        self.car.setText({"driving": "DRIVING - no typing in the car", "parked": "PARKED - the car lets you type", "ready": "READY - standing, not parked"}
                         .get(s["car"], "what the car is told is not known"))
        self.car.setStyleSheet(f"border-radius: 4px; color: white; background: {'#b3541e' if driving else '#1f8a70' if s['car'] == 'parked' else '#6d7880'};")
        at = self.journey.where()
        if at:
            self.map.show_car(at, self.journey.heading())


def escaped(text):
    return text.replace("&", "&amp;").replace("<", "&lt;")
