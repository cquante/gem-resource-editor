# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""What a translated table changes, to be looked at before taking it over."""

from __future__ import annotations

from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox, QLabel, QTreeWidget, QTreeWidgetItem,
                             QVBoxLayout, QWidget)

import theme
import translation
from document import Document
from i18n import tr


class TranslationDialog(QDialog):
    def __init__(self, parent: QWidget | None, doc: Document, rows: list[translation.Row], name: str):
        super().__init__(parent)
        self.doc, self.rows = doc, rows
        self.setWindowTitle(tr('Übersetzung einlesen: {name}', name=name))
        self.resize(820, 460)
        lay = QVBoxLayout(self)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)
        self.menus = QCheckBox(tr('Menüs an die neuen Textlängen anpassen'))
        self.menus.setChecked(True)
        self.repeat = QCheckBox(tr('Gleiche Texte ohne eigene Übersetzung ebenso übersetzen'))
        for box in (self.menus, self.repeat):
            box.toggled.connect(self.refresh)
            lay.addWidget(box)
        self.list = QTreeWidget()
        self.list.setHeaderLabels([tr('Stelle'), tr('Text'), tr('Hinweis')])
        self.list.setRootIsDecorated(False)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        lay.addWidget(self.list, 1)
        B = QDialogButtonBox.StandardButton
        self.buttons = QDialogButtonBox(B.Ok | B.Cancel)
        self.buttons.button(B.Ok).setText(tr('Übernehmen'))
        self.buttons.button(B.Cancel).setText(tr('Abbrechen'))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self.refresh()

    def refresh(self):
        self.plan = p = translation.plan(self.doc, self.rows, self.menus.isChecked(), self.repeat.isChecked())
        refused = sum(n.refused for n in p.notes)
        parts = [tr('{n} Texte werden geändert.', n=p.count)]
        for n, text in ((p.same, tr('{n} stimmen schon überein.', n=p.same)), (p.empty, tr('{n} sind nicht übersetzt.', n=p.empty)),
                        (refused, tr('{n} lassen sich nicht übernehmen.', n=refused))):
            if n:
                parts.append(text)
        self.summary.setText(' '.join(parts))
        self.list.clear()
        for n in p.notes:
            it = QTreeWidgetItem([n.key, n.text, (tr('Nicht übernommen: {what}', what=n.what) if n.refused else n.what)])
            it.setFont(1, theme.gem_font())
            for i in (1, 2):
                it.setToolTip(i, it.text(i))
            self.list.addTopLevelItem(it)
        for i, limit in ((0, 120), (1, 300)):
            self.list.resizeColumnToContents(i)
            self.list.setColumnWidth(i, min(limit, self.list.columnWidth(i) + 12))
        self.list.setVisible(bool(p.notes))
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(p.count > 0)
