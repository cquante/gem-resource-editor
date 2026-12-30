# SPDX-License-Identifier: GPL-2.0-or-later
"""Extended objects of MagiC and MyDial: recognizing, making, drawing, operating them."""
import unittest
from dataclasses import replace

import common
import create
import dialogs
import editor
import extobj
import objecteditor
import trial
from document import Document
from extobj import look
import objdraw
from objdraw import SCREEN_MODES, SELECTED
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])
MODE = replace(SCREEN_MODES['vga16'], extras='all')
BUTTON, STRING = 26, 28


class Recognize(unittest.TestCase):
    def test_magic(self):
        kind = lambda typ, high, flags=1, text=b'Text', style='magic': (lambda s: s and (s.kind, s.under))(
            look(typ, 0, flags, high << 8 | 0x40, text, style))
        self.assertEqual([kind(BUTTON, h) for h in (0x80, 0x82, 0xFF, 0xFE, 0x01, 0x0E)],
                         [('check', 0), ('check', 2), ('check', None), ('group', None), ('key', 1), ('key', None)])
        self.assertEqual(kind(BUTTON, 0x81, 0x11), ('radio', 1))
        self.assertEqual([kind(STRING, h) for h in (0xFF, 0x02)], [('headline', None), ('key', 2)])
        self.assertIsNone(kind(BUTTON, 0x80, style=''))
        self.assertIsNone(kind(20, 0x80))
        self.assertIsNone(look(BUTTON, 0, 1, 0x8000, b'Text'))                       # nothing without WHITEBAK

    def test_mydial(self):
        self.assertEqual(look(BUTTON, 18, 5, 0, b'A[bbruch'), extobj.Look('key', b'Abbruch', 1, own=True))
        self.assertEqual(look(BUTTON, 18, 5, 0, b'A[bbruch').key, b'B')
        self.assertEqual([look(BUTTON, 18, f, 0, b'x').kind for f in (1, 0x11, 0x15)], ['check', 'radio', 'key'])
        self.assertEqual(look(BUTTON, 18, 1, 0, b'Ende[').under, None)
        self.assertIsNone(look(BUTTON, 18, 1, 0, b'x', 'magic'))
        self.assertIsNone(look(BUTTON, 77, 1, 0, b'x'))
        self.assertTrue(look(BUTTON, 18, 1, 0x8040, b'x').magic)                     # both: MagiC counts
        shown = lambda *a: (lambda s: (s.text, s.under))(look(*a))
        self.assertEqual(shown(BUTTON, 21, 5, 0, b'H[elp'), (b'H[elp', None))        # “[” counts only with type 18
        self.assertEqual(shown(STRING, 19, 0, 0, b'H[ead'), (b'H[ead', None))
        self.assertEqual(shown(BUTTON, 18, 1, 0, b'A[b[c'), (b'Abc', None))

    def test_drawing_of_mydial(self):
        """As drawn by the original library."""
        def rows(o, mode='st-high'):
            m = replace(objdraw.SCREEN_MODES[mode], extras='all')
            scr = objdraw.Screen(48, 24, m)
            objdraw.Drawer(m, '').draw(scr, o, 8, 4)
            return [''.join('#' if v else '.' for v in scr.px[y * 48:(y + 1) * 48]) for y in range(24)]

        def ob(typ, ext, flags, state, text, w=24, h=16):
            return objdraw.Obj(typ, w=w, h=h, flags=flags, state=state, text=text, look=look(typ, ext, flags, state, text))
        check = rows(ob(BUTTON, 18, 1, 1, b' '))
        self.assertEqual([check[y][8:23] for y in (4, 5, 11, 18)], ['#' * 15, '##...........##', '#......#......#', '#' * 15])
        radio = rows(ob(BUTTON, 18, 0x11, 1, b' '))
        self.assertEqual([radio[y][8:24] for y in (5, 6, 8, 11, 18)],
                         ['......####......', '....##....##....', '..#...####...#..', '.#..########..#.', '......####......'])
        exit_button = rows(ob(BUTTON, 18, 5, 0, b' '))                               # a pixel higher at the top and the bottom
        self.assertEqual([y for y in range(24) if '#' * 28 in exit_button[y]], [1, 2, 21, 22])
        head = rows(ob(STRING, 19, 0, 0, b' '))
        self.assertEqual([y for y in range(24) if '#' in head[y]], [20])
        gray = rows(ob(BUTTON, 18, 1, 8, b'E'))
        self.assertEqual(gray[4][8:23], '#' * 15)                                    # only the text is gray
        self.assertTrue(all((x + y) % 2 == 0 for y in range(24) for x in range(32, 40) if gray[y][x] == '#'))


    def test_undo_and_help(self):
        special = lambda typ, ext, flags, text=b'x': (lambda s: s and (s.kind, s.special))(look(typ, ext, flags, 0, text))
        self.assertEqual([special(BUTTON, 18, 0x805), special(BUTTON, 18, 0x801), special(BUTTON, 31, 5), special(BUTTON, 21, 5), special(22, 21, 5, None)],
                         [('key', 'undo')] * 3 + [('key', 'help')] * 2)
        self.assertEqual([special(BUTTON, 18, 5), special(STRING, 18, 0x805), special(BUTTON, 0, 0x805), special(STRING, 21, 5)],
                         [('key', ''), None, None, None])


class Make(unittest.TestCase):
    def setUp(self):
        self.doc = Document('x.rsc', create.empty_file())

    def test_every_form(self):
        for form in extobj.FORMS:
            o = objecteditor.new_extended(form, self.doc)
            self.assertIs(extobj.form_of(o), form, form.key)
            self.assertIn(o.type, form.types)
            for typ in form.types:
                for other in extobj.forms(typ):                                      # any kind turns into any other and back
                    p = replace(o, type=typ, text=(o.text or b'Text') if typ not in (22, 27) else None)
                    q = replace(p, **extobj.with_form(p, other))
                    self.assertIs(extobj.form_of(q), other, (form.key, other.key))
                    self.assertNotIn(b'[', q.text or b'' if not other.ext else b'')
            back = replace(o, **extobj.with_form(o, extobj.NORMAL))
            self.assertEqual((back.ext_type, back.state >> 8, back.state & 0x40), (0, 0, 0))

    def test_key(self):
        form = {f.key: f for f in extobj.FORMS}
        o = objecteditor.new_object(BUTTON, self.doc)
        o = replace(o, text=b'Speichern', state=1)
        o = replace(o, **extobj.with_form(o, form['m-check']))
        self.assertEqual((o.state, o.text), (0xFF41, b'Speichern'))
        o = replace(o, **extobj.with_key(o, b'c'))
        self.assertEqual(o.state, 0x8441)
        o = replace(o, **extobj.with_form(o, form['d-key']))
        self.assertEqual((o.state, o.ext_type, o.text, o.flags & 5), (1, 18, b'Spei[chern', 5))
        self.assertIsNone(extobj.with_key(o, b'x'))
        self.assertEqual(extobj.with_key(o, b'')['text'], b'Speichern')
        o = replace(o, **extobj.with_form(o, form['m-key']))
        self.assertEqual((o.state, o.text), (0x0441, b'Speichern'))
        self.assertIsNone(extobj.with_key(replace(o, text=b'x' * 16 + b'y'), b'y'))  # too far back for MagiC


class Use(unittest.TestCase):
    def setUp(self):
        self.w = editor.MainWindow()
        self.w.resize(1200, 800)
        self.w.show()
        self.w._show(Document('x.rsc', create.empty_file()))
        self.w.create('dialog')
        self.ed = self.w.tabs.currentWidget()
        self.forms = {f.key: f for f in extobj.FORMS}

    def tearDown(self):
        self.w.set_extras('all')
        self.w.doc = None
        self.w.close()

    def add(self, key):
        self.ed.select(0)
        self.ed.add(objecteditor.new_extended(self.forms[key], self.w.doc))
        return self.ed.current

    def test_editor(self):
        w, ed = self.w, self.ed
        n = self.add('m-check')
        self.assertEqual((ed.form_box.currentData().key, ed.shortcut.text()), ('m-check', ''))
        ed.shortcut.setText('b')
        ed.shortcut.textEdited.emit('b')
        self.assertEqual((ed.state.get(n).state, ed.shortcut.text()), (0x8540, 'B'))
        ed.shortcut.setText('z')
        ed.shortcut.textEdited.emit('z')
        self.assertEqual((ed.state.get(n).state, ed.shortcut.text()), (0x8540, 'B'))         # not in the text
        ed.form_box.setCurrentIndex([f.key for f in extobj.forms(BUTTON)].index('d-radio'))
        ed.form_box.activated.emit(0)
        self.assertEqual((ed.state.get(n).ext_type, ed.state.get(n).text, ed.ext_type.value()), (18, b'Check[box', 18))
        ed.ext_type.setValue(99)
        self.assertEqual((ed.state.get(n).ext_type, ed.form_box.currentText()), (99, 'unbekannt'))
        w.undo()
        self.assertEqual(ed.form_box.currentData().key, 'd-radio')
        before = ed.canvas.image.copy()
        w.set_extras('magic')
        self.assertNotEqual(ed.canvas.image, before)
        again = Document('y.rsc', w.doc.build()).of_kind('dialog')[0].state.get(n)
        self.assertEqual((again.ext_type, again.text), (18, b'Check[box'))

    def test_group_on_top(self):
        self.add('m-check')
        self.assertNotIn('Gruppenrahmen', self.ed.notes.text())
        state = self.ed.state
        g = self.add('m-group')
        c = state.get(g - 1)
        self.ed._store(self.ed.state.with_obj(g, x=c.x, y=c.y))
        self.assertIn(f'Gruppenrahmen {g} liegt über', self.ed.notes.text())
        self.ed.select(g)
        while self.ed.a_up.isEnabled():
            self.ed.shift(-1)
        self.assertNotIn('Gruppenrahmen', self.ed.notes.text())

    def test_undo_and_help_keys(self):
        def press(key, mod=Qt.KeyboardModifier.NoModifier):
            e = QKeyEvent(QEvent.Type.ShortcutOverride, key, mod)
            e.ignore()
            app.sendEvent(view, e)
            taken = e.isAccepted()
            app.sendEvent(view, QKeyEvent(QEvent.Type.KeyPress, key, mod))
            return taken

        for undo in ('d-undo', 'd-undo31', None):
            keys = {'undo': self.add(undo), 'help': self.add('d-help')} if undo else {}
            self.ed.test_button.click()
            view, results = self.ed.test_view, []
            view.happened.connect(results.append)
            self.assertEqual(press(Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier), bool(undo))
            self.assertEqual(press(Qt.Key.Key_F1), bool(undo))
            self.assertEqual([(r.kind, r.obj) for r in results], [('exit', n) for n in keys.values()])
            self.ed.test_button.click()
            self.ed.select_several(list(keys.values()))
            if keys:
                self.ed.delete()

    def test_drawing_and_shortcuts(self):
        keys = {key: self.add(key) for key in self.forms}
        for size in SCREEN_MODES:
            for style, _ in extobj.STYLES:
                for threed in (True, False):
                    m = replace(SCREEN_MODES[size], extras=style)
                    scr = dialogs.draw(dialogs.layout(self.ed.element.tree, m), m, threed)
                    self.assertTrue(any(scr.px))
        ed = self.ed
        ed.select(keys['m-check'])
        ed.change(**extobj.with_key(ed.state.get(keys['m-check']), b'C'))
        ed.test_button.click()
        view = ed.test_view
        box = view.trial.objs[keys['m-check']]
        for on in (SELECTED, 0):
            for kind in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
                e = QKeyEvent(kind, Qt.Key.Key_C, Qt.KeyboardModifier.AltModifier, 'c')
                app.sendEvent(view, e)
                self.assertTrue(e.isAccepted())
            self.assertEqual(box.state & SELECTED, on)
        self.assertIsNone(view.trial.shortcut(b'Q'))
        corner = view.trial.objs[keys['d-corner']]
        for o in view.trial.objs.values():                                           # nothing on top of it
            o.flags |= 0x80 if o not in (corner, view.trial.objs[0]) else 0
        x, y = view.trial.place(corner)
        view._pass(view.trial.press, x + 3, y + 3)
        self.assertIn('verschieben', ed.test_result.text())
        w = view.trial
        self.assertIsInstance(w, trial.Form)


if __name__ == '__main__':
    unittest.main()
