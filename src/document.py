# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
The opened resource file for editing.

Every image block (ICONBLK, CICONBLK, BITBLK), every free string and every TEDINFO is one element,
no matter how many objects refer to it. The working state lives in the element itself, that is in
the node of the tree, together with its undo history: editors hold nothing back and may be closed
at any time. The state reaches the file only with Document.save().
"""

from __future__ import annotations

import os
import shutil
import struct
import tempfile
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

import alerts
import dialogs
import mforms
import objinfo
import render
import rsc
import writer
from i18n import tr
from pixels import Pix, convert, pack, stride_of, unpack
from rsc import Bitmap, Item, Variant

ICON_WORDS = ('xchar', 'ychar', 'xicon', 'yicon', 'xtext', 'ytext', 'wtext', 'htext')
KIND_NAMES = {'icon': 'ICONBLK', 'cicon': 'CICONBLK', 'image': 'BITBLK', 'cursor': 'MFORM'}
MAX_UNDO = 200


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


@dataclass(eq=False)
class ImageElement:
    kind: str
    index: int                         # number within the category
    items: list[Item]                  # all references to the same block
    offset: int
    cicon_index: int | None = None
    name: str = ''
    error: str | None = None
    state: ImageState | None = None
    saved: ImageState | None = None
    undo: list[ImageState] = field(default_factory=list)
    redo: list[ImageState] = field(default_factory=list)
    merge_key: object = None

    @property
    def modified(self) -> bool:
        return self.state != self.saved

    @property
    def title(self) -> str:
        if self.name:
            return self.name
        text = rsc.atari_decode(self.state.props.get('text', b'')).strip() if self.state else ''
        n = f'{KIND_NAMES[self.kind]} {self.index}' if self.kind != 'cursor' else tr('Zeiger {n}', n=self.index)
        return f'{n} · {text}' if text else n

    def uses(self) -> str:
        """Which objects use the block."""
        seen = []
        for it in self.items:
            s = tr('Baum {t}, Objekt {o}', t=it.tree, o=it.obj) if it.tree is not None else it.label
            if s not in seen:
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
class TextElement:
    """Free string ('string'), alert ('alert') or TEDINFO ('ted')."""
    kind: str
    index: int                         # number of the free string, or running number of the TEDINFO
    offset: int = 0                    # position of the TEDINFO
    name: str = ''
    error: str | None = None
    state: TextState | TedState | None = None
    saved: TextState | TedState | None = None
    source: rsc.FreeString | None = None
    objects: list[rsc.Object] = field(default_factory=list)     # objects using the TEDINFO
    undo: list = field(default_factory=list)
    redo: list = field(default_factory=list)
    merge_key: object = None

    @property
    def modified(self) -> bool:
        return self.state != self.saved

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


OBJ_FIELDS = ('type', 'ext_type', 'flags', 'state', 'x', 'y', 'w', 'h')


@dataclass(frozen=True)
class TreeState:
    objects: tuple[ObjState, ...]

    def get(self, obj: int) -> ObjState | None:
        return next((o for o in self.objects if o.obj == obj), None)

    def with_obj(self, obj: int, **changes) -> TreeState:
        return TreeState(tuple(replace(o, **changes) if o.obj == obj else o for o in self.objects))


def own_objects(tree: rsc.Tree) -> list[rsc.Object]:
    """Objects of the tree, without those that belong to another one (overlapping trees)."""
    return [o for o in tree.objects if o.tree == tree.index]


def read_tree(tree: rsc.Tree) -> TreeState:
    return TreeState(tuple(ObjState(
        o.obj, *(getattr(o, k) for k in OBJ_FIELDS), spec=o.spec if o.type in objinfo.BOX_TYPES else None,
        text=o.text if o.error is None else None) for o in own_objects(tree)))


@dataclass(eq=False)
class TreeElement:
    """Object tree: a menu ('menu') or a dialog ('dialog')."""
    kind: str
    index: int                         # tree number
    tree: rsc.Tree
    name: str = ''
    error: str | None = None
    state: TreeState | None = None
    saved: TreeState | None = None
    undo: list = field(default_factory=list)
    redo: list = field(default_factory=list)
    merge_key: object = None

    @property
    def modified(self) -> bool:
        return self.state != self.saved

    @property
    def title(self) -> str:
        return self.name or tr('Baum {n}', n=self.index)

    def sync(self) -> None:
        """Transfer the working state to the objects from which the tree is drawn."""
        if self.state is None:
            return
        for o, s in zip(own_objects(self.tree), self.state.objects):
            for k in OBJ_FIELDS:
                setattr(o, k, getattr(s, k))
            if s.spec is not None:
                o.spec = s.spec
                if not o.flags & rsc.INDIRECT:
                    o.raw_spec = s.spec
            if s.text is not None:
                o.text = s.text


class Document:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.listeners: list[Callable[[ImageElement | None], None]] = []
        data = self.path.read_bytes()
        self.res = rsc.parse(data)
        self.data = data
        self.names: rsc.DefNames | None = None
        self.names_path = rsc.find_names(self.path)
        self.names_error = ''
        if self.names_path:
            try:
                self.names = rsc.parse_names(self.names_path)
            except (rsc.RscError, OSError) as e:
                self.names_error = str(e)
        self.images = self._collect(self.res)
        self.texts = self._collect_texts(self.res, data)
        self.trees = self._collect_trees(self.res)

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
            el.name = self._name(items, res)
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
                             name=self.names.strings.get(s.index, '') if self.names else '', error=s.error)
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
            el = TextElement('ted', i, offset, objects=objects)
            if self.names is not None:
                el.name = next((n for o in objects if (n := self.names.objects.get((o.tree, o.obj)))), '')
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
            el = TreeElement('menu' if dialogs.is_menu(t, self.names) else 'dialog', t.index, t,
                             (self.names.trees.get(t.index) or '') if self.names else '', t.error)
            if t.root is not None:
                el.state = el.saved = read_tree(t)
            out.append(el)
        return out

    def _name(self, items: list[Item], res: rsc.Resource) -> str:
        if self.names is None:
            return ''
        free = next((g for g in res.groups if g.kind == 'free'), None)
        for it in items:
            if it.tree is not None and self.names.objects.get((it.tree, it.obj)):
                return self.names.objects[it.tree, it.obj]
            if free and it in free.items and self.names.images.get(free.items.index(it)):
                return self.names.images[free.items.index(it)]
        return ''

    @property
    def elements(self) -> list[ImageElement | TextElement | TreeElement]:
        return self.images + self.texts + self.trees

    def of_kind(self, kind: str) -> list:
        return [e for e in self.elements if e.kind == kind]

    @property
    def modified(self) -> bool:
        return any(e.modified for e in self.elements)

    # ------------------------------------------------------------------ Editing

    def notify(self, el: ImageElement | None) -> None:
        for fn in list(self.listeners):
            fn(el)

    def edit(self, el: ImageElement, state: ImageState, merge: object = None) -> None:
        """New state. merge: the same key as last time combines both into one undo step."""
        if state == el.state:
            return
        if merge is None or merge != el.merge_key or not el.undo:
            el.undo.append(el.state)
            del el.undo[:-MAX_UNDO]
        el.redo.clear()
        el.merge_key = merge
        self._set(el, state)

    def _set(self, el: ImageElement, state: ImageState) -> None:
        el.state = state
        el.sync()
        self.notify(el)

    def undo(self, el: ImageElement) -> None:
        if el.undo:
            el.redo.append(el.state)
            el.merge_key = None
            self._set(el, el.undo.pop())

    def redo(self, el: ImageElement) -> None:
        if el.redo:
            el.undo.append(el.state)
            el.merge_key = None
            self._set(el, el.redo.pop())

    def revert(self, el: ImageElement) -> None:
        """Discard changes; can itself be undone."""
        self.edit(el, el.saved)

    # ------------------------------------------------------------------ Writing

    def build(self) -> bytes:
        """The file contents with all changes; without changes identical to the original byte for byte."""
        changed = [e for e in self.elements if e.modified]
        if not changed:
            return self.data
        return writer.apply(self.data, changed)

    def verify(self, data: bytes) -> rsc.Resource:
        """Read the result again and compare it with the working state."""
        res = rsc.parse(data)
        fresh = self._collect(res)
        ok = len(fresh) == len(self.images) and all(
            a.error is not None if b.error is not None else a.state == b.state
            or (a.kind != b.kind and a.items[0].variants[1].data.bits == b.items[0].variants[1].data.bits)
            for a, b in zip(self._sorted(fresh), self._sorted(self.images)))
        texts = self._collect_texts(res, data)
        ok = ok and len(texts) == len(self.texts) and all(
            a.state == b.state and a.index == b.index for a, b in zip(texts, self.texts))
        ok = ok and len(res.trees) == len(self.trees) and all(
            e.state is None if t.root is None else read_tree(t) == e.state for t, e in zip(res.trees, self.trees))
        if not ok:
            raise writer.WriteError(tr('Gegenprobe fehlgeschlagen: Die neu erzeugte Datei enthält nicht den '
                                       'Arbeitsstand. Es wurde nichts geschrieben.'))
        return res

    @staticmethod
    def _sorted(els: list[ImageElement]) -> list[ImageElement]:
        """BITBLKs and mouse cursors together, so that switching between the two shifts nothing."""
        group = {'icon': 0, 'cicon': 1, 'image': 2, 'cursor': 2}
        return sorted(els, key=lambda e: (e.error is not None, group[e.kind],
                                          e.cicon_index if e.cicon_index is not None else e.offset))

    def changed_on_disk(self) -> bool:
        """Has another program changed the file since it was opened or saved?"""
        try:
            return self.path.read_bytes() != self.data
        except FileNotFoundError:
            return False

    def save(self, path: str | Path | None = None) -> Path | None:
        """Write via a temporary file. Returns the backup copy created, or None."""
        target = Path(path or self.path).resolve()
        data = self.build()
        res = self.verify(data)
        backup = None
        if target.exists():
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
        # the elements stay the same (open editors, undo history), only their positions are new
        for old, new in zip(self._sorted(self.images), self._sorted(self._collect(res))):
            old.items, old.offset, old.saved = new.items, new.offset, old.state
            old.sync()
        for old, new in zip(self.texts, self._collect_texts(res, data)):
            old.offset, old.source, old.objects, old.saved = new.offset, new.source, new.objects, old.state
            old.sync()
        for el, tree in zip(self.trees, res.trees):
            el.tree, el.saved = tree, el.state
        self.data, self.res = data, res
        self.path = Path(path or self.path)
        self.notify(None)
        return backup
