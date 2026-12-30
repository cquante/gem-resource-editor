# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""Undoing in the whole file, and reading it again."""
import random
import unittest

import common
import editor
from document import Document, TextState
from PyQt6.QtWidgets import QApplication, QMessageBox

app = QApplication.instance() or QApplication([])


def looks(doc):
    """What the user can tell apart."""
    return [(id(e), e.state, e.name, e.note, e.gone) for e in doc.elements if not (e.gone and e.new)]


class InDocument(unittest.TestCase):
    def setUp(self):
        self.doc = common.document()
        self.dialog, self.string = self.doc.of_kind('dialog')[0], self.doc.of_kind('string')[0]

    def move(self, x):
        self.doc.edit(self.dialog, self.dialog.state.with_obj(1, x=x))

    def test_order(self):
        doc = self.doc
        states = [looks(doc)]
        for act in (lambda: self.move(5), lambda: doc.edit(self.string, TextState(b'neu')), lambda: self.move(6), lambda: doc.rename(self.string, 'TEXT'),
                    lambda: doc.delete(self.string), lambda: doc.add('string', TextState(b'mehr'))):
            act()
            states.append(looks(doc))
        for want in reversed(states[:-1]):
            self.assertEqual(len(doc.undo_last()), 1)
            self.assertEqual(looks(doc), want)
        self.assertFalse(doc.can_undo)
        self.assertEqual(doc.undo_last(), [])
        self.assertFalse(doc.modified)
        for want in states[1:]:
            doc.redo_last()
            self.assertEqual(looks(doc), want)
        self.assertFalse(doc.can_redo)

    def test_together(self):
        with self.doc.together():
            self.move(5)
            self.doc.edit(self.string, TextState(b'neu'))
        self.move(6)
        self.assertEqual(self.doc.undo_last(), [self.dialog])
        self.assertEqual(self.doc.undo_last(), [self.string, self.dialog])
        self.assertFalse(self.doc.modified)
        self.assertEqual(len(self.doc.redo_last()), 2)
        with self.doc.together(join=True):
            self.doc.rename(self.string, 'X')
        self.assertEqual(len(self.doc.undo_last()), 3)

    def test_mixed_with_the_elements_own(self):
        self.move(5)
        self.doc.edit(self.string, TextState(b'neu'))
        self.doc.undo(self.dialog)
        self.assertEqual(self.doc.undo_last(), [self.string])
        self.assertFalse(self.doc.can_undo)
        self.doc.redo(self.dialog)
        self.assertEqual(self.doc.undo_last(), [self.dialog])
        self.doc.edit(self.string, TextState(b'anders'))
        self.assertFalse(self.doc.can_redo)
        self.doc.redo(self.dialog)                                       # its own history still knows it
        self.assertEqual(self.doc.undo_last(), [self.dialog])

    def test_typing(self):
        """Letters are one step, but not across a change elsewhere."""
        for t in (b'a', b'ab', b'abc'):
            self.doc.edit(self.string, TextState(t), 'text')
        self.move(5)
        self.doc.edit(self.string, TextState(b'abcd'), 'text')
        self.doc.undo_last()
        self.assertEqual(self.string.state.text, b'abc')
        self.doc.undo_last()
        self.doc.undo_last()
        self.assertFalse(self.doc.modified)

    def test_after_saving(self):
        new = self.doc.add('string', TextState(b'mehr'))
        self.move(5)
        self.doc.delete(self.string)
        self.doc.save()
        self.assertEqual(self.doc.undo_last(), [self.dialog])            # the deleted one is no longer there
        self.assertTrue(self.dialog.modified)
        self.assertEqual(self.doc.undo_last(), [new])
        self.assertTrue(new.gone)
        self.doc.save()
        self.assertNotIn(new, self.doc.elements)

    def test_random(self):
        """Whatever was done, undoing all of it leads back, and redoing forward again."""
        for seed in range(30):
            doc, r = common.document(), random.Random(seed)
            start = looks(doc)
            for _ in range(40):
                el = r.choice([e for e in doc.elements if e.state is not None and e.kind in ('dialog', 'string', 'alert')])
                what = r.randrange(9)
                if what < 4 and not el.gone:
                    state = (el.state.with_obj(1, x=r.randrange(9)) if el.kind == 'dialog' and len(el.state.objects) > 1 else
                             el.state if el.kind == 'dialog' else TextState(b'%d' % r.randrange(99)))
                    doc.edit(el, state, merge=r.choice((None, 'k')))
                elif what == 4:
                    doc.undo(el)
                elif what == 5:
                    doc.redo(el)
                elif what == 6:
                    doc.delete(el)
                elif what == 7:
                    doc.undo_last() if r.random() < .5 else doc.redo_last()
                elif el.gone:
                    doc.restore(el)
                else:
                    doc.add('string', TextState(b'n'))
            end = looks(doc)
            n = 0
            while doc.can_undo:
                doc.undo_last()
                n += 1
                self.assertLess(n, 200)
            self.assertEqual(looks(doc), start, seed)
            for _ in range(n):
                doc.redo_last()
            self.assertEqual(looks(doc), end, seed)


class InWindow(unittest.TestCase):
    def setUp(self):
        self.w = editor.MainWindow()
        self.w.load(common.sample())
        self.dialog, self.string = self.w.doc.of_kind('dialog')[0], self.w.doc.of_kind('string')[0]
        self.asked, self.warning = [], QMessageBox.warning
        self.answer = QMessageBox.StandardButton.Discard
        QMessageBox.warning = lambda *a, **kw: self.asked.append(a[2]) or self.answer

    def tearDown(self):
        QMessageBox.warning = self.warning
        self.w.doc = None
        self.w.close()

    def open(self, el, keep=True):
        self.w.open_key((el.kind, el.index), keep=keep)
        return self.w.tabs.currentWidget()

    def test_closed_editor(self):
        w = self.w
        old = self.dialog.state
        ed = self.open(self.dialog)
        ed.select(1)
        ed.delete()
        self.open(self.string)
        w.doc.edit(self.string, TextState(b'neu'))
        while w.tabs.count() > 1:
            w.close_tab(1)
        self.assertTrue(w.a_undo.isEnabled())
        w.a_undo.trigger()
        self.assertIs(w.current_element(), self.string)
        self.assertTrue(w.a_undo.isEnabled())                            # goes on with the change before
        w.a_undo.trigger()
        self.assertIs(w.current_element(), self.dialog)
        self.assertEqual(self.dialog.state, old)
        self.assertFalse(w.a_undo.isEnabled() or w.doc.modified)
        w.a_redo.trigger()
        w.a_redo.trigger()
        self.assertEqual(self.string.state.text, b'neu')
        self.assertFalse(w.a_redo.isEnabled())

    def test_open_editor(self):
        """There it concerns only the element, also after going on with work."""
        w = self.w
        w.doc.edit(self.string, TextState(b'neu'))
        ed = self.open(self.dialog)
        self.assertFalse(w.a_undo.isEnabled())
        ed.select(1)
        ed.delete()
        w.a_undo.trigger()
        self.assertFalse(w.a_undo.isEnabled())
        self.assertEqual(self.string.state.text, b'neu')
        w.close_tab(w.tabs.currentIndex())
        w.a_undo.trigger()
        self.assertIs(w.current_element(), self.string)
        w.doc.edit(self.dialog, self.dialog.state.with_obj(1, x=7))
        self.assertFalse(w.a_undo.isEnabled())

    def test_new_element(self):
        w = self.w
        n = len(w.doc.of_kind('string'))
        w.create('string')
        w.close_tab(w.tabs.currentIndex())
        w.a_undo.trigger()
        self.assertEqual(sum(not e.gone for e in w.doc.of_kind('string')), n)
        self.assertFalse(w.doc.modified)

    def test_reload(self):
        w = self.w
        self.open(self.dialog)
        self.open(self.string)
        w.doc.edit(self.string, TextState(b'neu'))
        new = w.doc.add('string', TextState(b'mehr'))
        self.open(new)
        self.open(self.dialog)
        self.answer = QMessageBox.StandardButton.Cancel
        before = w.doc
        w.a_reload.trigger()
        self.assertIs(w.doc, before)
        self.answer = QMessageBox.StandardButton.Discard
        w.a_reload.trigger()
        self.assertEqual(len(self.asked), 2)
        self.assertIsNot(w.doc, before)
        self.assertFalse(w.doc.modified or w.a_undo.isEnabled())
        self.assertEqual([w._key_at(i) for i in range(1, w.tabs.count())], [('dialog', self.dialog.index), ('string', self.string.index)])
        self.assertEqual(w.current_element().kind, 'dialog')
        self.assertIs(w.current_element(), w.doc.of_kind('dialog')[0])
        w.open_key(('category', 'string'))
        w.a_reload.trigger()                                             # nothing to lose, no question
        self.assertEqual((len(self.asked), w.where, w.tabs.currentIndex()), (2, ('category', 'string'), 0))

    def test_changed_by_another_program(self):
        w = self.w
        self.open(self.string)
        other = Document(w.doc.path)
        other.edit(other.of_kind('string')[0], TextState(b'von aussen'))
        other.save()
        w.a_reload.trigger()
        self.assertEqual(w.current_element().state.text, b'von aussen')
        w.doc.path.write_bytes(b'kaputt')
        critical, QMessageBox.critical = QMessageBox.critical, lambda *a: self.asked.append(a[2])
        try:
            before = w.doc
            w.a_reload.trigger()
        finally:
            QMessageBox.critical = critical
        self.assertIs(w.doc, before)
        self.assertEqual(len(self.asked), 1)

    def test_untitled(self):
        self.assertTrue(self.w.a_reload.isEnabled())
        import create
        self.w._show(Document('NEU.RSC', create.empty_file()))
        self.assertFalse(self.w.a_reload.isEnabled())


if __name__ == '__main__':
    unittest.main()
