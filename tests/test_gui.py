# SPDX-License-Identifier: GPL-2.0-or-later
"""User interface without a window: tree, tabs, drawing with the mouse, undo, saving."""
import unittest

import common
import rscbuild
from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QColor, QImage, QTextCursor
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

import editor
import texteditors
import theme
from document import Document
from fonts import FONT_8X16
from pixels import CLEAR

app = QApplication.instance() or QApplication([])
LEFT, RIGHT = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton


class Gui(unittest.TestCase):
    def setUp(self):
        self.w = editor.MainWindow()
        self.w.resize(1300, 850)
        self.w.show()
        self.w.load(common.sample())
        app.processEvents()

    def tearDown(self):
        self.w.doc = None
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def open(self, *key):
        self.w.open_key(key)
        app.processEvents()
        ed = self.w.current_editor()
        ed.canvas.set_zoom(10)
        return ed

    def drag(self, ed, *points, button=LEFT):
        at = lambda p: QPoint(p[0] * 10 + 5, p[1] * 10 + 5)
        QTest.mousePress(ed.canvas, button, pos=at(points[0]))
        for p in points[1:]:
            QTest.mouseMove(ed.canvas, at(p))
        QTest.mouseRelease(ed.canvas, button, pos=at(points[-1]))

    def test_tree(self):
        n = self.w.nodes
        self.assertEqual(n['category', 'dialog'].text(0), 'Dialoge (1)')
        self.assertTrue(n['category', 'cicon'].font(0).bold())
        self.assertFalse(n['category', 'cursor'].font(0).bold())
        self.assertEqual(n['category', 'cursor'].text(0), 'Mauszeiger')
        self.assertEqual(n['category', 'image'].childCount(), 2)
        for key in list(n):
            self.w.open_key(key)
            app.processEvents()

    def test_draw_lives_in_node(self):
        ed = self.open('icon', 0)
        el = ed.element
        ed.tool_actions['frect'].trigger()
        self.drag(ed, (2, 2), (6, 5))
        self.assertTrue(all(el.state.pix(0).pen_at(x, y) == 1 for x in range(2, 7) for y in range(2, 6)))
        self.assertIn('●', self.w.nodes['icon', 0].text(0))
        self.assertIn('●', self.w.nodes['file',].text(0))
        state = el.state
        self.w.close_tab(self.w.tabs.currentIndex())                    # closing loses nothing
        self.assertIsNone(self.w.current_editor())
        ed = self.open('icon', 0)
        self.assertTrue(ed.canvas.pix.same(state.pix(0)))
        self.w.undo()
        self.assertEqual(el.state, el.saved)
        self.assertNotIn('●', self.w.nodes['icon', 0].text(0))
        self.w.redo()
        self.assertTrue(self.w.save())
        self.assertEqual(Document(self.w.doc.path).of_kind('icon')[0].state, state)
        self.assertFalse(self.w.doc.modified)
        self.drag(ed, (9, 9), button=RIGHT)                             # right: transparent
        self.assertEqual(el.state.pix(0).pen_at(9, 9), CLEAR)

    def test_changed_on_disk(self):
        ed = self.open('icon', 0)
        self.drag(ed, (1, 1), button=RIGHT)
        doc = self.w.doc
        self.assertFalse(doc.changed_on_disk())
        doc.path.write_bytes(doc.data + b'x')
        self.assertTrue(doc.changed_on_disk())

    def test_provisional_tabs(self):
        self.open('icon', 0)
        ed = self.open('cicon', 0)
        self.assertEqual(self.w.tabs.count(), 2)                        # replaced
        self.drag(ed, (1, 1), button=RIGHT)
        self.open('image', 0)
        self.assertEqual(self.w.tabs.count(), 3)                        # changed: stays

    def test_select_move(self):
        ed = self.open('cicon', 0)
        c = ed.canvas
        before = c.pix.copy()
        ed.tool_actions['select'].trigger()
        self.drag(ed, (0, 0), (3, 3))
        self.assertEqual(c.sel, (0, 0, 4, 4))
        self.drag(ed, (1, 1), (11, 1))
        self.assertEqual(c.sel, (10, 0, 14, 4))
        self.assertEqual(c.pix.pen_at(0, 0), CLEAR)
        self.assertEqual(c.pix.pen_at(11, 1), before.pen_at(1, 1))
        QTest.keyClick(c, Qt.Key.Key_Left)
        self.assertEqual(c.sel, (9, 0, 13, 4))
        self.assertEqual(c.pix.pen_at(13, 2), before.pen_at(13, 2))     # the background comes back
        for _ in range(2):
            self.w.undo()
        self.assertTrue(c.pix.same(before))
        self.assertIsNone(c.floating)

    def test_levels(self):
        ed = self.open('cicon', 0)
        ed.add_level(8)
        self.assertEqual((len(ed.state.levels), ed.level), (3, 2))
        ed.toggle_selected_image()
        self.assertTrue(ed.selected)
        ed.canvas.delete_selection()
        ed.derive(1, False)
        ed.toggle_selected_image()
        self.assertFalse(ed.state.levels[2].has_selected)
        ed.delete_level()
        self.assertFalse(ed.element.modified)

    def test_clipboard_and_modes(self):
        ed = self.open('cicon', 0)
        img = QImage(4, 4, QImage.Format.Format_ARGB32)
        img.fill(QColor(250, 5, 5))
        img.setPixelColor(0, 0, QColor(0, 0, 0, 0))
        under = ed.canvas.pix.pen_at(0, 0)
        QApplication.clipboard().setImage(img)
        ed.paste()
        self.assertEqual(ed.canvas.pix.pen_at(1, 1), 1)                 # register 1 = red
        self.assertEqual(ed.canvas.pix.pen_at(0, 0), under)
        for mode in ('mask', 'data', 'both'):
            ed.set_mode(mode)
            app.processEvents()
            ed.grab()
        ed.make_mask(True)

    def test_props(self):
        ed = self.open('icon', 0)
        for text in ('G', 'Gr', 'Grö', 'Größ', 'Größe'):              # QTest cannot type umlauts
            ed.fields['text'].textEdited.emit(text)
        self.assertEqual(ed.state.props['text'], b'Gr\x94\x9ee')
        self.w.undo()
        self.assertFalse(ed.element.modified)                           # typing is one step
        ed.resize_to(48, 20)
        self.assertEqual((ed.canvas.pix.w, ed.canvas.pix.h), (48, 20))
        for key in editor.objdraw.SCREEN_MODES:
            self.w.set_screen(key)
        self.w.set_palette('falcon')
        app.processEvents()

    def text_editor(self, *key):
        self.w.open_key(key)
        app.processEvents()
        return self.w.tabs.currentWidget()

    def test_string_editor(self):
        ed = self.text_editor('string', 1)
        self.assertEqual(self.w.tabs.count(), 2)
        ed.field.setFocus()
        ed.field.moveCursor(QTextCursor.MoveOperation.End)
        QTest.keyClicks(ed.field, ' neu')
        QTest.keyClick(ed.field, Qt.Key.Key_Return)
        ed.chars.chosen.emit('ß')
        self.assertEqual(ed.state.text, b'freier String neu\r\n\x9e')
        self.assertIn('●', self.w.nodes['string', 1].text(0))
        ed.field.insertPlainText('€')                                   # does not exist on the Atari
        self.assertEqual(ed.state.text, b'freier String neu\r\n\x9e')
        self.assertEqual(ed.field.toPlainText(), 'freier String neu\u240d\u240aß')
        QTest.keyClick(ed.field, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        app.processEvents()
        self.assertEqual(ed.state.text, b'freier String')

    def test_alert_editor(self):
        ed = self.text_editor('alert', 0)
        before = ed.state
        self.assertEqual(ed.lines.toPlainText(), 'Achtung:\nDas ist ein Test.')
        ed.icon.setCurrentIndex(3)
        ed.lines.setPlainText('Eins|Zwei\n]Drei\n')
        ed.buttons[2].setText('Hilfe')
        ed.buttons[2].textEdited.emit('Hilfe')
        self.assertEqual(ed.state.text, b'[3][Eins||Zwei|]]Drei|][OK|Abbruch|Hilfe]')
        self.assertEqual(self.w.doc.res.strings[0].raw, ed.state.text)
        ed._raw('kaputt')
        self.assertFalse(ed.form.isEnabled())
        self.w.open_key(('category', 'alert'))                          # must be able to cope with it
        app.processEvents()
        self.w.doc.edit(ed.element, before)
        self.assertTrue(ed.form.isEnabled())
        self.assertFalse(ed.element.modified)

    def test_alert_split_is_lossless(self):
        for raw in (b'[1][a|b][c]', b'[0][][]', b'[9][x||y]]z|][A|B|C|D] Rest', b'[1][a][b', b'[2][a|b|c|d|e|f|g][OK]'):
            parts = texteditors.split_alert(raw)
            if parts:
                self.assertEqual(texteditors.join_alert(*parts), raw)

    def test_ted_editor(self):
        self.w.open_key(('dialog', 0))
        app.processEvents()
        view = self.w.tabs.currentWidget()
        o = next(o for o in self.w.doc.res.trees[0].objects if o.type == 29)
        view._open(view.nodes[o.index])                                 # double click on the object
        ed = self.w.tabs.currentWidget()
        self.assertIsInstance(ed, texteditors.TedEditor)
        before = ed.state
        ed.fields['template'].setText('Name: ____')
        ed.fields['template'].textEdited.emit('Name: ____')
        self.assertEqual(ed.state.template, b'Name: ____')
        self.assertIn('8', ed.notes.text())                             # validation no longer fits
        ed.fill_box.setCurrentIndex(ed.fill_box.findData('9'))
        ed._fill(0)
        self.assertEqual(ed.state.valid, b'9999')
        one = texteditors.replace(ed.state, valid=b'X')                 # the last character stays in effect: allowed
        self.assertEqual(texteditors.check_ted(one, {29}), [])
        self.assertTrue(texteditors.check_ted(texteditors.replace(one, valid=b''), {29}))
        ed.color_boxes[8].activated.emit(4)
        self.assertEqual(ed.state.color >> 8 & 15, 4)
        ed.opaque.toggle()
        ed.combos['font'].setCurrentIndex(ed.combos['font'].findData(1))
        ed.combos['font'].activated.emit(0)
        ed.font_size.setValue(12)
        self.assertEqual((ed.state.font, ed.state.fontsize), (1, 12))
        self.assertEqual(o.ted.template, b'Name: ____')                 # the dialog draws the new state
        for key in editor.objdraw.SCREEN_MODES:
            self.w.set_screen(key)
        state = ed.state
        self.assertTrue(self.w.save())
        self.assertIs(self.w.tabs.currentWidget(), ed)
        self.assertEqual(Document(self.w.doc.path).of_kind('ted')[ed.element.index].state, state)
        while ed.element.undo:
            self.w.undo()
        self.assertEqual(ed.state, before)

    def test_cursor_file(self):
        self.w.load(common.write(rscbuild.cursors().build()))
        ed = self.open('cursor', 3)
        self.assertEqual(ed.canvas.marks, [(3, 3)])
        ed.fields['xhot'].setValue(9)
        self.assertEqual(ed.canvas.marks, [(9, 3)])

    def test_zoom_wheel_and_docks(self):
        ed = self.open('icon', 0)
        ed.canvas.step_zoom(True, QPointF(50, 50))
        self.assertEqual(ed.canvas.zoom, 12)
        self.assertTrue(all(d.isVisibleTo(self.w) or k in ('levels', 'props') for k, d in self.w.docks.items()))
        self.w.open_key(('file',))
        self.assertFalse(any(d.isVisibleTo(self.w) for d in self.w.docks.values()))

    def test_font_matches_emutos(self):
        import rsc
        from PyQt6.QtGui import QPainter
        for c in range(0x21, 0x100):
            img = QImage(8, 16, QImage.Format.Format_RGB32)
            img.fill(Qt.GlobalColor.white)
            p = QPainter(img)
            p.setFont(theme.gem_font())
            p.drawText(0, FONT_8X16.top, rsc.atari_chr(c))
            p.end()
            for y in range(16):
                row = sum(0x80 >> x for x in range(8) if img.pixelColor(x, y).lightness() < 128)
                self.assertEqual(row, FONT_8X16.row(c, y), hex(c))


if __name__ == '__main__':
    unittest.main()
