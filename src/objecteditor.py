# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Editor for object trees (dialogs and menus) as a tab in the main window.

The tree is drawn as by the AES; objects are selected, moved and resized with the mouse or the
arrow keys, several of them aligned with the one clicked last, everything else is set in the side panel. As in the other editors the state belongs
to the node: every step goes straight to the element via Document.edit().
"""

from __future__ import annotations

from dataclasses import replace

from PyQt6.QtCore import QItemSelectionModel, QModelIndex, QPoint, QRect, Qt, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QIcon, QKeySequence, QPainter, QPalette, QPen
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QFormLayout, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                             QMenu, QPushButton, QScrollArea, QSpinBox, QSplitter, QStackedWidget, QToolButton, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget, QWidgetAction)

import clip
import dialogs
import extobj
import header
import objdraw
import objinfo
import palettes
import retype
import rsc
import templates
import theme
import trial
import writer
from document import Document, ImageElement, TedState, TextElement, TreeElement
from i18n import N_, tr
from objtree import (Menu, ObjState, Source, TreeState, align_keys, arrange, delete, extract, flatten, in_order, insert, is_menu, move, shape,
                     sort)
from texteditors import CharMap, GemLineEdit
from views import KEY, NameEdit, RenderedView

HANDLE = 7                             # size of a resize handle on the screen
ZOOMS = (1, 2, 3, 4, 6)
STEPS = (('char', N_('Einrasten: Zeichen')), ('half', N_('Einrasten: halbe Zeichen')), ('pixel', N_('Einrasten: Pixel')))
EDIT_TYPES = (29, 30)                  # G_FTEXT, G_FBOXTEXT
MAX_FIELD = 80                         # characters of a template the AES has room for (MAX_LEN in EmuTOS, with NUL)
FIXED_FLAGS = (rsc.INDIRECT, objdraw.LASTOB)                       # follow from the structure of the file
FL3D = ((0, N_('ohne')), (0x0200, 'FL3DIND'), (0x0400, 'FL3DBAK'), (0x0600, 'FL3DACT'))

CONTAINERS = (20, 25, 27)              # G_BOX, G_IBOX, G_BOXCHAR: new objects go inside, otherwise beside
NEW_TYPES = ((28, N_('Text (G_STRING)')), (38, N_('Text mit Kürzel rechts (G_SHORTCUT)')), (26, N_('Knopf (G_BUTTON)')), (29, N_('Eingabefeld (G_FTEXT)')),
             (21, N_('Formatierter Text (G_TEXT)')), (22, N_('Text im Kasten (G_BOXTEXT)')), None,
             (20, N_('Kasten (G_BOX)')), (25, N_('Unsichtbarer Kasten (G_IBOX)')), (27, N_('Kasten mit Zeichen (G_BOXCHAR)')),
             (24, N_('Vom Programm gezeichnet (G_USERDEF)')))
IMAGE_OBJECTS = (('image', 23, N_('Bild (G_IMAGE)')), ('icon', 31, N_('Icon (G_ICON)')), ('cicon', 33, N_('Farb-Icon (G_CICON)')))

ALIGN = (('left', 'align-horizontal-left', N_('Linke Kanten')), ('center', 'align-horizontal-center', N_('Waagerecht mittig')),
         ('right', 'align-horizontal-right', N_('Rechte Kanten')), None,
         ('top', 'align-vertical-top', N_('Obere Kanten')), ('middle', 'align-vertical-center', N_('Senkrecht mittig')),
         ('bottom', 'align-vertical-bottom', N_('Untere Kanten')), None,
         ('width', '', N_('Gleiche Breite')), ('height', '', N_('Gleiche Höhe')), None,
         ('hspace', 'distribute-horizontal', N_('Waagerecht gleichmäßig verteilen')),
         ('vspace', 'distribute-vertical', N_('Senkrecht gleichmäßig verteilen')), None,
         ('in_x', 'align-horizontal-center', N_('Waagerecht in die Mitte des Kastens')),
         ('in_y', 'align-vertical-center', N_('Senkrecht in die Mitte des Kastens')),
         ('in_w', '', N_('So breit wie der Kasten')), ('in_h', '', N_('So hoch wie der Kasten')))

SORT = (('', N_('Zeilen, von links oben')), ('l', N_('Zeilen, von rechts oben')), ('u', N_('Zeilen, von links unten')),
        ('lu', N_('Zeilen, von rechts unten')), None,
        ('c', N_('Spalten, von links oben')), ('cl', N_('Spalten, von rechts oben')), ('cu', N_('Spalten, von links unten')),
        ('clu', N_('Spalten, von rechts unten')))

Geometry = tuple[int, int, int, int]


def new_object(kind: int, doc: Document) -> ObjState:
    """A new object with sensible defaults; its position is set when it is inserted."""
    def ted(text: str, template: str = '', valid: str = '') -> object:
        t, tm, v = (rsc.from_edit(s) for s in (text, template, valid))
        return doc.new_ted(TedState(t, tm, v, font=3, fontid=0, just=0, color=0x1180, fontsize=0,
                                    thickness=1 if kind == 22 else 0, txtlen=max(len(t), tm.count(b'_')) + 1, tmplen=len(tm) + 1))

    text = tr('Neuer Text')
    o = ObjState(0, kind, 0, 0, 0, 0, 0, len(text), 1)
    changes = {
        28: lambda: dict(text=rsc.from_edit(text)),
        38: lambda: dict(text=rsc.from_edit(text + '  ^T'), w=len(text) + 6),
        26: lambda: dict(text=rsc.from_edit(tr('Knopf')), w=10, flags=objdraw.SELECTABLE),
        29: lambda: dict(ref=ted('', tr('Name: {field}', field='_' * 10), 'X' * 10), w=16, flags=objdraw.EDITABLE),
        21: lambda: dict(ref=ted(text)),
        22: lambda: dict(ref=ted(text), w=len(text) + 2),
        20: lambda: dict(spec=0x00011100, w=12, h=4),
        25: lambda: dict(spec=0x00001100, w=12, h=4),
        27: lambda: dict(spec=ord('X') << 24 | 0x00FF1100, w=2),         # with the line inside there is no room for the character
        24: lambda: dict(user=(0, 0), w=12, h=4),
    }[kind]()
    return replace(o, **changes)



def new_extended(form: extobj.Form, doc: Document) -> ObjState:
    """A new checkbox, group frame and so on."""
    o = new_object(form.types[0], doc)
    kind = form.key[2:]
    text = {'check': tr('Checkbox'), 'radio': tr('Radioknopf'), 'group': f' {tr("Gruppe")} ', 'head': tr('Überschrift'),
            'key': tr('Knopf'), 'undo': tr('Abbruch'), 'undo31': tr('Abbruch'), 'text': tr('Neuer Text')}.get(kind)
    w, h = form.size
    if kind == 'help':                                         # as usual: small letters in a box with outline and shadow
        o = replace(o, state=objdraw.OUTLINED | objdraw.SHADOWED, ref=doc.new_ted(replace(o.ref.state, text=b'HELP', font=objdraw.SMALL, just=objdraw.TE_CNTR, thickness=-1, txtlen=5)))
    if text is not None:
        o = replace(o, text=rsc.from_edit(text))
        w = w or len(text) + (3 if kind in ('check', 'radio') else 0)
    return replace(o, w=w, h=h, **extobj.with_form(o, form))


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


def grow_objects(doc: Document, el, dw: int, dh: int, mode) -> int:
    """An image has a new size: change the objects showing it by as many pixels. Returns their number."""
    count = 0
    for tree, objs in doc.shown_by(el):
        state, cells = tree.state, (mode.font.width, mode.font.height)
        for n in objs:
            w, h = objinfo.pixels(state.get(n), *cells, mode.width)[2:]
            changes = {'w': encode_width(max(1, w + dw), cells[0], mode.width)} if dw else {}
            if dh:
                changes['h'] = encode(max(1, h + dh), cells[1])
            state = state.with_obj(n, **changes)
        if state != tree.state:
            doc.edit(tree, state)
            count += len(objs)
    return count


def arranged(rects: dict[int, Geometry], ref: int, how: str) -> dict[int, tuple[float, float]]:
    """New positions on the screen: aligned with `ref`, or with equal gaps between the outermost objects."""
    if how in ('hspace', 'vspace'):
        i = int(how == 'vspace')
        row = sorted(rects, key=lambda n: (rects[n][i], rects[n][i] + rects[n][i + 2]))
        first, last = rects[row[0]], rects[row[-1]]
        at = first[i] + first[i + 2]
        gap = (last[i] - at - sum(rects[n][i + 2] for n in row[1:-1])) / (len(row) - 1)
        out = {}
        for n in row[1:-1]:
            pos = list(rects[n][:2])
            pos[i] = at + gap
            at = pos[i] + rects[n][i + 2]
            out[n] = tuple(pos)
        return out
    share = {'left': (0, None), 'center': (.5, None), 'right': (1, None),
             'top': (None, 0), 'middle': (None, .5), 'bottom': (None, 1)}[how]
    r = rects[ref]
    return {n: tuple(o[i] if f is None else r[i] + (r[i + 2] - o[i + 2]) * f for i, f in enumerate(share))
            for n, o in rects.items() if n != ref}


class BitBox(QCheckBox):
    """Can show that the selected objects differ, but a click always means on or off."""

    changed = pyqtSignal(bool)

    def __init__(self, text: str):
        super().__init__(text)
        self.stateChanged.connect(lambda _: self.checkState() != Qt.CheckState.PartiallyChecked and self.changed.emit(self.isChecked()))

    def nextCheckState(self):
        self.setChecked(self.checkState() != Qt.CheckState.Checked)

    def show_values(self, values: set[bool]):
        self.setCheckState(Qt.CheckState.PartiallyChecked if len(values) > 1
                           else Qt.CheckState.Checked if True in values else Qt.CheckState.Unchecked)


def repeated_keys(state: TreeState, kind: str) -> list[tuple[str, list[int]]]:
    """Keys that several entries of a menu or visible objects of a dialog share."""
    found: dict[bytes, list[int]] = {}
    if kind == 'menu':
        for o in state.objects:
            key = extobj.shortcut(o.text) if o.type in (objdraw.G_STRING, objdraw.G_SHORTCUT) else None
            if key and any(c > 0x20 and chr(c).isalnum() for c in key[2]):
                found.setdefault(key[2].upper(), []).append(o.obj)
    else:
        todo = [0] if state.objects else []
        while todo:
            o = state.get(todo.pop())
            if o.flags & objdraw.HIDETREE:
                continue
            todo += o.children
            seen = extobj.look(o.type, o.ext_type, o.flags, o.state, o.text)
            if seen is not None and seen.key.strip():
                found.setdefault(seen.key, []).append(o.obj)
    return [(rsc.to_edit(k), sorted(ns)) for k, ns in found.items() if len(ns) > 1]


def check_tree(state: TreeState, tree: rsc.Tree, kind: str, mode) -> list[str]:
    """Oddities that make a dialog behave unexpectedly in the AES."""
    listing = lambda ns: ', '.join(map(str, ns[:8])) + (' …' if len(ns) > 8 else '')
    out = [tr('Taste {key} mehrfach vergeben: Objekt {list}', key=k if kind == 'menu' else f'Alt+{k}', list=listing(ns))
           for k, ns in repeated_keys(state, kind)]
    if kind != 'dialog':
        return out
    size = {o.obj: objinfo.pixels(o, mode.font.width, mode.font.height, mode.width) for o in tree.objects}
    outside = []
    for parent in tree.objects:
        for c in parent.children:
            x, y, w, h = size.get(c.obj, (0, 0, 0, 0))
            if c.obj in size and (x < 0 or y < 0 or x + w > size[parent.obj][2] or y + h > size[parent.obj][3]):
                outside.append(c.obj)
    clickable = objdraw.SELECTABLE | objdraw.EDITABLE | objdraw.TOUCHEXIT
    for parent in state.objects:
        for i, c in enumerate(parent.children):
            g = state.get(c)
            seen = extobj.look(g.type, g.ext_type, g.flags, g.state, g.text)
            if seen is None or seen.kind != 'group' or c not in size:
                continue
            x, y, w, h = size[c]
            middle = {n: (size[n][0] + size[n][2] // 2, size[n][1] + size[n][3] // 2)
                      for n in parent.children[:i] if n in size and state.get(n).flags & clickable}
            covered = [n for n, (mx, my) in middle.items() if x <= mx < x + w and y <= my < y + h]
            if covered:
                out.append(tr('Gruppenrahmen {n} liegt über Objekten, die dadurch nicht anklickbar sind; er gehört in der '
                              'Reihenfolge davor: Objekt {list}', n=c, list=listing(covered)))
    if outside:
        out.append(tr('Ragt über das Elternobjekt hinaus und ist dort nicht anklickbar: Objekt {list}',
                      list=listing(sorted(outside))))
    wrong = [o.obj for o in state.objects if o.flags & objdraw.EDITABLE and o.type not in EDIT_TYPES]
    if wrong:
        out.append(tr('EDITABLE setzt G_FTEXT oder G_FBOXTEXT voraus: Objekt {list}', list=listing(wrong)))
    long = [o.obj for o in state.objects if o.type in EDIT_TYPES and isinstance(o.ref, TextElement) and o.ref.state is not None
            and max(len(o.ref.state.template), len(o.ref.state.text)) > MAX_FIELD]
    if long:
        out.append(tr('Eingabefeld mit mehr als {n} Zeichen; bei einfachen AES wie EmuTOS reicht der Speicher dafür nicht: Objekt {list}',
                      n=MAX_FIELD, list=listing(long)))
    keys = [o.obj for o in state.objects if o.type == objdraw.G_SHORTCUT]
    if keys:
        out.append(tr('G_SHORTCUT zeichnen nur AES wie MagiC und XaAES, bei anderen bleibt der Platz leer: Objekt {list}', list=listing(keys)))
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
    toggled = pyqtSignal(object)                     # click with Ctrl or Shift
    raised = pyqtSignal(object)                      # one of several selected objects was grabbed
    banded = pyqtSignal(list, bool)                  # rubber band: numbers, add to the selection?
    activated = pyqtSignal(object)                   # double click
    dragged = pyqtSignal(object, int, int, bool)     # handle (hx, hy) or None, distance in pixels, finished?
    nudged = pyqtSignal(int, int, bool)              # arrow keys: direction, resize?
    parent_wanted = pyqtSignal()
    ordered = pyqtSignal(object)                     # while sorting by hand: object clicked, None takes the last one back
    order_done = pyqtSignal(bool)                    # use it?

    def __init__(self):
        super().__init__()
        self.order: dict[int, int] | None = None     # while sorting by hand: number in the file -> place, 0 if none yet
        self.rects: dict[int, Geometry] = {}         # number in the file -> rectangle in the drawing
        self.current: int | None = None
        self.others: list[int] = []                  # selected as well
        self.ghosts: list[QRect] = []                # preview while dragging
        self.band: QRect | None = None
        self.fixed = False                           # the selected object cannot be moved (root)
        self._press: QPoint | None = None
        self._handle: tuple[int, int] | None = None
        self._moving = False
        self._banding = self._extend = False
        self._click: int | None = None               # what a click without dragging means in the end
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
        if f is None or self.others:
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
        p = QPainter(self)
        color = self.palette().highlight().color()

        def outline(r: QRect, width: int, style=Qt.PenStyle.SolidLine):
            p.setPen(QPen(QColor('white'), width + 2))
            p.drawRect(r)
            p.setPen(QPen(color, width, style))
            p.drawRect(r)

        if self.ghosts:
            for g in self.ghosts:
                outline(g, 2)
            return
        if self.order is not None:
            font = p.font()
            font.setBold(True)
            p.setFont(font)
            for n, place in self.order.items():
                if n in self.rects:
                    r = self.to_view(self.rects[n])
                    outline(r, 1, Qt.PenStyle.SolidLine if place else Qt.PenStyle.DashLine)
                    if place:
                        text = p.fontMetrics().boundingRect(str(place))
                        badge = QRect(r.left(), r.top(), max(text.width() + 8, text.height()), text.height())
                        p.fillRect(badge, color)
                        p.setPen(self.palette().highlightedText().color())
                        p.drawText(badge, Qt.AlignmentFlag.AlignCenter, str(place))
            return
        for n in self.others:
            if n in self.rects:
                outline(self.to_view(self.rects[n]), 1)
        f = self.frame()
        if f is not None:
            outline(f, 2 if self.others else 1)              # the others are aligned with the bold one
            for _, h in self.handles():
                p.fillRect(h, QColor('white'))
                p.setPen(color)
                p.drawRect(h)
        if self.band is not None:
            outline(self.band, 1, Qt.PenStyle.DashLine)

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
        if self.order is not None:
            at = self._at(event)
            key = self.r.hit(*at) if at and self.r and self.r.hit else None
            if key is not None:
                self.ordered.emit(key)
            return
        self._extend = bool(event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier))
        self._handle = None if self._extend else self.handle_at(pos)
        self._banding, self._click = self._extend, None
        if self._handle is None:
            at = self._at(event)
            key = self.r.hit(*at) if at and self.r and self.r.hit else None
            if self._extend:
                self._click = key
            elif key in self.others or self.others and key == self.current:
                self._click = key
                self.raised.emit(key)
            else:
                self.picked.emit(key)
                self._banding = key is None or self.fixed
        self._press, self._moving = pos, False

    def _cancel(self):
        self._press, self._moving, self.ghosts, self.band = None, False, [], None
        self.update()

    def _distance(self, pos: QPoint) -> tuple[int, int]:
        d = pos - self._press
        return round(d.x() / self.zoom), round(d.y() / (self.zoom * self.aspect))

    def mouseMoveEvent(self, event):
        pos = event.position().toPoint()
        if self._press is not None:
            self._moving = self._moving or (pos - self._press).manhattanLength() >= 4
            if self._moving and self._banding:
                self.band = QRect(self._press, pos).normalized()
                self.update()
            elif self._moving and not (self.fixed and self._handle is None):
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
        distance, handle, moving, band = self._distance(event.position().toPoint()), self._handle, self._moving, self.band
        self._cancel()
        if moving and self._banding:
            if band is not None:
                self.banded.emit([n for n, r in self.rects.items() if band.contains(self.to_view(r))], self._extend)
        elif moving:
            if not (self.fixed and handle is None):
                self.dragged.emit(handle, *distance, True)
        elif self._click is not None:
            (self.toggled if self._extend else self.picked).emit(self._click)

    def mouseDoubleClickEvent(self, event):
        if self.order is not None:                   # two quick clicks
            self.mousePressEvent(event)
            return
        at = self._at(event)
        key = self.r.hit(*at) if at and self.r and self.r.hit else None
        if key is not None and not event.modifiers():
            self.activated.emit(key)

    def keyPressEvent(self, event):
        if self.order is not None:
            if event.key() == Qt.Key.Key_Backspace:
                self.ordered.emit(None)
            elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape):
                self.order_done.emit(event.key() != Qt.Key.Key_Escape)
            return
        moves = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}
        if event.key() in moves and self.current is not None and self._press is None:
            resize = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            if resize or not self.fixed:
                self.nudged.emit(*moves[event.key()], resize)
        elif event.key() == Qt.Key.Key_Escape:
            if self._press is not None:
                self._cancel()
            else:
                self.parent_wanted.emit()
        else:
            super().keyPressEvent(event)


class Outline(QTreeWidget):
    """The tree as a list; objects can be dragged to another place."""

    moved = pyqtSignal(int, int, int)                # object, new parent, position there without the object itself

    def __init__(self):
        super().__init__()
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)

    def dropEvent(self, event):
        """Only report the wish; the outline follows the state of the element."""
        source, target = self.currentItem(), self.itemAt(event.position().toPoint())
        where, P = self.dropIndicatorPosition(), QAbstractItemView.DropIndicatorPosition
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()
        if source is not None and target is not None and source is not target:
            self.drop(source, target, 0 if where == P.OnItem else -1 if where == P.AboveItem else 1)

    def drop(self, source: QTreeWidgetItem, target: QTreeWidgetItem, where: int):
        """where: 0 into the target, -1 before it, 1 behind it."""
        parent = target.parent()
        if where == 0 or parent is None:
            parent, pos = target, target.childCount() if where >= 0 else 0
        else:
            pos = parent.indexOfChild(target) + (where > 0)
        if source.parent() is parent and parent.indexOfChild(source) < pos:
            pos -= 1
        self.moved.emit(source.data(0, KEY), parent.data(0, KEY), pos)


class ObjectEditor(QWidget):
    pinned = pyqtSignal()                 # first change: keep the tab
    status = pyqtSignal(str)
    opened = pyqtSignal(object)           # image or TEDINFO (element) to be edited
    selected = pyqtSignal()               # another object is selected, or it has changed
    pictures_wanted = pyqtSignal()        # Ctrl+V, but the clipboard holds no objects

    sort_numbers = True                                        # the same in all tabs
    prefix = (0, '_')                                          # see header.prefix()

    def __init__(self, doc: Document, element: TreeElement, screen):
        """screen: function returning (screen mode, palette, 3D objects)."""
        super().__init__()
        self.doc, self.element, self.screen = doc, element, screen
        self._hidden: list[Source] = []                        # left out in the drawing, only here
        self.current: int | None = None              # object number in the tree
        self._loading = False
        self._known: tuple[bytes, list[Source]] = b'', []          # what was copied here, and its objects in this tree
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
        self._build_actions(bar)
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
        self.test_button = trial.test_button(self)
        self.test_button.toggled.connect(self._test)
        bar.addWidget(self.test_button)
        lay.addLayout(bar)

        self.canvas = ObjectCanvas()
        self.canvas.status.connect(self.status)
        self.canvas.picked.connect(lambda key: self.select(self._number(key)))
        self.canvas.ordered.connect(self._order_click)
        self.canvas.order_done.connect(self.end_order)
        self._order: tuple[list[Source], list[Source]] | None = None                           # while sorting by hand: all, clicked
        self.canvas.toggled.connect(lambda key: self.toggle(self._number(key)))
        self.canvas.raised.connect(lambda key: self.select_several(self.selection(), self._number(key)))
        self.canvas.banded.connect(self._banded)
        self.canvas.activated.connect(lambda key: self.activate(self._number(key)))
        self.canvas.dragged.connect(self._dragged)
        self.canvas.nudged.connect(self._nudged)
        self.canvas.parent_wanted.connect(lambda: self.select(self.current) if self._others else self.select_parent())
        area = QScrollArea()
        area.setWidget(self.canvas)
        area.setAlignment(Qt.AlignmentFlag.AlignCenter)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setMinimumHeight(180)
        self.outline = Outline()
        self.outline.moved.connect(self.move_to)
        self.outline.setHeaderLabels([tr('Objekt|Spalte'), tr('Inhalt'), tr('Position'), tr('Größe'), tr('Flags'),
                                      tr('Status'), 'ob_spec'])
        self.outline.setAlternatingRowColors(True)
        self.outline.setFrameShape(QFrame.Shape.NoFrame)
        self.outline.setExpandsOnDoubleClick(False)
        self.outline.itemSelectionChanged.connect(self._outline_selected)
        self.outline.itemDoubleClicked.connect(lambda it: self.activate(it.data(0, KEY)))
        for w in (self.canvas, self.outline):
            w.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            w.customContextMenuRequested.connect(lambda pos, w=w: self._context_menu(w, pos))
        split = QSplitter(Qt.Orientation.Vertical)
        split.addActions([*self.actions_, *self.clip_actions, self.a_all])                        # shortcuts work here, not in the text fields beside it
        split.addWidget(area)
        split.addWidget(self.outline)
        split.setSizes([520, 260])
        split.setChildrenCollapsible(False)
        self.test_view = trial.TrialView()
        self.test_view.happened.connect(self._happened)
        self.test_result = QLabel()
        self.test_result.setWordWrap(True)
        self.test_result.setContentsMargins(12, 6, 12, 6)
        test_area = QScrollArea()
        test_area.setWidget(self.test_view)
        test_area.setAlignment(Qt.AlignmentFlag.AlignCenter)
        test_area.setFrameShape(QFrame.Shape.NoFrame)
        test_page = QWidget()
        page = QVBoxLayout(test_page)
        page.setContentsMargins(0, 0, 0, 0)
        page.addWidget(self.test_result)
        page.addWidget(test_area, 1)
        self.pages = QStackedWidget()
        self.pages.addWidget(split)
        self.pages.addWidget(test_page)
        lay.addWidget(self.pages, 1)
        self.notes = QLabel()
        self.notes.setWordWrap(True)
        self.notes.setContentsMargins(12, 6, 12, 6)
        lay.addWidget(self.notes)

        self.nodes: dict[int, QTreeWidgetItem] = {}
        self.parents: dict[int, int] = {}
        self._shown: tuple | None = None             # structure the outline was built for
        self._source: Source | None = None           # identity of the selected object while numbers change
        self._others: list[Source] = []              # selected as well; never together with the root
        self.panels = {'props': self._build_panel()}
        self.current = 0 if self.state.get(0) else None
        self.reload()

    # ------------------------------------------------------------------ Setup

    def _build_actions(self, bar):
        def action(icon: str, text: str, key, slot) -> QAction:
            a = QAction(theme.icon(icon) if icon else QIcon(), text, self)
            if key:
                a.setShortcut(QKeySequence(key))
                a.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
                a.setToolTip(f'{text} ({a.shortcut().toString(QKeySequence.SequenceFormat.NativeText)})')
            a.triggered.connect(lambda: slot())
            if icon:
                self.icons.append((a, icon))
            return a

        self.icons: list[tuple[QAction, str]] = []
        self.add_menu = QMenu(tr('Hinzufügen'), self)
        self.add_menu.aboutToShow.connect(self._fill_add_menu)
        self.a_copy = action('edit-copy', tr('Duplizieren'), 'Ctrl+D', self.duplicate)
        self.a_delete = action('edit-delete', tr('Löschen'), 'Del', self.delete)
        self.a_up = action('go-up', tr('Weiter nach vorn in der Reihenfolge'), 'Ctrl+Up', lambda: self.shift(-1))
        self.a_down = action('go-down', tr('Weiter nach hinten in der Reihenfolge'), 'Ctrl+Down', lambda: self.shift(1))
        self.actions_ = [self.a_copy, self.a_delete, self.a_up, self.a_down]
        self.clip_actions = [action('edit-cut', tr('Ausschneiden'), QKeySequence.StandardKey.Cut, self.cut),
                             action('edit-copy', tr('Kopieren'), QKeySequence.StandardKey.Copy, self.copy),
                             action('edit-paste', tr('Einfügen'), QKeySequence.StandardKey.Paste, self.paste)]
        self.a_all = action('edit-select', tr('Alles in diesem Kasten auswählen'), 'Ctrl+A', self.select_siblings)
        self.align_menu = QMenu(tr('Ausrichten'), self)
        self.align_actions: dict[str, QAction] = {}
        for entry in ALIGN:
            if entry is None:
                self.align_menu.addSeparator()
                continue
            how, icon, text = entry
            a = self.align_actions[how] = action(icon, tr(text), None, lambda h=how: self.align(h))
            self.align_menu.addAction(a)
        self.sort_menu = QMenu(tr('Sortieren'), self)
        for entry in SORT:
            if entry is None:
                self.sort_menu.addSeparator()
            else:
                self.sort_menu.addAction(tr(entry[1]), lambda how=entry[0]: self.sort(how))
        self.sort_menu.addSeparator()
        self.sort_menu.addAction(tr('Von Hand: der Reihe nach anklicken'), self.start_order)
        self.sort_menu.addSeparator()
        self.a_numbers = self.sort_menu.addAction(tr('Nummern mitändern (Reihenfolge für Tab)'))
        self.a_numbers.setCheckable(True)
        self.a_numbers.toggled.connect(lambda on: setattr(ObjectEditor, 'sort_numbers', on))
        self.sort_menu.aboutToShow.connect(lambda: self.a_numbers.setChecked(ObjectEditor.sort_numbers))
        self.view_menu = QMenu(tr('Sichtbarkeit im Editor'), self)
        self.a_hide = action('view-hidden', tr('Ausblenden'), 'Ctrl+H', self.hide_selected)
        self.a_unhide = action('view-visible', tr('Alle wieder einblenden'), 'Ctrl+Shift+H', self.unhide)
        self.a_flagged = QAction(tr('Objekte mit HIDETREE zeigen'), self)
        self.a_flagged.setCheckable(True)
        self.a_flagged.toggled.connect(lambda _: self.reload())
        self.view_menu.addActions([self.a_hide, self.a_unhide, self.a_flagged])
        self.a_fit = QAction(tr('Größe an das Bild anpassen'), self)
        self.a_fit.triggered.connect(self.fit_to_image)
        self.a_flatten = action('object-ungroup', tr('Kasten auflösen'), 'Ctrl+Shift+G', self.flatten)
        self.a_flatten.setToolTip(tr('Entfernt den Kasten, sein Inhalt bleibt an seinem Platz ({key})',
                                     key=self.a_flatten.shortcut().toString(QKeySequence.SequenceFormat.NativeText)))
        self.a_order = QAction(tr('Nach Baumreihenfolge neu nummerieren'), self)
        self.a_order.triggered.connect(lambda: self.restructure(in_order(self.state)))
        self.a_keys = action('format-justify-right', tr('Tastenkürzel ausrichten'), None, self.align_keys)
        self.a_keys.setToolTip(tr('Setzt alle Tastenkürzel der Menüs rechtsbündig untereinander'))
        self.add_button = QToolButton()
        self.add_button.setIcon(theme.icon('list-add'))
        self.add_button.setToolTip(tr('Objekt hinzufügen'))
        self.add_button.setMenu(self.add_menu)
        self.add_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        bar.addWidget(self.add_button)
        for a in self.actions_:
            b = QToolButton()
            b.setDefaultAction(a)
            bar.addWidget(b)
        self.align_button = QToolButton()
        self.align_button.setIcon(theme.icon('align-horizontal-left'))
        self.align_button.setToolTip(tr('Ausrichten im Kasten oder am zuletzt angeklickten Objekt (dicker Rahmen); weitere Objekte mit Strg + Klick auswählen'))
        self.align_button.setMenu(self.align_menu)
        self.align_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        bar.addWidget(self.align_button)
        self.sort_button = QToolButton()
        self.sort_button.setIcon(theme.icon('view-sort'))
        self.sort_button.setToolTip(tr('Nach der Lage sortieren: die gewählten Objekte oder den Inhalt des gewählten Kastens'))
        self.sort_button.setMenu(self.sort_menu)
        self.sort_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        if self.element.kind != 'menu':
            bar.addWidget(self.sort_button)
            b = QToolButton()
            b.setDefaultAction(self.a_flatten)
            bar.addWidget(b)
        else:
            b = QToolButton()
            b.setDefaultAction(self.a_keys)
            bar.addWidget(b)
        self.view_button = QToolButton()
        self.view_button.setMenu(self.view_menu)
        self.view_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        bar.addWidget(self.view_button)
        bar.addSpacing(8)

    def refresh_icons(self):
        """Follow a change between light and dark."""
        self.add_button.setIcon(theme.icon('list-add'))
        self.align_button.setIcon(theme.icon('align-horizontal-left'))
        self.sort_button.setIcon(theme.icon('view-sort'))
        self._show_view_button()
        for a, name in self.icons:
            a.setIcon(theme.icon(name))

    def _build_outline(self):
        self._shown = shape(self.state)
        self.outline.clear()
        self.nodes, self.parents = {}, {}
        if self.state.get(0) is None:
            return
        todo = [(0, self.outline.invisibleRootItem())]
        while todo:
            n, parent = todo.pop()
            it = QTreeWidgetItem(parent)
            it.setData(0, KEY, n)
            it.setFont(1, theme.gem_font())
            self.nodes[n] = it
            for c in reversed(self.state.get(n).children):
                self.parents[c] = n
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
        self.name = NameEdit()
        self.name.textEdited.connect(lambda text: self.change('name', name=text))
        self.name.editingFinished.connect(self._check_name)
        form.addRow(tr('Name'), self.name)
        self.type_box = QComboBox()
        self.type_box.activated.connect(lambda _: self.set_type(self.type_box.currentData()))
        form.addRow(tr('Typ'), self.type_box)
        self.form_box = QComboBox()
        self.form_box.setToolTip(tr('MagiC und XaAES zeichnen die MagiC-Arten selbst, sonst braucht das Programm eine Bibliothek wie MyDial oder cflib'))
        self.form_box.activated.connect(lambda _: self._set_form())
        form.addRow(tr('Art|Objekt'), self.form_box)
        self.shortcut = GemLineEdit(1)
        self.shortcut.setToolTip(tr('Dieses Zeichen des Textes wird unterstrichen; zusammen mit Alternate löst es das Objekt aus'))
        self.shortcut.textEdited.connect(self._set_shortcut)
        self.shortcut_label = QLabel(tr('Taste|Objekt'))
        form.addRow(self.shortcut_label, self.shortcut)
        self.ext_type = QSpinBox()
        self.ext_type.setRange(0, 255)
        self.ext_type.setToolTip(tr('Oberes Byte von ob_type; die Bedeutung bestimmt das Programm oder seine Bibliothek'))
        self.ext_type.valueChanged.connect(lambda v: self.change('ext_type', ext_type=v))
        form.addRow(tr('Erweiterter Typ'), self.ext_type)

        self.text = GemLineEdit()
        self.text.textEdited.connect(self._set_text)
        self.text_row = QWidget()
        row = QHBoxLayout(self.text_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.text, 1)
        row.addWidget(self._char_button(self.text))
        self.text_label = QLabel(tr('Text'))
        form.addRow(self.text_label, self.text_row)
        self.user_fields: list[tuple[QLabel, QLineEdit]] = []
        for i, (field, hint) in enumerate(zip(objinfo.USERBLK, (
                N_('Adresse der Zeichenfunktion; in der Datei meist 0, weil erst das Programm sie einträgt'),
                N_('Zahl, die die Zeichenfunktion vom AES bekommt')))):
            label, edit = QLabel(field), QLineEdit()
            edit.setToolTip(tr(hint) + '\n' + tr('Eingabe dezimal oder hexadezimal mit 0x oder $'))
            edit.textEdited.connect(lambda text, i=i: self._set_user(i, text))
            edit.editingFinished.connect(self._check_user)
            form.addRow(label, edit)
            self.user_fields.append((label, edit))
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

        self.flag_boxes = self._bit_group(lay, tr('Flags'), objinfo.FLAG_NAMES, 'flags', objinfo.MORE_FLAGS)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr('3D-Art')))
        self.threed = QComboBox()
        for v, text in FL3D:
            self.threed.addItem(tr(text) if v == 0 else text, v)
        self.threed.setToolTip(tr('FL3DIND: Anzeige-Element, FL3DBAK: Hintergrund, FL3DACT: Bedienelement'))
        self.threed.activated.connect(lambda _: self._set_bits('flags', 0x0600, self.threed.currentData()))
        row.addWidget(self.threed, 1)
        lay.addLayout(row)
        self.state_boxes = self._bit_group(lay, tr('Status'), objinfo.STATE_NAMES, 'state', objinfo.MORE_STATES)
        lay.addStretch(1)
        return w

    def _bit_group(self, lay, title: str, names, field: str, more) -> dict[int, QCheckBox]:
        """more: bits without a name, four in a row with their number."""
        box, out = QGroupBox(title), {}
        grid = QGridLayout(box)
        for bit, name in names:
            if field == 'flags' and bit in FIXED_FLAGS:
                continue
            c = BitBox(name)
            c.changed.connect(lambda on, b=bit: self._set_bits(field, b, b if on else 0))
            grid.addWidget(c, len(out) // 2, len(out) % 2)
            out[bit] = c
        rest = QGridLayout()
        rest.addWidget(QLabel(tr('Bit')), 0, 0)
        for i, (bit, name) in enumerate(more):
            c = BitBox(name)
            c.setToolTip(tr('Bit {n} ({hex}); die Bedeutung bestimmt das Programm oder seine Bibliothek', n=name, hex=f'0x{bit:04X}'))
            c.changed.connect(lambda on, b=bit: self._set_bits(field, b, b if on else 0))
            rest.addWidget(c, i // 4, 1 + i % 4)
            out[bit] = c
        grid.addLayout(rest, grid.rowCount(), 0, 1, 2)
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
        self._leave_order()
        self.title.setText(self.element.title)
        if self._source is not None:                           # the same object as before, whatever its number is now
            self.current = self.state.find(self._source)
            self._others = [s for s in self._others if self.state.find(s) is not None]
            if self.current is None and self._others:
                self.current = self.state.find(self._others.pop())
        if self.state.get(self.current) is None:
            self.current = 0 if self.state.get(0) else None
        if shape(self.state) != self._shown:
            self._loading = True
            self._build_outline()
            self._loading = False
        objs = self.objects()
        for n, it in self.nodes.items():
            o = objs.get(n)
            if o is None:
                continue
            name = self.state.get(n).name
            for col, text in enumerate((f'{n} · {objinfo.type_name(o)}' + (f' · {name}' if name else ''), objinfo.content(o),
                                        objinfo.position(o), objinfo.size(o), objinfo.flag_names(o.flags),
                                        objinfo.state_names(o.state), objinfo.details(o))):
                if it.text(col) != text:
                    it.setText(col, text)
            it.setToolTip(0, self.state.get(n).note)
        self._show_left_out()
        if not getattr(self, '_sized', False):
            self._sized = True
            for c in range(6):
                self.outline.resizeColumnToContents(c)
        self.draw()
        self._show_object()
        notes = [tr('Fehler: {text}', text=self.element.error)] if self.element.error else []
        changed = sum(tree == self.element.index for tree, _ in self.doc.moves().objects)
        if changed:
            notes.append(tr('{n} Objekte bekommen beim Speichern eine andere Nummer oder entfallen. Programme sprechen '
                            'Objekte über die Nummer an: Header-Datei neu erzeugen und Programm neu übersetzen.', n=changed))
        notes += check_tree(self.state, self.element.tree, self.element.kind, self.screen()[0])
        self.notes.setText('\n'.join('⚠ ' + n for n in notes))
        self.notes.setVisible(bool(notes))

    def draw(self):
        mode, pal, threed = self.screen()
        lay = dialogs.layout(dialogs.seen(self.element.tree, self._left_out(), self.a_flagged.isChecked()), mode, self.doc.names)
        if lay is not None:
            self.canvas.show_screen(dialogs.draw(lay, mode, threed), pal, self.zoom_box.currentData())
        self.test_button.setEnabled(lay is not None)
        if self.testing:
            if lay is None:
                self.test_button.setChecked(False)
            else:
                self._start_test()

    # ------------------------------------------------------------------ Test

    @property
    def testing(self) -> bool:
        return self.test_button.isChecked()

    def _test(self, on: bool):
        """Operate the dialog or menu instead of editing it."""
        self.pages.setCurrentIndex(int(on))
        self.step_box.setEnabled(not on)
        if on:
            self._start_test()
            self.test_view.setFocus()
        else:
            self.test_view.start(None)
            self.canvas.setFocus()
        self._show_object()

    def _start_test(self):
        """From the state of the element; every change to it, such as undo, starts the test again."""
        mode, pal, threed = self.screen()
        menu = self.element.kind == 'menu' and dialogs.menu_parts(self.element.tree) is not None
        self.test_view.start((trial.MenuBar if menu else trial.dialog)(self.element.tree, mode, threed), pal, self.zoom_box.currentData(), None if menu else self._bubble)
        self.test_result.setText(tr('Die Maus über die Titel bewegen und einen Eintrag anklicken. Das Menü selbst ändert sich nicht.') if menu else
                                 tr('Klicken und tippen wie auf dem Atari. Der Dialog selbst ändert sich dabei nicht.'))

    def _bubble(self, n: int) -> str:
        """The help text of an object, otherwise that of the dialog."""
        o = self.state.get(n)
        return self.doc.help_text(o.help if o else '') or self.doc.help_text(self.element.help[0])

    def _happened(self, r: trial.Result):
        objs = self.objects()

        def what(n: int) -> str:
            text = self.state.get(n).name or objinfo.content(objs[n]) or objinfo.type_name(objs[n])
            return f'{n} · {text}'

        self.test_result.setText(
            tr('Neben den Dialog geklickt: Das AES gibt nur einen Ton aus.') if r.kind == 'beep' else
            tr('Ecke {item}: Hiermit lässt sich der Dialog verschieben, wenn das Programm eine Bibliothek dafür benutzt.', item=what(r.obj))
            if r.kind == 'corner' else
            tr('Gesperrter Eintrag {item}: Das Programm erfährt nichts davon.', item=what(r.obj)) if r.kind == 'locked' else
            tr('Das Programm bekommt MN_SELECTED: Titel {title}, Eintrag {item}', title=what(r.title), item=what(r.obj)) if r.kind == 'item' else
            tr('form_do() liefert {value}: Doppelklick auf Objekt {item}', value=f'0x{trial.DOUBLE | r.obj:04X}', item=what(r.obj)) if r.double else
            tr('form_do() endet mit Objekt {item}', item=what(r.obj)))

    def select(self, obj: int | None):
        self._leave_order()
        self.current, self._others = obj, []
        self._show_object()

    def selection(self) -> list[int]:
        """Numbers of all selected objects, the one others are aligned with first."""
        return ([] if self.current is None else [self.current]) + [self.state.find(s) for s in self._others]

    def select_several(self, objs: list[int], first: int | None = None):
        """The root only on its own. first: the one others are aligned with."""
        objs = [n for n in dict.fromkeys(objs) if n in self.parents] or objs[:1]
        self._leave_order()
        self.current = first if first in objs else objs[0] if objs else None
        self._others = [self.state.get(n).src for n in objs if n != self.current]
        self._show_object()

    def toggle(self, obj: int | None):
        chosen = self.selection()
        if obj in chosen and len(chosen) > 1:
            self.select_several([n for n in chosen if n != obj])
        elif obj in self.parents and obj not in chosen:
            self.select_several([obj, *chosen])

    def select_siblings(self):
        parent = self.parents.get(self.current, 0)
        if self.state.get(parent) is not None and self.state.get(parent).children:
            gone = self._left_out()                            # nobody wants to delete what they do not see
            self.select_several([n for n in self.state.get(parent).children if n not in gone] or [self.current], self.current)

    # ------------------------------------------------------------------ Hiding, only in the editor

    def _left_out(self) -> set[int]:
        """Numbers of the hidden objects, without what is in them."""
        return {o.obj for o in self.state.objects if any(o.src is s for s in self._hidden)}

    def hide_selected(self):
        """To get at what lies below; the file does not change."""
        objs = [n for n in self._topmost(self.selection()) if n]
        if objs:
            parent = self.parents[objs[0]]
            self._hidden += [self.state.get(n).src for n in objs]
            self.select(parent)
            self.reload()

    def unhide(self):
        self._hidden = []
        self.reload()

    def _show_left_out(self):
        """Gray in the list, with everything in them."""
        gone = {c for n in self._left_out() for c in self.state.subtree(n)}
        gray = self.palette().brush(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text)
        for n, it in self.nodes.items():
            f = it.font(0)
            if f.italic() != (n in gone):
                f.setItalic(n in gone)
                it.setFont(0, f)
                for col in range(self.outline.columnCount()):
                    it.setForeground(col, gray) if n in gone else it.setData(col, Qt.ItemDataRole.ForegroundRole, None)
        self._show_view_button()

    def _show_view_button(self):
        n = len(self._left_out())
        self.a_unhide.setEnabled(n > 0)
        self.view_button.setIcon(theme.icon('view-hidden' if n else 'view-visible'))
        self.view_button.setToolTip(tr('{n} Objekte sind im Editor ausgeblendet', n=n) if n else tr('Objekte im Editor ausblenden oder zeigen; die Datei ändert sich nicht'))

    def _banded(self, keys: list[int], extend: bool):
        inside = self._topmost([n for n in map(self._number, keys) if n in self.parents])
        chosen = self.selection() if extend else []
        if inside:
            self.select_several(chosen + inside)

    def _outline_selected(self):
        if self._loading:
            return
        new = [n for n, it in self.nodes.items() if it.isSelected()]
        added = [n for n in new if n not in self.selection()]
        self.select_several(new or self.selection(), added[-1] if added else self.current)

    def _topmost(self, objs: list[int]) -> list[int]:
        """Without the objects that move along with another one; in the order of the outline."""
        chosen, out = set(objs), []
        for n in self.nodes:
            up = self.parents.get(n)
            while up is not None and up not in chosen:
                up = self.parents.get(up)
            if n in chosen and up is None:
                out.append(n)
        return out

    def select_parent(self):
        if self.current in self.parents:
            self.select(self.parents[self.current])

    def activate(self, obj: int | None):
        """Double click: open what the object shows, or go to its text."""
        o = self.objects().get(obj)
        if o is None:
            return
        self.select(obj)
        ref = self.state.get(obj).ref
        if ref is not None:
            self.opened.emit(ref)
        elif self.text_row.isVisibleTo(self.text_row.parentWidget()):
            self.text.setFocus()
            self.text.selectAll()

    def _show_object(self):
        o, s = self.objects().get(self.current), self.state.get(self.current) if self.current is not None else None
        self._source = s.src if s is not None else None
        self._update_actions()
        self._loading = True
        objs, chosen = self.objects(), self.selection()
        self.canvas.current = o.index if o else None
        self.canvas.others = [objs[n].index for n in chosen[1:] if n in objs]
        self.canvas.fixed = o is not None and self.current not in self.parents
        self.canvas.update()
        node = self.nodes.get(self.current)
        if self.outline.currentItem() is not node:
            self.outline.selectionModel().setCurrentIndex(self.outline.indexFromItem(node) if node else QModelIndex(),
                                                          QItemSelectionModel.SelectionFlag.NoUpdate)
        for n, it in self.nodes.items():
            if it.isSelected() != (n in chosen):
                it.setSelected(n in chosen)
        self.panels_enabled(s is not None and not self.testing)
        if s is not None:
            self._fill_panel(o, s)
            if self.testing:
                self.panels_enabled(False)
            elif self._others:
                self._fill_several(chosen)
        else:
            self.panel_title.setText(tr('Kein Objekt gewählt'))
        self._loading = False
        self.selected.emit()

    def _fill_several(self, chosen: list[int]):
        """Flags, status and colors can be set for all selected objects at once."""
        self.panel_title.setText(f'<b>{tr("{n} Objekte gewählt", n=len(chosen))}</b><br>'
                                 + tr('Änderungen gelten für alle; Farben und 3D-Art zeigt Objekt {n}.', n=self.current))
        for w in (self.name, self.type_box, self.form_box, self.shortcut, self.ext_type, self.text_row, self.open_button, self.char_row,
                  *(s for pair in self.coords.values() for s in pair), *(e for _, e in self.user_fields)):
            w.setEnabled(False)
        for boxes, field in ((self.flag_boxes, 'flags'), (self.state_boxes, 'state')):
            for bit, c in boxes.items():
                c.show_values({bool(getattr(self.state.get(n), field) & bit) for n in chosen})

    def panels_enabled(self, on: bool):
        for w in self._panel_widgets():
            w.setEnabled(on)

    def _panel_widgets(self) -> list[QWidget]:
        return [self.name, self.type_box, self.form_box, self.shortcut, self.ext_type, self.text_row, self.open_button, self.spec_box, self.threed,
                self.char_row, *(s for pair in self.coords.values() for s in pair), *self.flag_boxes.values(),
                *self.state_boxes.values(), *(e for _, e in self.user_fields)]

    def _fill_panel(self, o: rsc.Object, s: ObjState):
        self.panel_title.setText(f'<b>{tr("Objekt {n}", n=s.obj)}</b>' + (f' · {s.name}' if s.name else ''))
        self.name.prefix = header.prefix(self.element.name, *ObjectEditor.prefix)
        self.name.show_name(s.name, self.doc.name_limit)
        group = retype.choices(s) if self.element.kind != 'menu' else next((g for g in retype.SAME if s.type in g), (s.type,))
        self.type_box.clear()
        for t in group:
            self.type_box.addItem(rsc.OBJ_TYPES.get(t) or tr('Typ {n}', n=t), t)
        self.type_box.setCurrentIndex(group.index(s.type))
        self.type_box.setEnabled(len(group) > 1)
        self._fill_form(s)
        for w in (self.text_label, self.text_row):
            w.setVisible(s.text is not None)
        if s.text is not None:
            self.text.show_text(rsc.to_edit(s.text))
        for i, (label, edit) in enumerate(self.user_fields):
            label.setVisible(s.type == rsc.G_USERDEF)
            edit.setVisible(s.type == rsc.G_USERDEF)
            if objinfo.to_number(edit.text()) != (s.user or (0, 0))[i]:                      # leave alone what is being typed
                edit.setText(objinfo.number((s.user or (0, 0))[i]))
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
            c.show_values({bool(s.flags & bit)})
        self.threed.setCurrentIndex(self.threed.findData(s.flags & 0x0600))
        for bit, c in self.state_boxes.items():
            c.show_values({bool(s.state & bit)})

    def _fill_form(self, s: ObjState):
        now, choice = extobj.form_of(s), extobj.forms(s.type)
        self.form_box.clear()
        for f in choice or [extobj.NORMAL]:
            self.form_box.addItem(tr(f.title), f)
        if now is None or now not in choice and now is not extobj.NORMAL:                             # a number of the program's own
            self.form_box.addItem(tr('unbekannt'), None)
            self.form_box.setCurrentIndex(self.form_box.count() - 1)
        else:
            self.form_box.setCurrentIndex(max(0, choice.index(now) if now in choice else 0))
        self.form_box.setEnabled(len(choice) > 1)
        seen = extobj.look(s.type, s.ext_type, s.flags, s.state, s.text)
        possible = extobj.with_key(s, b'') is not None and s.text is not None
        self.shortcut.show_text(rsc.to_edit(seen.key) if seen else '')
        self.shortcut_label.setVisible(possible)
        self.shortcut.setVisible(possible)
        self.ext_type.setValue(s.ext_type)

    # ------------------------------------------------------------------ Editing

    def _set_form(self):
        form = self.form_box.currentData()
        if form is not None and self.current is not None:
            self.change(**extobj.with_form(self.state.get(self.current), form))

    def _set_shortcut(self, text: str):
        raw = self._raw(text)
        if raw is None or self.current is None:
            return
        changes = extobj.with_key(self.state.get(self.current), raw)
        if changes is None:
            self.status.emit(tr('„{c}“ kommt im Text nicht vor oder steht zu weit hinten', c=text))
            self._show_object()
        else:
            self.change(**changes)

    def change(self, merge=None, **changes):
        if self._loading or self.current is None:
            return
        self._store(self.state.with_obj(self.current, **changes), merge)

    def set_type(self, typ: int):
        """Another type for the current object; an image nothing else shows disappears with it."""
        old = self.state.get(self.current)
        if self._loading or typ == old.type or typ not in retype.choices(old):
            return
        lost = retype.loses(old, typ)
        with self.doc.together():
            new = retype.retyped(self.doc, old, typ, self.screen()[1])
            if new.type in retype.IMAGES and new.type != old.type:
                font, (w, h) = self.screen()[0].font, new.ref.state.extent()
                new = replace(new, w=encode_width(w, font.width, self.screen()[0].width), h=encode(h, font.height))
            self._store(TreeState(tuple(new if o.obj == old.obj else o for o in self.state.objects)))
            if isinstance(old.ref, ImageElement) and old.ref is not new.ref and not old.ref.nameable:
                self.doc.delete(old.ref)                       # stays if something else uses it
        if lost:
            self.status.emit(tr('Beim Umwandeln ging etwas verloren (Farben, Schrift, Maske oder Text); Rückgängig holt es zurück'))

    def _store(self, state: TreeState, merge=None):
        if state != self.state:
            self.pinned.emit()
            self.doc.edit(self.element, state, (tuple(self.selection()), merge) if merge else None)

    def _raw(self, text: str) -> bytes | None:
        try:
            return rsc.from_edit(text)
        except ValueError as e:
            self.status.emit(tr('Das Zeichen „{c}“ gibt es im Atari-Zeichensatz nicht', c=e))
            self._show_object()
            return None

    def _check_name(self):
        name = self.name.text()
        if name and self.doc.uses_of_name(name) > 1:
            self.status.emit(tr('Den Namen „{name}“ gibt es mehrfach', name=name))

    def _set_text(self, text: str):
        raw = self._raw(text)
        if raw is not None:
            self.change('text', text=raw)

    def _set_user(self, i: int, text: str):
        s, v = self.state.get(self.current) if self.current is not None else None, objinfo.to_number(text)
        if s is not None and v is not None:
            user = list(s.user or (0, 0))
            user[i] = v
            self.change(f'user{i}', user=tuple(user))

    def _check_user(self):
        """Leaving the field: show what is stored, also instead of something that is no number."""
        s = self.state.get(self.current) if self.current is not None else None
        if s is None:
            return
        for (_, edit), v in zip(self.user_fields, s.user or (0, 0)):
            if edit.isVisible() and objinfo.to_number(edit.text()) is None:
                self.status.emit(tr('„{text}“ ist keine Zahl mit höchstens 32 Bit', text=edit.text()))
            edit.setText(objinfo.number(v))

    def _set_char(self, text: str):
        raw = self._raw(text)
        if raw is not None:
            self._set_spec(0x00FFFFFF, (raw[0] if raw else 0) << 24)

    def _set_spec(self, keep: int, bits: int, merge=None):
        if not self._loading and self.current is not None:
            state = self.state
            for n in self.selection():
                spec = state.get(n).spec
                if spec is not None:
                    state = state.with_obj(n, spec=spec & keep & 0xFFFFFFFF | bits)
            self._store(state, merge)

    def _set_bits(self, field: str, mask: int, bits: int):
        if not self._loading and self.current is not None:
            state = self.state
            for n in self.selection():
                state = state.with_obj(n, **{field: getattr(state.get(n), field) & ~mask | bits})
            self._store(state)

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

    def _in_box(self, state: TreeState, objs: list[int], how: str) -> TreeState:
        """Into the middle of the box around them, several objects in their arrangement, or as large as it."""
        for parent in {self.parents[n] for n in objs}:
            chosen = [n for n in objs if self.parents[n] == parent]
            if how in 'wh':
                for n in chosen:
                    state = state.with_obj(n, **{'xy'['wh'.index(how)]: 0, how: getattr(state.get(parent), how)})
                continue
            i = 'xy'.index(how)
            rects = {n: self.geometry_of(n) for n in chosen}
            first, last = min(r[i] for r in rects.values()), max(r[i] + r[i + 2] for r in rects.values())
            step = self._steps()[i]
            by = round(((self.geometry_of(parent)[i + 2] - (last - first)) / 2 - first) / step) * step
            for n, r in rects.items():
                place = list(r)
                place[i] = max(0, r[i] + by)
                state = self._placed(state, n, tuple(place))
        return state

    def _placed(self, state: TreeState, obj: int, new: Geometry) -> TreeState:
        """New position and size in pixels; unchanged values keep their exact stored form."""
        mode, old, changes = self.screen()[0], self.geometry_of(obj), {}
        for key, a, b, cell in zip('xywh', old, new, (mode.font.width, mode.font.height) * 2):
            if a != b:
                changes[key] = encode_width(b, cell, mode.width) if key == 'w' else encode(b, cell)
        return state.with_obj(obj, **changes)

    def _move(self, dx: int, dy: int, merge=None):
        """All selected objects by the same distance."""
        state, objs = self.state, self._topmost(self.selection())
        dx, dy = self._limited(objs, dx, dy)
        for n in objs:
            x, y, w, h = self.geometry_of(n)
            state = self._placed(state, n, (x + dx, y + dy, w, h))
        self._store(state, merge)

    def start_order(self):
        """Sort by hand: several objects in one box, or everything in the selected one."""
        objs, state = self._topmost(self.selection()) or [0], self.state
        parents = {state.parent(n) for n in objs}
        if len(objs) > 1 and len(parents) == 1:
            group = [c for c in state.get(parents.pop()).children if c in objs]
        elif len(objs) == 1:
            group = list(state.get(objs[0] if state.get(objs[0]).children or not objs[0] else parents.pop()).children)
        else:
            group = []
        if len(group) < 2:
            self.status.emit(tr('Von Hand sortieren lassen sich mehrere Objekte im selben Kasten'))
            return
        self._order = [state.get(n).src for n in group], []
        self._show_order()
        self.canvas.setFocus()

    def _show_order(self):
        every, clicked = self._order
        index = {id(o.src): self.objects()[o.obj].index for o in self.state.objects}
        self.canvas.order = {index[id(s)]: clicked.index(s) + 1 if s in clicked else 0 for s in every}
        self.canvas.update()
        self.notes.setText(tr('Objekte der Reihe nach anklicken: {n} von {all}. Noch einmal klicken oder Rücktaste nimmt zurück, '
                              'Eingabetaste übernimmt (der Rest bleibt dahinter), Esc bricht ab.', n=len(clicked), all=len(every)))
        self.notes.show()

    def _order_click(self, key: int | None):
        every, clicked = self._order
        n = self._number(key)
        while n is not None and self.state.get(n).src not in every:
            n = self.parents.get(n)
        if key is None:
            clicked[-1:] = []
        elif n is not None:
            src = self.state.get(n).src
            clicked.remove(src) if src in clicked else clicked.append(src)
        if len(clicked) == len(every):
            self.end_order(True)
        else:
            self._show_order()

    def _leave_order(self):
        if self._order is not None:
            self._order = self.canvas.order = None
            self.canvas.update()

    def end_order(self, use: bool):
        every, clicked = self._order
        self._leave_order()
        if use and clicked:
            wanted = [self.state.find(s) for s in clicked + [s for s in every if s not in clicked]]
            new = arrange(self.state, wanted, self._covers(), ObjectEditor.sort_numbers)
            order = lambda state: [o.src for n in state.subtree(0) for o in [state.get(n)] if o.src in every]
            kept = order(new) != clicked + [s for s in every if s not in clicked]
            self._sorted(new)
            if kept:
                self.status.emit(tr('Sortiert; Objekte, die sich überlappen, behalten ihre Reihenfolge'))
        self.reload()

    def _covers(self):
        """Do two objects overlap, contents included?"""
        objs, mode, reach = self.objects(), self.screen()[0], {}

        def covers(a: int, b: int) -> bool:
            for n in (a, b):
                if n not in reach:
                    reach[n] = dialogs.reach(objs[n], mode)
            return dialogs.overlap(reach[a], reach[b])
        return covers

    def _sorted(self, new: TreeState):
        old = self.state
        before = {id(o.src): o.obj for o in old.objects}
        count = sum(before[id(o.src)] != o.obj for o in new.objects)
        self.restructure(new)
        self.status.emit(tr('Die Objekte stehen schon in dieser Reihenfolge') if new == old else
                         tr('Sortiert, {n} Objekte haben eine neue Nummer', n=count) if count else tr('Sortiert, alle Nummern sind geblieben'))

    def sort(self, how: str):
        """how: see SORT; what is sorted: see objtree.sort()."""
        self._sorted(sort(self.state, self._topmost(self.selection()) or [0], {n: self.geometry_of(n) for n in self.objects()}, self._covers(),
                          'c' in how, 'l' in how, 'u' in how, ObjectEditor.sort_numbers))

    def _limited(self, objs: list[int], dx: int, dy: int) -> tuple[int, int]:
        """Coordinates reach only 127 pixels to the left and up; a group must not lose its arrangement there."""
        places = [self.geometry_of(n) for n in objs]
        return max(dx, min(0, -127 - min(p[0] for p in places))), max(dy, min(0, -127 - min(p[1] for p in places)))

    def align(self, how: str):
        """The selected objects with the one clicked last."""
        state, objs = self.state, self._topmost(self.selection())
        if how.startswith('in_'):
            self._store(self._in_box(state, objs, how[-1]))
            return
        ref = self.current
        while ref not in objs:                                 # it moves along with a selected box
            ref = self.parents[ref]
        if how in ('width', 'height'):
            key = how[0]
            for n in objs:
                state = state.with_obj(n, **{key: getattr(state.get(ref), key)})
        else:
            rects = {n: (*self._origin(n), *self.geometry_of(n)[2:]) for n in objs}
            snap = self._steps() if how in ('center', 'middle', 'hspace', 'vspace') else (1, 1)
            for n, place in arranged(rects, ref, how).items():
                old, own = rects[n], self.geometry_of(n)
                new = [own[i] if place[i] == old[i] else round((own[i] + place[i] - old[i]) / snap[i]) * snap[i] for i in (0, 1)]
                state = self._placed(state, n, (*new, *own[2:]))
        self._store(state)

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
        old, moving = self.geometry_of(self.current), self._topmost(self.selection())
        if handle is None:
            step = self._limited(moving, new[0] - old[0], new[1] - old[1])
            new = (old[0] + step[0], old[1] + step[1], *old[2:])
        if finished:
            if handle is None:
                self._move(*step)
            else:
                self._store(self._placed(self.state, self.current, new))
            return
        objs = self.objects()
        rects = [self.canvas.rects[objs[n].index] for n in moving if objs[n].index in self.canvas.rects]
        if rects:
            d = [b - a for a, b in zip(old, new)]
            self.canvas.ghosts = [self.canvas.to_view(tuple(a + b for a, b in zip(r, d))) for r in rects]
            self.canvas.update()
            self.status.emit(tr('x {x}, y {y}, Breite {w}, Höhe {h} Pixel', x=new[0], y=new[1], w=new[2], h=new[3]))

    def _nudged(self, dx: int, dy: int, resize: bool):
        sx, sy = self._steps()
        if not resize:
            self._move(dx * sx, dy * sy, 'move')
            return
        state = self.state
        for n in self.selection():
            x, y, w, h = self.geometry_of(n)
            state = self._placed(state, n, (x, y, max(1, w + dx * sx), max(1, h + dy * sy)))
        self._store(state, 'size')

    # ------------------------------------------------------------------ Structure

    def menu(self) -> Menu | None:
        return Menu(self.state) if self.element.kind == 'menu' and is_menu(self.state) else None

    def _locked(self, obj: int) -> bool:
        """Objects with ob_spec behind another pointer (INDIRECT) are kept, they could not be restored."""
        return any(self.state.get(n).flags & rsc.INDIRECT for n in self.state.subtree(obj))

    def _update_actions(self):
        n, state, menu = self.current, self.state, None
        ok = self.element.regular and state.get(n) is not None and not self.testing
        several = self._topmost(self.selection())
        up = down = remove = copy = False
        if ok and self.element.kind == 'menu':
            menu = self.menu()
            ok = menu is not None
            if ok and not self._others:
                remove = menu.can_delete(n) and not self._locked(n)
                copy = menu.can_insert(n) and menu.role(n)[0] == 'item' and state.get(n).text is not None
                up, down = (menu.neighbor(n, d) is not None for d in (-1, 1))
        elif ok and self._others:
            remove = copy = not any(self._locked(c) for c in several)
        elif ok and n:
            siblings = state.get(state.parent(n)).children
            remove = copy = not self._locked(n)
            up, down = n != siblings[0], n != siblings[-1]
        self.add_button.setEnabled(ok)
        self.a_keys.setEnabled(not self.testing and self.menu() is not None)
        self.a_order.setEnabled(ok and self.element.kind != 'menu')
        self.view_button.setEnabled(not self.testing)
        self.a_hide.setEnabled(not self.testing and any(several))
        self.sort_button.setEnabled(ok and self.element.kind != 'menu')
        self.sort_menu.setEnabled(self.sort_button.isEnabled())
        self.a_flatten.setEnabled(ok and self.element.kind != 'menu' and bool(several) and all(
            c and state.get(c).children and not state.get(c).flags & rsc.INDIRECT for c in self.selection()))
        taken = self._copied()
        take = bool(taken) and not self.testing and not any(self._locked(c) for c in taken)
        put = ok
        for a, on in zip(self.clip_actions, (take and remove, take, put)):
            a.setEnabled(on)
        for a, on in zip(self.actions_, (copy, remove, up, down)):
            a.setEnabled(on)
        inside = self.element.kind != 'menu' and bool(several) and 0 not in several and not self.testing
        self.align_button.setEnabled(len(several) > 1 and not self.testing or inside)
        for how, a in self.align_actions.items():
            a.setEnabled(inside if how.startswith('in_') else len(several) > (2 if how in ('hspace', 'vspace') else 1))
        drag = self.element.regular and self.element.kind != 'menu'
        self.outline.setDragEnabled(drag)
        self.outline.setAcceptDrops(drag)
        if not self.element.regular:
            self.add_button.setToolTip(tr('Die Objekte dieses Baums liegen nicht zusammenhängend in der Datei; '
                                          'sie lassen sich nur einzeln ändern.'))

    def _fill_add_menu(self):
        m = self.add_menu
        m.clear()
        if self.element.kind == 'menu':
            menu = self.menu()
            inside = menu is not None and menu.can_insert(self.current)
            m.addAction(tr('Menüeintrag'), lambda: self.add_entry(rsc.from_edit('  ' + tr('Neuer Eintrag')))).setEnabled(inside)
            m.addAction(tr('Trennlinie'), lambda: self.add_entry(None)).setEnabled(inside)
            m.addSeparator()
            m.addAction(tr('Menü'), self.add_title).setEnabled(menu is not None)
            return
        for entry in NEW_TYPES:
            if entry is None:
                m.addSeparator()
            else:
                m.addAction(tr(entry[1]), lambda t=entry[0]: self.add(new_object(t, self.doc)))
        sub = m.addMenu(tr('Erweiterte Objekte'))
        for f in extobj.FORMS:
            if f.key == 'd-key':
                sub.addSeparator()
            sub.addAction(tr(f.title), lambda f=f: self.add(new_extended(f, self.doc)))
        sub = m.addMenu(tr('Bausteine'))
        for key, text in templates.BLOCKS:
            sub.addAction(tr(text), lambda k=key: self.add_block(k))
        m.addSeparator()
        for kind, typ, text in IMAGE_OBJECTS:
            images = [e for e in self.doc.of_kind(kind) if e.state is not None and not e.gone]
            sub = m.addMenu(tr(text))
            sub.setEnabled(bool(images))
            for e in images:
                sub.addAction(e.title, lambda e=e, t=typ: self.add_image(t, e))

    def _context_menu(self, widget, pos: QPoint):
        if widget is self.canvas:
            at = self.canvas.r and self.canvas.r.hit and self.canvas.r.hit(
                pos.x() // self.canvas.zoom, pos.y() // (self.canvas.zoom * self.canvas.aspect))
            if at is not None and self._number(at) not in self.selection():
                self.select(self._number(at))
        m = QMenu(self)
        if self.add_button.isEnabled():
            m.addMenu(self.add_menu)
        m.addActions(self.clip_actions)
        m.addSeparator()
        m.addActions([*self.actions_, self.a_all])
        if self.align_button.isEnabled():
            m.addMenu(self.align_menu)
        if any(self._extent(n) for n in self.selection()):
            self.a_fit.setEnabled(self._fitted() != self.state)
            m.addAction(self.a_fit)
        m.addSeparator()
        m.addMenu(self.view_menu)
        if self.element.kind != 'menu':
            m.addMenu(self.sort_menu)
            m.addAction(self.a_flatten)
        m.addAction(self.a_keys if self.element.kind == 'menu' else self.a_order)
        m.exec((widget.viewport() if widget is self.outline else widget).mapToGlobal(pos))

    def restructure(self, state: TreeState, select: Source | None = None, others: list[Source] = []):
        """One undo step; the selection stays on its objects or goes to `select` and `others`."""
        if state == self.state:
            return
        self.pinned.emit()
        if select is not None:
            self._source, self._others = select, list(others)
        self.doc.edit(self.element, state)

    def add(self, new: ObjState):
        """Into the selected box, or below the selected object next to it."""
        state, cur = self.state, self.state.get(self.current) or self.state.get(0)
        if cur.type in CONTAINERS or cur.obj == 0:
            parent, x, y, pos = cur.obj, 1, 1, None
        else:
            parent = state.parent(cur.obj)
            x, y = cur.x, cur.y & 0xFF00 | min(255, (cur.y & 0xFF) + max(1, cur.h & 0xFF))
            pos = state.get(parent).children.index(cur.obj) + 1
        self.restructure(insert(state, parent, [replace(new, x=x, y=y)], pos), new.src)

    def add_block(self, key: str):
        """A group of objects that belong together, below what is in the selected box or the dialog."""
        cur = self.state.get(self.current) or self.state.get(0)
        at = cur.obj if cur.type in CONTAINERS or not cur.obj else self.state.parent(cur.obj)
        state, parent, new = templates.place(self.state, at, *templates.block(self.doc, key))
        for sub in new:
            state = insert(state, parent, sub)
        self.restructure(state, new[0][0].src, [sub[0].src for sub in new[1:]])

    def align_keys(self):
        state, count = align_keys(self.state)
        self._store(state)
        self.status.emit(tr('{n} Tastenkürzel ausgerichtet', n=count) if count else tr('Die Tastenkürzel stehen schon untereinander'))

    # ------------------------------------------------------------------ Clipboard

    def _copied(self) -> list[int]:
        """What copying takes: the selected objects, of a menu entries or titles together with their boxes."""
        order, objs = self.state.subtree(0) if self.state.get(0) else [], self._topmost(self.selection())
        if self.element.kind == 'menu':
            menu = self.menu()
            if menu is None:
                return []
            whole = menu.whole(objs)
            if whole:
                return [n for i in whole for n in (menu.titles[i], menu.boxes[i])]
            if any(menu.role(n)[0] != 'item' for n in objs):
                return []
        return sorted(objs, key=order.index)

    def copy(self) -> bool:
        """The selected objects with everything below them, for this window or another one."""
        objs, state, font = self._copied(), self.state, self.screen()[0].font
        if not objs:
            return False
        menus = self.menu().whole(objs) if self.element.kind == 'menu' else []
        if any(state.get(n).broken != (None, None) for c in objs for n in state.subtree(c)):
            self.status.emit(tr('Objekte, die sich nicht lesen lassen, können nicht kopiert werden.'))
            return False
        parents = {state.parent(n) for n in objs}
        places = [(state.get(n).x, state.get(n).y) for n in objs]
        box = state.get(parents.pop() if len(parents) == 1 else 0) or state.get(0)
        if parents and not menus:                              # from several boxes: as they lie on the screen
            places = [(encode(x, font.width), encode(y, font.height)) for x, y in map(self._origin, objs)]
        try:
            mime = clip.mime([], objects=clip.bundle(state, objs, places, (box.w, box.h)), common=self.doc.common_help)
        except writer.WriteError as e:
            self.status.emit(tr('Kopieren nicht möglich: {e}', e=e))
            return False
        QApplication.clipboard().setMimeData(mime)
        self._known = bytes(mime.data(clip.MIME)), [state.get(n).src for n in objs]
        self.status.emit(tr('{n} Menüs kopiert', n=len(menus)) if menus else tr('{n} Objekte kopiert', n=len(objs)))
        return True

    def cut(self):
        if self.copy():
            self.delete()

    def paste(self):
        """
        Into the selected box, otherwise next to the selected object. What has just been copied or
        pasted here is not taken for the target: the copy goes beside it.
        """
        mime = QApplication.clipboard().mimeData()
        found = clip.from_mime(mime)
        if found is None or found.objects is None:
            self.pictures_wanted.emit()
            return
        data = bytes(mime.data(clip.MIME))
        if data != self._known[0]:
            self._known = data, []
        if self.element.kind == 'menu':
            with self.doc.together():
                (self._paste_menus if self._menus(found) else self._paste_entries)(found)
            return
        with self.doc.together():                              # images that come along
            self._paste_objects(found)

    def _paste_objects(self, found: clip.Clip):
        state, cur = self.state, self.state.get(self.current) or self.state.get(0)
        parent, pos = cur.obj, None
        if cur.obj and (cur.type not in CONTAINERS or any(cur.src is s for s in self._known[1])):
            parent = state.parent(cur.obj)
            pos = state.get(parent).children.index(cur.obj) + 1
        new = clip.paste_objects(self.doc, found)
        new = self._arranged(new[1::2] if self._menus(found) else new, parent)          # of menus the boxes, for pop-ups
        for i, sub in enumerate(new):
            state = insert(state, parent, sub, None if pos is None else pos + i)
        srcs = [sub[0].src for sub in new]
        self._known[1].extend(srcs)
        self.restructure(state, srcs[0], srcs[1:])
        self.status.emit(tr('{n} Objekte eingefügt', n=len(new)))

    def _arranged(self, new: list[list[ObjState]], parent: int) -> list[list[ObjState]]:
        """Where they were, but not exactly on top of another object and, if there is room, inside the box."""
        mode = self.screen()[0]
        font, size = mode.font, lambda o: objinfo.pixels(o, mode.font.width, mode.font.height, mode.width)
        there = {size(self.state.get(c))[:2] for c in self.state.get(parent).children}
        rects = [size(sub[0]) for sub in new]
        dx = dy = 0
        while any((x + dx, y + dy) in there for x, y, _, _ in rects):
            dx, dy = dx + font.width, dy + font.height
        _, _, w, h = size(self.state.get(parent))
        fit = lambda d, first, last, room: max(min(d, room - last), -first) if last + d > room or first + d < 0 else d
        dx = fit(dx, min(r[0] for r in rects), max(r[0] + r[2] for r in rects), w)
        dy = fit(dy, min(r[1] for r in rects), max(r[1] + r[3] for r in rects), h)
        return [[replace(sub[0], x=encode(x + dx, font.width) if dx else sub[0].x, y=encode(y + dy, font.height) if dy else sub[0].y),
                 *sub[1:]] for sub, (x, y, _, _) in zip(new, rects)]

    @staticmethod
    def _menus(found: clip.Clip) -> bool:
        """Are the copied objects whole menus, titles and boxes in turns?"""
        state = found.objects.el.state
        tops = [state.get(c) for c in state.get(0).children]
        return len(tops) % 2 == 0 and all(a.type == objdraw.G_TITLE and a.text is not None and not a.children and b.type in CONTAINERS
                                          for a, b in zip(tops[::2], tops[1::2]))

    def _paste_menus(self, found: clip.Clip):
        """Behind the menu of the selected object, or as the last ones; the menus after them make room."""
        new = clip.paste_objects(self.doc, found)
        state, at = self.state, self.state.get(self.current).src if self.state.get(self.current) else None
        srcs = []
        for (title, *_), box in zip(new[::2], new[1::2]):
            state, at = Menu(state).add_menu(state.find(at) if at else None, title, box)
            srcs.append(at)
        self.restructure(state, srcs[0], srcs[1:])
        self.status.emit(tr('{n} Menüs eingefügt', n=len(srcs)))

    def _paste_entries(self, found: clip.Clip):
        """Texts become entries of the menu behind the selected one, which takes care of places and sizes."""
        tops = found.objects.el.state
        if not self.menu().can_insert(self.current):
            self.status.emit(tr('Zum Einfügen einen Eintrag oder Titel wählen; das erste Menü gehört dem AES.'))
            return
        if any(tops.get(c).type not in (objdraw.G_STRING, objdraw.G_SHORTCUT) or tops.get(c).text is None for c in tops.get(0).children):
            self.status.emit(tr('In ein Menü lassen sich nur Texte (G_STRING) einfügen.'))
            return
        state, at, srcs = self.state, self.state.get(self.current).src, []
        for (o, *_) in clip.paste_objects(self.doc, found):
            line = o.state & objdraw.DISABLED and not o.text.strip(b'-')
            state, at = Menu(state).add_item(state.find(at), None if line else o.text)
            n = state.find(at)
            state = state.with_obj(n, type=o.type, state=o.state, name=o.name, ext_type=o.ext_type, flags=state.get(n).flags | o.flags)
            srcs.append(at)
        self.restructure(state, srcs[0])
        self.status.emit(tr('{n} Objekte eingefügt', n=len(srcs)))

    def add_image(self, typ: int, el):
        self.add(self._image_object(typ, el))

    def _image_object(self, typ: int, el) -> ObjState:
        mode, (w, h) = self.screen()[0], el.state.extent()
        return ObjState(0, typ, 0, 0, 0, 0, 0, encode_width(w, mode.font.width, mode.width), encode(h, mode.font.height), ref=el,
                        name=self.doc.free_name(el.hint, el) if el.hint and not el.users else '')

    def can_place(self) -> bool:
        return self.element.kind == 'dialog' and self.element.regular and self.state.get(0) is not None and not self.testing

    def _box_at(self, at: tuple[int, int]) -> tuple[int, Geometry]:
        """The innermost box at a pixel of the drawing, otherwise the root, and its place there."""
        key = self.canvas.r.hit(*at) if self.canvas.r and self.canvas.r.hit and min(at) >= 0 else None
        box = self._number(key) or 0
        while box and self.state.get(box).type not in CONTAINERS:
            box = self.parents[box]
        return box, self.canvas.rects[self.objects()[box].index]

    def middle(self) -> tuple[int, int]:
        """Pixel of the drawing in the middle of the selected box, or of the one around the selected object."""
        box = self.current or 0
        while box and self.state.get(box).type not in CONTAINERS:
            box = self.parents[box]
        x, y, w, h = self.canvas.rects[self.objects()[box].index]
        return x + w // 2, y + h // 2

    def room_at(self, at: tuple[int, int]) -> tuple[int, int]:
        return self._box_at(at)[1][2:]

    def place_image(self, el, at: tuple[int, int]):
        """New object for the image, centered at a pixel of the drawing, in the box found there."""
        self._place([self._image_object({kind: typ for kind, typ, _ in IMAGE_OBJECTS}[el.kind], el)], el.state.extent(), at)

    def place_layers(self, els: list, name: str, at: tuple[int, int]):
        """Bitmaps on top of each other in an invisible box, so that they stay together; the box gets the name."""
        images = [replace(self._image_object(23, el), obj=i) for i, el in enumerate(els, 1)]
        box = replace(new_object(objdraw.G_IBOX, self.doc), w=images[0].w, h=images[0].h, name=name, children=tuple(o.obj for o in images))
        self._place([box, *images], els[0].state.extent(), at)

    def _place(self, new: list[ObjState], extent: tuple[int, int], at: tuple[int, int]):
        parent, box = self._box_at(at)
        font = self.screen()[0].font
        pos = []
        for a, start, room, size, step in zip(at, box, box[2:], extent, self._steps()):
            v = round((a - start - size / 2) / step) * step
            pos.append(max(0, min(v, (room - size) // step * step)))
        new = [replace(new[0], x=encode(pos[0], font.width), y=encode(pos[1], font.height)), *new[1:]]
        self.restructure(insert(self.state, parent, new), new[0].src)

    def _extent(self, obj: int) -> tuple[int, int] | None:
        """Size of the image an object shows."""
        ref = self.state.get(obj).ref
        return ref.state.extent() if getattr(ref, 'kind', '') in ('image', 'icon', 'cicon') and ref.state is not None else None

    def _fitted(self) -> TreeState:
        state = self.state
        for n in self.selection():
            size = self._extent(n)
            if size:
                state = self._placed(state, n, (*self.geometry_of(n)[:2], *size))
        return state

    def fit_to_image(self):
        self._store(self._fitted())

    def add_entry(self, text: bytes | None):
        self.restructure(*self.menu().add_item(self.current, text))

    def add_title(self):
        self.restructure(*self.menu().add_title(self.current, rsc.from_edit(' ' + tr('Menü') + ' '),
                                                rsc.from_edit('  ' + tr('Neuer Eintrag'))))

    def duplicate(self):
        state, n = self.state, self.current
        if self.element.kind == 'menu':
            self.add_entry(state.get(n).text)
            return
        objs, down = self._topmost(self.selection()), max(1, state.get(n).h & 0xFF)
        if len(objs) > 1:                                      # below all of them, in the same arrangement
            rows = [(self._origin(c)[1], self.geometry_of(c)[3]) for c in objs]
            down = max(1, -((min(y for y, _ in rows) - max(y + h for y, h in rows)) // self.screen()[0].font.height))
        copies = {}
        for c in objs:
            new = [replace(o, ref=self.doc.new_ted(o.ref.state)) if getattr(o.ref, 'kind', '') == 'ted' else o
                   for o in extract(state, c)]                 # every field needs a TEDINFO of its own
            new[0] = replace(new[0], y=new[0].y & 0xFF00 | min(255, (new[0].y & 0xFF) + down))
            parent = state.parent(c)
            state = insert(state, parent, new, state.get(parent).children.index(c) + 1)
            copies[c] = new[0].src
        first = copies.pop(n, None) or copies.pop(objs[0])
        self.restructure(state, first, list(copies.values()))

    def delete(self):
        state, n = self.state, self.current
        if self.element.kind == 'menu':
            menu = self.menu()
            near = menu.neighbor(n, 1)
            near = menu.neighbor(n, -1) if near is None else near
            self.restructure(menu.delete(n), state.get(near).src if near is not None else None)
        else:
            objs = self._topmost(self.selection())
            parent, gone = state.get(state.parent(objs[0])).src, [state.get(c).src for c in objs]
            for src in gone:
                state = delete(state, state.find(src))
            self.restructure(state, parent)

    def flatten(self):
        """Remove the selected boxes and keep what is in them; that is selected afterwards."""
        state, font, joined = self.state, self.screen()[0].font, False
        boxes = [state.get(n).src for n in self.selection()]
        inside = [state.get(c).src for n in self.selection() for c in state.get(n).children]
        for src in boxes:
            n = state.find(src)
            parent, box = state.get(state.parent(n)), state.get(n)
            joined |= all(any(state.get(c).flags & objdraw.RBUTTON for c in group) for group in (box.children, [c for c in parent.children if c != n]))
            state = flatten(state, n, (font.width, font.height))
        inside = [src for src in inside if src not in boxes]
        self.restructure(state, inside[0], inside[1:])
        if joined:                                             # the AES switches off all others with the same parent
            self.status.emit(tr('Achtung: Radioknöpfe aus dem Kasten gehören jetzt zur selben Gruppe wie die daneben'))

    def shift(self, step: int):
        """Change places with the neighbor: drawing order in dialogs, position in menus."""
        n = self.current
        if self.element.kind == 'menu':
            self.restructure(self.menu().swap(n, step))
        else:
            parent = self.state.parent(n)
            self.restructure(move(self.state, n, parent, self.state.get(parent).children.index(n) + step))

    def _origin(self, obj: int) -> tuple[int, int]:
        x = y = 0
        while obj is not None:
            g = self.geometry_of(obj)
            x, y, obj = x + g[0], y + g[1], self.parents.get(obj)
        return x, y

    def move_to(self, obj: int, parent: int, pos: int):
        """
        Into another box or to another place in the order, with everything selected if `obj` is;
        on the screen the objects stay where they are.
        """
        state = self.state
        objs = self._topmost(self.selection()) if obj in self.selection() else [obj]
        if 0 in objs or any(parent in state.subtree(n) for n in objs):
            return
        kept = [c for c in state.get(parent).children if c != obj][:pos]
        before = next((c for c in reversed(kept) if c not in objs), None)
        font, (bx, by) = self.screen()[0].font, self._origin(parent)
        for n in objs:
            row = [c for c in state.get(parent).children if c != n]
            old, before, pos = self.state.parent(n), n, row.index(before) + 1 if before is not None else 0
            state = move(state, n, parent, pos)
            ax, ay = self._origin(old)
            if (ax, ay) != (bx, by):
                x, y = self.geometry_of(n)[:2]
                state = state.with_obj(n, x=encode(x + ax - bx, font.width), y=encode(y + ay - by, font.height))
        self.restructure(state)
