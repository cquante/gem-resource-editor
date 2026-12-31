# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Elements on the clipboard, for this window or another one, with everything that belongs to them.

Every element travels in a small but complete resource file, so nothing the file format can hold
gets lost: color levels, masks, images for “selected”, texts, colors, positions. JSON around it adds
what a resource does not contain: names, and which kind an element is where only guessing would tell.
Cutouts of the pixel editor travel as image values with their colors, objects of a dialog as the
contents of a box around them.

The clipboard is input from outside: whatever does not fit is treated as if it were not there.
"""

from __future__ import annotations

import base64
import json
import re
import struct
from dataclasses import dataclass, field, replace

from PyQt6.QtCore import QMimeData

import bgh
import create
import header
import namefiles
import rsc
from document import NO_HELP, Document, Element, ImageElement, ImageState, TextState, TreeElement, level_colors, read_state
from i18n import tr
from objdraw import G_IBOX
from objtree import ObjState, TreeState, extract, insert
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
    objects: Entry | None = None       # a tree whose root holds the copied objects
    common: dict[int, str] = field(default_factory=dict)      # help texts the copied ones may refer to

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
    if isinstance(el, TreeElement) and el.borrows:
        return tr('Objekte des Baums gehören zu einem anderen Baum.')
    if isinstance(el, TreeElement) and any(o.broken != (None, None) for o in el.state.objects):
        return tr('Der Baum enthält Objekte, die sich nicht lesen lassen.')
    return ''


# --------------------------------------------------------------------------- Writing

def bundle(state: TreeState, objs: list[int], places: list[tuple[int, int]], size: tuple[int, int]) -> TreeState:
    """The objects with everything below them in a box of their own. places: their stored positions in it; size: that of the box."""
    out = TreeState((ObjState(0, G_IBOX, 0, 0, 0, 0, 0, *size, spec=0),))
    for n, (x, y) in zip(objs, places):
        new = extract(state, n, names=True)
        out = insert(out, 0, [replace(new[0], x=x, y=y), *new[1:]])
    return out


def _packed(kind: str, state, name: str = '', note: str = '', help: tuple[str, ...] = ()) -> dict:
    """An element in a resource of its own; writing many into a single one would take long."""
    small = Document('clip.rsc', create.empty_file(large=True))
    new = _transfer(small, kind, state, {})
    data = small.build()
    fresh = small.verify(data)
    out = {'kind': kind, 'name': name, 'note': note, 'help': list(help), 'rsc': base64.b64encode(data).decode()}
    if isinstance(state, TreeState):
        return {**out, 'at': ['tree', 0], 'objects': [o.name for o in state.objects], 'notes': [o.note for o in state.objects],
                'helps': [o.help for o in state.objects]}
    read = fresh.now[id(new)]
    return {**out, 'at': [read.kind if isinstance(state, ImageState) else 'string', read.index]}


def encode(elements: list[Element], pixels: Pixels | None = None, objects: TreeState | None = None, common: dict[int, str] | None = None) -> bytes:
    """objects: see bundle(); common: help texts others refer to. Raises writer.WriteError if something does not fit into a resource."""
    out: dict = {'version': VERSION, 'elements': [_packed(e.kind, e.state, e.name or getattr(e, 'object_name', '') or getattr(e, 'hint', ''), e.note, e.help) for e in elements],
                 'common': list((common or {}).items())}
    if objects is not None:
        out['objects'] = _packed('dialog', objects)
    if pixels is not None:
        p = pixels.pix
        out['pixels'] = {'w': p.w, 'h': p.h, 'colors': pixels.colors, 'data': base64.b64encode(p.data).decode(),
                         'mask': None if p.mask is None else base64.b64encode(p.mask).decode()}
    return json.dumps(out).encode()


def mime(elements: list[Element], pixels: Pixels | None = None, image=None, objects: TreeState | None = None,
         common: dict[int, str] | None = None) -> QMimeData:
    """image: what other programs get to see (QImage)."""
    out = QMimeData()
    out.setData(MIME, encode(elements, pixels, objects, common))
    if image is not None:
        out.setImageData(image)
    texts = [rsc.to_edit(e.state.text) for e in elements if isinstance(e.state, TextState)]
    texts += [rsc.to_edit(o.text) for o in (objects.objects if objects else ()) if o.text]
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


def _note(v) -> str:
    return namefiles.clean_note(v) if isinstance(v, str) else ''


def _help(v) -> str:
    text = bgh.clean(v).rstrip() if isinstance(v, str) else ''
    return '' if text == '^' else text


def _decode(d: dict) -> Clip | None:
    if d['version'] != VERSION:
        return None
    entries = [_entry(e) for e in d['elements']]
    objects = _entry(d['objects']) if d.get('objects') else None
    if objects and not (isinstance(objects.el.state, TreeState) and objects.el.state.get(0).children):
        raise ValueError('objects')
    pixels = _pixels(d['pixels']) if d.get('pixels') else None
    return Clip(entries, pixels, objects, {int(n): _help(t) for n, t in d.get('common', ())}) if entries or pixels or objects else None


def _entry(e: dict) -> Entry:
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
    el.note = _note(e.get('note'))
    el.help = tuple([_help(t) for t in e.get('help', ())] + list(NO_HELP))[:len(NO_HELP)]
    if isinstance(el.state, TreeState):
        notes = list(e.get('notes', ())) + [''] * len(el.state.objects)
        helps = list(e.get('helps', ())) + [''] * len(el.state.objects)
        el.state = TreeState(tuple(replace(o, note=_note(n), help=_help(h)) for o, n, h in zip(el.state.objects, notes, helps)))
    return Entry(el, kind, _name(e['name']), [_name(n) for n in e.get('objects', ())])


def _pixels(d: dict) -> Pixels:
    w, h, colors = d['w'], d['h'], [int(c) & 0xFFFFFF for c in d['colors']]
    data, mask = (None if v is None else bytearray(base64.b64decode(v, validate=True)) for v in (d['data'], d['mask']))
    if not (0 < w <= MAX_EDGE and 0 < h <= MAX_EDGE and len(data) == w * h and max(data) < len(colors) <= 256):
        raise ValueError('pixels')
    if mask is not None and (len(mask) != w * h or max(mask) > 1):
        raise ValueError('mask')
    return Pixels(Pix(w, h, data, mask), colors)


def shared(doc: Document, kind: str, state: ImageState) -> ImageElement:
    """The image of the file that looks exactly like that, or a new one."""
    state = create.fitting(state)
    return next((e for e in doc.images if e.kind == kind and not e.gone and e.state == state), None) or doc.add(kind, state, quiet=True)


def shared_images(doc: Document, clip: Clip) -> list[ImageElement]:
    """The copied images, for objects to show them."""
    out = []
    for e in clip.entries:
        name = _named(doc, e, clip.common)[0]
        el = shared(doc, e.kind, e.el.state)
        el.hint = el.hint or name
        out.append(el)
    return out


def adopted(doc: Document, state: TreeState, own=lambda o: None, images: dict[int, ImageElement] | None = None) -> TreeState:
    """
    A tree of another file with TEDINFOs and images in this one; an image the file already has
    is not added again. own: what an object is to show instead, an element or the state of a new
    TEDINFO; images: what has been brought along so far.
    """
    images = {} if images is None else images

    def image(old: ImageElement) -> ImageElement:
        if id(old) not in images:
            # what an object shows is a bitmap, even if it has the size of a mouse cursor
            images[id(old)] = shared(doc, *((old.kind, old.state) if old.kind != 'cursor' else ('image', read_state(old.items[0], 'image'))))
        return images[id(old)]

    def ref(o: ObjState):
        r = own(o)
        if isinstance(r, Element):
            return r
        if r is not None:
            return doc.new_ted(r)
        return None if o.ref is None else image(o.ref) if isinstance(o.ref, ImageElement) else doc.new_ted(o.ref.state)

    return create.fresh_tree(state, ref)


def _transfer(doc: Document, kind: str, state, images: dict[int, ImageElement], name: str = '', own=lambda o: None) -> Element:
    """Add an element of another file."""
    if isinstance(state, TreeState):
        state = adopted(doc, state, own, images)
    return doc.add(kind, create.fitting(state), name, quiet=True)


def own_help(doc: Document, text: str, common: dict[int, str]) -> str:
    """A help text of another file: where its number means something else here, the text itself takes its place."""
    n = bgh.link(text)
    return text if n is None or n not in common or doc.common_help.get(n) == common[n] else common[n]


def _named(doc: Document, e: Entry, common: dict[int, str]) -> tuple[str, object]:
    """Name and state of the entry; names only as far as the file does not have them yet."""
    taken = {n for n, _ in doc.numbered_names()[0].values()}
    free = lambda n: n if n and n not in taken and len(n) <= doc.name_limit else ''
    state = e.el.state
    if isinstance(state, TreeState):
        names = e.objects + [''] * len(state.objects)
        state = TreeState(tuple(replace(o, name=free(n), help=own_help(doc, o.help, common)) for o, n in zip(state.objects, names)))
    return free(e.name), state


def paste_objects(doc: Document, clip: Clip) -> list[list[ObjState]]:
    """The copied objects, each with everything below it, to be inserted into a tree of the file."""
    state = adopted(doc, _named(doc, clip.objects, clip.common)[1])
    return [extract(state, c, names=True) for c in state.get(0).children]


def paste(doc: Document, clip: Clip, own=lambda o: None) -> list[Element]:
    """New elements with all properties; names come along unless the file already has them. own: see adopted()."""
    images: dict[int, ImageElement] = {}
    out = []
    for e in clip.entries:
        name, state = _named(doc, e, clip.common)
        out.append(_transfer(doc, e.kind, state, images, name, own))
        if out[-1].nameable:
            out[-1].note = e.el.note
            out[-1].help = tuple(own_help(doc, t, clip.common) for t in e.el.help)
    if out:
        doc.notify(out[-1])
    return out
