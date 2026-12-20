"""Offline checks for the two drivers and direct 6T panel reports."""
import gzip
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import ams641rw as ams
import build_panel
import image
import packages
import verify


def fake_tree(binding=ams.LEGACY, prop='compatible'):
    def word(*args):
        return struct.pack('>'+len(args)*'I', *args)
    names, data = bytearray(), bytearray(word(1, 0))

    def field(name, value):
        data.extend(word(3, len(value), len(names)) + image.padded(value, 4))
        names.extend(name.encode()+b'\0')

    field('model', b'OnePlus 6T\0')
    field('compatible', b'oneplus,fajita\0qcom,sdm845\0')
    field('qcom,board-id', word(8, 0, 18801, 41))
    data.extend(word(1) + b'panel@0\0')
    field(prop, binding)
    data.extend(word(2, 2, 9))
    return (word(0xd00dfeed, 56+len(data)+len(names), 56, 56+len(data), 40,
                 17, 16, 0, len(names), len(data)) + bytes(16) + data + names)


class Driver(unittest.TestCase):
    def test_mic_clock_is_pinned_separately_and_reversible(self):
        stock = fake_tree(packages.ROUTING, 'audio-routing')
        test = fake_tree(packages.TEST_ROUTING, 'audio-routing')
        lock = dict(ams641rw=dict(dtb_sha256=image.sha(stock)),
                    hardware=dict(test_dtb_sha256=image.sha(test)))
        self.assertEqual(packages.mic_clock(stock, lock), test)
        self.assertEqual(packages.mic_clock(test, lock, undo=True), stock)
        for bad in (test, stock.replace(b'BIAS3', b'BIAS2'), fake_tree(packages.ROUTING)):
            with self.assertRaises(ValueError):
                packages.mic_clock(bad, lock)
        with self.assertRaises(ValueError):
            packages.mic_clock(stock, lock | dict(hardware=dict(test_dtb_sha256=image.sha(stock))))
        with self.assertRaises(ValueError):
            image.change_property(fake_tree(packages.ROUTING), b'audio-routing',
                                  packages.ROUTING, packages.TEST_ROUTING)

    def test_module_config_is_from_the_pinned_kernel(self):
        config = b'CONFIG_IKCONFIG=y\n# CONFIG_MODVERSIONS is not set\n'
        raw = b'ARMd' + b'IKCFG_ST' + gzip.compress(config) + b'IKCFG_ED'
        kernel = gzip.compress(raw)
        lock = dict(vmlinuz=image.sha(kernel), panel_state=dict(kconfig_sha256=image.sha(config)))
        self.assertEqual(build_panel.config(kernel, lock), (config, raw))
        with self.assertRaisesRegex(ValueError, 'unexpected kernel'):
            build_panel.config(kernel+b'\0', lock)
        different = gzip.compress(raw+raw)
        with self.assertRaisesRegex(ValueError, 'ambiguous IKCONFIG'):
            build_panel.config(different, lock | dict(vmlinuz=image.sha(different)))
        with self.assertRaisesRegex(ValueError, 'wrong kernel configuration'):
            build_panel.config(kernel, lock | dict(panel_state=dict(kconfig_sha256='0'*64)))

    def test_single_property_roundtrip(self):
        original, derived = fake_tree(), fake_tree(ams.PANEL)
        lock = dict(dtb=image.sha(original), ams641rw=dict(dtb_sha256=image.sha(derived)))
        self.assertEqual(ams.bind(original, lock), derived)
        self.assertEqual(ams.change_panel(derived, ams.PANEL, ams.LEGACY), original)
        for bad in (derived, original.replace(b'845', b'855'), fake_tree(ams.LEGACY*2),
                    fake_tree(prop='model'), fake_tree(ams.LEGACY+b'other\0')):
            with self.assertRaises(ValueError):
                ams.bind(bad, lock)
        for bad in (fake_tree(ams.LEGACY*2), fake_tree(prop='model'), fake_tree(ams.LEGACY+b'other\0')):
            with self.assertRaises(ValueError):
                ams.change_panel(bad, ams.LEGACY, ams.PANEL)

    def test_kernel_probe_and_panel_are_pinned_together(self):
        original, derived = fake_tree(), fake_tree(ams.PANEL)
        lock = dict(vmlinuz=image.sha(b'kernel'), dtb=image.sha(original), modules={},
                    ams641rw=dict(dtb_sha256=image.sha(derived), sha256=image.sha(b'new'),
                                  state_sha256=image.sha(b'probe2')),
                    panel_state=dict(sha256=image.sha(b'probe1')))
        tree = image.Tree()
        tree.file('fajita_ams641rw.ko', b'new', 0o600)
        tree.file('fajita_panel_state.ko', b'probe2', 0o600)
        packages.verify_payload(tree, lock, b'kernel', derived, False, True, True)
        for dtb, power, probe, driver in ((original, False, True, True), (derived, False, False, True),
                                          (derived, True, True, True), (derived, False, True, False)):
            with self.assertRaises(ValueError):
                packages.verify_payload(tree, lock, b'kernel', dtb, power, probe, driver)
        tampered = derived.replace(b'845', b'855')
        lock['ams641rw']['dtb_sha256'] = image.sha(tampered)
        with self.assertRaisesRegex(ValueError, 'outside display'):
            packages.verify_payload(tree, lock, b'kernel', tampered, False, True, True)
        lock['ams641rw'].update(dtb_sha256=image.sha(derived), state_sha256=image.sha(b'probe1'))
        with self.assertRaisesRegex(ValueError, 'changed kernel module'):
            packages.verify_payload(tree, lock, b'kernel', derived, False, True, True)

    def test_reject_unpinned_source_before_creation(self):
        lock = json.loads((SRC/'inputs.json').read_bytes())
        for filename, digest in lock['panel_state']['sources'].items():
            self.assertEqual(image.file_sha(SRC/'panel-state'/filename), digest)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'build'
            with self.assertRaisesRegex(ValueError, 'panel source'):
                ams.prepare(b'changed source', lock, out)
            self.assertFalse(out.exists())


class Reports(unittest.TestCase):
    def setUp(self):
        self.init = ('module /fajita_ams641rw.ko loaded\nfb0=1080,2340\ndisplay=msmdrmfb\n'
                     'PANEL_REPORT phase=boot uptime=9000\n'
                     'DISPLAY_INIT driver=ams641rw bound=1 prepared=1 enabled=1 active=1\n'
                     'module /fajita_panel_state.ko loaded\n'
                     'DCS phase=online seq=1 mode=159 control=32 level=512\n'
                     'DEVICES_SAMPLED\nDISPLAY stride=4352 view=1080x1922 y=209\n')
        self.trace = self.init + (
            'DCS phase=first seq=2 mode=159 control=32 level=480\n'
            'DCS phase=settled seq=3 mode=159 control=32 level=512\n'
            'DCS phase=home seq=5 mode=159 control=32 level=480\n'
            'DCS phase=manual seq=4 mode=159 control=32 level=480\n'
            'DCS phase=restored seq=6 mode=159 control=32 level=512\n'
            'DCS phase=end seq=7 mode=159 control=32 level=512\n')

    def test_real_prepare_required(self):
        verify.check_display_init(self.trace)
        for bad in ('bound=1', 'prepared=1', 'enabled=1', 'active=1', 'ams641rw.ko loaded',
                    'display=msmdrmfb', 'phase=online', 'DEVICES_SAMPLED'):
            with self.assertRaises(ValueError):
                verify.check_display_init(self.trace.replace(bad, 'missing'))
        for extra in ('First prepare!', 'DISPLAY_CYCLE down=0', self.init):
            with self.assertRaises(ValueError):
                verify.check_display_init(self.trace+extra)

    def test_ram_framebuffer_activation(self):
        logo = 'BOOT_LOGO readback=1 stride=4352 ms=1270\n'
        committed = 'BOOT_FB activate=0 active=1\n'
        def trace(record):
            return self.trace.replace('fb0=', record+logo+'fb0=')
        verify.check_display_init(trace(committed), fb_activate=True)
        verify.check_display_init(trace('BOOT_FB already_active=1\n'), fb_activate=True)
        with self.assertRaisesRegex(ValueError, 'unexpected RAM framebuffer'):
            verify.check_display_init(trace(committed))
        for record in ('', committed*2, 'BOOT_FB already_active=0\n', 'BOOT_FB activate=5 active=1\n',
                       'BOOT_FB activate=0 active=0\n', logo+committed):
            with self.subTest(record=record), self.assertRaisesRegex(ValueError, 'invalid RAM framebuffer'):
                verify.check_display_init(trace(record), fb_activate=True)

    def test_dcs_samples_use_kernel_sequence(self):
        rows = verify.dcs_readings(self.trace, 1, ams=True)
        self.assertEqual([row['phase'] for row in rows][3:6], ['manual', 'home', 'restored'])
        verify.check_ams_readings(rows)
        for old, new in [('seq=2', 'seq=1'), ('seq=4', 'seq=15'), ('manual', 'settled'),
                         ('mode=159', 'mode=256'), ('control=32', 'control=-5000'),
                         ('level=512', 'level=65536'), ('seq=7', 'inactive')]:
            with self.assertRaises(ValueError):
                verify.dcs_readings(self.trace.replace(old, new), 1, ams=True)
        with self.assertRaises(ValueError):
            verify.dcs_readings(self.trace, 0, ams=True)

    def test_dcs_errors_are_not_positive_readings(self):
        for old, new in [('control=32', 'control=-22'), ('mode=159', 'mode=152'),
                         ('mode=159', 'mode=-5'), ('level=480', 'level=512'),
                         ('level=512', 'level=0'), ('level=512', 'level=-6'),
                         ('control=32', 'control=0')]:
            rows = verify.dcs_readings(self.trace.replace(old, new), 1, ams=True)
            with self.assertRaises(ValueError):
                verify.check_ams_readings(rows)

    def test_legacy_dcs_read_error_is_preserved(self):
        old = ('module /fajita_panel_state.ko loaded\n'
               'DCS phase=before seq=1 mode=159 control=32 level=1023\n'
               'DISPLAY_CYCLE down=0 off=1 up=0 on=1 elapsed=980\n'
               'DCS phase=after seq=2 mode=159 control=-22 level=1023\nDEVICES_SAMPLED\n'
               'DCS phase=first seq=3 mode=159 control=32 level=480\n'
               'DCS phase=settled seq=4 mode=159 control=32 level=512\n'
               'DCS phase=home seq=5 mode=159 control=32 level=512\n'
               'DCS phase=end seq=6 mode=159 control=32 level=512\n')
        self.assertEqual(verify.dcs_readings(old, 0)[1]['control'], -22)
        with self.assertRaises(ValueError):
            verify.dcs_readings(old, 0, ams=True)
        with self.assertRaises(ValueError):
            verify.dcs_readings(old.replace('before ', 'after '), 0)

    def test_encoder_progress_is_independent(self):
        phases = ['boot', 'home', 'live', 'live', 'end']
        text = ''.join(f'PANEL_REPORT phase={phase} uptime={i*10000}\n'
                       f'DISPLAY_DPU intf=1 vsync={10+i} underrun=0 timeout=0\n'
                       for i, phase in enumerate(phases))
        self.assertEqual(verify.check_dpu(text), [10, 11, 12, 13, 14])
        for old, new in [('vsync=12', 'vsync=1'), ('underrun=0', 'underrun=1'),
                         ('timeout=0', 'timeout=2'), ('intf=1', 'intf=0'), ('end', 'live')]:
            with self.assertRaises(ValueError):
                verify.check_dpu(text.replace(old, new))


if __name__ == '__main__':
    unittest.main()
