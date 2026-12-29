"""Bounded, run-bound records. Diagnostic output must survive a failed replay."""
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_gles
import receiver
import replay_trace as trace


def encode(rows):
    return struct.pack('<I', len(rows)) + b''.join(
        trace.ROW.pack(i, trace.KINDS.index(kind)+1, *values)
        for i, (kind, *values) in enumerate(rows, 1))


class TraceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.out = Path(directory.name)
        self.run = 'HT6'+'A'*10
        self.rows = [('map', 1, 3, 0, 0), ('front', 2, 3, 0, 0), ('step', 3, 1, 0, 3),
                     ('swap', 4, 14, 9, 1000), ('page', 8, 1, 5, 9), ('image', 9, 0, 1, 55),
                     ('unmap', 10, 3, 0, 0), ('finish', 11, 0, 1, 0)]
        self.data = encode(self.rows)
        self.record = f'---TRACE {self.run} {len(self.data)}---\n'.encode()+self.data
        self.report = (f'HARMATTAN-RAM {self.run}\nPROCESS Swipe /usr/bin/mcompositor pid=4\n'
                       'UI_TEST image=0 label=home front=home window=3 lock=0 phase=0 hash=00000037\n'
                       'END status=0 updates=1 touch=0 swipes=1 cancelled=0 errors=0\n'
                       f'UI_TRACE v=1 count=8 hash={trace.checksum(self.data)}\n')

    def test_fragments(self):
        reader = receiver.Capture(self.run, self.out, trace=True)
        for byte in self.record + reader.begin + self.report.encode() + reader.end:
            reader.add(bytes([byte]))
        self.assertEqual(reader.report.decode(), self.report)
        self.assertEqual(trace.check(self.out, self.report)['page'], 1)
        (self.out/'report.txt').write_text(self.report)
        trace.save(self.out)
        info = json.loads((self.out/'trace.json').read_text())
        self.assertEqual(info['faults'], [])
        self.assertEqual(info['events'][4]['same_grid_serial'], 14)
        self.assertEqual(info['images'][0]['update'], 1)
        with self.assertRaises(ValueError):
            reader.add(self.record)

    def test_framing(self):
        for record in (self.record.replace(self.run.encode(), b'wrong'),
                       f'---TRACE {self.run} 999999---\n'.encode()):
            with self.assertRaises(ValueError):
                receiver.Capture(self.run, self.out, trace=True).add(record)
        with self.assertRaises(ValueError):
            receiver.Capture(self.run, self.out).add(self.record)
        reader = receiver.Capture(self.run, self.out, trace=True)
        reader.add(self.record[:-1])
        self.assertFalse((self.out/'trace.bin').exists())

    def test_corruption(self):
        path = self.out/'trace.bin'
        path.write_bytes(self.data)
        for before, after in [('count=8', 'count=9'), ('00000037', '00000038'), ('updates=1', 'updates=2')]:
            with self.assertRaises(ValueError):
                trace.check(self.out, self.report.replace(before, after))
        for data in (self.data[:-1], self.data+b'X', self.data[:4]+bytes(4)+self.data[8:],
                     self.data[:8]+bytes(4)+self.data[12:]):
            with self.assertRaises(ValueError):
                trace.decode(data)
        for index, row in [(4, ('page', 8, 1, 9, 9)), (3, ('swap', 0, 14, 9, 0)),
                           (7, ('finish', 11, 1, 1, 1))]:
            data = encode(self.rows[:index]+[row]+self.rows[index+1:])
            path.write_bytes(data)
            with self.assertRaises(ValueError):
                trace.check(self.out, self.report.replace(trace.checksum(self.data), trace.checksum(data)))

    def test_restart_needs_two_complete_streams_before_and_after_the_new_owner(self):
        evidence = dict(before_restart=dict(swaps_at_least=4), swaps_at_least=3)

        def check(serials, *, restart=evidence, early_step=False, reverse_time=False):
            swaps = [('swap', 3 if reverse_time and i == 2 else i+3, value, 9, 1000)
                     for i, value in enumerate(serials)]
            rows = self.rows[:2]+swaps+[self.rows[2]]+self.rows[4:]
            if early_step:
                rows.insert(2, rows.pop(2+len(swaps)))
            data = encode(rows)
            (self.out/'trace.bin').write_bytes(data)
            report = self.report.replace('count=8', f'count={len(rows)}').replace(
                trace.checksum(self.data), trace.checksum(data))
            trace.check(self.out, report, restart=restart)

        valid = [3, 4, 1, 2, 3]
        check(valid)
        for invalid in ([3, 4, 5, 6], [2, 3, 1, 2, 3], [3, 4, 2, 3], [3, 4, 1, 2], [3, 4, 1, 1, 2, 3],
                        [3, 4, 1, 3, 4], [3, 4, 1, 2, 3, 1, 2, 3]):
            with self.assertRaises(ValueError):
                check(invalid)
        for kwargs in [dict(restart=None), dict(early_step=True), dict(reverse_time=True)]:
            with self.assertRaises(ValueError):
                check(valid, **kwargs)

    def test_partial_or_wrapped_ring(self):
        (self.out/'report.txt').write_text('EXIT bridge=11\nUI_TEST failed=foreground\n')
        self.assertIn('no ring captured', trace.index(self.out)['faults'])
        data = encode(self.rows[:3])
        with patch.object(trace, 'CAP', 2):
            (self.out/'trace.bin').write_bytes(data[:4]+data[-24:]+data[28:52])
            info = trace.index(self.out)
        self.assertIn('EXIT bridge=11', info['faults'])
        self.assertIn('incomplete UI trace receipt', info['faults'])
        self.assertEqual([row['seq'] for row in info['events']], [2, 3])

    def timed(self, *, change=None, version=2, raster=False):
        rows = self.rows[:4]
        report = self.report.split('UI_TRACE')[0]
        groups = ['lock', 'home'] + (['settings'] if raster else [])
        for j, name in enumerate(groups):
            for i in range(2):
                update = 2*j+i+1
                t = j*100000 + i*26000
                rows.extend([('source', t+1, t+2, t+3, t+7),
                             ('submit', t+8, t+9, t+10, 2),
                             ('flip', t+12, t+13, update, 0),
                             ('page', t+15, update, t+5, 9)])
            report += 'WM raster_scroll ' if name == 'settings' else f'GPU motion={name} '
            report += 'frames=2 ' + ('doubled=2 ' if name == 'settings' else '')
            report += 'span_us=26000 p95_ms=26 over_25ms=1\n'
        report = report.replace('updates=1', f'updates={update}')
        rows.extend([('image', t+16, 0, update, 55), ('unmap', t+17, 3, 0, 0),
                     ('finish', t+18, 0, update, 0)])
        if change:
            change(rows)
        data = encode(rows)
        (self.out/'trace.bin').write_bytes(data)
        report += f'UI_TRACE v={version} count={len(rows)} hash={trace.checksum(data)}\n'
        (self.out/'report.txt').write_text(report)
        return report

    def test_timed_jobs_bound_to_page_and_capture(self):
        report = self.timed(raster=True)
        self.assertEqual(trace.check(self.out, report, version=2)['flip'], 6)
        info = trace.index(self.out)
        self.assertEqual(info['faults'], [])
        self.assertEqual(list(info['scanout']), ['lock', 'home', 'settings'])
        self.assertEqual(info['scanout']['settings']['p95_us']['fence'], 2)
        self.assertEqual(info['scanout']['home']['early_over_25ms'], 1)
        self.assertEqual(info['scanout']['home']['both_over_25ms'], 1)
        self.assertNotIn('gap_us', info['events'][15])
        self.assertEqual(info['events'][19]['read_gap_us'], 26000)
        self.assertEqual(info['events'][19]['between_jobs_us'], 25992)
        first = info['events'][7]
        self.assertEqual(first['glide'], 'lock')
        self.assertEqual(sum(first['stages_us'].values()), 14)
        self.assertEqual(first['stages_us']['x_read'], 2)
        with self.assertRaises(ValueError):
            trace.check(self.out, report)
        with self.assertRaises(ValueError):
            trace.check(self.out, self.timed(version=1))

    def test_rehashed_invalid_scanout_data(self):
        for change in (lambda rows: rows.pop(4), lambda rows: rows.pop(5), lambda rows: rows.pop(6),
                       lambda rows: rows.insert(4, rows[4]), lambda rows: rows.insert(-1, rows[6]),
                       lambda rows: rows.__setitem__(4, ('source', 1, 2, 6, 7)),
                       lambda rows: rows.__setitem__(5, ('submit', 8, 9, 10, 3)),
                       lambda rows: rows.__setitem__(6, ('flip', 12, 16, 1, 0)),
                       lambda rows: rows.__setitem__(6, ('flip', 12, 13, 2, 0)),
                       lambda rows: rows.__setitem__(8, ('source', 1, 2, 3, 26007)),
                       lambda rows: rows.__setitem__(8, ('source', 7, 8, 9, 26007))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                trace.check(self.out, self.timed(change=change), version=2)
        report = self.timed()
        for field in ('frames=2', 'span_us=26000', 'p95_ms=26', 'over_25ms=1', 'motion=home'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                trace.check(self.out, report.replace(field, field[:-1]+'9'), version=2)

    def test_replay_uses_validated_ring_and_current_rust_queue(self):
        def overlap(rows):
            # Second publish crosses the first write. The next claim has
            # exactly the same timestamp as the previous completion.
            rows[7] = ('page', 26010, 1, 5, 9)
            rows[11] = ('page', 52010, 2, 26005, 9)
        self.timed(change=overlap, raster=True)
        (self.out/'trace.json').write_text('obsolete')
        self.assertEqual(check_gles.replay([self.out]),
                         'Replayed 3 glides, 6 pages. Glides with two pending jobs = 1. Overlapping reservations = 1.')
        def overlap_checked(rows):
            overlap(rows)
            rows[6] = ('flip', 12, 13, 1, 1)
        self.timed(change=overlap_checked)
        with self.assertRaisesRegex(ValueError, 'scanout replay failed'):
            check_gles.replay([self.out])
        self.assertEqual((self.out/'trace.json').read_text(), 'obsolete')

    def test_replay_rejects_legacy_and_failed_captures(self):
        (self.out/'trace.bin').write_bytes(self.data)
        (self.out/'report.txt').write_text(self.report)
        with self.assertRaisesRegex(ValueError, 'version 2'):
            check_gles.replay([self.out])
        report = self.timed()
        (self.out/'report.txt').write_text(report+'EXIT bridge=1\n')
        with self.assertRaisesRegex(ValueError, 'without faults'):
            check_gles.replay([self.out])

    def test_compare_independent_driver_counters(self):
        events = []
        trace.check(self.out, self.timed(), version=2, retain=events)
        motion = dict(frames=2, scale_us=6, write_us=6)
        queue = dict(live=2, overlap=0, age_us=26, p95_ms=1, wait_us=4)
        timing = dict(motion=dict(home=motion), queue=dict(home=queue))
        trace.check_timing(events, timing)
        for counters in (queue, motion):
            for key, value in counters.items():
                with self.subTest(key=key), patch.dict(counters, {key: value+1}), self.assertRaises(ValueError):
                    trace.check_timing(events, timing)

    def test_read_can_overlap_a_flip_but_the_writer_cannot(self):
        def delay_acks(rows, end):
            rows[7] = ('page', end, 1, 5, 9)
            rows[11] = ('page', end+26000, 2, 26005, 9)
        events = []
        report = self.timed(change=lambda rows: delay_acks(rows, 26004))
        trace.check(self.out, report, version=2, retain=events)
        self.assertTrue(events[11]['overlap'])
        report = self.timed(change=lambda rows: delay_acks(rows, 26011))
        with self.assertRaisesRegex(ValueError, 'scanout order'):
            trace.check(self.out, report, version=2)
