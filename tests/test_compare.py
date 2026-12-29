# SPDX-License-Identifier: GPL-2.0-or-later
"""Comparison: what belongs together, differences, taking over, and the tab."""
import unittest
from dataclasses import replace
from unittest import mock

import common
import compare
import editor
import objtree
from document import Document, TextState
from PyQt6.QtWidgets import QApplication, QFileDialog

app = QApplication.instance() or QApplication([])
ALL = frozenset(('text', 'place', 'look', 'name'))


def states(result):
    return [(p.kind, p.status) for p in result.pairs if p.status != 'same']


class Align(unittest.TestCase):
    def test_positions(self):
        same = lambda i, j: 0
        self.assertEqual(compare.align(list('abcd'), list('axbcd'), same), [(0, 0), (None, 1), (1, 2), (2, 3), (3, 4)])
        self.assertEqual(compare.align(list('abcd'), list('acd'), same), [(0, 0), (1, None), (2, 1), (3, 2)])
        self.assertEqual(compare.align(list('abc'), list('aXc'), same), [(0, 0), (1, 1), (2, 2)])                  # as many: a new version
        self.assertEqual(compare.align(list('abc'), list('aXc'), same, in_step=False), [(0, 0), (None, 1), (1, None), (2, 2)])
        self.assertEqual(compare.align(list('abcd'), list('bcda'), same), [(0, 3), (1, 0), (2, 1), (3, 2)])        # moved
        self.assertEqual(compare.align(list('ab'), list('xy'), same, (['N', 'M'], ['M', 'N'])), [(0, 1), (1, 0)])
        self.assertEqual(compare.align([], list('xy'), same), [(None, 0), (None, 1)])
        self.assertEqual(compare.align(list('pq'), list('xyz'), lambda i, j: (i, j) in ((0, 1), (1, 2))), [(None, 0), (0, 1), (1, 2)])


class Compare(unittest.TestCase):
    def setUp(self):
        self.a, self.b = common.document(), common.document()
        self.tree = lambda d: d.of_kind('dialog')[0]

    def compare(self, ignore=()):
        return compare.compare(self.a, self.b, frozenset(ignore))

    def take_all(self, ignore=()):
        for _ in range(20):
            p = next((p for p in self.compare(ignore).pairs if p.status in ('changed', 'missing')), None)
            if p is None:
                return
            self.assertEqual(compare.why_not(p), '')
            compare.take(self.a, self.b, p, frozenset(ignore))
        self.fail('does not come to an end')

    def test_formats(self):
        """The same contents in another format are no difference."""
        for kw in common.FORMATS:
            r = compare.compare(self.a, common.document(**kw))
            self.assertEqual((states(r), r.renumbered), ([], False), kw)

    def test_changes(self):
        t = self.tree(self.b)
        s = t.state.with_obj(1, text=b'Hello', x=4).with_obj(8, flags=1).with_obj(0, spec=0x21171)
        self.b.edit(t, s)
        ted = self.b.of_kind('ted')[0]
        self.b.edit(ted, ted.state.with_text(template=b'Nom: ________'))
        self.b.edit(self.b.of_kind('string')[0], TextState(b'free'))
        r = self.compare()
        self.assertEqual((states(r), r.renumbered), ([('dialog', 'changed'), ('string', 'changed')], False))
        got = {(o.mine, c.kind, c.what) for o in r.pairs[0].objects for c in o.changes}
        self.assertEqual(got, {(0, 'look', 'Farben'), (1, 'text', 'Text'), (1, 'place', 'Lage'), (2, 'text', 'Schablone'), (8, 'look', 'Flags')})
        self.assertEqual({(o.mine, c.what) for o in self.compare(['text', 'look']).pairs[0].objects for c in o.changes}, {(1, 'Lage')})
        self.assertEqual(states(self.compare(ALL)), [])

    def test_take(self):
        """Taking over everything makes both equal, also after saving; undo brings back the old state."""
        t = self.tree(self.b)
        self.b.edit(t, objtree.delete(t.state.with_obj(1, text=b'Hello', x=4), 3))
        icon = self.b.of_kind('icon')[0]
        s = icon.state
        self.b.edit(icon, s.with_props(text=b'NEW').with_pix(0, False, replace(s.pix(0), data=bytearray(len(s.pix(0).data)))))
        self.b.edit(self.b.of_kind('alert')[0], TextState(b'[1][x][OK|Abbruch]'))
        self.b.add('string', TextState(b'more'))
        dialog = objtree.TreeState(tuple(replace(o, src=objtree.Source(), ref=o.ref if getattr(o.ref, 'kind', '') != 'ted' else self.b.new_ted(o.ref.state))
                                         for o in t.state.objects))
        self.b.add('dialog', dialog)
        r = self.compare()
        self.assertTrue(r.renumbered)
        self.assertEqual(sorted(states(r)), [('alert', 'changed'), ('dialog', 'changed'), ('dialog', 'missing'), ('icon', 'changed'), ('string', 'missing')])
        before = common.content(self.a.build())
        self.take_all()
        self.assertFalse(self.compare().renumbered)
        again = Document('x.rsc', self.a.build())
        self.assertEqual(states(compare.compare(again, self.b)), [])
        self.a.verify(self.a.build())
        for e in [e for e in self.a.elements if e.new]:
            self.a.delete(e)
        for e in list(self.a.elements):
            while e.undo:
                self.a.undo(e)
        self.assertEqual(common.content(self.a.build()), before)

    def test_keep_texts(self):
        """A translated dialog gets the new layout and keeps its texts."""
        mine, their = self.tree(self.a), self.tree(self.b)
        self.a.edit(mine, mine.state.with_obj(1, text=b'Hello').with_obj(8, text=b'Fine', state=0x0140))
        ted = self.a.of_kind('ted')[0]
        self.a.edit(ted, ted.state.with_text(template=b'Nom: ________'))
        self.b.edit(their, their.state.with_obj(1, x=9).with_obj(8, x=20, state=0x0241))
        ted = self.b.of_kind('ted')[0]
        self.b.edit(ted, replace(ted.state, just=1))
        self.take_all(['text'])
        o = mine.state.objects
        self.assertEqual((o[1].text, o[1].x, o[8].text, o[8].x, o[8].state), (b'Hello', 9, b'Fine', 20, 0x0141))
        self.assertEqual((o[2].ref.state.template, o[2].ref.state.just), (b'Nom: ________', 1))
        self.assertEqual(states(self.compare(['text'])), [])
        self.b.edit(their, their.state.with_obj(1, x=3, text=b'Hej').with_obj(8, flags=1))
        self.take_all(['place'])
        o = mine.state.objects
        self.assertEqual((o[1].text, o[1].x, o[8].flags), (b'Hej', 9, 1))
        self.assertEqual(Document('x.rsc', self.a.build()).of_kind('dialog')[0].state.get(1).text, b'Hej')

    def test_inserted_object(self):
        t = self.tree(self.b)
        self.b.edit(t, objtree.insert(t.state, 0, [objtree.ObjState(0, 28, 0, 0, 0, 1, 9, 5, 1, text=b'Neu')], 2))
        r = self.compare()
        self.assertEqual([(o.mine, o.theirs) for o in r.pairs[0].objects if o.mine is None], [(None, 9)])
        self.assertEqual(len(r.pairs[0].objects), 1)
        self.assertTrue(r.renumbered)

    def test_names(self):
        self.a.rename(self.tree(self.a), 'MAIN')
        self.assertEqual(states(self.compare()), [])                                 # the other file has no names at all
        self.b.rename(self.tree(self.b), 'FORM')
        self.assertEqual(states(self.compare()), [('dialog', 'changed')])
        self.assertEqual(states(self.compare(['name'])), [])
        self.take_all()
        self.assertEqual(self.tree(self.a).name, 'FORM')

    def test_refused(self):
        r = self.compare()
        p = next(p for p in r.pairs if p.kind == 'dialog')
        self.assertTrue(compare.why_not(compare.Pair(p.mine, None)))
        self.assertTrue(compare.why_not(compare.Pair(p.mine, self.b.of_kind('menu')[0])))
        p.mine.regular = False
        self.assertEqual(compare.why_not(p), '')
        self.b.edit(p.theirs, objtree.delete(p.theirs.state, 3))
        self.assertTrue(compare.why_not(p))


class Tab(unittest.TestCase):
    def setUp(self):
        self.w = editor.MainWindow()
        self.w.resize(1300, 850)
        self.w.show()
        self.path = common.sample()
        self.w.load(self.path)
        other = common.document()
        t = other.of_kind('dialog')[0]
        other.edit(t, t.state.with_obj(1, text=b'Hello', x=4))
        icon = other.of_kind('icon')[0]
        p = icon.state.pix(0)
        other.edit(icon, icon.state.with_pix(0, False, replace(p, data=bytearray(1 - v for v in p.data))))
        other.add('string', TextState(b'more'))
        self.other = common.write(other.build(), 'other.rsc')

    def tearDown(self):
        self.w.doc = None
        self.w.close()

    def open(self, path):
        with mock.patch.object(QFileDialog, 'getOpenFileName', return_value=(str(path), '')):
            self.w.compare_dialog()
        return self.w.tabs.currentWidget()

    def lines(self, v):
        out = []
        for i in range(v.list.topLevelItemCount()):
            top = v.list.topLevelItem(i)
            out += [(top.text(0), top.child(k).text(1)) for k in range(top.childCount())]
        return out

    def test_tab(self):
        w = self.w
        v = self.open(self.other)
        self.assertEqual(self.lines(v), [('Dialoge (1)', 'geändert · 1 Objekte'), ('Strings (1)', 'nur dort'), ('Icons (1)', 'geändert')])
        self.assertEqual([len(s.view.marks) for s in v.sides], [2, 2])
        r = v.sides[0].view.marks[0][0]
        v.sides[0].view.clicked.emit(1)
        self.assertEqual((v.details.indexOfTopLevelItem(v.details.currentItem()), v.sides[1].view.current), (1, 1))
        self.assertGreater(r[2], 0)
        v.ignore['text'].setChecked(True)
        self.assertEqual(v.details.topLevelItemCount(), 1)
        v.ignore['text'].setChecked(False)
        v.all.setChecked(True)
        self.assertGreater(len(self.lines(v)), 3)
        v.all.setChecked(False)
        for kind, count in (('dialog', 2), ('string', 1), ('icon', 0)):
            v.take_button.click()                                                    # the list moves on to the next one
            self.assertEqual(len(self.lines(v)), count, kind)
        self.assertEqual(w.doc.of_kind('dialog')[0].state.get(1).text, b'Hello')
        self.assertEqual(v.reason.text(), 'Keine Unterschiede.')
        w.set_palette(w.palette_key)
        w.doc.save()
        self.assertIs(w.tabs.currentWidget(), v)
        self.assertEqual(self.lines(v), [])
        w.create('string')                                                           # follows while it is not shown, too
        w.tabs.setCurrentWidget(v)
        self.assertEqual(self.lines(v), [('Strings (1)', 'nur hier')])
        w.copy_to_clipboard()
        v.delete_button.click()
        self.assertEqual(self.lines(v), [])
        w.close_tab(w.tabs.indexOf(v))
        self.assertEqual(len(w.doc.listeners), 1)

    def test_saved_version(self):
        w = self.w
        string = w.doc.of_kind('string')[0]
        w.doc.edit(string, TextState(b'anders'))
        v = self.open(self.path)
        self.assertEqual((v.title.text(), self.lines(v)), ('Vergleich mit der gespeicherten Fassung', [('Strings (1)', 'geändert')]))
        self.assertEqual(v.sides[1].text.text(), 'freier String')
        v.list.itemActivated.emit(v.list.currentItem(), 0)
        self.assertIs(w.current_element(), string)
        w.doc.save()
        self.assertIs(self.open(self.path), w.tabs.currentWidget())                  # opened again: only one such tab
        self.assertEqual(sum(isinstance(t, editor.ComparisonView) for t in w.tabs_by_key.values()), 1)
        self.other.write_bytes(self.path.read_bytes())
        w.tabs.currentWidget().reload_button.click()
        w._show(Document(self.other))
        self.assertEqual(w.tabs.count(), 1)



class Notes(unittest.TestCase):
    def test_notes(self):
        mine, theirs = common.document(), common.document()
        a, b = (d.of_kind('dialog')[0] for d in (mine, theirs))
        theirs.edit(b, b.state.with_obj(1, note='neu'), note='ihr\nzwei')
        different = lambda **kw: [p for p in compare.compare(mine, theirs, **kw).pairs if p.changes or p.objects]
        self.assertEqual(different(), [])                        # only one file has comments
        mine.edit(a, a.state.with_obj(2, note='meins'), note='mein')
        pair = different()[0]
        self.assertEqual([(c.kind, c.mine, c.theirs) for c in pair.changes], [('note', 'mein', 'ihr / zwei')])
        self.assertEqual([[(c.kind, c.mine, c.theirs) for c in o.changes] for o in pair.objects], [[('note', '–', 'neu')], [('note', 'meins', '–')]])
        self.assertEqual(different(ignore=frozenset({'note'})), [])
        compare.take(mine, theirs, pair, frozenset({'note'}))
        self.assertEqual((a.note, a.state.get(1).note, a.state.get(2).note), ('mein', '', 'meins'))
        compare.take(mine, theirs, pair)
        self.assertEqual((a.note, a.state.get(1).note, a.state.get(2).note), ('ihr\nzwei', 'neu', ''))
        self.assertEqual(different(), [])


if __name__ == '__main__':
    unittest.main()
