# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
The whole resource as source code, to be built into a program that then needs no RSC file.

C and assembler get the structures of the AES with pointers that the compiler and linker fill in.
Pascal cannot do that everywhere, so it gets the same data as numbers with a list of the places
where addresses go. What rsrc_load() does beyond that is not possible here: converting color
icons to the format of the screen. They become icons with their monochrome image.

A file written by this program carries a mark that also tells the language, and is renewed
whenever the resource is saved, like the constants (header.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

import header
import objdraw
import rsc
from document import Document, ImageElement, TextElement
from i18n import N_, tr

MARK = 'Resource as source code by GEM-RSC-Editor'
LANGUAGES = {'c': (N_('C'), '.rsh'), 'pascal': (N_('Pascal (Unit)'), '.pas'), 'asm': (N_('Assembler'), '.s')}


class Ref(NamedTuple):
    """The address of a record."""
    label: str


@dataclass
class Record:
    """A structure of the AES, or raw data."""
    label: str
    kind: str                          # 'text' | 'words' | 'USERBLK' | 'TEDINFO' | 'ICONBLK' | 'BITBLK' | 'OBJECT' | 'table'
    values: list                       # Ref, or numbers as stored; a single bytes for text and words
    note: str = ''


# Size of the fields: l long or pointer, w word
FIELDS = {'USERBLK': 'll', 'TEDINFO': 'lllwwwwwwww', 'ICONBLK': 'lllwwwwwwwwwww', 'BITBLK': 'lwwwww', 'OBJECT': 'wwwwwwlwwww'}


@dataclass
class Program:
    records: list[Record] = field(default_factory=list)
    trees: list[Ref | int] = field(default_factory=list)
    strings: list[Ref | int] = field(default_factory=list)
    images: list[Ref | int] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def of(self, kind: str) -> list[Record]:
        return [r for r in self.records if r.kind == kind]


def collect(doc: Document) -> Program:
    """The working state of the document, in the order in which it is stored."""
    out = Program()
    count: dict[str, int] = {}
    known: dict[tuple[int, bool], Ref] = {}
    missing, users, mono = [], [], []

    def add(kind: str, prefix: str, values: list, note: str = '') -> Ref:
        n = count[prefix] = count.get(prefix, -1) + 1
        out.records.append(Record(f'{prefix}{n}', kind, values, note))
        return Ref(f'{prefix}{n}')

    def text(raw: bytes, room: int = 0) -> Ref:
        return add('text', 's', [(raw + b'\0').ljust(room, b'\0')])

    def words(raw: bytes) -> Ref:
        return add('words', 'w', [raw + bytes(len(raw) % 2)])

    def image(el: ImageElement, icon: bool) -> Ref:
        if (id(el), icon) not in known:
            it = el.items[0]
            v = next((v for v, _ in it.levels if v.mono), None) or it.variants.get(1)
            if not icon:
                values = [words(v.data.bits), v.data.stride, v.data.h, 0, 0, it.color]
            else:
                values = [words(v.mask.bits), words(v.data.bits), text(it.text_raw), it.char | it.fg << 12 | it.bg << 8,
                          it.xchar, it.ychar, it.xicon, it.yicon, it.w, it.h, it.xtext, it.ytext, it.wtext, it.htext]
            known[id(el), icon] = add(*(('ICONBLK', 'icon') if icon else ('BITBLK', 'image')), values)
        return known[id(el), icon]

    def ted(el: TextElement) -> Ref:
        if (id(el), False) not in known:
            t = el.state
            known[id(el), False] = add('TEDINFO', 'ted', [
                text(t.text, t.txtlen), text(t.template, t.tmplen), text(t.valid), t.font, t.fontid, t.just, t.color,
                t.fontsize, t.thickness, t.txtlen, t.tmplen])
        return known[id(el), False]

    def spec(tree: int, o) -> tuple[int, Ref | int]:
        """Type and ob_spec."""
        if o.spec is not None:
            return o.type, o.spec
        if o.text is not None:
            return o.type, text(o.text)
        if isinstance(o.ref, TextElement):
            return o.type, ted(o.ref)
        if isinstance(o.ref, ImageElement):
            if o.type == objdraw.G_CICON:
                mono.append(o.ref.title)
            return objdraw.G_ICON if o.type == objdraw.G_CICON else o.type, image(o.ref, o.type != objdraw.G_IMAGE)
        if o.type == objdraw.G_USERDEF:
            users.append(f'T{tree}.O{o.obj}')
            return o.type, add('USERBLK', 'user', list(o.user or (0, 0)))
        missing.append(f'T{tree}.O{o.obj}')
        return o.type, 0

    trees = []
    for i, el in enumerate(e for e in doc.trees if not e.gone):
        if el.state is None or el.state.get(0) is None:
            missing.append(f'T{i}')
            trees.append(None)
            continue
        links = {}
        for parent in el.state.objects:
            for c, after in zip(parent.children, parent.children[1:] + (parent.obj,)):
                links[c] = after
        rows = []
        for n in range(max(o.obj for o in el.state.objects) + 1):
            o = el.state.get(n)
            if o is None:                                      # numbers of a damaged tree that belong to nothing
                rows.append(([-1, -1, -1, objdraw.G_IBOX, 0, 0, 0, 0, 0, 0, 0], ''))
                continue
            typ, value = spec(i, o)
            first, last = (o.children[0], o.children[-1]) if o.children else (-1, -1)
            flags = o.flags & ~(rsc.INDIRECT | objdraw.LASTOB)
            rows.append(([links.get(n, -1), first, last, typ | o.ext_type << 8, flags, o.state, value, o.x, o.y, o.w, o.h], o.name))
        rows[-1][0][4] |= objdraw.LASTOB
        trees.append((rows, el.name))
    for i, tree in enumerate(trees):                           # objects last, and all of them in a row
        if tree is None:
            out.trees.append(0)
            continue
        rows, name = tree
        for n, (values, own) in enumerate(rows):
            out.records.append(Record(f'tree{i}' if not n else '', 'OBJECT', values,
                                      (f'tree {i} {name}: ' if not n else '') + f'{n} {own}'.strip()))
        out.trees.append(Ref(f'tree{i}'))
    data = [r for r in out.records if r.kind != 'OBJECT']
    objects = [r for r in out.records if r.kind == 'OBJECT']
    out.records = data
    for e in doc.texts:
        if e.kind in ('string', 'alert') and not e.gone:
            if e.state is None:
                missing.append(f'S{e.index}')
            out.strings.append(text(e.state.text) if e.state is not None else 0)
    for n, (_, e) in enumerate(doc._free_images()):
        if e is None or e.state is None:
            missing.append(tr('Bild {n}', n=n))
        out.images.append(image(e, False) if e is not None and e.state is not None else 0)
    out.records = data + objects
    listing = lambda names: ', '.join(names[:8]) + (' …' if len(names) > 8 else '')
    if mono:
        out.problems.append(tr('Farb-Icons gibt es im Quelltext nur einfarbig, weil erst rsrc_load() sie für den Bildschirm umwandelt: {list}',
                               list=listing(list(dict.fromkeys(mono)))))
    if users:
        out.problems.append(tr('Die Zeichenfunktion muss das Programm in den USERBLK eintragen (ub_code): {list}', list=listing(users)))
    if missing:
        out.problems.append(tr('Nicht lesbar und deshalb ohne Inhalt: {list}', list=listing(missing)))
    return out


# --------------------------------------------------------------------------- Languages

def _signed(v: int, size: int = 16) -> int:
    v &= (1 << size) - 1
    return v - (1 << size) if v >> size - 1 else v


def _rows(items: list[str], per: int, indent: str, end: str = ',') -> list[str]:
    """Lists of values in lines, with a comma behind all but the last."""
    lines = [', '.join(items[i:i + per]) for i in range(0, len(items), per)]
    return [indent + line + (end if i + 1 < len(lines) else '') for i, line in enumerate(lines)]


def _words(raw: bytes) -> list[int]:
    return [int.from_bytes(raw[i:i + 2], 'big') for i in range(0, len(raw), 2)]


def _c_string(raw: bytes) -> str:
    # octal numbers of three digits end by themselves; ?? could begin a trigraph
    return '"' + ''.join(chr(c) if 32 <= c < 127 and c not in b'"\\?' else f'\\{c:03o}' for c in raw) + '"'


def _c(p: Program, name: str, title: str) -> list[str]:
    note = lambda text: f'  /* {header._remark(text)} */' if text else ''
    call = lambda label: f'{name}_{label}'

    def pointer(v, cast: str = '') -> str:
        return f'{cast}{call(v.label)}' if isinstance(v, Ref) else '0'

    out = [f'/* {title} */', f'/* {MARK} (c) */', '/* Changes are overwritten when the resource is saved */', '',
           '/*', ' * Include this file in one module. Call ' + name + '_init() once after appl_init();',
           f' * then {name}_tree[n], {name}_string[n] and {name}_image[n] take the place of rsrc_gaddr().', ' */', '',
           '#if defined(__PUREC__) || defined(__TURBOC__) || defined(__AHCC__)', '#include <aes.h>', '#else', '#include <gem.h>', '#endif', '']
    for r in p.of('text'):
        raw = r.values[0]
        cut = raw.rstrip(b'\0')
        parts = [cut[i:i + 60] for i in range(0, len(cut), 60)] or [b'']
        out.append(f'static char {call(r.label)}[{len(raw)}] = ' + '\n    '.join(map(_c_string, parts)) + ';')
    for r in p.of('words'):
        out += ['', f'static unsigned short {call(r.label)}[] = {{', *_rows([f'0x{v:04X}' for v in _words(r.values[0])], 8, '    '), '};']
    out += [''] if p.of('USERBLK') else []
    for r in p.of('USERBLK'):                                  # ub_code is a function, for which a number needs a cast
        code, parm = (v & 0xFFFFFFFF for v in r.values)
        out.append(f'static USERBLK {call(r.label)} = {{ {f"(void *)0x{code:08X}L" if code else 0}, 0x{parm:08X}L }};')
    for kind in ('TEDINFO', 'ICONBLK', 'BITBLK'):
        out += [''] if p.of(kind) else []
        for r in p.of(kind):
            values = [pointer(v, '(void *)' if kind != 'TEDINFO' and i < 2 else '') if size == 'l' else str(_signed(v))
                      for i, (size, v) in enumerate(zip(FIELDS[kind], r.values))]
            out.append(f'static {kind} {call(r.label)} = {{ {", ".join(values)} }};')
    objects, starts = p.of('OBJECT'), {}
    if objects:
        out += ['', '/* next, head, tail, type, flags, state, { spec }, x, y, width, height */', f'static OBJECT {name}_object[] = {{']
        for i, r in enumerate(objects):
            if r.label:
                starts[r.label] = i
            v = r.values
            data = (('(long)&' if v[6].label[0] in 'tiu' else '(long)') + call(v[6].label)) if isinstance(v[6], Ref) else f'0x{v[6] & 0xFFFFFFFF:08X}L'
            cells = [*map(str, v[:3]), *(f'0x{x & 0xFFFF:04X}' for x in v[3:6]), f'{{ {data} }}',
                     *(f'0x{x:04X}' if 255 < x < 0x8000 else str(_signed(x)) for x in v[7:])]
            out.append(f'    {{ {", ".join(cells)} }}' + (',' if i + 1 < len(objects) else '') + note(r.note))
        out.append('};')
    tables = (('OBJECT', 'tree', [f'&{name}_object[{starts[v.label]}]' if isinstance(v, Ref) else '0' for v in p.trees]),
              ('char', 'string', [pointer(v) for v in p.strings]), ('BITBLK', 'image', [pointer(v, '&') for v in p.images]))
    for typ, table, values in tables:
        if values:
            out += ['', f'static {typ} *{name}_{table}[] = {{', *_rows(values, 4, '    '), '};']
    out += ['', '/* Coordinates are in characters until rsrc_obfix() turns them into pixels, which must happen only once. */',
            f'static void {name}_init(void)', '{']
    if objects:
        out += ['    static short done = 0;', '    short i;', '', '    if (done)', '        return;', '    done = 1;',
                f'    for (i = 0; i < {len(objects)}; i++)', f'        rsrc_obfix({name}_object, i);']
    return out + ['}']


def _asm(p: Program, name: str, title: str) -> list[str]:
    ref = lambda v: f'{name}_{v.label}' if isinstance(v, Ref) else f'${v & 0xFFFFFFFF:X}' if v & 0xFFFFFFFF > 9 else str(v)
    word = lambda v: f'${v & 0xFFFF:04X}' if not -10 < _signed(v) < 256 else str(_signed(v))
    count = len(p.of('OBJECT'))
    out = [f'; {title}', f'; {MARK} (asm)', '; Changes are overwritten when the resource is saved', ';',
           f'; {name}_trees, {name}_strings and {name}_images are tables of addresses in the order of the numbers.',
           '; Coordinates are in characters: call rsrc_obfix once after appl_init for all objects,',
           f'; with the address {name}_objects and the numbers 0 to {name}_count-1.', '',
           *(f'\txdef\t{name}_{t}' for t in ('trees', 'strings', 'images', 'objects', 'count')), '', f'{name}_count\tequ\t{count}', '', '\tdata', '\teven']
    for r in p.records:
        if r.kind == 'OBJECT' and r is p.of('OBJECT')[0]:
            out += ['', '\teven', f'{name}_objects:', '; next, head, tail, type, flags, state · spec · x, y, width, height'.replace('·', '-')]
        if r.kind != 'OBJECT' or r.label:
            out.append(f'{name}_{r.label}:' + (f'\t\t; {header._remark(r.note)}' if r.note else ''))
        if r.kind == 'text':
            raw = r.values[0]
            cells = [str(c) for c in raw]
            if re.fullmatch(rb"[ -!#-&(-~]+\0", raw):          # without quotes of any kind
                cells = [f"'{raw[:-1].decode('ascii')}'", '0'] if len(raw) < 90 else cells
            out += ['\tdc.b\t' + line for line in _rows(cells, 16, '', '')] + ['\teven']
        elif r.kind == 'words':
            out += ['\tdc.w\t' + line for line in _rows([f'${v:04X}' for v in _words(r.values[0])], 8, '', '')]
        elif r.kind == 'OBJECT':
            v = r.values
            typed = [*map(word, v[:3]), *(f'${x & 0xFFFF:04X}' for x in v[3:6])]
            out += [f'\tdc.w\t{",".join(typed)}' + (f'\t; {header._remark(r.note)}' if r.note and not r.label else ''),
                    f'\tdc.l\t{ref(v[6])}', f'\tdc.w\t{",".join(map(word, v[7:]))}']
        else:
            n = FIELDS[r.kind].count('l')
            out.append(f'\tdc.l\t{",".join(map(ref, r.values[:n]))}')
            out += [f'\tdc.w\t{",".join(map(word, r.values[n:]))}'] if r.values[n:] else []
    if not count:
        out += ['', f'{name}_objects:']
    for table, values in (('trees', p.trees), ('strings', p.strings), ('images', p.images)):
        out += ['', f'{name}_{table}:', *('\tdc.l\t' + ref(v) for v in values)]
    return out + ['', '\tend']


def binary(p: Program) -> tuple[bytes, list[int], dict[str, int]]:
    """All records one behind the other, the places of the addresses in it (each counted from the start), and those of the labels."""
    data, places, at = bytearray(), [], {}

    def cell(v, size: int):
        if isinstance(v, Ref):
            places.append(len(data))
        data.extend(b'\0' * 4 if isinstance(v, Ref) else (v & (1 << 8 * size) - 1).to_bytes(size, 'big'))

    refs = []
    records = [*p.records, *(Record(t, 'table', v) for t, v in (('trees', p.trees), ('strings', p.strings), ('images', p.images)))]
    for r in records:
        data += bytes(len(data) % 2)
        at.setdefault('objects', len(data)) if r.kind == 'OBJECT' else None
        if r.label:
            at[r.label] = len(data)
        if r.kind in ('text', 'words'):
            data += r.values[0]
            continue
        for v, size in zip(r.values, 'l' * len(r.values) if r.kind == 'table' else FIELDS[r.kind]):
            refs += [v.label] if isinstance(v, Ref) else []
            cell(v, 4 if size == 'l' else 2)
    data += bytes(len(data) % 2)
    for o, label in zip(places, refs):
        data[o:o + 4] = at[label].to_bytes(4, 'big')
    return bytes(data), places, at


def _pascal(p: Program, name: str, title: str) -> list[str]:
    data, places, at = binary(p)
    count = len(p.of('OBJECT'))
    # two words for each place, because numbers of 16 bits would only reach 64 KB
    where = [w for o in places for w in (o >> 16, o & 0xFFFF)] or [0, 0]
    table = lambda what, n: [f'FUNCTION {name}_{what}(n: INTEGER): POINTER;', 'VAR p: rsc_pointer;', 'BEGIN',
                             f'  p := POINTER(LONGINT(@rsc_data) + {at[what + "s"]} + LONGINT(n) * 4);', f'  {name}_{what} := POINTER(p^)', 'END;', '']
    return [
        f'(* {title} *)', f'(* {MARK} (pascal) *)', '(* Changes are overwritten when the resource is saved *)', '',
        f'UNIT {name};', '', 'INTERFACE', '',
        '(* Call this once after appl_init, with the size of a character from graf_handle and the width of the screen in pixels;',
        '   then the functions return what rsrc_gaddr would: trees, free strings and free images (BITBLK) by number. *)',
        f'PROCEDURE {name}_init(wchar, hchar, width: INTEGER);',
        *(f'FUNCTION {name}_{t}(n: INTEGER): POINTER;' for t in ('tree', 'string', 'image')), '', 'IMPLEMENTATION', '',
        '{$R-}', '', 'TYPE', '  rsc_pointer = ^LONGINT;', '  rsc_word = ^WORD;', '', 'CONST',
        '  rsc_done: BOOLEAN = FALSE;', f'  rsc_data: ARRAY[0..{len(data) // 2 - 1}] OF WORD = (', *_rows([f'${v:04X}' for v in _words(data)], 12, '    '), '  );',
        '  (* where addresses go: offset DIV 65536, offset MOD 65536 *)',
        f'  rsc_places: ARRAY[0..{len(where) - 1}] OF WORD = (', *_rows([f'${v:04X}' for v in where], 12, '    '), '  );', '',
        f'PROCEDURE {name}_init(wchar, hchar, width: INTEGER);', 'VAR base, i, at: LONGINT;', '    p: rsc_pointer;', '',
        '  (* characters in the low byte, pixels with a sign in the high byte *)',
        '  PROCEDURE fix(at: LONGINT; cell: INTEGER; wide: BOOLEAN);', '  VAR v: rsc_word;', '      chars, pixels: INTEGER;', '  BEGIN',
        '    v := POINTER(at);', '    chars := v^ AND $FF;', '    pixels := (v^ SHR 8) AND $FF;', '    IF pixels > 128 THEN pixels := pixels - 256;',
        '    IF wide AND (chars = 80) THEN v^ := width + pixels', '    ELSE v^ := chars * cell + pixels', '  END;', '',
        'BEGIN', '  IF rsc_done THEN EXIT;', '  rsc_done := TRUE;', '  base := LONGINT(@rsc_data);',
        f'  FOR i := 0 TO {len(places) - 1} DO', '  BEGIN',
        '    p := POINTER(base + LONGINT(rsc_places[i * 2]) * 65536 + LONGINT(rsc_places[i * 2 + 1]));', '    p^ := p^ + base', '  END;',
        f'  FOR i := 0 TO {count - 1} DO', '  BEGIN', f'    at := base + {at.get("objects", 0)} + i * 24 + 16;',
        '    fix(at, wchar, FALSE);', '    fix(at + 2, hchar, FALSE);', '    fix(at + 4, wchar, TRUE);', '    fix(at + 6, hchar, FALSE)', '  END', 'END;', '',
        *table('tree', p.trees), *table('string', p.strings), *table('image', p.images), 'END.']


def generate(doc: Document, language: str, title: str, name: str) -> tuple[str, list[str]]:
    """name: what the names in the file begin with. Returns the text and what is missing in it."""
    p = collect(doc)
    lines = {'c': _c, 'asm': _asm, 'pascal': _pascal}[language](p, name, header._plain(title))
    return '\r\n'.join('\n'.join(lines).split('\n') + ['']), p.problems


def name_for(path: Path) -> str:
    """What the names in a file begin with; for Pascal this has to be the name of the file."""
    name = re.sub(r'\W', '_', path.stem.lower(), flags=re.A)
    name = name if name[:1].isalpha() else 'r_' + name
    return name if path.suffix.lower() == '.pas' else name + '_rsc'


def find(rsc_path: Path) -> dict[Path, str]:
    """The files next to the resource written by this module, with their languages."""
    return header.marked(rsc_path, MARK, LANGUAGES)


def write(doc: Document, path: str | Path, language: str, title: str | None = None) -> list[str]:
    """Returns what is missing in the file."""
    path = Path(path)
    text, problems = generate(doc, language, title or doc.path.name, name_for(path))
    doc._write(path, text.encode('ascii', 'replace'), MARK)
    return problems
