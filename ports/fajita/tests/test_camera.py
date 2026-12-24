"""Offline isolation and evidence checks for the optional 7.3.9 camera route."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import board
import camera739
import linux739


class CameraBoard(unittest.TestCase):
    desktop = dict(desktop=True, mcompositor=True, wifi=False)

    def test_separate_offline_group(self):
        normal = board.mode_for(linux739.RELEASE, self.desktop, ams=True)
        camera = board.mode_for(linux739.RELEASE, dict(self.desktop, camera=True), ams=True)
        groups = board.expected_groups(camera)
        self.assertEqual(groups.pop('camera'), camera739.modules(False))
        flash = board.mode_for(linux739.RELEASE, dict(self.desktop, camera=True, camera_flash=True), ams=True)
        self.assertEqual(board.expected_groups(flash)['camera'], tuple(camera739.MODULES))
        self.assertEqual(camera739.modules(True), camera739.modules(False)+(camera739.FLASH,))
        self.assertEqual(groups, board.expected_groups(normal))
        self.assertEqual(camera739.CONFIG.keys(), camera739.MODULES.keys())
        for flash in (True, False):
            self.assertEqual(camera739.module_list(flash).splitlines(),
                             [b'/'+s.encode() for s in camera739.paths(flash)])
        self.assertEqual(len(camera739.MODULES), 16)
        for name, (length, _) in camera739.MODULES.items():
            with self.assertRaisesRegex(ValueError, 'wrong camera module'):
                camera739.checked(name, bytes(length))

    def test_invalid_modes(self):
        for changes in (dict(camera=False), dict(camera=1), dict(camera_flash=1), dict(camera_flash=False),
                        dict(wifi=True), dict(wcn739='station'),
                        dict(resident=True), dict(storage_survey=True), dict(desktop=False),
                        dict(usb_network=True), dict(modem_ipa=True)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                board.mode_for(linux739.RELEASE, dict(self.desktop, camera=True) | changes, ams=True)
        with self.assertRaises(ValueError):
            board.mode_for(linux739.RELEASE, dict(self.desktop, camera_flash=True), ams=True)
        with self.assertRaises(ValueError):
            board.mode_for(linux739.LEGACY_RELEASE, dict(self.desktop, camera=True), ams=True)


class CameraFlow(unittest.TestCase):
    trace = """DRIVER group=camera count=15 errno=0
DRIVER camera frames=1 seq=0
DRIVER camera frames=30 seq=29
DRIVER camera frames=120 seq=119
UI_TEST image=6 label=viewfinder_again front=camera-ui
DRIVER camera jpeg=9892 width=848 height=480
DRIVER camera stop=367
UI_TEST image=8 label=final_home front=home
"""

    def test_dark_scene_requires_stream_and_jpeg(self):
        result = camera739.check_flow(self.trace)
        self.assertEqual(result['bytes'], 9892)
        for line in self.trace.splitlines():
            with self.subTest(line=line), self.assertRaises(ValueError):
                camera739.check_flow(self.trace.replace(line, ''))

    def test_reject_stalled_or_ambiguous_result(self):
        for invalid in (self.trace.replace('seq=29', 'seq=0'), self.trace.replace('width=848', 'width=0'),
                        self.trace + self.trace, self.trace + 'DRIVER camera error=poll\n'):
            with self.assertRaises(ValueError):
                camera739.check_flow(invalid)

    def pair_trace(self):
        jpeg = 'DRIVER camera jpeg=9892 width=848 height=480'
        pair = """DRIVER flash mode=1 dark=1 fire=0
DRIVER flash image_match=1 image_luma=16
DRIVER camera jpeg=9892 width=848 height=480
DRIVER flash mode=2 dark=1 fire=1
DRIVER flash pulse_us=90128 white_ua=75000 yellow_ua=50000 off=1 fault=0
DRIVER flash luma_before=16 luma_capture=16
DRIVER flash seq=256 frame_us=89512
DRIVER flash image_match=1 image_luma=16
DRIVER camera jpeg=12202 width=848 height=480
DRIVER camera scan_changed=0"""
        return self.trace.replace('count=15', 'count=16').replace(jpeg, pair), pair

    def test_two_photos_only_one_pulse(self):
        trace, pair = self.pair_trace()
        result = camera739.check_flow(trace, flash=True)
        self.assertEqual(result['off_bytes'], 9892)
        self.assertEqual(result['bytes'], 12202)
        self.assertEqual(result['flash']['frame_us'], 89512)
        lit = trace.replace('luma_capture=16', 'luma_capture=86').replace(
            'image_luma=16\nDRIVER camera jpeg=12202', 'image_luma=86\nDRIVER camera jpeg=12202')
        with self.assertRaisesRegex(ValueError, 'lost the change'):
            camera739.check_flow(lit, flash=True)
        self.assertTrue(camera739.check_flow(lit.replace('scan_changed=0', 'scan_changed=1'),
                                             flash=True)['flash']['scan_changed'])
        for line in pair.splitlines():
            with self.subTest(line=line), self.assertRaises(ValueError):
                camera739.check_flow(trace.replace(line, '', 1), flash=True)
        for old, new in [('mode=1', 'mode=0'), ('fire=0', 'fire=1'), ('mode=2', 'mode=1'),
                         ('image_match=1', 'image_match=0'), ('90128', '80000'), ('90128', '130000'),
                         ('89512', '69999'), ('off=1', 'off=0'), ('fault=0', 'fault=1'),
                         ('seq=256', 'seq=256\nDRIVER flash failure=exposure window'),
                         ('12202', '122'), ('image_luma=16', 'image_luma=0'), ('luma_capture=16', 'luma_capture=256')]:
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                camera739.check_flow(trace.replace(old, new), flash=True)

    def test_full_array_stills(self):
        trace, _ = self.pair_trace()
        trace = trace.replace('width=848 height=480', 'width=4656 height=3496')
        trace = trace.replace('90128', '111128').replace('89512', '109512')
        with self.assertRaisesRegex(ValueError, 'wrong Camera JPEG'):
            camera739.check_flow(trace, flash=True)
        trace = trace.replace('DRIVER camera frames=1 seq=0',
                              'DRIVER camera raw=4656x3496 stride=5824 raw10=1\nDRIVER camera frames=1 seq=0')
        trace = trace.replace('DRIVER flash pulse_us=', 'DRIVER camera period_us=88104\nDRIVER flash pulse_us=')
        for seq in (200, 256):
            trace = trace.replace('DRIVER flash image_match=1 image_luma=16',
                                  f'DRIVER camera native_seq={seq} bytes=32554752 y=16 top=16 bottom=16\nACK', 1)
        trace = trace.replace('ACK', 'DRIVER flash image_match=1 image_luma=16')
        result = camera739.check_flow(trace, flash=True)
        self.assertEqual((result['width'], result['height']), (4656, 3496))
        for before, after in [('width=4656', 'width=848'), ('raw10=1', 'raw10=0'), ('5824', '5819'),
                              ('109512', '80000'), ('88104', '33000'), ('native_seq=256', 'native_seq=255'),
                              ('native_seq=200', 'native_seq=256'), ('32554752', '814080'),
                              ('bottom=16', 'bottom=0'), ('y=16', 'y=87')]:
            with self.subTest(before=before), self.assertRaises(ValueError):
                camera739.check_flow(trace.replace(before, after, 1), flash=True)
