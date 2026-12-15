"""Counter and panel edits and time boundaries for the one-boot measurement."""
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import live_benchmark as bench


class Benchmark(unittest.TestCase):
    def test_revisions_are_bound_to_this_window(self):
        def edits(token):
            return [bench.revision(token, n) for n in range(1, 9)]
        run = edits(bytes(16))
        self.assertEqual([v[0] for v in run], ['cpu', 'backlight']*4)
        self.assertEqual(len(set(run)), 8)
        self.assertFalse(set(run) & set(edits(b'x'*16)))
        for n in (0, 9):
            with self.assertRaises(ValueError):
                bench.revision(bytes(16), n)

    def test_time_accounting(self):
        edit = dict(begin=10, saved=20, returned=120)
        submit = dict(start=22, queued=80)
        ack = dict(start=87, sent=88, received=110)
        t = bench.timing(edit, submit, ack, 8, 52)
        self.assertEqual(t['edit_to_ack_us'], 100)
        self.assertEqual(t['save_to_ack_us'], 90)
        self.assertEqual(t['dispatch_us'], 15)
        for prior, build in ((12, 52), (8, 60), (8, 0)):
            with self.assertRaises(ValueError):
                bench.timing(edit, submit, ack, prior, build)
        for bad in [dict(sent=120), dict(received=88), dict(start=70)]:
            with self.assertRaises(ValueError):
                bench.timing(edit, submit, ack | bad, 8, 52)

    def test_full_run_includes_time_between_commands(self):
        with tempfile.TemporaryDirectory() as folder:
            capture = Path(folder)
            edits = capture/'benchmark'
            edits.mkdir()
            nonce = bytes(16)
            bench.write_json(capture/'window.json', dict(token=nonce.hex(), opened=1))
            rows = []
            result = dict(live_session=rows, hardware=dict(presentation=dict(checks=18)))
            for n in range(1, 9):
                target, data = bench.revision(nonce, n)
                update = capture/f'update-{n}'
                (update/'build').mkdir(parents=True)
                code = self.module(n)
                (update/'build'/(target+'.ko')).write_bytes(code)
                rows.append(dict(seq=n, target=target, source=bench.sha(data), module=bench.sha(code),
                                 build_us=50, exchange_us=20))
                t = n*200
                bench.write_json(edits/f'edit-{n}.json', dict(begin=t, saved=t+10, returned=t+110))
                bench.write_json(update/'host.json', dict(start=t+15, queued=t+75))
                bench.write_json(capture/f'ack-{n}.json', dict(start=t+80, sent=t+85, received=t+100))
            bench.write_json(capture/'ack-9.json', dict(start=1800))
            times = bench.check(capture, result)
            self.assertEqual(times['all']['sum_us'], 800)
            self.assertEqual(times['all']['first_edit_to_last_ack_us'], 1500)
            self.assertEqual(times['all']['first_edit_to_last_return_us'], 1510)
            self.assertEqual(times['backlight']['rounds'], 4)
            rows[-1]['module'] = rows[1]['module']
            (update/'build'/'backlight.ko').write_bytes(self.module(2))
            with self.assertRaisesRegex(ValueError, 'repeated'):
                bench.check(capture, result)

    @staticmethod
    def module(value):
        raw = bytearray(272)
        raw[:7] = b'\x7fELF\x02\x01\x01'
        struct.pack_into('<Q', raw, 40, 64)
        struct.pack_into('<HHH', raw, 58, 64, 3, 1)
        struct.pack_into('<IIQQQQ', raw, 128, 0, 3, 0, 0, 256, 7)
        struct.pack_into('<IIQQQQ', raw, 192, 1, 1, 4, 0, 264, 4)
        raw[256:263] = b'\0.text\0'
        raw[264] = value
        return raw

    def test_code_digest_ignores_metadata(self):
        raw = self.module(0)
        digest = bench.text_digest(raw)
        raw[-1] ^= 1
        self.assertEqual(bench.text_digest(raw), digest)
        raw[264] ^= 1
        self.assertNotEqual(bench.text_digest(raw), digest)
        for bad in (raw[:60], raw[:265], raw.replace(b'.text', b'.data')):
            with self.assertRaises(ValueError):
                bench.text_digest(bad)
