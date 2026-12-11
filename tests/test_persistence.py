import json
from pathlib import Path
import shlex
import unittest
from unittest.mock import patch
import steam_launch as steam
import test_fix as fixtures
fix = fixtures.fix


def config(options=None):
    value = '' if options is None else '"LaunchOptions" ' + steam.quote(options)
    return ('// a comment with "1575940" and braces {}\n'
            '"UserLocalConfigStore" { "unrelated" "preserve me" '
            '"Software" { "Valve" { "Steam" { "apps" { '
            '"99" {"LaunchOptions" "other-game"} '
            '"1575940" { "LastPlayed" "1" ' + value + ' } } } } } }\n')


class VDFTests(unittest.TestCase):
    def test_scoped_edit_preserves_every_other_byte(self):
        before = config('PROTON_LOG=1 %command% -foo')
        after = steam.edit(before, 'PROTON_LOG=1 %command% -foo /nolauncher')
        self.assertEqual(after, before.replace('PROTON_LOG=1 %command% -foo', 'PROTON_LOG=1 %command% -foo /nolauncher'))
        self.assertIn('"99" {"LaunchOptions" "other-game"}', after)

    def test_missing_key_and_case_insensitive_sections(self):
        original = config().replace('"apps"', '"Apps"')
        after = steam.edit(original, '%command%')
        self.assertEqual(steam.options(after), '%command%')
        self.assertIsNone(steam.options(steam.edit(after, None)))

    def test_rejects_malformed_or_ambiguous_vdf(self):
        for text in ('"foo" {', '"foo"', config().replace('"LastPlayed" "1"', '"LaunchOptions" "a" "LaunchOptions" "b"')):
            with self.assertRaises(ValueError):
                steam.options(text)


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        fixtures.FixTests.setUp(self)
        self.steamroot = self.root / 'Steam'
        self.localconfig = self.steamroot / 'userdata/123/config/localconfig.vdf'
        self.localconfig.parent.mkdir(parents=True)
        self.localconfig.write_text(config('gamemoderun %command%'))
        self.libs = [self.steamroot]

    def install(self, skip=True):
        manifest_path = self.prefix / fix.BACKUP / 'manifest.json'
        records = json.loads(manifest_path.read_text()).get('steam_launch', []) if manifest_path.exists() else []
        plans = steam.prepare(self.libs, self.prefix, skip_launcher=skip, records=records, settings=self.settings)
        return fix.install(self.prefix, self.settings, launch_plans=plans, skip_launcher=skip)

    def options(self):
        return steam.options(self.localconfig.read_text())

    def test_default_hook_roundtrip_and_repeat(self):
        before = self.localconfig.read_bytes()
        self.install()
        value = self.options()
        self.assertIn(steam.WRAPPER_MARKER, value)
        self.assertIn('gamemoderun %command% /nolauncher', value)
        self.assertIn('Steam launch hook: OK', steam.check(self.libs, self.prefix))
        self.assertIn('/nolauncher: enabled', steam.check(self.libs, self.prefix))
        self.assertEqual(steam.prepare(self.libs, self.prefix, settings=self.settings), [])
        self.install()
        self.assertEqual(self.localconfig.read_text().count('/nolauncher'), 1)
        fix.restore(self.prefix)
        self.assertEqual(self.localconfig.read_bytes(), before)

    def test_status_detects_moved_patcher_path(self):
        self.install()
        with patch.object(steam, 'executable_command', return_value=['/new/location/sins2-mp-fix']):
            self.assertIn('Steam launch hook: STALE', steam.check(self.libs, self.prefix))

    def test_optional_launcher_bypass_can_be_disabled_and_reenabled(self):
        self.install(skip=False)
        self.assertNotIn('/nolauncher', self.options())
        self.assertIn('/nolauncher: disabled', steam.check(self.libs, self.prefix))
        self.install(skip=True)
        self.assertEqual(self.options().count('/nolauncher'), 1)
        self.install(skip=False)
        self.assertNotIn('/nolauncher', self.options())
        fix.restore(self.prefix)
        self.assertEqual(self.options(), 'gamemoderun %command%')

    def test_ui_backend_applies_selected_launcher_choice(self):
        with patch.object(fix.os, 'geteuid', return_value=1000):
            result = fix.run_action('install', self.prefix, self.libs, skip_launcher=False)
            self.assertIn('Steam launch hook: OK', result)
            self.assertNotIn('/nolauncher', self.options())
            fix.run_action('restore', self.prefix, self.libs)
        self.assertEqual(self.options(), 'gamemoderun %command%')

    def test_preexisting_launcher_bypass_is_preserved(self):
        self.localconfig.write_text(config('%command% /nolauncher -existing'))
        self.install(skip=False)
        self.assertIn('/nolauncher', self.options())
        self.install(skip=True)
        self.install(skip=False)
        self.assertIn('/nolauncher', self.options())
        fix.restore(self.prefix)
        self.assertEqual(self.options(), '%command% /nolauncher -existing')

    def test_launch_repairs_json_with_arbitrary_dll_bytes(self):
        self.install()
        data = json.loads(self.settings.read_text())
        data.pop(fix.KEY)
        data['mod_setting'] = 'kept'
        self.settings.write_text(json.dumps(data))
        self.dll.write_bytes(b'changed DLL')
        with patch.object(fix.subprocess, 'call', return_value=0) as call:
            self.assertEqual(fix.launch_time(self.prefix, ['/usr/bin/proton', 'run', 'sins2.exe']), 0)
        self.assertEqual(json.loads(self.settings.read_text())[fix.KEY], 'AMD64')
        self.assertEqual(json.loads(self.settings.read_text())['mod_setting'], 'kept')
        call.assert_called_once()

    def test_steam_entry_passes_selected_settings_path(self):
        command = ['/usr/bin/proton', 'run', 'Sins2.exe']
        with patch.object(fix, 'launch_time', return_value=7) as launch:
            result = fix.steam_launch_entry([
                steam.WRAPPER_MARKER, '--prefix', str(self.prefix), '--settings', str(self.settings), '--', *command])
        self.assertEqual(result, 7)
        launch.assert_called_once_with(str(self.prefix), command, str(self.settings))
        self.install()
        self.assertIn('--settings', shlex.split(self.options()))

    def test_restore_keeps_later_game_arguments(self):
        self.install()
        self.localconfig.write_text(steam.edit(self.localconfig.read_text(), self.options() + ' -newoption'))
        fix.restore(self.prefix)
        self.assertIn('-newoption', self.options())
        self.assertNotIn('/nolauncher', self.options())
        self.assertNotIn(steam.WRAPPER_MARKER, self.options())

    def test_steam_write_failure_rolls_back_settings_and_backup(self):
        before = self.localconfig.read_bytes()
        original = fix.atomic
        def fail_steam(path, data, *args):
            if path == self.localconfig:
                raise OSError('Simulated Steam write failure')
            return original(path, data, *args)
        with patch.object(fix, 'atomic', side_effect=fail_steam):
            with self.assertRaises(OSError):
                self.install()
        self.assertEqual(self.localconfig.read_bytes(), before)
        self.assertEqual(json.loads(self.settings.read_text()), {'volume': 42})
        self.assertFalse((self.prefix / fix.BACKUP).exists())

    def test_changed_steam_file_aborts_without_overwriting_edit(self):
        plans = steam.prepare(self.libs, self.prefix)
        self.localconfig.write_text(config('-external-edit'))
        with self.assertRaisesRegex(RuntimeError, 'Steam settings changed'):
            fix.install(self.prefix, self.settings, launch_plans=plans)
        self.assertEqual(self.options(), '-external-edit')
        self.assertNotIn(fix.KEY, json.loads(self.settings.read_text()))

    def test_complex_options_fail_before_patch(self):
        self.localconfig.write_text(config('%command% ; echo unsupported'))
        with self.assertRaises(ValueError):
            self.install()
        self.assertFalse((self.prefix / fix.BACKUP).exists())
