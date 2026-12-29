# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
Language of the user interface.

The texts are written in German in the code and also serve as keys; for every other
language the English version from lang_en.py applies. The language is chosen by:
  1. set_language(), e.g. from  editor.py --lang en
  2. the environment variable GEM_RSC_LANG (de or en)
  3. the system language (LANGUAGE, LC_ALL, LC_MESSAGES, LANG): German for “de…”

  tr('Baum {n}', n=3)        translate and insert values
  N_('Bäume')                only mark (tables); tr() translates when displaying
  tr('Bilder|Reiter')        a suffix after “|” tells apart equal German words with
                             different translations (“Images” as a tab, “images” when
                             counting); only the part before it is displayed
  plural(3, 'Bild', 'Bilder') „3 Bilder“ or “3 images”
  num(17902)                 “17.902” or “17,902”
"""

from __future__ import annotations

import os

from lang_en import EN

LANGUAGES = ('de', 'en')


def detect() -> str:
    forced = os.environ.get('GEM_RSC_LANG', '').strip().lower()
    if forced in LANGUAGES:
        return forced
    for var in ('LANGUAGE', 'LC_ALL', 'LC_MESSAGES', 'LANG'):
        value = os.environ.get(var, '')
        if value:
            return 'de' if value.split(':')[0].lower().startswith('de') else 'en'
    return 'en'


LANG = detect()


def set_language(code: str):
    global LANG
    if code not in LANGUAGES:
        raise ValueError(f'unknown language {code!r} (de, en)')
    LANG = code


def N_(text: str) -> str:
    return text


def tr(key: str, /, **values) -> str:
    out = key if LANG == 'de' else EN.get(key, key)
    out = out.split('|', 1)[0]
    return out.format(**values) if values else out


def num(n: int) -> str:
    s = f'{n:,}'
    return s.replace(',', '.') if LANG == 'de' else s


def quote(text: str) -> str:
    """Quotation marks of the language: „Text“ or “text”."""
    return f'„{text}“' if LANG == 'de' else f'“{text}”'


def plural(n: int, one: str, many: str) -> str:
    return f'{num(n)} {tr(one) if n == 1 else tr(many)}'
