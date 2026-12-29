# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Carrying the object numbers in name files along when objects are deleted or renumbered.

Only the numbers of the object entries change, entries of deleted objects are dropped; everything
else in the file stays as it is. The formats are described at the parsers in rsc.py.
"""

from __future__ import annotations

from pathlib import Path

import rsc
from i18n import tr

SUFFIXES = ('.hrd', '.def', '.rsd', '.dfn', '.rso', '.rsm')
Moves = dict[tuple[int, int], int | None]          # (tree, old number) -> new number, None: deleted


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
        if little:
            is_obj, tree, obj = e[2] == 0, e[1], e[0]
        else:
            is_obj, tree, obj = e[4] == 1, e[2], e[3]
        if is_obj and (tree, obj) in moves:
            new = moves[tree, obj]
            if new is None:
                continue
            if new > 255:
                raise ValueError(new)
            e[0 if little else 3] = new
        out.append(bytes(e))
    return len(out).to_bytes(2, order) + b''.join(out) + data[2 + count * size:]


def _hrd(data: bytes, moves: Moves) -> bytes:
    out, pos = bytearray(data[:8]), 8
    while pos + 6 <= len(data) and data[pos] != rsc.HRD_EOF:
        end = data.find(b'\0', pos + 6) + 1 or len(data)
        e = bytearray(data[pos:end])
        key = int.from_bytes(e[2:4], 'big'), int.from_bytes(e[4:6], 'big')
        pos = end
        if e[0] == rsc.HRD_OBJECT and key in moves:
            if moves[key] is None:
                continue
            e[4:6] = moves[key].to_bytes(2, 'big')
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
    while (tree := r.w(pos)) != rsc.RSO_ENDMARK:
        start, kind = pos, r.w(pos + 2)
        if kind > rsc.DEF_IMAGE_ALT:
            break                                              # unknown from here on: keep as it is
        pos = lines(pos + 5 + r.b(pos + 4))
        out += data[start:pos]
        if kind > rsc.DEF_DIALOG:
            continue
        while (obj := r.w(pos)) != rsc.RSO_ENDMARK:
            start, pos = pos, lines(pos + 3 + r.b(pos + 2))
            new = moves.get((tree, obj), obj)
            if new is not None:
                out += new.to_bytes(2, 'big') + data[start + 2:pos]
        out += data[pos:pos + 2]
        pos += 2
    return bytes(out + data[pos:])


def patch(path: Path, moves: Moves) -> bytes | None:
    """The contents of the name file with new numbers; None if this is not possible safely."""
    data, suffix = path.read_bytes(), path.suffix.lower()
    try:
        before = rsc.parse_names(path).objects
        if not any(k in moves for k in before):
            return data
        if suffix == '.hrd':
            out = _hrd(data, moves)
        elif suffix == '.rso':
            out = _rso(data, moves)
        elif suffix == '.rsm':
            return None                                        # carries a checksum of unknown kind
        else:
            out = _table(data, 14 if suffix == '.dfn' else 16, moves, suffix == '.dfn')
        after = {'.hrd': rsc.parse_hrd, '.rso': rsc.parse_rso, '.dfn': rsc.parse_dfn}.get(suffix, rsc.parse_def)(out).objects
    except (rsc.RscError, ValueError, IndexError):
        return None
    want = {(t, n): name for (t, o), name in before.items() if (n := moves.get((t, o), o)) is not None}
    return out if after == want else None


def failed(path: Path) -> str:
    return tr('{name} ließ sich nicht anpassen und enthält noch die alten Objektnummern', name=path.name)
