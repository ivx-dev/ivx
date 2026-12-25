"""E18 without a VM: what its two looks at a picture say."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cases import e18_slice as E18  # noqa: E402
from cases.e05_system_ui import ACCENT  # noqa: E402

W, H = 1280, 400


def drawn(area, home=True):
    """Pixels of a System UI drawn into area, black around."""
    aw, ah, ax, ay = area

    def pixel(x, y):
        if not (ax <= x < ax + aw and ay <= y < ay + ah):
            return (0, 0, 0)
        return ACCENT if home and x - ax < 120 and 12 <= y - ay < 52 else (20, 16, 13)
    return pixel


class Slice(unittest.TestCase):
    def test_in_its_area(self):
        pixel = drawn(E18.AREA)
        self.assertTrue(E18.outside(W, H, pixel) == 0 and E18.wrong_inside(pixel) == [])

    def test_the_whole_display_is_seen(self):
        pixel = drawn((W, H, 0, 0))
        self.assertTrue(E18.outside(W, H, pixel) > 1000 and E18.wrong_inside(pixel))

    def test_one_point_outside_is_seen(self):
        good = drawn(E18.AREA)
        self.assertTrue(E18.outside(W, H, lambda x, y: (90, 0, 0) if (x, y) == (3, 3) else good(x, y)) == 1)

    def test_too_small_or_not_home_is_seen(self):
        aw, ah, ax, ay = E18.AREA
        self.assertTrue(E18.wrong_inside(drawn((aw - 200, ah, ax, ay))) == ["nothing is drawn at its right side"])
        self.assertTrue(len(E18.wrong_inside(drawn(E18.AREA, home=False))) == 2)


if __name__ == "__main__":
    unittest.main()
