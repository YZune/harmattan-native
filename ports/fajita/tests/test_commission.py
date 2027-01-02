"""Host-only checks of operation separation, restore order and GPT updates."""
import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import struct
import unittest
from unittest import mock

SRC = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SRC), str(SRC/'tests')]
import commission
from image import Tree, sha
import linux739
import paired_boot
import rescue
import rom
from test_boot_gpt import disk
import verify


class Commission(unittest.TestCase):
    def setUp(self):
        self.base = {k: sha(k.encode()) for k in commission.HASHES} | dict(length=rom.BANK_SIZE+4096, flags=63, action='rehearse')

    def test_only_unpowered_resident_rehearsals_qualify(self):
        offline = dict(boot_a_spare=1, original_files=1, wifi_included=False, wifi_scan=False, ipv4_lease=False)
        station = offline | dict(wifi_included=True, resident_wlan_idle=True)
        self.assertRaises(ValueError, commission.check_rehearsal, offline)
        commission.check_rehearsal(station)
        for bad in (offline | dict(wifi_included=True), offline | dict(resident_wlan_idle=True),
                    station | dict(ipv4_lease=True), station | dict(wifi_scan=True),
                    station | dict(resident_wlan_idle=False), station | dict(original_files=0)):
            self.assertRaises(ValueError, commission.check_rehearsal, bad)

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
                    dict(new_system='A'*64), dict(length=8191), dict(length=rom.BANK_SIZE)):
            with self.assertRaises(ValueError):
                commission.encode(self.base | bad)
        self.assertEqual(commission.compile_flags(self.base)[0], '-DINSTALL_STAGE=1')
        self.assertEqual(commission.compile_flags(self.base | dict(action='accept-a'))[0], '-DINSTALL_STAGE=4')

    def test_reuse_only_allows_rehearsal_and_boot_with_two_exact_matches(self):
        plan = self.base | dict(bank=2, flags=127, reuse_system=True,
                                new_system=self.base['old_system'], new_prefix=self.base['old_prefix'])
        for action in commission.ACTIONS:
            step = plan | dict(action=action)
            if action in ('rehearse', 'boot', 'restore-boot'):
                self.assertEqual(len(commission.encode(step)), 464)
                self.assertIn('-DREUSE_SYSTEM', commission.compile_flags(step))
            else:
                self.assertRaises(ValueError, commission.encode, step)
        for invalid in (dict(reuse_system=1), dict(new_boot=plan['old_boot']),
                        dict(new_prefix=self.base['new_prefix']), dict(new_system=self.base['new_system']),
                        dict(new_boot=plan['table']), dict(old_prefix=plan['table'], new_prefix=plan['table'])):
            self.assertRaises(ValueError, commission.encode, plan | invalid)
        self.assertRaises(ValueError, commission.encode, plan | dict(flags=63))
        self.assertRaises(ValueError, commission.encode, {k:v for k,v in plan.items() if k != 'reuse_system'})
        self.assertRaises(ValueError, commission.encode, {k:v for k,v in plan.items() if k != 'bank'} | dict(flags=63))

    def test_reuse_requires_rehearsal_and_observed_trial_without_system_receipt(self):
        import desktop_boot
        plan = self.base | dict(action='boot', bank=2, flags=127, reuse_system=True,
                                new_system=self.base['old_system'], new_prefix=self.base['old_prefix'])
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder/'manifest.json').write_text('{}')
            with mock.patch.object(commission, 'check_step') as step, \
                    mock.patch.object(desktop_boot, 'check_payload'), \
                    mock.patch.object(desktop_boot, 'check_return') as returned:
                self.assertEqual(desktop_boot.previous(folder, 'trial', {}, plan, {}), rescue.RESIDENT)
                step.assert_called_once_with(folder/'rehearse', 'rehearse', plan, {}, expected={})
                step.reset_mock()
                commission.check_history(folder, plan, {}, folder)
                step.assert_called_once_with(folder/'rehearse', 'rehearse', plan, {}, expected={})
                returned.assert_called_once_with(folder, 'trial', {}, plan, {})
                returned.side_effect = ValueError('missing trial')
                with self.assertRaisesRegex(ValueError, 'missing trial'):
                    commission.check_history(folder, plan, {}, folder)
                (folder/'system').mkdir()
                with self.assertRaisesRegex(ValueError, 'unexpected system'):
                    desktop_boot.previous(folder, 'trial', {}, plan, {})
                with self.assertRaisesRegex(ValueError, 'unexpected system'):
                    commission.check_history(folder, plan, {}, folder)

    def test_upgrade_plan_binds_one_bank_without_slot_changes(self):
        for bank in rom.OVERLAY_BANKS:
            plan = self.base | dict(bank=bank, flags=127)
            for action in commission.ACTIONS:
                if action == 'accept-a':
                    with self.assertRaises(ValueError):
                        commission.encode(plan | dict(action=action))
                    continue
                step = plan | dict(action=action)
                blob = commission.encode(step)
                self.assertEqual(len(blob), 464)
                self.assertEqual(blob[-5:], bytes([127, bank, 0, 0, 0]))
                self.assertIn('-DUPGRADE_BANK='+str(bank), commission.compile_flags(step))
                self.assertEqual(commission.expected_ab(step), rescue.RESIDENT)
                self.assertEqual(commission.expected_ab(step, after=True), rescue.RESIDENT)
            for bad in (dict(flags=63), dict(flags=119), dict(bank=0), dict(bank=1), dict(bank=True), dict(bank=-1)):
                with self.assertRaises(ValueError):
                    commission.encode(plan | bad)
        with self.assertRaises(ValueError):
            commission.encode(self.base | dict(flags=127))

    def test_only_bounded_retail_upgrades_can_use_the_larger_banks(self):
        for bank, mib in ((0, 0), (2, 256), (3, 896)):
            offset, capacity = rom.bank_layout(bank)
            self.assertEqual((offset, capacity), (mib << 20, 640 << 20))
            self.assertLessEqual(offset + capacity, rom.CAPACITY)
        for bank in rom.OVERLAY_BANKS:
            plan = self.base | dict(bank=bank, flags=127, length=rom.OVERLAY_SIZE)
            self.assertEqual(commission.expected_ab(plan), rescue.RESIDENT)
            for bad in (dict(bank=True), dict(bank=4), dict(bank=1), dict(action='accept-a'),
                        dict(flags=63), dict(length=rom.BANK_SIZE), dict(length=rom.OVERLAY_SIZE+4096)):
                self.assertRaises(ValueError, commission.encode, plan | bad)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(rom, 'BANK_SIZE', 1 << 20), \
                mock.patch.object(rom, 'OVERLAY_SIZE', 2 << 20):
            path = Path(tmp)/rom.NAME
            original = b''.join(bytes([n]) * (1 << 20) for n in range(7))
            path.write_bytes(original)
            data = b'Z' * ((1 << 20) + 4096)
            for bank in rom.OVERLAY_BANKS:
                base, _ = rom.bank_layout(bank)
                pin = commission.hash_with_prefix(path, data, bank)
                self.assertEqual(pin, sha(original[:base]+data+original[base+len(data):]))
                step = self.base | dict(bank=bank, flags=127, length=len(data), action='restore-system')
                items = list(commission.data_for(step, None, Path(tmp)))
                self.assertEqual(items, [(original[base:base+len(data)], step['old_prefix'])])

    def test_native_retail_extents(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'extent'
            for bank in rom.OVERLAY_BANKS:
                subprocess.run([os.getenv('CC', 'cc'), '-std=c11', '-Wall', '-Wextra', '-Werror',
                                f'-DUPGRADE_BANK={bank}', SRC/'tests/slot_plan.c', '-o', exe], check=True)
                subprocess.run([exe], check=True)

    def test_upgrade_preserves_the_live_bank_and_tail(self):
        from tools.host import retail_layer
        import pr13_layer
        size = 32768
        table = retail_layer.RECORD.pack(size, bytes(32), bytes(32))
        self.enterContext(mock.patch.dict(pr13_layer.TRIMMED, raw_bytes=retail_layer.PAGE))
        self.enterContext(mock.patch.object(retail_layer, 'inspect', return_value=(table, None)))
        self.enterContext(mock.patch.object(rescue, 'original_table_digest', side_effect=lambda data: self.base['table']))
        self.enterContext(mock.patch.object(rom, 'OVERLAY_SIZE', 5*size))
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(rom, 'BANK_SIZE', size), \
                mock.patch.object(rom, 'BOOT_CAPACITY', 8192):
            root = Path(tmp)
            backup = root/'backup'
            backup.mkdir()
            old = b'old payload'
            envelope = rom.wrap(old, dict(bytes=len(old), sha256=sha(old)))
            envelope += bytes(size + 4096)
            system = rom.wrap(b'new', dict(bytes=3, sha256=sha(b'new')))
            system += bytes(size + 4096)
            (root/'boot.img').write_bytes(b'ANDROID!'.ljust(4096, b'\0'))
            (root/rom.NAME).write_bytes(system)
            header = (b'ANDROID!'+struct.pack('<III', 4, 32768, 4)).ljust(48, b'\0')
            (backup/'boot_a.img').write_bytes(header + bytes(16))
            tree = Tree()
            tree.file('init', b'CLOCK source=seed')
            tree.file('etc/hardware.list', f'{sha(old)} {len(old)} {len(old)}\n'.encode())
            tree.file(pr13_layer.PLAN, table)
            (backup/'boot.gpt').write_bytes(b'original')
            verified = {'boot.gpt':self.base['table'], 'boot_a.img':self.base['old_boot'], rom.NAME:self.base['old_system']}
            ext = bytearray(13*size)
            ext[1080:1082] = b'\x53\xef'
            (backup/rom.NAME).write_bytes(ext)
            initial = commission.derive(root, backup, verified, action='system', flags=63)
            self.assertNotIn('bank', initial)
            self.assertEqual(initial['new_system'], sha(system+ext[len(system):]))
            for old_bank, bank in ((0, 3), (2, 3), (3, 2)):
                old_base = rom.bank_layout(old_bank)[0]
                base = rom.bank_layout(bank)[0]
                previous = self.base | dict(action='boot', length=len(envelope), new_prefix=sha(envelope))
                if old_bank:
                    previous.update(flags=127, bank=old_bank)
                original = bytearray(b'a' * (13*size) + b'after both banks')
                original[old_base:old_base+len(envelope)] = envelope
                (backup/rom.NAME).write_bytes(original)
                previous['new_system'] = sha(original)
                verified = {'boot.gpt':previous['table'], 'boot_a.img':previous['new_boot'],
                            rom.NAME:previous['new_system']}
                tree.rows.pop('bin/load-pack', None)
                tree.file('bin/load-pack', b'HARMATTAN-6T/1 androidboot.slot_suffix=' +
                          f'ROM bank={old_bank}\n'.encode())
                with mock.patch('image.verified_tree', return_value=tree):
                    args = dict(action='rehearse', flags=127, previous=previous, bank=bank)
                    plan = commission.derive(root, backup, verified, **args)
                    expected = original[:base]+system+original[base+len(system):]
                    self.assertEqual(plan['new_system'], sha(expected))
                    # The RAM trial sees the previous boot partition. It
                    # must never satisfy the candidate's installed-data gate.
                    run_id = 'HT6ABCDEF0123'
                    tag = run_id.encode().ljust(16, b'\0')
                    boot = (root/'boot.img').read_bytes()
                    tagged = boot[:48] + tag + boot[64:]
                    (root/'boot.img').write_bytes(tagged)
                    with self.assertRaisesRegex(ValueError, 'boot tag'):
                        commission.derive(root, backup, verified, **args)
                    data_plan = commission.derive(root, backup, verified, data_id=run_id, **args)
                    self.assertEqual(data_plan['new_boot'], sha(tagged.ljust(8192, b'\0')))
                    self.assertNotIn('reuse_system', data_plan)
                    (backup/rom.NAME).write_bytes(expected)
                    matched = args | dict(previous=previous | dict(new_system=sha(expected)))
                    both = verified | {rom.NAME:sha(expected)}
                    reuse = commission.derive(root, backup, both, data_id=run_id, **matched)
                    self.assertIs(reuse['reuse_system'], True)
                    self.assertEqual(reuse['new_system'], reuse['old_system'])
                    self.assertEqual([p for p, _ in commission.data_for(reuse, root, backup)][:2],
                                     [system, system])
                    for action in ('system', 'restore-system'):
                        with self.assertRaisesRegex(ValueError, 'read-only'):
                            commission.derive(root, backup, both, data_id=run_id, **(matched | dict(action=action)))
                    (backup/rom.NAME).write_bytes(original)
                    (backup/'boot_a.img').write_bytes(header + tag)
                    with self.assertRaisesRegex(ValueError, 'trial'):
                        commission.derive(root, backup, verified, data_id=run_id, **args)
                    (backup/'boot_a.img').write_bytes(header + bytes(16))
                    (root/'boot.img').write_bytes(boot)
                    payload = list(commission.data_for(plan, root, backup))
                    self.assertEqual(payload[1][0], original[base:base+len(system)])
                    self.assertEqual([sha(data) for data, _ in payload[:2]], [pin for _, pin in payload[:2]])
                    for bad in (dict(bank=5-bank), dict(bank=0), dict(bank=1), dict(flags=63), dict(action='accept-a'),
                                dict(previous=previous | dict(new_boot=sha(b'other'))),
                                dict(previous=previous | dict(new_system=sha(b'changed'))),
                                dict(previous=previous | dict(table=sha(b'other gpt'))),
                                dict(previous=previous | dict(new_prefix=sha(b'wrong bank')))):
                        with self.assertRaises(ValueError):
                            commission.derive(root, backup, verified, **(args | bad))
                    tree.rows.pop('bin/load-pack')
                    tree.file('bin/load-pack', b'HARMATTAN-6T/1 androidboot.slot_suffix=' +
                              f'ROM bank={bank}\n'.encode())
                    with self.assertRaisesRegex(ValueError, 'loader'):
                        commission.derive(root, backup, verified, **args)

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
        expected = dict(kernel_release=linux739.RELEASE, kernel_sha256='a'*64,
                        dtb_sha256='b'*64)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            history = root/'history'
            history.mkdir()
            candidate = root/'candidate'
            candidate.mkdir()
            (candidate/'manifest.json').write_text(json.dumps(expected))
            with mock.patch.object(commission, 'check_step') as step:
                commission.check_history(history, plan, {}, candidate)
                step.assert_called_once_with(history/'system', 'system', plan, {},
                                             expected=expected)
                step.reset_mock()
                (history/'boot').mkdir()
                commission.check_history(history, plan, {}, candidate)
                self.assertEqual(
                    [(args.args[1], args.kwargs['expected']) for args in step.call_args_list],
                    [('system', expected), ('boot', expected), ('restore-boot', expected)])
                calls = []

                def side_effect(folder, action, plan_, profile, *, expected):
                    calls.append((action, expected))
                    return (folder/'receipt.json').read_bytes()

                step.side_effect = side_effect
                for name in ('system', 'boot'):
                    (history/name).mkdir(exist_ok=True)
                    (history/name/'receipt.json').touch()
                with self.assertRaises(FileNotFoundError):
                    commission.check_history(history, plan, {}, candidate)
                self.assertEqual(calls, [('system', expected), ('boot', expected),
                                         ('restore-boot', expected)])
            empty = root/'empty'
            empty.mkdir()
            with mock.patch.object(commission, 'check_step') as step:
                with self.assertRaises(FileNotFoundError):
                    commission.check_history(history, plan, {}, empty)
                step.assert_not_called()

    def test_check_step_rejects_wrong_candidate_kernel(self):
        plan = self.base | dict(action='boot')
        expected = dict(kernel_release=linux739.RELEASE, kernel_sha256='a'*64,
                        dtb_sha256='b'*64)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            build = folder/'build'
            build.mkdir()
            (folder/'receipt.json').write_text(json.dumps(dict(build=str(build))))
            with mock.patch.object(verify, 'check_build',
                                   return_value=expected | dict(kernel_sha256='c'*64)):
                with self.assertRaisesRegex(ValueError, 'kernel differs'):
                    commission.check_step(folder, 'boot', plan, {}, expected=expected)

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
                if tries == 7:
                    first = before[4096:8192]+before[10*4096:]+before[2*4096:5*4096]
                    self.assertEqual(rescue.original_table_digest(receipt), sha(first))
                else:
                    with self.assertRaises(ValueError):
                        rescue.original_table_digest(receipt)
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
