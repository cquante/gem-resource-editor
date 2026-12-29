# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Common dialogs to start from, and groups of objects to be added to a dialog.

Everything consists of the object types of the original AES, so it looks and works the same under any TOS.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import rsc
from document import Document, TedState
from i18n import N_, tr
from objdraw import (DEFAULT, EDITABLE, EXIT, G_BOX, G_BOXCHAR, G_BUTTON, G_FTEXT, G_IBOX, G_STRING, LASTOB, OUTLINED, RBUTTON, SELECTABLE,
                     SELECTED, TOUCHEXIT)
from objtree import ObjState, TreeState, extract

DIALOGS = (('empty', N_('Leerer Dialog')), ('question', N_('Meldung mit OK und Abbruch')), ('input', N_('Eingabefelder')),
           ('choice', N_('Auswahl mit Radioknöpfen')), ('list', N_('Liste mit Rollbalken')),
           ('progress', N_('Fortschrittsanzeige')), ('about', N_('Über das Programm')))
BLOCKS = (('buttons', N_('OK und Abbruch')), ('choice', N_('Radioknöpfe')), ('list', N_('Liste mit Rollbalken')),
          ('progress', N_('Fortschrittsbalken')))
BUTTON = 10                            # width of OK and Cancel
# Border and color word. Lines are drawn outside: inside they would take the room of a character, and the AES leaves it out.
FRAME, LINE, BLACK, GRAY = 0x00021100, 0x00FF1100, 0x00001171, 0x00FF1111


class _Tree:
    """Objects in the order in which they are added, which is that of the tree."""

    def __init__(self, doc: Document, w: int, h: int, typ: int = G_BOX, state: int = OUTLINED, spec: int = FRAME):
        self.doc, self.objects, self.w = doc, [], w
        self.add(None, typ, 0, 0, w, h, state=state, spec=spec)

    def add(self, parent: int | None, typ: int, x: int, y: int, w: int, h: int = 1, flags: int = 0, state: int = 0, **kw) -> int:
        n = len(self.objects)
        self.objects.append(ObjState(n, typ, 0, flags, state, x, y, w, h, **kw))
        if parent is not None:
            self.objects[parent] = replace(self.objects[parent], children=self.objects[parent].children + (n,))
        return n

    def string(self, parent: int, x: int | None, y: int, text: str, **kw) -> int:
        """x None: in the middle."""
        raw = rsc.from_edit(text)
        return self.add(parent, G_STRING, (self.w - len(raw)) // 2 if x is None else x, y, len(raw), text=raw, **kw)

    def button(self, parent: int, x: int, y: int, w: int, text: str, flags: int = SELECTABLE | EXIT, **kw) -> int:
        return self.add(parent, G_BUTTON, x, y, w, 1, flags, text=rsc.from_edit(text), **kw)

    def state(self) -> TreeState:
        self.objects[-1] = replace(self.objects[-1], flags=self.objects[-1].flags | LASTOB)
        return TreeState(tuple(self.objects))

    # Each of these draws a block and returns its size.

    def buttons(self, x: int, y: int) -> tuple[int, int]:
        self.button(0, x, y, BUTTON, 'OK', SELECTABLE | DEFAULT | EXIT)
        self.button(0, x + BUTTON + 2, y, BUTTON, tr('Abbruch'))
        return 2 * BUTTON + 2, 1

    def choice(self, x: int, y: int) -> tuple[int, int]:
        """Radio buttons need a parent of their own: selecting one deselects its siblings."""
        texts = [tr('Eins|Auswahl'), tr('Zwei|Auswahl'), tr('Drei|Auswahl')]
        head = rsc.from_edit(tr('Auswahl:'))
        self.string(0, x, y, tr('Auswahl:'))
        w = max(8, *(len(t) + 2 for t in texts))
        box = self.add(0, G_IBOX, x + len(head) + 1, y, 3 * w + 2, 1, spec=0)
        for i, t in enumerate(texts):
            self.button(box, i * (w + 1), 0, w, t, SELECTABLE | RBUTTON, state=0 if i else SELECTED)
        return len(head) + 1 + 3 * w + 2, 1

    def list(self, x: int, y: int, w: int = 30, h: int = 6) -> tuple[int, int]:
        """The lines are as long as they can get, because a program can only write as much as there is room."""
        box = self.add(0, G_BOX, x, y, w, h, spec=LINE)
        for i in range(h):
            text = tr(' Zeile {n}', n=i + 1)
            self.string(box, 0, i, text.ljust(w), flags=SELECTABLE | RBUTTON | TOUCHEXIT)
        self.add(0, G_BOXCHAR, x + w, y, 2, 1, TOUCHEXIT, spec=0x01 << 24 | LINE)
        track = self.add(0, G_BOX, x + w, y + 1, 2, h - 2, TOUCHEXIT, spec=GRAY)
        self.add(track, G_BOX, 0, 0, 2, 2, TOUCHEXIT, spec=LINE)
        self.add(0, G_BOXCHAR, x + w, y + h - 1, 2, 1, TOUCHEXIT, spec=0x02 << 24 | LINE)
        return w + 2, h

    def progress(self, x: int, y: int, w: int = 30) -> tuple[int, int]:
        """The program sets the width of the inner box."""
        box = self.add(0, G_BOX, x, y, w, 1, spec=LINE)
        self.add(box, G_BOX, 0, 0, w // 3, 1, spec=BLACK)
        return w, 1


def dialog(doc: Document, key: str = 'empty') -> TreeState:
    w, h = {'empty': (40, 10), 'question': (40, 9), 'input': (40, 9), 'choice': (44, 8), 'list': (36, 13), 'progress': (36, 8), 'about': (36, 11)}[key]
    t = _Tree(doc, w, h)
    if key == 'empty':
        t.button(0, w - BUTTON, h - 2, 8, 'OK', SELECTABLE | DEFAULT | EXIT)
    elif key == 'question':
        t.string(0, 2, 1, tr('Überschrift'))
        t.string(0, 2, 3, tr('Hier steht, worum es geht,'))
        t.string(0, 2, 4, tr('und was danach passiert.'))
        t.buttons(w - 2 * BUTTON - 4, h - 2)
    elif key == 'input':
        t.string(0, 2, 1, tr('Überschrift'))
        labels = [tr('Name:|Eingabe'), tr('Ort:|Eingabe'), tr('Alter:|Eingabe')]
        room = max(map(len, labels)) + 1
        for i, (label, n, valid) in enumerate(zip(labels, (24, 24, 3), 'XX9')):
            template = rsc.from_edit(label.ljust(room) + '_' * n)
            ted = doc.new_ted(TedState(b'', template, valid.encode() * n, font=3, fontid=0, just=0, color=0x1180, fontsize=0,
                                       thickness=0, txtlen=n + 1, tmplen=len(template) + 1))
            t.add(0, G_FTEXT, 2, 3 + i, len(template), 1, EDITABLE, ref=ted)
        t.buttons(w - 2 * BUTTON - 4, h - 2)
    elif key == 'choice':
        t.string(0, 2, 1, tr('Überschrift'))
        t.choice(2, 3)
        t.buttons(w - 2 * BUTTON - 4, h - 2)
    elif key == 'list':
        t.string(0, 2, 1, tr('Überschrift'))
        t.list(2, 3)
        t.buttons(w - 2 * BUTTON - 4, h - 2)
    elif key == 'progress':
        t.string(0, None, 1, tr('Bitte warten'))
        t.progress(3, 3)
        t.button(0, (w - BUTTON) // 2, h - 2, BUTTON, tr('Abbruch'))
    else:
        for y, text in ((1, tr('Mein Programm')), (3, 'Version 1.0'), (4, f'\u00a9 {date.today().year} {tr("Vorname Nachname")}'),
                        (6, tr('Beschreibung in einer Zeile'))):
            t.string(0, None, y, text)
        t.button(0, (w - BUTTON) // 2, h - 2, BUTTON, 'OK', SELECTABLE | DEFAULT | EXIT)
    return t.state()


def block(doc: Document, key: str) -> tuple[list[list[ObjState]], tuple[int, int]]:
    """Objects, each with everything below it, to be inserted next to each other, and the size of the whole in characters."""
    t = _Tree(doc, 80, 25, G_IBOX, 0, 0)
    size = getattr(t, key)(0, 0)
    state = t.state()
    return [extract(state, c) for c in state.get(0).children], size


def place(state: TreeState, obj: int, new: list[list[ObjState]], size: tuple[int, int]) -> tuple[TreeState, int, list[list[ObjState]]]:
    """Where a block goes: into a free row at the bottom of the box `obj`, or of the dialog, which grows if necessary.
    Returns the tree, the parent and the objects with their positions there."""
    end = lambda pos, length: (pos & 0xFF) + (length & 0xFF) + any(0 < v >> 8 < 128 for v in (pos, length))
    row = lambda n: max((end(state.get(c).y, state.get(c).h) + 1 for c in state.get(n).children), default=1)
    (w, h), box = size, state.get(obj)
    if obj and (w > box.w & 0xFF or row(obj) + h > box.h & 0xFF):
        obj, box = 0, state.get(0)
    y, x = row(obj), 2 if w + 4 <= box.w & 0xFF else max(0, min(2, (box.w & 0xFF) - w))
    if not obj:
        x = 2
        grown = {k: v & 0xFF00 | n for k, v, n in (('w', box.w, w + 4), ('h', box.h, y + h + 1)) if v & 0xFF < n <= 255}
        state = state.with_obj(0, **grown)
    if any(o.flags & DEFAULT for o in state.objects):          # Return can only trigger one
        new = [[replace(o, flags=o.flags & ~DEFAULT) for o in sub] for sub in new]
    return state, obj, [[replace(sub[0], x=sub[0].x + x, y=sub[0].y + y), *sub[1:]] for sub in new]
