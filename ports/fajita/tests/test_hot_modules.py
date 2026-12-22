"""Paired RAM modules. All fixtures are local, without a device or kernel privilege."""
import json
from pathlib import Path
import subprocess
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
        self.tree, self.plan = self.archive(dict(kind='kernel', order=['cpu', 'memory']))
        self.meta = dict(module_trials=self.plan, mode='ui-check', probe='launch', trace_version=1, ams641rw=True,
                         hardware=dict(mcompositor=True, wifi=False))

    def archive(self, plan):
        tree = image.Tree()
        pins = hot.pins(self.lock, plan)
        tree.file('trial-1.ko', plan['order'][0].encode(), 0o600)
        tree.file('trial-2.ko', plan['order'][1].encode(), 0o600)
        tree.file('init', ('KMOD plan='+hot.label(plan)+'\n\0/sys/module/fajita_trial/\0/trial-1.ko\0'
                           '/trial-2.ko\0').encode()+b''.join(h.encode()+b'\0' for h in pins.values()))
        return tree, plan

    def test_module_build_inputs(self):
        lock = json.loads((SRC/'inputs.json').read_bytes())
        for name in lock['ram_modules']['sources']:
            hot.source(lock, name)

    def test_closed_pair(self):
        bad_plans = [dict(kind='kernel', order=[]), dict(kind='kernel', order=['cpu']),
                     dict(kind='kernel', order=['cpu', 'memory', 'cpu']),
                     dict(kind='kernel', order=['cpu', 'cpu']),
                     dict(kind='kernel', order=['cpu', 'other'])]
        for plan in bad_plans:
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                hot.pins(self.lock, plan)
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                hot.verify(self.tree, self.meta | dict(module_trials=plan), self.lock)
        reverse = dict(kind='kernel', order=['memory', 'cpu'])
        self.assertEqual(hot.pins(self.lock, reverse),
                         dict(zip(hot.PATHS, (image.sha(b'memory'), image.sha(b'cpu')), strict=True)))
        tree, reverse = self.archive(reverse)
        meta = self.meta | dict(module_trials=reverse)
        hot.verify(tree, meta, self.lock)
        tree.rows['trial-1.ko'] = image.Entry(0o100600, b'other')
        with self.assertRaises(ValueError):
            hot.verify(tree, meta, self.lock)
        incomplete = image.Tree()
        incomplete.file('trial-1.ko', b'memory', 0o600)
        incomplete.file('init', tree.rows['init'].data)
        with self.assertRaises(ValueError):
            hot.verify(incomplete, meta, self.lock)
        bad_lock = self.lock | dict(ram_modules=dict(
            kernel=self.lock['ram_modules']['kernel'] | dict(memory=image.sha(b'other'))))
        with self.assertRaises(ValueError):
            hot.verify(self.archive(reverse)[0], meta, bad_lock)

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

    def test_driver_dispatch_and_failure(self):
        for name in ('linux/module.h', 'linux/of.h', 'linux/sysfs.h', 'linux/timekeeping.h',
                     'drm/drm_mipi_dsi.h', 'video/mipi_display.h'):
            (self.folder/name).parent.mkdir(exist_ok=True)
            (self.folder/name).touch()
        (self.folder/'route.h').write_bytes(hot.live_route((SRC/'hot-display/route.h').read_bytes()))
        for method in ('HELPER', 'PACKET', 'BACKLIGHT'):
            output = self.folder/method
            subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-DFAJITA_'+method, '-I', self.folder, SRC/'tests/hot-display.c',
                            '-o', output], check=True)
            subprocess.run([output], check=True)

    def test_display_lifetime(self):
        events = [dict(kind='image', us=(i+1)*1000000) for i in range(7)]
        events += [dict(kind='page', us=x) for x in (150000, 1150000)]
        plan = dict(kind='display', order=['helper', 'packet'])
        text = ('KMOD plan=display:helper,packet\n'
                'KMOD live=1 us=100000 load_us=5000\n'
                'KMOD helper seq=1 us=110000 calls=0 at=0 level=0 status=0\n'
                'REFRESH phase=first updates=1 content=1\n'
                'DCS phase=first seq=3 mode=159 control=32 level=480\n'
                'KMOD helper seq=2 us=180000 calls=1 at=120000 level=480 status=0\n'
                'KMOD absent=1 us=210000 unload_us=24000\n'
                'KMOD live=2 us=225000 load_us=6000\n'
                'KMOD packet seq=1 us=230000 calls=0 at=0 level=0 status=0\n'
                'REFRESH phase=settled updates=2 content=1\n'
                'DCS phase=settled seq=4 mode=159 control=32 level=512\n'
                'KMOD packet seq=2 us=1250000 calls=1 at=1120000 level=512 status=0\n'
                'KMOD absent=2 us=1290000 unload_us=26000\n'
                'KMOD restored=1 trials=2 failed=0 normal_us=1600000 level=384\n'
                'DCS phase=end seq=5 mode=159 control=32 level=384\n')
        self.assertEqual([r['level'] for r in hot.check(plan, text, events)], [480, 512])
        for line in text.splitlines(keepends=True):
            with self.assertRaises(ValueError):
                hot.check(plan, text.replace(line, ''), events)
        for a, b in [('at=120000', 'at=170000'), ('at=1120000', 'at=980000'),
                     ('calls=1', 'calls=0'), ('normal_us=1600000', 'normal_us=1200000'),
                     ('failed=0', 'failed=1'), ('level=384', 'level=128'),
                     ('trials=2', 'trials=1'), ('status=0', 'status=-5'), ('updates=2', 'updates=1'),
                     ('mode=159', 'mode=0'), ('control=32', 'control=0')]:
            with self.assertRaises(ValueError):
                hot.check(plan, text.replace(a, b), events)
        with self.assertRaises(ValueError):
            hot.check(dict(kind='display', order=plan['order'][::-1]), text, events)

    def test_display_driver_cannot_enter_normal_images(self):
        from test_display import fake_tree
        import ams641rw
        stock, trial = fake_tree(), fake_tree(ams641rw.PANEL)
        lock = dict(vmlinuz=image.sha(b'kernel'), dtb=image.sha(stock), modules={},
                    ams641rw=dict(dtb_sha256=image.sha(trial), sha256=image.sha(b'normal'),
                                  state_sha256=image.sha(b'state')), panel_state={},
                    hardware=dict(modules={'algif_hash.ko': image.sha(b'hash')}),
                    ram_modules=dict(panel=image.sha(b'trial'),
                                     display={k: image.sha(k.encode()) for k in ('packet', 'helper')}),
                    **{'uinput.ko': image.sha(b'input')})
        tree = image.Tree()
        for name, data in [('uinput', b'input'), ('algif_hash', b'hash'), ('fajita_panel_state', b'state'),
                           ('fajita_ams641rw', b'trial')]:
            tree.file(name+'.ko', data, 0o600)
        def verify(plan=None):
            packages.verify_payload(tree, lock, b'kernel', trial, False, True, True,
                                    True, desktop=True, trials=plan)
        with self.assertRaisesRegex(ValueError, 'changed kernel module'):
            verify()
        plan = dict(kind='display', order=['packet', 'helper'])
        for dest, key in zip(hot.PATHS, plan['order'], strict=True):
            tree.file(dest, key.encode(), 0o600)
        verify(plan)
        with self.assertRaisesRegex(ValueError, 'unexpected modules'):
            verify()
        tree.rows['fajita_ams641rw.ko'] = image.Entry(0o100600, b'normal')
        with self.assertRaisesRegex(ValueError, 'changed kernel module'):
            verify(plan)
