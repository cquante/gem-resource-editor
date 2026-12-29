# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Mouse cursors (MFORM) in a resource, as used by EmuTOS.

EmuTOS stores every mouse cursor as an image block (BITBLK) of 2 bytes × 37 rows;
these 74 bytes are an MFORM structure (include/aesdefs.h):

  word 0  mf_xhot      hotspot x
  word 1  mf_yhot      hotspot y
  word 2  mf_nplanes   number of planes (ignored by EmuTOS)
  word 3  mf_bg        mask color (VDI color)
  word 4  mf_fg        data color (VDI color)
  words 5–20           mask, 16 rows
  words 21–36          data, 16 rows

This is how the AES loads a custom EMUCURS.RSC at startup (aes/geminit.c,
load_mouse_cursors): exactly 8 BITBLKs, each 2 × 37, rsh_rssize at most
1024 bytes; BITBLK i becomes mouse cursor i (graf_mouse: ARROW … OUTLN_CROSS).
aes/mform.rsc, from which erd makes the built-in cursors, has the same format.

Drawing follows the VDI (vdi/vdi_mouse.c): the mask color where a mask bit is
set, on top of it the data color where a data bit is set; all other pixels stay
transparent. Colors as in set_mouse_form(): validate_color_index, then MAP_COL;
only the lower 4 bits of the hotspot count.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

import render
from i18n import tr
from rsc import Bitmap, Item, Resource

NUM_MOUSE_CURSORS = 8          # aes/geminit.c
CURSOR_RSC_SIZE = 1024
CURSOR_WIDTH = 2               # bytes per row in the BITBLK
CURSOR_HEIGHT = 37             # rows in the BITBLK (= 37 words of MFORM)
SIZE = 16                      # cursor: 16 × 16 pixels
CURSOR_NAMES = ('ARROW', 'TEXT_CRSR', 'HOURGLASS', 'POINT_HAND',
                'FLAT_HAND', 'THIN_CROSS', 'THICK_CROSS', 'OUTLN_CROSS')   # include/aesdefs.h


@dataclass(eq=False)
class MouseForm:
    index: int                           # number of the BITBLK (= graf_mouse number when loading)
    item: Item                           # the image block itself
    free_index: int | None = None        # number as a free image (for DEF names)
    xhot: int = 0
    yhot: int = 0
    nplanes: int = 1
    mask_color: int = 0                  # mf_bg
    data_color: int = 1                  # mf_fg
    mask: tuple[int, ...] = ()
    data: tuple[int, ...] = ()
    error: str | None = None             # not a mouse cursor: the reason

    @property
    def name(self) -> str:
        return CURSOR_NAMES[self.index] if self.index < len(CURSOR_NAMES) else ''

    @property
    def hot(self) -> tuple[int, int]:
        """Hotspot as used by the VDI."""
        return self.xhot & 0x0F, self.yhot & 0x0F

    def notes(self) -> list[str]:
        """Oddities that the VDI handles silently."""
        out = []
        if self.hot != (self.xhot, self.yhot):
            out.append(tr('Hotspot ({x}, {y}): EmuTOS nimmt nur die unteren 4 Bit → ({hx}, {hy})',
                          x=self.xhot, y=self.yhot, hx=self.hot[0], hy=self.hot[1]))
        if self.nplanes != 1:
            out.append(tr('mf_nplanes = {n}: vorgeschrieben ist 1, EmuTOS wertet es nicht aus', n=self.nplanes))
        return out


@dataclass(eq=False)
class CursorSet:
    forms: list[MouseForm]               # all BITBLKs of the file in table order
    problems: list[str] = field(default_factory=list)   # why EmuTOS does not load the file

    @property
    def valid(self) -> list[MouseForm]:
        return [f for f in self.forms if f.error is None]


def _is_cursor(item: Item) -> bool:
    return item.kind == 'image' and item.w == CURSOR_WIDTH * 8 and item.h == CURSOR_HEIGHT


def find(res: Resource) -> CursorSet | None:
    """
    Mouse cursors of the file, or None if it is not a cursor file. It counts as one if
    at least one BITBLK has the cursor size and either all BITBLKs have it (as erd
    requires) or the file contains no object trees.
    """
    bbs = res.bitblks
    ok = [_is_cursor(b) for b in bbs]
    if not any(ok) or (res.header['ntree'] and not all(ok)):
        return None

    free = next((g for g in res.groups if g.kind == 'free'), None)
    free_of = {it.offset: i for i, it in enumerate(free.items)} if free else {}

    forms = []
    for i, b in enumerate(bbs):
        f = MouseForm(i, b, free_of.get(b.offset))
        if b.kind == 'error':
            f.error = b.error
        elif not ok[i]:
            f.error = tr('{wb} Byte × {hl} Zeilen statt {w} × {h}: kein Mauszeiger',
                         wb=b.w // 8, hl=b.h, w=CURSOR_WIDTH, h=CURSOR_HEIGHT)
        else:
            # Bitmap.bits is always in Atari order (PC GEM already swapped)
            w = struct.unpack('>5h32H', b.variants[1].data.bits)
            f.xhot, f.yhot, f.nplanes, f.mask_color, f.data_color = w[:5]
            f.mask, f.data = w[5:21], w[21:37]
        forms.append(f)
    return CursorSet(forms, _load_problems(res))


def _load_problems(res: Resource) -> list[str]:
    """Checks of load_mouse_cursors() in aes/geminit.c, plus what it takes for granted."""
    h = res.header
    out = []
    if res.large:
        out.append(tr('großes Format (32 Bit): EmuTOS liest nur den Standardkopf'))
    if res.endian.startswith('Little'):
        out.append(tr('Little-Endian (PC-GEM): EmuTOS liest die Wörter in Atari-Reihenfolge'))
    if h['nbb'] != NUM_MOUSE_CURSORS:
        out.append(tr('{n} Bildblöcke statt {want} („Wrong number of mouse cursors“)', n=h['nbb'], want=NUM_MOUSE_CURSORS))
    if h['rssize'] > CURSOR_RSC_SIZE:
        out.append(tr('rsh_rssize {n} Byte, erlaubt sind {max} („Mouse cursor file is too big“)',
                      n=h['rssize'], max=CURSOR_RSC_SIZE))
    for i, b in enumerate(res.bitblks[:NUM_MOUSE_CURSORS]):
        if not _is_cursor(b):
            size = f'{b.w // 8} × {b.h}' if b.kind == 'image' else tr('unlesbar')
            out.append(tr('BITBLK {i}: {size} statt {w} × {h} („Invalid mouse cursor dimensions“)',
                          i=i, size=size, w=CURSOR_WIDTH, h=CURSOR_HEIGHT))
    return out


def register(pen: int, planes: int) -> int:
    """VDI color -> register as in set_mouse_form(): validate_color_index, MAP_COL, available planes."""
    if pen < 0 or pen >= 1 << planes:
        pen = render.BLACK                         # invalid: 1 (black)
    if pen < 16:
        return render.vdi_to_hw(pen, planes)
    return (15 if pen == 255 else pen) & ((1 << planes) - 1)     # EXTENDED_PALETTE


def bits(words: tuple[int, ...]) -> Bitmap:
    """16 rows of one word each as a 16 × 16 bitmap (to show mask and data separately)."""
    return Bitmap(SIZE, SIZE, 2, 1, struct.pack('>16H', *words))


def render_form(f: MouseForm, planes: int, pal: tuple[int, ...]) -> render.Rendered:
    """Draw the cursor the way the VDI puts it on a screen with `planes` planes."""
    hp = render.hw_palette(pal, planes)
    mreg, dreg = register(f.mask_color, planes), register(f.data_color, planes)
    colors: list[int | None] = []
    regs: list[int | None] = []
    for y in range(SIZE):
        for x in range(SIZE):
            bit = 0x8000 >> x
            reg = dreg if f.data[y] & bit else mreg if f.mask[y] & bit else None
            regs.append(reg)
            colors.append(None if reg is None else hp[reg])

    def describe(x: int, y: int) -> str:
        bit = 0x8000 >> x
        parts = []
        if f.data[y] & bit:
            parts.append(tr('Daten über Maske') if f.mask[y] & bit else tr('Daten'))
        elif f.mask[y] & bit:
            parts.append(tr('Maske'))
        else:
            parts.append(tr('durchsichtig'))
        reg = regs[y * SIZE + x]
        if reg is not None:
            parts.append(f'Register {reg} ({render.rgb_hex(hp[reg])})')
        if (x, y) == f.hot:
            parts.append(tr('Hotspot'))
        return ' · '.join(parts)

    return render.Rendered(SIZE, SIZE, colors, describe)
