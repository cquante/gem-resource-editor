# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Working changes into an RSC file.

The file is not rebuilt but changed selectively: whatever keeps its length is replaced in
place. If a length changes, the rest of the file moves, and all references across that
position are adjusted. This preserves the order, unknown data and the peculiarities of
other editors.

If several blocks share the same image data (such as a common mask), the changed block gets
its own copy; the others stay as they are.
"""

from __future__ import annotations

import struct

import filemap
import rsc
from i18n import tr
from pixels import pack, stride_of
from rsc import (HEADER_FIELDS, INDIRECT, SIZEOF_BITBLK, SIZEOF_CICON, SIZEOF_ICONBLK, SIZEOF_OBJECT, SIZEOF_USERBLK,
                 SIZEOF_TEDINFO, Reader, RscError)

NIL = 0xFFFFFFFF
PLAIN_SPEC = (20, 25, 27, 33)           # ob_spec is not a reference: G_BOX, G_IBOX, G_BOXCHAR, G_CICON
OFFSET_FIELDS = HEADER_FIELDS[1:10] + ('rssize',)
COUNTS = {'object': 'nobs', 'tedinfo': 'nted', 'iconblk': 'nib', 'bitblk': 'nbb', 'frstr': 'nstring', 'frimg': 'nimages',
          'trindex': 'ntree'}
TEXT_SIZE = 12                          # room for the text of a color icon


# what ob_spec refers to; types with the same value can take each other's place
REFERS = {21: 'ted', 22: 'ted', 29: 'ted', 30: 'ted', 26: 'text', 28: 'text', 32: 'text', 38: 'text', 23: 'bitblk', 31: 'iconblk', 33: 'cicon'}


class WriteError(Exception):
    """The change does not fit into this file."""


class Patcher:
    def __init__(self, data: bytes):
        self.data = bytearray(data)
        self.where: dict[object, int] = {}                    # positions carried along by splice()
        self.numbers: dict[int, int] = {}                     # id of a color icon or tree -> its number
        self.parse()

    def parse(self) -> None:
        self.res = rsc.parse(bytes(self.data))
        self.h = self.res.header
        self.little = self.res.endian.startswith('Little')
        self.r = Reader(bytes(self.data), self.little)

    # ------------------------------------------------------------------ Building blocks

    def pack(self, fmt: str, *values: int) -> bytes:
        return struct.pack(('<' if self.little else '>') + fmt, *values)

    def poke(self, o: int, raw: bytes) -> None:
        self.r.check(o, len(raw))
        self.data[o:o + len(raw)] = raw
        self.r = Reader(bytes(self.data), self.little)

    def swap(self, bits: bytes, stride: int) -> bytes:
        """PC GEM stores image words byte-swapped (as in Reader.bitmap)."""
        if not self.little or stride % 2:
            return bits
        out = bytearray(bits)
        out[0::2], out[1::2] = bits[1::2], bits[0::2]
        return bytes(out)

    def blocks(self, table: str, count: str, size: int, obj_type: int) -> set[int]:
        """Positions of all structures of one kind: the table and whatever objects refer to outside it."""
        out = {self.h[table] + i * size for i in range(self.h[count])}
        return out | {o.spec for o in self.res.objects if o.type == obj_type and 0 < o.spec <= self.r.len - size}

    def field_at(self, i: int) -> int:
        """Position of a header field."""
        return 4 + 4 * (i - 1) if self.res.large else 2 * i

    def pointers(self) -> dict[int, tuple[int, int]]:
        """All references of the file: position -> (size in bytes, value)."""
        h, r = self.h, self.r
        out: dict[int, tuple[int, int]] = {}
        for i, name in enumerate(HEADER_FIELDS):
            if name in OFFSET_FIELDS:
                out[self.field_at(i)] = (4 if self.res.large else 2, h[name])

        def add(loc: int):
            if 0 < loc <= r.len - 4:
                out[loc] = (4, r.l(loc))

        for o in self.res.objects:
            if o.flags & INDIRECT:
                add(o.offset + 12)
                if o.type not in PLAIN_SPEC:
                    add(o.raw_spec)
            elif o.type not in PLAIN_SPEC:
                add(o.offset + 12)
        teds = {h['tedinfo'] + i * SIZEOF_TEDINFO for i in range(h['nted'])}
        for base in teds | {o.ted.offset for o in self.res.objects if o.ted is not None}:
            for k in (0, 4, 8):
                add(base + k)
        for base in self.blocks('iconblk', 'nib', SIZEOF_ICONBLK, rsc.G_ICON):
            for k in (0, 4, 8):
                add(base + k)
        frimg = {r.l(h['frimg'] + 4 * i) for i in range(h['nimages'])}
        for base in self.blocks('bitblk', 'nbb', SIZEOF_BITBLK, rsc.G_IMAGE) | frimg:
            add(base)
        for table, count in (('trindex', 'ntree'), ('frstr', 'nstring'), ('frimg', 'nimages')):
            for i in range(h[count]):
                add(h[table] + 4 * i)
        if self.res.extended:
            for k in range(16):
                loc = h['rssize'] + 4 * k
                if loc + 4 > r.len or (k and r.l(loc) == 0):
                    break
                add(loc)
        return out

    def splice(self, start: int, old_len: int, new: bytes, count: tuple[str, int] | None = None):
        """
        Replace data[start:start+old_len] and adjust all references behind it.
        count: header field with the length of a table and its new value, if that changes as well.
        Returns a function that converts an old position into the new one.
        """
        new += bytes((len(new) - old_len) % 2)               # everything behind it stays at even addresses
        end, delta = start + old_len, len(new) - old_len
        limit = len(self.data)

        def moved(o: int) -> int:
            return o + delta if o >= end else o

        if delta:
            pointers = self.pointers()
            # the place of an empty table means nothing and may be anywhere, but not behind the end of the file
            idle = {self.field_at(i) for i, name in enumerate(HEADER_FIELDS) if name in COUNTS and not self.h[COUNTS[name]]}
            self.data[start:end] = new
            for loc, (size, value) in pointers.items():
                if start <= loc < end and old_len:
                    continue
                target = value + delta if end <= value <= limit and value != NIL else value
                if loc in idle and start + len(new) < value < end:
                    target = start + len(new)
                if size == 2 and target > 0xFFFF:
                    raise WriteError(tr('Die Datei würde größer als 64 KB. Das Standardformat kann nur '
                                        '16-Bit-Offsets im Kopf speichern.'))
                at = moved(loc)
                self.data[at:at + size] = self.pack('H' if size == 2 else 'I', target)
            self.where = {k: moved(o) for k, o in self.where.items()}
            if count is not None:
                self.poke_header(*count)
            self.parse()
        else:
            self.poke(start, new)
        return moved

    def shared(self, ptr: int, start: int, end: int) -> bool:
        """Does anything other than the reference at `ptr` use these bytes?"""
        r, h = self.r, self.h
        used: list[tuple[int, int, int]] = []                # reference, start, end

        def text(loc: int):
            o = r.l(loc)
            if 0 < o < r.len:
                stop = r.data.find(b'\0', o)
                used.append((loc, o, stop + 1 if stop >= 0 else r.len))

        for b in self.blocks('iconblk', 'nib', SIZEOF_ICONBLK, rsc.G_ICON):
            n = stride_of(r.w(b + 22)) * r.w(b + 24)
            used += [(b, r.l(b), r.l(b) + n), (b + 4, r.l(b + 4), r.l(b + 4) + n)]
            text(b + 8)
        frimg = {r.l(h['frimg'] + 4 * i) for i in range(h['nimages'])}
        for b in self.blocks('bitblk', 'nbb', SIZEOF_BITBLK, rsc.G_IMAGE) | frimg:
            used.append((b, r.l(b), r.l(b) + r.w(b + 4) * r.w(b + 6)))
        for i in range(h['nstring']):
            text(h['frstr'] + 4 * i)
        for o in self.res.objects:
            if o.text is not None:
                used.append((self.spec_at(o), o.spec, o.spec + len(o.text) + 1))
            if o.ted is not None:
                for k in (0, 4, 8):
                    text(o.ted.offset + k)
            if o.user is not None:
                used.append((self.spec_at(o), o.spec, o.spec + SIZEOF_USERBLK))
        if any(loc != ptr and a < end and start < b for loc, a, b in used):
            return True
        # overlap with structures (broken or nested files)
        fm = filemap.build(self.res, bytes(self.data), userblks=False)
        return any(g.start < end and start < g.end and g.cat not in ('image', 'string', 'pad', 'unused')
                   for g in fm.regions)

    def put(self, ptr: int, old_len: int, new: bytes):
        """Replace the data behind the reference at `ptr`; shared data gets a new copy."""
        start = self.r.l(ptr)
        same = lambda o: o
        if start and bytes(self.data[start:start + old_len]) == new:
            return same
        if start and not self.shared(ptr, start, start + old_len):
            return self.splice(start, old_len, new)
        at = self.h['rssize']
        pad = at % 2
        moved = self.splice(at, 0, bytes(pad) + new)
        self.poke(moved(ptr), self.pack('I', at + pad))
        return moved

    # ------------------------------------------------------------------ Image blocks

    def icon_words(self, state) -> bytes:
        p = state.props
        words = (p['fg'] << 12 | p['bg'] << 8 | p['char'], p['xchar'], p['ychar'], p['xicon'], p['yicon'],
                 state.w, state.h, p['xtext'], p['ytext'], p['wtext'], p['htext'])
        return self.pack('11H', *(v & 0xFFFF for v in words))

    def write_icon(self, o: int, state):
        moves = []
        w, h = self.r.w(o + 22), self.r.w(o + 24)
        old = stride_of(w) * h
        stride = stride_of(state.w)
        lv = state.levels[0]
        text = self.r.raw(self.r.l(o + 8), 64)

        def put(field: int, old_len: int, new: bytes):
            nonlocal o
            m = self.put(o + field, old_len, new)
            moves.append(m)
            o = m(o)

        for field, values in ((4, lv.data), (0, lv.mask)):
            put(field, old, self.swap(pack(values, state.w, state.h, 1, stride), stride))
        if state.props['text'] != text:
            put(8, len(text) + 1, (state.props['text'] + b'\0').ljust(len(text) + 1, b'\0'))
        self.poke(o + 12, self.icon_words(state))
        return moves

    def write_image(self, o: int, state):
        old = self.r.w(o + 4) * self.r.w(o + 6)
        if state.kind == 'cursor':
            wb, h, bits = 2, 37, state.cursor_bits()
        else:
            wb, h = state.w // 8, state.h
            bits = pack(state.levels[0].data, state.w, h, 1, wb)
        m = self.put(o, old, self.swap(bits, wb))
        o = m(o)
        self.poke(o + 4, self.pack('HH', wb, h))
        if state.kind == 'image':
            self.poke(o + 12, self.pack('H', self.r.w(o + 12) & ~15 | state.props['color']))
        return [m]

    def write_cicon(self, index: int, state):
        it = self.cicon(index)
        r, start = self.r, it.offset
        old_pb = stride_of(it.w) * it.h
        at = start + SIZEOF_ICONBLK + 4 + 2 * old_pb
        text12 = r.data[at:at + TEXT_SIZE] if state.props['text'] == it.text_raw else None
        return [self.splice(start, it.end - start, self.cicon_bytes(state, r.data[start:start + 12], text12))]

    def cicon(self, index: int) -> rsc.Item:
        return next(i for g in self.res.groups for i in g.items if i.cicon_index == index)

    def cicon_bytes(self, state, pointers: bytes = bytes(12), text12: bytes | None = None) -> bytes:
        """text12: the text field as stored, None: derive it from the state."""
        stride = stride_of(state.w)
        pb = stride * state.h
        text = state.props['text']
        if text12 is None:
            if len(text) >= TEXT_SIZE:
                raise WriteError(tr('Der Text eines Farb-Icons darf höchstens {n} Zeichen lang sein', n=TEXT_SIZE - 1))
            text12 = text.ljust(TEXT_SIZE, b'\0')

        bits = lambda v, planes: self.swap(pack(v, state.w, state.h, planes, stride), stride)
        mono, colour = state.levels[0], state.levels[1:]
        out = bytearray(pointers + self.icon_words(state) + self.pack('I', len(colour)))
        out += bits(mono.data, 1) + bits(mono.mask, 1) + text12
        for i, lv in enumerate(colour):
            head = bytearray(lv.head)
            head[0:2] = self.pack('H', lv.planes)
            # The AES checks: sel_data not 0 = image for “selected” follows, next_res 1 = another level follows
            for pos, want in ((10, lv.has_selected), (18, i + 1 < len(colour))):
                if any(head[pos:pos + 4]) != want:
                    head[pos:pos + 4] = self.pack('I', int(want))
            out += head
            if lv.raw is not None:
                for bm in (lv.raw.data, lv.raw.mask, lv.raw.sel_data, lv.raw.sel_mask):
                    if bm is not None:
                        out += self.swap(bm.bits, stride)
                continue
            out += bits(lv.data, lv.planes) + bits(lv.mask, 1)
            if lv.sel_data is not None:
                out += bits(lv.sel_data, lv.planes) + bits(lv.sel_mask, 1)
        assert pb * 2 + SIZEOF_ICONBLK + 4 + TEXT_SIZE + SIZEOF_CICON * len(colour) <= len(out)
        return bytes(out)

    # ------------------------------------------------------------------ Texts

    def put_text(self, ptr: int, text: bytes, old_size: int = 0, size: int = 0):
        """
        Replace the string behind the reference at `ptr`. size: length of the buffer including NUL
        that a program expects there (te_txtlen); old_size: the previous value.
        """
        start = self.r.l(ptr)
        old = self.r.cstr(start) if start else b''
        if start == 0 and not text:
            return lambda o: o
        exact = len(old) + 1
        room = max(exact, old_size)
        if room > exact and (start + room > len(self.data) or self.shared(ptr, start, start + room)):
            room = exact                                      # the buffer was only claimed
        want = max(len(text) + 1, size)
        if text == old and want <= room:
            return lambda o: o
        moved = self.put(ptr, room if start else 0, text.ljust(want, b'\0'))
        self.parse()
        return moved

    def write_string(self, index: int, state):
        return [self.put_text(self.h['frstr'] + 4 * index, state.text)]

    def write_ted(self, o: int, state):
        old = rsc.read_tedinfo(self.r, o)
        moves = []
        for field, text, before, size in (
                (0, state.text, old.txtlen, state.txtlen if state.txtlen != old.txtlen or state.text != old.text else 0),
                (4, state.template, old.tmplen,
                 state.tmplen if state.tmplen != old.tmplen or state.template != old.template else 0),
                (8, state.valid, 0, 0)):
            m = self.put_text(o + field, text, before, size)
            moves.append(m)
            o = m(o)
        self.poke(o + 12, self.pack('8H', *(v & 0xFFFF for v in (
            state.font, state.fontid, state.just, state.color, state.fontsize, state.thickness,
            state.txtlen, state.tmplen))))
        return moves

    # ------------------------------------------------------------------ Object trees

    @staticmethod
    def spec_at(o: rsc.Object) -> int:
        """Where the value of ob_spec is stored."""
        return o.raw_spec if o.flags & INDIRECT else o.offset + 12

    def set_header(self, name: str, value: int) -> None:
        self.poke_header(name, value)
        self.parse()

    def poke_header(self, name: str, value: int) -> None:
        i = HEADER_FIELDS.index(name)
        if not self.res.large and value > 0xFFFF:
            raise WriteError(tr('Die Datei würde größer als 64 KB. Das Standardformat kann nur '
                                '16-Bit-Offsets im Kopf speichern.'))
        self.poke(self.field_at(i), self.pack('I' if self.res.large else 'H', value))

    def add_data(self, raw: bytes) -> int:
        """Put new data at the end of the main part. Returns its position."""
        at = self.h['rssize']
        pad = at % 2
        self.splice(at, 0, bytes(pad) + raw)
        return at + pad

    def grow(self, table: str, count: str, raw: bytes) -> int:
        """Append an entry to a table. Returns its position."""
        n = self.h[count]
        if n:
            at = self.h[table] + n * len(raw)
            self.splice(at, 0, raw, (count, n + 1))
            return at
        at = self.add_data(raw)
        self.set_header(table, at)
        self.set_header(count, 1)
        return at

    def point(self, key, field: int, raw: bytes) -> None:
        """Store new data and let the longword `field` bytes behind the position `key` refer to it."""
        pos = self.add_data(raw)
        self.poke(self.where[key] + field, self.pack('I', pos))
        self.parse()

    def drop_text(self, start: int, room: int = 0) -> None:
        """Remove a string nothing refers to any more; room: length of its buffer."""
        if not 0 < start < self.h['rssize']:
            return
        exact = len(self.r.cstr(start)) + 1
        end = start + max(exact, room)
        if end > self.h['rssize'] or any(self.data[start + exact:end]) or self.shared(-1, start, end):
            end = start + exact
        if not self.shared(-1, start, end):
            self.splice(start, end - start, b'')

    def add_ted(self, el) -> None:
        at = self.grow('tedinfo', 'nted', bytes(SIZEOF_TEDINFO))
        s = el.state
        self.where[id(el)] = at
        for field, text, size in ((0, s.text, s.txtlen), (4, s.template, s.tmplen), (8, s.valid, 0)):
            self.point(id(el), field, text.ljust(max(len(text) + 1, size), b'\0'))
        self.write_ted(self.where[id(el)], s)

    def drop_ted(self, el) -> None:
        o = self.where.pop(id(el))
        n, rest = divmod(o - self.h['tedinfo'], SIZEOF_TEDINFO)
        if rest or not 0 <= n < self.h['nted']:
            return                                             # outside the table nobody will find it any more
        old = rsc.read_tedinfo(self.r, o)
        texts = [(self.r.l(o), old.txtlen), (self.r.l(o + 4), old.tmplen), (self.r.l(o + 8), 0)]
        for i, (start, _) in enumerate(texts):
            self.where['text', i] = start
        self.splice(o, SIZEOF_TEDINFO, b'', ('nted', self.h['nted'] - 1))
        for i, (start, room) in enumerate(texts):
            start_now = self.where.pop(('text', i))
            if start and start not in [t[0] for t in texts[:i]]:
                self.drop_text(start_now, room)

    def put_user(self, s, o: rsc.Object) -> None:
        """The USERBLK of a G_USERDEF; one that something else uses as well gets a copy."""
        self.poke(o.offset + 6, self.pack('H', s.ext_type << 8 | s.type))                    # now ob_spec counts as a reference
        self.parse()
        if s.user is None:                                     # undone: there was only a number before
            self.poke(self.spec_at(o), self.pack('I', s.raw))
        elif o.user is not None and not self.shared(self.spec_at(o), o.spec, o.spec + SIZEOF_USERBLK):
            self.poke(o.spec, self.pack('2I', *s.user))
        else:
            self.where['user'] = self.spec_at(o)
            at = self.add_data(self.pack('2I', *s.user))
            self.poke(self.where.pop('user'), self.pack('I', at))
        self.parse()

    def drop_user(self, start: int) -> None:
        if start and not self.shared(-1, start, start + SIZEOF_USERBLK):
            self.splice(start, SIZEOF_USERBLK, b'')

    def write_tree(self, index: int, state) -> None:
        def objects() -> dict[int, rsc.Object]:
            return {o.obj: o for o in self.res.trees[index].objects if o.tree == index}

        own = objects()
        links = ([o.src.obj for o in state.objects] != sorted(own)
                 or [o.children for o in state.objects] != [tuple(c.obj for c in own[n].children) for n in sorted(own)])
        turned = {s.src.obj for s in state.objects if s.src.obj in own and not s.flags & INDIRECT
                  and None is not REFERS.get(s.type) != REFERS.get(own[s.src.obj].type) is not None}
        if links or turned:
            self.restructure(index, state, own, turned)
            own = objects()
        for s in state.objects:
            if s.text is not None and s.text != own[s.obj].text:
                self.put_text(self.spec_at(own[s.obj]), s.text)
                own = objects()
            if s.type == rsc.G_USERDEF and s.user != own[s.obj].user:
                self.put_user(s, own[s.obj])
                own = objects()
        for s in state.objects:
            o = own[s.obj]
            if s.spec is not None and s.spec != o.spec:
                at = self.spec_at(o)
                self.r.check(at, 4)
                self.data[at:at + 4] = self.pack('I', s.spec)
            self.data[o.offset + 6:o.offset + 12] = self.pack('3H', s.ext_type << 8 | s.type, s.flags, s.state)
            self.data[o.offset + 16:o.offset + 24] = self.pack('4H', s.x, s.y, s.w, s.h)
        self.parse()

    def blank_object(self) -> bytes:
        return self.pack('6H', 0xFFFF, 0xFFFF, 0xFFFF, 20, 0, 0) + bytes(SIZEOF_OBJECT - 12)

    def cut_objects(self, at: int, n: int) -> None:
        self.data[at:at + n * SIZEOF_OBJECT] = self.blank_object() * n       # so that they refer to nothing
        self.parse()
        self.splice(at, n * SIZEOF_OBJECT, b'', ('nobs', self.h['nobs'] - n))

    def restructure(self, index: int, state, own: dict[int, rsc.Object], turned: set[int]) -> None:
        """
        Bring the objects of a tree into new order and number, with new and without deleted ones.
        turned: objects that now refer to something else; they are made anew.
        """
        fresh = lambda s: s.src.obj is None or s.src.obj in turned
        root = lambda: self.r.l(self.h['trindex'] + 4 * index)
        old, new = len(own), len(state.objects)
        kept = {s.src.obj for s in state.objects} - turned
        gone = [o.obj for o in own.values() if o.obj not in kept and (o.text is not None or o.user is not None) and not o.flags & INDIRECT]
        for n in gone:
            self.where['gone', n] = own[n].spec
        for s in state.objects:                                # texts first, so that no object ever points nowhere
            if fresh(s) and s.text is not None:
                self.where['new', s.obj] = self.add_data(s.text + b'\0')
            elif fresh(s) and s.user is not None:
                self.where['new', s.obj] = self.add_data(self.pack('2I', *s.user))
        if new > old:
            self.splice(root() + old * SIZEOF_OBJECT, 0, bytes((new - old) * SIZEOF_OBJECT),
                        ('nobs', self.h['nobs'] + new - old))
        base = root()
        after = {}
        for s in state.objects:
            after.update(zip(s.children, s.children[1:] + (s.obj,)))
        records = []
        for s in state.objects:
            at = base + (s.src.obj or 0) * SIZEOF_OBJECT
            rec = bytearray(SIZEOF_OBJECT) if fresh(s) else bytearray(self.data[at:at + SIZEOF_OBJECT])
            ends = (s.children[0], s.children[-1]) if s.children else (0xFFFF, 0xFFFF)
            rec[2:6] = self.pack('2H', *ends)
            if s.obj or fresh(s):
                rec[0:2] = self.pack('H', after.get(s.obj, 0xFFFF))
            rec[6:12] = self.pack('3H', s.ext_type << 8 | s.type, s.flags, s.state)
            if fresh(s):
                spec = (s.spec if s.spec is not None else self.where['new', s.obj] if s.text is not None or s.user is not None
                        else s.raw if s.ref is None else self.numbers[id(s.ref)] if s.type == rsc.G_CICON else self.where[id(s.ref)])
                rec[12:16] = self.pack('I', spec)
            records.append(bytes(rec))
        self.data[base:base + new * SIZEOF_OBJECT] = b''.join(records)
        self.parse()
        if new < old:
            self.cut_objects(base + new * SIZEOF_OBJECT, old - new)
        for n in gone:
            start = self.where.pop(('gone', n))
            if own[n].spec not in {own[m].spec for m in gone[:gone.index(n)]}:               # two objects may have shared it
                self.drop_text(start) if own[n].text is not None else self.drop_user(start)
        self.where = {k: v for k, v in self.where.items() if not (isinstance(k, tuple) and k[0] == 'new')}

    # ------------------------------------------------------------------ Whole elements

    def add_string(self, state) -> None:
        self.where['entry'] = self.grow('frstr', 'nstring', bytes(4))
        self.point('entry', 0, state.text + b'\0')
        del self.where['entry']

    def add_tree(self, el) -> None:
        """A tree of one empty object; write_tree() does the rest."""
        self.where['root'] = self.grow('object', 'nobs', self.blank_object())
        entry = self.grow('trindex', 'ntree', bytes(4))
        self.poke(entry, self.pack('I', self.where.pop('root')))
        self.parse()
        self.numbers[id(el)] = self.h['ntree'] - 1

    def add_image(self, el) -> None:
        """An ICONBLK, or a BITBLK that is also entered as a free image."""
        s, key = el.state, id(el)
        if s.kind == 'icon':
            stride = stride_of(s.w)
            self.where[key] = self.grow('iconblk', 'nib', bytes(SIZEOF_ICONBLK))
            for field, values in ((4, s.levels[0].data), (0, s.levels[0].mask)):
                self.point(key, field, self.swap(pack(values, s.w, s.h, 1, stride), stride))
            self.point(key, 8, s.props['text'] + b'\0')
            self.poke(self.where[key] + 12, self.icon_words(s))
        else:
            self.where[key] = self.grow('bitblk', 'nbb', bytes(SIZEOF_BITBLK))
            entry = self.grow('frimg', 'nimages', bytes(4))
            self.poke(entry, self.pack('I', self.where[key]))
            self.parse()
            wb = 2 if s.kind == 'cursor' else s.w // 8
            self.point(key, 0, self.swap(s.cursor_bits() if s.kind == 'cursor' else pack(s.levels[0].data, s.w, s.h, 1, wb), wb))
            self.poke(self.where[key] + 4, self.pack('5H', wb, 37 if s.kind == 'cursor' else s.h, 0, 0, s.props.get('color', 1)))
        self.parse()

    def cicon_table(self) -> tuple[int, int]:
        """Position and length of the CICONBLK table; the extension is created if there is none."""
        if not self.res.extended:
            at = self.h['rssize']
            pad = at % 2
            ext = at + pad
            self.data[at:at] = bytes(pad) + self.pack('4I', len(self.data) + pad + 16, ext + 12, 0, NIL)
            self.data[0:2] = self.pack('H', self.h['vrsn'] | 4)
            self.r = Reader(bytes(self.data), self.little)
            self.poke_header('rssize', ext)
            self.parse()
        ext = self.h['rssize']
        table = self.r.l(ext + 4)
        if table in (0, NIL):
            self.data += bytes(len(self.data) % 2)
            table = len(self.data)
            self.data += self.pack('I', NIL)
            self.r = Reader(bytes(self.data), self.little)
            self.poke(ext, self.pack('2I', len(self.data), table))
            self.parse()
        n = 0
        while self.r.l(table + 4 * n) != NIL:
            n += 1
        if n != self.res.cicon_count:
            raise WriteError(tr('Die Farb-Icons dieser Datei sind beschädigt; es lassen sich keine hinzufügen oder löschen.'))
        return table, n

    def add_cicon(self, el) -> None:
        table, n = self.cicon_table()
        end = self.cicon(n - 1).end if n else table + 4
        self.splice(end, 0, self.cicon_bytes(el.state))
        self.splice(table + 4 * n + 4, 0, self.pack('I', NIL))               # behind the old end, so the table stays put
        self.poke(table + 4 * n, bytes(4))
        self.parse()
        self.numbers[id(el)] = n

    def drop_cicon(self, index: int) -> None:
        """The numbers behind it move up, also in the objects."""
        table, _ = self.cicon_table()
        it = self.cicon(index)
        self.splice(table + 4 * index, 4, b'')
        self.splice(it.offset - 4, it.end - it.offset, b'')
        for o in self.res.objects:
            if o.type == rsc.G_CICON and o.spec > index:
                self.poke(self.spec_at(o), self.pack('I', o.spec - 1))
        self.parse()

    def drop_image(self, el) -> None:
        key, icon = id(el), el.kind == 'icon'
        o, r = self.where[key], self.r
        if icon:
            n = stride_of(r.w(o + 22)) * r.w(o + 24)
            parts = [(r.l(o), n), (r.l(o + 4), n)]
            if r.l(o + 8):
                parts.append((r.l(o + 8), len(r.cstr(r.l(o + 8))) + 1))
        else:
            parts = [(r.l(o), r.w(o + 4) * r.w(o + 6))]
        parts = sorted({p for p in parts if p[0] and p[1]})
        if any(a + n > b for (a, n), (b, _) in zip(parts, parts[1:])):
            parts = []                                         # overlapping: leave the bytes alone
        for i, (start, _) in enumerate(parts):
            self.where['part', i] = start
        for i in reversed(range(self.h['nimages'])):
            at = self.h['frimg'] + 4 * i
            if self.r.l(at) == self.where[key]:
                self.splice(at, 4, b'', ('nimages', self.h['nimages'] - 1))
        table, count, size = ('iconblk', 'nib', SIZEOF_ICONBLK) if icon else ('bitblk', 'nbb', SIZEOF_BITBLK)
        n, rest = divmod(self.where[key] - self.h[table], size)
        listed = not rest and 0 <= n < self.h[count]           # outside the table nobody will find it any more
        if listed:
            self.splice(self.where[key], size, b'', (count, self.h[count] - 1))
        del self.where[key]
        for i, (_, n) in enumerate(parts):
            start = self.where.pop(('part', i))
            if listed and start + n <= self.h['rssize'] and not self.shared(-1, start, start + n):
                self.splice(start, n, b'')

    def drop_string(self, index: int) -> None:
        at = self.h['frstr'] + 4 * index
        self.where['text'] = self.r.l(at)
        self.splice(at, 4, b'', ('nstring', self.h['nstring'] - 1))
        self.drop_text(self.where.pop('text'))

    def drop_tree(self, index: int) -> None:
        tree = self.res.trees[index]
        texts = [o.spec for o in tree.objects if o.text is not None and not o.flags & INDIRECT]
        users = {o.spec for o in tree.objects if o.user is not None and not o.flags & INDIRECT}
        for start in users:
            self.where['user', start] = start
        self.where['root'] = tree.root.offset
        for i, start in enumerate(texts):
            self.where['text', i] = start
        self.splice(self.h['trindex'] + 4 * index, 4, b'', ('ntree', self.h['ntree'] - 1))
        self.cut_objects(self.where.pop('root'), len(tree.objects))
        for i, start in enumerate(texts):
            now = self.where.pop(('text', i))
            if start not in texts[:i]:
                self.drop_text(now)
        for start in users:
            self.drop_user(self.where.pop(('user', start)))

    def finish(self) -> bytes:
        return bytes(self.data)


def apply(data: bytes, elements, dropped=()) -> tuple[bytes, dict[int, int]]:
    """
    Work in all changes. elements: everything in the file or to be added; dropped: TEDINFOs without
    users. New elements go to the end of their tables, deletions come last, so numbers stay valid
    in between. Returns the contents and where the elements are now: id -> position, for color
    icons the number.
    """
    p = Patcher(data)
    trees = [e for e in elements if e.kind in ('menu', 'dialog')]
    blocks = [e for e in elements if e.kind in ('ted', 'icon', 'image', 'cursor')]
    cicons = [e for e in elements if e.kind == 'cicon']
    strings = [e for e in elements if e.kind in ('string', 'alert')]
    p.where = {id(e): e.offset for e in blocks if e.offset >= 0}
    p.numbers = {id(e): e.index for e in trees} | {id(e): e.cicon_index for e in cicons if e.cicon_index is not None}
    old = lambda els: [e for e in els if not e.new]
    try:
        for e in blocks:
            if e.new and not e.gone:
                p.add_ted(e) if e.kind == 'ted' else p.add_image(e)
        for e in cicons:
            if e.new and not e.gone:
                p.add_cicon(e)
        for e in strings:
            if e.new and not e.gone:
                p.add_string(e.state)
        for e in trees:
            if e.new and not e.gone:
                p.add_tree(e)
        for e in trees:
            if e.state != e.saved and not e.gone:
                p.write_tree(p.numbers[id(e)], e.state)
        for e in old(cicons + strings + blocks):
            if e.state == e.saved or e.gone:
                continue
            if e.kind == 'cicon':
                p.write_cicon(e.cicon_index, e.state)
            elif e.kind in ('string', 'alert'):
                p.write_string(e.index, e.state)
            elif e.kind == 'ted':
                p.write_ted(p.where[id(e)], e.state)
            elif e.kind == 'icon':
                p.write_icon(p.where[id(e)], e.state)
            else:
                p.write_image(p.where[id(e)], e.state)
            p.parse()
        gone = lambda els, key: sorted((e for e in old(els) if e.gone), key=key, reverse=True)
        for e in gone(trees, lambda e: e.index):
            p.drop_tree(e.index)
        for e in dropped:
            p.drop_ted(e)
        for e in gone(blocks, lambda e: e.offset):
            p.drop_image(e)
        for e in gone(cicons, lambda e: e.cicon_index):
            p.drop_cicon(e.cicon_index)
            for k, n in p.numbers.items():
                if k in {id(c) for c in cicons} and n > e.cicon_index:
                    p.numbers[k] = n - 1
        for e in gone(strings, lambda e: e.index):
            p.drop_string(e.index)
    except (RscError, struct.error) as err:
        raise WriteError(str(err)) from err
    return p.finish(), p.where | {id(e): p.numbers[id(e)] for e in cicons if id(e) in p.numbers}
