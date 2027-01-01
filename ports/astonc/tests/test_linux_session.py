# SPDX-License-Identifier: GPL-2.0-only
"""Synthetic Linux host checks. No phone, USB device, sysfs or serial port needed."""
import contextlib
import errno
import fcntl
import io
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
import termios
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import desktop_report
import linux_session
import usb_identity

HEADER = 'List of devices attached\n'
PRIVATE = 'PRIVATE123456'
PHONE = f'{PRIVATE}\tdevice usb:1-1.2 product:PJE110 model:PJE110 device:OP5CF9L1 transport_id:4\n'
TAG = '0123456789abcdef'
SERIAL = 'ha3'+'a3'*8


class BrokenStream:
    def write(self, text):
        raise OSError('output stream is closed')

    def flush(self):
        raise OSError('output stream is closed')


def bootloader_data(slot='b'):
    data = dict(
        product='kalama', **{'is-userspace': 'no'}, unlocked='yes',
        **{'snapshot-update-status': 'none'}, **{'battery-soc-ok': 'yes'},
        **{'slot-count': '2', 'current-slot': slot, 'max-download-size': '805306368',
           'battery-voltage': '8478'},
    )
    if slot == 'b':
        data.update({'slot-successful:a': 'yes', 'slot-successful:b': 'yes',
                     'slot-unbootable:a': 'yes', 'slot-unbootable:b': 'no',
                     'slot-retry-count:a': '7', 'slot-retry-count:b': '6'})
    else:
        data.update({'slot-successful:a': 'yes', 'slot-successful:b': 'no',
                     'slot-unbootable:a': 'no', 'slot-unbootable:b': 'no',
                     'slot-retry-count:a': '7', 'slot-retry-count:b': '7'})
    sizes = dict(boot='C000000', init_boot='800000', vendor_boot='C000000',
                 dtbo='1800000', recovery='6400000', vbmeta='10000')
    for side in ('a', 'b'):
        for name, value in sizes.items():
            data[f'partition-size:{name}_{side}'] = '0x'+value
    slots = {key: value for key, value in data.items()
             if key == 'current-slot' or key.startswith('slot-')}
    return data, slots


class Parsing(unittest.TestCase):
    def test_uses_the_ace3_verifier(self):
        self.assertEqual(Path(linux_session.verify.__file__).resolve(),
                         linux_session.ROOT/'ports/astonc/verify.py')

    def test_android_ready_path(self):
        self.assertEqual(linux_session.android_ready_path(HEADER+PHONE), '1-1.2')
        self.assertEqual(linux_session.android_ready(HEADER+PHONE), (PRIVATE, '1-1.2'))
        self.assertEqual(linux_session.android_ready_path(HEADER+PHONE.replace('1-1.2', '1-1.4')), '1-1.4')
        self.assertIsNone(linux_session.android_ready_path(HEADER))
        for state in ('offline', 'unauthorized', 'authorizing', 'connecting'):
            self.assertIsNone(linux_session.android_ready_path(
                HEADER+PHONE.replace('\tdevice ', '\t'+state+' ')))
        for listing in (PHONE, HEADER+PHONE+PHONE, HEADER+PHONE.replace('PJE110', 'CPH2609'),
                        HEADER+PHONE.replace('usb:1-1.2 ', ''), HEADER+PHONE.replace('device ', 'recovery '),
                        HEADER+PHONE+'other device usb:3-4\n'):
            with self.subTest(listing=listing), self.assertRaises(ValueError) as error:
                linux_session.android_ready_path(listing)
            self.assertNotIn(PRIVATE, str(error.exception))

    def test_android_identifying_fields_wait_for_original_connection(self):
        partial = HEADER + f'{PRIVATE}\tdevice usb:1-1.2 product:PJE110 model:PJE110\n'
        missing_path = HEADER + f'{PRIVATE}\tdevice product:PJE110 model:PJE110 device:OP5CF9L1\n'
        wrong_product = HEADER + f'{PRIVATE}\tdevice usb:1-1.2 product:CPH2609 model:PJE110\n'
        wrong_path = HEADER + f'{PRIVATE}\tdevice usb:1-1.3 product:PJE110 model:PJE110\n'
        wrong_serial = HEADER + f'OTHER\tdevice usb:1-1.2 product:PJE110 model:PJE110\n'
        self.assertIsNone(linux_session.android_ready(
            partial, serial=PRIVATE, usb_path='1-1.2', allow_identifying=True))
        self.assertIsNone(linux_session.android_ready(
            missing_path, serial=PRIVATE, usb_path='1-1.2', allow_identifying=True))
        with self.assertRaises(ValueError):
            linux_session.android_ready(partial)
        for listing in (wrong_product, wrong_path, wrong_serial):
            with self.subTest(listing=listing), self.assertRaises(ValueError):
                linux_session.android_ready(
                    listing, serial=PRIVATE, usb_path='1-1.2', allow_identifying=True)
        with patch.object(linux_session.survey, 'adb', return_value=partial):
            self.assertIs(linux_session.observe_android(PRIVATE, '1-1.2').state,
                          linux_session.AndroidState.IDENTIFYING)
        with patch.object(linux_session.survey, 'adb', return_value=wrong_product):
            self.assertIs(linux_session.observe_android(PRIVATE, '1-1.2').state,
                          linux_session.AndroidState.CONFLICT)
        with patch.object(linux_session.survey, 'adb',
                          side_effect=ValueError('devices failed')):
            self.assertIs(linux_session.observe_android(PRIVATE, '1-1.2').state,
                          linux_session.AndroidState.UNKNOWN)
        with patch.object(linux_session.survey, 'adb',
                          side_effect=[HEADER+PHONE, ValueError('getprop failed')]):
            self.assertIs(linux_session.observe_android(PRIVATE, '1-1.2').state,
                          linux_session.AndroidState.UNKNOWN)

    def test_android_non_ready_states_check_known_identity(self):
        original_offline = (HEADER + f'{PRIVATE}\toffline usb:1-1.2 product:PJE110 '
                            'model:PJE110 transport_id:4\n')
        self.assertIsNone(linux_session.android_ready(
            original_offline, serial=PRIVATE, usb_path='1-1.2', allow_identifying=True))
        for listing in (
            HEADER + 'OTHER\toffline usb:1-1.2 product:PJE110 transport_id:4\n',
            HEADER + f'{PRIVATE}\tunauthorized usb:1-1.3 product:PJE110 transport_id:4\n',
            HEADER + f'{PRIVATE}\toffline usb:1-1.2 product:CPH2609 transport_id:4\n',
        ):
            with self.subTest(listing=listing), self.assertRaises(ValueError):
                linux_session.android_ready(
                    listing, serial=PRIVATE, usb_path='1-1.2', allow_identifying=True)
        other_offline = HEADER + 'OTHER\toffline usb:1-1.2 product:PJE110 transport_id:4\n'
        with patch.object(linux_session.survey, 'adb', return_value=original_offline):
            self.assertIs(linux_session.observe_android(PRIVATE, '1-1.2').state,
                          linux_session.AndroidState.RECONNECTING)
        with patch.object(linux_session.survey, 'adb', return_value=other_offline):
            self.assertIs(linux_session.observe_android(PRIVATE, '1-1.2').state,
                          linux_session.AndroidState.CONFLICT)

    def test_android_observation_states(self):
        reconnecting = [
            HEADER + f'{PRIVATE}\toffline usb:1-1.2 product:PJE110 model:PJE110 transport_id:4\n',
            HEADER + f'{PRIVATE}\tunauthorized usb:1-1.2 product:PJE110 model:PJE110 transport_id:4\n',
            HEADER + f'{PRIVATE}\tauthorizing usb:1-1.2 product:PJE110 model:PJE110 transport_id:4\n',
            HEADER + f'{PRIVATE}\tconnecting usb:1-1.2 product:PJE110 model:PJE110 transport_id:4\n',
        ]
        for listing in reconnecting:
            with self.subTest(listing=listing), \
                 patch.object(linux_session.survey, 'adb', return_value=listing):
                self.assertIs(linux_session.observe_android(PRIVATE, '1-1.2').state,
                              linux_session.AndroidState.RECONNECTING)
        partial = HEADER + f'{PRIVATE}\tdevice usb:1-1.2 product:PJE110 model:PJE110\n'
        with patch.object(linux_session.survey, 'adb', return_value=partial):
            self.assertIs(linux_session.observe_android(PRIVATE, '1-1.2').state,
                          linux_session.AndroidState.IDENTIFYING)
        other = HEADER + f'OTHER\tdevice usb:1-1.2 product:PJE110 model:PJE110 device:OP5CF9L1\n'
        with patch.object(linux_session.survey, 'adb', return_value=other):
            self.assertIs(linux_session.observe_android(PRIVATE, '1-1.2').state,
                          linux_session.AndroidState.CONFLICT)
        with patch.object(linux_session.survey, 'adb', return_value=HEADER):
            self.assertIs(linux_session.observe_android(PRIVATE, '1-1.2').state,
                          linux_session.AndroidState.OFFLINE)
        for boot, expected in (('1\n', linux_session.AndroidState.READY),
                               ('0\n', linux_session.AndroidState.BOOTING)):
            with self.subTest(boot=boot), \
                 patch.object(linux_session.survey, 'adb',
                              side_effect=[HEADER+PHONE, boot]):
                self.assertIs(linux_session.observe_android(PRIVATE, '1-1.2').state,
                              expected)
        with patch.object(linux_session.survey, 'adb',
                          side_effect=[HEADER+PHONE, ValueError('getprop failed')]):
            self.assertIs(linux_session.observe_android(PRIVATE, '1-1.2').state,
                          linux_session.AndroidState.UNKNOWN)
        with patch.object(linux_session.survey, 'adb', return_value='not a listing'):
            self.assertIs(linux_session.observe_android(PRIVATE, '1-1.2').state,
                          linux_session.AndroidState.UNKNOWN)
        with patch.object(linux_session.survey, 'adb',
                          return_value=HEADER+PHONE+PHONE):
            self.assertIs(linux_session.observe_android(PRIVATE, '1-1.2').state,
                          linux_session.AndroidState.CONFLICT)

    def test_fastboot_observation_states(self):
        boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)
        other_usb = linux_session.UsbDevice('1-1.3', '18d1', 'd00d', None, None)

        def result(returncode=0, text=''):
            return SimpleNamespace(returncode=returncode, stdout=text, stderr='')

        def ready(args, timeout=30):
            if args == ['devices']:
                return result(0, f'{PRIVATE}\tfastboot\n')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return result(0, 'is-userspace: no\n')
            self.fail(args)

        with patch.object(linux_session, 'run_fastboot', side_effect=ready), \
             patch.object(linux_session, 'find_usb', return_value=boot_usb):
            observation = linux_session.observe_fastboot(PRIVATE, '1-1.2')
        self.assertIs(observation.state, linux_session.FastbootState.READY)
        self.assertIs(observation.usb, boot_usb)
        with patch.object(linux_session, 'run_fastboot', return_value=result()), \
             patch.object(linux_session, 'find_usb') as find_usb:
            self.assertIs(linux_session.observe_fastboot(PRIVATE, '1-1.2').state,
                          linux_session.FastbootState.ABSENT)
            find_usb.assert_not_called()
        with patch.object(linux_session, 'run_fastboot',
                          return_value=result(0, 'OTHER\tfastboot\n')), \
             patch.object(linux_session, 'find_usb') as find_usb:
            self.assertIs(linux_session.observe_fastboot(PRIVATE, '1-1.2').state,
                          linux_session.FastbootState.WRONG)
            find_usb.assert_not_called()
        with patch.object(linux_session, 'run_fastboot', side_effect=ready), \
             patch.object(linux_session, 'find_usb', return_value=other_usb):
            self.assertIs(linux_session.observe_fastboot(PRIVATE, '1-1.2').state,
                          linux_session.FastbootState.WRONG)
        with patch.object(linux_session, 'run_fastboot', side_effect=ready), \
             patch.object(linux_session, 'find_usb', return_value=None):
            self.assertIs(linux_session.observe_fastboot(PRIVATE, '1-1.2').state,
                          linux_session.FastbootState.PENDING)
        for answers, expected in (
            ([(['devices'], result(0, f'{PRIVATE}\tfastbootd\n'))],
             linux_session.FastbootState.UNKNOWN),
            ([(['devices'], result(1, f'{PRIVATE}\tfastboot\n'))],
             linux_session.FastbootState.UNKNOWN),
            ([(['devices'], result(0, f'{PRIVATE}\tfastboot\n')),
              (['-s', PRIVATE, 'getvar', 'is-userspace'], result(1))],
             linux_session.FastbootState.UNKNOWN),
            ([(['devices'], result(0, f'{PRIVATE}\tfastboot\n')),
              (['-s', PRIVATE, 'getvar', 'is-userspace'],
               result(0, 'is-userspace: yes\n'))],
             linux_session.FastbootState.USERSPACE),
        ):
            def fastboot(args, timeout=30, answers=answers):
                for expected, answer in answers:
                    if args == expected:
                        return answer
                self.fail(args)

            with self.subTest(answers=answers), \
                 patch.object(linux_session, 'run_fastboot', side_effect=fastboot), \
                 patch.object(linux_session, 'find_usb', return_value=boot_usb):
                self.assertIs(linux_session.observe_fastboot(PRIVATE, '1-1.2').state,
                              expected)

    def test_wait_android_path_waits_for_identity_fields(self):
        partial = HEADER + f'{PRIVATE}\tdevice usb:1-1.2 product:PJE110 model:PJE110\n'
        listings = [partial, partial, HEADER+PHONE]
        calls = []

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                calls.append(args)
                return listings[min(len(calls)-1, len(listings)-1)]
            if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                return '1\n'
            self.fail(args)

        with patch.object(linux_session.survey, 'adb', side_effect=adb), \
             patch.object(linux_session.time, 'sleep'):
            self.assertEqual(linux_session.wait_android_path(
                timeout=5, serial=PRIVATE, usb_path='1-1.2'), '1-1.2')
        self.assertEqual(len(calls), 3)

    def test_wait_android_path_rejects_other_offline_device(self):
        other_offline = HEADER + 'OTHER\toffline usb:1-1.2 product:PJE110 transport_id:4\n'
        with patch.object(linux_session.survey, 'adb', return_value=other_offline), \
             patch.object(linux_session.time, 'sleep'):
            with self.assertRaisesRegex(ValueError, 'different Android device'):
                linux_session.wait_android_path(
                    timeout=5, serial=PRIVATE, usb_path='1-1.2')

    def test_fastboot_device_listing(self):
        self.assertFalse(linux_session.classic_fastboot_ready(''))
        self.assertTrue(linux_session.classic_fastboot_ready(f'{PRIVATE}\tfastboot\n'))
        self.assertEqual(linux_session.classic_fastboot_serial(f'{PRIVATE}\tfastboot\n'), PRIVATE)
        self.assertIsNone(linux_session.classic_fastboot_serial(''))
        for text in (f'{PRIVATE}\tfastbootd\n', f'{PRIVATE}\tfastboot\nOTHER\tfastboot\n',
                     f'????????????\tno permissions (missing udev rules)\n',
                     f'{PRIVATE}\tfastboot\textra\n', 'bad!serial\tfastboot\n'):
            with self.subTest(text=text), self.assertRaises(ValueError) as error:
                linux_session.classic_fastboot_ready(text)
            self.assertNotIn(PRIVATE, str(error.exception))

    def test_fastboot_getvar(self):
        self.assertEqual(linux_session.fastboot_getvar('product: kalama\n', 'product'), 'kalama')
        self.assertEqual(
            linux_session.fastboot_getvar('(bootloader) partition-size:boot_a:  0xC000000\nFinished\n',
                                          'partition-size:boot_a'), '0xC000000')
        for text, name in (('', 'product'), ('product: kalama\nproduct: other\n', 'product'),
                           ('product: \n', 'product'), ('partition-size:boot_b: 1\n', 'boot_b')):
            with self.subTest(text=text, name=name), self.assertRaises(ValueError):
                linux_session.fastboot_getvar(text, name)

    def test_getvar_requires_a_successful_command(self):
        for result in (
            SimpleNamespace(returncode=1, stdout='product: kalama\n', stderr=''),
            SimpleNamespace(returncode=0, stdout='product: kalama\nFAILED\n', stderr=''),
        ):
            with patch.object(linux_session, 'run_fastboot', return_value=result):
                with self.assertRaises(ValueError):
                    linux_session.bootloader_value(PRIVATE, 'product')

    def test_fastboot_devices_requires_success(self):
        def result(returncode, text):
            return SimpleNamespace(returncode=returncode, stdout=text, stderr='')

        with patch.object(linux_session, 'run_fastboot',
                          return_value=result(0, f'{PRIVATE}\tfastboot\n')):
            self.assertEqual(linux_session.fastboot_devices(), PRIVATE)
        for value in (result(1, f'{PRIVATE}\tfastboot\n'), result(1, '')):
            with self.subTest(value=value), \
                 patch.object(linux_session, 'run_fastboot', return_value=value), \
                 self.assertRaisesRegex(ValueError, 'Fastboot device listing failed'):
                linux_session.fastboot_devices()

    def test_boot_acknowledgement(self):
        good = ("Sending 'boot.img' (1024 KB) OKAY [ 0.010s]\n"
                "Booting OKAY [ 0.010s]\nFinished. Total time: 0.020s\n")
        ack = linux_session.acknowledgement(0, good)
        self.assertEqual(ack, dict(status=0, ok_count=2, fail=False, sending=True, booting=True))
        self.assertEqual(linux_session.acknowledgement(1, 'Sending boot.img FAILED\n'),
                         dict(status=1, ok_count=0, fail=True, sending=False, booting=False))
        self.assertTrue(linux_session.acknowledgement(0, 'FAILED\n')['fail'])

    def test_power_fields(self):
        text = ('  status: 2\n  health: 2\n  level: 87\n  scale: 100\n'
                '  temperature: 310\n  voltage: 4000\n')
        self.assertEqual(linux_session.power_summary(text),
                         dict(status=2, health=2, level=87, temperature=310))
        for bad in ('status: 2\n', 'level: 50\nlevel: 51\nstatus: 2\nhealth: 2\ntemperature: 200\n'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                linux_session.power_summary(bad)

    def test_serial_limit(self):
        base = linux_session.serial_limit({})
        self.assertEqual(base, linux_session.SERIAL_BASE_LIMIT)
        self.assertEqual(linux_session.serial_limit({'desktop': 'x'}), base)
        soft = linux_session.serial_limit({'desktop': 'x', 'edge_replay': 'r', 'renderer': 'softpipe'})
        fast = linux_session.serial_limit({'desktop': 'x', 'edge_replay': 'r', 'renderer': 'FD740'})
        self.assertGreater(soft, base)
        self.assertGreater(fast, soft)

    def test_boot_image_uses_confirmed_serial(self):
        output = ("Sending 'boot.img' (1024 KB) OKAY [ 0.010s]\n"
                  "Booting OKAY [ 0.010s]\nFinished. Total time: 0.020s\n")
        with patch.object(linux_session, 'run_fastboot',
                          return_value=SimpleNamespace(returncode=0, stdout=output, stderr='')) as fastboot:
            ack = linux_session.boot_image(PRIVATE, Path('/tmp/boot.img'))
        self.assertTrue(ack['booting'])
        self.assertEqual(fastboot.call_args.args[0],
                         ['-s', PRIVATE, 'boot', '/tmp/boot.img'])

    def test_waits_for_classic_fastboot_at_original_path(self):
        calls = []

        def fastboot(args, timeout=30):
            calls.append(tuple(args))
            return SimpleNamespace(returncode=0,
                                   stdout=f'{PRIVATE}\tfastboot\n', stderr='')

        usb = linux_session.UsbDevice('1-1.3', '18d1', 'd00d', None, None)
        with patch.object(linux_session, 'run_fastboot', side_effect=fastboot), \
             patch.object(linux_session, 'find_usb', return_value=usb):
            with self.assertRaisesRegex(ValueError, 'USB path changed before Fastboot'):
                linux_session.wait_classic_fastboot(
                    PRIVATE, '1-1.2', linux_session.time.monotonic()+5)
        self.assertEqual(calls, [('devices',)])

    def test_wait_classic_fastboot_waits_for_pending_usb_path(self):
        boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)
        clock = [0]
        found = []

        def fastboot(args, timeout=30):
            if args == ['devices']:
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            self.fail(args)

        def find_usb(ids, root=Path('/sys/bus/usb/devices')):
            found.append(ids)
            return None if len(found) == 1 else boot_usb

        with patch.object(linux_session, 'run_fastboot', side_effect=fastboot), \
             patch.object(linux_session, 'find_usb', side_effect=find_usb), \
             patch.object(linux_session.time, 'monotonic',
                          side_effect=lambda: clock[0]), \
             patch.object(linux_session.time, 'sleep',
                          side_effect=lambda _: clock.__setitem__(0, clock[0]+1)):
            result = linux_session.wait_classic_fastboot(PRIVATE, '1-1.2', 5)
        self.assertIs(result, boot_usb)
        self.assertEqual(clock[0], 1)
        self.assertEqual(len(found), 2)

    def test_bootloader_reads_slots_twice(self):
        data, slots = bootloader_data('b')
        counts = {}

        def fastboot(args, timeout=30):
            self.assertEqual(args[:3], ['-s', PRIVATE, 'getvar'])
            name = args[3]
            counts[name] = counts.get(name, 0)+1
            value = data[name]
            if name == 'current-slot' and counts[name] == 2:
                value = 'a'
            return SimpleNamespace(returncode=0, stdout=f'{name}: {value}\n', stderr='')

        with patch.object(linux_session, 'run_fastboot', side_effect=fastboot):
            loader = linux_session.bootloader_values(PRIVATE)
        self.assertEqual(loader['values']['current-slot'], 'b')
        self.assertEqual(loader['confirmed_ab']['current-slot'], 'a')
        for name in linux_session.SLOT_FIELDS:
            self.assertEqual(counts[name], 2)
        for name in set(linux_session.BOOTLOADER_FIELDS) - set(linux_session.SLOT_FIELDS):
            self.assertEqual(counts[name], 1)
        with self.assertRaisesRegex(ValueError, 'inconsistent A/B observations'):
            linux_session.ram_report.boot_observation(loader, 1024, stock={'slot': '_b'})

    def test_validate_bootloader_classifies_mode_and_slot_conflicts(self):
        data, slots = bootloader_data('b')
        loader = dict(values=data, confirmed_ab=slots)
        self.assertIs(linux_session.validate_bootloader(
            loader, 1024, stock={'slot': '_b'}), data)
        for values, confirmed, before, stock, reason, message in (
            (data | {'is-userspace': 'yes'}, slots, None, None,
             'wrong_mode', 'fastbootd is not classic Fastboot'),
            (data | {'product': 'other'}, slots, data, None,
             'other_device', 'unexpected bootloader field product'),
            (data, slots | {'current-slot': 'a'}, None, None,
             'slot_conflict', 'inconsistent A/B observations'),
            (data, slots, None, {'slot': '_a'},
             'slot_conflict', 'Android and Fastboot slots differ'),
            (data, slots, data | {'slot-retry-count:b': '5'}, None,
             'slot_conflict', 'bootloader observations changed'),
        ):
            with self.subTest(reason=reason, message=message):
                with self.assertRaises(linux_session.FastbootConflict) as error:
                    linux_session.validate_bootloader(
                        dict(values=values, confirmed_ab=confirmed), 1024,
                        before=before, stock=stock)
                self.assertEqual(error.exception.reason, reason)
                self.assertRegex(str(error.exception), message)

    def test_bootloader_values_locks_each_known_slot_state_conflict(self):
        data, slots = bootloader_data('b')
        cases = (
            ('current-slot', 'a', 'slot_conflict'),
            ('slot-count', '3', 'unconfirmed'),
            ('slot-successful:a', 'no', 'slot_conflict'),
            ('slot-successful:b', 'no', 'slot_conflict'),
            ('slot-unbootable:a', 'no', 'slot_conflict'),
            ('slot-unbootable:b', 'yes', 'slot_conflict'),
            ('slot-retry-count:a', '5', 'slot_conflict'),
            ('slot-retry-count:b', '5', 'slot_conflict'),
        )
        for field, bad, reason in cases:
            for failure in ('value', 'signal'):
                with self.subTest(field=field, failure=failure):
                    session = linux_session.Session()
                    modified = data | {field: bad}

                    def fastboot(args, timeout=30):
                        if args[:3] == ['-s', PRIVATE, 'getvar']:
                            name = args[3]
                            if name == 'partition-size:boot_a':
                                if failure == 'signal':
                                    raise linux_session.TerminationRequest(signal.SIGTERM)
                                raise ValueError('partition query failed')
                            return SimpleNamespace(
                                returncode=0,
                                stdout=f'{name}: {modified[name]}\n', stderr='')
                        self.fail(args)

                    with patch.object(linux_session, 'run_fastboot', side_effect=fastboot):
                        if failure == 'signal':
                            with self.assertRaises(linux_session.TerminationRequest):
                                linux_session.bootloader_values(
                                    PRIVATE, session=session, stock_slot='_b')
                        else:
                            with self.assertRaises(ValueError):
                                linux_session.bootloader_values(
                                    PRIVATE, session=session, stock_slot='_b')
                    self.assertEqual(session.stop_reason, reason)

    def test_bootloader_values_upgrades_unconfirmed_to_slot_conflict(self):
        data, slots = bootloader_data('b')
        session = linux_session.Session()
        after = data | {'snapshot-update-status': 'pending', 'slot-retry-count:b': '7'}

        def fastboot(args, timeout=30):
            if args[:3] == ['-s', PRIVATE, 'getvar']:
                name = args[3]
                return SimpleNamespace(returncode=0,
                                       stdout=f'{name}: {after[name]}\n', stderr='')
            self.fail(args)

        with patch.object(linux_session, 'run_fastboot', side_effect=fastboot):
            loader = linux_session.bootloader_values(
                PRIVATE, session=session, before=data)
        self.assertEqual(session.stop_reason, 'slot_conflict')
        self.assertEqual(loader['values']['snapshot-update-status'], 'pending')


class Usb(unittest.TestCase):
    def test_sysfs_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)/'usb'
            for name, vendor, product in (('3-3', '1d6b', '0104'), ('3-4', '18d1', 'd00d')):
                path = root/name
                path.mkdir(parents=True)
                (path/'idVendor').write_text(vendor+'\n')
                (path/'idProduct').write_text(product+'\n')
                (path/'product').write_text(usb_identity.PRODUCT+'\n')
                (path/'serial').write_text(SERIAL+'\n')
            self.assertEqual(len(linux_session.usb_devices(root)), 2)
            gadget = linux_session.find_usb(linux_session.GADGET_IDS, root)
            self.assertEqual((gadget.name, gadget.product, gadget.serial),
                             ('3-3', usb_identity.PRODUCT, SERIAL))
            self.assertEqual(linux_session.find_usb(linux_session.FASTBOOT_IDS, root).name, '3-4')
            second = root/'3-5'
            second.mkdir()
            (second/'idVendor').write_text('1d6b\n')
            (second/'idProduct').write_text('0104\n')
            with self.assertRaises(linux_session.IdentityConflict):
                linux_session.find_usb(linux_session.GADGET_IDS, root)

    def test_gadget_tty_matches_one_device(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sys_root, dev_root = root/'sys', root/'dev'
            dev_root.mkdir()
            usb = sys_root/'devices/platform/usb3/3-3'
            (usb/'3-3:1.0/tty/ttyACM0').mkdir(parents=True)
            (usb/'idVendor').write_text('1d6b\n')
            (usb/'idProduct').write_text('0104\n')
            class_tty = sys_root/'class/tty'
            class_tty.mkdir(parents=True)
            (class_tty/'ttyACM0').symlink_to(
                '../../devices/platform/usb3/3-3/3-3:1.0/tty/ttyACM0')
            device = linux_session.UsbDevice('3-3', '1d6b', '0104', usb_identity.PRODUCT, SERIAL)
            self.assertEqual(linux_session.gadget_tty(device, sys_root, dev_root),
                             dev_root/'ttyACM0')
            other = sys_root/'devices/platform/usb3/3-4'
            (other/'3-4:1.0/tty/ttyACM1').mkdir(parents=True)
            (other/'idVendor').write_text('18d1\n')
            (other/'idProduct').write_text('d00d\n')
            (class_tty/'ttyACM1').symlink_to(
                '../../devices/platform/usb3/3-4/3-4:1.0/tty/ttyACM1')
            self.assertEqual(linux_session.gadget_tty(device, sys_root, dev_root),
                             dev_root/'ttyACM0')
            (usb/'3-3:1.0/tty/ttyACM2').mkdir()
            (class_tty/'ttyACM2').symlink_to(
                '../../devices/platform/usb3/3-3/3-3:1.0/tty/ttyACM2')
            with self.assertRaises(linux_session.IdentityConflict):
                linux_session.gadget_tty(device, sys_root, dev_root)
            self.assertIsNone(linux_session.gadget_tty(
                linux_session.UsbDevice('3-9', '1d6b', '0104', None, None), sys_root, dev_root))

    def test_wait_gadget_checks_each_known_accessory_field(self):
        manifest = {'usb_sha256': linux_session.sha(SERIAL.encode())}
        wrong_path = linux_session.UsbDevice(
            '1-1.3', '1d6b', '0104', usb_identity.PRODUCT, None)
        wrong_product = linux_session.UsbDevice(
            '1-1.2', '1d6b', '0104', 'Wrong', None)
        wrong_serial = linux_session.UsbDevice(
            '1-1.2', '1d6b', '0104', None, 'ha3'+'b'*16)
        for device, message in (
            (wrong_path, 'USB path changed for RAM accessory'),
            (wrong_product, 'unexpected RAM accessory'),
            (wrong_serial, 'different RAM accessory'),
        ):
            with self.subTest(message=message), \
                 patch.object(linux_session, 'find_usb', return_value=device) as find, \
                 patch.object(linux_session.time, 'monotonic', return_value=0), \
                 patch.object(linux_session.time, 'sleep'):
                with self.assertRaisesRegex(linux_session.IdentityConflict, message):
                    linux_session.wait_gadget(manifest, '1-1.2')
                find.assert_called_once()

        expected = linux_session.UsbDevice(
            '1-1.2', '1d6b', '0104', usb_identity.PRODUCT, SERIAL)
        partial = (
            linux_session.UsbDevice('1-1.2', '1d6b', '0104', usb_identity.PRODUCT, None),
            linux_session.UsbDevice('1-1.2', '1d6b', '0104', None, SERIAL),
        )
        clock = [0]
        with patch.object(linux_session, 'find_usb', side_effect=[*partial, expected]) as find, \
             patch.object(linux_session.time, 'monotonic', side_effect=lambda: clock[0]), \
             patch.object(linux_session.time, 'sleep',
                          side_effect=lambda _: clock.__setitem__(0, clock[0]+1)):
            self.assertIs(linux_session.wait_gadget(manifest, '1-1.2'), expected)
        self.assertEqual(find.call_count, 3)


class Uploader(unittest.TestCase):
    def test_exact_request_once_and_in_chunks(self):
        wire = b'payload'
        request = desktop_report.request(TAG, wire)
        sent = []
        uploader = linux_session.LineUploader(request, wire, sent.append)
        uploader.feed(b'unrelated line\nASTONC-PACK '+request[len(b'ASTONC-PACK '):][:7])
        self.assertEqual(sent, [])
        uploader.feed(request[len(b'ASTONC-PACK ')+7:]+b'\n')
        uploader.feed(request+b'\n')
        self.assertEqual(sent, [wire])
        self.assertTrue(uploader.sent)

    def test_bad_or_unexpected_request(self):
        wire = b'payload'
        request = desktop_report.request(TAG, wire)
        sent = []
        for bad in (request.replace(TAG.encode(), b'0'*16),
                    request[:-1]+(b'0' if request[-1:] != b'0' else b'1'),
                    request+b'x', b'ASTONC-PACK other line'):
            uploader = linux_session.LineUploader(request, wire, sent.append)
            with self.assertRaises(ValueError):
                uploader.feed(bad+b'\n')
        self.assertEqual(sent, [])
        with self.assertRaises(ValueError):
            linux_session.LineUploader(None, None, sent.append).feed(request+b'\n')
        with self.assertRaises(ValueError):
            linux_session.LineUploader(None, None, sent.append).feed(b'x'*9000)

    def test_no_upload_for_plain_image(self):
        uploader = linux_session.LineUploader(None, None, lambda _: self.fail('unexpected upload'))
        uploader.feed(b'ASTONC-STATUS '+b'x'*20+b'\nASTONC-RGB '+b'x'*20+b'\n')
        self.assertFalse(uploader.sent)


class Evidence(unittest.TestCase):
    def test_one_use_marker_is_atomic_and_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)/'used'
            marker = linux_session.reserve_image(TAG, 'a'*64, directory)
            self.assertEqual(marker.name, TAG)
            self.assertEqual(stat.S_IMODE(marker.parent.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(marker.stat().st_mode), 0o600)
            self.assertEqual(json.loads(marker.read_text()),
                             {'tag': TAG, 'sha256': 'a'*64})
            self.assertEqual([path.name for path in directory.iterdir()], [TAG])
            with self.assertRaisesRegex(ValueError, 'already been requested'):
                linux_session.reserve_image(TAG, 'a'*64, directory)
            with self.assertRaises(ValueError):
                linux_session.used_marker('bad tag', directory)
            with self.assertRaises(ValueError):
                linux_session.reserve_image('bad', 'a'*64, directory)

    def test_registry_symlink_is_rejected_without_chmod(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root/'target'
            target.mkdir()
            os.chmod(target, 0o755)
            link = root/'used'
            link.symlink_to(target, target_is_directory=True)
            with self.assertRaises(ValueError):
                linux_session.reserve_image(TAG, 'a'*64, link)
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o755)
            self.assertFalse((target/TAG).exists())

    def test_readonly_registry_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)/'used'
            directory.mkdir()
            os.chmod(directory, 0o500)
            try:
                with self.assertRaisesRegex(ValueError, 'registry directory is not writable'):
                    linux_session.reserve_image(TAG, 'a'*64, directory)
                self.assertFalse((directory/TAG).exists())
            finally:
                os.chmod(directory, 0o700)

    def test_registry_mount_error_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)/'used'
            directory.mkdir()
            os.chmod(directory, 0o700)
            with patch.object(linux_session.os, 'open',
                              side_effect=OSError(errno.EROFS, 'Read-only file system')):
                with self.assertRaisesRegex(ValueError, 'registry directory is not writable'):
                    linux_session.reserve_image(TAG, 'a'*64, directory)
            self.assertEqual(list(directory.iterdir()), [])

    def test_private_json_and_fresh_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            obs = linux_session.create_observations(Path(tmp)/'run')
            self.assertEqual(stat.S_IMODE(obs.stat().st_mode), 0o700)
            linux_session.write_observation(obs, 'used', {'a': 1})
            path = obs/'used.json'
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(json.loads(path.read_bytes()), {'result': {'a': 1}})
            linux_session.write_json(obs/'descriptor.json', {'product': 'x'})
            self.assertEqual(json.loads((obs/'descriptor.json').read_bytes()), {'product': 'x'})
            with self.assertRaises(FileExistsError):
                linux_session.write_observation(obs, 'used', {'a': 2})
            with self.assertRaises(ValueError):
                linux_session.create_observations(obs)
            with self.assertRaises(ValueError):
                linux_session.create_observations(Path(tmp)/'.harmattan-work-x'/'obs')

    def test_report_reader_stops_after_receipt(self):
        class Frames:
            def __init__(self, tag, tree, resync=False):
                self.calls = []
            def feed(self, block):
                self.calls.append(block)
                return {'matches': 2} if sum(map(len, self.calls)) >= 4 else None
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'serial.bin'
            path.write_bytes(b'abcdef')
            with patch.object(linux_session.ram_report, 'Frames', Frames):
                self.assertEqual(linux_session.report_from_serial(path, TAG, object()),
                                 {'matches': 2})
            path.write_bytes(b'ab')
            with patch.object(linux_session.ram_report, 'Frames', Frames):
                with self.assertRaises(ValueError):
                    linux_session.report_from_serial(path, TAG, object())

    def test_desktop_extraction(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            image, obs = root/'image', root/'obs'
            image.mkdir()
            obs.mkdir()
            wire = b'payload'
            (image/'desktop.z').write_bytes(wire)
            row = b'00'*1440
            lines = [desktop_report.request(TAG, wire)]
            lines += [f'ASTONC-RGB {TAG} {i} '.encode()+row for i in range(854)]
            for replay in (False, True):
                if replay:
                    lines += [f'ASTONC-PAGE {TAG} 0 6 6001 0000000000000000'.encode(),
                              f'ASTONC-X {TAG} 0 0 0000'.encode()]
                raw = b'\n'.join(lines)+b'\n'
                path = obs/'serial.bin'
                path.write_bytes(raw)
                target = obs/('replay' if replay else 'plain')
                target.mkdir()
                manifest = {'desktop': 'x'} | ({'edge_replay': 'r'} if replay else {})
                linux_session.desktop_from_serial(path, image, manifest, target, TAG)
                self.assertEqual((target/'home.rgb').stat().st_size, 480*854*3)
                if replay:
                    self.assertIn(f'ASTONC-PAGE {TAG} 0 6 6001 0000000000000000\n'.encode(),
                                  (target/'edge.acm').read_bytes())
                    self.assertIn(f'ASTONC-X {TAG} 0 0 0000\n'.encode(),
                                  (target/'edge.acm').read_bytes())
                else:
                    self.assertFalse((target/'edge.acm').exists())
            incomplete = obs/'incomplete'
            incomplete.mkdir()
            (incomplete/'serial.bin').write_bytes(b'\n'.join(lines[:200])+b'\n')
            with self.assertRaises(ValueError):
                linux_session.desktop_from_serial(incomplete/'serial.bin', image,
                                                  {'desktop': 'x'}, incomplete, TAG)
            self.assertFalse((incomplete/'home.rgb').exists())


class Flow(unittest.TestCase):
    def session(self, return_to):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        root = Path(tmp)
        image = root/'image'
        image.mkdir()
        (image/'boot.img').write_bytes(b'boot')
        manifest = {'tag': TAG, 'usb_sha256': linux_session.sha(SERIAL.encode()),
                    'sha256': {'boot.img': linux_session.sha(b'boot')}}
        if return_to:
            manifest['return_to'] = 'bootloader'
        boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)
        gadget = linux_session.UsbDevice('1-1.2', '1d6b', '0104', usb_identity.PRODUCT, SERIAL)
        fastboot_calls = []
        usb_calls = []
        adb_calls = []
        adb_answers = {
            ('devices', '-l'): HEADER+PHONE,
            ('-s', PRIVATE, 'shell', '-T', 'QUERY'): '',
            ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n',
            ('-s', PRIVATE, 'reboot', 'bootloader'): '',
        }

        def adb(*args, **kwargs):
            adb_calls.append(args)
            return adb_answers[args]

        def find_usb(ids, root=Path('/sys/bus/usb/devices')):
            usb_calls.append(ids)
            if ids == linux_session.FASTBOOT_IDS:
                fastboot_calls.append(1)
                return None if len(fastboot_calls) == 1 else boot_usb
            return None

        def capture(obs, manifest, gadget, request, wire, timeout=linux_session.SERIAL_TIMEOUT):
            (obs/'serial.bin').write_bytes(b'raw')
            return False

        def summary(_):
            return {'battery_percent': '77'}

        wait_classic = Mock(return_value=boot_usb)
        loader_values = Mock(return_value={'values': {}, 'confirmed_ab': {}})
        boot = Mock(return_value={
            'status': 0, 'ok_count': 2, 'fail': False, 'sending': True, 'booting': True})
        wait_android = Mock(return_value='1-1.2')
        reboot_fastboot = Mock(return_value=SimpleNamespace(returncode=0, stdout='', stderr=''))
        patches = [
            patch.object(linux_session, 'load_image', return_value=(manifest, object())),
            patch.object(linux_session, 'find_usb', side_effect=find_usb),
            patch.object(linux_session, 'wait_classic_fastboot', wait_classic),
            patch.object(linux_session, 'bootloader_values', loader_values),
            patch.object(linux_session, 'boot_image', boot),
            patch.object(linux_session, 'wait_gadget', return_value=gadget),
            patch.object(linux_session, 'capture_serial', side_effect=capture),
            patch.object(linux_session, 'report_from_serial', return_value={'matches': 2}),
            patch.object(linux_session, 'wait_android_path', wait_android),
            patch.object(linux_session, 'run_fastboot', reboot_fastboot),
            patch.object(linux_session.ram_report, 'stock'),
            patch.object(linux_session.ram_report, 'power'),
            patch.object(linux_session.ram_report, 'boot_observation'),
            patch.object(linux_session.survey, 'adb', side_effect=adb),
            patch.object(linux_session.survey, 'summary', side_effect=summary),
            patch.object(linux_session.survey, 'query', return_value='QUERY'),
            patch.object(linux_session.verify, 'check_run'),
            patch.object(linux_session, 'require_tools'),
            patch.object(linux_session, 'ROOT', root),
        ]
        stack = self.enterContext(contextlib.ExitStack())
        for item in patches:
            stack.enter_context(item)
        obs = root/'obs'
        result, checked = linux_session.run_session(image, obs)
        self.assertEqual(result, obs.resolve())
        self.assertEqual(checked, manifest)
        files = {path.name for path in obs.iterdir()}
        expected = {'android.json', 'power.json', 'bootloader.json', 'used.json', 'ack.json',
                    'descriptor.json', 'report.json', 'start.json', 'serial.bin'}
        if return_to:
            expected.add('return-bootloader.json')
            self.assertNotIn('return.json', files)
        else:
            expected.add('return.json')
            self.assertNotIn('return-bootloader.json', files)
        self.assertEqual(files, expected)
        self.assertTrue(json.loads((obs/'start.json').read_text())['result']['same_usb'])
        self.assertEqual(json.loads((obs/'ack.json').read_text())['result']['ok_count'], 2)
        self.assertEqual(json.loads((obs/'descriptor.json').read_text())['product'],
                         usb_identity.PRODUCT)
        self.assertEqual([entry.args[:2] for entry in wait_classic.call_args_list],
                         [(PRIVATE, '1-1.2')] * (2 if return_to else 1))
        now = linux_session.time.monotonic()
        first_deadline = wait_classic.call_args_list[0].args[2]
        self.assertGreater(first_deadline, now)
        self.assertLessEqual(first_deadline, now + linux_session.BOOTLOADER_TIMEOUT)
        if return_to:
            self.assertGreaterEqual(wait_classic.call_args_list[1].args[2],
                                    first_deadline)
        self.assertEqual([entry.args for entry in loader_values.call_args_list],
                         [(PRIVATE,)] * (2 if return_to else 1))
        self.assertEqual(boot.call_args.args, (PRIVATE, image.resolve()/'boot.img'))
        wait_android.assert_called_once()
        self.assertEqual(wait_android.call_args.kwargs['serial'], PRIVATE)
        self.assertEqual(wait_android.call_args.kwargs['usb_path'], '1-1.2')
        self.assertGreater(wait_android.call_args.kwargs['deadline'],
                           linux_session.time.monotonic())
        self.assertIn(('-s', PRIVATE, 'reboot', 'bootloader'), adb_calls)
        self.assertIn(('-s', PRIVATE, 'shell', '-T', 'QUERY'), adb_calls)
        self.assertIn(('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'), adb_calls)
        self.assertFalse(any('-d' in args for args in adb_calls))
        if return_to:
            reboot_fastboot.assert_called_once_with(['-s', PRIVATE, 'reboot'], timeout=20)
        else:
            reboot_fastboot.assert_not_called()

    def test_fastboot_return(self):
        self.session(True)

    def test_android_return(self):
        self.session(False)


class Guards(unittest.TestCase):
    def prepare(self, loader, *, stock_slot='_b', capture_error=None,
                adb_listing=HEADER+PHONE, return_to=False, wait_path='1-1.2',
                real_fastboot_wait=False, real_safe_return=False, clock=None,
                boot_advance=0, boot_error=None, sleep_step=0, run_fastboot=None,
                adb_handler=None, real_bootloader_values=False,
                real_require_tools=False, work_root=None, obs_name='obs',
                capture_advance=0, capture_interrupt=False, capture_signal=None,
                tag=TAG, report_error=None):
        if work_root is None:
            tmp = self.enterContext(tempfile.TemporaryDirectory())
            root = Path(tmp)
        else:
            root = Path(work_root)
        image = root/'image'
        if not image.exists():
            image.mkdir()
            (image/'boot.img').write_bytes(b'boot')
        boot_sha = linux_session.sha((image/'boot.img').read_bytes())
        manifest = {'tag': tag, 'usb_sha256': linux_session.sha(SERIAL.encode()),
                    'sha256': {'boot.img': boot_sha}}
        if return_to:
            manifest['return_to'] = 'bootloader'
        boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)
        gadget = linux_session.UsbDevice('1-1.2', '1d6b', '0104', usb_identity.PRODUCT, SERIAL)
        fastboot_calls = []

        def find_usb(ids, root=Path('/sys/bus/usb/devices')):
            if ids == linux_session.FASTBOOT_IDS:
                fastboot_calls.append(ids)
                return None if len(fastboot_calls) == 1 else boot_usb
            return None

        adb_answers = {
            ('devices', '-l'): adb_listing,
            ('-s', PRIVATE, 'shell', '-T', 'QUERY'): '',
            ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n',
            ('-s', PRIVATE, 'reboot', 'bootloader'): '',
        }

        def adb(*args, **kwargs):
            if args in adb_answers:
                return adb_answers[args]
            raise AssertionError(args)
        adb_mock = Mock(side_effect=adb_handler if adb_handler is not None else adb)

        now = clock if clock is not None else [1000]

        def capture(obs, manifest, gadget, request, wire, timeout=linux_session.SERIAL_TIMEOUT):
            now[0] += capture_advance
            if capture_signal is not None:
                signal.raise_signal(capture_signal)
            if capture_interrupt:
                raise KeyboardInterrupt()
            if capture_error is not None:
                raise ValueError(capture_error)
            (obs/'serial.bin').write_bytes(b'raw')
            return False

        ack = {'status': 0, 'ok_count': 2, 'fail': False, 'sending': True, 'booting': True}

        def boot(serial, path):
            now[0] += boot_advance
            if boot_error is not None:
                raise ValueError(boot_error)
            return ack

        boot_image = Mock(side_effect=boot)
        safe_return = Mock(return_value='android_returned')
        if run_fastboot is None:
            run_fastboot = Mock(return_value=SimpleNamespace(returncode=0, stdout='', stderr=''))
        wait_classic = Mock(return_value=boot_usb)
        wait_android = Mock(return_value=wait_path)
        if report_error is None:
            report = Mock(return_value={'matches': 2})
        else:
            report = Mock(side_effect=ValueError(report_error))
        patches = [
            patch.object(linux_session, 'load_image', return_value=(manifest, object())),
            patch.object(linux_session, 'find_usb', side_effect=find_usb),
            patch.object(linux_session, 'boot_image', boot_image),
            patch.object(linux_session, 'wait_gadget', return_value=gadget),
            patch.object(linux_session, 'capture_serial', side_effect=capture),
            patch.object(linux_session, 'report_from_serial', report),
            patch.object(linux_session, 'wait_android_path', wait_android),
            patch.object(linux_session, 'run_fastboot', run_fastboot),
            patch.object(linux_session.time, 'monotonic', side_effect=lambda: now[0]),
            patch.object(linux_session.ram_report, 'stock'),
            patch.object(linux_session.ram_report, 'power'),
            patch.object(linux_session.survey, 'adb', adb_mock),
            patch.object(linux_session.survey, 'summary',
                         return_value={'battery_percent': '77', 'slot': stock_slot}),
            patch.object(linux_session.survey, 'query', return_value='QUERY'),
            patch.object(linux_session.verify, 'check_run'),
        ]
        if not real_bootloader_values:
            patches.append(patch.object(
                linux_session, 'bootloader_values', return_value=loader))
        if not real_fastboot_wait:
            patches.append(patch.object(linux_session, 'wait_classic_fastboot', wait_classic))
        if not real_safe_return:
            patches.append(patch.object(linux_session, 'safe_android_return', safe_return))
        if sleep_step:
            patches.append(patch.object(
                linux_session.time, 'sleep',
                side_effect=lambda _: now.__setitem__(0, now[0]+sleep_step)))
        if not real_require_tools:
            patches.append(patch.object(linux_session, 'require_tools'))
        patches.append(patch.object(linux_session, 'ROOT', root))
        stack = self.enterContext(contextlib.ExitStack())
        for item in patches:
            stack.enter_context(item)
        return SimpleNamespace(root=root, image=image, obs=root/obs_name, boot_image=boot_image,
                               safe_return=safe_return, run_fastboot=run_fastboot,
                               fastboot_calls=fastboot_calls, adb=adb_mock,
                               wait_classic=wait_classic, wait_android=wait_android,
                               used_dir=root/'artifacts'/'astonc-local'/'used',
                               boot_sha=boot_sha)

    def test_preflight_failure_does_not_touch_fastboot(self):
        controls = self.prepare(loader={'values': {}, 'confirmed_ab': {}},
                                adb_listing=HEADER)
        with self.assertRaises(ValueError):
            linux_session.run_session(controls.image, controls.obs)
        controls.run_fastboot.assert_not_called()
        controls.safe_return.assert_not_called()
        self.assertFalse((controls.obs/'recovery.json').exists())

    def test_missing_fastboot_stops_before_any_device_command(self):
        controls = self.prepare(loader=None, real_require_tools=True)
        with patch.object(linux_session.shutil, 'which', side_effect=lambda name: (
                None if name == 'fastboot' else '/usr/bin/'+name)):
            with contextlib.redirect_stderr(io.StringIO()), \
                 self.assertRaisesRegex(ValueError, 'fastboot is not available'):
                linux_session.run_session(controls.image, controls.obs)
        controls.adb.assert_not_called()
        controls.run_fastboot.assert_not_called()
        controls.safe_return.assert_not_called()
        self.assertFalse((controls.obs/'recovery.json').exists())

    def test_failed_device_listing_aborts_before_boot(self):
        data, slots = bootloader_data('b')

        def fastboot(args, timeout=30):
            return SimpleNamespace(returncode=1,
                                   stdout=f'{PRIVATE}\tfastboot\n', stderr='')

        run_fastboot = Mock(side_effect=fastboot)
        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                real_fastboot_wait=True, run_fastboot=run_fastboot)
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'Fastboot device listing failed'):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_not_called()
        self.assertEqual([call.args[0] for call in run_fastboot.call_args_list],
                         [['devices']])

    def test_symlink_switch_cannot_change_boot_image(self):
        data, slots = bootloader_data('b')
        controls = self.prepare(dict(values=data, confirmed_ab=slots))
        link = controls.root/'latest'
        link.symlink_to(controls.image, target_is_directory=True)
        other = controls.root/'other-image'
        other.mkdir()
        (other/'boot.img').write_bytes(b'other')

        def switch(*args, **kwargs):
            link.unlink()
            link.symlink_to(other, target_is_directory=True)
            return linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)

        controls.wait_classic.side_effect = switch
        obs = controls.root/'obs'
        result, _ = linux_session.run_session(link, obs)
        self.assertEqual(result, obs.resolve())
        controls.boot_image.assert_called_once_with(
            PRIVATE, controls.image.resolve()/'boot.img')
        used = json.loads((obs/'used.json').read_text())['result']
        self.assertEqual(used['sha256'], controls.boot_sha)

    def test_boot_image_change_is_detected_before_boot(self):
        data, slots = bootloader_data('b')
        controls = self.prepare(dict(values=data, confirmed_ab=slots))

        def modify(*args, **kwargs):
            (controls.image/'boot.img').write_bytes(b'evil')
            return linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)

        controls.wait_classic.side_effect = modify
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'boot image changed after verification'):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_not_called()

    def test_timed_out_image_cannot_be_reused_from_another_observation(self):
        data, slots = bootloader_data('b')
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        first = self.prepare(dict(values=data, confirmed_ab=slots),
                             work_root=root, obs_name='first',
                             boot_error='Fastboot boot timed out')
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'Fastboot boot timed out'):
            linux_session.run_session(first.image, first.obs)
        first.boot_image.assert_called_once()
        self.assertTrue((first.used_dir/TAG).is_file())
        subdir = root/'subdir'
        subdir.mkdir()
        old_cwd = os.getcwd()
        try:
            os.chdir(subdir)
            second = self.prepare(dict(values=data, confirmed_ab=slots),
                                  work_root=root, obs_name='second')
            with contextlib.redirect_stderr(io.StringIO()), \
                 self.assertRaisesRegex(ValueError, 'already been requested'):
                linux_session.run_session(second.image, second.obs)
        finally:
            os.chdir(old_cwd)
        second.adb.assert_not_called()
        second.boot_image.assert_not_called()

    def test_registry_symlink_stops_before_device_commands(self):
        data, slots = bootloader_data('b')
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        target = root/'target'
        target.mkdir()
        os.chmod(target, 0o755)
        local = root/'artifacts'/'astonc-local'
        local.mkdir(parents=True)
        os.chmod(local, 0o700)
        (local/'used').symlink_to(target, target_is_directory=True)
        controls = self.prepare(dict(values=data, confirmed_ab=slots), work_root=root)
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaises(ValueError):
            linux_session.run_session(controls.image, controls.obs)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o755)
        controls.adb.assert_not_called()
        controls.run_fastboot.assert_not_called()
        controls.safe_return.assert_not_called()

    def test_readonly_registry_fails_before_device_commands(self):
        data, slots = bootloader_data('b')
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        used = root/'artifacts'/'astonc-local'/'used'
        used.mkdir(parents=True)
        os.chmod(used.parent, 0o700)
        os.chmod(used, 0o500)
        controls = self.prepare(dict(values=data, confirmed_ab=slots), work_root=root)
        try:
            with contextlib.redirect_stderr(io.StringIO()), \
                 self.assertRaisesRegex(ValueError, 'registry directory is not writable'):
                linux_session.run_session(controls.image, controls.obs)
        finally:
            os.chmod(used, 0o700)
        controls.adb.assert_not_called()
        controls.run_fastboot.assert_not_called()
        controls.safe_return.assert_not_called()

    def test_readonly_mount_registry_fails_before_device_commands(self):
        data, slots = bootloader_data('b')
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        used = root/'artifacts'/'astonc-local'/'used'
        used.mkdir(parents=True)
        os.chmod(used.parent, 0o700)
        os.chmod(used, 0o700)
        controls = self.prepare(dict(values=data, confirmed_ab=slots), work_root=root)
        real_open = os.open

        def mount_error(path, flags, mode=0o777, *, dir_fd=None):
            if Path(path).is_relative_to(used):
                raise OSError(errno.EROFS, 'Read-only file system')
            return real_open(path, flags, mode, dir_fd=dir_fd)

        with patch.object(linux_session.os, 'open', side_effect=mount_error):
            with contextlib.redirect_stderr(io.StringIO()), \
                 self.assertRaisesRegex(ValueError, 'registry directory is not writable'):
                linux_session.run_session(controls.image, controls.obs)
        controls.adb.assert_not_called()
        controls.run_fastboot.assert_not_called()
        controls.safe_return.assert_not_called()

    def test_short_capture_timeout_waits_for_late_fastboot_return(self):
        data, slots = bootloader_data('b')
        clock = [1000]

        def fastboot(args, timeout=30):
            if args == ['devices']:
                ready = clock[0] <= 1000 or clock[0] >= 1100
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n' if ready else '',
                                       stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            self.fail(args)

        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                return_to=True, clock=clock, capture_advance=20,
                                sleep_step=20, real_fastboot_wait=True,
                                run_fastboot=Mock(side_effect=fastboot))
        result, manifest = linux_session.run_session(
            controls.image, controls.obs, timeout=20)
        self.assertEqual(result, controls.obs.resolve())
        self.assertGreaterEqual(clock[0], 1100)
        controls.safe_return.assert_not_called()
        self.assertFalse((controls.obs/'recovery.json').exists())

    def test_interrupt_during_return_fastboot_keeps_deadline(self):
        data, slots = bootloader_data('b')
        clock = [0]
        state = {'phase': 'android', 'reboots': 0, 'lock_checked': False}

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                if state['phase'] in ('android', 'returning'):
                    return HEADER+PHONE
                return HEADER
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                state['phase'] = 'bootloader'
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                return '1\n'
            self.fail(args)

        def fastboot(args, timeout=30):
            if args == ['devices']:
                if not state['lock_checked'] and 110 <= clock[0] < 115:
                    lock = (linux_session.ROOT / linux_session.usb_identity.DEFAULT
                            / 'session.lock')
                    fd = os.open(lock, os.O_RDWR)
                    try:
                        with self.assertRaises(BlockingIOError):
                            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    finally:
                        os.close(fd)
                    state['lock_checked'] = True
                ready = clock[0] >= 115
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n' if ready else '',
                                       stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                state['reboots'] += 1
                state['phase'] = 'returning'
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                return_to=True, real_safe_return=True,
                                clock=clock, capture_advance=100, sleep_step=5,
                                run_fastboot=Mock(side_effect=fastboot),
                                adb_handler=adb)
        boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)
        waits = []

        def wait_classic(*args, **kwargs):
            waits.append(args)
            if len(waits) == 1:
                return boot_usb
            clock[0] = 105
            raise KeyboardInterrupt()

        controls.wait_classic.side_effect = wait_classic
        original = linux_session.safe_android_return
        deadlines = []

        def recovery(*args, **kwargs):
            deadlines.append(args[2])
            return original(*args, **kwargs)

        with patch.object(linux_session, 'safe_android_return', side_effect=recovery), \
             contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaises(KeyboardInterrupt):
            linux_session.run_session(controls.image, controls.obs)
        self.assertEqual(len(waits), 2)
        self.assertEqual(waits[1][2], 140)
        self.assertEqual(deadlines, [140])
        self.assertGreaterEqual(clock[0], 115)
        self.assertTrue(state['lock_checked'])
        self.assertEqual(state['reboots'], 1)
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'android_returned'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stage'], 'return_fastboot')
        self.assertEqual(failure['failure']['kind'], 'interrupt')
        self.assertEqual(failure['capture'], 'parsed')
        self.assertEqual(failure['device'], {'android': 'ready', 'fastboot': 'ready'})
        self.assertEqual(failure['command'],
                         {'bootloader_request': True, 'ram_boot': True,
                          'return_reboot': True})
        self.assertEqual(failure['reboot'],
                         {'attempted': True, 'rebooted': True, 'failed': False})

    def test_slow_adb_command_counts_toward_transition_deadline(self):
        data, slots = bootloader_data('b')
        clock = [1000]
        state = {'phase': 'android', 'reboots': 0}

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                if state['phase'] == 'android':
                    return HEADER+PHONE
                if state['phase'] == 'switching':
                    return HEADER+PHONE if clock[0] < 1030 else HEADER
                if state['phase'] == 'returning':
                    return HEADER+PHONE
                self.fail(args)
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                clock[0] += 15
                state['phase'] = 'switching'
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                return '1\n'
            self.fail(args)

        def fastboot(args, timeout=30):
            if args == ['devices']:
                ready = clock[0] >= 1035
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n' if ready else '',
                                       stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                state['reboots'] += 1
                state['phase'] = 'returning'
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                real_safe_return=True, clock=clock, sleep_step=5,
                                run_fastboot=Mock(side_effect=fastboot),
                                adb_handler=adb)
        waits = []

        def wait_classic(*args, **kwargs):
            waits.append(args)
            clock[0] = max(clock[0], 1020)
            raise KeyboardInterrupt()

        controls.wait_classic.side_effect = wait_classic
        original = linux_session.safe_android_return
        deadlines = []

        def recovery(*args, **kwargs):
            deadlines.append(args[2])
            return original(*args, **kwargs)

        with patch.object(linux_session, 'safe_android_return', side_effect=recovery), \
             contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaises(KeyboardInterrupt):
            linux_session.run_session(controls.image, controls.obs)
        self.assertEqual(len(waits), 1)
        self.assertEqual(waits[0][2], 1040)
        self.assertEqual(deadlines, [1040])
        self.assertGreaterEqual(clock[0], 1035)
        self.assertEqual(state['reboots'], 1)
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'android_returned'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stage'], 'confirm_bootloader')
        self.assertEqual(failure['failure']['kind'], 'interrupt')
        self.assertEqual(failure['device'], {'android': 'ready', 'fastboot': 'ready'})
        self.assertEqual(failure['reboot'],
                         {'attempted': True, 'rebooted': True, 'failed': False})

    def test_expired_transition_deadline_skips_bootloader_reboot_command(self):
        data, slots = bootloader_data('b')
        clock = [1000]
        state = {'phase': 'android'}
        adb_calls = []

        def adb(*args, **kwargs):
            adb_calls.append((args, kwargs.get('timeout')))
            if args == ('devices', '-l'):
                return HEADER+PHONE if state['phase'] == 'android' else HEADER
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return ('status: 2\nhealth: 2\nlevel: 77\nscale: 100\n'
                        'temperature: 300\n')
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                state['phase'] = 'bootloader'
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T',
                        'getprop sys.boot_completed'):
                return '1\n' if state['phase'] == 'android' else ''
            self.fail(args)

        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                real_safe_return=True, clock=clock,
                                adb_handler=adb)
        original = linux_session.Session.begin_bootloader_request

        def begin(session):
            original(session)
            clock[0] = 1041

        with patch.object(linux_session.Session, 'begin_bootloader_request', begin), \
             contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'Fastboot deadline expired'):
            linux_session.run_session(controls.image, controls.obs)
        reboot_calls = [timeout for args, timeout in adb_calls
                        if args == ('-s', PRIVATE, 'reboot', 'bootloader')]
        self.assertEqual(reboot_calls, [])
        controls.boot_image.assert_not_called()
        controls.run_fastboot.assert_not_called()
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'already_android'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stage'], 'request_bootloader')
        self.assertEqual(failure['failure']['message'], 'Fastboot deadline expired')
        self.assertFalse(failure['returned_on_time'])
        self.assertEqual(failure['command'],
                         {'bootloader_request': True, 'ram_boot': False,
                          'return_reboot': False})
        self.assertEqual(failure['reboot'],
                         {'attempted': False, 'rebooted': False, 'failed': False})
        lock = controls.root / linux_session.usb_identity.DEFAULT / 'session.lock'
        fd = os.open(lock, os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(fd)

    def test_signal_at_stage_boundary_still_bounded_and_released(self):
        for mode, signum in (
            ('interrupt', None),
            ('signal', signal.SIGHUP),
            ('signal', signal.SIGTERM),
        ):
            with self.subTest(mode=mode, signum=signum):
                original = signal.getsignal(signum) if signum is not None else None
                data, slots = bootloader_data('b')
                clock = [1000]
                state = {'phase': 'android', 'raise_clock': False}

                def adb(*args, **kwargs):
                    if args == ('devices', '-l'):
                        return HEADER+PHONE if state['phase'] == 'android' else HEADER
                    if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                        return ''
                    if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                        return ('status: 2\nhealth: 2\nlevel: 77\nscale: 100\n'
                                'temperature: 300\n')
                    if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                        state['phase'] = 'bootloader'
                        return ''
                    if args == ('-s', PRIVATE, 'shell', '-T',
                                'getprop sys.boot_completed'):
                        return '1\n'
                    self.fail(args)

                def fastboot(args, timeout=30):
                    if clock[0] > 1150:
                        raise AssertionError('recovery wait was not bounded')
                    if args == ['devices']:
                        return SimpleNamespace(returncode=0, stdout='', stderr='')
                    self.fail(args)

                controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                        return_to=True, real_safe_return=True,
                                        clock=clock, capture_advance=100, sleep_step=5,
                                        run_fastboot=Mock(side_effect=fastboot),
                                        adb_handler=adb)

                def report(*args, **kwargs):
                    state['raise_clock'] = True
                    return {'matches': 2}

                def monotonic():
                    if state['raise_clock']:
                        state['raise_clock'] = False
                        if signum is not None:
                            signal.raise_signal(signum)
                        raise KeyboardInterrupt()
                    return clock[0]

                with patch.object(linux_session, 'report_from_serial',
                                  side_effect=report), \
                     patch.object(linux_session.time, 'monotonic',
                                  side_effect=monotonic), \
                     contextlib.redirect_stderr(io.StringIO()):
                    if signum is None:
                        with self.assertRaises(KeyboardInterrupt):
                            linux_session.run_session(controls.image, controls.obs)
                    else:
                        with self.assertRaises(SystemExit) as caught:
                            linux_session.run_session(controls.image, controls.obs)
                        self.assertEqual(caught.exception.code, 128 + signum)
                if signum is not None:
                    self.assertEqual(signal.getsignal(signum), original)
                self.assertEqual(clock[0], 1110)
                self.assertEqual(
                    json.loads((controls.obs/'recovery.json').read_text())['result'],
                    {'status': 'not_found'})
                failure = json.loads((controls.obs/'failure.json').read_text())['result']
                self.assertEqual(failure['stage'], 'capture')
                self.assertEqual(failure['capture'], 'parsed')
                self.assertEqual(failure['failure']['kind'],
                                 'signal' if signum is not None else 'interrupt')
                if signum is not None:
                    self.assertEqual(failure['failure']['signal'], signum)
                self.assertEqual(failure['device'],
                                 {'android': 'offline', 'fastboot': 'absent'})
                lock = (controls.root / linux_session.usb_identity.DEFAULT
                        / 'session.lock')
                fd = os.open(lock, os.O_RDWR)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                finally:
                    os.close(fd)

    def test_late_fastboot_ready_does_not_start_ram_boot(self):
        data, slots = bootloader_data('b')
        clock = [1000]
        state = {'phase': 'android'}
        timeouts = []

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                return HEADER+PHONE if state['phase'] == 'android' else HEADER
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                state['phase'] = 'bootloader'
                clock[0] = 1039
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                return '1\n'
            self.fail(args)

        def fastboot(args, timeout=30):
            if args == ['devices']:
                timeouts.append(timeout)
                if len(timeouts) > 1:
                    self.fail(args)
                clock[0] += 5
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n', stderr='')
            self.fail(args)

        run_fastboot = Mock(side_effect=fastboot)
        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                real_fastboot_wait=True, real_safe_return=True,
                                clock=clock, run_fastboot=run_fastboot,
                                adb_handler=adb)
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'classic Fastboot did not appear'):
            linux_session.run_session(controls.image, controls.obs)
        self.assertEqual(len(timeouts), 1)
        self.assertLessEqual(timeouts[0], 1)
        self.assertEqual([entry.args[0] for entry in run_fastboot.call_args_list],
                         [['devices']])
        controls.boot_image.assert_not_called()
        self.assertGreaterEqual(clock[0], 1040)
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'not_found'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stage'], 'confirm_bootloader')
        self.assertEqual(failure['capture'], 'not_started')
        self.assertEqual(failure['failure']['message'],
                         'classic Fastboot did not appear')
        self.assertEqual(failure['command'],
                         {'bootloader_request': True, 'ram_boot': False,
                          'return_reboot': False})
        self.assertEqual(failure['device'],
                         {'android': 'offline', 'fastboot': 'expired'})

    def test_late_fastboot_ready_in_recovery_does_not_reboot(self):
        data, slots = bootloader_data('b')
        clock = [0]
        state = {'phase': 'android', 'booted': False, 'interrupted': False,
                 'late': False, 'reboots': 0}
        timeouts = []

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                if state['phase'] in ('android', 'returning'):
                    return HEADER+PHONE
                return HEADER
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                state['phase'] = 'bootloader'
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                return '1\n'
            self.fail(args)

        def fastboot(args, timeout=30):
            if args == ['devices']:
                timeouts.append(timeout)
                if not state['booted']:
                    return SimpleNamespace(returncode=0,
                                           stdout=f'{PRIVATE}\tfastboot\n', stderr='')
                if not state['late'] and clock[0] == 135:
                    state['late'] = True
                    clock[0] = 145
                    return SimpleNamespace(returncode=0,
                                           stdout=f'{PRIVATE}\tfastboot\n', stderr='')
                if clock[0] < 140:
                    return SimpleNamespace(returncode=0, stdout='', stderr='')
                self.fail(('Fastboot query after deadline', clock[0]))
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                if state['booted']:
                    self.fail(args)
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                state['reboots'] += 1
                state['phase'] = 'returning'
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                return_to=True, real_fastboot_wait=True,
                                real_safe_return=True, clock=clock,
                                capture_advance=100, run_fastboot=Mock(side_effect=fastboot),
                                adb_handler=adb)
        original_boot = controls.boot_image.side_effect

        def boot(serial, path):
            state['booted'] = True
            return original_boot(serial, path)

        controls.boot_image.side_effect = boot

        def sleep(duration):
            clock[0] += 5
            if not state['interrupted'] and clock[0] == 105:
                state['interrupted'] = True
                raise KeyboardInterrupt()

        with patch.object(linux_session.time, 'sleep', side_effect=sleep), \
             contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaises(KeyboardInterrupt):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_called_once()
        self.assertTrue(state['late'])
        self.assertEqual(state['reboots'], 0)
        self.assertEqual(clock[0], 145)
        self.assertGreater(timeouts[-1], 0)
        self.assertLessEqual(timeouts[-1], 5)
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'not_found'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stage'], 'return_fastboot')
        self.assertEqual(failure['failure']['kind'], 'interrupt')
        self.assertEqual(failure['capture'], 'parsed')
        self.assertEqual(failure['command'],
                         {'bootloader_request': True, 'ram_boot': True,
                          'return_reboot': False})
        self.assertEqual(failure['device'],
                         {'android': 'offline', 'fastboot': 'expired'})

    def test_identity_conflict_stops_recovery_without_reauthorization(self):
        data, slots = bootloader_data('b')
        state = {'phase': 'android', 'devices': 0, 'reboots': 0}

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                return HEADER+PHONE if state['phase'] == 'android' else HEADER
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                state['phase'] = 'bootloader'
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                return '1\n'
            self.fail(args)

        def fastboot(args, timeout=30):
            if args == ['devices']:
                state['devices'] += 1
                text = ('OTHER\tfastboot\n' if state['devices'] == 1
                        else f'{PRIVATE}\tfastboot\n')
                return SimpleNamespace(returncode=0, stdout=text, stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                state['reboots'] += 1
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        run_fastboot = Mock(side_effect=fastboot)
        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                real_fastboot_wait=True, real_safe_return=True,
                                run_fastboot=run_fastboot, adb_handler=adb)
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'different Fastboot device'):
            linux_session.run_session(controls.image, controls.obs)
        self.assertEqual(state['devices'], 1)
        self.assertEqual(state['reboots'], 0)
        controls.boot_image.assert_not_called()
        self.assertEqual([entry.args[0] for entry in run_fastboot.call_args_list],
                         [['devices']])
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'other_device'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stage'], 'confirm_bootloader')
        self.assertEqual(failure['stop_reason'], 'other_device')
        self.assertEqual(failure['capture'], 'not_started')
        self.assertEqual(failure['failure']['message'], 'different Fastboot device')
        self.assertEqual(failure['device'],
                         {'android': 'unknown', 'fastboot': 'wrong'})
        self.assertEqual(failure['command'],
                         {'bootloader_request': True, 'ram_boot': False,
                          'return_reboot': False})

    def test_fastboot_unknown_stops_recovery_without_requery(self):
        data, slots = bootloader_data('b')
        state = {'phase': 'android', 'devices': 0, 'reboots': 0}

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                return HEADER+PHONE if state['phase'] == 'android' else HEADER
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                state['phase'] = 'bootloader'
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                return '1\n'
            self.fail(args)

        def fastboot(args, timeout=30):
            if args == ['devices']:
                state['devices'] += 1
                if state['devices'] == 1:
                    return SimpleNamespace(returncode=1, stdout='', stderr='')
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                state['reboots'] += 1
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        run_fastboot = Mock(side_effect=fastboot)
        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                real_fastboot_wait=True, real_safe_return=True,
                                run_fastboot=run_fastboot, adb_handler=adb)
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'Fastboot device listing failed'):
            linux_session.run_session(controls.image, controls.obs)
        self.assertEqual(state['devices'], 1)
        self.assertEqual(state['reboots'], 0)
        controls.boot_image.assert_not_called()
        self.assertEqual([entry.args[0] for entry in run_fastboot.call_args_list],
                         [['devices']])
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'unconfirmed'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stage'], 'confirm_bootloader')
        self.assertEqual(failure['stop_reason'], 'unconfirmed')
        self.assertEqual(failure['failure']['message'], 'Fastboot device listing failed')

    def test_second_pass_query_failure_recovers_to_original_android(self):
        data, slots = bootloader_data('b')
        state = {'phase': 'android', 'failed': False, 'reboots': 0}
        commands = []

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                return HEADER+PHONE if state['phase'] in ('android', 'returning') else HEADER
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                state['phase'] = 'bootloader'
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                return '1\n'
            self.fail(args)

        def fastboot(args, timeout=30):
            commands.append(tuple(args))
            if args == ['devices']:
                return SimpleNamespace(
                    returncode=0,
                    stdout=f'{PRIVATE}\tfastboot\n' if state['phase'] == 'bootloader' else '',
                    stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            if args[:3] == ['-s', PRIVATE, 'getvar']:
                name = args[3]
                if not state['failed']:
                    state['failed'] = True
                    raise ValueError('Fastboot command could not run')
                return SimpleNamespace(returncode=0,
                                       stdout=f'{name}: {data[name]}\n', stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                state['reboots'] += 1
                state['phase'] = 'returning'
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        run_fastboot = Mock(side_effect=fastboot)
        controls = self.prepare(None, real_fastboot_wait=True,
                                real_bootloader_values=True,
                                real_safe_return=True,
                                run_fastboot=run_fastboot, adb_handler=adb)
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'Fastboot command could not run'):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_not_called()
        self.assertEqual(state['reboots'], 1)
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'android_returned'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stage'], 'confirm_stock')
        self.assertIsNone(failure['stop_reason'])
        self.assertEqual(failure['capture'], 'not_started')
        self.assertEqual(failure['command'],
                         {'bootloader_request': True, 'ram_boot': False,
                          'return_reboot': True})
        self.assertIn(('devices',), commands)
        self.assertEqual([call for call in commands if len(call) > 1 and call[0] == 'boot'], [])
        self.assertFalse(any(len(call) > 1 and 'boot' in call for call in commands))
        self.assertEqual([call for call in commands
                          if call == ('-s', PRIVATE, 'reboot')],
                         [('-s', PRIVATE, 'reboot')])
        self.assertTrue(all(call[:2] == ('-s', PRIVATE)
                            for call in commands if call[0] == '-s'))

    def test_slot_change_stops_in_fastboot_without_commands(self):
        data, slots = bootloader_data('b')
        state = {'phase': 'android', 'current_slot_reads': 0, 'reboots': 0}
        commands = []

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                return HEADER+PHONE if state['phase'] == 'android' else HEADER
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                state['phase'] = 'bootloader'
                return ''
            self.fail(args)

        def fastboot(args, timeout=30):
            commands.append(tuple(args))
            if args == ['devices']:
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            if args[:3] == ['-s', PRIVATE, 'getvar']:
                name = args[3]
                value = data[name]
                if name == 'current-slot':
                    state['current_slot_reads'] += 1
                    if state['current_slot_reads'] == 2:
                        value = 'a'
                return SimpleNamespace(returncode=0,
                                       stdout=f'{name}: {value}\n', stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                state['reboots'] += 1
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        run_fastboot = Mock(side_effect=fastboot)
        controls = self.prepare(None, real_fastboot_wait=True,
                                real_bootloader_values=True,
                                real_safe_return=True,
                                run_fastboot=run_fastboot, adb_handler=adb)
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'inconsistent A/B observations'):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_not_called()
        self.assertEqual(state['reboots'], 0)
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'slot_conflict'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stage'], 'confirm_stock')
        self.assertEqual(failure['stop_reason'], 'slot_conflict')
        self.assertEqual(failure['capture'], 'not_started')
        self.assertEqual(failure['command'],
                         {'bootloader_request': True, 'ram_boot': False,
                          'return_reboot': False})
        self.assertEqual([call for call in commands
                          if call == ('-s', PRIVATE, 'reboot')], [])
        self.assertEqual([call for call in commands if call[0] == 'boot'], [])
        self.assertTrue(all(call[:2] == ('-s', PRIVATE)
                            for call in commands if call[0] == '-s'))
        self.assertEqual(state['current_slot_reads'], 2)

    def test_confirmed_mode_conflict_survives_later_query_failure(self):
        data, slots = bootloader_data('b')
        state = {'phase': 'android', 'mode_queries': 0, 'reboots': 0}
        commands = []

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                return HEADER+PHONE if state['phase'] == 'android' else HEADER
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                state['phase'] = 'bootloader'
                return ''
            self.fail(args)

        def fastboot(args, timeout=30):
            commands.append(tuple(args))
            if args == ['devices']:
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'product']:
                return SimpleNamespace(returncode=0, stdout='product: kalama\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                state['mode_queries'] += 1
                value = 'no' if state['mode_queries'] == 1 else 'yes'
                return SimpleNamespace(returncode=0,
                                       stdout=f'is-userspace: {value}\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'unlocked']:
                raise ValueError('unlocked query failed')
            if args == ['-s', PRIVATE, 'reboot']:
                state['reboots'] += 1
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        run_fastboot = Mock(side_effect=fastboot)
        controls = self.prepare(None, real_fastboot_wait=True,
                                real_bootloader_values=True,
                                real_safe_return=True,
                                run_fastboot=run_fastboot, adb_handler=adb)
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'fastbootd is not classic Fastboot'):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_not_called()
        self.assertEqual(state['mode_queries'], 2)
        self.assertEqual(state['reboots'], 0)
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'wrong_mode'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stage'], 'confirm_stock')
        self.assertEqual(failure['stop_reason'], 'wrong_mode')
        self.assertEqual(failure['capture'], 'not_started')
        self.assertEqual(failure['device'], {'android': 'unknown', 'fastboot': 'userspace'})
        self.assertEqual(failure['command'],
                         {'bootloader_request': True, 'ram_boot': False,
                          'return_reboot': False})
        self.assertIn(('-s', PRIVATE, 'getvar', 'unlocked'), commands)
        self.assertEqual([call for call in commands
                          if call == ('-s', PRIVATE, 'reboot')], [])

    def test_confirmed_slot_conflict_survives_later_query_failure(self):
        data, slots = bootloader_data('b')
        state = {'phase': 'android', 'current_slot_reads': 0,
                 'slot_successful_reads': 0, 'reboots': 0}
        commands = []

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                return HEADER+PHONE if state['phase'] == 'android' else HEADER
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                state['phase'] = 'bootloader'
                return ''
            self.fail(args)

        def fastboot(args, timeout=30):
            commands.append(tuple(args))
            if args == ['devices']:
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'slot-successful:a']:
                state['slot_successful_reads'] += 1
                if state['slot_successful_reads'] == 2:
                    raise ValueError('slot query failed')
                return SimpleNamespace(returncode=0,
                                       stdout='slot-successful:a: yes\n', stderr='')
            if args[:3] == ['-s', PRIVATE, 'getvar']:
                name = args[3]
                value = data[name]
                if name == 'current-slot':
                    state['current_slot_reads'] += 1
                    if state['current_slot_reads'] == 2:
                        value = 'a'
                return SimpleNamespace(returncode=0,
                                       stdout=f'{name}: {value}\n', stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                state['reboots'] += 1
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        run_fastboot = Mock(side_effect=fastboot)
        controls = self.prepare(None, real_fastboot_wait=True,
                                real_bootloader_values=True,
                                real_safe_return=True,
                                run_fastboot=run_fastboot, adb_handler=adb)
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'inconsistent A/B observations'):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_not_called()
        self.assertEqual(state['current_slot_reads'], 2)
        self.assertEqual(state['slot_successful_reads'], 2)
        self.assertEqual(state['reboots'], 0)
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'slot_conflict'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stage'], 'confirm_stock')
        self.assertEqual(failure['stop_reason'], 'slot_conflict')
        self.assertEqual(failure['capture'], 'not_started')
        self.assertEqual(failure['command'],
                         {'bootloader_request': True, 'ram_boot': False,
                          'return_reboot': False})
        self.assertEqual([call for call in commands
                          if call == ('-s', PRIVATE, 'reboot')], [])

    def test_product_conflict_survives_later_query_failure(self):
        data, slots = bootloader_data('b')
        state = {'phase': 'android', 'reboots': 0}
        commands = []

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                return HEADER+PHONE if state['phase'] == 'android' else HEADER
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                state['phase'] = 'bootloader'
                return ''
            self.fail(args)

        def fastboot(args, timeout=30):
            commands.append(tuple(args))
            if args == ['devices']:
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'product']:
                return SimpleNamespace(returncode=0, stdout='product: other\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'unlocked']:
                raise ValueError('unlocked query failed')
            if args == ['-s', PRIVATE, 'reboot']:
                state['reboots'] += 1
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        run_fastboot = Mock(side_effect=fastboot)
        controls = self.prepare(None, real_fastboot_wait=True,
                                real_bootloader_values=True,
                                real_safe_return=True,
                                run_fastboot=run_fastboot, adb_handler=adb)
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'unexpected bootloader field product'):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_not_called()
        self.assertEqual(state['reboots'], 0)
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'other_device'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stage'], 'confirm_stock')
        self.assertEqual(failure['stop_reason'], 'other_device')
        self.assertEqual(failure['command'],
                         {'bootloader_request': True, 'ram_boot': False,
                          'return_reboot': False})
        self.assertIn(('-s', PRIVATE, 'getvar', 'unlocked'), commands)
        self.assertEqual([call for call in commands
                          if call == ('-s', PRIVATE, 'reboot')], [])

    def test_stock_slot_conflict_survives_later_query_failure(self):
        data, slots = bootloader_data('b')
        state = {'phase': 'android', 'reboots': 0}
        commands = []

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                return HEADER+PHONE if state['phase'] == 'android' else HEADER
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                state['phase'] = 'bootloader'
                return ''
            self.fail(args)

        def fastboot(args, timeout=30):
            commands.append(tuple(args))
            if args == ['devices']:
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'slot-successful:a']:
                raise ValueError('slot query failed')
            if args[:3] == ['-s', PRIVATE, 'getvar']:
                name = args[3]
                value = 'a' if name == 'current-slot' else data[name]
                return SimpleNamespace(returncode=0,
                                       stdout=f'{name}: {value}\n', stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                state['reboots'] += 1
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        run_fastboot = Mock(side_effect=fastboot)
        controls = self.prepare(None, real_fastboot_wait=True,
                                real_bootloader_values=True,
                                real_safe_return=True,
                                run_fastboot=run_fastboot, adb_handler=adb)
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'Android and Fastboot slots differ'):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_not_called()
        self.assertEqual(state['reboots'], 0)
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'slot_conflict'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stage'], 'confirm_stock')
        self.assertEqual(failure['stop_reason'], 'slot_conflict')
        self.assertEqual(failure['command'],
                         {'bootloader_request': True, 'ram_boot': False,
                          'return_reboot': False})
        self.assertIn(('-s', PRIVATE, 'getvar', 'slot-successful:a'), commands)
        self.assertEqual([call for call in commands
                          if call == ('-s', PRIVATE, 'reboot')], [])

    def test_first_entry_invalid_slot_state_survives_later_failure(self):
        data, slots = bootloader_data('b')
        state = {'phase': 'android', 'reboots': 0}
        commands = []

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                return HEADER+PHONE if state['phase'] == 'android' else HEADER
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                state['phase'] = 'bootloader'
                return ''
            self.fail(args)

        def fastboot(args, timeout=30):
            commands.append(tuple(args))
            if args == ['devices']:
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            if args[:3] == ['-s', PRIVATE, 'getvar']:
                name = args[3]
                if name == 'partition-size:boot_a':
                    raise ValueError('partition query failed')
                value = data[name]
                if name == 'slot-unbootable:b':
                    value = 'yes'
                return SimpleNamespace(returncode=0,
                                       stdout=f'{name}: {value}\n', stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                state['reboots'] += 1
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        run_fastboot = Mock(side_effect=fastboot)
        controls = self.prepare(None, real_fastboot_wait=True,
                                real_bootloader_values=True,
                                real_safe_return=True,
                                run_fastboot=run_fastboot, adb_handler=adb)
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'unexpected bootloader slot state'):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_not_called()
        self.assertEqual(state['reboots'], 0)
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'slot_conflict'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stage'], 'confirm_stock')
        self.assertEqual(failure['stop_reason'], 'slot_conflict')
        self.assertEqual(failure['capture'], 'not_started')
        self.assertIn(('-s', PRIVATE, 'getvar', 'slot-unbootable:b'), commands)
        self.assertEqual([call for call in commands
                          if call == ('-s', PRIVATE, 'reboot')], [])

    def test_return_retry_change_survives_later_partition_failure(self):
        data, slots = bootloader_data('b')
        state = {'phase': 'android', 'booted': False, 'reboots': 0}
        commands = []

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                return HEADER+PHONE if state['phase'] == 'android' else HEADER
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                state['phase'] = 'bootloader'
                return ''
            self.fail(args)

        def fastboot(args, timeout=30):
            commands.append(tuple(args))
            if args == ['devices']:
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            if args[:3] == ['-s', PRIVATE, 'getvar']:
                name = args[3]
                if state['booted'] and name == 'partition-size:boot_a':
                    raise ValueError('partition query failed')
                value = data[name]
                if state['booted'] and name == 'snapshot-update-status':
                    value = 'pending'
                if state['booted'] and name == 'slot-retry-count:b':
                    value = '7'
                return SimpleNamespace(returncode=0,
                                       stdout=f'{name}: {value}\n', stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                state['reboots'] += 1
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        run_fastboot = Mock(side_effect=fastboot)
        controls = self.prepare(None, return_to=True, real_fastboot_wait=True,
                                real_bootloader_values=True,
                                real_safe_return=True,
                                run_fastboot=run_fastboot, adb_handler=adb)
        original_boot = controls.boot_image.side_effect

        def boot(serial, path):
            state['booted'] = True
            return original_boot(serial, path)

        controls.boot_image.side_effect = boot
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'bootloader observations changed'):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_called_once()
        self.assertEqual(state['reboots'], 0)
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'slot_conflict'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stage'], 'return_fastboot')
        self.assertEqual(failure['stop_reason'], 'slot_conflict')
        self.assertEqual(failure['capture'], 'parsed')
        self.assertEqual(failure['command'],
                         {'bootloader_request': True, 'ram_boot': True,
                          'return_reboot': False})
        self.assertIn(('-s', PRIVATE, 'getvar', 'partition-size:boot_a'), commands)
        self.assertEqual([call for call in commands
                          if call == ('-s', PRIVATE, 'reboot')], [])

    def test_fastboot_conflict_reached_by_interrupt_does_not_reboot(self):
        data, slots = bootloader_data('b')
        for kind, interrupt, expected_recovery, expected_reason in (
            ('mode', 'ctrl-c', 'wrong_mode', 'wrong_mode'),
            ('slot', 'sigterm', 'slot_conflict', 'slot_conflict'),
        ):
            with self.subTest(kind=kind):
                state = {'phase': 'android', 'reboots': 0, 'mode_queries': 0,
                         'current_slot_reads': 0}
                commands = []

                def adb(*args, **kwargs):
                    if args == ('devices', '-l'):
                        return HEADER+PHONE if state['phase'] == 'android' else HEADER
                    if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                        return ''
                    if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                        return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
                    if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                        state['phase'] = 'bootloader'
                        return ''
                    self.fail(args)

                def fastboot(args, timeout=30):
                    commands.append(tuple(args))
                    if args == ['devices']:
                        return SimpleNamespace(returncode=0,
                                               stdout=f'{PRIVATE}\tfastboot\n', stderr='')
                    if args == ['-s', PRIVATE, 'getvar', 'product']:
                        return SimpleNamespace(returncode=0,
                                               stdout='product: kalama\n', stderr='')
                    if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                        state['mode_queries'] += 1
                        value = ('no' if kind == 'slot' or state['mode_queries'] == 1
                                 else 'yes')
                        return SimpleNamespace(returncode=0,
                                               stdout=f'is-userspace: {value}\n', stderr='')
                    if args == ['-s', PRIVATE, 'getvar', 'unlocked']:
                        if kind == 'mode':
                            raise KeyboardInterrupt()
                    if args == ['-s', PRIVATE, 'getvar', 'slot-successful:a']:
                        if kind == 'slot' and state['current_slot_reads'] == 2:
                            signal.raise_signal(signal.SIGTERM)
                    if args[:3] == ['-s', PRIVATE, 'getvar']:
                        name = args[3]
                        value = data[name]
                        if name == 'current-slot':
                            state['current_slot_reads'] += 1
                            if kind == 'slot' and state['current_slot_reads'] == 2:
                                value = 'a'
                        return SimpleNamespace(returncode=0,
                                               stdout=f'{name}: {value}\n', stderr='')
                    if args == ['-s', PRIVATE, 'reboot']:
                        state['reboots'] += 1
                        return SimpleNamespace(returncode=0, stdout='', stderr='')
                    self.fail(args)

                run_fastboot = Mock(side_effect=fastboot)
                controls = self.prepare(None, real_fastboot_wait=True,
                                        real_bootloader_values=True,
                                        real_safe_return=True,
                                        run_fastboot=run_fastboot, adb_handler=adb)
                expected_error = (KeyboardInterrupt if interrupt == 'ctrl-c'
                                  else linux_session.TerminationRequest)
                with contextlib.redirect_stderr(io.StringIO()), \
                     self.assertRaises(expected_error):
                    linux_session.run_session(controls.image, controls.obs)
                controls.boot_image.assert_not_called()
                self.assertEqual(state['reboots'], 0)
                self.assertEqual(
                    json.loads((controls.obs/'recovery.json').read_text())['result'],
                    {'status': expected_recovery})
                failure = json.loads((controls.obs/'failure.json').read_text())['result']
                self.assertEqual(failure['stage'], 'confirm_stock')
                self.assertEqual(failure['stop_reason'], expected_reason)
                self.assertEqual(failure['failure']['kind'],
                                 'interrupt' if interrupt == 'ctrl-c' else 'signal')
                self.assertEqual(failure['command'],
                                 {'bootloader_request': True, 'ram_boot': False,
                                  'return_reboot': False})
                self.assertEqual([call for call in commands
                                  if call == ('-s', PRIVATE, 'reboot')], [])

    def test_bootloader_write_failure_keeps_slot_conflict(self):
        data, slots = bootloader_data('b')
        loader = dict(values=data, confirmed_ab=slots | {'current-slot': 'a'})
        controls = self.prepare(loader, real_safe_return=True)
        original = linux_session.write_observation

        def write(obs, name, result):
            if name == 'bootloader':
                raise OSError(errno.EROFS, 'Read-only file system')
            return original(obs, name, result)

        with patch.object(linux_session, 'write_observation', side_effect=write), \
             contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'inconsistent A/B observations'):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_not_called()
        controls.run_fastboot.assert_not_called()
        self.assertFalse((controls.obs/'bootloader.json').exists())
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'slot_conflict'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stop_reason'], 'slot_conflict')
        self.assertEqual(failure['command'],
                         {'bootloader_request': True, 'ram_boot': False,
                          'return_reboot': False})

    def test_return_fastboot_slot_change_stops_without_reboot(self):
        data, slots = bootloader_data('b')
        state = {'phase': 'android', 'booted': False, 'reboots': 0}
        commands = []

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                return HEADER+PHONE if state['phase'] == 'android' else HEADER
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                state['phase'] = 'bootloader'
                return ''
            self.fail(args)

        def fastboot(args, timeout=30):
            commands.append(tuple(args))
            if args == ['devices']:
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            if args[:3] == ['-s', PRIVATE, 'getvar']:
                name = args[3]
                value = data[name]
                if state['booted'] and name == 'current-slot':
                    value = 'a'
                return SimpleNamespace(returncode=0,
                                       stdout=f'{name}: {value}\n', stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                state['reboots'] += 1
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        run_fastboot = Mock(side_effect=fastboot)
        controls = self.prepare(None, return_to=True, real_fastboot_wait=True,
                                real_bootloader_values=True,
                                real_safe_return=True,
                                run_fastboot=run_fastboot, adb_handler=adb)
        original_boot = controls.boot_image.side_effect

        def boot(serial, path):
            state['booted'] = True
            return original_boot(serial, path)

        controls.boot_image.side_effect = boot
        original_write = linux_session.write_observation

        def write(obs, name, result):
            if name == 'return-bootloader':
                raise OSError(errno.EROFS, 'Read-only file system')
            return original_write(obs, name, result)

        with patch.object(linux_session, 'write_observation', side_effect=write), \
             contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'bootloader observations changed'):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_called_once()
        self.assertEqual(state['reboots'], 0)
        self.assertFalse((controls.obs/'return-bootloader.json').exists())
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'slot_conflict'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stage'], 'return_fastboot')
        self.assertEqual(failure['stop_reason'], 'slot_conflict')
        self.assertEqual(failure['capture'], 'parsed')
        self.assertEqual(failure['command'],
                         {'bootloader_request': True, 'ram_boot': True,
                          'return_reboot': False})
        self.assertEqual([call for call in commands
                          if call == ('-s', PRIVATE, 'reboot')], [])

    def test_explicit_userspace_fastboot_stops_without_commands(self):
        data, slots = bootloader_data('b')
        state = {'phase': 'android', 'reboots': 0}
        commands = []

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                return HEADER+PHONE if state['phase'] == 'android' else HEADER
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                state['phase'] = 'bootloader'
                return ''
            self.fail(args)

        def fastboot(args, timeout=30):
            commands.append(tuple(args))
            if args == ['devices']:
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: yes\n', stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                state['reboots'] += 1
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        run_fastboot = Mock(side_effect=fastboot)
        controls = self.prepare(None, real_fastboot_wait=True,
                                real_safe_return=True,
                                run_fastboot=run_fastboot, adb_handler=adb)
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'fastbootd is not classic Fastboot'):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_not_called()
        self.assertEqual(state['reboots'], 0)
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'wrong_mode'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stage'], 'confirm_bootloader')
        self.assertEqual(failure['stop_reason'], 'wrong_mode')
        self.assertEqual(failure['capture'], 'not_started')
        self.assertEqual(failure['device'], {'android': 'unknown', 'fastboot': 'userspace'})
        self.assertEqual(failure['command'],
                         {'bootloader_request': True, 'ram_boot': False,
                          'return_reboot': False})
        self.assertEqual([call for call in commands
                          if call == ('-s', PRIVATE, 'reboot')], [])
        self.assertEqual([call for call in commands if call[0] == 'boot'], [])

    def test_accessory_identity_conflict_is_terminal(self):
        data, slots = bootloader_data('b')
        cases = (
            ('product', 'unexpected RAM accessory',
             linux_session.UsbDevice('1-1.2', '1d6b', '0104', 'Wrong', SERIAL)),
            ('digest', 'different RAM accessory',
             linux_session.UsbDevice('1-1.2', '1d6b', '0104',
                                     usb_identity.PRODUCT, 'ha3'+'b'*16)),
            ('path', 'USB path changed for RAM accessory',
             linux_session.UsbDevice('1-1.3', '1d6b', '0104',
                                     usb_identity.PRODUCT, SERIAL)),
            ('product missing serial', 'unexpected RAM accessory',
             linux_session.UsbDevice('1-1.2', '1d6b', '0104', 'Wrong', None)),
            ('path missing serial', 'USB path changed for RAM accessory',
             linux_session.UsbDevice('1-1.3', '1d6b', '0104',
                                     usb_identity.PRODUCT, None)),
            ('digest missing product', 'different RAM accessory',
             linux_session.UsbDevice('1-1.2', '1d6b', '0104',
                                     None, 'ha3'+'b'*16)),
        )
        real_wait_gadget = linux_session.wait_gadget
        for name, message, gadget in cases:
            with self.subTest(name=name):
                state = {'phase': 'android', 'booted': False}
                boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)
                fastboot_finds = []

                def adb(*args, **kwargs):
                    if args == ('devices', '-l'):
                        return HEADER+PHONE if state['phase'] == 'android' else HEADER
                    if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                        return ''
                    if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                        return ('status: 2\nhealth: 2\nlevel: 77\nscale: 100\n'
                                'temperature: 300\n')
                    if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                        state['phase'] = 'bootloader'
                        return ''
                    if args == ('-s', PRIVATE, 'shell', '-T',
                                'getprop sys.boot_completed'):
                        return '1\n'
                    self.fail(args)

                def find_usb(ids, root=Path('/sys/bus/usb/devices')):
                    if ids == linux_session.FASTBOOT_IDS:
                        fastboot_finds.append(ids)
                        return None if len(fastboot_finds) == 1 else boot_usb
                    if ids == linux_session.GADGET_IDS:
                        return gadget if state['booted'] else None
                    return None

                controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                        real_safe_return=True, adb_handler=adb,
                                        run_fastboot=Mock(side_effect=lambda *a, **k:
                                                          self.fail(a)))
                original_boot = controls.boot_image.side_effect

                def boot(serial, path):
                    state['booted'] = True
                    return original_boot(serial, path)

                controls.boot_image.side_effect = boot
                with patch.object(linux_session, 'wait_gadget', real_wait_gadget), \
                     patch.object(linux_session, 'find_usb', side_effect=find_usb), \
                     contextlib.redirect_stderr(io.StringIO()), \
                     self.assertRaisesRegex(ValueError, message):
                    linux_session.run_session(controls.image, controls.obs)
                controls.boot_image.assert_called_once()
                controls.run_fastboot.assert_not_called()
                self.assertEqual(
                    json.loads((controls.obs/'recovery.json').read_text())['result'],
                    {'status': 'other_device'})
                failure = json.loads((controls.obs/'failure.json').read_text())['result']
                self.assertEqual(failure['stage'], 'request_ram')
                self.assertEqual(failure['stop_reason'], 'other_device')
                self.assertEqual(failure['capture'], 'not_started')
                self.assertEqual(failure['failure']['message'], message)

    def test_recovery_records_late_android_return_without_on_time_flag(self):
        data, slots = bootloader_data('b')
        clock = [0]
        state = {'phase': 'android'}
        adb_calls = []

        def adb(*args, **kwargs):
            adb_calls.append((clock[0], args, kwargs.get('timeout')))
            if args == ('devices', '-l'):
                if state['phase'] in ('android', 'returning'):
                    return HEADER+PHONE
                return HEADER
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return ('status: 2\nhealth: 2\nlevel: 77\nscale: 100\n'
                        'temperature: 300\n')
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                state['phase'] = 'bootloader'
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T',
                        'getprop sys.boot_completed'):
                if state['phase'] == 'returning':
                    clock[0] = 145
                    return '1\n'
                return ''
            self.fail(args)

        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                return_to=True, real_safe_return=True,
                                clock=clock, capture_advance=100,
                                adb_handler=adb)
        boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)
        waits = []

        def wait_classic(*args, **kwargs):
            waits.append(args)
            if len(waits) == 2:
                state['phase'] = 'returning'
                clock[0] = 139
                raise KeyboardInterrupt()
            return boot_usb

        controls.wait_classic.side_effect = wait_classic
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaises(KeyboardInterrupt):
            linux_session.run_session(controls.image, controls.obs)
        self.assertGreaterEqual(clock[0], 145)
        controls.run_fastboot.assert_not_called()
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'android_returned'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stage'], 'return_fastboot')
        self.assertEqual(failure['failure']['kind'], 'interrupt')
        self.assertFalse(failure['returned_on_time'])
        self.assertEqual(failure['device'],
                         {'android': 'ready', 'fastboot': 'not_observed'})
        self.assertEqual(failure['command'],
                         {'bootloader_request': True, 'ram_boot': True,
                          'return_reboot': False})
        self.assertEqual(failure['reboot'],
                         {'attempted': False, 'rebooted': False, 'failed': False})
        getprop = [(at, timeout) for at, args, timeout in adb_calls
                   if args == ('-s', PRIVATE, 'shell', '-T',
                               'getprop sys.boot_completed')]
        self.assertEqual(len(getprop), 1)
        self.assertEqual(getprop[0][0], 139)
        self.assertTrue(0 < getprop[0][1] <= 1)
        devices = [(at, timeout) for at, args, timeout in adb_calls
                   if at >= 139 and args == ('devices', '-l')]
        self.assertTrue(devices)
        self.assertTrue(all(0 < timeout <= 1 for _, timeout in devices))
        lock = controls.root / linux_session.usb_identity.DEFAULT / 'session.lock'
        fd = os.open(lock, os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(fd)

    def test_expired_stage_deadline_does_not_open_booting_window(self):
        data, slots = bootloader_data('b')
        for mode, recovery_status, android_state in (
            ('ready', 'android_returned', 'ready'),
            ('ready_half', 'unconfirmed', 'booting'),
            ('booting', 'unconfirmed', 'booting'),
        ):
            with self.subTest(mode=mode):
                clock = [0]
                state = {'phase': 'android'}
                adb_calls = []

                def adb(*args, **kwargs):
                    adb_calls.append((clock[0], args, kwargs.get('timeout')))
                    if args == ('devices', '-l'):
                        if state['phase'] in ('android', 'returning'):
                            return HEADER+PHONE
                        return HEADER
                    if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                        return ''
                    if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                        return ('status: 2\nhealth: 2\nlevel: 77\nscale: 100\n'
                                'temperature: 300\n')
                    if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                        state['phase'] = 'bootloader'
                        return ''
                    if args == ('-s', PRIVATE, 'shell', '-T',
                                'getprop sys.boot_completed'):
                        if state['phase'] != 'returning':
                            return ''
                        if mode == 'ready':
                            return '1\n'
                        if mode == 'ready_half' and clock[0] >= 141.5:
                            return '1\n'
                        return ''
                    self.fail(args)

                controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                        return_to=True, real_safe_return=True,
                                        clock=clock, capture_advance=100,
                                        sleep_step=0.5, adb_handler=adb)
                boot_usb = linux_session.UsbDevice(
                    '1-1.2', '18d1', 'd00d', None, None)
                waits = []

                def wait_classic(*args, **kwargs):
                    waits.append(args)
                    if len(waits) == 2:
                        state['phase'] = 'returning'
                        clock[0] = 141
                        raise KeyboardInterrupt()
                    return boot_usb

                controls.wait_classic.side_effect = wait_classic
                with contextlib.redirect_stderr(io.StringIO()), \
                     self.assertRaises(KeyboardInterrupt):
                    linux_session.run_session(controls.image, controls.obs)
                self.assertEqual(clock[0], 141)
                controls.run_fastboot.assert_not_called()
                self.assertEqual(
                    json.loads((controls.obs/'recovery.json').read_text())['result'],
                    {'status': recovery_status})
                failure = json.loads(
                    (controls.obs/'failure.json').read_text())['result']
                self.assertEqual(failure['stage'], 'return_fastboot')
                self.assertEqual(failure['failure']['kind'], 'interrupt')
                self.assertFalse(failure['returned_on_time'])
                self.assertEqual(failure['device'],
                                 {'android': android_state,
                                  'fastboot': 'not_observed'})
                self.assertEqual(failure['command'],
                                 {'bootloader_request': True, 'ram_boot': True,
                                  'return_reboot': False})
                self.assertEqual(failure['reboot'],
                                 {'attempted': False, 'rebooted': False,
                                  'failed': False})
                devices = [(at, timeout) for at, args, timeout in adb_calls
                           if at >= 141 and args == ('devices', '-l')]
                self.assertEqual(len(devices), 1)
                self.assertTrue(0 < devices[0][1])
                lock = controls.root / linux_session.usb_identity.DEFAULT / 'session.lock'
                fd = os.open(lock, os.O_RDWR)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                finally:
                    os.close(fd)

    def test_return_fastboot_slot_check_respects_deadline(self):
        data, slots = bootloader_data('b')
        clock = [0]
        state = {'phase': 'android', 'booted': False, 'reboots': 0}

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                return HEADER+PHONE if state['phase'] == 'android' else HEADER
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                state['phase'] = 'bootloader'
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                return '1\n'
            self.fail(args)

        def fastboot(args, timeout=30):
            if args == ['devices']:
                ready = (not state['booted']) or clock[0] >= 139
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n' if ready else '',
                                       stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                state['reboots'] += 1
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            if args[:3] == ['-s', PRIVATE, 'getvar']:
                name = args[3]
                if state['booted']:
                    clock[0] += 5
                return SimpleNamespace(returncode=0,
                                       stdout=f'{name}: {data[name]}\n', stderr='')
            self.fail(args)

        controls = self.prepare(None, return_to=True, real_fastboot_wait=True,
                                real_safe_return=True, real_bootloader_values=True,
                                clock=clock, capture_advance=100,
                                run_fastboot=Mock(side_effect=fastboot),
                                adb_handler=adb)
        original_boot = controls.boot_image.side_effect

        def boot(serial, path):
            state['booted'] = True
            return original_boot(serial, path)

        controls.boot_image.side_effect = boot

        def sleep(duration):
            if clock[0] == 100:
                clock[0] = 139
            else:
                clock[0] += 1

        with patch.object(linux_session.time, 'sleep', side_effect=sleep), \
             contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'Fastboot deadline expired'):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_called_once()
        self.assertEqual(state['reboots'], 0)
        self.assertGreaterEqual(clock[0], 140)
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'not_found'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stage'], 'return_fastboot')
        self.assertEqual(failure['capture'], 'parsed')
        self.assertEqual(failure['failure']['message'], 'Fastboot deadline expired')
        self.assertEqual(failure['command'],
                         {'bootloader_request': True, 'ram_boot': True,
                          'return_reboot': False})
        lock = (controls.root / linux_session.usb_identity.DEFAULT
                / 'session.lock')
        fd = os.open(lock, os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(fd)

    def test_return_reboot_completion_is_bounded_by_stage_deadline(self):
        data, slots = bootloader_data('b')
        for mode in ('on_time', 'late', 'timeout', 'nonzero'):
            with self.subTest(mode=mode):
                clock = [0]
                state = {'phase': 'android', 'reboots': 0, 'timeouts': []}
                adb_calls = []

                def adb(*args, **kwargs):
                    adb_calls.append((args, kwargs.get('timeout')))
                    if args == ('devices', '-l'):
                        if state['phase'] in ('android', 'returning'):
                            return HEADER+PHONE
                        return HEADER
                    if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                        return ''
                    if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                        return ('status: 2\nhealth: 2\nlevel: 77\nscale: 100\n'
                                'temperature: 300\n')
                    if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                        state['phase'] = 'bootloader'
                        return ''
                    if args == ('-s', PRIVATE, 'shell', '-T',
                                'getprop sys.boot_completed'):
                        return '1\n' if state['phase'] == 'returning' else ''
                    self.fail(args)

                def fastboot(args, timeout=30):
                    if args == ['-s', PRIVATE, 'reboot']:
                        state['reboots'] += 1
                        state['timeouts'].append(timeout)
                        state['phase'] = 'returning'
                        if mode == 'nonzero':
                            return SimpleNamespace(returncode=1, stdout='', stderr='')
                        if mode == 'timeout':
                            clock[0] = 140
                            raise ValueError('Fastboot command could not run')
                        if mode == 'late':
                            clock[0] = 145
                        else:
                            clock[0] += 0.5
                        return SimpleNamespace(returncode=0, stdout='', stderr='')
                    self.fail(args)

                controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                        return_to=True, real_safe_return=True,
                                        clock=clock, capture_advance=100,
                                        run_fastboot=Mock(side_effect=fastboot),
                                        adb_handler=adb)
                boot_usb = linux_session.UsbDevice(
                    '1-1.2', '18d1', 'd00d', None, None)
                waits = []

                def wait_classic(*args, **kwargs):
                    waits.append(args)
                    if len(waits) == 2:
                        clock[0] = 139
                    return boot_usb

                controls.wait_classic.side_effect = wait_classic
                if mode == 'on_time':
                    with contextlib.redirect_stderr(io.StringIO()):
                        result, _ = linux_session.run_session(
                            controls.image, controls.obs)
                    self.assertEqual(result, controls.obs.resolve())
                    start = json.loads(
                        (controls.obs/'start.json').read_text())['result']
                    self.assertTrue(start['returned_on_time'])
                    self.assertEqual(start['survey'], 'not_started')
                    self.assertFalse((controls.obs/'recovery.json').exists())
                    self.assertFalse((controls.obs/'failure.json').exists())
                else:
                    messages = {
                        'late': 'Fastboot deadline expired',
                        'timeout': 'Fastboot command could not run',
                        'nonzero': 'could not leave Fastboot',
                    }
                    with contextlib.redirect_stderr(io.StringIO()), \
                         self.assertRaisesRegex(ValueError, messages[mode]):
                        linux_session.run_session(controls.image, controls.obs)
                    recovery = json.loads(
                        (controls.obs/'recovery.json').read_text())
                    self.assertEqual(recovery['result'], {'status': 'android_returned'})
                    failure = json.loads(
                        (controls.obs/'failure.json').read_text())['result']
                    self.assertEqual(failure['stage'], 'return_fastboot')
                    self.assertEqual(failure['failure']['message'], messages[mode])
                    self.assertTrue(failure['returned_on_time'])
                    self.assertEqual(failure['survey'], 'not_started')
                    self.assertEqual(failure['reboot'], {
                        'attempted': True,
                        'rebooted': False,
                        'failed': mode == 'nonzero',
                    })
                    self.assertEqual(failure['command'], {
                        'bootloader_request': True,
                        'ram_boot': True,
                        'return_reboot': True,
                    })
                self.assertEqual(state['reboots'], 1)
                self.assertTrue(0 < state['timeouts'][0] <= 1)
                reboot_adb = [timeout for args, timeout in adb_calls
                              if args == ('-s', PRIVATE, 'reboot', 'bootloader')]
                self.assertEqual(len(reboot_adb), 1)
                self.assertTrue(0 < reboot_adb[0] <= 12)
                lock = controls.root / linux_session.usb_identity.DEFAULT / 'session.lock'
                fd = os.open(lock, os.O_RDWR)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                finally:
                    os.close(fd)

    def test_final_survey_uses_independent_budget_after_ready(self):
        data, slots = bootloader_data('b')
        real_wait_android = linux_session.wait_android_path
        for mode, message in (
            ('success', None),
            ('late', 'Android survey deadline expired'),
            ('timeout', 'USB survey stopped. Check local adb, authorization and stock identity.'),
        ):
            with self.subTest(mode=mode):
                clock = [0]
                state = {'phase': 'android'}
                adb_calls = []

                def adb(*args, **kwargs):
                    adb_calls.append((clock[0], args, kwargs.get('timeout')))
                    if args == ('devices', '-l'):
                        if state['phase'] == 'android':
                            return HEADER+PHONE
                        if state['phase'] == 'returning' and clock[0] >= 179:
                            return HEADER+PHONE
                        return HEADER
                    if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                        if state['phase'] != 'returning' or clock[0] < 179:
                            return ''
                        if mode == 'late':
                            clock[0] = 193
                            return ''
                        if mode == 'timeout':
                            clock[0] = 190
                            raise ValueError('USB survey stopped. Check local adb, '
                                             'authorization and stock identity.')
                        clock[0] = 185
                        return ''
                    if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                        return ('status: 2\nhealth: 2\nlevel: 77\nscale: 100\n'
                                'temperature: 300\n')
                    if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                        state['phase'] = 'returning'
                        return ''
                    if args == ('-s', PRIVATE, 'shell', '-T',
                                'getprop sys.boot_completed'):
                        return '1\n' if state['phase'] == 'returning' else ''
                    self.fail(args)

                controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                        real_safe_return=True, clock=clock,
                                        sleep_step=179, adb_handler=adb)
                controls.wait_android.side_effect = real_wait_android
                with patch.object(linux_session.verify, 'check_run') as verify_check:
                    if mode == 'success':
                        result, _ = linux_session.run_session(
                            controls.image, controls.obs)
                        self.assertEqual(result, controls.obs.resolve())
                        verify_check.assert_called_once()
                        observed = json.loads(
                            (controls.obs/'return.json').read_text())['result']
                        self.assertEqual(observed, {'battery_percent': '77',
                                                    'slot': '_b'})
                        start = json.loads(
                            (controls.obs/'start.json').read_text())['result']
                        self.assertTrue(start['returned_on_time'])
                        self.assertEqual(start['survey'], 'succeeded')
                        self.assertFalse((controls.obs/'recovery.json').exists())
                        self.assertFalse((controls.obs/'failure.json').exists())
                    else:
                        with contextlib.redirect_stderr(io.StringIO()), \
                             self.assertRaisesRegex(ValueError, message):
                            linux_session.run_session(controls.image, controls.obs)
                        verify_check.assert_not_called()
                        recovery = json.loads(
                            (controls.obs/'recovery.json').read_text())
                        self.assertEqual(recovery['result'], {'status': 'android_returned'})
                        failure = json.loads(
                            (controls.obs/'failure.json').read_text())['result']
                        self.assertEqual(failure['stage'], 'android_confirm')
                        self.assertEqual(failure['failure']['message'], message)
                        self.assertTrue(failure['returned_on_time'])
                        self.assertEqual(failure['survey'], 'failed')
                        self.assertEqual(failure['device'],
                                         {'android': 'ready', 'fastboot': 'not_observed'})
                        self.assertEqual(failure['command'], {
                            'bootloader_request': True,
                            'ram_boot': True,
                            'return_reboot': False,
                        })
                        self.assertEqual(failure['reboot'], {
                            'attempted': False,
                            'rebooted': False,
                            'failed': False,
                        })
                survey_call = [call for call in adb_calls
                               if call[0] >= 179
                               and call[1] == ('-s', PRIVATE, 'shell', '-T', 'QUERY')]
                self.assertEqual(len(survey_call), 1)
                self.assertTrue(0 < survey_call[0][2] <= linux_session.FINAL_SURVEY_TIMEOUT)
                lock = controls.root / linux_session.usb_identity.DEFAULT / 'session.lock'
                fd = os.open(lock, os.O_RDWR)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                finally:
                    os.close(fd)

    def test_android_deadline_expires_before_recovery_query(self):
        data, slots = bootloader_data('b')
        clock = [0]
        state = {'phase': 'android'}
        adb_calls = []

        def adb(*args, **kwargs):
            adb_calls.append((args, kwargs.get('timeout')))
            if args == ('devices', '-l'):
                if state['phase'] == 'android':
                    return HEADER+PHONE
                if state['phase'] == 'waiting' and clock[0] == 179:
                    clock[0] = 184
                    return HEADER+PHONE
                return HEADER
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                state['phase'] = 'bootloader'
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                return '1\n'
            self.fail(args)

        real_wait_android = linux_session.wait_android_path
        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                real_safe_return=True, clock=clock,
                                run_fastboot=Mock(side_effect=lambda *a, **k:
                                                  self.fail(a)),
                                adb_handler=adb)
        controls.wait_android.side_effect = real_wait_android
        original_boot = controls.boot_image.side_effect

        def boot(serial, path):
            state['phase'] = 'waiting'
            return original_boot(serial, path)

        controls.boot_image.side_effect = boot

        def sleep(duration):
            if clock[0] == 0:
                clock[0] = 179
            else:
                clock[0] += 1

        with patch.object(linux_session.time, 'sleep', side_effect=sleep), \
             contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'stock Android did not return'):
            linux_session.run_session(controls.image, controls.obs)
        controls.run_fastboot.assert_not_called()
        self.assertEqual(len(adb_calls), 6)
        self.assertFalse(any('getprop' in args for args, _ in adb_calls))
        self.assertLessEqual(adb_calls[-1][1], 1)
        self.assertEqual(clock[0], 184)
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'unconfirmed'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stage'], 'return_android')
        self.assertEqual(failure['capture'], 'parsed')
        self.assertEqual(failure['failure']['message'], 'stock Android did not return')
        self.assertEqual(failure['device'],
                         {'android': 'unknown', 'fastboot': 'not_observed'})
        lock = (controls.root / linux_session.usb_identity.DEFAULT
                / 'session.lock')
        fd = os.open(lock, os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(fd)

    def test_normal_android_wait_records_last_observation(self):
        data, slots = bootloader_data('b')
        real_wait_android = linux_session.wait_android_path
        cases = (
            ('booting', 'booting', 'unconfirmed', None, 'stock Android did not return'),
            ('offline', 'offline', 'unconfirmed', None, 'stock Android did not return'),
            ('conflict', 'conflict', 'other_device', 'other_device',
             'different Android device'),
            ('unknown', 'unknown', 'unconfirmed', None, 'stock Android did not return'),
        )
        for mode, android, status, stop_reason, message in cases:
            with self.subTest(mode=mode):
                clock = [1000]
                deadline = clock[0] + linux_session.ANDROID_TIMEOUT
                state = {'phase': 'android'}
                wait_calls = []

                def adb(*args, **kwargs):
                    if args == ('devices', '-l'):
                        if state['phase'] == 'waiting':
                            wait_calls.append((clock[0], kwargs.get('timeout')))
                            if mode == 'booting':
                                return HEADER+PHONE
                            if mode == 'offline':
                                return HEADER
                            if mode == 'conflict':
                                if len(wait_calls) == 1:
                                    return HEADER + (
                                        'OTHER\tdevice usb:1-1.2 product:PJE110 '
                                        'model:PJE110 device:OP5CF9L1\n')
                                return HEADER+PHONE
                            raise ValueError('ADB device listing failed')
                        return HEADER+PHONE
                    if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                        return ''
                    if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                        return ('status: 2\nhealth: 2\nlevel: 77\nscale: 100\n'
                                'temperature: 300\n')
                    if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                        state['phase'] = 'bootloader'
                        return ''
                    if args == ('-s', PRIVATE, 'shell', '-T',
                                'getprop sys.boot_completed'):
                        self.assertEqual(mode, 'booting')
                        self.assertEqual(state['phase'], 'waiting')
                        return '0\n'
                    self.fail(args)

                controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                        real_safe_return=True, clock=clock,
                                        sleep_step=10, adb_handler=adb)
                controls.wait_android.side_effect = real_wait_android
                original_boot = controls.boot_image.side_effect

                def boot(serial, path):
                    state['phase'] = 'waiting'
                    return original_boot(serial, path)

                controls.boot_image.side_effect = boot
                with contextlib.redirect_stderr(io.StringIO()), \
                     self.assertRaisesRegex(ValueError, message):
                    linux_session.run_session(controls.image, controls.obs)
                controls.run_fastboot.assert_not_called()
                self.assertTrue(wait_calls)
                self.assertTrue(all(at < deadline for at, _ in wait_calls))
                self.assertTrue(all(timeout is not None and timeout <= 12
                                    for _, timeout in wait_calls))
                if mode == 'conflict':
                    self.assertEqual(len(wait_calls), 1)
                    self.assertLess(clock[0], deadline)
                else:
                    self.assertEqual(clock[0], deadline)
                recovery = json.loads((controls.obs/'recovery.json').read_text())
                self.assertEqual(recovery['result'], {'status': status})
                failure_text = (controls.obs/'failure.json').read_text()
                failure = json.loads(failure_text)['result']
                self.assertEqual(failure['stage'], 'return_android')
                self.assertEqual(failure['stop_reason'], stop_reason)
                self.assertEqual(failure['failure']['message'], message)
                self.assertEqual(failure['device'],
                                 {'android': android, 'fastboot': 'not_observed'})
                self.assertEqual(failure['command'],
                                 {'bootloader_request': True, 'ram_boot': True,
                                  'return_reboot': False})
                self.assertEqual(failure['reboot'],
                                 {'attempted': False, 'rebooted': False,
                                  'failed': False})
                self.assertNotIn(PRIVATE, failure_text)
                self.assertNotIn('OTHER', failure_text)

    def test_interrupt_while_waiting_fastboot_runs_recovery(self):
        data, slots = bootloader_data('b')
        controls = self.prepare(dict(values=data, confirmed_ab=slots))
        controls.wait_classic.side_effect = KeyboardInterrupt()
        error = io.StringIO()
        with contextlib.redirect_stderr(error), self.assertRaises(KeyboardInterrupt):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_not_called()
        controls.safe_return.assert_called_once()
        self.assertEqual(controls.safe_return.call_args.args[:3],
                         (PRIVATE, '1-1.2', 1000 + linux_session.BOOTLOADER_TIMEOUT))
        self.assertEqual(controls.safe_return.call_args.args[3], [])
        self.assertEqual(json.loads((controls.obs/'recovery.json').read_text())['result'],
                         {'status': 'android_returned'})
        self.assertIn('Ace 3 recovery: android_returned', error.getvalue())

    def test_recovery_waits_for_android_to_leave_before_fastboot(self):
        data, slots = bootloader_data('b')
        clock = [1000]
        state = {'phase': 'android', 'reboots': 0, 'getprop_failed': False}

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                if state['phase'] == 'android':
                    return HEADER+PHONE
                if state['phase'] == 'reboot_requested':
                    return HEADER+PHONE if clock[0] < 1020 else HEADER
                if state['phase'] == 'returning':
                    return HEADER+PHONE
                self.fail(args)
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                state['phase'] = 'reboot_requested'
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                if state['phase'] == 'reboot_requested' and not state['getprop_failed']:
                    state['getprop_failed'] = True
                    raise ValueError('transient getprop failure')
                return '1\n'
            self.fail(args)

        def fastboot(args, timeout=30):
            if args == ['devices']:
                ready = clock[0] >= 1020
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n' if ready else '',
                                       stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                state['reboots'] += 1
                state['phase'] = 'returning'
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                real_safe_return=True, clock=clock, sleep_step=10,
                                run_fastboot=Mock(side_effect=fastboot),
                                adb_handler=adb)
        controls.wait_classic.side_effect = KeyboardInterrupt()
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaises(KeyboardInterrupt):
            linux_session.run_session(controls.image, controls.obs)
        self.assertTrue(state['getprop_failed'])
        self.assertEqual(state['reboots'], 1)
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'android_returned'})

    def test_recovery_reconnect_waits_through_ready_android_for_fastboot(self):
        data, slots = bootloader_data('b')
        clock = [1000]
        state = {'phase': 'android', 'reboots': 0}

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                if state['phase'] == 'android':
                    return HEADER+PHONE
                if state['phase'] == 'switching':
                    if clock[0] < 1010:
                        return HEADER + (f'{PRIVATE}\tconnecting usb:1-1.2 '
                                         'product:PJE110 model:PJE110 transport_id:4\n')
                    if clock[0] < 1020:
                        return HEADER + (f'{PRIVATE}\tauthorizing usb:1-1.2 '
                                         'product:PJE110 model:PJE110 transport_id:4\n')
                    if clock[0] < 1025:
                        return HEADER
                    if clock[0] < 1030:
                        return HEADER+PHONE
                    return HEADER
                if state['phase'] == 'returning':
                    return HEADER+PHONE
                self.fail(args)
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                state['phase'] = 'switching'
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                return '1\n'
            self.fail(args)

        def fastboot(args, timeout=30):
            if args == ['devices']:
                ready = clock[0] >= 1030
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n' if ready else '',
                                       stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                state['reboots'] += 1
                state['phase'] = 'returning'
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                real_safe_return=True, clock=clock, sleep_step=5,
                                run_fastboot=Mock(side_effect=fastboot), adb_handler=adb)
        controls.wait_classic.side_effect = KeyboardInterrupt()
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaises(KeyboardInterrupt):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_not_called()
        self.assertEqual(state['reboots'], 1)
        self.assertGreaterEqual(clock[0], 1030)
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'android_returned'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stage'], 'confirm_bootloader')
        self.assertEqual(failure['capture'], 'not_started')
        self.assertEqual(failure['failure']['kind'], 'interrupt')
        self.assertEqual(failure['device'], {'android': 'ready', 'fastboot': 'ready'})
        self.assertEqual(failure['reboot'],
                         {'attempted': True, 'rebooted': True, 'failed': False})

    def test_direct_return_confirmation_survives_capture_or_parse_failure(self):
        for mode in ('capture', 'parse'):
            with self.subTest(mode=mode):
                data, slots = bootloader_data('b')
                clock = [1000]
                ready_at = 1130

                def adb(*args, **kwargs):
                    if args == ('devices', '-l'):
                        return HEADER+PHONE
                    if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                        return ''
                    if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                        return ('status: 2\nhealth: 2\nlevel: 77\nscale: 100\n'
                                'temperature: 300\n')
                    if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                        return ''
                    if args == ('-s', PRIVATE, 'shell', '-T',
                                'getprop sys.boot_completed'):
                        return '1\n' if clock[0] >= ready_at else ''
                    self.fail(args)

                fastboot_mock = Mock(side_effect=lambda *args, **kwargs: self.fail(args))
                message = ('serial capture failed' if mode == 'capture'
                           else 'report parse failed')
                controls = self.prepare(
                    dict(values=data, confirmed_ab=slots), real_safe_return=True,
                    clock=clock, capture_advance=105, sleep_step=5,
                    capture_error=message if mode == 'capture' else None,
                    report_error=message if mode == 'parse' else None,
                    run_fastboot=fastboot_mock, adb_handler=adb)
                with contextlib.redirect_stderr(io.StringIO()), \
                     self.assertRaisesRegex(ValueError, message):
                    linux_session.run_session(controls.image, controls.obs)
                fastboot_mock.assert_not_called()
                self.assertGreaterEqual(clock[0], ready_at)
                self.assertEqual(
                    json.loads((controls.obs/'recovery.json').read_text())['result'],
                    {'status': 'android_returned'})
                failure = json.loads((controls.obs/'failure.json').read_text())['result']
                self.assertEqual(failure['stage'], 'capture')
                self.assertEqual(failure['capture'],
                                 'started' if mode == 'capture' else 'captured')
                self.assertEqual(failure['failure']['kind'], 'error')
                self.assertEqual(failure['failure']['type'], 'ValueError')
                self.assertEqual(failure['failure']['message'], message)
                self.assertEqual(failure['device'],
                                 {'android': 'ready', 'fastboot': 'not_observed'})

    def test_recovery_android_window_is_bounded_after_booting(self):
        data, slots = bootloader_data('b')
        clock = [1000]

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                return HEADER+PHONE
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                return ''
            self.fail(args)

        fastboot_mock = Mock(side_effect=lambda *args, **kwargs: self.fail(args))
        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                capture_error='serial capture failed',
                                real_safe_return=True, clock=clock,
                                capture_advance=105, sleep_step=10,
                                run_fastboot=fastboot_mock, adb_handler=adb)
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'serial capture failed'):
            linux_session.run_session(controls.image, controls.obs)
        fastboot_mock.assert_not_called()
        self.assertGreaterEqual(clock[0], 1105 + linux_session.ANDROID_TIMEOUT)
        self.assertLess(clock[0], 1105 + linux_session.ANDROID_TIMEOUT + 10)
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'unconfirmed'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['capture'], 'started')
        self.assertEqual(failure['device']['android'], 'booting')

    def test_direct_return_reuses_confirmation_window(self):
        data, slots = bootloader_data('b')
        clock = [1000]

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                return HEADER+PHONE
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                return ''
            self.fail(args)

        fastboot_mock = Mock(side_effect=lambda *args, **kwargs: self.fail(args))
        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                real_safe_return=True, clock=clock,
                                capture_advance=90, sleep_step=5,
                                run_fastboot=fastboot_mock, adb_handler=adb)

        def interrupt_wait(*args, **kwargs):
            clock[0] = 1115
            raise KeyboardInterrupt()

        controls.wait_android.side_effect = interrupt_wait
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaises(KeyboardInterrupt):
            linux_session.run_session(controls.image, controls.obs)
        fastboot_mock.assert_not_called()
        deadline = 1090 + linux_session.ANDROID_TIMEOUT
        self.assertGreaterEqual(clock[0], deadline)
        self.assertLess(clock[0], deadline + 5)
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'unconfirmed'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stage'], 'return_android')
        self.assertEqual(failure['capture'], 'parsed')
        self.assertEqual(failure['failure']['kind'], 'interrupt')
        self.assertEqual(failure['device'],
                         {'android': 'booting', 'fastboot': 'not_observed'})

    def test_signal_on_direct_return_recovers_without_commands(self):
        for signum in (signal.SIGHUP, signal.SIGTERM):
            with self.subTest(signum=signum):
                original = signal.getsignal(signum)
                data, slots = bootloader_data('b')
                clock = [1000]
                ready_at = 1040

                def adb(*args, **kwargs):
                    if args == ('devices', '-l'):
                        return HEADER+PHONE
                    if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                        return ''
                    if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                        return ('status: 2\nhealth: 2\nlevel: 77\nscale: 100\n'
                                'temperature: 300\n')
                    if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                        return ''
                    if args == ('-s', PRIVATE, 'shell', '-T',
                                'getprop sys.boot_completed'):
                        return '1\n' if clock[0] >= ready_at else ''
                    self.fail(args)

                fastboot_mock = Mock(side_effect=lambda *args, **kwargs: self.fail(args))
                controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                        capture_signal=signum, real_safe_return=True,
                                        clock=clock, sleep_step=10,
                                        run_fastboot=fastboot_mock, adb_handler=adb)
                with contextlib.redirect_stderr(io.StringIO()), \
                     self.assertRaises(SystemExit) as caught:
                    linux_session.run_session(controls.image, controls.obs)
                self.assertEqual(caught.exception.code, 128 + signum)
                self.assertEqual(signal.getsignal(signum), original)
                fastboot_mock.assert_not_called()
                self.assertGreaterEqual(clock[0], ready_at)
                self.assertEqual(
                    json.loads((controls.obs/'recovery.json').read_text())['result'],
                    {'status': 'android_returned'})
                failure = json.loads((controls.obs/'failure.json').read_text())['result']
                self.assertEqual(failure['stage'], 'capture')
                self.assertEqual(failure['failure']['kind'], 'signal')
                self.assertEqual(failure['failure']['signal'], signum)
                self.assertEqual(failure['device']['android'], 'ready')

    def test_interrupt_during_capture_runs_recovery(self):
        data, slots = bootloader_data('b')
        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                capture_interrupt=True)
        error = io.StringIO()
        with contextlib.redirect_stderr(error), self.assertRaises(KeyboardInterrupt):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_called_once()
        controls.safe_return.assert_called_once()
        self.assertEqual(controls.safe_return.call_args.args[:3],
                         (PRIVATE, '1-1.2', 1000 + linux_session.RAM_RETURN_TIMEOUT))
        self.assertEqual(controls.safe_return.call_args.args[3], [])
        self.assertEqual(json.loads((controls.obs/'recovery.json').read_text())['result'],
                         {'status': 'android_returned'})
        self.assertIn('Ace 3 recovery: android_returned', error.getvalue())

    def test_interrupt_before_transition_does_not_recover(self):
        data, slots = bootloader_data('b')

        def adb(*args, **kwargs):
            raise KeyboardInterrupt()

        controls = self.prepare(dict(values=data, confirmed_ab=slots), adb_handler=adb)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(KeyboardInterrupt):
            linux_session.run_session(controls.image, controls.obs)
        controls.safe_return.assert_not_called()
        self.assertFalse((controls.obs/'recovery.json').exists())

    def test_direct_android_return_keeps_confirmation_window(self):
        data, slots = bootloader_data('b')
        clock = [1000]
        state = {'complete_at': 1130}

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                return HEADER+PHONE
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                return '1\n' if clock[0] >= state['complete_at'] else ''
            self.fail(args)

        def fastboot(args, timeout=30):
            if args == ['devices']:
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                real_safe_return=True, clock=clock,
                                capture_advance=90, sleep_step=5,
                                run_fastboot=Mock(side_effect=fastboot),
                                adb_handler=adb)

        def interrupt_wait(*args, **kwargs):
            clock[0] = 1115
            raise KeyboardInterrupt()

        controls.wait_android.side_effect = interrupt_wait
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaises(KeyboardInterrupt):
            linux_session.run_session(controls.image, controls.obs)
        self.assertGreaterEqual(clock[0], 1130)
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'android_returned'})

    def test_normal_return_reboot_failure_is_not_repeated(self):
        data, slots = bootloader_data('b')
        for mode in ('timeout', 'interrupt', 'nonzero'):
            with self.subTest(mode=mode):
                clock = [1000]
                state = {'phase': 'android', 'reboots': 0}

                def adb(*args, **kwargs):
                    if args == ('devices', '-l'):
                        return HEADER+PHONE if state['phase'] in ('android', 'returning') else HEADER
                    if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                        return ''
                    if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                        return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
                    if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                        state['phase'] = 'bootloader'
                        return ''
                    if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                        return '1\n'
                    self.fail(args)

                def fastboot(args, timeout=30):
                    if args == ['devices']:
                        return SimpleNamespace(returncode=0,
                                               stdout=f'{PRIVATE}\tfastboot\n', stderr='')
                    if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                        return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
                    if args == ['-s', PRIVATE, 'reboot']:
                        state['reboots'] += 1
                        if state['reboots'] != 1:
                            return SimpleNamespace(returncode=0, stdout='', stderr='')
                        if mode == 'timeout':
                            raise ValueError('Fastboot command could not run')
                        if mode == 'nonzero':
                            return SimpleNamespace(returncode=1, stdout='', stderr='')
                        raise KeyboardInterrupt()
                    self.fail(args)

                controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                        return_to=True, real_safe_return=True,
                                        clock=clock, sleep_step=50,
                                        run_fastboot=Mock(side_effect=fastboot),
                                        adb_handler=adb)
                error = io.StringIO()
                if mode == 'interrupt':
                    with contextlib.redirect_stderr(error), \
                         self.assertRaises(KeyboardInterrupt):
                        linux_session.run_session(controls.image, controls.obs)
                elif mode == 'timeout':
                    with contextlib.redirect_stderr(error), \
                         self.assertRaisesRegex(ValueError, 'Fastboot command could not run'):
                        linux_session.run_session(controls.image, controls.obs)
                else:
                    with contextlib.redirect_stderr(error), \
                         self.assertRaisesRegex(ValueError, 'could not leave Fastboot'):
                        linux_session.run_session(controls.image, controls.obs)
                self.assertEqual(state['reboots'], 1)
                expected = 'failed' if mode == 'nonzero' else 'unknown'
                self.assertEqual(
                    json.loads((controls.obs/'recovery.json').read_text())['result'],
                    {'status': expected})

    def test_termination_signal_before_transition_does_not_recover(self):
        data, slots = bootloader_data('b')
        for signum in (signal.SIGHUP, signal.SIGTERM):
            with self.subTest(signum=signum):
                original = signal.getsignal(signum)

                def adb(*args, **kwargs):
                    signal.raise_signal(signum)

                controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                        adb_handler=adb)
                with contextlib.redirect_stderr(io.StringIO()), \
                     self.assertRaises(SystemExit) as caught:
                    linux_session.run_session(controls.image, controls.obs)
                self.assertEqual(caught.exception.code, 128 + signum)
                self.assertEqual(signal.getsignal(signum), original)
                controls.run_fastboot.assert_not_called()
                controls.safe_return.assert_not_called()
                self.assertFalse((controls.obs/'recovery.json').exists())

    def test_termination_signal_after_transition_recovers_once(self):
        data, slots = bootloader_data('b')
        for signum in (signal.SIGHUP, signal.SIGTERM):
            with self.subTest(signum=signum):
                original = signal.getsignal(signum)
                clock = [1000]
                state = {'phase': 'android', 'reboots': 0}

                def adb(*args, **kwargs):
                    if args == ('devices', '-l'):
                        return HEADER+PHONE if state['phase'] in ('android', 'returning') else HEADER
                    if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                        return ''
                    if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                        return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
                    if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                        state['phase'] = 'bootloader'
                        return ''
                    if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                        return '1\n'
                    self.fail(args)

                def fastboot(args, timeout=30):
                    if args == ['devices']:
                        ready = clock[0] >= 1060
                        return SimpleNamespace(returncode=0,
                                               stdout=f'{PRIVATE}\tfastboot\n' if ready else '',
                                               stderr='')
                    if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                        return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
                    if args == ['-s', PRIVATE, 'reboot']:
                        state['reboots'] += 1
                        state['phase'] = 'returning'
                        return SimpleNamespace(returncode=0, stdout='', stderr='')
                    self.fail(args)

                controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                        return_to=True, capture_signal=signum,
                                        real_safe_return=True, clock=clock,
                                        sleep_step=20,
                                        run_fastboot=Mock(side_effect=fastboot),
                                        adb_handler=adb)
                with contextlib.redirect_stderr(io.StringIO()), \
                     self.assertRaises(SystemExit) as caught:
                    linux_session.run_session(controls.image, controls.obs)
                self.assertEqual(caught.exception.code, 128 + signum)
                self.assertEqual(signal.getsignal(signum), original)
                self.assertEqual(state['reboots'], 1)
                self.assertEqual(
                    json.loads((controls.obs/'recovery.json').read_text())['result'],
                    {'status': 'android_returned'})

    def test_broken_stderr_does_not_mask_failure(self):
        data, slots = bootloader_data('b')
        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                capture_error='serial permission failed')
        with contextlib.redirect_stderr(BrokenStream()), \
             self.assertRaisesRegex(ValueError, 'serial permission failed'):
            linux_session.run_session(controls.image, controls.obs)
        self.assertEqual(
            json.loads((controls.obs/'recovery.json').read_text())['result'],
            {'status': 'android_returned'})

    def test_broken_stderr_preserves_signal_exit_code(self):
        data, slots = bootloader_data('b')
        for signum in (signal.SIGHUP, signal.SIGTERM):
            with self.subTest(signum=signum):
                controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                        capture_signal=signum)
                with contextlib.redirect_stderr(BrokenStream()), \
                     self.assertRaises(SystemExit) as caught:
                    linux_session.run_session(controls.image, controls.obs)
                self.assertEqual(caught.exception.code, 128 + signum)
                self.assertEqual(
                    json.loads((controls.obs/'recovery.json').read_text())['result'],
                    {'status': 'android_returned'})

    def test_session_lock_rejects_concurrent_sessions(self):
        data, slots = bootloader_data('b')
        for tag in (TAG, 'fedcba9876543210'):
            with self.subTest(tag=tag):
                controls = self.prepare(dict(values=data, confirmed_ab=slots), tag=tag)
                lock = linux_session.ROOT / linux_session.usb_identity.DEFAULT / 'session.lock'
                lock.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                os.chmod(lock.parent, 0o700)
                fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o600)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    with contextlib.redirect_stderr(io.StringIO()), \
                         self.assertRaisesRegex(ValueError, 'another Ace 3 session'):
                        linux_session.run_session(controls.image, controls.obs)
                    controls.adb.assert_not_called()
                    controls.run_fastboot.assert_not_called()
                    controls.safe_return.assert_not_called()
                    self.assertFalse((controls.obs/'recovery.json').exists())
                finally:
                    os.close(fd)
                result, _ = linux_session.run_session(controls.image, controls.obs)
                self.assertEqual(result, controls.obs.resolve())
                controls.boot_image.assert_called_once()

    def test_failed_getvar_reading_aborts_before_boot(self):
        data, _ = bootloader_data('b')

        def fastboot(args, timeout=30):
            if args[:3] == ['-s', PRIVATE, 'getvar']:
                name = args[3]
                return SimpleNamespace(returncode=1, stdout=f'{name}: {data[name]}\n', stderr='')
            self.fail(args)

        run_fastboot = Mock(side_effect=fastboot)
        controls = self.prepare(loader=None, real_bootloader_values=True,
                                run_fastboot=run_fastboot)
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'Fastboot getvar failed: product'):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_not_called()
        controls.safe_return.assert_called_once()
        self.assertFalse((controls.obs/'bootloader.json').exists())

    def test_changed_slot_aborts_before_boot(self):
        data, slots = bootloader_data('b')
        loader = dict(values=data, confirmed_ab=slots | {'current-slot': 'a'})
        controls = self.prepare(loader)
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'inconsistent A/B observations'):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_not_called()
        controls.safe_return.assert_called_once()
        self.assertEqual(controls.safe_return.call_args.args[:2], (PRIVATE, '1-1.2'))

    def test_android_and_fastboot_slots_must_match(self):
        data, slots = bootloader_data('a')
        controls = self.prepare(dict(values=data, confirmed_ab=slots), stock_slot='_b')
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'Android and Fastboot slots differ'):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_not_called()
        controls.safe_return.assert_called_once()

    def test_capture_failure_waits_through_boot_window_and_reports(self):
        data, slots = bootloader_data('b')
        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                capture_error='serial capture failed')
        error = io.StringIO()
        with contextlib.redirect_stderr(error), self.assertRaisesRegex(ValueError, 'serial capture failed'):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_called_once()
        controls.safe_return.assert_called_once()
        self.assertEqual(controls.safe_return.call_args.args[:3],
                         (PRIVATE, '1-1.2', 1000 + linux_session.RAM_RETURN_TIMEOUT))
        self.assertGreater(linux_session.RAM_RETURN_TIMEOUT, 75)
        self.assertEqual(json.loads((controls.obs/'recovery.json').read_text())['result'],
                         {'status': 'android_returned'})
        self.assertIn('Ace 3 recovery: android_returned', error.getvalue())

    def test_first_interrupt_during_recovery_keeps_progress_and_record(self):
        data, slots = bootloader_data('b')
        clock = [1000]
        state = {'phase': 'android', 'interrupted': False, 'reboots': 0}

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                return HEADER+PHONE if state['phase'] in ('android', 'returning') else HEADER
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                state['phase'] = 'bootloader'
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                return '1\n'
            self.fail(args)

        def fastboot(args, timeout=30):
            if args == ['devices']:
                if not state['interrupted']:
                    state['interrupted'] = True
                    raise KeyboardInterrupt()
                ready = clock[0] >= 1060
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n' if ready else '',
                                       stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                state['reboots'] += 1
                state['phase'] = 'returning'
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                capture_error='serial permission failed',
                                real_safe_return=True, clock=clock, sleep_step=20,
                                run_fastboot=Mock(side_effect=fastboot),
                                adb_handler=adb)
        error = io.StringIO()
        with contextlib.redirect_stderr(error), \
             self.assertRaises(KeyboardInterrupt) as caught:
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_called_once()
        self.assertIsInstance(caught.exception.__cause__, ValueError)
        self.assertEqual(str(caught.exception.__cause__), 'serial permission failed')
        self.assertEqual(state['reboots'], 1)
        self.assertEqual(json.loads((controls.obs/'recovery.json').read_text())['result'],
                         {'status': 'android_returned'})
        self.assertIn('Ace 3 recovery: android_returned', error.getvalue())

    def test_returned_usb_path_is_checked_for_both_targets(self):
        data, slots = bootloader_data('b')
        for return_to in (False, True):
            with self.subTest(return_to=return_to):
                controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                        return_to=return_to, wait_path='1-1.4')
                with contextlib.redirect_stderr(io.StringIO()), \
                     self.assertRaisesRegex(ValueError, 'USB path changed after returning to Android'):
                    linux_session.run_session(controls.image, controls.obs)
                controls.safe_return.assert_called_once()
                self.assertFalse((controls.obs/'start.json').exists())

    def test_slow_transfer_resets_recovery_window(self):
        data, slots = bootloader_data('b')
        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                capture_error='serial capture failed',
                                clock=[1000], boot_advance=40)
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'serial capture failed'):
            linux_session.run_session(controls.image, controls.obs)
        controls.safe_return.assert_called_once()
        self.assertEqual(controls.safe_return.call_args.args[:3],
                         (PRIVATE, '1-1.2', 1000 + 40 + linux_session.RAM_RETURN_TIMEOUT))

    def test_boot_timeout_waits_for_late_fastboot_return(self):
        data, slots = bootloader_data('b')
        clock = [1000]
        state = {'phase': 'android'}

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                return HEADER+PHONE if state['phase'] == 'android' else HEADER
            if args == ('-s', PRIVATE, 'reboot', 'bootloader'):
                state['phase'] = 'fastboot'
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                return '1\n'
            if args == ('-s', PRIVATE, 'shell', '-T', 'QUERY'):
                return ''
            if args == ('-s', PRIVATE, 'shell', '-T', 'dumpsys battery'):
                return 'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n'
            self.fail(args)

        def fastboot(args, timeout=30):
            if args == ['devices']:
                text = f'{PRIVATE}\tfastboot\n' if clock[0] >= 1210 else ''
                return SimpleNamespace(returncode=0, stdout=text, stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                state['phase'] = 'android'
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        run_fastboot = Mock(side_effect=fastboot)
        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                real_safe_return=True, clock=clock, boot_advance=120,
                                boot_error='Fastboot boot timed out', sleep_step=50,
                                run_fastboot=run_fastboot, adb_handler=adb)
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'Fastboot boot timed out'):
            linux_session.run_session(controls.image, controls.obs)
        self.assertGreaterEqual(clock[0], 1210)
        calls = [entry.args[0] for entry in run_fastboot.call_args_list]
        self.assertIn(['-s', PRIVATE, 'reboot'], calls)
        self.assertEqual(json.loads((controls.obs/'recovery.json').read_text())['result'],
                         {'status': 'android_returned'})
        failure = json.loads((controls.obs/'failure.json').read_text())['result']
        self.assertEqual(failure['stage'], 'request_ram')
        self.assertEqual(failure['capture'], 'not_started')
        self.assertEqual(failure['failure']['kind'], 'error')
        self.assertEqual(failure['failure']['type'], 'ValueError')
        self.assertEqual(failure['failure']['message'], 'Fastboot boot timed out')
        self.assertEqual(failure['command'],
                         {'bootloader_request': True, 'ram_boot': True,
                          'return_reboot': True})
        self.assertEqual(failure['reboot'],
                         {'attempted': True, 'rebooted': True, 'failed': False})
        self.assertEqual(failure['device'], {'android': 'ready', 'fastboot': 'ready'})
        self.assertEqual(failure['recovery'], 'android_returned')

    def test_boot_or_accessory_failure_does_not_enter_capture(self):
        data, slots = bootloader_data('b')
        for mode, message in (
            ('interrupt', None),
            ('bad_ack', 'Fastboot boot was not acknowledged'),
            ('gadget', 'RAM USB accessory did not appear'),
        ):
            with self.subTest(mode=mode):
                controls = self.prepare(dict(values=data, confirmed_ab=slots))
                if mode == 'interrupt':
                    controls.boot_image.side_effect = KeyboardInterrupt()
                elif mode == 'bad_ack':
                    controls.boot_image.side_effect = lambda *args, **kwargs: {
                        'status': 0, 'ok_count': 1, 'fail': False,
                        'sending': True, 'booting': True}
                with contextlib.ExitStack() as stack:
                    if mode == 'gadget':
                        stack.enter_context(patch.object(
                            linux_session, 'wait_gadget', side_effect=ValueError(message)))
                    with contextlib.redirect_stderr(io.StringIO()):
                        if mode == 'interrupt':
                            with self.assertRaises(KeyboardInterrupt):
                                linux_session.run_session(controls.image, controls.obs)
                        else:
                            with self.assertRaisesRegex(ValueError, message):
                                linux_session.run_session(controls.image, controls.obs)
                failure = json.loads((controls.obs/'failure.json').read_text())['result']
                self.assertEqual(failure['stage'], 'request_ram')
                self.assertEqual(failure['capture'], 'not_started')
                self.assertEqual(failure['command'],
                                 {'bootloader_request': True, 'ram_boot': True,
                                  'return_reboot': False})
                if mode == 'interrupt':
                    self.assertEqual(failure['failure']['kind'], 'interrupt')
                else:
                    self.assertEqual(failure['failure']['message'], message)

    def test_recovery_failure_preserves_original_error(self):
        data, slots = bootloader_data('b')
        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                capture_error='serial capture failed')
        controls.safe_return.side_effect = ValueError('recovery command failed')
        error = io.StringIO()
        with contextlib.redirect_stderr(error), \
             self.assertRaisesRegex(ValueError, 'serial capture failed'):
            linux_session.run_session(controls.image, controls.obs)
        self.assertEqual(json.loads((controls.obs/'recovery.json').read_text())['result'],
                         {'status': 'unknown'})
        self.assertIn('Ace 3 recovery: unknown', error.getvalue())

    def test_other_phone_on_same_path_is_not_booted(self):
        data, slots = bootloader_data('b')

        def fastboot(args, timeout=30):
            return SimpleNamespace(returncode=0, stdout='OTHER\tfastboot\n', stderr='')

        run_fastboot = Mock(side_effect=fastboot)
        controls = self.prepare(dict(values=data, confirmed_ab=slots),
                                real_fastboot_wait=True, run_fastboot=run_fastboot)
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'different Fastboot device'):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_not_called()
        self.assertEqual([entry.args[0] for entry in run_fastboot.call_args_list],
                         [['devices']])

    def test_other_phone_on_same_path_is_not_rebooted(self):
        data, slots = bootloader_data('b')
        devices = []

        def fastboot(args, timeout=30):
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            self.assertEqual(args, ['devices'])
            devices.append(args)
            text = (f'{PRIVATE}\tfastboot\n' if len(devices) == 1
                    else 'OTHER\tfastboot\n')
            return SimpleNamespace(returncode=0, stdout=text, stderr='')

        run_fastboot = Mock(side_effect=fastboot)
        controls = self.prepare(dict(values=data, confirmed_ab=slots), return_to=True,
                                real_fastboot_wait=True, run_fastboot=run_fastboot)
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaisesRegex(ValueError, 'different Fastboot device'):
            linux_session.run_session(controls.image, controls.obs)
        controls.boot_image.assert_called_once()
        self.assertEqual([entry.args[0] for entry in run_fastboot.call_args_list],
                         [['devices'], ['-s', PRIVATE, 'getvar', 'is-userspace'],
                          ['devices']])


class Recovery(unittest.TestCase):
    def test_only_confirmed_target_is_returned(self):
        state = {'rebooted': False}
        calls = []

        def fastboot(args, timeout=30):
            calls.append(tuple(args))
            if args == ['devices']:
                return SimpleNamespace(returncode=0, stdout=f'{PRIVATE}\tfastboot\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                state['rebooted'] = True
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                return HEADER+PHONE if state['rebooted'] else HEADER
            if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                return '1\n'
            self.fail(args)

        boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)
        with patch.object(linux_session, 'run_fastboot', side_effect=fastboot), \
             patch.object(linux_session.survey, 'adb', side_effect=adb), \
             patch.object(linux_session, 'find_usb', return_value=boot_usb), \
             patch.object(linux_session.time, 'sleep'):
            result = linux_session.safe_android_return(
                PRIVATE, '1-1.2', linux_session.time.monotonic()+10)
        self.assertEqual(result, 'android_returned')
        self.assertEqual(calls, [('devices',),
                                 ('-s', PRIVATE, 'getvar', 'is-userspace'),
                                 ('-s', PRIVATE, 'reboot')])

    def test_other_devices_are_left_alone(self):
        boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)
        deadline = linux_session.time.monotonic()+10
        for name, text, usb, expected in (
            ('other serial', 'OTHER\tfastboot\n', boot_usb, 'other_device'),
            ('other path', f'{PRIVATE}\tfastboot\n',
             linux_session.UsbDevice('1-1.3', '18d1', 'd00d', None, None), 'other_device'),
            ('fastbootd', f'{PRIVATE}\tfastbootd\n', boot_usb, 'unconfirmed'),
            ('no permission', '????????????\tno permissions\n', boot_usb, 'unconfirmed'),
        ):
            calls = []

            def fastboot(args, timeout=30):
                calls.append(tuple(args))
                return SimpleNamespace(returncode=0, stdout=text, stderr='')

            with self.subTest(name=name), \
                 patch.object(linux_session, 'run_fastboot', side_effect=fastboot), \
                 patch.object(linux_session.survey, 'adb', return_value=HEADER), \
                 patch.object(linux_session, 'find_usb', return_value=usb):
                result = linux_session.safe_android_return(PRIVATE, '1-1.2', deadline)
            self.assertEqual(result, expected)
            self.assertNotIn(('reboot',), calls)
            self.assertNotIn(('-s', PRIVATE, 'reboot'), calls)

    def test_failed_getvar_output_does_not_reboot(self):
        calls = []

        def fastboot(args, timeout=30):
            calls.append(tuple(args))
            if args == ['devices']:
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=1, stdout='is-userspace: no\n', stderr='')
            self.fail(args)

        boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)
        with patch.object(linux_session, 'run_fastboot', side_effect=fastboot), \
             patch.object(linux_session.survey, 'adb', return_value=HEADER), \
             patch.object(linux_session, 'find_usb', return_value=boot_usb):
            result = linux_session.safe_android_return(
                PRIVATE, '1-1.2', linux_session.time.monotonic()+10)
        self.assertEqual(result, 'unconfirmed')
        self.assertEqual(calls, [('devices',), ('-s', PRIVATE, 'getvar', 'is-userspace')])

    def test_other_offline_device_stops_recovery(self):
        other_offline = HEADER + 'OTHER\toffline usb:1-1.2 product:PJE110 transport_id:4\n'
        calls = []

        def fastboot(args, timeout=30):
            calls.append(tuple(args))
            return SimpleNamespace(returncode=0,
                                   stdout=f'{PRIVATE}\tfastboot\n', stderr='')

        boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)
        with patch.object(linux_session, 'run_fastboot', side_effect=fastboot), \
             patch.object(linux_session.survey, 'adb', return_value=other_offline), \
             patch.object(linux_session, 'find_usb', return_value=boot_usb):
            result = linux_session.safe_android_return(
                PRIVATE, '1-1.2', linux_session.time.monotonic()+10)
        self.assertEqual(result, 'other_device')
        self.assertEqual(calls, [])

    def test_failed_device_listing_does_not_reboot(self):
        calls = []

        def fastboot(args, timeout=30):
            calls.append(tuple(args))
            return SimpleNamespace(returncode=1,
                                   stdout=f'{PRIVATE}\tfastboot\n', stderr='')

        with patch.object(linux_session, 'run_fastboot', side_effect=fastboot), \
             patch.object(linux_session.survey, 'adb', return_value=HEADER), \
             patch.object(linux_session, 'find_usb'):
            result = linux_session.safe_android_return(
                PRIVATE, '1-1.2', linux_session.time.monotonic()+10)
        self.assertEqual(result, 'unconfirmed')
        self.assertEqual(calls, [('devices',)])

    def test_original_offline_device_still_allows_return(self):
        state = {'rebooted': False}
        original_offline = (HEADER + f'{PRIVATE}\toffline usb:1-1.2 product:PJE110 '
                            'model:PJE110 transport_id:4\n')

        def fastboot(args, timeout=30):
            if args == ['devices']:
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                state['rebooted'] = True
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                return HEADER+PHONE if state['rebooted'] else original_offline
            if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                return '1\n'
            self.fail(args)

        boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)
        with patch.object(linux_session, 'run_fastboot', side_effect=fastboot), \
             patch.object(linux_session.survey, 'adb', side_effect=adb), \
             patch.object(linux_session, 'find_usb', return_value=boot_usb):
            result = linux_session.safe_android_return(
                PRIVATE, '1-1.2', linux_session.time.monotonic()+10)
        self.assertEqual(result, 'android_returned')

    def test_partial_android_identity_waits_after_reboot(self):
        state = {'rebooted': False, 'listings': 0}
        partial = HEADER + f'{PRIVATE}\tdevice usb:1-1.2 product:PJE110 model:PJE110\n'

        def fastboot(args, timeout=30):
            if args == ['devices']:
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                state['rebooted'] = True
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                if not state['rebooted']:
                    return HEADER
                state['listings'] += 1
                return partial if state['listings'] < 3 else HEADER+PHONE
            if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                return '1\n'
            self.fail(args)

        boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)
        with patch.object(linux_session, 'run_fastboot', side_effect=fastboot), \
             patch.object(linux_session.survey, 'adb', side_effect=adb), \
             patch.object(linux_session, 'find_usb', return_value=boot_usb), \
             patch.object(linux_session.time, 'sleep'):
            result = linux_session.safe_android_return(
                PRIVATE, '1-1.2', linux_session.time.monotonic()+10)
        self.assertEqual(result, 'android_returned')
        self.assertEqual(state['listings'], 3)

    def test_reboot_failure_is_reported(self):
        def fastboot(args, timeout=30):
            if args == ['devices']:
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            return SimpleNamespace(returncode=1, stdout='', stderr='')

        boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)
        with patch.object(linux_session, 'run_fastboot', side_effect=fastboot), \
             patch.object(linux_session.survey, 'adb', return_value=HEADER), \
             patch.object(linux_session, 'find_usb', return_value=boot_usb):
            self.assertEqual(
                linux_session.safe_android_return(
                    PRIVATE, '1-1.2', linux_session.time.monotonic()+10),
                'failed')

    def test_reboot_exception_is_unknown(self):
        calls = []
        clock = [0]

        def fastboot(args, timeout=30):
            calls.append(tuple(args))
            if args == ['devices']:
                return SimpleNamespace(returncode=0, stdout=f'{PRIVATE}\tfastboot\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            raise ValueError('Fastboot command could not run')

        boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)
        with patch.object(linux_session, 'run_fastboot', side_effect=fastboot), \
             patch.object(linux_session.survey, 'adb', return_value=HEADER), \
             patch.object(linux_session, 'find_usb', return_value=boot_usb), \
             patch.object(linux_session.time, 'monotonic', side_effect=lambda: clock[0]), \
             patch.object(linux_session.time, 'sleep',
                          side_effect=lambda _: clock.__setitem__(0, clock[0]+50)):
            result = linux_session.safe_android_return(
                PRIVATE, '1-1.2', 10)
        self.assertEqual(result, 'unknown')
        self.assertEqual(calls, [('devices',),
                                 ('-s', PRIVATE, 'getvar', 'is-userspace'),
                                 ('-s', PRIVATE, 'reboot')])

    def test_deferred_interrupt_during_reboot_does_not_retry(self):
        calls = []
        clock = [0]

        def fastboot(args, timeout=30):
            calls.append(tuple(args))
            if args == ['devices']:
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                raise KeyboardInterrupt()
            self.fail(args)

        boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)
        deferred = []
        with patch.object(linux_session, 'run_fastboot', side_effect=fastboot), \
             patch.object(linux_session.survey, 'adb', return_value=HEADER), \
             patch.object(linux_session, 'find_usb', return_value=boot_usb), \
             patch.object(linux_session.time, 'monotonic', side_effect=lambda: clock[0]), \
             patch.object(linux_session.time, 'sleep',
                          side_effect=lambda _: clock.__setitem__(0, clock[0]+50)):
            result = linux_session.safe_android_return(
                PRIVATE, '1-1.2', 10, deferred)
        self.assertEqual(result, 'unknown')
        self.assertEqual(len(deferred), 1)
        self.assertIsInstance(deferred[0], KeyboardInterrupt)
        self.assertEqual(calls.count(('-s', PRIVATE, 'reboot')), 1)

    def test_first_interrupt_waits_for_android_return(self):
        for mode in ('accepted', 'interrupted'):
            with self.subTest(mode=mode):
                clock = [0]
                state = {'rebooted': False, 'interrupts': 0, 'reboots': 0}

                def adb(*args, **kwargs):
                    if args == ('devices', '-l'):
                        if state['rebooted'] and mode == 'accepted' and not state['interrupts']:
                            state['interrupts'] = 1
                            raise KeyboardInterrupt()
                        if not state['rebooted'] or clock[0] < 100:
                            return HEADER
                        return HEADER+PHONE
                    if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                        return '1\n'
                    self.fail(args)

                def fastboot(args, timeout=30):
                    if args == ['devices']:
                        return SimpleNamespace(returncode=0,
                                               stdout=f'{PRIVATE}\tfastboot\n', stderr='')
                    if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                        return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
                    if args == ['-s', PRIVATE, 'reboot']:
                        state['reboots'] += 1
                        state['rebooted'] = True
                        if mode == 'interrupted':
                            raise KeyboardInterrupt()
                        return SimpleNamespace(returncode=0, stdout='', stderr='')
                    self.fail(args)

                boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)
                deferred = []
                with patch.object(linux_session, 'run_fastboot', side_effect=fastboot), \
                     patch.object(linux_session.survey, 'adb', side_effect=adb), \
                     patch.object(linux_session, 'find_usb', return_value=boot_usb), \
                     patch.object(linux_session.time, 'monotonic', side_effect=lambda: clock[0]), \
                     patch.object(linux_session.time, 'sleep',
                                  side_effect=lambda _: clock.__setitem__(0, clock[0]+50)):
                    result = linux_session.safe_android_return(
                        PRIVATE, '1-1.2', 1000, deferred)
                self.assertEqual(result, 'android_returned')
                self.assertEqual(len(deferred), 1)
                self.assertIsInstance(deferred[0], KeyboardInterrupt)
                self.assertEqual(state['reboots'], 1)

    def test_already_android_and_deadline(self):
        with patch.object(linux_session.survey, 'adb', side_effect=lambda *args, **kwargs: (
                HEADER+PHONE if args == ('devices', '-l') else '1\n')):
            self.assertEqual(
                linux_session.safe_android_return(
                    PRIVATE, '1-1.2', linux_session.time.monotonic()+10),
                'already_android')
        with patch.object(linux_session, 'run_fastboot',
                          return_value=SimpleNamespace(returncode=0, stdout='', stderr='')), \
             patch.object(linux_session.survey, 'adb', return_value=HEADER), \
             patch.object(linux_session, 'find_usb'):
            self.assertEqual(
                linux_session.safe_android_return(
                    PRIVATE, '1-1.2', linux_session.time.monotonic()-1),
                'not_found')

    def test_awaiting_transition_waits_for_deadline(self):
        clock = [0]
        with patch.object(linux_session.survey, 'adb', side_effect=lambda *args, **kwargs: (
                HEADER+PHONE if args == ('devices', '-l') else '1\n')), \
             patch.object(linux_session.time, 'monotonic', side_effect=lambda: clock[0]), \
             patch.object(linux_session.time, 'sleep',
                          side_effect=lambda _: clock.__setitem__(0, clock[0]+50)):
            result = linux_session.safe_android_return(
                PRIVATE, '1-1.2', 100, awaiting_transition=True)
        self.assertEqual(result, 'already_android')
        self.assertGreaterEqual(clock[0], 100)

    def test_waits_for_late_fastboot_through_guest_window(self):
        clock = {'now': 0.0}
        state = {'rebooted': False}
        calls = []

        def sleep(seconds):
            clock['now'] += 50

        def fastboot(args, timeout=30):
            calls.append(tuple(args))
            if args == ['devices']:
                text = f'{PRIVATE}\tfastboot\n' if clock['now'] >= 90 else ''
                return SimpleNamespace(returncode=0, stdout=text, stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            self.assertEqual(args, ['-s', PRIVATE, 'reboot'])
            state['rebooted'] = True
            return SimpleNamespace(returncode=0, stdout='', stderr='')

        boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)

        def adb(*args, **kwargs):
            if args == ('devices', '-l'):
                return HEADER+PHONE if state['rebooted'] else HEADER
            if args == ('-s', PRIVATE, 'shell', '-T', 'getprop sys.boot_completed'):
                return '1\n'
            self.fail(args)

        with patch.object(linux_session, 'run_fastboot', side_effect=fastboot), \
             patch.object(linux_session.survey, 'adb', side_effect=adb), \
             patch.object(linux_session, 'find_usb', return_value=boot_usb), \
             patch.object(linux_session.time, 'monotonic', side_effect=lambda: clock['now']), \
             patch.object(linux_session.time, 'sleep', side_effect=sleep):
            result = linux_session.safe_android_return(PRIVATE, '1-1.2', 110)
        self.assertEqual(result, 'android_returned')
        self.assertGreaterEqual(clock['now'], 90)
        self.assertIn(('devices',), calls)
        self.assertIn(('-s', PRIVATE, 'reboot'), calls)

    def test_android_confirmation_timeout(self):
        clock = {'now': 0.0}

        def fastboot(args, timeout=30):
            if args == ['devices']:
                return SimpleNamespace(returncode=0,
                                       stdout=f'{PRIVATE}\tfastboot\n', stderr='')
            if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                return SimpleNamespace(returncode=0, stdout='is-userspace: no\n', stderr='')
            return SimpleNamespace(returncode=0, stdout='', stderr='')

        boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)
        with patch.object(linux_session, 'run_fastboot', side_effect=fastboot), \
             patch.object(linux_session.survey, 'adb', return_value=HEADER), \
             patch.object(linux_session, 'find_usb', return_value=boot_usb), \
             patch.object(linux_session.time, 'monotonic', side_effect=lambda: clock['now']), \
             patch.object(linux_session.time, 'sleep', side_effect=lambda _: clock.__setitem__('now', clock['now']+50)):
            result = linux_session.safe_android_return(PRIVATE, '1-1.2', 110)
        self.assertEqual(result, 'reboot_sent')

    def test_requires_classic_fastboot_mode(self):
        boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)
        for name, output, failure, expected in (
            ('user space', 'is-userspace: yes\n', False, 'wrong_mode'),
            ('missing', '', False, 'unconfirmed'),
            ('command failure', '', True, 'unconfirmed'),
        ):
            calls = []

            def fastboot(args, timeout=30):
                calls.append(tuple(args))
                if args == ['devices']:
                    return SimpleNamespace(returncode=0,
                                           stdout=f'{PRIVATE}\tfastboot\n', stderr='')
                if args == ['-s', PRIVATE, 'getvar', 'is-userspace']:
                    if failure:
                        raise ValueError('Fastboot command could not run')
                    return SimpleNamespace(returncode=0, stdout=output, stderr='')
                self.fail(args)

            with self.subTest(name=name), \
                 patch.object(linux_session, 'run_fastboot', side_effect=fastboot), \
                 patch.object(linux_session.survey, 'adb', return_value=HEADER), \
                 patch.object(linux_session, 'find_usb', return_value=boot_usb):
                result = linux_session.safe_android_return(
                    PRIVATE, '1-1.2', linux_session.time.monotonic()+10)
            self.assertEqual(result, expected)
            self.assertNotIn(('-s', PRIVATE, 'reboot'), calls)

    def test_recovery_deadline(self):
        session = linux_session.Session()
        session.transition_deadline = 140
        session.ram_deadline = 100 + linux_session.RAM_RETURN_TIMEOUT
        session.fastboot_return_deadline = 150
        session.android_deadline = 300
        for stage, expected in (
            (linux_session.Stage.CONFIRM_BOOTLOADER, 140),
            (linux_session.Stage.CONFIRM_STOCK, 140),
            (linux_session.Stage.REQUEST_RAM, 100 + linux_session.RAM_RETURN_TIMEOUT),
            (linux_session.Stage.CAPTURE, 100 + linux_session.RAM_RETURN_TIMEOUT),
            (linux_session.Stage.RETURN_FASTBOOT, 150),
            (linux_session.Stage.RETURN_ANDROID, 300),
            (linux_session.Stage.ANDROID_CONFIRM, 300),
        ):
            with self.subTest(stage=stage):
                session.stage = stage
                self.assertEqual(session.stage_deadline(), expected)
        self.assertGreater(linux_session.RAM_RETURN_TIMEOUT, 75)

    def test_capture_entry_requires_acknowledgement_and_accessory(self):
        session = linux_session.Session()
        session.stage = linux_session.Stage.REQUEST_RAM
        session.ram_boot_attempted = True
        with self.assertRaisesRegex(ValueError, 'capture requires'):
            session.begin_capture()
        session.acknowledge_ram()
        with self.assertRaisesRegex(ValueError, 'capture requires'):
            session.begin_capture()
        session.confirm_accessory()
        session.begin_capture()
        self.assertIs(session.stage, linux_session.Stage.CAPTURE)

    def test_stage_transition_commits_deadline_before_stage(self):
        session = linux_session.Session()
        with patch.object(linux_session.time, 'monotonic', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                session.begin_bootloader_request()
        self.assertIs(session.stage, linux_session.Stage.PREFLIGHT)
        self.assertIsNone(session.transition_deadline)
        self.assertFalse(session.bootloader_request_attempted)

        session = linux_session.Session()
        session.stage = linux_session.Stage.CONFIRM_STOCK
        session.transition_deadline = 140
        with patch.object(linux_session.time, 'monotonic', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                session.begin_ram_request()
        self.assertIs(session.stage, linux_session.Stage.CONFIRM_STOCK)
        self.assertIsNone(session.ram_deadline)
        self.assertFalse(session.ram_boot_attempted)

        for method in ('begin_return_fastboot', 'confirm_returned_fastboot',
                       'begin_return_android'):
            with self.subTest(method=method):
                session = linux_session.Session()
                session.stage = linux_session.Stage.CAPTURE
                session.boot_started = 100
                session.ram_deadline = 210
                with patch.object(linux_session.time, 'monotonic',
                                  side_effect=KeyboardInterrupt):
                    with self.assertRaises(KeyboardInterrupt):
                        getattr(session, method)()
                self.assertIs(session.stage, linux_session.Stage.CAPTURE)
                self.assertEqual(session.stage_deadline(), 210)
                self.assertIsNone(session.fastboot_return_deadline)
                self.assertIsNone(session.android_deadline)

        session = linux_session.Session()
        session.stage = linux_session.Stage.REQUEST_RAM
        session.ram_boot_attempted = True
        session.ram_deadline = 500
        with patch.object(linux_session.time, 'monotonic', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                session.finish_ram_request()
        self.assertIs(session.stage, linux_session.Stage.REQUEST_RAM)
        self.assertIsNone(session.boot_started)
        self.assertEqual(session.stage_deadline(), 500)

    def test_recovery_entry_supplies_missing_deadline(self):
        cases = (
            (linux_session.Stage.REQUEST_BOOTLOADER,
             500 + linux_session.BOOTLOADER_TIMEOUT),
            (linux_session.Stage.RETURN_FASTBOOT,
             500 + linux_session.BOOTLOADER_TIMEOUT),
            (linux_session.Stage.REQUEST_RAM,
             500 + linux_session.BOOT_IMAGE_TIMEOUT + linux_session.RAM_RETURN_TIMEOUT),
            (linux_session.Stage.CAPTURE,
             500 + linux_session.BOOT_IMAGE_TIMEOUT + linux_session.RAM_RETURN_TIMEOUT),
            (linux_session.Stage.RETURN_ANDROID,
             500 + linux_session.ANDROID_TIMEOUT),
        )
        for stage, expected in cases:
            with self.subTest(stage=stage):
                session = linux_session.Session()
                session.bind(PRIVATE, '1-1.2')
                session.stage = stage
                with patch.object(linux_session.time, 'monotonic',
                                  return_value=500):
                    session.ensure_recovery_deadline()
                self.assertEqual(session.stage_deadline(), expected)

    def test_android_wait_conflict_is_a_terminal_reason(self):
        session = linux_session.Session()
        session.bind(PRIVATE, '1-1.2')
        other_offline = HEADER + 'OTHER\toffline usb:1-1.2 product:PJE110 transport_id:4\n'
        with patch.object(linux_session.survey, 'adb', return_value=other_offline):
            with self.assertRaisesRegex(ValueError, 'different Android device'):
                linux_session.wait_android_path(
                    timeout=5, serial=PRIVATE, usb_path='1-1.2', session=session)
        self.assertEqual(session.stop_reason, 'other_device')
        with patch.object(linux_session.survey, 'adb') as adb:
            self.assertEqual(session.recover(), 'other_device')
            adb.assert_not_called()

    def test_return_reboot_rechecks_deadline_before_command(self):
        session = linux_session.Session()
        session.bind(PRIVATE, '1-1.2')
        with patch.object(linux_session.time, 'monotonic', return_value=100), \
             patch.object(linux_session, 'run_fastboot') as run:
            with self.assertRaisesRegex(ValueError, 'Fastboot deadline expired'):
                session.send_return_reboot(100)
            run.assert_not_called()
        self.assertFalse(session.reboot.attempted)

    def test_return_reboot_uses_one_pre_send_sample_for_timeout_and_window(self):
        session = linux_session.Session()
        session.bind(PRIVATE, '1-1.2')
        samples = []

        def monotonic():
            samples.append(None)
            return 139.0 if len(samples) <= 2 else 141.0

        calls = []

        def fastboot(args, timeout=30):
            calls.append((len(samples), args, timeout))
            return SimpleNamespace(returncode=0, stdout='', stderr='')

        with patch.object(linux_session.time, 'monotonic', side_effect=monotonic), \
             patch.object(linux_session, 'run_fastboot', side_effect=fastboot):
            session.send_return_reboot(140)
        self.assertEqual(calls, [(1, ['-s', PRIVATE, 'reboot'], 1.0)])
        self.assertEqual(session.android_deadline,
                         139.0 + linux_session.ANDROID_TIMEOUT)
        self.assertTrue(session.reboot.attempted)
        self.assertTrue(session.reboot.rebooted)
        self.assertFalse(session.reboot.failed)


class VerifyRun(unittest.TestCase):
    def check(self, return_to, *, same_usb=True, mode='android', previous=None,
              bootloader=None, real_boot_observation=False):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        image, run = root/'image', root/'run'
        image.mkdir()
        run.mkdir()
        boot = b'boot'
        digest = linux_session.sha(boot)
        (image/'boot.img').write_bytes(boot)
        (image/'astonc.dtb').write_bytes(b'')
        manifest = {'tag': TAG, 'sha256': {'boot.img': digest}}
        if return_to:
            manifest['return_to'] = 'bootloader'

        def put(name, value):
            (run/(name+'.json')).write_text(json.dumps({'result': value}))

        stock = {'slot': '_b'}
        put('used', {'method': 'fastboot boot', 'bytes': len(boot), 'sha256': digest})
        put('ack', {'status': 0, 'ok_count': 2, 'fail': False,
                    'sending': True, 'booting': True})
        put('power', {})
        put('android', stock)
        put('bootloader', bootloader if bootloader is not None else {})
        put('start', {'mode': mode, 'same_usb': same_usb})
        put('descriptor', {})
        put('report', {})
        if return_to:
            put('return-bootloader', bootloader if bootloader is not None else {})
        else:
            put('return', stock)
        if previous is not None:
            put('previous-bootloader', previous)
        boot_observation = Mock(return_value={})
        patches = [
            patch.object(linux_session.verify.ram.fdt, 'parse', return_value=object()),
            patch.object(linux_session.verify.ram_report, 'power'),
            patch.object(linux_session.verify.ram_report, 'stock'),
            patch.object(linux_session.verify.ram_report, 'receipt', return_value={}),
            patch.object(linux_session.verify.ram_report, 'check_board_record'),
        ]
        if not real_boot_observation:
            patches.append(patch.object(
                linux_session.verify.ram_report, 'boot_observation', boot_observation))
        with contextlib.ExitStack() as stack:
            for item in patches:
                stack.enter_context(item)
            result = linux_session.verify.check_run(run, image, manifest)
        return result, boot_observation, stock

    def test_identity_rejected_for_both_returns(self):
        for return_to in (False, True):
            with self.subTest(return_to=return_to), \
                 self.assertRaisesRegex(ValueError, 'missing session identity check'):
                self.check(return_to, same_usb=False)

    def test_identity_and_stock_slot_forwarded(self):
        for return_to in (False, True):
            with self.subTest(return_to=return_to):
                result, boot_observation, stock = self.check(return_to)
                self.assertIsNone(result)
                self.assertEqual(boot_observation.call_args_list[0].kwargs.get('stock'), stock)

    def test_bootloader_entry_requires_previous_record(self):
        for return_to in (False, True):
            with self.subTest(return_to=return_to), \
                 self.assertRaisesRegex(ValueError, 'missing or oversized previous-bootloader'):
                self.check(return_to, mode='bootloader')

    def test_bootloader_entry_checks_previous_slots_for_both_returns(self):
        data_b, slots_b = bootloader_data('b')
        data_a, slots_a = bootloader_data('a')
        loader_b = dict(values=data_b, confirmed_ab=slots_b)
        loader_a = dict(values=data_a, confirmed_ab=slots_a)
        for return_to in (False, True):
            with self.subTest(return_to=return_to, mismatch=True), \
                 self.assertRaisesRegex(ValueError, 'bootloader observations changed'):
                self.check(return_to, mode='bootloader', previous=loader_a,
                           bootloader=loader_b, real_boot_observation=True)
            result, _, _ = self.check(return_to, mode='bootloader', previous=loader_b,
                                      bootloader=loader_b, real_boot_observation=True)
            self.assertIsNone(result)


class CommandLine(unittest.TestCase):
    def run_main(self, change, manifest):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        original = root/'image'
        original.mkdir()
        link = root/'latest'
        link.symlink_to(original, target_is_directory=True)
        out = io.StringIO()

        def session(image, observations, rootfs, timeout):
            self.assertEqual(image, link)
            change(link, root)
            return root/'observation', manifest

        with patch.object(linux_session, 'run_session', side_effect=session), \
             patch.object(linux_session.sys, 'platform', 'linux'), \
             patch.object(linux_session.sys, 'argv',
                          ['linux_session.py', str(link), str(root/'observation')]), \
             patch.object(linux_session.os, 'umask'), \
             contextlib.redirect_stdout(out):
            linux_session.main()
        return out.getvalue()

    def test_link_changes_do_not_affect_reported_manifest(self):
        def retarget(link, root):
            other = root/'other'
            other.mkdir()
            (other/'manifest.json').write_text(json.dumps({'tag': TAG}))
            link.unlink()
            link.symlink_to(other, target_is_directory=True)

        manifest = {'tag': TAG, 'retail_rootfs': 'filesystem',
                    'sha256': {}, 'usb_sha256': 'a'*64}
        for name, change in (('removed', lambda link, root: link.unlink()),
                             ('retargeted', retarget)):
            with self.subTest(name=name):
                output = self.run_main(change, manifest)
                self.assertIn('Ace 3 Linux session captured and verified.', output)
                self.assertIn('Original PR1.3 filesystem not checked; '
                              'rerun verify.py with --rootfs.', output)

    def test_minimal_manifest_does_not_print_rootfs_reminder(self):
        def retarget(link, root):
            other = root/'other'
            other.mkdir()
            (other/'manifest.json').write_text(
                json.dumps({'tag': TAG, 'retail_rootfs': 'filesystem'}))
            link.unlink()
            link.symlink_to(other, target_is_directory=True)

        manifest = {'tag': TAG, 'sha256': {}, 'usb_sha256': 'a'*64}
        output = self.run_main(retarget, manifest)
        self.assertIn('Ace 3 Linux session captured and verified.', output)
        self.assertNotIn('Original PR1.3 filesystem not checked', output)

    def test_unbuffered_recovery_notice_keeps_exit_code(self):
        root = linux_session.ROOT
        for signum in (signal.SIGHUP, signal.SIGTERM):
            with self.subTest(signum=signum):
                script = (
                    'import sys\n'
                    f'sys.path[:0] = [{str(root/"ports/astonc")!r}, {str(root)!r}]\n'
                    'import linux_session\n'
                    "linux_session.write_stderr('Ace 3 recovery: android_returned (test)\\n')\n"
                    f'raise linux_session.TerminationRequest({signum})\n'
                )
                read_fd, write_fd = os.pipe()
                os.close(read_fd)
                try:
                    process = subprocess.Popen(
                        [sys.executable, '-B', '-c', script],
                        stdout=subprocess.DEVNULL, stderr=write_fd)
                finally:
                    os.close(write_fd)
                self.assertEqual(process.wait(timeout=30), 128 + signum)


class Serial(unittest.TestCase):
    def test_raw_mode_failure_closes_the_port(self):
        for error in (OSError('not ready'), termios.error(5, 'I/O error')):
            with self.subTest(error=type(error).__name__), \
                 patch.object(linux_session.os, 'open', return_value=17) as opened, \
                 patch.object(linux_session.tty, 'setraw', side_effect=error), \
                 patch.object(linux_session.os, 'close') as closed:
                with self.assertRaises(type(error)):
                    linux_session.open_raw_tty(Path('/dev/ttyACM0'))
            opened.assert_called_once()
            closed.assert_called_once_with(17)

    def test_capture_reopens_after_raw_mode_failure(self):
        for error in (OSError('not ready'), termios.error(5, 'I/O error')):
            gadget = linux_session.UsbDevice('3-3', '1d6b', '0104', usb_identity.PRODUCT, SERIAL)
            attempts = []

            def open_raw(_):
                attempts.append('open')
                if len(attempts) == 1:
                    raise error
                return 17

            with self.subTest(error=type(error).__name__), tempfile.TemporaryDirectory() as tmp:
                obs = linux_session.create_observations(Path(tmp)/'run')
                with patch.object(linux_session, 'find_usb', side_effect=[gadget, gadget, None]), \
                     patch.object(linux_session, 'gadget_tty', return_value=Path('/dev/ttyACM0')), \
                     patch.object(linux_session, 'open_raw_tty', side_effect=open_raw), \
                     patch.object(linux_session.select, 'select', return_value=([17], [], [])), \
                     patch.object(linux_session.os, 'read', return_value=b'row\n') as read, \
                     patch.object(linux_session.os, 'close'), \
                     patch.object(linux_session.time, 'sleep'):
                    sent = linux_session.capture_serial(
                        obs, {'usb_sha256': linux_session.sha(SERIAL.encode())},
                        gadget, None, None, timeout=5)
                self.assertFalse(sent)
                self.assertEqual(attempts, ['open', 'open'])
                read.assert_called_once()
                self.assertEqual((obs/'serial.bin').read_bytes(), b'row\n')

    def test_capture_rejects_accessory_changed_before_reopen(self):
        expected = linux_session.UsbDevice('1-1.2', '1d6b', '0104', usb_identity.PRODUCT, SERIAL)
        replacements = (
            linux_session.UsbDevice('1-1.3', '1d6b', '0104', usb_identity.PRODUCT, SERIAL),
            linux_session.UsbDevice('1-1.2', '1d6b', '0104', 'other product', SERIAL),
            linux_session.UsbDevice('1-1.2', '1d6b', '0104', usb_identity.PRODUCT, 'ha3'+'b'*16),
        )
        for replacement in replacements:
            attempts = []

            def open_raw(_):
                attempts.append('open')
                raise OSError('not ready')

            with self.subTest(replacement=replacement.name), tempfile.TemporaryDirectory() as tmp:
                obs = linux_session.create_observations(Path(tmp)/'run')
                with patch.object(linux_session, 'find_usb',
                                  side_effect=[expected, replacement]), \
                     patch.object(linux_session, 'gadget_tty',
                                  return_value=Path('/dev/ttyACM0')), \
                     patch.object(linux_session, 'open_raw_tty', side_effect=open_raw), \
                     patch.object(linux_session.os, 'read') as read, \
                     patch.object(linux_session.os, 'close'), \
                     patch.object(linux_session.time, 'sleep'):
                    with self.assertRaisesRegex(linux_session.IdentityConflict,
                                                'different RAM accessory'):
                        linux_session.capture_serial(
                            obs, {'usb_sha256': linux_session.sha(SERIAL.encode())},
                            expected, None, None, timeout=5)
                self.assertEqual(len(attempts), 1)
                read.assert_not_called()

    def test_capture_rejects_wrong_serial_digest(self):
        expected = linux_session.UsbDevice('1-1.2', '1d6b', '0104', usb_identity.PRODUCT, SERIAL)
        with tempfile.TemporaryDirectory() as tmp:
            obs = linux_session.create_observations(Path(tmp)/'run')
            with patch.object(linux_session, 'find_usb', return_value=expected), \
                 patch.object(linux_session.os, 'read') as read:
                with self.assertRaisesRegex(linux_session.IdentityConflict,
                                            'different RAM accessory'):
                    linux_session.capture_serial(
                        obs, {'usb_sha256': '0'*64}, expected, None, None, timeout=5)
            read.assert_not_called()


if __name__ == '__main__':
    unittest.main()
