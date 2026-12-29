# SPDX-License-Identifier: GPL-2.0-or-later
"""Find and replace: what is found, what replacing keeps intact, and the panel."""
import unittest

import common
import editor
import search
from document import Document, TextState
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
from search import Query

app = QApplication.instance() or QApplication([])


class Search(unittest.TestCase):
    def setUp(self):
        self.doc = common.document()

    def find(self, text, **kw):
        return [(h.el.kind, h.obj, h.what) for h in search.find(self.doc, Query(text, **kw))]

    def replace(self, old, new, **kw):
        q = Query(old, **kw)
        return search.replace_in(self.doc, search.find(self.doc, q), q, new)[:2]

    def test_find(self):
        self.assertEqual(self.find('welt'), [('dialog', 1, 'text')])
        self.assertEqual(self.find('welt', case=True), [])
        self.assertEqual(self.find('name:'), [('dialog', 2, 'template')])
        self.assertEqual(self.find('ein'), [('alert', None, 'text')])
        self.assertEqual(self.find('ist'), self.find('ist', word=True))
        self.assertEqual(self.find('is', word=True), [])
        self.assertEqual(self.find('[1]'), [('alert', None, 'text')])                 # no regular expression
        self.assertEqual(self.find('farbe'), [('cicon', None, 'text')])
        self.assertEqual(self.find(''), [])

    def test_names_and_numbers(self):
        self.doc.rename(self.doc.of_kind('dialog')[0], 'MAIN')
        self.assertEqual(self.find('main'), [('dialog', None, 'name')])
        self.assertEqual(self.find('main', names=False), [])
        self.assertEqual((self.find('t0.o3'), self.find('T1'), self.find('s1')),
                         ([('dialog', 3, 'number')], [('menu', None, 'number')], [('string', None, 'number')]))
        self.assertEqual((self.find('T0.O99'), self.find('T7')), ([], []))

    def test_replace(self):
        before = common.content(self.doc.build())
        self.assertEqual(self.replace('ok', 'Gut'), (2, []))                          # button and alert
        self.assertEqual(self.replace('Name', 'Vorname'), (1, []))
        self.assertEqual(self.replace('open', 'Eine Datei laden'), (1, []))
        self.assertEqual(self.replace('ICON', 'BILD', case=True)[0], 1)
        again = Document('x.rsc', self.doc.build())
        d, m = again.of_kind('dialog')[0].state, again.of_kind('menu')[0].state
        self.assertEqual((d.get(8).text, d.get(2).ref.state.template), (b'Gut', b'Vorname: ________'))
        self.assertEqual((m.get(11).text, m.get(10).w), (b'  Eine Datei laden', 19))  # the menu grows
        self.assertEqual(again.of_kind('alert')[0].state.text, b'[1][Achtung:|Das ist ein Test.][Gut|Abbruch]')
        for e in self.doc.elements:
            while e.undo:
                self.doc.undo(e)
        self.assertEqual(common.content(self.doc.build()), before)

    def test_refused(self):
        for old, new in (('Abbruch', 'a|b'), ('[1]', ''), ('Name: _', 'x'), ('Welt', '€'), ('FARBE', 'x' * 12)):
            n, problems = self.replace(old, new)
            self.assertEqual((n, len(problems)), (0, 1), old)
        self.assertFalse(self.doc.modified)

    def test_key(self):
        t = self.doc.of_kind('dialog')[0]
        self.doc.edit(t, t.state.with_obj(8, text=b'Ab[bruch', ext_type=18))
        self.assertEqual(self.find('abbruch')[0], ('dialog', 8, 'text'))
        self.replace('Abbruch', 'Lieber nicht', word=True)
        self.assertEqual(t.state.get(8).text, b'Lie[ber nicht')

    def test_shared(self):
        """Two objects showing the same TEDINFO: two hits, replaced once."""
        t = self.doc.of_kind('dialog')[0]
        self.doc.edit(t, t.state.with_obj(2, ref=t.state.get(3).ref, type=22))
        self.assertEqual(len(self.find('kasten')), 2)
        self.assertEqual(self.replace('ast', 'art'), (1, []))
        self.assertEqual(t.state.get(3).ref.state.text, b'Karten')


class Panel(unittest.TestCase):
    def setUp(self):
        self.w = editor.MainWindow()
        self.w.resize(1300, 850)
        self.w.show()
        self.w.load(common.sample())
        self.w.a_search.trigger()
        self.p = self.w.search

    def tearDown(self):
        self.w.doc = None
        self.w.close()

    def test_panel(self):
        w, p = self.w, self.p
        self.assertTrue(w.search_dock.isVisible())
        w.doc.add('string', TextState(b'Kasten'))
        QTest.keyClicks(p.what, 'kasten')
        QTest.keyClick(p.what, Qt.Key.Key_Return)
        self.assertEqual((len(p.hits), p.found.text(), p.button.text()), (2, '2 Treffer', '2 Texte ersetzen'))
        ed = w.tabs.currentWidget()
        self.assertEqual((ed.element.kind, ed.current), ('dialog', 3))
        QTest.keyClick(p.what, Qt.Key.Key_Down)
        self.assertEqual(w.current_element().kind, 'string')
        QTest.keyClick(p.what, Qt.Key.Key_Down)                                       # around
        self.assertEqual((w.current_element().kind, w.tabs.currentWidget().current), ('dialog', 3))
        p.list.topLevelItem(1).setCheckState(0, Qt.CheckState.Unchecked)
        self.assertEqual(p.button.text(), '1 Texte ersetzen')
        p.new.setText('Karton')
        p.button.click()
        self.assertEqual(w.doc.of_kind('string')[-1].state.text, b'Kasten')
        self.assertEqual((len(p.hits), p.button.isEnabled()), (1, False))             # what was left out stays so
        self.assertEqual(w.doc.of_kind('dialog')[0].state.get(3).ref.state.text, b'Karton')
        p.back.click()
        self.assertEqual((len(p.hits), p.back.isEnabled(), w.doc.of_kind('dialog')[0].state.get(3).ref.modified), (2, False, False))
        w._show(common.document())
        self.assertEqual(len(p.hits), 1)
        w.search_dock.hide()
        w.doc.edit(w.doc.of_kind('string')[0], TextState(b'Kasten'))
        self.assertEqual(len(p.hits), 1)
        w.a_search.trigger()
        self.assertEqual(len(p.hits), 2)


if __name__ == '__main__':
    unittest.main()
