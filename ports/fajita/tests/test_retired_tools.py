"""The old 6.16.7 maintenance scripts must fail closed with a migration hint."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
RETIRED = (
    'build_panel.py', 'rebuild_module.py', 'panel_dev.py', 'transport_dev.py',
    'driver_update.py', 'live_update.py', 'live_benchmark.py', 'driver_benchmark.py',
    'hot_time.py', 'hot_modules.py',
)


class RetiredTools(unittest.TestCase):
    def test_retired_entry_points_fail_with_migration_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in RETIRED:
                with self.subTest(script=name):
                    result = subprocess.run(
                        [sys.executable, '-B', str(SRC/name)], cwd=tmp,
                        capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0, name)
                    self.assertIn('retired', result.stderr, name)
                    self.assertEqual(result.stdout, '', name)
                    self.assertEqual(list(Path(tmp).iterdir()), [], name)

    def test_retired_legacy_flags_cannot_compile_or_submit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases = {
                'build_panel.py': ['--trials', '--keep-kbuild', '--out', str(root/'out')],
                'rebuild_module.py': ['--kit', str(root/'kit'), '--target', 'cpu',
                                      '--out', str(root/'out')],
                'panel_dev.py': ['--kit', str(root/'kit'), '--out', str(root/'out')],
                'transport_dev.py': ['--target', 'touch', '--kit', str(root/'kit'),
                                     '--out', str(root/'out')],
                'live_update.py': [str(root/'build'), '--capture', str(root/'capture'),
                                   '--target', 'cpu'],
                'live_benchmark.py': [str(root/'build'), '--capture', str(root/'capture'),
                                      '--kit', str(root/'kit')],
                'driver_benchmark.py': [str(root/'build'), '--capture', str(root/'capture'),
                                        '--kit', str(root/'kit'), '--owner', str(root/'owner')],
                'hot_time.py': ['--base', str(root/'base'), '--touch-context', str(root/'sdk'),
                                '--out', str(root/'out')],
            }
            for name, args in cases.items():
                with self.subTest(script=name):
                    result = subprocess.run(
                        [sys.executable, '-B', str(SRC/name), *args], cwd=root,
                        capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0, name)
                    self.assertIn('retired', result.stderr, name)
                    self.assertEqual(list(root.iterdir()), [], name)
