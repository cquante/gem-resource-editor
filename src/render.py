# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Pixel computation for display, independent of the user interface.

It reproduces the drawing done by the AES (EmuTOS aes/gemgraf.c, gr_gicon):
  - mono icon:  mask in the background color, on top of it the data in the
                foreground color (both from ib_char). Selected: colors swapped.
  - color icon: mask in the background color, on top of it the data by S_OR_D.
                Selected: sel_data/sel_mask if present, otherwise the mask is
                darkened in black with a checkerboard pattern.
  - BITBLK:     set bits in bi_color, the rest stays transparent.
  - character:  ib_char is drawn with the 6×6 system font in the foreground
                color (MD_TRANS), cell corner at (ib_xchar, ib_ychar).
                Selected: in the background color, because the AES swaps the
                colors before drawing the character.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from fonts import FONT_6X6
from i18n import tr
from palettes import VDI_NAMES, VDI_TO_HW
from rsc import Bitmap, Item, Variant, atari_chr

BLACK = 1          # VDI pen
WHITE_RGB, BLACK_RGB = 0xFFFFFF, 0x000000


@dataclass(eq=False)
class Rendered:
    w: int
    h: int
    colors: list[int | None] | None           # 0xRRGGBB or None = transparent
    describe: Callable[[int, int], str]       # text for the pixel (x, y)
    # fast path for large images: (register values, coverage 0/255, color per register)
    indexed: tuple[bytes, bytes, list[int]] | None = None
    hit: Callable[[int, int], object] | None = None   # object under the pixel (for clicks)


def rgb_hex(c: int) -> str:
    return f'#{c:06X}'


def hw_palette(pal: tuple[int, ...], planes: int) -> list[int] | None:
    """Colors of the hardware registers at `planes` planes (None = cannot be shown)."""
    if planes > 8:
        return None
    n = 1 << planes
    cols = list(pal[:n])
    if n <= 16:
        cols[n - 1] = pal[15]          # the highest register is black (EmuTOS: fixup/MAP_COL)
    return cols


def vdi_to_hw(pen: int, planes: int) -> int:
    """VDI pen -> register number at `planes` planes (like MAP_COL in vdi_col.c)."""
    top = (1 << planes) - 1
    return top if pen == BLACK else VDI_TO_HW[pen & 15] & top


def pen_rgb(pal: tuple[int, ...], pen: int) -> int:
    """Color of a VDI pen in the 16-color mapping."""
    return pal[VDI_TO_HW[pen & 15]]


def pen_name(pen: int) -> str:
    return f'VDI {pen} ({VDI_NAMES[pen & 15]})'


def render(item: Item, planes: int, pal: tuple[int, ...], selected: bool = False,
           draw_char: bool = True) -> Rendered | None:
    v = item.variants.get(planes)
    if v is None:
        return None
    if item.kind == 'image':
        return _render_bitblk(item, v, pal)
    mono = v.mono or item.kind == 'icon'
    r = _render_mono_icon(item, v, pal, selected) if mono else _render_colour_icon(item, v, pal, selected)
    if r is not None and draw_char and item.char:
        pen = item.bg if selected else item.fg
        rgb = pen_rgb(pal, pen) if mono else hw_palette(pal, v.planes)[vdi_to_hw(pen, v.planes)]
        _draw_char(r, item, pen, rgb)
    return r


def char_pixels(item: Item, w: int, h: int) -> set[int]:
    """Pixel indices (y*w+x) of the icon character, clipped to the image."""
    out = set()
    for gy in range(FONT_6X6.height):
        bits = FONT_6X6.row(item.char, gy)
        y = item.ychar + gy
        for gx in range(FONT_6X6.width):
            x = item.xchar + gx
            if bits & (0x80 >> gx) and 0 <= x < w and 0 <= y < h:
                out.add(y * w + x)
    return out


def _draw_char(r: Rendered, item: Item, pen: int, rgb: int) -> None:
    pixels = char_pixels(item, r.w, r.h)
    for i in pixels:
        r.colors[i] = rgb
    under = r.describe
    text = tr('Zeichen „{c}“ → {pen} {rgb}', c=atari_chr(item.char), pen=pen_name(pen), rgb=rgb_hex(rgb))

    def describe(x: int, y: int) -> str:
        return text if y * r.w + x in pixels else under(x, y)

    r.describe = describe


def _render_bitblk(item: Item, v: Variant, pal) -> Rendered:
    col = pen_rgb(pal, item.color)
    d = v.data.values
    colors = [col if b else None for b in d]
    w = v.data.w

    def describe(x: int, y: int) -> str:
        if d[y * w + x]:
            return tr('Bit 1 → {pen} {rgb}', pen=pen_name(item.color), rgb=rgb_hex(col))
        return tr('Bit 0 → transparent')

    return Rendered(w, v.data.h, colors, describe)


def _render_mono_icon(item: Item, v: Variant, pal, selected: bool) -> Rendered:
    fg, bg = (item.bg, item.fg) if selected else (item.fg, item.bg)
    fgc, bgc = pen_rgb(pal, fg), pen_rgb(pal, bg)
    d, m = v.data.values, v.mask.values
    colors = [fgc if dv else bgc if mv else None for dv, mv in zip(d, m)]
    w = v.data.w

    def describe(x: int, y: int) -> str:
        i = y * w + x
        bits = tr('Daten {d}, Maske {m}', d=d[i], m=m[i])
        if d[i]:
            return bits + tr(' → Vordergrund {pen} {rgb}', pen=pen_name(fg), rgb=rgb_hex(fgc))
        if m[i]:
            return bits + tr(' → Hintergrund {pen} {rgb}', pen=pen_name(bg), rgb=rgb_hex(bgc))
        return bits + tr(' → transparent')

    return Rendered(w, v.data.h, colors, describe)


def _render_colour_icon(item: Item, v: Variant, pal, selected: bool) -> Rendered | None:
    planes = v.planes
    hp = hw_palette(pal, planes)
    if hp is None:
        return None
    use_sel = selected and v.sel_data is not None
    data, mask = (v.sel_data, v.sel_mask) if use_sel else (v.data, v.mask)
    darken = selected and not use_sel
    bg_hw = vdi_to_hw(item.bg, planes)
    black_hw = vdi_to_hw(BLACK, planes)
    w, h = data.w, data.h
    d, m = data.values, mask.values

    vals: list[int | None] = [None] * (w * h)
    for y in range(h):
        for x in range(w):
            i = y * w + x
            if m[i]:
                vals[i] = black_hw if darken and (x + y) & 1 else bg_hw | d[i]
            elif d[i]:
                vals[i] = d[i]          # data outside the mask is ORed onto the desktop
    colors = [None if val is None else hp[val] for val in vals]

    def describe(x: int, y: int) -> str:
        i = y * w + x
        val = vals[i]
        if val is None:
            return tr('außerhalb der Maske → transparent')
        txt = tr('Wert {v} → {rgb}', v=val, rgb=rgb_hex(hp[val]))
        if not m[i]:
            txt += tr(' (Daten außerhalb der Maske)')
        elif darken and (x + y) & 1:
            txt += tr(' (Abdunkelung „ausgewählt“)')
        elif val == bg_hw and not d[i]:
            txt += tr(' (Maske, Hintergrund)')
        return txt + (' · sel_data' if use_sel else '')

    return Rendered(w, h, colors, describe)


def planes_of(item: Item, planes: int, selected: bool = False) -> list[tuple[str, Bitmap]]:
    """Individual planes and mask of a variant, for the split view."""
    v = item.variants.get(planes)
    if v is None:
        return []
    use_sel = selected and v.sel_data is not None
    data, mask = (v.sel_data, v.sel_mask) if use_sel else (v.data, v.mask)
    out = [(tr('E{n}', n=p) if data.planes > 1 else tr('Daten'), data.plane(p)) for p in range(data.planes)]
    if mask is not None:
        out.append((tr('Maske'), mask))
    return out


def render_bits(bm: Bitmap, label: str) -> Rendered:
    """A 1-plane bitmap in black on white."""
    d = bm.values
    colors = [BLACK_RGB if b else WHITE_RGB for b in d]
    return Rendered(bm.w, bm.h, colors, lambda x, y: f'{label}: Bit {d[y * bm.w + x]}')
