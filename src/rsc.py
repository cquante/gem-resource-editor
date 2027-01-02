# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Parser for GEM resource files (*.RSC)

- Atari format (big-endian) and PC GEM format (little-endian), detected automatically
- images from G_IMAGE (BITBLK), G_ICON (ICONBLK) and G_CICON (CICONBLK)
- color icon extension (rsh_vrsn & 4), structure as in EmuTOS aes/gemrslib.c
- free images (rsh_frimg) and unreferenced image blocks
- names from the accompanying name file (HRD, DEF, RSD, DFN, RSO, RSM; optional)

All bitmaps are in standard format: plane by plane, row by row,
most significant bit = leftmost pixel.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from i18n import tr

G_IMAGE, G_USERDEF, G_ICON, G_CICON = 23, 24, 31, 33
INDIRECT = 0x0100

OBJ_TYPES = {
    20: 'G_BOX', 21: 'G_TEXT', 22: 'G_BOXTEXT', 23: 'G_IMAGE', 24: 'G_USERDEF',
    25: 'G_IBOX', 26: 'G_BUTTON', 27: 'G_BOXCHAR', 28: 'G_STRING', 29: 'G_FTEXT',
    30: 'G_FBOXTEXT', 31: 'G_ICON', 32: 'G_TITLE', 33: 'G_CICON',
    38: 'G_SHORTCUT',
}
IMAGE_TYPES = (G_IMAGE, G_ICON, G_CICON)
STRING_TYPES = (26, 28, 32, 38)      # G_BUTTON, G_STRING, G_TITLE, G_SHORTCUT
TEXT_TYPES = (21, 22, 29, 30)        # G_TEXT, G_BOXTEXT, G_FTEXT, G_FBOXTEXT

HEADER_FIELDS = (
    'vrsn', 'object', 'tedinfo', 'iconblk', 'bitblk', 'frstr', 'string', 'imdata', 'frimg',
    'trindex', 'nobs', 'ntree', 'nted', 'nib', 'nbb', 'nstring', 'nimages', 'rssize',
)

SIZEOF_OBJECT, SIZEOF_TEDINFO, SIZEOF_ICONBLK, SIZEOF_BITBLK, SIZEOF_CICON = 24, 28, 34, 14, 22
SIZEOF_USERBLK = 8

# Atari ST character set 0x80..0xFF (largely CP437 up to 0xA8, but 0x9E = ß)
ATARI_HIGH = ('ÇüéâäàåçêëèïîìÄÅÉæÆôöòûùÿÖÜ¢£¥ßƒáíóúñÑªº¿⌐¬½¼¡«»ãõØøœŒÀÃÕ¨´†¶©®™ĳĲ'
              'אבגדהוזחטיכלמנסעפצקרשתןךםףץ§∧∞αβΓπΣσµτΦΘΩδ∮φ∈∩≡±≥≤⌠⌡÷≈°•·√ⁿ²³¯')
assert len(ATARI_HIGH) == 128


class RscError(Exception):
    """Error while reading a resource file."""


def hexoff(n: int) -> str:
    return f'0x{n:04X}'


def atari_chr(c: int) -> str:
    """Character of the Atari ST character set."""
    if c < 0x80:
        return chr(c)
    return ATARI_HIGH[c - 0x80] if c - 0x80 < len(ATARI_HIGH) else '·'


def atari_decode(raw: bytes) -> str:
    return ''.join(map(atari_chr, raw))


_ENCODE = {atari_chr(c): c for c in range(255, 0, -1)}


def encodable(char: str) -> bool:
    return char in _ENCODE


def atari_encode(text: str) -> bytes:
    """Text to the Atari character set; ValueError names the first character missing there."""
    for ch in text:
        if ch not in _ENCODE:
            raise ValueError(ch)
    return bytes(_ENCODE[ch] for ch in text)


def to_edit(raw: bytes) -> str:
    """
    Lossless text for input fields: control characters (on the Atari arrows, check mark, digits …)
    as U+2401 to U+241F, 0x7F as U+2421. The GEM font shows the Atari character there.
    """
    return ''.join(chr(0x2400 + c) if c < 0x20 else '\u2421' if c == 0x7F else atari_chr(c) for c in raw)


def from_edit(text: str) -> bytes:
    """Inverse of to_edit(); ValueError names the first character the Atari does not have."""
    out = bytearray()
    for ch in text:
        if 0x2401 <= ord(ch) <= 0x241F:
            out.append(ord(ch) - 0x2400)
        elif ch == '\u2421':
            out.append(0x7F)
        elif ch == '\xa0':                                 # no-break space from foreign text
            out.append(0x20)
        elif ch < ' ' or ch not in _ENCODE:
            raise ValueError(ch)
        else:
            out.append(_ENCODE[ch])
    return bytes(out)


# --------------------------------------------------------------------------- Data types

@dataclass(eq=False)
class Bitmap:
    w: int
    h: int
    stride: int          # bytes per row
    planes: int
    bits: bytes

    @cached_property
    def values(self) -> list[int]:
        """Pixel values (planes combined), row by row, length w*h."""
        w, h, s = self.w, self.h, self.stride
        out = [0] * (w * h)
        top = s * 8 - 1
        plane_bytes = s * h
        for p in range(self.planes):
            bit = 1 << p
            base = p * plane_bytes
            for y in range(h):
                row = int.from_bytes(self.bits[base + y * s:base + (y + 1) * s], 'big')
                if not row:
                    continue
                o = y * w
                for x in range(w):
                    if (row >> (top - x)) & 1:
                        out[o + x] |= bit
        return out

    def plane(self, p: int) -> Bitmap:
        """A single plane as a 1-plane bitmap."""
        n = self.stride * self.h
        return Bitmap(self.w, self.h, self.stride, 1, self.bits[p * n:(p + 1) * n])


@dataclass(eq=False)
class Variant:
    """One rendition of an image with a certain number of planes."""
    planes: int
    data: Bitmap
    mask: Bitmap | None = None
    sel_data: Bitmap | None = None
    sel_mask: Bitmap | None = None
    mono: bool = False   # mono fallback icon of a color icon


@dataclass(eq=False)
class Item:
    label: str
    obj_type: str
    kind: str = 'error'          # 'image' | 'icon' | 'cicon' | 'error'
    tree: int | None = None
    obj: int | None = None       # object number within the tree
    offset: int | None = None    # file offset of the image block
    end: int | None = None       # end of the block in the file (color icons: including all data)
    cicon_index: int | None = None
    w: int = 0
    h: int = 0
    text: str = ''
    char: int = 0
    fg: int = 1                  # VDI colors from ib_char
    bg: int = 0
    xchar: int = 0
    ychar: int = 0
    xicon: int = 0               # position of image and text in the object (ICONBLK)
    yicon: int = 0
    xtext: int = 0
    ytext: int = 0
    wtext: int = 0
    htext: int = 0
    text_raw: bytes = b''        # icon text as original bytes
    color: int = 1               # bi_color of a BITBLK
    variants: dict[int, Variant] = field(default_factory=dict)
    error: str | None = None
    levels: list[tuple[Variant, bytes]] = field(default_factory=list)   # color icons: all levels in
                                 # file order with CICON header (22 bytes); the mono fallback image first


@dataclass(eq=False)
class Group:
    kind: str                    # 'tree' | 'orphans' | 'free' | 'unref'
    title: str
    items: list[Item] = field(default_factory=list)
    index: int | None = None     # tree number
    object_count: int = 0
    error: str | None = None


@dataclass(eq=False)
class Tedinfo:
    offset: int
    text: bytes                  # te_ptext
    template: bytes              # te_ptmplt
    valid: bytes                 # te_pvalid
    font: int = 3                # 3 = IBM, 5 = SMALL (AES 4: 0..2 = GDOS)
    fontid: int = 0
    just: int = 0                # 0 left, 1 right, 2 centered
    color: int = 0               # color word as for G_BOX
    fontsize: int = 0
    thickness: int = 0
    txtlen: int = 0
    tmplen: int = 0


@dataclass(eq=False)
class Object:
    index: int                   # index in the object array of the file
    offset: int                  # file offset
    next: int                    # ob_next/ob_head/ob_tail, relative to the tree root
    head: int
    tail: int
    type: int                    # ob_type & 0xFF
    ext_type: int                # ob_type >> 8
    flags: int
    state: int
    raw_spec: int                # ob_spec as stored
    x: int                       # ob_x … ob_height as stored:
    y: int                       #   low byte characters, high byte pixels (signed)
    w: int
    h: int
    spec: int = -1               # ob_spec after resolving INDIRECT
    tree: int | None = None
    obj: int | None = None       # object number in the tree
    text: bytes | None = None    # G_STRING, G_BUTTON, G_TITLE, G_SHORTCUT
    ted: Tedinfo | None = None   # G_TEXT, G_BOXTEXT, G_FTEXT, G_FBOXTEXT
    item: Item | None = None     # G_IMAGE, G_ICON, G_CICON
    user: tuple[int, int] | None = None      # G_USERDEF: ub_code and ub_parm, None without a USERBLK in the file
    error: str | None = None
    children: list[Object] = field(default_factory=list)

    def __post_init__(self):
        if self.spec == -1:
            self.spec = self.raw_spec


@dataclass(eq=False)
class Tree:
    index: int
    root: Object | None = None
    objects: list[Object] = field(default_factory=list)      # in index order
    error: str | None = None


@dataclass(eq=False)
class FreeString:
    index: int
    offset: int
    raw: bytes                   # original bytes (Atari character set), without NUL
    error: str | None = None

    @property
    def text(self) -> str:
        return atari_decode(self.raw)


@dataclass(eq=False)
class Resource:
    endian: str
    header: dict[str, int]
    extended: bool
    file_size: int
    object_count: int
    cicon_count: int
    groups: list[Group]
    planes: list[int]
    warnings: list[str]
    strings: list[FreeString] = field(default_factory=list)
    large: bool = False          # large format with 32-bit offsets
    objects: list[Object] = field(default_factory=list)      # all of them, in file order
    trees: list[Tree] = field(default_factory=list)
    orphans: list[Object] = field(default_factory=list)      # belonging to no tree
    bitblks: list[Item] = field(default_factory=list)        # all BITBLKs in table order


@dataclass(eq=False)
class DefNames:
    trees: dict[int, str]
    objects: dict[tuple[int, int], str]
    strings: dict[int, str] = field(default_factory=dict)     # free strings and alerts
    images: dict[int, str] = field(default_factory=dict)      # free images
    tree_types: dict[int, int] = field(default_factory=dict)  # DEF_MENU, DEF_DIALOG …
    warnings: list[str] = field(default_factory=list)         # oddities found while reading
    notes: dict[tuple[str, int, int], str] = field(default_factory=dict)       # comments (RSO only), keys as in namefiles.Names


# --------------------------------------------------------------------------- Reading

class Reader:
    def __init__(self, data: bytes, little: bool):
        self.data = data
        self.len = len(data)
        self.little = little
        e = '<' if little else '>'
        self._w, self._sw, self._l = struct.Struct(e + 'H'), struct.Struct(e + 'h'), struct.Struct(e + 'I')

    def check(self, o: int, n: int) -> None:
        if o < 0 or o + n > self.len:
            raise RscError(tr('Zugriff außerhalb der Datei (Offset {o}, {n} Byte)', o=hexoff(o), n=n))

    def b(self, o: int) -> int:
        self.check(o, 1)
        return self.data[o]

    def w(self, o: int) -> int:
        self.check(o, 2)
        return self._w.unpack_from(self.data, o)[0]

    def sw(self, o: int) -> int:
        self.check(o, 2)
        return self._sw.unpack_from(self.data, o)[0]

    def l(self, o: int) -> int:
        self.check(o, 4)
        return self._l.unpack_from(self.data, o)[0]

    def str(self, o: int, limit: int = 128) -> str:
        """NUL-terminated string in the Atari character set."""
        if not o or o >= self.len:
            return ''
        return atari_decode(self.data[o:o + limit].split(b'\0', 1)[0])

    def raw(self, o: int, limit: int = 128) -> bytes:
        """NUL-terminated string as bytes, no error if the end is missing."""
        if not o or o >= self.len:
            return b''
        return self.data[o:o + limit].split(b'\0', 1)[0]

    def cstr(self, o: int, limit: int = 1024) -> bytes:
        """NUL-terminated string as bytes; an error if the end is missing."""
        self.check(o, 1)
        end = self.data.find(b'\0', o, o + limit)
        if end < 0:
            raise RscError(tr('Zeichenkette bei {o} ohne Ende (NUL) innerhalb von {n} Byte', o=hexoff(o), n=limit))
        return self.data[o:end]

    def bitmap(self, o: int, w: int, h: int, stride: int, planes: int) -> Bitmap:
        """Read a bitmap; in PC GEM files (little-endian) the image words are byte-swapped."""
        n = stride * h * planes
        self.check(o, n)
        bits = self.data[o:o + n]
        if self.little and stride % 2 == 0:
            swapped = bytearray(n)
            swapped[0::2] = bits[1::2]
            swapped[1::2] = bits[0::2]
            bits = bytes(swapped)
        return Bitmap(w, h, stride, planes, bits)


def _read_header(r: Reader) -> dict[str, int]:
    """
    Standard header: 18 words. Large format for files above 64 KB (rsh_vrsn & 3 == 3,
    e.g. ORCS, ResourceMaster, Interface): version, identifier, then 17 longwords.
    """
    vrsn = r.w(0)
    if vrsn & 3 == 3:
        h = {'vrsn': vrsn, 'extvrsn': r.w(2)}
        h.update({name: r.l(4 + 4 * i) for i, name in enumerate(HEADER_FIELDS[1:])})
        return h
    return {name: r.w(i * 2) for i, name in enumerate(HEADER_FIELDS)}


def _header_problems(h: dict[str, int], size: int) -> list[str]:
    p = []
    if h['vrsn'] & ~0x0007:
        p.append(tr('unbekannte Version {v}', v=hexoff(h['vrsn'])))
    if h['rssize'] < (head := 72 if 'extvrsn' in h else 36):              # the AES reads that many bytes
        p.append(tr('rsh_rssize ({n}) kleiner als der Header ({size})', n=h['rssize'], size=head))
    if h['rssize'] > size:
        p.append(tr('rsh_rssize ({n}) größer als die Datei ({size})', n=h['rssize'], size=size))
    for off, cnt, sz in (('object', 'nobs', SIZEOF_OBJECT), ('tedinfo', 'nted', SIZEOF_TEDINFO),
                         ('iconblk', 'nib', SIZEOF_ICONBLK), ('bitblk', 'nbb', SIZEOF_BITBLK),
                         ('trindex', 'ntree', 4), ('frstr', 'nstring', 4), ('frimg', 'nimages', 4)):
        if h[off] > size or h[off] + h[cnt] * sz > size:
            p.append(tr('rsh_{off} + rsh_{cnt} liegt außerhalb der Datei', off=off, cnt=cnt))
    return p


def _read_object(r: Reader, base: int, i: int) -> Object:
    o = base + i * SIZEOF_OBJECT
    t = r.w(o + 6)
    return Object(i, o, r.sw(o), r.sw(o + 2), r.sw(o + 4), t & 0xff, t >> 8,
                  r.w(o + 8), r.w(o + 10), r.l(o + 12),
                  r.w(o + 16), r.w(o + 18), r.w(o + 20), r.w(o + 22))


def read_tedinfo(r: Reader, o: int) -> Tedinfo:
    r.check(o, SIZEOF_TEDINFO)
    ptext, ptmplt, pvalid = r.l(o), r.l(o + 4), r.l(o + 8)
    return Tedinfo(o, r.cstr(ptext) if ptext else b'', r.cstr(ptmplt) if ptmplt else b'',
                   r.cstr(pvalid) if pvalid else b'',
                   font=r.sw(o + 12), fontid=r.w(o + 14), just=r.sw(o + 16), color=r.w(o + 18),
                   fontsize=r.w(o + 20), thickness=r.sw(o + 22), txtlen=r.sw(o + 24),
                   tmplen=r.sw(o + 26))


def _decode_object(r: Reader, obj: Object) -> None:
    """Resolve ob_spec (INDIRECT) and read the string or TEDINFO."""
    try:
        if obj.flags & INDIRECT:
            obj.spec = r.l(obj.raw_spec)
        if obj.type in STRING_TYPES:
            obj.text = r.cstr(obj.spec)
        elif obj.type in TEXT_TYPES:
            obj.ted = read_tedinfo(r, obj.spec)
        elif obj.type == G_USERDEF and 36 <= obj.spec <= r.len - SIZEOF_USERBLK and obj.spec % 2 == 0:
            obj.user = r.l(obj.spec), r.l(obj.spec + 4)
    except RscError as e:
        obj.error = str(e)


def _iconblk_fields(r: Reader, o: int) -> dict[str, int]:
    ch = r.w(o + 12)
    return dict(pmask=r.l(o), pdata=r.l(o + 4), ptext=r.l(o + 8),
                char=ch & 0xff, fg=(ch >> 12) & 15, bg=(ch >> 8) & 15,
                xchar=r.sw(o + 14), ychar=r.sw(o + 16),
                xicon=r.sw(o + 18), yicon=r.sw(o + 20), wicon=r.w(o + 22), hicon=r.w(o + 24),
                xtext=r.sw(o + 26), ytext=r.sw(o + 28), wtext=r.w(o + 30), htext=r.w(o + 32))


def _icon_stride(ib: dict[str, int], warnings: list[str], what: str) -> int:
    w, h = ib['wicon'], ib['hicon']
    if not (0 < w <= 1024 and 0 < h <= 1024):
        raise RscError(tr('unplausible Icongröße {w}×{h}', w=w, h=h))
    if w % 16:
        warnings.append(tr('{what}: Breite {w} ist kein Vielfaches von 16', what=what, w=w))
    return (w + 15) // 16 * 2


def _icon_attrs(ib: dict[str, int]) -> dict:
    return dict(w=ib['wicon'], h=ib['hicon'], char=ib['char'], fg=ib['fg'], bg=ib['bg'],
                xchar=ib['xchar'], ychar=ib['ychar'], xicon=ib['xicon'], yicon=ib['yicon'],
                xtext=ib['xtext'], ytext=ib['ytext'], wtext=ib['wtext'], htext=ib['htext'])


def _parse_bitblk(r: Reader, o: int) -> dict:
    pdata, wb, hl = r.l(o), r.w(o + 4), r.w(o + 6)
    if not (0 < wb <= 256 and 0 < hl <= 2048):
        raise RscError(tr('unplausible Bildgröße {wb} Byte × {hl} Zeilen', wb=wb, hl=hl))
    return dict(kind='image', offset=o, w=wb * 8, h=hl, color=r.w(o + 12) & 15,
                variants={1: Variant(1, r.bitmap(pdata, wb * 8, hl, wb, 1))})


def _parse_iconblk(r: Reader, o: int, warnings: list[str], what: str) -> dict:
    ib = _iconblk_fields(r, o)
    stride = _icon_stride(ib, warnings, what)
    w, h = ib['wicon'], ib['hicon']
    return dict(kind='icon', offset=o, text=r.str(ib['ptext'], 64), text_raw=r.raw(ib['ptext'], 64),
                **_icon_attrs(ib),
                variants={1: Variant(1, r.bitmap(ib['pdata'], w, h, stride, 1),
                                     r.bitmap(ib['pmask'], w, h, stride, 1))})


def _parse_cicons(r: Reader, h: dict[str, int], warnings: list[str]) -> list[dict]:
    """
    Color icons. Behind rsh_rssize there is a longword array:
      [0] file size, [1] offset of the CICONBLK table, [2..] further ones, 0 = end.
    The table contains one placeholder per icon and ends with -1L; the CICONBLKs
    follow directly after it:
      ICONBLK (34) · number of CICONs (4) · mono data · mono mask · text (12)
      per CICON: header (22) · data (n planes) · mask · [sel. data · sel. mask]
    """
    ext = h['rssize']
    if ext + 8 > r.len:
        warnings.append(tr('Erweitertes Format angekündigt, aber keine Erweiterungstabelle vorhanden'))
        return []
    table = r.l(ext + 4)
    if table in (0, 0xFFFFFFFF):
        return []

    n = 0
    while r.l(table + 4 * n) != 0xFFFFFFFF:
        n += 1
        if n > 4096:
            raise RscError(tr('CICONBLK-Tabelle ohne Endekennung (-1L)'))

    icons = []
    p = table + 4 * (n + 1)
    for i in range(n):
        what = tr('Farb-Icon {i}', i=i)
        start = p
        ib = _iconblk_fields(r, p)
        nres = r.l(p + SIZEOF_ICONBLK)
        if nres > 32:
            raise RscError(tr('{what}: unplausible Anzahl Farbstufen ({n})', what=what, n=nres))
        stride = _icon_stride(ib, warnings, what)
        w, hh = ib['wicon'], ib['hicon']
        pb = stride * hh                                     # bytes per plane
        p += SIZEOF_ICONBLK + 4

        variants = {1: Variant(1, r.bitmap(p, w, hh, stride, 1),
                               r.bitmap(p + pb, w, hh, stride, 1), mono=True)}
        levels = [(variants[1], b'')]
        p += 2 * pb
        text, text_raw = r.str(p, 12), r.raw(p, 12)
        p += 12

        for _ in range(nres):
            planes = r.w(p)
            has_sel = r.l(p + 10) != 0
            if not 1 <= planes <= 32:
                raise RscError(tr('{what}: unplausible Ebenenzahl {n}', what=what, n=planes))
            r.check(p, SIZEOF_CICON)
            head = r.data[p:p + SIZEOF_CICON]
            p += SIZEOF_CICON
            v = Variant(planes, r.bitmap(p, w, hh, stride, planes),
                        r.bitmap(p + planes * pb, w, hh, stride, 1))
            p += (planes + 1) * pb
            if has_sel:
                v.sel_data = r.bitmap(p, w, hh, stride, planes)
                v.sel_mask = r.bitmap(p + planes * pb, w, hh, stride, 1)
                p += (planes + 1) * pb
            levels.append((v, head))
            # A real 1-plane CICON replaces the mono fallback icon, since the AES would use it.
            old = variants.get(planes)
            if old is not None and not old.mono:
                warnings.append(tr('{what}: Farbstufe mit {n} Ebenen doppelt vorhanden, nur die erste wird gezeigt',
                                   what=what, n=planes))
            else:
                variants[planes] = v

        icons.append(dict(kind='cicon', offset=start, end=p, cicon_index=i, text=text, text_raw=text_raw,
                          variants=variants, levels=levels, **_icon_attrs(ib)))
    return icons


def _build_tree(objects: list[Object], root: int, t: int, assigned: set[int], linked: set[int]) -> list[int]:
    """
    Objects of a tree (traversal via head/next), in index order.
    ob_head/ob_next count relative to the tree root; the last sibling points back
    to the parent with ob_next. Along the way the tree number, object number and
    child lists are filled in (safe against loops, without recursion).
    """
    n = len(objects)
    seen: set[int] = set()                      # relative indices
    linked.add(root)                            # linked: already entered as a child somewhere
    stack = [0]                                 # in the file; each one only once, so that broken
                                                # references form no diamonds
    while stack:
        rel = stack.pop()
        if rel < 0 or root + rel >= n or rel in seen:
            continue
        seen.add(rel)
        obj = objects[root + rel]
        mine = root + rel not in assigned
        if mine:
            assigned.add(root + rel)
            obj.tree, obj.obj, obj.children = t, rel, []
        c, guard = obj.head, 0
        while c >= 0 and c != rel and root + c < n and guard < n:
            if mine and root + c not in linked:
                linked.add(root + c)
                obj.children.append(objects[root + c])
            stack.append(c)
            c = objects[root + c].next
            guard += 1
    return sorted(root + rel for rel in seen)


# --------------------------------------------------------------------------- Main functions

def parse(data: bytes) -> Resource:
    size = len(data)
    if size < 36:
        raise RscError(tr('Datei zu kurz für einen RSC-Header (36 Byte)'))

    candidates = []
    for little in (False, True):
        r = Reader(data, little)
        try:
            h = _read_header(r)
        except RscError as e:
            candidates.append((r, {}, [str(e)]))
            continue
        candidates.append((r, h, _header_problems(h, size)))
    try:
        r, h, _ = next(c for c in candidates if not c[2])
    except StopIteration:
        raise RscError(tr('Kein gültiger RSC-Header: {why}', why='; '.join(candidates[0][2]))) from None

    warnings: list[str] = []
    extended = bool(h['vrsn'] & 4)
    large = 'extvrsn' in h
    objects = [_read_object(r, h['object'], i) for i in range(h['nobs'])]

    # Some editors (e.g. ResourceMaster 3) write the color icon extension without
    # setting bit 2 in rsh_vrsn. It can be recognized by the file size, which is
    # the first longword behind rsh_rssize.
    if not extended and any(o.type == G_CICON for o in objects):
        ext = h['rssize']
        if ext + 8 <= size and r.l(ext) == size:
            extended = True
            warnings.append(tr('Farb-Icon-Erweiterung vorhanden, obwohl rsh_vrsn sie nicht ankündigt'))

    cicons: list[dict] = []
    if extended:
        try:
            cicons = _parse_cicons(r, h, warnings)
        except RscError as e:
            warnings.append(tr('Farb-Icons konnten nicht gelesen werden: {e}', e=e))

    for obj in objects:
        _decode_object(r, obj)

    used_bitblk: set[int] = set()
    used_iconblk: set[int] = set()
    used_cicon: set[int] = set()

    def image_for_object(obj: Object) -> dict:
        spec = obj.spec
        if obj.type == G_IMAGE:
            used_bitblk.add(spec)
            return _parse_bitblk(r, spec)
        if obj.type == G_ICON:
            used_iconblk.add(spec)
            return _parse_iconblk(r, spec, warnings, tr('Objekt {n}', n=obj.index))
        # G_CICON: ob_spec is the index into the CICONBLK table
        if spec >= len(cicons):
            raise RscError(tr('verweist auf Farb-Icon {n}, vorhanden sind {count}', n=spec, count=len(cicons)))
        used_cicon.add(spec)
        return cicons[spec]

    def make_item(item: Item, fn) -> Item:
        try:
            for k, v in fn().items():
                setattr(item, k, v)
        except RscError as e:
            warnings.append(f'{item.label}: {e}')
            item.kind, item.error, item.variants = 'error', str(e), {}
        return item

    groups: list[Group] = []
    trees: list[Tree] = []
    in_tree: set[int] = set()
    assigned: set[int] = set()
    linked: set[int] = set()

    # trees in the order of rsh_trindex
    for t in range(h['ntree']):
        group = Group('tree', tr('Baum {n}', n=t), index=t)
        groups.append(group)
        tree = Tree(t)
        trees.append(tree)
        root_off = r.l(h['trindex'] + 4 * t)
        rel = root_off - h['object']
        if rel < 0 or rel % SIZEOF_OBJECT or rel // SIZEOF_OBJECT >= h['nobs']:
            group.error = tree.error = tr('Wurzelobjekt bei {o} ist kein gültiges Objekt', o=hexoff(root_off))
            warnings.append(tr('Baum {n}: {error}', n=t, error=group.error))
            continue
        root = rel // SIZEOF_OBJECT
        members = _build_tree(objects, root, t, assigned, linked)
        group.object_count = len(members)
        tree.root = objects[root]
        tree.objects = [objects[i] for i in members]
        for idx in members:
            in_tree.add(idx)
            obj = objects[idx]
            if obj.type in IMAGE_TYPES:
                item = make_item(
                    Item(f'Obj {idx - root}', OBJ_TYPES[obj.type], tree=t, obj=idx - root),
                    lambda obj=obj: image_for_object(obj))
                group.items.append(item)
                if obj.item is None:
                    obj.item = item

    # objects belonging to no tree
    orphan_objects = [o for o in objects if o.index not in in_tree]
    orphans = [o for o in orphan_objects if o.type in IMAGE_TYPES]
    if orphans:
        items = []
        for o in orphans:
            o.item = make_item(Item(tr('Objekt {n}', n=o.index), OBJ_TYPES[o.type]), lambda o=o: image_for_object(o))
            items.append(o.item)
        groups.append(Group('orphans', tr('Objekte außerhalb aller Bäume'), items))

    # free images
    if h['nimages']:
        def free_image(i: int) -> dict:
            o = r.l(h['frimg'] + 4 * i)
            used_bitblk.add(o)
            return _parse_bitblk(r, o)
        groups.append(Group('free', tr('Freie Bilder'), [
            make_item(Item(tr('Bild {n}', n=i), 'BITBLK'), lambda i=i: free_image(i))
            for i in range(h['nimages'])]))

    # image blocks nothing refers to
    unref: list[Item] = []
    for i in range(h['nib']):
        o = h['iconblk'] + i * SIZEOF_ICONBLK
        if o not in used_iconblk:
            unref.append(make_item(Item(f'ICONBLK {i}', 'ICONBLK'),
                                   lambda o=o, i=i: _parse_iconblk(r, o, warnings, f'ICONBLK {i}')))
    for i in range(h['nbb']):
        o = h['bitblk'] + i * SIZEOF_BITBLK
        if o not in used_bitblk:
            unref.append(make_item(Item(f'BITBLK {i}', 'BITBLK'), lambda o=o: _parse_bitblk(r, o)))
    for i, c in enumerate(cicons):
        if i not in used_cicon:
            unref.append(make_item(Item(f'CICONBLK {i}', 'CICONBLK'), lambda c=c: c))
    if unref:
        groups.append(Group('unref', tr('Nicht referenzierte Bildblöcke'), unref))

    planes = {1}
    for g in groups:
        for it in g.items:
            planes.update(it.variants)

    # free strings (including the alerts)
    strings: list[FreeString] = []
    for i in range(h['nstring']):
        o = 0
        try:
            o = r.l(h['frstr'] + 4 * i)
            strings.append(FreeString(i, o, r.cstr(o)))
        except RscError as e:
            warnings.append(tr('Freier String {n}: {e}', n=i, e=e))
            strings.append(FreeString(i, o, b'', str(e)))

    # All BITBLKs in table order (this is how EmuTOS numbers them, for example, when
    # loading the mouse cursors); errors have already been reported as warnings above
    bitblks: list[Item] = []
    for i in range(h['nbb']):
        item = Item(f'BITBLK {i}', 'BITBLK')
        try:
            for k, v in _parse_bitblk(r, h['bitblk'] + i * SIZEOF_BITBLK).items():
                setattr(item, k, v)
        except RscError as e:
            item.kind, item.error, item.offset = 'error', str(e), h['bitblk'] + i * SIZEOF_BITBLK
        bitblks.append(item)

    return Resource(
        endian='Little-Endian (PC-GEM)' if r.little else 'Big-Endian (Atari)',
        header=h, extended=extended, file_size=size,
        object_count=len(objects), cicon_count=len(cicons),
        groups=groups, planes=sorted(planes), warnings=warnings, strings=strings, large=large,
        objects=objects, trees=trees, orphans=orphan_objects, bitblks=bitblks,
    )


DEF_UNKNOWN, DEF_PANEL, DEF_MENU, DEF_DIALOG, DEF_ALERT, DEF_STRING, DEF_IMAGE = range(7)


NAME_SUFFIXES = ('.hrd', '.def', '.rsd', '.dfn', '.rso', '.rsm')   # name files, searched in this order
DEF_IMAGE_ALT = 7          # “mouse cursor” (RT_MOUSE in ORCS), a free image; erd does not know it


def def_kind(kind: int, typ: int) -> int | None:
    """Kind of a tree or free element in a DEF file; None if it is not known, as in damaged files."""
    return typ if kind == 0 and typ <= DEF_IMAGE_ALT else None


def _strange_entries(names: DefNames, n: int, what: str) -> None:
    if n:
        names.warnings.append(tr('{what}-Datei: Einträge unbekannter Art: {n}. Vielleicht ist die Datei beschädigt.', what=what, n=n))


def parse_def(data: bytes, what: str = 'DEF') -> DefNames:
    """
    *.DEF of the Atari RCS (and *.RSD, same format): word count, then 16 bytes per entry:
      +0 word (unused) · +2 word index · +4 kind · +5 type · +6 name (up to 8 characters + NUL)
    Kind 1 = object, index = tree·256 + object.
    Kind 0 = tree or free element, depending on the type:
      0 unknown, 1 panel, 2 menu, 3 dialog (index = tree number),
      4 alert, 5 free string (index into rsh_frstr), 6 free image (index into rsh_frimg);
      7 mouse cursor, also a free image (written this way by ORCS, RT_MOUSE).
    Some RCS (e.g. the one used for EmuTOS) omit the last 2 bytes of the last entry; erd
    therefore reads the entries from offset 0 with 4 leading bytes (EmuTOS tools/erd.c, load_def).
    """
    r = Reader(data, little=False)
    count = r.w(0)
    if count * 16 > r.len:
        raise RscError(tr('{what}-Datei: Anzahl der Einträge passt nicht zur Dateigröße', what=what))
    names, strange = DefNames({}, {}), 0
    for i in range(count):
        e = 2 + i * 16
        index, typ = r.w(e + 2), def_kind(r.b(e + 4), r.b(e + 5))
        name = r.str(e + 6, 9)
        if r.b(e + 4) != 1 and typ is None:
            strange += 1
        elif not name:
            continue
        elif r.b(e + 4) == 1:
            names.objects[(index >> 8, index & 0xff)] = name
        elif typ in (DEF_ALERT, DEF_STRING):
            names.strings[index] = name
        elif typ in (DEF_IMAGE, DEF_IMAGE_ALT):
            names.images[index] = name
        else:
            names.trees[index] = name
            names.tree_types[index] = typ
    _strange_entries(names, strange, what)
    return names


def dfn_kind(typ: int, flag: int) -> int | None:
    """
    Kind of a tree or free element in a DFN file, as in DEF; None if the type is not known.
    The flag tells free elements from trees: 1 is a panel or a free string, 2 a menu or a free image.
    Some files have the types of DEF for free strings and images, 5 and 6, instead.
    """
    if typ in (1, 2):
        return ((DEF_PANEL, DEF_MENU), (DEF_STRING, DEF_IMAGE))[bool(flag)][typ - 1]
    return {3: DEF_DIALOG, 4: DEF_ALERT, 5: DEF_STRING, 6: DEF_IMAGE}.get(typ)


def dfn_kinds(data: bytes) -> list[int | None]:
    """
    The kind of every entry of a DFN file, see dfn_kind(); objects are None as well.
    This program wrote free strings without the flag up to version 0.49. They show where the same number
    also belongs to a menu or dialog.
    """
    entries = [data[2 + i * 14:6 + i * 14] for i in range(int.from_bytes(data[:2], 'little'))]
    trees = {e[:2] for e in entries if e[2] == 3 or e[2] == 2 and not e[3]}
    return [DEF_STRING if e[2] == 1 and e[:2] in trees else dfn_kind(e[2], e[3]) for e in entries]


def parse_dfn(data: bytes) -> DefNames:
    """
    *.DFN, a simplified form of DEF (EmuTOS tools/erd.c, load_dfn): word count
    (little-endian), entries of 14 bytes from offset 0, that is with 2 leading bytes:
      +0 (leading bytes, the count in the first entry) · +2 object · +3 tree · +4 type ·
      +5 flag · +6 name (8 characters)
    Type 0 object, 1 panel (flag 0) or free string (flag ≠ 0), 2 menu (flag 0) or free image
    (flag ≠ 0), 3 dialog, 4 alert; in some files also 5 free string, 6 free image (see dfn_kind).
    Trees and free elements: index = tree·256 + object.
    """
    r = Reader(data, little=True)
    count = r.w(0)
    if count * 14 > r.len:
        raise RscError(tr('{what}-Datei: Anzahl der Einträge passt nicht zur Dateigröße', what='DFN'))
    names, strange, kinds = DefNames({}, {}), 0, dfn_kinds(data)
    for i in range(count):
        e = i * 14
        obj, tree, typ = data[e + 2], data[e + 3], data[e + 4]
        name = data[e + 6:e + 14].split(b'\0', 1)[0].decode('latin-1')
        index, kind = tree << 8 | obj, kinds[i]
        if typ and kind is None:
            strange += 1
        elif not name:
            continue
        elif typ == 0:
            names.objects[(tree, obj)] = name
        elif kind in (DEF_ALERT, DEF_STRING):
            names.strings[index] = name
        elif kind == DEF_IMAGE:
            names.images[index] = name
        else:
            names.trees[index] = name
            names.tree_types[index] = kind
    _strange_entries(names, strange, 'DFN')
    return names


HRD_DIALOG, HRD_MENU, HRD_ALERT, HRD_FREESTR, HRD_FREEBIT, HRD_OBJECT, HRD_EOF, HRD_PREFIX = range(8)


def parse_hrd(data: bytes) -> DefNames:
    """
    *.HRD (EmuTOS tools/erd.c, load_hrd), big-endian: header of 8 bytes (word version = 1),
    then per entry: type (byte) · padding byte · word tree · word object · name with NUL
    (up to 16 characters, upper and lower case). Type 0 dialog, 1 menu, 2 alert,
    3 free string, 4 free image, 5 object, 6 end of file, 7 prefix.
    For alerts, free strings and images the index is in the word “tree”.
    """
    r = Reader(data, little=False)
    if r.len < 8:
        raise RscError(tr('HRD-Datei: zu kurz für den Kopf (8 Byte)'))
    version = r.w(0)
    if version != 1:
        raise RscError(tr('HRD-Datei: unbekannte Version {v}', v=version))
    names = DefNames({}, {})
    pos = 8
    while pos + 6 <= r.len:
        typ, tree, obj = data[pos], r.w(pos + 2), r.w(pos + 4)
        if typ == HRD_EOF:
            break
        end = data.find(b'\0', pos + 6)
        if end < 0:
            end = r.len
        name = data[pos + 6:end][:64].decode('latin-1')
        pos = end + 1
        if not name:
            continue
        if typ == HRD_OBJECT:
            names.objects[(tree, obj)] = name
        elif typ in (HRD_ALERT, HRD_FREESTR):
            names.strings[tree] = name
        elif typ == HRD_FREEBIT:
            names.images[tree] = name
        elif typ in (HRD_DIALOG, HRD_MENU):
            names.trees[tree] = name
            names.tree_types[tree] = DEF_MENU if typ == HRD_MENU else DEF_DIALOG
    return names


RSO_MAGIC = 0x52534F48      # “RSOH”
RSO_ENDMARK = 0xFFFF
RT_BUBBLEMORE = 8          # BubbleGEM collections in RSO files: structure unknown


def parse_rso(data: bytes) -> DefNames:
    """
    *.RSO of ORCS (Thorsten Otto), structure after rscview src/fileio.c (rso_load), big-endian:
      header: magic “RSOH” · longword header size · word version … (version 1: 262 bytes)
      comments of the file
      per entry: word index · word kind · name · comments;
                 for trees (kinds 0–3) followed per object by: word object · name · comments,
                 ended by 0xFFFF
      ended by 0xFFFF; BubbleGEM help texts follow (not read here)
    Names: length byte and text; comments: such lines up to length 0.
    The kinds are numbered as in DEF: 0 unknown, 1 free, 2 menu, 3 dialog, 4 alert,
    5 free string, 6 free image, 7 mouse cursor (free image).
    """
    r = Reader(data, little=False)
    if r.len < 10 or r.l(0) != RSO_MAGIC:
        raise RscError(tr('RSO-Datei: Kennung „RSOH“ fehlt'))
    version = r.w(8)
    pos = 262 if version == 1 else r.l(4)
    names = DefNames({}, {})

    def text() -> str:
        nonlocal pos
        n = r.b(pos)
        r.check(pos + 1, n)
        value = atari_decode(data[pos + 1:pos + 1 + n])
        pos += 1 + n
        return value

    def comments(*key):
        lines = []
        while line := text():
            lines.append(line)
        if key and lines:
            names.notes[key] = '\n'.join(lines)

    def word() -> int:
        nonlocal pos
        v = r.w(pos)
        pos += 2
        return v

    try:
        comments()
        while (index := word()) != RSO_ENDMARK:
            kind = word()
            name = text()
            comments('tree' if kind <= DEF_DIALOG else 'string' if kind in (DEF_ALERT, DEF_STRING) else 'image', index, 0)
            if kind <= DEF_DIALOG:
                if name:
                    names.trees[index] = name
                    names.tree_types[index] = kind
                while (obj := word()) != RSO_ENDMARK:
                    oname = text()
                    comments('object', index, obj)
                    if oname:
                        names.objects[(index, obj)] = oname
            elif kind in (DEF_ALERT, DEF_STRING):
                if name:
                    names.strings[index] = name
            elif kind in (DEF_IMAGE, DEF_IMAGE_ALT):
                if name:
                    names.images[index] = name
            else:
                names.warnings.append(tr('RSO-Datei: Einträge der Art {kind} sind nicht bekannt; der Rest wurde nicht gelesen',
                                         kind=f'{kind} (BubbleGEM)' if kind >= RT_BUBBLEMORE else kind))
                break
    except RscError:
        names.warnings.append(tr('RSO-Datei endet vorzeitig; gelesen wurde, was vollständig war'))
    return names


RSM_KINDS = {1: DEF_MENU, 2: DEF_DIALOG}     # tree kind in #T lines of ResourceMaster


def parse_rsm(data: bytes) -> DefNames:
    """
    *.RSM of ResourceMaster: text file, first line “ResourceMaster v3.x”, then lines of the
    form “#letter field@field@…”. Evaluated are (inferred from existing files, as no
    description of the format is available):
      #T tree@kind@name@…@object count@…   kind 1 menu, 2 dialog
      #O object@object type@name@…         object in the most recently named tree
    Other lines (header, naming rules, checksum) and possible entries for free
    strings or images are skipped.
    """
    lines = data.replace(b'\r', b'').split(b'\n')
    if not lines or not lines[0].startswith(b'ResourceMaster'):
        raise RscError(tr('RSM-Datei: erste Zeile „ResourceMaster …“ fehlt'))
    names = DefNames({}, {})
    tree = None
    unknown: set[str] = set()
    for line in lines[1:]:
        if not line.startswith(b'#') or len(line) < 3:
            continue
        tag, fields = line[1:2].decode('latin-1'), line[3:].split(b'@')
        try:
            if tag == 'T':
                tree = int(fields[0])
                name = atari_decode(fields[2])
                if name:
                    names.trees[tree] = name
                    kind = RSM_KINDS.get(int(fields[1]))
                    if kind is not None:
                        names.tree_types[tree] = kind
            elif tag == 'O' and tree is not None:
                name = atari_decode(fields[2])
                if name:
                    names.objects[(tree, int(fields[0]))] = name
            elif tag not in 'CNRMcF':
                unknown.add(tag)
        except (ValueError, IndexError):
            names.warnings.append(tr('RSM-Datei: Zeile nicht lesbar: {line}', line=atari_decode(line[:40])))
    if unknown:
        names.warnings.append(tr('RSM-Datei: Zeilen der Art {kinds} nicht ausgewertet', kinds=', '.join(sorted(unknown))))
    return names


def parse_names(path: str | Path) -> DefNames:
    """Read a name file according to its extension: HRD, DEF, RSD, DFN, RSO or RSM."""
    p = Path(path)
    data = p.read_bytes()
    suffix = p.suffix.lower()
    if suffix == '.hrd':
        return parse_hrd(data)
    if suffix == '.dfn':
        return parse_dfn(data)
    if suffix == '.rso':
        return parse_rso(data)
    if suffix == '.rsm':
        return parse_rsm(data)
    return parse_def(data, 'RSD' if suffix == '.rsd' else 'DEF')


def parse_file(path: str | Path) -> Resource:
    return parse(Path(path).read_bytes())


def find_names(rsc_path: str | Path) -> Path | None:
    """
    Finds the name file belonging to the RSC (same name, any upper/lower case),
    in the same order as erd (HRD, DEF, RSD, DFN), then RSO and RSM.
    """
    p = Path(rsc_path)
    stem = p.stem.lower()
    try:
        found = {c.suffix.lower(): c for c in p.parent.iterdir()
                 if c.stem.lower() == stem and c.suffix.lower() in NAME_SUFFIXES}
    except OSError:
        return None
    return next((found[s] for s in NAME_SUFFIXES if s in found), None)
