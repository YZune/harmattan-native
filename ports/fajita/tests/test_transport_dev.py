# SPDX-License-Identifier: GPL-2.0-only
"""Fixed device selection, tracked I/O and handoff to the original operation."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import live_session as live
import transport_checks
import transport_dev as dev

REPORT = """TRANSPORT original=0 page=0 us=33 proof=0,0,1,32,121,0
TRANSPORT loaded=1 prior=0 us=41
TRANSPORT selected=1 us=43
TRANSPORT begin=1 page=0 us=46 proof=1,1,42,45,1,0
TRANSPORT accepted=1 page=1 us=57 proof=1,1,42,56,2,0
TRANSPORT retired=0 current=1 us=59
TRANSPORT loaded=0 prior=1 us=101
TRANSPORT held=1 page=2 us=114 proof=1,1,42,112,3,0
TRANSPORT selected=0 us=121
TRANSPORT begin=0 page=0 us=124 proof=0,2,119,122,1,0
TRANSPORT accepted=0 page=3 us=137 proof=0,2,119,136,2,0
TRANSPORT retired=1 current=0 us=139
"""


class TransportTest(unittest.TestCase):
    def check(self, log, target='touch'):
        rows = [dict(target=target, seq=1, verified=30, done=60)]
        events = [dict(kind='page', read_us=t, us=t+2) for t in (50, 109, 130)]
        transport_checks.check(log, rows, dict(verified=100, done=140), events, 'touch')
        return rows[0]

    def test_lifetime(self):
        row = self.check(REPORT)
        self.assertEqual((row['held_calls'], row['held_us'], row['resident_us']), (3, 112, 77))
        with self.assertRaises(ValueError):
            self.check(REPORT, 'driver')
        for a, b in [('33 proof', '42 proof'), ('1,42,56', '1,41,56'),
                     ('42,112', '42,55'), ('42,112', '44,112'), ('112,3,0', '112,2,0'),
                     ('112,3,0', '112,3,1'), ('page=2', 'page=1'), ('page=3', 'page=2'),
                     ('0,2,119', '0,3,119'), ('0,2,119', '0,2,113'), ('retired=1', 'retired=0'),
                     ('prior=1', 'prior=0'), ('original=0', 'original=1'),
                     ('us=139', 'us=141'), ('us=139', 'us=139\nMODULE live=1')]:
            with self.subTest(a=a, b=b), self.assertRaises(ValueError):
                self.check(REPORT.replace(a, b))

    def test_speaker_starts_after_launch(self):
        start = 'UI_TEST image=6 label=raised test\n'
        load = 'module /fajita_amp.ko loaded\n'
        window = 'LIVE opened=speaker test\n'
        events = [dict(kind='page', read_us=t, us=t+2) for t in (50, 109, 130)]

        def check(prefix):
            rows = [dict(target='speaker', seq=1, verified=30, done=60)]
            transport_checks.check(prefix+REPORT, rows, dict(verified=100, done=140), events, 'speaker')

        check(start+load+window)
        for prefix in (start+window, start+load*2+window, load+start+window, start+window+load):
            with self.assertRaises(ValueError):
                check(prefix)
        with self.assertRaises(ValueError):
            self.check(load+REPORT)

    def test_only_full_charge_capacity_is_replaceable(self):
        source = Path(__file__).with_name('transport_gauge.c')
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'dispatch'
            subprocess.run([os.getenv('CC', 'cc'), '-std=c11', '-Wall', '-Wextra', '-Werror',
                            source, '-o', exe], check=True)
            subprocess.run([exe], check=True)

    def test_selection(self):
        key, nonce = bytes(32), bytes(16)
        lock = json.loads((dev.SRC/'inputs.json').read_bytes())
        self.assertEqual(set(lock['transport']), set(dev.MODULES))
        for target, name in dev.MODULES.items():
            kind = live.kind(target)
            message = live.encode(key, nonce, 1, kind, bytes(1024), b'z'*32)
            self.assertEqual(live.decode(target, key, nonce, 1, message)[0], kind)
            for mode in set(live.MODES)-{target}:
                with self.subTest(mode=mode), self.assertRaises(ValueError):
                    live.decode(mode, key, nonce, 1, message)
            for other in set(live.TYPES)-{kind}:
                with self.assertRaises(ValueError):
                    live.decode(target, key, nonce, 1, live.encode(key, nonce, 1, other, bytes(1024), b'z'*32))
            pinned = dev.with_driver(lock, target)
            selected = lock['transport'][target]
            self.assertIs(pinned['hardware'], lock['hardware'])
            self.assertEqual(pinned['modules'], {**lock['modules'], name+'.ko': selected['checked.ko']})
            self.assertNotEqual(pinned['modules'], lock['modules'])
            self.assertEqual(target == 'speaker', name+'.ko' not in lock['modules'])
            self.assertEqual(dev.sha(dev.version(target)), selected['version'])
        self.assertIs(dev.with_driver(lock, 'driver'), lock)
        with self.assertRaises(ValueError):
            dev.with_driver(lock, 'driver', owner=Path('.'))

    def test_implementation(self):
        for target, entry in dev.ENTRY.items():
            data = ('#include "transport_context.h"\n'+entry+'(void) {}\n').encode()
            self.assertIn(' driver_read(', dev.link(target, data))
            for extra in (data, b'module_init(other);\n', b'# include <other.h>\n'):
                with self.assertRaises(ValueError):
                    dev.link(target, data+extra)
            with self.assertRaises(ValueError):
                dev.link(target, data.replace(entry.encode(), b'wrong'))
