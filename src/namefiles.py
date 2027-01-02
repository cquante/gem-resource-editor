# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Bringing name files up to date: numbers of what was renumbered, entries of what was deleted, and
new or changed names and comments. Everything else in the file stays as it is. The formats are described at the parsers in rsc.py.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

import rsc
from i18n import tr

# (table, tree or number, object or 0) -> (name, kind as in DEF); table: 'tree', 'object', 'string', 'image'
Names = dict[tuple[str, int, int], tuple[str, int]]
LIMITS = {'.def': 8, '.rsd': 8, '.dfn': 8, '.hrd': 16, '.rso': 32}        # room for a name; .rsm cannot be written
NOTE_LINES, NOTE_ROOM = 3, 250                     # what ORCS takes as a comment
SUFFIXES = ('.hrd', '.def', '.rsd', '.dfn', '.rso', '.rsm')


@dataclass
class Moves:
    """Old number -> new number, None: deleted. Whatever is not listed keeps its number."""
    objects: dict[tuple[int, int], int | None] = field(default_factory=dict)      # by (old tree, old number)
    trees: dict[int, int | None] = field(default_factory=dict)
    strings: dict[int, int | None] = field(default_factory=dict)
    images: dict[int, int | None] = field(default_factory=dict)                   # free images

    def __bool__(self) -> bool:
        return bool(self.objects or self.trees or self.strings or self.images)

    def object(self, tree: int, obj: int) -> tuple[int, int] | None:
        t, o = self.trees.get(tree, tree), self.objects.get((tree, obj), obj)
        return None if t is None or o is None else (t, o)

    def apply(self, names: rsc.DefNames) -> rsc.DefNames:
        move = lambda d, m: {n: v for k, v in d.items() if (n := m.get(k, k)) is not None}
        return rsc.DefNames(move(names.trees, self.trees),
                            {n: v for k, v in names.objects.items() if (n := self.object(*k)) is not None},
                            move(names.strings, self.strings), move(names.images, self.images),
                            move(names.tree_types, self.trees), names.warnings,
                            {n: v for k, v in names.notes.items() if (n := self.place(*k)) is not None})

    def place(self, table: str, index: int, obj: int) -> tuple[str, int, int] | None:
        """The new key of an entry; None if its owner is gone."""
        if table == 'object':
            new = self.object(index, obj)
            return new and (table, *new)
        n = {'tree': self.trees, 'string': self.strings, 'image': self.images}[table].get(index, index)
        return None if n is None else (table, n, obj)


class Update:
    """What happens to the entries of one file. `names` and `notes`: changed names and comments by new number, empty: removed."""

    def __init__(self, moves: Moves, names: Names, limit: int, notes: Names | None = None):
        self.moves = moves
        self.names = {k: (n[:limit], kind) for k, (n, kind) in names.items()}
        self.notes = {k: ('\n'.join(note_lines(n)), kind) for k, (n, kind) in (notes or {}).items()}
        # not in the file so far; an entry may have a comment and no name
        self.left = {k: ('', kind) for k, (n, kind) in self.notes.items() if n} | {k: v for k, v in self.names.items() if v[0]}

    def entry(self, table: str, index: int, obj: int = 0) -> tuple[int, int, str | None] | None:
        """New numbers and the new name (None: as before) of an entry; None if its owner is gone."""
        key = self.moves.place(table, index, obj)
        if key is None:
            return None
        self.left.pop(key, None)
        return *key[1:], self.names.get(key, (None, 0))[0]

    def apply(self, names: rsc.DefNames) -> rsc.DefNames:
        out = self.moves.apply(names)
        for (table, index, obj), (name, kind) in self.names.items():
            d = {'tree': out.trees, 'object': out.objects, 'string': out.strings, 'image': out.images}[table]
            key = (index, obj) if table == 'object' else index
            d.pop(key, None)
            if name:
                d[key] = name
            if table == 'tree':
                if name:
                    out.tree_types.setdefault(index, kind)
                else:
                    out.tree_types.pop(index, None)
        for key, (text, _) in self.notes.items():
            out.notes.pop(key, None)
            if text:
                out.notes[key] = text
        return out


def clean_note(text: str) -> str:
    """What can be kept of a comment while it is being typed: at most 3 lines in characters of the Atari."""
    fit = lambda c: c if c >= ' ' and rsc.encodable(c) else ' ' if c.isspace() else '?'
    return '\n'.join(''.join(map(fit, line))[:NOTE_ROOM] for line in text.split('\n')[:NOTE_LINES])


def note_lines(text: str) -> list[str]:
    """The lines to be stored; an empty one would end the comment."""
    return [line.rstrip() for line in text.split('\n') if line.strip()]


def table_of(kind: int) -> str:
    """Kind of a tree or free element as in DEF."""
    return ('string' if kind in (rsc.DEF_ALERT, rsc.DEF_STRING) else
            'image' if kind in (rsc.DEF_IMAGE, rsc.DEF_IMAGE_ALT) else 'tree')


def siblings(path: Path) -> list[Path]:
    """All name files next to the RSC file, not only the one that is displayed."""
    stem = path.stem.lower()
    try:
        return sorted(p for p in path.parent.iterdir() if p.stem.lower() == stem and p.suffix.lower() in SUFFIXES)
    except OSError:
        return []


def _number(table: str, index: int, obj: int) -> int:
    if max(index, obj) > 255 and table == 'object':
        raise ValueError(index, obj)
    return index << 8 | obj if table == 'object' else index


def _table(data: bytes, size: int, up: Update, little: bool) -> bytes:
    """DEF, RSD and DFN: a count, then entries of fixed size; the last one may be cut short."""
    order = 'little' if little else 'big'
    count = int.from_bytes(data[:2], order)
    at, name_at = (0, 4) if little else (2, 6)                 # word: number, or tree · 256 + object
    out, def_types = [], False                                 # DFN with the types of DEF, see rsc.dfn_kind()
    kinds = rsc.dfn_kinds(data) if little else []
    for i in range(count):
        e = bytearray(data[2 + i * size:2 + (i + 1) * size])
        index = int.from_bytes(e[at:at + 2], order)
        if little:
            is_obj, kind = e[2] == 0, kinds[i]
            if e[2] == 1 and kind == rsc.DEF_STRING:
                e[3] = e[3] or 1                               # see rsc.dfn_kinds()
            def_types |= e[2] in (5, 6)
        else:
            is_obj, kind = e[4] == 1, rsc.def_kind(e[4], e[5])
        if not is_obj and kind is None:
            if up.moves:
                raise ValueError(i)                            # whose number is it?
            out.append(bytes(e))
            continue
        table = 'object' if is_obj else table_of(kind)
        new = up.entry(table, *((index >> 8, index & 0xFF) if is_obj else (index,)))
        if new is None or new[2] == '':
            continue
        e[at:at + 2] = _number(table, *new[:2]).to_bytes(2, order)
        if new[2] is not None:
            e[name_at:name_at + 8] = new[2].encode('ascii').ljust(8, b'\0')
            if not little:
                e[name_at + 8:name_at + 9] = b'\0'
        out.append(bytes(e))
    for (table, index, obj), (name, kind) in sorted(up.left.items()):
        out = [e.ljust(size, b'\0') for e in out]
        number = _number(table, index, obj).to_bytes(2, order)
        if little:
            types = {rsc.DEF_MENU: (2, 0), rsc.DEF_ALERT: (4, 0), rsc.DEF_STRING: (5, 0) if def_types else (1, 1),
                     rsc.DEF_IMAGE: (6, 0) if def_types else (2, 1)}
            head = number + bytes((0, 0) if table == 'object' else types.get(kind, (3, 0)))
        else:
            head = bytes(2) + number + bytes((1, 0) if table == 'object' else (0, kind))
        out.append((head + name.encode('ascii')).ljust(size, b'\0'))
    return len(out).to_bytes(2, order) + b''.join(out) + data[2 + count * size:]


HRD_KINDS = {rsc.HRD_ALERT: rsc.DEF_ALERT, rsc.HRD_FREESTR: rsc.DEF_STRING, rsc.HRD_FREEBIT: rsc.DEF_IMAGE,
             rsc.HRD_DIALOG: rsc.DEF_DIALOG, rsc.HRD_MENU: rsc.DEF_MENU}


def _hrd(data: bytes, up: Update) -> bytes:
    out, pos = bytearray(data[:8]), 8
    word = lambda v: v.to_bytes(2, 'big')
    while pos + 6 <= len(data) and data[pos] != rsc.HRD_EOF:
        end = data.find(b'\0', pos + 6) + 1 or len(data)
        e = bytearray(data[pos:end])
        tree, obj = int.from_bytes(e[2:4], 'big'), int.from_bytes(e[4:6], 'big')
        pos = end
        if e[0] == rsc.HRD_OBJECT:
            new = up.entry('object', tree, obj)
        elif e[0] in HRD_KINDS:
            new = up.entry(table_of(HRD_KINDS[e[0]]), tree)
            new = new and (new[0], obj, new[2])
        else:
            new = tree, obj, None
        if new is not None and new[2] != '':
            e[2:6] = word(new[0]) + word(new[1])
            if new[2] is not None:
                e[6:] = new[2].encode('ascii') + b'\0'
            out += e
    types = {v: k for k, v in HRD_KINDS.items()}
    for (table, index, obj), (name, kind) in sorted(up.left.items(), key=lambda e: (e[0][1], e[0][0] == 'object', e[0][2])):
        typ = rsc.HRD_OBJECT if table == 'object' else types.get(kind, rsc.HRD_DIALOG)
        out += bytes((typ, 0)) + word(index) + word(obj) + name.encode('ascii') + b'\0'
    return bytes(out + data[pos:])


def _rso(data: bytes, up: Update) -> bytes:
    """Entries whose name is removed stay with an empty one, because comments and objects hang on them."""
    r = rsc.Reader(data, little=False)
    pos = 262 if r.w(8) == 1 else r.l(4)
    out = bytearray(data[:pos])
    word = lambda v: v.to_bytes(2, 'big')
    text = lambda s: bytes([len(s)]) + rsc.atari_encode(s)
    comment = lambda key: b''.join(map(text, note_lines(up.notes.get(key, ('', 0))[0]))) + b'\0'

    def lines(p: int) -> int:
        """Behind the comment lines at p, which end with an empty one."""
        while n := r.b(p):
            p += n + 1
        return p + 1

    def entry(p: int, head: bytes, name: str | None, key: tuple) -> tuple[bytes, int]:
        """The entry with its name at p, and the position behind it. key: its new one."""
        behind = p + 1 + r.b(p)
        end = lines(behind)
        return head + (data[p:behind] if name is None else text(name)) + (comment(key) if key in up.notes else data[behind:end]), end

    def new_objects(tree: int) -> bytes:
        keys = sorted(k for k in up.left if k[0] == 'object' and k[1] == tree)
        return b''.join(word(k[2]) + text(up.left.pop(k)[0]) + comment(k) for k in keys)

    start, pos = pos, lines(pos)
    out += data[start:pos]
    while (index := r.w(pos)) != rsc.RSO_ENDMARK:
        kind = r.w(pos + 2)
        if kind > rsc.DEF_IMAGE_ALT:
            break                                              # unknown from here on: keep as it is
        new = up.entry(table_of(kind), index)
        raw, pos = entry(pos + 4, word(new[0] if new else 0) + word(kind), new[2] if new else None, (table_of(kind), *new[:2]) if new else ())
        out += raw if new else b''
        if kind > rsc.DEF_DIALOG:
            continue
        while (obj := r.w(pos)) != rsc.RSO_ENDMARK:
            at = up.entry('object', index, obj)
            raw, pos = entry(pos + 2, word(at[1] if at else 0), at[2] if at else None, ('object', *at[:2]) if at else ())
            out += raw if at else b''
        if new:
            out += new_objects(new[0]) + data[pos:pos + 2]
        pos += 2
    for key in sorted(k for k in up.left if k[0] != 'object'):
        name, kind = up.left.pop(key)
        out += word(key[1]) + word(kind) + text(name) + comment(key)
        if key[0] == 'tree':
            out += new_objects(key[1]) + word(rsc.RSO_ENDMARK)
    for tree in sorted({k[1] for k in up.left}):               # objects of trees without an entry
        out += word(tree) + word(rsc.DEF_DIALOG) + b'\0\0' + new_objects(tree) + word(rsc.RSO_ENDMARK)
    return bytes(out + data[pos:])


def _content(names: rsc.DefNames) -> tuple:
    return names.trees, names.objects, names.strings, names.images, names.tree_types, names.notes


def patch(path: Path, moves: Moves, names: Names | None = None, notes: Names | None = None) -> bytes | None:
    """The contents of the name file brought up to date; None if this is not possible safely."""
    data, suffix = path.read_bytes(), path.suffix.lower()
    try:
        before = rsc.parse_names(path)
        up = Update(moves, names or {}, LIMITS.get(suffix, 255), notes if suffix == '.rso' else None)
        want = up.apply(before)
        if _content(want) == _content(before):
            return data
        if suffix == '.hrd':
            out, parse = _hrd(data, up), rsc.parse_hrd
        elif suffix == '.rso':
            out, parse = _rso(data, up), rsc.parse_rso
        elif suffix == '.rsm':
            return None                                        # carries a checksum of unknown kind
        else:
            out = _table(data, 14 if suffix == '.dfn' else 16, up, suffix == '.dfn')
            parse = rsc.parse_dfn if suffix == '.dfn' else rsc.parse_def
        return out if _content(parse(out)) == _content(want) else None
    except (rsc.RscError, ValueError, IndexError, OverflowError):
        return None


def new_hrd(names: Names) -> bytes:
    """A name file with all names; HRD because it takes long names and is read first."""
    return _hrd(b'\0\1' + bytes(6) + bytes((rsc.HRD_EOF,)) + bytes(6), Update(Moves(), names, LIMITS['.hrd']))


def new_rso(names: Names, notes: Names) -> bytes:
    """
    A file of ORCS with all names and comments; no other name file has room for comments. The header
    says what ORCS itself puts there: names in upper case, starting with a letter, and to be written
    by it are RSC, RSO and HRD. Its checksum leaves out the four words for menus.
    """
    word, long = (lambda v: v.to_bytes(2, 'big')), (lambda v: v.to_bytes(4, 'big'))
    letters = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz'

    def rule(alpha: int, alnum: int, more: str, allowed: str) -> bytes:
        """upper, lower, letters, letters and digits · 40 bytes added · 40 removed · set of 256 characters"""
        bits = sum(1 << ord(c) for c in allowed)
        return (word(1) + word(0) + word(alpha) + word(alnum) + more.encode().ljust(80, b'\0')
                + b''.join(long(bits >> n & 0xFFFFFFFF) for n in range(0, 256, 32)))

    now = long(int(time.time()))
    size = 330
    head = (long(rsc.RSO_MAGIC) + long(size) + word(10) + long(0) + long(0x100C0000) + word(LIMITS['.rso'])
            + rule(1, 0, '', letters) + rule(0, 1, '_', letters + '0123456789_') + now + now + word(ord('@')))
    menus = word(2) + word(1) + word(2) + word(0)
    tail = long(0) * 2 + bytes(32) + word(0xFFFF) + word(0) * 2 + long(1)          # no checksum of the RSC, first edition
    data = head + menus + tail + word(rso_checksum(head + tail))
    # no comments on the file, no entries, no help texts
    return _rso(data + b'\0' + word(rsc.RSO_ENDMARK) * 2, Update(Moves(), names, LIMITS['.rso'], notes))


def rso_checksum(data: bytes) -> int:
    c = 0
    for i in range(0, len(data), 2):
        c = ((c << 1 | c >> 15) & 0xFFFF) + int.from_bytes(data[i:i + 2], 'big') & 0xFFFF
    return c


def shortened(path: Path, names: Names) -> str:
    """A notice if the file has no room for some of the names."""
    limit = LIMITS.get(path.suffix.lower(), 255)
    long = [n for n, _ in names.values() if len(n) > limit]
    return tr('{file}: Namen auf {n} Zeichen gekürzt: {list}', file=path.name, n=limit, list=', '.join(long[:6])) if long else ''


def failed(path: Path) -> str:
    return tr('{name} ließ sich nicht anpassen und enthält noch die alten Nummern', name=path.name)
