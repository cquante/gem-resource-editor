# SPDX-License-Identifier: GPL-2.0-or-later
"""Objects drawn by the program (G_USERDEF) with their USERBLK, the bits without a name, and long input fields."""
import re
import shutil
import subprocess
import unittest
from dataclasses import replace

import common
import clip
import compare
import create
import editor
import filemap
import objecteditor
import objinfo
import objtree
import rsc
import source
from document import Document
from PyQt6.QtWidgets import QApplication
from test_source import HEADER

app = QApplication.instance() or QApplication([])
USERDEF = rsc.G_USERDEF


def with_users(*users, **kw) -> tuple[Document, object]:
    """A document whose dialog has such objects at its end, saved."""
    doc = common.document(**kw)
    el = doc.of_kind('dialog')[0]
    for user in users:
        o = replace(objecteditor.new_object(USERDEF, doc), user=user, x=1, y=1)
        doc.edit(el, objtree.insert(el.state, 0, [o]))
    doc.save()
    return doc, el


def stored(doc: Document) -> list[tuple[int, int] | None]:
    """The USERBLKs as they are in the file."""
    return [o.user for o in rsc.parse(doc.build()).objects if o.type == USERDEF]


def share(doc: Document) -> Document:
    """The same file with the second USERDEF using the USERBLK of the first."""
    a, b = [o for o in rsc.parse(doc.data).objects if o.type == USERDEF][:2]
    data = bytearray(doc.data)
    data[b.offset + 12:b.offset + 16] = data[a.offset + 12:a.offset + 16]
    doc.path.write_bytes(data)
    return Document(doc.path)


class File(unittest.TestCase):
    def test_all_formats(self):
        for kw in common.FORMATS:
            doc, el = with_users((0, 5), (0x1234, 0xFFFFFFFF), **kw)
            again = Document(doc.path)
            self.assertEqual(stored(again), [(0, 5), (0x1234, 0xFFFFFFFF)])
            size = len(doc.data)
            n = el.state.objects[-1].obj
            doc.edit(el, el.state.with_obj(n, user=(0, 7)))
            self.assertEqual(stored(doc), [(0, 5), (0, 7)])
            self.assertEqual(len(doc.build()), size)                                 # in place
            doc.edit(el, objtree.delete(el.state, n))
            self.assertEqual(len(doc.build()), size - rsc.SIZEOF_OBJECT - rsc.SIZEOF_USERBLK)
            self.assertEqual(stored(doc), [(0, 5)])

    def test_everything_gone_with_the_dialog(self):
        sizes = []
        for users in ((), ((1, 2),), ((1, 2), (3, 4))):
            doc, el = with_users(*users)
            doc.delete(el)
            data = doc.build()
            doc.verify(data)
            sizes.append(len(data))
        self.assertEqual(len(set(sizes)), 1)

    def test_shared_block(self):
        doc = share(with_users((0, 5), (0, 6))[0])
        self.assertEqual(stored(doc), [(0, 5), (0, 5)])
        el = doc.of_kind('dialog')[0]
        n = el.state.objects[-1].obj
        doc.edit(el, el.state.with_obj(n, user=(0, 9)))
        self.assertEqual(stored(doc), [(0, 5), (0, 9)])                              # the other one keeps its own
        doc.edit(el, objtree.delete(el.state, n))
        self.assertEqual(stored(doc), [(0, 5)])
        doc.edit(el, objtree.delete(el.state, n - 1))
        doc.verify(doc.build())
        self.assertEqual(stored(doc), [])

    def test_number_instead_of_a_block(self):
        for value in (0, 0xFFFFFFFF):
            doc, _ = with_users((0, 0))
            o = next(o for o in rsc.parse(doc.data).objects if o.type == USERDEF)
            data = bytearray(doc.data)
            data[o.offset + 12:o.offset + 16] = value.to_bytes(4, 'big')
            doc.path.write_bytes(data)
            doc = Document(doc.path)
            el = doc.of_kind('dialog')[0]
            self.assertIsNone(el.state.objects[-1].user)
            self.assertEqual(doc.build(), doc.data)
            doc.edit(el, el.state.with_obj(o.obj, user=(0, 3)))
            doc.save()
            self.assertEqual(stored(Document(doc.path)), [(0, 3)])
            doc.undo(el)                                                             # back to the number, after saving
            data = doc.build()
            doc.verify(data)
            self.assertEqual(next(o for o in rsc.parse(data).objects if o.type == USERDEF).spec, value)

    def test_copy_into_other_files(self):
        """Not the position it had in its old file."""
        doc, el = with_users((0, 77))
        other = common.document()
        clip._transfer(other, el.kind, el.state, {})
        create.copy(doc, el)
        for d, count in ((other, 1), (doc, 2)):
            self.assertEqual(stored(d), [(0, 77)] * count)
            d.verify(d.build())
        users = [o.spec for o in rsc.parse(doc.build()).objects if o.type == USERDEF]
        self.assertEqual(len(set(users)), 2)

    def test_compare(self):
        a, b = with_users((0, 1))[0], with_users((0, 2))[0]
        x, y = (d.of_kind('dialog')[0].state.objects[-1] for d in (a, b))
        self.assertEqual([(c.what, c.mine, c.theirs) for c in compare.object_changes(x, y, True)], [('ub_parm', '1', '2')])

    def test_source(self):
        doc, _ = with_users((0, 0x12345678))
        p = source.collect(doc)
        self.assertIn('ub_code', ' '.join(p.problems))
        data, places, at = source.binary(p)
        self.assertEqual(data[at['user0']:at['user0'] + 8].hex(), '0000000012345678')
        self.assertIn('\tdc.l\t0,$12345678\n', source.generate(doc, 'asm', 'x', 'test')[0].replace('\r', ''))
        self.assertNotRegex(source.generate(doc, 'asm', 'x', 'test')[0], r'dc\.w\t\r')
        compiler = shutil.which('gcc') or shutil.which('cc')
        if not compiler:
            self.skipTest('no C compiler')
        folder = doc.path.parent
        source.write(doc, folder / 'test.rsh', 'c')
        (folder / 'gem.h').write_text(HEADER + 'typedef struct { short (*ub_code)(void *); long ub_parm; } USERBLK;\n')
        (folder / 'main.c').write_text('#include "test.rsh"\nint main(void) { int i; test_rsc_init(); for (i = 0; ; i++) if ((test_rsc_object[i].ob_type & 255) == 24) '
                                       '{ USERBLK *u = test_rsc_object[i].ob_spec.p; printf("%d %lx", u->ub_code == 0, u->ub_parm); return test_rsc_tree[0] == 0 || test_rsc_string[0] == 0 || test_rsc_image[0] == 0; } }\n')
        run = subprocess.run([compiler, '-std=c89', '-Wall', '-Werror', '-Wno-missing-braces', '-I', str(folder), '-o', str(folder / 'main'), str(folder / 'main.c')],
                             capture_output=True, text=True)
        self.assertEqual((run.returncode, run.stderr), (0, ''))
        self.assertEqual(subprocess.run([str(folder / 'main')], capture_output=True, text=True).stdout, '1 12345678')

    def test_file_map(self):
        doc, _ = with_users((0, 0))
        labels = [s for r in filemap.build(rsc.parse(doc.data), doc.data).regions for s in r.labels]
        self.assertTrue(any(re.match('USERBLK von Objekt', s) for s in labels))


class Numbers(unittest.TestCase):
    def test_both_ways(self):
        for v in (0, 1, 0xFFFF, 0x10000, 0x7FFFFFFF, 0x80000000, 0xFFFF7FFF, 0xFFFF8000, 0xFFFFFFFF):
            self.assertEqual(objinfo.to_number(objinfo.number(v)), v)
        self.assertEqual([objinfo.to_number(s) for s in ('$1f', ' 0X1F ', '-1', '', '0x', 'x', '4294967296', '-2147483649')],
                         [31, 31, 0xFFFFFFFF, None, None, None, None, None])


class Panel(unittest.TestCase):
    def setUp(self):
        self.w = editor.MainWindow()
        self.w.load(common.sample())
        self.doc = self.w.doc
        self.el = self.doc.of_kind('dialog')[0]
        self.w.open_key(('dialog', 0))
        self.ed = self.w.tabs.currentWidget()

    def tearDown(self):
        self.w.doc = None
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def test_add_and_edit(self):
        self.ed.select(0)
        self.ed.add(objecteditor.new_object(USERDEF, self.doc))
        n = self.ed.current
        parm = self.ed.user_fields[1][1]
        self.assertFalse(parm.isHidden())
        for text in ('0', '0x', '0x1', '0x1F'):                                     # as typed
            parm.setText(text)
            parm.textEdited.emit(text)
            self.assertEqual(parm.text(), text)
        self.assertEqual(self.el.state.get(n).user, (0, 31))
        parm.editingFinished.emit()
        self.assertEqual(parm.text(), '31')
        parm.setText('abc')
        parm.textEdited.emit('abc')
        parm.editingFinished.emit()
        self.assertEqual((parm.text(), self.el.state.get(n).user), ('31', (0, 31)))
        self.ed.select(1)
        self.assertTrue(parm.isHidden())

    def test_single_bits(self):
        self.ed.select_several([1, 2])
        flags, state = self.el.state.get(1).flags, self.el.state.get(1).state
        self.ed.flag_boxes[0x8000].click()
        self.ed.state_boxes[0x0100].click()
        for n in (1, 2):
            self.assertTrue(self.el.state.get(n).flags & 0x8000 and self.el.state.get(n).state & 0x0100)
        self.ed.flag_boxes[0x8000].click()
        self.ed.state_boxes[0x0100].click()
        self.assertEqual((self.el.state.get(1).flags, self.el.state.get(1).state), (flags, state))

    def test_long_field(self):
        n = next(o.obj for o in self.el.state.objects if o.type in objecteditor.EDIT_TYPES)
        ted = self.el.state.get(n).ref
        warned = lambda: any('mehr als 80 Zeichen' in s for s in objecteditor.check_tree(
            self.el.state, self.el.tree, 'dialog', self.w.screen_mode))
        self.doc.edit(ted, ted.state.with_text(template=b'_' * 80))
        self.assertFalse(warned())
        self.doc.edit(ted, ted.state.with_text(template=b'_' * 81))
        self.assertTrue(warned())


if __name__ == '__main__':
    unittest.main()
