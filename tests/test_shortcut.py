# SPDX-License-Identifier: GPL-2.0-or-later
"""G_SHORTCUT: like G_STRING, with the key at the right edge."""
import unittest
from dataclasses import replace

import common
import clip
import create
import dialogs
import editor
import objecteditor
import objtree
import rsc
import source
from document import Document
from extobj import split_right
from objdraw import DISABLED, G_SHORTCUT, G_STRING, SCREEN_MODES, SELECTED
from PyQt6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])


def with_text(text: bytes, w: int, typ: int = G_SHORTCUT, state: int = 0, **kw) -> tuple[Document, object, int]:
    doc = common.document(**kw)
    el = doc.of_kind('dialog')[0]
    new = replace(objecteditor.new_object(typ, doc), text=text, w=w, x=1, y=8, state=state)
    doc.edit(el, objtree.insert(el.state, 0, [new]))
    return doc, el, len(el.state.objects) - 1


def pixels(text: bytes, w: int, typ: int, state: int = 0, extras: str = 'all') -> bytes:
    _, el, _ = with_text(text, w, typ, state)
    m = replace(SCREEN_MODES['vga16'], extras=extras)
    return bytes(dialogs.draw(dialogs.layout(el.tree, m), m, True).px)


class Shortcut(unittest.TestCase):
    def test_split(self):
        self.assertEqual([split_right(t) for t in (b'  Open ^O', b'  Open  INS ', b'Open', b'', b'----')],
                         [(b'  Open', b'^O'), (b'  Open', b'INS '), (b'Open', b''), (b'', b''), (b'----', b'')])

    def test_drawing(self):
        for state in (0, SELECTED, DISABLED):
            self.assertEqual(pixels(b'Open ^O', 12, G_SHORTCUT, state), pixels(b'Open      ^O', 12, G_STRING, state))
            self.assertEqual(pixels(b'Open ^O ', 12, G_SHORTCUT, state), pixels(b'Open     ^O ', 12, G_STRING, state))
        self.assertEqual(pixels(b'Open', 12, G_SHORTCUT), pixels(b'Open', 12, G_STRING))
        self.assertEqual(pixels(b'Open ^O', 3, G_SHORTCUT), pixels(b'Open ^O', 3, G_STRING))             # too narrow: never on top of each other
        self.assertEqual(pixels(b'Open ^O', 12, G_SHORTCUT, extras=''), pixels(b'', 12, G_STRING, extras=''))

    def test_file(self):
        for kw in common.FORMATS:
            doc, el, n = with_text(b'Open ^O', 12, **kw)
            doc.save()
            again = Document(doc.path)
            o = again.of_kind('dialog')[0].state.get(n)
            self.assertEqual((o.type, o.text), (G_SHORTCUT, b'Open ^O'))
            doc.edit(el, el.state.with_obj(n, text=b'Something longer  ^S'))
            doc.verify(doc.build())
            doc.edit(el, el.state.with_obj(n, type=G_STRING))
            doc.verify(doc.build())
            create.copy(doc, el)
            doc.edit(el, objtree.delete(el.state, n))
            doc.verify(doc.build())
        other = common.document()
        clip._transfer(other, el.kind, again.of_kind('dialog')[0].state, {})
        data = other.build()
        other.verify(data)
        self.assertIn(b'Open ^O', [o.text for o in rsc.parse(data).objects if o.type == G_SHORTCUT])

    def test_source(self):
        doc, _, n = with_text(b'Open ^O', 12)
        self.assertNotIn(f'T0.O{n}', ' '.join(source.collect(doc).problems))
        self.assertIn('Open ^O', source.generate(doc, 'c', 'x', 'test')[0])

    def test_window(self):
        w = editor.MainWindow()
        w.load(common.sample())
        try:
            el, menu = w.doc.of_kind('dialog')[0], w.doc.of_kind('menu')[0]
            w.open_key(('dialog', 0))
            ed = w.tabs.currentWidget()
            ed.select(0)
            ed.add(objecteditor.new_object(G_SHORTCUT, w.doc))
            n = ed.current
            self.assertIn('G_SHORTCUT', ed.notes.text())
            ed.copy()
            ed.type_box.setCurrentIndex(ed.type_box.findData(G_STRING))
            ed.type_box.activated.emit(ed.type_box.currentIndex())
            self.assertEqual(el.state.get(n).type, G_STRING)
            self.assertNotIn('G_SHORTCUT', ed.notes.text())
            w.open_key(('menu', menu.index))
            ed = w.tabs.currentWidget()
            ed.select(next(c for c in ed.menu().boxes[1:]))
            ed.paste()                                                               # as an entry of the menu
            self.assertEqual([o.type for o in menu.state.objects].count(G_SHORTCUT), 1)
            w.doc.verify(w.doc.build())
        finally:
            w.doc = None
            w.close()
            w.deleteLater()
            app.processEvents()


if __name__ == '__main__':
    unittest.main()
