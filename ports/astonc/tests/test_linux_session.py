# SPDX-License-Identifier: GPL-2.0-only
"""Synthetic Linux host checks. No phone, USB device, sysfs or serial port needed."""
import contextlib
import io
import json
import stat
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

    def test_bootloader_reads_slots_twice(self):
        data, slots = bootloader_data('b')
        counts = {}

        def fastboot(args, timeout=30):
            self.assertEqual(args[0], 'getvar')
            name = args[1]
            counts[name] = counts.get(name, 0)+1
            value = data[name]
            if name == 'current-slot' and counts[name] == 2:
                value = 'a'
            return SimpleNamespace(returncode=0, stdout=f'{name}: {value}\n', stderr='')

        with patch.object(linux_session, 'run_fastboot', side_effect=fastboot):
            loader = linux_session.bootloader_values()
        self.assertEqual(loader['values']['current-slot'], 'b')
        self.assertEqual(loader['confirmed_ab']['current-slot'], 'a')
        for name in linux_session.SLOT_FIELDS:
            self.assertEqual(counts[name], 2)
        for name in set(linux_session.BOOTLOADER_FIELDS) - set(linux_session.SLOT_FIELDS):
            self.assertEqual(counts[name], 1)
        with self.assertRaisesRegex(ValueError, 'inconsistent A/B observations'):
            linux_session.ram_report.boot_observation(loader, 1024, stock={'slot': '_b'})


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
            with self.assertRaises(ValueError):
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
            with self.assertRaises(ValueError):
                linux_session.gadget_tty(device, sys_root, dev_root)
            self.assertIsNone(linux_session.gadget_tty(
                linux_session.UsbDevice('3-9', '1d6b', '0104', None, None), sys_root, dev_root))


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
        manifest = {'tag': TAG, 'usb_sha256': linux_session.sha(SERIAL.encode())}
        if return_to:
            manifest['return_to'] = 'bootloader'
        boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)
        gadget = linux_session.UsbDevice('1-1.2', '1d6b', '0104', usb_identity.PRODUCT, SERIAL)
        fastboot_calls = []
        usb_calls = []
        adb_answers = {
            ('devices', '-l'): HEADER+PHONE,
            ('-d', 'shell', '-T', 'QUERY'): '',
            ('-d', 'shell', '-T', 'QUERY2'): '',
            ('-d', 'shell', '-T', 'dumpsys battery'):
                'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n',
            ('-d', 'reboot', 'bootloader'): '',
        }

        def adb(*args):
            key = args[3:] if args[:3] == ('-d', 'shell', '-T') else args
            if key in (('QUERY',), ('QUERY2',)):
                return ''
            return adb_answers[args]

        def find_usb(ids, root=Path('/sys/bus/usb/devices')):
            usb_calls.append(ids)
            if ids == linux_session.FASTBOOT_IDS:
                fastboot_calls.append(1)
                return None if len(fastboot_calls) == 1 else boot_usb
            return None

        def capture(obs, manifest, request, wire, timeout=linux_session.SERIAL_TIMEOUT):
            (obs/'serial.bin').write_bytes(b'raw')
            return False

        def summary(_):
            return {'battery_percent': '77'}

        patches = [
            patch.object(linux_session, 'load_image', return_value=(manifest, object())),
            patch.object(linux_session, 'find_usb', side_effect=find_usb),
            patch.object(linux_session, 'wait_classic_fastboot'),
            patch.object(linux_session, 'bootloader_values', return_value={'values': {}, 'confirmed_ab': {}}),
            patch.object(linux_session, 'boot_image', return_value={
                'status': 0, 'ok_count': 2, 'fail': False, 'sending': True, 'booting': True}),
            patch.object(linux_session, 'wait_gadget', return_value=gadget),
            patch.object(linux_session, 'capture_serial', side_effect=capture),
            patch.object(linux_session, 'report_from_serial', return_value={'matches': 2}),
            patch.object(linux_session, 'wait_android_path', return_value='1-1.2'),
            patch.object(linux_session, 'run_fastboot', return_value=SimpleNamespace(returncode=0)),
            patch.object(linux_session.ram_report, 'stock'),
            patch.object(linux_session.ram_report, 'power'),
            patch.object(linux_session.ram_report, 'boot_observation'),
            patch.object(linux_session.survey, 'adb', side_effect=adb),
            patch.object(linux_session.survey, 'summary', side_effect=summary),
            patch.object(linux_session.survey, 'query', return_value='QUERY'),
            patch.object(linux_session.verify, 'check_run'),
        ]
        stack = self.enterContext(contextlib.ExitStack())
        for item in patches:
            stack.enter_context(item)
        obs = root/'obs'
        result = linux_session.run_session(image, obs)
        self.assertEqual(result, obs.resolve())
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

    def test_fastboot_return(self):
        self.session(True)

    def test_android_return(self):
        self.session(False)


class Guards(unittest.TestCase):
    def prepare(self, loader, *, stock_slot='_b', capture_error=None,
                adb_listing=HEADER+PHONE, return_to=False, wait_path='1-1.2'):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        root = Path(tmp)
        image = root/'image'
        image.mkdir()
        (image/'boot.img').write_bytes(b'boot')
        manifest = {'tag': TAG, 'usb_sha256': linux_session.sha(SERIAL.encode())}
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
            ('-d', 'shell', '-T', 'QUERY'): '',
            ('-d', 'shell', '-T', 'dumpsys battery'):
                'status: 2\nhealth: 2\nlevel: 77\nscale: 100\ntemperature: 300\n',
            ('-d', 'reboot', 'bootloader'): '',
        }

        def adb(*args):
            if args in adb_answers:
                return adb_answers[args]
            raise AssertionError(args)

        def capture(obs, manifest, request, wire, timeout=linux_session.SERIAL_TIMEOUT):
            if capture_error is not None:
                raise ValueError(capture_error)
            (obs/'serial.bin').write_bytes(b'raw')
            return False

        boot_image = Mock(return_value={
            'status': 0, 'ok_count': 2, 'fail': False, 'sending': True, 'booting': True})
        safe_return = Mock(return_value='android_returned')
        run_fastboot = Mock(return_value=SimpleNamespace(returncode=0))
        patches = [
            patch.object(linux_session, 'load_image', return_value=(manifest, object())),
            patch.object(linux_session, 'find_usb', side_effect=find_usb),
            patch.object(linux_session, 'wait_classic_fastboot'),
            patch.object(linux_session, 'bootloader_values', return_value=loader),
            patch.object(linux_session, 'boot_image', boot_image),
            patch.object(linux_session, 'wait_gadget', return_value=gadget),
            patch.object(linux_session, 'capture_serial', side_effect=capture),
            patch.object(linux_session, 'report_from_serial', return_value={'matches': 2}),
            patch.object(linux_session, 'wait_android_path', return_value=wait_path),
            patch.object(linux_session, 'run_fastboot', run_fastboot),
            patch.object(linux_session, 'safe_android_return', safe_return),
            patch.object(linux_session.time, 'monotonic', return_value=1000),
            patch.object(linux_session.ram_report, 'stock'),
            patch.object(linux_session.ram_report, 'power'),
            patch.object(linux_session.survey, 'adb', side_effect=adb),
            patch.object(linux_session.survey, 'summary',
                         return_value={'battery_percent': '77', 'slot': stock_slot}),
            patch.object(linux_session.survey, 'query', return_value='QUERY'),
            patch.object(linux_session.verify, 'check_run'),
        ]
        stack = self.enterContext(contextlib.ExitStack())
        for item in patches:
            stack.enter_context(item)
        return SimpleNamespace(root=root, image=image, obs=root/'obs', boot_image=boot_image,
                               safe_return=safe_return, run_fastboot=run_fastboot,
                               fastboot_calls=fastboot_calls)

    def test_preflight_failure_does_not_touch_fastboot(self):
        controls = self.prepare(loader={'values': {}, 'confirmed_ab': {}},
                                adb_listing=HEADER)
        with self.assertRaises(ValueError):
            linux_session.run_session(controls.image, controls.obs)
        controls.run_fastboot.assert_not_called()
        controls.safe_return.assert_not_called()
        self.assertFalse((controls.obs/'recovery.json').exists())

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
        controls.safe_return.assert_called_once_with(
            PRIVATE, '1-1.2', 1000 + linux_session.RAM_RETURN_TIMEOUT)
        self.assertGreater(linux_session.RAM_RETURN_TIMEOUT, 75)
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


class Recovery(unittest.TestCase):
    def test_only_confirmed_target_is_returned(self):
        state = {'rebooted': False}
        calls = []

        def fastboot(args, timeout=30):
            calls.append(tuple(args))
            if args == ['devices']:
                return SimpleNamespace(returncode=0, stdout=f'{PRIVATE}\tfastboot\n', stderr='')
            if args == ['-s', PRIVATE, 'reboot']:
                state['rebooted'] = True
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            self.fail(args)

        def adb(*args):
            if args == ('devices', '-l'):
                return HEADER+PHONE if state['rebooted'] else HEADER
            if args == ('-d', 'shell', '-T', 'getprop sys.boot_completed'):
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
        self.assertEqual(calls, [('devices',), ('-s', PRIVATE, 'reboot')])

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

    def test_reboot_failure_is_reported(self):
        def fastboot(args, timeout=30):
            text = f'{PRIVATE}\tfastboot\n' if args == ['devices'] else ''
            return SimpleNamespace(returncode=1 if args != ['devices'] else 0,
                                   stdout=text, stderr='')

        boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)
        with patch.object(linux_session, 'run_fastboot', side_effect=fastboot), \
             patch.object(linux_session.survey, 'adb', return_value=HEADER), \
             patch.object(linux_session, 'find_usb', return_value=boot_usb):
            self.assertEqual(
                linux_session.safe_android_return(
                    PRIVATE, '1-1.2', linux_session.time.monotonic()+10),
                'failed')

    def test_already_android_and_deadline(self):
        with patch.object(linux_session.survey, 'adb', side_effect=lambda *args: (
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
            self.assertEqual(args, ['-s', PRIVATE, 'reboot'])
            state['rebooted'] = True
            return SimpleNamespace(returncode=0, stdout='', stderr='')

        boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)

        def adb(*args):
            if args == ('devices', '-l'):
                return HEADER+PHONE if state['rebooted'] else HEADER
            if args == ('-d', 'shell', '-T', 'getprop sys.boot_completed'):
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
            text = f'{PRIVATE}\tfastboot\n' if args == ['devices'] else ''
            return SimpleNamespace(returncode=0, stdout=text, stderr='')

        boot_usb = linux_session.UsbDevice('1-1.2', '18d1', 'd00d', None, None)
        with patch.object(linux_session, 'run_fastboot', side_effect=fastboot), \
             patch.object(linux_session.survey, 'adb', return_value=HEADER), \
             patch.object(linux_session, 'find_usb', return_value=boot_usb), \
             patch.object(linux_session.time, 'monotonic', side_effect=lambda: clock['now']), \
             patch.object(linux_session.time, 'sleep', side_effect=lambda _: clock.__setitem__('now', clock['now']+50)):
            result = linux_session.safe_android_return(PRIVATE, '1-1.2', 110)
        self.assertEqual(result, 'reboot_sent')

    def test_recovery_deadline(self):
        self.assertEqual(linux_session.recovery_deadline(False, None, 100), 140)
        self.assertEqual(linux_session.recovery_deadline(True, 100, None),
                         100+linux_session.RAM_RETURN_TIMEOUT)
        self.assertGreater(linux_session.RAM_RETURN_TIMEOUT, 75)


class VerifyRun(unittest.TestCase):
    def check(self, return_to, *, same_usb=True):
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
        put('bootloader', {})
        put('start', {'mode': 'android', 'same_usb': same_usb})
        put('descriptor', {})
        put('report', {})
        if return_to:
            put('return-bootloader', {})
        else:
            put('return', stock)
        boot_observation = Mock(return_value={})
        with patch.object(linux_session.verify.ram.fdt, 'parse', return_value=object()), \
             patch.object(linux_session.verify.ram_report, 'power'), \
             patch.object(linux_session.verify.ram_report, 'stock'), \
             patch.object(linux_session.verify.ram_report, 'boot_observation', boot_observation), \
             patch.object(linux_session.verify.ram_report, 'receipt', return_value={}), \
             patch.object(linux_session.verify.ram_report, 'check_board_record'):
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
                    sent = linux_session.capture_serial(obs, {}, None, None, timeout=5)
                self.assertFalse(sent)
                self.assertEqual(attempts, ['open', 'open'])
                read.assert_called_once()
                self.assertEqual((obs/'serial.bin').read_bytes(), b'row\n')


if __name__ == '__main__':
    unittest.main()
