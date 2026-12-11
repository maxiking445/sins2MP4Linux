#!/usr/bin/env python3
"""Reversible, prefix-local Sins II Steam/Proton multiplayer workaround."""
import argparse
import ctypes as C
import ctypes.util
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request

APP = '1575940'
KEY = 'game_client.debug.override_processor_architecture'
DLLS = ('ucrtbase', 'concrt140', 'msvcp140', 'vcamp140', 'vccorlib140', 'vcomp140', 'vcruntime140')
SECTION = r'Software\\Wine\\DllOverrides'
URL = 'https://download.microsoft.com/download/9/3/F/93FCF1E7-E6A4-478B-96E7-D4B285925B00/vc_redist.{}.exe'
# Exact Steam-distributed VC++ 2015 packages; reject changed downloads, never execute them.
HASHES = {'x64': 'da66717784c192f1004e856bbcf7b3e13b7bf3ea45932c48e4c9b9a50ca80965',
          'x86': '12a69af8623d70026690ba14139bf3793cc76c865759cad301b207c1793063ed'}
BACKUP = '.sins2-mp-fix'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def libraries(home=None):
    home = Path(home or Path.home())
    roots = [home / '.steam/steam', home / '.steam/root', home / '.local/share/Steam',
             home / '.var/app/com.valvesoftware.Steam/data/Steam',
             home / 'snap/steam/common/.local/share/Steam']
    if os.environ.get('STEAM_DIR'):
        roots.insert(0, Path(os.environ['STEAM_DIR']).expanduser())
    if os.environ.get('XDG_DATA_HOME'):
        roots.append(Path(os.environ['XDG_DATA_HOME']) / 'Steam')
    result = set()
    for root in roots:
        if not root.is_dir():
            continue
        result.add(root.resolve())
        for vdf in [root / 'steamapps/libraryfolders.vdf', root / 'config/libraryfolders.vdf']:
            if vdf.is_file():
                for path in re.findall(r'"path"\s*"((?:\\.|[^"\\])*)"', vdf.read_text()):
                    result.add(Path(path.replace('\\\\', '\\').replace('\\"', '"')).resolve())
    return sorted(result)


def discover(libs):
    return sorted({(lib / 'steamapps/compatdata' / APP / 'pfx').resolve()
                   for lib in libs if (lib / 'steamapps/compatdata' / APP / 'pfx/user.reg').is_file()})


def settings_path(prefix):
    users = prefix / 'drive_c/users'
    current = list(users.glob('*/AppData/Local/sins2/settings/settings.json'))
    paths = current or list(users.glob('*/AppData/Local/sins2/settings.json'))
    paths = sorted({p.resolve() for p in paths})
    if len(paths) != 1:
        raise RuntimeError('Keine eindeutige Sins-II-settings.json gefunden. Spiel einmal starten und beenden. '
                           'Bei mehreren Windows-Profilen bitte --settings DATEI verwenden.')
    return paths[0]


def validate_prefix(prefix):
    if not (prefix / 'user.reg').is_file() or not (prefix / 'drive_c/windows/system32').is_dir():
        raise RuntimeError(f'Kein initialisierter Proton-Prefix: {prefix}')


def idle(prefix):
    """Refuse active game/Steam and prefix users. Never kill user processes."""
    busy = []
    for proc in Path('/proc').glob('[0-9]*'):
        if proc.name == str(os.getpid()):
            continue
        try:
            comm = (proc / 'comm').read_text().strip().lower()
            cmd = (proc / 'cmdline').read_bytes().lower()
            if comm in ('steam', 'steam.exe') or b'sins2.exe' in cmd or b'sins2_dx11.exe' in cmd:
                busy.append(comm)
            env = (proc / 'environ').read_bytes().split(b'\0')
            for entry in env:
                if entry.startswith((b'WINEPREFIX=', b'STEAM_COMPAT_DATA_PATH=')):
                    p = Path(os.fsdecode(entry.split(b'=', 1)[1])).resolve()
                    if p in (prefix, prefix.parent):
                        busy.append(comm)
        except (OSError, ValueError):
            continue
    if busy:
        raise RuntimeError('Bitte Sins II und Steam vollständig beenden (Steam → Beenden), dann erneut starten. '
                           'Noch aktiv: ' + ', '.join(sorted(set(busy))))


def pe_check(data, arch):
    if len(data) < 128 or data[:2] != b'MZ':
        raise RuntimeError('Ungültige DLL (kein PE).')
    offset = struct.unpack_from('<I', data, 60)[0]
    if offset + 24 > len(data) or data[offset:offset+4] != b'PE\0\0':
        raise RuntimeError('Ungültiger PE-Header.')
    if struct.unpack_from('<H', data, offset+4)[0] != {'x64': 0x8664, 'x86': 0x14c}[arch]:
        raise RuntimeError('DLL mit falscher Prozessorarchitektur.')
    return b'Wine builtin DLL' in data[:128] or b'Wine placeholder DLL' in data[:128]


def cabinet(data):
    """Read CAB members in memory; no archive path can write to the filesystem."""
    name = ctypes.util.find_library('archive')
    if not name:
        raise RuntimeError('libarchive fehlt. Bitte über die Softwareverwaltung libarchive installieren '
                           '(Ubuntu/Debian: libarchive13 bzw. libarchive13t64), dann erneut starten.')
    lib = C.CDLL(name)
    signatures = {
        'archive_read_new': (C.c_void_p, []),
        'archive_read_support_format_cab': (C.c_int, [C.c_void_p]),
        'archive_read_open_memory': (C.c_int, [C.c_void_p, C.c_void_p, C.c_size_t]),
        'archive_read_next_header': (C.c_int, [C.c_void_p, C.POINTER(C.c_void_p)]),
        'archive_entry_pathname': (C.c_char_p, [C.c_void_p]),
        'archive_read_data': (C.c_ssize_t, [C.c_void_p, C.c_void_p, C.c_size_t]),
        'archive_error_string': (C.c_char_p, [C.c_void_p]),
        'archive_read_free': (C.c_int, [C.c_void_p]),
    }
    for fn, (restype, argtypes) in signatures.items():
        getattr(lib, fn).restype = restype
        getattr(lib, fn).argtypes = argtypes
    ar = lib.archive_read_new()
    source = C.create_string_buffer(data)
    result = {}
    total = 0
    def check(code):
        if code < 0:
            raise RuntimeError('CAB-Fehler: ' + (lib.archive_error_string(ar) or b'?').decode(errors='replace'))
    try:
        check(lib.archive_read_support_format_cab(ar))
        check(lib.archive_read_open_memory(ar, source, len(data)))
        entry = C.c_void_p()
        buf = C.create_string_buffer(65536)
        while True:
            code = lib.archive_read_next_header(ar, C.byref(entry))
            if code == 1:
                break
            check(code)
            member = lib.archive_entry_pathname(entry).decode('utf-8')
            if '/' in member or '\\' in member or member in ('.', '..') or member in result:
                raise RuntimeError('Unerwarteter CAB-Dateiname.')
            chunks = []
            while True:
                count = lib.archive_read_data(ar, buf, len(buf))
                check(count)
                if not count:
                    break
                total += count
                if total > 128 * 1024 * 1024:
                    raise RuntimeError('CAB ist unerwartet groß.')
                chunks.append(buf.raw[:count])
            result[member] = b''.join(chunks)
        return result
    finally:
        lib.archive_read_free(ar)


def extract(data, arch):
    if digest(data) != HASHES[arch]:
        raise RuntimeError(f'SHA-256 stimmt für {arch} nicht. Paket wird nicht verwendet.')
    start = 0
    while True:
        offset = data.find(b'MSCF\0\0\0\0', start)
        if offset < 0:
            break
        start = offset + 8
        if offset + 36 > len(data):
            continue
        size = struct.unpack_from('<I', data, offset + 8)[0]
        if size < 36 or offset + size > len(data):
            continue
        members = cabinet(data[offset:offset+size])
        if 'a10' in members:
            payload = cabinet(members['a10'])
            result = {}
            for dll in DLLS:
                value = payload[dll + '.dll']
                if pe_check(value, arch):
                    raise RuntimeError('Microsoft-Paket enthält eine Wine-DLL.')
                result[dll] = value
            return result
    raise RuntimeError('Erwartete Laufzeitbibliotheken fehlen im Microsoft-Paket.')


def payload(arch, libs, offline=None):
    candidates = []
    if offline:
        candidates.append(Path(offline) / f'vc_redist.{arch}.exe')
    for lib in libs:
        candidates.extend((lib / 'steamapps/common/Steamworks Shared/_CommonRedist/vcredist/2015').glob(f'*redist.{arch}.exe'))
    for candidate in candidates:
        if candidate.is_file():
            data = candidate.read_bytes()
            if digest(data) == HASHES[arch]:
                print(f'Microsoft-Paket lokal: {candidate}', flush=True)
                return extract(data, arch)
    if offline:
        raise RuntimeError(f'Kein passendes geprüftes {arch}-Paket in {offline}.')
    print(f'Lade Microsoft-Laufzeitpaket ({arch}) …', flush=True)
    request = urllib.request.Request(URL.format(arch), headers={'User-Agent': 'Sins2-Linux-MP-Fix/1.0'})
    with urllib.request.urlopen(request, timeout=60) as response:
        if not response.url.startswith('https://'):
            raise RuntimeError('Unsichere Download-Weiterleitung.')
        data = response.read(32 * 1024 * 1024 + 1)
    return extract(data, arch)


def reg_values(text):
    match = re.search(r'^\[' + re.escape(SECTION) + r'\][^\n]*\n(.*?)(?=^\[|\Z)', text, re.M | re.S)
    return dict(re.findall(r'^"([^"\n]+)"=(.*)$', match.group(1), re.M)) if match else {}


def reg_edit(text, values):
    pattern = r'^\[' + re.escape(SECTION) + r'\][^\n]*\n(.*?)(?=^\[|\Z)'
    match = re.search(pattern, text, re.M | re.S)
    block = match.group(0) if match else '[' + SECTION + ']\n'
    block = re.sub(r'^#time=.*\n', '', block, flags=re.M)
    for key, value in values.items():
        block = re.sub(r'^"' + re.escape(key) + r'"=.*\n?', '', block, flags=re.M)
        if value is not None:
            block = block.rstrip('\n') + f'\n"{key}"={value}\n\n'
    if match:
        return text[:match.start()] + block + text[match.end():]
    return text.rstrip('\n') + '\n\n' + block


def atomic(path, data, mode=None):
    """Replace directory entry, never write through a Wine/Proton DLL symlink."""
    path = Path(path)
    fd, temp = tempfile.mkstemp(prefix='.sins2-fix-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(temp, mode if mode is not None else (path.stat().st_mode & 0o777 if path.exists() else 0o644))
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def snapshot(path, folder, index):
    if path.is_symlink():
        return {'type': 'link', 'target': os.readlink(path)}
    if path.exists():
        name = f'{index}.bin'
        shutil.copy2(path, folder / name)
        return {'type': 'file', 'file': name, 'sha256': digest(path.read_bytes()), 'mode': path.stat().st_mode & 0o777}
    return {'type': 'absent'}


def put_back(path, item, folder):
    if item['type'] == 'file':
        value = (folder / item['file']).read_bytes()
        if digest(value) != item['sha256']:
            raise RuntimeError('Sicherungsdatei beschädigt: ' + str(folder))
        atomic(path, value, item['mode'])
    elif item['type'] == 'link':
        temp = path.with_name('.sins2-link-' + str(os.getpid()))
        try:
            temp.symlink_to(item['target'])
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
    else:
        path.unlink(missing_ok=True)


def status(prefix, settings):
    data = json.loads(settings.read_text(encoding='utf-8-sig'))
    lines = [f'Proton-Prefix: {prefix}', f'Einstellungen: {settings}',
             f'Architektur-Override: {data.get(KEY, "nicht gesetzt")}', '']
    values = reg_values((prefix / 'user.reg').read_text())
    good = data.get(KEY) == 'AMD64'
    for sub, arch in [('system32', 'x64'), ('syswow64', 'x86')]:
        for dll in DLLS:
            path = prefix / 'drive_c/windows' / sub / (dll + '.dll')
            native = path.exists() and not pe_check(path.read_bytes(), arch)
            override = values.get(dll, 'Standard')
            good &= native and override in ('"native"', '"native,builtin"')
            lines.append(f'{arch} {dll}: {"native PE" if native else "Wine/fehlt"}; Override: {override}')
    lines += ['', 'Dateiprüfung: ' + ('OK' if good else 'Fix fehlt oder ist unvollständig'),
              'Diese Prüfung bestätigt keine laufende Multiplayer-Partie.']
    return '\n'.join(lines)


def install(prefix, settings, libs, offline=None):
    state = prefix / BACKUP
    manifest_path = state / 'manifest.json'
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text())
        if manifest['status'] != 'installed':
            raise RuntimeError('Unterbrochene Installation vorhanden. Zuerst „Rückgängig“ ausführen.')
        # Do not silently overwrite a new Proton version with an obsolete backup.
        for record in manifest['files']:
            path = prefix / record['path']
            if not path.is_file() or digest(path.read_bytes()) != record['installed']:
                raise RuntimeError('Dateien seit Installation verändert (z. B. Proton-Update). '
                                   'Zuerst „Rückgängig“ ausführen, anschließend erneut installieren.')
        print('Fix bereits installiert.\n' + status(prefix, settings))
        return 'Fix ist bereits installiert. Über „Prüfen“ lässt sich der Zustand anzeigen.'
    if state.exists():
        raise RuntimeError(f'Unvollständige Sicherung ohne Manifest: {state}. Bitte zur Diagnose aufbewahren.')
    original_settings = settings.read_bytes()
    conf = json.loads(original_settings.decode('utf-8-sig'))
    if not isinstance(conf, dict):
        raise RuntimeError('settings.json ist kein JSON-Objekt.')
    reg = prefix / 'user.reg'
    original_reg = reg.read_bytes()
    if not original_reg.startswith(b'WINE REGISTRY Version 2'):
        raise RuntimeError('Unbekanntes Wine-Registry-Format.')
    replacements = []
    for sub, arch in [('system32', 'x64'), ('syswow64', 'x86')]:
        needed = []
        for dll in DLLS:
            path = prefix / 'drive_c/windows' / sub / (dll + '.dll')
            if not path.parent.is_dir():
                raise RuntimeError('64-Bit-Proton-Prefix mit system32 und syswow64 erforderlich.')
            if not path.exists() or pe_check(path.read_bytes(), arch):
                needed.append((path, dll))
        if needed:
            dll_data = payload(arch, libs, offline)
            replacements.extend((path, dll_data[dll]) for path, dll in needed)
    idle(prefix)  # Downloads may have taken time.
    if settings.read_bytes() != original_settings or reg.read_bytes() != original_reg:
        raise RuntimeError('Einstellungen wurden während der Vorbereitung verändert. Bitte erneut versuchen.')
    state.mkdir(mode=0o700)
    records = []
    manifest = {'status': 'preparing', 'settings': str(settings.relative_to(prefix)),
                'old_setting': conf.get(KEY), 'had_setting': KEY in conf,
                'old_overrides': {dll: reg_values(original_reg.decode()).get(dll) for dll in DLLS},
                'files': records}
    for index, (path, value) in enumerate(replacements):
        records.append({'path': str(path.relative_to(prefix)), 'before': snapshot(path, state, index),
                        'installed': digest(value)})
    # Full snapshots support crash recovery, while uninstall merges just our setting/overrides.
    atomic(state / 'settings.before', original_settings)
    atomic(state / 'user.reg.before', original_reg)
    atomic(manifest_path, json.dumps(manifest, indent=2).encode())
    changed = []
    try:
        for record, (path, value) in zip(records, replacements):
            atomic(path, value)
            changed.append(record)
        conf[KEY] = 'AMD64'
        atomic(settings, (json.dumps(conf, ensure_ascii=False, indent=4) + '\n').encode())
        atomic(reg, reg_edit(original_reg.decode(), {dll: '"native,builtin"' for dll in DLLS}).encode())
        manifest['status'] = 'installed'
        atomic(manifest_path, json.dumps(manifest, indent=2).encode())
    except BaseException:
        for record in reversed(changed):
            put_back(prefix / record['path'], record['before'], state)
        atomic(settings, original_settings)
        atomic(reg, original_reg)
        shutil.rmtree(state)
        raise
    return (f'Fix installiert: {len(records)} Wine-DLLs ersetzt, vorhandene native DLLs erhalten.\n'
            f'Architektur: AMD64. Sicherung: {state}\n\n'
            'Steam normal starten. Alle Spieler benötigen dieselbe Spielversion und dieselben Mods.\n'
            'Bitte eine neue Partie mit Windows-Freunden testen; Desync-Freiheit ist nicht garantiert.')


def restore(prefix):
    state = prefix / BACKUP
    manifest_path = state / 'manifest.json'
    if not manifest_path.exists():
        raise RuntimeError('Keine Sicherung dieses Fixes gefunden.')
    manifest = json.loads(manifest_path.read_text())
    settings = prefix / manifest['settings']
    conf = json.loads(settings.read_text(encoding='utf-8-sig'))
    if conf.get(KEY) == 'AMD64':
        if manifest['had_setting']:
            conf[KEY] = manifest['old_setting']
        else:
            conf.pop(KEY, None)
    reg = prefix / 'user.reg'
    text = reg.read_text()
    current = reg_values(text)
    values = {dll: old for dll, old in manifest['old_overrides'].items()
              if current.get(dll) == '"native,builtin"'}
    # Validate all backups before starting restoration.
    for record in manifest['files']:
        item = record['before']
        if item['type'] == 'file' and digest((state / item['file']).read_bytes()) != item['sha256']:
            raise RuntimeError('Beschädigte Sicherung. Keine Änderungen durchgeführt.')
    preserved = []
    for record in manifest['files']:
        path = prefix / record['path']
        # Preserve subsequent updates; never restore an old DLL over a new Proton installation.
        if path.is_file() and digest(path.read_bytes()) == record['installed']:
            put_back(path, record['before'], state)
        else:
            preserved.append(path.name)
    atomic(settings, (json.dumps(conf, ensure_ascii=False, indent=4) + '\n').encode())
    atomic(reg, reg_edit(text, values).encode())
    archived = state.with_name(BACKUP + '-restored-' + str(time.time_ns()))
    state.rename(archived)
    return ('Fix rückgängig gemacht. Andere Spieleinstellungen bleiben erhalten.\n'
            + ('Zwischenzeitlich geänderte DLLs erhalten: ' + ', '.join(preserved) + '\n' if preserved else '')
            + f'Sicherung bleibt aufbewahrt: {archived}')


class UI:
    def __init__(self):
        self.tool = next((name for name in ('zenity', 'kdialog') if shutil.which(name)), None)
        if not self.tool:
            raise RuntimeError('Für Doppelklick bitte zenity oder kdialog über die Softwareverwaltung installieren. '
                               'Alternativ im Terminal: python3 sins2_fix.py install')

    def choose(self, title, choices):
        if self.tool == 'zenity':
            args = ['zenity', '--list', '--title=Sins II – Linux-Multiplayer', '--text=' + title,
                    '--column=Aktion', '--column=Beschreibung', '--hide-column=1', '--print-column=1',
                    '--width=760', '--height=340']
        else:
            args = ['kdialog', '--title', 'Sins II – Linux-Multiplayer', '--menu', title]
        for key, label in choices:
            args.extend([key, label])
        result = subprocess.run(args, capture_output=True, text=True)
        if result.returncode:
            raise KeyboardInterrupt
        return result.stdout.strip()

    def message(self, message, error=False):
        if self.tool == 'zenity':
            args = ['zenity', '--error' if error else '--info', '--no-markup',
                    '--title=Sins II – Linux-Multiplayer', '--width=720', '--text=' + message]
        else:
            args = ['kdialog', '--error' if error else '--msgbox', message]
        subprocess.run(args, check=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', nargs='?', choices=['install', 'status', 'restore', 'prepare'], default='status')
    parser.add_argument('--gui', action='store_true')
    parser.add_argument('--prefix', type=Path, help='Pfad zu compatdata/1575940 oder dessen pfx')
    parser.add_argument('--settings', type=Path)
    parser.add_argument('--offline', type=Path, help='Ordner mit den geprüften VC++-2015-Paketen')
    args = parser.parse_args()
    ui = None
    try:
        if args.gui:
            ui = UI()
            args.action = ui.choose('Sins II: Multiplayer mit Windows\nVor Installation/Rücknahme Steam und Spiel beenden.',
                                   [('install', 'Fix installieren'), ('status', 'Zustand prüfen'),
                                    ('restore', 'Fix rückgängig machen')])
        libs = libraries()
        if args.action == 'prepare':
            for arch in HASHES:
                result = payload(arch, libs, args.offline)
                print(f'{arch}: {len(result)} DLLs extrahiert und PE-Architektur geprüft.')
            return 0
        if args.prefix:
            prefix = args.prefix.expanduser().resolve()
            if prefix.name != 'pfx' and (prefix / 'pfx').is_dir():
                prefix /= 'pfx'
        else:
            prefixes = discover(libs)
            if not prefixes:
                raise RuntimeError('Sins II nicht gefunden. Steam-Spiel installieren, einmal starten und beenden. '
                                   'Für Sonderpfade: --prefix /PFAD/compatdata/1575940/pfx')
            if len(prefixes) > 1:
                if not ui:
                    raise RuntimeError('Mehrere Installationen gefunden. Bitte --prefix wählen:\n' + '\n'.join(map(str, prefixes)))
                prefix = Path(ui.choose('Welche Installation soll bearbeitet werden?', [(str(p), str(p)) for p in prefixes]))
            else:
                prefix = prefixes[0]
        validate_prefix(prefix)
        settings = args.settings.expanduser().resolve() if args.settings else settings_path(prefix)
        settings.relative_to(prefix)  # Explicit settings must belong to this prefix.
        if args.action == 'status':
            message = status(prefix, settings)
        else:
            if os.geteuid() == 0:
                raise RuntimeError('Bitte als normaler Benutzer ausführen, nicht mit sudo.')
            idle(prefix)
            # Cooperate with Proton's own prefix lock and concurrent fix instances.
            with (prefix.parent / 'pfx.lock').open('a') as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise RuntimeError('Proton-Prefix wird gerade verwendet.') from None
                message = install(prefix, settings, libs, args.offline) if args.action == 'install' else restore(prefix)
        print(message, flush=True)
        if ui:
            ui.message(message)
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        message = 'Fix nicht abgeschlossen:\n' + str(exc)
        print(message, file=sys.stderr, flush=True)
        if ui:
            ui.message(message, error=True)
        elif args.gui and shutil.which('xmessage'):
            subprocess.run(['xmessage', '-center', message], check=False)
        return 1


if __name__ == '__main__':
    sys.exit(main())
