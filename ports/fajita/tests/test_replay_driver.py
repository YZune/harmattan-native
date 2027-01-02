"""Exercise the paired batch scheduler with synthetic tools and no phone."""
from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import acceptance
import replay_driver as driver
import retail_ui


class ReplayDriver(unittest.TestCase):
    def setUp(self):
        self.out = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(redirect_stderr(io.StringIO()))
        self.calls = []
        self.fail = None
        self.invoke = self.enterContext(patch.object(driver.subprocess, 'Popen', side_effect=self.tool))
        self.source = self.enterContext(patch.object(acceptance, 'candidate', return_value={'source': 'fixed'}))
        self.profile = self.enterContext(patch.object(driver, 'profile_for', return_value=dict(pr13_sha256='a'*64)))
        self.returned = self.enterContext(patch.object(driver.verify, 'check_paired_return'))
        self.phone = dict(model='oneplus,fajita', serial_sha256='f'*64, panel_usb_id='fixture',
                          ab={'current-slot': 'b'} | {key: ('4' if 'retry' in key else
                              'no' if 'unbootable' in key else 'yes') for key in driver.paired_boot.AB_KEYS[1:]})
        acceptance.record(self.out/'phone', self.phone)
        self.args = ['--paired-offline', '--phone', str(self.out/'phone'), '--fastboot', sys.executable]
        for key in driver.INPUTS:
            self.args.extend(['--'+key, str(self.out/key)])

    def batch(self, stage='targeted', **kw):
        plan = acceptance.plan(stage, **kw) | dict(candidate=self.source(), started=1)
        acceptance.record(self.out/'plan.json', plan)
        self.enterContext(patch.dict(os.environ, HARMATTAN_BATCH=str(self.out),
                                     HARMATTAN_CACHE=str(self.out/'cache'),
                                     HARMATTAN_PLAN_SHA256=acceptance.file_sha(self.out/'plan.json')))

    def tool(self, command, *, stdout, stderr):
        # Popen always goes through this double, including preflight and one-use boot.
        name, step, _ = Path(stdout.name).name.split('.')
        self.calls.append((name, step, command))
        proc = MagicMock()
        proc.__enter__.return_value = proc
        proc.wait.return_value = int(step == self.fail)
        proc.poll.return_value = None
        folder = self.out/name
        case = name.split('-', 1)[1]
        payload = driver.rom.NAME if case == 'power' else driver.hardware.NAME
        files = ('boot.img', 'manifest.json', payload)
        if case == 'power' or case in retail_ui.OVERLAY_REPLAYS:
            files += ('retail.z',)
        if step == 'build':
            folder.mkdir()
            for key in files:
                (folder/key).write_text('{}')
            acceptance.record(folder/'candidate.json', dict(candidate=self.source(), case=case,
                              manifest=acceptance.file_sha(folder/'manifest.json')))
        if step == 'cold':
            cold = self.out/'cold'/name
            cold.mkdir()
            acceptance.record(cold/'matched.json', acceptance.digests(folder, files))
        if step == 'paired':
            (folder/'status').mkdir()
            (folder/'status/request.json').touch()
        return proc

    def test_one_request_per_preflight_and_serial_lookahead_with_cold_comparison(self):
        self.batch(impact=['contacts'])
        driver.main([*self.args, '--pr13-layer', 'trim.z', '--overlay-module', 'overlay.ko'])
        self.assertEqual([(n, s) for n, s, _ in self.calls], [
            ('01-desktop', 'build'), ('01-desktop', 'verify'), ('01-desktop', 'preflight'),
            ('01-desktop', 'paired'), ('02-history', 'build'), ('02-history', 'verify'),
            ('01-desktop', 'cold'), ('02-history', 'preflight'), ('02-history', 'paired'),
            ('02-history', 'cold')])
        for name, step, command in self.calls:
            if step in ('build', 'cold'):
                self.assertIn('--offline', command)
                self.assertIn('--build-cache', command)
                self.assertEqual('--pr13-layer' in command, name == '01-desktop')
                self.assertEqual('--overlay-module' in command, name == '01-desktop')
                self.assertEqual('--compare-with' in command, step == 'cold')
            if step in ('paired', 'build', 'cold'):
                self.assertEqual(command[command.index('--replay-739')+1], name.split('-', 1)[1])
            self.assertEqual('--check-phone' in command, step == 'preflight')
            self.assertEqual('--boot' in command, step == 'paired')
            self.assertEqual('--ui-check-once' in command, step == 'paired')
        self.assertEqual(self.returned.call_count, 2)
        self.assertEqual(self.returned.call_args.kwargs['expected_ab'], self.phone['ab'])

    def test_game_only_batch_includes_the_layer_in_both_builds(self):
        self.batch(cases=['angrybirds'])
        driver.main([*self.args, '--pr13-layer', 'trim.z', '--overlay-module', 'overlay.ko'])
        commands = {step: cmd for _, step, cmd in self.calls}
        for step in ('build', 'cold'):
            self.assertTrue({'--pr13-layer', '--overlay-module', '--replay-739', 'angrybirds'} <= set(commands[step]))
        self.assertIn('--compare-with', commands['cold'])
        self.returned.assert_called_once()

    def test_running_batch_stops_before_pairing_another_root(self):
        self.batch(cases=['apps', 'angrybirds'])
        self.profile.side_effect = [dict(pr13_sha256='a'*64), dict(pr13_sha256='b'*64)]
        with self.assertRaisesRegex(ValueError, 'changed PR1.3 layer'):
            driver.main(self.args)
        self.assertEqual([n for n, s, _ in self.calls if s == 'preflight'], ['01-apps'])

    def test_power_is_a_separate_usb_rehearsal(self):
        self.batch('power')
        driver.main([*self.args, '--pr13-layer', 'trim.z', '--overlay-module', 'overlay.ko'])
        commands = {step: cmd for _, step, cmd in self.calls}
        self.assertIn('--require-hardware', commands['capture'])
        for step in ('build', 'cold'):
            self.assertTrue({'--offline', '--power-check', '--resident', '--rehearse-rom',
                             '--pr13-layer', '--overlay-module'} <= set(commands[step]))
            self.assertNotIn('--build-cache', commands[step])
        self.assertFalse(any('--replay-739' in cmd for cmd in commands.values()))

    def test_no_retry_after_paired_failure(self):
        self.batch(cases=['desktop', 'apps'])
        self.fail = 'paired'
        with self.assertRaisesRegex(ValueError, 'paired failed'):
            driver.main(self.args)
        self.assertEqual([n for n, s, _ in self.calls if s == 'paired'], ['01-desktop'])
        self.returned.assert_not_called()

    def test_no_next_device_request_after_failed_comparison(self):
        self.batch(cases=['motion', 'desktop'])
        self.fail = 'cold'
        with self.assertRaisesRegex(ValueError, 'cold failed'):
            driver.main(self.args)
        self.assertEqual([n for n, s, _ in self.calls if s == 'preflight'], ['01-motion'])

    def test_preflight_failure_does_not_consume_ticket(self):
        self.batch(cases=['motion'])
        self.fail = 'preflight'
        with self.assertRaisesRegex(ValueError, 'preflight failed'):
            driver.main(self.args)
        self.assertFalse(any('--boot' in cmd for _, _, cmd in self.calls))

    def test_changed_profile_after_preflight_stops_before_boot(self):
        self.batch(cases=['desktop'])

        def change(*args, **kwargs):
            proc = self.tool(*args, **kwargs)
            if self.calls[-1][1] == 'preflight':
                (self.out/'01-desktop/profile.json').write_text('{"changed":true}')
            return proc

        self.invoke.side_effect = change
        with self.assertRaisesRegex(ValueError, 'changed pairing profile'):
            driver.main(self.args)
        self.assertFalse(any('--boot' in cmd for _, _, cmd in self.calls))

    def test_refuse_missing_opt_in_or_changed_inputs_before_build(self):
        self.batch(impact=['session'])
        with self.assertRaises(SystemExit):
            driver.main(self.args[1:])
        self.source.return_value = {'source': 'edited'}
        with self.assertRaisesRegex(ValueError, 'candidate'):
            driver.main(self.args)
        with (self.out/'plan.json').open('a') as out:
            out.write(' ')
        with self.assertRaisesRegex(ValueError, 'changed batch plan'):
            driver.main(self.args)
        self.invoke.assert_not_called()
