# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""The comments on the element shown, and on the object selected in it."""

from __future__ import annotations

from PyQt6.QtCore import QSize, pyqtSignal
from PyQt6.QtWidgets import QLabel, QPlainTextEdit, QVBoxLayout, QWidget

import namefiles
from i18n import tr
from objecteditor import ObjectEditor


class NoteEdit(QPlainTextEdit):
    """Input that only holds what can be stored."""

    edited = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.setTabChangesFocus(True)
        self.setPlaceholderText(tr('kein Kommentar'))
        self.setToolTip(tr('Höchstens {n} Zeilen mit je {m} Zeichen; steht auch in den Konstanten-Dateien',
                           n=namefiles.NOTE_LINES, m=namefiles.NOTE_ROOM))
        self.setMinimumHeight(self.fontMetrics().lineSpacing() * 2 + 14)
        self.textChanged.connect(self._changed)

    def sizeHint(self) -> QSize:
        return QSize(200, self.fontMetrics().lineSpacing() * 3 + 14)

    def _changed(self):
        text = self.toPlainText()
        clean = namefiles.clean_note(text)
        if clean != text:
            at = self.textCursor().position()
            self.show_note(clean)
            cursor = self.textCursor()
            cursor.setPosition(min(at, len(clean)))
            self.setTextCursor(cursor)
        self.edited.emit(clean)

    def show_note(self, text: str):
        if self.toPlainText() != text:
            self.blockSignals(True)
            self.setPlainText(text)
            self.blockSignals(False)


class NotePanel(QWidget):
    def __init__(self):
        super().__init__()
        self.doc = self.view = self.element = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 8)
        self.label, self.note = QLabel(), NoteEdit()
        self.object_label, self.object_note = QLabel(), NoteEdit()
        for w in (self.label, self.note, self.object_label, self.object_note):
            lay.addWidget(w)
        self.label.setWordWrap(True)
        self.object_label.setWordWrap(True)
        lay.addStretch(0)
        self.note.edited.connect(self._store)
        self.object_note.edited.connect(lambda text: self.view.change('note', note=text))

    def show_view(self, doc, view: QWidget | None):
        """view: the tab shown."""
        self.doc, self.view = doc, view
        el = self.element = getattr(view, 'element', None)
        usable = el is not None and el.state is not None and not el.gone
        own = usable and el.nameable
        self.label.setText(tr('Kommentare gibt es zu Dialogen, Menüs, Objekten, Strings, Alerts und freien Bildern.') if not usable else
                           el.title if own else tr('Der Kommentar gehört zu dem Objekt, das dieses Element zeigt.'))
        self.note.setVisible(own)
        if own:
            self.note.show_note(el.note)
        chosen = view.selection() if usable and isinstance(view, ObjectEditor) and not view.testing else []
        for w in (self.object_label, self.object_note):
            w.setVisible(len(chosen) == 1)
        if len(chosen) == 1:
            o = view.state.get(chosen[0])
            self.object_label.setText(tr('Objekt {n}', n=o.obj) + (f' · {o.name}' if o.name else ''))
            self.object_note.show_note(o.note)

    def start(self, element: bool):
        """Go to the input. element: to that of the element, even if an object is selected."""
        w = self.note if element or self.object_note.isHidden() else self.object_note
        if not w.isHidden():
            w.setFocus()
            w.selectAll()

    def _store(self, text: str):
        if text != self.element.note:
            if hasattr(self.view, 'pinned'):
                self.view.pinned.emit()
            self.doc.edit(self.element, self.element.state, merge='note', note=text)
