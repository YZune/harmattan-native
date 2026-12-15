"""Bounded, run-bound records. Diagnostic output must survive a failed replay."""
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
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
