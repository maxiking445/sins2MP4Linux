import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import sins2_fix as core
from sins2_gui import QApplication, PatcherWindow


class PathTests(unittest.TestCase):
    def test_manual_game_and_library_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'Steam Games'
            pfx = root / 'steamapps/compatdata/1575940/pfx'
            (pfx / 'drive_c/windows/system32').mkdir(parents=True)
            (pfx / 'user.reg').touch()
            game = root / 'steamapps/common/Sins2'
            game.mkdir(parents=True)
            for path in (root, root / 'steamapps', game, pfx, pfx.parent):
                self.assertEqual(core.resolve_prefix(path), pfx)
            with self.assertRaisesRegex(RuntimeError, 'Choose your Steam library'):
                core.resolve_prefix('')


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = PatcherWindow(auto_detect=False)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.wait_finished()
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def wait_finished(self):
        deadline = time.monotonic() + 5
        while self.window.busy and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        self.app.processEvents()
        self.assertFalse(self.window.busy)

    def test_ui_displays_release_version_and_default_launcher_choice(self):
        from app_version import __version__
        self.assertEqual(self.window.version_label.text(), f'v{__version__}')
        self.assertIn(f'v{__version__}', self.window.windowTitle())
        self.assertFalse(self.window.windowIcon().isNull())
        self.assertTrue(self.window.skip_launcher.isChecked())
        self.assertFalse(self.window.log.isVisible())
        self.assertFalse(hasattr(self.window, 'restore'))
        self.assertLess(self.window.check.x(), self.window.patch.x())

    def test_details_start_collapsed_and_can_be_opened(self):
        self.window.details_toggle.click()
        self.assertTrue(self.window.log.isVisible())
        self.window.details_toggle.click()
        self.assertFalse(self.window.log.isVisible())

    def test_no_detection_keeps_path_editable(self):
        with patch.object(core, 'libraries', return_value=[]):
            self.window.scan()
            self.wait_finished()
        self.assertIn('No game found', self.window.path_hint.text())
        self.assertEqual(self.window.detect_result.text(), '✕')
        self.assertIn('#ffadb1', self.window.detect_result.styleSheet())
        self.assertTrue(self.window.browse.isEnabled())
        self.assertTrue(self.window.path.isEditable())

    def test_detected_installation_shows_green_check(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(core, 'libraries', return_value=[]), \
                 patch.object(core, 'discover', return_value=[Path(temp)]):
                self.window.scan()
                self.wait_finished()
        self.assertEqual(self.window.detect_result.text(), '✓')
        self.assertIn('#86efc2', self.window.detect_result.styleSheet())

    def test_detection_error_shows_red_cross(self):
        with patch.object(core, 'libraries', side_effect=RuntimeError('Search unavailable')):
            self.window.scan()
            self.wait_finished()
        self.assertEqual(self.window.detect_result.text(), '✕')
        self.assertIn('Search failed', self.window.feedback_title.text())

    def test_manual_path_and_checkbox_reach_backend(self):
        self.window.path.setEditText('/manual Steam Library')
        self.window.skip_launcher.setChecked(False)
        with patch.object(core, 'run_action', return_value='Patch installed.') as action:
            self.window.patch.click()
            self.wait_finished()
        self.assertEqual(action.call_args.args[0:2], ('install', '/manual Steam Library'))
        self.assertFalse(action.call_args.args[4])
        self.assertIn('Patch installed.', self.window.log.toPlainText())
        self.assertIn('ready to play', self.window.feedback_title.text())
        self.assertTrue(self.window.feedback.isVisible())

    def test_status_uses_green_or_red_feedback(self):
        good = 'Settings check: OK\nSteam launch hook: OK'
        bad = 'Settings check: AMD64 override missing\nSteam launch hook: MISSING'
        with patch.object(core, 'run_action', return_value=good):
            self.window.check.click()
            self.wait_finished()
        self.assertIn('Everything looks ready', self.window.feedback_title.text())
        self.assertIn('#278c67', self.window.feedback.styleSheet())
        self.assertIn('#278c67', self.window.check.styleSheet())
        with patch.object(core, 'run_action', return_value=bad):
            self.window.check.click()
            self.wait_finished()
        self.assertIn('Patch needs attention', self.window.feedback_title.text())
        self.assertIn('#b4494e', self.window.feedback.styleSheet())
        self.assertIn('#b4494e', self.window.check.styleSheet())

    def test_failure_leaves_window_available_for_retry(self):
        with patch.object(core, 'run_action', side_effect=RuntimeError('Choose another folder')):
            self.window.patch.click()
            self.wait_finished()
        self.assertIn('ERROR: Choose another folder', self.window.log.toPlainText())
        self.assertIn('Patch could not be applied', self.window.feedback_title.text())
        self.assertTrue(self.window.browse.isEnabled())
        self.assertTrue(self.window.skip_launcher.isEnabled())

    def test_detect_preserves_manual_selection(self):
        self.window.path.setEditText('/my/manual/path')
        with patch.object(core, 'libraries', return_value=[]):
            self.window.scan()
            self.wait_finished()
        self.assertEqual(self.window.path.currentText(), '/my/manual/path')
