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
from pathlib import Path

from PyQt6.QtCore import QEvent, QLibraryInfo, QSettings, QSize, Qt, QTimer, QTranslator
from PyQt6.QtGui import QAction, QActionGroup, QColor, QIcon, QKeySequence, QPalette
from PyQt6.QtWidgets import (QApplication, QDockWidget, QFileDialog, QLabel, QMainWindow, QMenu, QMessageBox,
                             QScrollArea, QStackedWidget, QTabBar, QTabWidget, QToolBar, QTreeWidget, QTreeWidgetItem,
                             QWidget)

import alerts
import dialogs
import i18n
import objdraw
import objinfo
import rsc
import theme
import writer
from document import Document, ImageElement, TextElement
from i18n import N_, tr
from imageeditor import ImageEditor
from palettes import PALETTES
from texteditors import EDITORS, TextEditor
from views import KEY, CategoryView, DetailView, FileOverview

APP_NAME = N_('GEM-RSC-Editor')
VERSION = '0.2'
CATEGORIES = (('menu', N_('Menüs')), ('dialog', N_('Dialoge')), ('alert', N_('Alerts|Kategorie')), ('string', N_('Strings|Kategorie')),
              ('ted', N_('TEDINFOs')), ('icon', N_('Icons|Kategorie')), ('cicon', N_('Farb-Icons|Kategorie')), ('image', N_('Bitmaps|Kategorie')),
              ('cursor', N_('Mauszeiger')))
IMAGE_KINDS = ('icon', 'cicon', 'image', 'cursor')
DOCKS = (('colors', N_('Farben')), ('levels', N_('Farbstufen')), ('preview', N_('Vorschau')),
         ('props', N_('Eigenschaften')))
LATER = N_('Hier nur zur Ansicht; der Editor dafür folgt in einer späteren Ausbaustufe.')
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
        self.threed = self.settings.value('threed', True, type=bool)
        self._stale = False
        self._fresh_layout = False                  # divide the docks sensibly when first shown

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setFrameShape(QTreeWidget.Shape.NoFrame)
        self.tree.setIconSize(QSize(20, 20))
        self.tree.setMinimumWidth(230)
        self.tree.itemClicked.connect(lambda it: self.open_key(it.data(0, KEY)))
        self.tree.itemActivated.connect(lambda it: self.open_key(it.data(0, KEY), keep=True))
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        self.tree_dock = QDockWidget(tr('Resource'))
        self.tree_dock.setObjectName('tree')
        self.tree_dock.setWidget(self.tree)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.tree_dock)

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
        else:
            self.resizeDocks([self.tree_dock], [270], Qt.Orientation.Horizontal)
            self._fresh_layout = True
        self.statusBar()
        self._show_docks()
        self._update_actions()

    def _setting(self, name: str, allowed, default: str) -> str:
        v = self.settings.value(name, default)
        return v if v in allowed else default

    @property
    def pal(self):
        return PALETTES[self.palette_key][1]

    @property
    def screen_mode(self) -> objdraw.ScreenMode:
        return objdraw.SCREEN_MODES[self.screen_key]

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
        self.a_open = act(m, 'document-open', N_('Öffnen …'), self.open_dialog, SK.Open)
        self.recent_menu = m.addMenu(tr('Zuletzt geöffnet'))
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        m.addSeparator()
        self.a_save = act(m, 'document-save', N_('Speichern'), self.save, SK.Save)
        self.a_save_as = act(m, 'document-save-as', N_('Speichern unter …'), self.save_as, 'Ctrl+Shift+S')
        m.addSeparator()
        act(m, '', N_('Beenden'), self.close, 'Ctrl+Q')
        m = self.menuBar().addMenu(tr('&Bearbeiten'))
        self.a_undo = act(m, 'edit-undo', N_('Rückgängig'), self.undo, SK.Undo)
        self.a_redo = act(m, 'edit-redo', N_('Wiederholen'), self.redo, 'Ctrl+Shift+Z')
        m.addSeparator()
        self.a_revert = act(m, '', N_('Änderungen am Element verwerfen'), self.revert)
        self.image_menu = self.menuBar().addMenu(tr('B&ild'))
        self.image_menu.aboutToShow.connect(self._fill_image_menu)
        self.image_menu.addAction(tr('(kein Bild geöffnet)')).setEnabled(False)

        m = self.menuBar().addMenu(tr('&Ansicht'))
        for title, items, current, slot in (
                (N_('Palette'), [(k, v[0]) for k, v in PALETTES.items()], self.palette_key, self.set_palette),
                (N_('Bildschirm'), [(k, v.name) for k, v in objdraw.SCREEN_MODES.items()], self.screen_key, self.set_screen)):
            sub, group = m.addMenu(tr(title)), QActionGroup(self)
            for key, text in items:
                a = sub.addAction(tr(text))
                a.setCheckable(True)
                a.setChecked(key == current)
                a.triggered.connect(lambda _=False, k=key, s=slot: s(k))
                group.addAction(a)
        a = m.addAction(tr('3D-Objekte'))
        a.setCheckable(True)
        a.setChecked(self.threed)
        a.toggled.connect(self.set_threed)
        m.addSeparator()
        m.addAction(self.tree_dock.toggleViewAction())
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
        for a in (self.a_open, self.a_save, None, self.a_undo, self.a_redo):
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
        while self.tabs.count() > 1:
            self._drop_tab(1)
        self.doc = doc
        doc.listeners.append(self._changed)
        full = str(Path(path).resolve())
        recent = [full] + [p for p in self.settings.value('recent', [], type=list) if p != full]
        self.settings.setValue('recent', recent[:10])
        self.settings.setValue('folder', str(Path(full).parent))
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
        return self.doc is not None and self._save(None)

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
        text = tr('{name} gespeichert', name=self.doc.path.name)
        self.statusBar().showMessage(text + (tr(', Original gesichert als {bak}', bak=backup.name) if backup else ''), 8000)
        return True

    # ------------------------------------------------------------------ Tree

    def keys_of(self, cat: str) -> list[tuple[tuple, str]]:
        """Elements of a category: (key, label)."""
        doc, names = self.doc, self.doc.names
        if cat in ('menu', 'dialog'):
            return [((cat, t.index), names.trees.get(t.index, '') if names and names.trees.get(t.index)
                     else tr('Baum {n}', n=t.index))
                    for t in doc.res.trees if dialogs.is_menu(t, names) == (cat == 'menu')]
        return [((cat, e.index), e.title) for e in doc.of_kind(cat)]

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
            it = node(root, ('category', cat), tr(title) + (f' ({len(keys)})' if keys else ''))
            if keys:
                f = it.font(0)
                f.setBold(True)
                it.setFont(0, f)
            else:
                it.setForeground(0, self.palette().brush(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text))
            for key, text in keys:
                child = node(it, key, text)
                if cat in IMAGE_KINDS:
                    self._node_icon(child, self.element(key))
        root.setExpanded(True)
        self._mark()

    def _node_icon(self, it: QTreeWidgetItem, el: ImageElement):
        if el.state is not None:
            it.setIcon(0, theme.tile_icon(self.draw_element(el), QSize(20, 20)))

    def element(self, key: tuple | None) -> ImageElement | TextElement | None:
        """The editable element of a node; None for the file, categories, menus and dialogs."""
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
        marked = changed | cats | ({('file',)} if changed else set())
        for key, it in self.nodes.items():
            text = it.data(0, KEY + 1) + (DOT if key in marked else '')
            if it.text(0) != text:
                it.setText(0, text)
        for i in range(1, self.tabs.count()):
            key = self._key_at(i)
            self.tabs.setTabText(i, self.tab_title(key) + (DOT if key in changed else ''))
        self.setWindowModified(bool(changed))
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
            m.addAction(tr('Speichern'), self.save).setEnabled(self.doc.modified)
        if el is not None and el.state is not None:
            m.addSeparator()
            m.addAction(tr('Rückgängig'), lambda: self.doc.undo(el)).setEnabled(bool(el.undo))
            m.addAction(tr('Wiederholen'), lambda: self.doc.redo(el)).setEnabled(bool(el.redo))
            m.addAction(tr('Änderungen verwerfen'), lambda: self.doc.revert(el)).setEnabled(el.modified)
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
        el = self.element(key)
        if isinstance(el, ImageElement):
            return el.title
        text = el.title if el is not None else self.nodes[key].data(0, KEY + 1) if key in self.nodes else ''
        return text if len(text) <= 28 else text[:27] + '…'

    def _make_tab(self, key: tuple) -> QWidget:
        el = self.element(key)
        if isinstance(el, TextElement) and el.state is not None:
            ed = EDITORS[el.kind](self.doc, el, lambda: (self.screen_mode, self.pal, self.threed))
            ed.pinned.connect(lambda: self.keep(key))
            ed.status.connect(self.statusBar().showMessage)
            return ed
        if el is not None and el.state is not None:
            ed = ImageEditor(self.doc, el, self.pal, self.screen_mode.aspect)
            ed.pinned.connect(lambda: self.keep(key))
            ed.status.connect(self.statusBar().showMessage)
            for name, panel in ed.panels.items():
                area = QScrollArea()
                area.setWidgetResizable(True)
                area.setFrameShape(QScrollArea.Shape.NoFrame)
                area.setWidget(panel)
                ed.panels[name] = area
                self.docks[name].widget().addWidget(area)
            return ed
        view = DetailView('' if el is not None else tr(LATER))
        view.status.connect(self.statusBar().showMessage)
        view.opened.connect(self._open_item)
        self._fill_detail(view, key)
        return view

    def _open_item(self, target: rsc.Item | rsc.Object):
        """Double click in the object list of a dialog: edit the image or TEDINFO."""
        el = next((e for e in self.doc.images if any(i is target for i in e.items)), None) or next(
            (e for e in self.doc.texts if any(o is target for o in e.objects)), None)
        if el is not None:
            self.open_key((el.kind, el.index), keep=True)

    def draw_tree(self, index: int):
        lay = dialogs.layout(self.doc.res.trees[index], self.screen_mode, self.doc.names)
        return dialogs.draw(lay, self.screen_mode, self.threed).rendered(self.pal) if lay else None

    def draw_alert(self, index: int):
        raw = self.doc.res.strings[index].raw
        return alerts.render(raw, self.screen_mode, self.pal, self.threed)[1] if alerts.is_alert(raw) else None

    def _fill_detail(self, view: DetailView, key: tuple):
        cat, n = key
        view.title.setText(self.tab_title(key))
        drawing, tree, rows = None, None, []
        if cat in ('menu', 'dialog'):
            tree = self.doc.res.trees[n]
            drawing = self.draw_tree(n)
            if tree.error:
                rows = [(tr('Fehler'), tree.error, False)]
        else:
            rows = [(tr('Fehler'), self.element(key).error or '', False)]
        view.set_drawing(drawing, 1, self.screen_mode.aspect)
        view.set_tree(tree, self.doc.names)
        view.set_values(rows)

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
        if isinstance(w, ImageEditor):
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
        w = self.tabs.widget(i)
        if w is self.overview and self.doc is not None and self._stale:
            self.show_overview()
        elif isinstance(w, DetailView):
            self._fill_detail(w, self._key_at(i)) if self._key_at(i) else None
        self._show_docks()
        self._update_actions()
        self._select_node(self.where if i == 0 else self._key_at(i))

    def _select_node(self, key):
        it = self.nodes.get(key)
        if it is not None and self.tree.currentItem() is not it:
            self.tree.setCurrentItem(it)

    # ------------------------------------------------------------------ Docks

    def _show_docks(self):
        ed = self.current_editor()
        for key, d in self.docks.items():
            if ed is not None:
                d.widget().setCurrentWidget(ed.panels[key])
            d.setVisible(ed is not None and self.dock_wanted[key])
        if ed is not None and self._fresh_layout:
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
            def draw(n):
                r = self.draw_alert(n) if cat == 'alert' else self.draw_tree(n)
                return theme.to_qimage(r) if r else None
            view.show_tiles(title, [(k, text, lambda n=k[1]: draw(n)) for k, text in keys], QSize(300, 180))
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
        if el is not None:
            key = (el.kind, el.index)
            it = self.nodes.get(key)
            if it is not None:
                it.setData(0, KEY + 1, el.title)
                if isinstance(el, ImageElement):
                    self._node_icon(it, el)
            w = self.tabs_by_key.get(key)
            if isinstance(w, (ImageEditor, TextEditor)):
                w.reload()
        else:
            self._after_save()
        self._stale = True
        if self.tabs.currentIndex() == 0:
            self.show_overview()
        self._mark()
        self._update_actions()

    def _after_save(self):
        opened = [k for k, it in self.nodes.items() if it.isExpanded()]
        self._build_tree()
        for k in opened:
            if k in self.nodes:
                self.nodes[k].setExpanded(True)
        self._select_node(self.where if self.tabs.currentIndex() == 0 else self._key_at(self.tabs.currentIndex()))

    def _update_actions(self):
        el = self.current_element()
        self.a_save.setEnabled(self.doc is not None and self.doc.modified)
        self.a_save_as.setEnabled(self.doc is not None)
        self.a_undo.setEnabled(bool(el and el.undo))
        self.a_redo.setEnabled(bool(el and el.redo))
        self.a_revert.setEnabled(bool(el and el.modified))

    def undo(self):
        if self.current_element():
            self.doc.undo(self.current_element())

    def redo(self):
        if self.current_element():
            self.doc.redo(self.current_element())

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

    def set_threed(self, on: bool):
        self.threed = on
        self.settings.setValue('threed', on)
        self._redraw()

    def _redraw(self):
        if self.doc is None:
            return
        for key, w in self.tabs_by_key.items():
            if isinstance(w, ImageEditor):
                w.set_palette(self.pal, self.screen_mode.aspect)
            elif isinstance(w, TextEditor):
                w.reload()
            else:
                self._fill_detail(w, key)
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
                if isinstance(w, ImageEditor):
                    w.refresh_icons()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.load(paths[0])

    def closeEvent(self, event):
        if not self.may_discard():
            event.ignore()
            return
        self.settings.setValue('geometry', self.saveGeometry())
        self.settings.setValue('windowState', self.saveState())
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
