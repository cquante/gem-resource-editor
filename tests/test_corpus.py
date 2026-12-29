# SPDX-License-Identifier: GPL-2.0-or-later
"""Real RSC files from $RSC_CORPUS: change and cross-check, in memory only, spread over several processes."""
import hashlib
import os
import random
import traceback
import unittest
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import common
import create
import namefiles
import objtree
import rsc
from document import Document, TextState
from writer import WriteError


def check(path: str) -> str:
    """Empty if everything is right, otherwise the complaint."""
    try:
        doc = Document(path)
    except rsc.RscError:
        return ''
    data = doc.data
    if doc.build() != data:
        return 'unverändert nicht identisch'
    before = common.content(data)
    for what in ('pixel', 'resize', 'level'):
        doc = Document(path)
        els = [e for e in doc.images if e.state is not None]
        for e in random.Random(1).sample(els, min(4, len(els))):
            s, solid = e.state, all(lv.editable for lv in e.state.levels)
            if what == 'pixel':
                for i, lv in enumerate(s.levels):
                    if lv.editable:
                        p = s.pix(i)
                        p.data[3] ^= 1
                        s = s.with_pix(i, False, p)
            elif what == 'resize' and e.kind != 'cursor' and solid:
                s = s.resized(s.w + 16, s.h + 3)
            elif what == 'level' and e.kind == 'cicon' and solid and not any(lv.planes == 2 for lv in s.levels):
                s = s.add_level(2, len(s.levels) - 1, common.PAL)
            doc.edit(e, s)
        try:
            out = doc.build()
            doc.verify(out)
            if common.content(out) != before:
                return f'{what}: übriger Inhalt verändert'
        except WriteError as e:
            if '64 KB' not in str(e):
                return f'{what}: {e}'
        except Exception as e:
            return f'{what}: {e!r}'
    # texts: all other texts and all images must stay (checked by verify)
    for grow in (True, False):
        doc = Document(path)
        els = [e for e in doc.texts if e.state is not None]
        for e in random.Random(2).sample(els, min(8, len(els))):
            text = e.state.text + b' und noch mehr' if grow else e.state.text[:1]
            doc.edit(e, e.state.with_text(text=text) if e.kind == 'ted' else TextState(text))
        try:
            out = doc.build()
            doc.verify(out)
            shape = lambda d: [(o.type, o.next, o.head, o.tail, o.x, o.y, o.w, o.h, o.text, o.flags, o.state)
                               for o in rsc.parse(d).objects]
            if shape(out) != shape(data):
                return 'Text: Objekte verändert'
        except WriteError as e:
            if '64 KB' not in str(e):
                return f'Text: {e}'
        except Exception as e:
            return f'Text: {e!r}'
    doc, count = Document(path), 0
    for e in doc.trees:
        for o in random.Random(3).sample(e.state.objects, min(3, len(e.state.objects))) if e.state else ():
            ch = {'x': (o.x + 1) & 0xFFFF, 'state': o.state ^ 1}
            if o.text is not None and count < 12:
                count += 1
                ch['text'] = o.text + b' mehr'
            if o.spec is not None:
                ch['spec'] = o.spec ^ 0x10
            doc.edit(e, e.state.with_obj(o.obj, **ch))
    try:
        doc.verify(doc.build())
    except WriteError as e:
        if '64 KB' not in str(e):
            return f'Objekte: {e}'
    except Exception as e:
        return f'Objekte: {e!r}'
    return check_structure(path)


def check_structure(path: str) -> str:
    """Delete, copy, move and renumber objects; name files must follow."""
    rnd = random.Random(4)
    for what in ('kopieren', 'löschen', 'mischen'):
        doc = Document(path)
        for e in rnd.sample(doc.trees, min(12, len(doc.trees))):
            if not e.regular or len(e.state.objects) < 4:
                continue
            for _ in range(3):
                s = e.state
                n = rnd.randrange(1, len(s.objects))
                if any(s.get(i).flags & rsc.INDIRECT for i in s.subtree(n)):
                    continue
                if what == 'löschen' or what == 'mischen' and rnd.random() < 0.3:
                    s = objtree.delete(s, n)
                elif what == 'kopieren' and len(s.subtree(n)) < 20:
                    s = objtree.insert(s, s.parent(n), objtree.extract(s, n))
                elif what == 'mischen':
                    s = objtree.in_order(objtree.move(s, n, rnd.randrange(len(s.objects)), 0))
                doc.edit(e, s)
                if len(e.state.objects) < 4:
                    break
        try:
            doc.verify(doc.build())
        except WriteError as e:
            if '64 KB' not in str(e):
                return f'Struktur, {what}: {e}'
        except Exception as e:
            return f'Struktur, {what}: {e!r}'
        moves = doc.moves()
        for p in namefiles.siblings(Path(path)):
            if p.suffix.lower() != '.rsm' and namefiles.patch(p, moves) is None:
                try:
                    rsc.parse_names(p)
                except rsc.RscError:
                    continue
                return f'Struktur, {what}: {p.name} nicht angepasst'
    return check_elements(path)


def check_elements(path: str) -> str:
    """Copy elements, create new ones and delete some; compare after each saving."""
    rnd, doc = random.Random(5), Document(path)
    try:
        for what in ('neu', 'löschen'):
            els = [e for e in doc.elements if e.kind != 'ted' and e.state is not None]
            if what == 'neu':
                for e in rnd.sample(els, min(6, len(els))):
                    create.copy(doc, e)
                for kind, _ in create.KINDS:
                    create.create(doc, kind)
            else:
                for e in rnd.sample(els, min(12, len(els) // 2)):
                    doc.delete(e)
            for i, e in enumerate(rnd.sample(els, min(5, len(els)))):
                if e.nameable and not e.gone:
                    doc.rename(e, f'N{what[0]}{i}'.replace('ö', 'o'))
            moves, changed = doc.moves(), doc.numbered_names()[1]
            data = doc.build()
            doc._settle(doc.verify(data), data, moves)
            again = Document(path, data)
            if [(e.kind, e.index) for e in again.images + again.trees] != [(e.kind, e.index) for e in doc.images + doc.trees]:
                if not any(e.kind == 'cursor' for e in again.images + doc.images):
                    return f'Elemente, {what}: Nummern stimmen nicht'
            if [e.state for e in again.texts if e.kind != 'ted'] != [e.state for e in doc.texts if e.kind != 'ted']:
                return f'Elemente, {what}: Texte stimmen nicht'
            for p in namefiles.siblings(Path(path)):
                if p.suffix.lower() != '.rsm' and namefiles.patch(p, moves, changed) is None:
                    try:
                        rsc.parse_names(p)
                    except rsc.RscError:
                        continue
                    return f'Elemente, {what}: {p.name} nicht angepasst'
    except WriteError as e:
        if '64 KB' not in str(e):
            return f'Elemente: {e}'
    except Exception as e:
        return f'Elemente: {type(e).__name__} {e!r} {traceback.format_exc().splitlines()[-3:-1]}'
    return ''


class Corpus(unittest.TestCase):
    @unittest.skipUnless(os.environ.get('RSC_CORPUS'), 'RSC_CORPUS nicht gesetzt')
    def test_corpus(self):
        files = {}
        for d in os.environ['RSC_CORPUS'].split(':'):
            for folder, _, names in os.walk(Path(d).expanduser()):
                for f in (Path(folder, n) for n in names if n.lower().endswith('.rsc')):
                    if f.is_file():
                        files.setdefault(hashlib.sha1(f.read_bytes()).digest(), str(f))
        with ProcessPoolExecutor(max(1, min(6, (os.cpu_count() or 2) // 2))) as ex:
            bad = [f'{f}: {r}' for f, r in zip(files.values(), ex.map(check, files.values(), chunksize=4)) if r]
        print(f'{len(files)} echte Dateien geprüft')
        self.assertEqual(bad, [], '\n' + '\n'.join(bad))


if __name__ == '__main__':
    unittest.main()
