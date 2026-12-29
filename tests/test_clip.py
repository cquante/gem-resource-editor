# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""Copying elements with all their properties, within a file and from one window to another."""

import base64
import json
import os
import random
import subprocess
import sys
import unittest
from dataclasses import replace

import common
from PyQt6.QtCore import QMimeData, Qt
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

app = QApplication.instance() or QApplication(['test'])

import clip  # noqa: E402
import create  # noqa: E402
import editor  # noqa: E402
import objecteditor  # noqa: E402
import rscbuild  # noqa: E402
import writer  # noqa: E402
from document import Document, Level  # noqa: E402
from imageimport import ImportDialog  # noqa: E402


def rich_icon():
    """A color icon that uses everything the format has."""
    rnd = random.Random(1)
    n = 48 * 20
    noise = lambda colors: bytes(rnd.randrange(colors) for _ in range(n))
    levels = (Level(1, noise(2), noise(2), mono=True), Level(4, noise(16), noise(2), noise(16), noise(2)),
              Level(8, noise(256), noise(2)))
    s = replace(create.image_state('cicon', 48, 20), levels=levels)
    return s.with_props(fg=2, bg=3, char=65, text=b'Gr\x94\x9ee', xchar=3, ychar=4, xicon=5, yicon=6, xtext=7, ytext=21, wtext=80, htext=9)


def empty() -> Document:
    return Document('new.rsc', create.empty_file())


def reread(doc: Document) -> Document:
    data = doc.build()
    doc.verify(data)
    return Document('again.rsc', data)


def send(doc: Document, elements, pixels=None):
    """Through the bytes on the clipboard into another document."""
    return clip.paste(doc, clip.decode(clip.encode(elements, pixels)))


class Transfer(unittest.TestCase):
    def test_everything_arrives(self):
        source = empty()
        icon = source.add('cicon', rich_icon())
        for form in common.FORMATS:
            target = common.document(**form)
            new, = send(target, [icon])
            self.assertEqual(new.state, icon.state)
            self.assertTrue(new.new)
            self.assertEqual(reread(target).of_kind('cicon')[-1].state, icon.state, form)

    def test_all_kinds(self):
        for form in common.FORMATS:
            source = common.document(**form)
            for kind in ('icon', 'cicon', 'image', 'alert', 'string', 'dialog', 'menu'):
                target = empty()
                els = source.of_kind(kind)
                new = send(target, els)
                self.assertEqual([e.kind for e in new], [kind] * len(els))
                for a, b in zip(els, new):
                    same = (common.plain(a.state) == common.plain(b.state)) if kind in ('dialog', 'menu') else a.state == b.state
                    self.assertTrue(same or kind in ('dialog', 'menu') and self.alike(a.state, b.state), (kind, form))
                self.assertEqual(len(reread(target).of_kind(kind)), len(els))

    def alike(self, a, b) -> bool:
        flags = lambda s: [replace(o, flags=o.flags & ~0x40) for o in common.plain(s)]
        return flags(a) == flags(b)

    def test_unsaved_state_is_copied(self):
        source = common.document()
        el = source.of_kind('icon')[0]
        source.edit(el, el.state.with_props(text=b'NEU', fg=4))
        self.assertEqual(send(empty(), [el])[0].state.props['text'], b'NEU')

    def test_cursor_and_bitmap_of_its_size(self):
        cursors = Document(common.write(rscbuild.cursors().build()))
        target = empty()
        new = send(target, cursors.of_kind('cursor'))
        self.assertEqual([e.state for e in new], [e.state for e in cursors.of_kind('cursor')])
        bitmap = empty()
        el = bitmap.add('image', create.image_state('image', 16, 37))
        self.assertEqual([e.kind for e in send(empty(), [el])], ['image'])

    def test_dialog_brings_its_parts(self):
        source, target = common.document(), empty()
        dialog = source.of_kind('dialog')[0]
        new, = send(target, [dialog])
        self.assertEqual([len(target.of_kind(k)) for k in ('icon', 'cicon', 'image')], [1, 1, 1])
        self.assertEqual(len(target.texts), 2)
        for a, b in zip(dialog.state.objects, new.state.objects):
            if a.ref is not None:
                self.assertIsNot(a.ref, b.ref)
        send(target, [dialog])                                         # the images are there already
        self.assertEqual([len(target.of_kind(k)) for k in ('icon', 'cicon', 'image', 'ted')], [1, 1, 1, 4])
        self.assertEqual(len(reread(target).trees), 2)

    def test_names(self):
        source, target = common.document(), empty()
        dialog, text = source.of_kind('dialog')[0], source.of_kind('string')[0]
        source.rename(dialog, 'MAIN')
        source.rename(text, 'HELLO')
        source.edit(dialog, dialog.state.with_obj(7, name='OK'))
        new, words = send(target, [dialog, text])
        self.assertEqual((new.name, words.name, new.state.get(7).name), ('MAIN', 'HELLO', 'OK'))
        self.assertEqual({n for n, _ in target.numbered_names()[1].values()}, {'MAIN', 'HELLO', 'OK'})
        again, words = send(target, [dialog, text])
        self.assertEqual((again.name, words.name, again.state.get(7).name), ('', '', ''))

    def test_more_than_64_kb(self):
        source, target = empty(), empty()
        els = [source.add('cicon', create.image_state('cicon', 64, 64, (4, 8))) for _ in range(10)]
        els += [source.add('image', create.image_state('image', 640, 400)) for _ in range(4)]
        self.assertEqual(len(send(target, els)), 14)
        with self.assertRaises(writer.WriteError):                      # but the usual format has its limits
            target.build()

    def test_garbage(self):
        source = common.document()
        good = json.loads(clip.encode(source.of_kind('icon'), clip.Pixels(source.of_kind('icon')[0].state.pix(0), [0, 1])))
        self.assertIsNotNone(clip.decode(json.dumps(good).encode()))
        bad = [b'', b'\xff\xfe', b'[]', b'{}', b'null', b'[' * 100000, b'{"version": 1}']
        el, px = good['elements'][0], good['pixels']
        for change in ({'version': 2}, {'elements': [{**el, 'rsc': 'AAAA'}]}, {'elements': [{**el, 'rsc': 5}]}, {'elements': [{**el, 'rsc': '%%%'}]}, {'elements': 7}, {'elements': [{**el, 'at': ['icon', 9]}]},
                       {'elements': [{**el, 'kind': 'cicon'}]}, {'elements': [{**el, 'at': 1}]}, {'elements': [{**el, 'kind': []}]},
                       {'pixels': {**px, 'w': 0}}, {'pixels': {**px, 'w': 9}}, {'pixels': {**px, 'colors': [1]}},
                       {'pixels': {**px, 'mask': 'AA=='}}, {'pixels': {**px, 'data': None}}):
            bad.append(json.dumps({**good, **change}).encode())
        for b in bad:
            self.assertIsNone(clip.decode(b), b[:200])
        self.assertEqual(clip.decode(json.dumps({**good, 'elements': [{**el, 'name': 'a b;'}]}).encode()).entries[0].name, '')
        raw, rnd = base64.b64decode(el['rsc']), random.Random(3)
        for _ in range(300):                                           # damaged resources must not get further than decode()
            data = bytearray(raw)
            for _ in range(rnd.randint(1, 4)):
                data[rnd.randrange(len(data))] = rnd.randrange(256)
            found = clip.decode(json.dumps({**good, 'elements': [{**el, 'rsc': base64.b64encode(data).decode()}]}).encode())
            if found is not None:
                clip.paste(empty(), found)

    def test_refused(self):
        doc = common.document()
        self.assertTrue(clip.why_not(doc.of_kind('ted')[0]))
        text = doc.of_kind('string')[0]
        doc.delete(text)
        self.assertTrue(clip.why_not(text))


class TwoWindows(unittest.TestCase):
    def setUp(self):
        self.a, self.b = self.window(), self.window()

    def window(self):
        w = editor.MainWindow()
        w.resize(1200, 800)
        w.show()
        w.set_screen('vga16')
        w.load(common.sample())
        w.tree.expandAll()
        app.processEvents()
        return w

    def tearDown(self):
        QApplication.clipboard().clear()
        for w in (self.a, self.b):
            w.doc = None
            w.close()


class Windows(TwoWindows):
    def test_keys_in_the_tree(self):
        self.a.activateWindow()
        self.a.open_key(('cicon', 0))
        self.a.tree.setFocus()
        app.processEvents()
        QTest.keyClick(self.a.tree, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        self.assertTrue(QApplication.clipboard().mimeData().hasFormat(clip.MIME))
        self.assertEqual(QApplication.clipboard().image().size().width(), 32)          # for other programs
        self.b.activateWindow()
        self.b.tree.setFocus()
        app.processEvents()
        QTest.keyClick(self.b.tree, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        old, new = self.a.element(('cicon', 0)), self.b.element(('cicon', 1))
        self.assertEqual(old.state, new.state)
        self.assertIs(self.b.current_element(), new)

    def test_selection_in_the_overview(self):
        self.a.activateWindow()
        self.a.open_key(('category', 'image'))
        view = self.a.category_view
        view.tiles.selectAll()
        self.assertEqual(len(view.selected()), 2)
        view.tiles.setFocus()
        app.processEvents()
        QTest.keyClick(view.tiles, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        self.b.paste_clipboard()
        self.assertEqual(len(self.b.doc.of_kind('image')), 4)
        self.assertEqual(self.b.where, ('category', 'image'))
        self.a.open_key(('category', 'string'))
        view.table.selectRow(0)
        view.table.setFocus()
        app.processEvents()
        QTest.keyClick(view.table, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(QApplication.clipboard().text(), 'freier String')
        self.b.paste_clipboard()
        self.assertEqual(len(self.b.doc.of_kind('string')), 2)

    def test_whole_dialog(self):
        self.a.copy_to_clipboard([('dialog', 0)])
        self.b._show(empty())
        self.b.paste_clipboard()
        self.assertEqual([len(self.b.doc.of_kind(k)) for k in ('dialog', 'icon', 'cicon', 'image', 'ted')], [1, 1, 1, 1, 2])
        self.b.grab()

    def test_replace(self):
        source, target = self.a.element(('icon', 0)), self.b.element(('icon', 0))
        self.a.doc.edit(source, source.state.resized(48, 20).with_props(text=b'NEU', fg=2))
        self.a.copy_to_clipboard([('icon', 0)])
        users, before = target.users, target.state
        self.b.replace_by_clipboard(target)
        self.assertEqual((target.state, target.users), (source.state, users))
        self.b.doc.undo(target)
        self.assertEqual(target.state, before)
        other = self.b.element(('cicon', 0))
        self.b.replace_by_clipboard(other)
        self.assertFalse(other.modified)

    def test_pixel_editor_keeps_values(self):
        self.a.open_key(('cicon', 0), keep=True)
        ed = self.a.current_editor()
        ed.level = 1
        ed.reload()
        ed.canvas.select((0, 0, 8, 8))
        ed.copy()
        piece = ed.canvas.selected_pix()
        found = clip.from_mime(QApplication.clipboard().mimeData())
        self.assertEqual(found.entries, [])
        self.b.open_key(('cicon', 0), keep=True)
        to = self.b.current_editor()
        to.level = 1
        to.reload()
        to.canvas.replace(to.canvas.pix.blank(32, 32, True))
        to.set_palette(editor.PALETTES['default'][1] if 'default' in editor.PALETTES else to.pal, 1)
        to.paste()
        got = to.canvas.pix.crop((0, 0, 8, 8))
        self.assertTrue(got.same(piece))
        to.canvas.select(None)
        self.b.open_key(('icon', 0), keep=True)                         # fewer colors: the nearest ones
        self.b.current_editor().paste()

    def test_pixel_editor_without_selection(self):
        self.a.open_key(('icon', 0), keep=True)
        self.a.current_editor().copy()
        self.b.paste_clipboard()
        self.assertEqual(self.b.element(('icon', 1)).state, self.a.element(('icon', 0)).state)
        self.b.open_key(('cicon', 0), keep=True)
        self.a.copy_to_clipboard([('cicon', 0)])                        # from the tree: the level with as many colors
        ed = self.b.current_editor()
        blank = ed.canvas.pix.blank(32, 32, True)
        for level in range(2):
            ed.level = level
            ed.reload()
            ed.canvas.select(None)
            ed.canvas.replace(blank.copy())
            ed.paste()
            self.assertTrue(ed.state.pix(level).same(self.a.element(('cicon', 0)).state.pix(level)), level)

    def test_foreign_picture(self):
        img = QImage(20, 20, QImage.Format.Format_ARGB32)
        img.fill(QColor('red'))
        QApplication.clipboard().setImage(img)
        dialogs, saved = [], ImportDialog.exec
        ImportDialog.exec = lambda dlg: dialogs.append(dlg) or True
        try:
            self.b.paste_clipboard(('category', 'string'))
            self.assertEqual(dialogs, [])
            self.b.paste_clipboard(('icon', 0))
        finally:
            ImportDialog.exec = saved
        self.assertEqual((len(dialogs), len(self.b.doc.of_kind('icon'))), (1, 2))

    def test_nothing_useful(self):
        n = len(self.b.doc.elements)
        for data in (b'', b'{}', b'x'):
            m = QMimeData()
            m.setData(clip.MIME, data)
            QApplication.clipboard().setMimeData(m)
            self.b.paste_clipboard()
            self.b.replace_by_clipboard(self.b.element(('icon', 0)))
        self.b.copy_to_clipboard([('file',)])
        self.b.copy_to_clipboard([('ted', 0)])
        self.assertEqual(len(self.b.doc.elements), n)
        self.assertFalse(self.b.doc.modified)

    def test_cursor_needs_file_without_bitmaps(self):
        cursors = Document(common.write(rscbuild.cursors().build()))
        QApplication.clipboard().setMimeData(clip.mime(cursors.of_kind('cursor')[:1]))
        self.b.paste_clipboard()
        self.assertEqual(self.b.doc.of_kind('cursor'), [])


class Objects(TwoWindows):
    """Objects of dialogs and entries of menus."""

    def dialog(self, w, kind='dialog'):
        w.open_key((kind, 0 if kind == 'dialog' else 1), keep=True)
        app.processEvents()
        return w.tabs.currentWidget()

    def press(self, ed, key):
        ed.window().activateWindow()
        ed.outline.setFocus()
        app.processEvents()
        QTest.keyClick(ed.outline, key, Qt.KeyboardModifier.ControlModifier)

    def look(self, o):
        return replace(o, obj=0, children=len(o.children), ref=o.ref and o.ref.state, flags=o.flags & ~0x20)

    def test_every_type_to_an_empty_dialog(self):
        a = self.dialog(self.a)
        a.doc.edit(a.element, a.state.with_obj(1, name='TITLE').with_obj(2, name='FIELD'))
        a.select_several(list(range(1, 9)))
        self.press(a, Qt.Key.Key_C)
        self.b._show(empty())
        self.b.create('dialog')
        b = self.b.tabs.currentWidget()
        b.doc.edit(b.element, b.state.with_obj(0, w=60, h=30))
        b.select(0)
        before = b.state
        self.press(b, Qt.Key.Key_V)
        new = b.state.objects[2:]
        self.assertEqual([self.look(o) for o in new], [self.look(a.state.get(n)) for n in range(1, 9)])
        self.assertEqual(len(b.selection()), 8)
        self.assertEqual([len(b.doc.of_kind(k)) for k in ('icon', 'cicon', 'image', 'ted')], [1, 1, 1, 2])
        self.assertEqual({'TITLE', 'FIELD'}, {o.name for o in new if o.name})
        again = reread(b.doc)
        self.assertEqual([self.look(replace(o, name='')) for o in again.trees[0].state.objects[2:]], [self.look(replace(o, name='')) for o in new])
        self.b.undo()                                                   # one step
        self.assertEqual(b.state, before)
        self.assertEqual(len(b.doc.of_kind('ted')), 0)

    def test_box_with_contents_and_repetition(self):
        a = self.dialog(self.a)
        a.select(0)
        a.add(objecteditor.new_object(20, a.doc))
        box = a.current
        a.add(objecteditor.new_object(28, a.doc))
        a.select(box)
        a.copy()
        for n in range(1, 4):                                           # beside the box, not into it or its copy
            a.paste()
            self.assertEqual(len(a.state.get(0).children), 9 + n)
            self.assertEqual(len(a.state.get(a.current).children), 1)
        places = [a.geometry_of(c)[:2] for c in a.state.get(0).children[8:]]
        self.assertEqual(len(set(places)), 4)
        b = self.dialog(self.b)
        b.select(0)
        b.add(objecteditor.new_object(20, b.doc))
        target = b.current
        b.paste()                                                       # elsewhere the selected box is the target
        self.assertEqual(b.state.parent(b.current), target)
        self.assertTrue(b.geometry_of(b.current)[0] >= 0)
        reread(b.doc)

    def test_cut_into_another_box(self):
        a = self.dialog(self.a)
        a.doc.edit(a.element, a.state.with_obj(1, name='TITLE'))
        a.select(0)
        a.add(objecteditor.new_object(20, a.doc))
        n = len(a.state.objects)
        a.select(1)
        self.press(a, Qt.Key.Key_X)
        self.assertEqual(len(a.state.objects), n - 1)
        a.select(n - 2)
        self.press(a, Qt.Key.Key_V)
        o = a.state.get(a.current)
        self.assertEqual((o.name, o.text, a.state.parent(o.obj)), ('TITLE', b'Hallo Welt', n - 2))
        a.copy()
        a.paste()
        self.assertEqual(a.state.get(a.current).name, '')               # taken

    def test_from_several_boxes(self):
        a = self.dialog(self.a)
        a.select(0)
        a.add(objecteditor.new_object(20, a.doc))
        box = a.current
        a.add(objecteditor.new_object(28, a.doc))
        inner = a.current
        a.select_several([1, inner])
        gap = [p - q for p, q in zip(a._origin(inner), a._origin(1))]
        a.copy()
        b = self.dialog(self.b)
        b.select(0)
        b.paste()
        x, y = b.selection()
        self.assertEqual([p - q for p, q in zip(b._origin(y), b._origin(x))], gap)
        self.assertNotEqual(box, inner)

    def test_menus(self):
        a = self.dialog(self.a, 'menu')
        texts = lambda ed: [o.text for o in ed.state.objects if o.type == 28]
        entry = next(o.obj for o in a.state.objects if o.text == b'  Info...')
        line = next(o.obj for o in a.state.objects if o.text and o.text.startswith(b'---'))
        a.select_several([entry, line])
        a.copy()
        b = self.dialog(self.b, 'menu')
        b.select(next(o.obj for o in b.state.objects if o.text == b'  Open'))
        self.press(b, Qt.Key.Key_V)
        at = texts(b).index(b'  Open')
        self.assertEqual([t.strip(b'-') for t in texts(b)[at:at + 4]], [b'  Open', b'  Info...', b'', b'  Quit'])
        self.assertEqual(b.state.objects[-2].state & 8, 8)
        self.assertEqual(len(b.menu().boxes), 2)
        reread(b.doc)
        d = self.dialog(self.a)                                         # into a dialog and back
        d.select(0)
        d.paste()
        self.assertEqual(len(d.selection()), 2)
        d.select(8)                                                     # a button is no menu entry
        d.copy()
        state = b.state
        b.paste()
        self.assertEqual(b.state, state)

    def test_whole_menus(self):
        a = self.dialog(self.a, 'menu')
        title = lambda ed, text: next(o.obj for o in ed.state.objects if o.type == 32 and o.text == text)
        names = lambda ed: [ed.state.get(n).text for n in ed.menu().titles]
        inside = lambda ed, i: [ed.state.get(c).text for c in ed.state.get(ed.menu().boxes[i]).children]
        a.doc.edit(a.element, a.state.with_obj(title(a, b' File '), name='TFILE'))
        a.select(title(a, b' Desk '))                                   # belongs to the AES
        self.assertFalse(a.clip_actions[1].isEnabled())
        a.select(title(a, b' File '))
        self.press(a, Qt.Key.Key_C)
        b = self.dialog(self.b, 'menu')
        b.add_title()                                                   # something to the right that has to move
        b.select(title(b, b' Desk '))
        before = b.state
        x = b.state.get(b.menu().titles[1]).x, b.state.get(b.menu().boxes[1]).x
        self.press(b, Qt.Key.Key_V)
        self.assertEqual(names(b), [b' Desk ', b' File ', b' File ', b' Men\x81 '])
        self.assertEqual(inside(b, 1), [b'  Open', b'  Quit'])
        self.assertEqual(b.state.get(b.current).name, 'TFILE')
        self.assertEqual((b.state.get(b.menu().titles[2]).x, b.state.get(b.menu().boxes[2]).x), (x[0] + 6, x[1] + 6))
        self.assertEqual(b.state.get(b.menu().active.obj).w, before.get(b.menu().active.obj).w + 6)
        self.assertEqual([o.obj for o in b.state.objects], b.state.subtree(0))
        reread(b.doc)
        self.b.undo()
        self.assertEqual(b.state, before)
        b.select_several([title(b, b' File '), title(b, ' Menü '.encode('cp437'))])
        b.copy()                                                        # two at once
        a.select(a.menu().boxes[1])
        a.paste()
        self.assertEqual(names(a), [b' Desk ', b' File ', b' File ', b' Men\x81 '])
        a.select(a.menu().titles[1])
        self.press(a, Qt.Key.Key_X)
        self.assertEqual(len(a.menu().titles), len(a.menu().boxes))
        self.assertEqual(names(a), [b' Desk ', b' File ', b' Men\x81 '])
        d = self.dialog(self.a)                                         # in a dialog only the box, for a pop-up
        d.select(0)
        d.paste()
        self.assertEqual((d.state.get(d.current).type, len(d.selection()), len(d.state.get(d.current).children)), (20, 1, 2))
        reread(a.doc)

    def test_wide_menu_stays_on_the_screen(self):
        a = self.dialog(self.a, 'menu')
        a.doc.edit(a.element, a.state.with_obj(a.menu().boxes[1], w=78))
        a.select(a.menu().titles[1])
        a.copy()
        a.paste()
        self.assertEqual(a.state.get(a.menu().boxes[2]).x & 0xFF, 2)

    def test_images_and_pictures(self):
        icon = self.a.element(('icon', 0))
        self.a.doc.edit(icon, icon.state.with_props(text=b'NEU'))
        self.a.copy_to_clipboard([('icon', 0)])
        b = self.dialog(self.b)
        b.select(0)
        for _ in range(2):
            self.press(b, Qt.Key.Key_V)
            o = b.state.get(b.current)
            self.assertEqual((o.type, o.ref.state), (31, icon.state))
        self.assertEqual(len(b.doc.of_kind('icon')), 2)                 # both show the same image
        n = len(b.state.objects)
        self.a.copy_to_clipboard([('dialog', 0)])
        b.paste()
        self.assertEqual(len(b.state.objects), n)
        img = QImage(20, 20, QImage.Format.Format_ARGB32)
        img.fill(QColor('red'))
        QApplication.clipboard().setImage(img)
        saved, ImportDialog.exec = ImportDialog.exec, lambda dlg: True
        try:
            b.paste()
        finally:
            ImportDialog.exec = saved
        self.assertEqual(b.state.get(b.current).type, 33)

    def test_wrong_place(self):
        a = self.dialog(self.a)
        a.select(1)
        a.copy()
        n = len(self.b.doc.elements)
        self.b.paste_clipboard(('category', 'dialog'))
        self.assertEqual((len(self.b.doc.elements), self.b.doc.modified), (n, False))
        good = json.loads(bytes(QApplication.clipboard().mimeData().data(clip.MIME)))
        for bad in (5, {}, {**good['objects'], 'at': ['string', 0]}, {**good['objects'], 'rsc': 'AAAA'}):
            self.assertIsNone(clip.decode(json.dumps({**good, 'objects': bad}).encode()))


class Processes(unittest.TestCase):
    def test_bytes_of_another_process(self):
        code = ('import common, clip, sys; from PyQt6.QtWidgets import QApplication; a = QApplication([]); d = common.document();'
                'sys.stdout.buffer.write(clip.encode(d.of_kind("cicon")))')
        out = subprocess.run([sys.executable, '-c', code], capture_output=True, check=True,
                             env={**os.environ, 'PYTHONPATH': str(common.ROOT / 'tests')}).stdout
        target = empty()
        new, = clip.paste(target, clip.decode(out))
        self.assertEqual(new.state, common.document().of_kind('cicon')[0].state)


if __name__ == '__main__':
    unittest.main()
