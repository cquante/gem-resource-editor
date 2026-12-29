# SPDX-License-Identifier: GPL-2.0-or-later
import unittest

import common  # noqa: F401
import pixels
from pixels import CLEAR, Pix
from rsc import Bitmap


class Pixels(unittest.TestCase):
    def test_pack_roundtrip(self):
        for w, stride in ((16, 2), (24, 3), (30, 4), (32, 4)):
            for planes in (1, 2, 4, 8):
                v = bytes((i * 7 + 3) % (1 << planes) for i in range(w * 5))
                bits = pixels.pack(v, w, 5, planes, stride)
                self.assertEqual(len(bits), stride * 5 * planes)
                self.assertEqual(pixels.unpack(Bitmap(w, 5, stride, planes, bits)), v)

    def test_ellipse_fits_box(self):
        for w in range(1, 14):
            for h in range(1, 14):
                for filled in (False, True):
                    pts = pixels.ellipse(3, 4, 2 + w, 3 + h, filled)
                    xs, ys = {x for x, _ in pts}, {y for _, y in pts}
                    self.assertEqual((min(xs), max(xs), min(ys), max(ys)), (3, 2 + w, 4, 3 + h), (w, h))
                    self.assertEqual(ys, set(range(4, 4 + h)), (w, h))
                    self.assertEqual({(5 + w - x, 7 + h - y) for x, y in pts}, pts, (w, h))     # symmetric

    def test_line_and_flood(self):
        self.assertEqual(pixels.line(0, 0, 3, 3), [(0, 0), (1, 1), (2, 2), (3, 3)])
        p = Pix.blank(8, 8, True)
        for q in pixels.rectangle(1, 1, 6, 6, False):
            p.put(*q, 3)
        self.assertEqual(len(pixels.flood(p, 3, 3)), 16)
        self.assertEqual(len(pixels.flood(p, 0, 0)), 28)

    def test_modes(self):
        p = Pix.blank(2, 1, True)
        p.put(0, 0, 5)
        self.assertEqual((p.data[0], p.mask[0]), (5, 1))
        p.put(0, 0, CLEAR, 'mask')
        self.assertEqual((p.data[0], p.mask[0]), (5, 0))
        p.put(0, 0, 0, 'data')
        self.assertEqual(p.pen_at(0, 0), CLEAR)

    def test_transforms(self):
        p = Pix.blank(3, 2, True)
        p.data[:] = bytes(range(6))
        self.assertEqual(list(p.flip_h().data), [2, 1, 0, 5, 4, 3])
        self.assertEqual(list(p.flip_v().data), [3, 4, 5, 0, 1, 2])
        r = p.rotate()
        self.assertEqual((r.w, r.h, list(r.data)), (2, 3, [3, 0, 4, 1, 5, 2]))
        self.assertTrue(r.rotate().rotate().rotate().same(p))
        self.assertTrue(p.shift(1, 1).shift(-1, -1).same(p))

    def test_gradient(self):
        area = pixels.rectangle(0, 0, 15, 3, True)
        black_white = [0xFFFFFF, 0]
        for dither in (True, False):
            p = Pix.blank(16, 4, True)
            pixels.gradient(p, area, (0, 0), (15, 0), (1, 0), black_white, dither=dither)
            dark = [sum(p.pen_at(x, y) == 1 for y in range(4)) for x in range(16)]
            self.assertEqual((dark[0], dark[15]), (4, 0))
            thirds = [sum(dark[i:i + 4]) for i in range(0, 16, 4)]
            self.assertEqual(thirds, sorted(thirds, reverse=True))
            self.assertEqual(any(0 < d < 4 for d in dark), dither)
        gray = [i * 0x010101 for i in range(256)]
        p = Pix.blank(16, 4, False)
        pixels.gradient(p, area, (0, 0), (15, 0), (0, 255), gray, dither=False)
        self.assertEqual(list(p.data[:16]), sorted(p.data[:16]))
        self.assertGreater(len(set(p.data)), 14)
        p = Pix.blank(9, 9, True)
        pixels.gradient(p, pixels.rectangle(0, 0, 8, 8, True), (4, 4), (4, 8), (1, CLEAR), black_white, True)
        self.assertEqual((p.pen_at(4, 4), p.pen_at(0, 0), p.pen_at(4, 0)), (1, CLEAR, CLEAR))

    def test_auto_mask(self):
        p = Pix.blank(8, 8, True)
        for q in pixels.rectangle(2, 2, 5, 5, False):
            p.put(*q, 1, 'data')
        m = pixels.auto_mask(p)
        self.assertEqual(sum(m.mask), 16)                 # the inside belongs to it
        self.assertEqual(sum(pixels.auto_mask(p, True).mask), 36)


if __name__ == '__main__':
    unittest.main()
