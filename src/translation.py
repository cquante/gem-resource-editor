# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Texts of a resource as a table for translators, to be edited in a spreadsheet program.

One line per text with the original and a column for each language. When reading it back, the
original has to match the text in the resource: a table for an older state of the program does no harm.
Menus are laid out anew for the lengths of their texts; what gets too long in dialogs is reported.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

import alerts
import extobj
import objinfo
import objtree
import rsc
from document import Document, TextState
from i18n import N_, tr
from texteditors import split_alert

TITLE, STRING, BUTTON = 32, 28, 26
TEMPLATE_TYPES = (29, 30)              # G_FTEXT, G_FBOXTEXT
COLUMNS = (N_('Kennung|Tabelle'), N_('Art|Tabelle'), N_('Name|Tabelle'), N_('Platz|Tabelle'), N_('Original|Tabelle'))
KEY, KIND, NAME, ROOM, ORIGINAL = range(5)
HEADS = (('kennung', 'key'), ('art', 'kind'), ('name',), ('platz', 'room'), ('original',))
SEPARATORS = ';,\t'
FORMAT = re.compile(rb'%[-0#+]*\d*(?:\.\d+)?[hl]*[sdcuxXi]')
# What spreadsheets like to put in, and what the Atari has
TYPOGRAPHIC = {'„': '"', '“': '"', '”': '"', '‚': "'", '‘': "'", '’': "'", '–': '-', '—': '-', '…': '...', '\u202f': ' ', '\u2011': '-'}


class TableError(Exception):
    pass


@dataclass
class Entry:
    """A text of the resource."""
    key: str                           # T3.O14: tree and object, T3.O14.M: template, E5: TEDINFO without a tree, S7: free string
    kind: str                          # 'title' | 'item' | 'object' | 'text' | 'template' | 'string' | 'alert'
    raw: bytes
    el: object                         # element holding the text
    obj: int | None = None             # number of the object, for texts stored there
    name: str = ''
    room: int | None = None            # characters that fit, if known


KINDS = {'title': N_('Menütitel'), 'item': N_('Menüeintrag'), 'object': N_('Dialog|Tabelle'), 'text': N_('Dialog|Tabelle'),
         'template': N_('Schablone'), 'string': N_('String'), 'alert': N_('Alert')}


def _worth(raw: bytes | None) -> bool:
    """Lines, digits and empty texts need no translation."""
    return raw is not None and any(c.isalpha() for c in rsc.atari_decode(raw))


def room_of(o, small: bool = False) -> int | None:
    """Characters that fit into the object."""
    chars, off = objinfo.split_coord(o.w)
    width = chars * 8 + off
    seen = extobj.look(o.type, o.ext_type, o.flags, o.state, o.text) if o.text is not None else None
    if seen is not None and seen.kind in ('check', 'radio'):
        width -= 24                                            # the symbol
    elif seen is not None and seen.kind == 'group':
        width -= 16
    return width // (6 if small else 8) if width > 0 else None


def entries(doc: Document) -> list[Entry]:
    """All texts to be translated, menus and dialogs first."""
    out, seen = [], set()
    for t in doc.trees:
        if t.state is None or t.gone:
            continue
        menu = objtree.Menu(t.state) if t.kind == 'menu' and objtree.is_menu(t.state) else None
        slots = t.state.get(menu.boxes[0]).children[2:] if menu else ()       # the AES enters the accessories there
        for o in t.state.objects:
            if o.obj in slots:
                continue
            key = f'T{t.index}.O{o.obj}'
            if o.text is not None:
                if _worth(o.text):
                    role = menu.role(o.obj)[0] if menu else ''
                    kind = role if role in ('title', 'item') else 'object'
                    out.append(Entry(key, kind, o.text, t, o.obj, o.name, None if kind != 'object' else room_of(o)))
            elif getattr(o.ref, 'kind', '') == 'ted' and id(o.ref) not in seen and o.ref.state is not None:
                seen.add(id(o.ref))
                small = o.ref.state.font == 5
                rooms = [r for p in doc.trees if p.state is not None and not p.gone for q in p.state.objects
                         if q.ref is o.ref and (r := room_of(q, small)) is not None]
                out += _ted(o.ref, key, o.name, min(rooms, default=None) if o.ref.state.font in (3, 5) else None,
                            o.type in TEMPLATE_TYPES)
    for e in doc.texts:
        if e.kind == 'ted':
            if id(e) not in seen and e.state is not None:
                out += _ted(e, f'E{e.index}', '', None, b'_' in e.state.template)
        elif e.state is not None and not e.gone and _worth(e.state.text):
            out.append(Entry(f'S{e.index}', e.kind, e.state.text, e, None, e.name))
    return out


def _ted(el, key: str, name: str, room: int | None, template: bool) -> list[Entry]:
    out = [Entry(key, 'text', el.state.text, el, None, name, None if template else room)] if (
        _worth(el.state.text) and el.state.text[:1] != b'@') else []
    if template and _worth(el.state.template):
        out.append(Entry(key + '.M', 'template', el.state.template, el, None, name, room))
    return out


# --------------------------------------------------------------------------- The table

@dataclass
class Row:
    """A text and its translation into one language."""
    key: str
    name: str
    original: str
    translation: str


@dataclass
class Table:
    """The lines as read: key, name, original, and the translations by the title of their column."""
    languages: list[str] = field(default_factory=list)
    lines: list[tuple[str, str, str, dict[str, str]]] = field(default_factory=list)

    def column(self, language: str) -> list[Row]:
        return [Row(key, name, original, texts.get(language, '')) for key, name, original, texts in self.lines]


def _kept(e: Entry, text: str, known: dict, by_text: dict) -> str:
    if (e.key, text) in known:
        return known[e.key, text]
    same = by_text.get(text, set()) - {''}                     # the text has moved, or is new here
    return next(iter(same)) if len(same) == 1 else ''


def write(doc: Document, languages: dict[str, list[Row]]) -> tuple[bytes, dict[str, int], int]:
    """
    The table with a column for each language, filled from what is there already: where key or text still match.
    Also how many texts of each language are translated, and how many translations match nothing any more.
    """
    found = entries(doc)
    cells, done, lost = [], {}, 0
    for language, rows in languages.items():
        known, by_text = {}, {}
        for r in rows:
            if not known.get((r.key, r.original)):
                known[r.key, r.original] = r.translation
            by_text.setdefault(r.original, set()).add(r.translation)
        column = [_kept(e, rsc.to_edit(e.raw), known, by_text) for e in found]
        used = {(rsc.to_edit(e.raw), text) for e, text in zip(found, column)}
        lost += sum(bool(r.translation) and (r.original, r.translation) not in used for r in rows)
        done[language] = sum(map(bool, column))
        cells.append(column)
    f = io.StringIO()
    w = csv.writer(f, delimiter=';', quoting=csv.QUOTE_ALL, lineterminator='\r\n')
    w.writerow([*(tr(c) for c in COLUMNS), *languages])
    for i, e in enumerate(found):
        w.writerow([e.key, tr(KINDS[e.kind]), e.name, '' if e.room is None else e.room, rsc.to_edit(e.raw), *(c[i] for c in cells)])
    return f.getvalue().encode('utf-8-sig'), done, lost


def read(data: bytes) -> Table:
    """A table, whatever a spreadsheet program made of separators, encoding and order of the columns."""
    if data[:2] in (b'\xff\xfe', b'\xfe\xff'):
        text = data.decode('utf-16', 'replace')
    else:
        try:
            text = data.decode('utf-8-sig')
        except UnicodeDecodeError:
            text = data.decode('cp1252', 'replace')
    head = text.split('\n', 1)[0]
    try:
        lines = list(csv.reader(io.StringIO(text, newline=''), delimiter=max(SEPARATORS, key=head.count)))
    except csv.Error as e:
        raise TableError(tr('Die Tabelle ist nicht lesbar: {e}', e=e)) from None
    titles = [c.strip() for c in lines[0]] if lines else []
    at = [next((i for i, n in enumerate(titles) if n.lower() in known), None) for known in HEADS]
    missing = [tr(COLUMNS[i]) for i in (KEY, ORIGINAL) if at[i] is None]
    if missing:
        raise TableError(tr('In der Tabelle fehlen Spalten: {list}', list=', '.join(missing)))
    languages: dict[str, int] = {}
    for i, n in enumerate(titles):                             # whatever else there is is a language
        if n and i not in at:
            languages[n if n not in languages else f'{n} ({i + 1})'] = i
    cell = lambda line, i: line[i] if i is not None and i < len(line) else ''
    return Table(list(languages), [(cell(l, at[KEY]).strip(), cell(l, at[NAME]).strip(), cell(l, at[ORIGINAL]),
                                    {n: cell(l, i) for n, i in languages.items()}) for l in lines[1:] if any(l)])


def from_resource(doc: Document, other: Document) -> list[Row]:
    """Translations from a resource in another language: texts of the same objects, if the trees are alike."""
    trees = {t.index: t for t in other.trees if t.state is not None and not t.gone}
    alike = {f'T{t.index}' for t in doc.trees if t.state is not None and t.index in trees
             and objtree.shape(t.state) == objtree.shape(trees[t.index].state)}
    theirs = {e.key: e for e in entries(other)}
    out = []
    for e in entries(doc):
        o = theirs.get(e.key)
        if o is not None and o.kind == e.kind and (e.key.split('.')[0] in alike or e.kind in ('string', 'alert')):
            out.append(Row(e.key, e.name, rsc.to_edit(e.raw), rsc.to_edit(o.raw)))
    return out


# What to offer; the Atari character set has the letters for these
LANGUAGES = {'Deutsch': 'DE', 'English': 'EN', 'Français': 'FR', 'Italiano': 'IT', 'Español': 'ES', 'Português': 'PT',
             'Nederlands': 'NL', 'Svenska': 'SV', 'Dansk': 'DA', 'Norsk': 'NO', 'Suomi': 'FI'}


def targets(path: Path, languages: list[str]) -> dict[str, Path]:
    """QED.RSC -> QED_EN.RSC for each language, within the 8 characters of TOS if the name kept to them before.
    A file that is there already is found in any upper/lower case."""
    try:
        there = {p.name.lower(): p for p in path.parent.iterdir()}
    except OSError:
        there = {}
    out, taken = {}, {path.name.lower()}
    for language in languages:
        code = LANGUAGES.get(language) or ''.join(c for c in language if c.isascii() and c.isalnum())[:2].upper() or 'XX'
        n = 1
        while True:
            end = '_' + code + (str(n) if n > 1 else '')
            stem = path.stem[:8 - len(end)] if len(path.stem) <= 8 else path.stem
            name = stem + (end if path.stem.upper() == path.stem else end.lower()) + path.suffix
            if name.lower() not in taken:
                break
            n += 1
        taken.add(name.lower())
        out[language] = there.get(name.lower(), path.with_name(name))
    return out


# --------------------------------------------------------------------------- Taking it over

@dataclass
class Note:
    key: str
    text: str                          # translation or original
    what: str
    refused: bool = False


@dataclass
class Plan:
    """What a table would change."""
    changes: list[tuple[object, object]] = field(default_factory=list)       # element, new state
    count: int = 0                     # texts that change
    same: int = 0                      # already as in the table
    empty: int = 0                     # without translation
    notes: list[Note] = field(default_factory=list)


def _encode(text: str) -> bytes:
    out = bytearray()
    for ch in text:
        try:
            out += rsc.from_edit(ch)
        except ValueError:
            if ch not in TYPOGRAPHIC:
                raise
            out += TYPOGRAPHIC[ch].encode()
    return bytes(out)


def _spaced(old: bytes, new: bytes) -> bytes:
    """Indentation that got lost on the way; one space at the end as well, titles and frames need it."""
    if old.startswith(b' ') and not new.startswith(b' '):
        new = old[:len(old) - len(old.lstrip(b' '))] + new
    if old.endswith(b' ') and not old.endswith(b'  ') and not new.endswith(b' '):
        new += b' '
    return new


def _match(found: list[Entry], rows: list[Row], repeat: bool, plan: Plan) -> dict[str, tuple[Entry, str]]:
    """Which entry gets which translation."""
    by_key = {e.key: e for e in found}
    texts, names = {}, {}
    for e in found:
        texts.setdefault(rsc.to_edit(e.raw), []).append(e)
        if e.name:
            names.setdefault((e.name, rsc.to_edit(e.raw)), []).append(e)
    out, moved = {}, []
    for r in rows:
        if not r.translation.strip():
            plan.empty += 1
            continue
        e = by_key.get(r.key)
        if e is not None and rsc.to_edit(e.raw) in (r.original, r.translation):
            out[e.key] = e, r.translation
        else:
            moved.append(r)
    for r in moved:                                            # the objects have other numbers now
        for found_there in (names.get((r.name, r.original), []), texts.get(r.original, [])):
            free = [e for e in found_there if e.key not in out]
            if len(free) == 1:
                out[free[0].key] = free[0], r.translation
                break
        else:
            plan.notes.append(Note(r.key, r.original, tr('Dieser Text steht nicht mehr in der Resource'), True))
    if repeat:
        known: dict[str, set[str]] = {}
        for r in rows:
            if r.translation.strip():
                known.setdefault(r.original, set()).add(r.translation)
        for e in found:
            same = known.get(rsc.to_edit(e.raw), ())
            if e.key not in out and len(same) == 1:
                out[e.key] = e, next(iter(same))
                plan.empty = max(0, plan.empty - 1)
    return out


def plan(doc: Document, rows: list[Row], menus: bool = True, repeat: bool = False) -> Plan:
    """
    Work out what a table changes, without changing anything. menus: fit titles and boxes to the texts;
    repeat: use a translation for the same text elsewhere, too.
    """
    out = Plan()
    states, resized = {}, {}
    for e, text in _match(entries(doc), rows, repeat, out).values():
        note = lambda what, refused=False: out.notes.append(Note(e.key, text, what, refused))
        try:
            new = _encode(text)
        except ValueError as err:
            note(tr('Das Zeichen „{c}“ gibt es auf dem Atari nicht', c=err.args[0]), True)
            continue
        new = _spaced(e.raw, new) if e.kind != 'alert' else new
        if new == e.raw:
            out.same += 1
            continue
        if e.kind == 'template' and new.count(b'_') != e.raw.count(b'_'):
            note(tr('Die Zahl der Eingabestellen (_) muss {n} bleiben', n=e.raw.count(b'_')), True)
            continue
        if e.kind == 'alert':
            old, now = split_alert(e.raw), split_alert(new)
            if now is None or len(now[2]) != len(old[2]) or now[0] != old[0]:
                note(tr('Aufbau, Symbol und Zahl der Knöpfe müssen wie im Original bleiben: [1][Text|Text][Knopf]'), True)
                continue
            for w in set(alerts.parse(new).warnings) - set(alerts.parse(e.raw).warnings):
                note(w)
        if sorted(FORMAT.findall(new)) != sorted(FORMAT.findall(e.raw)) or FORMAT.findall(new) != FORMAT.findall(e.raw):
            note(tr('Andere Platzhalter als im Original ({list}); das Programm kann abstürzen',
                    list=' '.join(f.decode() for f in FORMAT.findall(e.raw)) or tr('keine|Platzhalter')))
        state = states.get(id(e.el), (e.el, e.el.state))[1]
        shown = new
        if e.obj is not None:
            o = state.get(e.obj)
            changes = with_text(o, new)
            seen = extobj.look(o.type, o.ext_type, o.flags, o.state, o.text)
            now = replace(o, **changes)
            after = extobj.look(now.type, now.ext_type, now.flags, now.state, now.text)
            shown = after.text if after else now.text
            if seen and seen.key and (after is None or after.key != seen.key):
                note(tr('Die Taste {old} kommt nicht mehr vor, jetzt: {new}', old=rsc.to_edit(seen.key),
                        new=rsc.to_edit(after.key) if after and after.key else tr('keine|Taste')))
            state = state.with_obj(e.obj, **changes)
            if e.kind in ('title', 'item'):
                resized[id(e.el)] = e.el
        elif e.kind in ('string', 'alert'):
            state = TextState(new)
        else:
            state = state.with_text(**{'template' if e.kind == 'template' else 'text': new})
        if e.room is not None and len(shown.strip()) > max(e.room, len(e.raw.strip())):
            note(tr('{n} Zeichen lang, Platz ist für {m}', n=len(shown.strip()), m=e.room))
        states[id(e.el)] = e.el, state
        out.count += 1
    if menus:
        for i, el in resized.items():
            state = objtree.fit_menu(el.state, states[i][1])
            states[i] = el, state
            menu = objtree.Menu(state)
            width = objtree.span(menu)
            if width > 80 >= objtree.span(objtree.Menu(el.state)):
                out.notes.append(Note(f'T{el.index}', el.title, tr('Die Menüleiste ist {n} Zeichen breit, der Bildschirm nur 80', n=width)))
    out.changes = list(states.values())
    order = {e.key: i for i, e in enumerate(entries(doc))}
    out.notes.sort(key=lambda n: (not n.refused, order.get(n.key, -1)))
    return out


def with_text(o, new: bytes) -> dict:
    """The text and, for extended objects, the same key underlined as before, or another one."""
    seen = extobj.look(o.type, o.ext_type, o.flags, o.state, o.text)
    if seen is None or seen.under is None:
        return dict(text=new)
    now = replace(o, text=new)
    marked = extobj.look(now.type, now.ext_type, now.flags, now.state, new)
    if not seen.magic and marked.under is not None:
        return dict(text=new)                                  # the translator chose a key with “[”
    for key in (seen.key, *(bytes((c,)) for c in new if rsc.atari_chr(c).isalnum() and c < 0x80)):
        changes = extobj.with_key(now, key)
        if changes is not None:
            return changes
    return extobj.with_key(now, b'') or dict(text=new)


def apply(doc: Document, plan: Plan) -> None:
    """Every element gets its own undo step; for the whole file it is one."""
    with doc.together():
        for el, state in plan.changes:
            doc.edit(el, state)


def create(source: Path, target: Path, rows: list[Row], menus: bool, repeat: bool) -> tuple[Plan, list[str]]:
    """Write a version in another language; name files come along. Also returns complaints about those."""
    doc = Document(source)
    done = plan(doc, rows, menus, repeat)
    apply(doc, done)
    doc.save(target)
    return done, doc.name_notes


def is_table(path: Path) -> Table | None:
    """An existing table, None if the file is something else."""
    try:
        return read(path.read_bytes())
    except (OSError, TableError):
        return None
