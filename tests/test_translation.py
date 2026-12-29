# SPDX-License-Identifier: GPL-2.0-or-later
"""Table of texts: writing, what spreadsheets do to it, checks, menus, and the way through the window."""
import unittest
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
    out = translation.read(translation.write(doc, {'English': []})[0]).column('English')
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
                table = translation.read(text.encode(code))
                self.assertEqual((table.languages, table.column('Translation')),
                                 (['Translation'], [Row('T0.O1', '', 'Hallo Welt', 'Größe; "neu"')]), (sep, code))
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

    def test_languages(self):
        """Writing over a table that already has translations; each language has its own column."""
        old = {'English': rows(self.doc, T0_O1='Hello', T0_O8='Fine', S1='free'), 'Français': rows(self.doc, T0_O1='Bonjour'), 'Dansk': []}
        tree = self.doc.of_kind('dialog')[0]
        self.doc.edit(tree, objtree.delete(tree.state, 4))                          # OK has another number now
        self.doc.edit(self.doc.of_kind('string')[0], translation.TextState(b'anders'))
        data, done, lost = translation.write(self.doc, old)
        self.assertEqual((done, lost), ({'English': 2, 'Français': 1, 'Dansk': 0}, 1))
        table = translation.read(data)
        self.assertEqual(table.languages, ['English', 'Français', 'Dansk'])
        got = {n: {r.key: r.translation for r in table.column(n) if r.translation} for n in table.languages}
        self.assertEqual(got, {'English': {'T0.O1': 'Hello', 'T0.O7': 'Fine'}, 'Français': {'T0.O1': 'Bonjour'}, 'Dansk': {}})

    def test_left_empty(self):
        """An empty cell stays empty although the same text is translated elsewhere."""
        self.doc.add('string', translation.TextState(b'OK'))
        self.assertEqual(translation.write(self.doc, {'English': rows(self.doc, T0_O8='Fine')})[1], {'English': 1})

    def test_from_resource(self):
        other = common.document()
        translation.apply(other, translation.plan(other, rows(other, T0_O1='Hello', S1='free', T1_O4=' Document ')))
        found = translation.from_resource(self.doc, other)
        self.assertEqual((len(found), {r.key: r.translation for r in found if r.translation != r.original}),
                         (12, {'T0.O1': 'Hello', 'S1': 'free', 'T1.O4': ' Document '}))
        p = translation.plan(self.doc, found)
        self.assertEqual((p.count, p.same), (3, 9))
        tree = other.of_kind('dialog')[0]
        other.edit(tree, objtree.delete(tree.state, 4))
        self.assertEqual({r.key.split('.')[0] for r in translation.from_resource(self.doc, other)}, {'T1', 'S0', 'S1'})

    def test_file_name(self):
        name = lambda file, *languages: [p.name for p in translation.targets(common.TMP / file, list(languages)).values()]
        self.assertEqual(name('QED.RSC', 'English', 'Français', 'Klingonisch', '日本'), ['QED_EN.RSC', 'QED_FR.RSC', 'QED_KL.RSC', 'QED_XX.RSC'])
        self.assertEqual(name('GEMBENCH.RSC', 'English') + name('program.rsc', 'Deutsch') + name('langer_name.rsc', 'English'),
                         ['GEMBE_EN.RSC', 'progr_de.rsc', 'langer_name_en.rsc'])
        self.assertEqual(name('ABCDE_EN.RSC', 'English', 'Englisch', 'EN'), ['ABCD_EN2.RSC', 'ABCD_EN3.RSC', 'ABCD_EN4.RSC'])
        path = common.sample()
        path.with_name('TEST_EN.RSC').touch()
        self.assertEqual(translation.targets(path, ['English'])['English'].name, 'TEST_EN.RSC')


class Window(unittest.TestCase):
    def setUp(self):
        self.w = editor.MainWindow()
        self.path = common.sample()
        self.w.load(self.path)
        self.table = self.path.with_suffix('.csv')

    def tearDown(self):
        self.w.doc = None
        self.w.close()

    def write(self, act, answer=QMessageBox.StandardButton.Cancel):
        def run(dialog):
            act(dialog)
            return dialog.usable()
        with mock.patch.object(QFileDialog, 'getSaveFileName', return_value=(str(self.table.with_suffix('')), '')), \
                mock.patch.object(QMessageBox, 'question', return_value=answer) as asked, mock.patch.object(editor.LanguagesDialog, 'exec', run):
            self.w.write_table()
        return asked.call_count

    def test_write(self):
        def first(d):
            self.assertFalse(d.usable())
            for n in ('English', ' english ', '', 'Français'):
                d.add(n)
            self.assertEqual((d.names(), d.list.topLevelItem(0).text(1)), (['English', 'Français'], '0 von 12 Texten'))
            self.assertNotIn('English', [d.language.itemText(i) for i in range(d.language.count())])
            d.list.topLevelItem(1).setText(0, 'Original')
            self.assertFalse(d.usable())
            d.list.topLevelItem(1).setText(0, 'Dansk')
        self.assertEqual(self.write(first), 0)
        self.assertEqual(translation.is_table(self.table).languages, ['English', 'Dansk'])

        other = common.document()
        translation.apply(other, translation.plan(other, rows(other, S1='free')))
        filled = common.write(other.build())

        def fill(d):
            d.list.setCurrentItem(d.list.topLevelItem(0))
            with mock.patch.object(QFileDialog, 'getOpenFileName', return_value=(str(filled), '')):
                d.fill()
            self.assertEqual([d.list.topLevelItem(i).text(1) for i in (0, 1)], ['12 von 12 Texten', '0 von 12 Texten'])
        self.write(fill)
        self.w.doc.edit(self.w.doc.of_kind('string')[0], translation.TextState(b'anders'))
        before = self.table.read_bytes()
        self.assertEqual((self.write(lambda d: None), self.table.read_bytes()), (1, before))
        self.assertEqual(self.write(lambda d: None, QMessageBox.StandardButton.Yes), 1)
        self.assertNotIn('free', self.table.read_text())

    def test_no_table(self):
        self.table.write_text('Einkaufsliste')
        self.assertEqual((self.write(lambda d: self.fail()), self.table.read_text()), (1, 'Einkaufsliste'))

    def read(self, act, answer=QMessageBox.StandardButton.Yes):
        """Texts of the questions asked and of the report."""
        def run(d):
            act(d)
            return True
        with mock.patch.object(QFileDialog, 'getOpenFileName', return_value=(str(self.table), '')), \
                mock.patch.object(QMessageBox, 'question', return_value=answer) as asked, \
                mock.patch.object(QMessageBox, 'information') as told, mock.patch.object(QMessageBox, 'warning') as warned, \
                mock.patch.object(editor.TranslationDialog, 'exec', run):
            self.w.read_table()
        return [c.args[2] for m in (asked, told, warned) for c in m.call_args_list]

    def fill_table(self):
        texts = {'English': rows(self.w.doc, T0_O1='Hello €', S1='free'), 'Français': rows(self.w.doc, S1='libre', T0_O1='Bonjour'), 'Dansk': []}
        self.table.write_bytes(translation.write(self.w.doc, texts)[0])

    def test_language_files(self):
        self.w.doc.rename(self.w.doc.of_kind('dialog')[0], 'MAIN')
        self.w.doc.save()
        self.fill_table()
        folder, before = self.path.parent, self.path.read_bytes()
        seen = []

        def look(d):
            seen.append((d.chosen(), d.language, d.list.topLevelItemCount(), [d.languages.topLevelItem(i).text(2) for i in range(3)]))
            d.languages.setCurrentItem(d.languages.topLevelItem(1))
            seen.append((d.language, d.list.topLevelItemCount()))
        told = self.read(look)
        self.assertEqual(seen, [(['English', 'Français'], 'English', 1, ['1 übersetzt, 10 fehlen, 1 abgelehnt', '2 übersetzt, 10 fehlen', '0 übersetzt, 12 fehlen']),
                                ('Français', 0)])
        self.assertEqual(told, ['test_en.rsc: 1 Texte übersetzt, 10 fehlen, 1 abgelehnt\ntest_fr.rsc: 2 Texte übersetzt, 10 fehlen'])
        self.assertEqual((self.path.read_bytes(), self.w.doc.path, self.w.doc.modified), (before, self.path, False))
        for name, text in (('test_en.rsc', b'free'), ('test_fr.rsc', b'libre')):
            doc = Document(folder / name)
            self.assertEqual((doc.of_kind('string')[0].state.text, doc.of_kind('dialog')[0].name), (text, 'MAIN'))
        self.assertFalse((folder / 'test_da.rsc').exists())

        made = (folder / 'test_en.rsc').read_bytes()                                 # there already: ask first
        (folder / 'test_en.rsc').write_bytes(b'mine')
        told = self.read(lambda d: None, QMessageBox.StandardButton.Cancel)
        self.assertEqual((len(told), (folder / 'test_en.rsc').read_bytes()), (1, b'mine'))
        self.assertIn('test_en.rsc, test_fr.rsc', told[0])
        self.assertEqual(len(self.read(lambda d: None)), 2)
        self.assertEqual((folder / 'test_en.rsc').read_bytes(), made)

    def test_unsaved(self):
        self.fill_table()
        self.w.doc.edit(self.w.doc.of_kind('alert')[0], translation.TextState(b'[1][x][OK|Abbruch]'))
        self.assertEqual(len(self.read(lambda d: None, QMessageBox.StandardButton.Cancel)), 1)
        self.assertFalse(self.path.with_name('test_en.rsc').exists())
        self.read(lambda d: None, QMessageBox.StandardButton.Save)
        self.assertEqual(Document(self.path.with_name('test_en.rsc')).of_kind('alert')[0].state.text, b'[1][x][OK|Abbruch]')

    def test_not_writable(self):
        self.fill_table()
        with mock.patch.object(Document, 'save', side_effect=OSError('voll')):
            told = self.read(lambda d: None)
        self.assertEqual(told, ['test_en.rsc: nicht geschrieben, voll\ntest_fr.rsc: nicht geschrieben, voll'])

    def test_into_open(self):
        self.fill_table()

        def act(d):
            d.languages.setCurrentItem(d.languages.topLevelItem(2))
            self.assertFalse(d.open_button.isEnabled())
            d.languages.setCurrentItem(d.languages.topLevelItem(1))
            d.open_button.click()
        self.assertEqual(self.read(act), [])
        self.assertEqual((self.w.doc.of_kind('string')[0].state.text, self.w.doc.modified), (b'libre', True))
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), ['test.csv', 'test.rsc'])


if __name__ == '__main__':
    unittest.main()
