# GEM RSC Editor

**English** · [Deutsch](README_de.md)

[![Tests](https://github.com/cquante/gem-resource-editor/actions/workflows/tests.yml/badge.svg)](https://github.com/cquante/gem-resource-editor/actions/workflows/tests.yml)

An editor for GEM resource files (`*.RSC`) of the Atari ST, TT and Falcon. It builds on the
[GEM RSC Viewer](https://github.com/cquante/gem-resource-viewer) and draws dialogs, menus, alerts, icons
and mouse cursors the way the AES of EmuTOS puts them on the screen.

![Pixel editor with an icon from EmuTOS](docs/pixels-en.png)

![Alert editor with a live preview](docs/alert-en.png)

![Dialog editor](docs/dialog-en.png)

## Status

| Category | View | Edit |
|---|---|---|
| Icons, color icons, bitmaps, mouse cursors | yes | yes |
| Strings, alerts, TEDINFOs | yes | yes |
| Menus, dialogs | yes | position, size, flags, state, colors, texts |

Dialogs, menus, alerts, strings and images can be created, duplicated and deleted, as can the objects in dialogs and
menus. New files can be made from scratch. Names can be edited, and constants for C, Pascal, GFA-Basic and assembler can be written.

Supported: the Atari format (big-endian), PC GEM (little-endian), the large format with 32-bit offsets and the
color icon extension. Name files (`.HRD`, `.DEF`, `.RSD`, `.DFN`, `.RSO`) next to the RSC are
read and written, `.RSM` is only read.

## Requirements and start

Python 3.10 or newer (developed and tested with 3.14) and PyQt6, nothing else.

```
sudo apt install python3-pyqt6        # Debian, Ubuntu, Kubuntu
pip install -r requirements.txt       # or with pip
python3 src/editor.py FILE.RSC
```

```
./install.sh                 launcher, start menu entry (Development), double click on .rsc files
./install.sh --set-default   become the default for .rsc even if another program is registered
./install.sh --uninstall     remove everything again
```

The script needs no root rights and copies nothing; everything refers to this folder.

The user interface is available in English and German. It follows the system language; `--lang en`, `--lang de`
or the environment variable `GEM_RSC_LANG` selects one explicitly.

## Usage

The tree is on the left: the file, below it the categories, below those their elements. A click on the file or a
category shows the overview, a click on an element opens it in a tab. A tab is provisional at first and the next
click replaces it; a double click or a change keeps it.

**Changes live in the node, not in the editor.** A tab can be closed at any time without losing anything; even the
undo history stays. Changed nodes are marked with a dot ●. “Save” brings the changes into the file.

In an open element, “Undo” (Ctrl+Z) concerns only this one. In the overview it takes back the last change in the whole file and
opens the element concerned; pressed again, it goes on with the change before, until something else is done. New and deleted
elements count as well, and what changed several elements at once, such as replacing all, is one step. “File → Reload” (Ctrl+R)
reads the file from the disk again, after asking if there are unsaved changes.

### New files and elements

“File → New …” starts an empty resource. New elements are added with “Edit → New element”, the button in the overview of a
category or the context menu of the tree, which also duplicates and deletes (Del).

There are templates for dialogs: message with OK and Cancel, input fields, choice with radio buttons, list with scroll
bar, progress display and “About the program”. They only consist of object types of the original AES and therefore work
under any TOS.

Deleting only marks the node: it is crossed out and can be restored until the file is saved. Images that an object still
shows cannot be deleted. TEDINFOs come and go with their objects. Whatever follows a deleted tree, string or image moves up
by one number; names in name files are carried along as described under “Dialogs and menus”.

### Images

| Key | Tool | Key | Command |
|---|---|---|---|
| B | pen | X | swap colors |
| E | eraser | H, V | flip |
| L | line | T | rotate by 90° |
| R, Shift+R | rectangle, filled | G | grid |
| O, Shift+O | ellipse, filled | +, −, 0 | zoom, fit |
| F | fill | Ctrl+mouse wheel | zoom |
| I | color picker | middle mouse button | pan |
| D, Shift+D | gradient, linear or radial | | |
| S | selection | arrow keys | move the selection or the whole image |

The left mouse button paints with the first color, the right one with the second (initially “transparent”).

Gradients run from the first to the second color, from the point where the drag starts to where it ends. They fill
the selection or, without one, the connected area under the starting point. In-between shades are taken from the
palette and dithered; the button next to the selection tool turns this off.

“Resize …” adapts the objects showing the image on request, by as many pixels as the image grows or shrinks. “Adapt size to
the image” in the context menu of a dialog gives the selected objects exactly the size of their image.

### Copy and paste

Ctrl+C in the tree or the overview copies elements with all their properties, Ctrl+V pastes them as new elements, also in
another window of the editor: all color depths, masks, images of their own for “selected”, text, character, colors and
positions. Several elements can be selected in the overview; a category in the tree stands for all of its elements.
Dialogs and menus bring their TEDINFOs and images along; images the target file already has exactly like that are shared.
Names come along if they are not taken in the target file.

“Replace by clipboard” gives an existing image, string or alert the copied contents. Its number and name stay, and so do the
objects showing the image.

Shift+Ctrl+C and Shift+Ctrl+V do the same from anywhere, also with a tab open. In the pixel editor Ctrl+C copies the
selection, or without one the whole element; Ctrl+V inserts pixels there, with unchanged color numbers if the number of
colors is the same. Other programs get a picture or text. The other way round, a picture from another program, pasted with an
image category chosen, leads to the same dialog as dragging.

Objects in dialogs can be copied (Ctrl+C), cut (Ctrl+X) and pasted (Ctrl+V) as well, with everything inside them, also
several at once and into a dialog of another file. They go into the selected box, otherwise next to the selected object. In
menus this works for entries and, with a title selected, for whole menus except the first one; those to the right move on.
Copied icons and bitmaps become objects showing them when pasted into a dialog.

### Pictures from other programs

Drag a picture from the file manager or a web browser onto “Icons”, “Color icons” or “Bitmaps” in the tree, or into the
overview of such a category, and it becomes a new element. Dropped into a pixel editor, it is inserted there. Before that
a dialog shows the result and lets you choose size, fit, dithering, brightness and contrast, make the background
transparent, and pick the color depths of a color icon; “Cancel” changes nothing. Several pictures at once are shown one
after the other, or all converted like the first one.

New elements start in the shape of the picture; larger pictures become icons about 32 pixels long. The lock beside width and
height keeps them together: when one changes, the other follows, and the picture is scaled with them. As the width has to be a
multiple of 16, the height is derived from it. Color icons start with 256 colors if that comes visibly closer to the picture than 16;
on screens with 16 colors, however, the AES then shows the monochrome image. “16 and 256 colors” suits both.

Icons and bitmaps are always monochrome in GEM; only color icons have colors. For colored pictures the dialog says so and
offers to create a color icon instead.

Dropped onto a dialog, the picture becomes a new bitmap, icon or color icon, as chosen, and at once an object showing it,
in the box under the mouse. For colored pictures, color icon is preselected. Undo in the dialog removes the object; the image stays in the tree and can be deleted there.

“Multicolor from bitmaps” turns a colored picture into two to four monochrome bitmaps on top of each other, plus one for
white where the picture has any. Unlike a color icon this needs no newer AES. The editor picks the best of the 16 GEM colors;
for ST medium they can be limited to black, red and green. The bitmaps lie in an invisible box and are moved and copied
with it.

A name for the constants is suggested from the file name, such as `OEL_KANNE` for “Öl-Kanne.png”; it can be changed or
removed in the dialog. Bitmaps and mouse cursors carry it themselves. Icons and color icons have no number for programs in
the RSC format, so the first object showing them gets it. Until then the editor remembers the name, but only while the file
is open.

It works the other way round, too: drag an image from the tree or the overview to a folder in the file manager, and it is
saved there as a PNG file; dragging a category exports all of its images. In the overview, Ctrl + click selects several.
Dialogs, menus and alerts are exported as drawn on the screen. Color icons are exported in their most colorful depth.
“Export as PNG to a folder …” in the context menu does the same without dragging. An image dragged from the tree onto a
dialog gets an object there, without being copied.

For icons, color icons and mouse cursors the dialog also suggests a mask: a closed area one pixel larger than the picture
all around, if the background is transparent or plain. It can also be without the margin, exactly like the picture, or
cover the whole area.

In the pixel editor the picture becomes a movable cutout, or replaces the whole image, for color icons also in all color
depths at once (images of their own for “selected” are dropped then). “From picture file …” in the context menu of a
category and “Import image …” in the editor do the same without dragging. Any format Qt can read will do, such as PNG,
JPEG, GIF, BMP, SVG or WebP, and the GEM pictures IMG and XIMG. “Export as PNG or IMG …” in the pixel editor also writes IMG files. Mouse cursors are only possible in files without bitmaps, because nothing else tells them apart.

### Dialogs and menus

A click selects an object, dragging moves it, the handles resize it. The arrow keys do the same (with Shift: size),
Esc selects the parent. Positions snap to characters, half characters or pixels. The side panel holds type, text,
position, flags, state, 3D kind and the look of boxes. A double click opens the image or TEDINFO of an object.
Hints below point out objects that cannot be clicked, a dialog that cannot be left, or input fields of more than
80 characters, for which a plain AES has no room.

Bits 12–15 of the flags and 8–15 of the status have no common name; programs and libraries use them for their own
purposes. They can be set one by one by their number. For objects drawn by the program (`G_USERDEF`) the side panel shows
`ub_code` and `ub_parm` of the USERBLK. `ub_code` is usually 0 until the program enters its drawing routine, `ub_parm` is
a number that this routine receives.

`G_SHORTCUT` is a text whose key (as in menus, for example `^O`) is drawn at the right edge of the object. It is meant for
menus in windows and popups. MagiC and XaAES know this type; any other AES leaves its place empty, which “View → Extended
objects” shows, too, and a hint points it out. “Type” turns it into a `G_STRING` and back.

“Type” also turns texts and buttons into formatted ones with a TEDINFO and back, and bitmaps, icons and color icons into each
other. The editor tells if something gets lost, such as colors or the mask. It also warns about keys used twice, in menus and
for underlined letters in dialogs.

Ctrl or Shift + click selects several objects, as does a rubber band drawn on the background of the dialog; with Shift
held down it can start inside a box, too. Ctrl+A selects everything in the same box. The selected objects are moved,
duplicated and deleted together, and flags, status and colors apply to all of them. “Align” lines them up with the
object clicked last (bold frame), gives them the same width or height, or distributes them evenly. It also moves what is
selected to the middle of the box around it or makes it as wide or high as that box. Numbers do not change by that. In menus several objects can be moved and aligned, but only added and deleted one by one.

The buttons above the drawing (or the context menu) add, duplicate (Ctrl+D) and delete (Del) objects and change their
order (Ctrl+Up, Ctrl+Down). In the list of a dialog, objects can also be dragged into another box; they stay in place
on the screen. In menus, entries, separators and whole menus are added, and boxes and positions adjust themselves. The
first menu belongs to the AES and keeps its structure.

“Sort” arranges the objects by their position, in rows or columns from any corner: several selected objects among
themselves, or everything in the selected box. They also get new numbers in this order, because Tab goes through the input
fields by number; “Change numbers, too” switches this off. Nothing changes on the screen, as objects that overlap keep their order.
Constants written by the editor and name files follow when saving, but the program has to be compiled again. “By hand” is for
any other order: click the objects one after the other, each shows its number; Return leaves the rest behind them, Esc cancels.

“Remove box, keep contents” (Ctrl+Shift+G) deletes the selected box, but not what is in it: that moves up into the box around it
and stays in place on the screen. Only the border and the filling of the box disappear, and the numbers after it move up. If the box
had the flag HIDETREE, its contents get it. Radio buttons belong together if they are in the same box; if two groups become one by
this, the editor says so.

“Hide” (Ctrl+H, eye button) leaves the selected objects out of the drawing to get at those below them, for example in dialogs
with several layers in the same place. They are gray in the list and still in the file; Ctrl+Shift+H shows all of them again.
“Show objects with HIDETREE” draws those the program shows only later, without changing the flag. Neither affects the test mode.

“Add → Blocks” puts several objects that belong together below the contents of the dialog, such as OK and Cancel or a
list with scroll bar; the dialog grows if necessary. In menus, “Align keys” lines up all keys at the right edge and widens
boxes that are too narrow for that. A key is what follows `^`, the arrow for Shift or the character for Alternate, or
something short after at least two spaces.

Programs address objects by number. In dialogs new objects are therefore appended at the end, and only deleting or
renumbering on request changes existing numbers. Menus are always numbered in order. The editor reports how many
objects are affected. When saving, it carries the names in HRD, DEF, RSD, DFN and RSO files along (with a `.bak` copy).
RSM files are not adapted.

### Extended objects

Atari's AES has no checkboxes, round radio buttons, group frames, headlines or buttons with an underlined key. Two
conventions for them have become common, and the editor understands both:

| | MagiC | MyDial / FlyDial |
|---|---|---|
| Marked by | `WHITEBAK` and the high byte of `ob_state` | a number in the high byte of `ob_type` |
| Key | position in the high byte | `[` before the letter, only with type 18 |
| Drawn by | MagiC and XaAES, elsewhere cflib | a library in the program |

The MyDial objects look as with the original library, version 2.10; only the arrows of the popup button are our own.

The MagiC kind is recommended for new dialogs. Without support the objects are ordinary buttons, so the dialog still
works. Extended objects are added with the plus menu; “Kind” and “Key” on the right convert existing ones. “View →
Extended objects” shows, for comparison, how a plain AES draws the dialog. Other numbers in `ob_type` belong to the
program in question; they are kept and can be changed as a number.

MyDial also has buttons for the keys Undo (type 18 with bit 11 of the flags, or type 31) and Help (type 21).

In the test mode, Alt with the underlined letter triggers the object, Ctrl+Z the Undo button and F1 the Help button.

### 3D objects

“View → 3D objects” chooses who draws them. The default is the current EmuTOS. TOS 4.02 to 4.04 on the Falcon places the text of
activators (`FL3DACT`) a little differently, has a light outer line around backgrounds (`FL3DBAK`) with `OUTLINED`, and draws neither
separator lines nor underlined titles. “None” is for all older versions; up to TOS 4.01 the 3D flags have no effect.
Alerts follow this choice, too: Atari's TOS divides the box differently from EmuTOS. The icons are always those of EmuTOS.
Monochrome icons without a text still get its background in Atari's TOS.

### Trying it out

“Test” (F5) in a dialog, menu or alert lets you operate it as on the Atari, without an emulator. Buttons, radio buttons and
input fields respond, Tab and the arrow keys change the field, Return triggers the default button, Esc clears the field.
Menus drop down under the mouse. A line above the dialog tells what the program would receive, such as the object
that ends `form_do()`; the next click or key goes on. For alerts you can choose the default button.

The test follows the behavior of EmuTOS, including what is allowed in input fields. It changes nothing in the resource. Objects drawn
by the program (`G_USERDEF`) remain placeholders, the first menu appears as without accessories, and submenus do not open.

### Names and constants

F2 names the element selected in the tree, or the object selected in a dialog (side panel, “Name”). Images and TEDINFOs
are named after the object showing them. Letters, digits and `_` are allowed; how long a name may be depends on the name
file: 8 characters in DEF, RSD and DFN, 16 in HRD, 32 in RSO. New and changed names go into the existing name files
when saving; if there is none (or only an RSM file), an HRD file is created.

“Edit → Prefix for names …” puts the beginning of the name of the dialog before the names of its objects, such as `SET_OK` in
`SETTINGS`. It is already in the field when an object without a name gets one; names that exist stay as they are.

“File → Write constants” writes the numbers of everything that has a name, for

| Language | File | How to use it |
|---|---|---|
| C | `.h` | `#include "NAME.h"` |
| Pascal (Pure Pascal, Free Pascal) | `.inc` | `{$I NAME.INC}` in the declaration part |
| GFA-Basic 3 | `.lst` | read with MERGE; after renumbering, delete the old block first |
| Assembler (Devpac, Pure Assembler, vasm) | `.i` | `include NAME.I` |

Files written by the editor and lying next to the resource are renewed with every saving, files from other programs are
left alone. Names a language does not allow, or that it cannot tell apart (Pascal and GFA-Basic ignore upper and lower
case), are reported and only appear as comments.

### Source code instead of an RSC file

“File → Write as source code” writes the whole resource in a form that is built into the program, for example for an
accessory without an RSC file beside it.

| Language | File | How to use it |
|---|---|---|
| C (Pure C, AHCC, gcc with gemlib) | `.rsh` | include it in one module and call `name_rsc_init()` once |
| Pascal | `.pas` | unit; call `name_init(wchar, hchar, width)` once |
| Assembler | `.s` | tables `name_rsc_trees`, `_strings` and `_images`; `rsrc_obfix` for all objects before drawing |

`name_rsc_tree[n]`, `name_rsc_string[n]` and `name_rsc_image[n]` (functions in Pascal) take the place of `rsrc_gaddr`. The
numbers still come from the constants. Color icons are monochrome, because only `rsrc_load` converts them for the screen,
and the program enters its drawing routine for `G_USERDEF` (`ub_code` in the USERBLK). The editor renews these files when saving, too.

### Comments

Shift+F2 comments on the element selected in the tree, or on the object selected in a dialog, for example “only visible
while a file is open”. The input fields are below the tree and always show the comments on the open element and the
selected object. There is room for three lines of 250 characters each.

Comments are kept in the RSO file, the format of ORCS; other name files have no room for them. If there is none, the
editor creates it when saving. If the element or object has a name, its comment also appears in the files of constants:
short ones in the line of the constant, longer ones above it, in plain ASCII.

### Help texts for BubbleGEM

BubbleGEM shows help in speech bubbles; the texts are in a BGH file beside the resource. The editor reads `NAME.BGH` when opening
and writes it when saving. The input fields are in “Speech bubbles”, a tab beside the comments (Ctrl+F2): one text for the dialog, menu or alert
as a whole, one for the selected object, and with alerts one for each button. A new line in the field is a line break in the bubble.
BubbleGEM shows no more than 255 characters; the editor warns about longer texts.

If trees, objects or alerts get new numbers, the help texts follow them; all other lines of the file stay as they are.
“Common texts” lists the sections `More` and `User`: `>12` in a help text shows text 12 of `More`, and the program itself asks for those in `User`.
A click with the right mouse button in the test mode shows the bubble. The binary form of the files (`#BGB`) is reported and left alone.

### Find and replace

Ctrl+F opens the search below the editors. It covers texts, templates, names, comments and help texts of the whole resource,
including unsaved ones; `T3`, `T3.O14` and `S5` jump to the tree, object or string with that number. Return and the arrow keys go from hit
to hit, and the editor shows the object. With “Wildcards”, `*` stands for any characters, `?` for one and `[a-z]` for one of these; the whole
text is compared then, and nothing can be replaced.

All checked texts are replaced; names, comments and help texts are left alone. Menus adjust to the new lengths, and underlined keys are kept.
Whatever would destroy an alert or a template is left out and reported. “Take back replacement” undoes the last
replacement in all elements at once.

### Translating

“File → Translate → Write table of texts” creates a CSV file with all texts of the resource, for LibreOffice Calc for
example (character set UTF-8, separator semicolon). Each language gets a column of its own; empty cells stay
untranslated. If there already is a resource in the other language with the same structure, “Fill from RSC file” fills the
column from it.

“Read translated table” shows for each language how much is translated and where there is a problem, and creates files of
their own for all checked languages next to the original, such as `QED_EN.RSC` and `QED_FR.RSC`, including name files.
The original stays unchanged. Files that are there already are written anew after a question; adjustments made in them
are lost. Alternatively, one language can be put into the opened file.

- Not taken over are texts with characters the Atari does not have, templates with another number of input positions,
  alerts with another structure, and texts whose original is no longer in the resource.
- Notes point out texts that do not fit into their object, alert lines that are too long, different placeholders
  (`%s`, `%d`) and underlined keys that change.
- In menus, titles and boxes move to suit the new lengths, and shortcuts line up at the right edge again.

After changes to the original, write the table over the old one: translations of unchanged texts stay, and empty cells
show what is missing. Further columns of the table count as languages and are kept.

### Comparing files

“File → Compare with other file” opens a tab with all differences to another resource, such as an older version (`.bak`
as well) or one in another language. Choosing the opened file itself shows the changes since it was last saved.

- Both versions are shown side by side: changes are framed in orange, what is only here in green, what is only there in
  red. In images, differing pixels are marked in red.
- Inserted or moved elements and objects do not confuse the comparison. A line at the top tells whether the same header
  file fits both versions.
- “Take over other version” fetches an element from the other file, “Copy to here” one that is missing here.
- “Disregard” hides differences in texts, position and size, looks, and names. What is hidden also stays unchanged when
  taking over: a translated dialog can get a new layout and keep its texts.

If two dialogs show different versions of the same image, the difference is listed with the image, not the dialog.

### Texts

All fields work in the Atari character set, including control characters; the table on the right inserts any
character.

- **Alerts:** icon, lines and buttons separately or as an alert string, with a preview as by `form_alert()` and
  hints about the limits of EmuTOS and Atari TOS.
- **TEDINFOs:** text, template and validation below each other, plus font (including GDOS), alignment, border and
  colors. `te_txtlen` and `te_tmplen` follow the texts.

## Saving

- If the length stays the same, the editor changes only the bytes concerned. Otherwise the rest of the file moves
  and all references are adjusted. Unknown data is preserved.
- Before writing, the result is read again and compared with the working state.
- The first overwrite creates a copy of the original (`NAME.RSC.bak`).
- In the standard format, the part before the color icons is limited to 64 KB; the editor reports this.
- The large format (Interface format) has no such limit, but `rsrc_load` cannot load it; the program needs a loader of its own.
  The overview of the file warns about this.

## Tests

```
python3 tests/run.py
python3 tests/run.py --corpus ~/Atari:~/src    # also with real files, which are only read
```

Qt runs without a window, and the editor's settings are left untouched.

`tests/real_aes.py` has a real AES draw the dialogs and menus of a file and compares every pixel with the drawing of the editor.
It needs a QEMU with the Atari machines (`atari-st`, `atari-tt` …), the mtools and a ROM of TOS 1.04 or later or of EmuTOS:

```
python3 tests/real_aes.py --rom TOS206DE.IMG --pictures differences FILE.RSC
```

The machine is chosen by the ROM, and QEMU runs without window and sound. With a ROM of TOS 4 it starts a Falcon in Hatari instead, with 16 or (`--colors 256`) 256 colors. `run.py` does not start this comparison.

## Layout

| File | Purpose |
|---|---|
| `src/editor.py` | main window |
| `src/document.py` | opened file, elements with their state and undo history |
| `src/writer.py` | writing changes into the RSC file |
| `src/imageeditor.py`, `src/canvas.py`, `src/pixels.py` | pixel editor, canvas, pixel operations |
| `src/objecteditor.py` | editor for dialogs and menus |
| `src/retype.py` | turning objects into other types |
| `src/imageexport.py` | PNG files and dragging out of the window |
| `src/img.py` | GEM pictures (IMG, XIMG) |
| `src/trial.py` | trying out dialogs, menus and alerts |
| `src/extobj.py` | extended objects of MagiC and MyDial |
| `src/imageimport.py` | conversion of pictures from other programs, adjustment dialog |
| `src/clip.py` | elements on the clipboard |
| `src/templates.py` | templates for dialogs, and blocks |
| `src/create.py` | empty files, new and copied elements |
| `src/objtree.py` | structure of object trees: add, delete, move, menus |
| `src/namefiles.py` | brings name files up to date |
| `src/header.py` | constants for C, Pascal, GFA-Basic and assembler |
| `src/source.py` | resource as source code for C, Pascal and assembler |
| `src/texteditors.py` | editors for strings, alerts and TEDINFOs |
| `src/compare.py`, `src/compareview.py` | comparison of two resources |
| `src/bgh.py`, `src/helppanel.py` | help texts for BubbleGEM: file and input |
| `src/notepanel.py` | comments on elements and objects |
| `src/search.py`, `src/searchpanel.py` | find and replace |
| `src/translation.py`, `src/translationdialog.py` | table of texts for translations |
| `src/views.py`, `src/theme.py` | overviews; icons, GEM font and drawing helpers |
| `src/rsc.py` | parser for RSC and name files |
| `src/objdraw.py`, `src/dialogs.py`, `src/alerts.py`, `src/render.py`, `src/mforms.py` | drawing like the AES and VDI |
| `src/filemap.py`, `src/objinfo.py` | file map, descriptions of types, flags and states |
| `src/i18n.py`, `src/lang_en.py` | language selection and English texts |
| `src/fonts.py`, `src/palettes.py`, `src/alerticons.py` | system fonts, palettes and alert icons from EmuTOS |
| `tools/makefont.py` | generates `src/gemsystem.ttf` |

Comments are written in English. The user interface texts in the code are German and also serve as translation keys.

## Sources

- [EmuTOS](https://emutos.sourceforge.io/): its AES, VDI and `tools/erd.c` are the reference for the format and
  the drawing; the fonts, palettes and alert icons come from there.
- [rscview](https://github.com/th-otto/rscview) by Thorsten Otto: source for the RSO format of ORCS.
- Extended objects: documentation of MagiC 3 and the ORCS manual (appendix A), both at
  [tho-otto.m68k.eu](https://tho-otto.m68k.eu/hypview/); the looks follow [cflib](https://github.com/freemint/cflib).

## License

Copyright (C) 2026 Christian Quante

This program is free software; you can redistribute it and/or modify it under the terms of the GNU General Public
License as published by the Free Software Foundation; either version 2 of the License, or (at your option) any
later version. See [LICENSE](LICENSE).

Included work of others:

- System fonts, palettes and alert icons in `src/fonts.py`, `src/palettes.py` and `src/alerticons.py`: from EmuTOS,
  Copyright (C) 2001–2022 The EmuTOS development team, GPL 2 or later. `src/gemsystem.ttf` is generated from the
  8×16 font of EmuTOS and is under the same license. The screenshots show files from EmuTOS.
- `src/icons/`: from KDE Breeze, LGPL 3 or later, see [src/icons/README](src/icons/README).

PyQt6 is not included; it is available under the GPL 3 or a commercial license.
