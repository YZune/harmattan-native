"""The contributor workflow prepares fresh, private, offline outputs and never boots."""
import contextlib
import io
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT/'scripts'))
import fajita
import doctor


class Workflow(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(fajita.scratch, 'REGISTRY', self.tmp/'.harmattan-tmp'))
        self.args = ['--inputs', str(self.tmp/'inputs'), '--tools', str(self.tmp/'tools'),
                     '--out', str(self.tmp/'out')]
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(patch('shutil.disk_usage')).return_value.free = 32 << 30

    def test_host_archives_are_pinned_and_use_upstream_names(self):
        for host, suffix in [(('Darwin', 'arm64'), 'macOS-ARM64'), (('Linux', 'aarch64'), 'Linux-ARM64'),
                             (('Linux', 'x86_64'), 'Linux-X64')]:
            rows = fajita.tool_sources(host, shaders=True)
            self.assertEqual(len(rows), 3)
            self.assertIn('LLVM-22.1.8-'+suffix+'.tar.xz', rows[0].url)
            self.assertIn('make-4.4.1.tar.gz', rows[1].url)
            self.assertTrue(all(r.url.startswith('https://') and len(r.digest) == 64 for r in rows))
        with self.assertRaisesRegex(ValueError, 'host'):
            fajita.tool_sources(('Darwin', 'x86_64'), shaders=False)

    def test_parser_preflight_needs_the_mesa_grammar_directive(self):
        with patch.object(doctor, 'output', return_value=None) as probe:
            self.assertFalse(doctor.mesa_parser())
        self.assertIn('%code requires', probe.call_args.kwargs['source'])

    def test_tool_plan_is_public_and_offline(self):
        with patch.object(fajita.platform, 'system', return_value='Linux'), \
                patch.object(fajita.platform, 'machine', return_value='aarch64'), \
                patch.object(fajita.dep, 'download') as network, contextlib.redirect_stdout(io.StringIO()) as out:
            fajita.main(['tools', '--shaders'])
            network.assert_not_called()
        self.assertIn('https://github.com/llvm/llvm-project/', out.getvalue())
        self.assertIn('glslang-11.0.0.tar.gz', out.getvalue())
        self.assertIn('make-4.4.1.tar.gz', out.getvalue())

    def test_tools_install_only_the_build_subset_and_leave_source_archives_untouched(self):
        import hashlib
        expected = ['bin/clang-22', 'bin/lld', 'bin/llvm-ar', 'bin/llvm-link', 'lib/libLLVM.so.22',
                    'lib/clang/22/include/arm_neon.h', 'LICENSE.TXT']
        other = ['bin/clangd', 'bin/lldb', 'bin/opt', 'lib/libLLVMCore.a', 'include/llvm/ADT/ArrayRef.h']
        compiler = self.tmp/'llvm-test.tar.xz'
        with tarfile.open(compiler, 'x:xz') as tar:
            for name in expected + other:
                tar.addfile(tarfile.TarInfo('llvm-test/'+name))
            alias = tarfile.TarInfo('llvm-test/bin/clang')
            alias.type, alias.linkname = tarfile.SYMTYPE, 'clang-22'
            tar.addfile(alias)
        source = fajita.dep.Source('tools/llvm-test.tar.xz', 'llvm/llvm-test.tar.xz',
                                   hashlib.sha256(compiler.read_bytes()).hexdigest(), 'TOOLCHAIN_INPUTS')
        out = self.tmp/'new'
        with patch.object(fajita, 'tool_sources', return_value=[source]), patch.object(fajita, 'run'), \
                patch.object(fajita.cross, 'check_tools'), patch.dict(os.environ, TOOLCHAIN_INPUTS=str(self.tmp)):
            fajita.main(['tools', '--out', str(out)])
        self.assertTrue((out/'llvm/bin/clang').is_file())
        self.assertTrue(all((out/'llvm'/s).is_file() for s in expected))
        self.assertFalse(any((out/'llvm'/s).exists() for s in other))
        self.assertFalse((out/'archives').exists())
        self.assertEqual(hashlib.sha256(compiler.read_bytes()).hexdigest(), source.digest)

    @patch('fajita.platform.machine', return_value='aarch64')
    @patch('fajita.platform.system', return_value='Linux')
    def test_host_tools_default_to_offline_and_never_overwrite(self, system, machine):
        out = self.tmp/'tools'
        with patch.dict(os.environ, {}, clear=True), patch.object(fajita.dep, 'download') as network:
            with self.assertRaisesRegex(ValueError, 'missing'):
                fajita.main(['tools', '--out', str(out)])
            network.assert_not_called()
            out.mkdir(exist_ok=True)
            with self.assertRaisesRegex(ValueError, 'fresh'):
                fajita.main(['tools', '--out', str(out)])

    def test_kernel_needs_no_media_and_does_not_accept_an_unverified_bundle(self):
        with patch.object(fajita.dep, 'check') as verify, patch.object(fajita, 'run') as run:
            fajita.main(['kernel', *self.args, '--jobs', '2'])
        self.assertEqual(verify.call_count, 1)
        commands = [str(c.args[0]) for c in run.call_args_list]
        self.assertTrue(any('build_linux739.py' in s for s in commands))
        self.assertTrue(any('bundle-offline' in s for s in commands))
        self.assertFalse(any('rootfs.py' in s or 'paired_boot' in s for s in commands))

    def test_small_host_selects_one_worker_and_the_plan_writes_nothing(self):
        from tools.host.host_resources import Host
        with patch('tools.host.host_resources.detect', return_value=Host(16, 4 << 30)), \
                patch.object(fajita.dep, 'check'), patch.object(fajita, 'run') as run:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                fajita.main(['plan', '--out', str(self.tmp/'workspace')])
            self.assertIn('jobs: 1', out.getvalue())
            self.assertIn('GiB', out.getvalue())
            self.assertFalse(list(self.tmp.iterdir()))
            run.assert_not_called()
            fajita.main(['kernel', *self.args])
            command = next(c.args[0] for c in run.call_args_list if '--jobs' in c.args[0])
            self.assertEqual(command[command.index('--jobs')+1], '1')

    def test_plan_reports_cache_volume_and_rejects_nested_cache_before_creating_anything(self):
        target = self.tmp/'out'
        with contextlib.redirect_stdout(io.StringIO()) as result:
            fajita.main(['plan', '--out', str(target), '--cache', str(self.tmp/'cache')])
        self.assertIn('same volume', result.getvalue())
        with self.assertRaisesRegex(ValueError, 'outside'):
            fajita.main(['tools', '--out', str(target), '--cache', str(target/'archives')])
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_low_disk_stops_before_output_workers_or_downloads(self):
        cache = str(self.tmp/'cache')
        for argv in (['kernel', *self.args], ['tools', '--out', str(self.tmp/'out'), '--cache', cache, '--fetch'],
                     ['prepare', 'offline', '--out', str(self.tmp/'out'), '--cache', cache, '--fetch']):
            with self.subTest(command=argv[0]), patch('shutil.disk_usage') as disk, \
                    patch.object(fajita, 'run') as worker, patch.object(fajita.dep, 'download') as network, \
                    patch.object(fajita.dep, 'check'), contextlib.redirect_stderr(io.StringIO()) as errors:
                disk.return_value.free = 512 << 20
                with self.assertRaises((SystemExit, ValueError)) as stopped:
                    fajita.main(argv)
                self.assertIn('GiB', str(stopped.exception) + errors.getvalue())
                self.assertFalse(list(self.tmp.iterdir()))
                worker.assert_not_called()
                network.assert_not_called()

    def test_desktop_is_offline_and_verifies_its_input_and_image(self):
        argv = ['desktop', *self.args, '--kernel', str(self.tmp/'bundle'), '--media', str(self.tmp/'private')]
        with patch.dict(os.environ, {'PANEL_USB_ID': 'HT6'+'A'*10, 'LZO_LIBRARY': 'liblzo2'}, clear=True), \
                patch.object(fajita.dep, 'check'), patch.object(fajita, 'run') as run:
            fajita.main(argv)
        commands = [[str(p) for p in c.args[0]] for c in run.call_args_list]
        packed, = [c for c in commands if any(i.endswith('/build.py') for i in c)]
        self.assertIn('--offline', packed)
        self.assertIn('--pr13-overlay', packed)
        self.assertIn('--panel-usb', packed)
        self.assertIn('--check-shader', commands[-1])
        self.assertIn('--rootfs', commands[-1])
        self.assertTrue(any('bundle-offline' in c for c in commands))
        self.assertFalse(any('--boot' in c or '--fetch' in c or 'fastboot' in c for c in commands))

    def test_kernel_keeps_diagnostics_and_removes_temporary_trees_even_on_failure(self):
        for mode in ('normal', 'keep', 'failed'):
            out = self.tmp/mode
            work = out/'build'
            def simulate(command, env, log, **kwargs):
                if '--jobs' in command:
                    staged = command[command.index('--out')+1]
                    self.assertIn('--bluetooth', command)
                    self.assertIn('--overlay', command)
                    for name in ('linux', 'obj', 'bundle', 'bluetooth'):
                        (staged/name).mkdir(parents=True)
                    (staged/'build.log').write_text('log')
                    (staged/'overlay.ko').write_bytes(b'export')
                    (staged/'obj/.config').write_text('config')
                    (Path(env['TMPDIR'])/'transient').touch()
                if 'bundle-offline' in command and mode == 'failed':
                    raise ValueError('bad bundle')

            with patch.object(fajita.dep, 'check'), patch.object(fajita, 'run', side_effect=simulate):
                cmd = ['kernel', *self.args[:-1], str(out)]
                if mode == 'failed':
                    with self.assertRaisesRegex(ValueError, 'bad bundle'):
                        fajita.main(cmd)
                else:
                    fajita.main(cmd + (['--keep-work'] if mode == 'keep' else []))
            self.assertTrue((work/'bluetooth').is_dir())
            self.assertEqual((work/'overlay.ko').read_bytes(), b'export')
            self.assertTrue((work/'bundle').is_dir() and (work/'build.log').exists())
            for name in ('linux', 'obj'):
                self.assertEqual((work/name).exists(), mode == 'keep')
            config = work/('obj/.config' if mode == 'keep' else 'kernel.config')
            self.assertEqual(config.read_text(), 'config')
            self.assertFalse(list(out.glob('.harmattan-work-*')))

    def test_local_mesa_work_is_trimmed_after_verification_but_reused_mesa_is_untouched(self):
        from freedreno import MESA
        own = self.tmp/'out/mesa'
        def simulate(command, env, log, **kwargs):
            if log.name == 'mesa.log':
                staged = command[command.index('--out')+1]
                for name in (MESA, 'build/meson-logs', 'install', 'sysroot', 'compiler-rt'):
                    (staged/name).mkdir(parents=True)
                (staged/'build/meson-logs/meson-log.txt').write_text('log')
            if log.name == 'verify.log':
                self.assertTrue((Path(env['TMPDIR'])/'mesa'/MESA).is_dir() or (own/MESA).is_dir())

        argv = ['desktop', *self.args, '--kernel', str(self.tmp/'bundle'), '--media', str(self.tmp/'private')]
        with patch.dict(os.environ, PANEL_USB_ID='HT6'+'A'*10, LZO_LIBRARY='liblzo2'), \
                patch.object(fajita.dep, 'check'), patch.object(fajita, 'run', side_effect=simulate):
            fajita.main(argv)
            self.assertFalse(any((own/name).exists() for name in (MESA, 'sysroot', 'build')))
            self.assertTrue((own/'meson-logs/meson-log.txt').exists())
            self.assertTrue((own/'install').is_dir() and (own/'compiler-rt').is_dir())
            (own/MESA).mkdir()
            argv[argv.index(str(self.tmp/'out'))] = str(self.tmp/'next')
            fajita.main([*argv, '--mesa', str(own)])
            self.assertTrue((own/MESA).is_dir())

    def test_recheck_keeps_the_existing_build_unchanged(self):
        folder = self.tmp/'existing'
        folder.mkdir()
        with patch.object(fajita, 'run') as run:
            fajita.main(['verify', str(folder)])
        command, _, log = run.call_args.args
        self.assertIn(folder/'desktop', command)
        self.assertIn(folder/'retail/retail-rootfs.ext4', command)
        self.assertIn('--check-shader', command)
        self.assertFalse(log.is_relative_to(folder))
        self.assertEqual(list(folder.iterdir()), [])

    def test_repeat_build_uses_the_same_checked_rootfs_and_mesa_without_copying(self):
        import hashlib
        import original_media
        first, out = self.tmp/'previous', self.tmp/'out'
        rootfs = first/'retail/retail-rootfs.ext4'
        rootfs.parent.mkdir(parents=True)
        rootfs.write_bytes(b'original')
        pin = {'bytes': 8, 'sha256': hashlib.sha256(b'original').hexdigest()}
        argv = ['desktop', *self.args, '--kernel', str(self.tmp/'kernel'), '--media', str(self.tmp/'private'),
                '--reuse-from', str(first)]
        with patch.dict(os.environ, PANEL_USB_ID='HT6'+'A'*10), patch.object(fajita.dep, 'check'), \
                patch.object(fajita, 'run') as run, patch.dict(original_media.MEDIA, retail_rootfs=pin), \
                patch('shutil.disk_usage') as disk:
            disk.return_value.free = (fajita.resources.RESERVE+fajita.resources.REPEAT) << 30
            fajita.main(argv)
            fajita.main(['verify', str(out), '--reuse-from', str(first)])
            commands = [[str(p) for p in c.args[0]] for c in run.call_args_list]
            self.assertFalse(any(s.endswith(('/rootfs.py', '/freedreno.py')) for c in commands for s in c))
            self.assertEqual(sum(str(rootfs) in c for c in commands), 3)
            self.assertTrue(any(str(first/'mesa/install/usr') in c for c in commands))
            self.assertTrue(any('guest' in c for c in commands))
            self.assertTrue(any('--sdk-exe' in c for c in commands))
            self.assertFalse((out/'retail').exists())
            self.assertEqual(rootfs.read_bytes(), b'original')
            rootfs.write_bytes(b'mismatch')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                fajita.main([str(self.tmp/'different') if v == str(out) else v for v in argv])
            self.assertFalse((self.tmp/'different').exists())

    def test_repeat_checks_the_complete_headers_before_compilation(self):
        import original_media
        first = self.tmp/'complete'
        headers = first/'headers'
        headers.mkdir(parents=True)
        argv = ['desktop', *self.args, '--kernel', str(self.tmp/'bundle'), '--media', str(self.tmp/'private'),
                '--reuse-from', str(first)]
        with patch.dict(os.environ, PANEL_USB_ID='HT6'+'A'*10), patch.object(fajita.dep, 'check'), \
                patch.object(original_media, 'verify'), patch.object(fajita, 'run') as run:
            fajita.main(argv)
        commands = [c.args[0] for c in run.call_args_list]
        self.assertFalse(any('--sdk-exe' in c for c in commands))
        check, = [c for c in commands if c[-2:] == ['--check', headers]]
        build, = [c for c in commands if '--power-context' in c]
        self.assertLess(commands.index(check), commands.index(build))
        self.assertEqual(build.count(headers), 2)
        self.assertFalse((self.tmp/'out/headers').exists())

    def test_invalid_panel_id_stops_before_output_and_stays_private(self):
        with patch.dict(os.environ, PANEL_USB_ID='private-value'), patch.object(fajita, 'run') as run:
            with self.assertRaisesRegex(ValueError, 'PANEL_USB_ID') as stopped:
                fajita.main(['desktop', *self.args, '--kernel', str(self.tmp/'bundle'),
                             '--media', str(self.tmp/'private')])
            self.assertNotIn('private-value', str(stopped.exception))
            self.assertFalse((self.tmp/'out').exists())
            run.assert_not_called()

    def test_subprocess_diagnostics_stay_in_the_private_workspace(self):
        log = self.tmp/'build.log'
        args = [sys.executable, '-c', 'import sys; print("private-value"); sys.exit(5)']
        with self.assertRaisesRegex(ValueError, 'build.log') as stopped:
            fajita.run(args, os.environ.copy(), log)
        self.assertNotIn('private-value', str(stopped.exception))
        self.assertIn('private-value', log.read_text())
        self.assertEqual(log.stat().st_mode & 0o077, 0)
