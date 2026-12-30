# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
GEM pictures, IMG and XIMG.

A header of words (version, its length in words, planes, length of patterns in bytes, width and height of a pixel in
micrometers, width, height), with XIMG a palette in thousandths, then the lines, each plane by plane and packed:

  00 00 FF n     the next line n times, only at its beginning
  00 n …         a pattern n times
  80 n …         n bytes as they are
  otherwise      up to 127 bytes 00 or, with the highest bit, FF
"""

from __future__ import annotations

import struct
from pathlib import Path

from PyQt6.QtGui import QImage

import objdraw
import palettes

MAX_EDGE = 8192
PIXEL = 372                            # micrometers on the monochrome monitor of the ST


class ImgError(Exception):
    pass


def _header(data: bytes) -> tuple[int, ...] | None:
    """Header length, planes, pattern length, width, height; None if this is no such picture."""
    if len(data) < 16:
        return None
    version, words, planes, pattern, _, _, w, h = struct.unpack('>8H', data[:16])
    good = 0 < version < 4 and 8 <= words < 2048 and planes in (1, 2, 3, 4, 8, 16, 24) and 0 < pattern <= 32
    return (2 * words, planes, pattern, w, h) if good and 0 < w <= MAX_EDGE and 0 < h <= MAX_EDGE else None


def is_img(path: str) -> bool:
    try:
        with open(path, 'rb') as f:
            return _header(f.read(16)) is not None
    except OSError:
        return False


def _palette(data: bytes, start: int, planes: int) -> list[int]:
    n = 1 << planes
    if data[16:20] == b'XIMG' and data[20:22] == b'\0\0' and start >= 22 + 6 * n:
        part = struct.unpack(f'>{3 * n}H', data[22:22 + 6 * n])
        part = [min(v, 1000) * 255 // 1000 for v in part]
        return [part[i] << 16 | part[i + 1] << 8 | part[i + 2] for i in range(0, 3 * n, 3)]
    if planes == 1:
        return [0xFFFFFF, 0]
    return list(objdraw.hw_palette(palettes.PALETTES['tt'][1], planes if planes != 3 else 4))[:n]


def _lines(data: bytes, start: int, pattern: int, size: int, count: int) -> list[bytes]:
    """Unpack; what is missing at the end stays empty."""
    out: list[bytes] = []
    at = start
    while len(out) < count and at < len(data):
        times = 1
        if data[at:at + 3] == b'\0\0\xff' and at + 3 < len(data):
            times, at = max(1, data[at + 3]), at + 4
        line = bytearray()
        while len(line) < size and at < len(data):
            code = data[at]
            n = data[at + 1] if at + 1 < len(data) else 0
            if code == 0:
                line += data[at + 2:at + 2 + pattern] * n
                at += 2 + pattern
            elif code == 0x80:
                line += data[at + 2:at + 2 + n]
                at += 2 + n
            else:
                line += (b'\xff' if code & 0x80 else b'\0') * (code & 0x7F)
                at += 1
        out += [bytes(line[:size]).ljust(size, b'\0')] * times
    return (out + [bytes(size)] * count)[:count]


def decode(data: bytes) -> QImage:
    head = _header(data)
    if head is None:
        raise ImgError('IMG')
    start, planes, pattern, w, h = head
    row = (w + 7) // 8
    out = bytearray()
    if planes <= 8:
        colors = [struct.pack('=I', 0xFF000000 | c) for c in _palette(data, start, planes)]
        for line in _lines(data, start, pattern, row * planes, h):
            value = [0] * (8 * row)
            for p in range(planes):
                bits = bin(int.from_bytes(b'\1' + line[p * row:(p + 1) * row], 'big'))[3:]
                value = [v | (b == '1') << p for v, b in zip(value, bits)]
            out += b''.join([colors[v] for v in value[:w]])
    else:
        for line in _lines(data, start, pattern, w * planes // 8, h):
            if planes == 24:
                rgb = [line[3 * i] << 16 | line[3 * i + 1] << 8 | line[3 * i + 2] for i in range(w)]
            else:
                rgb = [(v >> 11) * 255 // 31 << 16 | (v >> 5 & 63) * 255 // 63 << 8 | (v & 31) * 255 // 31 for v in struct.unpack(f'>{w}H', line)]
            out += struct.pack(f'={w}I', *(0xFF000000 | c for c in rgb))
    return QImage(bytes(out), w, h, 4 * w, QImage.Format.Format_ARGB32).copy()


def read(path: str) -> QImage:
    """An empty picture if it cannot be read, like QImageReader."""
    try:
        return decode(Path(path).read_bytes())
    except (OSError, ImgError):
        return QImage()


def _packed(line: bytes) -> bytes:
    out, plain, at = bytearray(), bytearray(), 0

    def flush():
        for i in range(0, len(plain), 255):
            part = plain[i:i + 255]
            out.extend((0x80, len(part)))
            out.extend(part)
        plain.clear()
    while at < len(line):
        end = at
        while end < len(line) and line[end] == line[at] and end - at < 127:
            end += 1
        if line[at] in (0, 0xFF) and (end - at > 1 or not plain):
            flush()
            out.append(end - at | line[at] & 0x80)
        else:
            end = at + 1
            plain.append(line[at])
        at = end
    flush()
    return bytes(out)


def encode(img: QImage) -> bytes:
    """The picture with as few planes as its colors need; what is transparent becomes white."""
    img = img.convertToFormat(QImage.Format.Format_ARGB32)
    w, h = img.width(), img.height()
    raw = img.constBits().asstring(img.sizeInBytes())
    px = [0xFFFFFF if c >> 24 < 128 else c & 0xFFFFFF for c in struct.unpack(f'={len(raw) // 4}I', raw)]
    light = lambda c: (c >> 16) * 3 + (c >> 8 & 255) * 6 + (c & 255)
    colors = sorted(set(px) | {0xFFFFFF, 0}, key=light, reverse=True) if len(set(px)) != 2 else sorted(set(px), key=light, reverse=True)
    planes = next((p for p in (1, 2, 4, 8) if len(colors) <= 1 << p), None)
    if planes is None or not 0 < w <= MAX_EDGE or not 0 < h <= MAX_EDGE:
        raise ImgError(str(len(colors)))
    number = {c: i for i, c in enumerate(colors[:-1])} | {colors[-1]: (1 << planes) - 1}                 # the darkest one last, as on the Atari
    head = b''
    if planes > 1 or colors != [0xFFFFFF, 0]:
        table = [0] * (1 << planes)
        for c, i in number.items():
            table[i] = c
        head = b'XIMG\0\0' + b''.join(struct.pack('>3H', *(-(-(c >> s & 255) * 1000 // 255) for s in (16, 8, 0))) for c in table)
    out = [struct.pack('>8H', 1, 8 + len(head) // 2, planes, 2, PIXEL, PIXEL, w, h), head]
    row, last, times = (w + 7) // 8, None, 0

    def put():
        if last is not None:
            out.append((bytes((0, 0, 0xFF, times)) if times > 1 else b'') + b''.join(_packed(last[p * row:(p + 1) * row]) for p in range(planes)))
    for y in range(h):
        value = [number[c] for c in px[y * w:(y + 1) * w]]
        line = b''.join(int(''.join('1' if v >> p & 1 else '0' for v in value).ljust(8 * row, '0'), 2).to_bytes(row, 'big') for p in range(planes))
        if line == last and times < 255:
            times += 1
        else:
            put()
            last, times = line, 1
    put()
    return b''.join(out)
