# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""New resource files and new or copied elements with sensible contents to start from."""

from __future__ import annotations

import struct
from dataclasses import replace

import rsc
from document import Document, ImageElement, ImageState, Level, TextElement, TextState, TreeElement
from i18n import N_, tr
from objdraw import (DEFAULT, DISABLED, EXIT, G_BOX, G_BUTTON, G_IBOX, G_STRING, G_TITLE, LASTOB, OUTLINED, SELECTABLE)
from objtree import ObjState, Source, TreeState
from writer import TEXT_SIZE

# What can be created, with its name in the menu
KINDS = (('dialog', N_('Dialog')), ('menu', N_('Menüleiste')), ('alert', N_('Alert|Neu')), ('string', N_('String|Neu')),
         ('icon', N_('Icon|Neu')), ('cicon', N_('Farb-Icon|Neu')), ('image', N_('Bitmap|Neu')))
SIZE = 32                              # width and height of new images


def empty_file(large: bool = False) -> bytes:
    """A resource in the standard format of the Atari without any contents. large: with room for more than 64 KB."""
    head, layout, start = (72, '>HH17I', (3, 0)) if large else (36, '>18H', (0,))
    return struct.pack(layout, *start, *[head] * 9, *[0] * 7, head)


def _dialog() -> TreeState:
    return TreeState((
        ObjState(0, G_BOX, 0, 0, OUTLINED, 0, 0, 40, 10, spec=0x00021100, children=(1,)),
        ObjState(1, G_BUTTON, 0, SELECTABLE | DEFAULT | EXIT | LASTOB, 0, 30, 8, 8, 1, text=b'OK')))


def _menu() -> TreeState:
    """Menu bar with the desk menu as menu_fixup() expects it: “About”, a separator, six accessories."""
    titles = [b' Desk ', rsc.from_edit(f' {tr("Datei")} ')]
    items = [[rsc.from_edit('  ' + tr('Über dieses Programm...|Menü')), None] + [b'  Desk Accessory %d' % i for i in range(1, 7)],
             [rsc.from_edit('  ' + tr('Beenden'))]]
    out: list[ObjState] = []

    def add(parent: int | None, *args, **kw) -> int:
        n = len(out)
        out.append(ObjState(n, *args, **kw))
        if parent is not None:
            out[parent] = replace(out[parent], children=out[parent].children + (n,))
        return n

    root = add(None, G_IBOX, 0, 0, 0, 0, 0, 80, 25, spec=0)
    bar = add(root, G_BOX, 0, 0, 0, 0, 0, 80, 0x0201, spec=0x00001100)
    active = add(bar, G_IBOX, 0, 0, 0, 2, 0, sum(map(len, titles)), 0x0301, spec=0)
    x = 0
    for t in titles:
        add(active, G_TITLE, 0, 0, 0, x, 0, len(t), 0x0301, text=t)
        x += len(t)
    holder = add(root, G_IBOX, 0, 0, 0, 0, 0x0301, 80, 19, spec=0)
    x = 2
    for t, entries in zip(titles, items):
        w = max(len(e) for e in entries if e) + 2
        box = add(holder, G_BOX, 0, 0, 0, x, 0, w, len(entries), spec=0x00FF1100)
        for y, e in enumerate(entries):
            add(box, G_STRING, 0, 0, DISABLED if e is None else 0, 0, y, w, 1, text=b'-' * w if e is None else e)
        x += len(t)
    out[-1] = replace(out[-1], flags=LASTOB)
    return TreeState(tuple(out))


def image_state(kind: str, w: int = SIZE, h: int = SIZE, depths: tuple[int, ...] = (4,)) -> ImageState:
    """An empty image. depths: planes of the color levels of a color icon."""
    blank = bytes(w * h)
    if kind == 'image':
        return ImageState(kind, w, h, (Level(1, blank),), {'color': 1})
    if kind == 'cursor':
        return ImageState(kind, w, h, (Level(1, blank, blank),), {'xhot': 0, 'yhot': 0, 'nplanes': 1, 'mask_color': 0, 'data_color': 1})
    width = max(72, w)                                                 # the text below is wider than the image, as in the desktop
    props = {'fg': 1, 'bg': 0, 'char': 0, 'text': b'', 'xchar': 0, 'ychar': 0, 'xicon': (width - w) // 2, 'yicon': 0,
             'xtext': 0, 'ytext': h, 'wtext': width, 'htext': 8}
    if kind == 'icon':
        return ImageState(kind, w, h, (Level(1, blank, blank),), props)
    return ImageState(kind, w, h, (Level(1, blank, blank, mono=True), *(Level(d, blank, blank) for d in depths)), props)


def create(doc: Document, kind: str) -> ImageElement | TextElement | TreeElement:
    state = {'dialog': _dialog, 'menu': _menu,
             'string': lambda: TextState(rsc.from_edit(tr('Neuer Text'))),
             'alert': lambda: TextState(rsc.from_edit(f'[1][{tr("Neuer Text")}][  OK  ]'))}.get(kind, lambda: image_state(kind))()
    return doc.add(kind, state)


def can_copy(el) -> bool:
    return el.state is not None and not el.gone and el.kind != 'ted'


def fresh_tree(state: TreeState, ref) -> TreeState:
    """The objects of a tree as new ones. ref: object -> element the new object shows."""
    return TreeState(tuple(replace(o, src=Source(), flags=o.flags & ~rsc.INDIRECT, ref=ref(o)) for o in state.objects))


def fitting(state):
    """The state as it can be written anew: some color icons fill the text field to the last byte."""
    if isinstance(state, ImageState) and state.kind == 'cicon' and len(state.props['text']) >= TEXT_SIZE:
        return state.with_props(text=state.props['text'][:TEXT_SIZE - 1])
    return state


def copy(doc: Document, el) -> ImageElement | TextElement | TreeElement:
    """Copy as a new element; a tree gets TEDINFOs of its own and shares the images."""
    state = el.state
    if isinstance(state, TreeState):
        state = fresh_tree(TreeState(tuple(replace(o, name='', note='') for o in state.objects)),
                           lambda o: doc.new_ted(o.ref.state) if getattr(o.ref, 'kind', '') == 'ted' else o.ref)
    return doc.add(el.kind, fitting(state))
