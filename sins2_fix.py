#!/usr/bin/env python3
"""Reversible, prefix-local Sins II Steam/Proton multiplayer workaround."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from app_version import __version__
import steam_launch

APP = '1575940'
KEY = 'game_client.debug.override_processor_architecture'
BACKUP = '.sins2-mp-fix'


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
        raise RuntimeError('Cannot identify a unique Sins II settings.json. Launch the game once, then exit. '
                           'For multiple Windows profiles, select a settings file or use --settings FILE.')
    return paths[0]


def validate_prefix(prefix):
    if not (prefix / 'user.reg').is_file() or not (prefix / 'drive_c/windows/system32').is_dir():
        raise RuntimeError(f'Not an initialized Proton prefix: {prefix}')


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
        raise RuntimeError('Fully exit Sins II and Steam (Steam → Exit), then try again. '
                           'Still running: ' + ', '.join(sorted(set(busy))))


def atomic(path, data, mode=None):
    """Replace a file atomically without writing through a symlink."""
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


def setting_without_patch(settings, manifest):
    data = json.loads(settings.read_text(encoding='utf-8-sig'))
    if not isinstance(data, dict):
        raise RuntimeError('settings.json is not a JSON object.')
    if data.get(KEY) == 'AMD64':
        if manifest['had_setting']:
            data[KEY] = manifest['old_setting']
        else:
            data.pop(KEY, None)
    return data


def status(prefix, settings):
    data = json.loads(settings.read_text(encoding='utf-8-sig'))
    if not isinstance(data, dict):
        raise RuntimeError('settings.json is not a JSON object.')
    result = ('Settings check: OK' if data.get(KEY) == 'AMD64'
              else 'Settings check: AMD64 override missing')
    return f'Proton prefix: {prefix}\nSettings: {settings}\nArchitecture override: {data.get(KEY, "not set")}\n{result}\nThis check does not verify a live multiplayer session.'


def install(prefix, settings, launch_plans=None, skip_launcher=True):
    """Install or repair only the architecture setting and Steam launch hook."""
    launch_plans = launch_plans or []
    state = prefix / BACKUP
    manifest_path = state / 'manifest.json'
    original_settings = settings.read_bytes()
    data = json.loads(original_settings.decode('utf-8-sig'))
    if not isinstance(data, dict):
        raise RuntimeError('settings.json is not a JSON object.')
    if manifest_path.exists():
        original_manifest = manifest_path.read_bytes()
        manifest = json.loads(original_manifest)
        if manifest.get('status') != 'installed':
            raise RuntimeError('An interrupted installation exists. Restore its backup first.')
        if manifest.get('schema') != 2:
            raise RuntimeError('This backup belongs to an incompatible development version.')
        if manifest['settings'] != str(settings.relative_to(prefix)):
            raise RuntimeError('The selected settings file differs from the original patch. Restore the backup first.')
        new = False
    elif state.exists():
        raise RuntimeError('An incomplete backup exists: ' + str(state))
    else:
        state.mkdir(mode=0o700)
        manifest = {'schema': 2, 'status': 'installed', 'settings': str(settings.relative_to(prefix)),
                    'old_setting': data.get(KEY), 'had_setting': KEY in data,
                    'steam_launch': [], 'skip_launcher': skip_launcher}
        new = True
    changed_launch = []
    try:
        if data.get(KEY) != 'AMD64':
            data[KEY] = 'AMD64'
            atomic(settings, (json.dumps(data, ensure_ascii=False, indent=4) + '\n').encode())
        manifest['steam_launch'] = steam_launch.merge_records(manifest.get('steam_launch', []), launch_plans)
        manifest['skip_launcher'] = skip_launcher
        if new or launch_plans or (manifest_path.exists() and manifest != json.loads(original_manifest)):
            atomic(manifest_path, json.dumps(manifest, indent=2).encode())
        steam_launch.apply(launch_plans, atomic, changed_launch)
    except BaseException:
        steam_launch.rollback(changed_launch, atomic)
        atomic(settings, original_settings)
        if new:
            shutil.rmtree(state)
        else:
            atomic(manifest_path, original_manifest)
        raise
    return 'JSON architecture override installed/repaired. Steam launch hook configured. Original backup retained.'


def restore(prefix):
    state = prefix / BACKUP
    manifest_path = state / 'manifest.json'
    if not manifest_path.exists():
        raise RuntimeError('No backup from this patcher was found.')
    manifest = json.loads(manifest_path.read_text())
    if manifest.get('schema') != 2:
        raise RuntimeError('This backup belongs to an incompatible development version.')
    settings = prefix / manifest['settings']
    data = setting_without_patch(settings, manifest)
    original_settings = settings.read_bytes()
    launch_plans = steam_launch.restore_plans(manifest.get('steam_launch', []))
    launch_changed = []
    try:
        steam_launch.apply(launch_plans, atomic, launch_changed)
        atomic(settings, (json.dumps(data, ensure_ascii=False, indent=4) + '\n').encode())
    except BaseException:
        steam_launch.rollback(launch_changed, atomic)
        atomic(settings, original_settings)
        raise
    archived = state.with_name(BACKUP + '-restored-' + str(time.time_ns()))
    state.rename(archived)
    return 'Patch restored. Other game settings were preserved. Backup retained at: ' + str(archived)


def resolve_prefix(value):
    """Accept a prefix, compatdata folder, Steam library or the Sins2 game folder."""
    if not str(value).strip():
        raise RuntimeError('Choose your Steam library, Sins2 game folder, or Proton prefix first.')
    path = Path(value).expanduser().resolve()
    candidates = [path, path / 'pfx', path / APP / 'pfx',
                  path / 'compatdata' / APP / 'pfx',
                  path / 'steamapps/compatdata' / APP / 'pfx']
    if path.parent.name == 'common' and path.parent.parent.name == 'steamapps':
        candidates.append(path.parent.parent / 'compatdata' / APP / 'pfx')
    found = sorted({p.resolve() for p in candidates if (p / 'user.reg').is_file()})
    if len(found) != 1:
        raise RuntimeError('No initialized Sins II Proton prefix found at this location. '
                           'Select the Steam library or steamapps/compatdata/1575940/pfx. '
                           'Launch Sins II through Steam once, then exit it.')
    validate_prefix(found[0])
    return found[0]


def run_action(action, location, libs=None, settings=None, skip_launcher=True, notify=None):
    prefix = resolve_prefix(location)
    libs = list(libs if libs is not None else libraries())
    if prefix.parent.parent.name == 'compatdata':
        library = prefix.parent.parent.parent.parent
        if library not in libs:
            libs.append(library)
    selected_settings = Path(settings).expanduser().resolve() if settings else settings_path(prefix)
    selected_settings.relative_to(prefix)
    if action == 'status':
        return status(prefix, selected_settings) + '\n' + steam_launch.check(libs, prefix)
    if action not in ('install', 'restore'):
        raise ValueError('Unknown action: ' + action)
    if os.geteuid() == 0:
        raise RuntimeError('Run the patcher as your normal user, not as root or with sudo.')
    idle(prefix)
    with (prefix.parent / 'pfx.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('The Proton prefix is currently in use.') from None
        if action == 'restore':
            return restore(prefix)
        manifest_path = prefix / BACKUP / 'manifest.json'
        records = []
        if manifest_path.is_file():
            records = json.loads(manifest_path.read_text()).get('steam_launch', [])
        plans = steam_launch.prepare(libs, prefix, skip_launcher=skip_launcher,
                                     records=records, settings=selected_settings)
        result = install(prefix, selected_settings, launch_plans=plans,
                         skip_launcher=skip_launcher)
        return result + '\n' + steam_launch.check(libs, prefix)


def launch_time(prefix, command, settings=None):
    """Repair the JSON override on every Steam start, then hand off to Proton."""
    prefix = Path(prefix).expanduser().resolve()
    validate_prefix(prefix)
    if not command:
        raise RuntimeError('Steam did not pass the game command to the launch hook.')
    lock_path = prefix.parent / 'pfx.lock'
    with lock_path.open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('The Proton prefix is already in use; close Sins II and retry.') from None
        settings = Path(settings).expanduser().resolve() if settings else settings_path(prefix)
        settings.relative_to(prefix)
        try:
            data = json.loads(settings.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError) as exc:
            raise RuntimeError(f'Cannot read the Sins II settings file: {exc}') from exc
        if not isinstance(data, dict):
            raise RuntimeError('The Sins II settings file is not a JSON object.')
        if data.get(KEY) != 'AMD64':
            data[KEY] = 'AMD64'
            atomic(settings, (json.dumps(data, ensure_ascii=False, indent=4) + '\n').encode())
    child_env = os.environ.copy()
    # AppImage sets this for itself; the Proton game must not mistake the patcher image for its own.
    appdir = child_env.get('APPDIR')
    child_env.pop('APPIMAGE', None)
    child_env.pop('APPDIR', None)
    if appdir:
        appdir = str(Path(appdir).resolve())
        for variable in ('LD_LIBRARY_PATH', 'LD_PRELOAD', 'QT_PLUGIN_PATH', 'QML2_IMPORT_PATH'):
            value = child_env.get(variable)
            if value:
                kept = [item for item in value.split(':')
                        if item and not (Path(item).exists() and Path(item).resolve().is_relative_to(appdir))]
                if kept:
                    child_env[variable] = ':'.join(kept)
                else:
                    child_env.pop(variable, None)
    return subprocess.call(command, env=child_env)


def steam_launch_entry(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if steam_launch.WRAPPER_MARKER not in argv:
        return None
    marker = argv.index(steam_launch.WRAPPER_MARKER)
    try:
        prefix_index = argv.index('--prefix', marker) + 1
        boundary = argv.index('--', prefix_index)
        prefix = argv[prefix_index]
        settings = argv[argv.index('--settings', prefix_index, boundary) + 1] if '--settings' in argv[prefix_index:boundary] else None
    except (ValueError, IndexError):
        return 2
    command = argv[boundary + 1:]
    try:
        return launch_time(prefix, command, settings) if settings else launch_time(prefix, command)
    except Exception as exc:
        message = 'Sins II could not start: ' + str(exc)
        print(message, file=sys.stderr)
        try:
            from PySide6.QtWidgets import QApplication, QMessageBox
            app = QApplication.instance() or QApplication([sys.argv[0]])
            QMessageBox.critical(None, 'Sins II multiplayer patch', message)
        except Exception:
            pass
        return 1


def main():
    hook_result = steam_launch_entry()
    if hook_result is not None:
        return hook_result
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', nargs='?', choices=['install', 'status', 'restore'])
    parser.add_argument('--version', action='version', version=__version__)
    parser.add_argument('--smoke-test', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--gui', action='store_true', help='Open the desktop patcher')
    parser.add_argument('--prefix', type=Path, help='Steam library, game folder or Proton prefix')
    parser.add_argument('--settings', type=Path, help='Optional settings.json override')
    parser.add_argument('--no-skip-launcher', action='store_true', help='Do not add /nolauncher to Steam launch options')
    args = parser.parse_args()
    if args.smoke_test:
        from sins2_gui import smoke_test
        return smoke_test()
    if args.gui or args.action is None:
        from sins2_gui import launch
        return launch(args.prefix)
    try:
        libs = libraries()
        prefixes = discover(libs)
        if args.prefix is None and len(prefixes) != 1:
            raise RuntimeError('No unique installation found. Use --prefix or select a folder in the app.')
        print(run_action(args.action, args.prefix or prefixes[0], libs, args.settings,
                         skip_launcher=not args.no_skip_launcher))
        return 0
    except Exception as exc:
        print('Operation failed: ' + str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
