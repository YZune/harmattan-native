"""One USB owner, one outstanding frame and one receipt per revision."""
from pathlib import Path
import os
import secrets
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import image
import live_session as live


class LiveSession(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.key = secrets.token_bytes(32)
        with (self.folder/'live.key').open('xb') as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(self.key)
        self.plan = dict(mode='link', key=image.sha(self.key))
        self.tree = image.Tree()
        self.tree.file('etc/live-auth', self.key, 0o400)
        self.tree.file('init', b'LIVE opened=link nonce= /etc/live-auth')
        self.tree.file('bin/xbridge', b'/run/live-done')
        self.nonce = bytes(range(16))
        self.exchange = live.Exchange(self.plan, self.key, self.folder)
        self.report = ('\nPACK result=0\nUI_TEST image=6 label=raised front=calc\n'
                       'LIVE opened=link nonce='+self.nonce.hex()+' us=100\n').encode()

    def test_mismatch(self):
        meta = dict(mode='ui-check', probe='launch', ams641rw=True, live_session=self.plan,
                    trace_version=1, hardware=dict(mcompositor=True, wifi=False))
        live.verify_image(self.tree, meta, self.folder)
        for edit in [dict(mode='panel'), dict(probe='phone'), dict(hot_time=[]), dict(module_trials={}),
                     dict(hardware=dict(mcompositor=True, wifi=False, resident=True)), dict(trace_version=0)]:
            with self.assertRaises(ValueError):
                live.verify_image(self.tree, meta | edit, self.folder)
        with self.assertRaises(ValueError):
            live.verify_image(self.tree, {}, self.folder)
        (self.folder/'live.key').write_bytes(b'x'*32)
        with self.assertRaises(ValueError):
            live.verify_image(self.tree, meta, self.folder)

    def test_fixed_link_frames(self):
        packet = live.encode(self.key, self.nonce, 1, 1, bytes(8192))
        def check(data, seq=1, key=None, nonce=None):
            return live.decode('link', key or self.key, nonce or self.nonce, seq, data)
        self.assertEqual(check(packet)[1], bytes(8192))
        for data in [packet[:-1], packet+b'1', b'', bytes(len(packet)),
                     live.encode(self.key, self.nonce, 1, 0, b''),
                     live.encode(self.key, self.nonce, 1, 2, bytes(8192))]:
            with self.assertRaises(ValueError):
                check(data)
        for kw in [dict(seq=2), dict(nonce=b'x'*16), dict(key=b'?'*32)]:
            with self.assertRaises(ValueError):
                check(packet, **kw)
        for pos in (0, 10, 20, 21, 22, 54, 310, -1):
            invalid = bytearray(packet)
            invalid[pos] ^= 1
            with self.assertRaises(ValueError):
                check(bytes(invalid))

    def test_receipts(self):
        host, log = self.exchange, self.report
        self.assertFalse(host.pending(b''))
        self.assertTrue(host.pending(log))
        for seq in range(1, 5):
            frame = (self.folder/f'frame-{seq}.bin').read_bytes()
            kind, body, _ = live.decode('link', self.key, self.nonce, seq, frame)
            raw = bytearray()
            def partial(fd, data):
                raw.extend(data[:3000])
                return min(len(data), 3000)
            with patch.object(os, 'write', partial):
                while host.pending(log):
                    host.write(2)
            self.assertEqual(bytes(raw), frame)
            log += (f'LIVE ack={seq} type={kind} bytes={len(body)} first={100*seq+1} '
                    f'verified={100*seq+2} done={100*seq+3} tag={frame[-32:].hex()}\n').encode()
            self.assertEqual(host.pending(log), seq != 4)
        self.assertTrue(host.closed)
        events = [dict(kind='image', us=i) for i in range(7)]+[dict(kind='finish', us=500)]
        def check(text):
            return live.check(self.plan, self.key, self.folder, text.decode(), events)
        self.assertEqual(len(check(log)), 3)
        for row in log.splitlines(keepends=True):
            if row.startswith(b'LIVE '):
                for value in (b'', row*2):
                    with self.assertRaises(ValueError):
                        check(log.replace(row, value))
        (self.folder/'frame-1.bin').write_bytes((self.folder/'frame-2.bin').read_bytes())
        with self.assertRaises(ValueError):
            check(log)
