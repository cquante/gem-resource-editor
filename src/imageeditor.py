# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Pixel editor for icons, color icons, bitmaps and mouse cursors as a tab in the main window.

The editor keeps no state of its own: every step goes straight to the element (the node in the
tree) via Document.edit(), and every change there, including undo, shows up here.
The main window shows its side panels (colors, color levels, preview, properties) in docks.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PyQt6.QtCore import QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (QAction, QActionGroup, QBrush, QColor, QImage, QIcon, QKeySequence, QLinearGradient, QPainter, QPen,
                         QPixmap, QRadialGradient)
from PyQt6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                             QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QScrollArea,
                             QSizePolicy, QSpinBox, QToolBar, QToolButton, QToolTip, QVBoxLayout, QWidget)

import clip
import imageexport
import imageimport
import palettes
import pixels
import render
import rsc
import theme
import writer
from canvas import GRADIENTS, Canvas, pen_text, pix_image
from document import Document, ImageElement, ImageState, level_colors
from i18n import N_, tr
from pixels import CLEAR, Pix
from texteditors import GemLineEdit

TOOL_INFO = (
    ('pencil', N_('Stift'), 'B', 'draw-freehand'), ('eraser', N_('Radierer'), 'E', 'draw-eraser'),
    ('line', N_('Linie (Umschalt: gerade oder 45°)'), 'L', 'draw-line'),
    ('rect', N_('Rechteck (Umschalt: Quadrat)'), 'R', 'draw-rectangle'),
    ('frect', N_('Rechteck gefüllt'), 'Shift+R', 'draw-rectangle'),
    ('ellipse', N_('Ellipse (Umschalt: Kreis)'), 'O', 'draw-ellipse'),
    ('fellipse', N_('Ellipse gefüllt'), 'Shift+O', 'draw-ellipse'),
    ('fill', N_('Füllen'), 'F', 'fill-color'),
    ('gradient', N_('Verlauf linear: von der ersten zur zweiten Farbe ziehen; füllt die Auswahl, sonst die '
                    'zusammenhängende Fläche (Umschalt: gerade oder 45°)'), 'D', ''),
    ('radial', N_('Verlauf radial: von der Mitte nach außen ziehen'), 'Shift+D', ''),
    ('pick', N_('Pipette'), 'I', 'color-picker'),
    ('select', N_('Auswahl (Ziehen verschiebt, mit Strg als Kopie)'), 'S', 'select-rectangular'),
)
MODE_INFO = (('both', N_('Bild + Maske')), ('data', N_('Nur Bild')), ('mask', N_('Nur Maske')))
SHAPE_ICONS = ('rect', 'frect', 'ellipse', 'fellipse', 'gradient', 'radial')
EXPORT_FILTERS = (N_('PNG-Bilder (*.png)'), N_('GEM-Bilder (*.img)'))
IMAGE_FILTER = N_('Bilder (*.png *.gif *.bmp *.xpm *.jpg *.img *.IMG);;Alle Dateien (*)')


def css(rgb: int) -> str:
    return f'#{rgb:06X}'


def level_label(state: ImageState, i: int) -> str:
    lv = state.levels[i]
    if state.kind != 'cicon':
        return tr('Bild')
    if lv.mono:
        return tr('Mono')
    return tr('{n} Farben', n=1 << lv.planes) if lv.planes <= 8 else tr('{p} Ebenen', p=lv.planes)


class PenBox(QWidget):
    """The two selected colors, offset on top of each other as usual."""

    def __init__(self, editor: ImageEditor):
        super().__init__()
        self.ed = editor
        self.setFixedSize(58, 44)
        self.setToolTip(tr('Linke und rechte Maustaste; X vertauscht'))

    def paintEvent(self, event):
        p = QPainter(self)
        for pen, r in ((self.ed.canvas.secondary, QRect(22, 14, 32, 26)), (self.ed.canvas.primary, QRect(2, 2, 32, 26))):
            paint_pen(p, r, pen, self.ed)
            p.setPen(self.palette().color(self.foregroundRole()))
            p.drawRect(r)


def paint_pen(p: QPainter, r: QRect, pen: int, ed: ImageEditor) -> None:
    if ed.mode == 'mask':
        theme.paint_checker(p, r, 4)
        if pen >= 0:
            p.fillRect(r, QColor('#2F7DE1'))
    elif pen < 0:
        theme.paint_checker(p, r, 4)
        p.setPen(QPen(QColor('#E03030'), 2))
        p.drawLine(r.bottomLeft(), r.topRight())
    else:
        colors = ed.canvas.colors
        p.fillRect(r, QColor(css(colors[pen] if pen < len(colors) else 0)))


class Swatches(QWidget):
    """Color fields: a left click selects the first color, a right click the second."""

    def __init__(self, editor: ImageEditor):
        super().__init__()
        self.ed = editor
        self.setMouseTracking(True)
        # The scroll area takes the scroll bar into account itself; setting a minimum height on
        # every resize instead made the two switch each other on and off without end.
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def pens(self) -> list[int]:
        if self.ed.mode == 'mask':
            return [CLEAR, 1]
        first = [] if self.ed.mode == 'data' else [CLEAR]
        n = len(self.ed.canvas.colors)
        if self.ed.state.kind == 'image':
            return [CLEAR, 1]
        return first + list(range(n))

    def layout_info(self, width: int) -> tuple[int, int]:
        n = len(self.ed.canvas.colors)
        cols = 16 if n > 16 else 8
        return cols, max(12, min(30, (max(width, 200) - 2) // cols))

    def rects(self, width: int = 0) -> list[tuple[int, QRect]]:
        cols, c = self.layout_info(width or self.width())
        pens, top, out = self.pens(), 0, []
        if len(pens) > 2 and pens[0] == CLEAR:
            out.append((CLEAR, QRect(1, 1, c * 2 - 2, c - 3)))
            pens, top = pens[1:], c + 2
        for i, pen in enumerate(pens):
            out.append((pen, QRect(1 + i % cols * c, 1 + top + i // cols * c, c - 3, c - 3)))
        return out

    def refresh(self):
        self.updateGeometry()
        self.update()

    def heightForWidth(self, width: int) -> int:
        return self.rects(width)[-1][1].bottom() + 6

    def sizeHint(self) -> QSize:
        return QSize(250, self.heightForWidth(250))

    def minimumSizeHint(self) -> QSize:
        return QSize(200, self.heightForWidth(200))

    def paintEvent(self, event):
        p = QPainter(self)
        for pen, r in self.rects():
            paint_pen(p, r, pen, self.ed)
            p.setPen(QColor(128, 128, 128, 160))
            p.drawRect(r)
        for pen, r in self.rects():
            if pen == self.ed.canvas.primary:
                p.setPen(QPen(self.palette().highlight().color(), 3))
                p.drawRect(r)
            elif pen == self.ed.canvas.secondary:
                p.setPen(QPen(self.palette().highlight().color(), 1, Qt.PenStyle.DashLine))
                p.drawRect(r)

    def _at(self, event) -> int | None:
        return next((pen for pen, r in self.rects() if r.contains(event.position().toPoint())), None)

    def mousePressEvent(self, event):
        pen = self._at(event)
        if pen is not None:
            self.ed.set_pen(pen, event.button() == Qt.MouseButton.RightButton)

    def mouseMoveEvent(self, event):
        pen = self._at(event)
        if pen is not None:
            QToolTip.showText(event.globalPosition().toPoint(), self.ed.describe_pen(pen), self)


class Preview(QWidget):
    """Original size and doubled, normal and selected, just as the AES draws it."""

    BACKDROPS = (N_('Desktop'), N_('Weiß'), N_('Grau'), N_('Schwarz'))

    def __init__(self, editor: ImageEditor):
        super().__init__()
        self.ed = editor
        self.backdrop = 0
        self.setMinimumHeight(110)

    def paintEvent(self, event):
        p = QPainter(self)
        s, ed = self.ed.state, self.ed
        color = s.kind == 'cursor' or (s.kind == 'cicon' and not s.levels[ed.level].mono and s.levels[ed.level].planes > 1)
        green = render.pen_rgb(ed.pal, 3)
        p.fillRect(self.rect(), QColor(css((green, 0xFFFFFF, 0xBBBBBB, 0)[self.backdrop])))
        if self.backdrop == 0 and not color:                 # monochrome: dot pattern of the desktop
            p.fillRect(self.rect(), QColor('white'))
            tile = QImage(2, 2, QImage.Format.Format_RGB32)
            tile.fill(QColor('white'))
            tile.setPixelColor(0, 0, QColor('black'))
            tile.setPixelColor(1, 1, QColor('black'))
            p.drawTiledPixmap(self.rect(), QPixmap.fromImage(tile))
        x, height = 10, 0
        for zoom in (1, 2):
            for sel in (False, True):
                if s.kind in ('cursor', 'image') and sel:
                    continue
                r = s.draw(ed.level, ed.pal, sel)
                if r is None:
                    continue
                img = theme.to_qimage(r)
                p.drawImage(QRect(x, 10, img.width() * zoom, img.height() * zoom * ed.canvas.aspect), img)
                x += img.width() * zoom + 12
                height = max(height, img.height() * zoom * ed.canvas.aspect)
        self.setMinimumHeight(min(260, height + 20))


class ImageEditor(QWidget):
    pinned = pyqtSignal()                 # first change: keep the tab
    status = pyqtSignal(str)
    resized = pyqtSignal(int, int)        # the objects showing the image are to grow by these pixels

    def __init__(self, doc: Document, element: ImageElement, pal, aspect: int = 1):
        super().__init__()
        self.doc, self.element, self.pal = doc, element, pal
        self.level, self.selected = self.start_level(), False
        self.mode = 'both'
        self._loading = False
        self._fitted = False

        self.canvas = Canvas()
        self.canvas.aspect = aspect
        self.area = QScrollArea()
        self.area.setWidget(self.canvas)
        self.area.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.area.setFrameShape(QScrollArea.Shape.NoFrame)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.bar = QToolBar()
        self.bar.setIconSize(QSize(22, 22))
        lay.addWidget(self.bar)
        lay.addWidget(self.area, 1)
        self.icon_actions: list[tuple[QAction, str]] = []
        self._build_toolbar()

        self.panels = {'colors': self._colors_panel(), 'levels': self._levels_panel(),
                       'preview': self._preview_panel(), 'props': self._props_panel()}
        self.canvas.changed.connect(self._drawn)
        self.canvas.hovered.connect(self._hover)
        self.canvas.picked.connect(self._picked)
        self.canvas.zoomed.connect(lambda z: self.zoom_label.setText(f'{z}×'))
        self.canvas.selection_changed.connect(self._update_actions)
        self.zoom_label.setText(f'{self.canvas.zoom}×')
        self.reload()
        self._default_pens()

    # ------------------------------------------------------------------ Setup

    @property
    def state(self) -> ImageState:
        return self.element.state

    def start_level(self) -> int:
        """Start with the most colorful editable level."""
        return self.state.best_level(8)

    def _action(self, icon: str, text: str, slot, key=None, bar=True, checkable=False) -> QAction:
        a = QAction(theme.icon(icon) if icon else QIcon(), text, self)
        if key:
            a.setShortcut(QKeySequence(key))
            a.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            a.setToolTip(f'{text} ({a.shortcut().toString(QKeySequence.SequenceFormat.NativeText)})')
        a.setCheckable(checkable)
        (a.toggled if checkable else a.triggered).connect(slot)
        self.addAction(a)
        if icon:
            self.icon_actions.append((a, icon))
        if bar:
            self.bar.addAction(a)
        return a

    def _build_toolbar(self):
        group = QActionGroup(self)
        self.tool_actions = {}
        for key, text, short, icon in TOOL_INFO:
            a = self._action(icon, tr(text), lambda on, k=key: on and self.set_tool(k), short, checkable=True)
            group.addAction(a)
            self.tool_actions[key] = a
            if key in SHAPE_ICONS:
                a.setIcon(self._shape_icon(key))
        self.dither_action = self._action('', tr('Verlauf rastern: Zwischentöne aus Bildpunkten mischen'),
                                          lambda on: setattr(self.canvas, 'dither', on), checkable=True)
        self.dither_action.setIcon(self._shape_icon('dither'))
        self.dither_action.setChecked(True)
        self.dither_action.setVisible(False)
        self.tool_actions['pencil'].setChecked(True)
        self.bar.addSeparator()
        c = self.canvas
        self._action('object-flip-horizontal', tr('Waagerecht spiegeln'), lambda: c.transform(Pix.flip_h), 'H')
        self._action('object-flip-vertical', tr('Senkrecht spiegeln'), lambda: c.transform(Pix.flip_v), 'V')
        self.rotate_action = self._action('object-rotate-right', tr('90° drehen'), self.rotate, 'T')
        self.bar.addSeparator()
        self._action('zoom-out', tr('Verkleinern'), lambda: c.step_zoom(False), '-')
        self.zoom_label = QLabel()
        self.zoom_label.setMinimumWidth(34)
        self.zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.bar.addWidget(self.zoom_label)
        self._action('zoom-in', tr('Vergrößern'), lambda: c.step_zoom(True), '+')
        self._action('zoom-fit-best', tr('Einpassen'), c.fit, '0')
        g = self._action('view-grid', tr('Raster'), self.set_grid, 'G', checkable=True)
        g.setChecked(True)
        self.bar.addSeparator()

        self.mode_box = QComboBox()
        for key, text in MODE_INFO:
            self.mode_box.addItem(tr(text), key)
        self.mode_box.setToolTip(tr('Was die Werkzeuge ändern'))
        self.mode_box.currentIndexChanged.connect(lambda i: self.set_mode(self.mode_box.itemData(i)))
        self.mode_action = self.bar.addWidget(self.mode_box)

        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.bar.addWidget(spacer)
        menu = QMenu(self)
        entries = (
            ('edit-cut', N_('Ausschneiden'), self.cut, QKeySequence.StandardKey.Cut),
            ('edit-copy', N_('Kopieren'), self.copy, QKeySequence.StandardKey.Copy),
            ('edit-paste', N_('Einfügen'), self.paste, QKeySequence.StandardKey.Paste),
            ('edit-delete', N_('Auswahl löschen'), c.delete_selection, QKeySequence.StandardKey.Delete),
            ('edit-select', N_('Alles auswählen'), self.select_all, QKeySequence.StandardKey.SelectAll), None,
            ('', N_('Farben vertauschen'), self.swap_pens, 'X'),
            ('', N_('Maske aus Bild erzeugen'), lambda: self.make_mask(False), None),
            ('', N_('Maske aus Bild, mit 1 Pixel Rand'), lambda: self.make_mask(True), None),
            ('transform-scale', N_('Größe ändern …'), self.resize_dialog, None), None,
            ('document-import', N_('Bild importieren …'), self.import_image, None),
            ('document-export', N_('Als PNG oder IMG exportieren …'), self.export_image, None),
        )
        self.menu_actions = {}
        for e in entries:
            if e is None:
                menu.addSeparator()
                continue
            icon, text, slot, key = e
            a = self._action(icon, tr(text), lambda _=False, s=slot: s(), key, bar=False)
            menu.addAction(a)
            self.menu_actions[text] = a
        more = QToolButton()
        more.setText(tr('Bild'))
        more.setMenu(menu)
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.bar.addWidget(more)
        self.edit_menu = menu

    @staticmethod
    def _shape_icon(key: str) -> QIcon:
        """Outline and filled shape must differ; Breeze has only one icon for both."""
        pm = QPixmap(44, 44)
        pm.setDevicePixelRatio(2)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, 'ellipse' in key or key == 'radial')
        brush = QApplication.palette().windowText()
        p.setPen(QPen(brush, 1.5))
        r = QRect(4, 5, 14, 12)
        if key in GRADIENTS or key == 'dither':
            solid = brush.color()
            clear = QColor(solid.red(), solid.green(), solid.blue(), 0)
            if key == 'dither':
                for y in range(3, 19, 2):
                    for x in range(3, 19, 2):
                        if x + y < 21 or (x + y) % 4 == 0:
                            p.fillRect(x, y, 1 if x + y > 15 else 2, 1 if x + y > 15 else 2, solid)
                p.end()
                return QIcon(pm)
            g = QLinearGradient(4, 0, 18, 0) if key == 'gradient' else QRadialGradient(11, 11, 8)
            g.setColorAt(0, solid)
            g.setColorAt(1, clear)
            p.setPen(QPen(brush, 1))
            p.setBrush(QBrush(g))
        elif key[0] == 'f':
            p.setBrush(brush)
        p.drawEllipse(r) if 'ellipse' in key or key == 'radial' else p.drawRect(r)
        p.end()
        return QIcon(pm)

    def refresh_icons(self):
        for a, name in self.icon_actions:
            a.setIcon(theme.icon(name))
        for key in SHAPE_ICONS:
            self.tool_actions[key].setIcon(self._shape_icon(key))
        self.dither_action.setIcon(self._shape_icon('dither'))

    def _colors_panel(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        top = QHBoxLayout()
        self.pen_box = PenBox(self)
        self.pen_label = QLabel()
        self.pen_label.setWordWrap(True)
        top.addWidget(self.pen_box)
        top.addWidget(self.pen_label, 1)
        lay.addLayout(top)
        self.swatches = Swatches(self)
        lay.addWidget(self.swatches)
        lay.addStretch(1)
        return w

    def _levels_panel(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        self.level_grid = QGridLayout()
        self.level_grid.setSpacing(4)
        self.level_group = QButtonGroup(w)
        lay.addLayout(self.level_grid)
        row = QHBoxLayout()
        self.add_button = QPushButton(theme.icon('list-add'), tr('Farbstufe'))
        self.add_button.setToolTip(tr('Neue Farbstufe, abgeleitet aus der gewählten'))
        self.add_menu = QMenu(self.add_button)
        self.add_button.setMenu(self.add_menu)
        self.sel_button = QPushButton()
        self.sel_button.clicked.connect(self.toggle_selected_image)
        self.del_button = QPushButton(theme.icon('edit-delete'), '')
        self.del_button.setToolTip(tr('Gewählte Farbstufe löschen'))
        self.del_button.clicked.connect(self.delete_level)
        for b in (self.add_button, self.del_button):
            row.addWidget(b)
        self.level_buttons = w2 = QWidget()
        row.setContentsMargins(0, 0, 0, 0)
        w2.setLayout(row)
        lay.addWidget(w2)
        lay.addWidget(self.sel_button)
        self.derive_button = QPushButton(tr('Übernehmen aus'))
        self.derive_button.setToolTip(tr('Das gewählte Bild aus einem anderen neu berechnen'))
        self.derive_menu = QMenu(self.derive_button)
        self.derive_button.setMenu(self.derive_menu)
        lay.addWidget(self.derive_button)
        lay.addStretch(1)
        return w

    def _preview_panel(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        box = QComboBox()
        for t in Preview.BACKDROPS:
            box.addItem(tr(t))
        self.preview = Preview(self)

        def choose(i):
            self.preview.backdrop = i
            self.preview.update()
        box.currentIndexChanged.connect(choose)
        lay.addWidget(self.preview)
        lay.addWidget(box)
        lay.addStretch(1)
        return w

    def _props_panel(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        self.fields: dict[str, QWidget] = {}
        info = QLabel(self.element.uses())
        info.setWordWrap(True)
        form.addRow(tr('Verwendet von'), info)
        self.size_label = QLabel()
        size_row = QHBoxLayout()
        size_row.addWidget(self.size_label, 1)
        if self.state.kind != 'cursor':
            b = QPushButton(tr('Ändern …'))
            b.clicked.connect(self.resize_dialog)
            size_row.addWidget(b)
        form.addRow(tr('Größe'), size_row)

        def spin(name, lo, hi):
            s = QSpinBox()
            s.setRange(lo, hi)
            s.valueChanged.connect(lambda v, n=name: self._set_prop(n, v))
            self.fields[name] = s
            return s

        def color(name):
            c = QComboBox()
            for i in range(16):
                c.addItem(f'{i} · {palettes.VDI_NAMES[i]}', i)
            c.currentIndexChanged.connect(lambda v, n=name: self._set_prop(n, v))
            self.fields[name] = c
            return c

        def pair(a, b, lo, hi):
            h = QHBoxLayout()
            h.addWidget(spin(a, lo, hi))
            h.addWidget(spin(b, lo, hi))
            return h

        kind = self.state.kind
        if kind in ('icon', 'cicon'):
            text = GemLineEdit(11 if kind == 'cicon' else 63)
            text.textEdited.connect(self._set_text)
            self.fields['text'] = text
            form.addRow(tr('Text'), text)
            ch = GemLineEdit(1)
            ch.setToolTip(tr('Einzelnes Zeichen im Icon, z. B. der Laufwerksbuchstabe'))
            ch.textEdited.connect(self._set_char)
            self.fields['char'] = ch
            form.addRow(tr('Zeichen'), ch)
            form.addRow(tr('Zeichen x, y'), pair('xchar', 'ychar', -1024, 1024))
            form.addRow(tr('Vordergrund'), color('fg'))
            form.addRow(tr('Hintergrund'), color('bg'))
            form.addRow(tr('Bild x, y'), pair('xicon', 'yicon', -1024, 1024))
            form.addRow(tr('Text x, y'), pair('xtext', 'ytext', -1024, 1024))
            form.addRow(tr('Text b, h'), pair('wtext', 'htext', 0, 1024))
        elif kind == 'image':
            form.addRow(tr('Farbe'), color('color'))
        else:
            form.addRow(tr('Hotspot x, y'), pair('xhot', 'yhot', 0, 15))
            form.addRow(tr('Maskenfarbe'), color('mask_color'))
            form.addRow(tr('Datenfarbe'), color('data_color'))
        return w

    # ------------------------------------------------------------------ Display

    def reload(self):
        """Show the state of the element."""
        s = self.state
        self.level = min(self.level, len(s.levels) - 1)
        lv = s.levels[self.level]
        if not lv.editable:
            self.level = 0
            lv = s.levels[0]
        if self.selected and lv.sel_data is None:
            self.selected = False
        if s.kind == 'image' and self.mode != 'both':
            self.set_mode('both')
        self.mode_action.setVisible(s.kind != 'image')
        self.canvas.marks = [(s.props['xhot'] & 15, s.props['yhot'] & 15)] if s.kind == 'cursor' else []
        self.canvas.set_pix(s.pix(self.level, self.selected), level_colors(s, lv, self.pal))
        self._show_levels()
        self._show_props()
        self._fix_pens()
        self.preview.update()
        self._update_actions()

    def set_palette(self, pal, aspect: int):
        self.pal = pal
        if aspect != self.canvas.aspect:
            self.canvas.aspect = aspect
            self.canvas._resize()
        self.reload()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._fitted:
            self._fitted = True
            QTimer.singleShot(0, self.canvas.fit)

    def _update_actions(self):
        has = self.canvas.sel is not None
        w, h = self.canvas.pix.w, self.canvas.pix.h
        self.rotate_action.setEnabled(has or w == h)
        for t in ('Ausschneiden', 'Auswahl löschen'):
            self.menu_actions[t].setEnabled(has)
        for t in ('Maske aus Bild erzeugen', 'Maske aus Bild, mit 1 Pixel Rand'):
            self.menu_actions[t].setEnabled(self.canvas.pix.mask is not None)
        self.menu_actions['Größe ändern …'].setEnabled(self.state.kind != 'cursor')

    def _show_levels(self):
        while self.level_grid.count():
            w = self.level_grid.takeAt(0).widget()
            self.level_group.removeButton(w) if isinstance(w, QToolButton) else None
            w.hide()
            w.deleteLater()
        s = self.state
        row = 0
        for i, lv in enumerate(s.levels):
            self.level_grid.addWidget(QLabel(level_label(s, i)), row, 0)
            for col, sel in enumerate((False, True)):
                if sel and not lv.has_selected:
                    continue
                b = QToolButton()
                b.setCheckable(True)
                b.setIconSize(QSize(48, 48))
                b.setToolTip(tr('Bild für „ausgewählt“') if sel else tr('Bild'))
                if lv.editable:
                    pix = s.pix(i, sel)
                    b.setIcon(theme.tile_icon(pix_image(pix, level_colors(s, lv, self.pal)), QSize(48, 48)))
                    b.clicked.connect(lambda _=False, i=i, sel=sel: self.choose(i, sel))
                else:
                    b.setText('…')
                    b.setEnabled(False)
                b.setChecked((i, sel) == (self.level, self.selected))
                self.level_group.addButton(b)
                self.level_grid.addWidget(b, row, 1 + col)
            row += 1
        self.level_grid.setColumnStretch(3, 1)

        cicon = s.kind == 'cicon'
        lv = s.levels[self.level]
        self.level_buttons.setVisible(cicon)
        self.sel_button.setVisible(cicon)
        self.derive_button.setVisible(cicon)
        self.add_menu.clear()
        for p in (1, 2, 4, 8):
            if not any(l.planes == p and not l.mono for l in s.levels):
                self.add_menu.addAction(tr('{n} Farben ({p} Ebenen)', n=1 << p, p=p), lambda p=p: self.add_level(p))
        self.add_button.setEnabled(not self.add_menu.isEmpty())
        self.sel_button.setText(tr('„Ausgewählt“ entfernen') if lv.has_selected else tr('„Ausgewählt“ anlegen'))
        self.sel_button.setToolTip(tr('Eigenes Bild für den ausgewählten Zustand; ohne es dunkelt das AES ab'))
        self.sel_button.setEnabled(not lv.mono)
        self.del_button.setEnabled(not lv.mono)
        self.derive_menu.clear()
        for i, other in enumerate(s.levels):
            for sel in (False, True):
                if other.editable and (not sel or other.has_selected) and (i, sel) != (self.level, self.selected):
                    text = level_label(s, i) + (tr(' · ausgewählt') if sel else '')
                    self.derive_menu.addAction(text, lambda i=i, sel=sel: self.derive(i, sel))
        self.derive_button.setEnabled(not self.derive_menu.isEmpty())

    def _show_props(self):
        self._loading = True
        s = self.state
        self.size_label.setText(tr('{w} × {h} Pixel', w=s.w, h=s.h))
        for name, w in self.fields.items():
            v = s.props[name]
            if isinstance(w, QLineEdit):
                w.show_text(rsc.to_edit(v if name == 'text' else bytes([v] if v else [])))
            elif isinstance(w, QComboBox):
                w.setCurrentIndex(v if v < w.count() else -1)
            else:
                w.setValue(v)
        self._loading = False

    # ------------------------------------------------------------------ Colors and tools

    def _default_pens(self):
        n = len(self.canvas.colors)
        self.set_pen(1 if n == 2 or self.mode == 'mask' else n - 1 if n <= 16 else 15, False)
        self.set_pen(0 if self.mode == 'data' else CLEAR, True)

    def _fix_pens(self):
        """After a switch, keep only pens that exist here."""
        valid = self.swatches.pens()
        if self.canvas.primary not in valid or self.canvas.secondary not in valid:
            self._default_pens()
        self._show_pens()

    def _show_pens(self):
        self.swatches.refresh()
        self.pen_box.update()
        self.pen_label.setText(self.describe_pen(self.canvas.primary))

    def describe_pen(self, pen: int) -> str:
        text = pen_text(pen, self.mode)
        if self.mode == 'mask' or pen < 0:
            return text
        c = self.canvas.colors[pen]
        s = self.state
        if s.kind == 'cursor':
            text = tr('Datenfarbe') if pen else tr('Maskenfarbe')
        elif s.kind == 'icon' or s.levels[self.level].mono:
            text = tr('Vordergrund') if pen else tr('Hintergrund')
        return f'{text} · {css(c)}'

    def set_pen(self, pen: int, second: bool):
        if second:
            self.canvas.secondary = pen
        else:
            self.canvas.primary = pen
        self._show_pens()

    def swap_pens(self):
        c = self.canvas
        c.primary, c.secondary = c.secondary, c.primary
        self._show_pens()

    def _picked(self, pen: int, second: bool):
        if pen in self.swatches.pens():
            self.set_pen(pen, second)

    def set_tool(self, key: str):
        if key != 'select' and key not in GRADIENTS:
            self.canvas.select(None)
        self.dither_action.setVisible(key in GRADIENTS)
        self.canvas.tool = key

    def set_grid(self, on: bool):
        self.canvas.grid = on
        self.canvas.update()

    def set_mode(self, mode: str):
        self.mode = self.canvas.mode = mode
        self.mode_box.setCurrentIndex(self.mode_box.findData(mode))
        self._default_pens()
        self.canvas.refresh()

    def _hover(self, x: int, y: int):
        if x < 0:
            self.status.emit('')
            return
        pix = self.canvas.pix
        text = f'x {x}, y {y} · {self.describe_pen(pix.pen_at(x, y, self.mode))}'
        if pix.mask is not None and self.mode == 'both' and pix.data[y * pix.w + x] and not pix.mask[y * pix.w + x]:
            text += tr(' · außerhalb der Maske')
        self.status.emit(text)

    # ------------------------------------------------------------------ Editing

    def _edit(self, state: ImageState, merge=None):
        if state != self.state:
            self.pinned.emit()
            self.doc.edit(self.element, state, merge)

    def _drawn(self, pix: Pix):
        self._edit(self.state.with_pix(self.level, self.selected, pix))

    def _set_prop(self, name: str, value: int):
        if not self._loading and value >= -1024:
            self._edit(self.state.with_props(**{name: value}), merge=name)

    def _set_text(self, text: str):
        try:
            self._edit(self.state.with_props(text=rsc.from_edit(text)), merge='text')
        except ValueError as e:
            self.status.emit(tr('Das Zeichen „{c}“ gibt es im Atari-Zeichensatz nicht', c=e))
            self._show_props()

    def _set_char(self, text: str):
        try:
            self._edit(self.state.with_props(char=rsc.from_edit(text)[0] if text else 0), merge='char')
        except ValueError as e:
            self.status.emit(tr('Das Zeichen „{c}“ gibt es im Atari-Zeichensatz nicht', c=e))
            self._show_props()

    def choose(self, level: int, selected: bool):
        self.level, self.selected = level, selected
        self.canvas.select(None)
        self.reload()

    def add_level(self, planes: int):
        state = self.state.add_level(planes, self.level, self.pal)
        self._edit(state)
        self.choose(next(i for i, lv in enumerate(state.levels) if lv.planes == planes and not lv.mono), False)

    def delete_level(self):
        s, i = self.state, self.level
        if s.levels[i].mono:
            return
        self.level, self.selected = i - 1, False
        self._edit(replace(s, levels=s.levels[:i] + s.levels[i + 1:]))

    def toggle_selected_image(self):
        s, lv = self.state, self.state.levels[self.level]
        if lv.mono:
            return
        if lv.has_selected:
            self.selected = False
            self._edit(s.with_level(self.level, replace(lv, sel_data=None, sel_mask=None)))
        else:
            self._edit(s.with_level(self.level, replace(lv, sel_data=lv.data, sel_mask=lv.mask)))
            self.choose(self.level, True)

    def derive(self, level: int, selected: bool):
        s = self.state
        src, dst = level_colors(s, s.levels[level], self.pal), self.canvas.colors
        self._edit(s.with_pix(self.level, self.selected, pixels.convert(s.pix(level, selected), src, dst, True)))

    def rotate(self):
        if self.canvas.sel is not None or self.canvas.pix.w == self.canvas.pix.h:
            self.canvas.transform(Pix.rotate)

    def make_mask(self, border: bool):
        if self.canvas.pix.mask is not None:
            self.canvas.replace(pixels.auto_mask(self.canvas.pix, border))

    def select_all(self):
        self.tool_actions['select'].setChecked(True)
        self.canvas.select_all()

    def resize_dialog(self):
        s = self.state
        if s.kind == 'cursor':
            return
        step = 8 if s.kind == 'image' and s.w % 16 else 16
        dlg = QDialog(self)
        dlg.setWindowTitle(tr('Größe ändern'))
        form = QFormLayout(dlg)
        w, h = QSpinBox(), QSpinBox()
        w.setRange(step, 1024)
        w.setSingleStep(step)
        w.setValue(s.w)
        h.setRange(1, 1024)
        h.setValue(s.h)
        form.addRow(tr('Breite (Vielfaches von {n})', n=step), w)
        form.addRow(tr('Höhe'), h)
        form.addRow(QLabel(tr('Die linke obere Ecke bleibt.')))
        count = sum(len(objs) for _, objs in self.doc.shown_by(self.element))
        adapt = QCheckBox(tr('Objekte, die das Bild zeigen, mit anpassen ({n})', n=count))
        adapt.setChecked(count > 0)
        if count:
            form.addRow(adapt)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(dlg.accept)
        box.rejected.connect(dlg.reject)
        form.addRow(box)
        if dlg.exec():
            self.resize_to((w.value() + step - 1) // step * step, h.value(), adapt.isChecked())

    def resize_to(self, w: int, h: int, adapt: bool = False):
        old = self.state.extent()
        try:
            self._edit(self.state.resized(w, h))
        except ValueError as e:
            QMessageBox.warning(self, tr('Größe ändern'), str(e))
            return
        self.canvas.fit()
        new = self.state.extent()
        if adapt and new != old:
            self.resized.emit(new[0] - old[0], new[1] - old[1])

    # ------------------------------------------------------------------ Clipboard, import, export

    def to_image(self, pix: Pix) -> QImage:
        return pix_image(pix, self.canvas.colors)

    def from_image(self, img: QImage) -> Pix:
        """Convert any image to the colors of the selected level."""
        img = img.convertToFormat(QImage.Format.Format_ARGB32)
        w, h = min(img.width(), 1024), min(img.height(), 1024)
        colors, masked = self.canvas.colors, self.canvas.pix.mask is not None
        out, cache = Pix.blank(w, h, masked), {}
        for y in range(h):
            for x in range(w):
                c = img.pixel(x, y)
                if c >> 24 < 128:
                    continue
                c &= 0xFFFFFF
                if c not in cache:
                    cache[c] = pixels.nearest(c, colors)
                out.put(x, y, cache[c])
        return out

    def copy(self):
        """The selection, or without one the whole element with all its properties."""
        pix = self.canvas.selected_pix()
        cutout = clip.Pixels(pix, list(self.canvas.colors))
        whole = self.canvas.sel is None and not clip.why_not(self.element)
        try:
            mime = clip.mime([self.element] if whole else [], cutout, self.to_image(pix))
        except writer.WriteError:                              # the pixels at least
            mime = clip.mime([], cutout, self.to_image(pix))
        QApplication.clipboard().setMimeData(mime)
        self.status.emit(tr('In die Zwischenablage kopiert ({w}×{h} Pixel)', w=pix.w, h=pix.h))

    def cut(self):
        if self.canvas.sel is not None:
            self.copy()
            self.canvas.delete_selection()

    def paste(self):
        found, lv = clip.from_mime(QApplication.clipboard().mimeData()), self.state.levels[self.level]
        cutout = found.cutout(lv.planes, lv.mono, self.pal) if found else None
        if cutout is not None:
            self._place(cutout.fitted(self.canvas.colors, self.canvas.pix.mask is not None))
            return
        img = QApplication.clipboard().image()
        if img.isNull():
            self.status.emit(tr('In der Zwischenablage ist kein Bild'))
            return
        self.place_image(img)

    def place_image(self, img: QImage):
        self._place(self.from_image(img))

    def _place(self, pix: Pix):
        self.tool_actions['select'].setChecked(True)
        self.canvas.paste(pix)

    def import_image(self):
        name, _ = QFileDialog.getOpenFileName(self, tr('Bild importieren'), str(self.doc.path.parent), tr(IMAGE_FILTER))
        if not name:
            return
        img = imageimport.read_image(name)
        if img.isNull():
            QMessageBox.warning(self, tr('Bild importieren'), tr('{name} lässt sich nicht als Bild lesen.', name=name))
            return
        self.insert_image(img)

    def insert_image(self, img: QImage, at: tuple[int, int] | None = None):
        """Adjust a picture and insert it. at: pixel where it was dropped."""
        s, c = self.state, self.canvas
        whole, sel = (s.w, s.h), c.sel
        box = (sel[2] - sel[0], sel[3] - sel[1]) if sel else whole
        editable = [i for i, lv in enumerate(s.levels) if lv.editable]
        hows = [('float', N_('Als verschiebbarer Ausschnitt')), ('replace', N_('Ganzes Bild ersetzen'))]
        if len(s.levels) > 1:
            hows.append(('all', N_('Ganzes Bild in allen Farbstufen ersetzen')))
        masked = c.pix.mask is not None
        blank = lambda p: not any(p.data) and not any(p.mask or b'')
        how = 'float' if sel or not blank(c.pix) else 'all' if len(s.levels) > 1 and all(blank(s.pix(i)) for i in editable) else 'replace'

        def piece(o: imageimport.Options) -> tuple[Pix, tuple[int, int]]:
            px, r = imageimport.prepare(img, o)
            pix = imageimport.quantize(px, o.w, o.h, c.colors, masked, o)
            if o.how != 'float':
                return pix, (0, 0)
            if o.mask == 'border':
                r = r.adjusted(-1, -1, 1, 1)
            if o.mask == 'full':
                r = QRect(0, 0, o.w, o.h)
            r = r.intersected(QRect(0, 0, o.w, o.h))
            pix = pix.crop((r.x(), r.y(), r.x() + r.width(), r.y() + r.height()))
            mid = ((sel[0] + sel[2]) // 2, (sel[1] + sel[3]) // 2) if sel else at or (s.w // 2, s.h // 2)
            return pix, tuple(max(0, min(m - size // 2, total - size)) for m, size, total in zip(mid, (pix.w, pix.h), whole))

        def result(o: imageimport.Options) -> list[tuple[str, QImage]]:
            if o.how == 'all':
                return imageimport.previews(imageimport.fill_levels(s, img, o, self.pal), self.pal)
            pix, place = piece(o)
            if o.how == 'float':
                part, pix = pix, c.pix.copy()
                pix.paste(part, *place)
            return [(tr('Ergebnis'), self.to_image(pix))] + ([(tr('Maske'), imageimport.mask_image(pix))] if masked else [])

        dlg = imageimport.ImportDialog(self, img, imageimport.default_options(img, *box, how, len(c.colors), masked), result, tr('Bild einfügen'),
                                       tr('Einfügen|Anpassungsdialog'), whole, hows, masked=masked)
        if not dlg.exec():
            return
        o = dlg.options()
        if o.how == 'all':
            c.select(None)
            self.selected = False
            state = imageimport.fill_levels(s, img, o, self.pal)
            self.level = state.best_level(8)
            self._edit(state)
            self.reload()
            return
        pix, (x, y) = piece(o)
        c.select(None)
        if o.how == 'replace':
            c.replace(pix)
        else:
            self.tool_actions['select'].setChecked(True)
            c.select((x, y, x + pix.w, y + pix.h))
            c.paste(pix)

    def export_image(self):
        start = str(self.doc.path.parent / f'{imageexport.file_stem(self.doc.path.stem, self.element.title)}.png')
        filters = [tr(f) for f in EXPORT_FILTERS]
        name, kind = QFileDialog.getSaveFileName(self, tr('Bild exportieren'), start, ';;'.join(filters))
        if name:
            path = Path(name)
            if kind == filters[1] and path.suffix.lower() in ('', '.png'):                  # the name suggested was that of a PNG file
                path = path.with_suffix('.img')
            elif not path.suffix:
                path = Path(name + '.png')
            try:
                if path != Path(name) and path.exists() and QMessageBox.question(
                        self, tr('Bild exportieren'), tr('{name} gibt es schon. Überschreiben?', name=path.name)) != QMessageBox.StandardButton.Yes:
                    return
                imageexport.write_image(self.to_image(self.canvas.pix), path)
            except OSError:
                QMessageBox.warning(self, tr('Bild exportieren'), tr('{name} ließ sich nicht schreiben.', name=path))
