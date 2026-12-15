"""Only an enumerated and pinned set of ARM trials can run in one isolated session."""
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hot_time as hot


def sample():
    prefix = bytearray(32)
    prefix[:7] = b'\x7fELF\x01\x01\x01'
    struct.pack_into('<HH', prefix, 16, 3, 40)
    return bytes(prefix)+b'settimeofday\0libfajita-time-device.so\0/run/fajita\0'+bytes(512)


class TrialTests(unittest.TestCase):
    def setUp(self):
        self.data = sample()
        self.slot = hot.adapter(self.data)
        self.meta = dict(probe='launch', mode='ui-check', trace_version=1, hot_time=[self.slot])
        self.ready = b'log\nUI_CHECK isolated=1\nPACK result=0\nHOT ready=1\n'

    def test_transfer(self):
        sender = hot.Trials(self.meta, self.data)
        for report in (b'', self.ready[:-1], self.ready*2, self.ready+b'Early return: stop\n',
                       self.ready+b'EXIT timed=1\n', self.ready.replace(b'PACK result=0', b'PACK result=1')):
            self.assertFalse(sender.pending(report))
        self.assertTrue(sender.pending(self.ready))
        with tempfile.TemporaryFile() as stream:
            sender.write(stream.fileno())
            self.assertFalse(sender.pending(self.ready))
            self.assertEqual(os.pread(stream.fileno(), 1000, 0), self.data)

    def test_bounded_image(self):
        for invalid in ([], [self.slot]*2, [self.slot]*4, [dict(self.slot, bytes=hot.LIMIT+1)],
                        [dict(self.slot, sha256='A'*64)], [dict(self.slot, path='/tmp/any')]):
            with self.assertRaises(ValueError):
                hot.plan(invalid)
        for data in (self.data+b'x', self.data[:-1], self.data[:-1]+b'x', bytes(len(self.data))):
            with self.assertRaises(ValueError):
                hot.Trials(self.meta, data)
        for changes in (dict(mode='panel'), dict(probe='phone'), dict(trace_version=0)):
            with self.assertRaises(ValueError):
                hot.Trials(self.meta | changes, self.data)

    def test_return_to_baseline(self):
        text = ('OWNER TimeDevice pid=4 uid=1000 gid=1000\nHOT ready=1\nHOT loaded=1 ms=340\n')
        for slot, pid, path in [(1, 5, '/run/trial-1.so'), (0, 6, '/usr/lib/libfajita-time-device.so')]:
            for name, module in [('Service', 'libtimed.so.0'), ('Adapter', path)]:
                text += (f'PROCESS Trial{name}{slot} /usr/bin/timed pid={pid} QtGui=0 {module}=1 emulation=0\n'
                         f'OWNER Trial{name}{slot} pid={pid} uid=1000 gid=1000\n')
            text += (f'[OK] Trial owner rc=0\n{pid}\n[OK] Trial read rc=0\n'
                     '[Argument: (bbbba(iu)asaiai(iu)ssisbs) false, false, true, true, '
                     '"/usr/share/zoneinfo/Asia/Shanghai", "Asia/Shanghai", 28800, "CST", false, "Asia/Shanghai"]\n'
                     f'HOT slot={slot} old={pid-1} stopped=0 pid={pid} ms=720\n')
        self.assertEqual(len(hot.check(self.meta, text)['cycles']), 2)
        for key in ('old=5', 'slot=0', 'uid=1000', '/usr/lib/libfajita-time-device.so',
                    'TrialAdapter1', 'Trial owner', 'Trial read', 'Asia/Shanghai', '28800', 'ms=720', 'stopped=0', 'pid=5'):
            with self.assertRaises(ValueError):
                hot.check(self.meta, text.replace(key, 'lost', 1))
