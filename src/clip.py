# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Elements on the clipboard, for this window or another one, with everything that belongs to them.

Every element travels in a small but complete resource file, so nothing the file format can hold
gets lost: color levels, masks, images for “selected”, texts, colors, positions. JSON around it adds
what a resource does not contain: names, and which kind an element is where only guessing would tell.
Cutouts of the pixel editor travel as image values with their colors.

The clipboard is input from outside: whatever does not fit is treated as if it were not there.
"""

from __future__ import annotations

import base64
import json
import re
import struct
from dataclasses import dataclass, field, replace

from PyQt6.QtCore import QMimeData

import create
import header
import rsc
from document import Document, Element, ImageElement, ImageState, TextState, TreeElement, level_colors, read_state
from i18n import tr
from objtree import TreeState
from pixels import Pix, convert

MIME = 'application/x-gem-rsc-editor'
VERSION = 1
MAX_BYTES = 64 << 20
MAX_EDGE = 4096


@dataclass
class Pixels:
    """A cutout: image values and the color (0xRRGGBB) of each value."""
    pix: Pix
    colors: list[int]

    def fitted(self, colors: list[int], masked: bool) -> Pix:
        """For an image with these colors: the same values if their number is the same, else the nearest colors."""
        p = self.pix
        if len(colors) != len(self.colors):
            return convert(p, self.colors, colors, masked)
        mask = None if not masked else p.mask[:] if p.mask is not None else bytearray(v != 0 for v in p.data)
        return Pix(p.w, p.h, p.data[:], mask)


@dataclass
class Entry:
    """A copied element; `el` belongs to the small resource it came in."""
    el: Element
    kind: str
    name: str = ''
    objects: list[str] = field(default_factory=list)          # names of the objects of a tree


@dataclass
class Clip:
    entries: list[Entry]
    pixels: Pixels | None = None

    def cutout(self, planes: int, mono: bool, pal) -> Pixels | None:
        """For the pixel editor: the copied pixels, or the image in the level that suits best."""
        if self.pixels is not None:
            return self.pixels
        s = next((e.el.state for e in self.entries if isinstance(e.el.state, ImageState)), None)
        if s is None:
            return None
        same = [i for i, lv in enumerate(s.levels) if lv.editable and lv.planes == planes]
        i = min(same, key=lambda i: s.levels[i].mono != mono, default=s.best_level(8))
        return Pixels(s.pix(i), level_colors(s, s.levels[i], pal)) if s.levels[i].editable else None


def why_not(el: Element) -> str:
    """Why the element cannot be copied; empty if it can."""
    if el.state is None:
        return tr('Das Element ist nicht lesbar.')
    if el.gone:
        return tr('Das Element ist zum Löschen vorgemerkt.')
    if el.kind == 'ted':
        return tr('Eine TEDINFO lässt sich nur mit ihrem Dialog kopieren.')
    if isinstance(el, TreeElement) and any(o.broken != (None, None) for o in el.state.objects):
        return tr('Der Baum enthält Objekte, die sich nicht lesen lassen.')
    return ''


# --------------------------------------------------------------------------- Writing

def _packed(el: Element) -> dict:
    """An element in a resource of its own; writing many into a single one would take long."""
    small = Document('clip.rsc', create.empty_file(large=True))
    new = _transfer(small, el, el.kind, el.state, {})
    data = small.build()
    fresh = small.verify(data)
    out = {'kind': el.kind, 'name': el.name, 'rsc': base64.b64encode(data).decode()}
    if isinstance(el, TreeElement):
        return {**out, 'at': ['tree', 0], 'objects': [o.name for o in el.state.objects]}
    read = fresh.now[id(new)]
    return {**out, 'at': [read.kind if isinstance(el, ImageElement) else 'string', read.index]}


def encode(elements: list[Element], pixels: Pixels | None = None) -> bytes:
    """Raises writer.WriteError if the elements do not fit into a resource."""
    out: dict = {'version': VERSION, 'elements': [_packed(e) for e in elements]}
    if pixels is not None:
        p = pixels.pix
        out['pixels'] = {'w': p.w, 'h': p.h, 'colors': pixels.colors, 'data': base64.b64encode(p.data).decode(),
                         'mask': None if p.mask is None else base64.b64encode(p.mask).decode()}
    return json.dumps(out).encode()


def mime(elements: list[Element], pixels: Pixels | None = None, image=None) -> QMimeData:
    """image: what other programs get to see (QImage)."""
    out = QMimeData()
    out.setData(MIME, encode(elements, pixels))
    if image is not None:
        out.setImageData(image)
    texts = [rsc.to_edit(e.state.text) for e in elements if isinstance(e.state, TextState)]
    if texts:
        out.setText('\n'.join(texts))
    return out


# --------------------------------------------------------------------------- Reading

def decode(data: bytes) -> Clip | None:
    """None if the data cannot be used."""
    try:
        return _decode(json.loads(data)) if len(data) <= MAX_BYTES else None
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError, StopIteration, struct.error, rsc.RscError):
        return None


def from_mime(m: QMimeData | None) -> Clip | None:
    return decode(bytes(m.data(MIME))) if m is not None and m.hasFormat(MIME) else None


def _name(v) -> str:
    return v if isinstance(v, str) and re.fullmatch(header.NAME, v) else ''


def _decode(d: dict) -> Clip | None:
    if d['version'] != VERSION:
        return None
    entries = []
    for e in d['elements']:
        small = Document('clip.rsc', base64.b64decode(e['rsc'], validate=True))
        kind, (table, index) = e['kind'], e['at']
        if table == 'tree':
            el = next(t for t in small.trees if t.index == index)
        elif table == 'string':
            el = next(t for t in small.all_texts if t.kind != 'ted' and t.index == index)
        else:
            el = next(i for i in small.images if (i.kind, i.index) == (table, index))
        groups = {'tree': ('menu', 'dialog'), 'string': ('string', 'alert')}.get(
            table, ('image', 'cursor') if table in ('image', 'cursor') else (table,))
        if kind not in groups or why_not(el):
            raise ValueError(kind)
        if isinstance(el, ImageElement) and el.kind != kind:                        # only the kind was guessed wrong
            el.state = read_state(el.items[0], kind)
        entries.append(Entry(el, kind, _name(e['name']), [_name(n) for n in e.get('objects', ())]))
    pixels = _pixels(d['pixels']) if d.get('pixels') else None
    return Clip(entries, pixels) if entries or pixels else None


def _pixels(d: dict) -> Pixels:
    w, h, colors = d['w'], d['h'], [int(c) & 0xFFFFFF for c in d['colors']]
    data, mask = (None if v is None else bytearray(base64.b64decode(v, validate=True)) for v in (d['data'], d['mask']))
    if not (0 < w <= MAX_EDGE and 0 < h <= MAX_EDGE and len(data) == w * h and max(data) < len(colors) <= 256):
        raise ValueError('pixels')
    if mask is not None and (len(mask) != w * h or max(mask) > 1):
        raise ValueError('mask')
    return Pixels(Pix(w, h, data, mask), colors)


def _transfer(doc: Document, el: Element, kind: str, state, images: dict[int, ImageElement], name: str = '') -> Element:
    """
    Add an element of another file. A tree brings along its TEDINFOs and images; an image the
    file already has is not added again. images: what has been brought along so far.
    """
    def image(old: ImageElement) -> ImageElement:
        if id(old) not in images:
            # what an object shows is a bitmap, even if it has the size of a mouse cursor
            k, s = (old.kind, old.state) if old.kind != 'cursor' else ('image', read_state(old.items[0], 'image'))
            s = create.fitting(s)
            images[id(old)] = next((e for e in doc.images if e.kind == k and not e.gone and e.state == s), None) or doc.add(k, s, quiet=True)
        return images[id(old)]

    if isinstance(state, TreeState):
        ref = lambda r: None if r is None else image(r) if isinstance(r, ImageElement) else doc.new_ted(r.state)
        state = create.fresh_tree(state, lambda o: ref(o.ref))
    return doc.add(kind, create.fitting(state), name, quiet=True)


def paste(doc: Document, clip: Clip) -> list[Element]:
    """New elements with all properties; names come along unless the file already has them."""
    images: dict[int, ImageElement] = {}
    out = []
    for e in clip.entries:
        taken = {n for n, _ in doc.numbered_names()[0].values()}
        free = lambda n: n if n and n not in taken and len(n) <= doc.name_limit else ''
        state = e.el.state
        if isinstance(state, TreeState):
            names = e.objects + [''] * len(state.objects)
            state = TreeState(tuple(replace(o, name=free(n)) for o, n in zip(state.objects, names)))
        out.append(_transfer(doc, e.el, e.kind, state, images, free(e.name)))
    if out:
        doc.notify(out[-1])
    return out
