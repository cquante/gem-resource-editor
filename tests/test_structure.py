# SPDX-License-Identifier: GPL-2.0-or-later
"""Adding, deleting and renumbering objects; name files follow."""
import struct
import unittest

import common
import namefiles
import objtree
import rsc
from common import FORMATS, document
from document import Document


def name_files() -> dict[str, bytes]:
    """The objects 1, 2 and 8 of tree 0, a tree and a string, in every format that can be adapted."""
    objs = ((1, b'HALLO'), (2, b'NAME'), (8, b'OK'))
    entry = lambda i, kind, typ, name: struct.pack('>HHBB', 0, i, kind, typ) + name.ljust(10, b'\0')
    defs = [entry(0, 0, 3, b'DIALOG')] + [entry(n, 1, 0, name) for n, name in objs] + [entry(1, 0, 5, b'FREI')]
    table = struct.pack('>H', len(defs)) + b''.join(defs)
    dfn = struct.pack('<H', 5) + b''.join(
        bytes((o, 0, t, 0)) + n.ljust(8, b'\0') + b'\0\0' for o, t, n in
        [(0, 3, b'DIALOG')] + [(o, 0, n) for o, n in objs] + [(1, 1, b'FREI')])
    hrd = b'\0\1' + bytes(6) + b''.join(
        struct.pack('>BBHH', t, 0, tree, o) + n + b'\0' for t, tree, o, n in
        [(0, 0, 0, b'DIALOG')] + [(5, 0, o, n) for o, n in objs] + [(3, 1, 0, b'FREI')]) + b'\6\0\0\0\0\0'
    text = lambda s: bytes([len(s)]) + s
    rso = (b'RSOH' + struct.pack('>LH', 262, 1)).ljust(262, b'\0') + text(b'Datei') + b'\0'
    rso += struct.pack('>HH', 0, 3) + text(b'DIALOG') + b'\0'
    rso += b''.join(struct.pack('>H', o) + text(n) + text(b'Bemerkung') + b'\0' for o, n in objs) + b'\xff\xff'
    rso += struct.pack('>HH', 1, 5) + text(b'FREI') + b'\0' + b'\xff\xff' + b'Rest'
    return {'DEF': table[:-2], 'RSD': table, 'DFN': dfn, 'hrd': hrd, 'rso': rso}


class Structure(unittest.TestCase):
    def test_all_formats(self):
        for kw in FORMATS:
            doc = document(**kw)
            el = doc.of_kind('dialog')[0]
            s = el.state
            before = len(doc.data)
            for n in (8, 3, 2, 1):
                doc.edit(el, objtree.delete(el.state, n))
            self.assertEqual(len(doc.of_kind('ted')), 0)
            out = doc.build()
            doc.verify(out)
            self.assertLess(len(out), before - 4 * 24 - 2 * 28)          # texts and TEDINFOs are gone, too
            self.assertEqual(rsc.parse(out).header['nted'], 0)
            doc.save()
            doc.undo(el)                                                 # brings objects back as new ones
            for _ in range(3):
                doc.undo(el)
            self.assertEqual(el.state, s)
            doc.save()
            again = Document(doc.path)
            self.assertEqual(common.plain(again.of_kind('dialog')[0].state), common.plain(s))
            self.assertEqual([e.state for e in again.texts], [e.state for e in doc.texts])
            self.assertEqual([e.state for e in again.images], [e.state for e in doc.images])

    def test_last_object_flag(self):
        doc = document()
        el = doc.of_kind('dialog')[0]
        doc.edit(el, objtree.insert(el.state, 0, objtree.extract(el.state, 1)))
        self.assertEqual([o.obj for o in el.state.objects if o.flags & 0x20], [len(el.state.objects) - 1])

    def test_not_below_itself(self):
        s = document().of_kind('menu')[0].state
        self.assertIs(objtree.move(s, 1, 2, 0), s)

    def test_names_follow(self):
        for suffix, data in name_files().items():
            with self.subTest(suffix):
                doc = document()
                p = doc.path.with_suffix('.' + suffix)
                p.write_bytes(data)
                doc = Document(doc.path)
                self.assertEqual(doc.names.objects, {(0, 1): 'HALLO', (0, 2): 'NAME', (0, 8): 'OK'})
                el = doc.of_kind('dialog')[0]
                doc.edit(el, objtree.delete(el.state, 1))
                self.assertEqual(doc.names.objects, {(0, 1): 'NAME', (0, 7): 'OK'})
                doc.save()
                self.assertEqual(doc.name_notes, [])
                names = rsc.parse_names(p)
                self.assertEqual(names.objects, {(0, 1): 'NAME', (0, 7): 'OK'})
                self.assertEqual((names.trees, names.strings), ({0: 'DIALOG'}, {1: 'FREI'}))
                self.assertEqual(p.with_name(p.name + '.bak').read_bytes(), data)
                self.assertEqual(p.read_bytes()[-4:], data[-4:])
                doc.edit(el, objtree.delete(el.state, 7))
                self.assertEqual(namefiles.patch(p, {}), p.read_bytes())

    def test_unknown_name_file_is_reported(self):
        doc = document()
        doc.path.with_suffix('.rsm').write_bytes(b'ResourceMaster v3.65\n#T 0@2@DIALOG@\n#O 1@28@HALLO@\n#O 8@26@OK@\n')
        doc = Document(doc.path)
        el = doc.of_kind('dialog')[0]
        doc.edit(el, objtree.delete(el.state, 1))
        doc.save()
        self.assertEqual(len(doc.name_notes), 1)


if __name__ == '__main__':
    unittest.main()
