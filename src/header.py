# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
C header file with the numbers of all named elements and objects.

A header written by this program carries a mark and is renewed whenever the resource is saved.
Headers from elsewhere are never touched on their own.
"""

from __future__ import annotations

import re
from pathlib import Path

import rsc
from i18n import tr

MARK = 'Created by GEM-RSC-Editor'
KEYWORDS = frozenset('''auto break case char const continue default do double else enum extern float for goto if inline int
long register restrict return short signed sizeof static struct switch typedef union unsigned void volatile while'''.split())
NAME = r'[A-Za-z_][A-Za-z0-9_]*'
KINDS = {rsc.DEF_MENU: 'menu', rsc.DEF_DIALOG: 'form/dialog', rsc.DEF_ALERT: 'alert', rsc.DEF_STRING: 'free string',
         rsc.DEF_IMAGE: 'free image'}


def usable(name: str) -> bool:
    return re.fullmatch(NAME, name) is not None and name not in KEYWORDS


def generate(names: dict, types: dict[tuple[int, int], int], title: str) -> tuple[str, list[str]]:
    """
    names: see namefiles.Names; types: object type by tree and object. Returns the text and
    complaints; what cannot be defined is left in the text as a comment.
    """
    lines = ['/*', f' * Resource indices of {title}', f' * {MARK}; changes are overwritten when the resource is saved', ' */']
    problems: list[str] = []
    seen: dict[str, int] = {}
    order = {'tree': 0, 'object': 0, 'string': 1, 'image': 2}
    section = None
    for (table, index, obj), (name, kind) in sorted(
            names.items(), key=lambda e: (order[e[0][0]], e[0][1], e[0][0] == 'object', e[0][2])):
        value = obj if table == 'object' else index
        if table == 'object':
            tree = names.get(('tree', index, 0), ('', 0))[0]
            note = f'{rsc.OBJ_TYPES.get(types.get((index, obj)), "object").removeprefix("G_")} in tree {tree if usable(tree) else index}'
        else:
            note = KINDS.get(kind, 'tree')
        here = (order[table], index if order[table] == 0 else 0)
        if here != section:
            lines.append('')
            section = here
        # names come from files, too; only what is safe inside a comment may get there
        shown = name if re.fullmatch(NAME, name) else re.sub(r'[^A-Za-z0-9_ .-]', '?', name)
        if not usable(name):
            problems.append(tr('Header: „{name}“ ist in C kein zulässiger Name', name=name))
            lines.append(f'/* not a valid name: {shown} {value}, {note} */')
        elif seen.get(name, value) != value:
            problems.append(tr('Header: „{name}“ ist mehrfach mit verschiedenen Nummern vergeben', name=name))
            lines.append(f'/* already defined: {shown} {value}, {note} */')
        elif name in seen:
            lines.append(f'/* same as above: {shown} {value}, {note} */')
        else:
            seen[name] = value
            lines.append(f'#define {name:<24} {value:>3}  /* {note} */')
    return '\r\n'.join(lines + ['']), problems


def find(rsc_path: Path) -> Path | None:
    """The header next to the resource, if this program wrote it."""
    try:
        for p in sorted(rsc_path.parent.iterdir()):
            if p.stem.lower() == rsc_path.stem.lower() and p.suffix.lower() == '.h' and p.is_file():
                with p.open('rb') as f:
                    if MARK.encode() in f.read(400):
                        return p
    except OSError:
        pass
    return None
