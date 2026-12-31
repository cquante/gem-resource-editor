# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Immutable state of an object tree and the operations on its structure.

The number of an object is its position in the file. Programs address objects by number, so
in dialogs new objects are appended and moving within the tree renumbers nothing; only
deleting, flatten(), in_order() and, if wanted, sort() do. Menus are always numbered in tree order, because the AES derives
the menu box from the number of the title (menu_sub in gemmnlib.c).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import rsc
from extobj import shortcut
from objdraw import DISABLED, G_BOX, G_IBOX, G_STRING, G_TITLE, HIDETREE, LASTOB


class Source:
    """Where an object is found in the file: its number there, None if it is new."""

    def __init__(self, obj: int | None = None):
        self.obj = obj


@dataclass(frozen=True)
class ObjState:
    """One object of a tree; x … h and flags as stored in the file."""
    obj: int
    type: int
    ext_type: int
    flags: int
    state: int
    x: int
    y: int
    w: int
    h: int
    spec: int | None = None            # G_BOX, G_IBOX, G_BOXCHAR: character, border, color word
    text: bytes | None = None          # G_STRING, G_BUTTON, G_TITLE
    children: tuple[int, ...] = ()
    ref: object = None                 # element shown: TEDINFO or image
    name: str = ''                     # from the name file
    note: str = ''                     # comment, from the RSO file
    help: str = ''                     # text for BubbleGEM, from the BGH file
    user: tuple[int, int] | None = None                    # G_USERDEF: ub_code and ub_parm
    raw: int = field(default=0, compare=False)      # ob_spec as stored, for types without the fields above
    broken: tuple = field(default=(None, None), compare=False)          # read error, unreadable image
    src: Source = field(default_factory=Source, compare=False)


OBJ_FIELDS = ('type', 'ext_type', 'flags', 'state', 'x', 'y', 'w', 'h')


@dataclass(frozen=True)
class TreeState:
    objects: tuple[ObjState, ...]

    def get(self, obj: int | None) -> ObjState | None:
        if obj is not None and obj < len(self.objects) and self.objects[obj].obj == obj:
            return self.objects[obj]
        return next((o for o in self.objects if o.obj == obj), None)

    def with_obj(self, obj: int, **changes) -> TreeState:
        return TreeState(tuple(replace(o, **changes) if o.obj == obj else o for o in self.objects))

    def parent(self, obj: int) -> int | None:
        return next((o.obj for o in self.objects if obj in o.children), None)

    def subtree(self, obj: int) -> list[int]:
        """Numbers of the object and everything below it, in drawing order."""
        out, todo = [], [obj]
        while todo:
            n = todo.pop()
            out.append(n)
            todo += reversed(self.get(n).children)
        return out

    def find(self, src: Source) -> int | None:
        return next((o.obj for o in self.objects if o.src is src), None)


def shape(state: TreeState) -> tuple:
    return tuple(o.children for o in state.objects)


def _numbered(objects: dict[int, ObjState], order: list[int]) -> TreeState:
    """Give the objects the numbers of their position in `order`; everything else is dropped."""
    new = {old: i for i, old in enumerate(order)}
    out = []
    for old in order:
        o = objects[old]
        flags = o.flags | LASTOB if old == order[-1] else o.flags & ~LASTOB
        out.append(replace(o, obj=new[old], flags=flags, children=tuple(new[c] for c in o.children if c in new)))
    return TreeState(tuple(out))


def without_gaps(state: TreeState) -> TreeState:
    """Consecutive numbers in the same order; in some files unused objects lie between those of a tree."""
    numbers = [o.obj for o in state.objects]
    return state if numbers == list(range(len(numbers))) else _numbered({o.obj: o for o in state.objects}, numbers)


def in_order(state: TreeState) -> TreeState:
    return _numbered({o.obj: o for o in state.objects}, state.subtree(0))


def insert(state: TreeState, parent: int, new: list[ObjState], pos: int | None = None) -> TreeState:
    """Append a subtree (numbers from 0, root first) and link it below `parent`."""
    n = len(state.objects)
    objects = {o.obj: o for o in state.objects}
    for o in new:
        objects[n + o.obj] = replace(o, obj=n + o.obj, children=tuple(n + c for c in o.children))
    siblings = list(objects[parent].children)
    siblings.insert(len(siblings) if pos is None else pos, n)
    objects[parent] = replace(objects[parent], children=tuple(siblings))
    return _numbered(objects, sorted(objects))


def delete(state: TreeState, obj: int) -> TreeState:
    gone = set(state.subtree(obj))
    objects = {o.obj: o for o in state.objects}
    return _numbered(objects, [n for n in sorted(objects) if n not in gone])


def _sum(a: int, b: int, cell: int) -> int:
    """
    Add two stored coordinates. Characters and pixels are added separately, so the place is the same
    in every resolution; only if the pixels do not fit into their byte, some become characters of `cell` pixels.
    """
    count = (a & 0xFF) + (b & 0xFF)
    off = sum(v - 256 if v > 128 else v for v in (a >> 8 & 0xFF, b >> 8 & 0xFF))
    if not -127 <= off <= 128:
        carry = max(-count, int(off / cell))
        count, off = count + carry, off - carry * cell
    if count > 255:
        count, off = 255, off + (count - 255) * cell
    return (max(-127, min(128, off)) & 0xFF) << 8 | count


def flatten(state: TreeState, obj: int, cell: tuple[int, int] = (8, 16)) -> TreeState:
    """
    Remove an object but not its children: they take its place among its siblings and stay where
    they are on the screen. If it was hidden (HIDETREE), so are they.
    """
    box, parent = state.get(obj), state.parent(obj)
    if parent is None or not box.children:
        return state
    objects = {o.obj: o for o in state.objects}
    for n in box.children:
        o = objects[n]
        objects[n] = replace(o, x=_sum(o.x, box.x, cell[0]), y=_sum(o.y, box.y, cell[1]), flags=o.flags | box.flags & HIDETREE)
    siblings = objects[parent].children
    pos = siblings.index(obj)
    objects[parent] = replace(objects[parent], children=siblings[:pos] + box.children + siblings[pos + 1:])
    return _numbered(objects, [n for n in sorted(objects) if n != obj])


def move(state: TreeState, obj: int, parent: int, pos: int) -> TreeState:
    """Below `parent` at position `pos`, counted without the object itself; numbers stay."""
    if obj == 0 or parent in state.subtree(obj):
        return state
    old = state.parent(obj)
    out = state.with_obj(old, children=tuple(c for c in state.get(old).children if c != obj))
    siblings = list(out.get(parent).children)
    siblings.insert(pos, obj)
    return out.with_obj(parent, children=tuple(siblings))


Rect = tuple[int, int, int, int]


def _by_place(objs: list[int], rects: dict[int, Rect], columns: bool, left: bool, up: bool) -> list[int]:
    """In rows from the top left, or whatever is wanted instead. What starts in the upper half of a row belongs to it."""
    along, across = (1, 0) if columns else (0, 1)
    rows: list[list[int]] = []
    start = size = 0
    for n in sorted(objs, key=lambda n: rects[n][across]):
        at, extent = rects[n][across], rects[n][across + 2]
        if rows and at < start + min(size, extent) / 2:
            rows[-1].append(n)
            size = min(size, extent)
        else:
            rows.append([n])
            start, size = at, extent
    back_along, back_across = (up, left) if columns else (left, up)
    for row in rows:
        row.sort(key=lambda n: (rects[n][along] * (-1 if back_along else 1), rects[n][across]))
    return [n for row in (reversed(rows) if back_across else rows) for n in row]


def _on_top(objs: list[int], wanted: list[int], covers) -> list[int]:
    """As wanted, but what overlaps keeps its order, otherwise it would look and react differently."""
    below = {n: [m for m in objs[:i] if covers(m, n)] for i, n in enumerate(objs)}
    left, out = list(wanted), []
    while left:
        n = next(n for n in left if not any(m in left for m in below[n]))
        left.remove(n)
        out.append(n)
    return out


def sort(state: TreeState, objs: list[int], rects: dict[int, Rect], covers, columns: bool = False, left: bool = False,
         up: bool = False, numbers: bool = True) -> TreeState:
    """
    Order by position: several objects among themselves, with a single one everything in it, or in its box if there is
    nothing in it. rects: places of the objects in their boxes; covers: do two objects overlap? columns: down first,
    then across; left, up: these directions instead of right and down. numbers: give the numbers of the objects
    concerned out again in the new order, because form_do() goes through input fields by number.
    """
    if len(objs) == 1:
        top = objs[0] if state.get(objs[0]).children or not objs[0] else state.parent(objs[0])
        groups = [list(state.get(n).children) for n in state.subtree(top)]
    else:
        groups = [[c for c in o.children if c in objs] for o in state.objects]
    pool: set[int] = set()
    for group in groups:
        if len(group) < 2 and len(objs) != 1:
            continue
        pool.update(n for c in group for n in state.subtree(c))
        new = iter(_on_top(group, _by_place(group, rects, columns, left, up), covers))
        if group:
            parent = state.parent(group[0])
            state = state.with_obj(parent, children=tuple(next(new) if c in group else c for c in state.get(parent).children))
    return _renumbered(state, pool) if numbers else state


def _renumbered(state: TreeState, pool: set[int]) -> TreeState:
    """Give the numbers of these objects out again in the order of the tree."""
    new = iter([n for n in state.subtree(0) if n in pool])
    return _numbered({o.obj: o for o in state.objects}, [next(new) if o.obj in pool else o.obj for o in state.objects])


def arrange(state: TreeState, wanted: list[int], covers, numbers: bool = True) -> TreeState:
    """Like sort(), but in an order given: objects of one box, which take the places they have had among all in it."""
    parent = state.parent(wanted[0])
    old = [c for c in state.get(parent).children if c in wanted]
    new = iter(_on_top(old, wanted, covers))
    state = state.with_obj(parent, children=tuple(next(new) if c in wanted else c for c in state.get(parent).children))
    return _renumbered(state, {n for c in wanted for n in state.subtree(c)}) if numbers else state


def own_user(o: ObjState) -> tuple[int, int] | None:
    """The USERBLK of a copy: always one, because a number in its place would mean something else in another file."""
    return o.user or (0, 0) if o.type == rsc.G_USERDEF else None


def extract(state: TreeState, obj: int, names: bool = False) -> list[ObjState]:
    """Copy of a subtree as new objects, usually without names, to be inserted elsewhere."""
    order = state.subtree(obj)
    new = {old: i for i, old in enumerate(order)}
    return [replace(state.get(n), obj=new[n], children=tuple(new[c] for c in state.get(n).children),
                    name=state.get(n).name if names else '', note=state.get(n).note if names else '',
                    help=state.get(n).help if names else '', flags=state.get(n).flags & ~(rsc.INDIRECT | LASTOB),
                    user=own_user(state.get(n)), src=Source()) for n in order]


# --------------------------------------------------------------------------- Menus

def chars(v: int, delta: int) -> int:
    """Change the character part of a stored coordinate."""
    return v & 0xFF00 | max(0, min(255, (v & 0xFF) + delta))


class Menu:
    """The parts of a menu bar: titles and their boxes, matched by order as in menu_sub()."""

    def __init__(self, state: TreeState):
        self.state = state
        root = state.get(0)
        self.active = state.get(state.get(root.children[0]).children[0])
        self.holder = state.get(root.children[-1])
        self.titles = [c for c in self.active.children if state.get(c).type == G_TITLE]
        self.boxes = list(self.holder.children)

    def role(self, obj: int | None) -> tuple[str, int]:
        """('title' | 'box' | 'item' | '', number of the menu)"""
        if obj in self.titles:
            return 'title', self.titles.index(obj)
        for i, b in enumerate(self.boxes):
            if obj == b:
                return 'box', i
            if obj in self.state.get(b).children:
                return 'item', i
        return '', -1

    def whole(self, objs: list[int]) -> list[int]:
        """Numbers of the menus if the objects are titles or boxes only, without the first menu; otherwise empty."""
        roles = [self.role(n) for n in objs]
        ok = all(kind in ('title', 'box') and 0 < i < min(len(self.titles), len(self.boxes)) for kind, i in roles)
        return sorted({i for _, i in roles}) if ok else []

    # The first menu belongs to the AES: menu_fixup() expects “About”, a separator and the
    # slots for the accessories there, addressed by number.

    def can_insert(self, obj: int | None) -> bool:
        kind, i = self.role(obj)
        return bool(kind) and 0 < i < len(self.boxes)

    def can_delete(self, obj: int | None) -> bool:
        kind, i = self.role(obj)
        return self.can_insert(obj) and (kind == 'title' or kind == 'item' and
                                         len(self.state.get(self.boxes[i]).children) > 1)

    def add_item(self, obj: int, text: bytes | None) -> tuple[TreeState, Source]:
        """New entry behind `obj` or at the end of its menu; text None: a separator."""
        kind, i = self.role(obj)
        state, box = self.state, self.state.get(self.boxes[i])
        items = [state.get(c) for c in box.children]
        after = state.get(obj) if kind == 'item' else max(items, key=lambda o: o.y & 0xFF, default=None)
        y = (after.y & 0xFF) + 1 if after else 0
        for o in items:
            if o.y & 0xFF >= y:
                state = state.with_obj(o.obj, y=chars(o.y, 1))
        width = max(box.w & 0xFF, len(text or b'') + 1)
        state = state.with_obj(box.obj, h=chars(box.h, 1), w=box.w & 0xFF00 | width)
        for o in items:
            if o.w == box.w:
                state = state.with_obj(o.obj, w=o.w & 0xFF00 | width)
        new = ObjState(0, G_STRING, 0, 0, DISABLED if text is None else 0, 0, y, width, 1,
                       text=b'-' * width if text is None else text)
        pos = box.children.index(after.obj) + 1 if after else 0
        return in_order(insert(state, box.obj, [new], pos)), new.src

    def add_title(self, obj: int, title: bytes, item: bytes) -> tuple[TreeState, Source]:
        """New menu behind the one `obj` belongs to."""
        last, box = (self.state.get(n[self._behind(obj)]) for n in (self.titles, self.boxes))
        new = replace(last, w=len(title), text=title, name='', note='', help='', src=Source(), flags=last.flags & ~rsc.INDIRECT)
        w = max(12, len(item) + 1)
        new_box = replace(box, obj=0, w=w, h=1, name='', note='', help='', src=Source(), flags=box.flags & ~(rsc.INDIRECT | LASTOB), children=(1,))
        return self.add_menu(obj, new, [new_box, ObjState(1, G_STRING, 0, 0, 0, 0, 0, w, 1, text=item)])

    def _behind(self, obj: int | None) -> int:
        """Number of the menu `obj` belongs to, otherwise of the last one."""
        i, last = self.role(obj)[1], min(len(self.titles), len(self.boxes)) - 1
        return last if i < 0 else min(i, last)

    def add_menu(self, obj: int | None, title: ObjState, box: list[ObjState]) -> tuple[TreeState, Source]:
        """Insert a title and its box (with everything inside, numbers from 0) behind the menu `obj` belongs to."""
        i, state = self._behind(obj), self.state
        last, old = state.get(self.titles[i]), state.get(self.boxes[i])
        new = replace(title, obj=0, x=chars(last.x, last.w & 0xFF), y=last.y, h=last.h, flags=title.flags & ~LASTOB, children=())
        x = chars(old.x, last.w & 0xFF)
        room = (self.holder.w & 0xFF) - (box[0].w & 0xFF)
        if x & 0xFF > room:                                    # a wide box must not leave the screen
            x = chars(x, max(0, room) - (x & 0xFF))
        state = self._shift(state, i + 1, title.w & 0xFF)
        state = insert(state, self.active.obj, [new], self.active.children.index(last.obj) + 1)
        state = insert(state, self.holder.obj, [replace(box[0], x=x, y=old.y), *box[1:]], i + 1)
        return in_order(state), new.src

    def _shift(self, state: TreeState, first: int, w: int) -> TreeState:
        """Move the menus from `first` on by w characters."""
        for n in self.titles[first:] + self.boxes[first:]:
            state = state.with_obj(n, x=chars(state.get(n).x, w))
        return state.with_obj(self.active.obj, w=chars(self.active.w, w))

    def delete(self, obj: int) -> TreeState:
        kind, i = self.role(obj)
        state, o = self.state, self.state.get(obj)
        if kind == 'title':
            state = self._shift(state, i + 1, -(o.w & 0xFF))
            for src in (o.src, state.get(self.boxes[i]).src):
                state = delete(state, state.find(src))
        else:
            box = state.get(self.boxes[i])
            for c in box.children:
                if state.get(c).y & 0xFF > o.y & 0xFF:
                    state = state.with_obj(c, y=chars(state.get(c).y, -1))
            state = delete(state.with_obj(box.obj, h=chars(box.h, -1)), obj)
        return in_order(state)

    def neighbor(self, obj: int | None, step: int) -> int | None:
        """What moving by `step` (-1, 1) would change places with."""
        kind, i = self.role(obj)
        if i < 1:
            return None
        if kind == 'title':
            row = self.titles[1:len(self.boxes)]
        elif kind == 'item':
            row = sorted(self.state.get(self.boxes[i]).children, key=lambda c: self.state.get(c).y & 0xFF)
        else:
            return None
        k = row.index(obj) + step if obj in row else -1
        return row[k] if 0 <= k < len(row) else None

    def swap(self, obj: int, step: int) -> TreeState:
        other = self.neighbor(obj, step)
        state = self.state

        def exchange(state: TreeState, parent: int, a: int, b: int) -> TreeState:
            names = {a: b, b: a}
            return state.with_obj(parent, children=tuple(names.get(c, c) for c in state.get(parent).children))

        if self.role(obj)[0] == 'item':
            a, b = state.get(obj), state.get(other)
            state = state.with_obj(obj, y=b.y).with_obj(other, y=a.y)
            return in_order(exchange(state, self.boxes[self.role(obj)[1]], obj, other))
        left, right = (other, obj) if step < 0 else (obj, other)
        a, b = state.get(left), state.get(right)
        ba, bb = (self.boxes[self.titles.index(n)] for n in (left, right))
        gap = (b.x & 0xFF) - (a.x & 0xFF)
        for n in (right, bb):
            state = state.with_obj(n, x=chars(state.get(n).x, -gap))
        for n in (left, ba):
            state = state.with_obj(n, x=chars(state.get(n).x, gap - (a.w & 0xFF) + (b.w & 0xFF)))
        return in_order(exchange(exchange(state, self.active.obj, left, right), self.holder.obj, ba, bb))


def span(menu: Menu) -> int:
    """Characters the menu bar reaches to."""
    last = menu.state.get(menu.titles[-1])
    return sum(v & 0xFF for v in (menu.active.x, last.x, last.w))


def fit_menu(old: TreeState, new: TreeState) -> TreeState:
    """After texts have changed: titles as wide as before beside their text, boxes wide enough for their entries,
    keys in line at the right edge again."""
    before, state = Menu(old), new
    length = lambda s, n: len(s.get(n).text or b'')
    for i, n in enumerate(before.titles):
        delta = length(new, n) - length(old, n)
        if delta:
            state = state.with_obj(n, w=chars(state.get(n).w, delta))
            state = Menu(state)._shift(state, i + 1, delta)
    for i, b in enumerate(before.boxes):
        box, items = state.get(b), before.state.get(b).children
        if all(length(old, c) == length(new, c) for c in items):
            continue
        longest = lambda s: max((length(s, c) for c in items if (s.get(c).text or b'').strip(b'-')), default=0)
        margin = min(1, max(0, (box.w & 0xFF) - longest(old)))
        was = {c: k for c in items if (k := shortcut(old.get(c).text))}
        edge = max((sum(map(len, k)) for k in was.values()), default=0)
        lined = {c: k for c in was if sum(map(len, was[c])) == edge and (k := shortcut(state.get(c).text))}
        for c, (label, _, keys) in lined.items():              # without the gap, which follows from the width
            state = state.with_obj(c, text=label + b' ' * min(2, len(was[c][1])) + keys)
        width = max(box.w & 0xFF, longest(state) + margin,
                    *(length(state, c) + (box.w & 0xFF) - edge for c in lined))
        for c, (label, _, keys) in lined.items():
            gap = width - (box.w & 0xFF) + edge - len(label) - len(keys)
            state = state.with_obj(c, text=label + b' ' * max(1, gap) + keys)
        state = _widened(state, b, width)
    return _on_screen(old, state)


def _widened(state: TreeState, obj: int, width: int) -> TreeState:
    """A box of the menu with the entries and separators that fill it."""
    box = state.get(obj)
    for c in box.children:
        o = state.get(c)
        if o.w & 0xFF == box.w & 0xFF:
            line = o.text and not o.text.strip(b'-')
            state = state.with_obj(c, w=o.w & 0xFF00 | width, **({'text': b'-' * width} if line and len(o.text) >= box.w & 0xFF else {}))
    return state.with_obj(obj, w=box.w & 0xFF00 | width)


def _on_screen(old: TreeState, state: TreeState) -> TreeState:
    """Boxes that fitted on the screen still have to."""
    before = Menu(old)
    for b in before.boxes:
        was, now, room = old.get(b), state.get(b), before.holder.w & 0xFF
        if (was.x & 0xFF) + (was.w & 0xFF) <= room < (now.x & 0xFF) + (now.w & 0xFF):
            state = state.with_obj(b, x=chars(now.x, max(0, room - (now.w & 0xFF)) - (now.x & 0xFF)))
    return state


def align_keys(old: TreeState) -> tuple[TreeState, int]:
    """
    All keys of a menu bar in line, one character away from the right edge of their box; boxes grow where
    they are too narrow. What is in line there already is left alone, and so are entries of several lines,
    as ORCS has them for its languages. Also returns how many entries have changed.
    """
    state, count = old, 0
    for b in Menu(old).boxes:
        box = old.get(b)
        keys = {c: k for c in box.children if b'\n' not in (old.get(c).text or b'') and (k := shortcut(old.get(c).text))}
        if not keys:
            continue
        left = {c: old.get(c).x & 0xFF for c in keys}
        edges = {left[c] + sum(map(len, k)) for c, k in keys.items()}
        width = max(box.w & 0xFF, *(left[c] + len(label) + min(2, len(gap)) + len(key) + 1 for c, (label, gap, key) in keys.items()))
        if width > 255 or len(edges) == 1 and 0 <= (box.w & 0xFF) - max(edges) <= 2:
            continue
        for c, (label, _, key) in keys.items():
            text = label + b' ' * (width - 1 - left[c] - len(label) - len(key)) + key
            count += text != old.get(c).text
            state = state.with_obj(c, text=text)
        state = _widened(state, b, width) if width != box.w & 0xFF else state
    return _on_screen(old, state), count


def is_menu(state: TreeState) -> bool:
    """Same conditions as dialogs.menu_parts()."""
    root = state.get(0)
    if root is None or len(root.children) < 2:
        return False
    bar, holder = state.get(root.children[0]), state.get(root.children[-1])
    if bar.obj != 1 or bar.type != G_BOX or not bar.children or holder.type != G_IBOX or not holder.children:
        return False
    active = state.get(bar.children[0])
    return active.obj == 2 and active.type == G_IBOX and any(state.get(c).type == G_TITLE for c in active.children)
