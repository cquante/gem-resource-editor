# SPDX-License-Identifier: GPL-2.0-or-later
"""Drawing of object trees; how it has to look was compared with EmuTOS, pixel by pixel."""
import unittest

import common
import dialogs
import objdraw
from objdraw import DISABLED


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

    @staticmethod
    def places(lay):
        todo = [*lay.parts]
        while todo:
            ob, x, y = todo.pop()
            yield ob, x, y
            todo += [(c, x + c.x, y + c.y) for c in ob.children]


if __name__ == '__main__':
    unittest.main()
