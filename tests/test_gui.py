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
import objecteditor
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
        self.w.set_screen('vga16')                                      # remembered from the test before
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

    def test_256_colors_in_any_dock_size(self):
        ed = self.open('cicon', 0)
        ed.add_level(8)
        dock, area = self.w.docks['colors'], ed.panels['colors']
        for height in range(150, 520, 7):                               # scroll bar appears and disappears
            for width in (290, 291, 303, 340):
                area.resize(width, height)
                app.processEvents()
        self.w.resizeDocks([dock], [330], Qt.Orientation.Vertical)
        app.processEvents()
        self.assertLessEqual(ed.swatches.rects()[-1][1].bottom(), ed.swatches.height())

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
        view.activate(o.obj)                                 # double click on the object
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

    def test_gradient(self):
        ed = self.open('cicon', 0)
        c = ed.canvas
        ed.set_mode('data')
        ed.set_pen(0, False)
        ed.set_pen(len(c.colors) - 1, True)
        self.assertFalse(ed.dither_action.isVisible())
        ed.tool_actions['select'].trigger()
        self.drag(ed, (0, 0), (15, 7))
        ed.tool_actions['gradient'].trigger()
        self.assertTrue(ed.dither_action.isVisible())
        before = c.pix.copy()
        self.drag(ed, (0, 3), (15, 3))
        self.assertEqual(c.sel, (0, 0, 16, 8))                          # the selection limits the gradient and stays
        self.assertEqual((c.pix.pen_at(0, 5, 'data'), c.pix.pen_at(15, 5, 'data')), (0, len(c.colors) - 1))
        self.assertEqual(c.pix.crop((0, 8, 32, 32)).data, before.crop((0, 8, 32, 32)).data)
        self.w.undo()
        self.assertTrue(c.pix.same(before))                             # one step
        ed.tool_actions['radial'].trigger()
        self.drag(ed, (8, 4), (8, 7), button=RIGHT)                     # right: colors swapped
        self.assertEqual(c.pix.pen_at(8, 4, 'data'), len(c.colors) - 1)
        self.drag(ed, (8, 4))                                           # no distance, no change
        self.assertEqual(len(ed.element.undo), 1)

    def window_drag(self, canvas, start, end):
        """Through the window like a real mouse, not directly to the widget."""
        win, at = self.w.windowHandle(), lambda p: canvas.mapTo(self.w, p)
        QTest.mousePress(win, LEFT, pos=at(start))
        QTest.mouseMove(win, at((start + end) / 2))
        QTest.mouseMove(win, at(end))
        QTest.mouseRelease(win, LEFT, pos=at(end))
        app.processEvents()

    def test_draw_through_window(self):
        ed = self.open('icon', 0)
        ed.set_pen(CLEAR, False)
        app.processEvents()
        self.window_drag(ed.canvas, QPoint(15, 15), QPoint(45, 15))
        self.assertEqual([ed.state.pix(0).pen_at(x, 1) for x in range(1, 5)], [CLEAR] * 4)

    def test_object_editor(self):
        self.w.open_key(('dialog', 0))
        app.processEvents()
        ed = self.w.tabs.currentWidget()
        self.assertFalse(self.w.docks['props'].isHidden())
        self.assertTrue(self.w.docks['colors'].isHidden())
        c, el = ed.canvas, ed.element
        button = next(o for o in el.tree.objects if o.type == 26)
        ed.activate(button.obj)
        center = c.frame().center()
        self.window_drag(c, center, center + QPoint(-19, -30))          # snaps to characters: -2, -2
        s = el.state.get(button.obj)
        self.assertEqual((s.x, s.y, s.w, s.h), (26, 8, 8, 1))
        self.assertEqual((button.x, button.y), (26, 8))
        corner = next(r for h, r in c.handles() if h == (1, 1)).center()
        ed.step_box.setCurrentIndex(2)
        self.window_drag(c, corner, corner + QPoint(13, 5))             # pixels: 8*8+13 = 9 characters + 5
        s = el.state.get(button.obj)
        self.assertEqual((s.w, s.h), (0x0509, 0x0501))
        QTest.keyClick(c, Qt.Key.Key_Left)
        QTest.keyClick(c, Qt.Key.Key_Left)
        self.assertEqual(el.state.get(button.obj).x, 0x0619)
        self.w.undo()
        self.assertEqual(el.state.get(button.obj).x, 26)                # both key presses are one step
        ed.text.textEdited.emit('Abbruch')
        ed.flag_boxes[2].setChecked(False)
        ed.threed.setCurrentIndex(3)
        ed.threed.activated.emit(3)
        ed.state_boxes[8].setChecked(True)
        s = el.state.get(button.obj)
        self.assertEqual((s.text, s.flags & 0x0607, s.state & 8), (b'Abbruch', 0x0605, 8))
        QTest.keyClick(c, Qt.Key.Key_Escape)
        self.assertEqual(ed.current, 0)
        root = el.state.get(0)
        ed.thick.setValue(-3)
        ed.colors[0].activated.emit(4)
        ed.type_box.setCurrentIndex(2)
        ed.type_box.activated.emit(2)
        r = el.state.get(0)
        self.assertEqual((r.type, r.spec), (27, root.spec & 0xFF00FFF0 | 0x00FD0004))
        self.window_drag(c, QPoint(3, 3) + c.frame().topLeft(), c.frame().topLeft() + QPoint(60, 60))
        self.assertEqual((el.state.get(0).x, el.state.get(0).y), (root.x, root.y))      # the root stays
        self.assertIn('●', self.w.nodes['dialog', 0].text(0))
        state = el.state
        self.assertTrue(self.w.save())
        self.assertEqual(common.plain(Document(self.w.doc.path).of_kind('dialog')[0].state), common.plain(state))
        ed.select(button.obj)
        ed.text.textEdited.emit('Nochmal')
        self.assertEqual(ed.objects()[button.obj].text, b'Nochmal')
        for key in editor.objdraw.SCREEN_MODES:
            self.w.set_screen(key)

    def test_several_objects(self):
        self.w.open_key(('dialog', 0))
        app.processEvents()
        ed = self.w.tabs.currentWidget()
        c, el, ctrl = ed.canvas, ed.element, Qt.KeyboardModifier.ControlModifier
        center = lambda n: c.to_view(c.rects[ed.objects()[n].index]).center()
        place = lambda n: ed.geometry_of(n)[:2]
        before = el.state
        QTest.mouseClick(c, LEFT, pos=center(1))
        QTest.mouseClick(c, LEFT, ctrl, center(3))
        QTest.mouseClick(c, LEFT, ctrl, center(8))
        self.assertEqual((ed.current, sorted(ed.selection())), (8, [1, 3, 8]))
        self.assertEqual({n for n, it in ed.nodes.items() if it.isSelected()}, {1, 3, 8})
        self.assertEqual((c.handles(), ed.a_up.isEnabled(), ed.name.isEnabled()), ([], False, False))
        self.assertEqual(ed.flag_boxes[1].checkState(), Qt.CheckState.PartiallyChecked)     # only the button
        self.assertEqual(el.state, before)                              # showing it changes nothing
        ed.flag_boxes[1].click()
        self.assertTrue(all(el.state.get(n).flags & 1 for n in (1, 3, 8)))
        ed.flag_boxes[1].click()
        self.assertFalse(any(el.state.get(n).flags & 1 for n in (1, 3, 8)))
        self.w.undo()
        self.w.undo()
        self.assertEqual((el.state, sorted(ed.selection())), (before, [1, 3, 8]))
        old = {n: place(n) for n in range(1, 9)}                        # dragging one takes all along
        self.window_drag(c, center(3), center(3) + QPoint(17, 16))
        self.assertEqual({n for n in old if place(n) != old[n]}, {1, 3, 8})
        self.assertTrue(all(place(n) == (old[n][0] + 16, old[n][1] + 16) for n in (1, 3, 8)))
        self.assertEqual((ed.current, len(ed.selection())), (3, 3))
        self.w.undo()
        QTest.keyClick(c, Qt.Key.Key_Up)
        QTest.keyClick(c, Qt.Key.Key_Up)
        self.assertEqual([place(n) for n in (1, 3, 8)], [(old[n][0], old[n][1] - 32) for n in (1, 3, 8)])
        self.w.undo()
        self.assertEqual(el.state, before)
        ed._move(-5000, 0)                                              # keeps the arrangement at the limit
        self.assertEqual({old[n][0] - place(n)[0] for n in (1, 3, 8)}, {old[1][0] + 127})
        self.w.undo()
        QTest.mouseClick(c, LEFT, ctrl, center(1))
        self.assertEqual(sorted(ed.selection()), [3, 8])
        QTest.mouseClick(c, LEFT, pos=center(8))
        self.assertEqual(ed.selection(), [8])
        QTest.mouseClick(c, LEFT, ctrl, c.frame().topLeft() - QPoint(40, 20))
        self.assertEqual(ed.selection(), [8])                           # never together with the root
        ed.canvas.setFocus()
        QTest.keyClick(c, Qt.Key.Key_A, ctrl)
        self.assertEqual(sorted(ed.selection()), list(range(1, 9)))
        QTest.keyClick(c, Qt.Key.Key_Escape)
        self.assertEqual(ed.selection(), [8])

    def test_rubber_band_and_outline(self):
        self.w.open_key(('dialog', 0))
        app.processEvents()
        ed = self.w.tabs.currentWidget()
        c, state = ed.canvas, ed.state
        rect = lambda n: c.to_view(c.rects[ed.objects()[n].index])
        both = rect(1).united(rect(2)).adjusted(-5, -5, 5, 5)
        self.window_drag(c, both.topLeft(), both.bottomRight())         # starts on the root
        self.assertEqual(sorted(ed.selection()), [1, 2])
        self.assertIsNone(c.band)
        QTest.mousePress(c, LEFT, Qt.KeyboardModifier.ShiftModifier, rect(3).topLeft() - QPoint(4, 4))
        QTest.mouseMove(c, rect(3).center())
        self.assertIsNotNone(c.band)
        QTest.mouseMove(c, rect(3).bottomRight() + QPoint(4, 4))
        QTest.mouseRelease(c, LEFT, Qt.KeyboardModifier.ShiftModifier, rect(3).bottomRight() + QPoint(4, 4))
        self.assertEqual(sorted(ed.selection()), [1, 2, 3])
        self.assertEqual(ed.state, state)
        view, at = ed.outline.viewport(), lambda n: ed.outline.visualItemRect(ed.nodes[n]).center()
        QTest.mouseClick(view, LEFT, pos=at(1))
        self.assertEqual(ed.selection(), [1])
        QTest.mouseClick(view, LEFT, Qt.KeyboardModifier.ShiftModifier, at(4))
        self.assertEqual((ed.current, sorted(ed.selection())), (4, [1, 2, 3, 4]))
        QTest.mouseClick(view, LEFT, Qt.KeyboardModifier.ControlModifier, at(2))
        self.assertEqual((ed.current, sorted(ed.selection())), (4, [1, 3, 4]))
        QTest.mouseClick(view, LEFT, Qt.KeyboardModifier.ControlModifier, at(0))
        self.assertEqual(sorted(ed.selection()), [1, 3, 4])
        self.assertFalse(ed.nodes[0].isSelected())
        QTest.keyClick(ed.outline, Qt.Key.Key_Down)
        self.assertEqual(len(ed.selection()), 1)

    def test_align(self):
        self.w.open_key(('dialog', 0))
        app.processEvents()
        ed = self.w.tabs.currentWidget()
        before, g = ed.state, ed.geometry_of
        edge = {'left': lambda r: r[0], 'right': lambda r: r[0] + r[2], 'top': lambda r: r[1], 'bottom': lambda r: r[1] + r[3],
                'width': lambda r: r[2], 'height': lambda r: r[3]}
        for how, value in edge.items():
            ed.select_several([1, 3, 8], 3)
            ref, others = g(3), [g(n) for n in (2, 4, 5)]
            ed.align_actions[how].trigger()
            self.assertEqual({value(g(n)) for n in (1, 3, 8)}, {value(ref)}, how)
            self.assertEqual((g(3), [g(n) for n in (2, 4, 5)]), (ref, others))
            self.w.undo()
            self.assertEqual(ed.state, before)
        ed.step_box.setCurrentIndex(2)
        ed.align('center')
        self.assertTrue(all(abs(2 * g(n)[0] + g(n)[2] - 2 * g(3)[0] - g(3)[2]) <= 1 for n in (1, 8)))
        self.w.undo()
        ed.step_box.setCurrentIndex(0)
        ed.align('middle')
        self.assertTrue(all(g(n)[1] % 16 == 0 for n in (1, 3, 8)))      # stays on characters
        self.w.undo()
        ed.align('vspace')
        self.assertEqual([g(n)[1] // 16 for n in (1, 3, 8)], [1, 6, 10])     # 7½ rows are free, half goes up or down
        self.w.undo()
        ed.select_several([1, 3])
        self.assertFalse(ed.align_actions['vspace'].isEnabled())
        ed.select(1)
        self.assertFalse(ed.align_actions['left'].isEnabled())
        ed.add(objecteditor.new_object(20, self.w.doc))                 # in different boxes: aligned on the screen
        ed.move_to(3, ed.current, 0)
        box = ed.state.parent(3)
        ed.select_several([3, 8], 8)
        ed.align('left')
        self.assertEqual(ed._origin(3)[0], ed._origin(8)[0])
        ed.select_several([box, 3, 8], 3)                               # 3 belongs to the box and moves with it
        inside = g(3)
        ed.align('top')
        self.assertEqual((ed._origin(8)[1], g(3)), (ed._origin(box)[1], inside))

    def test_structure_of_several(self):
        self.w.open_key(('dialog', 0))
        app.processEvents()
        ed, doc = self.w.tabs.currentWidget(), self.w.doc
        before, teds = ed.state, len(doc.of_kind('ted'))
        ed.select_several([1, 2, 3], 2)
        ed.duplicate()
        self.assertEqual((ed.current, sorted(ed.selection())), (10, [9, 10, 11]))
        self.assertEqual(ed.state.get(0).children, (1, 9, 2, 10, 3, 11, 4, 5, 6, 7, 8))
        self.assertEqual([ed.state.get(n + 8).y - before.get(n).y for n in (1, 2, 3)], [5, 5, 5])
        self.assertEqual(len(doc.of_kind('ted')), teds + 2)
        ed.move_to(9, 0, 0)                                              # all three to the front
        self.assertEqual(ed.state.get(0).children, (9, 10, 11, 1, 2, 3, 4, 5, 6, 7, 8))
        ed.outline.drop(ed.nodes[10], ed.nodes[2], 1)
        self.assertEqual(ed.state.get(0).children, (1, 2, 9, 10, 11, 3, 4, 5, 6, 7, 8))
        ed.move_to(9, 10, 0)                                             # not into itself
        ed.select_several([1, 10, 3], 3)
        ed.delete()
        self.assertEqual((ed.current, len(ed.state.objects)), (0, len(before.objects)))
        self.assertEqual([o.type for o in ed.state.objects[1:]], [before.get(n).type for n in (2, 4, 5, 6, 7, 8, 1, 3)])
        state = ed.state
        self.assertTrue(self.w.save())
        self.assertEqual(common.plain(Document(doc.path).of_kind('dialog')[0].state), common.plain(state))
        for _ in range(4):
            self.w.undo()
        self.assertEqual(ed.state, before)
        self.w.open_key(('menu', 1))
        ed = self.w.tabs.currentWidget()
        ed.select_several(list(ed.state.get(ed.menu().boxes[1]).children))
        self.assertEqual([a.isEnabled() for a in ed.actions_], [False] * 4)

    def test_add_and_delete_objects(self):
        self.w.open_key(('dialog', 0))
        app.processEvents()
        ed, doc = self.w.tabs.currentWidget(), self.w.doc
        el, teds = ed.element, len(doc.of_kind('ted'))
        count = len(el.state.objects)
        for entry in objecteditor.NEW_TYPES:
            if entry:
                ed.select(0)
                ed.add(objecteditor.new_object(entry[0], doc))
                self.assertEqual((ed.current, el.state.get(ed.current).type), (len(el.state.objects) - 1, entry[0]))
        self.assertEqual(len(doc.of_kind('ted')), teds + 3)
        self.assertEqual(len([k for k in self.w.nodes if k[0] == 'ted']), teds + 3)
        ed.select(0)
        for kind, typ, _ in objecteditor.IMAGE_OBJECTS:
            ed.add_image(typ, doc.of_kind(kind)[0])
            ed.select_parent()
        ed.select(2)                                                    # the G_FTEXT
        ed.duplicate()
        copy = el.state.get(ed.current)
        self.assertIsNot(copy.ref, el.state.get(2).ref)
        self.assertEqual(copy.ref.state, el.state.get(2).ref.state)
        ed.activate(ed.current)
        self.assertEqual(self.w.tabs.currentWidget().element, copy.ref)
        self.w.open_key(('dialog', 0))
        ed.canvas.setFocus()
        QTest.keyClick(ed.canvas, Qt.Key.Key_Delete)                     # its tab goes with it
        self.assertNotIn(('ted', copy.ref.index), self.w.tabs_by_key)
        box = next(o.obj for o in el.state.objects if o.type == 25)
        button = next(o for o in el.state.objects if o.text == b'OK')
        ed.outline.drop(ed.nodes[button.obj], ed.nodes[box], 0)
        self.assertEqual(el.state.parent(button.obj), box)
        self.assertEqual((el.state.get(button.obj).x, el.state.get(button.obj).y), (27, 9))     # stays in place
        ed.select(1)
        QTest.keyClick(ed.outline, Qt.Key.Key_Down, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(el.state.get(0).children[:2], (2, 1))
        self.assertNotIn('Header', ed.notes.text())
        numbers = ed.state
        doc.edit(el, objecteditor.delete(ed.state, 8))
        self.assertRegex(ed.notes.text(), r'\b1 Objekte')                # nothing else in the file is renumbered
        self.w.undo()
        self.assertEqual(ed.state, numbers)
        QTest.keyClick(ed.outline, Qt.Key.Key_Delete)
        self.assertIn('Header', ed.notes.text())
        state = el.state
        self.assertTrue(self.w.save())
        self.assertEqual(common.plain(Document(doc.path).of_kind('dialog')[0].state), common.plain(state))
        while el.undo:
            self.w.undo()
        self.assertEqual(len(el.state.objects), count)
        self.assertTrue(self.w.save())
        self.assertEqual(len(Document(doc.path).of_kind('ted')), teds)

    def test_whole_elements(self):
        w = self.w
        for kind, _ in editor.create.KINDS:
            w.open_key(('category', kind))
            w.category_view.new_button.click()
            app.processEvents()
            self.assertEqual(w.current_element().kind, kind)
        self.assertEqual(w.tabs.count(), 1 + len(editor.create.KINDS))
        w.open_key(('dialog', 0), keep=True)
        w.copy_element()
        copy = w.current_element()
        self.assertEqual(copy.index, 4)
        w.open_key(('icon', 0))                                          # still in use
        w.delete_element()
        self.assertFalse(w.current_element().gone)
        w.open_key(('dialog', 0))
        w.delete_element()
        app.processEvents()
        self.assertIsInstance(w.tabs.currentWidget(), editor.GoneView)
        self.assertTrue(w.nodes['dialog', 0].font(0).strikeOut())
        w.undo()
        app.processEvents()
        self.assertIsInstance(w.tabs.currentWidget(), editor.ObjectEditor)
        w.tree.setFocus()
        QTest.keyClick(w.tree, Qt.Key.Key_Delete)
        self.assertTrue(w.element(('dialog', 0)).gone)
        w.open_key(('dialog', 4), keep=True)
        self.assertTrue(w.save())
        app.processEvents()
        self.assertEqual((w.current_element(), copy.index), (copy, 3))    # the tab follows its element
        self.assertIs(w.tabs_by_key['dialog', 3], w.tabs.currentWidget())
        self.assertEqual({k for k in w.tabs_by_key if k not in w.nodes}, set())
        w.tabs.currentWidget().select(1)
        w.tabs.currentWidget().delete()
        self.assertIn('●', w.nodes['dialog', 3].text(0))
        for kind, _ in editor.create.KINDS:
            w.open_key(('category', kind))

    def test_names(self):
        w = self.w
        w.open_key(('string', 1), keep=True)
        w.tree.setFocus()
        w.rename_current()
        app.processEvents()
        field = w.tree.viewport().findChild(objecteditor.NameEdit)
        QTest.keyClicks(field, 'mein-text')                              # the minus is not accepted
        QTest.keyClick(field, Qt.Key.Key_Return)
        app.processEvents()
        self.assertEqual(w.current_element().name, 'meintext')
        self.assertEqual(w.nodes['string', 1].text(0), 'meintext ●')
        w.undo()
        self.assertEqual(w.current_element().name, '')
        w.redo()
        w.open_key(('dialog', 0))
        ed = w.tabs.currentWidget()
        ed.select(5)                                                     # the icon takes its name from the object
        ed.name.setText('')
        QTest.keyClicks(ed.name, 'BILDCHEN')
        self.assertEqual(ed.state.get(5).name, 'BILDCHEN')
        self.assertIn('BILDCHEN', w.nodes['icon', 0].text(0))
        self.assertIn('BILDCHEN', ed.nodes[5].text(0))
        w.open_key(('icon', 0))
        w.tree.setFocus()
        w.rename_current()
        self.assertTrue(w.save())
        target = w.doc.path.with_suffix('.h')
        ask = editor.QFileDialog.getSaveFileName
        editor.QFileDialog.getSaveFileName = lambda *a: (str(target), '')
        try:
            w.write_constants('c')
            QTest.qWait(1)
            target = target.with_suffix('.inc')
            w.write_constants('pascal')
            self.assertRegex(target.read_text(), r'BILDCHEN += +5;')
            target = target.with_suffix('.h')
        finally:
            editor.QFileDialog.getSaveFileName = ask
        self.assertRegex(target.read_text(), r'#define BILDCHEN +5 ')
        self.assertRegex(target.read_text(), r'#define meintext +1 ')

    def test_new_file(self):
        w = self.w
        w.new_file()
        self.assertTrue(w.doc.untitled and w.a_save.isEnabled())
        w.create('dialog')
        target = common.write(b'').with_name('fertig.rsc')
        ask = editor.QFileDialog.getSaveFileName
        editor.QFileDialog.getSaveFileName = lambda *a: (str(target), '')
        try:
            self.assertTrue(w.save())
        finally:
            editor.QFileDialog.getSaveFileName = ask
        self.assertFalse(w.doc.untitled or w.doc.modified)
        self.assertEqual(len(Document(target).trees), 1)

    def test_menu_structure(self):
        self.w.open_key(('menu', 1))
        app.processEvents()
        ed = self.w.tabs.currentWidget()
        find = lambda text: next(o.obj for o in ed.state.objects if o.text == text)
        ed.select(find(b'  Info...'))                                    # belongs to the AES
        self.assertFalse(ed.a_delete.isEnabled())
        ed.select(find(b'  Open'))
        ed.add_entry(b'  Save as a long name')
        ed.add_entry(None)
        ed.select(find(b'  Quit'))
        self.assertEqual(ed.state.get(ed.current).y, 3)
        ed.shift(-1)
        self.assertEqual(ed.state.get(ed.current).y, 2)
        ed.add_title()
        new = ed.state.get(ed.current)
        self.assertEqual((new.type, new.x), (32, 12))
        ed.shift(-1)
        self.assertEqual([ed.state.get(t).text for t in ed.menu().titles], [b' Desk ', new.text, b' File '])
        state = ed.state
        self.assertTrue(self.w.save())
        self.assertEqual(common.plain(Document(self.w.doc.path).of_kind('menu')[0].state), common.plain(state))
        ed.delete()
        self.assertEqual([ed.state.get(t).text for t in ed.menu().titles], [b' Desk ', b' File '])
        self.assertEqual(ed.state.get(ed.menu().titles[1]).x, 6)
        self.assertTrue(self.w.save())

    def test_menu_editor(self):
        self.w.open_key(('menu', 1))
        app.processEvents()
        ed = self.w.tabs.currentWidget()
        item = next(o for o in ed.element.tree.objects if o.text == b'  Quit')
        ed.canvas.picked.emit(item.index)
        self.assertEqual(ed.current, item.obj)
        ed.text.textEdited.emit('  Beenden   ^Q')
        self.assertTrue(self.w.save())
        self.assertEqual(Document(self.w.doc.path).of_kind('menu')[0].state.get(item.obj).text, b'  Beenden   ^Q')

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

    def test_overview_reports_a_damaged_name_file(self):
        path = common.sample()
        path.with_suffix('.def').write_bytes(bytes((0, 1, 0, 0, 0, 0, 11, 1)) + b'NAME'.ljust(10, b'\0'))
        self.w.load(path)
        view = self.w.file_view
        self.assertIn('DEF-Datei', view.warnings.text())
        self.assertFalse(view.warnings.isHidden())

    def test_large_format_is_warned_about(self):
        view = self.w.file_view
        for kw in common.FORMATS:
            self.w.load(common.sample(**kw))
            self.assertEqual('rsrc_load()' in view.warnings.text(), bool(kw.get('large')))
            self.assertEqual(view.warnings.isHidden(), view.warnings.text() == '⚠ ')


if __name__ == '__main__':
    unittest.main()
