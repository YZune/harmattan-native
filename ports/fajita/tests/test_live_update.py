"""The host queues only one exact, reviewed source at a time."""
from pathlib import Path
import sys
import unittest

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import live_session as live
import live_update as update


class Update(unittest.TestCase):
    def test_review_scopes(self):
        base = (SRC/'hot-kernel/fajita_trial.c').read_bytes()
        edit = base.replace(b'quick_get(0)', b'quick_get(2)')
        update.review('cpu', edit)
        update.review('memory', base)
        for target, data in (('memory', edit), ('cpu', edit+b'\n'),
                             ('cpu', edit.replace(b'quick_get(2)', b'#include')),
                             ('cpu', edit.replace(b'oneplus,fajita', b'other'))):
            with self.assertRaises(ValueError):
                update.review(target, data)

    def test_wrong_mode_and_expiry(self):
        key, token = bytes(32), bytes(16)
        def try_frame(mode, seq, kind, data, source):
            raw = live.encode(key, token, seq, kind, data, source)
            return live.decode(mode, key, token, seq, raw)
        body = b'y'*8000
        digest = b'r'*32
        self.assertEqual(try_frame('kernel', 1, 2, body, digest), (2, body, digest))
        self.assertEqual(try_frame('kernel', 9, 0, b'', bytes(32))[0], 0)
        for args in [('link', 1, 2, body, digest), ('kernel', 9, 2, body, digest),
                     ('kernel', 1, 0, b'', bytes(32)), ('kernel', 2, 2, body, bytes(32)),
                     ('kernel', 1, 4, body, digest), ('kernel', 3, 0, body, digest)]:
            with self.assertRaises(ValueError):
                try_frame(*args)

    def test_display_scope(self):
        source = (SRC/'live-display/fajita_trial.c').read_bytes()
        update.review('backlight', source.replace(b'level >> 8', b'level / 256'))
        for bad in (source.replace(b'!= 384', b'!= 512'), source.replace(b'out[0]', b'#define x'),
                    source.replace(b'out[1]', b'}'), source.replace(b'calls++', b'calls--')):
            with self.assertRaises(ValueError):
                update.review('backlight', bad)

    def test_display_must_restore_after_unload(self):
        pair = ['trial=2 start=38 read=40 trials=1 failed=0 normal_us=20 level=384',
                'restored=2 start=61 read=65 trials=1 failed=0 normal_us=64 level=384']
        first = 'sample=2 backlight seq=1 us=36 calls=0 at=0 level=0 status=0'
        second = 'sample=2 backlight seq=2 us=53 calls=1 at=39 level=384 status=0'
        def check(lines, after):
            return update.check_backlight(lines, 2, 1, first, after, dict(read_us=42, us=49),
                                          32, 56, 59, 70)
        self.assertEqual(check(pair, second)['restored_us'], 64)
        for a, b in [('64', '58'), ('20', '33'), ('failed=0', 'failed=1'), ('trials=1', 'trials=2'),
                     ('at=39', 'at=45'), ('calls=1', 'calls=0'), ('384', '480')]:
            with self.assertRaises(ValueError):
                check([s.replace(a, b) for s in pair], second.replace(a, b))

    def test_must_span_a_real_flip(self):
        text = ('MODULE live=1 us=30\n'
                'MODULE sample=1 cpu seq=1 us=31 little=300000 big=900000\n'
                'MODULE sample=1 cpu seq=2 us=50 little=300000 big=900000\n'
                'MODULE absent=1 page=1 stop=51 us=61\n')
        def check(s):
            rows = [dict(target='cpu', verified=22, done=62)]
            update.check_modules(None, s, [dict(kind='page', read_us=35, us=46)], rows)
            return rows[0]
        self.assertEqual(check(text)['page'], 1)
        for old, new in [('50', '45'), ('31', '36'), ('page=1', 'page=2'), ('61', '70'),
                         ('30\n', '10\n'), ('sample=1', 'sample=2'), ('big=900000', 'big=0')]:
            with self.assertRaises(ValueError):
                check(text.replace(old, new))
