# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Finding texts and names in the whole resource, and replacing texts.

An underlined key marked with “[” inside a word (extobj) does not get in the way: “A[bbruch” is
found as “Abbruch”, and the key survives replacing.
"""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, replace

import extobj
import objtree
import rsc
from document import Document, Element, ImageElement, TextElement, TextState, TreeElement
from i18n import N_, tr
from texteditors import split_alert
from translation import with_text
from writer import TEXT_SIZE

FIELDS = {'text': N_('Text'), 'template': N_('Schablone'), 'name': N_('Name'), 'note': N_('Kommentar'), 'help': N_('Hilfetext'), 'number': N_('Nummer')}
MAX_HITS = 2000
_PLACE = re.compile(r'([TS])(\d+)(?:\.O(\d+))?(?:\.M)?', re.I)


@dataclass(frozen=True)
class Query:
    text: str
    case: bool = False
    word: bool = False
    names: bool = True
    wild: bool = False                 # * any characters, ? one, [a-z] one of these; for the whole text, blanks around it aside

    def fits(self, text: str) -> bool:
        return bool(self.pattern().match(text.strip()) if self.wild else self.pattern().search(text))

    def pattern(self) -> re.Pattern:
        if self.wild:
            return re.compile(fnmatch.translate(self.text.strip()), 0 if self.case else re.I)
        p = re.escape(self.text)
        if self.word:
            p = (r'(?<!\w)' if self.text[:1].isalnum() else '') + p + (r'(?!\w)' if self.text[-1:].isalnum() else '')
        return re.compile(p, 0 if self.case else re.I)


@dataclass
class Hit:
    el: Element                        # what to open
    obj: int | None
    what: str                          # key of FIELDS
    text: str                          # as shown and searched
    holder: Element | None = None      # element whose state holds the text; None: cannot be replaced

    @property
    def source(self) -> tuple:
        """The same for hits in the same text, which several objects may show."""
        return id(self.holder), self.obj if self.holder is self.el else None, self.what

    def place(self) -> str:
        return self.el.title + (f' · {tr("Objekt {n}", n=self.obj)}' if self.obj is not None else '')


def _plain(o) -> bytes:
    """Text of an object without the mark of the key."""
    seen = extobj.look(o.type, o.ext_type, o.flags, o.state, o.text)
    return o.text if seen is None or seen.magic else seen.text


def find(doc: Document, query: Query) -> list[Hit]:
    """In the order of the tree; at most MAX_HITS + 1."""
    out: list[Hit] = []
    if not query.text:
        return out
    fits = query.fits
    place = _PLACE.fullmatch(query.text.strip())

    def note(el, obj, what: str, text: str, holder=None):
        if fits(text):
            out.append(Hit(el, obj, what, text, holder))

    if place:                                                  # T3, T3.O14, S5: as in the table of texts
        table, n, obj = place[1].upper(), int(place[2]), place[3] and int(place[3])
        for e in doc.trees if table == 'T' else doc.texts:
            if e.index == n and not e.gone and e.kind != 'ted' and (obj is None or (
                    table == 'T' and e.state is not None and e.state.get(obj) is not None)):
                out.append(Hit(e, obj, 'number', query.text.strip().upper()))
    shown = set()
    for e in doc.trees:
        if e.gone:
            continue
        if query.names and e.name:
            note(e, None, 'name', e.name)
        if query.names and e.note:
            note(e, None, 'note', e.note.replace('\n', ' '))
        if query.names and e.help[0]:
            note(e, None, 'help', e.help[0])
        for o in e.state.objects if e.state is not None else ():
            if query.names and o.help:
                note(e, o.obj, 'help', o.help)
            if query.names and o.name:
                note(e, o.obj, 'name', o.name)
            if query.names and o.note:
                note(e, o.obj, 'note', o.note.replace('\n', ' '))
            if o.text is not None:
                note(e, o.obj, 'text', rsc.to_edit(_plain(o)), e)
            elif isinstance(o.ref, TextElement) and o.ref.state is not None:
                shown.add(id(o.ref))
                note(e, o.obj, 'text', rsc.to_edit(o.ref.state.text), o.ref)
                note(e, o.obj, 'template', rsc.to_edit(o.ref.state.template), o.ref)
        if len(out) > MAX_HITS:
            return out[:MAX_HITS + 1]
    for e in doc.texts:
        if e.state is None or e.gone or id(e) in shown:
            continue
        if query.names and e.nameable and e.name:
            note(e, None, 'name', e.name)
        if query.names and e.note:
            note(e, None, 'note', e.note.replace('\n', ' '))
        for text in e.help if query.names else ():
            if text:
                note(e, None, 'help', text)
        note(e, None, 'text', rsc.to_edit(e.state.text), e)
        if e.kind == 'ted':
            note(e, None, 'template', rsc.to_edit(e.state.template), e)
    for e in doc.images:
        if e.gone or e.state is None:
            continue
        if query.names and e.nameable and e.name:
            note(e, None, 'name', e.name)
        if query.names and e.note:
            note(e, None, 'note', e.note.replace('\n', ' '))
        if e.kind in ('icon', 'cicon'):
            note(e, None, 'text', rsc.to_edit(e.state.props['text']), e)
    return out[:MAX_HITS + 1]


def replace_in(doc: Document, hits: list[Hit], query: Query, new: str) -> tuple[int, list[str], list[tuple[Element, object]]]:
    """Replace in the texts of these hits. One undo step per element; returns the number of texts changed,
    complaints, and the elements changed with their new states."""
    pattern, states, menus, done, problems = query.pattern(), {}, set(), set(), []
    count = 0
    for h in hits:
        if h.holder is None or h.source in done:
            continue
        done.add(h.source)
        el = h.holder
        state = states.get(id(el), (el, el.state))[1]
        refuse = lambda why: problems.append(f'{h.place()}: {why}')
        o = state.get(h.obj) if isinstance(el, TreeElement) else None
        old = _plain(o) if o is not None else state.props['text'] if isinstance(el, ImageElement) else getattr(state, h.what)
        try:
            raw = rsc.from_edit(pattern.sub(lambda _: new, rsc.to_edit(old)))
        except ValueError as e:
            refuse(tr('Das Zeichen „{c}“ gibt es auf dem Atari nicht', c=e.args[0]))
            continue
        if raw == old:
            continue
        if o is not None:
            state = state.with_obj(h.obj, **with_text(o, raw))
            if el.kind == 'menu' and objtree.is_menu(el.state):
                menus.add(id(el))
        elif isinstance(el, ImageElement):
            if el.kind == 'cicon' and len(raw) >= TEXT_SIZE:
                refuse(tr('Der Text eines Farb-Icons darf höchstens {n} Zeichen lang sein', n=TEXT_SIZE - 1))
                continue
            state = state.with_props(text=raw)
        elif el.kind == 'ted':
            if h.what == 'template' and raw.count(b'_') != old.count(b'_'):
                refuse(tr('Die Zahl der Eingabestellen (_) muss {n} bleiben', n=old.count(b'_')))
                continue
            state = state.with_text(**{h.what: raw})
        else:
            if el.kind == 'alert':
                a, b = split_alert(old), split_alert(raw)
                if a and (b is None or (a[0], len(a[1]), len(a[2])) != (b[0], len(b[1]), len(b[2]))):
                    refuse(tr('Der Aufbau des Alerts ginge verloren'))
                    continue
            state = TextState(raw)
        states[id(el)] = el, state
        count += 1
    with doc.together():
        for key, (el, state) in states.items():
            doc.edit(el, objtree.fit_menu(el.state, state) if key in menus else state)
    return count, problems, [(el, el.state) for el, _ in states.values()]


def take_back(doc: Document, changed: list[tuple[Element, object]]) -> int:
    """Undo a replacement in all elements that have not been changed since; returns their number."""
    same = [el for el, state in changed if el.state is state and el.undo]
    for el in same:
        doc.undo(el)
    return len(same)
