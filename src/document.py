# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
The opened resource file for editing.

Every image block (ICONBLK, CICONBLK, BITBLK), every free string and every TEDINFO is one element,
no matter how many objects refer to it. The working state lives in the element itself, that is in
the node of the tree, together with its undo history: editors hold nothing back and may be closed
at any time. The state reaches the file only with Document.save(). The document itself only knows in
which order the elements were changed, for undoing without an open editor.
"""

from __future__ import annotations

import os
import shutil
import struct
import tempfile
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

import alerts
import bgh
import dialogs
import header
import mforms
import namefiles
import objinfo
import render
import rsc
import writer
from i18n import tr
from objtree import OBJ_FIELDS, ObjState, Source, TreeState
from pixels import Pix, convert, pack, stride_of, unpack
from rsc import Bitmap, Item, Variant

ICON_WORDS = ('xchar', 'ychar', 'xicon', 'yicon', 'xtext', 'ytext', 'wtext', 'htext')
KIND_NAMES = {'icon': 'ICONBLK', 'cicon': 'CICONBLK', 'image': 'BITBLK', 'cursor': 'MFORM'}
MAX_UNDO = 200
NO_HELP = ('',) * (1 + bgh.BUTTONS)


@dataclass(frozen=True)
class Level:
    """One color level. Image values as one byte per pixel; `raw`: more than 8 planes, only passed through."""
    planes: int
    data: bytes = b''
    mask: bytes | None = None
    sel_data: bytes | None = None
    sel_mask: bytes | None = None
    mono: bool = False                 # mono fallback image of a color icon
    head: bytes = field(default=bytes(rsc.SIZEOF_CICON), compare=False)   # pointers are set by writer.py
    raw: Variant | None = None

    @property
    def editable(self) -> bool:
        return self.raw is None

    @property
    def has_selected(self) -> bool:
        return self.sel_data is not None or (self.raw is not None and self.raw.sel_data is not None)


@dataclass(frozen=True)
class ImageState:
    """Immutable state of an image element."""
    kind: str                          # 'icon' | 'cicon' | 'image' | 'cursor'
    w: int
    h: int
    levels: tuple[Level, ...]
    props: dict                        # never modify, always replace

    def pix(self, level: int, selected: bool = False) -> Pix:
        lv = self.levels[level]
        d, m = (lv.sel_data, lv.sel_mask) if selected else (lv.data, lv.mask)
        return Pix(self.w, self.h, bytearray(d), None if m is None else bytearray(m))

    def with_pix(self, level: int, selected: bool, pix: Pix) -> ImageState:
        d, m = bytes(pix.data), None if pix.mask is None else bytes(pix.mask)
        lv = self.levels[level]
        lv = replace(lv, sel_data=d, sel_mask=m) if selected else replace(lv, data=d, mask=m)
        return self.with_level(level, lv)

    def with_level(self, index: int, level: Level) -> ImageState:
        return replace(self, levels=self.levels[:index] + (level,) + self.levels[index + 1:])

    def with_props(self, **changes) -> ImageState:
        return replace(self, props={**self.props, **changes})

    def resized(self, w: int, h: int) -> ImageState:
        """New size, the top left corner stays; the icon text below the image moves along."""
        if not all(lv.editable for lv in self.levels):
            raise ValueError(tr('Icons mit Farbstufen über 8 Ebenen lassen sich nicht in der Größe ändern'))
        out = replace(self, w=w, h=h)
        for i, lv in enumerate(self.levels):
            for sel in (False, True) if lv.has_selected else (False,):
                out = out.with_pix(i, sel, self.pix(i, sel).crop((0, 0, w, h)))
        if self.props.get('ytext') == self.h:
            out = out.with_props(ytext=h)
        return out

    def extent(self) -> tuple[int, int]:
        """Pixels an object needs to show it; image and text of an icon have their own places."""
        p = self.props
        if 'xicon' not in p:
            return self.w, self.h
        return max(p['xicon'] + self.w, p['xtext'] + p['wtext']), max(p['yicon'] + self.h, p['ytext'] + p['htext'])

    def add_level(self, planes: int, source: int, pal) -> ImageState:
        """Derive a color level from an existing one and sort it in by number of planes."""
        src = self.levels[source]
        target = Level(planes)
        colors, new = level_colors(self, src, pal), level_colors(self, target, pal)
        for sel in (False, True) if src.has_selected else (False,):
            p = convert(self.pix(source, sel), colors, new, True)
            target = (replace(target, sel_data=bytes(p.data), sel_mask=bytes(p.mask)) if sel
                      else replace(target, data=bytes(p.data), mask=bytes(p.mask)))
        at = next((i for i, lv in enumerate(self.levels) if not lv.mono and lv.planes > planes), len(self.levels))
        return replace(self, levels=self.levels[:at] + (target,) + self.levels[at:])

    def bitmap(self, values: bytes, planes: int) -> Bitmap:
        stride = self.w // 8 if self.kind == 'image' else stride_of(self.w)
        return Bitmap(self.w, self.h, stride, planes, pack(values, self.w, self.h, planes, stride))

    def variant(self, lv: Level) -> Variant:
        if lv.raw is not None:
            return lv.raw
        bm = lambda v, p: None if v is None else self.bitmap(v, p)
        return Variant(lv.planes, bm(lv.data, lv.planes), bm(lv.mask, 1),
                       bm(lv.sel_data, lv.planes), bm(lv.sel_mask, 1), lv.mono)

    def cursor_words(self) -> tuple[int, ...]:
        p = self.props
        rows = lambda v: struct.unpack('>16H', pack(v, 16, 16, 1, 2))
        lv = self.levels[0]
        return (p['xhot'], p['yhot'], p['nplanes'], p['mask_color'], p['data_color'], *rows(lv.mask), *rows(lv.data))

    def cursor_bits(self) -> bytes:
        return struct.pack('>5h32H', *self.cursor_words())

    def mouse_form(self) -> mforms.MouseForm:
        w = self.cursor_words()
        return mforms.MouseForm(99, Item('', 'BITBLK'), None, *w[:5], w[5:21], w[21:37])

    def item(self, level: int) -> Item:
        """An Item with only this color level, for drawing with render.render()."""
        lv = self.levels[level]
        it = Item('', '', kind=self.kind, w=self.w, h=self.h, variants={lv.planes: self.variant(lv)})
        self.apply_props(it)
        return it

    def apply_props(self, it: Item) -> None:
        for k, v in self.props.items():
            if k == 'text':
                it.text_raw, it.text = v, rsc.atari_decode(v)
            else:
                setattr(it, k, v)

    def draw(self, level: int, pal, selected: bool = False, draw_char: bool = True,
             planes: int = 4) -> render.Rendered | None:
        if self.kind == 'cursor':
            return mforms.render_form(self.mouse_form(), planes, pal)
        return render.render(self.item(level), self.levels[level].planes, pal, selected, draw_char)

    def best_level(self, planes: int) -> int:
        """Color level the AES would take at this color depth (like best_match in gemrslib.c)."""
        best = 0
        for i, lv in enumerate(self.levels):
            if not lv.mono and lv.planes <= min(planes, 8) and lv.editable:
                if self.levels[best].mono or lv.planes > self.levels[best].planes:
                    best = i
        return best


def level_colors(state: ImageState, lv: Level, pal) -> list[int]:
    """Color (0xRRGGBB) for each image value inside the mask."""
    p = state.props
    if state.kind == 'image':
        return [0xFFFFFF, render.pen_rgb(pal, p['color'])]
    if state.kind == 'cursor':
        hw = render.hw_palette(pal, 4)
        return [hw[mforms.register(p['mask_color'], 4)], hw[mforms.register(p['data_color'], 4)]]
    if state.kind == 'icon' or lv.mono:
        return [render.pen_rgb(pal, p['bg']), render.pen_rgb(pal, p['fg'])]
    hw = render.hw_palette(pal, lv.planes)
    bg = render.vdi_to_hw(p['bg'], lv.planes)
    return [hw[bg | v] for v in range(1 << lv.planes)]


def read_state(it: Item, kind: str) -> ImageState:
    if kind == 'cursor':
        w = struct.unpack('>5h32H', it.variants[1].data.bits)
        rows = lambda ws: unpack(Bitmap(16, 16, 2, 1, struct.pack('>16H', *ws)))
        return ImageState(kind, 16, 16, (Level(1, rows(w[21:37]), rows(w[5:21])),),
                          dict(zip(('xhot', 'yhot', 'nplanes', 'mask_color', 'data_color'), w[:5])))

    def level(v: Variant, head: bytes = b'') -> Level:
        head = head or bytes(rsc.SIZEOF_CICON)
        if v.planes > 8:
            return Level(v.planes, head=head, raw=v)
        un = lambda b: None if b is None else unpack(b)
        return Level(v.planes, un(v.data), un(v.mask), un(v.sel_data), un(v.sel_mask), v.mono, head)

    if kind == 'image':
        props = {'color': it.color}
    else:
        props = {'fg': it.fg, 'bg': it.bg, 'char': it.char, 'text': it.text_raw,
                 **{k: getattr(it, k) for k in ICON_WORDS}}
    levels = tuple(level(v, head) for v, head in it.levels) if kind == 'cicon' else (level(it.variants[1]),)
    return ImageState(kind, it.w, it.h, levels, props)


class Element:
    """Common to all elements: one node of the tree."""
    kind: str
    state: object = None
    saved: object = None
    gone: bool = False                 # to be deleted when saving; can be restored until then
    name: str = ''
    saved_name: str = ''
    note: str = ''                     # comment, kept in the RSO file
    saved_note: str = ''
    help: tuple[str, ...] = NO_HELP    # texts for BubbleGEM: of the tree or alert itself, and of the buttons of an alert
    saved_help: tuple[str, ...] = NO_HELP
    nameable: bool = True              # has an entry of its own in name files

    @property
    def new(self) -> bool:
        """Not in the file yet."""
        return self.saved is None and self.state is not None

    @property
    def modified(self) -> bool:
        return not self.new if self.gone else self.state != self.saved or (
            self.nameable and (self.name, self.note, self.help) != (self.saved_name, self.saved_note, self.saved_help))


@dataclass(eq=False)
class ImageElement(Element):
    kind: str
    index: int                         # number within the category
    items: list[Item]                  # all references to the same block
    offset: int
    cicon_index: int | None = None
    users: list[tuple[int, int]] = field(default_factory=list)         # tree and number of the objects showing it
    name: str = ''                     # as a free image
    saved_name: str = ''
    object_name: str = ''              # name of an object showing it
    hint: str = ''                     # name for the first object to show it, e.g. from the file it was made of
    nameable: bool = False             # is it a free image?
    error: str | None = None
    state: ImageState | None = None
    saved: ImageState | None = None
    undo: list[ImageState] = field(default_factory=list)
    redo: list[ImageState] = field(default_factory=list)
    merge_key: object = None
    gone: bool = False

    @property
    def title(self) -> str:
        if self.name or self.object_name:
            return self.name or self.object_name
        text = self.hint or (rsc.atari_decode(self.state.props.get('text', b'')).strip() if self.state else '')
        n = f'{KIND_NAMES[self.kind]} {self.index}' if self.kind != 'cursor' else tr('Zeiger {n}', n=self.index)
        return f'{n} · {text}' if text else n

    def uses(self) -> str:
        """Which objects use the block."""
        seen = [tr('Baum {t}, Objekt {o}', t=t, o=o) for t, o in self.users]
        for it in self.items:
            if it.tree is not None:
                continue
            s = it.label
            if s and s not in seen:
                seen.append(s)
        return '; '.join(seen)

    def sync(self) -> None:
        """Transfer the working state to the Items from which dialogs and menus are drawn."""
        s = self.state
        if s is None:
            return
        variants: dict[int, Variant] = {}
        if self.kind == 'cursor':
            variants[1] = Variant(1, Bitmap(16, 37, 2, 1, s.cursor_bits()))
        for lv in s.levels if self.kind != 'cursor' else ():
            if lv.planes not in variants or variants[lv.planes].mono:
                variants[lv.planes] = s.variant(lv)
        for it in self.items:
            it.variants = variants
            if self.kind != 'cursor':
                it.w, it.h = s.w, s.h
                s.apply_props(it)


@dataclass(frozen=True)
class TextState:
    """Free string or alert as original bytes without NUL."""
    text: bytes


@dataclass(frozen=True)
class TedState:
    """Contents of a TEDINFO; field names as in rsc.Tedinfo."""
    text: bytes
    template: bytes
    valid: bytes
    font: int
    fontid: int
    just: int
    color: int
    fontsize: int
    thickness: int
    txtlen: int
    tmplen: int

    def with_text(self, **changes) -> TedState:
        """
        Change texts and carry te_txtlen/te_tmplen along: if they fitted exactly, they do so again
        afterwards; if they were more generous, they only grow when necessary.
        """
        new = replace(self, **changes)
        need = lambda s: max(len(s.text), s.template.count(b'_')) + 1
        exact = self.txtlen in (need(self), len(self.text) + 1)
        txtlen = need(new) if exact else max(self.txtlen, need(new))
        tmplen = len(new.template) + 1
        return replace(new, txtlen=txtlen, tmplen=tmplen if self.tmplen == len(self.template) + 1
                       else max(self.tmplen, tmplen))


TED_FIELDS = tuple(TedState.__dataclass_fields__)


@dataclass(eq=False)
class TextElement(Element):
    """Free string ('string'), alert ('alert') or TEDINFO ('ted')."""
    kind: str
    index: int                         # number of the free string, or running number of the TEDINFO
    offset: int = 0                    # position of the TEDINFO
    name: str = ''                     # TEDINFO: name of an object showing it
    saved_name: str = ''
    error: str | None = None
    state: TextState | TedState | None = None
    saved: TextState | TedState | None = None
    source: rsc.FreeString | None = None
    objects: list[rsc.Object] = field(default_factory=list)     # objects using the TEDINFO
    others: list[rsc.Object] = field(default_factory=list)      # of these the ones outside all trees
    loner: bool = False                # TEDINFO that no object of the file uses
    live: bool = True                  # False: only deleted objects used it; it is dropped when saving
    undo: list = field(default_factory=list)
    redo: list = field(default_factory=list)
    merge_key: object = None
    gone: bool = False

    @property
    def nameable(self) -> bool:
        return self.kind != 'ted'

    @property
    def title(self) -> str:
        if self.name:
            return self.name
        s = self.state
        raw = b'' if s is None else s.text if self.kind != 'ted' or (s.text.strip() and s.text[:1] != b'@') else s.template.strip(b'_ ') or s.text
        if self.kind == 'alert' and alerts.is_alert(raw):
            raw = b' '.join(alerts.parse(raw).lines) or raw
        text = rsc.to_edit(raw).strip()
        return f'{self.index} · {text[:40]}{"…" if len(text) > 40 else ""}'

    def uses(self) -> str:
        return '; '.join(tr('Baum {t}, Objekt {o}', t=o.tree, o=o.obj) if o.tree is not None
                         else tr('Objekt {n}', n=o.index) for o in self.objects)

    def sync(self) -> None:
        """Transfer the working state to whatever dialogs, menus and alerts are drawn from."""
        if self.state is None:
            return
        if self.source is not None:
            self.source.raw = self.state.text
        for o in self.objects:
            for k in TED_FIELDS:
                setattr(o.ted, k, getattr(self.state, k))


def own_objects(tree: rsc.Tree) -> list[rsc.Object]:
    """Objects of the tree, without those that belong to another one (overlapping trees)."""
    return [o for o in tree.objects if o.tree == tree.index]


def read_tree(tree: rsc.Tree, refs: dict[int, object], names: rsc.DefNames | None = None) -> TreeState:
    """refs: number of the object in the file -> element it shows."""
    own = own_objects(tree)
    numbers = {o.obj for o in own}
    broken = lambda o: (o.error, o.item if o.item is not None and o.item.kind == 'error' else None)
    return TreeState(tuple(ObjState(
        o.obj, *(getattr(o, k) for k in OBJ_FIELDS), spec=o.spec if o.type in objinfo.BOX_TYPES else None,
        text=o.text if o.error is None else None, children=tuple(c.obj for c in o.children if c.obj in numbers),
        ref=refs.get(o.index), name=names.objects.get((tree.index, o.obj), '') if names else '',
        note=names.notes.get(('object', tree.index, o.obj), '') if names else '', user=o.user, raw=o.raw_spec, broken=broken(o), src=Source(o.obj)) for o in own))


def is_regular(tree: rsc.Tree, res: rsc.Resource) -> bool:
    """Do the objects lie in the file without gaps and belong to this tree only? Only then may they be renumbered."""
    if tree.root is None or tree.root.tree != tree.index:
        return False
    base, n = tree.root.index, len(tree.objects)
    return ([o.index for o in tree.objects] == list(range(base, base + n)) and all(o.tree == tree.index for o in tree.objects)
            and sum(len(o.children) for o in tree.objects) == n - 1
            and not any(t is not tree and t.root is not None and base <= t.root.index < base + n for t in res.trees))


@dataclass(eq=False)
class TreeElement(Element):
    """Object tree: a menu ('menu') or a dialog ('dialog')."""
    kind: str
    index: int                         # tree number
    tree: rsc.Tree
    regular: bool = False              # objects may be added, deleted and renumbered
    name: str = ''
    saved_name: str = ''
    error: str | None = None
    state: TreeState | None = None
    saved: TreeState | None = None
    undo: list = field(default_factory=list)
    redo: list = field(default_factory=list)
    merge_key: object = None
    gone: bool = False
    in_file: tuple[ObjState, ...] = ()  # the objects as last read or written

    @property
    def title(self) -> str:
        return self.name or tr('Baum {n}', n=self.index)

    @property
    def borrows(self) -> bool:
        """Do objects of the tree belong to another one, so that `state` lacks them?"""
        return len(own_objects(self.tree)) != len(self.tree.objects)

    def sync(self) -> None:
        """Transfer the working state to the objects from which the tree is drawn."""
        if self.state is None:
            return
        states = self.state.objects
        own = own_objects(self.tree)
        if self.regular:
            root = own[0]
            for i in range(len(own), len(states)):
                own.append(rsc.Object(root.index + i, 0, -1, -1, -1, 0, 0, 0, 0, 0, 0, 0, 0, 0, tree=self.index, obj=i))
            del own[len(states):]
            self.tree.objects = own
        for o, s in zip(own, states):
            for k in OBJ_FIELDS:
                setattr(o, k, getattr(s, k))
            if s.spec is not None:
                o.spec = s.spec
                if not o.flags & rsc.INDIRECT:
                    o.raw_spec = s.spec
            o.text, o.user = s.text, s.user
            o.error, o.item = s.broken
            o.ted = None
            if isinstance(s.ref, TextElement):
                o.ted = rsc.Tedinfo(s.ref.offset, **{k: getattr(s.ref.state, k) for k in TED_FIELDS})
            elif s.ref is not None:
                o.item = s.ref.items[0]
            if self.regular:
                o.children = [own[c] for c in s.children]
                o.head, o.tail = (s.children[0], s.children[-1]) if s.children else (-1, -1)
                for c, after in zip(s.children, s.children[1:] + (o.obj,)):
                    own[c].next = after


@dataclass(eq=False)
class Fresh:
    """A newly read file and which of its elements correspond to the ones being edited."""
    res: rsc.Resource
    images: list[ImageElement]
    now: dict[int, ImageElement | TextElement]         # id of the old element -> new element


@dataclass(eq=False)
class Step:
    """Something done to the file: 'edit', 'add' or 'delete'. What an edit changed is in the element."""
    what: str
    el: Element
    group: object                      # steps with the same one belong together


class Document:
    def __init__(self, path: str | Path, data: bytes | None = None):
        """data: contents of a new file that does not exist yet; `path` is only a suggestion then."""
        self.path = Path(path)
        self.untitled = data is not None
        self.listeners: list[Callable[[ImageElement | None], None]] = []
        self.steps: list[Step] = []                  # of all elements in the order they were done
        self.undone: list[Step] = []                 # the last one is the next to be redone
        self._group: object = None
        data = self.path.read_bytes() if data is None else data
        self.res = rsc.parse(data)
        self.data = data
        self.names = rsc.DefNames({}, {})
        self.names_path = None if self.untitled else rsc.find_names(self.path)
        self._where: dict[int, int] = {}             # see writer.apply()
        self.names_error = ''
        self.name_notes: list[str] = []              # problems with name files during the last save
        if self.names_path:
            try:
                self.names = rsc.parse_names(self.names_path)
            except (rsc.RscError, OSError) as e:
                self.names_error = str(e)
        if not self.untitled:
            self._read_notes()
        self.images = self._collect(self.res)
        self.all_texts = self._collect_texts(self.res, data)
        self.trees = self._collect_trees(self.res)
        for table, elements in (('tree', self.trees), ('string', self.all_texts)):
            for e in elements:
                if e.nameable:
                    e.note = e.saved_note = self.names.notes.get((table, e.index, 0), '')
        self._read_help()
        self.relink()

    def _read_help(self) -> None:
        """The texts for BubbleGEM, each to its owner; those of the sections More and User belong to the whole file."""
        self.help_path = None if self.untitled else bgh.find(self.path)
        self.help_error = ''
        self.help_extra: bgh.Texts = {}
        self.saved_help_extra: bgh.Texts = {}
        self._help_strays: set[bgh.Key] = set()      # nothing in the resource has these numbers
        if self.help_path is None:
            return
        try:
            texts = bgh.read(self.help_path.read_bytes())
        except (bgh.BghError, OSError) as e:
            self.help_error = str(e)
            return
        self.help_extra = {k: texts.pop(k) for k in list(texts) if k[0] in ('More', 'User')}
        self.saved_help_extra = self.help_extra
        for el in self.trees:
            el.help = el.saved_help = (texts.pop(('Dial', el.index, bgh.OWN), ''), *NO_HELP[1:])
            if el.state is not None:
                el.state = el.saved = TreeState(tuple(replace(o, help=texts.pop(('Dial', el.index, o.obj), '')) for o in el.state.objects))
                el.in_file = el.state.objects
        for el in self.all_texts:
            if el.kind != 'ted':
                el.help = el.saved_help = tuple(texts.pop(('Alert', el.index, n), '') for n in (bgh.OWN, *range(1, 1 + bgh.BUTTONS)))
        self._help_strays = set(texts)

    def _read_notes(self) -> None:
        """Comments are only in RSO files, even if the names come from another one."""
        for p in namefiles.siblings(self.path):
            if p.suffix.lower() == '.rso' and p != self.names_path:
                try:
                    self.names.notes = rsc.parse_rso(p.read_bytes()).notes
                except (rsc.RscError, OSError) as e:
                    self.names.warnings.append(f'{p.name}: {e}')

    # ------------------------------------------------------------------ Elements

    def _collect(self, res: rsc.Resource) -> list[ImageElement]:
        """All image blocks, each one once, in file order."""
        cursors = mforms.find(res)
        cursor_at = {f.item.offset for f in cursors.valid} if cursors else set()
        blocks: dict[tuple, list[Item]] = {}
        broken: list[Item] = []
        for it in [it for g in res.groups for it in g.items] + res.bitblks:
            if it.kind == 'error':
                if it not in res.bitblks:            # reported there a second time
                    broken.append(it)
                continue
            key = (it.kind, it.cicon_index if it.kind == 'cicon' else it.offset)
            blocks.setdefault(key, []).append(it)
        out: list[ImageElement] = []
        count: Counter[str] = Counter()

        def add(kind: str, items: list[Item], **kw):
            el = ImageElement(kind, count[kind], items, items[0].offset or 0, **kw)
            count[kind] += 1
            free = next((g.items for g in res.groups if g.kind == 'free'), [])
            numbers = [i for i, it in enumerate(free) if it in items]
            el.nameable = bool(numbers)
            el.name = el.saved_name = next((n for i in numbers if (n := self.names.images.get(i))), '')
            el.note = el.saved_note = next((n for i in numbers if (n := self.names.notes.get(('image', i, 0)))), '')
            out.append(el)
            return el

        for (kind, _), items in sorted(blocks.items(), key=lambda kv: kv[0]):
            it = items[0]
            el = add('cursor' if kind == 'image' and it.offset in cursor_at else kind, items,
                     cicon_index=it.cicon_index)
            el.state = el.saved = read_state(it, el.kind)
        for it in broken:
            kind = {'G_ICON': 'icon', 'ICONBLK': 'icon', 'G_CICON': 'cicon', 'CICONBLK': 'cicon'}.get(it.obj_type, 'image')
            add(kind, [it], error=it.error or '')
        return out

    def _collect_texts(self, res: rsc.Resource, data: bytes) -> list[TextElement]:
        """Free strings and alerts in index order, then the TEDINFOs by position."""
        out = []
        for s in res.strings:
            el = TextElement('alert' if s.error is None and alerts.is_alert(s.raw) else 'string', s.index,
                             name=self.names.strings.get(s.index, ''), saved_name=self.names.strings.get(s.index, ''),
                             error=s.error)
            if s.error is None:
                el.source = s
                el.state = el.saved = TextState(s.raw)
            out.append(el)
        r = rsc.Reader(data, res.endian.startswith('Little'))
        h = res.header
        users: dict[int, list[rsc.Object]] = {h['tedinfo'] + i * rsc.SIZEOF_TEDINFO: [] for i in range(h['nted'])}
        for o in res.objects:
            if o.ted is not None:
                users.setdefault(o.ted.offset, []).append(o)
        for i, (offset, objects) in enumerate(sorted(users.items())):
            el = TextElement('ted', i, offset, objects=objects, others=[o for o in objects if o.tree is None],
                             loner=not objects)
            try:
                t = rsc.read_tedinfo(r, offset)
                el.state = el.saved = TedState(*(getattr(t, k) for k in TED_FIELDS))
            except rsc.RscError as e:
                el.error = str(e)
            out.append(el)
        return out

    def _collect_trees(self, res: rsc.Resource) -> list[TreeElement]:
        out = []
        for t in res.trees:
            name = self.names.trees.get(t.index, '')
            el = TreeElement('menu' if dialogs.is_menu(t, self.names) else 'dialog', t.index, t, is_regular(t, res),
                             name, name, t.error)
            out.append(el)
        for el, state in zip(out, self._tree_states(res, self.images, self.all_texts)):
            el.state = el.saved = state
            el.in_file = state.objects if state is not None else ()
        return out

    def _tree_states(self, res: rsc.Resource, images, texts) -> list[TreeState | None]:
        refs: dict[int, object] = {}
        image_of = {id(it): e for e in images if e.state is not None for it in e.items}
        for e in texts:
            if e.kind == 'ted' and e.state is not None:
                refs.update((o.index, e) for o in e.objects)
        for o in res.objects:
            if o.item is not None and id(o.item) in image_of:
                refs[o.index] = image_of[id(o.item)]
        return [read_tree(t, refs, self.names) if t.root is not None else None for t in res.trees]

    def relink(self) -> None:
        """Work out anew which objects use which TEDINFO and image, and what the objects are called."""
        users: dict[int, list[rsc.Object]] = {}
        for el in self.trees:
            if el.state is None or el.gone:
                continue
            for o, s in zip(own_objects(el.tree), el.state.objects):
                if s.ref is not None:
                    users.setdefault(id(s.ref), []).append(o)
                    if isinstance(s.ref, ImageElement) and s.ref not in self.images:       # back by undoing
                        self._append(s.ref)
            for key in [k for k in self.names.objects if k[0] == el.index]:
                del self.names.objects[key]
            self.names.objects.update({(el.index, s.obj): s.name for s in el.state.objects if s.name})
        for e in self.all_texts:
            if e.kind == 'ted' and e.state is not None:
                e.objects = e.others + users.get(id(e), [])
                e.live = bool(e.objects) or e.loner
                e.name = next((n for o in e.objects if (n := self.names.objects.get((o.tree, o.obj)))), '')
        for e in self.images:
            e.users = [(o.tree, o.obj) for o in users.get(id(e), [])]
            e.object_name = next((n for u in e.users if (n := self.names.objects.get(u))), '')
            if e.users:
                e.gone = False                                 # an object shows it again

    def new_ted(self, state: TedState) -> TextElement:
        """A TEDINFO for a new object; it exists as soon as a tree refers to it."""
        el = TextElement('ted', -1, -1, state=state, live=False)
        self._append(el)
        return el

    @property
    def texts(self) -> list[TextElement]:
        return [e for e in self.all_texts if e.live]

    @property
    def elements(self) -> list[ImageElement | TextElement | TreeElement]:
        return self.images + self.texts + self.trees

    def of_kind(self, kind: str) -> list:
        return [e for e in self.elements if e.kind == kind]

    @property
    def modified(self) -> bool:
        return self.help_extra != self.saved_help_extra or any(e.modified for e in self.elements)

    # ------------------------------------------------------------------ Editing

    def notify(self, el: ImageElement | None) -> None:
        for fn in list(self.listeners):
            fn(el)

    @contextmanager
    def together(self, join: bool = False):
        """Everything done inside is one step for undo_last(). join: it belongs to the step before."""
        outer = self._group
        self._group = outer or (self.steps[-1].group if join and self.steps else object())
        try:
            yield
        finally:
            self._group = outer

    def _done(self, what: str, el: Element) -> None:
        self.steps.append(Step(what, el, self._group or object()))
        self.undone.clear()

    @staticmethod
    def _shift(el: Element, what: str, source: list[Step], target: list[Step]) -> bool:
        """Move the last step of the element from one list to the other."""
        i = next((i for i in range(len(source) - 1, -1, -1) if source[i].el is el and source[i].what == what), None)
        if i is not None:
            target.append(source.pop(i))
        return i is not None

    def edit(self, el: Element, state, merge: object = None, name: str | None = None, note: str | None = None,
             help: tuple[str, ...] | None = None) -> None:
        """New state, name, comment or help text. merge: the same key as last time combines both into one undo step."""
        name = el.name if name is None or not el.nameable else name
        note = el.note if note is None or not el.nameable else note
        help = el.help if help is None or not el.nameable else help
        if state == el.state and (name, note, help) == (el.name, el.note, el.help):
            return
        if merge is None or merge != el.merge_key or not el.undo or not self.steps or self.steps[-1].el is not el:
            el.undo.append((el.state, el.name, el.note, el.help))
            del el.undo[:-MAX_UNDO]
            self._done('edit', el)
        self.undone.clear()
        el.redo.clear()
        el.merge_key = merge
        self._set(el, state, name, note, help)

    def rename(self, el: Element, name: str) -> None:
        self.edit(el, el.state, name=name)

    def _set(self, el: Element, state, name: str, note: str, help: tuple[str, ...]) -> None:
        el.state = state
        if el.nameable:
            el.name, el.note, el.help = name, note, help
        el.sync()
        if isinstance(el, TreeElement):
            self.relink()
        self.notify(el)

    def undo(self, el: ImageElement) -> None:
        if el.gone:
            self.restore(el)
        elif el.undo:
            el.redo.append((el.state, el.name, el.note, el.help))
            el.merge_key = None
            self._shift(el, 'edit', self.steps, self.undone)
            self._set(el, *el.undo.pop())

    def redo(self, el: ImageElement) -> None:
        if el.redo:
            el.undo.append((el.state, el.name, el.note, el.help))
            el.merge_key = None
            if not self._shift(el, 'edit', self.undone, self.steps):
                self.steps.append(Step('edit', el, object()))
            self._set(el, *el.redo.pop())

    def _open(self, step: Step) -> bool:
        """Can the step be undone? Old ones cannot, see MAX_UNDO."""
        el = step.el
        if step.what == 'edit':
            return bool(el.undo) and not el.gone
        return el.gone if step.what == 'delete' else not el.gone and not self.why_kept(el)

    @property
    def can_undo(self) -> bool:
        return any(map(self._open, reversed(self.steps)))

    @property
    def can_redo(self) -> bool:
        return bool(self.undone)

    def undo_last(self) -> list[Element]:
        """Undo the last thing done in the whole file; returns the elements concerned."""
        out: list[Element] = []
        group = None
        while self.steps and (not out or self.steps[-1].group is group):
            step = self.steps[-1]
            if not self._open(step):
                self.steps.pop()
                continue
            group = step.group
            if step.what == 'edit':
                self.undo(step.el)
            else:
                self.undone.append(self.steps.pop())
                self._mark_gone(step.el, step.what == 'add')
            out.append(step.el)
        return out

    def redo_last(self) -> list[Element]:
        out: list[Element] = []
        group = self.undone[-1].group if self.undone else None
        while self.undone and self.undone[-1].group is group:
            step = self.undone[-1]
            if step.what == 'edit' and step.el.redo:
                self.redo(step.el)
            elif step.what == 'edit':
                self.undone.pop()
                continue
            else:
                self.steps.append(self.undone.pop())
                self._mark_gone(step.el, step.what == 'delete')
            out.append(step.el)
        return out

    def revert(self, el: ImageElement) -> None:
        """Discard changes; can itself be undone."""
        with self.together():
            if el.gone:
                self.restore(el)
            if el.saved is not None:                           # what is new has nothing to go back to
                self.edit(el, el.saved, name=el.saved_name, note=el.saved_note, help=el.saved_help)

    def _append(self, el: Element) -> None:
        """Enter an element with the next free number."""
        els = (self.images if isinstance(el, ImageElement) else self.trees if isinstance(el, TreeElement) else self.all_texts)
        groups = {'alert': ('alert', 'string'), 'string': ('alert', 'string'), 'menu': ('menu', 'dialog'),
                  'dialog': ('menu', 'dialog')}
        el.index = max((e.index for e in els if e.kind in groups.get(el.kind, (el.kind,))), default=-1) + 1
        els.append(el)

    def add(self, kind: str, state, name: str = '', quiet: bool = False) -> Element:
        """A new element; it is appended to the file when saving. quiet: the caller calls notify() after the last one.
        Icons have no names of their own; theirs goes to the first object showing them."""
        if isinstance(state, TreeState):
            tree = rsc.Tree(-1)
            el = TreeElement(kind, -1, tree, True, state=state)
            self._append(el)
            tree.index = el.index
            tree.root = rsc.Object(0, 0, -1, -1, -1, 0, 0, 0, 0, 0, 0, 0, 0, 0, tree=el.index, obj=0)
            tree.objects = [tree.root]
        elif isinstance(state, ImageState):
            el = ImageElement(kind, -1, [state.item(0)], -1, state=state, nameable=kind in ('image', 'cursor'))
            self._append(el)
        else:
            el = TextElement(kind, -1, -1, state=state)
            self._append(el)
        if el.nameable:
            el.name = name
        elif isinstance(el, ImageElement):
            el.hint = name
        el.sync()
        self._done('add', el)
        self.relink()
        if not quiet:
            self.notify(el)
        return el

    def shown_by(self, el: Element) -> list[tuple[TreeElement, list[int]]]:
        """Trees and the numbers of their objects showing the image."""
        found = [(t, [o.obj for o in t.state.objects if o.ref is el]) for t in self.trees if t.state is not None and not t.gone]
        return [e for e in found if e[1]]

    def why_kept(self, el: Element) -> str:
        """Why the element cannot be deleted; empty if it can."""
        if el.state is None:
            return tr('Das Element ist nicht lesbar.')
        if el.kind == 'ted':
            return tr('Eine TEDINFO verschwindet mit dem letzten Objekt, das sie benutzt.')
        if isinstance(el, TreeElement) and not el.regular:
            return tr('Die Objekte dieses Baums liegen nicht zusammenhängend in der Datei.')
        if isinstance(el, ImageElement):
            if el.users:
                return tr('Wird noch benutzt: {list}', list=el.uses())
            if any(o.item is it for o in self.res.orphans for it in el.items):
                return tr('Ein Objekt außerhalb aller Bäume benutzt es.')
        return ''

    def delete(self, el: Element) -> None:
        """Mark for deletion; the element stays in its place until the file is saved."""
        if not el.gone and not self.why_kept(el):
            self._done('delete', el)
            self._mark_gone(el, True)

    def restore(self, el: Element) -> None:
        if el.gone:
            if not self._shift(el, 'delete', self.steps, self.undone) and not self._shift(el, 'add', self.undone, self.steps):
                self.steps.append(Step('add', el, object()))
            self._mark_gone(el, False)

    def _mark_gone(self, el: Element, gone: bool) -> None:
        el.gone = gone
        self.relink()
        self.notify(el)

    # ------------------------------------------------------------------ Writing

    def build(self) -> bytes:
        """The file contents with all changes; without changes identical to the original byte for byte."""
        blocks = self.images + self.all_texts
        if not self.modified:
            self._where = {id(e): e.cicon_index if e.kind == 'cicon' else e.offset for e in blocks}
            return self.data
        dropped = [e for e in self.all_texts if e.saved is not None and not e.live]
        live = [e for e in blocks if e.state is not None and (e not in self.all_texts or e.live or e in dropped)]
        data, self._where = writer.apply(self.data, live + [e for e in self.trees if e.state is not None], dropped)
        return data

    def verify(self, data: bytes) -> Fresh:
        """Read the result of build() again and compare it with the working state."""
        res = rsc.parse(data)
        images = self._collect(res)
        texts = self._collect_texts(res, data)
        group = lambda e: 'ted' if e.kind == 'ted' else e.kind if e.kind in ('icon', 'cicon') else 'bitblk'
        place = lambda e: (group(e), e.cicon_index if e.kind == 'cicon' else e.offset)
        found = {place(e): e for e in images + [t for t in texts if t.kind == 'ted'] if e.state is not None}
        blocks = [e for e in self.images + self.texts if e.state is not None and not e.gone and e.kind not in ('string', 'alert')]
        now = {id(e): f for e in blocks if (f := found.get((group(e), self._where.get(id(e))))) is not None}
        same = lambda a, b: a.state == b.state or (
            {a.kind, b.kind} == {'image', 'cursor'}
            and a.items[0].variants[1].data.bits == b.items[0].variants[1].data.bits)
        ok = len(now) == len(blocks) == len(found) and all(same(e, now[id(e)]) for e in blocks)

        strings = [e for e in self.texts if e.kind != 'ted' and not e.gone]
        read = [e for e in texts if e.kind != 'ted']
        ok = ok and len(strings) == len(read) and all(a.state == b.state for a, b in zip(strings, read))
        now.update((id(a), b) for a, b in zip(strings, read))

        states, trees = self._tree_states(res, images, texts), [e for e in self.trees if not e.gone]
        ok = ok and len(states) == len(trees)
        for el, new in zip(trees, states):
            if el.state is None or new is None or len(new.objects) != len(el.state.objects):
                ok = ok and el.state is new
                continue
            for a, b in zip(el.state.objects, new.objects):
                ok = ok and (b.ref is None if a.ref is None else now.get(id(a.ref)) is b.ref) and (
                    replace(a, ref=None, name='', note='', help='') == replace(b, ref=None, name='', note='', help=''))
        if not ok:
            raise writer.WriteError(tr('Gegenprobe fehlgeschlagen: Die neu erzeugte Datei enthält nicht den '
                                       'Arbeitsstand. Es wurde nichts geschrieben.'))
        return Fresh(res, images, now)

    def changed_on_disk(self) -> bool:
        """Has another program changed the file since it was opened or saved?"""
        try:
            return not self.untitled and self.path.read_bytes() != self.data
        except FileNotFoundError:
            return False

    def moves(self) -> namefiles.Moves:
        """Everything whose number differs from the one in the file."""
        out = namefiles.Moves()
        for el in self.trees:
            if el.state is not None and not el.gone:
                new = {o.src.obj: o.obj for o in el.state.objects}
                out.objects.update({(el.index, o.src.obj): new.get(o.src.obj) for o in el.in_file
                                    if new.get(o.src.obj) != o.src.obj})

        def shifted(gone: list[tuple[int, bool]]) -> dict[int, int | None]:
            before = 0
            result: dict[int, int | None] = {}
            for index, dropped in gone:
                if dropped or before:
                    result[index] = None if dropped else index - before
                before += dropped
            return result

        out.trees = shifted([(e.index, e.gone) for e in self.trees if not e.new])
        out.strings = shifted([(e.index, e.gone) for e in self.all_texts if e.kind in ('string', 'alert') and not e.new])
        free = next((g.items for g in self.res.groups if g.kind == 'free'), [])
        dropped = {id(it) for e in self.images if e.gone and not e.new for it in e.items}
        out.images = shifted([(i, id(it) in dropped) for i, it in enumerate(free)])
        return out

    def _free_images(self) -> list[tuple[int | None, ImageElement | None]]:
        """Free images as they will be numbered after saving: number in the file so far, element."""
        old = next((g.items for g in self.res.groups if g.kind == 'free'), [])
        owner = {id(it): e for e in self.images for it in e.items}
        out = [(i, owner.get(id(it))) for i, it in enumerate(old)]
        return [(i, e) for i, e in out if e is None or not e.gone] + [
            (None, e) for e in self.images if e.new and not e.gone and e.kind in ('image', 'cursor')]

    def numbered_names(self) -> tuple[namefiles.Names, namefiles.Names]:
        """All names, and only the changed ones (empty: removed), with the numbers they have after saving."""
        return self._numbered('name')

    def numbered_notes(self) -> tuple[namefiles.Names, namefiles.Names]:
        """The same for comments."""
        return self._numbered('note')

    def _numbered(self, what: str) -> tuple[namefiles.Names, namefiles.Names]:
        full: namefiles.Names = {}
        changed: namefiles.Names = {}

        def add(key: tuple[str, int, int], text: str, before: str, kind: int):
            if text:
                full[key] = text, kind
            if text != before:
                changed[key] = text, kind

        def note(key: tuple[str, int, int], el: Element, kind: int):
            add(key, getattr(el, what), getattr(el, 'saved_' + what), kind)

        for i, el in enumerate(e for e in self.trees if not e.gone):
            note(('tree', i, 0), el, rsc.DEF_MENU if el.kind == 'menu' else rsc.DEF_DIALOG)
            before = {o.obj: getattr(o, what) for o in el.in_file}
            for o in el.state.objects if el.state is not None else ():
                add(('object', i, o.obj), getattr(o, what), before.get(o.src.obj, ''), 0)
        for i, el in enumerate(e for e in self.all_texts if e.kind != 'ted' and not e.gone):
            note(('string', i, 0), el, rsc.DEF_ALERT if el.kind == 'alert' else rsc.DEF_STRING)
        done = set()
        for i, (_, el) in enumerate(self._free_images()):
            if el is not None and id(el) not in done:          # listed twice: the first entry carries the name
                done.add(id(el))
                note(('image', i, 0), el, rsc.DEF_IMAGE)
        return full, changed

    def numbered_help(self) -> tuple[bgh.Texts, bgh.Texts]:
        """All help texts, and only the changed ones (empty: removed), with the numbers they have after saving."""
        full: bgh.Texts = {}
        changed: bgh.Texts = {}

        def add(key: bgh.Key, text: str, before: str):
            if text:
                full[key] = text
            if text != before or key in self._help_strays:     # an old text without an owner must not find one by chance
                changed[key] = text

        for i, el in enumerate(e for e in self.trees if not e.gone):
            add(('Dial', i, bgh.OWN), el.help[0], el.saved_help[0])
            before = {o.obj: o.help for o in el.in_file}
            for o in el.state.objects if el.state is not None else ():
                add(('Dial', i, o.obj), o.help, before.get(o.src.obj, ''))
        for i, el in enumerate(e for e in self.all_texts if e.kind != 'ted' and not e.gone):
            for n, text, before in zip((bgh.OWN, *range(1, 1 + bgh.BUTTONS)), el.help, el.saved_help):
                add(('Alert', i, n), text, before)
        for key in {**self.saved_help_extra, **self.help_extra}:
            add(key, self.help_extra.get(key, ''), self.saved_help_extra.get(key, ''))
        return full, changed

    def set_help_extra(self, texts: bgh.Texts) -> None:
        """The texts of the sections More and User."""
        texts = {k: t for k, t in texts.items() if t}
        if texts != self.help_extra:
            self.help_extra = texts
            self.notify(None)

    @property
    def common_help(self) -> dict[int, str]:
        """The texts others can refer to, by number."""
        return {n: t for (section, group, n), t in self.help_extra.items() if section == 'More' and not group and n != bgh.OWN}

    def help_text(self, text: str) -> str:
        """What the bubble shows for a text, which may refer to a common one; empty if that is missing."""
        n = bgh.link(text)
        return text if n is None else self.common_help.get(n, '')

    def _help_file(self, target: Path, moves: namefiles.Moves, elsewhere: bool) -> tuple[Path, bytes | None, str] | None:
        """Where to write the help file, its contents (None if this is not possible) and why not; None if there is nothing to do."""
        full, changed = self.numbered_help()
        old = None if self.untitled else bgh.find(self.path)
        if old is None:
            to = target.with_suffix('.BGH' if target.suffix.isupper() else '.bgh')
            return (to, bgh.new_file(full), '') if full else None
        if not (moves or changed or elsewhere):
            return None
        to = target.with_suffix(old.suffix) if elsewhere else old
        try:
            data = old.read_bytes()
            new = data if not (moves or changed) else bgh.update(data, moves, changed)
            return (to, new, '') if elsewhere or new != data else None
        except (bgh.BghError, OSError, ValueError) as e:
            return to, None, tr('{name}: Hilfetexte nicht angepasst: {why}', name=old.name, why=e)

    @property
    def name_limit(self) -> int:
        """Room for a name in the file the names are read from, or in the one that will be created."""
        suffix = self.names_path.suffix.lower() if self.names_path else '.hrd'
        return namefiles.LIMITS.get(suffix, namefiles.LIMITS['.hrd'])

    def uses_of_name(self, name: str) -> int:
        return sum(n == name for n, _ in self.numbered_names()[0].values())

    def free_name(self, text: str, own: Element | None = None) -> str:
        """A name made from the text that nothing else in the file has. own: element whose hint does not count."""
        taken = {n for n, _ in self.numbered_names()[0].values()} | {e.hint for e in self.images if e is not own and not e.gone}
        base = name = header.name_from(text, self.name_limit)
        n = 1
        while name and name in taken:
            n += 1
            name = f'{base[:self.name_limit - len(str(n)) - 1]}_{n}'
        return name

    def constants(self, language: str, title: str | None = None) -> tuple[str, list[str]]:
        """Constants for the file as it is after saving, and complaints about names. language: see header.LANGUAGES."""
        types = {(i, o.obj): o.type for i, el in enumerate(e for e in self.trees if not e.gone)
                 for o in (el.state.objects if el.state is not None else ())}
        return header.generate(self.numbered_names()[0], types, title or self.path.name, language,
                               {k: text for k, (text, _) in self.numbered_notes()[0].items()})

    def write_constants(self, path: str | Path, language: str, title: str | None = None) -> list[str]:
        """Returns complaints about names."""
        text, problems = self.constants(language, title)
        self._write(Path(path), text.encode('ascii', 'replace'), header.MARK)
        return problems

    @staticmethod
    def _write(target: Path, data: bytes, mark: str = '') -> Path | None:
        """
        Write via a temporary file. Returns the backup copy created, or None. mark: a file that
        contains it was generated and needs no backup.
        """
        backup = None
        if target.exists() and not (mark and mark.encode() in target.read_bytes()[:400]):
            bak = target.with_name(target.name + '.bak')
            if not bak.exists():
                shutil.copy2(target, bak)
                backup = bak
        fd, tmp = tempfile.mkstemp(prefix='.' + target.name, dir=target.parent)
        try:
            with os.fdopen(fd, 'wb') as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            if target.exists():
                shutil.copymode(target, tmp)
            else:
                umask = os.umask(0)
                os.umask(umask)
                os.chmod(tmp, 0o666 & ~umask)
            os.replace(tmp, target)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        return backup

    def save(self, path: str | Path | None = None) -> Path | None:
        """Returns the backup copy created, or None. Name files and constants written by us are carried along."""
        target = Path(path or self.path).resolve()
        data = self.build()
        fresh = self.verify(data)
        moves = self.moves()
        full, changed = self.numbered_names()
        comments, new_comments = self.numbered_notes()
        elsewhere = target != self.path.resolve()
        found = [] if self.untitled else namefiles.siblings(self.path)
        names = [(p, namefiles.patch(p, moves, changed, new_comments)) for p in found] if moves or changed or new_comments or elsewhere else []
        help_file = self._help_file(target, moves, elsewhere)
        backup = self._write(target, data)
        notes = []
        if help_file is not None:
            try:
                notes.append(help_file[2])
                if help_file[1] is not None:
                    self._write(*help_file[:2])
            except OSError as e:
                notes.append(f'{help_file[0].name}: {e}')
        for p, content in names:
            to = target.with_suffix(p.suffix) if elsewhere else p
            try:
                if content is None:
                    notes.append(namefiles.failed(p))
                elif to != p or content != p.read_bytes():
                    self._write(to, content)
                    notes.append(namefiles.shortened(to, changed))
            except OSError as e:
                notes.append(f'{to.name}: {e}')
        try:
            if full and (moves or changed) and not self.names_error and all(p.suffix.lower() == '.rsm' for p in found):
                self._write(target.with_suffix('.HRD' if target.suffix.isupper() else '.hrd'), namefiles.new_hrd(full))
            if comments and not any(p.suffix.lower() == '.rso' for p in found):
                self._write(target.with_suffix('.RSO' if target.suffix.isupper() else '.rso'), namefiles.new_rso(full, comments))
            for old, language in header.find(target).items():
                notes += self.write_constants(old, language, target.name)
            import source                                      # needs this module itself
            for old, language in source.find(target).items():
                source.write(self, old, language, target.name)
        except (OSError, ValueError) as e:                     # the resource itself has been written
            notes.append(str(e))
        self.name_notes = [n for n in notes if n]
        texts = self.numbered_help()[0]
        self._settle(fresh, data, moves)
        self.path, self.untitled = Path(path or self.path), False
        self.names_path = rsc.find_names(self.path)
        self.help_path = bgh.find(self.path)
        self._help_strays = set()
        if self.help_path is not None:
            try:
                self._help_strays = set(bgh.read(self.help_path.read_bytes())) - set(texts)
            except (bgh.BghError, OSError):
                pass                                           # has been reported
        self.notify(None)
        return backup

    def _settle(self, fresh: Fresh, data: bytes, moves: namefiles.Moves) -> None:
        """
        After saving: the elements stay the same (open editors, undo history), only their positions
        and numbers are new. What was deleted is dropped.
        """
        self.names = moves.apply(self.names)
        self.saved_help_extra = self.help_extra
        for e in self.images + self.all_texts:
            if e.gone or not getattr(e, 'live', True):         # undoing in a tree may bring them back as new ones
                e.saved, e.offset, e.gone, e.saved_name, e.saved_note, e.saved_help = None, -1, False, '', '', NO_HELP
                if isinstance(e, ImageElement):
                    e.cicon_index, e.nameable = None, e.kind in ('image', 'cursor')
            elif e.state is not None:
                new = fresh.now[id(e)]
                e.offset, e.saved, e.saved_name, e.saved_note, e.saved_help = new.offset, e.state, e.name, e.note, e.help
                if isinstance(e, ImageElement):
                    e.items, e.cicon_index, e.nameable = new.items, new.cicon_index, new.nameable
                    e.sync()
                elif e.kind == 'ted':
                    e.others, e.loner = new.others, new.loner
                else:
                    e.index, e.source = new.index, new.source
                    e.sync()
        images = [e for e in self.images if e.state is not None and e.saved is not None]
        images.sort(key=lambda e: ('image' if e.kind == 'cursor' else e.kind, e.offset))       # as in _collect()
        self.images = images + [e for e in fresh.images if e.state is None]
        strings = [e for e in self.all_texts if e.kind != 'ted' and (e.saved is not None or e.state is None)]
        teds = sorted((e for e in self.all_texts if e.kind == 'ted'), key=lambda e: (not e.live, e.offset))
        for i, e in enumerate(teds):
            e.index = i
        self.all_texts = strings + teds
        count: Counter[str] = Counter()
        for e in self.images:
            e.index = count[e.kind]
            count[e.kind] += 1
        self.trees = [e for e in self.trees if not e.gone]
        for el, tree in zip(self.trees, fresh.res.trees):
            el.tree, el.index, el.saved, el.regular = tree, tree.index, el.state, is_regular(tree, fresh.res)
            el.saved_name, el.saved_note, el.saved_help = el.name, el.note, el.help
            if el.state is not None:
                for src in [o.src for o in el.in_file]:        # undo may bring deleted objects back as new ones
                    src.obj = None
                for o in el.state.objects:
                    o.src.obj = o.obj
                el.in_file = el.state.objects
                el.sync()
        self.data, self.res = data, fresh.res
        there = {id(e) for e in self.images + self.all_texts + self.trees}
        self.steps, self.undone = ([s for s in steps if id(s.el) in there] for steps in (self.steps, self.undone))
        self.relink()
