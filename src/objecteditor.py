# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Editor for object trees (dialogs and menus) as a tab in the main window.

The tree is drawn as by the AES; objects are selected, moved and resized with the mouse or the
arrow keys, everything else is set in the side panel. As in the other editors the state belongs
to the node: every step goes straight to the element via Document.edit().
"""

from __future__ import annotations

from PyQt6.QtCore import QPoint, QRect, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                             QMenu, QPushButton, QScrollArea, QSpinBox, QSplitter, QToolButton, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget, QWidgetAction)

import dialogs
import objdraw
import objinfo
import palettes
import rsc
import theme
from document import Document, ObjState, TreeElement, TreeState
from i18n import N_, tr
from texteditors import CharMap, GemLineEdit
from views import KEY, RenderedView

HANDLE = 7                             # size of a resize handle on the screen
ZOOMS = (1, 2, 3, 4, 6)
STEPS = (('char', N_('Einrasten: Zeichen')), ('half', N_('Einrasten: halbe Zeichen')), ('pixel', N_('Einrasten: Pixel')))
TYPE_GROUPS = ((20, 25, 27), (26, 28, 32), (21, 22, 29, 30))       # types sharing the meaning of ob_spec
EDIT_TYPES = (29, 30)                  # G_FTEXT, G_FBOXTEXT
FIXED_FLAGS = (rsc.INDIRECT, objdraw.LASTOB)                       # follow from the structure of the file
FL3D = ((0, N_('ohne')), (0x0200, 'FL3DIND'), (0x0400, 'FL3DBAK'), (0x0600, 'FL3DACT'))

Geometry = tuple[int, int, int, int]


def encode(px: int, cell: int) -> int:
    """Pixels -> stored coordinate: characters in the low byte, signed pixel offset in the high byte."""
    chars = max(0, min(255, px // cell))
    off = max(-127, min(128, px - chars * cell))
    return (off & 0xFF) << 8 | chars


def encode_width(px: int, cell: int, screen: int) -> int:
    """Like encode(); 80 characters would mean the full screen width (rs_obfix)."""
    v = encode(px, cell)
    if v & 0xFF == 80 and screen != 80 * cell:
        off = px - 79 * cell
        return off << 8 | 79
    return v


def check_tree(state: TreeState, tree: rsc.Tree, kind: str, mode) -> list[str]:
    """Oddities that make a dialog behave unexpectedly in the AES."""
    out = []
    if kind != 'dialog':
        return out
    size = {o.obj: objinfo.pixels(o, mode.font.width, mode.font.height, mode.width) for o in tree.objects}
    outside = []
    for parent in tree.objects:
        for c in parent.children:
            x, y, w, h = size.get(c.obj, (0, 0, 0, 0))
            if c.obj in size and (x < 0 or y < 0 or x + w > size[parent.obj][2] or y + h > size[parent.obj][3]):
                outside.append(c.obj)
    listing = lambda ns: ', '.join(map(str, ns[:8])) + (' …' if len(ns) > 8 else '')
    if outside:
        out.append(tr('Ragt über das Elternobjekt hinaus und ist dort nicht anklickbar: Objekt {list}',
                      list=listing(sorted(outside))))
    wrong = [o.obj for o in state.objects if o.flags & objdraw.EDITABLE and o.type not in EDIT_TYPES]
    if wrong:
        out.append(tr('EDITABLE setzt G_FTEXT oder G_FBOXTEXT voraus: Objekt {list}', list=listing(wrong)))
    default = [o.obj for o in state.objects if o.flags & objdraw.DEFAULT]
    if len(default) > 1:
        out.append(tr('Mehrere Objekte mit DEFAULT, die Eingabetaste löst nur eines aus: Objekt {list}',
                      list=listing(default)))
    if state.objects and not any(o.flags & (objdraw.EXIT | objdraw.TOUCHEXIT) for o in state.objects):
        out.append(tr('Kein Objekt hat EXIT oder TOUCHEXIT; form_do() ließe sich nicht beenden.'))
    return out


class ObjectCanvas(RenderedView):
    """The drawn tree with selection frame and handles."""

    picked = pyqtSignal(object)                      # object number or None
    activated = pyqtSignal(object)                   # double click
    dragged = pyqtSignal(object, int, int, bool)     # handle (hx, hy) or None, distance in pixels, finished?
    nudged = pyqtSignal(int, int, bool)              # arrow keys: direction, resize?
    parent_wanted = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.rects: dict[int, Geometry] = {}         # number in the file -> rectangle in the drawing
        self.current: int | None = None
        self.ghost: QRect | None = None              # preview while dragging
        self.fixed = False                           # the selected object cannot be moved (root)
        self._press: QPoint | None = None
        self._handle: tuple[int, int] | None = None
        self._moving = False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def show_screen(self, scr: objdraw.Screen, pal, zoom: int):
        self.rects = {o.key: objdraw.inside(r, 3) if o.state & objdraw.OUTLINED else r for r, o in scr.hits}
        self.set(scr.rendered(pal), zoom, scr.mode.aspect)

    def to_view(self, r: Geometry) -> QRect:
        zy = self.zoom * self.aspect
        return QRect(r[0] * self.zoom, r[1] * zy, r[2] * self.zoom, r[3] * zy)

    def frame(self) -> QRect | None:
        r = self.rects.get(self.current)
        return self.to_view(r) if r else None

    def handles(self) -> list[tuple[tuple[int, int], QRect]]:
        f = self.frame()
        if f is None:
            return []
        out = []
        for hx, hy in ((1, 1), (1, 0), (0, 1), (-1, -1), (1, -1), (-1, 1), (-1, 0), (0, -1)):
            if self.fixed and min(hx, hy) < 0:
                continue
            x = (f.left(), f.center().x(), f.right() + 1)[hx + 1]
            y = (f.top(), f.center().y(), f.bottom() + 1)[hy + 1]
            out.append(((hx, hy), QRect(x - HANDLE // 2, y - HANDLE // 2, HANDLE, HANDLE)))
        return out

    def paintEvent(self, event):
        super().paintEvent(event)
        f = self.ghost or self.frame()
        if f is None:
            return
        p = QPainter(self)
        color = self.palette().highlight().color()
        p.setPen(QPen(QColor('white'), 3))
        p.drawRect(f)
        p.setPen(QPen(color, 1 if self.ghost is None else 2))
        p.drawRect(f)
        if self.ghost is None:
            for _, h in self.handles():
                p.fillRect(h, QColor('white'))
                p.setPen(color)
                p.drawRect(h)

    def handle_at(self, pos: QPoint) -> tuple[int, int] | None:
        f = self.frame()
        if f is None:
            return None
        small = min(f.width(), f.height()) < 3 * HANDLE
        for h, r in self.handles():
            if r.contains(pos) and not (small and f.contains(pos) and h != (1, 1)):    # leave room to grab the object
                return h
        return None

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position().toPoint()
        self._handle = self.handle_at(pos)
        if self._handle is None:
            at = self._at(event)
            key = self.r.hit(*at) if at and self.r and self.r.hit else None
            self.picked.emit(key)
            if key is None:
                return
        self._press, self._moving = pos, False

    def _distance(self, pos: QPoint) -> tuple[int, int]:
        d = pos - self._press
        return round(d.x() / self.zoom), round(d.y() / (self.zoom * self.aspect))

    def mouseMoveEvent(self, event):
        pos = event.position().toPoint()
        if self._press is not None:
            self._moving = self._moving or (pos - self._press).manhattanLength() >= 4
            if self._moving and not (self.fixed and self._handle is None):
                self.dragged.emit(self._handle, *self._distance(pos), False)
            return
        super().mouseMoveEvent(event)
        shapes = {(1, 1): Qt.CursorShape.SizeFDiagCursor, (-1, -1): Qt.CursorShape.SizeFDiagCursor,
                  (1, -1): Qt.CursorShape.SizeBDiagCursor, (-1, 1): Qt.CursorShape.SizeBDiagCursor,
                  (1, 0): Qt.CursorShape.SizeHorCursor, (-1, 0): Qt.CursorShape.SizeHorCursor,
                  (0, 1): Qt.CursorShape.SizeVerCursor, (0, -1): Qt.CursorShape.SizeVerCursor}
        self.setCursor(shapes.get(self.handle_at(pos), Qt.CursorShape.ArrowCursor))

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self._press is None:
            return
        distance, handle, moving = self._distance(event.position().toPoint()), self._handle, self._moving
        self._press, self._moving, self.ghost = None, False, None
        if moving and not (self.fixed and handle is None):
            self.dragged.emit(handle, *distance, True)
        self.update()

    def mouseDoubleClickEvent(self, event):
        at = self._at(event)
        key = self.r.hit(*at) if at and self.r and self.r.hit else None
        if key is not None:
            self.activated.emit(key)

    def keyPressEvent(self, event):
        moves = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}
        if event.key() in moves and self.current is not None and self._press is None:
            resize = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            if resize or not self.fixed:
                self.nudged.emit(*moves[event.key()], resize)
        elif event.key() == Qt.Key.Key_Escape:
            if self._press is not None:
                self._press, self._moving, self.ghost = None, False, None
                self.update()
            else:
                self.parent_wanted.emit()
        else:
            super().keyPressEvent(event)


class ObjectEditor(QWidget):
    pinned = pyqtSignal()                 # first change: keep the tab
    status = pyqtSignal(str)
    opened = pyqtSignal(object)           # image block (Item) or object with a TEDINFO, for editing

    def __init__(self, doc: Document, element: TreeElement, screen):
        """screen: function returning (screen mode, palette, 3D objects)."""
        super().__init__()
        self.doc, self.element, self.screen = doc, element, screen
        self.current: int | None = None              # object number in the tree
        self._loading = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        bar = QHBoxLayout()
        bar.setContentsMargins(12, 8, 12, 8)
        self.title = QLabel()
        f = self.title.font()
        f.setBold(True)
        self.title.setFont(f)
        bar.addWidget(self.title, 1)
        self.step_box = QComboBox()
        for key, text in STEPS:
            self.step_box.addItem(tr(text), key)
        self.step_box.setToolTip(tr('Gilt für die Maus und die Pfeiltasten; Umschalt + Pfeiltasten ändern die Größe'))
        bar.addWidget(self.step_box)
        self.zoom_box = QComboBox()
        for z in ZOOMS:
            self.zoom_box.addItem(f'{z}×', z)
        self.zoom_box.setToolTip(tr('Vergrößerung'))
        self.zoom_box.activated.connect(lambda _: self.draw())
        bar.addWidget(self.zoom_box)
        lay.addLayout(bar)

        self.canvas = ObjectCanvas()
        self.canvas.status.connect(self.status)
        self.canvas.picked.connect(lambda key: self.select(self._number(key)))
        self.canvas.activated.connect(lambda key: self.activate(self._number(key)))
        self.canvas.dragged.connect(self._dragged)
        self.canvas.nudged.connect(self._nudged)
        self.canvas.parent_wanted.connect(self.select_parent)
        area = QScrollArea()
        area.setWidget(self.canvas)
        area.setAlignment(Qt.AlignmentFlag.AlignCenter)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setMinimumHeight(180)
        self.outline = QTreeWidget()
        self.outline.setHeaderLabels([tr('Objekt|Spalte'), tr('Inhalt'), tr('Position'), tr('Größe'), tr('Flags'),
                                      tr('Status'), 'ob_spec'])
        self.outline.setAlternatingRowColors(True)
        self.outline.setFrameShape(QFrame.Shape.NoFrame)
        self.outline.setExpandsOnDoubleClick(False)
        self.outline.currentItemChanged.connect(lambda it, _: it and not self._loading and self.select(it.data(0, KEY)))
        self.outline.itemDoubleClicked.connect(lambda it: self.activate(it.data(0, KEY)))
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(area)
        split.addWidget(self.outline)
        split.setSizes([520, 260])
        split.setChildrenCollapsible(False)
        lay.addWidget(split, 1)
        self.notes = QLabel()
        self.notes.setWordWrap(True)
        self.notes.setContentsMargins(12, 6, 12, 6)
        lay.addWidget(self.notes)

        self.nodes: dict[int, QTreeWidgetItem] = {}
        self.parents: dict[int, int] = {}
        self._build_outline()
        self.panels = {'props': self._build_panel()}
        root = element.tree.root
        self.current = root.obj if root is not None and root.tree == element.index else None
        self.reload()

    # ------------------------------------------------------------------ Setup

    def _build_outline(self):
        names = self.doc.names
        todo = [(self.element.tree.root, self.outline.invisibleRootItem())]
        while todo:
            o, parent = todo.pop()
            it = QTreeWidgetItem(parent)
            it.setData(0, KEY, o.obj)
            it.setData(0, KEY + 1, names.objects.get((o.tree, o.obj), '') if names else '')
            it.setFont(1, theme.gem_font())
            self.nodes[o.obj] = it
            for c in reversed(o.children):
                self.parents[c.obj] = o.obj
                todo.append((c, it))
        self.outline.expandAll()

    def _build_panel(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        self.panel_title = QLabel()
        self.panel_title.setWordWrap(True)
        lay.addWidget(self.panel_title)
        form = QFormLayout()
        lay.addLayout(form)
        self.type_box = QComboBox()
        self.type_box.activated.connect(lambda _: self.change(type=self.type_box.currentData()))
        form.addRow(tr('Typ'), self.type_box)

        self.text = GemLineEdit()
        self.text.textEdited.connect(self._set_text)
        self.text_row = QWidget()
        row = QHBoxLayout(self.text_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.text, 1)
        row.addWidget(self._char_button(self.text))
        self.text_label = QLabel(tr('Text'))
        form.addRow(self.text_label, self.text_row)
        self.open_button = QPushButton()
        self.open_button.clicked.connect(lambda: self.activate(self.current))
        lay.addWidget(self.open_button)

        box = QGroupBox(tr('Lage und Größe'))
        grid = QGridLayout(box)
        grid.addWidget(QLabel(tr('Zeichen|Einheit')), 0, 1)
        grid.addWidget(QLabel(tr('± Pixel')), 0, 2)
        self.coords: dict[str, tuple[QSpinBox, QSpinBox]] = {}
        for i, (key, text) in enumerate((('x', 'x'), ('y', 'y'), ('w', N_('Breite')), ('h', N_('Höhe'))), 1):
            chars, off = QSpinBox(), QSpinBox()
            chars.setRange(0, 255)
            off.setRange(-127, 128)
            for s in (chars, off):
                s.valueChanged.connect(lambda _, k=key: self._set_coord(k))
            self.coords[key] = (chars, off)
            for col, widget in enumerate((QLabel(tr(text) if len(text) > 1 else text), chars, off)):
                grid.addWidget(widget, i, col)
        lay.addWidget(box)

        self.spec_box = QGroupBox(tr('Kasten'))
        form = QFormLayout(self.spec_box)
        self.char = GemLineEdit(1)
        self.char.textEdited.connect(self._set_char)
        self.char_row = QWidget()
        row = QHBoxLayout(self.char_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.char, 1)
        row.addWidget(self._char_button(self.char))
        self.char_label = QLabel(tr('Zeichen'))
        form.addRow(self.char_label, self.char_row)
        self.thick = QSpinBox()
        self.thick.setRange(-127, 128)
        self.thick.setToolTip(tr('Positiv: nach innen, negativ: nach außen, 0: kein Rahmen'))
        self.thick.valueChanged.connect(lambda v: self._set_spec(0xFF00FFFF, (v & 0xFF) << 16, 'thick'))
        form.addRow(tr('Rahmendicke'), self.thick)
        self.colors: dict[int, QComboBox] = {}
        for text, shift in ((N_('Rahmen'), 12), (N_('Text'), 8), (N_('Füllung'), 0)):
            c = QComboBox()
            for i in range(16):
                c.addItem(f'{i} · {palettes.VDI_NAMES[i]}', i)
            c.activated.connect(lambda i, s=shift: self._set_spec(~(15 << s), i << s))
            self.colors[shift] = c
            form.addRow(tr(text), c)
        self.pattern = QComboBox()
        for i in range(8):
            self.pattern.addItem(tr('0 · leer') if i == 0 else tr('7 · voll') if i == 7 else str(i), i)
        self.pattern.activated.connect(lambda i: self._set_spec(~0x70, i << 4))
        form.addRow(tr('Muster'), self.pattern)
        self.opaque = QCheckBox(tr('Text deckend'))
        self.opaque.toggled.connect(lambda on: self._set_spec(~0x80, 0x80 if on else 0))
        form.addRow('', self.opaque)
        lay.addWidget(self.spec_box)

        self.flag_boxes = self._bit_group(lay, tr('Flags'), objinfo.FLAG_NAMES, 'flags')
        row = QHBoxLayout()
        row.addWidget(QLabel(tr('3D-Art')))
        self.threed = QComboBox()
        for v, text in FL3D:
            self.threed.addItem(tr(text) if v == 0 else text, v)
        self.threed.setToolTip(tr('FL3DIND: Anzeige-Element, FL3DBAK: Hintergrund, FL3DACT: Bedienelement'))
        self.threed.activated.connect(lambda _: self._set_bits('flags', 0x0600, self.threed.currentData()))
        row.addWidget(self.threed, 1)
        lay.addLayout(row)
        self.state_boxes = self._bit_group(lay, tr('Status'), objinfo.STATE_NAMES, 'state')
        lay.addStretch(1)
        return w

    def _bit_group(self, lay, title: str, names, field: str) -> dict[int, QCheckBox]:
        box, out = QGroupBox(title), {}
        grid = QGridLayout(box)
        for bit, name in names:
            if field == 'flags' and bit in FIXED_FLAGS:
                continue
            c = QCheckBox(name)
            c.toggled.connect(lambda on, b=bit: self._set_bits(field, b, b if on else 0))
            grid.addWidget(c, len(out) // 2, len(out) % 2)
            out[bit] = c
        lay.addWidget(box)
        return out

    def _char_button(self, target: GemLineEdit) -> QToolButton:
        b = QToolButton()
        b.setText('⇧◆')
        b.setToolTip(tr('Zeichen einfügen'))
        menu = QMenu(b)
        chars = CharMap()
        chars.chosen.connect(target.insert_char)
        chars.chosen.connect(menu.close)
        action = QWidgetAction(menu)
        action.setDefaultWidget(chars)
        menu.addAction(action)
        b.setMenu(menu)
        b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        return b

    # ------------------------------------------------------------------ Display

    @property
    def state(self) -> TreeState:
        return self.element.state

    def objects(self) -> dict[int, rsc.Object]:
        return {o.obj: o for o in self.element.tree.objects if o.tree == self.element.index}

    def _number(self, key: int | None) -> int | None:
        """Object number for the number in the file."""
        return next((n for n, o in self.objects().items() if o.index == key), None) if key is not None else None

    def reload(self):
        """Show the state of the element."""
        self.title.setText(self.element.title)
        objs = self.objects()
        for n, it in self.nodes.items():
            o = objs.get(n)
            if o is None:
                continue
            name = it.data(0, KEY + 1)
            for col, text in enumerate((f'{n} · {objinfo.type_name(o)}' + (f' · {name}' if name else ''), objinfo.content(o),
                                        objinfo.position(o), objinfo.size(o), objinfo.flag_names(o.flags),
                                        objinfo.state_names(o.state), objinfo.details(o))):
                if it.text(col) != text:
                    it.setText(col, text)
        if not getattr(self, '_sized', False):
            self._sized = True
            for c in range(6):
                self.outline.resizeColumnToContents(c)
        self.draw()
        self._show_object()
        notes = [tr('Fehler: {text}', text=self.element.error)] if self.element.error else []
        notes += check_tree(self.state, self.element.tree, self.element.kind, self.screen()[0])
        self.notes.setText('\n'.join('⚠ ' + n for n in notes))
        self.notes.setVisible(bool(notes))

    def draw(self):
        mode, pal, threed = self.screen()
        lay = dialogs.layout(self.element.tree, mode, self.doc.names)
        if lay is not None:
            self.canvas.show_screen(dialogs.draw(lay, mode, threed), pal, self.zoom_box.currentData())

    def select(self, obj: int | None):
        self.current = obj
        self._show_object()

    def select_parent(self):
        if self.current in self.parents:
            self.select(self.parents[self.current])

    def activate(self, obj: int | None):
        """Double click: open what the object shows, or go to its text."""
        o = self.objects().get(obj)
        if o is None:
            return
        self.select(obj)
        if o.item is not None and o.item.kind != 'error':
            self.opened.emit(o.item)
        elif o.ted is not None:
            self.opened.emit(o)
        elif self.text_row.isVisibleTo(self.text_row.parentWidget()):
            self.text.setFocus()
            self.text.selectAll()

    def _show_object(self):
        o, s = self.objects().get(self.current), self.state.get(self.current) if self.current is not None else None
        self._loading = True
        self.canvas.current = o.index if o else None
        self.canvas.fixed = o is not None and self.current not in self.parents
        self.canvas.update()
        node = self.nodes.get(self.current)
        if self.outline.currentItem() is not node:
            self.outline.setCurrentItem(node)
        self.panels_enabled(s is not None)
        if s is not None:
            self._fill_panel(o, s)
        else:
            self.panel_title.setText(tr('Kein Objekt gewählt'))
        self._loading = False

    def panels_enabled(self, on: bool):
        for w in self._panel_widgets():
            w.setEnabled(on)

    def _panel_widgets(self) -> list[QWidget]:
        return [self.type_box, self.text_row, self.open_button, self.spec_box, self.threed,
                *(s for pair in self.coords.values() for s in pair), *self.flag_boxes.values(), *self.state_boxes.values()]

    def _fill_panel(self, o: rsc.Object, s: ObjState):
        name = self.nodes[s.obj].data(0, KEY + 1) if s.obj in self.nodes else ''
        self.panel_title.setText(f'<b>{tr("Objekt {n}", n=s.obj)}</b>' + (f' · {name}' if name else ''))
        group = next((g for g in TYPE_GROUPS if s.type in g), (s.type,))
        self.type_box.clear()
        for t in group:
            self.type_box.addItem(rsc.OBJ_TYPES.get(t) or tr('Typ {n}', n=t), t)
        self.type_box.setCurrentIndex(group.index(s.type))
        self.type_box.setEnabled(len(group) > 1)
        for w in (self.text_label, self.text_row):
            w.setVisible(s.text is not None)
        if s.text is not None:
            self.text.show_text(rsc.to_edit(s.text))
        image = o.item is not None and o.item.kind != 'error'
        self.open_button.setVisible(image or o.ted is not None)
        self.open_button.setText(tr('Bild bearbeiten') if image else tr('Text und TEDINFO bearbeiten'))
        for key, (chars, off) in self.coords.items():
            c, p = objinfo.split_coord(getattr(s, key))
            chars.setValue(c)
            off.setValue(p)
        self.spec_box.setVisible(s.spec is not None)
        if s.spec is not None:
            for w in (self.char_label, self.char_row):
                w.setVisible(s.type == objdraw.G_BOXCHAR)
            ch = s.spec >> 24
            self.char.show_text(rsc.to_edit(bytes([ch])) if ch else '')
            th = s.spec >> 16 & 0xFF
            self.thick.setValue(th - 256 if th > 128 else th)
            pal = self.screen()[1]
            for shift, c in self.colors.items():
                for i in range(16):
                    c.setItemIcon(i, theme.color_icon(theme.vdi_rgb(pal, i)))
                c.setCurrentIndex(s.spec >> shift & 15)
            self.pattern.setCurrentIndex(s.spec >> 4 & 7)
            self.opaque.setChecked(bool(s.spec & 0x80))
        for bit, c in self.flag_boxes.items():
            c.setChecked(bool(s.flags & bit))
        self.threed.setCurrentIndex(self.threed.findData(s.flags & 0x0600))
        for bit, c in self.state_boxes.items():
            c.setChecked(bool(s.state & bit))

    # ------------------------------------------------------------------ Editing

    def change(self, merge=None, **changes):
        if self._loading or self.current is None:
            return
        state = self.state.with_obj(self.current, **changes)
        if state != self.state:
            self.pinned.emit()
            self.doc.edit(self.element, state, (self.current, merge) if merge else None)

    def _raw(self, text: str) -> bytes | None:
        try:
            return rsc.from_edit(text)
        except ValueError as e:
            self.status.emit(tr('Das Zeichen „{c}“ gibt es im Atari-Zeichensatz nicht', c=e))
            self._show_object()
            return None

    def _set_text(self, text: str):
        raw = self._raw(text)
        if raw is not None:
            self.change('text', text=raw)

    def _set_char(self, text: str):
        raw = self._raw(text)
        if raw is not None:
            self._set_spec(0x00FFFFFF, (raw[0] if raw else 0) << 24)

    def _set_spec(self, keep: int, bits: int, merge=None):
        if not self._loading and self.current is not None:
            spec = self.state.get(self.current).spec
            if spec is not None:
                self.change(merge, spec=spec & keep & 0xFFFFFFFF | bits)

    def _set_bits(self, field: str, mask: int, bits: int):
        if not self._loading and self.current is not None:
            self.change(**{field: getattr(self.state.get(self.current), field) & ~mask | bits})

    def _set_coord(self, key: str):
        chars, off = self.coords[key]
        self.change(key, **{key: (off.value() & 0xFF) << 8 | chars.value()})

    def _steps(self) -> tuple[int, int]:
        font, key = self.screen()[0].font, self.step_box.currentData()
        div = {'char': 1, 'half': 2}.get(key)
        return (font.width // div, font.height // div) if div else (1, 1)

    def geometry_of(self, obj: int) -> Geometry:
        mode = self.screen()[0]
        return objinfo.pixels(self.objects()[obj], mode.font.width, mode.font.height, mode.width)

    def set_geometry(self, new: Geometry, merge=None):
        """New position and size in pixels; unchanged values keep their exact stored form."""
        mode, old, changes = self.screen()[0], self.geometry_of(self.current), {}
        for key, a, b, cell in zip('xywh', old, new, (mode.font.width, mode.font.height) * 2):
            if a != b:
                changes[key] = encode_width(b, cell, mode.width) if key == 'w' else encode(b, cell)
        self.change(merge, **changes)

    def _snapped(self, handle, dx: int, dy: int) -> Geometry:
        x, y, w, h = self.geometry_of(self.current)
        sx, sy = self._steps()
        out = []
        for pos, size, d, step, side in ((x, w, dx, sx, handle and handle[0]), (y, h, dy, sy, handle and handle[1])):
            snap = lambda v: round(v / step) * step
            if d and side is None:
                pos = snap(pos + d)
            elif d and side > 0:
                size = max(step, snap(size + d))
            elif d and side < 0:
                new = min(snap(pos + d), pos + size - 1)
                pos, size = new, pos + size - new
            out.append((pos, size))
        return out[0][0], out[1][0], out[0][1], out[1][1]

    def _dragged(self, handle, dx: int, dy: int, finished: bool):
        if self.current is None:
            return
        new = self._snapped(handle, dx, dy)
        if finished:
            self.set_geometry(new)
            return
        old, r = self.geometry_of(self.current), self.canvas.rects.get(self.canvas.current)
        if r is not None:
            self.canvas.ghost = self.canvas.to_view((r[0] + new[0] - old[0], r[1] + new[1] - old[1],
                                                     r[2] + new[2] - old[2], r[3] + new[3] - old[3]))
            self.canvas.update()
            self.status.emit(tr('x {x}, y {y}, Breite {w}, Höhe {h} Pixel', x=new[0], y=new[1], w=new[2], h=new[3]))

    def _nudged(self, dx: int, dy: int, resize: bool):
        x, y, w, h = self.geometry_of(self.current)
        sx, sy = self._steps()
        if resize:
            self.set_geometry((x, y, max(1, w + dx * sx), max(1, h + dy * sy)), 'size')
        else:
            self.set_geometry((x + dx * sx, y + dy * sy, w, h), 'move')
