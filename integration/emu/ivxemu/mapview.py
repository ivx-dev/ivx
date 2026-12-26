"""ivxemu.mapview: the Location page's map. Drawn here of the maps' vector tiles (ivxemu.maps), plainly: roads, water, green, names.
The wheel and + and - zoom, dragging moves it, a click is a place.
"""
import math
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from .maps import CREDIT

SIDE = 512                          # points of a tile on the screen, at its own zoom


def vector_tile():
    """The messages of https://github.com/mapbox/vector-tile-spec 2.1, the fields that are used here."""
    f = descriptor_pb2.FileDescriptorProto(name="ivxemu/tile.proto", package="ivxemu.tile", syntax="proto2")
    F = descriptor_pb2.FieldDescriptorProto
    for name, fields in {
            "Value": [("string_value", 1, F.TYPE_STRING, 0), ("float_value", 2, F.TYPE_FLOAT, 0), ("double_value", 3, F.TYPE_DOUBLE, 0),
                      ("int_value", 4, F.TYPE_INT64, 0), ("uint_value", 5, F.TYPE_UINT64, 0), ("sint_value", 6, F.TYPE_SINT64, 0),
                      ("bool_value", 7, F.TYPE_BOOL, 0)],
            "Feature": [("tags", 2, F.TYPE_UINT32, 2), ("type", 3, F.TYPE_UINT32, 0), ("geometry", 4, F.TYPE_UINT32, 2)],
            "Layer": [("name", 1, F.TYPE_STRING, 0), ("features", 2, "Feature", 1), ("keys", 3, F.TYPE_STRING, 1), ("values", 4, "Value", 1),
                      ("extent", 5, F.TYPE_UINT32, 0)],
            "Tile": [("layers", 3, "Layer", 1)]}.items():
        m = f.message_type.add(name=name)
        for field, number, kind, many in fields:
            one = m.field.add(name=field, number=number, label=F.LABEL_REPEATED if many else F.LABEL_OPTIONAL)
            if isinstance(kind, str):
                one.type, one.type_name = F.TYPE_MESSAGE, f".ivxemu.tile.{kind}"
            else:
                one.type = kind
            if many == 2:
                one.options.packed = True
    pool = descriptor_pool.DescriptorPool()
    pool.Add(f)
    return message_factory.GetMessageClass(pool.FindMessageTypeByName("ivxemu.tile.Tile"))


Tile = vector_tile()

ROADS = {  # the class: (from zoom, width at zoom 14, colour), the least first
    "track": (14, 0.8, "#d8d2c4"), "path": (15, 0.8, "#d8d2c4"), "service": (13, 1.6, "#ffffff"), "minor": (12, 3.0, "#ffffff"),
    "tertiary": (10, 4.0, "#ffffff"), "secondary": (9, 4.6, "#fdf0b8"), "primary": (7, 5.4, "#fbdc93"), "trunk": (5, 6.0, "#f8c77a"),
    "motorway": (4, 6.6, "#f0a35e"), "rail": (11, 1.0, "#b9b9b9")}
GREEN = {"wood": "#cfe3c0", "grass": "#dcebcd", "wetland": "#d3e6dc", "farmland": "#f3efdf"}
TOWNS = {"city": (5, 15, True), "town": (8, 13, True), "village": (11, 12, False), "suburb": (12, 12, False), "hamlet": (13, 11, False),
         "quarter": (13, 11, False), "neighbourhood": (14, 10, False)}


def value(v):
    for name in ("string_value", "int_value", "uint_value", "sint_value", "double_value", "float_value", "bool_value"):
        if v.HasField(name):
            return getattr(v, name)


def rings(geometry, scale):
    """[[(x, y)]] of a feature: its points, lines or rings."""
    out, x, y, i, n = [], 0, 0, 0, len(geometry)
    g = list(geometry)
    while i < n:
        what, times = g[i] & 7, g[i] >> 3
        i += 1
        if what == 7:
            if out and out[-1]:
                out[-1].append(out[-1][0])
            continue
        for _ in range(times):
            a, b = g[i], g[i + 1]
            i += 2
            x += (a >> 1) ^ -(a & 1)
            y += (b >> 1) ^ -(b & 1)
            if what == 1:
                out.append([])
            out[-1].append((x * scale, y * scale))
    return out


class Piece:
    """A tile made ready to be drawn: paths by colour, roads by class, names. Made in another thread."""

    def __init__(self, data):
        self.fills, self.roads, self.names, self.streets = [], {}, [], []
        if not data:
            return
        layers = {l.name: l for l in Tile.FromString(data).layers}
        for name in ("landcover", "landuse", "park", "water"):
            for shapes, tags, _ in self.features(layers.get(name)):
                colour = {"landcover": lambda: GREEN.get(tags.get("class")), "park": lambda: "#d6e8c8", "water": lambda: "#a9cde8",
                          "landuse": lambda: {"residential": "#eae6df", "industrial": "#e6dfe4", "cemetery": "#d9e4cf"}.get(tags.get("class"))}[name]()
                if colour:
                    self.fills.append((QColor(colour), self.path(shapes, True)))
        for shapes, _, _ in self.features(layers.get("waterway")):
            self.roads.setdefault("water", QPainterPath()).addPath(self.path(shapes))
        for shapes, tags, _ in self.features(layers.get("transportation")):
            if tags.get("class") in ROADS:
                self.roads.setdefault(tags["class"], QPainterPath()).addPath(self.path(shapes))
        for shapes, tags, _ in self.features(layers.get("place")):
            if tags.get("class") in TOWNS and tags.get("name"):
                self.names.append((tags.get("rank", 99), tags["class"], tags["name"], shapes[0][0]))
        self.names.sort(key=lambda n: (list(TOWNS).index(n[1]), n[0]))
        for shapes, tags, _ in self.features(layers.get("transportation_name")):
            if tags.get("name"):
                self.streets += [(tags["name"], line) for line in shapes if len(line) > 1]

    @staticmethod
    def features(layer):
        if layer is None:
            return
        values = [value(v) for v in layer.values]
        for f in layer.features:
            yield rings(f.geometry, SIDE / (layer.extent or 4096)), {layer.keys[k]: values[v] for k, v in zip(f.tags[::2], f.tags[1::2])}, f.type

    @staticmethod
    def path(shapes, closed=False):
        p = QPainterPath()
        for s in shapes:
            p.addPolygon(QPolygonF([QPointF(*q) for q in s]))
        return p


def world(lat, lon):
    """On the square of the web's Mercator, 0 to 1."""
    return (lon + 180) / 360, (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2


def earth(x, y):
    return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y)))), x * 360 - 180


class Base:
    """The map without what moves on it, drawn on a picture of its own in another thread: the thread of the window draws the car's
    screen too, and a town takes half a second."""

    def __init__(self, maps, font):
        self.maps, self.font, self.pieces = maps, font, OrderedDict()

    def piece(self, *key):
        if key not in self.pieces:
            try:
                self.pieces[key] = Piece(self.maps.tile(*key))
            except Exception:  # noqa: BLE001 - one that cannot be read is a gap in the map
                self.pieces[key] = Piece(b"")
            while len(self.pieces) > 160:
                self.pieces.popitem(last=False)
        self.pieces.move_to_end(key)
        return self.pieces[key]

    def draw(self, middle, zoom, width, height):
        image = QImage(width, height, QImage.Format_RGB32)
        image.fill(QColor("#f4f1ea"))
        z = max(4, min(14, int(zoom + 0.3)))
        n, s = 2 ** z, SIDE * 2 ** zoom
        left, top = middle[0] - width / 2 / s, middle[1] - height / 2 / s
        shown = [(self.piece(z, x, y), QPointF((x / n - left) * s, (y / n - top) * s), s / n / SIDE)
                 for x in range(max(0, int(left * n)), min(n - 1, int((left + width / s) * n)) + 1)
                 for y in range(max(0, int(top * n)), min(n - 1, int((top + height / s) * n)) + 1)]
        p = QPainter(image)
        p.setRenderHint(QPainter.Antialiasing)
        for piece, corner, k in shown:
            p.save()
            p.translate(corner)
            p.scale(k, k)
            for colour, path in piece.fills:
                p.fillPath(path, colour)
            p.restore()
        wide = 2 ** (0.75 * (zoom - 14))
        for border in (True, False):
            for kind in ("water", *ROADS):
                first, width_, colour = ROADS.get(kind, (8, 1.5, "#a9cde8"))
                if zoom < first or border and (zoom < 12 or kind in ("water", "track", "path", "rail")):
                    continue
                w = max(0.8, width_ * wide)
                pen = QPen(QColor("#c9c2b4") if border else QColor(colour), w + 1.6 if border else w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
                pen.setCosmetic(True)
                p.setPen(pen)
                for piece, corner, k in shown:
                    if kind in piece.roads:
                        p.save()
                        p.translate(corner)
                        p.scale(k, k)
                        p.drawPath(piece.roads[kind])
                        p.restore()
        self.names(p, shown, zoom, QRectF(0, 0, width, height))
        p.end()
        return image

    def names(self, p, shown, zoom, screen):
        taken = []

        def free(box):
            if any(box.intersects(t) for t in taken):
                return False
            taken.append(box)
            return True

        def written(text, at, turned=0.0):
            path = QPainterPath()
            size = QFontMetricsF(p.font())
            path.addText(-size.horizontalAdvance(text) / 2, size.ascent() / 2 - 1, p.font(), text)
            p.save()
            p.translate(at)
            p.rotate(turned)
            p.strokePath(path, QPen(QColor(255, 255, 255, 220), 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.fillPath(path, QColor("#333a40"))
            p.restore()
        for piece, corner, k in shown:
            for _, kind, name, (x, y) in piece.names:
                first, size, bold = TOWNS[kind]
                at = corner + QPointF(x * k, y * k)
                if zoom < first or not screen.contains(at):
                    continue
                font = QFont(self.font.family())
                font.setPixelSize(size)
                font.setBold(bold)
                p.setFont(font)
                w = QFontMetricsF(font).horizontalAdvance(name)
                if free(QRectF(at.x() - w / 2 - 4, at.y() - size, w + 8, 2 * size)):
                    written(name, at)
        if zoom < 14:
            return
        font = QFont(self.font.family())
        font.setPixelSize(11)
        p.setFont(font)
        size, there = QFontMetricsF(font), set()
        for piece, corner, k in shown:
            for name, line in piece.streets:
                a, b = max(zip(line, line[1:]), key=lambda s: math.dist(*s))
                w = size.horizontalAdvance(name)
                if name in there or math.dist(line[0], line[-1]) * k < w * 0.8:
                    continue
                at = corner + QPointF((a[0] + b[0]) / 2 * k, (a[1] + b[1]) / 2 * k)
                turned = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
                turned = turned - 180 if turned > 90 else turned + 180 if turned < -90 else turned
                c, s = abs(math.cos(math.radians(turned))), abs(math.sin(math.radians(turned)))
                if screen.contains(at) and free(QRectF(at.x() - (w * c + 12) / 2, at.y() - (w * s + 12) / 2, w * c + 12, w * s + 12)):
                    there.add(name)
                    written(name, at, turned)


class MapView(QWidget):
    chosen = Signal(float, float)       # a click: latitude, longitude

    class Ready(QObject):
        base = Signal(object)

    def __init__(self, at=(45.9, 24.9), zoom=6.0):
        super().__init__()
        self.setMinimumSize(320, 240)
        self.setCursor(Qt.CrossCursor)
        self.maps = None
        self.middle, self.zoom = world(*at), zoom
        self.base, self.wanted, self.drawing = None, None, False      # (its picture, its middle, its zoom); what the next is to be
        self.pool = ThreadPoolExecutor(1, thread_name_prefix="map")
        self.ready = self.Ready()
        self.ready.base.connect(self.take)
        self.route, self.car, self.heading, self.to = [], None, 0.0, None
        self.follows, self.words, self.press = True, "", None

    # ---- what it shows
    def open(self, maps):
        self.maps, self.words, self.drawer = maps, "", Base(maps, self.font())
        self.update()

    def say(self, words):
        self.words = words
        self.update()

    def show_route(self, points):
        """points: [(latitude, longitude)]; the whole of it is in view."""
        self.route = [world(*p) for p in points]
        if len(self.route) > 1:
            xs, ys = [p[0] for p in self.route], [p[1] for p in self.route]
            self.middle = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
            wide = max((max(xs) - min(xs)) / max(1, self.width() - 80), (max(ys) - min(ys)) / max(1, self.height() - 80), 1e-7)
            self.zoom = max(4.0, min(16.0, math.log2(1 / wide / SIDE)))
            self.follows = False
        self.update()

    def show_place(self, lat, lon, zoom=None):
        self.middle, self.follows = world(lat, lon), False
        self.zoom = zoom or self.zoom
        self.update()

    def show_car(self, at, heading=0.0):
        if (at, heading) == (self.car, self.heading):
            return
        self.car, self.heading = at, heading
        if self.follows and at:
            self.middle = world(*at)
        self.update()

    def show_destination(self, at):
        self.to = at
        self.update()

    def follow(self, on=True):
        self.follows = on
        if on and self.car:
            self.middle, self.zoom = world(*self.car), max(self.zoom, 14.5)
        self.update()

    # ---- where a point is
    def size_(self):
        return SIDE * 2 ** self.zoom

    def on_screen(self, p):
        s = self.size_()
        return QPointF((p[0] - self.middle[0]) * s + self.width() / 2, (p[1] - self.middle[1]) * s + self.height() / 2)

    def under(self, pos):
        s = self.size_()
        return self.middle[0] + (pos.x() - self.width() / 2) / s, self.middle[1] + (pos.y() - self.height() / 2) / s

    # ---- hands
    def wheelEvent(self, e):
        self.zoom_by(e.angleDelta().y() / 240, e.position())

    def zoom_by(self, steps, at=None):
        at = at or QPointF(self.width() / 2, self.height() / 2)
        held = self.under(at)
        self.zoom = max(4.0, min(18.0, self.zoom + steps))
        s = self.size_()
        self.middle = (held[0] - (at.x() - self.width() / 2) / s, held[1] - (at.y() - self.height() / 2) / s)
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.press, self.dragged = (e.position(), self.middle), False

    def mouseMoveEvent(self, e):
        if not self.press:
            return
        way = e.position() - self.press[0]
        if self.dragged or way.manhattanLength() > 6:
            self.dragged, self.follows = True, False
            s = self.size_()
            self.middle = (self.press[1][0] - way.x() / s, self.press[1][1] - way.y() / s)
            self.update()

    def mouseReleaseEvent(self, e):
        if self.press and not self.dragged and self.maps:
            self.chosen.emit(*earth(*self.under(e.position())))
        self.press = None

    # ---- drawing
    MARGIN = 160                        # points that the picture has more at each side: so far it is moved before the next is drawn

    def want(self):
        size = self.width() + 2 * self.MARGIN, self.height() + 2 * self.MARGIN
        if self.base and self.base[2] == self.zoom and (self.base[0].width(), self.base[0].height()) == size:
            at = self.on_screen(self.base[1])
            if max(abs(at.x() - self.width() / 2), abs(at.y() - self.height() / 2)) < self.MARGIN * 0.6:
                return
        self.wanted = self.middle, self.zoom, *size
        if self.drawing:
            return
        self.drawing = True
        what = self.wanted

        def make():
            image = self.drawer.draw(*what)
            try:
                self.ready.base.emit((image, *what[:2]))
            except RuntimeError:                # the window is gone
                pass
        self.pool.submit(make)

    def take(self, base):
        self.base, self.drawing = base, False
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#f4f1ea"))
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        if self.maps:
            self.want()
        if self.base:
            image, middle, zoom = self.base
            k = 2 ** (self.zoom - zoom)
            at, w, h = self.on_screen(middle), image.width() * k, image.height() * k
            p.drawImage(QRectF(at.x() - w / 2, at.y() - h / 2, w, h), image)
        self.draw_route(p)
        self.draw_marks(p)
        if self.words or not self.base:
            p.setPen(QColor("#445"))
            p.setFont(QFont(self.font().family(), 11))
            p.drawText(self.rect().adjusted(20, 20, -20, -20), Qt.AlignCenter | Qt.TextWordWrap, self.words)
        if self.base:
            p.setFont(QFont(self.font().family(), 7))
            p.setPen(QColor("#556"))
            p.drawText(self.rect().adjusted(4, 4, -6, -4), Qt.AlignRight | Qt.AlignBottom, CREDIT)

    def draw_route(self, p):
        if len(self.route) < 2:
            return
        line = QPolygonF([self.on_screen(q) for q in self.route])
        for colour, width in (("#1b4f9c", 8), ("#3f8cff", 5)):
            p.setPen(QPen(QColor(colour), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPolyline(line)

    def draw_marks(self, p):
        if self.to:
            at = self.on_screen(world(*self.to))
            pin = QPainterPath()
            pin.moveTo(at)
            pin.cubicTo(at + QPointF(-4, -12), at + QPointF(-11, -14), at + QPointF(-11, -23))
            pin.arcTo(QRectF(at.x() - 11, at.y() - 34, 22, 22), 180, -180)
            pin.cubicTo(at + QPointF(11, -14), at + QPointF(4, -12), at)
            p.setPen(QPen(QColor("#8d1b1b"), 1))
            p.fillPath(pin, QColor("#d93838"))
            p.drawPath(pin)
            p.setBrush(QColor("white"))
            p.drawEllipse(at + QPointF(0, -23), 4, 4)
        if self.car:
            p.save()
            p.translate(self.on_screen(world(*self.car)))
            p.setPen(QPen(QColor("white"), 2))
            p.setBrush(QColor("#1f8a70"))
            p.drawEllipse(QPointF(0, 0), 11, 11)
            p.rotate(self.heading)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("white"))
            p.drawPolygon(QPolygonF([QPointF(0, -7), QPointF(5, 5), QPointF(0, 2), QPointF(-5, 5)]))
            p.restore()
