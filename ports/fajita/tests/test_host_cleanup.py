"""Manual builders, packaged sessions and local commit checks need no phone."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT/'scripts'), str(ROOT/'ports/fajita')]
from shared import host_work
import scratch
from mac import make_app, transcode
from paired_fixture import evidence_directory


class Cleanup(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(evidence_directory())).resolve()
        self.registry = self.root/'.harmattan-tmp'
        self.enterContext(patch.object(host_work, 'REGISTRY', self.registry))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def test_companion_loads_its_own_snapshot_without_checkout_or_pythonpath(self):
        with tempfile.TemporaryDirectory() as tmp:
            resources = Path(tmp).resolve()
            snapshot = make_app.copy_sources(resources)
            probe = """
import pathlib, runpy, sys
root = pathlib.Path(sys.argv[1])
session = runpy.run_path(str(root/'ports/fajita/mac/session.py'))
transcode = runpy.run_path(str(root/'ports/fajita/mac/transcode.py'))
assert session['host_work'] is transcode['host_work']
assert session['host_work'].REGISTRY == root/'.harmattan-tmp'
for module in ('tools.host.newc', 'tools.host.elf', 'core.pr13.retail', 'tools.host.host_resources'):
    assert pathlib.Path(sys.modules[module].__file__).is_relative_to(root), module
"""
            subprocess.run([sys.executable, '-I', '-B', '-c', probe, str(resources)], cwd=snapshot, check=True)

    def test_direct_compilers_preserve_logs_and_products_after_failure(self):
        for kind, expected in [('kernel', {'build.log': 'build.log', 'obj/.config': 'kernel.config',
                                           'bundle/kernel.tar': 'bundle/kernel.tar', 'rmnet.ko': 'rmnet.ko',
                                           'overlay.ko': 'overlay.ko'}),
                               ('mesa', {'install/usr/lib/lib.so': 'install/usr/lib/lib.so',
                                         'build/meson-logs/error.txt': 'meson-logs/error.txt',
                                         'build/.ninja_log': 'ninja.log', 'compiler-rt/lib.a': 'compiler-rt/lib.a'})]:
            out = self.root/kind
            with self.assertRaisesRegex(RuntimeError, 'stop'):
                with host_work.compiler_tree(out, kind, keep=False) as target:
                    for name in (*expected, 'source/archive', 'obj/intermediate.o'):
                        path = target/name
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text(name)
                    raise RuntimeError('stop')
            self.assertFalse(target.exists())
            self.assertEqual({p.relative_to(out).as_posix() for p in out.rglob('*') if p.is_file()},
                             set(expected.values()))
            for src, dest in expected.items():
                self.assertEqual((out/dest).read_text(), src)
            with self.assertRaises(FileExistsError), host_work.compiler_tree(out, kind, keep=False):
                self.fail('existing output reused')
            keep = self.root/(kind+'-keep')
            with host_work.compiler_tree(keep, kind, keep=True) as target:
                self.assertEqual(keep, target)
                target.mkdir()
                (target/'object').touch()
            self.assertTrue((keep/'object').exists())
        self.assertFalse(self.registry.exists())

    def test_active_clock_output_cannot_escape_lease_through_a_link_or_name(self):
        with host_work.session(self.root) as work:
            host_work.require_active(work/'copy.img')
            (work/'link').symlink_to(self.root)
            for bad in (work/'link/escape.img', self.root/(host_work.PREFIX+'b'*32)/'spoof.img'):
                with self.assertRaisesRegex(ValueError, 'active'):
                    host_work.require_active(bad)
        with self.assertRaisesRegex(ValueError, 'active'):
            host_work.require_active(work/'copy.img')

    def test_mac_conversion_releases_intermediates_and_preserves_session_records(self):
        sessions = self.root/'sessions'
        sessions.mkdir(mode=0o700)
        log = sessions/'session.log'
        source = self.root/'one.wav'
        source.write_bytes(b'original')
        log.write_bytes(b'keep')
        config = dict(sessions=str(sessions), lame='encoder')

        def write(command, **kwargs):
            self.assertTrue(command[-1].is_relative_to(sessions))
            command[-1].write_bytes(b'converted')
            if command[0] == 'encoder' and fail:
                raise OSError('failed')

        for fail in (False, True):
            output = io.BytesIO()
            with patch.object(host_work, 'checked', side_effect=write), patch('shutil.disk_usage') as disk:
                disk.return_value.free = (transcode.host_resources.RESERVE+1) << 30
                if fail:
                    with self.assertRaisesRegex(OSError, 'failed'):
                        transcode.convert(config, source, output)
                    self.assertEqual(output.getvalue(), b'')
                else:
                    transcode.convert(config, source, output)
                    self.assertEqual(output.getvalue(), b'converted')
            self.assertEqual(list(sessions.iterdir()), [log])
            self.assertEqual(source.read_bytes(), b'original')
            scratch.main(['check', '--sessions', str(sessions)])

    def test_local_hook_runs_the_gate_and_never_replaces_existing_hooks(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
        with patch.dict(os.environ, env, clear=True):
            subprocess.run(['git', 'init', '--quiet'], cwd=self.root, check=True)
            scripts = self.root/'scripts'
            scripts.mkdir()
            (scripts/'check-public-tree.py').write_text(
                "import sys\nassert sys.argv[1:] == ['--index']\nraise SystemExit(7)\n")
            scratch.install_hook(self.root)
            hook = self.root/'.git/hooks/pre-commit'
            self.assertEqual(subprocess.run([hook], cwd=self.root).returncode, 7)
            hook.write_bytes(b'original')
            with self.assertRaisesRegex(ValueError, 'untouched'):
                scratch.install_hook(self.root)
            self.assertEqual(hook.read_bytes(), b'original')
            subprocess.run(['git', 'config', 'core.hooksPath', 'custom'], cwd=self.root, check=True)
            with self.assertRaisesRegex(ValueError, 'default hooks'):
                scratch.install_hook(self.root)
            self.assertFalse((self.root/'custom').exists())
