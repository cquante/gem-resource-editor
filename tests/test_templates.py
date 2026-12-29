# SPDX-License-Identifier: GPL-2.0-or-later
"""Templates for dialogs, blocks added to a dialog, and keys of menus in line."""
import unittest
from dataclasses import replace

import common
import create
import editor
import objdraw
import objtree
import templates
import theme
from document import Document
from objecteditor import check_tree, new_object
from PyQt6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])
MODES = [objdraw.SCREEN_MODES[k] for k in objdraw.SCREEN_MODES]


class Templates(unittest.TestCase):
    def test_dialogs(self):
        for kw in common.FORMATS:
            doc = common.document(**kw)
            made = {key: create.create(doc, 'dialog', key) for key, _ in templates.DIALOGS}
            for key, el in made.items():
                with self.subTest(key, **kw):
                    for mode in MODES:
                        self.assertEqual(check_tree(el.state, el.tree, 'dialog', mode), [])
                    self.assertEqual(objtree.in_order(el.state), el.state)
            doc.save()
            again = Document(doc.path)
            self.assertEqual([common.plain(t.state) for t in again.trees], [common.plain(t.state) for t in doc.trees])
            self.assertEqual(again.res.warnings, common.document(**kw).res.warnings)

    def test_characters_in_boxes(self):
        """The AES leaves out a character that does not fit into its box."""
        w = editor.MainWindow()
        w.load(common.sample())

        def shown(el) -> bytes:
            image = theme.to_qimage(w.draw_tree(el))
            return image.constBits().asstring(image.sizeInBytes())

        el = create.create(w.doc, 'dialog', 'list')
        new = replace(new_object(objdraw.G_BOXCHAR, w.doc), x=2, y=1)
        w.doc.edit(el, objtree.insert(el.state, 0, [new]))
        boxes = [o.obj for o in el.state.objects if o.type == objdraw.G_BOXCHAR]
        self.assertEqual(len(boxes), 3)
        for n in boxes:
            before = shown(el)
            w.doc.edit(el, el.state.with_obj(n, spec=el.state.get(n).spec & 0xFFFFFF | ord(' ') << 24))
            self.assertNotEqual(shown(el), before, n)

    def test_blocks(self):
        w = editor.MainWindow()
        w.load(common.sample())
        for key, _ in templates.BLOCKS:
            w.create('dialog')
            ed = w.tabs.currentWidget()
            ed.select(0)
            for times in (1, 2, 3):                              # the dialog has to grow for the last ones
                with self.subTest(key, times=times):
                    ed.add_block(key)
                    self.assertEqual(ed.notes.text(), '')
                    self.assertEqual(sum(bool(o.flags & objdraw.DEFAULT) for o in ed.state.objects), 1)
                    self.assertEqual(ed.state.get(1).text, b'OK')
                    self.assertEqual(len(ed.selection()), len(templates.block(w.doc, key)[0]))
            for _ in range(3):
                w.undo()
            self.assertEqual(len(ed.state.objects), 2)
        self.assertEqual([len(w.doc.of_kind('ted')), w.doc.modified], [len(common.document().of_kind('ted')), True])

    def test_block_in_a_box(self):
        w = editor.MainWindow()
        w.load(common.sample())
        w.create('dialog')
        ed = w.tabs.currentWidget()
        box = objtree.ObjState(0, objdraw.G_BOX, 0, 0, 0, 2, 1, 30, 4, spec=0x00011100)
        ed.add(box)
        ed.add_block('buttons')
        self.assertEqual(len(ed.state.get(2).children), 2)       # there is room
        ed.select(2)
        ed.add_block('list')
        self.assertEqual((len(ed.state.get(2).children), len(ed.state.get(0).children)), (2, 6))
        self.assertEqual(ed.notes.text(), '')

    def test_menus_of_the_window(self):
        w = editor.MainWindow()
        w.load(common.sample())
        w.open_key(('category', 'dialog'))
        button, before = w.category_view.new_button, len(w.doc.of_kind('dialog'))
        self.assertEqual(len([a for a in button.menu().actions() if a.text()]), len(templates.DIALOGS))
        next(a for a in button.menu().actions() if a.text() == 'Eingabefelder').trigger()
        self.assertEqual(len(w.doc.of_kind('dialog')), before + 1)
        self.assertEqual(sum(bool(o.flags & objdraw.EDITABLE) for o in w.tabs.currentWidget().state.objects), 3)
        w.open_key(('category', 'string'))
        self.assertIsNone(button.menu())
        button.click()
        self.assertEqual(w.current_element().kind, 'string')


class Keys(unittest.TestCase):
    def test_align(self):
        doc = common.document()
        menu = doc.of_kind('menu')[0]
        state = menu.state.with_obj(11, text=b'  Open ^O').with_obj(12, text=b'  Save as a file   \x07S ')
        new, count = objtree.align_keys(state)
        self.assertEqual((new.get(11).text, new.get(12).text, count), (b'  Open            ^O', b'  Save as a file  \x07S', 2))
        self.assertEqual({new.get(n).w for n in (10, 11, 12)}, {21})
        self.assertEqual(objtree.align_keys(new), (new, 0))
        wide = state.with_obj(10, w=30)                          # a box that is wide enough keeps its width
        new = objtree.align_keys(wide)[0]
        self.assertEqual((new.get(10).w, len(new.get(11).text), len(new.get(12).text)), (30, 29, 29))
        tidy = wide.with_obj(11, text=b'  Open' + b' ' * 20 + b'^O ').with_obj(12, text=b'  Quit' + b' ' * 20 + b'^Q ')
        self.assertEqual(objtree.align_keys(tidy), (tidy, 0))
        both = state.with_obj(11, text=b'  Open ^O\n  Auf ^A').with_obj(12, text=b'  Quit')
        self.assertEqual(objtree.align_keys(both), (both, 0))

    def test_button(self):
        w = editor.MainWindow()
        w.load(common.sample())
        w.open_key(('menu', 1))
        ed = w.tabs.currentWidget()
        w.doc.edit(ed.element, ed.state.with_obj(11, text=b'  Open ^O'))
        ed.a_keys.trigger()
        width = ed.state.get(10).w
        self.assertEqual(len(ed.state.get(11).text), width - 1)
        self.assertIn('1 Tasten', w.statusBar().currentMessage())
        undo = len(ed.element.undo)
        ed.a_keys.trigger()
        self.assertEqual(len(ed.element.undo), undo)
        self.assertIn('schon', w.statusBar().currentMessage())


if __name__ == '__main__':
    unittest.main()
