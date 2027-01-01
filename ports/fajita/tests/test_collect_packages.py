"""Offline 7.3.9 package collection checks."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))

import collect_packages
import image

NORMAL = {'musl.apk': ('alpine/v3.23/main/aarch64/musl-1.2.5-r24.apk', b'musl')}
HARDWARE = {'busybox.apk': ('alpine/v3.23/main/aarch64/busybox-1.37.0-r31.apk', b'busybox')}
OLD = {'kernel.apk': ('postmarketOS/v25.12/aarch64/linux-6.16.7-r3.apk', b'old')}


def run_cli(script, *args):
    return subprocess.run([sys.executable, '-B', str(script), *map(str, args)],
                          cwd=script.parent, capture_output=True, text=True, check=False)


class CollectPackages(unittest.TestCase):
    def stage(self, root, packages, hardware):
        root = root/'ports/fajita'
        root.mkdir(parents=True)
        for group in ('tools/host', 'core/pr13'):
            shutil.copytree(SRC.parents[1]/group, root.parents[1]/group, ignore=shutil.ignore_patterns('__pycache__'))
        for name in ('collect_packages.py', 'shared.py', 'image.py'):
            shutil.copyfile(SRC/name, root/name)
        raw = (json.dumps({'packages': packages, 'hardware': {'packages': hardware}},
                          sort_keys=True)+'\n').encode()
        (root/'inputs.json').write_bytes(raw)
        return root/'collect_packages.py', raw

    @staticmethod
    def table(rows):
        return {n: {'source': o, 'sha256': image.sha(d)} for n, (o, d) in rows.items()}

    @staticmethod
    def write_source(folder, rows, *, skip=(), corrupt=()):
        for name, (origin, data) in rows.items():
            if name not in skip:
                path = folder/origin
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'wrong' if name in corrupt else data)

    def collect_ok(self, script, source, out, rows, *flags):
        result = run_cli(script, *flags, '--source', source, '--out', out)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), f'Verified local packages {len(rows)}')
        self.assertEqual(sorted(p.relative_to(out).as_posix()
                                for p in out.rglob('*') if p.is_file()), sorted(rows))
        for name, (_, data) in rows.items():
            self.assertEqual((out/name).read_bytes(), data)

    def test_real_locks_cli_listing_and_hardware_are_unchanged(self):
        lock_path = SRC/'inputs.json'
        before = lock_path.read_bytes()
        lock = json.loads(before)
        self.assertIn('6.16.7', lock['packages']['kernel.apk']['source'])
        lines = lambda t: [f"{e['sha256']}  {e['source']}" for _, e in sorted(t.items())]
        normal = {n: e for n, e in lock['packages'].items() if n != 'kernel.apk'}
        result = run_cli(SRC/'collect_packages.py')
        self.assertEqual((result.returncode, result.stdout.splitlines(), result.stderr),
                         (0, lines(normal), ''))
        hardware = lock['hardware']['packages']
        self.assertNotIn('kernel.apk', hardware)
        result = run_cli(SRC/'collect_packages.py', '--hardware')
        self.assertEqual((result.returncode, result.stdout.splitlines(), result.stderr),
                         (0, lines(hardware), ''))
        self.assertEqual(lock_path.read_bytes(), before)

    def test_staged_cli_collection_ignores_old_kernel_and_checks_required(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        script, raw = self.stage(root/'case', self.table(NORMAL | OLD), self.table(HARDWARE))
        lock = script.with_name('inputs.json')
        source = root/'source'
        source.mkdir()
        self.write_source(source, NORMAL)
        self.collect_ok(script, source, root/'cache', NORMAL)

        self.write_source(source, OLD, corrupt=('kernel.apk',))
        self.collect_ok(script, source, root/'cache2', NORMAL)
        self.assertEqual(lock.read_bytes(), raw)

        for label, options, error, flags in (
                ('missing', {'skip': ('musl.apk',)}, 'missing ', ()),
                ('wrong', {'corrupt': ('musl.apk',)}, 'wrong SHA-256', ()),
                ('hw-missing', {}, 'missing ', ('--hardware',))):
            bad = root/label
            bad.mkdir()
            self.write_source(bad, NORMAL, **options)
            result = run_cli(script, *flags, '--source', bad, '--out', root/(label+'-out'))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
            self.assertFalse((root/(label+'-out')).exists())
        self.assertEqual(lock.read_bytes(), raw)

        nopin, nopin_raw = self.stage(root/'nopin', self.table(NORMAL), self.table(HARDWARE))
        self.collect_ok(nopin, source, root/'nopin-out', NORMAL)
        self.assertEqual(nopin.with_name('inputs.json').read_bytes(), nopin_raw)

        escape = {'kernel.apk': {'source': '../escape.apk', 'sha256': image.sha(b'x')}}
        with self.assertRaisesRegex(ValueError, 'invalid package path'):
            collect_packages.collect(escape, source, root/'unsafe')
        self.assertFalse((root/'unsafe').exists())

        self.write_source(source, HARDWARE)
        self.collect_ok(script, source, root/'hw-cache', HARDWARE, '--hardware')
        self.assertEqual(lock.read_bytes(), raw)

    def test_corrupt_mirror_copy_blocks_valid_flat_copy(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        script, raw = self.stage(root/'case', self.table(NORMAL), self.table(HARDWARE))
        lock = script.with_name('inputs.json')
        origin, data = NORMAL['musl.apk']
        source, out = root/'source', root/'out'
        self.write_source(source, NORMAL, corrupt=('musl.apk',))
        flat = source/Path(origin).name
        flat.write_bytes(data)

        result = run_cli(script, '--source', source, '--out', out)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('wrong SHA-256', result.stderr)
        self.assertFalse(out.exists())
        self.assertEqual(lock.read_bytes(), raw)

        (source/origin).unlink()
        self.collect_ok(script, source, out, NORMAL)
        self.assertEqual((out/'musl.apk').read_bytes(), data)
        self.assertEqual(lock.read_bytes(), raw)


if __name__ == '__main__':
    unittest.main()
