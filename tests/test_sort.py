# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""Sorting objects by their position."""
import unittest
from dataclasses import replace

import common
import dialogs
import editor
import objecteditor
import objdraw
import objtree
import trial
from document import Document
from objdraw import EDITABLE, OUTLINED, SCREEN_MODES
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])
MODE = SCREEN_MODES['vga16']
#         row 1: B A, slightly shifted; row 2: D C; in no useful order
PLACES = {'D': (0, 40), 'A': (100, 3), 'B': (0, 0), 'C': (100, 40)}


def order(objs='DABC', overlap=(), **kw) -> str:
    rects = {i: (*PLACES[c], 80, 16) for i, c in enumerate(objs, 1)}
    root = objtree.ObjState(0, objdraw.G_BOX, 0, 0, 0, 0, 0, 200, 80, children=tuple(rects))
    state = objtree.TreeState((root, *(objtree.ObjState(i, objdraw.G_STRING, 0, 0, 0, 0, 0, 1, 1, text=c.encode()) for i, c in enumerate(objs, 1))))
    covers = lambda a, b: {objs[a - 1], objs[b - 1]} == set(overlap)
    chosen = kw.pop('chosen', [0])
    new = objtree.sort(state, chosen, rects, covers, **kw)
    return ''.join(new.get(c).text.decode() for c in new.get(0).children), ''.join(o.text.decode() for o in new.objects[1:])


class Order(unittest.TestCase):
    def test_eight_directions(self):
        got = [order(columns=c, left=l, up=u)[0] for c in (False, True) for u in (False, True) for l in (False, True)]
        self.assertEqual(got, ['BADC', 'ABCD', 'DCBA', 'CDAB', 'BDAC', 'ACBD', 'DBCA', 'CADB'])

    def test_numbers(self):
        self.assertEqual(order(), ('BADC', 'BADC'))
        self.assertEqual(order(numbers=False), ('BADC', 'DABC'))
        self.assertEqual(order(chosen=[1, 3]), ('BADC', 'BADC'))
        self.assertEqual(order(chosen=[1, 4]), ('DABC', 'DABC'))            # the others stay
        self.assertEqual(order(chosen=[2]), ('BADC', 'BADC'))               # one without contents: its box

    def test_overlap(self):
        self.assertEqual(order(overlap='DB')[0], 'ADBC')                    # D stays below B


class InEditor(unittest.TestCase):
    def setUp(self):
        self.w = editor.MainWindow()
        self.w.load(common.sample())
        self.el = self.w.doc.of_kind('dialog')[0]
        self.w.open_key((self.el.kind, self.el.index))
        self.ed = self.w.tabs.currentWidget()
        objecteditor.ObjectEditor.sort_numbers = True

    def tearDown(self):
        self.w.doc = None
        self.w.close()

    def picture(self) -> bytes:
        m = self.ed.screen()[0]
        return bytes(dialogs.draw(dialogs.layout(self.el.tree, m), m, True).px)

    def click(self, n: int):
        """With the mouse on the object, at a place where nothing covers it."""
        c, key = self.ed.canvas, self.ed.objects()[n].index
        x, y, w, h = c.rects[key]
        at = next((i, j) for j in range(y, y + h) for i in range(x, x + w) if c.r.hit(i, j) == key)
        QTest.mouseClick(c, Qt.MouseButton.LeftButton, pos=QPoint(at[0] * c.zoom, at[1] * c.zoom * c.aspect))

    def test_by_hand(self):
        ed, old = self.ed, self.ed.state
        every = list(old.get(0).children)
        src = lambda ns: [old.get(n).src for n in ns]
        picture = self.picture()
        ed.select(0)
        ed.start_order()
        self.assertEqual(set(ed.canvas.order.values()), {0})
        self.assertIn(f'0 von {len(every)}', ed.notes.text())
        picked = [every[4], every[0], every[2]]
        for n in (*picked, every[1]):
            self.click(n)
        self.click(every[1])                                             # taken back
        self.click(every[3])
        QTest.keyClick(ed.canvas, Qt.Key.Key_Backspace)
        self.assertEqual(sorted(v for v in ed.canvas.order.values() if v), [1, 2, 3])
        self.assertIs(ed.state, old)
        QTest.keyClick(ed.canvas, Qt.Key.Key_Return)
        self.assertIsNone(ed.canvas.order)
        rest = [n for n in every if n not in picked]
        self.assertEqual([ed.state.get(n).src for n in ed.state.get(0).children], src(picked + rest))
        self.assertEqual(list(ed.state.get(0).children), sorted(ed.state.get(0).children))                             # numbers follow
        self.assertEqual(self.picture(), picture)
        self.w.undo()
        self.assertEqual(ed.state, old)

    def test_by_hand_all_and_cancel(self):
        ed, old = self.ed, self.ed.state
        every = list(old.get(0).children)
        ed.select_several(every[:3])
        ed.start_order()
        self.assertEqual(len(ed.canvas.order), 3)
        self.click(every[2])
        self.click(every[5])                                             # not one of them
        QTest.keyClick(ed.canvas, Qt.Key.Key_Escape)
        self.assertTrue(ed.canvas.order is None and ed.state is old)
        self.assertNotIn('Eingabetaste', ed.notes.text())
        ed.select_several(every[:3])
        ed.start_order()
        for n in (every[2], every[1], every[0]):                         # the last click applies it
            self.click(n)
        self.assertIsNone(ed.canvas.order)
        self.assertEqual([ed.state.get(n).src for n in ed.state.get(0).children][:4], [old.get(n).src for n in (every[2], every[1], every[0], every[3])])
        ed.start_order()
        ed.select(1)                                                     # doing something else ends it
        self.assertIsNone(ed.canvas.order)

    def test_picture_stays(self):
        before, state = self.picture(), self.ed.state
        self.assertTrue(self.ed.sort_button.isEnabled())
        for how in (e[0] for e in objecteditor.SORT if e):
            self.ed.select(0)
            self.ed.sort(how)
            self.assertEqual(self.picture(), before)
            self.assertEqual(sorted(id(o.src) for o in self.ed.state.objects), sorted(id(o.src) for o in state.objects))
            self.w.doc.verify(self.w.doc.build())
        changed = self.ed.state
        self.assertNotEqual(changed, state)
        self.assertTrue(self.w.save())
        self.assertEqual(common.plain(Document(self.w.doc.path).of_kind('dialog')[0].state), common.plain(changed))

    def test_tab_order(self):
        """Two fields, the lower one first: afterwards the cursor starts in the upper one."""
        doc, el = self.w.doc, self.el
        new = [replace(objecteditor.new_object(objdraw.G_FTEXT, doc), x=1, y=y, w=5, h=1, flags=EDITABLE) for y in (30, 28)]
        for o in new:
            doc.edit(el, objtree.insert(el.state, 0, [o]))
        doc.edit(el, el.state.with_obj(0, h=32))
        self.ed.select(0)
        self.ed.sort('')
        a, b = (el.state.find(o.src) for o in new)
        self.assertLess(b, a)
        form = trial.dialog(el.tree, MODE, True)
        form._enter(b)
        self.assertEqual(form._next(b, 1), a)

    def test_without_numbers(self):
        objecteditor.ObjectEditor.sort_numbers = False
        numbers = [id(o.src) for o in self.ed.state.objects]
        self.ed.select(0)
        self.ed.sort('lu')
        self.assertEqual([id(o.src) for o in self.ed.state.objects], numbers)

    def test_reach(self):
        o = next(o for o in self.ed.objects().values() if o.type == objdraw.G_BUTTON)
        plain = dialogs.reach(o, MODE)[0]
        self.assertLess(dialogs.reach(replace(o, state=o.state | OUTLINED), MODE)[0][0], plain[0])
        self.assertTrue(dialogs.overlap([(0, 0, 5, 5)], [(4, 4, 9, 9)]))
        self.assertFalse(dialogs.overlap([(0, 0, 5, 5)], [(5, 0, 9, 9)]))


if __name__ == '__main__':
    unittest.main()
