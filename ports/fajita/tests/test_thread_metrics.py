"""Exercise the device wire format, identity changes and replay joins without a phone."""
import csv
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))

import performance
import receiver
import retail_ui
import thread_metrics as tm


RUN = 'HT60000000001'
UTC = 1800000000
META = dict(threads=True, performance=True, hardware={'seconds': 150}, run_id=RUN,
            chinese=True, mode='panel')


def client(root, uid, name, workers=()):
    proc = root/'proc'/str(uid)
    proc.mkdir(parents=True)
    (proc/'exe').symlink_to('/usr/bin/'+name if name != 'xbridge' else '/bin/xbridge')
    fields = [0]*53
    fields[14], fields[15], fields[22], fields[39] = 21, 14, 10, 7
    stat = ' (private ) name\n) S '+' '.join(map(str, fields[4:]))+'\n'
    (proc/'stat').write_text(str(uid)+stat)
    for tid in (uid, *workers):
        path = proc/'task'/str(tid)
        path.mkdir(parents=True)
        (path/'stat').write_text(str(tid)+stat)
        (path/'schedstat').write_text('100000000 10000000 20\n' if tid == uid else '0 0 0\n')
        (path/'wchan').write_text('private_futex_wait_queue')


def wire(root, workers=(30,)):
    (root/'tmp').mkdir()
    client(root, 10, 'meegotouchhome', workers)
    client(root, 11, 'Xorg')
    client(root, 12, 'xbridge')
    client(root, 13, 'meego-im-uiserver')
    (root/'tmp'/'ime.pid').write_text('13')
    client(root, 14, 'applauncherd.bin')
    prefix = '10000-20000 r-xp 00000000 00:01 1 '
    (root/'proc/14/maps').write_text(prefix+'/usr/bin/music-suite\n'+
                                    prefix+'/usr/lib/applauncherd/libmbooster.so\n')
    client(root, 15, 'applauncherd.bin')
    (root/'proc/15/maps').write_text(prefix+'/usr/bin/calc\n')
    client(root, 16, 'notes')
    (root/'tmp'/'notes.lock').write_text('16\n')
    exe = root/'monitor'
    subprocess.run(['cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                    SRC/'tests/threads.c', '-o', exe], check=True)
    r = subprocess.run([exe], cwd=root, capture_output=True, check=True)
    return r.stdout, f'CLOCK source=host sample={UTC} realtime={UTC}\n'+r.stderr.decode()


class ThreadMetrics(unittest.TestCase):
    def test_emitter_receiver_and_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw, report = wire(root)
            self.assertNotIn(b'private', raw)
            sink = io.BytesIO()
            capture = receiver.Capture(RUN, root, expected_utc=UTC, performance_log=sink, seconds=150,
                                       threads=True, progress=lambda msg: None)
            for i in range(0, len(raw), 7):
                capture.add(raw[i:i+7])
            capture.samples.check_receipt(report)
            self.assertEqual(sink.getvalue(), raw)
            self.assertEqual(capture.samples.peak['role'], 'home')
            (root/'performance.txt').write_bytes(raw)
            s = performance.checked(META, root, report)
            self.assertEqual(s.rows[-1]['thread_count'], 6)
            self.assertEqual({r['role'] for r in s.threads.rows}, {'home','xorg','bridge','music','ime'})
            home = next(r for r in s.threads.rows if r['tid'] == 10)
            self.assertEqual([home[k] for k in ('thread_cpu_pct','run_ms','queue_ms','other_ms','slices')],
                             [25, 250, 50, 700, 7])
            self.assertEqual(home['wait_hint'], 'futex')
            worker = next(r for r in s.threads.rows if r['tid'] == 30)
            self.assertIsNone(worker['process_cpu_pct'])
            self.assertIsNone(worker['queue_ms'])
            self.assertIsNone(worker['other_ms'])
            self.assertEqual(worker['source'], 'stat')
            self.assertEqual(s.summary()['threads']['tasks'][0]['mean_pct'], 25)
            performance.export(root/'out', s.rows, s.summary(), META, threads=s.threads.rows)
            with (root/'out/threads.csv').open() as f:
                self.assertEqual(len(list(csv.DictReader(f))), 6)
            for bad in (dict(META, threads=False), dict(META, run_id='HT60000000002')):
                with self.assertRaises(ValueError):
                    performance.checked(bad, root, report)
            with self.assertRaises(ValueError):
                s.check_receipt(report.replace('v=2', 'v=1'))

    def test_bounded_thread_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw, report = wire(root, range(100, 225))
            self.assertTrue(all(len(line) < 4096 for line in raw.splitlines()))
            (root/'performance.txt').write_bytes(raw)
            s = performance.checked(META, root, report)
            self.assertLessEqual(s.rows[0]['thread_count'], 64)
            self.assertEqual(s.summary()['threads']['truncated_samples'], 2)

    def test_gap_restart_and_counter_reset(self):
        t = tm.Threads()
        task = [0, 10, 10, 300, 4000, 4000, 20, 4, 1, 0]
        for i, data in enumerate((task, [], task, task[:3]+[500]+task[4:], task, task[:5]+[300]+task[6:])):
            t.add([0]+data, (i+1)*1000000, 1000000)
        self.assertEqual(t.rows, [])
        self.assertEqual(t.invalid, 1)
        for data in ([2], [0, 10], [0]+task*2, [0]+task[:2]+[21]+task[3:],
                     [0]+task[:-1]+[91], [0]+task[:6]+[-1]+task[7:]):
            with self.assertRaises(ValueError):
                t.add(data, 7000000, 1000000)
        with self.assertRaises(ValueError):
            t.check()

    def test_action_threads_share_only_one_verified_timestamp(self):
        meta = dict(threads=True, workload=True, frame_slots=2)
        def read(text):
            windows = [dict(label='action', point='first', start_us=1000000, span_us=1000000)]
            return tm.action_counters(meta, text, windows), windows

        def marker(t, compact):
            lines = []
            for i in range(4):
                stamp = str(t)
                if compact:
                    stamp = f'+{i}' if i else f'@{t}'
                lines.append(f'TASK {stamp} {i} {i+10} 10 {t//8} {t//9} -1 -1')
            return '\n'.join(lines + [f'STAGES {t} 4 100 200 300 400 500 600']) + '\n'

        full = marker(1000000, False) + marker(2000000, False)
        short = marker(1000000, True) + marker(2000000, True)
        self.assertEqual(read(short), read(full))
        for broken in (
                short.replace('@1000000', '+0'), short.replace('@2000000', '+4'),
                short.replace('+2', '+1'), short.replace('+2', '+02'),
                short.replace('+1', '@1000000', 1), short.replace('+1', '1000000', 1),
                short.replace('STAGES 1000000', 'STAGES +4'),
                short.replace('@1000000', '@1000001'), short.replace('@1000000', '@'),
                short.replace('@1000000', '@01000000'),
                short.replace('STAGES 1000000 4', 'STAGES 1000000 3'),
                marker(1000000, False) + marker(2000000, True)):
            with self.assertRaises(ValueError):
                read(broken)

    def test_marker_restarts_stages_and_fresh_launch(self):
        def mark(t, n):
            lines = [f'TASK {t} {i} {20+i} 300 {n} {n} 5000 25' for i in range(4)]
            if n:
                lines.append(f'TASK {t} 15 70 1100000 {n} {n} 30000 5')
            lines.append(f'STAGES {t} {len(lines)} {n} {n} {n+100} {n} 1200')
            return '\n'.join(lines)+'\n'
        text = mark(1000000, 0) + mark(2000000, 180000)
        windows = [dict(label='music', point='first', start_us=1000000, span_us=1000000)]
        meta = dict(threads=True, workload=True)
        rows = tm.action_counters(meta, text, windows)
        self.assertEqual(len(rows), 5)
        self.assertEqual(windows[0]['gpu_wait_us'], 180000)
        self.assertTrue(rows[-1]['created'])
        self.assertEqual(rows[-1]['queue_ms'], 30)
        self.assertEqual(rows[-1]['other_ms'], 790)
        for data in (text*2, '', text.replace('TASK 2000000 0', 'TASK 2000000 1'),
                     text.replace('2000000 5', '2000000 6'), text.replace('1100000', '-2'),
                     text.replace('2000000 0 20 300', '2000000 0 26 300'),
                     text.replace('2000000 1 21 300', '2000000 1 21 1100000'),
                     text.replace('180000 180100', '180001 180100'),
                     text.replace('180100 180000', '180100 900000'),
                     text.replace('STAGES 1000000', 'STAGES 1000001')):
            with self.assertRaises(ValueError):
                tm.action_counters(meta, data, windows)
        with self.assertRaises(ValueError):
            tm.action_counters({}, text, windows)
        # Two parallel lanes can consume more than one second in a one
        # second sample. Each lane must still fit in that interval.
        queued = text.replace(' 1200\n', ' 0 1200\n').replace(
            '180000 180000 180100 180000 0', '500000 500000 600100 500000 300000')
        meta['frame_slots'] = 2
        tm.action_counters(meta, queued, windows)
        self.assertEqual(windows[0]['producer_block_us'], 300000)
        for data in (text, queued.replace('300000 1200', '400001 1200'),
                     queued.replace('600100 500000', '600100 500001')):
            with self.assertRaises(ValueError):
                tm.action_counters(meta, data, windows)

    def test_thread_mode_is_explicit(self):
        with self.assertRaises(ValueError):
            retail_ui.mode(dict(threads=True))
        with self.assertRaises(ValueError):
            retail_ui.mode(dict(threads=1, performance=True, hardware={'desktop': True}))
