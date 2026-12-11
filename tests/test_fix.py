import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sins2_fix as fix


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
        self.reg.write_text('WINE REGISTRY Version 2\n[Other]\n"keep"="yes"\n')
        self.dll = self.prefix / 'drive_c/windows/system32/ucrtbase.dll'
        self.dll.parent.mkdir(parents=True)
        self.dll.write_bytes(b'original DLL bytes')
        self.patch_idle = patch.object(fix, 'idle')
        self.patch_idle.start()
        self.addCleanup(self.patch_idle.stop)

    def install(self):
        return fix.install(self.prefix, self.settings)

    def test_patch_and_restore_touch_only_settings(self):
        original_reg = self.reg.read_bytes()
        original_dll = self.dll.read_bytes()
        self.install()
        self.assertIn('Settings check: OK', fix.status(self.prefix, self.settings))
        self.assertEqual(self.reg.read_bytes(), original_reg)
        self.assertEqual(self.dll.read_bytes(), original_dll)
        manifest = json.loads((self.prefix / fix.BACKUP / 'manifest.json').read_text())
        self.assertEqual(manifest['schema'], 2)
        self.assertNotIn('files', manifest)
        data = json.loads(self.settings.read_text())
        data['volume'] = 99
        self.settings.write_text(json.dumps(data))
        fix.restore(self.prefix)
        self.assertEqual(json.loads(self.settings.read_text()), {'volume': 99})
        self.assertEqual(self.reg.read_bytes(), original_reg)
        self.assertEqual(self.dll.read_bytes(), original_dll)

    def test_repeat_and_settings_reset_keep_original_backup(self):
        self.install()
        manifest = (self.prefix / fix.BACKUP / 'manifest.json').read_bytes()
        self.settings.write_text('{"volume": 100}')
        self.install()
        self.assertEqual((self.prefix / fix.BACKUP / 'manifest.json').read_bytes(), manifest)
        self.assertEqual(json.loads(self.settings.read_text())[fix.KEY], 'AMD64')
        fix.restore(self.prefix)
        self.assertEqual(json.loads(self.settings.read_text()), {'volume': 100})

    def test_invalid_json_does_not_create_backup(self):
        self.settings.write_text('{broken')
        with self.assertRaises(ValueError):
            self.install()
        self.assertFalse((self.prefix / fix.BACKUP).exists())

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
