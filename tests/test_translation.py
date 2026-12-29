# SPDX-License-Identifier: GPL-2.0-or-later
"""Table of texts: writing, what spreadsheets do to it, checks, menus, and the way through the window."""
import unittest
from dataclasses import replace
from unittest import mock

import common
import editor
import objtree
import rsc
import translation
from document import Document
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox
from translation import Row

app = QApplication.instance() or QApplication([])


def rows(doc, **translations):
    """The lines of a table; keys with “_” instead of “.”"""
    out = translation.read(translation.write(doc)[0])
    for r in out:
        r.translation = translations.get(r.key.replace('.', '_'), '')
    return out


class Table(unittest.TestCase):
    def setUp(self):
        self.doc = common.document()

    def plan(self, menus=True, repeat=False, **translations):
        return translation.plan(self.doc, rows(self.doc, **translations), menus, repeat)

    def notes(self, **translations):
        p = self.plan(**translations)
        return p.count, [(n.refused, n.what) for n in p.notes]

    def test_content(self):
        found = {r.key: r.original for r in rows(self.doc)}
        self.assertEqual(found, {
            'T0.O1': 'Hallo Welt', 'T0.O2': 'abc', 'T0.O2.M': 'Name: ________', 'T0.O3': 'Kasten', 'T0.O8': 'OK',
            'T1.O3': ' Desk ', 'T1.O4': ' File ', 'T1.O7': '  Info...', 'T1.O11': '  Open', 'T1.O12': '  Quit',
            'S0': '[1][Achtung:|Das ist ein Test.][OK|Abbruch]', 'S1': 'freier String'})

    def test_formats(self):
        """Other separators, encodings, orders of columns and languages."""
        lines = [['Original', 'Translation', 'Key', 'Room'], ['Hallo Welt', 'Größe; "neu"', 'T0.O1', '20'], ['', '', '', '']]
        for sep in ';,\t':
            text = '\r\n'.join(sep.join('"' + c.replace('"', '""') + '"' for c in l) for l in lines)
            for code in ('utf-8', 'utf-8-sig', 'utf-16', 'cp1252'):
                self.assertEqual(translation.read(text.encode(code)), [Row('T0.O1', '', 'Hallo Welt', 'Größe; "neu"')], (sep, code))
        for bad in (b'', b'a;b\n1;2\n', b'\x00\x01\x02' * 50):
            with self.assertRaises(translation.TableError):
                translation.read(bad)

    def test_round_trip(self):
        for kw in common.FORMATS:
            doc = common.document(**kw)
            before = common.content(doc.build())
            same = rows(doc)
            for r in same:
                r.translation = r.original
            p = translation.plan(doc, same)
            self.assertEqual((p.count, p.changes, p.notes, p.same), (0, [], [], 12))
            self.doc = doc
            translation.apply(doc, self.plan(T0_O1='Hello world', T0_O2_M='Nom:  ________', S0='[1][Warning:|A test.][OK|Cancel]', S1='free', T1_O4='Datei'))
            again = Document('x.rsc', doc.build())
            got = {e.key: e.raw for e in translation.entries(again)}
            self.assertEqual([got[k] for k in ('T0.O1', 'T0.O2.M', 'S0', 'S1', 'T1.O4')],
                             [b'Hello world', b'Nom:  ________', b'[1][Warning:|A test.][OK|Cancel]', b'free', b' Datei '])
            for el in doc.elements:                              # one step back for each element
                doc.undo(el)
            self.assertEqual(common.content(doc.build()), before)

    def test_checks(self):
        self.assertEqual(self.notes(S1='50 €'), (0, [(True, 'Das Zeichen „€“ gibt es auf dem Atari nicht')]))
        self.assertEqual(self.notes(T0_O2_M='Name: ___')[0], 0)
        self.assertEqual(self.notes(S0='[1][Text][OK]')[0], 0)
        self.assertEqual(self.notes(S0='[2][Text][OK|Nein]')[0], 0)
        self.assertEqual(self.notes(S0='nur Text')[0], 0)
        count, notes = self.notes(S0='[1][' + 'x' * 60 + '][OK|Nein]')
        self.assertEqual((count, [r for r, _ in notes]), (1, [False, False]))
        self.assertEqual(self.notes(T0_O8='In Ordnung'), (1, [(False, '10 Zeichen lang, Platz ist für 8')]))
        self.assertEqual(self.notes(S1='„gut“ – ja…'), (1, []))
        self.doc.edit(self.doc.of_kind('string')[0], translation.TextState(b'%d Dateien, %s'))
        self.assertEqual(self.notes(S1='%d files, %s'), (1, []))
        for bad in ('%s files, %d', '%d files'):
            self.assertEqual(self.notes(S1=bad)[1][0][1], 'Andere Platzhalter als im Original (%d %s); das Programm kann abstürzen')

    def test_typographic(self):
        p = self.plan(S1='„gut“ – ja…')
        self.assertEqual(p.changes[0][1].text, b'"gut" - ja...')

    def test_other_state(self):
        """The table is older than the resource."""
        table = rows(self.doc, T0_O1='Hello', T0_O8='Fine', S1='free', T1_O4=' Datei ')
        tree = self.doc.of_kind('dialog')[0]
        self.doc.edit(tree, objtree.delete(tree.state, 4))                          # numbers move up
        self.doc.edit(self.doc.of_kind('string')[0], translation.TextState(b'anders'))
        p = translation.plan(self.doc, table)
        self.assertEqual((p.count, [(n.key, n.refused) for n in p.notes]), (3, [('S1', True)]))
        translation.apply(self.doc, p)
        self.assertEqual([o.text for o in tree.state.objects if o.type == 26], [b'Fine'])
        p = translation.plan(self.doc, table)                                        # reading it twice does no harm
        self.assertEqual((p.count, p.same), (0, 2))

    def test_repeat(self):
        self.doc.add('string', translation.TextState(b'OK'))
        self.assertEqual(self.plan(T0_O8='Gut').count, 1)
        p = self.plan(T0_O8='Gut', repeat=True)
        self.assertEqual((p.count, p.empty), (2, 11))

    def test_extended(self):
        tree = self.doc.of_kind('dialog')[0]
        ok = tree.state.objects[-1].obj
        self.doc.edit(tree, tree.state.with_obj(ok, text=b'Laden', state=0x0040))   # MagiC: L underlined
        for text, state, notes in (('Einladen', 0x0340, 0), ('Open', 0x0040, 1)):
            p = self.plan(T0_O8=text)
            self.assertEqual((p.changes[0][1].get(ok).state, len(p.notes)), (state, notes), text)
        self.doc.edit(tree, tree.state.with_obj(ok, text=b'La[den', state=0, ext_type=18))
        for text, raw in (('Daten', b'[Daten'), ('L[oad', b'L[oad'), ('Aus', b'[Aus')):
            self.assertEqual(self.plan(T0_O8=text).changes[0][1].get(ok).text, raw)

    def test_menu(self):
        menu = self.doc.of_kind('menu')[0]
        p = self.plan(T1_O3=' Schreibtisch ', T1_O11='  Eine Datei öffnen')
        m = objtree.Menu(p.changes[0][1])
        s = m.state
        self.assertEqual([(s.get(n).x, s.get(n).w) for n in m.titles], [(0, 14), (14, 6)])
        self.assertEqual([(s.get(n).x, s.get(n).w) for n in m.boxes], [(2, 20), (16, 20)])
        self.assertEqual((s.get(2).w, s.get(11).w, s.get(12).w), (22, 20, 20))
        self.assertEqual(p.notes, [])
        plain = self.plan(menus=False, T1_O3=' Schreibtisch ').changes[0][1]
        self.assertEqual(plain.get(4).x, menu.state.get(4).x)
        wide = self.plan(T1_O7='  ' + 'x' * 30)                                      # the separator grows as well
        s = wide.changes[0][1]
        self.assertEqual((s.get(8).text, s.get(6).w), (b'-' * 33, 33))
        self.assertIn('Die Menüleiste ist', self.plan(T1_O3='x' * 80).notes[0].what)
        long = objtree.Menu(self.plan(T1_O3=' ' + 'x' * 60, T1_O11='  ' + 'y' * 25).changes[0][1])
        box = long.state.get(long.boxes[1])
        self.assertEqual(box.x + box.w, 80)

    def test_shortcuts(self):
        menu = self.doc.of_kind('menu')[0]
        state = menu.state.with_obj(11, text=b'  Open  ^O').with_obj(12, text=b'  Undo UNDO')
        self.assertEqual([objtree.shortcut(t) for t in (b'  Open ^O', b'  Open  INS ', b'  Save as', b'  ^X', b'', None)],
                         [(b'  Open', b' ', b'^O'), (b'  Open', b'  ', b'INS'), None, None, None, None])
        self.doc.edit(menu, state.with_obj(12, text=b'  End   \x07Q'))
        for text, width in (('  Ab  ^O', 12), ('  Eine Datei ^O', 18)):
            s = self.plan(T1_O11=text).changes[0][1]
            ends = [len(s.get(n).text) for n in (11, 12)]
            self.assertEqual((ends, s.get(10).w), ([width - 2] * 2, width), text)
            self.assertEqual(s.get(12).text.split(), [b'End', b'\x07Q'])

    def test_update(self):
        """Writing over a table that already has translations."""
        old = rows(self.doc, T0_O1='Hello', S1='free')
        self.doc.edit(self.doc.of_kind('string')[0], translation.TextState(b'anders'))
        data, kept = translation.write(self.doc, old)
        self.assertEqual(kept, 1)
        self.assertEqual({r.key: r.translation for r in translation.read(data) if r.translation}, {'T0.O1': 'Hello'})


class Window(unittest.TestCase):
    def test_all(self):
        w = editor.MainWindow()
        path = common.sample()
        w.load(path)
        table = path.with_suffix('.csv')
        with mock.patch.object(QFileDialog, 'getSaveFileName', return_value=(str(table.with_suffix('')), '')):
            w.write_table()
            text = table.read_bytes().decode('utf-8-sig')
            table.write_bytes(text.replace('"Hallo Welt";""', '"Hallo Welt";"Hello €"').replace('"freier String";""', '"freier String";"free"').encode())
            w.write_table()
            self.assertIn('"free"', table.read_bytes().decode('utf-8-sig'))
            w.doc.edit(w.doc.of_kind('string')[0], translation.TextState(b'anders'))
            before = table.read_bytes()
            with mock.patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Cancel) as asked:
                w.write_table()
            self.assertEqual((asked.call_count, table.read_bytes()), (1, before))
            w.doc.undo(w.doc.of_kind('string')[0])
        seen = []

        def look(dialog):
            seen.append((dialog.summary.text(), dialog.list.topLevelItemCount()))
            dialog.repeat.setChecked(True)
            return True

        with mock.patch.object(QFileDialog, 'getOpenFileName', return_value=(str(table), '')), \
                mock.patch.object(editor.TranslationDialog, 'exec', look):
            w.read_table()
        self.assertEqual(seen, [('1 Texte werden geändert. 10 sind nicht übersetzt. 1 lassen sich nicht übernehmen.', 1)])
        self.assertEqual(w.doc.of_kind('string')[0].state.text, b'free')
        self.assertTrue(w.doc.modified)
        w.doc = None
        w.close()


if __name__ == '__main__':
    unittest.main()
