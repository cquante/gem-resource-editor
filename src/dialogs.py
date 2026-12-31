# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Object trees as images: build drawing trees in pixels from the parser's tree
(like rs_obfix) and draw them with objdraw.

  Dialogs  like ob_draw from the root
  Menus    like mn_bar (bar) and menu_down (one menu box per title), with
           the menu boxes side by side below the bar; optionally the desk
           menu as after menu_fixup without accessories
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import extobj
import objinfo
from objdraw import (ADJ3DOUT, ADJ3DSTD, BLACK, FL3DOBJ, G_BOX, G_IBOX, G_IMAGE, G_SHORTCUT, G_STRING, G_TITLE, HIDETREE,
                     MAX_DEPTH, OUTLINED, SHADOWED, Drawer, Obj, Screen, ScreenMode)
from rsc import DEF_MENU, DEF_UNKNOWN, DefNames, Object, Tree

MAX_SIZE = 2048            # largest image edge; limits broken coordinates
MENU_GAP = 12              # gap between menu boxes placed side by side

Box = tuple[int, int, int, int]       # x0, y0, x1, y1 (absolute)


@dataclass(eq=False)
class Layout:
    parts: list[tuple[Obj, int, int]]                 # subtree and its absolute position
    x0: int = 0                                       # top left corner of the extent
    y0: int = 0
    w: int = 1
    h: int = 1
    lines: list[tuple[int, int, int, int]] = field(default_factory=list)   # black lines
    menu: int = 0                                     # number of menu boxes (0 = not a menu)
    desk_fixup: bool = False                          # desk menu as after menu_fixup


def label(o: Object, names: DefNames | None) -> str:
    parts = [f'Obj {o.obj}']
    name = names.objects.get((o.tree, o.obj)) if names and o.tree is not None else None
    if name:
        parts.append(name)
    parts.append(objinfo.type_name(o))
    content = objinfo.content(o)
    if content:
        parts.append(content)
    for desc in (objinfo.flag_names(o.flags), objinfo.state_names(o.state)):
        if desc:
            parts.append(desc)
    return ' · '.join(parts)


def convert(o: Object, mode: ScreenMode, names: DefNames | None) -> Obj:
    x, y, w, h = objinfo.pixels(o, mode.font.width, mode.font.height, mode.width)
    item = o.item if o.item is not None and o.item.kind != 'error' else None
    ob = Obj(o.type, x, y, w, h, flags=o.flags, state=o.state, spec=o.spec,
             text=o.text or b'', ted=o.ted, label=label(o, names), key=o.index,
             look=extobj.look(o.type, o.ext_type, o.flags, o.state, o.text, mode.extras))
    if item is not None:
        if o.type == G_IMAGE:
            ob.image, ob.image_color = item.variants[1].data, item.color
        else:
            ob.icon = item
    return ob


def _extent(ob: Obj, ax: int, ay: int) -> list[Box]:
    """Area an object may cover including outline, shadow, 3D border and icon text."""
    th = abs(Drawer.thickness(ob))
    m = 3 + 3 * th + ADJ3DSTD + (ADJ3DOUT if ob.state & OUTLINED else 0)
    s = 2 * th if ob.state & SHADOWED else 0
    boxes = [(ax - m, ay - m, ax + ob.w + m + s, ay + ob.h + m + s)]
    if ob.icon is not None:
        it = ob.icon
        for rx, ry, rw, rh in ((it.xicon, it.yicon, it.w, it.h), (it.xtext, it.ytext, it.wtext, it.htext)):
            boxes.append((ax + rx, ay + ry, ax + rx + rw, ay + ry + rh))
    return boxes


def seen(tree: Tree, hidden: set[int], all_shown: bool) -> Tree:
    """
    The tree as the editor is to show it, a copy with other flags. hidden: numbers of objects to leave out;
    all_shown: draw those with HIDETREE, too.
    """
    if tree.root is None or not hidden and not all_shown:
        return tree
    new = {id(o): replace(o, flags=(o.flags & ~HIDETREE if all_shown else o.flags) | (HIDETREE if o.obj in hidden else 0)) for o in tree.objects}
    for o in new.values():
        o.children = [new.get(id(c), c) for c in o.children]
    return replace(tree, root=new.get(id(tree.root), tree.root), objects=list(new.values()))


def reach(o: Object, mode: ScreenMode) -> list[Box]:
    """What an object and everything in it, hidden or not, really cover; positions relative to its box."""
    out, todo = [], [(o, 0, 0, 1)]
    while todo:
        o, x, y, depth = todo.pop()
        ob = convert(o, mode, None)
        x, y, th = x + ob.x, y + ob.y, Drawer.thickness(ob)
        m = max(0, -th) + (ADJ3DSTD if ob.flags & FL3DOBJ else 0)
        if ob.state & OUTLINED:
            m = max(m, 3) + ADJ3DOUT
        if ob.look is not None and ob.look.own:                # MyDial makes some objects larger
            m = max(m + 1, 4)
        s = 2 * abs(th) if ob.state & SHADOWED else 0
        top = mode.font.height // 2 if ob.look is not None else 0          # title in the frame of a group
        text = max(len(ob.text), *((len(ob.ted.text), len(ob.ted.template)) if ob.ted is not None else (0,)))
        over = max(0, text * mode.font.width - ob.w)                       # of a text that is too long
        left = 0 if ob.type in (G_STRING, G_TITLE, G_SHORTCUT) else over
        line = 3 if ob.type == G_STRING and ob.state & 0xFF00 == 0xFF00 else 0      # MagiC draws one below the text
        out += [(x - m - left, y - m - top, x + ob.w + over + m + s, y + ob.h + m + s + line), *_extent(ob, x, y)[1:]]
        if depth <= MAX_DEPTH:
            todo += [(c, x, y, depth + 1) for c in o.children]
    return out


def overlap(a: list[Box], b: list[Box]) -> bool:
    return any(p[0] < q[2] and q[0] < p[2] and p[1] < q[3] and q[1] < p[3] for p in a for q in b)


def _subtree(o: Object, mode: ScreenMode, names: DefNames | None,
             ax: int | None = None, ay: int | None = None) -> tuple[Obj, list[Box]]:
    """
    Convert the subtree at `o` the way ob_draw(tree, o, MAX_DEPTH) draws it.
    (ax, ay): absolute position of `o`; its own coordinates if omitted.
    """
    top = convert(o, mode, names)
    ax = top.x if ax is None else ax
    ay = top.y if ay is None else ay
    boxes: list[Box] = []
    todo = [(top, o, ax, ay, 1)]
    while todo:
        ob, src, x, y, depth = todo.pop()
        boxes.extend(_extent(ob, x, y))
        if depth <= MAX_DEPTH and not ob.flags & HIDETREE:
            for c in src.children:
                cob = convert(c, mode, names)
                ob.children.append(cob)
                todo.append((cob, c, x + cob.x, y + cob.y, depth + 1))
    return top, boxes


def _finish(lay: Layout, boxes: list[Box]) -> Layout:
    for x1, y1, x2, y2 in lay.lines:
        boxes.append((min(x1, x2), min(y1, y2), max(x1, x2) + 1, max(y1, y2) + 1))
    lay.x0 = min(b[0] for b in boxes)
    lay.y0 = min(b[1] for b in boxes)
    lay.w = max(1, min(max(b[2] for b in boxes) - lay.x0, MAX_SIZE))
    lay.h = max(1, min(max(b[3] for b in boxes) - lay.y0, MAX_SIZE))
    return lay


def menu_parts(tree: Tree) -> tuple[Object, Object, list[Object]] | None:
    """
    Structure of a menu bar as in gemmnlib.c: the root (THESCREEN) with object 1
    as the bar (THEBAR) and object 2 (THEACTIVE) holding the titles; the last child
    of the root (THEMENUS) contains one menu box per title.
    """
    root = tree.root
    if root is None or len(root.children) < 2:
        return None
    bar, menus = root.children[0], root.children[-1]
    if bar.obj != 1 or bar.type != G_BOX or not bar.children:
        return None
    active = bar.children[0]
    if active.obj != 2 or active.type != G_IBOX or not any(c.type == G_TITLE for c in active.children):
        return None
    if menus.type != G_IBOX or not menus.children:
        return None
    return bar, menus, menus.children


def is_menu(tree: Tree, names: DefNames | None = None) -> bool:
    if names and names.tree_types.get(tree.index, DEF_UNKNOWN) not in (DEF_UNKNOWN, DEF_MENU):
        return False                                 # early RCS write “unknown” for all trees
    return menu_parts(tree) is not None


def menu_fixup(tree: Tree, dabox: Object) -> Object | None:
    """
    Desk menu like menu_fixup() in gemmnlib.c, which mn_bar() calls when showing the
    bar, here without loaded accessories: the first menu box loses all its children and
    gets back only the object with the next number (dabox+1, “About …”); its height
    becomes one character height. With accessories, the separator (dabox+2) and, from
    dabox+3 on, their names would be added. None if there is no dabox+1.
    """
    about = next((o for o in tree.objects if o.obj == dabox.obj + 1), None)
    if about is None:
        return None
    return replace(dabox, h=1, children=[about])     # h: 1 character, no pixel offset


def layout(tree: Tree, mode: ScreenMode, names: DefNames | None = None,
           as_menu: bool = True, desk_fixup: bool = False) -> Layout | None:
    """
    Determine drawing trees and extent (without drawing yet).
    desk_fixup: for menus, show the desk menu as mn_bar() sets it up without accessories.
    """
    if tree.root is None:
        return None
    if as_menu and is_menu(tree, names):
        return _menu_layout(tree, mode, names, desk_fixup)
    root, boxes = _subtree(tree.root, mode, names)
    return _finish(Layout([(root, root.x, root.y)]), boxes)


def _menu_layout(tree: Tree, mode: ScreenMode, names: DefNames | None, desk_fixup: bool = False) -> Layout:
    """
    Menu bar spread out: every menu box (menu_down) as close as possible to its real
    position, moved right only as far as needed not to cover the previous one; its title
    moves along and keeps the same offset above it as in the file.
    Matching as in menu_sub(): n-th title below THEACTIVE ↔ n-th box in THEMENUS.
    """
    bar_o, menus_o, boxes_o = menu_parts(tree)
    desk = menu_fixup(tree, boxes_o[0]) if desk_fixup else None
    if desk is not None:
        boxes_o = [desk] + boxes_o[1:]
    root = convert(tree.root, mode, names)
    menus = convert(menus_o, mode, names)

    # mn_bar: the bar; the titles are placed one by one with their boxes below
    pos = convert(bar_o, mode, names)
    bx, by = root.x + pos.x, root.y + pos.y
    bar, boxes = _subtree(bar_o, mode, names, bx, by)
    active = bar.children[0]
    titles = [c for c in active.children if c.type == G_TITLE]
    active.children = [c for c in active.children if c.type != G_TITLE]
    ax0, ay0 = bx + active.x, by + active.y              # position of THEACTIVE
    lay = Layout([(bar, bx, by)], menu=len(boxes_o), desk_fixup=desk is not None)

    base_x, base_y = root.x + menus.x, root.y + menus.y
    box_cursor = title_cursor = None
    right = bx + mode.width - bar.x                      # at least the screen width
    for i in range(max(len(titles), len(boxes_o))):
        title = titles[i] if i < len(titles) else None
        box_o = boxes_o[i] if i < len(boxes_o) else None
        box_pos = convert(box_o, mode, names) if box_o is not None else None
        orig_box = base_x + box_pos.x if box_pos is not None else None
        orig_title = ax0 + title.x if title is not None else None

        # shift relative to the file: box and title must not cover anything
        shift = 0
        if box_pos is not None and box_cursor is not None:
            shift = max(shift, box_cursor - orig_box)
        if title is not None and title_cursor is not None:
            shift = max(shift, title_cursor - orig_title)

        if title is not None:
            tx, ty = orig_title + shift, ay0 + title.y
            lay.parts.append((title, tx, ty))
            boxes.extend(_extent(title, tx, ty))
            title_cursor = tx + title.w
            right = max(right, title_cursor)
        if box_o is not None:
            x, y = orig_box + shift, base_y + box_pos.y
            sub, ext = _subtree(box_o, mode, names, x, y)
            lay.parts.append((sub, x, y))
            boxes.extend(ext)
            box_cursor = max(b[2] for b in ext) + MENU_GAP
            right = max(right, x + sub.w)

    # bar and separator across everything that was moved (at least the screen width)
    bar.w = right - bx
    boxes.extend(_extent(bar, bx, by))
    hbox = mode.font.height + 3
    lay.lines.append((0, hbox - 1, max(mode.width, right) - 1, hbox - 1))
    return _finish(lay, boxes)


def draw(lay: Layout, mode: ScreenMode, threed: bool | str = True, lines: bool | None = None) -> Screen:
    scr = Screen(lay.w, lay.h, mode, lay.x0, lay.y0)
    drawer = Drawer(mode, threed, lines)
    for ob, ax, ay in lay.parts:
        drawer.draw(scr, ob, ax - lay.x0, ay - lay.y0)
    for x1, y1, x2, y2 in lay.lines:
        scr.line(x1 - lay.x0, y1 - lay.y0, x2 - lay.x0, y2 - lay.y0, BLACK)
    return scr
