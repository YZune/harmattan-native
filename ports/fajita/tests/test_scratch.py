"""Disposable host work is separate from evidence, even on failure."""
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[3]/'scripts'
sys.path.insert(0, str(SCRIPTS))
import scratch as cli
from tools.host import host_work as scratch


class Scratch(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.registry = self.root/'.harmattan-tmp'
        self.enterContext(patch.object(scratch, 'REGISTRY', self.registry))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.child = [sys.executable, '-B', '-c']
        self.parent = self.root/'outputs'
        self.parent.mkdir()

    def test_success_failure_and_missing_command_remove_only_scratch(self):
        evidence = self.parent/'boot.img'
        evidence.write_bytes(b'keep')
        before = os.environ.get('TMPDIR')
        for status in (0, 7):
            command = self.child + ["""
import os, pathlib, sys, tempfile
p = pathlib.Path(os.environ['HARMATTAN_SCRATCH'])
assert p == pathlib.Path(tempfile.gettempdir())
assert p.stat().st_mode & 0o077 == 0
(p/'test.img').write_bytes(b'work')
(p/'link').symlink_to(p.parent, target_is_directory=True)
sys.exit(int(sys.argv[1]))
""", str(status)]
            self.assertEqual(cli.main(['run', '--parent', str(self.parent), '--', *command]), status)
            self.assertEqual(list(self.parent.iterdir()), [evidence])
            self.assertEqual(evidence.read_bytes(), b'keep')
        with self.assertRaises(FileNotFoundError):
            cli.main(['run', '--', str(self.root/'absent')])
        self.assertEqual(os.environ.get('TMPDIR'), before)
        scratch.check()

    def test_live_session_cannot_be_collected(self):
        with scratch.session(self.parent) as first:
            (first/'live').touch()
            with scratch.session(self.parent) as second:
                self.assertNotEqual(first, second)
                scratch.check(clean=True)
                self.assertTrue((first/'live').exists())
            self.assertFalse(second.exists())
            self.assertTrue(first.exists())
        self.assertFalse(first.exists())
        scratch.check()

    def abandoned(self, kind='debug'):
        result = subprocess.run(self.child + ["""
import os, sys, pathlib
sys.path.insert(0, sys.argv[1])
import scratch as cli
from tools.host import host_work as scratch
scratch.REGISTRY = pathlib.Path(sys.argv[2])
with scratch.session(pathlib.Path(sys.argv[3]), sys.argv[4]) as work:
    (work/'test.img').touch()
    print(work, flush=True)
    os._exit(15)
""", str(SCRIPTS), str(self.registry), str(self.parent), kind], capture_output=True, text=True)
        self.assertEqual(result.returncode, 15, result.stderr)
        return Path(result.stdout.strip())

    def test_orphan_blocks_check_and_is_collected_at_next_start(self):
        old = self.abandoned()
        with self.assertRaisesRegex(ValueError, 'scratch.py clean'):
            scratch.check()
        self.assertTrue((old/'test.img').is_file())
        with scratch.session(self.parent):
            self.assertFalse(old.exists())
        scratch.check()

    def test_protected_material_blocks_both_normal_and_orphan_cleanup(self):
        for name in ('request.json', 'return.json', 'report.txt', 'frames.json', 'profile.json',
                     'ui-check-requested', 'boot.gpt', 'system_b.img', 'one-use.key', '.harmattan-keep'):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'protected material'):
                with scratch.session(self.parent) as work:
                    (work/'records').mkdir()
                    (work/'records'/name).write_bytes(b'keep')
                    (work/'boot.img').touch()
            with self.assertRaisesRegex(ValueError, 'protected material'):
                scratch.check(clean=True)
            self.assertEqual((work/'records'/name).read_bytes(), b'keep')
            self.assertTrue((work/'boot.img').is_file())
            (work/'records').rename(self.parent/name)
            scratch.check(clean=True)
            self.assertFalse(work.exists())

    def test_only_registered_policies_can_create_work(self):
        with self.assertRaises(ValueError), scratch.session(self.parent, 'unexpected'):
            self.fail('unregistered scratch policy')
        self.assertFalse(self.registry.exists())

    def test_index_gate_is_read_only_and_blocks_abandoned_work(self):
        spec = importlib.util.spec_from_file_location('public_tree', SCRIPTS/'check-public-tree.py')
        checker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(checker)
        (self.root/'.git').mkdir()
        work = self.abandoned()
        with patch.object(checker, 'ROOT', self.root), patch.object(sys, 'argv', ['test', '--index']), \
                patch.object(checker, 'selected') as read, self.assertRaisesRegex(SystemExit, 'scratch.py clean'):
            checker.main()
        read.assert_not_called()
        self.assertTrue((work/'test.img').exists())
        scratch.check(clean=True)
        self.assertFalse(self.registry.exists())

    def test_conflicting_results_block_cleanup_instead_of_overwriting_evidence(self):
        work = self.abandoned('kernel')
        for root, data in ((work, 'new'), (self.parent, 'original')):
            (root/'build').mkdir()
            (root/'build/build.log').write_text(data)
        with self.assertRaisesRegex(ValueError, 'replace'):
            scratch.check(clean=True)
        self.assertEqual((self.parent/'build/build.log').read_text(), 'original')
        self.assertEqual((work/'build/build.log').read_text(), 'new')

    def test_active_process_group_protects_scratch_after_supervisor_exit(self):
        work = self.abandoned()
        record, = self.registry.iterdir()
        with subprocess.Popen(self.child+['import time; time.sleep(30)'], start_new_session=True) as worker:
            try:
                with record.open('r+b') as data:
                    data.write(f'{worker.pid:012d}'.encode())
                scratch.check(clean=True)
                self.assertTrue(work.is_dir())
            finally:
                worker.terminate()
        scratch.check(clean=True)
        self.assertFalse(work.exists())

    def test_no_cleanup_through_a_mount(self):
        work = self.abandoned()
        (work/'mounted').mkdir()
        with patch('os.path.ismount', side_effect=lambda path: Path(path).name == 'mounted'), \
                self.assertRaisesRegex(ValueError, 'mount'):
            scratch.check(clean=True)
        self.assertTrue((work/'test.img').exists())
        scratch.check(clean=True)

    def test_orphaned_kernel_saves_diagnostics_before_removal(self):
        old = self.abandoned('kernel')
        (old/'build/obj').mkdir(parents=True)
        (old/'build/obj/.config').write_bytes(b'config')
        (old/'build/build.log').write_bytes(b'failure')
        (old/'build/overlay.ko').write_bytes(b'module')
        scratch.check(clean=True)
        scratch.check(clean=True)
        self.assertFalse(old.exists())
        self.assertEqual((self.parent/'build/build.log').read_bytes(), b'failure')
        self.assertEqual((self.parent/'build/kernel.config').read_bytes(), b'config')
        self.assertEqual((self.parent/'build/overlay.ko').read_bytes(), b'module')

    def test_tool_products_retain_their_paths_and_logs_without_the_source_trees(self):
        with scratch.session(self.parent, 'tools') as work:
            for name in ('glslang-build/StandAlone/glslangValidator', 'glslang-build/CMakeFiles/CMakeConfigureLog.yaml'):
                (work/name).parent.mkdir(parents=True)
                (work/name).write_text('saved')
            (work/'archives').mkdir()
        self.assertFalse(work.exists())
        self.assertTrue((self.parent/'glslang-build/StandAlone/glslangValidator').exists())
        self.assertTrue((self.parent/'glslang-build/CMakeFiles/CMakeConfigureLog.yaml').exists())
        self.assertFalse((self.parent/'archives').exists())

    def test_outer_teardown_waits_for_failed_nested_cleanup(self):
        with self.assertRaisesRegex(ValueError, 'nested'):
            with scratch.session(self.parent) as outer:
                with patch('shutil.rmtree', side_effect=OSError('busy')), self.assertRaises(OSError):
                    with scratch.session(outer) as inner:
                        (inner/'data').touch()
        self.assertTrue((inner/'data').exists())
        scratch.check(clean=True)
        self.assertFalse(outer.exists())

    def test_replaced_directory_and_bad_records_are_never_followed(self):
        old = self.abandoned()
        moved = old.rename(self.root/'moved')
        for link in (True, False):
            if link:
                old.symlink_to(moved, target_is_directory=True)
            else:
                old.mkdir(mode=0o700)
            with self.assertRaises(ValueError):
                scratch.check(clean=True)
            self.assertTrue((moved/'test.img').exists())
            old.unlink() if link else old.rmdir()
        moved.rename(old)
        scratch.check(clean=True)
        self.registry.mkdir(mode=0o700, exist_ok=True)
        bad = self.registry/'unexpected'
        bad.write_text('do not delete')
        with self.assertRaises(ValueError):
            scratch.check(clean=True)
        self.assertTrue(bad.is_file())

    def test_cleanup_failure_is_visible_and_retryable(self):
        with patch('shutil.rmtree', side_effect=OSError('busy')), self.assertRaises(OSError):
            with scratch.session(self.parent) as work:
                (work/'temp').touch()
        with self.assertRaises(ValueError):
            scratch.check()
        scratch.check(clean=True)
        self.assertFalse(work.exists())

    def test_term_during_python_extraction_still_releases_work(self):
        result = subprocess.run(self.child + ["""
import os, sys, pathlib, signal
sys.path.insert(0, sys.argv[1])
import scratch as cli
from tools.host import host_work as scratch
scratch.REGISTRY = pathlib.Path(sys.argv[2])
with scratch.session(pathlib.Path(sys.argv[3])) as work:
    (work/'archive').touch()
    os.kill(os.getpid(), signal.SIGTERM)
""", str(SCRIPTS), str(self.registry), str(self.parent)])
        self.assertEqual(result.returncode, 128 + signal.SIGTERM)
        self.assertFalse(self.registry.exists())
        self.assertFalse(list(self.parent.iterdir()))

    def test_termination_reaches_the_child_and_reclaims_the_directory(self):
        command = self.child + ["""
import os, time
print(os.environ['HARMATTAN_SCRATCH'], flush=True)
time.sleep(30)
"""]
        wrapper = self.child + ["""
import pathlib, sys
sys.path.insert(0, sys.argv[1])
import scratch as cli
from tools.host import host_work as scratch
scratch.REGISTRY = pathlib.Path(sys.argv[2])
sys.exit(cli.main(['run','--',*sys.argv[3:]]))
""", str(SCRIPTS), str(self.registry), *command]
        with subprocess.Popen(wrapper, stdout=subprocess.PIPE, text=True) as process:
            line = process.stdout.readline().strip()
            self.assertTrue(line)
            work = Path(line)
            self.assertTrue(work.is_dir())
            process.terminate()
            self.assertEqual(process.wait(timeout=8), 128 + signal.SIGTERM)
        self.assertFalse(work.exists())
        scratch.check()
