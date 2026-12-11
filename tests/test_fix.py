import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('fix', Path(__file__).resolve().parents[1] / 'sins2_fix.py')
fix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fix)


def pe(arch, wine=False):
    value = bytearray(256)
    value[:2] = b'MZ'
    struct.pack_into('<I', value, 60, 128)
    value[128:132] = b'PE\0\0'
    struct.pack_into('<H', value, 132, 0x8664 if arch == 'x64' else 0x14c)
    if wine:
        value[64:80] = b'Wine builtin DLL'
    return bytes(value)


class FixTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='sins2 tests ')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.prefix = self.root / 'compatdata/1575940/pfx'
        self.prefix.mkdir(parents=True)
        self.settings = self.prefix / 'drive_c/users/steamuser/AppData/Local/sins2/settings/settings.json'
        self.settings.parent.mkdir(parents=True)
        self.settings.write_text('{"volume": 42}')
        self.reg = self.prefix / 'user.reg'
        self.reg.write_text('WINE REGISTRY Version 2\n\n[' + fix.SECTION + '] 123\n'
                            '#time=123\n"ucrtbase"="builtin"\n"unrelated"="native"\n\n'
                            '[Other] 123\n"keep"="yes"\n')
        for folder, arch in [('system32', 'x64'), ('syswow64', 'x86')]:
            target = self.prefix / 'drive_c/windows' / folder
            target.mkdir(parents=True)
            for name in fix.DLLS:
                (target / (name + '.dll')).write_bytes(pe(arch, name == 'ucrtbase'))
        self.patch_idle = patch.object(fix, 'idle')
        self.patch_idle.start()
        self.addCleanup(self.patch_idle.stop)
        self.patch_payload = patch.object(fix, 'payload', side_effect=lambda arch, *a: {d: pe(arch) for d in fix.DLLS})
        self.patch_payload.start()
        self.addCleanup(self.patch_payload.stop)

    def install(self):
        return fix.install(self.prefix, self.settings, [])

    def test_roundtrip_preserves_native_and_unrelated_changes(self):
        native = self.prefix / 'drive_c/windows/system32/msvcp140.dll'
        original = native.read_bytes()
        self.install()
        self.assertIn('Dateiprüfung: OK', fix.status(self.prefix, self.settings))
        self.assertEqual(native.read_bytes(), original)
        manifest = json.loads((self.prefix / fix.BACKUP / 'manifest.json').read_text())
        self.assertEqual(len(manifest['files']), 2)
        conf = json.loads(self.settings.read_text())
        conf['volume'] = 99
        self.settings.write_text(json.dumps(conf))
        fix.restore(self.prefix)
        self.assertEqual(json.loads(self.settings.read_text()), {'volume': 99})
        self.assertEqual(fix.reg_values(self.reg.read_text())['ucrtbase'], '"builtin"')
        self.assertIn('"keep"="yes"', self.reg.read_text())
        self.assertNotIn('vcamp140', fix.reg_values(self.reg.read_text()))

    def test_repeat_does_not_replace_original_backup(self):
        self.install()
        manifest = (self.prefix / fix.BACKUP / 'manifest.json').read_bytes()
        self.install()
        self.assertEqual(manifest, (self.prefix / fix.BACKUP / 'manifest.json').read_bytes())
        fix.restore(self.prefix)
        self.assertNotIn(fix.KEY, json.loads(self.settings.read_text()))

    def test_symlink_target_is_never_modified_and_link_restored(self):
        path = self.prefix / 'drive_c/windows/system32/ucrtbase.dll'
        shared = self.root / 'shared-proton.dll'
        shared.write_bytes(pe('x64', True))
        path.unlink()
        path.symlink_to(shared)
        self.install()
        self.assertFalse(path.is_symlink())
        self.assertEqual(shared.read_bytes(), pe('x64', True))
        fix.restore(self.prefix)
        self.assertTrue(path.is_symlink())
        self.assertEqual(path.resolve(), shared)

    def test_download_failure_leaves_prefix_untouched(self):
        before = self.settings.read_bytes(), self.reg.read_bytes()
        with patch.object(fix, 'payload', side_effect=RuntimeError('offline')):
            with self.assertRaisesRegex(RuntimeError, 'offline'):
                self.install()
        self.assertFalse((self.prefix / fix.BACKUP).exists())
        self.assertEqual(before, (self.settings.read_bytes(), self.reg.read_bytes()))

    def test_failure_after_dll_writes_rolls_back(self):
        original = fix.atomic
        failed = False
        def fail_once(path, data, *args):
            nonlocal failed
            if path == self.reg and not failed:
                failed = True
                raise OSError('disk error')
            return original(path, data, *args)
        before = self.settings.read_bytes(), self.reg.read_bytes()
        with patch.object(fix, 'atomic', side_effect=fail_once):
            with self.assertRaises(OSError):
                self.install()
        self.assertEqual(before, (self.settings.read_bytes(), self.reg.read_bytes()))
        self.assertTrue(fix.pe_check((self.prefix / 'drive_c/windows/system32/ucrtbase.dll').read_bytes(), 'x64'))
        self.assertFalse((self.prefix / fix.BACKUP).exists())

    def test_update_is_preserved_on_restore(self):
        self.install()
        path = self.prefix / 'drive_c/windows/system32/ucrtbase.dll'
        new = pe('x64') + b'new Proton version'
        path.write_bytes(new)
        with self.assertRaisesRegex(RuntimeError, 'verändert'):
            self.install()
        fix.restore(self.prefix)
        self.assertEqual(path.read_bytes(), new)

    def test_corrupt_backup_does_not_start_restore(self):
        self.install()
        (self.prefix / fix.BACKUP / '0.bin').write_bytes(b'bad')
        before = self.settings.read_bytes(), self.reg.read_bytes()
        with self.assertRaisesRegex(RuntimeError, 'Beschädigte'):
            fix.restore(self.prefix)
        self.assertEqual(before, (self.settings.read_bytes(), self.reg.read_bytes()))

    def test_invalid_json_and_pe_are_rejected_before_backup(self):
        self.settings.write_text('{broken')
        with self.assertRaises(ValueError):
            self.install()
        self.assertFalse((self.prefix / fix.BACKUP).exists())
        with self.assertRaisesRegex(RuntimeError, 'Prozessorarchitektur'):
            fix.pe_check(pe('x86'), 'x64')
        with self.assertRaisesRegex(RuntimeError, 'SHA-256'):
            fix.extract(b'not authentic', 'x64')

    def test_discovery_external_flatpak_spaces_and_dedup(self):
        home = self.root / 'home'
        steam = home / '.var/app/com.valvesoftware.Steam/data/Steam'
        (steam / 'steamapps').mkdir(parents=True)
        library = self.root / 'External Games'
        pfx = library / 'steamapps/compatdata/1575940/pfx'
        pfx.mkdir(parents=True)
        (pfx / 'user.reg').touch()
        (steam / 'steamapps/libraryfolders.vdf').write_text('"libraryfolders" { "1" { "path" "' + str(library) + '" } }')
        self.assertEqual(fix.discover(fix.libraries(home)), [pfx])
        self.assertEqual(fix.settings_path(self.prefix), self.settings)

    def test_registry_creation_and_other_sections(self):
        text = 'WINE REGISTRY Version 2\n\n[Other]\n"a"="b"\n'
        result = fix.reg_edit(text, {'ucrtbase': '"native,builtin"'})
        self.assertEqual(fix.reg_values(result), {'ucrtbase': '"native,builtin"'})
        self.assertIn('[Other]\n"a"="b"', result)
        self.assertNotIn('ucrtbase', fix.reg_edit(result, {'ucrtbase': None}))


if __name__ == '__main__':
    unittest.main()
