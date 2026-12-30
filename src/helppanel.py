# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""The help texts for BubbleGEM on what is shown and selected, and the list of those that belong to the whole file."""

from __future__ import annotations

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel, QPlainTextEdit, QPushButton,
                             QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

import bgh
from document import TextElement, TreeElement
from i18n import N_, tr
from objecteditor import ObjectEditor
from texteditors import split_alert


class HelpEdit(QPlainTextEdit):
    edited = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.setTabChangesFocus(True)
        self.setPlaceholderText(tr('kein Hilfetext'))
        self.setToolTip(tr('Steht in der Sprechblase von BubbleGEM. >12 zeigt den gemeinsamen Text mit der Nummer 12.'))
        self.setMinimumHeight(self.fontMetrics().lineSpacing() * 2 + 14)
        self.textChanged.connect(self._changed)

    def sizeHint(self) -> QSize:
        return QSize(200, self.fontMetrics().lineSpacing() * 3 + 14)

    def _changed(self):
        text = self.toPlainText()
        clean = '\n'.join(map(bgh.clean, text.split('\n')))
        if clean != text:
            at = self.textCursor().position()
            self._put(clean)
            cursor = self.textCursor()
            cursor.setPosition(min(at, len(clean)))
            self.setTextCursor(cursor)
        self.edited.emit(bgh.stored(clean.rstrip()))

    def _put(self, text: str):
        self.blockSignals(True)
        self.setPlainText(text)
        self.blockSignals(False)

    def show_help(self, text: str):
        """Blanks and breaks at the end are not stored, but may just be being typed."""
        if bgh.stored(self.toPlainText().rstrip()) != text or not self.hasFocus():
            shown = bgh.shown(text)
            if self.toPlainText() != shown:
                self._put(shown)


class Field(QWidget):
    """A help text with its heading, and what it refers to."""

    def __init__(self, store):
        super().__init__()
        self.label, self.edit, self.target = QLabel(), HelpEdit(), QLabel()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        for w in (self.label, self.edit, self.target):
            lay.addWidget(w)
        for w in (self.label, self.target):
            w.setWordWrap(True)
            w.setTextFormat(Qt.TextFormat.PlainText)
        self.edit.edited.connect(store)

    def show_help(self, doc, title: str, text: str):
        self.label.setText(title)
        self.edit.show_help(text)
        n = bgh.link(text)
        lines = []
        if n is not None:
            lines.append('→ ' + (bgh.shown(doc.help_text(text)) or tr('Den gemeinsamen Text {n} gibt es nicht.', n=n)))
        size = len(doc.help_text(text))
        if size > bgh.MAX_TEXT:
            lines.append(tr('{n} Zeichen: BubbleGEM zeigt höchstens {max}', n=size, max=bgh.MAX_TEXT))
        self.target.setText('\n'.join(lines))
        self.target.setVisible(bool(lines))


class HelpPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.doc = self.view = self.element = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 8)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint)
        self.fields = [Field(lambda text, i=i: self._store(i, text)) for i in range(1 + bgh.BUTTONS)]
        self.object_field = Field(lambda text: self.view.change('help', help=text))
        for f in (*self.fields, self.object_field):
            lay.addWidget(f)
        self.common = QPushButton(tr('Gemeinsame Texte …'))
        self.common.setToolTip(tr('Texte, auf die mehrere Objekte verweisen, und solche, die das Programm selbst abruft'))
        self.common.clicked.connect(self.edit_common)
        lay.addWidget(self.common)
        lay.addStretch(1)

    def show_view(self, doc, view: QWidget | None):
        """view: the tab shown."""
        self.doc, self.view = doc, view
        el = self.element = getattr(view, 'element', None)
        usable = el is not None and el.state is not None and not el.gone
        titles = []
        if usable and isinstance(el, TreeElement):
            titles = [el.title]
        elif usable and isinstance(el, TextElement) and el.kind == 'alert':
            parts = split_alert(el.state.text)
            count = len(parts[2]) if parts else bgh.BUTTONS
            titles = [el.title, *(tr('Knopf {n}', n=n) for n in range(1, 1 + bgh.BUTTONS) if n <= count or el.help[n])]
        self.common.setEnabled(doc is not None)
        problem = doc.help_error if doc is not None else ''
        self.hint.setText(tr('{name}: {why}', name=doc.help_path.name, why=problem) if problem and doc.help_path else
                          tr('Hilfetexte für BubbleGEM gibt es zu Dialogen, Menüs, Alerts und ihren Objekten.'))
        self.hint.setVisible(bool(problem) or not titles)
        for i, f in enumerate(self.fields):
            f.setVisible(i < len(titles))
            if i < len(titles):
                f.show_help(doc, titles[i], el.help[i])
        chosen = view.selection() if usable and isinstance(view, ObjectEditor) and not view.testing else []
        self.object_field.setVisible(len(chosen) == 1)
        if len(chosen) == 1:
            o = view.state.get(chosen[0])
            self.object_field.show_help(doc, tr('Objekt {n}', n=o.obj) + (f' · {o.name}' if o.name else ''), o.help)

    def start(self, element: bool):
        """Go to the input. element: to that of the element, even if an object is selected."""
        f = self.fields[0] if element or self.object_field.isHidden() else self.object_field
        if not f.isHidden():
            f.edit.setFocus()
            f.edit.selectAll()

    def _store(self, i: int, text: str):
        if text != self.element.help[i]:
            if hasattr(self.view, 'pinned'):
                self.view.pinned.emit()
            texts = list(self.element.help)
            texts[i] = text
            self.doc.edit(self.element, self.element.state, merge=('help', i), help=tuple(texts))

    def edit_common(self):
        dialog = CommonTexts(self.doc, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.doc.set_help_extra(dialog.texts())


class CommonTexts(QDialog):
    """The sections More and User as a table; nothing changes until OK."""

    COLUMNS = (N_('Abschnitt'), N_('Gruppe|Hilfe'), N_('Nummer'), N_('Text'))

    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('Gemeinsame Hilfetexte'))
        self.resize(760, 460)
        lay = QVBoxLayout(self)
        about = QLabel(tr('More: Texte, auf die Objekte mit >Nummer verweisen (nur Gruppe 0). User: Texte, die das Programm selbst abruft. '
                          '„{bar}“ ist ein Zeilenumbruch, „{twice}“ das Zeichen selbst, ein leerer Text löscht den Eintrag.', bar='|', twice='||'))
        about.setWordWrap(True)
        about.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(about)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels([tr(c) for c in self.COLUMNS])
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        lay.addWidget(self.table)
        for key, text in sorted(doc.help_extra.items()):
            self._row(key, text)
        self.problem = QLabel()
        self.problem.setWordWrap(True)
        lay.addWidget(self.problem)
        row = QHBoxLayout()
        lay.addLayout(row)
        for section, text in (('More', N_('Gemeinsamer Text')), ('User', N_('Text für das Programm'))):
            b = QPushButton('+ ' + tr(text))
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, s=section: self.add(s))
            row.addWidget(b)
        row.addStretch(1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        row.addWidget(self.buttons)
        self.table.itemChanged.connect(lambda _: self._check())

    def _row(self, key: bgh.Key, text: str):
        n = self.table.rowCount()
        self.table.insertRow(n)
        for col, value in enumerate((key[0], key[1], '–' if key[2] == bgh.OWN else key[2], text)):
            it = QTableWidgetItem(str(value))
            if col == 0:
                it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(n, col, it)

    def add(self, section: str):
        """A line with the next free number of the first group."""
        used = [k[2] for k in self._read()[0] if k[:2] == (section, 0)]
        self._row((section, 0, max(used, default=0) + 1), '')
        n = self.table.rowCount() - 1
        self.table.setCurrentCell(n, 3)
        self.table.editItem(self.table.item(n, 3))

    def _read(self) -> tuple[bgh.Texts, str]:
        """All lines, also those without a text, and what is wrong with them."""
        out: bgh.Texts = {}
        for n in range(self.table.rowCount()):
            cells = [it.text().strip() if (it := self.table.item(n, c)) else '' for c in range(4)]
            if not cells[1].isdecimal() or not (cells[2].isdecimal() or cells[2] == '–') or any(
                    c.isdecimal() and int(c) > 32767 for c in cells[1:3]):
                return out, tr('Zeile {n}: Gruppe und Nummer müssen Zahlen bis 32767 sein; „–“ steht für den Text der Gruppe selbst.', n=n + 1)
            key = cells[0], int(cells[1]), bgh.OWN if cells[2] == '–' else int(cells[2])
            if key in out:
                return out, tr('Zeile {n}: Diese Nummer gibt es schon.', n=n + 1)
            if cells[3] == '^':
                return out, tr('Zeile {n}: „^“ schreibt der Editor selbst, wo ein Text sich wiederholt.', n=n + 1)
            out[key] = bgh.clean(cells[3])
        return out, ''

    def _check(self) -> bool:
        problem = self._read()[1]
        self.problem.setText(problem)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(not problem)
        return not problem

    def texts(self) -> bgh.Texts:
        return {k: t for k, t in self._read()[0].items() if t}

    def accept(self):
        self.setFocus()                                        # takes over what is still being typed
        if self._check():
            super().accept()
