"""Host-only checks of operation separation, restore order and GPT updates."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SRC = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SRC), str(SRC/'tests')]
import commission
from image import sha
import paired_boot
import rescue
from test_boot_gpt import disk


class Commission(unittest.TestCase):
    def setUp(self):
        self.base = {k: sha(k.encode()) for k in commission.HASHES} | dict(length=40960, flags=63, action='rehearse')

    def test_action_and_profile(self):
        for action in commission.ACTIONS:
            plan = self.base | dict(action=action)
            self.assertEqual(len(commission.encode(plan)), 460)
            self.assertEqual(commission.expected_ab(plan), rescue.INITIAL)
            after = commission.expected_ab(plan, after=True)
            self.assertEqual(after['slot-successful:a'], 'yes' if action == 'accept-a' else 'no')
            self.assertEqual(after['slot-successful:b'], 'no')
            self.assertEqual(after['current-slot'], 'a')
            if action not in ('rehearse', 'system', 'boot'):
                self.assertEqual(commission.expected_ab(plan | dict(flags=55))['slot-retry-count:a'], '6')
            else:
                with self.assertRaises(ValueError):
                    commission.encode(plan | dict(flags=55))
        for bad in (dict(flags=127, action='accept-a'), dict(flags=191), dict(flags=7), dict(flags=58),
                    dict(action='unlock'), dict(target='userdata'), dict(new_boot=self.base['old_boot']),
                    dict(new_system='A'*64), dict(length=8191), dict(length=128 << 20)):
            with self.assertRaises(ValueError):
                commission.encode(self.base | bad)
        self.assertEqual(commission.compile_flags(self.base)[0], '-DINSTALL_STAGE=1')
        self.assertEqual(commission.compile_flags(self.base | dict(action='accept-a'))[0], '-DINSTALL_STAGE=4')

    def test_prepare_is_distinct_from_execution_and_acceptance(self):
        for action in commission.ACTIONS:
            for execute in (False, True):
                for trial in (False, True):
                    for desktop in (False, True):
                        args = action, execute, trial, desktop
                        if (trial == (execute and action == 'boot') and desktop == (action == 'accept-a')):
                            commission.check_intent(*args)
                        else:
                            with self.assertRaises(ValueError):
                                commission.check_intent(*args)

    def test_restore_system_after_boot_requires_restored_boot(self):
        plan = self.base | dict(action='restore-system')
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(commission, 'check_step') as step:
            history = Path(tmp)
            commission.check_history(history, plan, {}, Path('unused'))
            step.assert_called_once_with(history/'system', 'system', plan, {})
            step.reset_mock()
            (history/'boot').mkdir()
            commission.check_history(history, plan, {}, Path('unused'))
            self.assertEqual([args.args[1] for args in step.call_args_list],
                             ['system', 'boot', 'restore-boot'])
            step.side_effect = lambda folder, *_: (folder/'receipt.json').read_bytes()
            for name in ('system', 'boot'):
                (history/name).mkdir(exist_ok=True)
                (history/name/'receipt.json').touch()
            with self.assertRaises(FileNotFoundError):
                commission.check_history(history, plan, {}, Path('unused'))

    def test_generic_launcher_cannot_request_maintenance(self):
        phone = object.__new__(paired_boot.PairedPhone)
        phone.sent = False
        with self.assertRaisesRegex(ValueError, 'commission.py'):
            phone.boot_once(Path('unused'), dict(maintenance={}), panel_out=Path('unused'))

    def test_slot_update_exact_byte_diff(self):
        def sectors(file):
            file.seek(0)
            head = file.read(6*4096)
            file.seek(-5*4096, 2)
            return head + file.read(5*4096)

        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'slot'
            subprocess.run([os.getenv('CC', 'cc'), '-std=c11', '-Wall', '-Wextra', '-Werror',
                            SRC/'tests/slot_plan.c', '-o', exe], check=True)
            for tries in (1, 4, 6, 7):
                attr = 7 | tries << 3
                with (Path(tmp)/'sample').open('w+b', buffering=0) as f:
                    disk(f, 4096, n=96, slots=(10, 38), attributes=(attr, 58))
                    before = sectors(f)
                    subprocess.run([exe, f.name], check=True)
                    after = sectors(f)
                delta = {i for i, (x, y) in enumerate(zip(before, after, strict=True)) if x != y}
                crc = {h*4096+c+j for h in (1, 10) for c in (16, 88) for j in range(4)}
                slots = {start*4096+128*10+54 for start in (2, 6)}
                self.assertEqual(delta-crc, slots)
                for offset in slots:
                    self.assertEqual(before[offset] ^ after[offset], 64)
                self.assertEqual(after[2*4096:5*4096], after[6*4096:9*4096])
                receipt = after[4096:8192]+after[10*4096:]+after[2*4096:5*4096]
                self.assertEqual(rescue.boot_table(receipt, expected_a=attr | 64)['boot_a'], 10)
                with self.assertRaises(ValueError):
                    rescue.boot_table(receipt)

    def test_restore_bytes_and_unchanged_suffix(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            original = b'old'*4096
            (p/'original').write_bytes(original)
            self.assertEqual(commission.hash_with_prefix(p/'original', b'new'*19), sha(b'new'*19+original[57:]))
            (p/'system_b.img').write_bytes(original)
            payload = list(commission.data_for(self.base | dict(action='restore-system', length=4096), p, p))
            self.assertEqual(payload, [(original[:4096], self.base['old_prefix'])])
            self.assertEqual(list(commission.data_for(self.base | dict(action='accept-a'), p, p)), [])
