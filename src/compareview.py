# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""Comparison with another resource as a tab: list of differences, both versions side by side, taking over."""

from __future__ import annotations

from PyQt6.QtCore import QRect, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSplitter,
                             QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

import alerts
import compare
import dialogs
import rsc
import theme
from document import Document, ImageElement, TextElement, TreeElement, own_objects
from i18n import N_, tr
from views import KEY, RenderedView, title_label

STATUS = {'changed': (N_('geändert'), '#e08a00'), 'new': (N_('nur hier'), '#2e9e44'), 'missing': (N_('nur dort'), '#d0342c'),
          'same': (N_('gleich'), '#808080')}
COUNTS = (('changed', N_('{n} geändert')), ('new', N_('{n} nur hier')), ('missing', N_('{n} nur dort')), ('same', N_('{n} gleich')))
CATEGORIES = {'menu': N_('Menüs'), 'dialog': N_('Dialoge'), 'alert': N_('Alerts|Kategorie'), 'string': N_('Strings|Kategorie'),
              'icon': N_('Icons|Kategorie'), 'cicon': N_('Farb-Icons|Kategorie'), 'image': N_('Bitmaps|Kategorie'), 'cursor': N_('Mauszeiger')}
IGNORE = (('text', N_('Texte')), ('place', N_('Lage und Größe')), ('look', N_('Aussehen')), ('name', N_('Namen')), ('note', N_('Kommentare und Hilfetexte')))


class MarkedView(RenderedView):
    """A drawing with frames around what differs."""

    def __init__(self):
        super().__init__()
        self.marks: list[tuple[tuple[int, int, int, int], str, int]] = []           # rectangle, status, line in the list
        self.pixels: list[tuple[int, int]] = []
        self.current = -1

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        zx, zy = self.zoom, self.zoom * self.aspect
        c = QColor(STATUS['missing'][1])
        c.setAlpha(150)
        for x, y in self.pixels:
            p.fillRect(QRect(x * zx, y * zy, zx, zy), c)
        for (x, y, w, h), status, line in self.marks:
            color = QColor(STATUS[status][1])
            r = QRect(x * zx, y * zy, max(2, w * zx), max(2, h * zy))
            if line == self.current:
                color.setAlpha(60)
                p.fillRect(r, color)
                color.setAlpha(255)
            p.setPen(QPen(color, 3 if line == self.current else 1))
            p.drawRect(r.adjusted(0, 0, -1, -1))

    def mousePressEvent(self, event):
        x, y = event.position().x() / self.zoom, event.position().y() / (self.zoom * self.aspect)
        hits = [(w * h, line) for (a, b, w, h), _, line in self.marks if a <= x < a + w and b <= y < b + h]
        if hits:
            self.clicked.emit(min(hits)[1])


class Side(QWidget):
    """One of the two versions."""

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel()
        self.view = MarkedView()
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.TextFormat.PlainText)
        self.text.setFont(theme.gem_font())
        self.text.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        holder = QWidget()
        inner = QVBoxLayout(holder)
        inner.setContentsMargins(4, 4, 4, 4)
        inner.addWidget(self.view)
        inner.addWidget(self.text)
        inner.addStretch(1)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setWidget(holder)
        lay.addWidget(self.title)
        lay.addWidget(self.area, 1)

    def show_nothing(self, title: str, text: str = ''):
        self.title.setText(title)
        self.view.hide()
        self.text.setText(text)
        self.text.show()


class ComparisonView(QWidget):
    """The opened file on the left, the other one on the right. It follows every change of the opened file."""

    opened = pyqtSignal(object)                      # key of an element
    status = pyqtSignal(str)
    delete_wanted = pyqtSignal(object)
    reload_wanted = pyqtSignal()

    def __init__(self, doc: Document, other: Document, screen):
        """screen: () -> (screen mode, palette, 3D)"""
        super().__init__()
        self.element = None                                    # stands for no element of the tree
        self.doc, self.other, self.screen = doc, other, screen
        self.stale = True
        self.pair: compare.Pair | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 12)
        row = QHBoxLayout()
        self.title = title_label('')
        row.addWidget(self.title, 1)
        self.reload_button = QPushButton(tr('Andere Datei neu lesen'))
        self.reload_button.clicked.connect(self.reload_wanted)
        row.addWidget(self.reload_button)
        lay.addLayout(row)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr('Nicht beachten:')))
        self.ignore: dict[str, QCheckBox] = {}
        for key, text in IGNORE:
            box = self.ignore[key] = QCheckBox(tr(text))
            box.setToolTip(tr('Unterschiede dieser Art zählen nicht und bleiben beim Übernehmen, wie sie hier sind'))
            box.toggled.connect(lambda _: self.refresh())
            row.addWidget(box)
        row.addStretch(1)
        self.all = QCheckBox(tr('Auch Gleiches zeigen'))
        self.all.toggled.connect(lambda _: self._fill())
        row.addWidget(self.all)
        lay.addLayout(row)

        self.list = QTreeWidget()
        self.list.setHeaderLabels([tr('Element'), tr('Unterschied')])
        self.list.setColumnWidth(0, 200)
        self.list.currentItemChanged.connect(lambda *_: self._select())
        self.list.itemActivated.connect(lambda *_: self._open())
        self.sides = Side(), Side()
        self.details = QTreeWidget()
        self.details.setHeaderLabels([tr('Stelle'), tr('Eigenschaft'), tr('Hier'), tr('Dort')])
        self.details.setRootIsDecorated(False)
        self.details.currentItemChanged.connect(lambda *_: self._mark())
        for side in self.sides:
            side.view.clicked.connect(self._pick)
            side.view.status.connect(self.status)
        self.take_button = QPushButton(tr('Andere Fassung übernehmen'))
        self.take_button.clicked.connect(lambda: self.take())
        self.delete_button = QPushButton(tr('Hier löschen'))
        self.delete_button.clicked.connect(lambda: self.pair and self.delete_wanted.emit(self.pair.mine))
        self.open_button = QPushButton(tr('Öffnen'))
        self.open_button.clicked.connect(lambda: self._open())
        self.reason = QLabel()
        self.reason.setWordWrap(True)
        buttons = QHBoxLayout()
        for w in (self.take_button, self.delete_button, self.open_button):
            buttons.addWidget(w)
        buttons.addWidget(self.reason, 1)
        both = QSplitter()
        for side in self.sides:
            both.addWidget(side)
        right = QSplitter(Qt.Orientation.Vertical)
        right.addWidget(both)
        right.addWidget(self.details)
        right.setSizes([460, 200])
        both.setSizes([1, 1])
        for bar in ('horizontalScrollBar', 'verticalScrollBar'):                    # both show the same part
            a, b = (getattr(side.area, bar)() for side in self.sides)
            a.valueChanged.connect(b.setValue)
            b.valueChanged.connect(a.setValue)
        holder = QWidget()
        inner = QVBoxLayout(holder)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.addWidget(right, 1)
        inner.addLayout(buttons)
        split = QSplitter()
        split.addWidget(self.list)
        split.addWidget(holder)
        split.setSizes([270, 750])
        lay.addWidget(split, 1)
        doc.listeners.append(self._changed)
        self.refresh()

    def _changed(self, _):
        self.stale = True
        if self.isVisible():
            self.refresh()

    def forget(self):
        """The tab is closed."""
        if self._changed in self.doc.listeners:
            self.doc.listeners.remove(self._changed)

    def set_other(self, other: Document):
        self.other = other
        self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        if self.stale:
            self.refresh()

    def ignored(self) -> frozenset[str]:
        return frozenset(k for k, box in self.ignore.items() if box.isChecked())

    # ------------------------------------------------------------------ List

    def refresh(self):
        self.stale = False
        self.result = compare.compare(self.doc, self.other, self.ignored())
        name = self.other.path.name
        same_file = self.other.path.resolve() == self.doc.path.resolve()
        self.title.setText(tr('Vergleich mit der gespeicherten Fassung') if same_file else tr('Vergleich mit {name}', name=name))
        self.title.setToolTip(str(self.other.path))
        count = lambda s: sum(p.status == s for p in self.result.pairs)
        parts = [tr(text, n=count(s)) for s, text in COUNTS if count(s) or s == 'same']
        self.summary.setText(' · '.join(parts) + '\n' + (
            tr('Elemente oder Objekte haben verschiedene Nummern: Jede Fassung braucht ihre eigene Header-Datei.') if self.result.renumbered else
            tr('Alle Elemente und Objekte haben dieselben Nummern: Eine Header-Datei passt zu beiden.')))
        self._fill()

    def _fill(self):
        before = self.pair
        rows: dict[str, list[compare.Pair]] = {}
        for p in self.result.pairs:
            if p.status != 'same' or self.all.isChecked():
                rows.setdefault(p.kind, []).append(p)
        self.list.blockSignals(True)
        self.list.clear()
        chosen = None
        for kind, title in CATEGORIES.items():
            if kind not in rows:
                continue
            top = QTreeWidgetItem([f'{tr(title)} ({len(rows[kind])})'])
            top.setFlags(Qt.ItemFlag.ItemIsEnabled)
            f = top.font(0)
            f.setBold(True)
            top.setFont(0, f)
            self.list.addTopLevelItem(top)
            for p in rows[kind]:
                text, color = STATUS[p.status]
                n = len(p.objects)
                it = QTreeWidgetItem([(p.mine or p.theirs).title, tr(text) + (f' · {tr("{n} Objekte", n=n)}' if n else '')])
                it.setForeground(1, QColor(color))
                it.setToolTip(0, it.text(0))
                it.setData(0, KEY, p)
                top.addChild(it)
                if before is not None and (p.mine is before.mine if p.mine is not None else p.theirs is before.theirs):
                    chosen = it
            top.setExpanded(True)
        self.list.blockSignals(False)
        first = self.list.topLevelItem(0)
        chosen = chosen or (first.child(0) if first is not None else None)
        if chosen is not None:
            self.list.setCurrentItem(chosen)
        self._select()

    def _select(self):
        """Show the current element."""
        it = self.list.currentItem()
        p = self.pair = it.data(0, KEY) if it is not None else None
        self.details.blockSignals(True)
        self.details.clear()
        marks: list[tuple[int | None, int | None, str]] = []   # objects of both sides for each line
        gem = theme.gem_font()

        def line(place: str, what: str, mine: str, theirs: str, objects=(None, None), status='changed'):
            row = QTreeWidgetItem([place, what, mine, theirs])
            for i, v in ((2, mine), (3, theirs)):
                row.setToolTip(i, v)
                if v.startswith('„'):
                    row.setFont(i, gem)
            self.details.addTopLevelItem(row)
            marks.append((*objects, status))

        if p is not None:
            for c in p.changes:
                line('', c.what, c.mine, c.theirs)
            for o in p.objects:
                number = f'{o.mine if o.mine is not None else o.theirs}' + (
                    f' ↔ {o.theirs}' if None not in (o.mine, o.theirs) and o.mine != o.theirs else '')
                place = f'{number} · {o.title}'
                if o.mine is None or o.theirs is None:
                    here = o.theirs is None
                    line(place, tr('Objekt'), tr('vorhanden') if here else '–', '–' if here else tr('vorhanden'), (o.mine, o.theirs),
                         'new' if here else 'missing')
                for c in o.changes:
                    line(place, c.what, c.mine, c.theirs, (o.mine, o.theirs))
        for i, most in enumerate((210, 110, 240, 240)):
            self.details.resizeColumnToContents(i)
            self.details.setColumnWidth(i, min(most, self.details.columnWidth(i) + 8))
        self.details.setVisible(bool(marks))
        self.details.blockSignals(False)
        for i, (side, doc, name) in enumerate(zip(self.sides, (self.doc, self.other), (tr('Hier: {name}', name=self.doc.path.name),
                                                                                       tr('Dort: {name}', name=self.other.path.name)))):
            el = None if p is None else (p.mine, p.theirs)[i]
            self._draw(side, doc, name, el, [(m[i], m[2]) for m in marks])
        self._differing_pixels(p)
        self._mark()
        why = compare.why_not(p) if p is not None else ''
        if p is None:
            why = tr('Keine Unterschiede.') if not self.list.topLevelItemCount() else ''
        elif p.status in ('same', 'new'):
            why = ''
        elif p.mine is None and p.kind == 'cursor' and any(not e.gone for e in self.doc.of_kind('image')):
            why = tr('Mauszeiger sind nur in Dateien ohne Bitmaps möglich.')
        self.reason.setText(why)
        self.take_button.setVisible(p is not None and p.status in ('changed', 'missing'))
        self.take_button.setText(tr('Hierher kopieren') if p is not None and p.mine is None else tr('Andere Fassung übernehmen'))
        self.take_button.setEnabled(not why)
        self.delete_button.setVisible(p is not None and p.status == 'new')
        self.open_button.setVisible(p is not None and p.mine is not None)

    # ------------------------------------------------------------------ Pictures

    def _draw(self, side: Side, doc: Document, name: str, el, marks):
        mode, pal, threed = self.screen()
        view = side.view
        view.marks, view.pixels, view.current = [], [], -1
        if el is None:
            side.show_nothing(name, tr('– nicht vorhanden –') if self.pair else '')
            return
        side.title.setText(f'{name} · {el.title}')
        r, zoom, rects = None, 1, {}
        if el.state is None:
            side.show_nothing(side.title.text(), tr('Fehler: {text}', text=el.error))
            return
        if isinstance(el, TreeElement):
            lay = dialogs.layout(el.tree, mode, doc.names)
            if lay is not None:
                scr = dialogs.draw(lay, mode, threed)
                r = scr.rendered(pal)
                number = {o.index: s.obj for o, s in zip(own_objects(el.tree), el.state.objects)}
                rects = {number.get(o.key): box for box, o in scr.hits}
        elif isinstance(el, ImageElement):
            r = el.state.draw(el.state.best_level(mode.planes), pal, planes=mode.planes)
            zoom = max(1, min(8, 256 // max(r.w, r.h, 1))) if r else 1
        elif isinstance(el, TextElement) and alerts.is_alert(el.state.text):
            r = alerts.render(el.state.text, mode, pal, threed)[1]
        if r is None:
            side.show_nothing(side.title.text(), rsc.to_edit(el.state.text) if isinstance(el, TextElement) else '')
            return
        side.text.hide()
        view.set(r, zoom, mode.aspect)
        view.marks = [(rects[n], status, line) for line, (n, status) in enumerate(marks) if n in rects]
        view.show()

    def _differing_pixels(self, p: compare.Pair | None):
        if p is None or p.status != 'changed' or not isinstance(p.mine, ImageElement) or p.mine.state is None or p.theirs.state is None:
            return
        a, b = (s.view for s in self.sides)
        if a.r and b.r and (a.r.w, a.r.h) == (b.r.w, b.r.h) and (a.image is not None and b.image is not None):
            b.pixels = [(x, y) for y in range(a.r.h) for x in range(a.r.w) if a.image.pixel(x, y) != b.image.pixel(x, y)]
            b.update()

    def _mark(self):
        i = self.details.indexOfTopLevelItem(self.details.currentItem()) if self.details.currentItem() else -1
        for side in self.sides:
            side.view.current = i
            side.view.update()
            box = next((r for r, _, line in side.view.marks if line == i), None)
            if box is not None:
                z, zy = side.view.zoom, side.view.zoom * side.view.aspect
                at = side.view.pos()
                side.area.ensureVisible(at.x() + (box[0] + box[2] // 2) * z, at.y() + (box[1] + box[3] // 2) * zy)

    def _pick(self, line: int):
        self.details.setCurrentItem(self.details.topLevelItem(line))

    # ------------------------------------------------------------------ Taking over

    def _open(self):
        if self.pair is not None and self.pair.mine is not None:
            self.opened.emit((self.pair.mine.kind, self.pair.mine.index))

    def take(self):
        if self.pair is None or not self.take_button.isEnabled():
            return
        pair, new = self.pair, self.pair.mine is None
        with self.doc.together():
            el = compare.take(self.doc, self.other, pair, self.ignored())
        self.status.emit(tr('„{name}“ kopiert, es steht am Ende', name=el.title) if new else
                         tr('„{name}“ übernommen; „Rückgängig“ im geöffneten Element nimmt es zurück', name=el.title))
