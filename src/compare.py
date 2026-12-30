# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Comparison of two resources: which elements and objects belong together, how they differ, and
taking over the other version.

Numbers alone would not do: one string inserted at the front would make all others look changed.
Elements are matched by name, then by content in their order, then by similarity.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from typing import Callable

import clip
import create
import extobj
import objinfo
import rsc
from document import ICON_WORDS, Document, Element, ImageElement, ImageState, TedState, TextElement, TreeElement, read_state
from i18n import N_, tr
from objtree import LASTOB, ObjState, TreeState, shape

GROUPS = (('menu', 'dialog'), ('alert', 'string'), ('icon',), ('cicon',), ('image',), ('cursor',))
MAX_CELLS = 10000                      # largest table for matching by similarity
ENOUGH = .35                           # similarity from which two things are versions of each other
TED_LOOK = {'valid': N_('Gültigkeit'), 'font': N_('Schrift'), 'fontid': N_('Schriftnummer'), 'fontsize': N_('Schriftgröße'),
            'just': N_('Ausrichtung'), 'color': N_('Farben'), 'thickness': N_('Rahmen')}


@dataclass(frozen=True)
class Change:
    kind: str                          # 'text' | 'place' | 'look' | 'name' | 'note' | 'image'
    what: str
    mine: str
    theirs: str


@dataclass
class ObjectPair:
    mine: int | None
    theirs: int | None
    title: str
    changes: list[Change] = field(default_factory=list)


@dataclass
class Pair:
    """An element of the opened file and its counterpart; one of them may be missing."""
    mine: Element | None
    theirs: Element | None
    changes: list[Change] = field(default_factory=list)
    objects: list[ObjectPair] = field(default_factory=list)            # those that differ
    matched: list[tuple[int | None, int | None]] = field(default_factory=list)
    partners: dict[int, ImageElement] = field(default_factory=dict)    # id of their image -> mine

    @property
    def kind(self) -> str:
        return (self.mine or self.theirs).kind

    @property
    def status(self) -> str:
        return 'new' if self.theirs is None else 'missing' if self.mine is None else 'changed' if self.changes or self.objects else 'same'


@dataclass
class Result:
    pairs: list[Pair]
    renumbered: bool                   # would constants for one file be wrong for the other?


# --------------------------------------------------------------------------- What belongs together

def _by_similarity(n: int, m: int, alike: Callable[[int, int], float]) -> list[tuple[int, int]]:
    """Pairs in ascending order with the greatest total similarity."""
    score = [[0.] * (m + 1) for _ in range(n + 1)]
    values = [[alike(i, j) for j in range(m)] for i in range(n)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            v = values[i][j]
            score[i][j] = max(score[i + 1][j], score[i][j + 1], score[i + 1][j + 1] + v if v >= ENOUGH else 0)
    out, i, j = [], 0, 0
    while i < n and j < m:
        v = values[i][j]
        if v >= ENOUGH and score[i][j] == score[i + 1][j + 1] + v:
            out.append((i, j))
            i, j = i + 1, j + 1
        elif score[i][j] == score[i + 1][j]:
            i += 1
        else:
            j += 1
    return out


def align(a: list, b: list, alike: Callable, names: tuple[list[str], list[str]] | None = None,
          in_step: bool = True) -> list[tuple[int | None, int | None]]:
    """
    Positions in both lists of hashable contents that belong together, None for what has no counterpart.
    alike: similarity (0 to 1) of two positions; in_step: as many on both sides between equal ones are pairs.
    """
    found: dict[int, int] = {}
    if names:
        count = [Counter(n) for n in names]
        at = {n: j for j, n in enumerate(names[1])}
        found = {i: at[n] for i, n in enumerate(names[0]) if n and count[0][n] == count[1][n] == 1}
    taken = set(found.values())
    left, right = [i for i in range(len(a)) if i not in found], [j for j in range(len(b)) if j not in taken]
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, [a[i] for i in left], [b[j] for j in right], False).get_opcodes():
        ii, jj = left[i1:i2], right[j1:j2]
        if tag == 'equal' or tag == 'replace' and len(ii) == len(jj) and in_step:
            found.update(zip(ii, jj))
        elif tag == 'replace':
            if len(ii) * len(jj) <= MAX_CELLS:
                found.update((ii[x], jj[y]) for x, y in _by_similarity(len(ii), len(jj), lambda x, y: alike(ii[x], jj[y])))
            else:
                found.update(zip(ii, jj))
    free: dict = {}                                            # the same content somewhere else: moved
    taken = set(found.values())
    for j in range(len(b)):
        if j not in taken:
            free.setdefault(b[j], []).append(j)
    for i in range(len(a)):
        if i not in found and free.get(a[i]):
            found[i] = free[a[i]].pop(0)
    out: list[tuple[int | None, int | None]] = [(i, found.get(i)) for i in range(len(a))]
    taken, back = set(found.values()), {j: i for i, j in found.items()}
    for j in range(len(b)):
        if j not in taken:                                     # behind its predecessor
            k = next((n for n, p in enumerate(out) if p[1] == j - 1), -1) if j else -1
            out.insert(k + 1, (None, j))
    return out


def _dice(a: Counter, b: Counter) -> float:
    return 2 * sum((a & b).values()) / max(1, sum(a.values()) + sum(b.values()))


class _Contents:
    """Numbers for contents, equal for what looks equal in either file."""

    def __init__(self):
        self.seen: dict[tuple, list[ImageState]] = {}
        self.known: dict[int, tuple] = {}

    def image(self, el: ImageElement) -> tuple:
        if id(el) not in self.known:
            s = image_state(el)
            if s is None:
                return ('unreadable',)
            same = self.seen.setdefault((s.w, s.h, len(s.levels)), [])
            n = next((i for i, other in enumerate(same) if other == s), len(same))
            if n == len(same):
                same.append(s)
            self.known[id(el)] = (s.w, s.h, len(s.levels), n)
        return self.known[id(el)]

    def ref(self, o: ObjState):
        return None if o.ref is None else o.ref.state if isinstance(o.ref, TextElement) else self.image(o.ref)

    def tree(self, s: TreeState | None) -> tuple:
        return () if s is None else tuple((o.type, o.ext_type, o.flags & ~rsc.INDIRECT, o.state, o.x, o.y, o.w, o.h, o.spec, o.text, o.user or (0, 0),
                                           o.children, self.ref(o)) for o in s.objects)

    def element(self, el: Element):
        if isinstance(el, TreeElement):
            return self.tree(el.state)
        return self.image(el) if isinstance(el, ImageElement) else el.state and el.state.text


def image_state(el: ImageElement) -> ImageState | None:
    """As an object shows it, whatever the size makes one believe, and as it can be written."""
    if el.state is None:
        return None
    return create.fitting(el.state if el.kind != 'cursor' or el.nameable else read_state(el.items[0], 'image'))


def text_of(o: ObjState) -> bytes:
    return o.text if o.text is not None else o.ref.state.text + o.ref.state.template if isinstance(o.ref, TextElement) and o.ref.state else b''


def _trees_alike(a: TreeElement, b: TreeElement) -> float:
    if a.kind != b.kind or a.state is None or b.state is None:
        return 0
    x, y = a.state.objects, b.state.objects
    build = lambda os: Counter((o.type, o.x, o.y, o.w, o.h) for o in os)
    texts = lambda os: Counter((o.type, text_of(o)) for o in os)
    return .5 * _dice(build(x), build(y)) + .5 * _dice(texts(x), texts(y)) + (.01 if a.index == b.index else 0)


def _images_alike(a: ImageElement, b: ImageElement) -> float:
    s, t = image_state(a), image_state(b)
    if s is None or t is None or (s.w, s.h) != (t.w, t.h):
        return 0
    p, q = s.levels[s.best_level(1)].data, t.levels[t.best_level(1)].data
    return .3 + .7 * sum(x == y for x, y in zip(p, q)) / max(1, len(p), len(q))


def _texts_alike(a: TextElement, b: TextElement) -> float:
    if a.state is None or b.state is None or a.kind != b.kind:
        return 0
    x, y = Counter(a.state.text), Counter(b.state.text)
    return _dice(x, y) ** 2


# --------------------------------------------------------------------------- Differences

def _show(raw: bytes) -> str:
    return f'„{rsc.to_edit(raw)}“'


def object_changes(a: ObjState, b: ObjState, same_image: bool, moved: bool = False) -> list[Change]:
    """moved: the trees have different objects, so another one may be the last."""
    out = []
    beside = rsc.INDIRECT | (LASTOB if moved else 0)

    def note(kind: str, what: str, mine, theirs, show=str):
        if mine != theirs:
            out.append(Change(kind, what, show(mine), show(theirs)))

    note('look', tr('Typ'), (a.type, a.ext_type), (b.type, b.ext_type), lambda v: objinfo.type_name(replace(a, type=v[0], ext_type=v[1])))
    if a.text is not None or b.text is not None:
        note('text', tr('Text'), a.text or b'', b.text or b'', _show)
    at = lambda v: ', '.join(map(objinfo.coord, v))
    note('place', tr('Lage'), (a.x, a.y), (b.x, b.y), at)
    note('place', tr('Größe'), (a.w, a.h), (b.w, b.h), at)
    note('look', tr('Flags'), a.flags & ~beside, b.flags & ~beside, lambda v: objinfo.flag_names(v) or '–')
    keyed = a.state & b.state & extobj.WHITEBAK                # MagiC: the high byte holds the underlined character
    note('look', tr('Status'), *((s.state & 0xFF if keyed else s.state) for s in (a, b)), lambda v: objinfo.state_names(v) or '–')
    if keyed:
        note('text', tr('Taste oder Art'), a.state >> 8, b.state >> 8, lambda v: f'0x{v:02X}')
    if a.spec is not None and b.spec is not None:
        note('look', tr('Zeichen'), a.spec >> 24 & 0xFF, b.spec >> 24 & 0xFF, lambda v: _show(bytes((v,))) if v else '–')
        note('look', tr('Rahmen'), a.spec >> 16 & 0xFF, b.spec >> 16 & 0xFF, lambda v: str(v - 256 if v > 127 else v))
        note('look', tr('Farben'), a.spec & 0xFFFF, b.spec & 0xFFFF, lambda v: f'0x{v:04X}')
    for i, field in enumerate(objinfo.USERBLK):
        note('look', field, *((o.user or (0, 0))[i] for o in (a, b)), objinfo.number)
    s, t = (o.ref.state if isinstance(o.ref, TextElement) else None for o in (a, b))
    if isinstance(s, TedState) and isinstance(t, TedState):
        note('text', tr('Text'), s.text, t.text, _show)
        note('text', tr('Schablone'), s.template, t.template, _show)
        for k, what in TED_LOOK.items():
            v, w = getattr(s, k), getattr(t, k)
            note('look', tr(what), v, w, _show if k == 'valid' else (lambda v: f'0x{v:04X}') if k == 'color' else str)
        note('text', 'te_txtlen', s.txtlen, t.txtlen)
    elif not same_image and (a.ref is not None or b.ref is not None):
        out.append(Change('image', tr('Bild'), *(o.ref.title if o.ref is not None else '–' for o in (a, b))))
    return out


def image_changes(s: ImageState, t: ImageState) -> list[Change]:
    out = []
    if (s.w, s.h) != (t.w, t.h):
        out.append(Change('image', tr('Größe'), f'{s.w} × {s.h}', f'{t.w} × {t.h}'))
    levels = [{(lv.planes, lv.mono): lv for lv in x.levels} for x in (s, t)]
    title = lambda k: tr('einfarbig') if k[1] or k[0] == 1 else tr('{n} Farben', n=1 << k[0])
    for k in sorted({*levels[0], *levels[1]}):
        a, b = levels[0].get(k), levels[1].get(k)
        if a is None or b is None:
            out.append(Change('image', title(k), *(tr('vorhanden') if v else tr('fehlt') for v in (a, b))))
        elif (s.w, s.h) == (t.w, t.h) and a != b:
            for what, x, y in ((tr('Bild'), a.data, b.data), (tr('Maske'), a.mask, b.mask),
                               (tr('ausgewählt'), (a.sel_data, a.sel_mask), (b.sel_data, b.sel_mask))):
                if x != y:
                    n = sum(p != q for p, q in zip(x, y)) if isinstance(x, bytes) and isinstance(y, bytes) else 0
                    out.append(Change('image', f'{title(k)}, {what}', '', tr('{n} Pixel verschieden', n=n) if n else tr('verschieden')))
            if not out:
                out.append(Change('image', title(k), '', tr('verschieden')))
    for k in sorted({*s.props, *t.props}):
        x, y = s.props.get(k), t.props.get(k)
        if x != y:
            kind = 'text' if k == 'text' else 'place' if k in ICON_WORDS else 'look'
            show = lambda v: _show(v) if isinstance(v, bytes) else str(v)
            out.append(Change(kind, tr('Text') if k == 'text' else k, show(x), show(y)))
    return out


def match_objects(a: TreeState, b: TreeState, contents: _Contents) -> list[tuple[int | None, int | None]]:
    """Numbers of the objects that belong together."""
    if shape(a) == shape(b) and all(x.type == y.type for x, y in zip(a.objects, b.objects)):
        return [(o.obj, p.obj) for o, p in zip(a.objects, b.objects)]
    x, y = ([s.get(n) for n in s.subtree(0)] for s in (a, b))
    key = lambda o: (o.type, text_of(o), o.w, o.h, None if isinstance(o.ref, TextElement) else contents.ref(o))
    kx, ky = list(map(key, x)), list(map(key, y))

    def alike(i: int, j: int) -> float:
        o, p = x[i], y[j]
        return 0 if o.type != p.type or (i == 0) != (j == 0) else .4 + .3 * (kx[i][1] == ky[j][1]) + .15 * ((o.x, o.y) == (p.x, p.y)) + .15 * ((o.w, o.h) == (p.w, p.h))
    names = [o.name for o in x], [o.name for o in y]
    return [(None if i is None else x[i].obj, None if j is None else y[j].obj) for i, j in align(kx, ky, alike, names, in_step=False)]


def _title(o: ObjState) -> str:
    text = rsc.to_edit(text_of(o)).strip()
    return o.name or objinfo.type_name(o) + (f' „{text[:30]}{"…" if len(text) > 30 else ""}“' if text else '')


def _noted(mine: Document, theirs: Document) -> bool:
    """If only one file has comments at all, every one of them would be a difference."""
    return bool(mine.numbered_notes()[0]) and bool(theirs.numbered_notes()[0])


def _helped(mine: Document, theirs: Document) -> bool:
    """The same for help texts."""
    return bool(mine.numbered_help()[0]) and bool(theirs.numbered_help()[0])


def compare(mine: Document, theirs: Document, ignore: frozenset[str] = frozenset()) -> Result:
    """ignore: kinds of changes that do not count."""
    contents, pairs, renumbered = _Contents(), [], False
    partners: dict[int, ImageElement] = {}                     # objects showing two versions of an image do not differ, the image does
    named = bool(mine.numbered_names()[0]) and bool(theirs.numbered_names()[0])        # otherwise every name would be a difference
    noted, line = _noted(mine, theirs), lambda text: text.replace('\n', ' / ') or '–'
    helped = _helped(mine, theirs)

    def help_changes(a: tuple[str, ...], b: tuple[str, ...]) -> list[Change]:
        """What is shown counts, not whether it is a common text."""
        seen = [(mine.help_text(s), theirs.help_text(t)) for s, t in zip(a, b)] if helped else []
        return [Change('note', tr('Hilfetext'), s or '–', t or '–') for s, t in seen if s != t]

    wanted = lambda changes: [c for c in changes if c.kind not in ignore]
    for kinds in sorted(GROUPS, key=lambda g: 'menu' in g):    # trees last, they need the images
        a, b = ([e for e in d.elements if e.kind in kinds and not e.gone] for d in (mine, theirs))
        for els in (a, b):
            els.sort(key=lambda e: e.index)
        alike = _trees_alike if 'menu' in kinds else _texts_alike if 'string' in kinds else _images_alike
        names = [e.name for e in a], [e.name for e in b]
        for i, j in align([contents.element(e) for e in a], [contents.element(e) for e in b],
                          lambda i, j: alike(a[i], b[j]), names, in_step=alike is not _trees_alike):
            p = Pair(None if i is None else a[i], None if j is None else b[j], partners=partners)
            pairs.append(p)
            x, y = p.mine, p.theirs
            if (x or y).kind in ('menu', 'dialog', 'string', 'alert') or (x or y).nameable:
                renumbered |= i != j
            if x is None or y is None:
                continue
            if isinstance(x, ImageElement):
                partners[id(y)] = x
            if named and x.nameable and y.nameable and x.name != y.name:
                p.changes += wanted([Change('name', tr('Name'), x.name or '–', y.name or '–')])
            if noted and x.nameable and y.nameable and x.note != y.note:
                p.changes += wanted([Change('note', tr('Kommentar'), line(x.note), line(y.note))])
            p.changes += wanted(help_changes(x.help, y.help))
            if x.state is None or y.state is None:
                if x.error != y.error:
                    p.changes.append(Change('image', tr('Fehler'), x.error or '–', y.error or '–'))
            elif isinstance(x, TreeElement):
                p.matched = match_objects(x.state, y.state, contents)
                moved = shape(x.state) != shape(y.state)
                for n, m in p.matched:
                    o, q = x.state.get(n), y.state.get(m)
                    renumbered |= n != m
                    if o is None or q is None:
                        p.objects.append(ObjectPair(n, m, _title(o or q)))
                        continue
                    changes = object_changes(o, q, isinstance(o.ref, ImageElement) and isinstance(q.ref, ImageElement)
                                             and (contents.ref(o) == contents.ref(q) or partners.get(id(q.ref)) is o.ref), moved)
                    if named and o.name != q.name:
                        changes.append(Change('name', tr('Name'), o.name or '–', q.name or '–'))
                    if noted and o.note != q.note:
                        changes.append(Change('note', tr('Kommentar'), line(o.note), line(q.note)))
                    changes += help_changes((o.help,), (q.help,))
                    if changes := wanted(changes):
                        p.objects.append(ObjectPair(n, m, _title(o), changes))
            elif isinstance(x, ImageElement):
                p.changes += wanted(image_changes(image_state(x), image_state(y)))
            elif x.state != y.state:
                p.changes += wanted([Change('text', tr('Text'), _show(x.state.text), _show(y.state.text))])
    pairs.sort(key=lambda p: next(i for i, g in enumerate(GROUPS) if p.kind in g))
    return Result(pairs, renumbered)


# --------------------------------------------------------------------------- Taking over

def why_not(pair: Pair) -> str:
    """Why the other version cannot be taken over; empty if it can."""
    x, y = pair.mine, pair.theirs
    if y is None:
        return tr('In der anderen Datei gibt es dafür nichts.')
    if clip.why_not(y):
        return clip.why_not(y)
    if x is not None:
        if x.state is None:
            return tr('Das Element ist nicht lesbar.')
        if x.kind != y.kind:
            return tr('Die beiden Elemente sind von verschiedener Art.')
        if isinstance(x, TreeElement) and not x.regular and shape(x.state) != shape(y.state):
            return tr('Die Objekte dieses Baums liegen nicht zusammenhängend in der Datei.')
    return ''


def take(doc: Document, theirs: Document, pair: Pair, ignore: frozenset[str] = frozenset()) -> Element:
    """
    The other version of an element, or a new element at the end. What is ignored stays as it is,
    so a dialog can get a new layout and keep its translated texts.
    """
    x, y = pair.mine, pair.theirs
    if x is None:
        name = y.name or getattr(y, 'object_name', '') or getattr(y, 'hint', '')
        objects = [o.name for o in y.state.objects] if isinstance(y, TreeElement) else []
        return clip.paste(doc, clip.Clip([clip.Entry(y, y.kind, name, objects)], common=theirs.common_help), lambda o: _own_ref(None, o, ignore, pair.partners))[0]
    name = y.name if 'name' not in ignore else ''
    taken = {n for n, _ in doc.numbered_names()[0].values()} - ({x.name} if x.name else set())
    fits = lambda n: bool(n) and len(n) <= doc.name_limit
    name = name if fits(name) and name not in taken else x.name
    noted = _noted(doc, theirs)
    note = lambda ours, other: ours if 'note' in ignore else other if noted else ours or other
    helped = _helped(doc, theirs)
    help = lambda ours, other: ours if 'note' in ignore or doc.help_text(ours) == theirs.help_text(other) else (
        (other := clip.own_help(doc, other, theirs.common_help)) if helped else ours or other)
    if isinstance(y, TreeElement):
        state = _merged(doc, pair, ignore, taken, fits, note, help)
    elif isinstance(y, ImageElement):
        s, state = x.state, create.fitting(y.state)
        keep = {k: s.props[k] for k in state.props if k in s.props and (
            k == 'text' and 'text' in ignore or k in ICON_WORDS and 'place' in ignore)}
        state = state.with_props(**keep) if keep else state
    else:
        state = x.state if 'text' in ignore else y.state
    doc.edit(x, state, name=name, note=note(x.note, y.note), help=tuple(map(help, x.help, y.help)))
    return x


def _merged(doc: Document, pair: Pair, ignore: frozenset[str], taken: set[str], fits, note, help) -> TreeState:
    """Their tree with TEDINFOs and images of this file; objects that were there remain the same ones."""
    old, partner = pair.mine.state, {m: n for n, m in pair.matched if m is not None}
    adopted = clip.adopted(doc, pair.theirs.state, lambda o: _own_ref(old.get(partner.get(o.obj)), o, ignore, pair.partners))
    taken = taken - {o.name for o in old.objects}
    out = []
    for new, their in zip(adopted.objects, pair.theirs.state.objects):
        mine = old.get(partner.get(their.obj))
        name = their.name if 'name' not in ignore and fits(their.name) and their.name not in taken else mine.name if mine else ''
        name = name if name not in taken else ''
        taken = taken | {name} if name else taken
        changes: dict = {'name': name}
        if mine is not None:
            changes['note'] = note(mine.note, their.note)
            changes['help'] = help(mine.help, their.help)
            stored = lambda o: (o.type, o.text is None, o.spec is None, type(o.ref), getattr(o.ref, 'kind', ''))
            if stored(mine) == stored(new):                    # the same object for the writer and for name files
                changes.update(src=mine.src, raw=mine.raw, flags=new.flags & ~rsc.INDIRECT | mine.flags & rsc.INDIRECT)
            if 'place' in ignore:
                changes.update(x=mine.x, y=mine.y, w=mine.w, h=mine.h)
            if 'text' in ignore and mine.text is not None and new.text is not None:
                changes['text'] = mine.text
                if mine.state & new.state & extobj.WHITEBAK:
                    changes['state'] = new.state & 0xFF | mine.state & 0xFF00
            if 'look' in ignore and mine.type == new.type:
                changes.update(ext_type=mine.ext_type, flags=changes['flags'] & rsc.INDIRECT | mine.flags & ~rsc.INDIRECT if 'flags' in changes else mine.flags & ~rsc.INDIRECT,
                               state=mine.state, spec=mine.spec, user=mine.user)
        out.append(replace(new, **changes))
    return TreeState(tuple(out))


def _own_ref(mine: ObjState | None, their: ObjState, ignore: frozenset[str], partners: dict[int, ImageElement]):
    """The TEDINFO or image to go on using; a TedState: a new TEDINFO; None: bring along theirs."""
    image = partners.get(id(their.ref))
    if image is not None and not image.gone:
        return image                                           # its version here is a matter of its own
    if mine is None:
        return None
    s, t = (o.ref.state if isinstance(o.ref, TextElement) else None for o in (mine, their))
    if s is not None and t is not None:
        merged = replace(s, **{k: getattr(t, k) for k in TED_LOOK}) if 'text' in ignore else t
        merged = replace(merged, **{k: getattr(s, k) for k in TED_LOOK}) if 'look' in ignore else merged
        return mine.ref if merged == s else merged
    return None
