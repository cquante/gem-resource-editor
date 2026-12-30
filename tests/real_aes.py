#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Has a real AES draw the dialogs and menus of a resource and compares every pixel with the drawing of the editor.

  python3 tests/real_aes.py --rom TOS206DE.IMG FILE.RSC
  python3 tests/real_aes.py --rom etos512de.img --pictures /tmp/pictures FILE.RSC

Needs a QEMU with the Atari machines (qemu-system-m68k -M help lists atari-st), the mtools and a ROM of TOS 1.04 or later
or of EmuTOS. It is not among the tests that run.py starts. The machine is chosen by the ROM: Atari ST, STE and Mega STE
with a monochrome monitor, TT in 640 × 480 with 16 colors. QEMU runs without window and sound. For TOS 4, Hatari
takes the place of QEMU and mtools, as a Falcon in 640 × 480 with 16 or 256 colors. TOS 4.00 hangs if a dialog has a G_CICON.

Alerts are shown with form_alert(). The icons of Atari's TOS look different from ours and are not compared.

A small program starts from a floppy disk or, on the Falcon, from a folder as hard disk, loads the resource as the editor writes it with rsrc_load(), draws one tree
after the other and writes the screen memory to files. Trees with G_USERDEF are left out, their drawing is up to the
program, and those with templates of more than 80 characters, for which the buffer of the AES is too small.
"""
import argparse
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import common
import alerts
import dialogs
import objdraw
import palettes
from document import Document
from objdraw import G_CICON, G_USERDEF

AT = 16                                # where dialogs are drawn, in pixels from the top left
STACK = 16384
WAIT = 60                              # frames until an alert is drawn
BOOT = 90                              # seconds until the last picture has to be there
MAX_TEMPLATE = 80
BITS = [bytes(b >> (7 - i) & 1 for i in range(8)) for b in range(256)]


# --------------------------------------------------------------------------- The machine

@dataclass
class Machine:
    name: str
    cpu: str | None
    mode: str                          # key of SCREEN_MODES
    floppy: int                        # KB
    emutos: bool
    threed: bool | str = False         # what the AES knows: 3D objects, see Drawer,
    lines: bool = False                # lines as separators and below titles,
    icons: bool = False                # color icons
    waits: bool = False                # for a hard disk after the memory test, unless a key is pressed

    @property
    def size(self) -> int:
        """Bytes of the screen memory."""
        m = objdraw.SCREEN_MODES[self.mode]
        return m.width * m.height * m.planes // 8


def machine_for(rom: bytes) -> Machine:
    version, emutos = int.from_bytes(rom[2:4], 'big'), rom[0x2C:0x30] == b'ETOS'
    if emutos:
        if len(rom) >= 1 << 19:
            return Machine('atari-tt', None, 'vga16', 1440, True, threed=True, lines=True, icons=True)
        more = len(rom) >= 1 << 18                             # see TARGET_192 and TARGET_256 in config.h
        return Machine('atari-st', None, 'st-high', 720, True, lines=more, icons=more)
    if version >= 0x400:
        return Machine('falcon', None, 'vga16', 0, False, threed='tos4' if version >= 0x402 else '', icons=True)  # not in QEMU, but in Hatari
    if version >= 0x300:                                       # TOS 3 does not run on the 68060 that this TT may have by default
        return Machine('atari-tt', 'm68030', 'vga16', 1440, False, threed='', waits=True)
    if version >= 0x205:
        return Machine('atari-megaste', None, 'st-high', 1440, False, threed='', waits=True)
    if version < 0x104:
        sys.exit('Vor TOS 1.04 startet kein GEM-Programm von selbst.')
    return Machine('atari-ste' if version >= 0x106 else 'atari-st', None, 'st-high', 720, False, threed='')


FALCON_MODES = {'vga16': 0x1A, 'vga256': 0x1B}                 # VGA, 80 columns: 640 × 480


def nvram(mode: int) -> bytes:
    """The battery-backed memory of the Falcon with the resolution to start in."""
    b = bytearray(50)
    b[8:10], b[14:17] = b'\x11\x2f', bytes((mode >> 8, mode & 0xFF, 0x87))
    b[49] = sum(b[:48]) & 0xFF
    b[48] = ~b[49] & 0xFF
    return bytes(b)


def desktop_info(m: Machine) -> dict[str, str]:
    """The files that start the program, #Z, and set the resolution, #E."""
    start = f'#Z 01 {"C" if m.name == "falcon" else "A"}:\\REAL.PRG@ '
    if m.emutos:
        return {'EMUDESK.INF': '\r\n'.join(['#R 01', start, f'#E 1A E1 FF {"04" if m.mode == "vga16" else "00"} 00', ''])}
    head = ['#a000000', '#b000000', '#c7770007000600070055200505552220770557075055507703111103', '#d' + ' ' * 45]
    windows = ['#W 00 00 02 0B 26 09 00 @'] * 3
    drives = ['#M 00 00 00 FF A FLOPPY DISK@ @ ', '#T 00 03 02 FF   TRASH@ @ ']
    return {'DESKTOP.INF': '\r\n'.join([*head, start, '#E 18 11 ', *windows, *drives, '#F FF 04   @ *.*@ ', '#D FF 01   @ *.*@ ', '#G 03 FF   *.PRG@ @ ', '']) + '\x1a',
            'NEWDESK.INF': '\r\n'.join([*head, start, f'#E 18 03 00 06 00 {FALCON_MODES[m.mode]:02X} 00 00 00 00 ' if m.name == 'falcon' else
                                        f'#E 18 {"04" if m.mode == "vga16" else "01"} 00 06 ', *windows, *drives,
                                        '#N FF 04 000 @ *.*@ @ ', '#D FF 01 000 @ *.*@ @ ', '#G 03 FF 000 *.PRG@ @ @ ', ''])}


# --------------------------------------------------------------------------- The program

@dataclass(frozen=True)
class Shot:
    what: str                          # 'dialog', 'bar' (of a menu), 'box' or 'alert'
    tree: int                          # of alerts the number among them
    obj: int = 0

    def __str__(self) -> str:
        return f'{ {"dialog": "Dialog", "bar": "Menüleiste", "box": "Menükasten", "alert": "Alert"}[self.what]} {self.tree}' + (f', Objekt {self.obj}' if self.obj else '')


class Program:
    """68000 code with labels, as a file for GEMDOS."""

    def __init__(self, buffer: int):
        self.code, self.labels, self.uses, self.blocks = bytearray(), {}, [], []
        self.bss = STACK + buffer

    def words(self, *values: int):
        for v in values:
            self.code += (v & 0xFFFF).to_bytes(2, 'big')

    def long(self, v: int):
        self.code += v.to_bytes(4, 'big')

    def ref(self, label: str):
        self.uses.append((len(self.code), label))
        self.long(0)

    def label(self, name: str):
        self.code += bytes(len(self.code) % 2)
        self.labels[name] = len(self.code)

    def aes(self, name: str, op: int, intin: list[int], addrin: list[str | None], addrout: int = 0):
        self.blocks.append((name, op, intin, addrin, addrout))
        self.words(0x223C); self.ref('pb_' + name)             # move.l #pb,d1
        self.words(0x303C, 200, 0x4E42)                        # move.w #200,d0; trap #2

    def create(self, filename: str):
        self.words(0x4267, 0x2F3C); self.ref(filename)         # clr.w -(sp); move.l #name,-(sp)
        self.words(0x3F3C, 0x3C, 0x4E41, 0x508F, 0x3C00)       # Fcreate; addq.l #8,sp; move.w d0,d6

    def close(self):
        self.words(0x3F06, 0x3F3C, 0x3E, 0x4E41, 0x588F)       # Fclose(d6)

    def end(self):
        self.words(0x4267, 0x4E41)                             # Pterm0

    def tables(self):
        """The parameter blocks of all calls."""
        for name, op, intin, addrin, addrout in self.blocks:
            self.label('pb_' + name)
            for x in ('contrl_' + name, 'global', 'intin_' + name, 'intout_' + name, 'addrin_' + name, 'addrout_' + name):
                self.ref(x)
            self.label('contrl_' + name)
            self.words(op, len(intin), 1, len(addrin), addrout)
            self.label('intin_' + name)
            self.words(*intin or [0])
            self.label('addrin_' + name)
            for x in addrin or [None]:
                self.ref(x) if x else self.long(0)
            self.label('addrout_' + name)
            self.long(0)
            self.label('intout_' + name)
            self.words(*[0] * 8)
        self.label('global')
        self.words(*[0] * 16)

    def file(self) -> bytes:
        self.code += bytes(len(self.code) % 2)
        n = len(self.code)
        self.labels['stack'], self.labels['buffer'] = n + STACK - 4, n + STACK
        for at, name in self.uses:
            self.code[at:at + 4] = self.labels[name].to_bytes(4, 'big')
        places = sorted(at for at, _ in self.uses)
        table, last = bytearray(places[0].to_bytes(4, 'big')), places[0]
        for at in places[1:]:                                  # distances for relocating, 1 means 254 further
            table += b'\1' * ((at - last - 1) // 254) + bytes([(at - last - 1) % 254 + 1])
            last = at
        return struct.pack('>HIIIIIIH', 0x601A, n, 0, self.bss, 0, 0, 0, 0) + self.code + table + b'\0'


def _alerts(p: Program, size: int):
    """
    form_alert() returns only after a key: a routine in the vertical blank copies the screen
    some time after the call and puts a Return into the keyboard buffer.
    """
    p.words(0x3F3C, 1, 0x3F3C, 14, 0x4E4E, 0x588F, 0x23C0); p.ref('keys')              # Iorec(1)
    p.words(0x3F3C, 34, 0x4E4E, 0x548F, 0x23C0); p.ref('vectors')                      # Kbdvbase
    p.words(0x4879); p.ref('install'); p.words(0x3F3C, 38, 0x4E4E, 0x5C8F)             # Supexec
    p.words(0x6000); jump = len(p.code); p.words(0)                                    # bra behind the routines
    p.label('install')                                         # mouse to the top left corner, away from the alerts
    p.words(0x7E09)                                            # moveq #9,d7
    loop = len(p.code)
    p.words(0x2279); p.ref('vectors')                          # movea.l vectors,a1; movea.l 16(a1),a1; lea packet,a0
    p.words(0x2269, 16, 0x41F9); p.ref('packet')
    p.words(0x2F07, 0x2F08, 0x4E91, 0x588F, 0x2E1F, 0x51CF)    # save d7; mousevec(a0); dbra d7,loop
    p.words(loop - len(p.code))
    p.words(0x2078, 0x456, 0x4A98, 0x66FC, 0x213C); p.ref('frame')                     # into the first free place of _vblqueue
    p.words(0x4E75)
    p.label('frame')
    p.words(0x4A79); p.ref('count'); p.words(0x6602, 0x4E75)   # tst.w count; return if 0
    p.words(0x5379); p.ref('count'); p.words(0x6702, 0x4E75)   # subq.w #1,count; return if not yet 0
    p.words(0x2079); p.ref('screen'); p.words(0x43F9); p.ref('buffer')
    p.words(0x203C); p.long(size // 4)
    p.words(0x22D8, 0x5380, 0x66FA)                            # move.l (a0)+,(a1)+
    p.words(0x2079); p.ref('keys')
    p.words(0x3028, 8, 0x5840, 0xB068, 4, 0x6502, 0x7000)      # next place in the ring buffer
    p.words(0x2250, 0x23BC, 0x001C, 0x000D, 0, 0x3140, 8, 0x4E75)
    p.code[jump:jump + 2] = (len(p.code) - jump).to_bytes(2, 'big')


def program(shots: list[Shot], size: int, texts: list[bytes]) -> bytes:
    """texts: of all alerts."""
    p = Program(size)
    p.words(0x206F, 4, 0x4FF9); p.ref('stack')                 # movea.l 4(sp),a0; lea stack,sp
    p.words(0x2F3C); keep = len(p.code); p.long(0)             # Mshrink(0, a0, what is needed)
    p.words(0x2F08, 0x4267, 0x3F3C, 0x4A, 0x4E41, 0x4FEF, 12)
    p.aes('init', 10, [], [])                                  # appl_init
    p.aes('load', 110, [], ['resource'])                       # rsrc_load
    p.words(0x4A79); p.ref('intout_load')                      # tst.w intout; bne.s behind the next lines
    p.words(0x6600); jump = len(p.code) - 1
    p.create('failed'); p.close(); p.end()
    p.code[jump] = len(p.code) - jump - 1
    p.aes('mouse', 78, [256], [None])                          # graf_mouse(M_OFF)
    if any(s.what == 'alert' for s in shots):
        _alerts(p, size)
    for i, s in enumerate(shots):
        if s.what != 'alert':
            p.aes(f'get{i}', 112, [0, s.tree], [], 1)          # rsrc_gaddr(R_TREE)
            p.words(0x23F9); p.ref(f'addrout_get{i}'); p.ref(f'addrin_draw{i}')
        if s.what == 'dialog':
            p.words(0x2079); p.ref(f'addrin_draw{i}')          # ob_x and ob_y of the root
            p.words(0x317C, AT, 16, 0x317C, AT, 18)
        if s.what == 'box':                                    # menu_bar() changes the first box; the bar may be on another disk
            p.words(0x23F9); p.ref(f'addrout_get{i}'); p.ref(f'addrin_bar{i}')
            p.aes(f'bar{i}', 30, [1], [None])
        p.words(0x3F3C, 3, 0x4E4E, 0x548F, 0x23C0); p.ref('screen')          # Logbase
        p.words(0x2040, 0x223C); p.long(size // 4)             # clear the screen
        p.words(0x4298, 0x5381, 0x66FA)
        if s.what == 'bar':
            p.aes(f'draw{i}', 30, [1], [None])                 # menu_bar
        elif s.what == 'alert':
            p.words(0x33FC, WAIT); p.ref('count')              # move.w #WAIT,count
            p.aes(f'draw{i}', 52, [1], [f'text{i}'])           # form_alert
        else:
            p.aes(f'draw{i}', 42, [s.obj, 8, 0, 0, 640, 480], [None])        # objc_draw
        p.create(f'name{i}')
        if s.what == 'alert':                                  # Fwrite(d6, size, screen or buffer)
            p.words(0x2F3C); p.ref('buffer')
        else:
            p.words(0x2F39); p.ref('screen')
        p.words(0x2F3C); p.long(size)
        p.words(0x3F06, 0x3F3C, 0x40, 0x4E41, 0x4FEF, 12)
        p.close()
    p.end()
    p.tables()
    for name in ('screen', 'keys', 'vectors', 'count'):
        p.label(name)
        p.long(0)
    p.label('packet')
    p.code += b'\xf8\x81\x81\0'                               # the mouse has moved by -127, -127
    for i, s in enumerate(shots):
        if s.what == 'alert':
            p.label(f'text{i}')
            p.code += texts[s.tree] + b'\0'
    for name, text in (('resource', 'REAL.RSC'), ('failed', 'FAILED'), *((f'name{i}', f'S{i}.BIN') for i in range(len(shots)))):
        p.label(name)
        p.code += text.encode() + b'\0'
    p.code += bytes(len(p.code) % 2)
    p.code[keep:keep + 4] = (len(p.code) + p.bss + 256).to_bytes(4, 'big')
    return p.file()


# --------------------------------------------------------------------------- Running it

def run(qemu: str, rom: Path, m: Machine, resource: bytes, shots: list[Shot], texts: list[bytes]) -> tuple[list[bytes], str]:
    """The screen memory after each shot, and what went wrong."""
    with tempfile.TemporaryDirectory(dir=common.TMP) as folder:
        folder = Path(folder)
        disk = ['-i', str(folder / 'disk.img')]
        subprocess.run(['mformat', '-C', '-f', str(m.floppy), *disk, '::'], check=True)
        files = {'REAL.PRG': program(shots, m.size, texts), 'REAL.RSC': resource, **{n: t.encode('latin-1') for n, t in desktop_info(m).items()}}
        for name, data in files.items():
            (folder / name).write_bytes(data)
        subprocess.run(['mcopy', *disk, *(str(folder / n) for n in files), '::'], check=True)

        def fetch(name: str) -> bytes | None:
            r = subprocess.run(['mtype', *disk, f'::{name}'], capture_output=True)
            return r.stdout if r.returncode == 0 else None

        monitor = 'mono' if m.mode == 'st-high' else 'color'
        q = subprocess.Popen([qemu, '-audiodev', 'none,id=still', '-M', f'{m.name},monitor={monitor},fast-floppy=on,audiodev=still', *(['-cpu', m.cpu] if m.cpu else []),
                              '-bios', str(rom), '-drive', f'if=floppy,format=raw,file={folder / "disk.img"}', '-display', 'none', '-serial', 'none',
                              '-monitor', 'stdio'], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        start, why = time.time(), 'nicht alle Bilder kamen rechtzeitig'
        try:
            while time.time() - start < BOOT and q.poll() is None:
                time.sleep(1)
                if m.waits and 4 < time.time() - start < 45:
                    q.stdin.write('sendkey spc\n')
                    q.stdin.flush()
                if fetch('FAILED') is not None:
                    why = 'rsrc_load() hat die Datei nicht geladen'
                    break
                if len(fetch(f'S{len(shots) - 1}.BIN') or b'') == m.size:
                    why = ''
                    break
        except BrokenPipeError:
            pass
        if q.poll() is None:
            q.terminate()
        errors = q.communicate()[1]
        if why and 'terminating on signal' not in errors:
            why = errors.strip() or why
        return [fetch(f'S{i}.BIN') or b'' for i in range(len(shots))], why


def run_falcon(hatari: str, rom: Path, m: Machine, resource: bytes, shots: list[Shot], texts: list[bytes]) -> tuple[list[bytes], str]:
    """Like run(), with a folder as hard disk and settings of its own."""
    with tempfile.TemporaryDirectory(dir=common.TMP) as folder:
        disk, home = Path(folder) / 'disk', Path(folder) / 'home'
        disk.mkdir()
        (home / 'hatari').mkdir(parents=True)
        (home / 'hatari' / 'hatari.nvram').write_bytes(nvram(FALCON_MODES[m.mode]))
        for name, data in {'REAL.PRG': program(shots, m.size, texts), 'REAL.RSC': resource, 'NEWDESK.INF': desktop_info(m)['NEWDESK.INF'].encode('latin-1')}.items():
            (disk / name).write_bytes(data)
        q = subprocess.Popen([hatari, '--sound', 'off', '--confirm-quit', 'off', '--machine', 'falcon', '--dsp', 'none', '--monitor', 'vga', '--memsize', '4',
                              '--tos', str(rom), '--fast-forward', 'on', '--fast-boot', 'on', '--harddrive', str(disk)],
                             env={**os.environ, 'HOME': str(home), 'XDG_CONFIG_HOME': str(home), 'SDL_VIDEODRIVER': 'dummy', 'SDL_AUDIODRIVER': 'dummy'},
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        files, start, why = [disk / f'S{i}.BIN' for i in range(len(shots))], time.time(), 'nicht alle Bilder kamen rechtzeitig'
        while time.time() - start < BOOT and q.poll() is None:
            time.sleep(0.5)
            if (disk / 'FAILED').exists():
                why = 'rsrc_load() hat die Datei nicht geladen'
                break
            if files[-1].exists() and files[-1].stat().st_size == m.size:
                why = ''
                break
        if q.poll() is None:
            q.terminate()
        q.wait()
        return [f.read_bytes() if f.exists() else b'' for f in files], why


# --------------------------------------------------------------------------- Comparing

def registers(raw: bytes, mode: objdraw.ScreenMode) -> list[bytes]:
    """Rows of color registers; the planes of the Atari lie interleaved word by word."""
    out, pitch = [], mode.width * mode.planes // 8
    for y in range(mode.height):
        line, value = raw[y * pitch:(y + 1) * pitch], 0
        for p in range(mode.planes):
            plane = b''.join(BITS[line[i]] + BITS[line[i + 1]] for i in range(2 * p, pitch, 2 * mode.planes))
            value |= int.from_bytes(plane, 'big') << p
        out.append(value.to_bytes(mode.width, 'big'))
    return out


def drawing(doc: Document, shot: Shot, m: Machine) -> tuple[objdraw.Screen, int, int]:
    """What the editor draws, and the place of its top left corner on the screen."""
    mode, tree = objdraw.SCREEN_MODES[m.mode], doc.trees[shot.tree].tree
    if not m.icons:
        tree = dialogs.seen(tree, {o.obj for o in tree.objects if o.type == G_CICON}, False)
    if shot.what == 'dialog':
        lay = dialogs.layout(tree, mode, doc.names, as_menu=False)
        dx, dy = (AT - lay.parts[0][1], AT - lay.parts[0][2])
        lay.x0, lay.y0 = lay.x0 + dx, lay.y0 + dy
        lay.parts = [(ob, x + dx, y + dy) for ob, x, y in lay.parts]
    else:
        bar, menus, boxes = dialogs.menu_parts(tree)
        root = dialogs.convert(tree.root, mode, doc.names)
        lines = []
        if shot.what == 'bar':
            part, parent = bar, root
            x, y = root.x, root.y
            lines = [(0, mode.font.height + 2, mode.width - 1, mode.font.height + 2)]
        else:
            part = next(b for b in boxes if b.obj == shot.obj)
            if part is boxes[0]:
                part = dialogs.menu_fixup(tree, part) or part  # as menu_bar() leaves it
            parent = dialogs.convert(menus, mode, doc.names)
            x, y = root.x + parent.x, root.y + parent.y
        own = dialogs.convert(part, mode, doc.names)
        x, y = x + own.x, y + own.y
        top, covered = dialogs._subtree(part, mode, doc.names, x, y)
        if shot.what == 'bar':
            top.w = mode.width - top.x
            covered += dialogs._extent(top, x, y)
        lay = dialogs._finish(dialogs.Layout([(top, x, y)], lines=lines), covered)
    return dialogs.draw(lay, mode, m.threed, m.lines), lay.x0, lay.y0


def compare(real: list[bytes], scr: objdraw.Screen, x0: int, y0: int) -> tuple[list[bytes], list[tuple[int, int]]]:
    """Our drawing as rows of the screen, and the pixels that differ; what lies around our drawing does not count."""
    width = len(real[0])
    left, right = max(x0, 0), min(x0 + scr.w, width)
    ours, wrong = [bytes(width)] * len(real), []
    for y in range(max(y0, 0), min(y0 + scr.h, len(real))):
        at = (y - y0) * scr.w - x0
        row = bytes(scr.px[at + left:at + right])
        ours[y] = bytes(left) + row + bytes(width - right)
        if row != real[y][left:right]:
            wrong += [(x, y) for x in range(left, right) if ours[y][x] != real[y][x]]
    return ours, wrong


def picture(path: Path, ours: list[bytes], real: list[bytes], wrong: list[tuple[int, int]], planes: int):
    """The editor, the AES and the differences in red, side by side."""
    from PyQt6.QtGui import QImage
    colors = [bytes((c >> 16 & 255, c >> 8 & 255, c & 255)) for c in objdraw.hw_palette(palettes.PALETTES['tt'][1], planes)]
    marks = [bytearray(b'\xeb' * 3 * len(real[0])) for _ in real]
    for x, y in wrong:
        marks[y][3 * x:3 * x + 3] = b'\xff\0\0'
    data = b''.join(b''.join(colors[v] for v in a + b) + bytes(c) for a, b, c in zip(ours, real, marks))
    w = 3 * len(real[0])
    QImage(data, w, len(real), 3 * w, QImage.Format.Format_RGB888).save(str(path))


def alert(raw: bytes, m: Machine, real: list[bytes]) -> tuple[objdraw.Screen, int, int]:
    """Like drawing(). The AES chooses the place, so it is taken from the screen, which is empty but for the mouse in the corner."""
    rows = [y for y in range(20, len(real)) if any(real[y])]
    left = min((len(real[y]) - len(real[y].lstrip(b'\0')) for y in rows), default=0)
    right = max((len(real[y].rstrip(b'\0')) for y in rows), default=0)
    mode = objdraw.SCREEN_MODES[m.mode]
    drawer = objdraw.Drawer(mode, m.threed, m.lines)
    root = alerts.build(alerts.parse(raw), drawer, 1)
    x, y = left, rows[0] if rows else 0
    scr = objdraw.Screen(max(root.w + 6, right - left), max(root.h + 6, len(rows)), mode, x, y)
    drawer.draw(scr, root, 3, 3)                               # the outline is 3 pixels wide
    return scr, x, y


def shots_of(doc: Document) -> tuple[list[Shot], int]:
    """What there is to draw, and how many trees are left out."""
    out, left_out = [], 0
    for i, el in enumerate(doc.trees):
        if el.state is None or any(o.type == G_USERDEF or o.ted and len(o.ted.template) > MAX_TEMPLATE for o in el.tree.objects):
            left_out += 1
        elif el.kind == 'menu' and dialogs.menu_parts(el.tree):
            out.append(Shot('bar', i))
            out += [Shot('box', i, b.obj) for b in dialogs.menu_parts(el.tree)[2]]
        elif el.kind != 'menu':
            out.append(Shot('dialog', i))
    out += [Shot('alert', i) for i, _ in enumerate(doc.of_kind('alert'))]
    return out, left_out


def main() -> int:
    a = argparse.ArgumentParser(description='Vergleicht die Zeichnung des Editors mit der eines echten AES in QEMU.')
    a.add_argument('resource', type=Path)
    a.add_argument('--rom', type=Path, required=True, help='TOS ab 1.04 oder EmuTOS')
    a.add_argument('--qemu', default='qemu-system-m68k')
    a.add_argument('--hatari', default='hatari', help='für TOS 4')
    a.add_argument('--cpu', help='anderer Prozessor, etwa m68060')
    a.add_argument('--colors', type=int, choices=(16, 256), default=16, help='Farben auf dem Falcon')
    a.add_argument('--alerts', action='store_true', help='nur die Alerts')
    a.add_argument('--first', type=int, default=0, help='so viele Bilder überspringen')
    a.add_argument('--limit', type=int, default=40, help='höchstens so viele Bilder')
    a.add_argument('--pictures', type=Path, help='Ordner für Bilder der Unterschiede')
    o = a.parse_args()
    m = machine_for(o.rom.read_bytes())
    falcon = m.name == 'falcon'
    if o.colors == 256:
        if not falcon:
            sys.exit('256 Farben gibt es hier nur mit TOS 4.')
        m.mode = 'vga256'
    for tool in (o.hatari,) if falcon else (o.qemu, 'mformat', 'mcopy', 'mtype'):
        if shutil.which(tool) is None:
            sys.exit(f'{tool} fehlt.')
    m.cpu = o.cpu or m.cpu
    doc = Document(o.resource)
    if doc.res.large:                                          # rsrc_load() hangs or crashes instead of reporting an error
        sys.exit('Das große Format mit 32-Bit-Offsets lädt kein AES.')
    resource = doc.build()
    shots, left_out = shots_of(doc)
    texts = [el.state.text for el in doc.of_kind('alert')]
    if not m.emutos:                                           # Atari's TOS mixes up texts that are too long
        long = [s for s in shots if s.what == 'alert' and alerts.parse(texts[s.tree]).warnings]
        shots = [s for s in shots if s not in long]
        if long:
            print(f'Alerts mit zu langen Texten ausgelassen: {len(long)}')
    if o.alerts:
        shots, left_out = [s for s in shots if s.what == 'alert'], 0
    shots = shots[o.first:o.first + o.limit]
    count = 40 if falcon else min(20, ((m.floppy - 40) * 1024 - len(resource)) // m.size)       # pictures that fit on a disk and into BOOT
    if not shots or count < 1:
        sys.exit('Es gibt nichts zu zeichnen.' if not shots else 'Die Datei ist zu groß für die Diskette.')
    if o.pictures:
        o.pictures.mkdir(parents=True, exist_ok=True)
    parts = [shots[i:i + count] for i in range(0, len(shots), count)]
    mode, equal, different, missing = objdraw.SCREEN_MODES[m.mode], 0, 0, 0
    with ThreadPoolExecutor(3) as pool:
        for part, (raws, why) in zip(parts, pool.map(lambda part: run_falcon(o.hatari, o.rom, m, resource, part, texts) if falcon else
                                             run(o.qemu, o.rom, m, resource, part, texts), parts)):
            if why:
                print(f'{m.name}: {why}')
            for shot, raw in zip(part, raws):
                if len(raw) != m.size:
                    missing += 1
                    continue
                real = registers(raw, mode)
                ours, wrong = compare(real, *(alert(texts[shot.tree], m, real) if shot.what == 'alert' else drawing(doc, shot, m)))
                if shot.what == 'alert' and not m.emutos and alerts.parse(texts[shot.tree]).icon:             # Atari's icons look different
                    _, x, y = alert(texts[shot.tree], m, real)
                    f = mode.font
                    wrong = [(a, b) for a, b in wrong if not (0 <= a - x - 3 - f.width < 32 and 0 <= b - y - 3 - f.height < 32)]
                equal += not wrong
                if wrong:
                    different += 1
                    xs, ys = zip(*wrong)
                    print(f'{shot}: {len(wrong)} Pixel verschieden, x {min(xs)} bis {max(xs)}, y {min(ys)} bis {max(ys)}')
                    if o.pictures:
                        picture(o.pictures / f'{o.resource.stem}-{o.rom.stem}-{shot.what}{shot.tree}-{shot.obj}.png', ours, real, wrong, mode.planes)
    print(f'{m.name}, {o.rom.name}, {o.resource.name}: {equal} gleich, {different} verschieden'
          + (f', {missing} ohne Bild' if missing else '') + (f', ausgelassene Bäume: {left_out}' if left_out else ''))
    return int(bool(different or missing))


if __name__ == '__main__':
    sys.exit(main())
