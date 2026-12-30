# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""GEM pictures (IMG, XIMG)."""
import struct
import unittest

import common
import editor
import imageexport
import imageimport
import img
from PyQt6.QtCore import QMimeData, QUrl
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QApplication, QFileDialog

app = QApplication.instance() or QApplication([])


def picture(colors, w=37, h=9) -> QImage:
    out = QImage(w, h, QImage.Format.Format_ARGB32)
    for y in range(h):
        for x in range(w):
            out.setPixelColor(x, y, QColor(colors[(x // 5 + (y // 3) * 3) % len(colors)]))
    return out


class Img(unittest.TestCase):
    def test_packing(self):
        """Every kind of record, as in the documentation."""
        head = struct.pack('>8H', 1, 8, 1, 2, 372, 372, 48, 4)
        data = head + (b'\0\0\xff\x02' + b'\x83\x03'                      # twice: three bytes FF, three 00
                       + b'\x80\x02\xa5\x5a' + b'\0\x02\x12\x34'           # as it is, then a pattern twice
                       + b'\x06')
        out = img.decode(data)
        row = lambda y: int(''.join('1' if out.pixel(x, y) & 0xFFFFFF == 0 else '0' for x in range(48)), 2).to_bytes(6, 'big').hex()
        self.assertEqual([row(y) for y in range(4)], ['ffffff000000', 'ffffff000000', 'a55a12341234', '000000000000'])
        self.assertEqual(img.decode(data[:-1]).size(), out.size())         # cut off at the end

    def test_there_and_back(self):
        for colors, planes in ((['white', 'black'], 1), (['white', 'black', 'red'], 2), (['red', 'blue'], 1),
                               (['white', 'red', 'green', 'blue', 'black', 'yellow'], 4), ([f'#{n:02x}4080' for n in range(0, 255, 9)], 8)):
            old = picture(colors, 160, 60)
            data = img.encode(old)
            self.assertEqual(struct.unpack('>H', data[4:6])[0], planes)
            self.assertEqual(data[16:20] == b'XIMG', colors != ['white', 'black'])
            self.assertEqual(img.decode(data), old, colors)

    def test_refuses(self):
        many = QImage(20, 20, QImage.Format.Format_ARGB32)
        for i in range(400):
            many.setPixelColor(i % 20, i // 20, QColor(i % 256, i // 2, 7))
        self.assertRaises(img.ImgError, img.encode, many)
        self.assertRaises(OSError, imageexport.write_image, many, common.TMP / 'x.img')
        for data in (b'', b'\0' * 64, b'BM' + bytes(60)):
            self.assertRaises(img.ImgError, img.decode, data)

    def test_import_and_export(self):
        path = common.TMP / 'BILD.IMG'
        path.write_bytes(img.encode(picture(['white', 'black', 'red'])))
        self.assertEqual(imageimport.read_image(str(path)), picture(['white', 'black', 'red']))
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(path))])
        self.assertEqual(imageimport.image_files(mime), [str(path)])
        disk = common.TMP / 'disk.img'                                     # of a floppy disk
        disk.write_bytes(bytes(1000))
        self.assertTrue(imageimport.read_image(str(disk)).isNull())
        w = editor.MainWindow()
        ask = QFileDialog.getSaveFileName
        try:
            w.load(common.sample())
            el = w.doc.of_kind('icon')[0]
            w.open_key((el.kind, el.index))
            ed = w.tabs.currentWidget()
            QFileDialog.getSaveFileName = lambda *a: (str(common.TMP / 'icon.png'), a[3].split(';;')[1])
            ed.export_image()
        finally:
            QFileDialog.getSaveFileName = ask
            w.doc = None
            w.close()
        self.assertFalse((common.TMP / 'icon.png').exists())
        out = imageimport.read_image(str(common.TMP / 'icon.img'))
        self.assertEqual((out.width(), out.height()), (el.state.w, el.state.h))


if __name__ == '__main__':
    unittest.main()
