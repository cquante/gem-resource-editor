# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""Languages of the table of texts, and what a translated table changes, to be looked at before taking it over."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel,
                             QMessageBox, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

import rsc
import theme
import translation
from document import Document
from i18n import tr


class LanguagesDialog(QDialog):
    """Columns of the table to be written; languages of an existing table stay, but can be renamed."""

    def __init__(self, parent: QWidget | None, doc: Document, table: translation.Table, name: str):
        super().__init__(parent)
        self.doc = doc
        self.rows = [table.column(n) for n in table.languages]                      # by line of the list
        self.setWindowTitle(tr('Sprachen der Tabelle {name}', name=name))
        self.resize(520, 340)
        lay = QVBoxLayout(self)
        self.list = QTreeWidget()
        self.list.setHeaderLabels([tr('Sprache'), tr('Übersetzt')])
        self.list.setRootIsDecorated(False)
        self.list.setColumnWidth(0, 220)
        self.list.setToolTip(tr('Doppelklick benennt eine Sprache um'))
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.list.itemDoubleClicked.connect(lambda it, _: self.list.editItem(it, 0))
        self.list.itemChanged.connect(lambda *_: self.refresh())
        self.list.itemSelectionChanged.connect(self.refresh)
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        lay.addLayout(row)
        self.language = QComboBox()
        self.language.setEditable(True)
        self.language.lineEdit().setPlaceholderText(tr('Sprache'))
        self.add_button = QPushButton(tr('Hinzufügen'))
        self.add_button.setAutoDefault(False)
        self.add_button.clicked.connect(lambda: self.add(self.language.currentText()))
        self.fill_button = QPushButton(tr('Aus RSC-Datei füllen') + ' …')
        self.fill_button.setAutoDefault(False)
        self.fill_button.setToolTip(tr('Übernimmt die Texte einer vorhandenen Sprachfassung mit gleichem Aufbau in leere Zellen'))
        self.fill_button.clicked.connect(lambda: self.fill())
        row.addWidget(self.language, 1)
        row.addWidget(self.add_button)
        row.addWidget(self.fill_button)
        B = QDialogButtonBox.StandardButton
        self.buttons = QDialogButtonBox(B.Save | B.Cancel)
        self.buttons.button(B.Save).setText(tr('Tabelle schreiben'))
        self.buttons.button(B.Cancel).setText(tr('Abbrechen'))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        for n in table.languages:
            self._line(n)
        self.refresh()

    def _line(self, name: str):
        it = QTreeWidgetItem([name])
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
        self.list.addTopLevelItem(it)
        self.list.setCurrentItem(it)

    def names(self) -> list[str]:
        return [self.list.topLevelItem(i).text(0).strip() for i in range(self.list.topLevelItemCount())]

    def usable(self) -> bool:
        """Every column needs a title of its own that is none of the fixed ones."""
        names = [n.lower() for n in self.names()]
        fixed = {h for heads in translation.HEADS for h in heads}
        return bool(names) and all(names) and len(set(names)) == len(names) and not fixed & set(names)

    def add(self, name: str):
        name = name.strip()
        if name and name.lower() not in [n.lower() for n in self.names()]:
            self.rows.append([])
            self._line(name)
            self.refresh()

    def fill(self):
        i = self.list.indexOfTopLevelItem(self.list.currentItem())
        name, _ = QFileDialog.getOpenFileName(self, tr('Aus RSC-Datei füllen'), str(self.doc.path.parent), tr('GEM-Resource-Dateien (*.rsc *.RSC *.Rsc);;Alle Dateien (*)'))
        if i < 0 or not name:
            return
        try:
            found = translation.from_resource(self.doc, Document(Path(name)))
        except (OSError, rsc.RscError) as e:
            QMessageBox.critical(self, self.windowTitle(), str(e))
            return
        if not found:
            QMessageBox.information(self, self.windowTitle(), tr('{name} ist anders aufgebaut, es passt kein Text.', name=Path(name).name))
        there = {(r.key, r.original) for r in self.rows[i] if r.translation}
        self.rows[i] = self.rows[i] + [r for r in found if (r.key, r.original) not in there]
        self.refresh()

    def refresh(self):
        names, usable = self.names(), self.usable()
        self.data, done, self.lost = translation.write(self.doc, dict(zip(names, self.rows))) if usable else (b'', {}, 0)
        total = len(translation.entries(self.doc))
        self.list.blockSignals(True)
        for i, n in enumerate(names):
            self.list.topLevelItem(i).setText(1, tr('{n} von {m} Texten', n=done[n], m=total) if usable else '')
        self.list.blockSignals(False)
        text = [n for n in translation.LANGUAGES if n not in names]
        if [self.language.itemText(i) for i in range(self.language.count())] != text:
            self.language.clear()
            self.language.addItems(text)
            self.language.setCurrentIndex(text.index('English') if 'English' in text else 0)
        self.fill_button.setEnabled(self.list.currentItem() is not None)
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(usable)


class TranslationDialog(QDialog):
    """Which languages become files of their own; or one of them goes into the opened file."""

    def __init__(self, parent: QWidget | None, doc: Document, table: translation.Table, name: str):
        super().__init__(parent)
        self.doc, self.table = doc, table
        self.into_open = False                                 # how the dialog was accepted
        self.targets = translation.targets(doc.path, table.languages)
        self.plans: dict[str, translation.Plan] = {}
        self.setWindowTitle(tr('Übersetzung einlesen: {name}', name=name))
        self.resize(860, 560)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(tr('Aus jeder angehakten Sprache wird eine eigene Datei; die geöffnete bleibt, wie sie ist.')))
        self.languages = QTreeWidget()
        self.languages.setHeaderLabels([tr('Sprache'), tr('Datei'), tr('Texte')])
        self.languages.setRootIsDecorated(False)
        for n in table.languages:
            it = QTreeWidgetItem([n, self.targets[n].name + (' ' + tr('(vorhanden)') if self.targets[n].exists() else '')])
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(0, Qt.CheckState.Unchecked)
            self.languages.addTopLevelItem(it)
        lay.addWidget(self.languages, 2)
        self.menus = QCheckBox(tr('Menüs an die neuen Textlängen anpassen'))
        self.menus.setChecked(True)
        self.repeat = QCheckBox(tr('Gleiche Texte ohne eigene Übersetzung ebenso übersetzen'))
        for box in (self.menus, self.repeat):
            box.toggled.connect(self.refresh)
            lay.addWidget(box)
        self.summary = QLabel()
        lay.addWidget(self.summary)
        self.list = QTreeWidget()
        self.list.setHeaderLabels([tr('Stelle'), tr('Text'), tr('Hinweis')])
        self.list.setRootIsDecorated(False)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        lay.addWidget(self.list, 3)
        B = QDialogButtonBox.StandardButton
        self.buttons = QDialogButtonBox(B.Ok | B.Cancel)
        self.files_button = self.buttons.button(B.Ok)
        self.files_button.setText(tr('Sprachdateien anlegen'))
        self.buttons.button(B.Cancel).setText(tr('Abbrechen'))
        self.open_button = self.buttons.addButton('', QDialogButtonBox.ButtonRole.ActionRole)
        self.open_button.setToolTip(tr('Ändert die Texte der geöffneten Datei; gespeichert wird sie erst mit „Speichern“'))
        self.open_button.clicked.connect(self._accept_open)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self.refresh()
        for i, n in enumerate(table.languages):                # a column without any text makes no file
            if self.plans[n].count or self.plans[n].same:
                self.languages.topLevelItem(i).setCheckState(0, Qt.CheckState.Checked)
        self.languages.setCurrentItem(self.languages.topLevelItem(0))
        self.languages.currentItemChanged.connect(lambda *_: self._show())
        self.languages.itemChanged.connect(lambda *_: self._enable())
        self._show()

    @property
    def language(self) -> str:
        """The language whose notes are shown."""
        it = self.languages.currentItem()
        return it.text(0) if it is not None else self.table.languages[0]

    def chosen(self) -> list[str]:
        items = [self.languages.topLevelItem(i) for i in range(self.languages.topLevelItemCount())]
        return [it.text(0) for it in items if it.checkState(0) == Qt.CheckState.Checked]

    def _accept_open(self):
        self.into_open = True
        self.accept()

    def refresh(self):
        for i, n in enumerate(self.table.languages):
            p = self.plans[n] = translation.plan(self.doc, self.table.column(n), self.menus.isChecked(), self.repeat.isChecked())
            refused = sum(x.refused for x in p.notes)
            parts = [tr('{n} übersetzt', n=p.count + p.same)]
            for count, text in ((p.empty, tr('{n} fehlen', n=p.empty)), (refused, tr('{n} abgelehnt', n=refused)),
                                (len(p.notes) - refused, tr('{n} Hinweise', n=len(p.notes) - refused))):
                if count:
                    parts.append(text)
            self.languages.topLevelItem(i).setText(2, ', '.join(parts))
        for i in range(3):
            self.languages.resizeColumnToContents(i)
            self.languages.setColumnWidth(i, self.languages.columnWidth(i) + 16)
        self._show()

    def _show(self):
        """Notes about the current language."""
        notes = self.plans[self.language].notes
        self.summary.setText(tr('{language}: Hinweise zu {n} Texten', language=self.language, n=len(notes)) if notes else
                             tr('{language}: keine Hinweise', language=self.language))
        self.list.clear()
        for n in notes:
            it = QTreeWidgetItem([n.key, n.text, (tr('Nicht übernommen: {what}', what=n.what) if n.refused else n.what)])
            it.setFont(1, theme.gem_font())
            for i in (1, 2):
                it.setToolTip(i, it.text(i))
            self.list.addTopLevelItem(it)
        for i, limit in ((0, 120), (1, 300)):
            self.list.resizeColumnToContents(i)
            self.list.setColumnWidth(i, min(limit, self.list.columnWidth(i) + 12))
        self._enable()

    def _enable(self):
        self.files_button.setEnabled(bool(self.chosen()))
        self.open_button.setText(tr('{language} in die geöffnete Datei übernehmen', language=self.language))
        self.open_button.setEnabled(self.plans[self.language].count > 0)
