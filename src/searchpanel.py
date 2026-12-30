# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""The search below the editors: it stays open while one goes through the hits."""

from __future__ import annotations

from PyQt6.QtCore import QEvent, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QCheckBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

import search
import theme
from document import Document
from i18n import tr
from views import KEY


class SearchPanel(QWidget):
    chosen = pyqtSignal(object, object)              # element, number of the object or None
    status = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.doc: Document | None = None
        self.hits: list[search.Hit] = []
        self.stale = False
        self._last: list = []                                  # what the last replacement changed
        self._off: set[tuple] = set()                          # hits not to be replaced
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 6)
        grid = QGridLayout()
        lay.addLayout(grid)
        self.what, self.new = QLineEdit(), QLineEdit()
        for w in (self.what, self.new):
            w.setClearButtonEnabled(True)
        self.what.setPlaceholderText(tr('Text oder Name; auch T3 (Baum), T3.O14 (Objekt), S5 (String)'))
        self.what.textChanged.connect(lambda _: self._later())
        self.what.installEventFilter(self)
        self.case, self.word, self.wild, self.names = (QCheckBox(tr(t)) for t in ('Groß/klein beachten', 'Ganze Wörter', 'Platzhalter',
                                                                                  'Namen, Kommentare, Hilfetexte'))
        self.wild.setToolTip(tr('* beliebig viele Zeichen, ? genau eines, [a-z] eines davon; verglichen wird der ganze Text, '
                                'also *text* für „enthält“. Damit lässt sich nur suchen, nicht ersetzen.'))
        self.names.setChecked(True)
        for box in (self.case, self.word, self.wild, self.names):
            box.toggled.connect(lambda _: self.refresh())
        self.button = QPushButton(tr('Ersetzen'))
        self.button.clicked.connect(lambda: self.replace())
        boxes = QHBoxLayout()
        for w in (self.case, self.word, self.wild, self.names):
            boxes.addWidget(w)
        self.found = QLabel()
        boxes.addWidget(self.found)
        boxes.addStretch(1)
        grid.addWidget(QLabel(tr('Suchen')), 0, 0)
        grid.addWidget(self.what, 0, 1)
        grid.addLayout(boxes, 0, 2)
        grid.addWidget(QLabel(tr('Ersetzen durch')), 1, 0)
        grid.addWidget(self.new, 1, 1)
        row = QHBoxLayout()
        row.addWidget(self.button)
        self.back = QPushButton(tr('Ersetzung zurücknehmen'))
        self.back.setToolTip(tr('In allen Elementen, die seitdem nicht geändert wurden'))
        self.back.clicked.connect(lambda: self.take_back())
        row.addWidget(self.back)
        row.addStretch(1)
        grid.addLayout(row, 1, 2)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 1)
        self.list = QTreeWidget()
        self.list.setHeaderLabels([tr('Stelle'), tr('Art'), tr('Inhalt')])
        self.list.setRootIsDecorated(False)
        self.list.setUniformRowHeights(True)
        self.list.setColumnWidth(0, 300)
        self.list.currentItemChanged.connect(lambda *_: self._choose())
        self.list.itemClicked.connect(lambda *_: self._choose())
        self.list.itemChanged.connect(self._toggled)
        lay.addWidget(self.list, 1)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self.refresh)
        self.refresh()

    def set_doc(self, doc: Document | None):
        self.doc = doc
        self._last = []
        self._off.clear()
        self.refresh()

    def query(self) -> search.Query:
        return search.Query(self.what.text(), self.case.isChecked(), self.word.isChecked(), self.names.isChecked(), self.wild.isChecked())

    def start(self):
        self.what.setFocus()
        self.what.selectAll()

    def _later(self):
        self._off.clear()
        self._timer.start()

    def changed(self):
        """The resource has changed."""
        self.stale = True
        if self.isVisible():
            self._timer.start()

    def showEvent(self, event):
        super().showEvent(event)
        if self.stale:
            self.refresh()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Down, Qt.Key.Key_Up):
            if self._timer.isActive():
                self.refresh()
            back = event.key() == Qt.Key.Key_Up or event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            self.step(-1 if back else 1)
            return True
        return super().eventFilter(obj, event)

    def step(self, by: int):
        """To the next hit, around at the end."""
        n = self.list.topLevelItemCount()
        if n:
            i = self.list.indexOfTopLevelItem(self.list.currentItem()) if self.list.currentItem() else -1 if by > 0 else 0
            self.list.setCurrentItem(self.list.topLevelItem((i + by) % n))

    def refresh(self):
        self._timer.stop()
        self.stale = False
        self.word.setEnabled(not self.wild.isChecked())
        self.new.setEnabled(not self.wild.isChecked())
        self.hits = search.find(self.doc, self.query()) if self.doc is not None else []
        more = len(self.hits) > search.MAX_HITS
        del self.hits[search.MAX_HITS:]
        at = self.list.indexOfTopLevelItem(self.list.currentItem()) if self.list.currentItem() else -1
        before = self.list.currentItem().data(0, KEY) if at >= 0 else None
        self.list.blockSignals(True)
        self.list.clear()
        font, items = theme.gem_font(), []
        for h in self.hits:
            it = QTreeWidgetItem([h.place(), tr(search.FIELDS[h.what]), h.text])
            it.setData(0, KEY, h)
            it.setToolTip(2, h.text)
            if h.what in ('text', 'template'):
                it.setFont(2, font)
            if h.holder is not None and not self.wild.isChecked():
                it.setCheckState(0, Qt.CheckState.Unchecked if h.source in self._off else Qt.CheckState.Checked)
                it.setToolTip(0, tr('Nur Angehaktes wird ersetzt'))
            items.append(it)
        self.list.addTopLevelItems(items)
        same = next((i for i, h in enumerate(self.hits) if before is not None and (h.el, h.obj, h.what) == (before.el, before.obj, before.what)), -1)
        if same >= 0:
            self.list.setCurrentItem(items[same])
        self.list.blockSignals(False)
        self.found.setText('' if not self.what.text() else tr('mehr als {n} Treffer', n=search.MAX_HITS) if more else tr('{n} Treffer', n=len(self.hits)))
        self._count()

    def _checked(self) -> list[search.Hit]:
        return [] if self.wild.isChecked() else [h for h in self.hits if h.holder is not None and h.source not in self._off]

    def _count(self):
        n = len({h.source for h in self._checked()})
        self.button.setText(tr('{n} Texte ersetzen', n=n) if n else tr('Ersetzen'))
        self.button.setEnabled(n > 0)
        self.back.setEnabled(any(el.state is state and el.undo for el, state in self._last))

    def _toggled(self, it: QTreeWidgetItem, column: int):
        h = it.data(0, KEY)
        if column or h is None or h.holder is None or self.wild.isChecked():
            return
        (self._off.discard if it.checkState(0) == Qt.CheckState.Checked else self._off.add)(h.source)
        self.list.blockSignals(True)
        for i in range(self.list.topLevelItemCount()):         # other objects may show the same text
            other = self.list.topLevelItem(i)
            if other.data(0, KEY).source == h.source:
                other.setCheckState(0, it.checkState(0))
        self.list.blockSignals(False)
        self._count()

    def _choose(self):
        it = self.list.currentItem()
        if it is not None:
            h = it.data(0, KEY)
            self.chosen.emit(h.el, h.obj)

    def replace(self):
        self.refresh() if self._timer.isActive() or self.stale else None
        n, problems, self._last = search.replace_in(self.doc, self._checked(), self.query(), self.new.text())
        self.refresh()
        text = tr('{n} Texte ersetzt', n=n)
        if problems:
            text += ' · ' + tr('{n} nicht: {why}', n=len(problems), why=problems[0])
        self.status.emit(text)

    def take_back(self):
        n = search.take_back(self.doc, self._last)
        self._last = []
        self.refresh()
        self.status.emit(tr('Ersetzung in {n} Elementen zurückgenommen', n=n))
