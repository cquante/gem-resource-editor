# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Trying out dialogs, alerts and menus without an Atari.

Form and MenuBar answer the mouse and the keyboard like the AES, after EmuTOS aes/gemfmlib.c
(form_do), aes/gemobed.c (objc_edit) and aes/gemmnlib.c (menu bar). They work on drawing trees made
for this purpose, so the resource itself never changes. TrialView passes the events on.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, replace

from PyQt6.QtCore import QEvent, Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QToolButton, QToolTip, QWidget

import alerts
import bgh
import dialogs
import rsc
from i18n import tr
from objdraw import (ADJ3DSTD, BLACK, DEFAULT, DISABLED, EDITABLE, EXIT, FIS_SOLID, FL3DOBJ, G_TITLE, HIDETREE, LASTOB, MAX_DEPTH,
                     MD_XOR, RBUTTON, SELECTABLE, SELECTED, SHADOWED, TE_CNTR, TE_RIGHT, TOUCHEXIT, Drawer, Obj, Screen, ScreenMode, inside)
from views import RenderedView

DOUBLE = 0x8000                        # added by form_do() after a double click on a TOUCHEXIT object


@dataclass(frozen=True)
class Result:
    """What the program would get to know, or the user to hear."""
    kind: str                          # 'exit' | 'beep' | 'corner' | 'item' | 'locked'
    obj: int = 0
    double: bool = False
    title: int = 0


# --------------------------------------------------------------------------- Text input

_UPPER = rb'A-Z \x80\x8e\x8f\x90\x92\x99\x9a\x9e\xa5\xb5\xb6\xb7\xb8\xc2-\xdc'
VALID = {ord(k): re.compile(b'[' + chars + b']', re.DOTALL) for k, chars in (             # gemobed.c, check()
    ('9', rb'0-9'), ('A', _UPPER), ('N', rb'0-9' + _UPPER), ('a', rb'a-zA-Z \x80-\xff'), ('n', rb'0-9a-zA-Z \x80-\xff'),
    ('F', rb':?*a-zA-Z0-9_\x80-\xff'), ('f', rb'a-zA-Z0-9_\x80-\xff'),
    ('P', rb'.?*a-zA-Z0-9_\\:\x80-\xff'), ('p', rb'a-zA-Z0-9_\\:\x80-\xff'), ('X', rb'\x01-\xff'), ('x', rb'\x01-\xff'))}
UPSHIFT = b'ANFfPpx'


def check(c: bytes, valid: int) -> bytes | None:
    """The character as it is accepted at a place with this validation character, None if it is not."""
    if valid not in VALID or not VALID[valid].fullmatch(c):
        return None
    return c.upper() if valid in UPSHIFT else c                # bytes.upper() leaves umlauts alone, like the AES


def position(template: bytes, index: int) -> int:
    """find_pos: column of the index-th input position, or the end of the template."""
    places = [i for i, c in enumerate(template) if c == 0x5F]
    return places[index] if 0 <= index < len(places) else len(template)


def typed(ted: rsc.Tedinfo, text: bytes, index: int, key: bytes | str) -> tuple[bytes, int]:
    """ob_edit(EDCHAR): text and cursor after a key; key is a character or the name of an editing key."""
    if key == 'escape':
        return b'', 0
    if key == 'left':
        return text, max(0, index - 1)
    if key == 'right':
        return text, min(len(text), index + 1)
    if key == 'backspace':
        return (text[:index - 1] + text[index:], index - 1) if index else (text, 0)
    if key == 'delete':
        return text[:index] + text[index + 1:], index
    if not isinstance(key, bytes) or ted.txtlen < 2:
        return text, index
    full = index > ted.txtlen - 2                              # the last character is replaced
    at = index - 1 if full else index
    valid = ted.valid[min(at, len(ted.valid) - 1)] if ted.valid else 0        # its last character counts for the rest
    c = check(key, valid)
    if c is not None:
        return (text[:at] + c + text[at:])[:ted.txtlen - 1], at + 1
    # Typing a character of the template jumps behind it
    rest = ted.template[position(ted.template, index):]
    jump = index + (rest[:rest.index(key)] if key in rest else rest).count(b'_')
    if jump < ted.txtlen - 2:
        return text[:index].ljust(jump), jump
    return text, index


# --------------------------------------------------------------------------- Dialogs and alerts

def find(tree: Obj, x: int, y: int, threed: bool, ox: int = 0, oy: int = 0, depth: int = MAX_DEPTH) -> Obj | None:
    """ob_find: the innermost object there; children lying outside their parent are not found."""
    r = (ox + tree.x, oy + tree.y, tree.w, tree.h)
    if threed and tree.flags & FL3DOBJ and not tree.state & SHADOWED:
        r = inside(r, -ADJ3DSTD)
    if tree.flags & HIDETREE or not (r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]):
        return None
    if depth:
        for c in reversed(tree.children):
            hit = find(c, x, y, threed, ox + tree.x, oy + tree.y, depth - 1)
            if hit is not None:
                return hit
    return tree


class Trial:
    """objs: the objects by number, linked to a tree; x0, y0: what lies in the top left corner of the drawing."""

    def __init__(self, objs: dict[int, Obj], mode: ScreenMode, threed: bool | str, x0: int, y0: int, w: int, h: int):
        self.objs, self.mode, self.threed = objs, mode, threed
        self.x0, self.y0, self.w, self.h = x0, y0, w, h
        self.drawer = Drawer(mode, threed)

    def number(self, ob: Obj | None) -> int:
        return next((n for n, o in self.objs.items() if o is ob), 0)

    def place(self, ob: Obj) -> tuple[int, int]:
        """Position in the drawing."""
        x, y = ob.x - self.x0, ob.y - self.y0
        while (parent := next((p for p in self.objs.values() if ob in p.children), None)) is not None:
            x, y, ob = x + parent.x, y + parent.y, parent
        return x, y

    def draw(self) -> Screen:
        raise NotImplementedError

    def press(self, x: int, y: int) -> Result | None:
        """The mouse methods get pixels of the drawing."""

    def move(self, x: int, y: int) -> Result | None:
        pass

    def release(self, x: int, y: int) -> Result | None:
        pass

    def double(self, x: int, y: int) -> Result | None:
        """The second click of a double click; the AES reports both as one event."""

    def shortcut(self, char: bytes) -> Result | None:
        """A letter or digit together with Alternate."""

    def at(self, x: int, y: int) -> int | None:
        """The number of the object at this place, for its help text."""
        return None

    def has(self, special: str) -> bool:
        """Is there a button for the key 'undo' or 'help'?"""
        return False

    def key(self, key: bytes | str) -> Result | None:
        """A character, or the name of a key: return, tab, up, down, left, right, backspace, delete, escape."""


class Form(Trial):
    """form_do(). After an object has ended it, the next event starts it again, as many programs do."""

    def __init__(self, objs: dict[int, Obj], *args):
        super().__init__(objs, *args)
        self.over: Obj | None = None                           # what ended form_do()
        self.watched: tuple[Obj, int, bool] | None = None      # pressed object, its state before, does it end form_do() anyway?
        self.edit = self.index = 0
        self._enter(self._next(0, 1))

    def _next(self, start: int, step: int, flag: int = EDITABLE) -> int:
        """find_obj: the next usable object with the flag by number, otherwise the start."""
        n = start + step if flag == EDITABLE else 0
        while n in self.objs:
            o = self.objs[n]
            if o.flags & flag and not o.flags & HIDETREE and not o.state & DISABLED:
                return n
            if o.flags & LASTOB:
                break
            n += step
        return start

    def _enter(self, n: int):
        """ob_edit(EDINIT): the cursor goes behind the text."""
        if n and n != self.edit:
            self.edit = n
            ted = self.objs[n].ted
            if ted is not None and ted.text[:1] == b'@':
                self.objs[n].ted = ted = replace(ted, text=b'')
            self.index = len(ted.text) if ted is not None else 0

    def _resume(self):
        if self.over is not None:
            if self.over.flags & EXIT:
                self.over.state &= ~SELECTED
            self.over, self.edit = None, 0
            self._enter(self._next(0, 1))

    def _end(self, ob: Obj, double: bool = False) -> Result:
        self.over = ob
        return Result('exit', self.number(ob), double)

    def press(self, x, y):
        self._resume()
        ob = find(self.objs[0], x + self.x0, y + self.y0, self.threed)
        if ob is None:
            return Result('beep')
        if ob.look is not None and ob.look.kind == 'corner':
            return Result('corner', self.number(ob))           # moving the dialog is up to the library
        return self._down(ob)

    def _down(self, ob: Obj) -> Result | None:
        leaves = bool(ob.flags & TOUCHEXIT)
        if ob.flags & SELECTABLE and not ob.state & DISABLED:
            if not ob.flags & RBUTTON:
                self.watched = ob, ob.state, leaves
                ob.state ^= SELECTED
                return None
            for o in next((p.children for p in self.objs.values() if ob in p.children), ()):
                if o.flags & RBUTTON:
                    o.state &= ~SELECTED
            ob.state |= SELECTED
        return self._clicked(ob, leaves)

    def _clicked(self, ob: Obj, leaves: bool) -> Result | None:
        if leaves or ob.state & SELECTED and ob.flags & EXIT:
            return self._end(ob)
        if ob.flags & EDITABLE:
            self._enter(self.number(ob))
        return None

    def move(self, x, y):
        """gr_watchbox: the object is selected only as long as the mouse is on it."""
        if self.watched is not None:
            ob, before, _ = self.watched
            px, py = self.place(ob)
            r = (px, py, ob.w, ob.h)
            if self.threed and ob.flags & FL3DOBJ:
                r = inside(r, -ADJ3DSTD)
            on = r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]
            ob.state = before ^ SELECTED if on else before

    def release(self, x, y):
        if self.watched is None:
            return None
        self.move(x, y)
        (ob, _, leaves), self.watched = self.watched, None
        return self._clicked(ob, leaves)

    def double(self, x, y):
        ob = find(self.objs[0], x + self.x0, y + self.y0, self.threed)
        return self._end(ob, True) if ob is not None and ob is self.over and ob.flags & TOUCHEXIT else None

    def key(self, key):
        self._resume()
        if key == 'return':
            n = self._next(0, 1, DEFAULT)
            if n:
                self.objs[n].state |= SELECTED
                return self._end(self.objs[n])
        elif key in ('undo', 'help'):
            return self._operate(lambda look: look.special == key)
        elif key in ('up', 'down', 'tab'):
            self._enter(self._next(self.edit, -1 if key == 'up' else 1))
        elif self.edit and self.objs[self.edit].ted is not None:
            ob = self.objs[self.edit]
            text, self.index = typed(ob.ted, ob.ted.text, self.index, key)
            ob.ted = replace(ob.ted, text=text)
        return None

    def shortcut(self, char: bytes) -> Result | None:
        """Alternate and a character, as handled by MagiC and the libraries for extended objects."""
        return self._operate(lambda look: look.key == char)

    def at(self, x, y):
        ob = find(self.objs[0], x + self.x0, y + self.y0, self.threed)
        return None if ob is None else self.number(ob)

    def has(self, special):
        return any(ob.look is not None and ob.look.special == special for ob in self.objs.values())

    def _operate(self, wanted) -> Result | None:
        self._resume()
        for ob in self.objs.values():
            if (ob.look is not None and wanted(ob.look) and not ob.flags & HIDETREE and not ob.state & DISABLED
                    and ob.flags & (SELECTABLE | TOUCHEXIT)):
                result = self._down(ob)
                if self.watched is not None:
                    (_, _, leaves), self.watched = self.watched, None
                    result = self._clicked(ob, leaves)
                return result
        return None

    def draw(self):
        scr = Screen(self.w, self.h, self.mode, self.x0, self.y0)
        root = self.objs[0]
        self.drawer.draw(scr, root, root.x - self.x0, root.y - self.y0)
        ob = self.objs[self.edit]
        if self.over is None and self.edit and ob.ted is not None:
            x, y = self.place(ob)
            w, h, font = ob.w, ob.h, self.drawer.font(ob.ted.font)
            if self.threed and ob.flags & FL3DOBJ:
                x, y, w, h = inside((x, y, w, h), -ADJ3DSTD)
            free = max(0, w - len(ob.ted.template) * font.width)                      # gr_just
            x += (free + 1) // 2 if ob.ted.just == TE_CNTR else free if ob.ted.just == TE_RIGHT else 0
            y += max(0, h - font.height + 1) // 2
            scr.fill(x + position(ob.ted.template, self.index) * self.mode.font.width, y - 3, 1, self.mode.font.height + 6,
                     BLACK, FIS_SOLID, mode=MD_XOR)
        return scr


def _linked(tree: rsc.Tree, mode: ScreenMode) -> dict[int, Obj]:
    """All objects of a tree by number, hidden ones included."""
    found: dict[int, rsc.Object] = {}
    todo = [tree.root]
    while todo:
        o = todo.pop()
        found[o.obj] = o
        todo.extend(o.children)
    objs = {n: dialogs.convert(found[n], mode, None) for n in sorted(found)}
    for n, o in found.items():
        objs[n].children = [objs[c.obj] for c in o.children]
    return objs


def dialog(tree: rsc.Tree, mode: ScreenMode, threed: bool | str) -> Form:
    lay = dialogs.layout(tree, mode, as_menu=False)
    return Form(_linked(tree, mode), mode, threed, lay.x0, lay.y0, lay.w, lay.h)


def alert(raw: bytes, mode: ScreenMode, threed: bool | str, default: int = 0) -> Form:
    """form_alert(). The buttons are the last objects."""
    root = alerts.build(alerts.parse(raw), Drawer(mode, threed), default)
    m = alerts.MARGIN
    return Form(dict(enumerate([root, *root.children])), mode, threed, root.x - m, root.y - m, root.w + 2 * m, root.h + 2 * m)


# --------------------------------------------------------------------------- Menus

class MenuBar(Trial):
    """The menus drop down as soon as the mouse touches their title. The first one is shown as without accessories."""

    def __init__(self, tree: rsc.Tree, mode: ScreenMode, threed: bool | str):
        objs = _linked(tree, mode)
        super().__init__(objs, mode, threed, 0, 0, mode.width, mode.font.height + 3)
        bar, _, boxes = dialogs.menu_parts(tree)
        self.bar, self.active = objs[bar.obj], objs[bar.children[0].obj]
        self.titles = [c for c in self.active.children if c.type == G_TITLE]
        self.boxes = [objs[b.obj] for b in boxes]
        desk = dialogs.menu_fixup(tree, boxes[0])
        if desk is not None:
            self.boxes[0].children = [objs[c.obj] for c in desk.children]
            self.boxes[0].h = mode.font.height
        for b in self.boxes:
            x, y = self.place(b)
            self.w = min(dialogs.MAX_SIZE, max(self.w, x + b.w + 2))
            self.h = min(dialogs.MAX_SIZE, max(self.h, y + b.h + 2))
        self.title: Obj | None = None                          # selected title
        self.box: Obj | None = None                            # menu that is open
        self.item: Obj | None = None
        self.held = False                                      # the button was pressed in a title

    def _child(self, parent: Obj, x: int, y: int) -> Obj | None:
        px, py = self.place(parent)
        return find(parent, x, y, self.threed, px - parent.x, py - parent.y, 1)

    def _mark(self, item: Obj | None):
        if self.item is not None:
            self.item.state &= ~SELECTED
        self.item = item
        if item is not None and not item.state & DISABLED:
            item.state |= SELECTED

    def _close(self):
        self._mark(None)
        self.box = None

    def _leave(self):
        self._close()
        if self.title is not None:
            self.title.state &= ~SELECTED
            self.title = None

    def move(self, x, y):
        title = self._child(self.active, x, y)
        if title in self.titles:
            if title is not self.title or self.box is None:
                self._leave()
                i = self.titles.index(title)
                if not title.state & DISABLED and i < len(self.boxes):
                    title.state |= SELECTED
                    self.title, self.box = title, self.boxes[i]
            self._mark(None)
        elif self.box is not None:
            self._mark(self._child(self.box, x, y))

    def press(self, x, y):
        self.move(x, y)
        self.held = self._child(self.active, x, y) in self.titles
        if self.held:
            return None
        if self.item is not None:
            return self._choose()
        self._leave()
        return None

    def release(self, x, y):
        held, self.held = self.held, False
        self.move(x, y)
        return self._choose() if held and self.item is not None else None

    def _choose(self) -> Result:
        """The title stays selected until the program is done; here, until the next one is touched."""
        item, title = self.item, self.title
        self._close()
        if item.state & DISABLED:
            self._leave()
            return Result('locked', self.number(item), title=self.number(title))
        return Result('item', self.number(item), title=self.number(title))

    def draw(self):
        scr = Screen(self.w, self.h, self.mode)
        self.drawer.draw(scr, self.bar, *self.place(self.bar))
        y = self.mode.font.height + 2
        scr.line(0, y, self.w - 1, y, BLACK)
        if self.box is not None:
            self.drawer.draw(scr, self.box, *self.place(self.box))
        return scr


# --------------------------------------------------------------------------- View

def test_button(editor: QWidget) -> QToolButton:
    """Switches between editing and trying out, also with F5 anywhere in the editor."""
    b = QToolButton()
    b.setText(tr('Testen'))
    b.setToolTip(tr('Ausprobieren wie auf dem Atari ({key})', key='F5'))
    b.setCheckable(True)
    QShortcut(QKeySequence('F5'), editor, b.click, context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
    return b


KEYS = {Qt.Key.Key_Return: 'return', Qt.Key.Key_Enter: 'return', Qt.Key.Key_Tab: 'tab', Qt.Key.Key_Backtab: 'tab',
        Qt.Key.Key_Up: 'up', Qt.Key.Key_Down: 'down', Qt.Key.Key_Left: 'left', Qt.Key.Key_Right: 'right',
        Qt.Key.Key_Backspace: 'backspace', Qt.Key.Key_Delete: 'delete', Qt.Key.Key_Escape: 'escape'}


class TrialView(RenderedView):
    """Shows a trial and lets the user operate it."""

    happened = pyqtSignal(object)                              # Result

    def __init__(self):
        super().__init__()
        self.trial: Trial | None = None
        self.help = None                                       # number of an object -> text for its bubble
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def start(self, trial: Trial | None, pal=(), zoom: int = 1, help=None):
        self.trial, self.pal, self.help = trial, pal, help
        QToolTip.hideText()
        if trial is not None:
            self.zoom = zoom
            self.show_state()

    def show_state(self):
        self.set(self.trial.draw().rendered(self.pal), self.zoom, self.trial.mode.aspect)

    def _pass(self, method, *args):
        """Draw again only if something changed; just moving the mouse mostly changes nothing."""
        look = lambda: [(o.state, o.ted) for o in self.trial.objs.values()] + [
            getattr(self.trial, k, None) for k in ('edit', 'index', 'over', 'box')]
        before = look()
        result = method(*args)
        if look() != before:
            self.show_state()
        if result is not None:
            self.happened.emit(result)

    def _mouse(self, method, event):
        p = event.position()
        self._pass(method, int(p.x() // self.zoom), int(p.y() // (self.zoom * self.aspect)))

    def mousePressEvent(self, event):
        if self.trial is not None and event.button() == Qt.MouseButton.LeftButton:
            self._mouse(self.trial.press, event)
        elif self.trial is not None and event.button() == Qt.MouseButton.RightButton and self.help is not None:
            p = event.position()                               # as BubbleGEM does it
            n = self.trial.at(int(p.x() // self.zoom), int(p.y() // (self.zoom * self.aspect)))
            text = self.help(n) if n is not None else ''
            QToolTip.showText(event.globalPosition().toPoint(), '<p>' + html.escape(bgh.shown(text)).replace('\n', '<br>') + '</p>' if text else '', self, msecShowTime=60000)

    def mouseReleaseEvent(self, event):
        if self.trial is not None and event.button() == Qt.MouseButton.LeftButton:
            self._mouse(self.trial.release, event)

    def mouseDoubleClickEvent(self, event):
        if self.trial is not None and event.button() == Qt.MouseButton.LeftButton:
            self._mouse(self.trial.double, event)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if self.trial is not None:
            self._mouse(self.trial.move, event)

    def event(self, event):
        """Keys for the dialog are no shortcuts of the editor here."""
        if event.type() == QEvent.Type.ShortcutOverride and (self._key(event) is not None or self._alternate(event) is not None):
            event.accept()
            return True
        return super().event(event)

    def focusNextPrevChild(self, forward: bool) -> bool:
        return False                                           # Tab belongs to the dialog

    def _key(self, event) -> bytes | str | None:
        special = ('help' if event.key() in (Qt.Key.Key_F1, Qt.Key.Key_Help) else
                   'undo' if event.key() == Qt.Key.Key_Undo or event.matches(QKeySequence.StandardKey.Undo) else None)
        if special and self.trial is not None and self.trial.has(special):
            return special
        if event.key() in KEYS:
            plain = Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.KeypadModifier
            return None if event.modifiers() & ~plain else KEYS[event.key()]
        text = event.text()
        if len(text) != 1 or not text.isprintable():
            return None
        try:
            return rsc.from_edit(text)
        except ValueError:                                     # not in the Atari character set
            return None

    @staticmethod
    def _alternate(event) -> bytes | None:
        key = event.key()
        letter = Qt.Key.Key_A <= key <= Qt.Key.Key_Z or Qt.Key.Key_0 <= key <= Qt.Key.Key_9
        return bytes((int(key),)) if letter and event.modifiers() == Qt.KeyboardModifier.AltModifier else None

    def keyPressEvent(self, event):
        char = self._alternate(event)
        if char is not None and self.trial is not None:
            self._pass(self.trial.shortcut, char)
            return
        key = self._key(event)
        if key is None or self.trial is None:
            super().keyPressEvent(event)
        else:
            self._pass(self.trial.key, key)
