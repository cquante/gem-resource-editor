# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""Prefixes for the names of objects, and searching with wildcards."""
import unittest

import common
import editor
import header
from objecteditor import ObjectEditor
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog
from search import Query, find
from views import PrefixDialog

app = QApplication.instance() or QApplication([])


class Prefix(unittest.TestCase):
    def setUp(self):
        self.w = editor.MainWindow()
        self.w.show()
        self.w.load(common.sample())
        self.el = self.w.doc.of_kind('dialog')[0]
        self.w.doc.rename(self.el, 'SETTINGS')
        self.w.open_key((self.el.kind, self.el.index))
        self.ed = self.w.tabs.currentWidget()
        self.free = [o.obj for o in self.ed.state.objects if o.obj and not o.name]
        ObjectEditor.prefix = (3, '_')
        self.w.activateWindow()
        app.processEvents()
        self.ed.canvas.setFocus()

    def tearDown(self):
        ObjectEditor.prefix = (0, '_')
        self.w.doc = None
        self.w.close()

    def name(self, n) -> str:
        return self.ed.state.get(n).name

    def test_function(self):
        self.assertEqual([header.prefix(*a) for a in (('SETTINGS', 3, '_'), ('A_B', 2, '_'), ('', 3, '_'), ('X', 0, '_'), ('OPT', 9, ''))],
                         ['SET_', 'A_', '', '', 'OPT'])

    def test_typing(self):
        ed, (a, b) = self.ed, self.free[:2]
        ed.select(a)
        self.w.rename_current()
        self.assertEqual((ed.name.text(), self.name(a), self.w.doc.can_undo), ('SET_', '', True))
        before = ed.state
        QTest.keyClicks(ed.name, 'OK')
        self.assertEqual(self.name(a), 'SET_OK')
        ed.canvas.setFocus()
        self.assertEqual(self.name(a), 'SET_OK')
        self.w.undo()
        self.assertEqual(ed.state, before)
        ed.select(b)
        self.w.rename_current()
        ed.canvas.setFocus()                                             # nothing typed: no name
        self.assertEqual((ed.name.text(), self.name(b)), ('', ''))
        self.assertEqual(ed.state, before)
        self.w.rename_current()
        ed.name.selectAll()                                              # something else instead
        QTest.keyClicks(ed.name, 'OTHER')
        ed.canvas.setFocus()
        self.assertEqual(self.name(b), 'OTHER')
        self.w.rename_current()
        self.assertEqual(ed.name.selectedText(), 'OTHER')                # what has a name keeps it

    def test_same_as_prefix(self):
        """A name that is just that is not taken away."""
        a = self.free[0]
        self.ed.select(a)
        self.ed.change(name='SET_')
        self.w.rename_current()
        self.ed.canvas.setFocus()
        self.assertEqual(self.name(a), 'SET_')

    def test_dialog(self):
        d = PrefixDialog(0, '_', 'SETTINGS')
        self.assertEqual(d.values(), (0, '_'))
        self.assertTrue(d.example.text().endswith('→ OK'))
        d.on.setChecked(True)
        d.count.setValue(5)
        d.between.setText('')
        self.assertEqual((d.values(), d.example.text()), ((5, ''), 'SETTINGS → SETTIOK'))
        old = PrefixDialog.exec
        PrefixDialog.exec = lambda self: self.on.setChecked(True) or self.count.setValue(4) or QDialog.DialogCode.Accepted
        try:
            self.w.a_prefix.trigger()
        finally:
            PrefixDialog.exec = old
        self.assertEqual(ObjectEditor.prefix, (4, '_'))
        ObjectEditor.prefix = (0, '_')
        again = editor.MainWindow()                                      # remembered
        self.assertEqual(ObjectEditor.prefix, (4, '_'))
        again.close()
        self.w.settings.remove('prefix')


class Wildcards(unittest.TestCase):
    def test_query(self):
        fits = lambda q, text, **kw: Query(q, wild=True, **kw).fits(text)
        for q, text, want in (('te?t', 'Text', True), ('te?t', 'Ein Text', False), ('*te?t*', 'Ein Text.', True), ('text*', '  Text und mehr ', True),
                              ('te[w-y]t', 'text', True), ('te[w-y]t', 'test', False), ('a[!b]c', 'abc', False), ('[*]', '*', True), ('a[', 'a[', True)):
            self.assertEqual(fits(q, text), want, (q, text))
        self.assertFalse(fits('text', 'Text', case=True))
        self.assertTrue(Query('*').fits('a*b') and not Query('*').fits('ab'))                                         # off: a character like any other

    def test_panel(self):
        w = editor.MainWindow()
        try:
            w.load(common.sample())
            w.start_search()
            p = w.search
            p.what.setText('Hallo*')
            p.refresh()
            self.assertEqual(len(p.hits), 0)
            p.wild.setChecked(True)
            self.assertEqual([h.text for h in p.hits], [h.text for h in find(w.doc, Query('Hallo'))])
            self.assertTrue(p.hits)
            self.assertFalse(p.button.isEnabled() or p.new.isEnabled() or p.word.isEnabled())
            p.wild.setChecked(False)
            p.what.setText('Hallo')
            p.refresh()
            self.assertTrue(p.button.isEnabled() and p.new.isEnabled())
        finally:
            w.doc = None
            w.close()


if __name__ == '__main__':
    unittest.main()
