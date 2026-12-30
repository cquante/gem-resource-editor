# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""Removing a box but not what is in it."""
import unittest

import common
import editor
from objdraw import HIDETREE, INDIRECT, LASTOB, RBUTTON
from objinfo import pixels
from objtree import ObjState, TreeState, flatten, insert
from PyQt6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])


def tree(box=(2, 1), inner=(3, 1), flags=0) -> TreeState:
    """0 [1, 2 [3, 4], 5]"""
    def obj(n, children=(), at=(0, 0), flags=0):
        return ObjState(n, 25 if children else 28, 0, flags, 0, *at, 10, 1, children=children)
    return TreeState((obj(0, (1, 2, 5)), obj(1), obj(2, (3, 4), box, flags), obj(3, at=inner), obj(4), obj(5, flags=LASTOB)))


class Flatten(unittest.TestCase):
    def test_structure(self):
        old = tree(flags=HIDETREE)
        new = flatten(old, 2)
        self.assertEqual([o.children for o in new.objects], [(1, 2, 3, 4), (), (), (), ()])
        self.assertEqual([o.src for o in new.objects], [o.src for o in old.objects if o.obj != 2])
        self.assertEqual([bool(o.flags & HIDETREE) for o in new.objects], [False, False, True, True, False])
        self.assertEqual([bool(o.flags & LASTOB) for o in new.objects], [False] * 4 + [True])
        self.assertIs(flatten(old, 0), old)
        self.assertIs(flatten(old, 1), old)

    def test_last_object(self):
        old = TreeState((ObjState(0, 20, 0, 0, 0, 0, 0, 9, 9, children=(2,)), ObjState(1, 28, 0, 0, 0, 1, 1, 2, 1),
                         ObjState(2, 25, 0, LASTOB, 0, 1, 1, 4, 4, children=(1,))))
        self.assertTrue(flatten(old, 2).get(1).flags & LASTOB)

    def test_place(self):
        """The same place in every resolution, also with offsets in pixels."""
        for a, b in ((0x0002, 0x0003), (0xFD02, 0x0403), (0x7F01, 0x0101), (0xFF02, 0xFF01), (0x8100, 0xFF05), (0x7F00, 0x7F00)):
            old = tree((a, a), (b, b))
            new = flatten(old, 2)
            fits = not (a, b) == (0x7F00, 0x7F00) and not (a, b) == (0x8100, 0xFF05)
            for cell in ((8, 16), (8, 8), (16, 32)) if fits else ((8, 16),):
                box, inner, now = (pixels(o, *cell)[:2] for o in (old.get(2), old.get(3), new.get(2)))
                self.assertEqual(now, (box[0] + inner[0], box[1] + inner[1]), (hex(a), hex(b), cell))


class InEditor(unittest.TestCase):
    def setUp(self):
        self.w = editor.MainWindow()
        self.w.load(common.sample())
        self.el = self.w.doc.of_kind('dialog')[0]
        state, self.box = self.el.state, len(self.el.state.objects)
        box = [ObjState(0, 20, 0, 0, 0, 0x0302, 1, 20, 6, spec=0xFF1100, children=(1, 3)),
               ObjState(1, 25, 0, 0, 0, 0x0201, 0xFE01, 10, 3, spec=0, children=(2,)),
               ObjState(2, 28, 0, 0, 0, 1, 1, 4, 1, text=b'Text'), ObjState(3, 28, 0, 0, 0, 12, 2, 4, 1, text=b'Mehr')]
        self.w.doc.edit(self.el, insert(state, 0, box, 1))
        self.w.open_key((self.el.kind, self.el.index))
        self.ed = self.w.tabs.currentWidget()

    def tearDown(self):
        self.w.doc = None
        self.w.close()

    def places(self):
        return {id(o.src): (self.ed._origin(o.obj), self.ed.geometry_of(o.obj)[2:]) for o in self.ed.state.objects}

    def test_one_step(self):
        ed, old = self.ed, self.ed.state
        ed.select(0)
        self.assertFalse(ed.a_flatten.isEnabled())
        leaf = next(o.obj for o in old.objects if o.obj and not o.children)
        ed.select(leaf)
        self.assertFalse(ed.a_flatten.isEnabled())
        before, gone = self.places(), old.get(self.box)
        ed.select(self.box)
        self.assertTrue(ed.a_flatten.isEnabled())
        ed.a_flatten.trigger()
        del before[id(gone.src)]
        self.assertEqual(self.places(), before)
        self.assertEqual({id(ed.state.get(n).src) for n in ed.selection()}, {id(old.get(c).src) for c in gone.children})
        children = [o.children for o in ed.state.objects]
        self.w.doc.undo(self.el)
        self.assertEqual(self.el.state, old)
        self.w.doc.redo(self.el)
        self.assertTrue(self.w.save())
        self.assertEqual([o.children for o in self.w.doc.of_kind('dialog')[0].state.objects], children)

    def test_nested(self):
        """A box and one in it at once."""
        ed, inner = self.ed, self.box + 1
        before, count = self.places(), len(ed.state.objects)
        boxes = [ed.state.get(n).src for n in (self.box, inner)]
        ed.select_several([self.box, inner])
        self.assertTrue(ed.a_flatten.isEnabled())
        ed.flatten()
        self.assertEqual(len(ed.state.objects), count - 2)
        for src in boxes:
            del before[id(src)]
        self.assertEqual(self.places(), before)

    def test_radio_groups(self):
        ed, said = self.ed, []
        ed.status.connect(said.append)
        state = ed.state
        beside = next(c for c in state.get(state.parent(self.box)).children if c != self.box)
        inside = state.get(self.box).children[0]
        for n in (beside, inside):
            state = state.with_obj(n, flags=state.get(n).flags | RBUTTON)
        self.w.doc.edit(self.el, state)
        ed.select(self.box)
        ed.flatten()
        self.assertEqual(len(said), 1)
        self.w.doc.undo(self.el)
        self.w.doc.edit(self.el, ed.state.with_obj(beside, flags=ed.state.get(beside).flags & ~RBUTTON))
        ed.select(self.box)
        ed.flatten()
        self.assertEqual(len(said), 1)

    def test_locked(self):
        ed = self.ed
        self.w.doc.edit(self.el, ed.state.with_obj(self.box, flags=ed.state.get(self.box).flags | INDIRECT))
        ed.select(self.box)
        self.assertFalse(ed.a_flatten.isEnabled())


if __name__ == '__main__':
    unittest.main()
