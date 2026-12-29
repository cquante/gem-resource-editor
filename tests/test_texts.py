# SPDX-License-Identifier: GPL-2.0-or-later
"""Writing strings, alerts and TEDINFOs, in all three file formats."""
import unittest
from dataclasses import replace

import common
import rsc
import rscbuild
from common import FORMATS, content, document, write
from document import Document, TextState


def objects(data):
    return [(o.type, o.text, o.item is None or o.item.kind) for o in rsc.parse(data).objects]


class Texts(unittest.TestCase):
    def test_charset_is_lossless(self):
        raw = bytes(range(1, 256))
        self.assertEqual(rsc.from_edit(rsc.to_edit(raw)), raw)
        for bad in ('€', '\n', '漢'):
            with self.assertRaises(ValueError):
                rsc.from_edit(bad)

    def test_strings(self):
        for kw in FORMATS:
            for text in (b'', b'kurz', b'ein deutlich l\x84ngerer freier String als vorher', b'\x01\x02\x0d\x0a'):
                with self.subTest(kw=kw, text=text):
                    doc = document(**kw)
                    el, alert = doc.of_kind('string')[0], doc.of_kind('alert')[0]
                    doc.edit(el, TextState(text))
                    doc.edit(alert, TextState(b'[2][' + text + b'][Ja|Nein]'))
                    out = doc.build()
                    doc.verify(out)
                    self.assertEqual(objects(out), objects(doc.data))
                    images = lambda d: [e.state for e in Document(write(d)).images]
                    self.assertEqual(images(out), images(doc.data))

    def test_ted(self):
        for kw in FORMATS:
            doc = document(**kw)
            for el in doc.of_kind('ted'):
                s = el.state.with_text(text=b'Neuer Text', template=b'Feld: ____________________', valid=b'X' * 20)
                self.assertEqual((s.txtlen, s.tmplen), (21, 27))
                doc.edit(el, replace(s, font=5, just=1, color=0x2345, thickness=-3, fontid=7, fontsize=12))
            out = doc.build()
            doc.verify(out)
            self.assertEqual(objects(out), objects(doc.data))
            r = rsc.parse(out)
            t = next(o.ted for o in r.objects if o.ted)
            start = rsc.Reader(out, r.endian.startswith('Little')).l(t.offset)
            self.assertEqual(out[start:start + 21], b'Neuer Text' + bytes(11))      # buffer at full length

    def test_ted_values_only_touch_struct(self):
        doc = document()
        el = doc.of_kind('ted')[0]
        doc.edit(el, replace(el.state, thickness=2, just=2))
        out = doc.build()
        self.assertEqual(len(out), len(doc.data))
        changed = [i for i, (a, b) in enumerate(zip(out, doc.data)) if a != b]
        self.assertTrue(all(el.offset + 12 <= i < el.offset + 28 for i in changed))

    def test_lengths_follow(self):
        s = document().of_kind('ted')[0].state
        s = replace(s, text=b'abc', template=b'___', valid=b'XXX', txtlen=4, tmplen=4)
        self.assertEqual(s.with_text(template=b'N: ____').txtlen, 5)
        self.assertEqual(replace(s, txtlen=40).with_text(text=b'a').txtlen, 40)

    def test_shared_string_gets_own_copy(self):
        doc = document()
        data = bytearray(doc.data)
        at = doc.res.header['frstr']
        data[at:at + 4] = data[at + 4:at + 8]                # both free strings point to the same text
        doc = Document(write(bytes(data)))
        first, second = doc.of_kind('string')
        doc.edit(first, TextState(b'anders'))
        doc.save()
        again = Document(doc.path)
        self.assertEqual([e.state.text for e in again.of_kind('string')], [b'anders', second.state.text])

    def test_everything_at_once_and_undo_after_save(self):
        doc = document()
        before = doc.data
        for el in doc.texts:
            doc.edit(el, el.state.with_text(text=b'x' * 60) if el.kind == 'ted' else TextState(b'y' * 77))
        for el in doc.images:
            doc.edit(el, el.state.resized(el.state.w + 16, el.state.h + 1))
        doc.save()
        self.assertFalse(doc.modified)
        for el in doc.elements:
            doc.undo(el)
        doc.save()
        again = Document(doc.path)
        self.assertEqual(content(again.data), content(before))


if __name__ == '__main__':
    unittest.main()
