# SPDX-License-Identifier: GPL-2.0-or-later
"""Trying out dialogs, alerts and menus."""
import unittest
from dataclasses import replace

import common
import editor
import rscbuild as b
import trial
from document import Document
from objdraw import SCREEN_MODES, SELECTED
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QKeyEvent, QMouseEvent
from PyQt6.QtWidgets import QApplication
from rsc import Tedinfo
from trial import Result, typed

app = QApplication.instance() or QApplication([])
MODE = SCREEN_MODES['vga16']
RBUTTON, LASTOB, TOUCHEXIT, HIDETREE = 0x10, 0x20, 0x40, 0x80


def form() -> trial.Form:
    r = b.RscBuilder()
    field = lambda y, text, valid, **kw: b.Node(b.G_FTEXT, 1, y, 12, 1, flags=b.EDITABLE | kw.pop('flags', 0),
                                                 spec=b.Ted(text, b'__.__', valid, txtlen=5, tmplen=6), **kw)
    r.trees = [b.Node(b.G_BOX, 0, 0, 40, 12, spec=0x00021100, children=[
        field(1, b'12', b'9'),                                                                       # 1
        field(2, b'@xxx', b'X'),                                                                     # 2
        field(3, b'', b'X', state=0x08),                                                             # 3, disabled
        b.Node(b.G_BUTTON, 1, 5, 6, 1, flags=b.SELECTABLE | RBUTTON, state=SELECTED, spec=b'A'),     # 4
        b.Node(b.G_BUTTON, 9, 5, 6, 1, flags=b.SELECTABLE | RBUTTON, spec=b'B'),                     # 5
        b.Node(b.G_BUTTON, 17, 5, 6, 1, flags=b.SELECTABLE, spec=b'C'),                              # 6
        b.Node(b.G_BUTTON, 25, 5, 6, 1, flags=b.SELECTABLE | b.EXIT, state=0x08, spec=b'D'),         # 7, disabled
        b.Node(b.G_BOXCHAR, 1, 8, 2, 1, flags=TOUCHEXIT, spec=0x41011100),                           # 8
        b.Node(b.G_BUTTON, 9, 8, 8, 1, flags=b.SELECTABLE | b.EXIT | b.DEFAULT, spec=b'OK'),         # 9
        b.Node(b.G_BOX, 30, 8, 6, 3, flags=HIDETREE, spec=0x00011100),                               # 10
    ])]
    doc = Document(common.write(r.build()))
    return trial.dialog(doc.of_kind('dialog')[0].tree, MODE, True)


class Input(unittest.TestCase):
    def test_typing(self):
        ted = Tedinfo(0, b'', b'__.__', b'9', txtlen=5, tmplen=6)

        def enter(keys, text=b'', at=0):
            for k in keys:
                text, at = typed(ted, text, at, bytes((k,)) if isinstance(k, int) else k)
            return text, at
        self.assertEqual(enter(b'12a34'), (b'1234', 4))                    # the letter is refused
        self.assertEqual(enter(b'12345'), (b'1235', 4))                    # a full field: the last character is replaced
        self.assertEqual(enter(b'1.5'), (b'1 5', 3))                       # the dot of the template jumps behind it
        self.assertEqual(enter(['left', 'backspace'], b'123', 3), (b'13', 1))
        self.assertEqual(enter(['delete'], b'123', 1), (b'13', 1))
        self.assertEqual(enter(['right', 'left', 'left', 'left', 'backspace'], b'12', 2), (b'12', 0))
        self.assertEqual(enter(['escape'], b'12', 2), (b'', 0))
        ted = replace(ted, valid=b'Fx')
        self.assertEqual(enter(b'ab'), (b'AB', 2))
        self.assertEqual(typed(replace(ted, valid=b'A'), b'', 0, b'a'), (b'', 0))         # upper case only, not converted
        for broken in (replace(ted, txtlen=0), replace(ted, valid=b''), replace(ted, template=b'')):
            typed(broken, b'', 0, b'a')

    def test_validation(self):
        for valid, good, bad in (('9', b'09', b'a '), ('A', b'AZ \x8e', b'a0\x84'), ('a', b'aZ \x84', b'0_'), ('N', b'A0 ', b'a'),
                                 ('F', b'a:?*0', b'. '), ('f', b'a0_', b':?*. '), ('P', b'.?*\\:', b' '), ('p', b'\\:a', b'.?* '),
                                 ('X', b'\x01.\n\xff', b''), ('?', b'', b'a')):
            check = lambda c: trial.check(bytes((c,)), ord(valid)) is not None
            self.assertEqual((all(map(check, good)), any(map(check, bad))), (True, False), valid)


class Dialog(unittest.TestCase):
    def setUp(self):
        self.f = form()

    def at(self, n):
        x, y = self.f.place(self.f.objs[n])
        return x + 4, y + 4

    def click(self, n):
        first = self.f.press(*self.at(n))
        second = self.f.release(*self.at(n))
        return first or second

    def chosen(self):
        return [n for n, o in self.f.objs.items() if o.state & SELECTED]

    def test_buttons(self):
        f = self.f
        self.assertIsNone(self.click(5))
        self.assertEqual(self.chosen(), [5])                               # radio buttons
        self.click(6)
        self.assertEqual(self.chosen(), [5, 6])
        self.click(6)
        self.assertEqual(self.chosen(), [5])
        self.assertIsNone(self.click(7))                                   # disabled
        f.press(*self.at(9))
        self.assertEqual(self.chosen(), [5, 9])
        f.move(*self.at(1))
        self.assertIsNone(f.release(*self.at(1)))                          # released beside it
        self.assertEqual(self.chosen(), [5])
        self.assertEqual(self.click(9), Result('exit', 9))
        self.assertEqual(self.chosen(), [5, 9])
        self.assertEqual(f.press(*self.at(8)), Result('exit', 8))          # goes on; does not wait for the release
        self.assertEqual(self.chosen(), [5])
        self.assertEqual(f.double(*self.at(8)), Result('exit', 8, True))
        self.assertIsNone(f.double(*self.at(6)))
        self.assertEqual(f.press(f.w - 1, 0), Result('beep'))
        self.assertIsNone(f.press(*self.at(10)))                           # hidden: the click goes to the box behind it
        self.assertIs(trial.find(f.objs[0], 31 * 8, 9 * 16, True), f.objs[0])

    def test_keyboard(self):
        f = self.f
        self.assertEqual((f.edit, f.index), (1, 2))
        f.key(b'3')
        self.assertEqual(f.objs[1].ted.text, b'123')
        f.key('tab')
        self.assertEqual((f.edit, f.index, f.objs[2].ted.text), (2, 0, b''))               # “@” means empty
        f.key('down')
        self.assertEqual(f.edit, 2)                                        # the third one is disabled
        f.key('up')
        self.assertEqual((f.edit, f.index), (1, 3))
        self.click(2)
        self.assertEqual(f.edit, 2)
        self.click(6)
        self.assertEqual(f.edit, 2)
        self.assertEqual(f.key('return'), Result('exit', 9))
        with_cursor = form()
        self.assertNotEqual(with_cursor.draw().px, self._without_cursor(with_cursor))
        f.key(b'x')                                                        # starts again in the first field, which takes digits
        self.assertEqual((f.edit, f.objs[1].ted.text, self.chosen()), (1, b'123', [4, 6]))

    def _without_cursor(self, f):
        f.over = f.objs[0]
        return f.draw().px


class Menu(unittest.TestCase):
    def test_menu(self):
        doc = common.document()
        m = trial.MenuBar(doc.of_kind('menu')[0].tree, MODE, True)
        desk, file = m.titles
        first, second = m.boxes
        self.assertEqual([m.number(c) for c in first.children], [m.number(first) + 1])     # no accessories
        spot = lambda o: tuple(a + 3 for a in m.place(o))
        closed = m.draw().px
        m.move(*spot(desk))
        self.assertIs(m.box, first)
        m.move(*spot(file))
        self.assertIs(m.box, second)
        self.assertEqual((desk.state, file.state), (0, SELECTED))
        self.assertNotEqual(m.draw().px, closed)
        item = second.children[1]
        m.move(*spot(item))
        self.assertEqual(item.state, SELECTED)
        self.assertEqual(m.press(*spot(item)), Result('item', m.number(item), title=m.number(file)))
        self.assertEqual((m.box, file.state, item.state), (None, SELECTED, 0))
        m.move(*spot(desk))
        self.assertEqual(file.state, 0)
        m.press(*spot(file))                                               # drag from the title to the entry
        self.assertEqual(m.release(*spot(item)).obj, m.number(item))
        item.state = 0x08
        m.move(*spot(file))
        m.move(*spot(item))
        self.assertEqual(m.press(*spot(item)).kind, 'locked')
        m.move(*spot(file))
        m.press(500, 40)
        self.assertEqual((m.box, file.state), (None, 0))
        file.state = 0x08
        m.move(*spot(file))
        self.assertIsNone(m.box)


class Window(unittest.TestCase):
    def setUp(self):
        self.w = editor.MainWindow()
        self.w.resize(1000, 700)
        self.w.show()
        self.w._show(common.document())

    def tearDown(self):
        self.w.doc = None
        self.w.close()

    def key(self, view, key, text=''):
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            app.sendEvent(view, QKeyEvent(kind, key, Qt.KeyboardModifier.NoModifier, text))

    def click(self, view, x, y):
        for kind, held in ((QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton), (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
            p = QPointF((x + .5) * view.zoom, (y + .5) * view.zoom * view.aspect)
            app.sendEvent(view, QMouseEvent(kind, p, view.mapToGlobal(p), Qt.MouseButton.LeftButton, held, Qt.KeyboardModifier.NoModifier))

    def test_dialog(self):
        w = self.w
        w.open_key(('dialog', 0), keep=True)
        ed = w.tabs.currentWidget()
        before = ed.state
        ed.select(1)
        ed.zoom_box.setCurrentIndex(1)
        ed.test_button.click()
        view = ed.test_view
        self.assertEqual((ed.testing, ed.pages.currentIndex(), ed.can_place(), ed.a_delete.isEnabled(), ed.add_button.isEnabled(),
                          ed.name.isEnabled()), (True, 1, False, False, False, False))
        self.key(view, Qt.Key.Key_D, 'd')
        self.key(view, Qt.Key.Key_Backspace)
        self.key(view, Qt.Key.Key_O, 'ö')
        self.assertEqual(view.trial.objs[2].ted.text, b'abc\x94')
        self.key(view, Qt.Key.Key_Euro if hasattr(Qt.Key, 'Key_Euro') else Qt.Key.Key_E, '€')               # not in the Atari character set
        self.click(view, *(a + 5 for a in view.trial.place(view.trial.objs[8])))
        self.assertIn('8 · „OK“', ed.test_result.text())
        self.assertIs(ed.state, before)
        self.assertFalse(w.doc.modified)
        w.set_screen('st-mid')                                             # starts again on another screen
        self.assertEqual((view.aspect, view.trial.objs[2].ted.text), (2, b'abc'))
        self.key(view, Qt.Key.Key_Return)
        self.assertIn('8 · ', ed.test_result.text())
        ed.test_button.click()
        self.assertEqual((ed.pages.currentIndex(), ed.a_delete.isEnabled(), ed.name.isEnabled(), ed.can_place()), (0, True, True, True))

    def test_menu(self):
        w = self.w
        w.open_key(('menu', 1), keep=True)
        ed = w.tabs.currentWidget()
        ed.test_button.click()
        t = ed.test_view.trial
        t.move(*(a + 3 for a in t.place(t.titles[1])))
        self.click(ed.test_view, *(a + 3 for a in t.place(t.boxes[1].children[0])))
        self.assertIn('MN_SELECTED', ed.test_result.text())
        self.assertIn('Open', ed.test_result.text())

    def test_alert(self):
        w = self.w
        w.open_key(('alert', w.doc.of_kind('alert')[0].index), keep=True)
        ed = w.tabs.currentWidget()
        ed.test_button.click()
        self.assertEqual((ed.view.isVisible(), ed.test_view.isVisible()), (False, True))
        self.key(ed.test_view, Qt.Key.Key_Return)
        self.assertIn('liefert 1: „OK“', ed.test_result.text())
        t = ed.test_view.trial
        self.click(ed.test_view, *(a + 5 for a in t.place(t.objs[max(t.objs)])))
        self.assertIn('liefert 2: „Abbruch“', ed.test_result.text())
        ed.default.setCurrentIndex(0)
        self.key(ed.test_view, Qt.Key.Key_Return)
        self.assertEqual(ed.test_result.text(), '')                        # no button answers
        ed.raw.setText('kein Alert')
        ed.raw.textEdited.emit('kein Alert')
        self.assertFalse(ed.test_view.isVisible() or ed.view.isVisible() or ed.test_button.isEnabled())


if __name__ == '__main__':
    unittest.main()
