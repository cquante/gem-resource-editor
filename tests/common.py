# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""Shared by the tests: search path, Qt without windows, separate settings, sample files."""

import atexit
import os
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'tests')]
TMP = Path(tempfile.mkdtemp(prefix='gem-rsc-editor-tests-'))
atexit.register(shutil.rmtree, TMP, True)
os.environ.update(QT_QPA_PLATFORM='offscreen', GEM_RSC_LANG='de', XDG_CONFIG_HOME=str(TMP),
                  QT_LOGGING_RULES='default.warning=false')



def _failed_in_a_slot(*error):
    """Qt calls slots without a test around them; without this, some systems only print the error and the test passes."""
    traceback.print_exception(*error)
    sys.stderr.flush()
    shutil.rmtree(TMP, True)
    os._exit(1)


sys.excepthook = _failed_in_a_slot

import palettes  # noqa: E402
import rscbuild  # noqa: E402
from document import Document  # noqa: E402

PAL = palettes.PALETTES['tt'][1]
FORMATS = ({}, {'little': True}, {'large': True})


def write(data: bytes, name: str = 'test.rsc') -> Path:
    folder = Path(tempfile.mkdtemp(dir=TMP))
    (folder / name).write_bytes(data)
    return folder / name


def sample(**kw) -> Path:
    return write(rscbuild.sample().build(**kw))


def document(**kw) -> Document:
    return Document(sample(**kw))


def content(data: bytes):
    """Everything except the images, independent of the position in the file."""
    import rsc
    r = rsc.parse(data)
    return ([(o.next, o.head, o.tail, o.type, o.ext_type, o.flags, o.state, o.x, o.y, o.w, o.h, o.text, o.error is None,
              (o.ted.text, o.ted.template, o.ted.valid, o.ted.color, o.ted.txtlen) if o.ted else None)
             for o in r.objects],
            [s.raw for s in r.strings], [t.root.index if t.root else None for t in r.trees])


def plain(state):
    """A tree state without the identity of the elements it refers to, comparable between documents."""
    from dataclasses import replace
    return [replace(o, ref=o.ref.state if o.ref is not None else None) for o in state.objects]
