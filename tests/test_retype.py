# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""Other types for objects, aligning in the box around, and keys used twice."""
import unittest
from dataclasses import replace

import common
import editor
import objecteditor
import retype
from document import Document
from objtree import insert
from PyQt6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])


class Retype(unittest.TestCase):
    def setUp(self):
        self.w = editor.MainWindow()
        self.w.set_screen('vga16')
        self.w.load(common.sample())
        self.el = self.w.doc.of_kind('dialog')[0]
        self.w.open_key((self.el.kind, self.el.index))
        self.ed = self.w.tabs.currentWidget()
        self.said = []
        self.ed.status.connect(self.said.append)

    def tearDown(self):
        self.w.doc = None
        self.w.close()

    def of_type(self, typ):
        return next(o.obj for o in self.ed.state.objects if o.type == typ)

    def turn(self, n, typ):
        self.ed.select(n)
        i = self.ed.type_box.findData(typ)
        self.assertGreaterEqual(i, 0, typ)
        self.ed.type_box.setCurrentIndex(i)
        self.ed.type_box.activated.emit(i)
        return self.ed.state.get(n)

    def saved(self):
        """The dialog after saving and reading again."""
        self.assertTrue(self.w.save())
        return Document(self.w.doc.path).of_kind('dialog')[0].state

    def test_texts(self):
        n, m = self.of_type(28), self.of_type(26)
        text, label, old = self.ed.state.get(n).text, self.ed.state.get(m).text, self.ed.state
        o = self.turn(n, 21)
        self.assertEqual((o.type, o.text, o.ref.state.text, o.ref.state.just, o.ref.state.thickness), (21, None, text, 0, 0))
        o = self.turn(m, 22)
        self.assertEqual((o.ref.state.text, o.ref.state.just, o.ref.state.thickness), (label, 2, -3))                # EXIT and DEFAULT
        read = self.saved()
        self.assertEqual([read.get(k).ref.state.text for k in (n, m)], [text, label])
        self.assertEqual([read.get(k).name for k in (n, m)], [old.get(k).name for k in (n, m)])
        self.assertEqual(self.turn(n, 28).text, text)
        self.assertEqual(self.said, [])
        self.assertEqual(self.saved().get(n).text, text)

    def test_loses_colors(self):
        n = self.of_type(22)
        self.turn(n, 26)
        self.assertEqual(len(self.said), 1)
        self.w.undo()
        self.assertEqual(self.ed.state.get(n).type, 22)

    def test_images(self):
        n = self.of_type(23)
        bits = self.ed.state.get(n).ref.state.levels[0].data
        for typ, kind in ((31, 'icon'), (33, 'cicon'), (31, 'icon'), (23, 'image')):
            o = self.turn(n, typ)
            self.assertEqual((o.type, o.ref.kind), (typ, kind))
            self.assertEqual(self.ed.geometry_of(n)[2:], o.ref.state.extent())
            self.assertEqual(self.saved().get(n).ref.state, self.ed.state.get(n).ref.state)
        self.assertEqual(self.ed.state.get(n).ref.state.levels[0].data, bits)

    def test_no_leftovers(self):
        """An icon that nothing shows any more goes, one that others use stays; one step in the whole file."""
        n, before = self.of_type(31), len(self.w.doc.of_kind('icon'))
        icon = self.ed.state.get(n).ref
        self.turn(n, 23)
        self.assertTrue(icon.gone)
        self.w.close_tab(1)
        self.w.undo()
        self.assertFalse(icon.gone or self.w.doc.modified)
        self.assertEqual(len(self.w.doc.of_kind('icon')), before)

    def test_choices(self):
        state = self.ed.state
        for typ, want in ((28, 21), (26, 22), (31, 33)):
            o = state.get(self.of_type(typ))
            self.assertIn(want, retype.choices(o))
            self.assertNotIn(want, retype.choices(replace(o, flags=o.flags | 0x100)))                                  # INDIRECT
        self.assertNotIn(28, retype.choices(state.get(self.of_type(29))))                                              # would lose the template


class InBox(unittest.TestCase):
    setUp, tearDown, of_type = Retype.setUp, Retype.tearDown, Retype.of_type

    def test_middle(self):
        ed = self.ed
        n = self.of_type(28)
        ed.step_box.setCurrentIndex(ed.step_box.findData('char'))
        ed.select(0)
        self.assertFalse(ed.align_actions['in_x'].isEnabled())
        ed.select(n)
        self.assertTrue(ed.align_button.isEnabled() and ed.align_actions['in_x'].isEnabled())
        self.assertFalse(ed.align_actions['left'].isEnabled())
        ed.align_actions['in_x'].trigger()
        ed.align_actions['in_y'].trigger()
        box, rect = ed.geometry_of(0), ed.geometry_of(n)
        for i in (0, 1):
            self.assertLessEqual(abs(rect[i] - (box[i + 2] - rect[i + 2]) / 2), (8, 16)[i] / 2)
            self.assertEqual(rect[i] % (8, 16)[i], 0)

    def test_several(self):
        """Their arrangement stays."""
        ed = self.ed
        a, b = [o.obj for o in ed.state.objects if o.obj][:2]
        before = [ed.geometry_of(n) for n in (a, b)]
        ed.select_several([a, b])
        ed.align('in_y')
        after = [ed.geometry_of(n) for n in (a, b)]
        self.assertEqual(before[1][1] - before[0][1], after[1][1] - after[0][1])
        self.assertNotEqual(before, after)
        self.assertEqual([r[0] for r in before], [r[0] for r in after])

    def test_size(self):
        ed, n = self.ed, self.of_type(27)
        ed.select(n)
        ed.align('in_w')
        self.assertEqual((ed.geometry_of(n)[0], ed.geometry_of(n)[2]), (0, ed.geometry_of(0)[2]))


class Keys(unittest.TestCase):
    def test_menu(self):
        doc = common.document()
        el = doc.of_kind('menu')[0]
        items = [o.obj for o in el.state.objects if o.type == 28][:3]
        state = el.state
        for n, text in zip(items, (b'  Open  ^O', b'  Other  ^o', b'  Quit  ^Q')):
            state = state.with_obj(n, text=text)
        self.assertEqual(objecteditor.repeated_keys(state, 'menu'), [('^O', sorted(items[:2]))])
        self.assertTrue(any('^O' in s for s in objecteditor.check_tree(state, el.tree, 'menu', None)))

    def test_dialog(self):
        doc = common.document()
        el = doc.of_kind('dialog')[0]
        button = replace(next(o for o in el.state.objects if o.type == 26), obj=0, ext_type=18, children=(), src=type(el.state.get(0).src)())
        state = insert(el.state, 0, [replace(button, text=b'[Ja', src=type(button.src)())])
        state = insert(state, 0, [replace(button, text=b'[Jein', src=type(button.src)())])
        first, second = len(state.objects) - 2, len(state.objects) - 1
        self.assertEqual(objecteditor.repeated_keys(state, 'dialog'), [('J', [first, second])])
        hidden = state.with_obj(second, flags=state.get(second).flags | 0x80)
        self.assertEqual(objecteditor.repeated_keys(hidden, 'dialog'), [])


if __name__ == '__main__':
    unittest.main()
