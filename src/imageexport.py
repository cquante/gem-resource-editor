# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""Pictures for other programs: PNG files, also as the contents of a drag out of the window."""

from __future__ import annotations

import atexit
import re
import shutil
import tempfile
from functools import lru_cache
from pathlib import Path

from PyQt6.QtCore import QMimeData, QSize, Qt, QUrl
from PyQt6.QtGui import QDrag, QImage
from PyQt6.QtWidgets import QWidget

import img as gemimg
import theme


def file_stem(resource: str, title: str) -> str:
    name = re.sub(r'[^\w-]+', '_', title).strip('_')
    return f'{resource}_{name}' if name else resource


def write_image(img: QImage, path: Path) -> None:
    """The suffix decides: IMG for GEM, otherwise PNG."""
    if path.suffix.lower() == '.img':
        try:
            path.write_bytes(gemimg.encode(img))
        except gemimg.ImgError as e:
            raise OSError(str(path)) from e
    elif not img.save(str(path), 'PNG'):
        raise OSError(str(path))


def write_files(images: list[tuple[str, QImage]], folder: Path) -> list[Path]:
    """images: (file name without suffix, picture). Existing files stay, the new ones get a number then."""
    out = []
    for stem, img in images:
        path, n = folder / f'{stem}.png', 1
        while path.exists():
            n += 1
            path = folder / f'{stem}_{n}.png'
        if not img.save(str(path), 'PNG'):
            raise OSError(str(path))
        out.append(path)
    return out


@lru_cache(maxsize=1)
def _temporary() -> Path:
    """Kept until the program ends: the target may still be copying when the drag is over."""
    folder = Path(tempfile.mkdtemp(prefix='gem-rsc-editor-'))
    atexit.register(shutil.rmtree, folder, True)
    return folder


def drag(source: QWidget, images: list[tuple[str, QImage]]) -> bool:
    """Offer the pictures as files; where they may go is up to the target. Returns whether it took them."""
    folder = Path(tempfile.mkdtemp(dir=_temporary()))
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in write_files(images, folder)])
    if len(images) == 1:
        mime.setImageData(images[0][1])
    d = QDrag(source)
    d.setMimeData(mime)
    box = QSize(48, 48)
    d.setPixmap(theme.tile_icon(images[0][1], box).pixmap(box))
    return d.exec(Qt.DropAction.CopyAction) != Qt.DropAction.IgnoreAction
