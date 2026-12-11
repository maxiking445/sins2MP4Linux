import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from app_version import __version__

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('release_version', ROOT / 'scripts/release-version.py')
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


class ReleaseTests(unittest.TestCase):
    def test_initial_and_automatic_versions(self):
        self.assertEqual(release.choose('auto', [], '1.0.0'), '1.0.0')
        self.assertEqual(release.choose('auto', ['v1.0.0', 'v1.9.9', 'v1.10.2', 'unrelated'], '1.0.0'), '1.10.3')
        self.assertEqual(release.choose('auto', ['v1.0.0'], '2.0.0'), '2.0.0')

    def test_explicit_version_and_invalid_requests(self):
        self.assertEqual(release.choose('v2.0.0', ['v1.0.0']), '2.0.0')
        for value in ('1.0.0', '0.1.0', '01.2.3', '1.2.3; echo bad', 'latest'):
            with self.assertRaises(ValueError):
                release.choose(value, ['v1.0.0'])

    def test_version_setter_has_one_source_of_truth(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'scripts').mkdir()
            script = root / 'scripts/set-version.py'
            script.write_bytes((ROOT / 'scripts/set-version.py').read_bytes())
            target = root / 'app_version.py'
            target.write_bytes((ROOT / 'app_version.py').read_bytes())
            subprocess.run([sys.executable, str(script), '2.3.4'], check=True)
            self.assertIn('__version__ = "2.3.4"', target.read_text())
            result = subprocess.run([sys.executable, str(script), 'invalid'], capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('__version__ = "2.3.4"', target.read_text())

    def test_cli_version(self):
        result = subprocess.check_output([sys.executable, str(ROOT / 'sins2_fix.py'), '--version'], text=True)
        self.assertEqual(result.strip(), __version__)

    def test_deb_does_not_depend_on_python_installation(self):
        script = (ROOT / 'packaging/build-deb.sh').read_text()
        depends = next(line for line in script.splitlines() if line.startswith('Depends:'))
        self.assertNotIn('python', depends.lower())


if __name__ == '__main__':
    unittest.main()
