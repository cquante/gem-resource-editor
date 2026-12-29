# SPDX-License-Identifier: GPL-2.0-or-later
"""Writing: lose nothing, find everything again, in all three file formats."""
import os
import struct
import unittest

import common
import rsc
import rscbuild
import writer
from common import FORMATS, PAL, content, document, write
from document import Document


def flip(state):
    for i, lv in enumerate(state.levels):
        p = state.pix(i)
        p.data[5] ^= 1
        state = state.with_pix(i, False, p)
    return state


class Writer(unittest.TestCase):
    def each(self):
        for kw in FORMATS:
            for kind in ('icon', 'cicon', 'image'):
                with self.subTest(kw=kw, kind=kind):
                    doc = document(**kw)
                    yield doc, doc.of_kind(kind)[0]

    def test_untouched_is_identical(self):
        for kw in FORMATS:
            doc = document(**kw)
            self.assertEqual(doc.build(), doc.path.read_bytes())

    def test_pixels_in_place(self):
        for doc, el in self.each():
            doc.edit(el, flip(el.state))
            out = doc.build()
            doc.verify(out)
            self.assertEqual(len(out), len(doc.data))
            diff = [i for i, (a, b) in enumerate(zip(out, doc.data)) if a != b]
            self.assertEqual(len(diff), len(el.state.levels))   # exactly one byte per level

    def test_resize_grow_and_shrink(self):
        for w, h in ((48, 40), (16, 7)):
            for doc, el in self.each():
                doc.edit(el, el.state.resized(w, h))
                out = doc.build()
                doc.verify(out)
                self.assertEqual(content(out), content(doc.data))

    def test_levels(self):
        for kw in FORMATS:
            doc = document(**kw)
            el = doc.of_kind('cicon')[0]
            s = el.state.add_level(8, 1, PAL).add_level(1, 1, PAL)
            self.assertEqual([lv.planes for lv in s.levels], [1, 1, 4, 8])
            lv = s.levels[3]
            s = s.with_level(3, type(lv)(8, lv.data, lv.mask, lv.data[::-1], lv.mask))
            doc.edit(el, s)
            out = doc.build()
            doc.verify(out)
            self.assertEqual(content(out), content(doc.data))
            it = next(i for g in rsc.parse(out).groups for i in g.items if i.kind == 'cicon')
            e = '<' if kw.get('little') else '>'
            heads = [struct.unpack(e + 'H5I', h) for _, h in it.levels[1:]]
            self.assertEqual([h[5] for h in heads], [1, 1, 0])          # next_res: another level follows
            self.assertEqual([bool(h[3]) for h in heads], [False, False, True])
            doc.edit(el, el.saved)
            self.assertEqual(doc.build(), doc.data)

    def test_text_and_props(self):
        for doc, el in self.each():
            if el.kind == 'image':
                doc.edit(el, el.state.with_props(color=5))
            else:
                doc.edit(el, el.state.with_props(text=b'LANGER TEXT', fg=2, bg=3, char=66, xtext=-4))
            out = doc.build()
            doc.verify(out)
            self.assertEqual(content(out), content(doc.data))

    def test_shared_mask_gets_own_copy(self):
        b = rscbuild.RscBuilder()
        for i in range(2):
            b.iconblk(rscbuild.Iconblk(rscbuild.pattern(128, i), b'\xff' * 128, b'I%d' % i))
        b.trees = [rscbuild.Node(20, 0, 0, 20, 10, children=[
            rscbuild.Node(31, 0, 0, 4, 4, spec=('iconblk', i)) for i in range(2)])]
        data = bytearray(b.build())
        base = struct.unpack_from('>H', data, 6)[0]
        data[base + 34:base + 38] = data[base:base + 4]                  # both to the same mask
        doc = Document(write(bytes(data)))
        first, second = doc.of_kind('icon')
        p = first.state.pix(0)
        p.mask[0] = 0
        doc.edit(first, first.state.with_pix(0, False, p))
        doc.verify(doc.build())                                          # the second one stayed unchanged
        doc.edit(first, first.state.resized(48, 48))
        doc.verify(doc.build())

    def test_limit_64k(self):
        doc = document()
        el = doc.of_kind('icon')[0]
        doc.edit(el, el.state.resized(1024, 512))
        with self.assertRaises(writer.WriteError):
            doc.save()
        self.assertEqual(doc.path.read_bytes(), doc.data)                # file untouched
        doc = document(large=True)
        el = doc.of_kind('icon')[0]
        doc.edit(el, el.state.resized(1024, 512))
        doc.verify(doc.build())

    def test_cursor(self):
        doc = Document(write(rscbuild.cursors().build()))
        self.assertEqual(len(doc.of_kind('cursor')), 8)
        el = doc.of_kind('cursor')[2]
        doc.edit(el, flip(el.state).with_props(xhot=7, yhot=3, mask_color=2))
        doc.save()
        s = Document(doc.path).of_kind('cursor')[2].state
        self.assertEqual((s.props['xhot'], s.props['yhot'], s.props['mask_color']), (7, 3, 2))
        self.assertEqual(s, el.state)

    def test_save_backup_and_undo(self):
        doc = document()
        os.chmod(doc.path, 0o640)
        before = doc.data
        el = doc.of_kind('icon')[0]
        doc.edit(el, el.state.resized(48, 32))
        self.assertEqual(doc.save().read_bytes(), before)
        self.assertEqual(doc.path.stat().st_mode & 0o777, 0o640)
        self.assertFalse(doc.modified)
        self.assertIsNone(doc.save())                                    # back up the original only once
        doc.undo(el)
        self.assertTrue(doc.modified)
        doc.save()
        again = Document(doc.path)
        self.assertEqual(again.of_kind('icon')[0].state.w, 32)
        self.assertEqual(content(again.data), content(before))
        self.assertEqual(sorted(p.name for p in doc.path.parent.iterdir()), ['test.rsc', 'test.rsc.bak'])


if __name__ == '__main__':
    unittest.main()
