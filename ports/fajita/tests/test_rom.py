"""Offline ROM envelope, USB separation and capacity accounting. No block access."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_rom
import clock_image
import hardware
import image
import layout
import linux739
import receiver
import wcn739
import rom


class Candidate(unittest.TestCase):
    def setUp(self):
        self.wire = b'known test payload' * 817
        self.info = dict(wifi=True, seconds=120, bytes=len(self.wire), sha256=image.sha(self.wire))

    def make(self, path, standalone):
        self.enterContext(mock.patch.object(rom, 'BANK_SIZE', 32768))
        info = self.info | dict(resident=True, wcn739='daily', wifi=False)
        desc = rom.save(path, self.wire, info, layer=bytes(40000), source='partition' if standalone else 'usb',
                        seed=rom.MIN_SEED if standalone else None)
        if standalone:
            desc['bank'] = 0
        return info | dict(rom=desc)

    def test_alternate_location_is_pinned_only_in_resident_boot(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            info = self.make(folder, True) | dict(resident=True, wifi=False)
            info['rom']['bank'] = 3
            self.assertEqual(rom.read(folder, info), (folder/rom.NAME).read_bytes())
            with self.assertRaises(ValueError):
                rom.read(folder, info | dict(resident=False))
            for bad in (dict(bank=True), dict(bank=1), dict(bank=4), dict(source='usb')):
                with self.assertRaises(ValueError):
                    rom.read(folder, info | dict(rom=info['rom'] | bad))
            self.assertEqual(rom.MAX_WIRE+image.PAGE, 128 << 20)

    def test_only_the_ram_desktop_uses_the_larger_transfer_limit(self):
        self.assertEqual(hardware.RAM_DESKTOP_WIRE, 144 << 20)
        self.assertEqual(rom.MAX_WIRE, (128 << 20) - image.PAGE)
        self.assertEqual(hardware.MAX_WIRE, 64 << 20)
        self.assertEqual(hardware.DESKTOP_RAW, 320 << 20)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder/hardware.NAME).write_bytes(self.wire)
            from unittest.mock import patch
            with patch.object(hardware, 'MAX_WIRE', len(self.wire)-1), \
                    patch.object(hardware, 'RAM_DESKTOP_WIRE', len(self.wire)):
                self.assertEqual(hardware.wire_bytes(folder, self.info | dict(desktop=True)), self.wire)
                with self.assertRaisesRegex(ValueError, 'RAM extension length'):
                    hardware.wire_bytes(folder, self.info)
            with patch.object(hardware, 'RAM_DESKTOP_WIRE', len(self.wire)-1):
                with self.assertRaisesRegex(ValueError, 'RAM extension length'):
                    hardware.wire_bytes(folder, self.info | dict(desktop=True))

    def test_envelope_round_trip_and_mixed_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            info = self.make(folder, False)
            path = folder/rom.NAME
            raw = path.read_bytes()
            self.assertEqual(len(raw) % 4096, 0)
            self.assertEqual(rom.read(folder, info), raw)
            self.assertEqual(hardware.wire_bytes(folder, info), self.wire)
            self.assertEqual(hardware.transfer_bytes(folder, info), raw)
            for field, value in (('capacity', 42), ('target', 'system_a'), ('bytes', len(raw)+1),
                                 ('sha256', '0'*64)):
                with self.assertRaises(ValueError):
                    rom.read(folder, info | dict(rom=info['rom'] | {field:value}))
            for offset in (0, 16, 4095, 4096, 4096 + len(self.wire) - 1, len(raw) - 1):
                broken = raw[:offset] + bytes([raw[offset] ^ 1]) + raw[offset+1:]
                path.write_bytes(broken)
                # Even rehashing the envelope must not bypass inner identity or padding.
                with self.assertRaises(ValueError):
                    rom.read(folder, info | dict(rom=info['rom'] | dict(sha256=image.sha(broken))))
            path.write_bytes(raw[:-1])
            with self.assertRaises(ValueError):
                rom.read(folder, info)

    def test_exact_rehearsal_and_transport_separation(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            trial, native = self.make(Path(a), False), self.make(Path(b), True)
            raw = hardware.transfer_bytes(Path(a), trial)
            self.assertEqual(raw, rom.read(Path(b), native))
            self.assertEqual(trial['rom']['sha256'], native['rom']['sha256'])
            self.assertEqual(trial['rom']['layer_sha256'], native['rom']['layer_sha256'])
            self.assertNotIn('bank', trial['rom'])
            self.assertEqual(native['rom']['bank'], 0)
            self.assertRaises(ValueError, rom.save, Path(a), self.wire, trial, source='usb', seed=None)
            with self.assertRaises(ValueError):
                hardware.transfer_bytes(Path(b), native)
            with self.assertRaisesRegex(ValueError, 'standalone'):
                clock_image.prepare(Path(b), dict(mode='standalone'), Path(b)/'stamped.img')

    def test_retail_envelope_uses_two_checked_usb_streams(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(rom, 'BANK_SIZE', 32768), \
                mock.patch.object(rom, 'OVERLAY_SIZE', 98304):
            root = Path(tmp)
            layer = b'lower' * 8000
            info = self.info | dict(resident=True, wifi=False, wcn739='daily', desktop=True,
                                    baseband_gw=True, baseband_rf=True, baseband_causes=True,
                                    retail_ui=True, mcompositor=True)
            desc = rom.save(root, self.wire, info, source='usb', seed=None, layer=layer)
            info['rom'] = desc
            raw = rom.read(root, info)
            meta = dict(mode='panel', hardware=info, pr13_overlay=dict(boot_files=1),
                        pr13_layer=dict(bytes=len(layer), sha256=image.sha(layer)),
                        page_flip=True, card_cache=True, card_filter=True, card_worker=True, keyboard=True,
                        organiser=True, ams641rw=True, chinese=True, system_ui=True,
                        upstart='networks', pr13_setup='configured', kernel_release=linux739.RELEASE,
                        kernel_sha256=wcn739.KERNEL['vmlinuz'])
            meta['dtb_sha256'] = wcn739.panel_for(meta)
            sender = receiver.Sender(meta, raw, 123)
            self.assertEqual(sender.wire, rom.wrap(self.wire, info))
            self.assertEqual(raw[len(sender.wire):], image.padded(layer, image.PAGE))
            meta['pr13_layer']['sha256'] = image.sha(b'other')
            self.assertRaises(ValueError, receiver.Sender, meta, raw, 123)
            for pos in (len(sender.wire) - 1, len(sender.wire), len(raw) - 1):
                corrupt = raw[:pos]+bytes([raw[pos]^1])+raw[pos+1:]
                (root/rom.NAME).write_bytes(corrupt)
                self.assertRaises(ValueError, rom.read, root, info | dict(rom=desc | dict(sha256=image.sha(corrupt))))

    def test_clock_seed_and_build_mode(self):
        for value in (0, True, rom.MIN_SEED-1, rom.MAX_SEED+1, 'now'):
            self.assertFalse(rom.seed_ok(value))
        self.assertTrue(rom.seed_ok(rom.MIN_SEED))
        self.assertTrue(rom.seed_ok(rom.MAX_SEED))
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for source, seed in [('partition', None), ('usb', 123), ('adb', None)]:
                with self.assertRaises(ValueError):
                    rom.save(folder, self.wire, self.info, source=source, seed=seed)

    def test_simulated_calendar_recovery(self):
        import sqlite3
        if not all(hasattr(sqlite3.Connection, method) for method in ('serialize', 'deserialize')):
            self.skipTest('SQLite serialization support required for the recovery model')
        import run_calendar
        run_calendar.exercise(run_calendar.seed(None))

    def test_rehearsal_must_cover_identical_drivers_apps_and_timeout(self):
        def build(identity):
            data = (image.sha(identity.encode())[:32]+'\n').encode()
            program = dict(mode='0o100755', sha256=image.sha(identity.encode()))
            files = {'init':program, 'bin/load-pack':program,
                     'var/lib/dbus/machine-id':dict(mode='0o100644', size=33, sha256=image.sha(data)),
                     'bin/hardware':dict(mode='0o100755', sha256='9'*64),
                     'bin/xbridge':dict(mode='0o100755', sha256='7'*64)}
            files['pr13-board/var/lib/dbus/machine-id'] = files['var/lib/dbus/machine-id']
            return dict(run_id=identity, hardware=self.info, entries=files, pr13_overlay=dict(boot_files=1),
                        kernel_release=linux739.RELEASE, kernel_sha256='a'*64,
                        dtb_sha256='b'*64)

        target, tested = build('candidate'), build('trial')
        self.assertEqual(check_rom.compare_sessions(target, tested), 2)
        paired = target | dict(companion_id='paired', companion='1'*64)
        trial = tested | dict(usb_id='paired', companion='1'*64)
        for other in [tested, trial, trial | dict(usb_id='other'), trial | dict(companion='2'*64)]:
            with self.assertRaisesRegex(ValueError, 'companion pairing'):
                check_rom.compare_sessions(paired, other)
        with self.assertRaisesRegex(ValueError, 'time limit'):
            check_rom.compare_sessions(target, tested | dict(hardware=self.info | dict(seconds=180)))
        with self.assertRaisesRegex(ValueError, 'file set'):
            check_rom.compare_sessions(target, tested | dict(entries=tested['entries'] | {'other':{}}))
        for name in tested['entries']:
            entry = tested['entries'][name]
            changed = entry | {'mode':'0o100777'}
            with self.subTest(name=name), self.assertRaises(ValueError):
                check_rom.compare_sessions(target, tested | dict(entries=tested['entries'] | {name:changed}))
        with self.assertRaisesRegex(ValueError, 'program'):
            check_rom.compare_sessions(target, target)
        # Rehearsals of retired layouts cannot authorize an install.
        old = {key: value for key, value in target.items() if key != 'kernel_release'}
        old_trial = {key: value for key, value in tested.items() if key != 'kernel_release'}
        with self.assertRaisesRegex(ValueError, 'OverlayFS'):
            check_rom.compare_sessions(old, old_trial)
        with self.assertRaisesRegex(ValueError, 'OverlayFS'):
            check_rom.compare_sessions(target, {k: v for k, v in tested.items() if k != 'pr13_overlay'})
        # Missing identity fields and mismatched kernels are rejected fail-closed.
        missing = {key: value for key, value in target.items()
                   if key not in ('kernel_release', 'kernel_sha256', 'dtb_sha256')}
        missing_trial = {key: value for key, value in tested.items()
                         if key not in ('kernel_release', 'kernel_sha256', 'dtb_sha256')}
        with self.assertRaisesRegex(ValueError, 'missing kernel identity'):
            check_rom.compare_sessions(missing, missing_trial)
        for other in (tested | dict(kernel_sha256='c'*64),
                      tested | dict(kernel_release=linux739.LEGACY_RELEASE)):
            with self.subTest(other=other.get('kernel_release')), \
                    self.assertRaisesRegex(ValueError, 'different rehearsal kernel'):
                check_rom.compare_sessions(target, other)

    def test_paired_log_tied_to_survey(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            label = Path(tmp)/'sizes'
            meta = dict(run_id='test', sha256='1'*64)
            sizes = dict.fromkeys(layout.SIZES, 4096)
            full = 'Verified test ' + meta['sha256'] + '\n' + (
                'Matched A/B state before and after capacity check, mV 3800 3804\n') + json.dumps(sizes, sort_keys=True)
            label.write_text(full+'\n')
            self.assertEqual(check_rom.sizes(label, meta), sizes)
            for bad in (full.replace('test', 'another'), full.replace('3804', '3500'),
                        full.replace('4096', '1025'), full.replace('boot_a', 'unknown'), full+'\nother'):
                label.write_text(bad)
                with self.assertRaises(ValueError):
                    check_rom.sizes(label, meta)

    def test_evidence_is_specific_to_inactive_pair_and_same_payload(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            base = dict(pr13_layer={}, pr13_overlay={}, bytes=59000000, sha256='0'*64, kernel_sha256='a'*64, dtb_sha256='b'*64)
            candidate = base | dict(mode='standalone', hardware=self.make(Path(a), True))
            rehearsal = base | dict(mode='panel', hardware=self.make(Path(b), False))
            cap = {key: rom.BOOT_CAPACITY if 'boot' in key else rom.CAPACITY for key in layout.SIZES}
            survey = {key: dict(bytes=n, type='android' if 'boot' in key else 'ext') for key, n in cap.items()}
            result = rom.feasibility(candidate, rehearsal, survey, cap, 'a')
            self.assertEqual(result['boot_a_spare'], rom.BOOT_CAPACITY-base['bytes'])
            for changed in (candidate | dict(bytes=image.LIMIT+1), candidate | dict(kernel_sha256='c'*64),
                            candidate | dict(mode='panel')):
                with self.assertRaises(ValueError):
                    rom.feasibility(changed, rehearsal, survey, cap, 'a')
            for slot, fastboot, kernel in [('b', cap, survey), ('a', cap | dict(system_b=4096), survey),
                                           ('a', cap, survey | dict(super={})),
                                           ('a', cap, survey | dict(boot_a=dict(bytes=rom.BOOT_CAPACITY,
                                                                               type='unknown')))]:
                with self.assertRaises(ValueError):
                    rom.feasibility(candidate, rehearsal, kernel, fastboot, slot)
