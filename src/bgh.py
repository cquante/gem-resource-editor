# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Help texts for BubbleGEM in BGH files, a text file beside the resource (“BubbleGEM-Help-File
Spezifikation v1.2” by Armin Diedering, bgh.hyp).

  #BGH 000 000 000       first line
  #Dial 007 text         a group: tree 7, its own text may be missing
  # 003 text             object 3 of the group before
  # 004 ^                the same text as the entry before in this group
  # 039 >002             the text # 002 of the group #More 000
  #Alert 018             an alert, by the number of its free string; objects 1 to 3 are its buttons
  #User 000              asked for by the program itself

A “|” is a line break in the bubble and “||” the character itself, so an empty line needs a blank: “| |”. All other lines mean nothing and are kept. A text “^” depends on the order of
the lines, so it is resolved when reading and made again when writing. There is also a binary form, which only
BGH.PRG is supposed to write.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import rsc
from i18n import tr
from namefiles import Moves

SECTIONS = ('More', 'Dial', 'Alert', 'User')       # order of new groups
OWN = -1                               # in place of an object: the text of the group itself
BUTTONS = 3                            # of an alert
MAX_TEXT = 255                         # BubbleGEM keeps the text in a string of Pascal
HEAD = b'#BGH 000 000 000'
_GROUP = re.compile(rb'#(Dial|Alert|User|More) (\d{3,})(?: (.*))?', re.S)
_ENTRY = re.compile(rb'# (\d{3,}) (.+)', re.S)
_LINK = re.compile(r'>(\d+)\s*')

Key = tuple[str, int, int]             # section, group, object or OWN
Texts = dict[Key, str]


class BghError(Exception):
    """The file cannot be used."""


@dataclass
class _Line:
    raw: bytes                         # without the end of the line
    end: bytes = b''
    key: Key | None = None
    text: str = ''                     # with “^” resolved
    same: bool = False                 # was “^”


@dataclass
class _Block:
    """A group with everything up to the next one; the first block is what comes before all groups."""
    lines: list[_Line] = field(default_factory=list)

    @property
    def key(self) -> Key | None:
        return self.lines[0].key if self.lines else None


def _parse(data: bytes) -> list[_Block]:
    if data.startswith(b'#BGB'):
        raise BghError(tr('binäre BGH-Datei; BGH.PRG macht daraus die lesbare Form'))
    if not data.startswith(b'#BGH'):
        raise BghError(tr('keine BGH-Datei'))
    parts = re.split(rb'(\r\n|\n|\r)', data)
    blocks, last = [_Block()], None
    for raw, end in zip(parts[::2], [*parts[1::2], b'']):
        if not raw and not end:
            continue
        line = _Line(raw, end)
        if m := _GROUP.fullmatch(raw):
            line.key = (m[1].decode(), int(m[2]), OWN)
            line.text = rsc.to_edit(m[3] or b'').rstrip()
            last = line.text or None
            blocks.append(_Block())
        elif (m := _ENTRY.fullmatch(raw)) and blocks[-1].key:
            text = rsc.to_edit(m[2]).rstrip()
            line.same = text == '^'
            text = last if line.same else text
            if text:                                           # “^” without anything before it is an error
                line.key, line.text, last = (*blocks[-1].key[:2], int(m[1])), text, text
        blocks[-1].lines.append(line)
    return blocks


def _texts(blocks: list[_Block]) -> Texts:
    """If something is there twice, the first one counts."""
    out: Texts = {}
    for b in blocks:
        for line in b.lines:
            if line.key and line.text:
                out.setdefault(line.key, line.text)
    return out


def read(data: bytes) -> Texts:
    return _texts(_parse(data))


def find(rsc_path: Path) -> Path | None:
    """The help file next to a resource; the suffix may also be HLP."""
    stem = rsc_path.stem.lower()
    try:
        found = {p.suffix.lower(): p for p in sorted(rsc_path.parent.iterdir()) if p.stem.lower() == stem and p.suffix.lower() in ('.bgh', '.hlp')}
        if '.bgh' in found:
            return found['.bgh']
        if '.hlp' in found:
            with found['.hlp'].open('rb') as f:
                return found['.hlp'] if f.read(4) in (b'#BGH', b'#BGB') else None
    except OSError:
        pass
    return None


def link(text: str) -> int | None:
    """The number of the common text this one refers to."""
    m = _LINK.fullmatch(text)
    return int(m[1]) if m else None


def clean(text: str) -> str:
    """What can be stored of an input: one line in characters of the Atari, breaks as “|”."""
    text = text.replace('\n', '|')
    return ''.join(c if 0x2401 <= ord(c) <= 0x2421 or c >= ' ' and rsc.encodable(c) else ' ' if c.isspace() else '?' for c in text)


def stored(text: str) -> str:
    """Input with line breaks as BubbleGEM wants it."""
    out = ''
    for i, line in enumerate(text.split('\n')):
        line = clean(line).replace('|', '||')
        # a break before nothing or before “||” would be taken for that character
        out += line if not i else '|' + (' ' if not line or line[0] == '|' else '') + line
    return out


def shown(text: str) -> str:
    """The reverse: a stored text with line breaks."""
    lines = [part.replace('\0', '|') for part in text.replace('||', '\0').split('|')]
    return '\n'.join('' if x == ' ' else x for x in lines)


def _moved(moves: Moves, key: Key) -> Key | None:
    """The new numbers of an entry; None if its owner is gone."""
    section, group, obj = key
    if section == 'Alert':
        group = moves.strings.get(group, group)
    elif section == 'Dial' and obj == OWN:
        group = moves.trees.get(group, group)
    elif section == 'Dial':
        new = moves.object(group, obj)
        return new and (section, *new)
    return None if group is None else (section, group, obj)


def _order(key: Key) -> tuple[int, int]:
    return SECTIONS.index(key[0]), key[1]


def update(data: bytes, moves: Moves, changed: Texts) -> bytes:
    """The file with new numbers and texts. changed: by new number, empty: removed."""
    blocks = _parse(data)
    want: Texts = {}
    for key, text in _texts(blocks).items():
        if new := _moved(moves, key):
            want[new] = text
    want.update(changed)
    want = {k: t for k, t in want.items() if t}
    left, out = dict(want), []
    for b in blocks:
        old, lines = b.key, []
        for line in b.lines:
            if line.key is None:
                lines.append(line)
                continue
            new = _moved(moves, line.key)
            text = left.pop(new, '') if new else ''
            if text or new and new[2] == OWN:
                same = new == line.key and text == line.text
                lines.append(line if same else _Line(b'', line.end, new, text, line.same))
        if old and (not lines or lines[0].key is None):        # the group is gone; notes in between stay
            out[-1].lines += [n for n in lines if n.raw.strip()]
        else:
            out.append(_Block(lines))
    end = next((n.end for b in blocks for n in b.lines if n.end), b'\r\n')
    for key in sorted(left, key=lambda k: (*_order(k), k[2])):
        block = next((b for b in out if b.key and b.key[:2] == key[:2]), None)
        if block is None:
            block = _Block([_Line(b'', end, (*key[:2], OWN), '')])
            at = max((i for i, b in enumerate(out) if b.key and _order(b.key) < _order(key)), default=0)
            out.insert(at + 1, block)
        if key[2] == OWN:
            block.lines[0] = _Line(b'', end, key, left[key])
        else:
            at = max(i for i, n in enumerate(block.lines) if n.key and n.key[2] < key[2])
            block.lines.insert(at + 1, _Line(b'', end, key, left[key], True))
    result = _written(out, end)
    if read(result) != want:
        raise BghError(tr('die geänderte Datei ergäbe andere Texte'))
    return result


def _written(blocks: list[_Block], end: bytes) -> bytes:
    out = []
    for b in blocks:
        last = None
        for line in b.lines:
            raw = line.raw
            if line.key:
                section, group, obj = line.key
                again = line.same and line.text == last
                if not raw or line.same and not again:         # what “^” stood for is somewhere else now
                    text = b'^' if again else rsc.from_edit(line.text)
                    raw = (f'#{section} {group:03} ' if obj == OWN else f'# {obj:03} ').encode() + text
                    raw = raw.rstrip() if obj == OWN else raw
                last = line.text or None
            out += [raw, line.end]
            if not line.end:
                out[-1] = end                                  # was the last line, need not be any more
    ended = not blocks or not blocks[-1].lines or blocks[-1].lines[-1].end
    return b''.join(out if ended else out[:-1])


def new_file(texts: Texts) -> bytes:
    return update(HEAD + b'\r\n\r\n BubbleGEM Help-File by GEM-RSC-Editor\r\n\r\n', Moves(), texts)
