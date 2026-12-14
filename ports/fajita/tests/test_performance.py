"""End-to-end desktop counters using an isolated procfs fixture, without a phone."""
import csv
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zlib

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))

import performance
import receiver
import retail_ui

RUN = 'HT60000000001'
UTC = 1800000000
CLOCK = f'CLOCK source=host sample={UTC} realtime={UTC}\n'
META = dict(run_id=RUN, performance=True, hardware=dict(seconds=300))


def sample(seq, *, millis=None, ticks=None, client=2, ns=None):
    now = millis or 10000 + seq*1000
    core = ticks or [seq*50, seq*50, 0, 1800000]
    gpu = [client, seq*10000000 if ns is None else ns, 400000000]
    values = [seq, now] + core*8 + gpu + [4000000, 2000000, 20000, 30000, 40000, 50000,
                                        now, 44, 3900000, -100000, 271, 0, 1, 1]
    return ('---PERF v1 '+RUN+' '+str(UTC)+' '+' '.join(map(str, values))+'\n').encode()


def receipt(data):
    return CLOCK + f'PERFORMANCE v=1 samples={data.count(b"\n")} crc32={zlib.crc32(data):08x}\n'


class Monitor(unittest.TestCase):
    def test_device_emitter_to_host(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root/'monitor'
            subprocess.run(['cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                            SRC/'tests/performance.c', '-o', exe], check=True)
            result = subprocess.run([exe], cwd=root, capture_output=True, check=True)
            self.assertNotIn(b'private', result.stdout)
            self.assertEqual(receipt(result.stdout), CLOCK + result.stderr.decode())
            (root/'performance.txt').write_bytes(result.stdout)
            stream = performance.checked(META, root, receipt(result.stdout))
            first, second, third = stream.rows
            self.assertEqual([r['screen'] for r in stream.rows], [1, 0, 2])
            self.assertIsNone(first['cpu_pct'])
            self.assertIsNone(first['bridge_gpu_pct'])
            self.assertEqual(second['cpu0_pct'], 20)
            self.assertEqual(second['cpu7_pct'], 40)
            self.assertEqual(second['cpu_pct'], 30)
            self.assertIsNone(second['cpu1_pct'])
            self.assertEqual(second['cpu0_mhz'], 1766.4)
            self.assertEqual(second['bridge_gpu_pct'], 25)
            self.assertEqual(second['gpu_mhz'], 342)
            self.assertEqual(second['used_mib'], 1024)
            self.assertEqual(second['bridge_rss_mib'], 16)
            self.assertIsNone(second['home_rss_mib'])
            self.assertEqual(second['battery_mw'], -2000)
            self.assertEqual(third['battery_mw'], 400)
            self.assertIsNone(third['bridge_gpu_pct'])
            stats = stream.summary()
            self.assertEqual(stats['battery_samples'], 2)
            self.assertEqual(stats['metrics']['battery_mw']['mean'], -800)
            self.assertEqual(stats['metrics']['bridge_gpu_pct']['observed_ms'], 1000)

    def test_scheduled_intervals_and_high_water(self):
        stream = performance.Samples(RUN, UTC, 300)
        stream.add(sample(1, ns=1000000000))
        rollback = stream.add(sample(2, ticks=[123, 5, 0, -1], ns=500000000))
        self.assertIsNone(rollback['bridge_gpu_pct'])
        self.assertIsNone(rollback['cpu_pct'])
        a = stream.add(sample(3, ns=1300000000))
        b = stream.add(sample(4, millis=16000, ns=1300000000))
        c = stream.add(sample(5, millis=17000, client=4, ns=1400000000))
        d = stream.add(sample(6, millis=18000, client=4, ns=2600000000))
        self.assertEqual(a['bridge_gpu_pct'], 30)
        self.assertEqual(b['bridge_gpu_pct'], 0)
        self.assertIsNone(c['bridge_gpu_pct'])
        self.assertIsNone(d['bridge_gpu_pct'])
        self.assertEqual(stream.summary()['metrics']['bridge_gpu_pct']['mean'], 7.5)

    def test_transitions_are_excluded_from_screen_averages(self):
        stream = performance.Samples(RUN, UTC, 300)
        for i, state in enumerate((-1, 1, 1, 2, 2, 0, 1, 1), 1):
            stream.add(sample(i).replace(b' 271 0 1 1\n', f' 271 0 {state} 1\n'.encode()))
        states = stream.summary()['screens']
        self.assertEqual(set(states), {'locked', 'dim_clock'})
        self.assertEqual(states['locked']['span_ms'], 2000)
        self.assertEqual(states['dim_clock']['cpu_pct']['count'], 1)
        self.assertEqual(states['dim_clock']['bridge_gpu_pct']['mean'], 1)

    def test_fragmented_serial_interleaved_with_reports_and_png(self):
        from unittest.mock import patch
        initial = f'HARMATTAN-RAM {RUN}\n'+CLOCK
        final = initial + receipt(sample(1)+sample(2))[len(CLOCK):]

        def frame(text):
            return f'\n---BEGIN {RUN}---\n{text}---END {RUN}---\n'.encode()

        image = b'---PERF v1 garbage\n' + bytes(60)
        png = f'\n---PNG {RUN} 0 {len(image)}---\n'.encode() + image
        data = frame(initial) + sample(1) + png + sample(2) + frame(final)
        for chunk in (1, 4, 95, 512, len(data)):
            with self.subTest(chunk=chunk), tempfile.TemporaryDirectory() as tmp, \
                    patch.object(receiver, 'decode', return_value=b''):
                sink = io.BytesIO()
                capture = receiver.Capture(RUN, Path(tmp), expected_utc=UTC, performance_log=sink,
                                           seconds=300, progress=lambda s: None)
                for i in range(0, len(data), chunk):
                    capture.add(data[i:i+chunk])
                self.assertEqual(capture.report, final.encode())
                self.assertEqual(sink.getvalue(), sample(1)+sample(2))
                self.assertEqual((Path(tmp)/'frame-00.png').read_bytes(), image)

    def test_extra_task_evidence_is_limited_to_the_offline_workload(self):
        with tempfile.TemporaryDirectory() as tmp:
            for workload, limit in ((False, 49152), (True, 65536)):
                capture = receiver.Capture(RUN, Path(tmp), expected_utc=UTC, performance_log=io.BytesIO(),
                                           seconds=150, workload=workload)
                record = (capture.head+CLOCK.encode()).ljust(limit-1, b'\n')
                capture.add(capture.begin+record+capture.end)
                self.assertEqual(capture.report, record)
                with self.assertRaises(ValueError):
                    capture.add(capture.begin+record+b'\n'+capture.end)
            with self.assertRaises(ValueError):
                receiver.Capture(RUN, Path(tmp), panel=True, expected_utc=UTC, performance_log=io.BytesIO(),
                                 seconds=150, workload=True)
            with self.assertRaises(ValueError):
                receiver.Capture(RUN, Path(tmp), workload=True)

    def test_reject_malformed_or_unpaired_readings(self):
        good = sample(1) + sample(2)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'performance.txt'
            self.assertIsNone(performance.checked({}, Path(tmp), CLOCK))
            with self.assertRaises(ValueError):
                performance.checked(META, Path(tmp), receipt(good))
            with self.assertRaises(ValueError):
                receiver.Capture(RUN, Path(tmp)).add(good)
            for rows in (good[:10], good[:-1], sample(2), sample(1)*2, sample(1)+sample(3),
                         sample(1)+sample(2, millis=11090), good.replace(b'3900000', b'8000000'),
                         good.replace(RUN.encode(), b'HT60000000002'), good.replace(b'1800000000', b'1800010000'),
                         good.replace(b'20000 ', b'private '), good.replace(b' 44 ', b' 110 '),
                         good.replace(b' 271 ', b' 472 '), b'1'*1024):
                path.write_bytes(rows)
                with self.subTest(row=rows[:64]), self.assertRaises(ValueError):
                    performance.checked(META, Path(tmp), receipt(rows))
            path.write_bytes(good)
            for text in (CLOCK, receipt(good)*2, receipt(good+b" "), receipt(good+sample(3)), receipt(sample(1))):
                with self.assertRaises(ValueError):
                    performance.checked(META, Path(tmp), text)
            with self.assertRaises(ValueError):
                performance.checked({}, Path(tmp), receipt(good))

    def test_explicit_offline_desktop_only(self):
        info = dict(bytes=123, seconds=150, wifi=False, retail_ui=True, mcompositor=True, desktop=True, sha256='0'*64)
        meta = dict(page_flip=True, card_cache=True, card_filter=True, card_worker=True,
                    hardware=info, mode='panel', keyboard=True, organiser=True, system_ui=True,
                    ams641rw=True, performance=True, chinese=True)
        self.assertTrue(retail_ui.mode(meta))
        self.assertTrue(retail_ui.mode(meta | dict(mode='ui-check')))
        for bad in (dict(performance=1), dict(performance=False), dict(mode='standalone'), dict(hardware={}),
                    dict(hardware=info | dict(wifi=True)), dict(hardware=info | dict(usb_network=True))):
            with self.assertRaises(ValueError):
                retail_ui.mode(meta | bad)

    def test_full_length_capture_and_private_export(self):
        stream = performance.Samples(RUN, UTC, 1800)
        for i in range(1, 1801):
            stream.add(sample(i))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'new'
            stats = stream.summary()
            performance.export(out, stream.rows, stats, dict(chinese=True, mode='panel'))
            self.assertEqual(json.loads((out/'summary.json').read_bytes()), stats)
            self.assertNotIn(RUN, (out/'index.html').read_text())
            with (out/'samples.csv').open() as f:
                self.assertEqual(len(list(csv.DictReader(f))), 1800)
            with self.assertRaises(FileExistsError):
                performance.export(out, stream.rows, stats, dict(chinese=False, mode='ui-check'))
