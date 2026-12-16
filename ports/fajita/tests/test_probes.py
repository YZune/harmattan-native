"""A short capture must never be accepted as an ordinary replay."""
from pathlib import Path
import re
import subprocess
import sys
import unittest

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import probes
import retail_ui


def manifest(probe):
    return dict(mode='ui-check', probe=probe, ams641rw=True, organiser=True, system_ui=True,
                keyboard=True, chinese=True, page_flip=True, card_cache=True, card_filter=True,
                card_worker=True, hardware=dict(bytes=42, sha256='1'*64, seconds=150, wifi=False,
                                                retail_ui=True, desktop=True, mcompositor=True))


class ProbeTests(unittest.TestCase):
    def test_message_labels_exclude_only_the_caret_from_the_two_rows(self):
        from unittest.mock import patch

        frame = bytearray(854*1440)
        expected = probes.sha(bytes(1440*144 - 3*3*72))
        with patch.object(probes, 'RECIPIENTS', expected):
            frame[(143*480+136)*3] = 1
            probes.check_recipients(frame)
            for x, y in ((136, 80), (134, 143), (138, 143), (443, 143)):
                wrong = frame.copy()
                wrong[(y*480+x)*3] = 1
                with self.assertRaisesRegex(ValueError, 'recipient labels'):
                    probes.check_recipients(wrong)

    def test_clock_requires_distinct_pressed_and_restored_pixels(self):
        from unittest.mock import patch

        def page(x, y, width, height, color):
            rgb = bytearray(854*1440)
            for row in range(y, y+height):
                start = row*1440+x*3
                rgb[start:start+width*3] = color*width
            return rgb

        add = page(422, 569, 42, 43, b'add')
        normal = page(304, 51, 160, 42, b'one')
        pressed = page(304, 51, 160, 42, b'two')
        missing = page(304, 51, 160, 42, bytes.fromhex('ff4040'))
        with patch.multiple(probes, ADD_PRESSED=probes.sha(add[508*1440:]),
                            SAVE_NORMAL=probes.sha(normal[36*1440:108*1440]),
                            SAVE_PRESSED=probes.sha(pressed[36*1440:108*1440])):
            for key, expected, wrong in (('add_pressed', add, normal), ('alarm', normal, missing),
                                         ('save_pressed', pressed, normal), ('save_released', normal, pressed)):
                with self.subTest(key=key):
                    probes.check_clock(key, expected)
                    with self.assertRaises(ValueError):
                        probes.check_clock(key, wrong)

    def test_schedules(self):
        self.assertEqual(set(probes.CASES), set(retail_ui.PROBES))
        for name, (last, shots, _, _) in probes.CASES.items():
            with self.subTest(name=name):
                script = subprocess.check_output(['cc', '-E', '-P', '-x', 'c', '-DPROBE_'+name.upper(),
                                                  SRC/'probe_steps.h'], text=True)
                images = re.findall(r'SNAP\((\d+), (\w+)\)', script)
                prelude = ['cancel', 'unlocked'] if name in ('lock', 'wallpaper') else ['unlocked']
                self.assertEqual([key for _, key in images], prelude+['early']+shots.split())
                self.assertTrue(script.rstrip().endswith(f'SNAP({last}, {shots.split()[-1]}),'))
                times = [int(s) for s in re.findall(r'[(\{](\d{4,5})[,)]', script)]
                self.assertEqual(times, sorted(set(times)))
                self.assertEqual(script.count('MAPS,'), 1)
                self.assertEqual(re.findall(r'GLIDE, "(\w+)"', script), ['lock', 'home'])

    def test_no_cross_mode_or_early_completion(self):
        for name, (last, *_) in probes.CASES.items():
            meta = manifest(name)
            ms = last+2000
            report = (f'PROBE case={name} isolated=1\nUI_TEST image=2\n'
                      f'WM probe={name} ms={ms}\nEND status=0\n')
            self.assertEqual(probes.completion(meta, report), ms)
            for bad in (report*2, report.replace(name, 'unknown'), report.replace(str(ms), str(ms-1)),
                        report.replace('isolated=1', 'isolated=0'), report.replace('WM probe=', 'WM missing='),
                        report.replace(str(ms), '150000'), report+'UI_TEST image=3\n'):
                with self.assertRaises(ValueError):
                    probes.completion(meta, bad)
            for changes in ({'mode': 'panel'}, {'mode': 'standalone'}, {'probe': None}, {'probe': 'unknown'},
                            {'motion_check': True}, {'power_check': True}, {'apps_check': True},
                            {'desktop_check': True}, {'performance': True}, {'hardware': {}},
                            {'hardware': dict(meta['hardware'], seconds=60)},
                            {'hardware': dict(meta['hardware'], wifi=True)}):
                with self.assertRaises(ValueError):
                    retail_ui.mode(meta | changes)
