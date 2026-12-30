# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""Leaving objects out of the drawing in the editor, and showing those with HIDETREE."""
import unittest

import common
import editor
from objdraw import HIDETREE
from PyQt6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])


class Hide(unittest.TestCase):
    def setUp(self):
        self.w = editor.MainWindow()
        self.w.load(common.sample())
        self.el = self.w.doc.of_kind('dialog')[0]
        self.open()

    def open(self, key=None):
        self.w.open_key(key or (self.el.kind, self.el.index))
        self.ed = self.w.tabs.currentWidget()

    def tearDown(self):
        self.w.doc = None
        self.w.close()

    def drawn(self) -> set[int]:
        return {self.ed._number(k) for k in self.ed.canvas.rects}

    def test_hide(self):
        ed, everything = self.ed, self.drawn()
        self.assertFalse(ed.a_unhide.isEnabled())
        ed.select(0)
        self.assertFalse(ed.a_hide.isEnabled())
        ed.select_several([1, 2])
        ed.hide_selected()
        self.assertEqual(everything - self.drawn(), {1, 2} | set(ed.state.subtree(1)) | set(ed.state.subtree(2)))
        self.assertEqual(ed.selection(), [0])
        self.assertTrue(ed.nodes[1].font(0).italic() and not ed.nodes[3].font(0).italic())
        self.assertFalse(self.w.doc.modified)
        ed.select(3)
        ed.select_siblings()
        self.assertFalse({1, 2} & set(ed.selection()))
        ed.select(1)                                                     # from the list, to look at it
        self.assertEqual(ed.current, 1)
        ed.unhide()
        self.assertEqual(self.drawn(), everything)
        self.assertFalse(ed.nodes[1].font(0).italic() or ed.a_unhide.isEnabled())

    def test_follows_its_object(self):
        ed = self.ed
        ed.select(2)
        ed.hide_selected()
        ed.select(1)
        ed.delete()                                                      # 2 becomes 1
        self.assertEqual(ed._left_out(), {1})
        self.assertTrue(self.w.save())
        self.assertEqual(self.ed._left_out(), {1})
        self.assertNotIn(1, self.drawn())
        ed.test_button.click()
        self.assertFalse(ed.test_view.trial.objs[1].flags & HIDETREE)
        ed.test_button.click()

    def test_flag(self):
        ed, everything = self.ed, self.drawn()
        self.w.doc.edit(self.el, ed.state.with_obj(1, flags=ed.state.get(1).flags | HIDETREE))
        self.assertNotIn(1, self.drawn())
        ed.a_flagged.setChecked(True)
        self.assertEqual(self.drawn(), everything)
        self.assertTrue(ed.state.get(1).flags & HIDETREE and self.el.tree.objects[1].flags & HIDETREE)
        ed.select(1)
        ed.hide_selected()
        self.assertNotIn(1, self.drawn())

    def test_menu(self):
        menu = self.w.doc.of_kind('menu')[0]
        self.open(('menu', menu.index))
        before = self.drawn()
        item = self.ed.menu().boxes[1]
        self.ed.select(item)
        self.ed.hide_selected()
        self.assertEqual(before - self.drawn(), set(self.ed.state.subtree(item)))


if __name__ == '__main__':
    unittest.main()
