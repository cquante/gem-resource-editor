# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Extended objects: checkboxes, round radio buttons, group frames, headlines and buttons with a
shortcut or for the keys Undo and Help. Two conventions are in use, both invisible to a plain AES, which draws a normal button:

  MagiC   ob_state: WHITEBAK, and in the high byte the kind and the position of the underlined
          character. MagiC and XaAES draw these objects themselves, cflib does so elsewhere.
          (documentation of MagiC 3, “Objekt-Typen”; cflib, magxobj.c)
  MyDial  ob_type: a number in the high byte. “[” in the text stands before the underlined
          character. Drawn by the libraries FlyDial, MyDial and others. (documentation of ORCS, appendix A)

If both are present, the one of MagiC counts, as in the dialogs of ResourceMaster.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from i18n import N_

STYLES = (('all', N_('MagiC und MyDial')), ('magic', N_('nur MagiC')), ('', N_('wie ein einfaches AES')))

WHITEBAK, CHECKED, SHADOWED = 0x40, 0x04, 0x20
SELECTABLE, DEFAULT, EXIT, RBUTTON, TOUCHEXIT, FLAG11 = 0x01, 0x02, 0x04, 0x10, 0x40, 0x0800
BOXTEXT, IBOX, BUTTON, BOXCHAR, STRING, TITLE = 22, 25, 26, 27, 28, 32
LAST = 15                              # MagiC: last position that can be underlined


@dataclass(frozen=True)
class Look:
    kind: str                          # 'check' | 'radio' | 'group' | 'headline' | 'corner' | 'circle' | 'key': drawn as usual
    text: bytes = b''                  # as shown
    under: int | None = None           # position of the underlined character
    magic: bool = False
    special: str = ''                  # 'undo' | 'help': the key that operates it, too
    own: bool = False                  # drawn by MyDial, not by the AES

    @property
    def key(self) -> bytes:
        """The character that operates the object together with Alternate."""
        return self.text[self.under:self.under + 1].upper() if self.under is not None else b''


def look(typ: int, ext: int, flags: int, state: int, text: bytes | None, style: str = 'all') -> Look | None:
    """How the object is shown, None if like any other."""
    text = text or b''
    if style and state & WHITEBAK and typ in (BUTTON, STRING, TITLE):
        high = state >> 8 & 0xFF
        at = high & 15 if high < 0xFE and high & 15 < len(text) else None
        if typ != BUTTON:
            return Look('headline', text, None, True) if high & 0x80 else Look('key', text, at, True)
        kind = 'group' if high == 0xFE else 'key' if not high & 0x80 else 'radio' if flags & RBUTTON else 'check'
        return Look(kind, text, at, True)
    if style != 'all':
        return None
    kind = {(IBOX, 17): 'corner', (BOXCHAR, 22): 'circle', (BUTTON, 19): 'headline', (STRING, 19): 'headline', (BUTTON, 20): 'group',
            (BUTTON, 31): 'key', (BUTTON, 21): 'key', (BOXTEXT, 21): 'key', (STRING, 18): None if flags & EXIT else 'radio' if flags & RBUTTON else 'key',
            (BUTTON, 18): 'key' if flags & (EXIT | FLAG11) else 'radio' if flags & RBUTTON else 'check'}.get((typ, ext))
    if kind is None:
        return None
    special = 'help' if ext == 21 else 'undo' if typ == BUTTON and (ext == 31 or ext == 18 and flags & FLAG11) else ''
    if ext != 18:                                              # the others show “[” like any character
        return Look(kind, text, None, special=special, own=kind != 'key')
    at = text.find(b'[')
    clean = text.replace(b'[', b'')
    return Look(kind, clean, at if 0 <= at < len(clean) and text.count(b'[') == 1 else None, special=special, own=True)


_SHORTCUT = re.compile(rb'(.*[^ ])( +)([\^\x01\x07][^ ]{1,5})|(.*[^ ])(  +)([^ ]{1,5})', re.S)


def shortcut(text: bytes | None) -> tuple[bytes, bytes, bytes] | None:
    """Entry, gap and key at its right edge: a character after ^, Shift or Alt, or something short after a wide gap."""
    m = _SHORTCUT.fullmatch((text or b'').rstrip(b' '))
    return (m.groups()[:3] if m[1] else m.groups()[3:]) if m else None


def split_right(text: bytes) -> tuple[bytes, bytes]:
    """G_SHORTCUT: what is drawn at the left and at the right edge. Blanks at the end remain as a margin."""
    m = shortcut(text)
    return (m[0], m[2] + text[len(text.rstrip(b' ')):]) if m else (text, b'')


# --------------------------------------------------------------------------- Making them

@dataclass(frozen=True)
class Form:
    """A kind of object to be chosen; high: high byte of ob_state besides the position, None: MyDial or normal."""
    key: str
    title: str
    types: tuple[int, ...]
    ext: int = 0
    high: int | None = None
    on: int = 0                        # flags that belong to it
    off: int = 0
    size: tuple[int, int] = (0, 0)     # of a new object, as stored; width 0: from the text


NORMAL = Form('', N_('normal'), (BOXTEXT, IBOX, BUTTON, BOXCHAR, STRING, TITLE))
FORMS = (
    Form('m-key', N_('Knopf mit Taste (MagiC)'), (BUTTON,), high=0, on=SELECTABLE, size=(10, 0x0001)),
    Form('m-check', N_('Checkbox (MagiC)'), (BUTTON,), high=0x80, on=SELECTABLE, off=RBUTTON, size=(0, 0x0101)),
    Form('m-radio', N_('Radioknopf (MagiC)'), (BUTTON,), high=0x80, on=SELECTABLE | RBUTTON, size=(0, 0x0101)),
    Form('m-group', N_('Gruppenrahmen (MagiC)'), (BUTTON,), high=0xFE, off=SELECTABLE | RBUTTON | EXIT, size=(20, 5)),
    Form('m-head', N_('Überschrift (MagiC)'), (STRING,), high=0xFF, size=(20, 0x0201)),
    Form('m-text', N_('Text mit Taste (MagiC)'), (STRING, TITLE), high=0, size=(0, 1)),
    Form('d-key', N_('Knopf mit Taste (MyDial)'), (BUTTON,), 18, on=SELECTABLE | EXIT, off=RBUTTON, size=(10, 1)),
    Form('d-check', N_('Checkbox (MyDial)'), (BUTTON,), 18, on=SELECTABLE, off=RBUTTON | EXIT, size=(0, 1)),
    Form('d-radio', N_('Radioknopf (MyDial)'), (BUTTON, STRING), 18, on=SELECTABLE | RBUTTON, off=EXIT, size=(0, 1)),
    Form('d-undo', N_('Undo-Knopf (MyDial)'), (BUTTON,), 18, on=SELECTABLE | EXIT | FLAG11, off=RBUTTON, size=(10, 1)),
    Form('d-undo31', N_('Undo-Knopf, Typ 31 (MyDial)'), (BUTTON,), 31, on=SELECTABLE | EXIT, off=RBUTTON | DEFAULT, size=(10, 1)),
    Form('d-help', N_('Help-Knopf (MyDial)'), (BOXTEXT, BUTTON), 21, on=SELECTABLE | EXIT, off=RBUTTON, size=(8, 1)),
    Form('d-group', N_('Gruppenrahmen (MyDial)'), (BUTTON,), 20, off=SELECTABLE | RBUTTON | EXIT, size=(20, 5)),
    Form('d-head', N_('Überschrift (MyDial)'), (STRING, BUTTON), 19, off=SELECTABLE | RBUTTON | EXIT, size=(20, 1)),
    Form('d-text', N_('Text mit Taste (MyDial)'), (STRING,), 18, off=RBUTTON, size=(0, 1)),
    Form('d-corner', N_('Ecke zum Verschieben (MyDial)'), (IBOX,), 17, on=TOUCHEXIT, size=(2, 1)),
    Form('d-circle', N_('Kreisknopf für Popups (MyDial)'), (BOXCHAR,), 22, on=TOUCHEXIT, size=(2, 1)),
)
_KINDS = {'key': 'key', 'check': 'check', 'radio': 'radio', 'group': 'group', 'headline': 'head', 'corner': 'corner', 'circle': 'circle'}


def forms(typ: int) -> list[Form]:
    return [f for f in (NORMAL, *FORMS) if typ in f.types]


def form_of(o) -> Form | None:
    """The form of an object state; None if the number or the bits mean something unknown."""
    seen = look(o.type, o.ext_type, o.flags, o.state, o.text)
    if seen is None:
        return NORMAL if not o.ext_type and not o.state >> 8 else None
    if seen.special:
        key = 'd-help' if seen.special == 'help' else 'd-undo31' if o.ext_type == 31 else 'd-undo'
        return next(f for f in FORMS if f.key == key)
    kind = 'text' if seen.kind == 'key' and o.type != BUTTON else _KINDS[seen.kind]
    return next((f for f in FORMS if f.key == ('m-' if seen.magic else 'd-') + kind and o.type in f.types and f.ext in (0, o.ext_type)), None)


def _marked(o, form: Form, text: bytes, at: int | None) -> dict:
    """Text and state with the character at this position underlined."""
    if form.high is not None:
        high = form.high
        if high in (0, 0x80):
            at = at if at is not None and at <= LAST else None
            high = at | high if at is not None else 0xFF if high else None
        if high is None:                                       # nothing underlined: an ordinary object
            return dict(text=text, state=o.state & 0xBF)
        return dict(text=text, state=o.state & 0xBF | WHITEBAK | high << 8)
    changes = dict(state=o.state & 0xBF)
    if o.text is not None:
        changes['text'] = text[:at] + b'[' + text[at:] if at is not None and form.ext == 18 else text
    return changes


def with_form(o, form: Form) -> dict:
    """What to change to turn an object into this form; the underlined character is kept."""
    seen = look(o.type, o.ext_type, o.flags, o.state, o.text)
    text, at = (seen.text, seen.under) if seen else (o.text, None)
    if form.key in ('m-key', 'm-text') and at is None and text:
        at = next((i for i, c in enumerate(text) if c > 0x20), 0)
    out = dict(ext_type=form.ext, flags=o.flags & ~form.off & ~(FLAG11 if seen and seen.special == 'undo' else 0) | form.on, **_marked(o, form, text, at))
    if form.key == 'd-corner':
        out['state'] |= 0x12                                   # OUTLINED, CROSSED: a crossed box where nobody knows it
    return out


def with_key(o, key: bytes) -> dict | None:
    """What to change to underline the first such character of the text; b'' for none, None if there is no place."""
    seen, form = look(o.type, o.ext_type, o.flags, o.state, o.text), form_of(o)
    if seen is None or form is None or (seen.kind in ('group', 'headline') if seen.magic else form.ext != 18):
        return None
    at = seen.text.upper().find(key.upper()) if key else None
    if at is not None and (at < 0 or seen.magic and at > LAST):
        return None
    return _marked(o, form, seen.text, at)
