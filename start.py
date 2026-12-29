#!/usr/bin/env python3
"""Launch the local editor, installing Python packages in .venv on first use."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
ENV = ROOT / '.venv'
PYTHON = ENV / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
DEPS = ROOT / 'requirements.txt'
STAMP = ENV / '.soundstage-requirements'


def setup():
    if sys.version_info < (3, 10):
        raise SystemExit('Soundstage needs Python 3.10 or newer. Try Python 3.12.')
    if ENV.is_symlink():
        raise SystemExit('Use a local .venv directory instead of a linked one.')
    digest = hashlib.sha256(DEPS.read_bytes()).hexdigest()
    if PYTHON.is_file() and STAMP.is_file() and STAMP.read_text().strip() == digest:
        return
    if not PYTHON.is_file():
        if ENV.exists() and any(ENV.iterdir()):
            raise SystemExit('An incomplete .venv exists. Use a fresh checkout or repair the environment.')
        subprocess.run([sys.executable, '-m', 'venv', ENV], check=True)
    if not (ENV / 'pyvenv.cfg').is_file():
        raise SystemExit('Expected a Python virtual environment in .venv.')
    print('Setting up Soundstage in the local .venv directory…', flush=True)
    if shutil.which('uv'):
        command = ['uv', 'pip', 'install', '--python', str(PYTHON)]
    else:
        command = [str(PYTHON), '-m', 'pip', 'install', '--disable-pip-version-check']
    subprocess.run([*command, '--only-binary', ':all:', '-r', str(DEPS)], check=True)
    STAMP.write_text(digest + '\n')


if __name__ == '__main__':
    setup()
    if sys.argv[1:] == ['--setup-only']:
        print('Ready. Run the mixer with', PYTHON, 'mix.py --help')
    else:
        os.execv(str(PYTHON), [str(PYTHON), str(ROOT / 'mix.py'), 'serve', *sys.argv[1:]])
