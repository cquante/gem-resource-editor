# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Editors for free strings, alerts and TEDINFOs as tabs in the main window.

As in the pixel editor, the state belongs to the node: every input goes straight to the element
via Document.edit(), and reload() shows what is stored there (also after undo).
"""

from __future__ import annotations

from dataclasses import replace

from PyQt6.QtCore import QEvent, QRect, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QKeySequence, QPainter
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                             QLineEdit, QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QToolTip, QVBoxLayout,
                             QWidget)

import alerts
import objdraw
import objinfo
import palettes
import rsc
import theme
import trial
from document import Document, TedState, TextElement, TextState
from fonts import FONT_8X16
from i18n import N_, tr
from views import RenderedView, title_label

MAX_TEXT = 1000                        # rsc.Reader.cstr reads at most 1024 bytes
UNDO_KEYS = (QKeySequence.StandardKey.Undo, QKeySequence.StandardKey.Redo)

VALID_CHARS = (                        # EmuTOS aes/gemobed.c, check()
    ('9', N_('Ziffern 0–9')), ('A', N_('Großbuchstaben und Leerzeichen')),
    ('a', N_('Buchstaben und Leerzeichen')), ('N', N_('Ziffern, Großbuchstaben, Leerzeichen')),
    ('n', N_('Ziffern, Buchstaben, Leerzeichen')), ('F', N_('Dateiname mit : ? *')), ('f', N_('Dateiname')),
    ('P', N_('Pfad mit . ? *')), ('p', N_('Pfad')), ('X', N_('alles')), ('x', N_('alles, wird zu Großbuchstaben')),
)
FONTS = ((3, N_('IBM (Systemschrift)')), (5, N_('SMALL (6×6)')), (0, N_('GDOS proportional')),
         (1, N_('GDOS monospaced')), (2, N_('GDOS Bitmap')))
JUSTS = ((0, N_('links')), (1, N_('rechts')), (2, N_('zentriert')))
TEMPLATE_TYPES = (objdraw.G_FTEXT, objdraw.G_FBOXTEXT)


# --------------------------------------------------------------------------- Alert string

def split_alert(raw: bytes) -> tuple[int, list[bytes], list[bytes], bytes] | None:
    """Split [n][lines][buttons]rest without cutting anything off; || and ]] stand for one character."""
    if not alerts.is_alert(raw):
        return None

    def part(p: int) -> tuple[list[bytes], int]:
        out, buf = [], bytearray()
        p += 1                                             # leading [
        while p < len(raw):
            c = raw[p:p + 1]
            if c in (b'|', b']'):
                if raw[p + 1:p + 2] == c:
                    p += 1
                else:
                    out.append(bytes(buf))
                    buf.clear()
                    if c == b']':
                        return out, p + 1
                    p += 1
                    continue
            buf += c
            p += 1
        out.append(bytes(buf))
        return out, p

    lines, p = part(3)
    buttons, p = part(p) if raw[p:p + 1] == b'[' else ([], p)
    return raw[1] - 0x30, lines, buttons, raw[p:]


def join_alert(icon: int, lines: list[bytes], buttons: list[bytes], rest: bytes = b'') -> bytes:
    esc = lambda s: s.replace(b'|', b'||').replace(b']', b']]')
    return b'[%d][%s][%s]' % (icon, b'|'.join(map(esc, lines)), b'|'.join(map(esc, buttons))) + rest


def check_ted(s: TedState, types: set[int]) -> list[str]:
    """Inconsistencies that trip up the AES or that it silently accepts."""
    out = []
    slots = s.template.count(b'_')
    editable = not types or bool(types & set(TEMPLATE_TYPES))
    if editable:
        # A shorter validation is allowed: ob_edit() extends it with its last character
        if slots and not s.valid:
            out.append(tr('Ohne Gültigkeit nimmt das AES keine Eingabe an.'))
        elif len(s.valid) > max(slots, 1):
            out.append(tr('Die Gültigkeit hat {n} Zeichen, die Schablone nur {m} Eingabestellen.', n=len(s.valid), m=slots))
        if slots and len(s.text) > slots and not s.text.startswith(b'@'):
            out.append(tr('Der Text ist länger als die {n} Eingabestellen und wird abgeschnitten.', n=slots))
        known = {c.encode() for c, _ in VALID_CHARS}
        bad = sorted({chr(c) for c in s.valid if bytes([c]) not in known and c >= 0x20})
        if bad and slots:
            out.append(tr('Unbekannte Gültigkeitszeichen: {list}', list=' '.join(bad)))
        if slots and s.txtlen <= slots:
            out.append(tr('te_txtlen ist kleiner als die Zahl der Eingabestellen + 1; Eingaben würden über den '
                          'Puffer hinausschreiben.'))
    if s.txtlen < len(s.text) + 1:
        out.append(tr('te_txtlen ist kürzer als der Text samt Endezeichen.'))
    if s.tmplen < len(s.template) + 1 and s.template:
        out.append(tr('te_tmplen ist kürzer als die Schablone samt Endezeichen.'))
    if s.font not in dict(FONTS):
        out.append(tr('Unbekannte Schriftnummer {n}', n=s.font))
    elif s.font < 3:
        out.append(tr('GDOS-Schriften kennt erst AES 4 (und MagiC); die Vorschau zeigt die Systemschrift.'))
    return out


# --------------------------------------------------------------------------- Input fields

class _GemInput:
    """
    Common to the input fields: undo uses the history of the node, not that of the
    field, and text from the clipboard goes directly into the Atari character set.
    """

    def event(self, e):
        if e.type() == QEvent.Type.ShortcutOverride and any(e.matches(k) for k in UNDO_KEYS):
            e.ignore()
            return False
        return super().event(e)

    def keyPressEvent(self, e):
        if any(e.matches(k) for k in UNDO_KEYS):
            e.ignore()
            return
        super().keyPressEvent(e)


class GemLineEdit(_GemInput, QLineEdit):
    def __init__(self, max_length: int = MAX_TEXT):
        super().__init__()
        self.setFont(theme.gem_font())
        self.setMaxLength(max_length)

    def show_text(self, text: str):
        if self.text() != text:
            at = self.cursorPosition()
            self.setText(text)
            self.setCursorPosition(min(at, len(text)))

    def insert_char(self, ch: str):
        self.insert(ch)
        self.textEdited.emit(self.text())


class GemTextEdit(_GemInput, QPlainTextEdit):
    edited = pyqtSignal(str)

    def __init__(self, newline: str | None = None):
        """newline: what the Enter key inserts; a real line break if omitted."""
        super().__init__()
        self.newline = newline
        self.setFont(theme.gem_font())
        self.setUndoRedoEnabled(False)
        self.setTabChangesFocus(True)
        self._quiet = False
        self.textChanged.connect(lambda: None if self._quiet else self.edited.emit(self.toPlainText()))

    def keyPressEvent(self, e):
        if self.newline is not None and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.insertPlainText(self.newline)
            return
        super().keyPressEvent(e)

    def insertFromMimeData(self, source):
        text = source.text().replace('\r\n', '\n').replace('\r', '\n')
        self.insertPlainText(text if self.newline is None else text.replace('\n', self.newline))

    def show_text(self, text: str):
        if self.toPlainText() == text:
            return
        at = self.textCursor().position()
        self._quiet = True
        self.setPlainText(text)
        self._quiet = False
        c = self.textCursor()
        c.setPosition(min(at, len(text)))
        self.setTextCursor(c)

    def insert_char(self, ch: str):
        self.insertPlainText(ch)
        self.ensureCursorVisible()


class CharMap(QWidget):
    """All 255 characters of the Atari character set; a click inserts the character."""

    chosen = pyqtSignal(str)
    CELL_W, CELL_H = 18, 24

    def __init__(self):
        super().__init__()
        self.setFixedSize(16 * self.CELL_W + 1, 16 * self.CELL_H + 1)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hover = -1

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), self.palette().base())
        p.setFont(theme.gem_font())
        for c in range(1, 256):
            r = QRect(c % 16 * self.CELL_W, c // 16 * self.CELL_H, self.CELL_W, self.CELL_H)
            if c == self.hover:
                p.fillRect(r, self.palette().highlight())
            p.setPen(self.palette().color(self.palette().ColorRole.HighlightedText if c == self.hover
                                          else self.palette().ColorRole.Text))
            p.drawText(r.x() + 5, r.y() + 4 + FONT_8X16.top, rsc.to_edit(bytes([c])))
        p.setPen(self.palette().color(self.palette().ColorRole.Mid))
        p.drawLine(0, 2 * self.CELL_H, self.width(), 2 * self.CELL_H)
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))

    def _at(self, e) -> int:
        x, y = int(e.position().x()) // self.CELL_W, int(e.position().y()) // self.CELL_H
        return y * 16 + x if 0 <= x < 16 and 0 <= y < 16 else -1

    def mouseMoveEvent(self, e):
        c = self._at(e)
        if c != self.hover:
            self.hover = c
            self.update()
            if c > 0:
                QToolTip.showText(e.globalPosition().toPoint(), f'{c} · 0x{c:02X}', self)

    def leaveEvent(self, e):
        self.hover = -1
        self.update()

    def mousePressEvent(self, e):
        if self._at(e) > 0:
            self.chosen.emit(rsc.to_edit(bytes([self._at(e)])))


# --------------------------------------------------------------------------- Editors

class TextEditor(QWidget):
    """Framework: input with preview on the left, character table on the right."""

    pinned = pyqtSignal()
    status = pyqtSignal(str)

    def __init__(self, doc: Document, element: TextElement, screen):
        """screen: function returning (screen mode, palette, 3D objects)."""
        super().__init__()
        self.doc, self.element, self.screen = doc, element, screen
        self._loading = False
        self.inputs: list[GemLineEdit | GemTextEdit] = []
        self.target: GemLineEdit | GemTextEdit | None = None

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(20, 16, 20, 12)
        self.body.setSpacing(10)
        area.setWidget(body)
        outer.addWidget(area, 1)
        side = QVBoxLayout()
        side.setContentsMargins(0, 16, 16, 12)
        side.addWidget(QLabel(tr('Zeichen einfügen')))
        self.chars = CharMap()
        self.chars.chosen.connect(self._insert)
        side.addWidget(self.chars)
        side.addStretch(1)
        outer.addLayout(side)

        self.title = title_label('')
        self.body.addWidget(self.title)
        self.build()
        self.notes = QLabel()
        self.notes.setWordWrap(True)
        self.body.addWidget(self.notes)
        self.body.addStretch(1)
        self.reload()

    @property
    def state(self):
        return self.element.state

    def build(self):
        raise NotImplementedError

    def show_state(self):
        raise NotImplementedError

    def reload(self):
        self._loading = True
        self.title.setText(self.element.title)
        self.show_state()
        self._loading = False

    def showEvent(self, event):
        super().showEvent(event)
        if self.inputs:
            QTimer.singleShot(0, self._focus_first)

    def _focus_first(self):
        if self.isVisible() and self.focusWidget() is None and self.window().focusWidget() is None:
            self.inputs[0].setFocus()

    def add_input(self, w):
        """Remember the field: the character table writes into the one used last."""
        self.inputs.append(w)
        self.target = self.target or w
        w.installEventFilter(self)
        return w

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.FocusIn and obj in self.inputs:
            self.target = obj
        return super().eventFilter(obj, event)

    def _insert(self, ch: str):
        self.target.insert_char(ch)
        self.target.setFocus()

    def encode(self, text: str) -> bytes | None:
        """To the Atari character set; if that fails, show a message and return to the last state."""
        try:
            raw = rsc.from_edit(text)
            if len(raw) > MAX_TEXT:
                raise OverflowError
            return raw
        except ValueError as e:
            self.status.emit(tr('Das Zeichen „{c}“ gibt es im Atari-Zeichensatz nicht', c=e))
        except OverflowError:
            self.status.emit(tr('Höchstens {n} Zeichen', n=MAX_TEXT))
        self.reload()
        return None

    def edit(self, state, merge=None):
        if not self._loading and state != self.state:
            self.pinned.emit()
            self.doc.edit(self.element, state, merge)

    def show_notes(self, notes: list[str]):
        self.notes.setText('\n'.join('⚠ ' + n for n in notes))
        self.notes.setVisible(bool(notes))


class StringEditor(TextEditor):
    def build(self):
        hint = QLabel(tr('Die Eingabetaste fügt Wagenrücklauf und Zeilenvorschub (0x0D 0x0A) als Zeichen ein.'))
        hint.setWordWrap(True)
        self.body.addWidget(hint)
        self.field = self.add_input(GemTextEdit(newline=rsc.to_edit(b'\r\n')))
        self.field.setMinimumHeight(140)
        self.field.edited.connect(self._edited)
        self.body.addWidget(self.field)
        self.length = QLabel()
        self.body.addWidget(self.length)

    def _edited(self, text: str):
        raw = self.encode(text)
        if raw is not None:
            self.edit(TextState(raw), 'text')

    def show_state(self):
        raw = self.state.text
        self.field.show_text(rsc.to_edit(raw))
        self.length.setText(tr('{n} Zeichen', n=len(raw)))
        self.show_notes([tr('Der String ist wie ein Alert aufgebaut und erscheint nach dem nächsten Öffnen dort.')]
                        if alerts.is_alert(raw) else [])


class AlertEditor(TextEditor):
    ICONS = ((0, N_('kein Symbol')), (1, N_('1 · Hinweis (Ausrufezeichen)')), (2, N_('2 · Frage (Fragezeichen)')),
             (3, N_('3 · Stopp')))

    def build(self):
        self.view = RenderedView()
        self.view.status.connect(self.status)
        self.view.clicked.connect(lambda _: None)
        self.body.addWidget(self.view)
        self.test_view = trial.TrialView()
        self.test_view.happened.connect(self._happened)
        self.test_view.hide()
        self.body.addWidget(self.test_view)
        row = QHBoxLayout()
        self.test_button = trial.test_button(self)
        self.test_button.toggled.connect(self._test)
        row.addWidget(self.test_button)
        self.default = QComboBox()
        self.default.setToolTip(tr('Erster Parameter von form_alert(): welcher Knopf auf die Eingabetaste hört'))
        for n in range(alerts.MAX_BUTNUM + 1):
            self.default.addItem(tr('Eingabetaste: Knopf {n}', n=n) if n else tr('Eingabetaste: keiner'), n)
        self.default.setCurrentIndex(1)
        self.default.currentIndexChanged.connect(lambda _: self._test(True))
        self.default.hide()
        row.addWidget(self.default)
        self.test_result = QLabel()
        row.addWidget(self.test_result, 1)
        self.body.addLayout(row)
        self.form = QWidget()
        form = QFormLayout(self.form)
        form.setContentsMargins(0, 0, 0, 0)
        self.icon = QComboBox()
        for n, text in self.ICONS:
            self.icon.addItem(tr(text), n)
        self.icon.currentIndexChanged.connect(self._structure)
        form.addRow(tr('Symbol'), self.icon)
        self.lines = self.add_input(GemTextEdit())
        self.lines.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.lines.setFixedHeight(self.lines.fontMetrics().lineSpacing() * 6 + 16)
        self.lines.edited.connect(self._structure)
        form.addRow(tr('Text'), self.lines)
        self.line_info = QLabel()
        form.addRow('', self.line_info)
        row = QHBoxLayout()
        self.buttons = []
        for i in range(alerts.MAX_BUTNUM):
            b = self.add_input(GemLineEdit(80))
            b.setToolTip(tr('Knopf {n}', n=i + 1))
            b.textEdited.connect(self._structure)
            self.buttons.append(b)
            row.addWidget(b)
        form.addRow(tr('Knöpfe|Feld'), row)
        self.body.addWidget(self.form)
        raw_form = QFormLayout()
        self.raw = self.add_input(GemLineEdit())
        self.raw.textEdited.connect(self._raw)
        raw_form.addRow(tr('Alert-String'), self.raw)
        self.body.addLayout(raw_form)

    def _test(self, on: bool):
        """Operate the alert in place of the preview."""
        parts = split_alert(self.state.text)
        on = on and parts is not None
        for w, shown in ((self.view, parts is not None and not on), (self.test_view, on), (self.default, on)):
            w.setVisible(shown)
        self.test_result.setText('')
        if on:
            mode, pal, threed = self.screen()
            self.test_view.start(trial.alert(self.state.text, mode, threed, self.default.currentData()), pal, help=self._bubble)
            if self.test_button.hasFocus() or self.default.hasFocus() or self.focusWidget() is None:
                self.test_view.setFocus()
        else:
            self.test_view.start(None)

    def _button(self, obj: int) -> int:
        """Number of a button from 0; below that: another object. They are the last ones."""
        return obj - len(self.test_view.trial.objs) + len(alerts.parse(self.state.text).buttons)

    def _bubble(self, obj: int) -> str:
        n, texts = self._button(obj) + 1, self.element.help
        return self.doc.help_text(texts[n] if 0 < n < len(texts) else '') or self.doc.help_text(texts[0])

    def _happened(self, r: trial.Result):
        buttons, n = alerts.parse(self.state.text).buttons, self._button(r.obj)
        self.test_result.setText(tr('Neben den Alert geklickt: Das AES gibt nur einen Ton aus.') if r.kind == 'beep' else
                                 tr('form_alert() liefert {n}: „{text}“', n=n + 1, text=rsc.to_edit(buttons[n])))

    def _structure(self, *_):
        parts = split_alert(self.state.text)
        if self._loading or parts is None:
            return
        texts = [self.encode(t) for t in [*self.lines.toPlainText().split('\n')]]
        if None in texts:
            return
        buttons = [self.encode(b.text()) for b in self.buttons]
        if None in buttons:
            return
        while buttons and not buttons[-1]:
            buttons.pop()
        buttons += parts[2][alerts.MAX_BUTNUM:]            # do not silently delete surplus buttons
        icon = self.icon.currentData()
        self._commit(join_alert(parts[0] if icon is None else icon, texts, buttons, parts[3]))

    def _raw(self, text: str):
        raw = self.encode(text)
        if raw is not None:
            self._commit(raw)

    def _commit(self, raw: bytes):
        if len(raw) > MAX_TEXT:
            self.status.emit(tr('Höchstens {n} Zeichen', n=MAX_TEXT))
            self.reload()
            return
        self.edit(TextState(raw), 'text')

    def show_state(self):
        raw = self.state.text
        self.raw.show_text(rsc.to_edit(raw))
        parts = split_alert(raw)
        self.form.setEnabled(parts is not None)
        self.test_button.setEnabled(parts is not None)
        self._test(self.test_button.isChecked())
        if parts is None:
            self.show_notes([tr('Der String hat nicht mehr den Aufbau [Symbol][Zeilen][Knöpfe].')])
            return
        icon, lines, buttons, rest = parts
        self.icon.setCurrentIndex(self.icon.findData(icon))
        # Empty button fields at the end belong to the input, not to the string
        self.lines.show_text('\n'.join(map(rsc.to_edit, lines)))
        for i, b in enumerate(self.buttons):
            b.show_text(rsc.to_edit(buttons[i]) if i < len(buttons) else '')
        mode, pal, threed = self.screen()
        alert, r = alerts.render(raw, mode, pal, threed)
        self.view.set(r, 1, mode.aspect)
        self.line_info.setText(tr('{n} von {max} Zeilen, längste {len} Zeichen', n=len(lines), max=alerts.MAX_LINENUM,
                                  len=max(map(len, lines))))
        notes = list(alert.warnings)
        if not any(buttons):
            notes.append(tr('Ohne Knopf lässt sich der Alert nicht schließen.'))
        if icon > 3:
            notes.append(tr('Symbol {n} kennen nur neuere Systeme wie MagiC; andere zeigen das Stopp-Symbol.', n=icon))
        if rest:
            notes.append(tr('Hinter dem Alert steht noch „{text}“; das AES beachtet es nicht.', text=rsc.to_edit(rest)))
        self.show_notes(notes)


class TedEditor(TextEditor):
    def build(self):
        uses = QLabel(tr('Verwendet von') + ': ' + (self.element.uses() or tr('keinem Objekt')))
        uses.setWordWrap(True)
        self.body.addWidget(uses)
        self.view = RenderedView()
        self.view.status.connect(self.status)
        self.body.addWidget(self.view)

        box = QGroupBox(tr('Text'))
        grid = QGridLayout(box)
        self.fields: dict[str, GemLineEdit] = {}
        for row, (key, text, tip) in enumerate((
                ('text', N_('Text'), N_('te_ptext; ein @ am Anfang bedeutet: leer')),
                ('template', N_('Schablone'), N_('te_ptmplt; jedes _ ist eine Eingabestelle')),
                ('valid', N_('Gültigkeit'), N_('te_pvalid; je Eingabestelle ein Zeichen, das letzte gilt für alle weiteren')))):
            f = self.add_input(GemLineEdit())
            f.setToolTip(tr(tip))
            f.textEdited.connect(lambda t, k=key: self._text(k, t))
            self.fields[key] = f
            grid.addWidget(QLabel(tr(text)), row, 0)
            grid.addWidget(f, row, 1)
        self.fill_box = QComboBox()
        self.fill_box.addItem(tr('Gültigkeit füllen mit …'), None)
        for c, text in VALID_CHARS:
            self.fill_box.addItem(f'{c} · {tr(text)}', c)
        self.fill_box.setToolTip(tr('Setzt für jede Eingabestelle der Schablone dieses Zeichen'))
        self.fill_box.activated.connect(self._fill)
        grid.addWidget(self.fill_box, 3, 1, Qt.AlignmentFlag.AlignLeft)
        self.body.addWidget(box)

        row = QHBoxLayout()
        look = QGroupBox(tr('Schrift und Rahmen'))
        form = QFormLayout(look)
        self.font_box = self._combo(FONTS, 'font')
        self.font_id = self._spin('fontid', 0, 0xFFFF)
        self.font_size = self._spin('fontsize', 0, 0xFFFF)
        form.addRow(tr('Schrift'), self.font_box)
        form.addRow(tr('GDOS-Nummer'), self.font_id)
        form.addRow(tr('GDOS-Größe'), self.font_size)
        form.addRow(tr('Ausrichtung'), self._combo(JUSTS, 'just'))
        thick = self._spin('thickness', -127, 128)
        thick.setToolTip(tr('Positiv: nach innen, negativ: nach außen, 0: kein Rahmen'))
        form.addRow(tr('Rahmendicke'), thick)
        row.addWidget(look)

        colors = QGroupBox(tr('Farben'))
        form = QFormLayout(colors)
        self.color_boxes = {}
        for key, text, shift in (('border', N_('Rahmen'), 12), ('text', N_('Text'), 8), ('fill', N_('Füllung'), 0)):
            c = QComboBox()
            for i in range(16):
                c.addItem('', i)
            c.activated.connect(lambda i, s=shift: self._color(~(15 << s), i << s))
            self.color_boxes[shift] = c
            form.addRow(tr(text), c)
        self.pattern = QComboBox()
        for i in range(8):
            self.pattern.addItem(tr('0 · leer') if i == 0 else tr('7 · voll') if i == 7 else str(i), i)
        self.pattern.activated.connect(lambda i: self._color(~0x70, i << 4))
        form.addRow(tr('Muster'), self.pattern)
        self.opaque = QCheckBox(tr('Text deckend'))
        self.opaque.toggled.connect(lambda on: self._color(~0x80, 0x80 if on else 0))
        form.addRow('', self.opaque)
        row.addWidget(colors)

        sizes = QGroupBox(tr('Puffer'))
        form = QFormLayout(sizes)
        self._spin('txtlen', 0, 1024).setToolTip(tr('Platz für den Text samt Endezeichen; folgt den Texten von selbst'))
        self._spin('tmplen', 0, 1024)
        form.addRow('te_txtlen', self.spins['txtlen'])
        form.addRow('te_tmplen', self.spins['tmplen'])
        fit = QPushButton(tr('Anpassen'))
        fit.setToolTip(tr('Auf die kleinste passende Länge setzen'))
        fit.clicked.connect(self._fit)
        form.addRow('', fit)
        row.addWidget(sizes)
        row.addStretch(1)
        self.body.addLayout(row)

    def _spin(self, key: str, lo: int, hi: int) -> QSpinBox:
        if not hasattr(self, 'spins'):
            self.spins: dict[str, QSpinBox] = {}
        s = QSpinBox()
        s.setRange(lo, hi)
        s.valueChanged.connect(lambda v: self.edit(replace(self.state, **{key: v}), key) if not self._loading else None)
        self.spins[key] = s
        return s

    def _combo(self, items, key: str) -> QComboBox:
        if not hasattr(self, 'combos'):
            self.combos: dict[str, QComboBox] = {}
        c = QComboBox()
        for value, text in items:
            c.addItem(tr(text), value)
        c.activated.connect(lambda _: self.edit(replace(self.state, **{key: c.currentData()})))
        self.combos[key] = c
        return c

    def _text(self, key: str, text: str):
        raw = self.encode(text)
        if raw is not None:
            self.edit(self.state.with_text(**{key: raw}), key)

    def _fill(self, _):
        c = self.fill_box.currentData()
        self.fill_box.setCurrentIndex(0)
        if c is not None:
            self.edit(self.state.with_text(valid=c.encode() * self.state.template.count(b'_')))

    def _color(self, keep: int, bits: int):
        if not self._loading:
            self.edit(replace(self.state, color=self.state.color & keep & 0xFFFF | bits))

    def _fit(self):
        s = self.state
        self.edit(replace(s, txtlen=max(len(s.text), s.template.count(b'_')) + 1, tmplen=len(s.template) + 1))

    def types(self) -> set[int]:
        return {o.type for o in self.element.objects}

    def show_state(self):
        s = self.state
        for key, f in self.fields.items():
            f.show_text(rsc.to_edit(getattr(s, key)))
        for key, w in self.spins.items():
            w.setValue(getattr(s, key))
        for key, c in self.combos.items():
            c.setCurrentIndex(c.findData(getattr(s, key)))
        for w in (self.font_id, self.font_size):
            w.setEnabled(s.font in (0, 1, 2))
        mode, pal, threed = self.screen()
        for shift, c in self.color_boxes.items():
            for i in range(16):
                c.setItemText(i, f'{i} · {palettes.VDI_NAMES[i]}')
                c.setItemIcon(i, theme.color_icon(theme.vdi_rgb(pal, i)))
            c.setCurrentIndex(s.color >> shift & 15)
        self.pattern.setCurrentIndex(s.color >> 4 & 7)
        self.opaque.setChecked(bool(s.color & 0x80))
        self.fill_box.setEnabled(b'_' in s.template)
        self.view.set(self.draw(mode, threed).rendered(pal), 2 if mode.height <= 200 and mode.width == 320 else 1, mode.aspect)
        self.show_notes(check_ted(s, self.types()))

    def draw(self, mode, threed) -> objdraw.Screen:
        """The first object with this TEDINFO; without an object, a G_FBOXTEXT of suitable width."""
        s = self.state
        ted = rsc.Tedinfo(0, **{k: getattr(s, k) for k in TedState.__dataclass_fields__})
        if self.element.objects:
            o = self.element.objects[0]
            _, _, w, h = objinfo.pixels(o, mode.font.width, mode.font.height, mode.width)
            kind, flags, state = o.type, o.flags, o.state
        else:
            kind, flags, state = objdraw.G_FBOXTEXT, 0, 0
            w, h = max(len(s.template), len(s.text), 1) * mode.font.width, mode.font.height
        w, h = max(1, min(w, 1024)), max(1, min(h, 512))
        margin = 12 + abs(s.thickness) % 64
        ob = objdraw.Obj(kind, margin, margin, w, h, flags=flags & ~objdraw.HIDETREE, state=state, ted=ted,
                         label=objinfo.visible(s.text))
        root = objdraw.Obj(objdraw.G_BOX, 0, 0, w + 2 * margin, h + 2 * margin, spec=0x00001170 if not threed else 0x00001100,
                           flags=objdraw.FL3DBAK, children=[ob])
        scr = objdraw.Screen(root.w, root.h, mode)
        objdraw.Drawer(mode, threed).draw(scr, root, 0, 0)
        return scr


EDITORS = {'string': StringEditor, 'alert': AlertEditor, 'ted': TedEditor}
