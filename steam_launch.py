"""Lossless, game-scoped Steam LaunchOptions editing while Steam is closed.

Only existing Sins II app sections are changed. Tokens retain source offsets so
unrelated Steam settings, account data, comments and formatting stay untouched.
"""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import shlex
import sys

APP_PATH = ('UserLocalConfigStore', 'Software', 'Valve', 'Steam', 'apps', '1575940')
TOKEN = re.compile(r'\s+|//[^\n]*|"(?:\\.|[^"\\])*"|[{}]|[^\s{}"]+')
WRAPPER_MARKER = '--sins2-steam-launch'


@dataclass
class Entry:
    key: str
    value: object
    start: int
    value_start: int
    end: int
    close: int = -1


def unquote(value):
    if not value.startswith('"'):
        return value
    return re.sub(r'\\([\\"])', r'\1', value[1:-1])


def quote(value):
    return '"' + value.replace('\\', '\\\\').replace('"', '\\"') + '"'


def parse(text):
    tokens = []
    position = 0
    for match in TOKEN.finditer(text):
        if match.start() != position:
            raise ValueError('Unsupported Steam VDF syntax.')
        position = match.end()
        value = match.group()
        if not value.isspace() and not value.startswith('//'):
            tokens.append((value, match.start(), match.end()))
    if position != len(text):
        raise ValueError('Invalid Steam VDF data.')
    index = 0
    def block(nested=False):
        nonlocal index
        result = []
        while index < len(tokens):
            key, start, _ = tokens[index]
            index += 1
            if key == '}':
                if not nested:
                    raise ValueError('Unexpected closing Steam VDF block.')
                return result, start, tokens[index-1][2]
            if key == '{' or index == len(tokens):
                raise ValueError('Invalid Steam VDF key/value.')
            value, value_start, end = tokens[index]
            index += 1
            if value == '{':
                children, close, end = block(True)
                result.append(Entry(unquote(key), children, start, value_start, end, close))
            elif value == '}':
                raise ValueError('Missing Steam VDF value.')
            else:
                result.append(Entry(unquote(key), unquote(value), start, value_start, end))
        if nested:
            raise ValueError('Unclosed Steam VDF block.')
        return result, -1, len(text)
    return block()[0]


def find(entries, path):
    node = None
    for key in path:
        matches = [e for e in entries if e.key.casefold() == key.casefold()]
        if not matches:
            return None
        if len(matches) != 1:
            raise ValueError('Ambiguous duplicate Steam configuration key.')
        node = matches[0]
        entries = node.value if isinstance(node.value, list) else []
    return node


def options(text):
    root = parse(text)
    app = find(root, APP_PATH)
    if app is None or not isinstance(app.value, list):
        raise ValueError('No existing Sins II Steam app section in this profile.')
    node = find(app.value, ('LaunchOptions',))
    if node is not None and not isinstance(node.value, str):
        raise ValueError('Invalid Steam LaunchOptions value.')
    return node.value if node else None


def edit(text, value):
    app = find(parse(text), APP_PATH)
    if app is None or not isinstance(app.value, list):
        raise ValueError('No existing Sins II Steam app section in this profile.')
    node = find(app.value, ('LaunchOptions',))
    if node:
        if value is None:
            return text[:node.start] + text[node.end:]
        return text[:node.value_start] + quote(value) + text[node.end:]
    if value is None:
        return text
    newline = '\r\n' if '\r\n' in text else '\n'
    line_start = text.rfind('\n', 0, app.close) + 1
    indent = text[line_start:app.close]
    if indent.strip():
        indent = '\t'
        insertion = app.close
    else:
        insertion = line_start
    return text[:insertion] + indent + '\t"LaunchOptions"\t\t' + quote(value) + newline + text[insertion:]


def add_skip(value):
    original = value or ''
    lex = shlex.shlex(original, posix=True, punctuation_chars=';&|<>')
    lex.whitespace_split = True
    lex.commenters = ''
    tokens = list(lex)
    if any(t and all(c in ';&|<>' for c in t) for t in tokens) or any(c in original for c in ('\n', '\r', '`', '$(')):
        raise ValueError('Complex Steam launch command: use plain game arguments or a simple %command% wrapper before patching.')
    if '%command%' in original and tokens.count('%command%') != 1:
        raise ValueError('Cannot safely edit this Steam command wrapper. Use a simple %command% wrapper before patching.')
    index = tokens.index('%command%') + 1 if '%command%' in tokens else 0
    if '/nolauncher' in [t.lower() for t in tokens[index:]]:
        return original
    if '/nolauncher' in [t.lower() for t in tokens[:index]]:
        raise ValueError('/nolauncher must appear after %command% in Steam launch options.')
    return original.rstrip() + (' ' if original.strip() else '') + '/nolauncher'


def profiles(libs, prefix):
    roots = [p for p in libs if (p / 'userdata').is_dir()]
    info = prefix.parent / 'config_info'
    if info.is_file():
        known = set(info.read_text().splitlines())
        associated = [p for p in roots if str(p) in known]
        if associated:
            roots = associated
    if len(roots) > 1:
        raise ValueError('Multiple Steam clients found and this prefix cannot be associated with one safely. Start the game once with the intended client, then retry.')
    found = []
    for root in roots:
        for path in sorted((root / 'userdata').glob('*/config/localconfig.vdf')):
            text = path.read_text(encoding='utf-8-sig')
            if find(parse(text), APP_PATH) is not None:
                found.append(path.resolve())
    return sorted(set(found))


def executable_command():
    """Return the stable executable command Steam should run before the game."""
    if getattr(sys, 'frozen', False):
        image = os.environ.get('APPIMAGE')
        return [str(Path(image).resolve()) if image else str(Path(sys.executable).resolve())]
    return [sys.executable, str(Path(__file__).with_name('sins2_fix.py').resolve())]


def command_with_wrapper(current, prefix, executable=None, skip_launcher=True, origin=None,
                         known_origin=False, settings=None):
    raw = current or '%command%'
    lex = shlex.shlex(raw, posix=True, punctuation_chars=';&|<>')
    lex.whitespace_split = True
    lex.commenters = ''
    tokens = list(lex)
    if any(t and all(c in ';&|<>' for c in t) for t in tokens) or any(c in raw for c in ('\n', '\r', '`', '$(')):
        raise ValueError('Complex Steam launch command: use plain arguments or a simple %command% wrapper.')
    executable = list(executable or executable_command())
    if not executable or not all(isinstance(item, str) and item for item in executable):
        raise ValueError('The patcher launcher command is invalid.')
    # Keep common environment assignments and simple tools such as gamemoderun
    # before the game command. Bare game arguments belong after %command%.
    if '%command%' not in tokens:
        if tokens and all(re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*=.*', item) for item in tokens):
            tokens.append('%command%')
        elif tokens and all(item.startswith('-') or item.lower() == '/nolauncher' for item in tokens):
            tokens.insert(0, '%command%')
        else:
            tokens.append('%command%')
    if tokens.count('%command%') != 1:
        raise ValueError('Cannot safely wrap this Steam launch command: expected one %command%.')
    if WRAPPER_MARKER in tokens:
        marker = tokens.index(WRAPPER_MARKER)
        # Refresh the patcher path/prefix when the hook is applied again.
        try:
            command_pos = tokens.index('--', marker)
            game = tokens[command_pos + 1:]
        except ValueError:
            raise ValueError('The existing Sins II Steam launch hook is malformed.') from None
        if not skip_launcher and known_origin:
            original_tokens = shlex.split(origin or '')
            if '/nolauncher' not in [item.lower() for item in original_tokens]:
                game = [item for item in game if item.lower() != '/nolauncher']
        tokens = game
    game_options = shlex.join(tokens)
    if skip_launcher:
        game_options = add_skip(game_options)
    launch_args = [WRAPPER_MARKER, '--prefix', str(prefix)]
    if settings:
        launch_args.extend(('--settings', str(settings)))
    return shlex.join(executable + launch_args + ['--', *shlex.split(game_options)])


def prepare(libs, prefix, executable=None, skip_launcher=True, records=None, settings=None):
    paths = profiles(libs, prefix)
    if not paths:
        raise RuntimeError('No Steam profile with Sins II found. Launch the game once through Steam, exit Steam, '
                           'then retry so the patcher can add its pre-launch hook.')
    plans = []
    originals = {record['path']: record['old'] for record in (records or [])}
    for path in paths:
        before = path.read_bytes()
        text = before.decode('utf-8-sig')
        old = options(text)
        new = command_with_wrapper(old, prefix, executable, skip_launcher,
                                   originals.get(str(path)), str(path) in originals, settings)
        if old != new:
            encoded = edit(text, new).encode('utf-8')
            if before.startswith(b'\xef\xbb\xbf'):
                encoded = b'\xef\xbb\xbf' + encoded
            plans.append({'path': path, 'before': before, 'after': encoded,
                          'record': {'path': str(path), 'old': old, 'installed': new}})
    return plans


def check(libs, prefix):
    try:
        paths = profiles(libs, prefix)
        if not paths:
            return 'Steam launch hook: NOT VERIFIED — no Steam profile found.'
        commands = [shlex.split(options(p.read_text(encoding='utf-8-sig')) or '') for p in paths]
        missing = sum(WRAPPER_MARKER not in command for command in commands)
        if missing:
            return f'Steam launch hook: MISSING in {missing} Steam profile(s); apply the patch to install it.'
        expected = executable_command()
        for command in commands:
            marker = command.index(WRAPPER_MARKER)
            if command[:marker] != expected or '--' not in command[marker:] or '--prefix' not in command[marker:]:
                return 'Steam launch hook: STALE — apply the patch again to refresh the application path.'
            prefix_arg = command.index('--prefix', marker) + 1
            if prefix_arg >= len(command) or command[prefix_arg] != str(prefix):
                return 'Steam launch hook: STALE — apply the patch again to refresh the Proton prefix.'
        bypass = sum('/nolauncher' in [item.lower() for item in command] for command in commands)
        bypass_state = 'enabled' if bypass == len(commands) else ('disabled' if not bypass else 'mixed')
        return (f'Steam launch hook: OK — pre-launch repair enabled in {len(paths)} Steam profile(s). '
                f'/nolauncher: {bypass_state}.')
    except (ValueError, OSError) as exc:
        return 'Steam launch hook: NOT VERIFIED — ' + str(exc)


def apply(plans, atomic, changed):
    for plan in plans:
        if plan['path'].read_bytes() != plan['before']:
            raise RuntimeError('Steam settings changed during preparation. Exit Steam and retry.')
        atomic(plan['path'], plan['after'])
        changed.append(plan)


def rollback(changed, atomic):
    for plan in reversed(changed):
        atomic(plan['path'], plan['before'])


def merge_records(existing, plans):
    records = list(existing)
    known = {r['path'] for r in records}
    for plan in plans:
        if plan['record']['path'] not in known:
            records.append(plan['record'])
            known.add(plan['record']['path'])
    return records


def restore_plans(records):
    plans = []
    for record in records:
        path = Path(record['path'])
        if not path.is_file():
            raise RuntimeError('Steam profile backup target is missing. Restore the Steam profile first: ' + str(path))
        before = path.read_bytes()
        text = before.decode('utf-8-sig')
        current = options(text)
        if current == record['installed']:
            new = record['old']
        elif current:
            tokens = shlex.split(current)
            if WRAPPER_MARKER in tokens:
                try:
                    boundary = tokens.index('--', tokens.index(WRAPPER_MARKER))
                except ValueError:
                    raise ValueError('The Sins II Steam launch hook is malformed; no settings were changed.') from None
                remaining = tokens[boundary + 1:]
                # Drop the game argument only when it was added by this patch.
                old_tokens = shlex.split(record['old'] or '')
                if '/nolauncher' not in [t.lower() for t in old_tokens]:
                    remaining = [t for t in remaining if t.lower() != '/nolauncher']
                new = shlex.join(remaining) if remaining else None
            else:
                # Steam options were replaced independently after installation.
                # Leave the user's current command alone.
                continue
        else:
            continue
        encoded = edit(text, new).encode()
        if before.startswith(b'\xef\xbb\xbf'):
            encoded = b'\xef\xbb\xbf' + encoded
        plans.append({'path': path, 'before': before, 'after': encoded})
    return plans
