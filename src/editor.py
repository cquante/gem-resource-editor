#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
GEM RSC Editor

On the left the tree: the RSC file as the root, below it the categories, below those their elements.
In the middle the overview (file or category) and one tab per opened element.
Changes go straight into the element's node; “Save” brings them into the file.

Usage:  python3 src/editor.py [--lang de|en] [FILE.RSC]
"""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

from PyQt6.QtCore import QEvent, QLibraryInfo, QPoint, QSettings, QSize, Qt, QTimer, QTranslator
from PyQt6.QtGui import QAction, QActionGroup, QColor, QIcon, QImage, QKeySequence, QPalette
from PyQt6.QtWidgets import (QApplication, QDockWidget, QFileDialog, QLabel, QMainWindow, QMenu, QMessageBox,
                             QScrollArea, QStackedWidget, QTabBar, QTabWidget, QToolBar, QTreeWidget, QTreeWidgetItem,
                             QWidget)

import alerts
import clip
import create
import dialogs
import extobj
import header
import i18n
import imageexport
import imageimport
import objdraw
import objinfo
import rsc
import source
import templates
import theme
import translation
import writer
from canvas import pix_image
from compareview import ComparisonView
from document import Document, Element, ImageElement, TextElement, TreeElement, level_colors
from i18n import N_, tr
from imageeditor import IMAGE_FILTER, ImageEditor
from helppanel import HelpPanel
from notepanel import NotePanel
from objecteditor import IMAGE_OBJECTS, ObjectEditor, grow_objects
from palettes import PALETTES
from searchpanel import SearchPanel
from texteditors import EDITORS, TextEditor
from translationdialog import LanguagesDialog, TranslationDialog
from views import KEY, CategoryView, ElementTree, ErrorView, FileOverview, GoneView, NameDelegate, PrefixDialog

APP_NAME = N_('GEM-RSC-Editor')
VERSION = '0.48'
THREED = (('emutos', N_('Wie EmuTOS')), ('tos4', N_('Wie TOS 4.02 bis 4.04 (Falcon)')), ('', N_('Ohne, wie bis TOS 4.01')))
TABLE_FILES = N_('Tabellen (*.csv *.CSV *.tsv *.txt);;Alle Dateien (*)')
CATEGORIES = (('menu', N_('Menüs')), ('dialog', N_('Dialoge')), ('alert', N_('Alerts|Kategorie')), ('string', N_('Strings|Kategorie')),
              ('ted', N_('TEDINFOs')), ('icon', N_('Icons|Kategorie')), ('cicon', N_('Farb-Icons|Kategorie')), ('image', N_('Bitmaps|Kategorie')),
              ('cursor', N_('Mauszeiger')))
IMAGE_KINDS = ('icon', 'cicon', 'image', 'cursor')
PICTURE_KINDS = (*IMAGE_KINDS, 'dialog', 'menu', 'alert')              # can be exported as pictures
DOCKS = (('colors', N_('Farben')), ('levels', N_('Farbstufen')), ('preview', N_('Vorschau')),
         ('props', N_('Eigenschaften')))
DOT = ' ●'                             # marks “changed, not yet in the file”


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = QSettings('gem-resource-editor', 'editor')
        self.doc: Document | None = None
        self.nodes: dict[tuple, QTreeWidgetItem] = {}
        self.where: tuple = ('file',)               # what the overview shows
        self.tabs_by_key: dict[tuple, QWidget] = {}
        self.loose: tuple | None = None             # tab that the next click may replace
        self.palette_key = self._setting('palette', PALETTES, 'tt')
        self.screen_key = self._setting('screen', objdraw.SCREEN_MODES, 'vga16')
        count, _, between = self.settings.value('prefix', '0 _', type=str).partition(' ')
        ObjectEditor.prefix = int(count) if count.isdigit() else 0, between
        self._stepping, self._followed = False, None             # see _whole_file()
        self.threed = self.settings.value('threed', 'emutos', type=str)
        self.threed = {'false': '', '': '', 'tos4': 'tos4'}.get(self.threed, 'emutos')         # up to 0.36 it was on or off
        self.extras = self._setting('extras', dict(extobj.STYLES), 'all')
        self._stale = False
        self._dragged = ''                          # what is being dragged over the window
        self._drop_item: QTreeWidgetItem | None = None
        self._own: list[Element] = []               # elements being dragged out of this window
        self._fresh_layout = False                  # divide the docks sensibly when first shown

        self.tree = ElementTree()
        self.tree.dragged.connect(lambda keys: self.drag_out(self.tree, keys))
        self.tree.setHeaderHidden(True)
        self.tree.setFrameShape(QTreeWidget.Shape.NoFrame)
        self.tree.setIconSize(QSize(20, 20))
        self.tree.setMinimumWidth(230)
        self.tree.itemClicked.connect(lambda it: self.open_key(it.data(0, KEY)))
        self.tree.itemActivated.connect(lambda it: self.open_key(it.data(0, KEY), keep=True))
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        a = QAction(self.tree)
        a.setShortcut(QKeySequence(QKeySequence.StandardKey.Delete))
        a.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        a.triggered.connect(lambda: self._delete_node())
        self.tree.addAction(a)
        self._clipboard_keys(self.tree)
        self.tree.setItemDelegate(NameDelegate(self.tree, lambda key: self.element(key), lambda: self.doc.name_limit, self._rename))
        self.tree.setEditTriggers(QTreeWidget.EditTrigger.NoEditTriggers)
        self.tree_dock = QDockWidget(tr('Resource'))
        self.tree_dock.setObjectName('tree')
        self.tree_dock.setWidget(self.tree)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.tree_dock)

        self.notes = NotePanel()
        self.notes_dock = QDockWidget(tr('Kommentar'))
        self.notes_dock.setObjectName('notes')
        self.notes_dock.setWidget(self.notes)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.notes_dock)

        self.help = HelpPanel()
        self.help_dock = QDockWidget(tr('Sprechblasen'))
        self.help_dock.setObjectName('help')
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QScrollArea.Shape.NoFrame)
        area.setWidget(self.help)
        self.help_dock.setWidget(area)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.help_dock)
        self.tabifyDockWidget(self.notes_dock, self.help_dock)
        self.notes_dock.raise_()

        self.search = SearchPanel()
        self.search.chosen.connect(self._open_hit)
        self.search.status.connect(lambda text: self.statusBar().showMessage(text, 12000))
        self.search_dock = QDockWidget(tr('Suche'))
        self.search_dock.setObjectName('search')
        self.search_dock.setWidget(self.search)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.search_dock)
        self.search_dock.hide()

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.tabBarDoubleClicked.connect(self._keep_index)
        self.setCentralWidget(self.tabs)
        self.overview = QStackedWidget()
        self.welcome = QLabel(tr('Eine RSC-Datei öffnen oder hierher ziehen'))
        self.welcome.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.file_view = FileOverview()
        self.file_view.category.connect(lambda k: self.open_key(('category', k)))
        self.category_view = CategoryView()
        self.category_view.wanted.connect(lambda: self.create(self.where[1]))
        self.category_view.tiles.dragged.connect(lambda keys: self.drag_out(self.category_view.tiles, keys))
        self.template_menu = QMenu(self)
        self._fill_templates(self.template_menu)
        self._clipboard_keys(self.category_view.tiles)
        self._clipboard_keys(self.category_view.table)
        self.category_view.opened.connect(lambda k: self.open_key(k, keep=True))
        for w in (self.welcome, self.file_view, self.category_view):
            self.overview.addWidget(w)
        self.tabs.addTab(self.overview, tr('Übersicht'))
        for side in (QTabBar.ButtonPosition.LeftSide, QTabBar.ButtonPosition.RightSide):
            self.tabs.tabBar().setTabButton(0, side, None)

        self.docks: dict[str, QDockWidget] = {}
        self.dock_wanted: dict[str, bool] = {}
        for key, title in DOCKS:
            d = QDockWidget(tr(title))
            d.setObjectName(key)
            d.setWidget(QStackedWidget())
            d.widget().setMinimumWidth(290)
            self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d)
            self.docks[key] = d
            self.dock_wanted[key] = self.settings.value(f'dock/{key}', True, type=bool)

        self.tabifyDockWidget(self.docks['levels'], self.docks['props'])
        self.docks['levels'].raise_()
        self._build_menus()
        self.tabs.currentChanged.connect(self._tab_changed)
        self.setAcceptDrops(True)
        self.resize(1360, 860)
        if self.settings.value('geometry') is not None:
            self.restoreGeometry(self.settings.value('geometry'))
            self.restoreState(self.settings.value('windowState'))
            if not self.settings.value('dock/help', False, type=bool):                        # new since the layout was stored
                self.tabifyDockWidget(self.notes_dock, self.help_dock)
                self.notes_dock.raise_()
        else:
            self.resizeDocks([self.tree_dock], [270], Qt.Orientation.Horizontal)
            self.resizeDocks([self.tree_dock, self.notes_dock], [600, 170], Qt.Orientation.Vertical)
            self._fresh_layout = True
        self.statusBar()
        self._show_docks()
        self._show_note()
        self._update_actions()

    def _setting(self, name: str, allowed, default: str) -> str:
        v = self.settings.value(name, default)
        return v if v in allowed else default

    @property
    def pal(self):
        return PALETTES[self.palette_key][1]

    @property
    def screen_mode(self) -> objdraw.ScreenMode:
        return replace(objdraw.SCREEN_MODES[self.screen_key], extras=self.extras)

    def _clipboard_keys(self, w: QWidget):
        """Ctrl+C and Ctrl+V only while the widget has the focus: editors have their own meaning for them."""
        for key, slot in ((QKeySequence.StandardKey.Copy, self.copy_to_clipboard), (QKeySequence.StandardKey.Paste, self.paste_clipboard)):
            a = QAction(w)
            a.setShortcut(QKeySequence(key))
            a.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            a.triggered.connect(lambda _=False, s=slot: s())
            w.addAction(a)

    # ------------------------------------------------------------------ Menus

    def _build_menus(self):
        def act(menu, icon, text, slot, key=None):
            a = QAction(theme.icon(icon) if icon else QIcon(), tr(text), self)
            a.triggered.connect(lambda: slot())
            if key:
                a.setShortcut(QKeySequence(key))
            menu.addAction(a)
            self.icon_actions.append((a, icon)) if icon else None
            return a

        self.icon_actions: list[tuple[QAction, str]] = []
        SK = QKeySequence.StandardKey
        m = self.menuBar().addMenu(tr('&Datei'))
        self.a_new = act(m, 'document-new', N_('Neu …|Datei'), self.new_file, SK.New)
        self.a_open = act(m, 'document-open', N_('Öffnen …'), self.open_dialog, SK.Open)
        self.recent_menu = m.addMenu(tr('Zuletzt geöffnet'))
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        self.a_reload = act(m, 'view-refresh', N_('Neu laden'), self.reload_file, 'Ctrl+R')
        m.addSeparator()
        self.a_save = act(m, 'document-save', N_('Speichern'), self.save, SK.Save)
        self.a_save_as = act(m, 'document-save-as', N_('Speichern unter …'), self.save_as, 'Ctrl+Shift+S')
        self.constants_menu = m.addMenu(tr('Konstanten schreiben'))
        for key, lang in header.LANGUAGES.items():
            self.constants_menu.addAction(tr(lang.title) + ' …', lambda k=key: self.write_constants(k))
        self.source_menu = m.addMenu(tr('Als Quelltext schreiben'))
        for key, (title, _) in source.LANGUAGES.items():
            self.source_menu.addAction(tr(title) + ' …', lambda k=key: self.write_source(k))
        self.a_compare = act(m, '', N_('Mit anderer Datei vergleichen …'), self.compare_dialog)
        self.translate_menu = m.addMenu(tr('Übersetzen'))
        self.translate_menu.addAction(tr('Tabelle der Texte schreiben') + ' …', lambda: self.write_table())
        self.translate_menu.addAction(tr('Übersetzte Tabelle einlesen') + ' …', lambda: self.read_table())
        m.addSeparator()
        act(m, '', N_('Beenden'), self.close, 'Ctrl+Q')
        m = self.menuBar().addMenu(tr('&Bearbeiten'))
        self.a_undo = act(m, 'edit-undo', N_('Rückgängig'), self.undo, SK.Undo)
        self.a_redo = act(m, 'edit-redo', N_('Wiederholen'), self.redo, 'Ctrl+Shift+Z')
        m.addSeparator()
        self.a_revert = act(m, '', N_('Änderungen am Element verwerfen'), self.revert)
        m.addSeparator()
        self.new_menu = m.addMenu(tr('Neues Element'))
        for kind, text in create.KINDS:
            if kind == 'dialog':
                self._fill_templates(self.new_menu.addMenu(tr(text)))
            else:
                self.new_menu.addAction(tr(text), lambda k=kind: self.create(k))
        self.a_search = act(m, 'edit-find', N_('Suchen und ersetzen …'), self.start_search, QKeySequence.StandardKey.Find)
        self.a_rename = act(m, '', N_('Umbenennen'), self.rename_current, 'F2')
        self.a_prefix = act(m, '', N_('Vorsilbe für Namen …'), self.choose_prefix)
        self.a_note = act(m, '', N_('Kommentieren'), self.comment_current, 'Shift+F2')
        self.a_help = act(m, '', N_('Hilfetext für BubbleGEM'), self.help_current, 'Ctrl+F2')
        self.a_clip_copy = act(m, 'edit-copy', N_('Element kopieren'), self.copy_to_clipboard, 'Ctrl+Shift+C')
        self.a_clip_paste = act(m, 'edit-paste', N_('Element einfügen'), self.paste_clipboard, 'Ctrl+Shift+V')
        self.a_replace = act(m, '', N_('Durch Zwischenablage ersetzen'), self.replace_by_clipboard)
        self.a_copy = act(m, '', N_('Element duplizieren'), self.copy_element)
        self.a_delete = act(m, 'edit-delete', N_('Element löschen'), self.delete_element)
        self.image_menu = self.menuBar().addMenu(tr('B&ild'))
        self.image_menu.aboutToShow.connect(self._fill_image_menu)
        self.image_menu.addAction(tr('(kein Bild geöffnet)')).setEnabled(False)

        m = self.menuBar().addMenu(tr('&Ansicht'))
        for title, items, current, slot in (
                (N_('Palette'), [(k, v[0]) for k, v in PALETTES.items()], self.palette_key, self.set_palette),
                (N_('Bildschirm'), [(k, v.name) for k, v in objdraw.SCREEN_MODES.items()], self.screen_key, self.set_screen),
                (N_('3D-Objekte'), THREED, self.threed, self.set_threed),
                (N_('Erweiterte Objekte'), extobj.STYLES, self.extras, self.set_extras)):
            sub, group = m.addMenu(tr(title)), QActionGroup(self)
            for key, text in items:
                a = sub.addAction(tr(text))
                a.setCheckable(True)
                a.setChecked(key == current)
                a.triggered.connect(lambda _=False, k=key, s=slot: s(k))
                group.addAction(a)
        m.addSeparator()
        m.addAction(self.tree_dock.toggleViewAction())
        m.addAction(self.notes_dock.toggleViewAction())
        m.addAction(self.help_dock.toggleViewAction())
        m.addAction(self.search_dock.toggleViewAction())
        self.dock_actions = {}
        for key, title in DOCKS:
            a = m.addAction(tr(title))
            a.setCheckable(True)
            a.setChecked(self.dock_wanted[key])
            a.toggled.connect(lambda on, k=key: self._want_dock(k, on))
            self.docks[key].toggleViewAction().triggered.connect(lambda on, a=a: a.setChecked(on))
            self.docks[key].installEventFilter(self)
            self.dock_actions[key] = a
        m = self.menuBar().addMenu(tr('&Hilfe'))
        act(m, '', N_('Über GEM-RSC-Editor'), self.about)

        bar = QToolBar(tr('Datei'))
        bar.setObjectName('mainbar')
        bar.setIconSize(QSize(22, 22))
        for a in (self.a_new, self.a_open, self.a_save, None, self.a_undo, self.a_redo):
            bar.addAction(a) if a else bar.addSeparator()
        self.addToolBar(bar)

    def _fill_recent(self):
        self.recent_menu.clear()
        for p in self.settings.value('recent', [], type=list):
            self.recent_menu.addAction(p, lambda p=p: self.load(p))

    def _fill_image_menu(self):
        self.image_menu.clear()
        ed = self.current_editor()
        if ed is None:
            self.image_menu.addAction(tr('(kein Bild geöffnet)')).setEnabled(False)
        else:
            self.image_menu.addActions(ed.edit_menu.actions())

    def about(self):
        QMessageBox.about(self, tr(APP_NAME), f'<h3>{tr(APP_NAME)} {VERSION}</h3><p>Copyright © 2026 Christian Quante</p><p>'
                          + tr('Freie Software unter der GNU GPL, Version 2 oder neuer. Schriften, Paletten und '
                               'Alert-Symbole aus EmuTOS (GPL 2 oder neuer), Programmsymbole aus KDE Breeze '
                               '(LGPL 3 oder neuer).') + '</p>')

    # ------------------------------------------------------------------ File

    def new_file(self):
        folder = self.doc.path.parent if self.doc else Path(self.settings.value('folder', str(Path.home())))
        if self.may_discard():
            self._show(Document(folder / 'NEU.RSC', create.empty_file()))

    def open_dialog(self):
        start = str(self.doc.path.parent) if self.doc else self.settings.value('folder', str(Path.home()))
        name, _ = QFileDialog.getOpenFileName(self, tr('RSC-Datei öffnen'), start,
                                              tr('GEM-Resource-Dateien (*.rsc *.RSC *.Rsc);;Alle Dateien (*)'))
        if name:
            self.load(name)

    def load(self, path: str | Path):
        if not self.may_discard():
            return
        try:
            doc = Document(path)
        except (rsc.RscError, OSError) as e:
            QMessageBox.critical(self, tr(APP_NAME), tr('{name} lässt sich nicht öffnen:\n{e}', name=path, e=e))
            return
        self._show(doc)
        self._remember(path)

    def _remember(self, path: str | Path):
        full = str(Path(path).resolve())
        recent = [full] + [p for p in self.settings.value('recent', [], type=list) if p != full]
        self.settings.setValue('recent', recent[:10])
        self.settings.setValue('folder', str(Path(full).parent))

    def reload_file(self):
        """Read the file again; what was not saved is lost. Tabs are opened again if their elements are still there."""
        if self.doc is None or self.doc.untitled:
            return
        B = QMessageBox.StandardButton
        if self.doc.modified and QMessageBox.warning(
                self, tr(APP_NAME), tr('{name} neu laden? Alle Änderungen seit dem letzten Speichern gehen verloren, auch der Verlauf '
                                       'für „Rückgängig“.', name=self.doc.path.name), B.Discard | B.Cancel, B.Cancel) != B.Discard:
            return
        try:
            doc = Document(self.doc.path)
        except (rsc.RscError, OSError) as e:
            QMessageBox.critical(self, tr(APP_NAME), tr('{name} lässt sich nicht öffnen:\n{e}', name=self.doc.path, e=e))
            return
        where, loose = self.where, self.tabs_by_key.get(self.loose)
        there = {(e.kind, e.index): e for e in doc.elements}
        named = {(e.kind, e.name): e for e in reversed(doc.elements) if e.nameable and e.name}

        def again(w: QWidget) -> Element | None:
            el = getattr(w, 'element', None)
            if el is None or el.new:
                return None
            # another program may have moved it
            return el.nameable and named.get((el.kind, el.saved_name)) or there.get((el.kind, el.index))
        tabs = [(again(w), w is not loose, w is self.tabs.currentWidget()) for w in map(self.tabs.widget, range(1, self.tabs.count()))]
        self._show(doc)
        self.open_key(where if where in self.nodes else ('file',))
        for el, keep, _ in tabs:
            if el is not None:
                self.open_key((el.kind, el.index), keep=keep)
        current = next((el for el, _, now in tabs if now), None)
        self.open_key((current.kind, current.index) if current is not None else self.where)
        self.statusBar().showMessage(tr('{name} neu geladen', name=doc.path.name), 8000)

    def _show(self, doc: Document):
        while self.tabs.count() > 1:
            self._drop_tab(1)
        self.doc = doc
        doc.listeners.append(self._changed)
        self.search.set_doc(doc)
        self._build_tree()
        self.open_key(('file',))
        self._update_actions()

    def may_discard(self) -> bool:
        if self.doc is None or not self.doc.modified:
            return True
        B = QMessageBox.StandardButton
        answer = QMessageBox.question(self, tr(APP_NAME), tr('{name} wurde geändert. Änderungen speichern?',
                                      name=self.doc.path.name), B.Save | B.Discard | B.Cancel, B.Save)
        return answer == B.Discard or (answer == B.Save and self.save())

    def save(self) -> bool:
        return self.doc is not None and (self.save_as() if self.doc.untitled else self._save(None))

    def save_as(self) -> bool:
        if self.doc is None:
            return False
        name, _ = QFileDialog.getSaveFileName(self, tr('Speichern unter'), str(self.doc.path),
                                              tr('GEM-Resource-Dateien (*.rsc *.RSC *.Rsc);;Alle Dateien (*)'))
        return bool(name) and self._save(name)

    def _save(self, name: str | None) -> bool:
        try:
            if (name is None or Path(name).resolve() == self.doc.path.resolve()) and self.doc.changed_on_disk():
                B = QMessageBox.StandardButton
                if QMessageBox.warning(self, tr(APP_NAME), tr('{name} wurde inzwischen von einem anderen Programm '
                                       'geändert. Trotzdem überschreiben?', name=self.doc.path.name),
                                       B.Yes | B.Cancel, B.Cancel) != B.Yes:
                    return False
            backup = self.doc.save(name)
        except (OSError, writer.WriteError, rsc.RscError) as e:
            QMessageBox.critical(self, tr(APP_NAME), tr('Speichern nicht möglich:\n{e}', e=e))
            return False
        if self.doc.name_notes:
            QMessageBox.warning(self, tr(APP_NAME), '\n'.join(self.doc.name_notes[:12]))
        text = tr('{name} gespeichert', name=self.doc.path.name)
        self.statusBar().showMessage(text + (tr(', Original gesichert als {bak}', bak=backup.name) if backup else ''), 8000)
        return True

    # ------------------------------------------------------------------ Tree

    def keys_of(self, cat: str) -> list[tuple[tuple, str]]:
        """Elements of a category: (key, label)."""
        return [((cat, e.index), e.title) for e in self.doc.of_kind(cat)]

    def _build_tree(self):
        self.tree.clear()
        self.nodes.clear()

        def node(parent, key, text) -> QTreeWidgetItem:
            it = QTreeWidgetItem(parent, [text])
            it.setData(0, KEY, key)
            it.setData(0, KEY + 1, text)
            self.nodes[key] = it
            return it

        root = node(self.tree, ('file',), self.doc.path.name)
        for cat, title in CATEGORIES:
            keys = self.keys_of(cat)
            count = sum(not e.gone for e in self.doc.of_kind(cat))
            it = node(root, ('category', cat), tr(title) + (f' ({count})' if keys else ''))
            if keys:
                f = it.font(0)
                f.setBold(True)
                it.setFont(0, f)
            else:
                it.setForeground(0, self.palette().brush(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text))
            for key, text in keys:
                child, el = node(it, key, text), self.element(key)
                if cat in IMAGE_KINDS:
                    self._node_icon(child, el)
                if el.gone:
                    f = child.font(0)
                    f.setStrikeOut(True)
                    child.setFont(0, f)
                    child.setForeground(0, self.palette().brush(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text))
        root.setExpanded(True)
        self._signature = self._elements()
        self._mark()

    def _node_icon(self, it: QTreeWidgetItem, el: ImageElement):
        if el.state is not None:
            it.setIcon(0, theme.tile_icon(self.draw_element(el), QSize(20, 20)))

    def element(self, key: tuple | None) -> ImageElement | TextElement | None:
        """The editable element of a node; None for the file and categories."""
        return next((e for e in self.doc.elements if (e.kind, e.index) == key), None)

    def draw_element(self, el: ImageElement):
        if el.state is None:
            return None
        r = el.state.draw(el.state.best_level(self.screen_mode.planes), self.pal, planes=self.screen_mode.planes)
        return theme.to_qimage(r) if r else None

    def _mark(self):
        """Mark changed nodes, their categories and the file with a dot."""
        changed = {(e.kind, e.index) for e in self.doc.elements if e.modified}
        cats = {('category', k) for k, _ in changed}
        marked = changed | cats | ({('file',)} if self.doc.modified else set())
        notes = {(e.kind, e.index): e.note for e in self.doc.elements}
        for key, it in self.nodes.items():
            text = it.data(0, KEY + 1) + (DOT if key in marked else '')
            if it.text(0) != text:
                it.setText(0, text)
            it.setToolTip(0, notes.get(key, ''))
        for i in range(1, self.tabs.count()):
            key = self._key_at(i)
            self.tabs.setTabText(i, self.tab_title(key) + (DOT if key in changed else ''))
        self.setWindowModified(self.doc.modified)
        self.setWindowTitle(f'{self.doc.path.name}[*] – {tr(APP_NAME)}')

    def _tree_menu(self, pos):
        it = self.tree.itemAt(pos)
        if it is None:
            return
        key = it.data(0, KEY)
        el = self.element(key)
        m = QMenu(self)
        m.addAction(tr('Öffnen'), lambda: self.open_key(key, keep=True))
        if key == ('file',):
            m.addAction(tr('Speichern'), self.save).setEnabled(self.doc.modified or self.doc.untitled)
        kinds = dict(create.KINDS)
        if key[0] == 'category' and key[1] in kinds:
            if key[1] == 'dialog':
                self._fill_templates(m.addMenu(self._new_text('dialog')))
            else:
                m.addAction(self._new_text(key[1]), lambda: self.create(key[1]))
        if key[0] == 'category' and key[1] in IMAGE_KINDS:
            m.addAction(tr('Aus Bilddatei …'), lambda: self.import_images(key[1])).setEnabled(not self._why_no_import(key[1]))
        if key[0] in PICTURE_KINDS or key[0] == 'category' and key[1] in PICTURE_KINDS:
            m.addAction(tr('Als PNG in einen Ordner exportieren …'), lambda: self.export_pictures([key])).setEnabled(
                any(not e.gone and e.state is not None for e in self._elements_at([key])))
        m.addSeparator()
        if key[0] != 'file':
            m.addAction(tr('Kopieren'), lambda: self.copy_to_clipboard([key])).setEnabled(
                any(not clip.why_not(e) for e in self._elements_at([key])))
        m.addAction(tr('Einfügen'), lambda: self.paste_clipboard(key))
        if el is not None and el.kind not in ('ted', 'menu', 'dialog'):
            m.addAction(tr('Durch Zwischenablage ersetzen'), lambda: self.replace_by_clipboard(el)).setEnabled(
                self._replacement(el) is not None)
        if el is not None and el.state is not None:
            m.addSeparator()
            m.addAction(tr('Rückgängig'), lambda: self.doc.undo(el)).setEnabled(bool(el.undo or el.gone))
            m.addAction(tr('Wiederholen'), lambda: self.doc.redo(el)).setEnabled(bool(el.redo))
            m.addAction(tr('Änderungen verwerfen'), lambda: self.doc.revert(el)).setEnabled(
                el.modified and el.saved is not None)
            m.addSeparator()
            m.addAction(tr('Umbenennen'), lambda: self.rename_element(el)).setEnabled(not el.gone)
            m.addAction(tr('Kommentieren'), lambda: self.comment_element(key)).setEnabled(el.nameable and not el.gone)
            m.addAction(tr('Duplizieren'), lambda: self.copy_element(el)).setEnabled(create.can_copy(el))
            if el.gone:
                m.addAction(tr('Wiederherstellen'), lambda: self.doc.restore(el))
            else:
                why = self.doc.why_kept(el)
                a = m.addAction(tr('Löschen'), lambda: self.delete_element(el))
                a.setEnabled(not why)
                a.setToolTip(why or a.text())
                m.setToolTipsVisible(True)
        m.exec(self.tree.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------------ Tabs

    def open_key(self, key: tuple | None, keep: bool = False):
        """Show a node: file and category in the overview, elements in a tab."""
        if key is None or self.doc is None:
            return
        if key[0] in ('file', 'category'):
            self.where = key
            self.show_overview()
            self.tabs.setCurrentIndex(0)
            self._select_node(key)
            return
        w = self.tabs_by_key.get(key)
        if w is None:
            if self.loose is not None:
                self._drop_tab(self.tabs.indexOf(self.tabs_by_key[self.loose]))
            w = self._make_tab(key)
            self.tabs_by_key[key] = w
            self.loose = key
            i = self.tabs.addTab(w, '')
            self.tabs.setTabToolTip(i, tr('Vorläufiger Reiter: der nächste Klick im Baum ersetzt ihn. '
                                          'Doppelklick oder eine Änderung behält ihn.'))
            self.tabs.tabBar().setTabTextColor(i, self.palette().color(QPalette.ColorRole.PlaceholderText))
        if keep:
            self.keep(key)
        self.tabs.setCurrentWidget(w)
        self._mark()
        self._select_node(key)

    def keep(self, key: tuple):
        if self.loose == key:
            self.loose = None
            i = self.tabs.indexOf(self.tabs_by_key[key])
            self.tabs.setTabToolTip(i, '')
            self.tabs.tabBar().setTabTextColor(i, QColor())           # back to the desktop's color

    def _keep_index(self, i: int):
        if i > 0:
            self.keep(self._key_at(i))

    def _key_at(self, i: int) -> tuple | None:
        w = self.tabs.widget(i)
        return next((k for k, v in self.tabs_by_key.items() if v is w), None)

    def tab_title(self, key: tuple) -> str:
        if key[0] == 'compare':
            return tr('Vergleich')
        el = self.element(key)
        if isinstance(el, ImageElement):
            return el.title
        text = el.title if el is not None else self.nodes[key].data(0, KEY + 1) if key in self.nodes else ''
        return text if len(text) <= 28 else text[:27] + '…'

    def _keep_widget(self, w: QWidget):
        """Numbers change when saving, therefore look up the key each time."""
        key = next((k for k, v in self.tabs_by_key.items() if v is w), None)
        if key is not None:
            self.keep(key)

    def _make_tab(self, key: tuple) -> QWidget:
        el = self.element(key)
        if el.gone:
            view = GoneView(el)
            view.restore.connect(lambda: self.doc.restore(el))
            return view
        if isinstance(el, TextElement) and el.state is not None:
            ed = EDITORS[el.kind](self.doc, el, lambda: (self.screen_mode, self.pal, self.threed))
            ed.pinned.connect(lambda: self._keep_widget(ed))
            ed.status.connect(self.statusBar().showMessage)
            return ed
        if el.state is not None:
            if isinstance(el, TreeElement):
                ed = ObjectEditor(self.doc, el, lambda: (self.screen_mode, self.pal, self.threed))
                ed.opened.connect(self._open_item)
                ed.selected.connect(lambda: self._show_note() if ed is self.tabs.currentWidget() else None)
                ed.pictures_wanted.connect(lambda: self.paste_pictures(ed))
            else:
                ed = ImageEditor(self.doc, el, self.pal, self.screen_mode.aspect)
                ed.resized.connect(lambda dw, dh: self._grow_objects(el, dw, dh))
            ed.pinned.connect(lambda: self._keep_widget(ed))
            ed.status.connect(self.statusBar().showMessage)
            for name, panel in ed.panels.items():
                area = QScrollArea()
                area.setWidgetResizable(True)
                area.setFrameShape(QScrollArea.Shape.NoFrame)
                area.setWidget(panel)
                ed.panels[name] = area
                self.docks[name].widget().addWidget(area)
            return ed
        view = ErrorView(self.tab_title(key), el.error or '')
        view.element = el
        return view

    def _open_item(self, el: ImageElement | TextElement):
        """Double click on an object of a dialog: edit its image or TEDINFO."""
        self.open_key((el.kind, el.index), keep=True)

    def draw_tree(self, el: TreeElement):
        lay = dialogs.layout(el.tree, self.screen_mode, self.doc.names)
        return dialogs.draw(lay, self.screen_mode, self.threed).rendered(self.pal) if lay else None

    def draw_alert(self, el: TextElement):
        raw = el.state.text if el.state else b''
        return alerts.render(raw, self.screen_mode, self.pal, self.threed)[1] if alerts.is_alert(raw) else None

    def close_tab(self, i: int):
        """Closing loses nothing: the state lives in the node."""
        if i > 0:
            self._drop_tab(i)

    def _drop_tab(self, i: int):
        key, w = self._key_at(i), self.tabs.widget(i)
        self.tabs_by_key.pop(key, None)
        if self.loose == key:
            self.loose = None
        self.tabs.removeTab(i)
        if isinstance(w, ComparisonView):
            w.forget()
        if isinstance(w, (ImageEditor, ObjectEditor)):
            for name, area in w.panels.items():
                self.docks[name].widget().removeWidget(area)
                area.deleteLater()
        w.deleteLater()

    def current_editor(self) -> ImageEditor | None:
        w = self.tabs.currentWidget()
        return w if isinstance(w, ImageEditor) else None

    def current_element(self) -> ImageElement | TextElement | None:
        return getattr(self.tabs.currentWidget(), 'element', None)

    def _tab_changed(self, i: int):
        if not self._stepping:
            self._followed = None
        w = self.tabs.widget(i)
        if w is self.overview and self.doc is not None and self._stale:
            self.show_overview()
        elif isinstance(w, ObjectEditor):
            w.reload()                                         # texts and images may have changed elsewhere
        self._show_docks()
        self._show_note()
        self._update_actions()
        self._select_node(self.where if i == 0 else self._key_at(i))

    def _select_node(self, key):
        it = self.nodes.get(key)
        if it is not None and self.tree.currentItem() is not it:
            self.tree.setCurrentItem(it)

    # ------------------------------------------------------------------ Docks

    def _show_docks(self):
        panels = getattr(self.tabs.currentWidget(), 'panels', {})
        for key, d in self.docks.items():
            if key in panels:
                d.widget().setCurrentWidget(panels[key])
            d.setVisible(key in panels and self.dock_wanted[key])
        if self.current_editor() is not None and self._fresh_layout:
            self._fresh_layout = False
            self.docks['levels'].raise_()
            QTimer.singleShot(0, lambda: self.resizeDocks([self.docks[k] for k in ('colors', 'levels', 'preview')],
                                                          [370, 290, 160], Qt.Orientation.Vertical))

    def _want_dock(self, key: str, on: bool):
        self.dock_wanted[key] = on
        self.settings.setValue(f'dock/{key}', on)
        self._show_docks()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Close:                 # close button of a dock
            for key, d in self.docks.items():
                if d is obj:
                    QTimer.singleShot(0, lambda k=key: self.dock_actions[k].setChecked(False))
        return super().eventFilter(obj, event)

    # ------------------------------------------------------------------ Overview

    def show_overview(self):
        self._stale = False
        if self.where == ('file',):
            try:
                data = self.doc.build()
            except writer.WriteError as e:
                data = self.doc.data
                self.statusBar().showMessage(tr('Speichern derzeit nicht möglich: {e}', e=e))
            counts = [(c, tr(t), len(self.keys_of(c))) for c, t in CATEGORIES]
            self.file_view.show_file(self.doc, data, counts)
            self.overview.setCurrentWidget(self.file_view)
            return
        cat = self.where[1]
        keys = self.keys_of(cat)
        title = f'{tr(dict(CATEGORIES)[cat])} ({len(keys)})'
        view = self.category_view
        view.new_button.setVisible(cat in dict(create.KINDS))
        if cat in dict(create.KINDS):
            view.new_button.setText(self._new_text(cat))
            view.new_button.setMenu(self.template_menu if cat == 'dialog' else None)
        mark = lambda e: '● ' if e.modified else ''
        if cat in IMAGE_KINDS:
            tiles = []
            for key, text in keys:
                el = self.element(key)
                info = tr('Fehler: {text}', text=el.error)
                if el.state is not None:
                    depth = ', '.join(str(1 << lv.planes) if lv.planes <= 8 else f'2^{lv.planes}'
                                      for lv in sorted(el.state.levels, key=lambda v: v.planes) if not lv.mono)
                    info = f'{el.state.w} × {el.state.h}' + (tr(' · {list} Farben', list=depth) if cat == 'cicon' and depth else '')
                tiles.append((key, f'{text}{DOT if el.modified else ""}\n{info}', lambda e=el: self.draw_element(e)))
            view.show_tiles(title, tiles, QSize(128, 96))
        elif cat in ('menu', 'dialog', 'alert'):
            def draw(key):
                el = self.element(key)
                if el is None:
                    return None
                r = self.draw_alert(el) if cat == 'alert' else self.draw_tree(el)
                return theme.to_qimage(r) if r else None
            view.show_tiles(title, [(k, text + (DOT if self.element(k).modified else ''), lambda k=k: draw(k))
                                    for k, text in keys], QSize(300, 180))
        elif cat == 'string':
            view.show_table(title, [tr('Nr.'), tr('Name'), tr('Text')],
                            [((cat, e.index), [mark(e) + str(e.index), e.name, rsc.to_edit(e.state.text) if e.state else e.error])
                             for e in self.doc.of_kind(cat)], (2,))
        else:
            view.show_table(title, [tr('Nr.'), tr('Text'), tr('Schablone'), tr('Gültigkeit'), tr('Schrift')],
                            [((cat, e.index), [mark(e) + str(e.index)] + (
                                [e.error] if e.state is None else
                                [*(rsc.to_edit(getattr(e.state, k)) for k in ('text', 'template', 'valid')),
                                 objinfo.FONT_NAMES.get(e.state.font, str(e.state.font))]))
                             for e in self.doc.of_kind(cat)], (1, 2, 3))
        self.overview.setCurrentWidget(view)

    # ------------------------------------------------------------------ Changes

    def _changed(self, el: ImageElement | None):
        """An element has a new state (or, after saving, all of them)."""
        if not self._stepping:
            self._followed = None
        if el is not None:
            key = (el.kind, el.index)
            it = self.nodes.get(key)
            if it is not None:
                it.setData(0, KEY + 1, el.title)
                if isinstance(el, ImageElement):
                    self._node_icon(it, el)
            w = self.tabs_by_key.get(key)
            if w is not None and el.gone != isinstance(w, GoneView):
                self._replace_tab(key)
            elif isinstance(w, (ImageEditor, TextEditor, ObjectEditor)):
                w.reload()
            self._follow()
        else:
            self._after_save()
        self._stale = True
        self.search.changed()
        if self.tabs.currentIndex() == 0:
            self.show_overview()
        self._mark()
        self._show_note()
        self._update_actions()

    def _elements(self) -> list[tuple]:
        """What the tree is built from."""
        return [(e.kind, e.index, id(e), e.gone) for e in self.doc.elements]

    def _follow(self):
        """Elements come and go; TEDINFOs do so with the objects showing them, and are named after them."""
        if self._elements() != self._signature:
            self._rebuild()
        for cat in ('ted', *IMAGE_KINDS):                      # named after objects
            for key, title in self.keys_of(cat):
                self.nodes[key].setData(0, KEY + 1, title)

    def _replace_tab(self, key: tuple):
        """Editor against notice of deletion and vice versa."""
        i, loose = self.tabs.indexOf(self.tabs_by_key[key]), self.loose == key
        current = self.tabs.currentIndex() == i
        self._drop_tab(i)
        if current:
            self._rebuild()
            self.open_key(key, keep=not loose)

    def _rebuild(self):
        """Build the tree anew; the tabs follow their elements, whose numbers may have changed."""
        there = {id(e) for e in self.doc.elements}
        loose = self.tabs_by_key.get(self.loose)
        for w in [w for w in self.tabs_by_key.values() if w.element is not None and id(w.element) not in there]:
            self._drop_tab(self.tabs.indexOf(w))
        self.tabs_by_key = {k if w.element is None else (w.element.kind, w.element.index): w for k, w in self.tabs_by_key.items()}
        self.loose = next((k for k, w in self.tabs_by_key.items() if w is loose), None)
        opened = [k for k, it in self.nodes.items() if it.isExpanded()]
        current = self.where if self.tabs.currentIndex() == 0 else self._key_at(self.tabs.currentIndex())
        self._build_tree()
        for k in opened:
            if k in self.nodes:
                self.nodes[k].setExpanded(True)
        self._select_node(current)

    def _after_save(self):
        self._rebuild()
        for w in self.tabs_by_key.values():
            if isinstance(w, ObjectEditor):
                w.reload()                                     # the note about numbers is settled

    # ------------------------------------------------------------------ Whole elements

    def _new_text(self, kind: str) -> str:
        return tr('Neu: {kind}', kind=tr(dict(create.KINDS)[kind]))

    def _fill_templates(self, m: QMenu):
        for i, (key, text) in enumerate(templates.DIALOGS):
            m.addAction(tr(text), lambda k=key: self.create('dialog', k))
            if not i:
                m.addSeparator()

    def create(self, kind: str, template: str = 'empty'):
        if self.doc is not None:
            el = create.create(self.doc, kind, template)
            self.open_key((el.kind, el.index), keep=True)

    def _why_no_import(self, kind: str) -> str:
        """A file has either mouse cursors or bitmaps: nothing else tells them apart (mforms.find)."""
        if kind == 'cursor' and any(not e.gone for e in self.doc.of_kind('image')):
            return tr('Mauszeiger sind nur in Dateien ohne Bitmaps möglich.')
        return ''

    def import_images(self, kind: str):
        names, _ = QFileDialog.getOpenFileNames(self, tr('Bild importieren'), str(self.doc.path.parent), tr(IMAGE_FILTER))
        self.insert_images(kind, self._read_images(names))

    def _read_images(self, names: list[str]) -> list[tuple[str, QImage]]:
        out, bad = [], []
        for n in names:
            img = imageimport.read_image(n)
            out.append((Path(n).name, img)) if not img.isNull() else bad.append(Path(n).name)
        if bad:
            self.statusBar().showMessage(tr('{name} lässt sich nicht als Bild lesen.', name=', '.join(bad)), 8000)
        return out

    def _adjusted(self, images: list[tuple[str, QImage]], kind: str, room: tuple[int, int] = (640, 400)):
        """Show the dialog for each picture; yields (kind, state, name) for a new element;
        for kind 'layers' a list of states. kind '': to be chosen; room: see default_size."""
        options, last, shown = None, kind, None
        ways = [] if kind else [*((k, text) for k, _, text in IMAGE_OBJECTS), ('layers', N_('Mehrfarbig aus Bitmaps (G_IMAGE)'))]
        look = lambda img, o: (imageimport.layer_preview(img, o, self.pal) if o.how == 'layers'
                               else imageimport.previews(imageimport.new_state(o.how, img, o, self.pal), self.pal))
        if kind in ('icon', 'image') and any(imageimport.colorful(img) for _, img in images):
            ways = [(k, text) for k, text in create.KINDS if k in (kind, 'cicon')]           # these two know no colors
        for i, (name, img) in enumerate(images):
            # only files have names worth keeping, not “clipboard” and the like
            called = self.doc.free_name(Path(name).stem) if Path(name).suffix else ''

            def defaults(k: str, img=img) -> imageimport.Options:
                size = imageimport.default_size('image' if k in ('cicon', 'layers') and not kind else k, img, room)       # in a dialog as large as it is
                o = imageimport.default_options(img, *size, how=k, colors=16 if k == 'cicon' else 2, masked=k != 'image')
                return replace(o, depths=imageimport.suggested_depths(img, o, self.pal)) if k == 'cicon' else o

            if options is not None and options.rest:
                fresh = defaults(last)
                if last in ('image', 'layers'):                            # bitmaps keep their own sizes, icons the chosen one
                    options = replace(options, w=fresh.w, h=fresh.h)
                elif options.keep and last != 'cursor' and img.width() * shown.height() != img.height() * shown.width():
                    w, h = imageimport.in_proportion(img, max(options.w, options.h))       # as large, but in its own shape
                    options = replace(options, w=w, h=h)
                if not options.picked:
                    options = replace(options, depths=fresh.depths)
                if options.fit == 'orig' and (img.width() > options.w or img.height() > options.h):
                    options = replace(options, fit='fit')
            else:
                if not last:
                    last = ('cicon' if imageimport.colorful(img) else 'image' if max(img.width(), img.height()) > 64
                            else 'cicon' if self.doc.of_kind('cicon') else 'icon')
                before, options = options, defaults(last)
                if before is not None:
                    options = replace(options, inks=before.inks, keep=before.keep)
                    if before.picked:
                        options = replace(options, depths=before.depths, picked=True)
                elif self.screen_mode.planes == 2:
                    options = replace(options, inks=0)
                title = (tr('Bild einfügen') if not kind else self._new_text(kind) if kind in dict(create.KINDS)
                         else tr('Neuer Mauszeiger')) + f' · {name}' + (f' ({i + 1}/{len(images)})' if len(images) > 1 else '')
                dlg = imageimport.ImportDialog(
                    self, img, options, lambda o, img=img: look(img, o),
                    title, tr('Anlegen') if kind else tr('Einfügen|Anpassungsdialog'),
                    (16, 16) if kind == 'cursor' else None, ways,
                    kind == 'cicon' or bool(ways), len(images) - i - 1, defaults if ways else None,
                    kind != 'image' or bool(ways), called, self.doc.name_limit)
                if not dlg.exec():
                    return
                options, shown = dlg.options(), img
                last, called = options.how, dlg.name.text()
            yield last, (imageimport.layers(img, options, self.pal)[0] if last == 'layers'
                         else imageimport.new_state(last, img, options, self.pal)), called

    def insert_images(self, kind: str, images: list[tuple[str, QImage]]):
        """New elements from pictures, each after a look at the result."""
        for k, state, name in self._adjusted(images, kind):
            el = self.doc.add(k, state, name)
            self.open_key((el.kind, el.index), keep=True)

    def place_images(self, ed: ObjectEditor, images: list[tuple[str, QImage]], at: tuple[int, int]):
        """New elements and at once objects showing them, one below the other."""
        for kind, state, name in self._adjusted(images, '', ed.room_at(at)):
            if kind == 'layers':
                with self.doc.together():
                    ed.place_layers([self.doc.add('image', s, quiet=True) for s in state], name, at)
                at = at[0], at[1] + state[0].h
                continue
            if kind != 'image':                                # no room for a text nobody has entered
                state = state.with_props(xicon=0, yicon=0, xtext=0, ytext=state.h, wtext=0, htext=0)
            with self.doc.together():
                el = self.doc.add(kind, state)
                el.hint = name                                 # goes to the object
                ed.place_image(el, at)
            at = at[0], at[1] + state.h

    def _place_own(self, ed: ObjectEditor, elements: list[ImageElement], at: tuple[int, int]):
        """Images of this file dragged onto a dialog: objects showing them, no copies."""
        for el in elements:
            ed.place_image(el, at)
            at = at[0], at[1] + el.state.h

    def _grow_objects(self, el: ImageElement, dw: int, dh: int):
        with self.doc.together(join=True):
            n = grow_objects(self.doc, el, dw, dh, self.screen_mode)
        self.statusBar().showMessage(tr('{n} Objekte angepasst; rückgängig machen lässt sich das im jeweiligen Dialog', n=n), 8000)

    def _elements_at(self, keys: list[tuple]) -> list[Element]:
        """The elements of the nodes; a category stands for all of its own."""
        return [e for key in keys for e in (self.doc.of_kind(key[1]) if key[0] == 'category' else [self.element(key)]) if e is not None]

    def pictures(self, elements: list[Element]) -> list[tuple[Element, str, QImage]]:
        """(element, file name, picture); images with their most colorful level, the others as drawn on the screen."""
        out = []
        for e in elements:
            if e.kind not in PICTURE_KINDS or e.state is None or e.gone:
                continue
            if isinstance(e, ImageElement):
                i = e.state.best_level(8)
                if not e.state.levels[i].editable:
                    continue
                img = pix_image(e.state.pix(i), level_colors(e.state, e.state.levels[i], self.pal))
            else:
                r = self.draw_alert(e) if e.kind == 'alert' else self.draw_tree(e)
                if r is None:
                    continue
                img = theme.to_qimage(r)
            out.append((e, imageexport.file_stem(self.doc.path.stem, e.title), img))
        return out

    def drag_out(self, source: QWidget, keys: list[tuple]):
        """Offer elements or whole categories to other programs as PNG files."""
        found = self.pictures(self._elements_at(keys))
        if found:
            self._own = [e for e, _, _ in found]
            self.statusBar().showMessage(tr('{n} Bilder: zum Exportieren in einen Ordner ziehen', n=len(found)))
            try:
                imageexport.drag(source, [(name, img) for _, name, img in found])
            except OSError as e:
                QMessageBox.critical(self, tr(APP_NAME), tr('Speichern nicht möglich:\n{e}', e=e))
            self._own = []
            self._show_drop(None)
            self.statusBar().clearMessage()
        if source is self.tree:                                # pressing the mouse has moved the selection
            self._select_node(self.where if self.tabs.currentIndex() == 0 else self._key_at(self.tabs.currentIndex()))

    def export_pictures(self, keys: list[tuple]):
        folder = QFileDialog.getExistingDirectory(self, tr('Als PNG exportieren'), str(self.doc.path.parent))
        if not folder:
            return
        try:
            done = imageexport.write_files([(name, img) for _, name, img in self.pictures(self._elements_at(keys))], Path(folder))
        except OSError as e:
            QMessageBox.critical(self, tr(APP_NAME), tr('Speichern nicht möglich:\n{e}', e=e))
            return
        self.statusBar().showMessage(tr('{n} Bilder exportiert', n=len(done)), 8000)

    def _chosen(self) -> list[tuple]:
        """Keys of what the user is dealing with: node of the tree, selection in the overview or open tab."""
        if self.tree.hasFocus() and self.tree.currentItem() is not None:
            return [self.tree.currentItem().data(0, KEY)]
        if self.tabs.currentIndex() > 0:
            return [self._key_at(self.tabs.currentIndex())]
        return self.category_view.selected() if self.where[0] == 'category' else []

    def copy_to_clipboard(self, keys: list[tuple] | None = None):
        """Elements with all their properties for this window or another one, a picture for other programs."""
        if self.doc is None:
            return
        say = lambda text: self.statusBar().showMessage(text, 8000)
        found = self._elements_at([k for k in (self._chosen() if keys is None else keys) if k != ('file',)])
        good = [e for e in found if not clip.why_not(e)]
        if not good:
            say(clip.why_not(found[0]) if found else tr('Es ist nichts ausgewählt.'))
            return
        image = next((img for _, _, img in self.pictures(good)), None) if len(good) == 1 else None
        try:
            QApplication.clipboard().setMimeData(clip.mime(good, image=image, common=self.doc.common_help))
        except writer.WriteError as e:
            say(tr('Kopieren nicht möglich: {e}', e=e))
            return
        text = tr('„{name}“ kopiert', name=good[0].title) if len(good) == 1 else tr('{n} Elemente kopiert', n=len(good))
        if len(good) < len(found):
            text += '; ' + tr('{n} nicht: {why}', n=len(found) - len(good), why=next(w for e in found if (w := clip.why_not(e))))
        say(text)

    def paste_clipboard(self, key: tuple | None = None):
        """Copied elements as new ones. key: node that says what a picture from another program becomes."""
        if self.doc is None:
            return
        say = lambda text: self.statusBar().showMessage(text, 8000)
        mime = QApplication.clipboard().mimeData()
        found = clip.from_mime(mime)
        if found is not None and found.entries:
            if any(e.kind == 'cursor' for e in found.entries) and self._why_no_import('cursor'):
                say(self._why_no_import('cursor'))
                return
            with self.doc.together():
                new = clip.paste(self.doc, found)
            self.open_key((new[0].kind, new[0].index) if len(new) == 1 else ('category', new[0].kind), keep=True)
            say(tr('„{name}“ eingefügt', name=new[0].title) if len(new) == 1 else tr('{n} Elemente eingefügt', n=len(new)))
            return
        if found is not None and found.objects is not None:
            say(tr('Objekte lassen sich nur in einen geöffneten Dialog oder ein Menü einfügen.'))
            return
        img = QApplication.clipboard().image()
        files = imageimport.image_files(mime) if mime is not None else []
        if img.isNull() and not files:
            say(tr('In der Zwischenablage ist nichts, was sich hier einfügen lässt.'))
            return
        key = key or next(iter(self._chosen()), self.where)
        kind = key[1] if key[0] == 'category' else key[0]
        if kind not in IMAGE_KINDS:
            say(tr('Für ein Bild aus einem anderen Programm zuerst Icons, Farb-Icons oder Bitmaps wählen.'))
        elif self._why_no_import(kind):
            say(self._why_no_import(kind))
        else:
            self.insert_images(kind, self._read_images(files) if files else [(tr('Zwischenablage'), img)])

    def paste_pictures(self, ed: ObjectEditor):
        """Ctrl+V in a dialog without objects on the clipboard: copied images or a picture from another program as new objects."""
        say = lambda text: self.statusBar().showMessage(text, 8000)
        mime = QApplication.clipboard().mimeData()
        found, types = clip.from_mime(mime), {kind: typ for kind, typ, _ in IMAGE_OBJECTS}
        if not ed.can_place():
            say(tr('In der Zwischenablage ist nichts, was sich hier einfügen lässt.'))
        elif found is not None and found.entries:
            if any(e.kind not in types for e in found.entries):
                say(tr('Ganze Dialoge und Texte lassen sich nur im Baum einfügen (Umschalt+Strg+V).'))
                return
            for el in clip.shared_images(self.doc, found):
                ed.add_image(types[el.kind], el)
        else:
            img = QApplication.clipboard().image()
            files = imageimport.image_files(mime) if mime is not None else []
            if img.isNull() and not files:
                say(tr('In der Zwischenablage ist nichts, was sich hier einfügen lässt.'))
                return
            self.place_images(ed, self._read_images(files) if files else [(tr('Zwischenablage'), img)], ed.middle())

    def _replacement(self, el: Element | None):
        """State on the clipboard that can take the place of the element's own, or None."""
        found = clip.from_mime(QApplication.clipboard().mimeData())
        if el is None or el.gone or el.state is None or found is None or len(found.entries) != 1:
            return None
        e = found.entries[0]
        return create.fitting(e.el.state) if e.kind == el.kind and el.kind not in ('menu', 'dialog', 'ted') else None

    def replace_by_clipboard(self, el: Element | None = None):
        """All properties of the copied element; name, number and the objects showing it stay."""
        el = el or self.current_element()
        state = self._replacement(el)
        if state is None:
            self.statusBar().showMessage(tr('Dafür muss genau ein Bild oder Text derselben Art in der Zwischenablage liegen.'), 8000)
            return
        self.open_key((el.kind, el.index), keep=True)
        self.doc.edit(el, state)

    def copy_element(self, el=None):
        el = el or self.current_element()
        if el is not None and create.can_copy(el):
            new = create.copy(self.doc, el)
            self.open_key((new.kind, new.index), keep=True)

    def delete_element(self, el=None):
        el = el or self.current_element()
        if el is None or el.gone:
            return
        why = self.doc.why_kept(el)
        if why:
            self.statusBar().showMessage(tr('Löschen nicht möglich. {why}', why=why), 8000)
        else:
            self.doc.delete(el)

    def rename_current(self):
        """F2: the selected object in a dialog or menu, otherwise the element."""
        w = self.tabs.currentWidget()
        if isinstance(w, ObjectEditor) and not self.tree.hasFocus():
            self.dock_actions['props'].setChecked(True)
            w.name.start()
        else:
            self.rename_element(self.current_element())

    def choose_prefix(self):
        w = self.tabs.currentWidget()
        dialog = PrefixDialog(*ObjectEditor.prefix, w.element.name if isinstance(w, ObjectEditor) else '', self)
        if dialog.exec():
            ObjectEditor.prefix = dialog.values()
            self.settings.setValue('prefix', f'{ObjectEditor.prefix[0]} {ObjectEditor.prefix[1]}')
            if isinstance(w, ObjectEditor):
                w.reload()

    def rename_element(self, el):
        if el is None or el.gone or el.state is None:
            return
        if not el.nameable:
            self.statusBar().showMessage(tr('Heißt wie das Objekt, das es zeigt; der Name gehört dorthin.'), 8000)
            return
        it = self.nodes[el.kind, el.index]
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
        self.tree.scrollToItem(it)
        self.tree.editItem(it, 0)

    def _show_note(self):
        self.notes.show_view(self.doc, self.tabs.currentWidget())
        self.help.show_view(self.doc, self.tabs.currentWidget())

    def help_current(self):
        """Ctrl+F2: like commenting."""
        self.help_dock.show()
        self.help_dock.raise_()
        self.help.start(self.tree.hasFocus())

    def comment_current(self):
        """Shift+F2: the selected object in a dialog or menu, otherwise the element."""
        self.notes_dock.show()
        self.notes_dock.raise_()
        self.notes.start(self.tree.hasFocus())

    def comment_element(self, key: tuple):
        self.open_key(key)
        self.notes_dock.show()
        self.notes_dock.raise_()
        self.notes.start(True)

    def _rename(self, el, name: str):
        self.doc.rename(el, name)
        if name and self.doc.uses_of_name(name) > 1:
            self.statusBar().showMessage(tr('Den Namen „{name}“ gibt es mehrfach', name=name), 8000)

    def write_constants(self, language: str):
        lang = header.LANGUAGES[language]
        self._write_for_programs(tr('Konstanten schreiben'), lang.title, lang.suffix, header.find, language, self.doc.write_constants)

    def write_source(self, language: str):
        title, suffix = source.LANGUAGES[language]
        self._write_for_programs(tr('Quelltext schreiben'), title, suffix, source.find, language,
                                 lambda path, lang: source.write(self.doc, path, lang))

    def _write_for_programs(self, caption: str, title: str, suffix: str, find, language: str, write):
        """The numbers have to match the file, therefore save first."""
        if self.doc.modified or self.doc.untitled:
            B = QMessageBox.StandardButton
            if QMessageBox.question(self, tr(APP_NAME), tr('Die Ausgabe muss zur gespeicherten Datei passen. Jetzt speichern?'),
                                    B.Save | B.Cancel, B.Save) != B.Save or not self.save():
                return
        path = self.doc.path
        fit = lambda s: s.upper() if path.suffix.isupper() else s
        start = next((p for p, k in find(path).items() if k == language), path.with_suffix(fit(suffix)))
        name, _ = QFileDialog.getSaveFileName(self, caption, str(start),
                                              f'{tr(title)} (*{suffix} *{suffix.upper()});;' + tr('Alle Dateien (*)'))
        if not name:
            return
        target = Path(name) if Path(name).suffix else Path(name).with_suffix(fit(suffix))
        if target.resolve() == path.resolve():
            QMessageBox.critical(self, tr(APP_NAME), tr('Das ist die Resource-Datei selbst.'))
            return
        try:
            problems = write(target, language)
        except OSError as e:
            QMessageBox.critical(self, tr(APP_NAME), tr('Speichern nicht möglich:\n{e}', e=e))
            return
        if problems:
            QMessageBox.warning(self, tr(APP_NAME), '\n'.join(problems[:12]))
        self.statusBar().showMessage(tr('{name} geschrieben', name=target.name), 8000)

    def _table_path(self) -> Path:
        return self.doc.path.with_name(self.doc.path.stem + '.csv')

    def write_table(self):
        """All texts for a translator; an existing table is brought up to date."""
        name, _ = QFileDialog.getSaveFileName(self, tr('Tabelle der Texte schreiben'), str(self._table_path()),
                                              tr(TABLE_FILES), options=QFileDialog.Option.DontConfirmOverwrite)
        if not name:
            return
        path = Path(name) if Path(name).suffix else Path(name).with_suffix('.csv')
        if path.resolve() == self.doc.path.resolve():
            QMessageBox.critical(self, tr(APP_NAME), tr('Das ist die Resource-Datei selbst.'))
            return
        old = translation.is_table(path) if path.exists() else None
        B = QMessageBox.StandardButton
        ask = lambda text: QMessageBox.question(self, tr(APP_NAME), text, B.Yes | B.Cancel, B.Cancel) == B.Yes
        if path.exists() and old is None and not ask(tr('{name} ist keine Übersetzungstabelle. Ersetzen?', name=path.name)):
            return
        dialog = LanguagesDialog(self, self.doc, old or translation.Table(), path.name)
        if not dialog.exec():
            return
        if dialog.lost and not ask(tr('{n} Übersetzungen in {name} passen zu keinem Text dieser Resource und gehen verloren. Trotzdem schreiben?',
                                      n=dialog.lost, name=path.name)):
            return
        try:
            self.doc._write(path, dialog.data)
        except OSError as e:
            QMessageBox.critical(self, tr(APP_NAME), tr('Speichern nicht möglich:\n{e}', e=e))
            return
        self.statusBar().showMessage(tr('{name} geschrieben', name=path.name), 8000)

    def read_table(self):
        name, _ = QFileDialog.getOpenFileName(self, tr('Übersetzte Tabelle einlesen'), str(self._table_path()), tr(TABLE_FILES))
        if not name:
            return
        try:
            table = translation.read(Path(name).read_bytes())
            if not table.languages:
                raise translation.TableError(tr('Die Tabelle hat keine Spalte mit einer Sprache.'))
        except (OSError, translation.TableError) as e:
            QMessageBox.critical(self, tr(APP_NAME), str(e))
            return
        dialog = TranslationDialog(self, self.doc, table, Path(name).name)
        if not dialog.exec():
            return
        if dialog.into_open:
            p = dialog.plans[dialog.language]
            translation.apply(self.doc, p)
            self.statusBar().showMessage(tr('{n} Texte übernommen; in die Datei kommen sie mit „Speichern“', n=p.count), 8000)
        else:
            self._language_files(dialog)

    def _language_files(self, dialog: TranslationDialog):
        """A file for each chosen language, made from the opened one as it is on the disk."""
        B = QMessageBox.StandardButton
        if self.doc.modified or self.doc.untitled:
            if QMessageBox.question(self, tr(APP_NAME), tr('Die Sprachdateien entstehen aus der gespeicherten Datei. Jetzt speichern?'),
                                    B.Save | B.Cancel, B.Save) != B.Save or not self.save():
                return
        languages = dialog.chosen()
        targets = translation.targets(self.doc.path, dialog.table.languages)             # saving may have named the file
        there = [targets[n].name for n in languages if targets[n].exists()]
        if there and QMessageBox.question(
                self, tr(APP_NAME), tr('Schon vorhanden: {list}\n\nNeu anlegen? Was darin von Hand geändert wurde, etwa breitere Knöpfe, geht verloren.',
                                       list=', '.join(there)), B.Yes | B.Cancel, B.Cancel) != B.Yes:
            return
        report, failed = [], False
        for n in languages:
            name = targets[n].name
            try:
                p, notes = translation.create(self.doc.path, targets[n], dialog.table.column(n), dialog.menus.isChecked(), dialog.repeat.isChecked())
            except (OSError, writer.WriteError, rsc.RscError) as e:
                report.append(tr('{name}: nicht geschrieben, {e}', name=name, e=e))
                failed = True
                continue
            refused = sum(x.refused for x in p.notes)
            report.append(tr('{name}: {n} Texte übersetzt', name=name, n=p.count + p.same)
                          + (', ' + tr('{n} fehlen', n=p.empty) if p.empty else '') + (', ' + tr('{n} abgelehnt', n=refused) if refused else ''))
            report += notes
        (QMessageBox.warning if failed else QMessageBox.information)(self, tr('Sprachdateien'), '\n'.join(report))

    # ------------------------------------------------------------------ Search

    def start_search(self):
        self.search_dock.show()
        self.search_dock.raise_()
        self.search.start()

    def _open_hit(self, el: Element, obj: int | None):
        """Show a hit; the keyboard stays where it is, so that one can go on to the next."""
        focus = QApplication.focusWidget()
        self.open_key((el.kind, el.index))
        w = self.tabs.currentWidget()
        if obj is not None and isinstance(w, ObjectEditor) and not w.testing:
            w.select(obj)
        if focus is not None and self.search.isAncestorOf(focus):
            focus.setFocus()

    # ------------------------------------------------------------------ Comparison

    def compare_dialog(self):
        name, _ = QFileDialog.getOpenFileName(self, tr('Mit welcher Datei vergleichen?'), str(self.doc.path),
                                              tr('GEM-Resource-Dateien (*.rsc *.RSC *.Rsc *.bak);;Alle Dateien (*)'))
        if name:
            self.compare_with(Path(name))

    def _other_file(self, path: Path) -> Document | None:
        try:
            return Document(path)
        except (OSError, rsc.RscError) as e:
            QMessageBox.critical(self, tr(APP_NAME), f'{path.name}: {e}')
            return None

    def compare_with(self, path: Path):
        """There is one comparison at a time; the file itself shows what was changed since saving."""
        other, key = self._other_file(path), ('compare',)
        if other is None:
            return
        if key in self.tabs_by_key:
            self._drop_tab(self.tabs.indexOf(self.tabs_by_key[key]))
        view = ComparisonView(self.doc, other, lambda: (self.screen_mode, self.pal, self.threed))
        view.opened.connect(lambda k: self.open_key(k, keep=True))
        view.status.connect(self.statusBar().showMessage)
        view.delete_wanted.connect(self.delete_element)

        def again():
            new = self._other_file(view.other.path)
            if new is not None:
                view.set_other(new)
        view.reload_wanted.connect(again)
        self.tabs_by_key[key] = view
        self.tabs.setCurrentIndex(self.tabs.addTab(view, tr('Vergleich')))
        self.tabs.setTabToolTip(self.tabs.indexOf(view), str(path))

    def _delete_node(self):
        it = self.tree.currentItem()
        self.delete_element(self.element(it.data(0, KEY)) if it is not None else None)

    def _update_actions(self):
        el = self.current_element()
        self.a_save.setEnabled(self.doc is not None and (self.doc.modified or self.doc.untitled))
        self.new_menu.setEnabled(self.doc is not None)
        self.constants_menu.setEnabled(self.doc is not None)
        self.source_menu.setEnabled(self.doc is not None)
        self.translate_menu.setEnabled(self.doc is not None)
        self.a_search.setEnabled(self.doc is not None)
        self.a_compare.setEnabled(self.doc is not None)
        self.a_rename.setEnabled(bool(el and not el.gone and el.state is not None))
        self.a_note.setEnabled(bool(el and not el.gone and el.state is not None))
        self.a_help.setEnabled(self.a_note.isEnabled() and el.kind in ('dialog', 'menu', 'alert'))
        self.a_copy.setEnabled(bool(el and create.can_copy(el)))
        self.a_clip_copy.setEnabled(self.doc is not None)
        self.a_clip_paste.setEnabled(self.doc is not None)
        self.a_replace.setEnabled(bool(el and not el.gone and el.kind not in ('ted', 'menu', 'dialog')))
        self.a_delete.setEnabled(bool(el and not el.gone))
        self.a_save_as.setEnabled(self.doc is not None)
        whole = self._whole_file()
        self.a_undo.setEnabled(self.doc.can_undo if whole else bool(el and (el.undo or el.gone)))
        self.a_redo.setEnabled(self.doc.can_redo if whole else bool(el and el.redo))
        self.a_reload.setEnabled(self.doc is not None and not self.doc.untitled)
        self.a_revert.setEnabled(bool(el and el.modified and el.saved is not None))

    def _whole_file(self) -> bool:
        """
        Does undoing concern the last change in the whole file? Yes, if no element is open, and as long as the
        one that is was only opened by undoing.
        """
        el = self.current_element()
        return self.doc is not None and (el is None or el is self._followed)

    def undo(self):
        if self._whole_file():
            self._step(self.doc.undo_last, N_('Rückgängig gemacht: {what}'))
        elif self.current_element():
            self.doc.undo(self.current_element())

    def redo(self):
        if self._whole_file():
            self._step(self.doc.redo_last, N_('Wiederholt: {what}'))
        elif self.current_element():
            self.doc.redo(self.current_element())

    def _step(self, step, text: str):
        """Undo or redo something in the whole file and show the element, so that one sees what changed."""
        self._stepping = True
        try:
            els = {id(e): e for e in step()}
            shown = [e for e in els.values() if e in self.doc.elements]
            if len(shown) == 1 and not shown[0].gone:
                self.open_key((shown[0].kind, shown[0].index))
        finally:
            self._stepping = False
        self._followed = self.current_element()
        self._update_actions()
        if els:
            el = next(iter(els.values()))
            self.statusBar().showMessage(tr(text, what=el.title if len(els) == 1 else tr('{n} Elemente', n=len(els))), 8000)

    def revert(self):
        if self.current_element():
            self.doc.revert(self.current_element())

    # ------------------------------------------------------------------ Settings

    def set_palette(self, key: str):
        self.palette_key = key
        self.settings.setValue('palette', key)
        self._redraw()

    def set_screen(self, key: str):
        self.screen_key = key
        self.settings.setValue('screen', key)
        self._redraw()

    def set_extras(self, key: str):
        self.extras = key
        self.settings.setValue('extras', key)
        self._redraw()

    def set_threed(self, look: str):
        self.threed = look
        self.settings.setValue('threed', look)
        self._redraw()

    def _redraw(self):
        if self.doc is None:
            return
        for w in self.tabs_by_key.values():
            if isinstance(w, ImageEditor):
                w.set_palette(self.pal, self.screen_mode.aspect)
            elif isinstance(w, (TextEditor, ObjectEditor)):
                w.reload()
            elif isinstance(w, ComparisonView):
                w.refresh()
        for e in self.doc.images:
            self._node_icon(self.nodes[e.kind, e.index], e)
        self._stale = True
        if self.tabs.currentIndex() == 0:
            self.show_overview()

    # ------------------------------------------------------------------ Events

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, 'icon_actions'):
            for a, name in self.icon_actions:
                a.setIcon(theme.icon(name))
            for w in self.tabs_by_key.values():
                if isinstance(w, (ImageEditor, ObjectEditor)):
                    w.refresh_icons()

    def _drop_target(self, pos: QPoint) -> str | ImageEditor | ObjectEditor | None:
        """Where a picture dropped here belongs: a category of images, a pixel editor or a dialog."""
        w = self.childAt(pos)
        if self.doc is None or w is None:
            return None
        if self.tree.isAncestorOf(w):
            it = self.tree.itemAt(self.tree.viewport().mapFrom(self, pos))
            key = it.data(0, KEY) if it is not None else ('file',)
            kind = key[1] if key[0] == 'category' else key[0]
            return kind if kind in IMAGE_KINDS else None
        current = self.tabs.currentWidget()
        if not self.tabs.isAncestorOf(w):
            return None
        if isinstance(current, ImageEditor):
            return current
        if isinstance(current, ObjectEditor):
            return current if w is current.canvas and current.can_place() else None
        if current is self.overview and self.where[0] == 'category' and self.where[1] in IMAGE_KINDS:
            return self.where[1]
        return None

    def _refusal(self, target) -> str:
        """Why nothing can be dropped on the target after all."""
        if self._own and (all(e.kind == target for e in self._own) or self._own == [getattr(target, 'element', None)]):
            return tr('{n} Bilder: zum Exportieren in einen Ordner ziehen', n=len(self._own))
        return self._why_no_import(target) if isinstance(target, str) else ''

    def _show_drop(self, target):
        """Highlight the category a picture would go to."""
        if self._drop_item is not None and self._drop_item in self.nodes.values():
            self._drop_item.setData(0, Qt.ItemDataRole.BackgroundRole, None)
        self._drop_item = self.nodes.get(('category', target)) if isinstance(target, str) else None
        if self._drop_item is not None:
            color = self.palette().color(QPalette.ColorRole.Highlight)
            color.setAlpha(110)
            self._drop_item.setBackground(0, color)

    def dragEnterEvent(self, event):
        mime = event.mimeData()
        self._dragged = ('image' if imageimport.image_files(mime) else 'file' if imageimport.local_files(mime)
                         else 'image' if mime.hasImage() else '')
        if self._dragged:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()

    def dragMoveEvent(self, event):
        if self._dragged == 'image':
            target = self._drop_target(event.position().toPoint())
            why = self._refusal(target)
            self._show_drop(None if why else target)
            self.statusBar().showMessage(why or (
                tr('Bilder auf Icons, Farb-Icons, Bitmaps, in einen Pixel-Editor oder auf einen Dialog ziehen') if target is None else
                tr('Neues Element in „{kind}“', kind=tr(dict(CATEGORIES)[target])) if isinstance(target, str) else
                tr('In „{name}“ einfügen', name=target.element.title)))
            if target is None or why:
                event.ignore()
                return
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()

    def dragLeaveEvent(self, event):
        self._show_drop(None)
        self.statusBar().clearMessage()

    def dropEvent(self, event):
        mime, pos = event.mimeData(), event.position().toPoint()
        self.dragLeaveEvent(None)
        if self._dragged == 'file':
            name = imageimport.local_files(mime)[0]
            QTimer.singleShot(0, lambda: self.load(name))
        else:
            target = self._drop_target(pos)
            if target is None or self._refusal(target):
                return
            own = [e for e in self._own if e.kind in [k for k, _, _ in IMAGE_OBJECTS]]
            files = imageimport.image_files(mime)
            images = self._read_images(files) if files else [(tr('Bild'), QImage(mime.imageData()))]
            images = [e for e in images if not e[1].isNull()]
            if isinstance(target, str):
                start = lambda: self.insert_images(target, images)
            elif isinstance(target, ObjectEditor):
                c = target.canvas
                p = c.mapFrom(self, pos)
                at = p.x() // c.zoom, p.y() // (c.zoom * c.aspect)
                start = lambda: self._place_own(target, own, at) if own else self.place_images(target, images, at)
            else:
                cx, cy = target.canvas.cell()
                p = target.canvas.mapFrom(self, pos)
                start = lambda: images and target.insert_image(images[0][1], (p.x() // cx, p.y() // cy))
            QTimer.singleShot(0, start)                        # the program the picture comes from must not wait for the dialog
            self.activateWindow()
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()

    def closeEvent(self, event):
        if not self.may_discard():
            event.ignore()
            return
        self.settings.setValue('geometry', self.saveGeometry())
        self.settings.setValue('windowState', self.saveState())
        self.settings.setValue('dock/help', True)
        event.accept()


def take_language(argv: list[str]) -> list[str]:
    """Take --lang de|en or --lang=de|en from the command line and apply it."""
    out, i = [argv[0]], 1
    while i < len(argv):
        a = argv[i]
        if a == '--lang' and i + 1 < len(argv):
            i18n.set_language(argv[i + 1])
            i += 1
        elif a.startswith('--lang='):
            i18n.set_language(a.split('=', 1)[1])
        else:
            out.append(a)
        i += 1
    return out


def main() -> int:
    argv = take_language(sys.argv)
    app = QApplication(argv)
    app.setApplicationName(tr(APP_NAME))
    translator = QTranslator(app)
    if translator.load(f'qtbase_{i18n.LANG}', QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(translator)
    app.setDesktopFileName('gem-resource-editor')
    app.setWindowIcon(QIcon(str(Path(__file__).with_name('gem-resource-editor.svg'))))
    window = MainWindow()
    window.show()
    if len(argv) > 1:
        window.load(argv[1])
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
