"""The public inventory lists locked filenames without reading private inputs."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]


def cli(*args):
    return subprocess.run([sys.executable, '-B', ROOT/'scripts/inputs.py', *args],
                          capture_output=True, text=True, cwd=ROOT)


class InputInventory(unittest.TestCase):
    def test_check_is_read_only_and_reports_every_problem_without_local_paths(self):
        board = ROOT/'ports/fajita/kernel739'
        result = cli('board', '--check', board)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('39/39', result.stdout)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder/'fajita.config').write_bytes(b'changed')
            (folder/'fajita_vibra.c').write_bytes((board/'fajita_vibra.c').read_bytes())
            result = cli('board', '--check', tmp)
            self.assertEqual(result.returncode, 1)
            self.assertIn('1/39', result.stdout)
            self.assertIn('wrong SHA-256: board/fajita.config', result.stderr)
            self.assertIn('missing: board/tfa98xx/tfa98xx.c', result.stderr)
            self.assertNotIn(tmp, result.stdout + result.stderr)
            self.assertEqual((folder/'fajita.config').read_bytes(), b'changed')
            self.assertEqual(len(list(folder.iterdir())), 2)
            self.assertEqual(cli('--check', tmp).returncode, 2)

    def test_list_names_across_locks_and_distinguish_kernel_flavours(self):
        result = cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = [line.split('  ', 1) for line in result.stdout.splitlines()]
        files = {name: digest for digest, name in rows}
        self.assertEqual(len(files), len(rows))
        for name in ('guest/Qt_SDK_Win_offline_v1_1_2_en.exe', 'kernel/patch-7.3.7-8.xz',
                     'board/fajita.config', 'board/fajita_vibra.c', 'mesa/mesa-25.2.7.tar.xz',
                     'xorg/pixman-version.h', 'decoder/libxvidcore4_1.3.2-9_armel.deb',
                     'base/alpine/v3.23/main/aarch64/musl-1.2.5-r24.apk',
                     'hardware/alpine/v3.23/main/aarch64/busybox-1.37.0-r31.apk'):
            self.assertRegex(files[name], r'^[0-9a-f]{64}$')
        self.assertNotIn('linux-postmarketos-qcom-sdm845-6.16.7', result.stdout)
        self.assertEqual(len({files[f'bundle-{mode}/kernel.tar']
                              for mode in ('offline', 'daily', 'diagnostic')}), 3)
        self.assertEqual(sum(s.startswith('board/') for s in files), 39)
