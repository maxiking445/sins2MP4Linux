#!/usr/bin/env python3
"""Collect notices for Python distributions and system libraries in a frozen build."""
from importlib import metadata
from pathlib import Path
import shutil
import subprocess
import sys

bundle = Path(sys.argv[1])
output = bundle / '_internal/licenses'
output.mkdir(parents=True, exist_ok=True)
versions = []
for name in ('PySide6', 'PySide6_Essentials', 'PySide6_Addons', 'shiboken6', 'PyInstaller'):
    try:
        dist = metadata.distribution(name)
    except metadata.PackageNotFoundError:
        continue
    versions.append(f'{name}=={dist.version}')
    for item in dist.files or []:
        if any(part.lower() == 'licenses' for part in item.parts) or item.name.lower().startswith(('license', 'copying', 'copyright', 'notice')):
            source = Path(dist.locate_file(item))
            if source.is_file():
                target = output / name / str(item).replace('../', '')
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
# Preserve CPython's installed LICENSE when present.
import sysconfig
license_file = Path(sysconfig.get_path('stdlib')) / 'LICENSE.txt'
if license_file.is_file():
    shutil.copy2(license_file, output / 'PYTHON-LICENSE.txt')
versions.append('Python ' + sys.version)
if shutil.which('dpkg-query'):
    packages = set()
    for file in bundle.rglob('*.so*'):
        if not file.is_file():
            continue
        result = subprocess.run(['dpkg-query', '-S', '*/' + file.name], capture_output=True, text=True)
        for line in result.stdout.splitlines():
            packages.add(line.split(': ', 1)[0].split(':', 1)[0])
    packages.update(('python3.12', 'libpython3.12-stdlib'))
    for name in sorted(packages):
        source = Path('/usr/share/doc') / name / 'copyright'
        if source.is_file():
            target = output / 'system' / name
            target.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target / 'copyright')
        result = subprocess.run(['dpkg-query', '-W', '-f=${Package} ${Version}\n', name], capture_output=True, text=True)
        if result.returncode == 0:
            versions.append(result.stdout.strip())
    common = Path('/usr/share/common-licenses')
    if common.is_dir():
        shutil.copytree(common, output / 'common-licenses', dirs_exist_ok=True)
else:
    for name in ('qt6-base', 'qt6-wayland', 'pyside6', 'shiboken6'):
        source = Path('/usr/share/licenses') / name
        if source.is_dir():
            shutil.copytree(source, output / name, dirs_exist_ok=True)
(output / 'BUILD-DEPENDENCIES.txt').write_text('\n'.join(versions) + '\n')
