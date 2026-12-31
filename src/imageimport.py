# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Pictures from other programs: scaling, conversion to the few colors of a resource, and the
dialog in which this is adjusted before anything is inserted.
"""

from __future__ import annotations

import math
from array import array
from collections import Counter
from dataclasses import dataclass, replace
from itertools import combinations, repeat
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QMimeData, QRect, QSize, Qt, QTimer
from PyQt6.QtGui import QImage, QImageReader
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGridLayout, QHBoxLayout, QLabel,
                             QLayout, QSlider, QSpinBox, QToolButton, QVBoxLayout, QWidget)

import create
import img as gemimg
import render
import theme
from canvas import pix_image
from document import ImageState, Level, level_colors
from i18n import N_, tr
from pixels import BAYER, Pix, closed, distance, grown, nearest
from views import NameEdit

FITS = (('orig', N_('Originalgröße, Überstand abschneiden')), ('fit', N_('Ganz einpassen')),
        ('fill', N_('Füllen, Überstand abschneiden')), ('stretch', N_('Verzerren')))
DITHERS = (('none', N_('keine')), ('ordered', N_('Muster')), ('diffusion', N_('Fehlerverteilung')))
MASKS = (('border', N_('geschlossen, 1 Pixel Rand')), ('closed', N_('geschlossen')), ('exact', N_('genau wie das Bild')),
         ('full', N_('ganze Fläche')))
DEPTHS = (((4,), N_('16 Farben')), ((8,), N_('256 Farben')), ((4, 8), N_('16 und 256 Farben')))
INKS = ((4, N_('4 Farben')), (3, N_('3 Farben')), (2, N_('2 Farben')), (0, N_('Schwarz, Rot, Grün (auch ST-Mittel)')))
MAX_SIZE = 1024


@dataclass(frozen=True)
class Options:
    w: int
    h: int
    fit: str = 'fit'
    smooth: bool = True
    dither: str = 'none'
    brightness: int = 0
    contrast: int = 0
    invert: bool = False
    cutout: bool = False               # make the background transparent
    tolerance: int = 10
    depths: tuple[int, ...] = (4,)     # color levels of a new color icon
    how: str = 'new'                   # 'new' | 'float' | 'replace' | 'all'
    rest: bool = False                 # use for the remaining pictures as well
    mask: str = 'exact'                # shape of the mask, for images that have one
    inks: int = 4                      # colors of stacked bitmaps, see INKS
    keep: bool = True                  # width and height follow the proportions of the picture
    picked: bool = False               # the color levels were chosen by hand, not suggested


# --------------------------------------------------------------------------- Reading

def _is_gem(path: str) -> bool:
    return Path(path).suffix.lower() in ('.img', '.ximg') and gemimg.is_img(path)


def read_image(path: str) -> QImage:
    if _is_gem(path):
        return gemimg.read(path)
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    size = reader.size()
    if bytes(reader.format()).startswith(b'svg') and size.isValid() and max(size.width(), size.height()) < 256:
        reader.setScaledSize(size.scaled(256, 256, Qt.AspectRatioMode.KeepAspectRatio))
    return reader.read()


def local_files(mime: QMimeData) -> list[str]:
    return [u.toLocalFile() for u in mime.urls() if u.isLocalFile()]


def image_files(mime: QMimeData) -> list[str]:
    return [p for p in local_files(mime) if not p.lower().endswith('.rsc') and (_is_gem(p) or QImageReader(p).canRead())]


# --------------------------------------------------------------------------- Conversion

def in_proportion(img: QImage, edge: int) -> tuple[int, int]:
    """
    A size in the proportions of the picture, about `edge` pixels on the longer side: the width has to be
    a multiple of 16, the height follows from it. Very tall pictures get empty space at the sides instead.
    """
    w = max(16, int(edge * min(1, img.width() / img.height()) / 16 + 0.5) * 16)
    return w, max(1, min(2 * edge, round(w * img.height() / img.width())))


def default_size(kind: str, img: QImage, room: tuple[int, int] = (640, 400)) -> tuple[int, int]:
    """The original size if it suits the kind and, for bitmaps, the room; widths are multiples of 16."""
    w, h = img.width(), img.height()
    if kind == 'cursor':
        return 16, 16
    if kind == 'image':
        s = min(1, max(16, room[0] // 16 * 16) / w, max(1, room[1]) / h)
        w, h = max(1, round(w * s)), max(1, round(h * s))
    elif max(w, h) > 64:
        return in_proportion(img, create.SIZE)
    return (w + 15) // 16 * 16, h


def colorful(img: QImage) -> bool:
    """Would the picture lose its colors in a monochrome image? Shades of gray do not count."""
    px = values(img.scaled(min(64, img.width()), min(64, img.height())))
    seen = [c for c in px if c >> 24 >= 128]
    colored = sum(max(rgb) - min(rgb) > 48 for c in seen for rgb in [(c >> 16 & 255, c >> 8 & 255, c & 255)])
    return colored * 100 > len(seen)


def default_options(img: QImage, w: int, h: int, how: str = 'new', colors: int = 2, masked: bool = False) -> Options:
    """colors: number of available colors; in small images with several of them dithering is mere noise.
    masked: the image has a mask; suggest one a pixel larger than the shape, if there is a shape."""
    small = img.scaled(min(64, img.width()), min(64, img.height())).convertToFormat(QImage.Format.Format_ARGB32)
    shades = {small.pixel(x, y) for y in range(small.height()) for x in range(small.width())}
    corners = [img.pixelColor(x, y) for x in (0, img.width() - 1) for y in (0, img.height() - 1)]
    plain = all(c.alpha() == 255 and distance(c.rgb() & 0xFFFFFF, corners[0].rgb() & 0xFFFFFF) < 10 * 12 ** 2 for c in corners)
    see_through = any(c >> 24 < 128 for c in shades)
    cutout = masked and plain and not see_through and len(shades) > 1
    return Options(w, h, 'orig' if img.width() <= w and img.height() <= h else 'fit',
                   dither='diffusion' if len(shades) > 16 and (colors == 2 or w * h > 64 * 64) else 'none', how=how,
                   cutout=cutout, mask='border' if masked and (cutout or see_through) else 'exact')


def values(img: QImage) -> array:
    """0xAARRGGBB of each pixel."""
    img = img.convertToFormat(QImage.Format.Format_ARGB32)
    bits = img.constBits()
    bits.setsize(img.sizeInBytes())
    return array('I', bytes(bits))                             # 32 bits per pixel: rows have no padding


def _cut_out(img: QImage, tolerance: int) -> QImage:
    """Transparent wherever the color of the top left corner reaches from the edge."""
    px, w, h = values(img), img.width(), img.height()
    key = px[0] & 0xFFFFFF
    limit = 10 * (tolerance * 255 // 100) ** 2
    known: dict[int, bool] = {}

    def background(i: int) -> bool:
        c = px[i]
        if c not in known:
            known[c] = c >> 24 < 128 or distance(c & 0xFFFFFF, key) <= limit
        return known[c]

    todo = [i for i in (*range(w), *range((h - 1) * w, h * w), *range(0, h * w, w), *range(w - 1, h * w, w)) if background(i)]
    seen = bytearray(w * h)
    for i in todo:
        seen[i] = 1
    while todo:
        i = todo.pop()
        x = i % w
        for n, inside in ((i - 1, x > 0), (i + 1, x < w - 1), (i - w, i >= w), (i + w, i < (h - 1) * w)):
            if inside and not seen[n] and background(n):
                seen[n] = 1
                todo.append(n)
    data = array('I', (0 if s else c for s, c in zip(seen, px))).tobytes()
    return QImage(data, w, h, w * 4, QImage.Format.Format_ARGB32).copy()


def prepare(img: QImage, o: Options) -> tuple[array, QRect]:
    """Scaled to o.w × o.h pixels, and the part of them the picture covers."""
    iw, ih = img.width(), img.height()
    margin = 2 if o.mask == 'border' and min(o.w, o.h) > 2 else 0        # room for the larger mask
    if o.fit == 'stretch':
        sx, sy = o.w / iw, o.h / ih
    else:
        sx = sy = {'orig': 1, 'fit': min((o.w - margin) / iw, (o.h - margin) / ih), 'fill': max(o.w / iw, o.h / ih)}[o.fit]
    cw, ch = max(1, min(iw, round(o.w / sx))), max(1, min(ih, round(o.h / sy)))
    part = img.copy((iw - cw) // 2, (ih - ch) // 2, cw, ch).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    w, h = max(1, min(o.w, round(iw * sx))), max(1, min(o.h, round(ih * sy)))
    way = Qt.TransformationMode.SmoothTransformation if o.smooth else Qt.TransformationMode.FastTransformation
    scaled = lambda i, w, h: i if (i.width(), i.height()) == (w, h) else i.scaled(w, h, transformMode=way)
    if o.cutout:                                               # at twice the size, for a cleaner edge
        n = 2 if o.smooth and cw >= 2 * w and ch >= 2 * h and w * h <= 100_000 else 1
        part = _cut_out(scaled(part, w * n, h * n), o.tolerance).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    src = values(scaled(part, w, h))
    x, y = (o.w - w) // 2, (o.h - h) // 2
    out = array('I', bytes(4 * o.w * o.h))
    for row in range(h):
        at = (y + row) * o.w + x
        out[at:at + w] = src[row * w:(row + 1) * w]
    return out, QRect(x, y, w, h)


def _tones(o: Options) -> list[int]:
    slope = 1 + o.contrast / (25 if o.contrast > 0 else 100)
    out = [max(0, min(255, round((v - 128) * slope + 128 + o.brightness * 1.28))) for v in range(256)]
    return [255 - v for v in out] if o.invert else out


def quantize(px: array, w: int, h: int, colors: list[int], masked: bool, o: Options) -> Pix:
    """Closest image values, with the in-between shades dithered as chosen."""
    out, tone = Pix.blank(w, h, masked), _tones(o)
    luma = lambda c: (77 * (c >> 16 & 255) + 150 * (c >> 8 & 255) + 29 * (c & 255)) >> 8
    two = len(colors) == 2
    if two:                                                    # by brightness, whatever the two colors are
        light = int(luma(colors[1]) > luma(colors[0]))
        colors = [0, 0]
        colors[light] = 0xFFFFFF
    rgb = [(c >> 16, c >> 8 & 255, c & 255) for c in colors]
    spread = 255 if two else 96 if len(colors) <= 16 else 40
    cache: dict[int, int] = {}
    diffuse, ordered = o.dither == 'diffusion', o.dither == 'ordered'
    below = [0.0] * (3 * w + 6)
    for y in range(h):
        errors, below = below, [0.0] * (3 * w + 6)
        for x in range(w):
            i = y * w + x
            c = px[i]
            if c >> 24 < 128:
                continue
            if two:
                r = g = b = tone[luma(c)]
            else:
                r, g, b = tone[c >> 16 & 255], tone[c >> 8 & 255], tone[c & 255]
            if diffuse:
                e = 3 * x + 3
                r, g, b = r + errors[e], g + errors[e + 1], b + errors[e + 2]
            elif ordered:
                d = ((BAYER[y & 3][x & 3] + 0.5) / 16 - 0.5) * spread
                r, g, b = r + d, g + d, b + d
            if diffuse or ordered:
                r, g, b = max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b))
                key = int(r) >> 2 << 18 | int(g) >> 2 << 10 | int(b) >> 2 << 2 | 0x020202
            else:
                key = r << 16 | g << 8 | b
            pen = cache.get(key)
            if pen is None:
                pen = cache[key] = nearest(key, colors)
            out.data[i] = pen
            if masked:
                out.mask[i] = 1
            if diffuse:
                for k, d in enumerate((r - rgb[pen][0], g - rgb[pen][1], b - rgb[pen][2])):
                    if d:
                        errors[e + 3 + k] += d * 0.4375
                        below[e - 3 + k] += d * 0.1875
                        below[e + k] += d * 0.3125
                        below[e + 3 + k] += d * 0.0625
    if masked:
        if o.mask == 'full':
            out.mask = bytearray(b'\1') * (w * h)
        elif o.mask != 'exact':
            out.mask = closed(out.mask, w, h)
            if o.mask == 'border':
                out.mask = grown(out.mask, w, h)
    return out


def mask_image(pix: Pix) -> QImage:
    return pix_image(Pix(pix.w, pix.h, bytearray(pix.mask), bytearray(b'\1') * (pix.w * pix.h)), [0xFFFFFF, 0])


def fill_levels(state: ImageState, img: QImage, o: Options, pal) -> ImageState:
    """The picture in all color levels; images of their own for “selected” and unreadable levels are dropped."""
    state = replace(state, levels=tuple(replace(lv, sel_data=None, sel_mask=None) for lv in state.levels if lv.editable))
    px, _ = prepare(img, replace(o, w=state.w, h=state.h))
    for i, lv in enumerate(state.levels):
        state = state.with_pix(i, False, quantize(px, state.w, state.h, level_colors(state, lv, pal), lv.mask is not None, o))
    return state


def new_state(kind: str, img: QImage, o: Options, pal) -> ImageState:
    return fill_levels(create.image_state(kind, o.w, o.h, o.depths), img, o, pal)


def suggested_depths(img: QImage, o: Options, pal) -> tuple[int, ...]:
    """256 colors if a good part of the picture comes noticeably closer to the original with them, otherwise 16."""
    px, _ = prepare(img, Options(min(40, o.w), min(40, o.h), smooth=False, cutout=o.cutout))           # a sample, without blending colors
    seen = Counter(c & 0xFFFFFF if c & 0xFFFFFF in (0, 0xFFFFFF) else c & 0xFCFCFC | 0x020202 for c in px if c >> 24 >= 128)
    few, many = (render.hw_palette(pal, planes) for planes in (4, 8))
    off = lambda c, colors: math.sqrt(distance(c, colors[nearest(c, colors)]) / 10)                    # 0 … 255
    better = sum(n for c, n in seen.items() if off(c, few) - off(c, many) > 10)
    return (8,) if better * 20 > sum(seen.values()) else (4,)


GRAIN = 0.15                           # how much a mixture counts as worse than the plain color, by contrast


def _mixed(c: int, a: int, b: int) -> float:
    """Distance of a color to the best mixture of two others, as error diffusion makes it."""
    parts = [(n, (c >> s & 255) - (a >> s & 255), (b >> s & 255) - (a >> s & 255)) for n, s in ((3, 16), (6, 8), (1, 0))]
    length = sum(n * d * d for n, _, d in parts)
    if not length:
        return distance(c, a)
    # Minimum of |v - t d|^2 + GRAIN t (1 - t) |d|^2 along the line between the two
    t = max(0.0, min(1.0, (sum(n * v * d for n, v, d in parts) / length - GRAIN / 2) / (1 - GRAIN)))
    return sum(n * (v - t * d) ** 2 for n, v, d in parts) + GRAIN * t * (1 - t) * length


def _best_inks(px: array, o: Options, pal) -> list[int]:
    """The pens that together with white, and with their mixtures if dithered, come closest to the picture."""
    if not o.inks:
        return [1, 2, 3]                                       # all there are with two planes
    tone, shades = _tones(o), Counter(c >> 3 & 0x1F1F1F for c in px if c >> 24 >= 128)
    shades = [(tone[(c >> 16) * 255 // 31] << 16 | tone[(c >> 8 & 31) * 255 // 31] << 8 | tone[(c & 31) * 255 // 31], n)
              for c, n in shades.most_common(600)]
    rgb = [render.pen_rgb(pal, pen) for pen in range(16)]
    if o.dither == 'diffusion':                                # the pattern shifts brightness only and mixes no hues
        shades = shades[:250]
        far = {(a, b): [_mixed(c, rgb[a], rgb[b]) * n for c, n in shades] for a, b in combinations(range(16), 2)}
        loss = lambda pens: sum(map(min, *(far[p] for p in combinations(sorted({0, *pens}), 2)), repeat(float('inf'))))
    else:
        near = [[distance(c, v) * n for c, n in shades] for v in rgb]
        loss = lambda pens: sum(map(min, *(near[p] for p in (0, *pens))))
    chosen: list[int] = []
    for _ in range(o.inks):
        chosen.append(min((p for p in range(1, 16) if p not in chosen), key=lambda p: loss([*chosen, p])))
    for i in range(len(chosen)):                               # an early choice may no longer be the best one
        rest = chosen[:i] + chosen[i + 1:]
        chosen[i] = min((p for p in range(1, 16) if p not in rest), key=lambda p: (loss([*rest, p]), p != chosen[i]))
    return chosen


def layers(img: QImage, o: Options, pal) -> tuple[list[ImageState], QImage]:
    """
    A colored picture as bitmaps of one color each, to be shown on top of each other, and the look of
    it. White gets a bitmap of its own where the picture is not transparent.
    """
    px, _ = prepare(img, o)
    pens = [0, *_best_inks(px, o, pal)]
    colors = [render.pen_rgb(pal, p) for p in pens]
    pix = quantize(px, o.w, o.h, colors, True, o)
    out = []
    for i, pen in enumerate(pens):
        data = bytes(m and v == i for v, m in zip(pix.data, pix.mask))
        if any(data):
            out.append(create.image_state('image', o.w, o.h).with_props(color=pen).with_level(0, Level(1, data)))
    return out or [create.image_state('image', o.w, o.h)], pix_image(pix, colors)


def layer_preview(img: QImage, o: Options, pal) -> list[tuple[str, QImage]]:
    states, look = layers(img, o, pal)
    return [(tr('{n} Bitmaps', n=len(states)), look)]


def previews(state: ImageState, pal) -> list[tuple[str, QImage]]:
    label = lambda lv: tr('Einfarbig') if lv.mono or lv.planes == 1 else tr('{n} Farben', n=1 << lv.planes)
    out = [(label(lv), pix_image(state.pix(i), level_colors(state, lv, pal))) for i, lv in enumerate(state.levels)]
    return out + ([(tr('Maske'), mask_image(state.pix(0)))] if state.levels[0].mask is not None else [])


# --------------------------------------------------------------------------- Dialog

class Height(QSpinBox):
    """follow: gets the steps of the arrows; if it returns True, it has done something else with them."""

    def __init__(self, follow: Callable[[int], bool]):
        super().__init__()
        self.follow = follow

    def stepBy(self, steps: int):
        if not self.follow(steps):
            super().stepBy(steps)


class ImportDialog(QDialog):
    """Adjust a picture; accepting it is the confirmation to insert it."""

    def __init__(self, parent: QWidget | None, img: QImage, options: Options, make: Callable[[Options], list[tuple[str, QImage]]],
                 title: str, accept: str, whole: tuple[int, int] | None = None, hows=(), depths: bool = False, rest: int = 0,
                 defaults: Callable[[str], Options] | None = None, masked: bool = False,
                 name: str | None = None, limit: int = 16):
        """
        make: the result to be shown; whole: size of the image to insert into, or the only one possible;
        hows: ways to insert (key, text); depths: choose color levels; rest: number of pictures to follow;
        defaults: options to start from after another way was chosen;
        masked: choose a mask, except for bitmaps; name: suggested name, None: none to be chosen; limit: room for it.
        """
        super().__init__(parent)
        self.img, self.make, self.whole, self._start = img, make, whole, options
        self.defaults = defaults
        self.setWindowTitle(title)
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        lay.addLayout(row, 1)
        self.views = QGridLayout()
        row.addLayout(self.views, 1)
        self.labels: list[tuple[QLabel, QLabel]] = []
        form = QFormLayout()
        row.addSpacing(12)
        row.addLayout(form)

        self.name = NameEdit()
        if name is not None:
            self.name.show_name(name, limit)
            form.addRow(tr('Name'), self.name)
        self.how = self._combo(form, tr('Einfügen|Anpassungsdialog'), hows, options.how)
        if defaults:
            self.how.activated.connect(self._start_over)
        self.depths = self._combo(form, tr('Farbstufen'), DEPTHS if depths else (), options.depths)
        self._suggested = options.depths
        self.inks = self._combo(form, tr('Farben'), INKS if any(k == 'layers' for k, _ in hows) else (), options.inks)
        self.w, self.h = QSpinBox(), Height(self._step)
        step = 1 if whole else 16
        self.w.setRange(step, whole[0] if whole else MAX_SIZE)
        self.w.setSingleStep(step)
        self.h.setRange(1, whole[1] if whole else MAX_SIZE)
        self.w.setValue(options.w)
        self.h.setValue(options.h)
        self.w.editingFinished.connect(lambda: self.w.setValue((self.w.value() + step - 1) // step * step))
        self._setting = False
        for s in (self.w, self.h):
            s.valueChanged.connect(self.refresh)
            s.valueChanged.connect(lambda _, s=s: self._follow(s))
        self.lock = QToolButton()
        self.lock.setAccessibleName(tr('Seitenverhältnis sperren'))
        self.lock.setToolTip(tr('Seitenverhältnis sperren') + '\n'
                             + tr('Breite und Höhe ändern sich nur gemeinsam, so wie es zur Form des Bildes passt'))
        self.lock.setAutoRaise(True)
        self.lock.setCheckable(True)
        self.lock.toggled.connect(self._locked)
        form.addRow(*self._sides(form, tr('Breite') if whole else tr('Breite (Vielfaches von {n})', n=step)))
        self.fit = self._combo(form, tr('Anpassung'), FITS, options.fit)
        self.fit.activated.connect(lambda _: self.fit.currentData() != 'orig' or self.lock.setChecked(False))    # nothing is scaled
        self._setting = True
        self.lock.setChecked(options.keep)
        self._setting = False
        self._show_lock()
        self.smooth = self._check(form, tr('Weich skalieren'), options.smooth)
        self.smooth.setToolTip(tr('Für Fotos und Zeichnungen; ohne Haken bleiben die Kanten von Pixelgrafik scharf'))
        self.dither = self._combo(form, tr('Rasterung'), DITHERS, options.dither)
        self.brightness = self._slider(form, tr('Helligkeit'), -100, 100, options.brightness)
        self.contrast = self._slider(form, tr('Kontrast'), -100, 100, options.contrast)
        self.invert = self._check(form, tr('Umkehren'), options.invert)
        self.cutout = self._check(form, tr('Hintergrund durchsichtig'), options.cutout)
        self.cutout.setToolTip(tr('Die Farbe der linken oberen Ecke wird vom Rand her durchsichtig'))
        self.tolerance = self._slider(form, tr('Toleranz'), 0, 60, options.tolerance)
        self.masked = masked
        self.mask = self._combo(form, tr('Maske'), MASKS if masked else (), options.mask)
        self.colorful = colorful(img)
        self.note = QLabel(tr('Icons und Bitmaps sind in GEM immer einfarbig. Farben behält das Bild nur als Farb-Icon.'))
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        self.rest = QCheckBox(tr('Für alle übrigen Bilder ebenso ({n})', n=rest))
        self.rest.setVisible(rest > 0)
        lay.addWidget(self.rest)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok = box.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setText(accept)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(80)
        self._timer.timeout.connect(self.show_result)
        self._show(0, tr('Original') + f' · {img.width()} × {img.height()}', img)
        self.show_result()

    def _sides(self, form: QFormLayout, width: str) -> tuple[QWidget, QLayout]:
        """Width and height as one row of the form, with the lock halfway between them."""
        labels, fields = QWidget(), QGridLayout()
        col = QVBoxLayout(labels)
        col.setContentsMargins(0, 0, 0, 0)
        gap = max(4, form.verticalSpacing())
        col.setSpacing(gap)
        fields.setVerticalSpacing(gap)
        for i, (text, side) in enumerate(((width, self.w), (tr('Höhe'), self.h))):
            label = QLabel(text)
            label.setBuddy(side)
            label.setFixedHeight(side.sizeHint().height())
            label.setAlignment(form.labelAlignment() | Qt.AlignmentFlag.AlignVCenter)
            col.addWidget(label)
            fields.addWidget(side, i, 0)
        fields.addWidget(self.lock, 0, 1, 2, 1, Qt.AlignmentFlag.AlignVCenter)
        fields.setColumnStretch(0, 1)
        return labels, fields

    def _combo(self, form: QFormLayout, text: str, entries, current) -> QComboBox:
        c = QComboBox()
        for key, title in entries:
            c.addItem(tr(title), key)
        c.setCurrentIndex(max(0, next((i for i, e in enumerate(entries) if e[0] == current), 0)))
        c.currentIndexChanged.connect(self.refresh)
        if entries:
            form.addRow(text, c)
        return c

    def _check(self, form: QFormLayout, text: str, on: bool) -> QCheckBox:
        c = QCheckBox(text)
        c.setChecked(on)
        c.toggled.connect(self.refresh)
        form.addRow('', c)
        return c

    def _slider(self, form: QFormLayout, text: str, lo: int, hi: int, value: int) -> QSlider:
        s = QSlider(Qt.Orientation.Horizontal)
        s.setRange(lo, hi)
        s.setValue(value)
        s.setMinimumWidth(180)
        s.valueChanged.connect(self.refresh)
        form.addRow(text, s)
        return s

    def options(self) -> Options:
        how = self.how.currentData() or self._start.how
        w, h = self.whole if self.whole and how != 'float' else (self.w.value(), self.h.value())
        if not self.whole:
            w = (w + 15) // 16 * 16
        return Options(w, h, self.fit.currentData(), self.smooth.isChecked(), self.dither.currentData(), self.brightness.value(),
                       self.contrast.value(), self.invert.isChecked(), self.cutout.isChecked(), self.tolerance.value(),
                       self.depths.currentData() or self._start.depths, how, self.rest.isChecked(),
                       mask=self.mask.currentData() if self.masked and how not in ('image', 'layers') else 'exact',
                       inks=self._start.inks if self.inks.currentData() is None else self.inks.currentData(),
                       keep=self.lock.isChecked(), picked=self._picked())

    def _picked(self) -> bool:
        return self._start.picked or self.depths.currentData() not in (None, self._suggested)

    def _show_lock(self):
        self.lock.setIcon(theme.icon('object-locked' if self.lock.isChecked() else 'object-unlocked'))

    def _locked(self, on: bool):
        self._show_lock()
        if on and self.fit.currentData() != 'orig':            # in its original size it may have some space around it
            self._follow(self.w)

    def _step(self, steps: int) -> bool:
        """The arrows of the height go through the heights that suit the possible widths."""
        if not self.lock.isChecked():
            return False
        step = self.w.singleStep()
        self.w.setValue(self.w.value() + steps * step * max(1, math.ceil(self.img.width() / self.img.height() / step)))
        return True

    def _follow(self, changed: QSpinBox):
        """One side was changed: if they are locked, so is the other, and the picture is scaled with them."""
        if self._setting or not self.lock.isChecked():
            return
        self._setting = True
        ratio, step = self.img.width() / self.img.height(), self.w.singleStep()
        if changed is self.w:
            self.h.setValue(round((self.w.value() + step - 1) // step * step / ratio))
        else:
            self.w.setValue(int(self.h.value() * ratio / step + 0.5) * step)
        if self.fit.currentData() == 'orig':
            self.fit.setCurrentIndex(self.fit.findData('fit'))
        self._setting = False

    def _start_over(self, _):
        o = self.defaults(self.how.currentData())
        self._setting = True
        self.w.setValue(o.w)
        self.h.setValue(o.h)
        self._setting = False
        if o.how == 'cicon' and not self._picked():
            self._suggested = o.depths
            self.depths.setCurrentIndex(self.depths.findData(o.depths))
        self.fit.setCurrentIndex(self.fit.findData(o.fit))
        self.dither.setCurrentIndex(self.dither.findData(o.dither))
        self.cutout.setChecked(o.cutout)
        self.mask.setCurrentIndex(self.mask.findData(o.mask))

    def refresh(self, *_):
        """Only when the values have come to rest."""
        self._timer.start()

    def show_result(self):
        o = self.options()
        for s in (self.w, self.h, self.lock):
            s.setEnabled(not self.whole or o.how == 'float')
        self.tolerance.setEnabled(o.cutout)
        self.mask.setEnabled(o.how not in ('image', 'layers'))
        self.inks.setEnabled(o.how == 'layers')
        self.note.setVisible(self.colorful and o.how in ('icon', 'image'))
        self.depths.setEnabled(o.how in ('new', 'cicon'))
        results = self.make(o)
        for i, (text, img) in enumerate(results, 1):
            self._show(i, f'{text} · {img.width()} × {img.height()}', img)
        for i, pair in enumerate(self.labels):
            for w in pair:
                w.setVisible(i <= len(results))

    def _show(self, i: int, text: str, img: QImage):
        box = QSize(220, 180)
        while len(self.labels) <= i:
            n = len(self.labels)
            pair = QLabel(), QLabel()
            pair[1].setFixedSize(box)
            for k, w in enumerate(pair):
                self.views.addWidget(w, n // 2 * 2 + k, n % 2, Qt.AlignmentFlag.AlignTop)
            self.labels.append(pair)
            self.views.setRowStretch(n // 2 * 2 + 1, 1)
        self.labels[i][0].setText(text)
        self.labels[i][1].setPixmap(theme.tile_icon(img, box).pixmap(box))
