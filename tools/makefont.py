#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Generates src/gemsystem.ttf from the 8×16 system font of EmuTOS (src/fonts.py).

Every pixel becomes a square of 64 units, 16 pixels make one em. At a font size of
16 pixels (and multiples of it) the font therefore appears pixel-exact.
The characters are at their Unicode positions according to rsc.atari_chr().
Needs only Python, no further libraries.
"""

import struct
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / 'src'
sys.path.insert(0, str(SRC))

from fonts import FONT_8X16 as F  # noqa: E402
from rsc import atari_chr  # noqa: E402

U = 64
ASCENT, DESCENT = F.top * U, (F.height - F.top) * U
ADVANCE = F.width * U
FAMILY = 'GEM System 8x16'
COPYRIGHT = ('Glyphs from EmuTOS (bios/fnt_st_8x16.c), Copyright (C) 2001-2021 The EmuTOS development team. '
             'Licensed under the GNU General Public License, version 2 or later.')


def boxes(c):
    """Set pixels as rectangles (x0, y0, x1, y1): runs per row, equal ones below each other merged."""
    done, open_ = [], {}
    for y in range(F.height + 1):
        bits = F.row(c, y) if y < F.height else 0
        runs, x = [], 0
        while x < 8:
            if bits & (0x80 >> x):
                s = x
                while x < 8 and bits & (0x80 >> x):
                    x += 1
                runs.append((s, x))
            else:
                x += 1
        for run in [r for r in open_ if r not in runs]:
            done.append((run[0], open_.pop(run), run[1], y))
        for run in runs:
            open_.setdefault(run, y)
    return done


def glyph(c):
    rects = boxes(c)
    if not rects:
        return b'', None, 0
    pts = []
    for x0, y0, x1, y1 in rects:                       # clockwise, y upwards
        l, r, t, b = x0 * U, x1 * U, ASCENT - y0 * U, ASCENT - y1 * U
        pts += [(l, t), (r, t), (r, b), (l, b)]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    box = (min(xs), min(ys), max(xs), max(ys))
    out = struct.pack('>h4h', len(rects), *box)
    out += b''.join(struct.pack('>H', 4 * i + 3) for i in range(len(rects))) + struct.pack('>H', 0)
    out += bytes([1]) * len(pts)
    for vals in (xs, ys):
        prev = 0
        for v in vals:
            out += struct.pack('>h', v - prev)
            prev = v
    return out + bytes(-len(out) % 4), box, len(rects)


def cmap(mapping):
    segs = []
    for u in sorted(mapping):
        if segs and u == segs[-1][1] + 1 and mapping[u] - u == segs[-1][2]:
            segs[-1][1] = u
        else:
            segs.append([u, u, mapping[u] - u])
    segs.append([0xFFFF, 0xFFFF, 1])
    n = len(segs)
    e = n.bit_length() - 1
    sr = 2 << e
    arr = lambda vals: b''.join(struct.pack('>H', v & 0xFFFF) for v in vals)
    body = (arr([2 * n, sr, e, 2 * n - sr]) + arr(s[1] for s in segs) + arr([0]) + arr(s[0] for s in segs)
            + arr(s[2] for s in segs) + arr([0] * n))
    table = struct.pack('>HHH', 4, len(body) + 6, 0) + body
    return struct.pack('>HHHHIHHI', 0, 2, 0, 3, 20, 3, 1, 20) + table


def names():
    recs = {0: COPYRIGHT, 1: FAMILY, 2: 'Regular', 3: FAMILY + ' 1.0', 4: FAMILY, 5: 'Version 1.0',
            6: 'GEMSystem8x16', 13: 'GNU General Public License, version 2 or later',
            14: 'https://www.gnu.org/licenses/old-licenses/gpl-2.0.html'}
    head, data = b'', b''
    for nid, text in sorted(recs.items()):
        raw = text.encode('utf-16-be')
        head += struct.pack('>6H', 3, 1, 0x409, nid, len(raw), len(data))
        data += raw
    return struct.pack('>HHH', 0, len(recs), 6 + len(head)) + head + data


def build():
    mapping = {0xA0: 0x21}                             # no-break space
    for c in range(0x20, 0x100):
        mapping.setdefault(ord(atari_chr(c)), c + 1)   # glyph 0 = .notdef
    for c in [*range(1, 0x20), 0x7F]:                  # control characters as in rsc.to_edit()
        mapping[0x2421 if c == 0x7F else 0x2400 + c] = c + 1
    glyphs = [glyph(0x7F)] + [glyph(c) for c in range(256)]
    loca, glyf = [0], b''
    for data, _, _ in glyphs:
        glyf += data
        loca.append(len(glyf))
    n = len(glyphs)
    used = [g[1] for g in glyphs if g[1]]
    x0, y0 = min(b[0] for b in used), min(b[1] for b in used)
    x1, y1 = max(b[2] for b in used), max(b[3] for b in used)
    contours = max(g[2] for g in glyphs)
    date = 3850000000                                  # fixed, so that the file is reproducible
    tables = {
        b'head': struct.pack('>IIIIHHQQ4hHHhhh', 0x10000, 0x10000, 0, 0x5F0F3CF5, 3, 1024, date, date,
                             x0, y0, x1, y1, 0, 8, 2, 1, 0),
        b'hhea': struct.pack('>I3hH3h3h4hhH', 0x10000, ASCENT, -DESCENT, 0, ADVANCE, 0, 0, x1,
                             1, 0, 0, 0, 0, 0, 0, 0, n),
        b'maxp': struct.pack('>I14H', 0x10000, n, 4 * contours, contours, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0),
        b'OS/2': struct.pack('>HhHHH10hh10s4I4sHHH3hHHIIhhHHH', 4, ADVANCE, 400, 5, 0,
                             512, 512, 0, 128, 512, 512, 0, 384, 64, 320, 0,
                             bytes([2, 0, 5, 9, 0, 0, 0, 0, 0, 0]), 0x000000FF, 0, 0, 0, b'EMUT',
                             0x40, 0x20, 0xFFFF, ASCENT, -DESCENT, 0, ASCENT, DESCENT, 1, 0,
                             7 * U, 10 * U, 0, 0x20, 1),
        b'hmtx': b''.join(struct.pack('>Hh', ADVANCE, g[1][0] if g[1] else 0) for g in glyphs),
        b'cmap': cmap(mapping),
        b'loca': b''.join(struct.pack('>I', o) for o in loca),
        b'glyf': glyf,
        b'name': names(),
        b'post': struct.pack('>IIhhIIIII', 0x30000, 0, -2 * U, U, 1, 0, 0, 0, 0),
    }
    k = len(tables)
    e = k.bit_length() - 1
    out = struct.pack('>IHHHH', 0x10000, k, 16 << e, e, 16 * k - (16 << e))
    pos, body = 12 + 16 * k, b''
    csum = lambda d: sum(struct.unpack(f'>{(len(d) + 3) // 4}I', d + bytes(-len(d) % 4))) & 0xFFFFFFFF
    head_at = 0
    for tag in sorted(tables):
        d = tables[tag]
        if tag == b'head':
            head_at = pos + len(body)
        out += struct.pack('>4sIII', tag, csum(d), pos + len(body), len(d))
        body += d + bytes(-len(d) % 4)
    font = bytearray(out + body)
    font[head_at + 8:head_at + 12] = struct.pack('>I', (0xB1B0AFBA - csum(bytes(font))) & 0xFFFFFFFF)
    return bytes(font)


if __name__ == '__main__':
    target = SRC / 'gemsystem.ttf'
    target.write_bytes(build())
    print(target, target.stat().st_size, 'Byte')
