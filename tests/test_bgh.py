# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""Help texts for BubbleGEM: the file, the document, the panel and everything that carries them along."""
import unittest
from dataclasses import replace

import common
import bgh
import clip
import compare
import create
import editor
import helppanel
import objtree
import search
from document import NO_HELP, Document
from namefiles import Moves
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication, QLabel, QToolTip

app = QApplication.instance() or QApplication([])

FILE = (b'#BGH 000 000 000\r\n\r\n free text\r\n#More 000\r\n# 002 Quits\r\n#Dial 000 The dialog\r\n# 001 One|two\r\n# 002 ^\r\n'
        b'a note\r\n# 003 >002\r\n#Dial 001\r\n# 001 Next\r\n#Alert 000\r\n# 001 Button\r\n#User 004 Own\r\n# 007 Asked f\x81r')


def with_help(data: bytes = FILE, **kw) -> Document:
    path = common.sample(**kw)
    path.with_suffix('.bgh').write_bytes(data)
    return Document(path)


def helps(doc: Document) -> bgh.Texts:
    return bgh.read(bgh.find(doc.path).read_bytes())


class File(unittest.TestCase):
    def test_read(self):
        t = bgh.read(FILE)
        self.assertEqual(t['Dial', 0, bgh.OWN], 'The dialog')
        self.assertEqual((t['Dial', 0, 1], t['Dial', 0, 2], t['Dial', 0, 3]), ('One|two', 'One|two', '>002'))
        self.assertEqual(t['User', 4, 7], 'Asked für')
        self.assertEqual(bgh.link('>002'), 2)
        for bad in (b'', b'#BGB\0\1', b'text'):
            self.assertRaises(bgh.BghError, bgh.read, bad)

    def test_unchanged(self):
        for end in (b'\r\n', b'\n', b'\r'):
            data = FILE.replace(b'\r\n', end)
            self.assertEqual(bgh.update(data, Moves(), {}), data)
            self.assertEqual(bgh.update(data + end, Moves(), {}), data + end)

    def test_same_as_before(self):
        """A “^” keeps its meaning when the entry before it changes, goes or moves."""
        for moves, changed in ((Moves(), {('Dial', 0, 1): 'New'}), (Moves(), {('Dial', 0, 1): ''}), (Moves(objects={(0, 1): None}), {}),
                               (Moves(objects={(0, 1): 2, (0, 2): 1}), {})):
            t = bgh.read(bgh.update(FILE, moves, changed))
            self.assertIn('One|two', [t.get(('Dial', 0, n)) for n in (1, 2)])
        self.assertIn(b'# 002 ^\r\na note\r\n', bgh.update(FILE, Moves(), {('Dial', 0, 3): 'x'}))

    def test_groups(self):
        out = bgh.update(FILE, Moves(trees={0: None, 1: 0}, objects={}), {})
        t = bgh.read(out)
        self.assertEqual((t.get(('Dial', 0, 1)), ('Dial', 1, 1) in t, ('Dial', 0, bgh.OWN) in t), ('Next', False, False))
        self.assertIn(b'a note', out)
        t = bgh.read(bgh.update(FILE, Moves(), {('Dial', 5, 3): 'late', ('Alert', 2, 1): 'more', ('More', 1, bgh.OWN): 'm'}))
        self.assertEqual((t['Dial', 5, 3], t['Alert', 2, 1], t['More', 1, bgh.OWN], len(t)), ('late', 'more', 'm', len(bgh.read(FILE)) + 3))

    def test_new(self):
        t = bgh.read(FILE)
        self.assertEqual(bgh.read(bgh.new_file(t)), t)


class InDocument(unittest.TestCase):
    def test_nothing_to_do(self):
        doc = with_help()
        self.assertFalse(doc.modified)
        el = doc.trees[0]
        self.assertEqual((el.help[0], el.state.get(1).help), ('The dialog', 'One|two'))
        doc.edit(el, el.state.with_obj(1, x=el.state.get(1).x + 1))
        doc.save()
        self.assertEqual(bgh.find(doc.path).read_bytes(), FILE)

    def test_new_file(self):
        for kw in common.FORMATS:
            doc = common.document(**kw)
            el = doc.trees[0]
            doc.edit(el, el.state.with_obj(1, help='Hello'))
            self.assertTrue(doc.modified)
            doc.undo(el)
            self.assertFalse(doc.modified)
            doc.redo(el)
            doc.save()
            self.assertFalse(doc.modified)
            self.assertEqual(helps(doc), {('Dial', 0, 1): 'Hello'})
            doc.edit(el, el.state.with_obj(1, help=''))
            doc.save()
            self.assertEqual(helps(doc), {})

    def test_follow(self):
        doc = with_help()
        doc.delete(doc.trees[0])
        doc.save()
        t = helps(doc)
        self.assertEqual(t.get(('Dial', 0, 1)), 'Next')
        self.assertNotIn(('Dial', 0, 2), t)
        el = doc.trees[0]
        n = len(el.state.objects)
        doc.edit(el, objtree.insert(el.state, 0, [replace(objtree.extract(el.state, 1)[0], help='Inserted')]))
        doc.save()
        again = Document(doc.path)
        self.assertEqual([o.help for o in again.trees[0].state.objects], [o.help for o in doc.trees[0].state.objects])
        self.assertEqual(len(again.trees[0].state.objects), n + 1)
        self.assertIn('Inserted', helps(doc).values())

    def test_strays(self):
        """A text without an owner does not settle on a new tree that gets its number."""
        count = len(common.document().trees)
        doc = with_help(FILE + b'\r\n#Dial %03d\r\n# 000 Stray\r\n#Dial 900 Far\r\n' % count)
        create.create(doc, 'dialog')
        doc.save()
        self.assertNotIn('Stray', helps(doc).values())
        self.assertEqual(helps(doc)['Dial', 900, bgh.OWN], 'Far')

    def test_binary_stays(self):
        doc = with_help(b'#BGB\0\1\2')
        self.assertTrue(doc.help_error)
        doc.delete(doc.trees[0])
        doc.save()
        self.assertEqual(doc.path.with_suffix('.bgh').read_bytes(), b'#BGB\0\1\2')
        self.assertTrue(any('BGH.PRG' in n for n in doc.name_notes))

    def test_save_as(self):
        doc = with_help()
        old = doc.path.with_suffix('.bgh')
        el = doc.trees[0]
        doc.edit(el, el.state, help=('Changed', *NO_HELP[1:]))
        doc.save(doc.path.with_name('other.rsc'))
        self.assertEqual(old.read_bytes(), FILE)
        self.assertEqual(helps(doc)['Dial', 0, bgh.OWN], 'Changed')
        self.assertEqual(doc.help_path.name, 'other.bgh')

    def test_common(self):
        doc = with_help()
        self.assertEqual((doc.help_text('>2'), doc.help_text('>9'), doc.help_text('a')), ('Quits', '', 'a'))
        doc.set_help_extra({**doc.help_extra, ('More', 0, 3): 'Third'})
        self.assertTrue(doc.modified)
        doc.save()
        self.assertFalse(doc.modified)
        self.assertEqual(helps(doc)['More', 0, 3], 'Third')


class Along(unittest.TestCase):
    def test_clipboard(self):
        doc = with_help()
        found = clip.decode(clip.encode([doc.trees[0]], common=doc.common_help))
        for target, link in ((common.document(), 'Quits'), (with_help(), '>002')):
            new = clip.paste(target, found)[0]
            self.assertEqual((new.help[0], new.state.get(1).help, new.state.get(3).help), ('The dialog', 'One|two', link))

    def test_search(self):
        hits = search.find(with_help(), search.Query('One|two'))
        self.assertEqual({(h.what, h.obj, h.holder) for h in hits}, {('help', 1, None), ('help', 2, None)})

    def test_compare(self):
        mine, theirs = with_help(), with_help(FILE.replace(b'One|two', b'Other').replace(b'# 003 >002', b'# 003 Quits'))
        pair = next(p for p in compare.compare(mine, theirs).pairs if p.mine is mine.trees[0])
        self.assertEqual({o.mine for o in pair.objects}, {1, 2})      # the same text is no difference, referred to or not
        compare.take(mine, theirs, pair)
        self.assertEqual([mine.trees[0].state.get(n).help for n in (1, 2, 3)], ['Other', 'Other', '>002'])
        self.assertFalse(compare.compare(common.document(), theirs).pairs[0].changes)


class Panel(unittest.TestCase):
    def setUp(self):
        self.w = editor.MainWindow()
        self.w._show(with_help())
        self.el = self.w.doc.trees[0]
        self.w.open_key((self.el.kind, self.el.index))
        self.view = self.w.tabs.currentWidget()

    def tearDown(self):
        self.w.doc = None
        self.w.close()

    def test_panel(self):
        p = self.w.help
        self.assertEqual(p.fields[0].edit.toPlainText(), 'The dialog')
        p.fields[0].edit.setPlainText('New\ntext')
        self.assertEqual(self.el.help[0], 'New|text')
        p.fields[0].edit.setPlainText('New\n\ntext, more\n')
        self.assertEqual(self.el.help[0], 'New| |text, more')
        p.show_view(self.w.doc, self.view)
        self.assertEqual(p.fields[0].edit.toPlainText(), 'New\n\ntext, more')
        self.assertTrue(p.fields[0].target.isHidden())
        p.fields[0].edit.setPlainText('x' * 256)
        self.assertIn('255', p.fields[0].target.text())
        self.view.select(3)
        self.assertFalse(p.object_field.isHidden())
        self.assertIn('Quits', p.object_field.target.text())
        p.object_field.edit.setPlainText('Object €')
        self.assertEqual(self.el.state.get(3).help, 'Object ?')
        self.w.doc.undo(self.el)
        self.assertEqual(p.object_field.edit.toPlainText(), '>002')
        self.w.help_current()

    def test_alert(self):
        el = next(e for e in self.w.doc.all_texts if e.kind == 'alert')
        self.w.open_key((el.kind, el.index))
        self.w.help.fields[1].edit.setPlainText('For the button')
        self.assertEqual(el.help[1], 'For the button')

    def test_breaks(self):
        for typed, stored in (('a\nb', 'a|b'), ('a|b', 'a|b'), ('a\n\nb', 'a| |b'), ('a\n\n\nb', 'a| | |b'), ('', ''), ('\na', '|a')):
            self.assertEqual(bgh.stored(typed), stored)
            self.assertEqual(bgh.stored(bgh.shown(stored)), stored)
        self.assertEqual(bgh.shown('a| |b|||c'), 'a\n\nb\n\n\nc')              # as release 07 shows it

    def test_common(self):
        d = helppanel.CommonTexts(self.w.doc)
        self.assertEqual(d.texts(), self.w.doc.help_extra)
        self.assertTrue(any('„|“ ist' in x.text() and x.text().endswith('.') for x in d.findChildren(QLabel)))
        d.add('More')
        d.table.item(d.table.rowCount() - 1, 3).setText('Third')
        self.assertEqual(d.texts()['More', 0, 3], 'Third')
        d.table.item(d.table.rowCount() - 1, 2).setText('2')
        self.assertFalse(d._check())
        self.w.doc.set_help_extra({})
        self.assertTrue(self.w.isWindowModified())

    def test_bubble(self):
        self.view.test_button.click()
        t = self.view.test_view
        t.help = lambda n: f'<{n}>|b'
        shown, old = [], QToolTip.showText
        QToolTip.showText = lambda pos, text, *a, **kw: shown.append(text)
        try:
            at = QPointF(40, 40)
            B = Qt.MouseButton
            t.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, at, at, B.RightButton, B.RightButton, Qt.KeyboardModifier.NoModifier))
        finally:
            QToolTip.showText = old
        self.assertRegex(shown[0], r'^<p>&lt;\d+&gt;<br>b</p>$')
        self.assertEqual(self.view._bubble(1), 'One|two')
        self.assertEqual(self.view._bubble(3), 'Quits')
        self.assertEqual(self.view._bubble(0), 'The dialog')


if __name__ == '__main__':
    unittest.main()
