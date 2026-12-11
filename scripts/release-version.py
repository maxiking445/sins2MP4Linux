#!/usr/bin/env python3
"""Choose a monotonically increasing stable version, with input passed via env."""
import os
import re
import subprocess
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app_version import __version__
PATTERN = re.compile(r'v?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$')


def choose(request, tags, current=__version__):
    versions = [tuple(map(int, m.groups())) for t in tags if (m := PATTERN.fullmatch(t))]
    latest = max(versions) if versions else None
    if request.strip().lower() == 'auto':
        base = tuple(map(int, current.split('.')))
        result = max(base, (latest[0], latest[1], latest[2] + 1)) if latest else base
    else:
        match = PATTERN.fullmatch(request.strip())
        if not match:
            raise ValueError("Enter MAJOR.MINOR.PATCH or 'auto'.")
        result = tuple(map(int, match.groups()))
        if latest and result <= latest:
            raise ValueError('The version must be higher than the latest release tag.')
    return '.'.join(map(str, result))


if __name__ == '__main__':
    tags = subprocess.check_output(['git', 'tag', '--list', 'v[0-9]*'], cwd=ROOT, text=True).splitlines()
    version = choose(os.environ.get('REQUESTED_VERSION', 'auto'), tags)
    print(f'version={version}')
    print(f'tag=v{version}')
