# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Pixel images for editing and the operations on them, independent of the user interface.

Pix holds one byte of image value per pixel (register number or 0/1) and, if the image has a
mask, one byte of mask (0/1). Drawing uses a “pen”:
  number from 0  image value; in the combined mode this also sets the mask
  CLEAR          transparent: image value 0, mask cleared
The mode determines what a pen changes: 'both', 'data' (image only) or 'mask' (mask only).
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Callable, Iterable

from rsc import Bitmap

CLEAR = -1
MODES = ('both', 'data', 'mask')
Rect = tuple[int, int, int, int]            # x0, y0, x1, y1 (end exclusive)

STEPS = 64                                  # shades computed for a gradient
BAYER = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))

_BIT = [bytes(0x31 if v >> p & 1 else 0x30 for v in range(256)) for p in range(8)]


def stride_of(w: int) -> int:
    return (w + 15) // 16 * 2


def pack(values: bytes, w: int, h: int, planes: int, stride: int) -> bytes:
    """Image values -> bit planes in standard format."""
    out = bytearray()
    pad = stride * 8
    for p in range(planes):
        bits = values.translate(_BIT[p])
        for y in range(h):
            out += int(bits[y * w:(y + 1) * w].ljust(pad, b'0'), 2).to_bytes(stride, 'big')
    return bytes(out)


def unpack(bm: Bitmap) -> bytes:
    return bytes(bm.values)


@dataclass(eq=False)
class Pix:
    w: int
    h: int
    data: bytearray
    mask: bytearray | None = None

    @classmethod
    def blank(cls, w: int, h: int, masked: bool) -> Pix:
        return cls(w, h, bytearray(w * h), bytearray(w * h) if masked else None)

    def copy(self) -> Pix:
        return Pix(self.w, self.h, self.data[:], None if self.mask is None else self.mask[:])

    def same(self, other: Pix) -> bool:
        return (self.w, self.h, self.data, self.mask) == (other.w, other.h, other.data, other.mask)

    def visible(self, i: int) -> bool:
        return bool(self.data[i] or (self.mask is not None and self.mask[i]))

    def pen_at(self, x: int, y: int, mode: str = 'both') -> int:
        i = y * self.w + x
        if mode == 'mask' and self.mask is not None:
            return 1 if self.mask[i] else CLEAR
        if mode == 'data':
            return self.data[i]
        return self.data[i] if self.visible(i) else CLEAR

    def put(self, x: int, y: int, pen: int, mode: str = 'both') -> None:
        if 0 <= x < self.w and 0 <= y < self.h:
            i = y * self.w + x
            if mode != 'mask' or self.mask is None:
                self.data[i] = max(pen, 0)
            if mode != 'data' and self.mask is not None:
                self.mask[i] = pen >= 0

    def crop(self, r: Rect) -> Pix:
        x0, y0, x1, y1 = r
        out = Pix.blank(x1 - x0, y1 - y0, self.mask is not None)
        for y in range(max(y0, 0), min(y1, self.h)):
            for x in range(max(x0, 0), min(x1, self.w)):
                i, o = y * self.w + x, (y - y0) * out.w + x - x0
                out.data[o] = self.data[i]
                if self.mask is not None:
                    out.mask[o] = self.mask[i]
        return out

    def paste(self, src: Pix, px: int, py: int) -> None:
        """Paste; transparent pixels of the source leave the background alone."""
        for y in range(src.h):
            for x in range(src.w):
                i = y * src.w + x
                if not src.visible(i) or not (0 <= x + px < self.w and 0 <= y + py < self.h):
                    continue
                o = (y + py) * self.w + x + px
                self.data[o] = src.data[i]
                if self.mask is not None:
                    self.mask[o] = src.mask[i] if src.mask is not None else 1

    def clear(self, r: Rect) -> None:
        for y in range(r[1], r[3]):
            for x in range(r[0], r[2]):
                self.put(x, y, CLEAR)

    def _remap(self, w: int, h: int, source: Callable[[int, int], int]) -> Pix:
        idx = [source(x, y) for y in range(h) for x in range(w)]
        return Pix(w, h, bytearray(self.data[i] for i in idx),
                   None if self.mask is None else bytearray(self.mask[i] for i in idx))

    def flip_h(self) -> Pix:
        return self._remap(self.w, self.h, lambda x, y: y * self.w + self.w - 1 - x)

    def flip_v(self) -> Pix:
        return self._remap(self.w, self.h, lambda x, y: (self.h - 1 - y) * self.w + x)

    def rotate(self) -> Pix:
        """90° clockwise."""
        return self._remap(self.h, self.w, lambda x, y: (self.h - 1 - x) * self.w + y)

    def shift(self, dx: int, dy: int) -> Pix:
        """Shift; whatever leaves at one edge re-enters at the opposite one."""
        return self._remap(self.w, self.h, lambda x, y: (y - dy) % self.h * self.w + (x - dx) % self.w)


# --------------------------------------------------------------------------- Shapes

def line(x0: int, y0: int, x1: int, y1: int) -> list[tuple[int, int]]:
    out = []
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = 1 if x0 < x1 else -1, 1 if y0 < y1 else -1
    err = dx + dy
    while True:
        out.append((x0, y0))
        if (x0, y0) == (x1, y1):
            return out
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy


def rectangle(x0: int, y0: int, x1: int, y1: int, filled: bool) -> set[tuple[int, int]]:
    x0, x1, y0, y1 = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
    return {(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)
            if filled or x in (x0, x1) or y in (y0, y1)}


def ellipse(x0: int, y0: int, x1: int, y1: int, filled: bool) -> set[tuple[int, int]]:
    """Ellipse fitted exactly into the rectangle (after A. Zingl), also for even diameters."""
    x0, x1, y0, y1 = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
    top = y0
    a, b = x1 - x0, y1 - y0
    b1 = b & 1
    dx, dy = 4 * (1 - a) * b * b, 4 * (b1 + 1) * a * a
    err = dx + dy + b1 * a * a
    y0 += (b + 1) // 2
    y1 = y0 - b1
    a8, b8 = 8 * a * a, 8 * b * b
    out: set[tuple[int, int]] = set()
    while True:
        out |= {(x1, y0), (x0, y0), (x0, y1), (x1, y1)}
        e2 = 2 * err
        if e2 <= dy:
            y0 += 1
            y1 -= 1
            dy += a8
            err += dy
        if e2 >= dx or 2 * err > dy:
            x0 += 1
            x1 -= 1
            dx += b8
            err += dx
        if x0 > x1:
            break
    while y0 - y1 <= b and y1 >= top:                      # flat ellipses: add the tips
        out |= {(x0 - 1, y0), (x1 + 1, y0), (x0 - 1, y1), (x1 + 1, y1)}
        y0 += 1
        y1 -= 1
    out = {(x, y) for x, y in out if top <= y <= top + b}
    if filled:
        rows: dict[int, list[int]] = {}
        for x, y in out:
            rows.setdefault(y, []).append(x)
        out = {(x, y) for y, xs in rows.items() for x in range(min(xs), max(xs) + 1)}
    return out


def flood(pix: Pix, x: int, y: int, mode: str = 'both') -> set[tuple[int, int]]:
    """Connected area of equal contents (across edges, not corners)."""
    want = pix.pen_at(x, y, mode)
    seen = {(x, y)}
    todo = deque(seen)
    while todo:
        cx, cy = todo.popleft()
        for p in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
            if p not in seen and 0 <= p[0] < pix.w and 0 <= p[1] < pix.h and pix.pen_at(*p, mode) == want:
                seen.add(p)
                todo.append(p)
    return seen


def closed(solid: bytearray, w: int, h: int) -> bytearray:
    """Shape without holes: everything the outside cannot reach across the edges of pixels."""
    out = bytearray(b'\1') * (w * h)
    todo = [i for i in {*range(w), *range((h - 1) * w, h * w), *range(0, h * w, w), *range(w - 1, h * w, w)} if not solid[i]]
    for i in todo:
        out[i] = 0
    while todo:
        i = todo.pop()
        x = i % w
        for n, inside in ((i - 1, x > 0), (i + 1, x < w - 1), (i - w, i >= w), (i + w, i < (h - 1) * w)):
            if inside and out[n] and not solid[n]:
                out[n] = 0
                todo.append(n)
    return out


def grown(solid: bytearray, w: int, h: int) -> bytearray:
    """Shape with a margin of one pixel, corners included."""
    out = bytearray(solid)
    for i, v in enumerate(solid):
        if v:
            x, y = i % w, i // w
            for ny in range(max(0, y - 1), min(h, y + 2)):
                for nx in range(max(0, x - 1), min(w, x + 2)):
                    out[ny * w + nx] = 1
    return out


def auto_mask(pix: Pix, border: bool = False) -> Pix:
    """
    Mask from the image: value 0 reachable from the edge becomes transparent, everything
    else (including enclosed areas) opaque. border: add a margin of one pixel.
    """
    out = pix.copy()
    out.mask = closed(bytearray(v != 0 for v in pix.data), pix.w, pix.h)
    if border:
        out.mask = grown(out.mask, pix.w, pix.h)
    return out


# --------------------------------------------------------------------------- Colors

def distance(a: int, b: int) -> int:
    dr, dg, db = (a >> 16) - (b >> 16), (a >> 8 & 255) - (b >> 8 & 255), (a & 255) - (b & 255)
    return 3 * dr * dr + 6 * dg * dg + db * db


def nearest(rgb: int, colors: list[int]) -> int:
    return min(range(len(colors)), key=lambda i: distance(rgb, colors[i]))


def _ramp(first: int, second: int, colors: list[int], dither: bool) -> list[tuple[int, int, float]]:
    """For each step from first to second: two pens and the share of the second one."""
    out = []
    for step in range(STEPS + 1):
        t = step / STEPS
        if min(first, second) < 0:                         # to or from transparent: only these two pens
            out.append((first, second, t))
            continue
        rgb = lambda c: (c >> 16, c >> 8 & 255, c & 255)
        want = tuple(a + (b - a) * t for a, b in zip(rgb(colors[first]), rgb(colors[second])))
        off = lambda c: 3 * (c[0] - want[0]) ** 2 + 6 * (c[1] - want[1]) ** 2 + (c[2] - want[2]) ** 2
        near = sorted(range(len(colors)), key=lambda i: off(rgb(colors[i])))[:8]
        best, pair = off(rgb(colors[near[0]])), (near[0], near[0], 0.0)
        if step in (0, STEPS):
            pair = (second, second, 0.0) if step else (first, first, 0.0)
        elif dither:
            pens = sorted({*near, first, second})
            for i, a in enumerate(pens):
                for b in pens[i + 1:]:
                    ca, cb = rgb(colors[a]), rgb(colors[b])
                    d = tuple(q - p for p, q in zip(ca, cb))
                    n = 3 * d[0] ** 2 + 6 * d[1] ** 2 + d[2] ** 2
                    if not n:
                        continue
                    k = sum(f * e * (w - p) for f, e, w, p in zip((3, 6, 1), d, want, ca)) / n
                    k = max(0.0, min(1.0, k))
                    # similar colors make a calmer pattern than strongly different ones
                    err = off(tuple(p + e * k for p, e in zip(ca, d))) + 0.2 * n * k * (1 - k)
                    if err < best:
                        best, pair = err, (a, b, k)
        out.append(pair)
    return out


def gradient(pix: Pix, area: Iterable[tuple[int, int]], start: tuple[int, int], end: tuple[int, int],
             pens: tuple[int, int], colors: list[int], radial: bool = False, dither: bool = True,
             mode: str = 'both', aspect: int = 1) -> None:
    """
    Color gradient from pens[0] at `start` to pens[1] at `end`; radial: `start` is the center.
    In-between shades are the closest available colors, mixed by an ordered pattern if `dither`.
    """
    dx, dy = end[0] - start[0], (end[1] - start[1]) * aspect
    length = dx * dx + dy * dy
    if not length:
        return
    ramp = _ramp(*pens, colors, dither)
    for x, y in area:
        px, py = x - start[0], (y - start[1]) * aspect
        t = ((px * px + py * py) / length) ** 0.5 if radial else (px * dx + py * dy) / length
        a, b, share = ramp[round(max(0.0, min(1.0, t)) * STEPS)]
        limit = (BAYER[y & 3][x & 3] + 0.5) / 16 if dither else 0.5
        pix.put(x, y, b if share > limit else a, mode)


def convert(pix: Pix, source: list[int], target: list[int], masked: bool) -> Pix:
    """Convert to the colors of another image; without a mask, value 0 becomes transparent."""
    table = {}
    out = Pix.blank(pix.w, pix.h, masked)
    for i, v in enumerate(pix.data):
        if not pix.visible(i):
            continue
        if v not in table:
            table[v] = nearest(source[v], target)
        out.data[i] = table[v]
        if masked:
            out.mask[i] = 1
    return out
