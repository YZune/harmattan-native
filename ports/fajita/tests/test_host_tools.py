"""Host tooling can be tested without compilers, private inputs or a phone."""
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[3] / 'scripts'


def script(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


host = script('check-host')
doctor = script('doctor')


class PublicRunnerTests(unittest.TestCase):
    def test_only_the_named_media_skips_with_original_reasons_pass(self):
        def skip(name, reason):
            return SimpleNamespace(id=lambda: name), reason

        expected = [skip(*pair) for pair in host.MEDIA_SKIPS.elements()]
        self.assertEqual(len(expected), 13)
        self.assertEqual(len({test.id() for test, _ in expected}), len(expected))
        result = unittest.TestResult()
        self.enterContext(patch('sys.stdout', new=io.StringIO()))
        self.enterContext(patch('sys.stderr', new=io.StringIO()))
        result.skipped = list(reversed(expected))
        self.assertTrue(host.public_result(result))
        synthetic = skip('test_pr13_layer.Overlay.test_pack_trimmed_round_trip_with_e2fsprogs',
                         'e2fsprogs not installed')
        for changed in (expected[1:], expected + expected[:1], expected + [synthetic],
                        [skip('renamed', expected[0][1])] + expected[1:],
                        [skip(expected[0][0].id(), 'different')] + expected[1:]):
            result.skipped = changed
            self.assertFalse(host.public_result(result))
        result.skipped = expected
        result.failures.append((self, 'failure'))
        self.assertFalse(host.public_result(result))

    def test_media_configuration_removed_before_discovery(self):
        variables = {'HARMATTAN_DEBUGFS': 'unused', 'HARMATTAN_TEST_ROOTFS': 'unused'}

        def discover(*args, **kwargs):
            self.assertFalse(variables.keys() & os.environ.keys())
            return unittest.TestSuite()

        with patch.dict(os.environ, variables), patch.object(unittest.defaultTestLoader, 'discover', discover), \
                patch.object(unittest, 'TextTestRunner'), patch.object(host, 'public_result', return_value=False):
            self.assertEqual(host.main(), 1)


class DoctorTests(unittest.TestCase):
    def test_build_checks_report_missing_prerequisites_by_scope_without_paths(self):
        with tempfile.TemporaryDirectory() as empty:
            env = {'PATH': empty, 'HOME': empty, 'LINUX_INPUTS': empty, 'GNUMAKE': empty,
                   'LLVM_BIN': empty, 'HARMATTAN_DEBUGFS': empty, 'LZO_LIBRARY': empty}
            for scope, expected in (
                    ('kernel', ('GNUMAKE', 'LLVM_BIN')),
                    ('desktop', ('HARMATTAN_DEBUGFS', 'LZO_LIBRARY', 'GLSLANG_VALIDATOR', 'meson')),
                    ('x11', ('Xvfb', 'pkg-config', 'xtst', 'xcb', 'x11-xcb'))):
                with self.subTest(scope=scope):
                    run = subprocess.run([sys.executable, '-B', SCRIPTS / 'doctor.py', scope],
                                         env=env, capture_output=True, text=True)
                    self.assertEqual(run.returncode, 1, run.stderr)
                    self.assertNotIn(empty, run.stdout + run.stderr)
                    self.assertNotIn('HARMATTAN_TEST_ROOTFS', run.stdout)
                    self.assertNotIn('compression.zstd', run.stdout)
                    for name in expected:
                        self.assertIn('[missing or incompatible] ' + name, run.stdout)

    def test_quick_needs_git_and_does_not_print_configured_paths(self):
        with tempfile.TemporaryDirectory() as empty:
            run = subprocess.run([sys.executable, '-B', SCRIPTS / 'doctor.py', 'quick'],
                                 env=os.environ | {'PATH': empty, 'HARMATTAN_TEST_ROOTFS': empty},
                                 capture_output=True, text=True)
        self.assertEqual(run.returncode, 1)
        self.assertIn('[missing or incompatible] Git', run.stdout)
        self.assertNotIn(empty, run.stdout + run.stderr)
        self.assertNotIn('Rust', run.stdout)

    def test_media_requires_a_regular_file_with_the_locked_digest(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'sample'
            expected = doctor.hashlib.sha256(b'original').hexdigest()
            self.assertFalse(doctor.original_matches(path.parent, expected))
            self.assertFalse(doctor.original_matches(path, expected))
            path.write_bytes(b'original')
            self.assertTrue(doctor.original_matches(path, expected))
            path.write_bytes(b'different')
            self.assertFalse(doctor.original_matches(path, expected))

    def test_rust_target_directory_alone_is_insufficient(self):
        with tempfile.TemporaryDirectory() as root, patch.object(doctor, 'output', return_value=root) as query:
            self.assertFalse(doctor.rust_std('rustc', 'test-target'))
            query.assert_called_once_with('rustc', '--edition=2024', '--print', 'target-libdir',
                                          '--target', 'test-target')
            (Path(root) / 'libstd-sample.rlib').touch()
            self.assertTrue(doctor.rust_std('rustc'))
        with patch.object(doctor, 'output', return_value=None):
            self.assertFalse(doctor.rust_std('rustc'))
