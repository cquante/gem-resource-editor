# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""Views in the middle area: file overview, tiles, tables and single views."""

from __future__ import annotations

from PyQt6.QtCore import QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter
from PyQt6.QtWidgets import (QAbstractItemView, QFrame, QGridLayout, QHBoxLayout, QLabel, QListView, QListWidget,
                             QListWidgetItem, QPushButton, QScrollArea, QSizePolicy, QSplitter, QStackedWidget,
                             QTableWidget, QTableWidgetItem, QToolTip, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                             QWidget)

import filemap
import objinfo
import render
import rsc
import theme
from i18n import num, tr

KEY = Qt.ItemDataRole.UserRole


def title_label(text: str) -> QLabel:
    w = QLabel(text)
    f = w.font()
    f.setPointSizeF(f.pointSizeF() * 1.5)
    f.setWeight(QFont.Weight.DemiBold)
    w.setFont(f)
    w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return w


def color_of(cat: str) -> QColor:
    return QColor(f'#{filemap.CATEGORIES[cat][1]:06X}')


class FileBar(QWidget):
    """Usage of the file as a horizontal bar in the colors of the categories."""

    clicked = pyqtSignal(int)              # number of the range

    def __init__(self):
        super().__init__()
        self.map: filemap.FileMap | None = None
        self.current = -1
        self.setFixedHeight(40)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_map(self, fm: filemap.FileMap):
        self.map, self.current = fm, -1
        self.update()

    def _x(self, offset: int) -> float:
        return offset * (self.width() - 1) / max(1, self.map.size)

    def paintEvent(self, event):
        if self.map is None:
            return
        p = QPainter(self)
        h = self.height()
        for i, reg in enumerate(self.map.regions):
            x0, x1 = self._x(reg.start), self._x(reg.end)
            if reg.cat in ('unused', 'pad'):
                x1 = max(x1, x0 + 1)          # keep small gaps visible
            p.fillRect(QRectF(x0, 0 if i == self.current else 5, x1 - x0, h if i == self.current else h - 10),
                       color_of(reg.cat))

    def region_at(self, x: float) -> int:
        offset = x / max(1, self.width() - 1) * self.map.size
        return next((i for i, r in enumerate(self.map.regions) if r.start <= offset < r.end), -1)

    def mouseMoveEvent(self, event):
        i = self.region_at(event.position().x()) if self.map else -1
        if i >= 0:
            reg = self.map.regions[i]
            QToolTip.showText(event.globalPosition().toPoint(), f'{reg.name} · 0x{reg.start:04X}–0x{reg.end - 1:04X} · '
                              + tr('{n} Byte', n=num(reg.size)), self)

    def mousePressEvent(self, event):
        i = self.region_at(event.position().x()) if self.map else -1
        if i >= 0:
            self.current = i
            self.update()
            self.clicked.emit(i)


def make_table(headers: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setAlternatingRowColors(True)
    t.setShowGrid(False)
    t.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    t.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    t.horizontalHeader().setStretchLastSection(True)
    t.setFrameShape(QFrame.Shape.NoFrame)
    return t


class FileOverview(QWidget):
    """Overview of the whole file: key data, categories, usage bar, ranges and header."""

    category = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 12)
        lay.setSpacing(10)
        self.title = title_label('')
        self.facts = QLabel()
        self.facts.setWordWrap(True)
        self.facts.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.warnings = QLabel()
        self.warnings.setWordWrap(True)
        self.cards = QGridLayout()
        self.cards.setSpacing(8)
        self.bar = FileBar()
        self.bar.clicked.connect(self._region_clicked)
        self.legend = QLabel()
        self.legend.setWordWrap(True)
        self.legend.setTextFormat(Qt.TextFormat.RichText)
        self.regions = make_table([tr('Von'), tr('Bis'), tr('Byte'), tr('Art'), tr('Inhalt')])
        self.regions.currentCellChanged.connect(self._row_changed)
        self.header = make_table([tr('Feld'), tr('Wert'), tr('Bedeutung')])
        split = QSplitter()
        split.addWidget(self.regions)
        split.addWidget(self.header)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        for w in (self.title, self.facts, self.warnings):
            lay.addWidget(w)
        lay.addLayout(self.cards)
        lay.addSpacing(6)
        lay.addWidget(self.bar)
        lay.addWidget(self.legend)
        lay.addWidget(split, 1)

    def show_file(self, doc, data: bytes, categories: list[tuple[str, str, int]]):
        res = rsc.parse(data)
        self.title.setText(doc.path.name)
        fmt = [tr('großes Format mit 32-Bit-Offsets') if res.large else tr('Standardformat'), tr(res.endian)]
        if res.extended:
            fmt.append(tr('mit Farb-Icon-Erweiterung'))
        lines = [str(doc.path), ' · '.join(fmt + [tr('{n} Byte', n=num(len(data))), tr('{n} Objekte', n=num(res.object_count))])]
        if doc.names_path:
            lines.append(tr('Namen aus {name}', name=doc.names_path.name) + (f' ({doc.names_error})' if doc.names_error else ''))
        if doc.modified:
            lines.append(tr('Die Übersicht enthält die noch nicht gespeicherten Änderungen.'))
        self.facts.setText('\n'.join(lines))
        warn = list(res.warnings)
        self.warnings.setVisible(bool(warn))
        self.warnings.setText('⚠ ' + '\n⚠ '.join(warn[:4]) + (tr('\n… und {n} weitere', n=len(warn) - 4) if len(warn) > 4 else ''))

        while self.cards.count():
            w = self.cards.takeAt(0).widget()
            w.hide()
            w.deleteLater()
        for i, (key, text, count) in enumerate(categories):
            b = QPushButton(f'{count}\n{text}')
            b.setMinimumHeight(52)
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            b.setEnabled(count > 0)
            b.clicked.connect(lambda _=False, k=key: self.category.emit(k))
            self.cards.addWidget(b, 0, i)

        fm = filemap.build(res, data)
        self.bar.set_map(fm)
        parts = []
        for cat in filemap.CATEGORIES:
            total = fm.total(cat)
            if total:
                parts.append(f'<span style="color:{color_of(cat).name()}">■</span>&nbsp;{tr(filemap.CATEGORIES[cat][0])}'
                             f'&nbsp;{num(total)}'.replace(' ', ' '))
        self.legend.setText(' &nbsp;&nbsp; '.join(parts))
        t = self.regions
        t.blockSignals(True)
        t.setRowCount(len(fm.regions))
        for r, reg in enumerate(fm.regions):
            text = ', '.join(reg.labels[:6]) + (' …' if len(reg.labels) > 6 else '')
            cells = (f'0x{reg.start:04X}', f'0x{reg.end - 1:04X}', num(reg.size), '■ ' + reg.name,
                     '; '.join(x for x in (text, reg.note) if x))
            for c, v in enumerate(cells):
                it = QTableWidgetItem(v)
                if c == 3:
                    it.setForeground(color_of(reg.cat))
                if c == 4:
                    it.setToolTip('\n'.join(reg.labels[:40]) or reg.note)
                t.setItem(r, c, it)
        t.resizeColumnsToContents()
        t.setCurrentCell(-1, -1)
        t.blockSignals(False)
        rows = fm.header + fm.extension
        self.header.setRowCount(len(rows))
        for r, f in enumerate(rows):
            value = f'0x{f.value:0{2 * f.size}X}  ({num(f.value)})'
            for c, v in enumerate((f.name, value, f.meaning)):
                self.header.setItem(r, c, QTableWidgetItem(v))
        self.header.resizeColumnsToContents()

    def _region_clicked(self, i: int):
        self.regions.selectRow(i)
        self.regions.scrollToItem(self.regions.item(i, 0))

    def _row_changed(self, row: int, *_):
        self.bar.current = row
        self.bar.update()


class TileView(QListWidget):
    """Elements of a category as tiles with a preview image."""

    def __init__(self):
        super().__init__()
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setSpacing(8)
        self.setWordWrap(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)

    def fill(self, tiles: list[tuple[object, str, object]], box: QSize):
        """tiles: (key, text, function returning the image)."""
        at = self.verticalScrollBar().value()
        self.clear()
        self.setIconSize(box)
        self.setGridSize(QSize(max(box.width(), 120) + 20, box.height() + self.fontMetrics().height() * (3 if box.height() < 150 else 2) + 12))
        for key, text, draw in tiles:
            it = QListWidgetItem(theme.tile_icon(draw(), box), text)
            it.setData(KEY, key)
            it.setToolTip(text)
            it.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
            self.addItem(it)
        self.verticalScrollBar().setValue(at)


class CategoryView(QWidget):
    """Joint view of a category; a double click opens the element."""

    opened = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 12)
        self.title = title_label('')
        self.hint = QLabel(tr('Doppelklick öffnet ein Element.'))
        self.tiles = TileView()
        self.table = make_table(['', '', ''])
        self.stack = QStackedWidget()
        self.stack.addWidget(self.tiles)
        self.stack.addWidget(self.table)
        for w in (self.title, self.hint):
            lay.addWidget(w)
        lay.addWidget(self.stack, 1)
        self.tiles.itemActivated.connect(lambda it: self.opened.emit(it.data(KEY)))
        self.table.cellActivated.connect(lambda r, c: self.opened.emit(self.table.item(r, 0).data(KEY)))

    def show_tiles(self, title: str, tiles, box: QSize):
        self.title.setText(title)
        self.hint.setText(tr('Doppelklick öffnet ein Element.') if tiles else tr('Diese Kategorie ist leer.'))
        self.tiles.fill(tiles, box)
        self.stack.setCurrentWidget(self.tiles)

    def show_table(self, title: str, headers: list[str], rows: list[tuple[object, list[str]]], gem_columns=()):
        self.title.setText(title)
        self.hint.setText(tr('Doppelklick öffnet ein Element.') if rows else tr('Diese Kategorie ist leer.'))
        t = self.table
        t.setColumnCount(len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.setRowCount(len(rows))
        font = theme.gem_font()
        for r, (key, cells) in enumerate(rows):
            for c, v in enumerate(cells):
                it = QTableWidgetItem(v)
                it.setData(KEY, key)
                if c in gem_columns:
                    it.setFont(font)
                t.setItem(r, c, it)
        t.resizeColumnsToContents()
        t.resizeRowsToContents()
        self.stack.setCurrentWidget(t)


class RenderedView(QWidget):
    """A drawing at pixel size × zoom; reports the description and the clicked object."""

    status = pyqtSignal(str)
    clicked = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self.r: render.Rendered | None = None
        self.image = None
        self.zoom, self.aspect = 1, 1
        self.setMouseTracking(True)

    def set(self, r: render.Rendered, zoom: int, aspect: int):
        self.r, self.image, self.zoom, self.aspect = r, theme.to_qimage(r), zoom, aspect
        self.setFixedSize(r.w * zoom, r.h * zoom * aspect)
        self.update()

    def paintEvent(self, event):
        if self.image is not None:
            p = QPainter(self)
            theme.paint_checker(p, self.rect())
            p.drawImage(QRect(0, 0, self.width(), self.height()), self.image)

    def _at(self, event):
        x, y = int(event.position().x()) // self.zoom, int(event.position().y()) // (self.zoom * self.aspect)
        return (x, y) if self.r and 0 <= x < self.r.w and 0 <= y < self.r.h else None

    def mouseMoveEvent(self, event):
        at = self._at(event)
        self.status.emit(self.r.describe(*at) if at else '')

    def leaveEvent(self, event):
        self.status.emit('')

    def mousePressEvent(self, event):
        at = self._at(event)
        if at and self.r.hit is not None and self.r.hit(*at) is not None:
            self.clicked.emit(self.r.hit(*at))


class DetailView(QWidget):
    """Single view for everything without an editor yet: drawing, object list, values."""

    status = pyqtSignal(str)
    opened = pyqtSignal(object)            # image block (Item) or object with a TEDINFO, for editing

    def __init__(self, note: str):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 12)
        self.title = title_label('')
        lay.addWidget(self.title)
        self.note = QLabel(note)
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        self.split = QSplitter(Qt.Orientation.Vertical)
        self.view = RenderedView()
        self.view.status.connect(self.status)
        self.view.clicked.connect(self._select)
        self.area = QScrollArea()
        self.area.setWidget(self.view)
        self.area.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.outline = QTreeWidget()
        self.outline.setHeaderLabels([tr('Objekt|Spalte'), tr('Inhalt'), tr('Position'), tr('Größe'), tr('Flags'),
                                      tr('Status'), 'ob_spec'])
        self.outline.setAlternatingRowColors(True)
        self.outline.setFrameShape(QFrame.Shape.NoFrame)
        self.outline.itemDoubleClicked.connect(self._open)
        self.table = make_table([tr('Feld'), tr('Wert')])
        for w in (self.area, self.outline, self.table):
            self.split.addWidget(w)
        self.split.setSizes([500, 300, 200])
        self.split.setChildrenCollapsible(False)
        self.area.setMinimumHeight(180)
        lay.addWidget(self.split, 1)
        self.nodes: dict[int, QTreeWidgetItem] = {}

    def set_drawing(self, r: render.Rendered | None, zoom: int = 1, aspect: int = 1):
        self.area.setVisible(r is not None)
        if r is not None:
            self.view.set(r, zoom, aspect)

    def set_tree(self, tree: rsc.Tree | None, names: rsc.DefNames | None):
        self.outline.setVisible(tree is not None)
        self.outline.clear()
        self.nodes.clear()
        if tree is None or tree.root is None:
            return
        todo = [(tree.root, self.outline.invisibleRootItem())]
        while todo:
            o, parent = todo.pop()
            name = names.objects.get((o.tree, o.obj), '') if names else ''
            it = QTreeWidgetItem(parent, [f'{o.obj} · {objinfo.type_name(o)}' + (f' · {name}' if name else ''),
                                          objinfo.content(o), objinfo.position(o), objinfo.size(o),
                                          objinfo.flag_names(o.flags), objinfo.state_names(o.state), objinfo.details(o)])
            it.setFont(1, theme.gem_font())
            it.setData(0, KEY, o)
            self.nodes[o.index] = it
            todo += [(c, it) for c in reversed(o.children)]
        self.outline.expandAll()
        for c in range(6):
            self.outline.resizeColumnToContents(c)

    def set_values(self, rows: list[tuple[str, str, bool]]):
        self.table.setVisible(bool(rows))
        self.table.setRowCount(len(rows))
        for r, (k, v, gem) in enumerate(rows):
            self.table.setItem(r, 0, QTableWidgetItem(k))
            it = QTableWidgetItem(v)
            if gem:
                it.setFont(theme.gem_font())
            self.table.setItem(r, 1, it)
        self.table.resizeColumnsToContents()
        self.table.resizeRowsToContents()

    def _select(self, index):
        if index in self.nodes:
            self.outline.setCurrentItem(self.nodes[index])

    def _open(self, it: QTreeWidgetItem):
        o = it.data(0, KEY)
        if o is None:
            return
        if o.item is not None and o.item.kind != 'error':
            self.opened.emit(o.item)
        elif o.ted is not None:
            self.opened.emit(o)
