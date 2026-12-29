# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Carrying the numbers in name files along when elements or objects are deleted or renumbered.

Only the numbers of the entries change, entries of what was deleted are dropped; everything else
in the file stays as it is. The formats are described at the parsers in rsc.py.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import rsc
from i18n import tr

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

    def element(self, kind: int, index: int) -> int | None:
        """New number of a tree or free element; kind as in DEF."""
        table = (self.strings if kind in (rsc.DEF_ALERT, rsc.DEF_STRING) else
                 self.images if kind in (rsc.DEF_IMAGE, rsc.DEF_IMAGE_ALT) else self.trees)
        return table.get(index, index)

    def apply(self, names: rsc.DefNames) -> rsc.DefNames:
        move = lambda d, m: {n: v for k, v in d.items() if (n := m.get(k, k)) is not None}
        return rsc.DefNames(move(names.trees, self.trees),
                            {n: v for k, v in names.objects.items() if (n := self.object(*k)) is not None},
                            move(names.strings, self.strings), move(names.images, self.images),
                            move(names.tree_types, self.trees), names.warnings)


def siblings(path: Path) -> list[Path]:
    """All name files next to the RSC file, not only the one that is displayed."""
    stem = path.stem.lower()
    try:
        return sorted(p for p in path.parent.iterdir() if p.stem.lower() == stem and p.suffix.lower() in SUFFIXES)
    except OSError:
        return []


def _table(data: bytes, size: int, moves: Moves, little: bool) -> bytes:
    """DEF, RSD and DFN: a count, then entries of fixed size; the last one may be cut short."""
    order = 'little' if little else 'big'
    count = int.from_bytes(data[:2], order)
    out = []
    for i in range(count):
        e = bytearray(data[2 + i * size:2 + (i + 1) * size])
        at = 0 if little else 2                                # word: number, or tree · 256 + object
        index = int.from_bytes(e[at:at + 2], order)
        if little:
            is_obj = e[2] == 0
            kind = {1: rsc.DEF_STRING, 4: rsc.DEF_STRING, 2: rsc.DEF_IMAGE if e[3] else rsc.DEF_MENU}.get(e[2], rsc.DEF_DIALOG)
        else:
            is_obj, kind = e[4] == 1, e[5]
        if is_obj:
            key = moves.object(index >> 8, index & 0xFF)
            if key is not None and max(key) > 255:
                raise ValueError(key)
            new = None if key is None else key[0] << 8 | key[1]
        else:
            new = moves.element(kind, index)
        if new is not None:
            e[at:at + 2] = new.to_bytes(2, order)
            out.append(bytes(e))
    return len(out).to_bytes(2, order) + b''.join(out) + data[2 + count * size:]


def _hrd(data: bytes, moves: Moves) -> bytes:
    kinds = {rsc.HRD_ALERT: rsc.DEF_ALERT, rsc.HRD_FREESTR: rsc.DEF_STRING, rsc.HRD_FREEBIT: rsc.DEF_IMAGE,
             rsc.HRD_DIALOG: rsc.DEF_DIALOG, rsc.HRD_MENU: rsc.DEF_MENU}
    out, pos = bytearray(data[:8]), 8
    while pos + 6 <= len(data) and data[pos] != rsc.HRD_EOF:
        end = data.find(b'\0', pos + 6) + 1 or len(data)
        e = bytearray(data[pos:end])
        tree, obj = int.from_bytes(e[2:4], 'big'), int.from_bytes(e[4:6], 'big')
        pos = end
        if e[0] == rsc.HRD_OBJECT:
            key = moves.object(tree, obj)
        elif e[0] in kinds:
            new = moves.element(kinds[e[0]], tree)
            key = None if new is None else (new, obj)
        else:
            key = tree, obj
        if key is not None:
            e[2:6] = key[0].to_bytes(2, 'big') + key[1].to_bytes(2, 'big')
            out += e
    return bytes(out + data[pos:])


def _rso(data: bytes, moves: Moves) -> bytes:
    r = rsc.Reader(data, little=False)
    pos = 262 if r.w(8) == 1 else r.l(4)
    out = bytearray(data[:pos])

    def lines(p: int) -> int:
        """Behind the comment lines at p, which end with an empty one."""
        while n := r.b(p):
            p += n + 1
        return p + 1

    start, pos = pos, lines(pos)
    out += data[start:pos]
    while (index := r.w(pos)) != rsc.RSO_ENDMARK:
        start, kind = pos, r.w(pos + 2)
        if kind > rsc.DEF_IMAGE_ALT:
            break                                              # unknown from here on: keep as it is
        pos = lines(pos + 5 + r.b(pos + 4))
        new = moves.element(kind, index)
        if new is not None:
            out += new.to_bytes(2, 'big') + data[start + 2:pos]
        if kind > rsc.DEF_DIALOG:
            continue
        while (obj := r.w(pos)) != rsc.RSO_ENDMARK:
            start, pos = pos, lines(pos + 3 + r.b(pos + 2))
            key = moves.object(index, obj)
            if key is not None:
                out += key[1].to_bytes(2, 'big') + data[start + 2:pos]
        if new is not None:
            out += data[pos:pos + 2]
        pos += 2
    return bytes(out + data[pos:])


def _content(names: rsc.DefNames) -> tuple:
    return names.trees, names.objects, names.strings, names.images, names.tree_types


def patch(path: Path, moves: Moves) -> bytes | None:
    """The contents of the name file with new numbers; None if this is not possible safely."""
    data, suffix = path.read_bytes(), path.suffix.lower()
    try:
        before = rsc.parse_names(path)
        want = moves.apply(before)
        if _content(want) == _content(before):
            return data
        if suffix == '.hrd':
            out, parse = _hrd(data, moves), rsc.parse_hrd
        elif suffix == '.rso':
            out, parse = _rso(data, moves), rsc.parse_rso
        elif suffix == '.rsm':
            return None                                        # carries a checksum of unknown kind
        else:
            out = _table(data, 14 if suffix == '.dfn' else 16, moves, suffix == '.dfn')
            parse = rsc.parse_dfn if suffix == '.dfn' else rsc.parse_def
        return out if _content(parse(out)) == _content(want) else None
    except (rsc.RscError, ValueError, IndexError, OverflowError):
        return None


def failed(path: Path) -> str:
    return tr('{name} ließ sich nicht anpassen und enthält noch die alten Nummern', name=path.name)
