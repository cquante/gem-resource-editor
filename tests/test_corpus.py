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
import clip
import create
import namefiles
import objtree
import rsc
from document import Document, TextState
from writer import WriteError


def check(path: str) -> str:
    """Empty if everything is right, otherwise the complaint."""
    doc = Document(path)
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
    return ''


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
            if p.suffix.lower() != '.rsm' and namefiles.patch(p, moves) is None and not damaged(p):
                return f'Struktur, {what}: {p.name} nicht angepasst'
    return ''


def check_elements(path: str) -> str:
    """Copy elements, create new ones and delete some; compare after each saving."""
    rnd, doc = random.Random(5), Document(path)
    try:
        for what in ('neu', 'löschen'):
            els = [e for e in doc.elements if e.kind != 'ted' and e.state is not None]
            if what == 'neu':
                for e in rnd.sample(els, min(6, len(els))):
                    if create.can_copy(e):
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
                if p.suffix.lower() != '.rsm' and namefiles.patch(p, moves, changed) is None and not damaged(p):
                    return f'Elemente, {what}: {p.name} nicht angepasst'
    except WriteError as e:
        if '64 KB' not in str(e):
            return f'Elemente: {e}'
    except Exception as e:
        return f'Elemente: {type(e).__name__} {e!r} {traceback.format_exc().splitlines()[-3:-1]}'
    return ''


def check_clip(path: str) -> str:
    """Copy all elements into an empty file, and some of them also into the file itself, then save there."""
    rnd = random.Random(6)
    try:
        source = Document(path)
        for same in (False, True):
            target = Document(path) if same else Document('x.rsc', create.empty_file(large=True))
            if same and target.of_kind('cursor') and any(e.kind == 'image' for e in source.images):
                continue
            kinds = [k for k in ('icon', 'cicon', 'image', 'cursor', 'string', 'alert', 'dialog', 'menu') if source.of_kind(k)]
            for kind in rnd.sample(kinds, min(3, len(kinds))) if same else kinds:
                els = [e for e in source.of_kind(kind) if not clip.why_not(e)]
                if same:
                    els = rnd.sample(els, min(1, len(els)))
                if not els:
                    continue
                found = clip.decode(clip.encode(els))
                if found is None:
                    return f'Zwischenablage: {kind} nicht lesbar'
                for a, b in zip(els, clip.paste(target, found), strict=True):
                    if kind in ('dialog', 'menu'):
                        plain = lambda s: [(o.type, o.ext_type, o.state, o.x, o.y, o.w, o.h, o.spec, o.text, o.children, o.ref is None) for o in s.objects]
                        same_state = plain(objtree.without_gaps(a.state)) == plain(b.state)
                    else:
                        same_state = create.fitting(a.state) == b.state
                    if not same_state:
                        return f'Zwischenablage: {a.title} verändert'
            for tree in source.of_kind('menu')[:2] if not same else ():
                if clip.why_not(tree) or not objtree.is_menu(tree.state):
                    continue
                menu = objtree.Menu(tree.state)
                whole = menu.whole(menu.titles[1:])
                if not whole:
                    continue
                i = rnd.choice(whole)
                objs = [menu.titles[i], menu.boxes[i]]
                found = clip.decode(clip.encode([], objects=clip.bundle(tree.state, objs, [(0, 0)] * 2, (80, 25))))
                bar = create.create(target, 'menu')
                (title,), box = clip.paste_objects(target, found)
                state, src = objtree.Menu(bar.state).add_menu(None, title, box)
                target.edit(bar, state)
                new = objtree.Menu(state)
                texts = lambda s, n: [s.get(k).text for k in s.subtree(n)]
                if not objtree.is_menu(state) or [texts(state, new.titles[-1]), texts(state, new.boxes[-1])] != [
                        texts(tree.state, n) for n in objs] or state.find(src) != new.titles[-1]:
                    return f'Zwischenablage: Menü {i} in {tree.title} verändert'
                one = Document('x.rsc', create.empty_file(large=True))
                clip.paste(one, clip.decode(clip.encode([bar])))
                one.verify(one.build())
            for tree in rnd.sample(source.trees, min(3, len(source.trees))) if not same else ():
                s = tree.state
                if clip.why_not(tree) or not s.objects or not s.get(0).children:
                    continue
                tops = s.get(0).children[:8]
                found = clip.decode(clip.encode([], objects=clip.bundle(s, tops, [(s.get(n).x, s.get(n).y) for n in tops], (40, 20))))
                if found is None:
                    return 'Zwischenablage: Objekte nicht lesbar'
                for n, sub in zip(tops, clip.paste_objects(target, found), strict=True):
                    look = lambda o: (o.type, o.ext_type, o.state, o.x, o.y, o.w, o.h, o.spec, o.text, len(o.children))
                    if [look(o) for o in sub] != [look(o) for o in objtree.extract(s, n)]:
                        return f'Zwischenablage: Objekt {n} in {tree.title} verändert'
            if same:
                target.verify(target.build())
    except WriteError as e:
        if '64 KB' not in str(e):
            return f'Zwischenablage: {e}'
    except Exception as e:
        return f'Zwischenablage: {type(e).__name__} {e!r} {traceback.format_exc().splitlines()[-3:-1]}'
    return ''


CHECKS = (check, check_structure, check_elements, check_clip)
REFUSED = 'Es wurde nichts geschrieben'


def damaged(p: Path) -> bool:
    """A name file that cannot follow: not readable, or with entries that make no sense."""
    try:
        return p.suffix.lower() in ('.def', '.rsd', '.dfn') and bool(rsc.parse_names(p).warnings)
    except rsc.RscError:
        return True


def look(path: str) -> tuple[str, bool]:
    """Why the file cannot be read (empty: it can), and whether it refers to data behind its end."""
    try:
        return '', any('außerhalb der Datei' in w for w in rsc.parse(Path(path).read_bytes()).warnings)
    except rsc.RscError as e:
        return str(e), False


def run(job: tuple[int, str]) -> str:
    """One check of one file; an exception must not end the others."""
    try:
        return CHECKS[job[0]](job[1])
    except Exception as e:
        return f'{CHECKS[job[0]].__name__}: {e!r} {traceback.format_exc().splitlines()[-3:-1]}'


def listed(title: str, lines: list[str]) -> None:
    if lines:
        print(f'{len(lines)} {title}:', *lines, sep='\n  ')


class Corpus(unittest.TestCase):
    @unittest.skipUnless(os.environ.get('RSC_CORPUS'), 'RSC_CORPUS nicht gesetzt')
    def test_corpus(self):
        files = {}
        folders = [Path(d).expanduser() for d in os.environ['RSC_CORPUS'].split(':')]
        self.assertEqual([str(d) for d in folders if not d.is_dir()], [], 'Ordner nicht gefunden')
        for d in folders:
            for folder, _, names in os.walk(d):
                for f in (Path(folder, n) for n in names if n.lower().endswith('.rsc')):
                    if f.is_file():
                        files.setdefault(hashlib.sha1(f.read_bytes()).digest(), str(f))
        # every check on its own, the largest files first, two processors left for others
        paths = sorted(files.values(), key=os.path.getsize, reverse=True)
        with ProcessPoolExecutor(max(1, min(6, (os.cpu_count() or 3) - 2))) as ex:
            looks = dict(zip(paths, ex.map(look, paths, chunksize=16)))
            jobs = [(i, f) for f in paths if not looks[f][0] for i in range(len(CHECKS))]
            found = [(f, r) for (_, f), r in zip(jobs, ex.map(run, jobs)) if r]
        # what is cut off cannot be written completely; refusing to do so is right, anything else is not
        refused = [(f, r) for f, r in found if looks[f][1] and REFUSED in r]
        bad = [f'{f}: {r}' for f, r in found if (f, r) not in refused]
        listed('Dateien nicht lesbar, übersprungen', [f'{f}: {why}' for f, (why, _) in looks.items() if why])
        listed('Namensdateien nicht lesbar oder beschädigt', [str(p) for f in paths if not looks[f][0] for p in namefiles.siblings(Path(f)) if damaged(p)])
        listed('Dateien verweisen hinter ihr Ende, Speichern abgelehnt', sorted({f for f, _ in refused}))
        print(f'{len(files) - sum(bool(why) for why, _ in looks.values())} echte Dateien geprüft')
        self.assertEqual(bad, [], '\n' + '\n'.join(bad))


if __name__ == '__main__':
    unittest.main()
