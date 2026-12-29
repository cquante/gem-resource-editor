# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""Icons, GEM font and shared drawing helpers of the user interface."""

from __future__ import annotations

from array import array
from functools import lru_cache
from pathlib import Path

from PyQt6.QtCore import QRect, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QFontDatabase, QIcon, QImage, QPainter, QPalette, QPixmap
from PyQt6.QtWidgets import QApplication

import render

HERE = Path(__file__).parent


@lru_cache(maxsize=None)
def _icon(name: str, color: str, disabled: str) -> QIcon:
    svg = (HERE / 'icons' / f'{name}.svg').read_text(encoding='utf-8')
    icon = QIcon()
    for mode, c in ((QIcon.Mode.Normal, color), (QIcon.Mode.Disabled, disabled)):
        for size in (22, 44):
            big = svg.replace('#232629', c).replace('<svg ', f'<svg width="{size}" height="{size}" ', 1)
            pm = QPixmap()
            pm.loadFromData(big.encode(), 'SVG')
            pm.setDevicePixelRatio(size / 22)
            icon.addPixmap(pm, mode)
    return icon


def icon(name: str) -> QIcon:
    """Breeze icon in the desktop's text color, so it suits light and dark themes."""
    pal = QApplication.palette()
    return _icon(name, pal.color(QPalette.ColorRole.WindowText).name(),
                 pal.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText).name())


@lru_cache(maxsize=1)
def _gem_family() -> str:
    fid = QFontDatabase.addApplicationFont(str(HERE / 'gemsystem.ttf'))
    families = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
    return families[0] if families else 'monospace'


def gem_font(scale: int = 1) -> QFont:
    """The 8×16 system font, pixel-exact at multiples of 16 pixels."""
    f = QFont(_gem_family())
    f.setPixelSize(16 * scale)
    f.setStyleStrategy(QFont.StyleStrategy.NoAntialias)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f


def to_qimage(r: render.Rendered) -> QImage:
    if r.indexed is not None:
        px, cov, pal = r.indexed
        img = QImage(px, r.w, r.h, r.w, QImage.Format.Format_Indexed8)
        img.setColorTable([0xFF000000 | c for c in pal] + [0xFF000000] * (256 - len(pal)))
        img = img.convertToFormat(QImage.Format.Format_ARGB32)
        img.setAlphaChannel(QImage(cov, r.w, r.h, r.w, QImage.Format.Format_Grayscale8))
        return img
    buf = array('I', (0 if c is None else 0xFF000000 | c for c in r.colors))
    return QImage(buf.tobytes(), r.w, r.h, r.w * 4, QImage.Format.Format_ARGB32).copy()


def vdi_rgb(pal, pen: int) -> int:
    return render.pen_rgb(pal, pen)


@lru_cache(maxsize=512)
def color_icon(rgb: int) -> QIcon:
    pm = QPixmap(16, 16)
    pm.fill(QColor(f'#{rgb:06X}'))
    p = QPainter(pm)
    p.setPen(QColor(128, 128, 128))
    p.drawRect(0, 0, 15, 15)
    p.end()
    return QIcon(pm)


def is_dark() -> bool:
    return QApplication.palette().color(QPalette.ColorRole.Window).lightness() < 128


def paint_checker(p: QPainter, rect: QRect, cell: int = 8) -> None:
    """Checkerboard as the sign for “transparent”."""
    a, b = (QColor(0x4A4A4E), QColor(0x3C3C40)) if is_dark() else (QColor(0xFFFFFF), QColor(0xE4E4E8))
    tile = QPixmap(2 * cell, 2 * cell)
    tile.fill(a)
    q = QPainter(tile)
    q.fillRect(cell, 0, cell, cell, b)
    q.fillRect(0, cell, cell, cell, b)
    q.end()
    p.drawTiledPixmap(rect, tile, rect.topLeft())


def scaled(img: QImage, box: QSize, max_zoom: int = 4) -> QImage:
    """Enlarge only by integers and with hard edges, shrink smoothly."""
    zoom = min(box.width() // max(1, img.width()), box.height() // max(1, img.height()), max_zoom)
    if zoom >= 1:
        return img.scaled(img.width() * zoom, img.height() * zoom)
    return img.scaled(box, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


def tile_icon(img: QImage | None, box: QSize) -> QIcon:
    """Tile image of fixed size, contents centered on a checkerboard."""
    pm = QPixmap(box)
    pm.fill(Qt.GlobalColor.transparent)
    if img is not None:
        img = scaled(img, box)
        r = QRect((box.width() - img.width()) // 2, (box.height() - img.height()) // 2, img.width(), img.height())
        p = QPainter(pm)
        paint_checker(p, r)
        p.drawImage(r.topLeft(), img)
        p.end()
    out = QIcon(pm)
    out.addPixmap(pm, QIcon.Mode.Selected)            # do not tint, or the colors would be wrong
    return out
