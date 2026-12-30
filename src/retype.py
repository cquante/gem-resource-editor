# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""Turning an object into one of another type, also if ob_spec means something else then."""

from __future__ import annotations

from dataclasses import replace

import clip
import create
import extobj
import rsc
from document import Document, ImageElement, ImageState, Level, TedState, TextElement
from objdraw import (G_BOX, G_BOXCHAR, G_BOXTEXT, G_BUTTON, G_CICON, G_FBOXTEXT, G_FTEXT, G_IBOX, G_ICON, G_IMAGE, G_SHORTCUT, G_STRING,
                     G_TEXT, G_TITLE, TE_CNTR, TE_LEFT, Drawer, Obj)
from objtree import ObjState
from pixels import auto_mask

SAME = ((G_BOX, G_IBOX, G_BOXCHAR), (G_BUTTON, G_STRING, G_TITLE, G_SHORTCUT), (G_TEXT, G_BOXTEXT, G_FTEXT, G_FBOXTEXT))        # as is
PLAIN, FORMATTED = (G_BUTTON, G_STRING), (G_TEXT, G_BOXTEXT)
IMAGES = {G_IMAGE: 'image', G_ICON: 'icon', G_CICON: 'cicon'}
COLORS = 0x1180                        # black on white with a black border
IBM = 3


def choices(o: ObjState) -> tuple[int, ...]:
    """The types the object can have, its own included."""
    out = next((g for g in SAME if o.type in g), (o.type,))
    if o.flags & rsc.INDIRECT:                                 # ob_spec is kept as it is
        return out
    if o.type in PLAIN:
        return out + FORMATTED
    if o.type in FORMATTED and isinstance(o.ref, TextElement) and o.ref.state is not None:
        return out + PLAIN
    if o.type in IMAGES and isinstance(o.ref, ImageElement) and o.ref.state is not None and o.ref.kind == IMAGES[o.type]:
        return tuple(IMAGES)
    return out


def loses(o: ObjState, typ: int) -> bool:
    """Is there something the new type has no place for?"""
    if o.type in FORMATTED and typ in PLAIN:
        s = o.ref.state
        return s.color & 0xFF7F != COLORS & 0xFF7F or s.font != IBM or s.just != (TE_CNTR if typ == G_BUTTON else TE_LEFT)
    if o.type in IMAGES and typ in IMAGES:
        s = o.ref.state
        text = s.kind != 'image' and bool(s.props['text'].strip() or s.props['char'])
        return s.kind == 'cicon' and typ != G_CICON or typ == G_IMAGE and s.kind != 'image' and (text or 0 in s.levels[0].mask)
    return False


def image_as(state: ImageState, kind: str, pal) -> ImageState:
    """The image as a bitmap, an icon or a color icon."""
    if state.kind == kind:
        return state
    if state.kind == 'image':
        w = state.w + 15 & ~15                                 # icons consist of whole words
        state = state.resized(w, state.h) if w != state.w else state
        pix = auto_mask(state.pix(0))
        props = {**create.image_state('icon', w, state.h).props, 'fg': state.props['color'], 'xicon': 0, 'wtext': 0, 'htext': 0}
        state = ImageState('icon', w, state.h, (Level(1, bytes(pix.data), bytes(pix.mask)),), props)
    mono = next((lv for lv in state.levels if lv.mono), state.levels[0])
    if kind == 'image':
        return ImageState('image', state.w, state.h, (Level(1, mono.data),), {'color': state.props['fg']})
    if kind == 'icon':
        return ImageState('icon', state.w, state.h, (Level(1, mono.data, mono.mask),), state.props)
    one = ImageState('cicon', state.w, state.h, (Level(1, mono.data, mono.mask, mono=True),), state.props)
    return one if state.kind == 'cicon' else one.add_level(4, 0, pal)


def retyped(doc: Document, o: ObjState, typ: int, pal) -> ObjState:
    """The object with the new type; TEDINFOs and images it needs are added to the document. Its size is up to the caller."""
    if any(o.type in g and typ in g for g in SAME) or typ not in choices(o):
        return replace(o, type=typ) if typ in choices(o) else o
    if o.type in PLAIN:
        th = Drawer.thickness(Obj(o.type, flags=o.flags)) if typ == G_BOXTEXT and o.type == G_BUTTON else 0
        if extobj.look(o.type, o.ext_type, o.flags, o.state, o.text) is not None:
            o = replace(o, **extobj.with_form(o, extobj.NORMAL))
        text = o.text or b''
        ted = TedState(text, b'', b'', font=IBM, fontid=0, just=TE_CNTR if o.type == G_BUTTON else TE_LEFT,
                       color=COLORS if typ == G_BOXTEXT else COLORS & ~0x80, fontsize=0, thickness=th, txtlen=len(text) + 1, tmplen=1)
        return replace(o, type=typ, text=None, ref=doc.new_ted(ted))
    if o.type in FORMATTED:
        return replace(o, type=typ, text=o.ref.state.text, ref=None)
    return replace(o, type=typ, ref=clip.shared(doc, IMAGES[typ], image_as(o.ref.state, IMAGES[typ], pal)))
