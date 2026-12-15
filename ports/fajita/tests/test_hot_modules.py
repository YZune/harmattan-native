"""Paired RAM modules. All fixtures are local, without a device or kernel privilege."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import hot_modules as hot
import image
import packages


class ModuleTrials(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.paths = [self.folder/s for s in ('cpu', 'memory')]
        for path in self.paths:
            path.write_bytes(path.name.encode())
        self.lock = dict(ram_modules=dict(kernel={p.name: image.file_sha(p) for p in self.paths}))
        self.tree = image.Tree()
        plan, _ = hot.stage(self.tree, self.lock, 'kernel', self.paths)
        self.meta = dict(module_trials=plan, mode='ui-check', probe='launch', trace_version=1, ams641rw=True,
                         hardware=dict(mcompositor=True, wifi=False))
        self.tree.file('init', b'KMOD plan=kernel:cpu,memory\n\0/sys/module/fajita_trial/\0/trial-1.ko\0'
                       b'/trial-2.ko\0'+b''.join(h.encode()+b'\0' for h in hot.pins(self.lock, plan).values()))

    def test_module_build_inputs(self):
        lock = json.loads((SRC/'inputs.json').read_bytes())
        for name in lock['ram_modules']['sources']:
            hot.source(lock, name)
        hot.prepare_kernel('cpu', self.folder, lock)
        self.assertIn('-DFAJITA_CPU', (self.folder/'Kbuild').read_text())
        with self.assertRaises(ValueError):
            hot.prepare_kernel('other', self.folder, lock)

    def test_closed_pair(self):
        for paths in [[], self.paths[:1], self.paths*2, self.paths[:1]*2]:
            with self.assertRaises(ValueError):
                hot.stage(image.Tree(), self.lock, 'kernel', paths)
        plan, flags = hot.stage(image.Tree(), self.lock, 'kernel', self.paths[::-1])
        self.assertEqual(plan['order'], ['memory', 'cpu'])
        self.assertIn('-DTRIAL_ORDER="kernel:memory,cpu"', flags)
        self.paths[0].write_bytes(b'other')
        with self.assertRaises(ValueError):
            hot.stage(image.Tree(), self.lock, 'kernel', self.paths)

    def test_mode_and_digest_checks(self):
        hot.verify(self.tree, self.meta, self.lock)
        bad = [dict(mode='panel'), dict(probe='phone'), dict(hot_time=[]), dict(trace_version=None),
               dict(performance=True), dict(motion_check=True), dict(ams641rw=False),
               dict(hardware=dict(wifi=True, mcompositor=True)),
               dict(hardware=dict(wifi=False, mcompositor=True, resident=True)),
               dict(module_trials=dict(kind='kernel', order=['memory', 'cpu'])),
               dict(module_trials=dict(kind='kernel', order=['cpu', 'cpu'])),
               dict(module_trials=dict(kind='other', order=['cpu', 'memory']))]
        for fields in bad:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                hot.verify(self.tree, self.meta | fields, self.lock)
        with self.assertRaises(ValueError):
            hot.verify(self.tree, {}, self.lock)
        item = self.tree.rows['trial-1.ko']
        for mode, data in [(0o100644, item.data), (0o100600, b'other')]:
            self.tree.rows['trial-1.ko'] = image.Entry(mode, data)
            with self.assertRaises(ValueError):
                hot.verify(self.tree, self.meta, self.lock)

    def test_no_extra_modules(self):
        lock = self.lock | dict(vmlinuz=image.sha(b'v'), dtb=image.sha(b'd'), modules={})
        with self.assertRaisesRegex(ValueError, 'unexpected modules'):
            packages.verify_payload(self.tree, lock, b'v', b'd', False)
        with self.assertRaisesRegex(ValueError, 'unexpected module trial mode'):
            packages.verify_payload(self.tree, lock, b'v', b'd', False, trials=self.meta['module_trials'])

    def test_kernel_lifetime(self):
        events = [dict(kind='image', us=i*1000000) for i in range(7)]
        events += [dict(kind='page', us=x) for x in (1500000, 2500000)]
        plan = self.meta['module_trials']
        text = ('KMOD plan=kernel:cpu,memory\n'
                'KMOD live=1 us=1100000 load_us=550\n'
                'KMOD cpu seq=1 us=1110000 little=300000 big=800000\n'
                'KMOD cpu seq=2 us=2020000 little=600000 big=900000\n'
                'KMOD absent=1 us=2030000 unload_us=5000\n'
                'KMOD live=2 us=2040000 load_us=620\n'
                'KMOD memory seq=1 us=2050000 total=2048000 free=500000\n'
                'KMOD memory seq=2 us=3100000 total=2048000 free=508000\n'
                'KMOD absent=2 us=3200000 unload_us=4500\n'
                'KMOD restored=1\n')
        self.assertEqual([r['flips'] for r in hot.check(plan, text, events)], [1, 1])
        for line in text.splitlines(keepends=True):
            for value in ('', line*2):
                with self.assertRaises(ValueError):
                    hot.check(plan, text.replace(line, value), events)
        for a, b in [('us=2020000', 'us=1700000'), ('us=2040000', 'us=2029000'),
                     ('big=800000', 'big=0'), ('free=508000', 'free=5000000'),
                     ('load_us=550', 'load_us=0'), ('seq=2', 'seq=1')]:
            with self.assertRaises(ValueError):
                hot.check(plan, text.replace(a, b), events)
        with self.assertRaises(ValueError):
            hot.check(plan, text, events[:-1])
