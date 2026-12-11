#!/usr/bin/env python3
"""Update the one version shared by the GUI, CLI and packaging scripts."""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    if len(sys.argv) != 2 or not re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', sys.argv[1]):
        raise SystemExit('Usage: set-version.py MAJOR.MINOR.PATCH')
    path = ROOT / 'app_version.py'
    text, count = re.subn(r'(?m)^__version__ = "[^"]+"$', f'__version__ = "{sys.argv[1]}"', path.read_text())
    if count != 1:
        raise SystemExit('Expected exactly one application version.')
    path.write_text(text)


if __name__ == '__main__':
    main()
