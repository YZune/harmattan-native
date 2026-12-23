"""The contributor workflow prepares fresh, private, offline outputs and never boots."""
import contextlib
import io
import os
from pathlib import Path
import sys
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
        self.args = ['--inputs', str(self.tmp/'inputs'), '--tools', str(self.tmp/'tools'),
                     '--out', str(self.tmp/'out')]
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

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

    def test_desktop_is_offline_and_verifies_its_input_and_image(self):
        argv = ['desktop', *self.args, '--kernel', str(self.tmp/'bundle'), '--media', str(self.tmp/'private')]
        with patch.dict(os.environ, {'PANEL_USB_ID': 'HT6'+'A'*10, 'LZO_LIBRARY': 'liblzo2'}, clear=True), \
                patch.object(fajita.dep, 'check'), patch.object(fajita, 'run') as run:
            fajita.main(argv)
        commands = [[str(p) for p in c.args[0]] for c in run.call_args_list]
        packed, = [c for c in commands if any(i.endswith('/build.py') for i in c)]
        self.assertIn('--offline', packed)
        self.assertIn('--panel-usb', packed)
        self.assertIn('--check-shader', commands[-1])
        self.assertIn('--rootfs', commands[-1])
        self.assertTrue(any('bundle-offline' in c for c in commands))
        self.assertFalse(any('--boot' in c or '--fetch' in c or 'fastboot' in c for c in commands))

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
