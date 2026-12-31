# SPDX-License-Identifier: GPL-2.0-or-later
"""Drawing of object trees; how it has to look was compared with EmuTOS, pixel by pixel."""
import unittest

import common
import alerts
import create
import dialogs
import editor
import objdraw
from objdraw import DISABLED, FL3DACT, G_BOXCHAR, G_CICON, G_ICON, G_STRING, SELECTED, Drawer, Obj, Screen
from PyQt6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])


class Drawing(unittest.TestCase):
    def test_patterns_follow_the_screen(self):
        """A pattern starts at the same pixels of the screen, however much of the screen the picture shows."""
        doc = common.document()
        mode = objdraw.SCREEN_MODES['st-high']
        dialog = doc.of_kind('dialog')[0]
        box = next(o.obj for o in dialog.state.objects if o.obj and o.text)
        doc.edit(dialog, dialog.state.with_obj(box, state=DISABLED))
        lay = dialogs.layout(dialog.tree, mode, None)
        first = None
        for dx, dy in ((0, 0), (1, 0), (0, 1), (3, 2)):
            wide = dialogs.Layout(lay.parts, lay.x0 - dx, lay.y0 - dy, lay.w + dx, lay.h + dy)
            scr = dialogs.draw(wide, mode)
            rows = [bytes(scr.px[(y + dy) * scr.w + dx:(y + dy + 1) * scr.w]) for y in range(lay.h)]
            first = first or rows
            self.assertEqual(rows, first, (dx, dy))
        # the pattern leaves the pixels with an odd sum of x and y white in this text
        x, y = next((x, y) for ob, x, y in self.places(lay) if ob.key == box)
        ob = next(ob for ob, *_ in self.places(lay) if ob.key == box)
        scr = dialogs.draw(lay, mode)
        parities = {(i + j) & 1 for j in range(y, y + ob.h) for i in range(x, x + ob.w) if scr.px[(j - lay.y0) * scr.w + i - lay.x0]}
        self.assertEqual(len(parities), 1)

    def test_separators(self):
        """Four dashes or more become a line in a string that is DISABLED."""
        for n in range(1, 7):
            rows = {y for y, _ in self.ink(Obj(G_STRING, w=48, h=16, state=DISABLED, text=b'-' * n))}
            self.assertEqual(rows == {8}, n > 3, n)

    def test_background_of_icon_texts(self):
        """Atari's TOS draws it even if there is no text, but not for color icons. No width or height means two pixels."""
        def white(kind, text, w, h, look):
            mode = objdraw.SCREEN_MODES['vga16']
            scr = Screen(80, 48, mode)
            scr.fill(0, 0, 80, 48, objdraw.BLACK, objdraw.FIS_SOLID)
            state = create.image_state(kind, 16, 16).with_props(text=text, xtext=8, ytext=20, wtext=w, htext=h)
            Drawer(mode, look).draw(scr, Obj(G_ICON if kind == 'icon' else G_CICON, 0, 0, 80, 48, icon=state.item(0)))
            spots = [(i % 80, i // 80) for i, v in enumerate(scr.px) if v == objdraw.WHITE]
            return (min(x for x, _ in spots), min(y for _, y in spots), max(x for x, _ in spots) + 1, max(y for _, y in spots) + 1) if spots else None
        for look in ('tos4', ''):
            self.assertEqual(white('icon', b'', 48, 8, look), (8, 20, 56, 28))
            self.assertEqual(white('icon', b'', 0, 8, look), (7, 20, 9, 28))
            self.assertIsNone(white('cicon', b'', 48, 8, look))
        for look in ('emutos', False):
            self.assertIsNone(white('icon', b'', 48, 8, look))
        for look in ('tos4', '', 'emutos', False):
            self.assertEqual(white('icon', b'A', 48, 0, look), (8, 19, 56, 21))

    def test_text_of_3d_objects(self):
        """In indicators the text stays, in activators it is one pixel higher, or one to the right if selected."""
        def text(flags, state, **kw):
            ink = self.ink(Obj(G_BOXCHAR, 8, 8, 32, 24, flags, state, spec=0x41 << 24 | 0x1100), 12, **kw)
            return min(x for _, x in ink), min(y for y, _ in ink)
        x, y = text(0, 0)
        self.assertEqual(text(FL3DACT, 0), (x, y - 1))
        self.assertEqual(text(FL3DACT, SELECTED), (x + 1, y))
        self.assertEqual(text(FL3DACT, 0, threed='tos4'), (x - 1, y - 1))
        self.assertEqual(text(FL3DACT, SELECTED, threed='tos4'), (x, y))

    def test_alerts(self):
        """Box, icon, first line and buttons as measured in TOS 1.04, 2.06, 3.06 and 4.04."""
        def places(raw, threed, mode='st-high'):
            root = alerts.build(alerts.parse(raw), Drawer(objdraw.SCREEN_MODES[mode], threed))
            return (root.w, root.h), [(o.x, o.y, o.w, o.h) for o in root.children]
        self.assertEqual(places(b'[0][RRRR][FF]', ''), ((48, 56), [(16, 3, 32, 16), (8, 32, 24, 16)]))
        self.assertEqual(places(b'[1][RRRR][FF]', ''), ((88, 120), [(8, 16, 32, 32), (48, 3, 32, 16), (32, 96, 24, 16)]))
        self.assertEqual(places(b'[1][RRRR][FF]', '', 'st-low'), ((88, 60), [(8, 8, 32, 32), (48, 3, 32, 8), (32, 48, 24, 8)]))
        self.assertEqual(places(b'[0][A|B][FFFF|FF]', 'tos4', 'vga16'),
                         ((112, 74), [(16, 3, 8, 16), (16, 19, 8, 16), (8, 48, 40, 19), (64, 48, 40, 19)]))
        self.assertEqual(places(b'[0][RRRR][FF]', False), places(b'[0][RRRR][FF]', False, 'vga16'))
        self.assertNotEqual(places(b'[0][RRRR][FF]', False), places(b'[0][RRRR][FF]', ''))
        for n, warned in ((31, False), (32, True)):
            self.assertEqual(bool(alerts.parse(b'[1][' + b'x' * n + b'][OK]').warnings), warned)

    @staticmethod
    def ink(ob, margin=0, **kw):
        """Rows and columns of the black pixels, without the border."""
        mode = objdraw.SCREEN_MODES['st-high']
        scr = Screen(64, 48, mode)
        Drawer(mode, **kw).draw(scr, ob, ob.x, ob.y)
        return {(i // 64, i % 64) for i, v in enumerate(scr.px) if v == objdraw.BLACK and ob.x + margin <= i % 64 < ob.x + ob.w - margin
                and ob.y + (3 if margin else 0) <= i // 64 < ob.y + ob.h - (3 if margin else 0)}

    @staticmethod
    def places(lay):
        todo = [*lay.parts]
        while todo:
            ob, x, y = todo.pop()
            yield ob, x, y
            todo += [(c, x + c.x, y + c.y) for c in ob.children]


class InMenu(unittest.TestCase):
    def test_choice(self):
        w = editor.MainWindow()
        w.load(common.sample())
        el = w.doc.of_kind('dialog')[0]
        old = el.state
        n = next(o.obj for o in old.objects if o.type == G_BOXCHAR)
        w.doc.edit(el, old.with_obj(n, flags=old.get(n).flags | FL3DACT))
        w.open_key((el.kind, el.index))
        actions = {a.text(): a for m in w.menuBar().actions() for s in m.menu().actions() if s.text() == '3D-Objekte' for a in s.menu().actions()}
        self.assertEqual([a.isChecked() for a in actions.values()], [True, False, False])
        pictures = []
        for a in actions.values():
            a.trigger()
            pictures.append(bytes(w.tabs.currentWidget().canvas.image.constBits().asarray(w.tabs.currentWidget().canvas.image.sizeInBytes())))
            self.assertTrue(w.tabs.currentWidget().canvas.rects)
        self.assertEqual(len(set(pictures)), 3)
        for stored, look in (('tos4', 'tos4'), ('', ''), ('false', ''), ('true', 'emutos'), ('emutos', 'emutos')):
            w.settings.setValue('threed', stored)
            again = editor.MainWindow()
            self.assertEqual(again.threed, look)
            again.close()
        w.doc = None
        w.close()


if __name__ == '__main__':
    unittest.main()
