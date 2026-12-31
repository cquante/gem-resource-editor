#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
"""
All tests, each test file in a process of its own and all at the same time.

  python3 tests/run.py                          with generated RSC files
  python3 tests/run.py --corpus ~/Atari:~/src   also with real files (only read, never written)
"""
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if '--corpus' in sys.argv:
    os.environ['RSC_CORPUS'] = sys.argv[sys.argv.index('--corpus') + 1]
runs = [(t.name, subprocess.Popen([sys.executable, str(t)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True))
        for t in sorted(HERE.glob('test_*.py'))]
failed, start = 0, time.time()
for name, p in runs:
    out = p.communicate()[0]
    failed += p.returncode != 0
    print(f'{time.time() - start:5.1f} s {"ok    " if p.returncode == 0 else "FEHLER"} {name}: {out.strip().splitlines()[-1] if out.strip() else ""}')
    if p.returncode or name == 'test_corpus.py' and os.environ.get('RSC_CORPUS'):       # what was skipped, too
        print(out)
sys.exit(bool(failed))
