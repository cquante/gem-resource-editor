# SPDX-License-Identifier: GPL-2.0-or-later
"""The resource as source code: C goes through a compiler, assembler and Pascal through small readers of their data."""
import re
import shutil
import subprocess
import sys
import unittest

import common
import editor
import header
import objdraw
import source
from document import Document
from PyQt6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])
HEADER = '''
#include <stdio.h>
typedef union { long index; void *p; } OBSPEC;
typedef struct { short ob_next, ob_head, ob_tail; unsigned short ob_type, ob_flags, ob_state; OBSPEC ob_spec; short ob_x, ob_y, ob_width, ob_height; } OBJECT;
typedef struct { char *te_ptext, *te_ptmplt, *te_pvalid; short v[8]; } TEDINFO;
typedef struct { short *ib_pmask, *ib_pdata; char *ib_ptext; short v[11]; } ICONBLK;
typedef struct { short *bi_pdata; short v[5]; } BITBLK;
static int fixed = 0;
static short rsrc_obfix(OBJECT *o, short n) { fixed += o != 0 && n >= 0; return 1; }
'''
MAIN = '''
#include "test.rsh"
static void hex(const char *s) { for (; *s; s++) printf("%02X", (unsigned char)*s); printf("."); }
static void words(const short *w, int n) { while (n--) printf("%04X", (unsigned short)*w++); }
int main(void)
{
    int t, i, k;
    test_rsc_init(); test_rsc_init();
    printf("%d\\n", fixed);
    for (t = 0; t < (int)(sizeof test_rsc_tree / sizeof *test_rsc_tree); t++)
        for (i = 0; ; i++) {
            OBJECT *o = test_rsc_tree[t] + i;
            int type = o->ob_type & 255;
            printf("%d %d %d %d %d %d %d %d %d %d %d ", t, o->ob_next, o->ob_head, o->ob_tail, o->ob_type, o->ob_flags, o->ob_state,
                   (unsigned short)o->ob_x, (unsigned short)o->ob_y, (unsigned short)o->ob_width, (unsigned short)o->ob_height);
            if (type == 26 || type == 28 || type == 32) hex(o->ob_spec.p);
            else if (type == 21 || type == 22 || type == 29 || type == 30) { TEDINFO *p = o->ob_spec.p; hex(p->te_ptext); hex(p->te_ptmplt); hex(p->te_pvalid); for (k = 0; k < 8; k++) printf("%d,", p->v[k]); }
            else if (type == 31) { ICONBLK *p = o->ob_spec.p; hex(p->ib_ptext); words(p->ib_pdata, p->v[5] / 16 * p->v[6]); }
            else if (type == 23) { BITBLK *p = o->ob_spec.p; words(p->bi_pdata, p->v[0] / 2 * p->v[1]); }
            else printf("%08lX", o->ob_spec.index);
            printf("\\n");
            if (o->ob_flags & 0x20) break;
        }
    for (i = 0; i < (int)(sizeof test_rsc_string / sizeof *test_rsc_string); i++) { hex(test_rsc_string[i]); printf("\\n"); }
    words(test_rsc_image[0]->bi_pdata, test_rsc_image[0]->v[0] / 2 * test_rsc_image[0]->v[1]);
    return 0;
}
'''


def expected(doc) -> str:
    """What the C program above prints, taken from the document."""
    text = lambda b: b.hex().upper() + '.'
    lines = [str(sum(len(e.state.objects) for e in doc.trees))]
    for t, e in enumerate(doc.trees):
        for o, s in zip(e.tree.objects, e.state.objects):
            mono = o.type == objdraw.G_CICON
            typ = (objdraw.G_ICON if mono else o.type) | o.ext_type << 8
            line = f'{t} {o.next} {o.head} {o.tail} {typ} {o.flags} {o.state} {o.x} {o.y} {o.w} {o.h} '
            if s.text is not None:
                line += text(s.text)
            elif o.ted:
                d = o.ted
                line += text(d.text) + text(d.template) + text(d.valid) + ''.join(
                    f'{v - 65536 if v > 32767 else v},' for v in (d.font, d.fontid, d.just, d.color, d.fontsize, d.thickness, d.txtlen, d.tmplen))
            elif o.item:
                v = o.item.levels[0][0] if mono else o.item.variants[1]
                line += ('' if o.type == objdraw.G_IMAGE else text(o.item.text_raw)) + v.data.bits.hex().upper()
            else:
                line += f'{o.spec:08X}'
            lines.append(line)
    lines += [text(e.state.text) for e in doc.texts if e.kind != 'ted']
    return '\n'.join([*lines, doc._free_images()[0][1].items[0].variants[1].data.bits.hex().upper()])


def assemble(text: str, base: str) -> bytes:
    """The data directives of an assembler file; addresses count from the start."""
    out, labels, fixes = bytearray(), {}, []
    for line in text.splitlines():
        line = re.match(r"(?:[^;']|'[^']*')*", line)[0].rstrip()
        if m := re.match(r'(\w+):', line):
            labels[m[1]] = len(out)
        elif m := re.match(r'\tdc\.([bwl])\t(.*)', line):
            size = {'b': 1, 'w': 2, 'l': 4}[m[1]]
            for cell in re.findall(r"'[^']*'|[^, ]+", m[2]):
                if cell[0] == "'":
                    out += cell[1:-1].encode()
                elif cell.startswith(base):
                    fixes.append((len(out), cell))
                    out += bytes(4)
                else:
                    v = int(cell[1:], 16) if cell[0] == '$' else int(cell)
                    out += (v & (1 << 8 * size) - 1).to_bytes(size, 'big')
        elif line == '\teven':
            out += bytes(len(out) % 2)
    for o, name in fixes:
        out[o:o + 4] = labels[name].to_bytes(4, 'big')
    return bytes(out)


class Source(unittest.TestCase):
    def test_c(self):
        compiler = shutil.which('gcc') or shutil.which('cc')
        if not compiler:
            self.skipTest('no C compiler')
        for kw in common.FORMATS:
            doc = common.document(**kw)
            string = doc.of_kind('string')[0]
            doc.edit(string, type(string.state)('äß "x" \\ ??/ 1'.encode('cp437') + b'\x0e12' + b'y' * 70))
            folder = doc.path.parent
            source.write(doc, folder / 'test.rsh', 'c')
            for name in ('gem.h', 'aes.h'):
                (folder / name).write_text(HEADER)
            (folder / 'main.c').write_text(MAIN)
            run = subprocess.run([compiler, '-std=c89', '-Wall', '-Werror', '-Wno-missing-braces', '-I', str(folder), '-o', str(folder / 'main'), str(folder / 'main.c')],
                                 capture_output=True, text=True)
            self.assertEqual((run.returncode, run.stderr), (0, ''))
            self.assertEqual(subprocess.run([str(folder / 'main')], capture_output=True, text=True).stdout, expected(doc))

    def test_assembler_and_pascal(self):
        doc = common.document()
        data, places, at = source.binary(source.collect(doc))
        text = source.generate(doc, 'asm', 'x', 'test_rsc')[0]
        text.encode('ascii')
        self.assertEqual(assemble(text, 'test_rsc_'), data)
        self.assertIn(f'test_rsc_count\tequ\t{sum(len(e.state.objects) for e in doc.trees)}', text)
        text = source.generate(doc, 'pascal', 'x', 'test')[0]
        arrays = [[int(v, 16) for v in re.findall(r'\$([0-9A-F]{4})', part)] for part in re.findall(r'OF WORD = \((.*?)\);', text, re.S)]
        self.assertEqual(b''.join(v.to_bytes(2, 'big') for v in arrays[0]), data)
        self.assertEqual([h << 16 | v for h, v in zip(arrays[1][::2], arrays[1][1::2])], places)
        self.assertIn(f'+ {at["trees"]} + LONGINT(n) * 4', text)
        self.assertEqual(text.upper().count('BEGIN'), len(re.findall(r'\bEND\b', text.upper())) - 1)     # and that of the unit

    def test_pascal_runs(self):
        """The unit on this computer: like the program, but the halves of its longs are swapped for a little-endian processor."""
        compiler = shutil.which('fpc')
        if not compiler or sys.byteorder != 'little' or not sys.platform.startswith('linux'):
            self.skipTest('no Free Pascal')
        doc = common.document()
        dialog = doc.of_kind('dialog')[0]
        doc.edit(dialog, dialog.state.with_obj(1, x=0xFE03, w=80))      # two pixels to the left, and as wide as the screen
        doc.save()
        doc = Document(doc.path)
        data, places, at = source.binary(source.collect(doc))
        words = [data[i:i + 2].hex().upper() for i in range(0, len(data), 2)]
        for p in places:
            words[p // 2], words[p // 2 + 1] = words[p // 2 + 1], words[p // 2]
        text = source.generate(doc, 'pascal', 'x', 'test')[0]
        start, end = text.index('OF WORD = (') + 11, text.index(');', text.index('OF WORD = ('))
        text = text[:start] + ',\n'.join('$' + w for w in words) + text[end:]
        cells, folder = [], doc.path.parent
        sign = lambda v: v - 256 if v > 128 else v
        for e in doc.trees:
            for o in e.state.objects:
                size = lambda v, cell, wide: 640 + sign(v >> 8) if wide and v & 255 == 80 else (v & 255) * cell + sign(v >> 8)
                cells += [size(o.x, 8, False), size(o.y, 16, False), size(o.w, 8, True), size(o.h, 16, False)]
        counts = [len(e.state.objects) for e in doc.trees]
        (folder / 'test.pas').write_text(text)
        (folder / 'run.pas').write_text(f"""PROGRAM run;
USES test;
TYPE pw = ^words; words = ARRAY[0..9999] OF WORD;
CONST counts: ARRAY[0..{len(counts) - 1}] OF LONGINT = ({', '.join(map(str, counts))});
VAR t, i, k: LONGINT;
BEGIN
  test_init(8, 16, 640); test_init(8, 16, 640);
  FOR t := 0 TO {len(counts) - 1} DO
    FOR i := 0 TO counts[t] - 1 DO
      FOR k := 8 TO 11 DO WRITELN(SMALLINT(pw(test_tree(t))^[i * 12 + k]));
  FOR i := 0 TO 4 DO WRITE(pw(test_string(0))^[i], ' ');
  WRITELN(pw(test_image(0))^[2])
END.
""")
        string = next(e for e in doc.texts if e.kind != 'ted').state.text.ljust(10, b'\0')[:10]
        last = [str(int.from_bytes(string[i:i + 2], 'big')) for i in range(0, 10, 2)]
        image = doc._free_images()[0][1].items[0].variants[1].data
        for mode in ('fpc', 'tp', 'objfpc', 'delphi'):
            run = subprocess.run([compiler, '-M' + mode, '-B', 'run.pas'], cwd=folder, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stdout)
            lines = subprocess.run([str(folder / 'run')], capture_output=True, text=True).stdout.splitlines()
            self.assertEqual([int(v) for v in lines[:-1]], cells, mode)
            self.assertEqual(lines[-1].split(), last + [str(image.w // 8)], mode)

    def test_renewed_when_saving(self):
        doc = common.document()
        for language, (_, suffix) in source.LANGUAGES.items():
            source.write(doc, doc.path.with_suffix(suffix), language)
        doc.write_constants(doc.path.with_suffix('.h'), 'c')
        self.assertEqual(set(source.find(doc.path).values()), {'c', 'pascal', 'asm'})
        self.assertEqual(list(header.find(doc.path).values()), ['c'])                # neither takes the files of the other
        string = doc.of_kind('string')[0]
        doc.edit(string, type(string.state)(b'erneuert'))
        doc.save()
        self.assertEqual(doc.name_notes, [])
        self.assertIn('"erneuert"', doc.path.with_suffix('.rsh').read_text())
        self.assertIn("'erneuert'", doc.path.with_suffix('.s').read_text())
        self.assertEqual(source.binary(source.collect(Document(doc.path))), source.binary(source.collect(doc)))
        self.assertEqual(list(doc.path.parent.glob('*.rsh.bak')), [])

    def test_problems(self):
        doc = common.document()
        dialog = doc.of_kind('dialog')[0]
        doc.edit(dialog, dialog.state.with_obj(7, type=objdraw.G_USERDEF, spec=None))
        problems = source.collect(doc).problems
        self.assertEqual(len(problems), 2)
        self.assertIn('T0.O7', problems[1])

    def test_window(self):
        w = editor.MainWindow()
        w.load(common.sample())
        target = w.doc.path.with_suffix('.pas')
        ask, warn = editor.QFileDialog.getSaveFileName, editor.QMessageBox.warning
        editor.QFileDialog.getSaveFileName = lambda *a: (str(target), '')
        shown = []
        editor.QMessageBox.warning = lambda *a: shown.append(a[2])
        try:
            w.write_source('pascal')
        finally:
            editor.QFileDialog.getSaveFileName, editor.QMessageBox.warning = ask, warn
        self.assertIn('UNIT test;', target.read_text())
        self.assertIn('Farb-Icons', shown[0])


if __name__ == '__main__':
    unittest.main()
