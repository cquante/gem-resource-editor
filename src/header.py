# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Files with the numbers of all named elements and objects as constants for C, Pascal, GFA-Basic
and assembler.

A file written by this program carries a mark that also tells the language, and is renewed
whenever the resource is saved. Files from elsewhere are never touched on their own.
"""

from __future__ import annotations

import re
import textwrap
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import rsc
from i18n import N_, tr

MARK = 'Created by GEM-RSC-Editor'
NAME = r'[A-Za-z_][A-Za-z0-9_]*'
UMLAUTS = str.maketrans({'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'ß': 'ss', 'Ä': 'AE', 'Ö': 'OE', 'Ü': 'UE'})
BESIDE = 70                            # characters for the note in the line of a constant
KINDS = {rsc.DEF_MENU: 'menu', rsc.DEF_DIALOG: 'form/dialog', rsc.DEF_ALERT: 'alert', rsc.DEF_STRING: 'free string',
         rsc.DEF_IMAGE: 'free image'}


@dataclass(frozen=True)
class Language:
    title: str                         # shown to the user
    suffix: str
    define: str                        # one constant: name, value, note
    comment: str                       # a line of its own
    reserved: frozenset[str]           # not possible as a name
    ignore_case: bool = False
    name: str = NAME
    before: str = ''                   # line before the first constant
    lower: bool = False                # write names in lower case
    end: str = ''                      # last comment

    def usable(self, name: str) -> bool:
        return re.fullmatch(self.name, name) is not None and (
            name.lower() if self.ignore_case else name) not in self.reserved


LANGUAGES = {
    'c': Language(N_('C-Header'), '.h', '#define {name:<24} {value:>3}  /* {note} */', '/* {text} */', frozenset('''
        auto break case char const continue default do double else enum extern float for goto if inline int long
        register restrict return short signed sizeof static struct switch typedef union unsigned void volatile
        while'''.split())),
    # Pure Pascal and Free Pascal, included with {$I NAME.INC}; the words of both, as either may read the file
    'pascal': Language(N_('Pascal'), '.inc', '  {name:<24} = {value:>3};  (* {note} *)', '(* {text} *)', frozenset('''
        absolute and array as asm begin case class const constructor destructor dispinterface div do downto else end
        except exports external file finalization finally for forward function goto if implementation in inherited
        initialization inline interface is label library mod nil not object of on operator or out packed procedure
        program property raise record repeat resourcestring self set shl shr string then threadvar to try type unit
        until uses var while with xor'''.split()), ignore_case=True, before='CONST'),
    # To be read with MERGE. LET allows the names of commands; operators and functions remain impossible,
    # because an expression could not tell them from the variable.
    'gfa': Language(N_('GFA-Basic'), '.lst', 'LET {name}&={value} ! {note}', "' {text}", frozenset('''
        and or xor not imp eqv div mod true false pi abs add asc atn bin btst byte card char chr cos crscol crslin
        cvd cvf cvi cvl cvs date deg dfree dir dpeek eof err even exist exp fix form frac fre frms hex inkey inp
        input instr int left len loc lof log lower lpeek max mid min mki mkl mks mousek mousex mousey mul odd oct
        peek point pos pred rad ran rand random right rinstr rnd round scrp shl shr sgn sin space spc sqr str
        string succ sub swap tab tan time timer trim trunc upper val varptr word'''.split()),
        ignore_case=True, name=r'[A-Za-z][A-Za-z0-9_]*', lower=True, end='End of resource constants'),
    # Devpac, Pure Assembler, vasm (mot syntax)
    'asm': Language(N_('Assembler'), '.i', '{name:<24} equ {value:<3} ; {note}', '; {text}', frozenset(
        [f'{r}{n}' for r in 'ad' for n in range(8)] + [f'fp{n}' for n in range(8)] + 'sp ssp usp pc sr ccr'.split()
        + [f'{r}{n}'.upper() for r in 'ad' for n in range(8)] + [f'FP{n}' for n in range(8)]
        + 'SP SSP USP PC SR CCR'.split())),
}


def _plain(text: str) -> str:
    """Names come from files; only what is safe inside every kind of comment may get there."""
    return re.sub(r'[^A-Za-z0-9_ .+-]', '?', text)


def _remark(text: str) -> str:
    """A comment of the user in ASCII, without anything that could end a comment or start another one."""
    text = re.sub('([ÄÖÜ])(?=[a-zäöüß])', lambda m: m[1].translate(UMLAUTS).title(), text)        # Öffnen: Oeffnen
    text = unicodedata.normalize('NFKD', text.translate(UMLAUTS)).translate(str.maketrans('{}\\*', '()/x'))
    text = ''.join(c for c in text if not unicodedata.combining(c))
    return re.sub(r'[^A-Za-z0-9_ .,:;+=<>"\'()\[\]/&%#!?-]', '?', text)


def prefix(name: str, count: int, between: str) -> str:
    """What the names of the objects in a tree of this name begin with; empty without a name."""
    return name[:count].rstrip('_') + between if name and count else ''


def name_from(text: str, limit: int) -> str:
    """A name for constants made from any text, such as a file name; empty if nothing usable is left."""
    text = unicodedata.normalize('NFKD', unicodedata.normalize('NFC', text).translate(UMLAUTS))
    text = re.sub(r'[^A-Z0-9]+', '_', ''.join(c for c in text if not unicodedata.combining(c)).upper()).strip('_')
    return ('IMG_' + text if text[:1].isdigit() else text)[:limit].rstrip('_')


def generate(names: dict, types: dict[tuple[int, int], int], title: str, language: str = 'c',
             notes: dict[tuple[str, int, int], str] | None = None) -> tuple[str, list[str]]:
    """
    names: see namefiles.Names; types: object type by tree and object; notes: comments by the same keys as
    the names, short ones go into the line of the constant, others above it. Returns the text and
    complaints; what cannot be defined is left in the text as a comment.
    """
    lang = LANGUAGES[language]
    comment = lambda text: lang.comment.format(text=text)
    lines = [comment(f'Resource indices of {_plain(title)}'), comment(f'{MARK} ({language})'),
             comment('Changes are overwritten when the resource is saved')]
    problems: list[str] = []
    seen: dict[str, int] = {}
    order = {'tree': 0, 'object': 0, 'string': 1, 'image': 2}
    section = None
    for (table, index, obj), (name, kind) in sorted(
            names.items(), key=lambda e: (order[e[0][0]], e[0][1], e[0][0] == 'object', e[0][2])):
        value = obj if table == 'object' else index
        if table == 'object':
            tree = names.get(('tree', index, 0), ('', 0))[0]
            note = f'{rsc.OBJ_TYPES.get(types.get((index, obj)), "object").removeprefix("G_")} in tree {_plain(tree) or index}'
        else:
            note = KINDS.get(kind, 'tree')
        here = (order[table], index if order[table] == 0 else 0)
        if here != section:
            lines.append(comment('').rstrip() if language == 'gfa' else '')
            section = here
        key = name.lower() if lang.ignore_case else name
        if not lang.usable(name):
            problems.append(tr('{language}: „{name}“ ist dort kein zulässiger Name', language=tr(lang.title), name=name))
            lines.append(comment(f'not a valid name: {_plain(name)} {value}, {note}'))
        elif seen.get(key, value) != value:
            problems.append(tr('{language}: „{name}“ ist mehrfach mit verschiedenen Nummern vergeben',
                               language=tr(lang.title), name=name))
            lines.append(comment(f'already defined: {name} {value}, {note}'))
        elif key in seen:
            lines.append(comment(f'same as above: {name} {value}, {note}'))
        else:
            if lang.before and not seen:
                lines.append(lang.before)
            seen[key] = value
            remarks = [_remark(r) for r in (notes or {}).get((table, index, obj), '').split('\n') if r.strip()]
            if len(remarks) == 1 and len(note) + len(remarks[0]) <= BESIDE:
                note += f': {remarks[0].strip()}'
            else:
                lines += [comment(part) for r in remarks for part in textwrap.wrap(r, 90)]
            lines.append(lang.define.format(name=key if lang.lower else name, value=value, note=note))
    if lang.end:
        lines.append(comment(lang.end))
    return '\r\n'.join(lines + ['']), problems


def marked(rsc_path: Path, mark: str, languages) -> dict[Path, str]:
    """Files with the name of the resource that carry the mark, with their languages."""
    out = {}
    try:
        for p in sorted(rsc_path.parent.iterdir()):
            if p.stem.lower() == rsc_path.stem.lower() and p.suffix and p != rsc_path and p.is_file():
                with p.open('rb') as f:
                    m = re.search(re.escape(mark).encode() + rb'(?: \((\w+)\))?', f.read(400))
                if m:
                    language = (m[1] or b'c').decode()         # version 0.6 only wrote C and did not say so
                    if language in languages:
                        out[p] = language
    except OSError:
        pass
    return out


def find(rsc_path: Path) -> dict[Path, str]:
    """The files next to the resource written by this program, with their languages."""
    return marked(rsc_path, MARK, LANGUAGES)
