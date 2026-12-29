# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Canvas of the pixel editor: one image, strongly magnified, with grid, tools,
selection and floating cutout. Finished steps are reported by the signal `changed`.
"""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QPainter, QPen
from PyQt6.QtWidgets import QScrollArea, QWidget

import pixels
import theme
from i18n import tr
from pixels import CLEAR, Pix

TOOLS = ('pencil', 'eraser', 'line', 'rect', 'frect', 'ellipse', 'fellipse', 'fill', 'gradient', 'radial', 'pick', 'select')
GRADIENTS = ('gradient', 'radial')
SHAPES = ('line', 'rect', 'frect', 'ellipse', 'fellipse')
ZOOMS = (1, 2, 3, 4, 6, 8, 10, 12, 16, 20, 24, 32, 40, 48)
_ALPHA = bytes([0]) + bytes([255]) * 255
_MASKED = bytes([0]) + bytes([1]) * 255


def pix_image(pix: Pix, colors: list[int], mode: str = 'both') -> QImage:
    """Image for display; transparent pixels have alpha 0 (there are none in mode 'data')."""
    w, h = pix.w, pix.h
    data = bytes(pix.data)
    img = QImage(data, w, h, w, QImage.Format.Format_Indexed8)
    img.setColorTable([0xFF000000 | c for c in colors] + [0xFF000000] * (256 - len(colors)))
    img = img.convertToFormat(QImage.Format.Format_ARGB32)
    if mode != 'data':
        cov = int.from_bytes(data.translate(_ALPHA), 'big')
        if pix.mask is not None:
            cov |= int.from_bytes(bytes(pix.mask).translate(_ALPHA), 'big')
        img.setAlphaChannel(QImage(cov.to_bytes(w * h, 'big'), w, h, w, QImage.Format.Format_Grayscale8))
    return img


class Canvas(QWidget):
    changed = pyqtSignal(object)              # Pix: one completed editing step
    hovered = pyqtSignal(int, int)            # pixel under the mouse, (-1, -1) outside
    picked = pyqtSignal(int, bool)            # color picker: pen, second color?
    zoomed = pyqtSignal(int)
    selection_changed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.pix = Pix.blank(16, 16, True)
        self.colors = [0xFFFFFF, 0]
        self.mode = 'both'
        self.tool = 'pencil'
        self.zoom = 12
        self.aspect = 1
        self.grid = True
        self.dither = True                           # gradients: mix in-between shades from pixels
        self.primary, self.secondary = 1, CLEAR
        self.marks: list[tuple[int, int]] = []       # hotspot
        self.sel: pixels.Rect | None = None
        self.floating: Pix | None = None             # cutout floating above self.under
        self.under: Pix | None = None
        self._start: tuple[int, int] | None = None
        self._last = (0, 0)
        self._before: Pix | None = None
        self._pen = 1
        self._other = CLEAR                          # end color of a gradient
        self._area: set[tuple[int, int]] = set()     # pixels a gradient covers
        self._drag: str | None = None                # 'draw' | 'mark' | 'move' | 'pan'
        self._origin = (0, 0)
        self._pan = QPointF()
        self._image: QImage | None = None
        self._pos = (-1, -1)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._resize()

    # ------------------------------------------------------------------ Contents

    def set_pix(self, pix: Pix, colors: list[int]) -> None:
        """Set the image from outside (another image, undo …)."""
        resized = (pix.w, pix.h) != (self.pix.w, self.pix.h)
        differs = not pix.same(self.pix)
        self.colors = colors
        if differs:
            self.floating = self.under = None
            self._drag = None
            if resized:
                self.sel = None
            self.pix = pix
            self.selection_changed.emit()
        if resized:
            self._resize()
        self.refresh()

    def refresh(self) -> None:
        self._image = None
        self.update()

    def commit(self) -> None:
        self.refresh()
        self.changed.emit(self.pix.copy())

    def replace(self, pix: Pix) -> None:
        """Take over the result of a command that changes the whole image."""
        self.floating = self.under = None
        self.pix = pix
        self.commit()

    # ------------------------------------------------------------------ Size

    def cell(self) -> tuple[int, int]:
        return self.zoom, self.zoom * self.aspect

    def _resize(self) -> None:
        cx, cy = self.cell()
        self.setFixedSize(QSize(self.pix.w * cx + 1, self.pix.h * cy + 1))

    def set_zoom(self, zoom: int, anchor: QPointF | None = None) -> None:
        zoom = max(ZOOMS[0], min(ZOOMS[-1], zoom))
        if zoom == self.zoom:
            return
        area = self.scroll_area()
        ratio = zoom / self.zoom
        self.zoom = zoom
        if area is not None:
            at = anchor or QPointF(area.viewport().rect().center() - self.pos())
            in_view = self.pos() + at.toPoint()
            self._resize()
            area.widget().adjustSize()
            for bar, a, v in ((area.horizontalScrollBar(), at.x(), in_view.x()),
                              (area.verticalScrollBar(), at.y(), in_view.y())):
                bar.setValue(round(a * ratio - v))
        else:
            self._resize()
        self.refresh()
        self.zoomed.emit(zoom)

    def step_zoom(self, up: bool, anchor: QPointF | None = None) -> None:
        z = [v for v in ZOOMS if (v > self.zoom if up else v < self.zoom)]
        if z:
            self.set_zoom(z[0] if up else z[-1], anchor)

    def fit(self) -> None:
        area = self.scroll_area()
        if area is not None:
            s = area.maximumViewportSize()
            room = min((s.width() - 24) // self.pix.w, (s.height() - 24) // (self.pix.h * self.aspect))
            self.set_zoom(max([z for z in ZOOMS if z <= room], default=1))

    def scroll_area(self) -> QScrollArea | None:
        p = self.parentWidget()
        while p is not None and not isinstance(p, QScrollArea):
            p = p.parentWidget()
        return p

    # ------------------------------------------------------------------ Drawing

    def paintEvent(self, event):
        p = QPainter(self)
        cx, cy = self.cell()
        w, h = self.pix.w, self.pix.h
        area = QRect(0, 0, w * cx, h * cy)
        theme.paint_checker(p, area.intersected(event.rect().adjusted(-16, -16, 16, 16)), max(4, cx // 2))
        if self._image is None:
            self._image = pix_image(self.pix, self.colors, self.mode)
        if self.mode == 'mask' and self.pix.mask is not None:
            p.setOpacity(0.35)
        p.drawImage(area, self._image)
        p.setOpacity(1)
        if self.mode == 'mask' and self.pix.mask is not None:
            m = QImage(bytes(self.pix.mask).translate(_MASKED), w, h, w, QImage.Format.Format_Indexed8)
            m.setColorTable([0x00000000, 0x902F7DE1])
            p.drawImage(area, m)
        if self.grid and cx >= 4:
            clip = event.rect()
            x0, x1 = max(0, clip.left() // cx), min(w, clip.right() // cx + 1)
            y0, y1 = max(0, clip.top() // cy), min(h, clip.bottom() // cy + 1)
            for strong in (False, True):
                p.setPen(QColor(0, 0, 0, 150) if strong else QColor(128, 128, 128, 90))
                for x in range(x0, x1 + 1):
                    if (x % 8 == 0) == strong:
                        p.drawLine(x * cx, y0 * cy, x * cx, y1 * cy)
                for y in range(y0, y1 + 1):
                    if (y % 8 == 0) == strong:
                        p.drawLine(x0 * cx, y * cy, x1 * cx, y * cy)
        if self._drag == 'draw' and self.tool in GRADIENTS:
            a, b = (QPointF((x + 0.5) * cx, (y + 0.5) * cy) for x, y in (self._start, self._last))
            for color, width in ((QColor('white'), 3), (QColor('black'), 1)):
                p.setPen(QPen(color, width))
                p.drawLine(a, b)
        for mx, my in self.marks:
            r = QRectF(mx * cx + 0.5, my * cy + 0.5, cx, cy)
            for color, width in ((QColor('white'), 4), (QColor('#e00000'), 2)):
                p.setPen(QPen(color, width))
                p.drawRect(r)
        if self.sel is not None:
            x0, y0, x1, y1 = self.sel
            r = QRect(x0 * cx, y0 * cy, (x1 - x0) * cx, (y1 - y0) * cy)
            p.setPen(QPen(QColor('white'), 1))
            p.drawRect(r)
            p.setPen(QPen(QColor('black'), 1, Qt.PenStyle.DashLine))
            p.drawRect(r)

    # ------------------------------------------------------------------ Selection

    def _inside(self, x: int, y: int) -> bool:
        s = self.sel
        return s is not None and s[0] <= x < s[2] and s[1] <= y < s[3]

    def select(self, rect: pixels.Rect | None) -> None:
        self.floating = self.under = None
        self.sel = rect
        self.update()
        self.selection_changed.emit()

    def select_all(self) -> None:
        self.select((0, 0, self.pix.w, self.pix.h))

    def _lift(self, copy: bool = False) -> None:
        """Lift the selection off the background."""
        if self.floating is not None and not copy:
            return
        self.floating = self.floating or self.pix.crop(self.sel)
        self.under = self.pix.copy()
        if not copy:
            self.under.clear(self.sel)

    def _place(self, x: int, y: int) -> None:
        f = self.floating
        self.sel = (x, y, x + f.w, y + f.h)
        self.pix = self.under.copy()
        self.pix.paste(f, x, y)
        self.refresh()

    def paste(self, piece: Pix) -> None:
        """Paste a floating cutout: at the selection, otherwise at the top left."""
        x, y = self.sel[:2] if self.sel else (0, 0)
        self.under, self.floating = self.pix.copy(), piece
        self._place(max(0, min(x, self.pix.w - 1)), max(0, min(y, self.pix.h - 1)))
        self.selection_changed.emit()
        self.commit()

    def selected_pix(self) -> Pix:
        if self.sel is None:
            return self.pix.copy()
        return self.floating.copy() if self.floating is not None else self.pix.crop(self.sel)

    def delete_selection(self) -> None:
        if self.sel is None:
            return
        if self.floating is not None:
            self.pix = self.under
            self.floating = self.under = None
        else:
            self.pix = self.pix.copy()
            self.pix.clear(self.sel)
        self.commit()

    def transform(self, fn) -> None:
        """Apply fn(Pix) -> Pix to the selection or to the whole image."""
        if self.sel is None:
            out = fn(self.pix)
            if (out.w, out.h) == (self.pix.w, self.pix.h):
                self.replace(out)
            return
        self._lift()
        self.floating = fn(self.floating)
        self._place(*self.sel[:2])
        self.commit()

    def nudge(self, dx: int, dy: int) -> None:
        if self.sel is None:
            self.replace(self.pix.shift(dx, dy))
            return
        self._lift()
        self._place(self.sel[0] + dx, self.sel[1] + dy)
        self.commit()

    # ------------------------------------------------------------------ Mouse

    def _at(self, event) -> tuple[int, int]:
        cx, cy = self.cell()
        return int(event.position().x() // cx), int(event.position().y() // cy)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.MiddleButton:
            self._drag, self._pan = 'pan', event.globalPosition()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        if event.button() not in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton) or self._drag:
            return
        x, y = self._at(event)
        right = event.button() == Qt.MouseButton.RightButton
        inside = 0 <= x < self.pix.w and 0 <= y < self.pix.h
        pen = self.secondary if right else self.primary
        self._start = self._last = (x, y)
        if self.tool == 'pick':
            if inside:
                self.picked.emit(self.pix.pen_at(x, y, self.mode), right)
            return
        if self.tool == 'select':
            if self._inside(x, y) and not right:
                self._lift(copy=bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier))
                self._drag, self._origin = 'move', self.sel[:2]
            else:
                self.select(None)
                if not right:
                    self._drag = 'mark'
            return
        if self.tool in GRADIENTS:
            if not inside:
                return
            self.floating = self.under = None
            self._area = (pixels.rectangle(self.sel[0], self.sel[1], self.sel[2] - 1, self.sel[3] - 1, True) if self.sel
                          else pixels.flood(self.pix, x, y, self.mode))
            self._other = self.primary if right else self.secondary
        else:
            self.select(None)
        self._before = self.pix
        self.pix = self.pix.copy()
        self._pen = CLEAR if self.tool == 'eraser' else pen
        if self.tool == 'fill':
            if inside:
                for q in pixels.flood(self.pix, x, y, self.mode):
                    self.pix.put(*q, self._pen, self.mode)
                self._finish()
            return
        self._drag = 'draw'
        self._draw_to(x, y, event.modifiers())

    def _draw_to(self, x: int, y: int, modifiers) -> None:
        sx, sy = self._start
        if self.tool in SHAPES + GRADIENTS:
            if modifiers & Qt.KeyboardModifier.ShiftModifier:      # square, circle, 45° line
                dx, dy = x - sx, y - sy
                n = max(abs(dx), abs(dy))
                if self.tool in ('line', 'gradient') and min(abs(dx), abs(dy)) * 2 < n:
                    x, y = (x, sy) if abs(dx) > abs(dy) else (sx, y)
                else:
                    x, y = sx + (n if dx >= 0 else -n), sy + (n if dy >= 0 else -n)
            self.pix = self._before.copy()
            if self.tool in GRADIENTS:
                pixels.gradient(self.pix, self._area, self._start, (x, y), (self._pen, self._other), self.colors,
                                self.tool == 'radial', self.dither, self.mode, self.aspect)
                points = ()
            elif self.tool == 'line':
                points = pixels.line(sx, sy, x, y)
            elif self.tool in ('rect', 'frect'):
                points = pixels.rectangle(sx, sy, x, y, self.tool == 'frect')
            else:
                points = pixels.ellipse(sx, sy, x, y, self.tool == 'fellipse')
        else:
            points = pixels.line(*self._last, x, y)
        for q in points:
            self.pix.put(*q, self._pen, self.mode)
        self._last = (x, y)
        self.refresh()

    def _finish(self) -> None:
        before, self._before = self._before, None
        if not self.pix.same(before):
            self.commit()

    def mouseMoveEvent(self, event):
        x, y = self._at(event)
        pos = (x, y) if 0 <= x < self.pix.w and 0 <= y < self.pix.h else (-1, -1)
        if pos != self._pos:
            self._pos = pos
            self.hovered.emit(*pos)
        if self._drag == 'pan':
            area = self.scroll_area()
            d = event.globalPosition() - self._pan
            self._pan = event.globalPosition()
            if area is not None:
                area.horizontalScrollBar().setValue(area.horizontalScrollBar().value() - round(d.x()))
                area.verticalScrollBar().setValue(area.verticalScrollBar().value() - round(d.y()))
        elif self._drag == 'draw':
            self._draw_to(x, y, event.modifiers())
        elif self._drag == 'mark':
            sx, sy = self._start
            x0, x1 = sorted((max(0, min(sx, self.pix.w - 1)), max(0, min(x, self.pix.w - 1))))
            y0, y1 = sorted((max(0, min(sy, self.pix.h - 1)), max(0, min(y, self.pix.h - 1))))
            self.sel = (x0, y0, x1 + 1, y1 + 1)
            self.update()
            self.selection_changed.emit()
        elif self._drag == 'move':
            self._place(self._origin[0] + x - self._start[0], self._origin[1] + y - self._start[1])
        elif self._drag is None:
            move = self.tool == 'select' and self._inside(x, y)
            self.setCursor(Qt.CursorShape.SizeAllCursor if move else Qt.CursorShape.CrossCursor)

    def mouseReleaseEvent(self, event):
        drag, self._drag = self._drag, None
        if drag == 'pan':
            self.setCursor(Qt.CursorShape.CrossCursor)
        elif drag == 'draw':
            self._finish()
            self.update()
        elif drag == 'move' and self.sel[:2] != self._origin:
            self.commit()

    def leaveEvent(self, event):
        self._pos = (-1, -1)
        self.hovered.emit(-1, -1)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if event.angleDelta().y():
                self.step_zoom(event.angleDelta().y() > 0, event.position())
            event.accept()
        else:
            event.ignore()                                  # scrolls the scroll area

    def keyPressEvent(self, event):
        moves = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}
        if self._drag is None and event.key() in moves and not event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
            self.nudge(*moves[event.key()])
        elif event.key() == Qt.Key.Key_Escape and self._drag is None:
            self.select(None)
        else:
            super().keyPressEvent(event)


def pen_text(pen: int, mode: str) -> str:
    if mode == 'mask':
        return tr('Maske gesetzt') if pen >= 0 else tr('Maske frei')
    return tr('durchsichtig') if pen < 0 else tr('Wert {n}', n=pen)
