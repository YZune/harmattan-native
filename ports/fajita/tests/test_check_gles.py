"""The fast check must surface skips and failures and check the index last."""
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_gles as checks


class CheckGles(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(patch.object(checks.os, 'umask'))
        self.run_process = self.enterContext(patch.object(checks.subprocess, 'run'))

    def test_extended_checks_each_group_once_before_index(self):
        completed = []
        def host(label, *names):
            completed.extend(names)
        def index(command, *, check):
            self.assertTrue(check)
            self.assertEqual(command[-1], '--index')
            self.assertEqual(command[-2].name, 'check-public-tree.py')
            expected = [n for group in (checks.QUICK, checks.EXTENDED)
                        for names in group.values() for n in names]
            self.assertCountEqual(completed, ['target', *expected])
            self.assertEqual(len(completed), len(set(completed)))

        self.run_process.side_effect = index
        with patch.object(checks, 'host', host), patch.object(checks, 'target', lambda: completed.append('target')):
            checks.main(['--extended', '--index'])
        self.run_process.assert_called_once()

    def test_failed_target_stops_before_index(self):
        with patch.object(checks, 'target', side_effect=ValueError('cross compile')), \
                patch.object(checks, 'host'), self.assertRaisesRegex(ValueError, 'cross compile'):
            checks.main(['--index'])
        self.run_process.assert_not_called()

    def test_report_skips_and_propagate_failure(self):
        self.run_process.return_value = subprocess.CompletedProcess([], 0, 'simulated device\n',
                                                                   'Ran 3 tests\nOK (skipped=1)\n')
        self.assertEqual(checks.host('Group', 'example'), 'Group  Ran 3 tests  OK (skipped=1)')
        self.run_process.return_value = subprocess.CompletedProcess([], 1, 'failed case\n', 'assertion')
        with self.assertRaisesRegex(ValueError, 'Group failed\nfailed case\nassertion'):
            checks.host('Group', 'example')

    def test_bundled_lld_is_local_to_cache_tests(self):
        path = os.environ['PATH']
        lib = Path(__file__).resolve().parent/'toolchain/lib'
        self.run_process.return_value = subprocess.CompletedProcess([], 0, '', 'OK')
        with patch.object(checks.shutil, 'which', side_effect=[None, 'lld', 'system-lld']), \
                patch.object(checks.toolchain, 'rustc', return_value='rustc'), \
                patch.object(checks.subprocess, 'check_output', return_value=str(lib)) as lookup:
            checks.host('Cache', 'test_build_cache')
            self.assertEqual(self.run_process.call_args.kwargs['env']['PATH'],
                             path + os.pathsep + str(lib.parent/'bin/gcc-ld'))
            checks.host('Other', 'example')
            self.assertEqual(self.run_process.call_args.kwargs['env']['PATH'], path)
            checks.host('Cache', 'test_build_cache')
            self.assertEqual(self.run_process.call_args.kwargs['env']['PATH'], path)
            lookup.assert_called_once()
        self.assertEqual(os.environ['PATH'], path)
