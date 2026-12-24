"""E05's look at the picture. CONTROLs: a black screen, another feature selected, another size."""
import os
import struct
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cases import e05_system_ui as E  # noqa: E402


def chunk(kind, body):
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def png(w, h, data):
    """Every row type in turn, as an encoder may choose them."""
    raw, up, line = b"", bytes(3 * w), 3 * w
    for y in range(h):
        row, how = data[y * line:(y + 1) * line], y % 5
        left, corner = bytes(3) + row[:-3], bytes(3) + up[:-3]
        guess = [bytes(line), left, up, bytes((a + b) // 2 for a, b in zip(left, up)),
                 bytes(paeth(a, b, c) for a, b, c in zip(left, up, corner)) if how == 4 else b""][how]
        raw += bytes([how]) + bytes((a - b) & 255 for a, b in zip(row, guess))
        up = row
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def paeth(a, b, c):
    da, db, dc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
    return a if da <= db and da <= dc else b if db <= dc else c


def picture(boxes, w=1280, h=400, as_png=False):
    data = bytearray(bytes((8, 12, 16)) * (w * h))
    for x0, x1, y0, y1 in boxes:
        for y in range(y0, y1):
            data[3 * (y * w + x0):3 * (y * w + x1)] = bytes((222, 121, 90)) * (x1 - x0)
    with tempfile.NamedTemporaryFile() as f:
        f.write(png(w, h, bytes(data)) if as_png else b"P6\n%d %d\n255\n" % (w, h) + data)
        f.flush()
        return E.shows_home(*E.read_picture(f.name))


class Picture(unittest.TestCase):
    def test_home(self):
        self.assertEqual(picture([(12, 92, 12, 52)]), [])
        self.assertEqual(picture([(12, 92, 12, 52)], as_png=True), [])

    def test_not_home(self):
        self.assertEqual(len(picture([])), 3)
        self.assertEqual(len(picture([], as_png=True)), 3)
        self.assertTrue(picture([(94, 174, 12, 52)]))
        self.assertTrue(picture([(0, 1280, 0, 400)]))
        self.assertTrue(picture([(12, 92, 12, 52)], w=1080, h=1920))


if __name__ == "__main__":
    unittest.main()
