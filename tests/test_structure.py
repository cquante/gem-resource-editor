# SPDX-License-Identifier: GPL-2.0-or-later
"""Adding, deleting and renumbering objects; name files follow."""
import re
import struct
import unittest
from pathlib import Path

import common
import clip
import create
import header
import namefiles
import objtree
import rsc
import rscbuild
import writer
from common import FORMATS, document
from document import Document, TextState


def name_files() -> dict[str, bytes]:
    """The objects 1, 2 and 8 of tree 0, a tree and a string, in every format that can be adapted."""
    objs = ((1, b'HALLO'), (2, b'NAME'), (8, b'OK'))
    entry = lambda i, kind, typ, name: struct.pack('>HHBB', 0, i, kind, typ) + name.ljust(10, b'\0')
    defs = [entry(0, 0, 3, b'DIALOG')] + [entry(n, 1, 0, name) for n, name in objs] + [entry(1, 0, 5, b'FREI')]
    table = struct.pack('>H', len(defs)) + b''.join(defs)
    dfn = struct.pack('<H', 5) + b''.join(
        bytes((o, 0, t, f)) + n.ljust(8, b'\0') + b'\0\0' for o, t, f, n in
        [(0, 3, 0, b'DIALOG')] + [(o, 0, 1, n) for o, n in objs] + [(1, 1, 1, b'FREI')])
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

    def test_place_of_an_empty_table(self):
        """It may be in the middle of something else, but must not end up behind the end of the file."""
        for kw in FORMATS:
            b = rscbuild.sample()
            b.frstr = []
            p = writer.Patcher(b.build(**kw))
            tree = p.res.trees[1]
            start, size = tree.root.offset, len(tree.objects) * rsc.SIZEOF_OBJECT
            p.set_header('frstr', start + size - 6)
            p.cut_objects(start, len(tree.objects))
            self.assertEqual((p.h['frstr'], p.h['nstring']), (start, 0))

    def test_no_header(self):
        for size in (36, 6084):
            with self.assertRaises(rsc.RscError):
                rsc.parse(bytes(size))

    def gaps(self, **kw) -> Document:
        """The sample; object 1 of the dialog belongs to nothing any more."""
        data = bytearray(rscbuild.sample().build(**kw))
        root = rsc.parse(bytes(data)).trees[0].root
        data[root.offset + 2:root.offset + 4] = (2).to_bytes(2, 'little' if kw.get('little') else 'big')
        return Document(common.write(bytes(data)))

    def test_copy_with_gaps_in_the_numbers(self):
        for kw in FORMATS:
            doc = self.gaps(**kw)
            el = doc.trees[0]
            self.assertEqual((el.regular, [o.obj for o in el.state.objects]), (False, [0, 2, 3, 4, 5, 6, 7, 8]))
            new = create.copy(doc, el)
            self.assertEqual([o.obj for o in new.state.objects], list(range(8)))
            self.assertEqual(new.state.get(0).children, tuple(range(1, 8)))
            look = lambda s: [(o.type, o.state, o.x, o.y, o.w, o.h, o.spec, o.text) for o in s.objects]
            self.assertEqual(look(new.state), look(el.state))
            target = Document('x.rsc', create.empty_file())
            pasted, = clip.paste(target, clip.decode(clip.encode([el])))
            self.assertEqual((look(pasted.state), objtree.shape(pasted.state)), (look(el.state), objtree.shape(new.state)))
            target.verify(target.build())
            doc.save()
            again = Document(doc.path)
            self.assertEqual(look(again.trees[2].state), look(el.state))
            self.assertEqual((again.trees[0].regular, again.trees[2].regular), (False, True))

    def test_tree_with_the_objects_of_another(self):
        """Copying it would lose them."""
        data = bytearray(rscbuild.sample().build())
        at = rsc.parse(bytes(data)).header['trindex']
        data[at + 4:at + 8] = data[at:at + 4]
        doc = Document(common.write(bytes(data)))
        self.assertEqual([create.can_copy(t) for t in doc.trees], [True, False])
        self.assertEqual([bool(clip.why_not(t)) for t in doc.trees], [False, True])
        create.copy(doc, doc.trees[0])
        doc.save()
        self.assertEqual(len(Document(doc.path).trees), 3)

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
                self.assertEqual(namefiles.patch(p, namefiles.Moves()), p.read_bytes())

    def dfn(self, *entries: tuple[int, int, int, bytes]) -> tuple[Document, Path]:
        """The sample with a DFN file next to it; entries: number, type, flag, name. The last one is cut short, as usual."""
        doc = document()
        p = doc.path.with_suffix('.dfn')
        p.write_bytes(struct.pack('<H', len(entries)) + b''.join(
            struct.pack('<HBB', n, typ, flag) + name.ljust(8, b'\0') + b'\0\0' for n, typ, flag, name in entries)[:-2])
        return Document(doc.path), p

    def entries(self, p: Path) -> list[tuple[int, int, int, bytes]]:
        data = p.read_bytes()
        return [struct.unpack_from('<HBB8s', data, 2 + 14 * i) for i in range(int.from_bytes(data[:2], 'little'))]

    def test_dfn_with_the_types_of_def(self):
        """5 and 6 for free strings and images: they are no trees, and new entries look like the others."""
        doc, p = self.dfn((0, 3, 0, b'FORM1'), (1, 2, 0, b'MENU2'), (1, 5, 0, b'STRNG2'), (0, 6, 0, b'IMAGE1'))
        self.assertEqual((doc.names.trees, doc.names.strings, doc.names.images),
                         ({0: 'FORM1', 1: 'MENU2'}, {1: 'STRNG2'}, {0: 'IMAGE1'}))
        doc.delete(doc.trees[0])                                 # the numbers of strings and images are others than those of trees
        doc.save()
        self.assertEqual(doc.name_notes, [])
        name = lambda s: s.ljust(8, b'\0')
        self.assertEqual(self.entries(p), [(0, 2, 0, name(b'MENU2')), (1, 5, 0, name(b'STRNG2')), (0, 6, 0, name(b'IMAGE1'))])
        doc.delete(doc.of_kind('alert')[0])
        doc.rename(create.create(doc, 'string'), 'NEU')
        doc.rename(create.create(doc, 'image'), 'BILD')
        doc.save()
        self.assertEqual(doc.name_notes, [])
        self.assertEqual(sorted(self.entries(p)), sorted([
            (0, 2, 0, name(b'MENU2')), (0, 5, 0, name(b'STRNG2')), (0, 6, 0, name(b'IMAGE1')),
            (1, 5, 0, name(b'NEU')), (1, 6, 0, name(b'BILD'))]))

    def test_dfn_with_panels(self):
        """Without the flag, type 1 is a tree, as in the files of Atari's own sources and of ObjectGEM."""
        doc, p = self.dfn((0, 1, 0, b'FORM1'), (1, 2, 0, b'MENU2'), (1, 1, 1, b'STRNG2'), (0, 2, 1, b'IMAGE1'))
        self.assertEqual((doc.names.trees, doc.names.strings, doc.names.images),
                         ({0: 'FORM1', 1: 'MENU2'}, {1: 'STRNG2'}, {0: 'IMAGE1'}))
        self.assertEqual([e.name for e in doc.trees[:2]], ['FORM1', 'MENU2'])
        doc.rename(doc.trees[0], 'HAUPT')
        doc.rename(create.create(doc, 'string'), 'NEU')
        doc.save()
        name = lambda s: s.ljust(8, b'\0')
        new = [n for n, text in rsc.parse_names(p).strings.items() if text == 'NEU'][0]
        self.assertEqual(doc.name_notes, [])
        self.assertEqual(self.entries(p), [(0, 1, 0, name(b'HAUPT')), (1, 2, 0, name(b'MENU2')), (1, 1, 1, name(b'STRNG2')),
                                           (0, 2, 1, name(b'IMAGE1')), (new, 1, 1, name(b'NEU'))])

    def test_dfn_with_strings_of_version_0_49(self):
        """They had no flag. Where a menu or dialog has the same number, it must be a string, and gets the flag when written."""
        doc, p = self.dfn((0, 3, 0, b'FORM1'), (1, 2, 0, b'MENU2'), (1, 1, 0, b'STRNG2'))
        self.assertEqual((doc.names.trees, doc.names.strings), ({0: 'FORM1', 1: 'MENU2'}, {1: 'STRNG2'}))
        doc.rename(doc.trees[0], 'HAUPT')
        doc.save()
        self.assertEqual((doc.name_notes, self.entries(p)[2][:3]), ([], (1, 1, 1)))

    def test_dfn_with_an_unknown_type(self):
        """Whose number it is, nobody knows: names can change, numbers cannot."""
        doc, p = self.dfn((0, 3, 0, b'FORM1'), (0, 9, 0, b'WHAT'), (1, 1, 1, b'STRNG2'))
        doc.rename(doc.trees[0], 'HAUPT')
        doc.save()
        self.assertEqual((doc.name_notes, [e[3].rstrip(b'\0') for e in self.entries(p)]), ([], [b'HAUPT', b'WHAT', b'STRNG2']))
        before = p.read_bytes()
        doc.delete(doc.trees[0])
        doc.save()
        self.assertEqual((len(doc.name_notes), p.read_bytes()), (1, before))

    def test_damaged_def(self):
        """A line feed turned into two characters moves everything behind it; what makes no sense stays as it is."""
        doc = document()
        p = doc.path.with_suffix('.rsd')
        entry = lambda n, kind, typ, name: struct.pack('>HHBB', 0, n, kind, typ) + name.ljust(10, b'\0')
        p.write_bytes(struct.pack('>H', 3) + entry(0, 0, 3, b'DIALOG') + entry(0, 11, 1, b'\0NAME') + entry(1, 0, 5, b'FREI'))
        doc = Document(doc.path)
        self.assertEqual((doc.names.trees, doc.names.strings, len(doc.names.warnings)), ({0: 'DIALOG'}, {1: 'FREI'}, 1))
        doc.rename(doc.trees[0], 'HAUPT')
        doc.save()
        self.assertEqual((doc.name_notes, rsc.parse_names(p).trees), ([], {0: 'HAUPT'}))
        before = p.read_bytes()
        self.assertIn(entry(0, 11, 1, b'\0NAME'), before)
        doc.delete(doc.trees[0])
        doc.save()
        self.assertEqual((len(doc.name_notes), p.read_bytes()), (1, before))

    def test_menu_without_a_type_in_the_name_file(self):
        """Early RCS write 0, “unknown”, for all trees: the objects tell what is a menu."""
        for typ, kinds in ((0, ['dialog', 'menu']), (3, ['dialog', 'dialog'])):
            doc = document()
            p = doc.path.with_suffix('.def')
            p.write_bytes(struct.pack('>H', 2) + b''.join(
                struct.pack('>HHBB', 0, n, 0, typ) + name.ljust(10, b'\0') for n, name in enumerate((b'FORM', b'BAR'))))
            doc = Document(doc.path)
            self.assertEqual([t.kind for t in doc.trees], kinds)
            self.assertEqual([t.name for t in doc.trees], ['FORM', 'BAR'])
            doc.delete(doc.trees[0])
            doc.save()
            self.assertEqual((doc.name_notes, rsc.parse_names(p).tree_types), ([], {0: typ}))

    def test_unknown_name_file_is_reported(self):
        doc = document()
        doc.path.with_suffix('.rsm').write_bytes(b'ResourceMaster v3.65\n#T 0@2@DIALOG@\n#O 1@28@HALLO@\n#O 8@26@OK@\n')
        doc = Document(doc.path)
        el = doc.of_kind('dialog')[0]
        doc.edit(el, objtree.delete(el.state, 1))
        doc.save()
        self.assertEqual(len(doc.name_notes), 1)


def contents(doc: Document):
    """Everything except the names, in the order of the file."""
    return ([common.plain(t.state) for t in doc.trees], [e.state for e in doc.texts if e.kind != 'ted'],
            [e.state for e in doc.images], len(doc.of_kind('ted')))


class Elements(unittest.TestCase):
    def test_new_file(self):
        doc = Document(common.write(b'').with_name('neu.rsc'), create.empty_file())
        self.assertFalse(doc.modified)
        made = [create.create(doc, kind) for kind, _ in create.KINDS]
        dialog, icon, cicon, image = made[0], made[4], made[5], made[6]
        s = dialog.state
        for typ, el in ((31, icon), (33, cicon), (23, image)):
            s = objtree.insert(s, 0, [objtree.ObjState(0, typ, 0, 0, 0, 1, 1, 4, 4, ref=el)])
        doc.edit(dialog, s)
        self.assertTrue(doc.of_kind('menu') and objtree.is_menu(made[1].state))
        doc.save()
        again = Document(doc.path)
        self.assertEqual([e.kind for e in again.trees], ['dialog', 'menu'])
        self.assertEqual(contents(again), contents(doc))
        self.assertEqual(again.res.warnings, [])

    def test_add_copy_delete(self):
        for kw in FORMATS:
            doc = document(**kw)
            before = contents(doc)
            for el in list(doc.elements):
                if create.can_copy(el):
                    create.copy(doc, el)
            for kind, _ in create.KINDS:
                create.create(doc, kind)
            doc.save()
            grown = Document(doc.path)
            self.assertEqual(contents(grown), contents(doc))
            self.assertEqual(len(grown.trees), 6)
            for d in (doc, grown):                               # with the running document and with a fresh one
                d.path = common.write(d.data)
                for el in d.trees[2:] + [e for e in d.texts if e.kind != 'ted'][2:]:
                    d.delete(el)
                for el in list(d.images):
                    d.delete(el)                                 # those in use are refused
                d.save()
                small = Document(d.path)
                self.assertEqual(contents(small), contents(d))
                self.assertEqual(contents(small)[0], before[0])
                self.assertEqual(contents(small)[1], before[1])
                self.assertEqual([(e.kind, e.index) for e in small.elements], [(e.kind, e.index) for e in d.elements])
                self.assertEqual(len(d.images), 3)               # the free image is gone, too
            self.assertLessEqual(len(doc.data), len(document(**kw).data))

    def test_delete_first_elements(self):
        for kw in FORMATS:
            doc = document(**kw)
            copies = [create.copy(doc, e) for e in list(doc.images)]
            doc.save()
            for el in [doc.trees[0]] + doc.of_kind('alert') + doc.of_kind('icon')[:1] + doc.of_kind('cicon')[:1]:
                doc.delete(el)
                self.assertTrue(el.gone)
            doc.save()
            self.assertEqual(doc.trees[0].index, 0)
            again = Document(doc.path)
            self.assertEqual(contents(again), contents(doc))
            self.assertEqual(len(again.images), len(copies) * 2 - 2)
            doc.edit(doc.of_kind('string')[0], TextState(b'immer noch bearbeitbar'))
            doc.edit(doc.trees[0], objtree.Menu(doc.trees[0].state).add_title(3, b' Neu ', b'  x')[0])
            doc.save()
            self.assertEqual(contents(Document(doc.path)), contents(doc))

    def test_color_icon_numbers_in_objects(self):
        doc = document()
        first = doc.of_kind('cicon')[0]
        second = create.copy(doc, first)
        doc.edit(second, second.state.with_props(text=b'ZWEI'))
        el = doc.of_kind('dialog')[0]
        obj = next(o.obj for o in el.state.objects if o.ref is first)
        s = objtree.delete(el.state, obj)
        doc.edit(el, objtree.insert(s, 0, [objtree.ObjState(0, 33, 0, 0, 0, 1, 1, 4, 4, ref=second)]))
        doc.save()
        doc.delete(first)
        doc.save()
        o = next(o for o in rsc.parse(doc.data).objects if o.type == 33)
        self.assertEqual((o.spec, o.item.text_raw), (0, b'ZWEI'))

    def test_restore_and_undo(self):
        doc = document()
        el, icon = doc.of_kind('dialog')[0], doc.of_kind('icon')[0]
        self.assertIn('0', doc.why_kept(icon))
        doc.delete(icon)
        self.assertFalse(icon.gone)
        teds = len(doc.of_kind('ted'))
        doc.delete(el)
        self.assertEqual(len(doc.of_kind('ted')), 0)
        doc.delete(icon)
        self.assertTrue(icon.gone)
        doc.undo(el)                                             # needs the icon again
        self.assertFalse(el.gone or icon.gone or doc.modified)
        self.assertEqual(len(doc.of_kind('ted')), teds)
        self.assertEqual(doc.build(), doc.data)
        doc.edit(el, objtree.delete(el.state, next(o.obj for o in el.state.objects if o.ref is icon)))
        doc.delete(icon)
        doc.save()
        self.assertEqual(doc.of_kind('icon'), [])
        doc.undo(el)                                             # the icon is long gone from the file
        self.assertEqual(doc.of_kind('icon'), [icon])
        doc.save()
        self.assertEqual(contents(Document(doc.path)), contents(doc))

    def test_deleting_a_new_element_leaves_nothing(self):
        doc = document()
        for kind, _ in create.KINDS:
            doc.delete(create.create(doc, kind))
        self.assertFalse(doc.modified)
        self.assertEqual(doc.build(), doc.data)

    def test_names_follow(self):
        for suffix, data in name_files().items():
            with self.subTest(suffix):
                doc = document()
                p = doc.path.with_suffix('.' + suffix)
                p.write_bytes(data)
                doc = Document(doc.path)
                doc.delete(next(e for e in doc.texts if e.index == 0 and e.kind == 'alert'))
                doc.save()
                names = rsc.parse_names(p)
                self.assertEqual((names.strings, names.trees, len(names.objects)), ({0: 'FREI'}, {0: 'DIALOG'}, 3))
                self.assertEqual([e.name for e in doc.texts if e.kind != 'ted'], ['FREI'])
                doc.delete(doc.trees[0])
                doc.save()
                names = rsc.parse_names(p)
                self.assertEqual((names.strings, names.trees, names.objects), ({0: 'FREI'}, {}, {}))
                self.assertEqual(doc.names.objects, {})


class Naming(unittest.TestCase):
    def name_all(self, doc):
        dialog = doc.of_kind('dialog')[0]
        doc.rename(dialog, 'HAUPT')
        doc.edit(dialog, dialog.state.with_obj(1, name='GRUSS').with_obj(2, name='').with_obj(3, name='NEU'))
        doc.rename(doc.of_kind('menu')[0], 'LEISTE')
        doc.rename(doc.of_kind('alert')[0], 'WARNUNG')
        doc.rename(next(e for e in doc.images if e.nameable), 'BILD')

    def test_every_format(self):
        for suffix, data in name_files().items():
            with self.subTest(suffix):
                doc = document()
                p = doc.path.with_suffix('.' + suffix)
                p.write_bytes(data)
                doc = Document(doc.path)
                before = doc.data
                self.name_all(doc)
                self.assertTrue(doc.modified)
                doc.save()
                self.assertEqual((doc.name_notes, doc.modified), ([], False))
                self.assertEqual(doc.path.read_bytes(), before)          # names do not touch the resource
                n = rsc.parse_names(p)
                self.assertEqual(n.trees, {0: 'HAUPT', 1: 'LEISTE'})
                self.assertEqual(n.objects, {(0, 1): 'GRUSS', (0, 3): 'NEU', (0, 8): 'OK'})
                self.assertEqual((n.strings, n.images), ({0: 'WARNUNG', 1: 'FREI'}, {0: 'BILD'}))
                self.assertEqual(n.tree_types[1], rsc.DEF_MENU)
                again = Document(doc.path)
                self.assertEqual([e.title for e in again.elements], [e.title for e in doc.elements])
                self.assertEqual(p.read_bytes()[-4:], data[-4:]) if suffix in ('hrd', 'rso') else None

    def test_new_name_file(self):
        doc = document()
        doc.save()
        self.assertEqual(namefiles.siblings(doc.path), [])
        self.name_all(doc)
        first = doc.trees[0]
        doc.delete(doc.of_kind('menu')[0])
        doc.save()
        names = rsc.parse_names(doc.path.with_suffix('.hrd'))
        self.assertEqual((names.trees, names.objects), ({0: 'HAUPT'}, {(0, 1): 'GRUSS', (0, 3): 'NEU'}))
        self.assertEqual(doc.names_path.suffix, '.hrd')
        doc.undo(first)
        self.assertEqual(first.state.get(1).name, '')
        doc.undo(first)
        self.assertEqual((first.name, doc.modified), ('', True))
        doc.save()
        names = rsc.parse_names(doc.path.with_suffix('.hrd'))
        self.assertEqual((names.trees, names.objects, len(names.strings)), ({}, {}, 1))

    def test_only_changed_names_reach_other_files(self):
        doc = document()
        files = name_files()
        doc.path.with_suffix('.rso').write_bytes(files['rso'])
        doc.path.with_suffix('.def').write_bytes(files['DEF'].replace(b'HALLO', b'ANDRS'))
        doc = Document(doc.path)
        doc.path.with_suffix('.def').rename(doc.path.with_suffix('.dfx'))
        doc = Document(doc.path)                                 # reads the RSO now
        doc.path.with_suffix('.dfx').rename(doc.path.with_suffix('.def'))
        doc.rename(doc.trees[0], 'EIN_LANGER_NAME')
        doc.save()
        self.assertIn('EIN_LANGER_NAME', doc.name_notes[0])
        names = rsc.parse_names(doc.path.with_suffix('.def'))
        self.assertEqual((names.trees[0], names.objects[0, 1]), ('EIN_LANG', 'ANDRS'))
        self.assertEqual(rsc.parse_names(doc.path.with_suffix('.rso')).trees[0], 'EIN_LANGER_NAME')

    def test_header(self):
        doc = document()
        self.name_all(doc)
        dialog = doc.of_kind('dialog')[0]
        doc.edit(dialog, dialog.state.with_obj(5, name='NEU').with_obj(6, name='default').with_obj(7, name='*/ x'))
        doc.save()
        target = doc.path.with_suffix('.h')
        target.write_text('/* foreign */')
        doc.rename(dialog, 'HAUPT2')
        doc.save()
        self.assertEqual(target.read_text(), '/* foreign */')            # not ours
        problems = doc.write_constants(target, 'c')
        self.assertEqual(target.with_name(target.name + '.bak').read_text(), '/* foreign */')
        self.assertEqual(len(problems), 3)
        defined = lambda: dict(line.split()[1:3] for line in target.read_text().splitlines() if line.startswith('#define'))
        self.assertEqual(defined(), {'HAUPT2': '0', 'GRUSS': '1', 'NEU': '3', 'LEISTE': '1', 'WARNUNG': '0', 'BILD': '0'})
        self.assertNotIn('*/ x', target.read_text())
        doc.edit(dialog, objtree.delete(dialog.state, 1))
        doc.save()                                               # carried along now
        self.assertEqual(defined(), {'HAUPT2': '0', 'NEU': '2', 'LEISTE': '1', 'WARNUNG': '0', 'BILD': '0'})

    def test_other_languages(self):
        doc = document()
        self.name_all(doc)
        dialog = doc.of_kind('dialog')[0]
        doc.edit(dialog, dialog.state.with_obj(4, name='Neu').with_obj(5, name='BEGIN').with_obj(6, name='Print')
                 .with_obj(7, name='D0').with_obj(8, name='_x'))
        doc.save()
        files = {}
        for key, lang in header.LANGUAGES.items():
            files[key] = doc.path.with_suffix(lang.suffix)
            doc.write_constants(files[key], key)
        self.assertEqual(header.find(doc.path), {p: k for k, p in files.items()})
        lines = lambda key: files[key].read_bytes().decode('ascii').split('\r\n')
        found = lambda key, pattern: {m[1]: int(m[2]) for line in lines(key) if (m := re.match(pattern, line))}
        rest = {'HAUPT': 0, 'GRUSS': 1, 'NEU': 3, 'LEISTE': 1, 'WARNUNG': 0, 'BILD': 0, 'Print': 6}
        pascal = found('pascal', r'  (\w+) += +(\d+);  \(\*[^*]*\*\)$')
        self.assertEqual(pascal, rest | {'D0': 7, '_x': 8})              # Neu and NEU are the same there
        self.assertEqual(lines('pascal').count('CONST'), 1)
        gfa = found('gfa', r'LET (\w+)&=(\d+) ! [^!]*$')
        self.assertEqual(gfa, {k.lower(): v for k, v in rest.items()} | {'begin': 5, 'd0': 7})
        self.assertTrue(all(line[:1] == "'" or line.startswith('LET ') for line in lines('gfa')[:-1]))
        asm = found('asm', r'(\w+) +equ (\d+) +; [^;]*$')
        self.assertEqual(asm, rest | {'Neu': 4, 'BEGIN': 5, '_x': 8})
        doc.edit(dialog, objtree.delete(dialog.state, 1))
        doc.save()                                               # all of them follow
        self.assertEqual(found('gfa', r'LET (\w+)&=(\d+)')['begin'], 4)
        self.assertEqual(found('asm', r'(\w+) +equ (\d+)')['BEGIN'], 4)
        self.assertEqual(found('pascal', r'  (\w+) += +(\d+);')['Print'], 5)
        self.assertEqual(found('c', r'#define (\w+) +(\d+)')['BEGIN'], 4)

    def test_no_names_no_block(self):
        self.assertNotIn('CONST', document().constants('pascal')[0])

    def test_header_of_version_0_6(self):
        doc = document()
        p = doc.path.with_suffix('.h')
        p.write_text('/*\n * Resource indices of test.rsc\n * Created by GEM-RSC-Editor; changes are overwritten\n */\n')
        self.assertEqual(header.find(doc.path), {p: 'c'})

    def test_save_as_takes_the_names_along(self):
        doc = document()
        doc.path.with_suffix('.rso').write_bytes(name_files()['rso'])
        doc = Document(doc.path)
        target = common.write(b'').with_name('ä neu.rsc')
        doc.save(target)
        doc.write_constants(target.with_suffix('.h'), 'c')
        self.assertEqual(Document(target).trees[0].name, 'DIALOG')


if __name__ == '__main__':
    unittest.main()
