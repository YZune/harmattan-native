"""Action-aligned monitoring without firmware, personal images or a phone."""
import csv
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))

import performance
import retail_ui
import workload


def fixture(labels):
    lines = []
    now = 10000000
    for i, label in enumerate(labels):
        def sample(point, delta):
            values = [now + 1000000*delta, 100*i + 10*delta, i, 12, now*100 + 100000000*delta,
                      4096000, 3072000 - 1024*delta] + [100+30*delta, 200+60*delta, 5+10*delta]*8
            return f'WORKLOAD {label} {point} ' + ' '.join(map(str, values))
        lines.append(sample('begin', 0))
        if label not in workload.GLIDES:
            lines.append(sample('first', 1))
        lines.append(sample('end', 2))
        lines.append(f'UI_TEST image={i} label={label} front=home')
        now += 3500000
    return '\n'.join(lines)+'\n'


class Workload(unittest.TestCase):
    meta = dict(page_flip=True, card_cache=True, card_filter=True, card_worker=True,
                mode='ui-check', keyboard=True, organiser=True, system_ui=True, ams641rw=True,
                chinese=True, performance=True, workload=True, desktop_check=True,
                hardware=dict(seconds=150, desktop=True, bytes=20, retail_ui=True, mcompositor=True, wifi=False, sha256='1'*64))

    def test_first_second_starts_at_the_emitted_counter_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'workload'
            subprocess.run(['cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                            SRC/'tests/workload.c', '-o', exe], check=True)
            result = subprocess.run([exe], cwd=tmp, capture_output=True, text=True, check=True)
        starts = [int(t) for t in re.findall(r'^WORKLOAD test begin (\d+) ', result.stdout, re.M)]
        first = [int(t) for t in re.findall(r'^WORKLOAD test first (\d+) ', result.stdout, re.M)]
        self.assertEqual([b-a for a, b in zip(starts, first, strict=True)], [1000000]*35)

    def test_only_monitored_app_replays(self):
        self.assertTrue(retail_ui.mode(self.meta))
        for key in ('performance', 'desktop_check'):
            invalid = self.meta.copy()
            del invalid[key]
            with self.assertRaises(ValueError):
                retail_ui.mode(invalid)
        self.assertEqual(workload.checked({}, '', 4), [])
        with self.assertRaises(ValueError):
            workload.checked({}, fixture(workload.DESKTOP), 2000)

    def test_window_keys_track_the_real_actions_and_following_images(self):
        code = (SRC/'workload.h').read_text()
        common, cases = code.split('#ifdef DESKTOP_CHECK')
        desktop, apps = cases.split('#else')
        for name, source, labels in [('desktop', desktop, workload.DESKTOP), ('apps', apps, workload.APPS)]:
            steps = (SRC/(name+'_check.h')).read_text()
            planned = re.findall(r'\{(\d+), "(\w+)"\}', common + source)
            self.assertEqual([label for _, label in planned], [s for s in labels if s != 'advanced'])
            for key, label in planned:
                action = re.search(r'(?:PRESS\(|SWIPE\(|PLAY_PAUSE\(|OPEN_TILE\(|OPEN\(|\{)' + key + '[,)]', steps)
                self.assertIsNotNone(action, key)
                after = steps[action.end():]
                self.assertEqual(re.search(r'SNAP\(\d+, (\w+)\)', after)[1], label)
                self.assertEqual(after.startswith(' GLIDE,'), label in workload.GLIDES)
            if name == 'apps':
                self.assertRegex(steps, r'SNAP\(\d+, playing\), SNAP\(\d+, advanced\)')

    def test_windows_and_missing_counters(self):
        for labels in (workload.DESKTOP, workload.APPS):
            meta = self.meta.copy()
            if labels == workload.APPS:
                meta['apps_check'] = meta.pop('desktop_check')
            data = fixture(labels)
            rows = workload.checked(meta, data, 2000)
            self.assertEqual([r['label'] for r in rows if r['point'] == 'end'], labels)
            self.assertEqual(len(rows), 2*len(labels) - 2)
            for row in rows:
                self.assertEqual((row['cpu_count'], row['cpu_pct'], row['bridge_gpu_pct']), (8, 30, 10))
                self.assertEqual(row['updates'], row['span_us'] // 100000)
                self.assertEqual(row['end_mib'], 1000 + row['span_us'] // 1000000)
            for replacement in ['13 1200000000', '12 900000000', '12 9999999999', '-1 -1']:
                changed = data.replace('12 1200000000 ', replacement+' ', 1)
                self.assertIsNone(workload.checked(meta, changed, 2000)[0]['bridge_gpu_pct'])
            changed = data.replace('160 320 25', '-1 -1 -1', 1)
            first = workload.checked(meta, changed, 2000)[0]
            self.assertIsNone(first['cpu0_pct'])
            self.assertEqual(first['cpu_count'], 7)

    def test_reject_corruption_and_screenshot_work(self):
        data = fixture(workload.DESKTOP)
        for broken in ('', data+data, data.replace('unlocked end', 'early end'),
                       data.replace('book_intro first 14500000', 'book_intro first 14493038'),
                       data.replace('label=next', 'label=picture'),
                       data.replace('12000000 ', '9000000 ', 1),
                       data.replace('book_intro first', 'book_intro begin'),
                       data.replace('WORKLOAD next end', 'UI_TEST image=0 label=next front=home\nWORKLOAD next end'),
                       re.sub('WORKLOAD book_intro first .*\n', '', data),
                       data.replace('30', 'broken', 1)):
            with self.assertRaises(ValueError):
                workload.checked(self.meta, broken, 2000)

    def test_action_table_is_exported_separately(self):
        windows = workload.checked(self.meta, fixture(workload.DESKTOP), 2000)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'run'
            performance.export(out, [{'uptime_ms': 1}], dict(workloads=windows), self.meta)
            self.assertEqual(json.loads((out/'summary.json').read_text())['workloads'], windows)
            with (out/'workloads.csv').open() as f:
                rows = list(csv.DictReader(f))
            self.assertEqual([(r['label'], r['point']) for r in rows],
                             [(r['label'], r['point']) for r in windows])
            self.assertEqual((out/'samples.csv').read_text(), 'uptime_ms\n1\n')
