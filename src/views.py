# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""Views in the middle area: file overview, tiles, tables and single views."""

from __future__ import annotations

from PyQt6.QtCore import QRect, QRectF, QRegularExpression, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QRegularExpressionValidator
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QFrame, QGridLayout, QHBoxLayout,
                             QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem, QPushButton, QSizePolicy, QSpinBox, QSplitter, QStackedWidget,
                             QStyledItemDelegate, QTableWidget, QTableWidgetItem, QToolTip, QTreeWidget, QVBoxLayout, QWidget)

import filemap
import header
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
        warn = res.warnings + doc.names.warnings
        if res.large:                                          # first, only four are shown
            warn.insert(0, tr('Das AES kann das große Format (Interface-Format) nicht mit rsrc_load() '
                              'laden; das Programm braucht eine eigene Laderoutine.'))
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


class ElementTree(QTreeWidget):
    """The tree of the resource; its nodes can be dragged out of the window."""

    dragged = pyqtSignal(list)                       # keys

    def __init__(self):
        super().__init__()
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)

    def startDrag(self, actions):
        if self.currentItem() is not None:
            self.dragged.emit([self.currentItem().data(0, KEY)])


class TileView(QListWidget):
    """Elements of a category as tiles with a preview image."""

    dragged = pyqtSignal(list)                       # keys

    def __init__(self):
        super().__init__()
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setDragEnabled(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setAcceptDrops(False)                             # pictures are taken by the main window
        self.setSpacing(8)
        self.setWordWrap(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)

    def startDrag(self, actions):
        self.dragged.emit([it.data(KEY) for it in sorted(self.selectedItems(), key=self.row)])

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
    wanted = pyqtSignal()                            # a new element

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 12)
        self.title = title_label('')
        self.new_button = QPushButton()
        self.new_button.clicked.connect(self.wanted)
        self.hint = QLabel(tr('Doppelklick öffnet ein Element.'))
        self.tiles = TileView()
        self.table = make_table(['', '', ''])
        self.stack = QStackedWidget()
        self.stack.addWidget(self.tiles)
        self.stack.addWidget(self.table)
        row = QHBoxLayout()
        row.addWidget(self.title, 1)
        row.addWidget(self.new_button)
        lay.addLayout(row)
        lay.addWidget(self.hint)
        lay.addWidget(self.stack, 1)
        self.tiles.itemActivated.connect(lambda it: self.opened.emit(it.data(KEY)))
        self.table.cellActivated.connect(lambda r, c: self.opened.emit(self.table.item(r, 0).data(KEY)))

    def selected(self) -> list:
        """Keys of the selected elements in their order."""
        if self.stack.currentWidget() is self.tiles:
            return [it.data(KEY) for it in sorted(self.tiles.selectedItems(), key=self.tiles.row)]
        return [self.table.item(i.row(), 0).data(KEY) for i in sorted(self.table.selectionModel().selectedRows(), key=lambda i: i.row())]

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


class NameEdit(QLineEdit):
    """Input for a name that can be used in C and fits into the name file."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setValidator(QRegularExpressionValidator(QRegularExpression(f'({header.NAME})?'), self))
        self.setPlaceholderText(tr('kein Name'))
        self.prefix = ''                                       # put into the empty field when one goes there
        self._put = False                                      # has it been?

    def start(self):
        self.setFocus()
        if self.text() != self.prefix:
            self.selectAll()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        if self.prefix and not self.text():
            self.setText(self.prefix)
            self._put = True

    def focusOutEvent(self, event):
        if self._put and self.text() == self.prefix:           # nothing came after it
            self.clear()
            self.textEdited.emit('')
        super().focusOutEvent(event)

    def show_name(self, name: str, limit: int):
        if not name and self.prefix and self.hasFocus() and self.text() == self.prefix:
            return
        self.setMaxLength(max(limit, len(name)))
        self.setToolTip(tr('Buchstaben, Ziffern und _, höchstens {n} Zeichen', n=limit))
        if self.text() != name:
            self.setText(name)
            self._put = False


class PrefixDialog(QDialog):
    """How the names of new objects begin. name: of the tree shown as an example."""

    def __init__(self, count: int, between: str, name: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('Vorsilbe für Namen'))
        self.name = name or 'SETTINGS'
        lay = QVBoxLayout(self)
        about = QLabel(tr('Bekommt ein Objekt zum ersten Mal einen Namen, beginnt er mit den ersten Zeichen des Namens seines Dialogs oder '
                          'Menüs. So darf es „OK“ in jedem Dialog geben, obwohl Konstanten im ganzen Programm gelten.'))
        about.setWordWrap(True)
        lay.addWidget(about)
        self.on = QCheckBox(tr('Vorsilbe voranstellen'))
        self.on.setChecked(count > 0)
        lay.addWidget(self.on)
        form = QFormLayout()
        lay.addLayout(form)
        self.count = QSpinBox()
        self.count.setRange(1, 16)
        self.count.setValue(count or 3)
        self.between = QLineEdit(between)
        self.between.setMaxLength(3)
        self.between.setValidator(QRegularExpressionValidator(QRegularExpression('[A-Za-z0-9_]*'), self))
        self.example = QLabel()
        form.addRow(tr('Zeichen vom Namen des Dialogs'), self.count)
        form.addRow(tr('Trennzeichen'), self.between)
        form.addRow(tr('Beispiel'), self.example)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.on.toggled.connect(self._show)
        self.count.valueChanged.connect(self._show)
        self.between.textChanged.connect(self._show)
        self._show()

    def _show(self):
        for w in (self.count, self.between):
            w.setEnabled(self.on.isChecked())
        self.example.setText(f'{self.name} → {header.prefix(self.name, *self.values())}OK')

    def values(self) -> tuple[int, str]:
        """Number of characters, 0 for none, and what comes after them."""
        return self.count.value() if self.on.isChecked() else 0, self.between.text()


class NameDelegate(QStyledItemDelegate):
    """Names the elements right in the tree; the item shows more than the name (number, text, mark)."""

    def __init__(self, parent, element, limit, rename):
        """element: key -> element; limit: () -> room for a name; rename: (element, name)."""
        super().__init__(parent)
        self.element, self.limit, self.rename = element, limit, rename

    def createEditor(self, parent, option, index):
        return NameEdit(parent)

    def setEditorData(self, editor, index):
        el = self.element(index.data(KEY))
        editor.show_name(el.name if el else '', self.limit())
        editor.selectAll()

    def setModelData(self, editor, model, index):
        el = self.element(index.data(KEY))
        if el is not None:
            self.rename(el, editor.text())


class GoneView(QWidget):
    """Shown instead of the editor for an element that is to be deleted."""

    restore = pyqtSignal()

    def __init__(self, element):
        super().__init__()
        self.element = element
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 12)
        lay.addWidget(title_label(element.title))
        text = tr('Wird beim Speichern gelöscht. Bis dahin lässt es sich wiederherstellen.')
        if not element.new and element.kind != 'icon':
            text += '\n\n' + tr('Was danach kommt, bekommt eine kleinere Nummer. Programme sprechen Elemente über die '
                               'Nummer an: Header-Datei neu erzeugen und Programm neu übersetzen.')
        label = QLabel(text)
        label.setWordWrap(True)
        lay.addWidget(label)
        button = QPushButton(tr('Wiederherstellen'))
        button.clicked.connect(self.restore)
        lay.addWidget(button, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addStretch(1)


class ErrorView(QWidget):
    """Shown instead of an editor for elements that cannot be read."""

    def __init__(self, title: str, error: str):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 12)
        lay.addWidget(title_label(title))
        text = QLabel(tr('Fehler: {text}', text=error))
        text.setWordWrap(True)
        lay.addWidget(text)
        lay.addStretch(1)
