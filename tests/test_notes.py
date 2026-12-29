# SPDX-License-Identifier: GPL-2.0-or-later
"""Comments: storage in RSO files, following renumbered objects, constants, copying, and the panel."""
import re
import unittest

import common  # first: sets the search path
import clip
import editor
import namefiles
import objtree
import rsc
import search
from document import Document
from PyQt6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])
LONG = 'Erste Zeile\nZweite Zeile: größer als */ und { *) }\n' + 'x' * 250


def commented(**kw):
    doc = common.document(**kw)
    dialog = doc.of_kind('dialog')[0]
    doc.edit(dialog, dialog.state.with_obj(1, note='nur für Größe').with_obj(3, name='FELD', note=LONG), name='HAUPT', note='Der Dialog')
    for kind in ('string', 'alert', 'image'):
        for e in [e for e in doc.of_kind(kind) if e.nameable][:1]:
            doc.edit(e, e.state, name='MY_' + kind.upper(), note=f'zu {kind}')
    return doc, dialog


def notes_of(path):
    return rsc.parse_rso(path.read_bytes()).notes


class Notes(unittest.TestCase):
    def test_new_file(self):
        for kw in common.FORMATS:
            with self.subTest(**kw):
                doc, dialog = commented(**kw)
                self.assertTrue(dialog.modified)
                doc.save()
                self.assertEqual((doc.modified, doc.name_notes), (False, []))
                path, t = doc.path.with_suffix('.rso'), dialog.index
                data = path.read_bytes()
                self.assertEqual(int.from_bytes(data[4:8], 'big'), 330)
                self.assertEqual(namefiles.rso_checksum(data[:270] + data[278:328]), int.from_bytes(data[328:330], 'big'))
                names = rsc.parse_rso(data)
                self.assertEqual((names.trees[t], names.objects, names.warnings), ('HAUPT', {(t, 3): 'FELD'}, []))
                self.assertEqual({k: v for k, v in names.notes.items() if k[0] in ('tree', 'object')},
                                 {('tree', t, 0): 'Der Dialog', ('object', t, 1): 'nur für Größe', ('object', t, 3): LONG})
                self.assertEqual(len(names.notes), 6)
                again = Document(doc.path)                       # names from the HRD file, comments from the RSO file
                self.assertEqual(again.names_path.suffix, '.hrd')
                self.assertEqual(again.numbered_notes(), (doc.numbered_notes()[0], {}))
                self.assertFalse(again.modified)

    def test_only_a_comment(self):
        doc = common.document()
        dialog = doc.of_kind('dialog')[0]
        doc.edit(dialog, dialog.state, note='ohne\n\n  \nNamen')
        doc.save()
        self.assertEqual([p.suffix for p in namefiles.siblings(doc.path)], ['.rso'])
        self.assertEqual(notes_of(doc.path.with_suffix('.rso')), {('tree', dialog.index, 0): 'ohne\nNamen'})
        doc.edit(dialog, dialog.state, note='')
        doc.save()
        self.assertEqual((notes_of(doc.path.with_suffix('.rso')), doc.name_notes), ({}, []))

    def test_follow_objects(self):
        doc, dialog = commented()
        doc.save()
        rso = doc.path.with_suffix('.rso')
        doc.edit(dialog, objtree.delete(dialog.state, 1))
        moved = next(o for o in dialog.state.objects if o.name == 'FELD').obj
        self.assertNotEqual(moved, 3)
        doc.save()
        t = dialog.index
        self.assertEqual({k: v for k, v in notes_of(rso).items() if k[0] == 'object'}, {('object', t, moved): LONG})
        doc.delete(doc.of_kind('string')[0])
        doc.save()
        self.assertNotIn('zu string', notes_of(rso).values())
        self.assertEqual(Document(doc.path).numbered_notes(), doc.numbered_notes())

    def test_undo(self):
        doc = common.document()
        dialog = doc.of_kind('dialog')[0]
        for text in ('a', 'ab', 'abc'):
            doc.edit(dialog, dialog.state, merge='note', note=text)
        self.assertEqual((dialog.note, len(dialog.undo)), ('abc', 1))
        doc.undo(dialog)
        self.assertEqual((dialog.note, doc.modified), ('', False))
        doc.redo(dialog)
        self.assertEqual(dialog.note, 'abc')
        doc.revert(dialog)
        self.assertEqual(dialog.note, '')

    def test_clean(self):
        self.assertEqual(namefiles.clean_note('a\tb\u4e2d ß\nx\ny\nz'), 'a b? ß\nx\ny')
        self.assertEqual(len(namefiles.clean_note('x' * 300)), 250)

    def test_constants(self):
        doc, dialog = commented()
        for language, start in (('c', r'/\*'), ('pascal', r'\(\*'), ('gfa', "'"), ('asm', ';')):
            text, problems = doc.constants(language)
            self.assertEqual(problems, [])
            text.encode('ascii')
            self.assertRegex(text, r'(?i)HAUPT.*form/dialog: Der Dialog')
            self.assertRegex(text, r'(?i)MY_STRING.*free string: zu string')
            self.assertRegex(text, rf'{start} Zweite Zeile: groesser als x/ und \( x\) \)')
            self.assertLess(text.index('Erste Zeile'), re.search(r'(?i)\bfeld\b', text).start())
            self.assertNotIn('fuer Groesse', text)               # an object without a name has no constant
        doc.edit(dialog, dialog.state, note='Öffnen, ÄNDERN')
        self.assertIn(': Oeffnen, AENDERN */', doc.constants('c')[0])
        for line in doc.constants('c')[0].splitlines():
            self.assertEqual((line.count('/*'), line.count('*/')), (1, 1) if line else (0, 0))

    def test_copies(self):
        doc, dialog = commented()
        other = common.document()
        new = clip.paste(other, clip.decode(clip.encode([dialog, doc.of_kind('string')[0]])))
        self.assertEqual([e.note for e in new], ['Der Dialog', 'zu string'])
        self.assertEqual([o.note for o in new[0].state.objects], [o.note for o in dialog.state.objects])
        inside = objtree.extract(dialog.state, 0)
        self.assertEqual({o.note for o in inside}, {''})         # a duplicate is something else

    def test_search(self):
        doc, _ = commented()
        found = lambda **kw: [(h.obj, h.what) for h in search.find(doc, search.Query('größer als', **kw))]
        self.assertEqual((found(), found(names=False)), ([(3, 'note')], []))
        hits = search.find(doc, search.Query('größer als'))
        self.assertEqual(search.replace_in(doc, hits, search.Query('größer als'), 'x')[0], 0)

    def test_panel(self):
        w = editor.MainWindow()
        w.load(common.sample())
        w.resize(1360, 860)
        w.show()
        p = w.notes
        self.assertTrue(p.note.isHidden())
        dialog = w.doc.of_kind('dialog')[0]
        w.open_key(('dialog', dialog.index))
        ed = w.tabs.currentWidget()
        ed.select(1)
        w.comment_current()
        p.object_note.setPlainText('zum Objekt')
        self.assertEqual(ed.state.get(1).note, 'zum Objekt')
        ed.select(2)
        self.assertEqual((p.object_note.toPlainText(), ed.state.get(1).note), ('', 'zum Objekt'))
        p.note.setPlainText('zum Dialog\n1\n2\n3')
        self.assertEqual((dialog.note, p.note.toPlainText()), ('zum Dialog\n1\n2',) * 2)
        self.assertEqual(w.nodes['dialog', dialog.index].toolTip(0), dialog.note)
        w.undo()
        self.assertEqual((dialog.note, p.note.toPlainText()), ('', ''))
        ed.select_several([1, 2])
        self.assertTrue(p.object_note.isHidden())
        icon = w.doc.of_kind('icon')[0]
        w.open_key(('icon', icon.index))
        self.assertTrue(p.note.isHidden() and p.object_note.isHidden())
        w.doc.save()
        self.assertEqual(set(notes_of(w.doc.path.with_suffix('.rso')).values()), {'zum Objekt'})
        w.close()

    def test_foreign_comments_stay(self):
        """What is not changed is kept byte for byte, even if it is longer than ORCS allows."""
        doc = common.document()
        t = doc.of_kind('dialog')[0].index
        data = namefiles.new_rso({('tree', t, 0): ('A', 3)}, {('tree', t, 0): ('1\n2\n3\n4\n5', 3), ('object', t, 2): ('alt', 0)})
        rso = doc.path.with_suffix('.rso')
        rso.write_bytes(data)
        doc = Document(doc.path)
        dialog = doc.of_kind('dialog')[0]
        doc.edit(dialog, dialog.state.with_obj(2, note='neu'))
        doc.save()
        self.assertEqual(rso.read_bytes(), data.replace(b'\3alt', b'\3neu'))


if __name__ == '__main__':
    unittest.main()
