"""The fast check must surface skips and failures and check the index last."""
from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import re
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
        # Exercise the complete schedule on a single worker without invoking a host memory probe.
        self.enterContext(patch.object(checks.host_resources, 'detect',
                                       return_value=checks.host_resources.Host(1, 4 << 30)))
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
            self.assertCountEqual(completed, ['gles', 'egl', 'scanout', *expected])
            self.assertEqual(len(completed), len(set(completed)))

        self.run_process.side_effect = index
        with patch.object(checks, 'host', host), patch.object(checks, 'target', completed.append):
            checks.main(['--extended', '--index'])
        self.run_process.assert_called_once()

    def test_egl_checks_only_arm32_ownership_and_adapters(self):
        completed = []
        def host(label, *names):
            completed.extend(names)
        with patch.object(checks, 'host', host), patch.object(checks, 'target', completed.append):
            checks.main(['--egl'])
            for option in ('--extended', '--scanout', '--touch', '--plan-739'):
                with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    checks.main(['--egl', option])
        self.assertCountEqual(completed, ['egl', 'test_egl_objects.EglObjects.test_rust_model',
                                          'test_egl_objects.EglObjects.test_client_abi',
                                          'test_build_cache', 'test_appgles'])
        self.run_process.assert_not_called()

    def test_scanout_checks_pixels_governor_queue_and_trace(self):
        completed = []
        def host(label, *names):
            completed.extend(names)
        with patch.object(checks, 'host', host), patch.object(checks, 'target', completed.append):
            checks.main(['--scanout'])
        self.assertCountEqual(completed, ['scanout', 'test_replay_trace', 'test_bilinear',
                                          'test_port.SourceOnly.test_governor_abi',
                                          'test_port.SourceOnly.test_scanout_model',
                                          'test_port.SourceOnly.test_scanout_pages', 'test_port.SourceOnly.test_async_scanout',
                                          'test_port.SourceOnly.test_linux739_scanout'])
        self.run_process.assert_not_called()

    def test_touch_checks_the_bridge_and_both_input_sources_only(self):
        completed = []
        def host(label, *names):
            completed.extend(names)
        with patch.object(checks, 'host', host), patch.object(checks, 'target', completed.append):
            checks.main(['--touch'])
            for option in ('--extended', '--scanout', '--plan-739'):
                with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    checks.main(['--touch', option])
        self.assertCountEqual(completed, ['scanout', 'test_port.SourceOnly.test_touch_model',
                                          'test_port.SourceOnly.test_touch_abi',
                                          'test_companion.Companion.test_contact_reports'])
        self.run_process.assert_not_called()

    def test_scanout_accepts_captures_and_keeps_the_plan_separate(self):
        with patch.object(checks, 'target'), patch.object(checks, 'host'), patch.object(checks, 'replay') as replay:
            checks.main(['--scanout'])
            replay.assert_not_called()
            checks.main(['--scanout', 'a', 'b'])
            replay.assert_called_once_with([Path('a'), Path('b')])
            for option in ('--extended', '--plan-739'):
                with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    checks.main(['--scanout', option])
        self.run_process.assert_not_called()

    def test_parallel_motion_groups_cover_the_module_once(self):
        def cases(names):
            loader = unittest.TestLoader()
            suite = loader.loadTestsFromNames(names)
            self.assertFalse(loader.errors, loader.errors)

            def ids(items):
                for item in items:
                    if isinstance(item, unittest.TestSuite):
                        yield from ids(item)
                    else:
                        yield item.id()
            return list(ids(suite))

        motion = [name for group in checks.EXTENDED.values() for name in group
                  if name.split('.')[0] == 'test_motion']
        self.assertCountEqual(cases(motion), cases(['test_motion']))

    def test_replay_plan_lists_each_739_topic_once_and_four_desktops(self):
        import probe_groups
        import retail_ui

        out = io.StringIO()
        with redirect_stdout(out), patch.object(checks, 'target') as target:
            checks.main(['--plan-739'])
        target.assert_not_called()
        self.run_process.assert_not_called()
        self.assertIn('22 boots', out.getvalue())
        self.assertIn('Power', out.getvalue())
        topics = []
        for count, name, detail in re.findall(r'^(\d+) x --replay-739 (\w+)(.*)$', out.getvalue(), re.M):
            self.assertIn(name, retail_ui.REPLAY_739)
            members = probe_groups.members(name)
            self.assertEqual(detail, '' if len(members) == 1 else ' (' + ', '.join(members) + ')')
            topics.extend(members * int(count))
        separate = {*probe_groups.OFFLINE_ICD, 'angrybirds', 'terminal', 'camera', 'media', 'local_actions'}
        self.assertTrue(separate.isdisjoint(topics))
        cases = [k for k in retail_ui.REPLAY_739 if k not in probe_groups.GROUPS and k not in separate]
        self.assertCountEqual(topics, cases + ['desktop'] * 3)

    def test_targeted_preview_uses_the_batch_selection_without_running(self):
        with redirect_stdout(io.StringIO()) as out:
            checks.main(['--plan-739', 'targeted', '--impact', 'mapper', '--cases', 'history'])
        self.assertEqual(re.findall(r'--replay-739 (\w+)', out.getvalue()), ['desktop', 'apps', 'history'])
        self.assertIn('694 s', out.getvalue())
        self.assertIn('OverlayFS', out.getvalue())
        self.assertIn('L4 pending', out.getvalue())
        with redirect_stdout(io.StringIO()) as out:
            checks.main(['--plan-739', 'targeted', '--cases', 'angrybirds'])
        self.assertIn('configured Upstart through INIT_DONE: angrybirds', out.getvalue())
        self.assertIn('OverlayFS', out.getvalue())
        self.assertNotIn('isolated', out.getvalue().lower())
        with redirect_stderr(io.StringIO()):
            for args in (['--cases', 'motion'], ['--plan-739', 'targeted'],
                         ['--plan-739', 'full', '--impact', 'player']):
                with self.assertRaises(SystemExit):
                    checks.main(args)
        self.run_process.assert_not_called()

    def test_development_plans_are_prefixes(self):
        full = checks.replay_cases()
        self.assertEqual(full[:4], ('appgl', 'motion', 'raster', 'retina'))
        self.assertEqual(full[full.index('desktop'):][:4], ('desktop',)*4)
        for stage, n in [('quick', 2), ('graphics', 4)]:
            self.assertEqual(checks.replay_cases(stage), full[:n])
            with redirect_stdout(io.StringIO()) as out:
                checks.main(['--plan-739', stage])
            self.assertIn('Development feedback only', out.getvalue())
            self.assertEqual(out.getvalue().count('--replay-739'), n)
        self.run_process.assert_not_called()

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
