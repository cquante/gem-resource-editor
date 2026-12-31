# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""Pictures from other programs: conversion, adjustment dialog, drag and drop in and out."""

import unittest
from dataclasses import replace
from pathlib import Path

import common
from PyQt6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PyQt6.QtGui import QColor, QDragEnterEvent, QDragMoveEvent, QDropEvent, QImage, QPainter
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel

app = QApplication.instance() or QApplication(['test'])

import create  # noqa: E402
import editor  # noqa: E402
import header  # noqa: E402
import imageexport  # noqa: E402
import imageimport  # noqa: E402
import objecteditor  # noqa: E402
import render  # noqa: E402
import theme  # noqa: E402
from document import Document, level_colors  # noqa: E402
from imageimport import ImportDialog, Options, prepare, quantize  # noqa: E402

BW = [0xFFFFFF, 0]


def picture(w: int, h: int, back='white') -> QImage:
    """A red disc on a plain background."""
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(QColor(back))
    p = QPainter(img)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor('red'))
    p.drawEllipse(w // 4, h // 4, w // 2, h // 2)
    p.end()
    return img


def ramp(w: int, h: int) -> QImage:
    img = QImage(w, h, QImage.Format.Format_RGB32)
    for x in range(w):
        for y in range(h):
            img.setPixelColor(x, y, QColor(*[255 * x // (w - 1)] * 3))
    return img


class Conversion(unittest.TestCase):
    def test_fit(self):
        img = picture(100, 50)
        for fit, rect in {'fit': (0, 8, 32, 16), 'fill': (0, 0, 32, 32), 'stretch': (0, 0, 32, 32), 'orig': (0, 0, 32, 32)}.items():
            px, r = prepare(img, Options(32, 32, fit))
            self.assertEqual((r.x(), r.y(), r.width(), r.height(), len(px)), (*rect, 1024), fit)
            self.assertEqual(sum(c >> 24 > 127 for c in px), r.width() * r.height())
        small, r = prepare(picture(10, 6), Options(32, 32, 'orig'))
        self.assertEqual((r.x(), r.y(), r.width(), r.height()), (11, 13, 10, 6))
        self.assertEqual(small[16 * 32 + 16], 0xFFFF0000)

    def test_default_dither(self):
        way = lambda *a: imageimport.default_options(ramp(64, 64), *a).dither
        self.assertEqual([way(32, 32, 'new', 2), way(32, 32, 'new', 16), way(128, 64, 'new', 16)], ['diffusion', 'none', 'diffusion'])

    def test_default_size(self):
        """In the shape of the picture, as far as widths in steps of 16 permit."""
        size = lambda kind, *s: imageimport.default_size(kind, QImage(*s, QImage.Format.Format_RGB32))
        for kind in ('icon', 'cicon'):
            self.assertEqual([size(kind, *s) for s in ((300, 120), (120, 300), (600, 800), (500, 500), (3000, 1), (1, 3000))],
                             [(32, 13), (16, 40), (32, 43), (32, 32), (32, 1), (16, 64)])
            self.assertEqual([size(kind, *s) for s in ((64, 40), (20, 40))], [(64, 40), (32, 40)])     # small ones as they are
        self.assertEqual((size('image', 300, 120), size('cursor', 300, 120)), ((304, 120), (16, 16)))

    def test_suggested_depths(self):
        def stripes(*colors):
            img = QImage(20 * len(colors), 30, QImage.Format.Format_ARGB32)
            p = QPainter(img)
            for i, c in enumerate(colors):
                p.fillRect(20 * i, 0, 20, 30, QColor(c))
            p.end()
            return img
        clear = QImage(40, 40, QImage.Format.Format_ARGB32)
        clear.fill(0)
        gem = ['#%06x' % render.pen_rgb(common.PAL, pen) for pen in range(16)]
        for depths, img in (((4,), stripes(*gem)), ((4,), stripes('white', 'red')), ((4,), clear), ((4,), picture(2000, 900)),
                            ((8,), stripes('white', '#e6b442')), ((8,), stripes('white', '#2d7d41')), ((8,), ramp(100, 50))):
            o = imageimport.default_options(img, *imageimport.default_size('cicon', img), 'cicon', 16, True)
            self.assertEqual(imageimport.suggested_depths(img, o, common.PAL), depths)

    def test_extreme_sizes(self):
        for size in ((1, 1), (3000, 1), (1, 3000), (17, 900)):
            for fit, _ in imageimport.FITS:
                for cut in (False, True):
                    px, _ = prepare(picture(*size), Options(16, 5, fit, cutout=cut))
                    self.assertEqual(len(px), 80)

    def test_cut_out(self):
        px, _ = prepare(picture(64, 64), Options(32, 32, cutout=True))
        self.assertEqual((px[0] >> 24, px[16 * 32 + 16]), (0, 0xFFFF0000))
        ring = picture(64, 64, 'red')
        p = QPainter(ring)
        p.fillRect(20, 20, 24, 24, QColor('blue'))
        p.fillRect(28, 28, 8, 8, QColor('red'))                         # enclosed, does not reach the edge
        p.end()
        px, _ = prepare(ring, Options(64, 64, 'orig', cutout=True))
        self.assertEqual((px[0] >> 24, px[32 * 64 + 32]), (0, 0xFFFF0000))

    def test_exact_colors_stay(self):
        colors = common.PAL[:16]
        img = QImage(16, 1, QImage.Format.Format_RGB32)
        for i, c in enumerate(colors):
            img.setPixel(i, 0, 0xFF000000 | c)
        for dither in ('none', 'diffusion'):
            o = Options(16, 1, 'orig', dither=dither)
            self.assertEqual(list(quantize(prepare(img, o)[0], 16, 1, colors, True, o).data), list(range(16)))

    def test_dither_keeps_brightness(self):
        for dither in ('ordered', 'diffusion'):
            o = Options(64, 64, 'orig', dither=dither)
            pix = quantize(prepare(ramp(64, 64), o)[0], 64, 64, BW, True, o)
            for part in range(4):
                dark = sum(pix.data[y * 64 + x] for y in range(64) for x in range(part * 16, part * 16 + 16)) / 1024
                self.assertAlmostEqual(dark, 1 - (part + .5) / 4, delta=.06)
        o = Options(64, 64, 'orig')
        plain = quantize(prepare(ramp(64, 64), o)[0], 64, 64, BW, True, o)
        self.assertEqual(sum(plain.data[:64]), 32)
        count = lambda **kw: sum(quantize(prepare(ramp(64, 64), o)[0], 64, 64, BW, True, replace(o, **kw)).data[:64])
        self.assertLess(count(brightness=30), 32)
        self.assertEqual(count(invert=True), 32)
        self.assertEqual(quantize(prepare(ramp(64, 64), o)[0], 64, 64, BW[::-1], True, o).data[:64],
                         bytes(1 - v for v in plain.data[:64]))

    def test_transparency(self):
        o = Options(32, 32, 'orig', dither='diffusion')
        px = prepare(picture(32, 32, 'transparent'), o)[0]
        pix = quantize(px, 32, 32, BW, True, o)
        self.assertEqual((pix.mask[0], pix.mask[16 * 33]), (0, 1))
        self.assertIsNone(quantize(px, 32, 32, BW, False, o).mask)

    def test_masks(self):
        img = QImage(9, 9, QImage.Format.Format_ARGB32)
        img.fill(0)
        for i in range(2, 7):                                            # a square ring
            for x, y in ((i, 2), (i, 6), (2, i), (6, i)):
                img.setPixel(x, y, 0xFF000000)

        def mask(how, **kw):
            o = Options(9, 9, 'orig', mask=how, **kw)
            pix = quantize(prepare(img, o)[0], 9, 9, BW, True, o)
            self.assertEqual(sum(pix.data), 16)                          # the picture itself stays the same
            return {(i % 9, i // 9) for i, v in enumerate(pix.mask) if v}
        square = lambda a, b: {(x, y) for x in range(a, b) for y in range(a, b)}
        self.assertEqual(mask('exact'), square(2, 7) - square(3, 6))
        self.assertEqual((mask('closed'), mask('border'), mask('full')), (square(2, 7), square(1, 8), square(0, 9)))
        px, r = prepare(picture(100, 100), Options(32, 32, mask='border'))
        self.assertEqual((r.x(), r.width()), (1, 30))                    # leaves room for the margin

    def test_suggested_mask(self):
        way = lambda img, masked=True: (lambda o: (o.cutout, o.mask))(imageimport.default_options(img, 32, 32, masked=masked))
        self.assertEqual(way(picture(50, 50, 'transparent')), (False, 'border'))
        self.assertEqual(way(picture(50, 50)), (True, 'border'))         # plain background: cut it out
        self.assertEqual(way(ramp(50, 50)), (False, 'exact'))            # a photo fills everything
        self.assertEqual(way(picture(50, 50), False), (False, 'exact'))
        plain = QImage(20, 20, QImage.Format.Format_RGB32)
        plain.fill(0xFF0000)
        self.assertEqual(way(plain), (False, 'exact'))

    def test_new_elements_reach_the_file(self):
        doc = common.document()
        made = []
        for kind, depths in (('icon', (4,)), ('cicon', (4, 8)), ('image', (4,))):
            img = picture(200, 120)
            o = replace(imageimport.default_options(img, *imageimport.default_size(kind, img)), depths=depths, cutout=True)
            made.append(doc.add(kind, imageimport.new_state(kind, img, o, common.PAL)))
        self.assertEqual([(e.state.w, e.state.h) for e in made], [(32, 19), (32, 19), (208, 120)])
        self.assertEqual([lv.planes for lv in made[1].state.levels], [1, 4, 8])
        doc.save()
        again = Document(doc.path)
        for e in made:
            self.assertEqual(next(x for x in again.of_kind(e.kind) if x.index == e.index).state, e.state)

    def test_cursor(self):
        doc = Document(common.write(create.empty_file()))
        el = doc.add('cursor', imageimport.new_state('cursor', picture(64, 64), Options(16, 16, cutout=True), common.PAL))
        doc.save()
        self.assertEqual(Document(doc.path).of_kind('cursor')[0].state, el.state)


class DragAndDrop(unittest.TestCase):
    def setUp(self):
        self.w = editor.MainWindow()
        self.w.resize(1300, 850)
        self.w.show()
        self.w.set_screen('vga16')
        self.w.load(common.sample())
        self.w.tree.expandAll()
        app.processEvents()
        self.exec, self.dialogs, self.adjust = ImportDialog.exec, [], lambda dlg: True
        ImportDialog.exec = lambda dlg: self.dialogs.append(dlg) or self.adjust(dlg)

    def tearDown(self):
        ImportDialog.exec = self.exec
        self.w.doc = None
        self.w.close()

    def files(self, *sizes) -> QMimeData:
        mime, urls = QMimeData(), []
        for i, size in enumerate(sizes):
            path = common.write(b'', f'bild{i}.png')
            self.assertTrue(picture(*size).save(str(path)))
            urls.append(QUrl.fromLocalFile(str(path)))
        mime.setUrls(urls)
        return mime

    def drop(self, mime: QMimeData, pos: QPoint) -> bool:
        """As the window system would do it; was it accepted?"""
        args = Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        enter, move, drop = QDragEnterEvent(pos, *args), QDragMoveEvent(pos, *args), QDropEvent(QPointF(pos), *args)
        self.w.dragEnterEvent(enter)
        if not enter.isAccepted():
            return False
        self.w.dragMoveEvent(move)
        if not move.isAccepted():
            return False
        self.w.dropEvent(drop)
        QTest.qWait(20)
        return True

    def at(self, key) -> QPoint:
        view = self.w.tree.viewport()
        self.w.tree.scrollToItem(self.w.nodes[key])
        return view.mapTo(self.w, self.w.tree.visualItemRect(self.w.nodes[key]).center())

    def count(self, kind: str) -> int:
        return len(self.w.doc.of_kind(kind))

    def test_categories_in_the_tree(self):
        for kind in ('icon', 'cicon', 'image'):
            n = self.count(kind)
            self.assertTrue(self.drop(self.files((100, 80)), self.at(('category', kind))))
            self.assertEqual(self.count(kind), n + 1)
            self.assertIs(self.w.tabs.currentWidget().element, self.w.doc.of_kind(kind)[-1])
        self.assertTrue(self.drop(self.files((20, 20)), self.at(('icon', 0))))      # an element stands for its category
        self.assertEqual((self.count('icon'), len(self.dialogs)), (3, 4))
        self.w.open_key(('menu', 1))
        app.processEvents()
        c = self.w.tabs.currentWidget().canvas
        self.assertFalse(self.drop(self.files((20, 20)), c.mapTo(self.w, QPoint(5, 5))))     # nothing for a menu
        for key in (('category', 'dialog'), ('category', 'string'), ('file',), ('category', 'cursor')):
            self.assertFalse(self.drop(self.files((20, 20)), self.at(key)), key)
        self.assertEqual(len(self.dialogs), 4)
        self.assertTrue(self.w.save())

    def test_overview_and_cancel(self):
        self.w.open_key(('category', 'cicon'))
        app.processEvents()
        view, n = self.w.category_view, self.count('cicon')
        self.assertFalse(any(v.acceptDrops() for v in (view.tiles, view.tiles.viewport(), self.w.tree, self.w.tree.viewport())))
        pos = view.mapTo(self.w, view.rect().center())
        self.adjust = lambda dlg: False
        self.assertTrue(self.drop(self.files((40, 40), (40, 40)), pos))
        self.assertEqual((self.count('cicon'), len(self.dialogs), self.w.doc.modified), (n, 1, False))
        self.adjust = lambda dlg: dlg.depths.setCurrentIndex(2) or True
        self.drop(self.files((40, 40)), pos)
        self.assertEqual([lv.planes for lv in self.w.doc.of_kind('cicon')[-1].state.levels], [1, 4, 8])

    def test_several_pictures(self):
        n, m = self.count('icon'), self.count('image')
        self.drop(self.files((30, 30), (90, 90), (40, 40)), self.at(('category', 'icon')))
        self.assertEqual((self.count('icon'), len(self.dialogs)), (n + 3, 3))
        self.assertIn('(2/3)', self.dialogs[1].windowTitle())
        self.adjust = lambda dlg: dlg.rest.setChecked(True) or True
        self.drop(self.files((30, 30), (90, 50), (2000, 1000)), self.at(('category', 'image')))
        self.assertEqual((self.count('image'), len(self.dialogs)), (m + 3, 4))
        self.assertEqual([(e.state.w, e.state.h) for e in self.w.doc.of_kind('image')[-3:]], [(32, 30), (96, 50), (640, 320)])

    def test_depths_are_suggested_until_chosen(self):
        def orange(w, h):
            img = QImage(w, h, QImage.Format.Format_ARGB32)
            img.fill(QColor('#e6b442'))
            QPainter(img).fillRect(0, 0, w, h // 3, QColor('#2d7d41'))
            return img
        made = lambda n: [[lv.planes for lv in e.state.levels[1:]] for e in self.w.doc.of_kind('cicon')[-n:]]
        few, many = ('few.png', picture(40, 40)), ('many.png', orange(40, 40))
        self.w.insert_images('cicon', [few, many, few])
        self.assertEqual(made(3), [[4], [8], [4]])
        self.adjust = lambda dlg: dlg.rest.setChecked(True) or True
        self.w.insert_images('cicon', [few, many])
        self.assertEqual(made(2), [[4], [8]])
        self.adjust = lambda dlg: '1/3' not in dlg.windowTitle() or dlg.depths.setCurrentIndex(2) or True
        self.w.insert_images('cicon', [few, many, few])                  # chosen once, it stays
        self.assertEqual(made(3), [[4, 8]] * 3)

        def change(dlg):
            self.assertEqual((dlg.how.currentData(), dlg.depths.currentData()), ('icon', (4,)))
            dlg.how.setCurrentIndex(dlg.how.findData('cicon'))
            dlg.how.activated.emit(0)
            return True
        self.adjust = change
        self.w.insert_images('icon', [many])
        self.assertEqual(made(1), [[8]])

    def test_shape_of_the_picture(self):
        self.drop(self.files((300, 120)), self.at(('category', 'cicon')))
        self.assertEqual([(e.state.w, e.state.h) for e in self.w.doc.of_kind('cicon')[-1:]], [(32, 13)])

        def larger(dlg):
            dlg.w.stepUp()
            dlg.rest.setChecked(True)
            return True
        self.adjust = larger
        for locked, sizes in ((True, [(48, 19), (48, 19), (16, 40), (48, 48)]), (False, [(48, 13)] * 4)):
            self.adjust = lambda dlg: dlg.lock.setChecked(locked) or larger(dlg)
            self.drop(self.files((300, 120), (600, 240), (120, 300), (90, 90)), self.at(('category', 'cicon')))
            self.assertEqual([(e.state.w, e.state.h) for e in self.w.doc.of_kind('cicon')[-4:]], sizes)
        self.assertTrue(self.w.save())

    def open(self, kind):
        self.w.open_key((kind, 0))
        app.processEvents()
        return self.w.tabs.currentWidget()

    def test_into_the_pixel_editor(self):
        ed = self.open('cicon')
        c, before = ed.canvas, ed.state
        c.set_zoom(8)
        app.processEvents()
        spot = c.mapTo(self.w, QPoint(8 * 8 + 4, 8 * 8 + 4))             # pixel 8, 8
        self.adjust = lambda dlg: False
        self.assertTrue(self.drop(self.files((8, 8)), spot))
        self.assertEqual(ed.state, before)                               # asked and declined
        self.adjust = lambda dlg: True
        self.drop(self.files((8, 8)), spot)
        self.assertEqual((self.dialogs[-1].options().how, c.sel), ('float', (3, 3, 13, 13)))       # 8 × 8 and the margin of the mask
        self.assertEqual(c.colors[ed.state.pix(ed.level).pen_at(8, 8)], 0xFF0000)
        ed.canvas.nudge(1, 0)
        self.assertEqual(c.sel, (4, 3, 14, 13))                          # can still be moved
        self.w.undo()
        self.w.undo()
        self.assertEqual(ed.state, before)
        self.adjust = lambda dlg: dlg.how.setCurrentIndex(2) or True
        self.drop(self.files((100, 100)), spot)
        self.assertEqual({lv.data != old.data for lv, old in zip(ed.state.levels, before.levels)}, {True})
        self.assertFalse(any(lv.has_selected for lv in ed.state.levels))
        self.w.undo()
        self.assertEqual(ed.state, before)                               # one step
        self.adjust = lambda dlg: dlg.how.setCurrentIndex(1) or True
        self.drop(self.files((100, 100)), spot)
        changed = [lv != old for lv, old in zip(ed.state.levels, before.levels)]
        self.assertEqual(changed.count(True), 1)

    def test_into_a_selection_and_an_empty_image(self):
        ed = self.open('icon')
        ed.canvas.select((2, 3, 12, 9))
        ed.insert_image(picture(60, 60))
        dlg = self.dialogs[-1]
        self.assertEqual((dlg.w.value(), dlg.h.value(), ed.canvas.sel), (10, 6, (4, 3, 10, 9)))
        self.w.create('cicon')
        self.w.tabs.currentWidget().insert_image(picture(60, 60))
        self.assertEqual(self.dialogs[-1].options().how, 'all')
        self.assertFalse(self.dialogs[-1].w.isEnabled())
        self.w.create('icon')
        self.w.tabs.currentWidget().insert_image(picture(60, 60))
        self.assertEqual(self.dialogs[-1].options().how, 'replace')

    def test_into_a_dialog(self):
        self.w.open_key(('dialog', 0))
        app.processEvents()
        ed, doc = self.w.tabs.currentWidget(), self.w.doc
        c, before, count = ed.canvas, ed.state, {k: self.count(k) for k in ('icon', 'cicon', 'image')}
        root = c.rects[ed.objects()[0].index]
        spot = lambda x, y: c.mapTo(self.w, QPoint(root[0] + x, root[1] + y))
        self.adjust = lambda dlg: False
        self.drop(self.files((32, 32)), spot(100, 140))
        self.assertEqual((ed.state, doc.modified), (before, False))
        self.adjust = lambda dlg: True
        self.assertTrue(self.drop(self.files((32, 32)), spot(105, 140)))
        o = ed.state.get(ed.current)
        self.assertIs(self.w.tabs.currentWidget(), ed)
        self.assertEqual((o.obj, o.type, o.ref), (len(before.objects), 33, doc.of_kind('cicon')[-1]))
        self.assertEqual(ed.geometry_of(o.obj), (88, 128, 32, 32))       # centered, on characters
        self.assertFalse(any('hinaus' in line for line in ed.notes.text().split()))

        def as_image(dlg):
            self.assertEqual(dlg.mask.isEnabled(), '1/2' in dlg.windowTitle())
            self.assertEqual(dlg.depths.isEnabled(), '1/2' in dlg.windowTitle())     # the choice is kept
            dlg.how.setCurrentIndex(0)
            dlg.how.activated.emit(0)
            dlg.show_result()
            self.assertFalse(dlg.depths.isEnabled())
            return True
        self.adjust = as_image
        self.drop(self.files((60, 40), (60, 40)), spot(5, 5))            # not beyond the edge
        a, b = ed.state.objects[-2:]
        self.assertEqual((a.type, ed.geometry_of(a.obj)), (23, (0, 0, 64, 40)))
        self.assertEqual((b.type, ed.geometry_of(b.obj)[0]), (23, 0))
        self.assertGreater(ed.geometry_of(b.obj)[1], 0)
        self.assertEqual({k: self.count(k) - n for k, n in count.items()}, {'icon': 0, 'cicon': 1, 'image': 2})
        state = ed.state
        self.assertTrue(self.w.save())
        self.assertEqual(common.plain(Document(doc.path).of_kind('dialog')[0].state), common.plain(state))
        self.adjust = lambda dlg: self.assertEqual(dlg.how.currentData(), 'cicon') or True
        self.drop(self.files((3000, 2000)), spot(100, 100))              # no larger than the dialog
        g = ed.geometry_of(ed.current)
        self.assertTrue(g[0] + g[2] <= root[2] and g[1] + g[3] <= root[3], g)
        ed.add(objecteditor.new_object(20, doc))                         # into the box under the mouse
        box = ed.current
        ed._store(ed._placed(ed.state, box, (160, 32, 128, 96)))
        self.adjust = lambda dlg: True
        r = c.rects[ed.objects()[box].index]
        self.drop(self.files((16, 16)), c.mapTo(self.w, QPoint(r[0] + 100, r[1] + 80)))
        self.assertEqual(ed.state.parent(ed.current), box)

    def test_color_in_a_new_file(self):
        self.w._show(Document('new.rsc', create.empty_file()))
        red = lambda s: 0xFF0000 in {level_colors(s, lv, common.PAL)[v] for i, lv in enumerate(s.levels) if not lv.mono
                                     for v in set(s.pix(i).data)}
        for i, (kind, size) in enumerate({'icon': (32, 32), 'image': (90, 60)}.items()):
            self.adjust = lambda dlg: self.assertFalse(dlg.note.isHidden()) or True
            self.drop(self.files(size), self.at(('category', kind)))
            self.assertEqual((self.count(kind), self.count('cicon')), (1, i))        # what was asked for, with a hint

            def in_color(dlg):
                dlg.how.setCurrentIndex(dlg.how.findData('cicon'))
                dlg.how.activated.emit(0)
                dlg.show_result()
                self.assertTrue(dlg.note.isHidden() and dlg.depths.isEnabled() and dlg.mask.isEnabled())
                return True
            self.adjust = in_color
            self.drop(self.files(size), self.at(('category', kind)))
            self.assertTrue(red(self.w.doc.of_kind('cicon')[-1].state))
        self.w.create('dialog')
        ed = self.w.tabs.currentWidget()
        self.adjust = lambda dlg: self.assertEqual(dlg.how.currentData(), 'cicon') or True
        for size in ((32, 32), (120, 100)):
            self.w.place_images(ed, [('x', picture(*size))], (4, 4))
            s = ed.state.get(ed.current).ref.state
            self.assertEqual((s.kind, s.w, s.h, red(s)), ('cicon', (size[0] + 15) // 16 * 16, size[1], True))
        self.adjust = lambda dlg: self.assertEqual((dlg.how.currentData(), dlg.note.isHidden()), ('image', True)) or True
        self.w.place_images(ed, [('x', ramp(120, 100))], (4, 4))         # no colors to lose
        again = Document('again.rsc', self.w.doc.build())
        self.assertEqual([e.state for e in again.of_kind('cicon')], [e.state for e in self.w.doc.of_kind('cicon')])

    def test_several_colors_from_bitmaps(self):
        img = picture(60, 40)
        QPainter(img).fillRect(26, 16, 8, 8, QColor(0, 0, 255))
        states, look = imageimport.layers(img, Options(64, 40, 'orig', cutout=True), common.PAL)
        self.assertEqual(sorted(s.props['color'] for s in states), [2, 4])          # red and blue; white is transparent
        self.assertFalse(any(a and b for a, b in zip(*(s.levels[0].data for s in states))))
        self.assertEqual(look.pixelColor(32, 20).blue(), 255)
        states, _ = imageimport.layers(img, Options(64, 40, 'orig'), common.PAL)
        self.assertEqual(states[0].props['color'], 0)                               # white belongs to the picture
        self.assertEqual(sum(sum(s.levels[0].data) for s in states), 60 * 40)
        states, _ = imageimport.layers(ramp(64, 32), Options(64, 32, dither='diffusion', inks=0), common.PAL)
        self.assertLessEqual({s.props['color'] for s in states}, {0, 1, 2, 3})
        sweep = QImage(64, 32, QImage.Format.Format_RGB32)
        for x in range(64):
            QPainter(sweep).fillRect(x, 0, 1, 32, QColor(4 * x, 4 * x, 255 - 4 * x))
        states, look = imageimport.layers(sweep, Options(64, 32, dither='diffusion', inks=2), common.PAL)
        self.assertEqual({s.props['color'] for s in states} - {0}, {4, 6})          # blue and yellow, not the grays between
        self.assertEqual([look.pixelColor(x, 16).rgb() & 0xFFFFFF for x in (0, 63)], [0x0000FF, 0xFFFF00])
        blank = QImage(16, 16, QImage.Format.Format_ARGB32)
        blank.fill(0)
        self.assertEqual(len(imageimport.layers(blank, Options(16, 16), common.PAL)[0]), 1)

        self.w.open_key(('dialog', 0), keep=True)
        ed, n = self.w.tabs.currentWidget(), self.count('image')
        before = ed.state

        def stacked(dlg):
            self.assertFalse(dlg.inks.isEnabled())
            dlg.how.setCurrentIndex(dlg.how.findData('layers'))
            dlg.how.activated.emit(0)
            dlg.show_result()
            self.assertEqual((dlg.inks.isEnabled(), dlg.depths.isEnabled(), dlg.mask.isEnabled()), (True, False, False))
            return True
        self.adjust = stacked
        self.w.place_images(ed, [('Logo.png', img)], (100, 80))
        box = ed.state.get(ed.current)
        inside = [ed.state.get(c) for c in box.children]
        self.assertEqual((box.type, box.name, len(inside), self.count('image')), (25, 'LOGO', 2, n + 2))
        self.assertEqual({(o.type, o.x, o.y, o.w, o.h) for o in inside}, {(23, 0, 0, box.w, box.h)})
        shown = theme.to_qimage(self.w.draw_tree(ed.element))
        x, y = (a + b for a, b in zip(ed.canvas.rects[ed.objects()[box.obj].index][:2], (32, 20)))
        self.assertEqual([shown.pixelColor(x + d, y).rgb() & 0xFFFFFF for d in (0, 10)], [0x0000FF, 0xFF0000])
        doc = self.w.doc
        self.assertEqual(common.plain(Document('x.rsc', doc.build()).of_kind('dialog')[0].state),
                         [replace(o, name='') for o in common.plain(ed.state)])
        self.w.undo()
        self.assertEqual(ed.state, before)                                          # one step
        self.w.set_screen('st-mid')
        self.adjust = lambda dlg: self.assertEqual(dlg.inks.currentData(), 0) or False
        self.w.place_images(ed, [('Logo.png', img)], (100, 80))

    def test_names_from_file_names(self):
        name = lambda text: header.name_from(text, 16)
        self.assertEqual([name(t) for t in ('Öl-Kanne (alt)', '3d.icon', 'café', '...', 'ein sehr langer Name', '日本')],
                         ['OEL_KANNE_ALT', 'IMG_3D_ICON', 'CAFE', '', 'EIN_SEHR_LANGER', ''])
        doc = self.w.doc
        self.drop(self.files((20, 20)), self.at(('category', 'image')))
        self.assertEqual(doc.of_kind('image')[-1].name, 'BILD0')
        self.drop(self.files((20, 20)), self.at(('category', 'image')))
        self.assertEqual(doc.of_kind('image')[-1].name, 'BILD0_2')       # names are unique
        self.adjust = lambda dlg: dlg.name.setText('LOGO') or True
        self.drop(self.files((20, 20)), self.at(('category', 'cicon')))
        icon = doc.of_kind('cicon')[-1]
        self.assertEqual((icon.name, icon.hint), ('', 'LOGO'))
        self.assertIn('LOGO', icon.title)
        self.w.open_key(('dialog', 0), keep=True)
        ed = self.w.tabs.currentWidget()
        for want in ('LOGO', ''):                                        # the first object showing it gets the name
            ed.select(0)
            ed.add_image(33, icon)
            self.assertEqual(ed.state.get(ed.current).name, want)
        self.adjust = lambda dlg: True
        self.w.place_images(ed, [('Mein Bild.png', picture(20, 20)), ('Zwischenablage', picture(20, 20))], (40, 40))
        self.assertEqual([o.name for o in ed.state.objects[-2:]], ['MEIN_BILD', ''])
        self.adjust = lambda dlg: dlg.rest.setChecked(True) or True
        self.drop(self.files((20, 20), (20, 20)), self.at(('category', 'image')))
        self.assertEqual([e.name for e in doc.of_kind('image')[-2:]], ['BILD0_3', 'BILD1'])
        self.assertTrue(self.w.save())
        again = Document(doc.path)
        self.assertEqual([e.name for e in again.of_kind('image')[-2:]], ['BILD0_3', 'BILD1'])
        self.assertEqual([e.name for e in again.of_kind('dialog')[0].state.objects if e.name], ['LOGO', 'MEIN_BILD'])

    def test_objects_follow_the_image(self):
        self.w.open_key(('dialog', 0))
        app.processEvents()
        dialog = self.w.tabs.currentWidget()
        n = next(o.obj for o in dialog.state.objects if o.type == 23)
        before, old = dialog.state, dialog.geometry_of(n)
        ref = before.get(n).ref
        self.w.open_key(('image', ref.index))
        ed = self.w.tabs.currentWidget()
        w, h = ed.state.w, ed.state.h
        ed.resize_to(w + 16, h + 8)
        self.assertEqual(dialog.state, before)                           # only on request
        self.w.undo()
        ed.resize_to(w + 16, h + 8, True)
        self.assertEqual(dialog.geometry_of(n), (*old[:2], old[2] + 16, old[3] + 8))
        self.w.open_key(('dialog', 0))
        self.w.undo()
        self.assertEqual(dialog.state, before)
        dialog.select(n)
        dialog.fit_to_image()
        self.assertEqual(dialog.geometry_of(n)[2:], (w + 16, h + 8))
        self.assertEqual(dialog._fitted(), dialog.state)
        dialog.select(1)                                                 # no image: nothing to adapt to
        self.assertEqual((dialog._extent(1), dialog._fitted()), (None, dialog.state))

    def drag(self, source, during=lambda mime: None) -> list:
        """Start a drag as the mouse would; returns the files offered."""
        files, run = [], imageexport.QDrag.exec

        def fake(d, *actions):
            self.assertEqual(actions, (Qt.DropAction.CopyAction,))
            files.extend(Path(u.toLocalFile()) for u in d.mimeData().urls())
            during(d.mimeData())
            return Qt.DropAction.CopyAction
        imageexport.QDrag.exec = fake
        try:
            source.startDrag(Qt.DropAction.CopyAction)
        finally:
            imageexport.QDrag.exec = run
        return files

    def pull(self, key, during=lambda mime: None) -> list:
        self.w.tree.setCurrentItem(self.w.nodes[key])
        return self.drag(self.w.tree, during)

    def test_drag_out(self):
        self.w.open_key(('icon', 0), keep=True)
        files = self.pull(('cicon', 0))
        self.assertEqual([p.name for p in files], ['test_CICONBLK_0_FARBE.png'])
        el = self.w.doc.of_kind('cicon')[0]
        img = imageimport.read_image(str(files[0]))                      # comes back unchanged
        i = el.state.best_level(8)
        o = Options(el.state.w, el.state.h, 'orig')
        pix = quantize(prepare(img, o)[0], o.w, o.h, common.PAL[:1 << el.state.levels[i].planes], True, o)
        old = el.state.pix(i)
        self.assertEqual(pix.data, bytearray(d if old.visible(n) else 0 for n, d in enumerate(old.data)))
        self.assertEqual(self.w.tree.currentItem(), self.w.nodes['icon', 0])            # the open tab stays selected
        for kind in ('image', 'icon', 'dialog', 'menu', 'alert'):
            files = self.pull(('category', kind))
            self.assertEqual(len(files), self.count(kind), kind)
            self.assertTrue(all(not imageimport.read_image(str(p)).isNull() for p in files))
        for key in (('file',), ('category', 'string'), ('string', 1), ('ted', 0), ('category', 'cursor')):
            self.assertEqual(self.pull(key), [])
        self.assertFalse(self.w.doc.modified)

    def test_mouse_starts_the_drag(self):
        view, got = self.w.tree.viewport(), []
        run, imageexport.QDrag.exec = imageexport.QDrag.exec, lambda d, *a: got.append(d.mimeData().urls()) or Qt.DropAction.IgnoreAction
        try:
            at = self.w.tree.visualItemRect(self.w.nodes['icon', 0]).center()
            QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=at)
            self.assertEqual((got, self.w.tabs.count()), ([], 2))        # a click still opens
            at = self.w.tree.visualItemRect(self.w.nodes['category', 'image']).center()
            QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=at)
            x = 0
            while not got and x < 60:                                    # from then on the mouse belongs to the drag
                x += 5
                QTest.mouseMove(view, at + QPoint(x, 0))
        finally:
            imageexport.QDrag.exec = run
        self.assertEqual([len(u) for u in got], [2])
        self.assertEqual(self.w.tabs.count(), 2)
        self.assertEqual(self.w.tree.currentItem(), self.w.nodes['icon', 0])

    def test_drag_from_the_overview(self):
        self.w.open_key(('category', 'image'))
        tiles = self.w.category_view.tiles
        self.assertEqual(tiles.count(), 2)
        tiles.selectAll()
        self.assertEqual(len(self.drag(tiles)), 2)

    def test_drag_within_the_window(self):
        self.w.open_key(('dialog', 0), keep=True)
        app.processEvents()
        ed, icons = self.w.tabs.currentWidget(), self.count('icon')
        spot = ed.canvas.mapTo(self.w, QPoint(100, 100))
        el = self.w.doc.of_kind('icon')[0]
        self.pull(('icon', 0), lambda mime: self.assertTrue(self.drop(mime, spot)))
        o = ed.state.get(ed.current)
        self.assertIs(o.ref, el)                                         # the image itself, not a copy
        self.assertEqual((self.count('icon'), self.dialogs), (icons, []))
        self.pull(('icon', 0), lambda mime: self.assertFalse(self.drop(mime, self.at(('category', 'icon')))))
        self.pull(('icon', 0), lambda mime: self.assertTrue(self.drop(mime, self.at(('category', 'image')))))
        self.assertEqual((len(self.dialogs), self.w._own), (1, []))
        self.w.open_key(('icon', 0), keep=True)
        app.processEvents()
        c = self.w.tabs.currentWidget().canvas
        spot = c.mapTo(self.w, QPoint(20, 20))
        self.pull(('icon', 0), lambda mime: self.assertFalse(self.drop(mime, spot)))      # onto itself
        self.pull(('cicon', 0), lambda mime: self.assertTrue(self.drop(mime, spot)))
        self.assertEqual(len(self.dialogs), 2)

    def test_export_to_a_folder(self):
        folder = common.write(b'').parent
        ask = editor.QFileDialog.getExistingDirectory
        editor.QFileDialog.getExistingDirectory = lambda *a: str(folder)
        try:
            self.w.export_pictures([('category', 'image')])
            self.w.export_pictures([('category', 'image')])
        finally:
            editor.QFileDialog.getExistingDirectory = ask
        self.assertEqual(len(list(folder.glob('*.png'))), 4)             # nothing is overwritten

    def test_picture_without_file(self):
        mime = QMimeData()
        mime.setImageData(picture(24, 24))                               # as from a web browser
        n = self.count('icon')
        self.assertTrue(self.drop(mime, self.at(('category', 'icon'))))
        self.assertEqual(self.count('icon'), n + 1)

    def test_resource_files_are_still_opened(self):
        mime, path = QMimeData(), common.sample()
        mime.setUrls([QUrl.fromLocalFile(str(path))])
        self.assertTrue(self.drop(mime, self.at(('category', 'icon'))))
        self.assertEqual(self.w.doc.path, path)

    def test_locked_proportions(self):
        dialog = lambda *size, o=Options(32, 13), **kw: ImportDialog(None, picture(*size), o, lambda o: [('x', picture(8, 8))], 't', 'ok', **kw)
        size = lambda dlg: (dlg.w.value(), dlg.h.value())
        dlg = dialog(300, 120)
        self.assertTrue(dlg.lock.isChecked() and dlg.options().keep)
        dlg.show()
        app.processEvents()
        mid = lambda w: w.mapTo(dlg, w.rect().center()).y()
        self.assertAlmostEqual(mid(dlg.lock), (mid(dlg.w) + mid(dlg.h)) / 2, delta=1)
        labels = {x.buddy(): x for x in dlg.findChildren(QLabel) if x.buddy() in (dlg.w, dlg.h)}
        self.assertTrue(all(abs(mid(labels[s]) - mid(s)) <= 1 for s in (dlg.w, dlg.h)))
        dlg.hide()
        seen = [size(dlg)]
        for side in (dlg.w, dlg.w, dlg.h, dlg.h):                        # the arrows of both do the same
            side.stepUp()
            seen.append(size(dlg))
        dlg.h.stepDown()
        self.assertEqual((seen, size(dlg)), ([(32, 13), (48, 19), (64, 26), (80, 32), (96, 38)], (80, 32)))
        dlg.h.setValue(20)                                               # typed: it stays, the nearest width suits
        self.assertEqual(size(dlg), (48, 20))
        dlg.lock.click()
        dlg.h.stepUp()
        dlg.w.setValue(96)
        self.assertEqual((size(dlg), dlg.options().keep), ((96, 21), False))
        dlg.lock.click()
        self.assertEqual(size(dlg), (96, 38))
        dlg.w.setValue(1024)
        dlg.w.stepUp()
        self.assertEqual(size(dlg), (1024, 410))
        wide = dialog(4000, 50)
        wide.h.stepUp()
        self.assertGreater(wide.w.value(), 32)
        # a small picture in its original size has space around it, until it is scaled
        dlg = dialog(20, 40, o=Options(32, 40, 'orig'))
        dlg.lock.click()
        dlg.lock.click()
        self.assertEqual((size(dlg), dlg.fit.currentData()), ((32, 40), 'orig'))
        dlg.w.stepUp()
        self.assertEqual((size(dlg), dlg.fit.currentData()), ((48, 96), 'fit'))
        dlg.fit.setCurrentIndex(0)
        dlg.fit.activated.emit(0)
        self.assertFalse(dlg.lock.isChecked())
        dlg = dialog(300, 120, whole=(40, 32), hows=[('float', 'x'), ('replace', 'y')])       # in the pixel editor every width will do
        dlg.w.setValue(25)
        self.assertEqual((size(dlg), dlg.lock.isEnabled()), ((25, 10), True))
        dlg.how.setCurrentIndex(1)
        dlg.show_result()
        self.assertFalse(dlg.lock.isEnabled())

    def test_dialog_values(self):
        seen = []
        dlg = ImportDialog(None, picture(50, 50), Options(33, 20), lambda o: seen.append(o) or [('x', picture(8, 8))], 't', 'ok')
        self.assertEqual(dlg.options().w, 48)
        dlg.w.setValue(50)
        self.assertEqual(dlg.options().w % 16, 0)
        dlg.brightness.setValue(20)
        dlg.cutout.setChecked(True)
        QTest.qWait(150)
        self.assertEqual((len(seen), seen[-1].brightness, dlg.tolerance.isEnabled()), (2, 20, True))


if __name__ == '__main__':
    unittest.main()
