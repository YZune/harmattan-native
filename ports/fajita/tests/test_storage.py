"""Exercise the local storage gate with real files and process locks, without a phone."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT/'scripts'))
import scratch
from tools.host import artifacts, host_resources as resources, host_work


class Storage(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(host_work, 'REGISTRY', self.root/'.harmattan-tmp'))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.base = self.root/'artifacts'
        self.disk = self.enterContext(patch('shutil.disk_usage')).return_value
        self.disk.free = 64 << 30

    def write(self, name, size=16384):
        path = self.base/name
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.write_bytes(b'x'*size)
        return path

    def test_index_gate_catches_fixed_paths_and_growth_inside_an_old_batch(self):
        spec = importlib.util.spec_from_file_location('checker', ROOT/'scripts/check-public-tree.py')
        checker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(checker)
        (self.root/'.git').mkdir()
        self.enterContext(patch.object(checker, 'ROOT', self.root))
        self.enterContext(patch.object(sys, 'argv', ['test', '--index']))
        read = self.enterContext(patch.object(checker, 'selected'))
        self.enterContext(patch.object(artifacts, 'LARGE', 16384))
        old = self.write('voice/first/hardware.gz')
        with self.assertRaisesRegex(SystemExit, 'unregistered'):
            checker.main()
        read.assert_not_called()
        self.assertFalse(artifacts.state().exists())
        with self.assertRaisesRegex(ValueError, 'reason'):
            scratch.main(['retain', str(self.base), '--reason', '   '])
        scratch.main(['retain', str(self.base), '--reason', 'Retain original device evidence'])
        scratch.main(['check'])
        catalog = artifacts.state()/artifacts.CATALOG
        self.assertEqual(catalog.stat().st_mode & 0o777, 0o600)
        before = catalog.read_bytes()
        new = self.write('voice/second/boot.img', 8192)
        self.write('voice/third/hardware.gz', 8192)
        with self.assertRaisesRegex(SystemExit, 'voice'):
            checker.main()
        scratch.main(['clean'])
        self.assertEqual(catalog.read_bytes(), before)
        self.assertTrue(old.exists() and new.exists())
        with self.assertRaisesRegex(ValueError, 'already recorded'):
            artifacts.retain(self.base, 'Try to reset all directories')
        artifacts.retain(self.base/'voice', 'Keep second and third runs for comparison')
        scratch.check()
        self.write('voice/first/new.img')
        with self.assertRaisesRegex(ValueError, 'voice'):
            scratch.check()
        artifacts.retain(old.parent, 'Keep new evidence')
        scratch.check()
        self.write('legacy-fixed/build.img')
        with self.assertRaisesRegex(ValueError, 'legacy-fixed'):
            scratch.check()

    def test_accounting_ignores_links_to_other_trees_and_counts_sealed_files_once(self):
        path = self.write('run/boot.img')
        store = self.base/'.harmattan-images'
        store.mkdir()
        (store/'object').hardlink_to(path)
        (self.base/'loop').symlink_to(self.root)
        other = self.root/'elsewhere'
        other.mkdir()
        (other/'private').write_bytes(b'other')
        (self.base/'alias').symlink_to(other)
        rows = artifacts.inventory()
        self.assertEqual(artifacts.used(rows), path.stat().st_blocks*512)
        self.assertEqual(set(rows), {'artifacts/run'})
        for bad in (other, self.base/'alias', self.root):
            with self.assertRaises(ValueError):
                artifacts.retain(bad, 'outside tree')
        self.assertFalse(artifacts.state().exists())

    def test_legacy_entries_and_local_history_are_migrated_once_without_renaming_evidence(self):
        self.enterContext(patch.object(artifacts, 'LARGE', 4096))
        self.enterContext(patch.object(artifacts, 'GIB', 1024))
        old = self.write('case/first')
        row = artifacts.inventory(base=self.base)['case']
        catalog = artifacts.state(create=True)/artifacts.CATALOG
        catalog.write_text(json.dumps(dict(limit_gib=64, entries={'case': row+['existing evidence']})))
        catalog.chmod(0o600)
        local = self.root/'local'
        new = self.write(local/'case/first')
        with self.assertRaisesRegex(ValueError, 'batch budget'):
            scratch.check()
        artifacts.retain(local, 'Historical runs')
        self.assertEqual(artifacts.read_catalog().entries['artifacts/case'], row+['existing evidence'])
        scratch.check()
        with self.assertRaisesRegex(ValueError, 'already recorded'):
            artifacts.retain(local, 'Second bulk exemption')
        self.write(local/'case/second', 4096)
        artifacts.retain(local/'case', 'Failed replay')
        with self.assertRaisesRegex(ValueError, 'batch budget'):
            scratch.check()
        self.assertTrue(new.exists() and old.exists())

    def test_local_growth_cannot_hide_behind_the_shared_image_store(self):
        self.enterContext(patch.object(artifacts, 'LARGE', 4096))
        obj = self.write('.harmattan-images/pack')
        run = self.root/'local'/'task'/'try1'
        run.mkdir(parents=True)
        (run/'hardware.gz').hardlink_to(obj)
        self.assertEqual(set(artifacts.inventory()), {'local/task/try1'})
        with self.assertRaisesRegex(ValueError, 'local/task'):
            scratch.check()
        artifacts.retain(run, 'Hardware run')
        scratch.check()
        (self.base/'task').mkdir()
        (self.base/'task'/'hardware.gz').hardlink_to(obj)
        self.assertEqual(artifacts.used(artifacts.inventory()), obj.stat().st_blocks*512)
        self.write(run/'new/child')
        with self.assertRaisesRegex(ValueError, 'local/task'):
            scratch.check()

    def test_admission_combines_both_roots_and_parallel_attempts_of_one_task(self):
        local = self.root/'local'
        self.write(local/'task/history')
        artifacts.retain(local, 'Retain failure evidence', limit_gib=16)
        with resources.reserve_space(self.base/'another', 10):
            with self.assertRaisesRegex(ValueError, 'artifacts budget'):
                resources.check_space(local/'task/next', 6)
        with resources.reserve_space(local/'task/first', 10, retained=8) as env:
            with patch.dict(os.environ, env):
                resources.check_space(local/'task/first/nested', 8)
            resources.check_space(local/'different/next', 4)
            with self.assertRaisesRegex(ValueError, 'batch budget'):
                resources.check_space(local/'task/retry', 4)
            resources.check_space(local/'task/retry', 3)
        with self.assertRaisesRegex(ValueError, 'artifacts budget'):
            with resources.reserve_space(self.root/'outside', 16, store=local/'store'):
                self.fail('external image store bypassed quota')
        self.assertFalse((local/'task/first').exists())

    def test_active_scratch_exemption_requires_a_real_lease(self):
        self.base.mkdir()
        with patch.object(artifacts, 'LARGE', 1), host_work.session(self.base) as work:
            (work/'disk').write_bytes(b'temporary')
            scratch.check()
            with self.assertRaisesRegex(ValueError, 'finish managed'):
                artifacts.retain(self.base, 'cannot include temporary work')
            self.write(host_work.PREFIX+'a'*32+'/disk')
            with self.assertRaisesRegex(ValueError, 'unregistered'):
                scratch.check()

    def test_quota_applies_even_to_registered_data_and_shared_store(self):
        self.write('run/boot.img')
        artifacts.retain(self.base, 'Accepted test', limit_gib=1)
        with self.assertRaisesRegex(ValueError, 'artifacts budget'):
            resources.check_space(self.base/'next', 1)
        with self.assertRaisesRegex(ValueError, 'artifacts budget'):
            with resources.reserve_space(self.root/'external', 1, store=self.base/'objects'):
                self.fail('external output bypassed the store budget')
        with self.assertRaisesRegex(ValueError, 'artifacts budget'):
            resources.check_space(self.root/'external', 1, self.base/'cache', 1)
        self.assertFalse((self.base/'next').exists())
        with resources.reserve_space(self.base/'first', 0.75):
            with self.assertRaisesRegex(ValueError, 'artifacts budget'):
                resources.check_space(self.base/'second', 0.25)
        with resources.reserve_space(self.base/'second', 0.25):
            pass
        with patch.object(artifacts, 'GIB', 8192), self.assertRaisesRegex(ValueError, 'artifacts budget'):
            scratch.check()

    def test_only_a_prepaid_serial_child_can_skip_scanning_unrelated_history(self):
        batch = self.root/'local/task/runs'
        with resources.reserve_space(batch, 6, retained=4) as env, patch.dict(os.environ, env):
            self.write(batch/'first/boot.img')
            with patch.object(artifacts, 'inventory', wraps=artifacts.inventory) as scan:
                resources.check_space(batch/'second', 1)
                self.assertEqual(scan.call_count, 1)
                self.assertEqual(scan.call_args.kwargs['base'], batch)
                resources.check_space(batch/'large', 4)
                self.assertNotIn('base', scan.call_args.kwargs)
            self.disk.free = (resources.RESERVE+4) << 30
            with self.assertRaisesRegex(ValueError, 'low space'):
                resources.check_space(batch/'second', 1)
            self.disk.free = 64 << 30
            artifacts.retain(self.write('separate/boot.img').parent, 'New cap', limit_gib=3)
            with self.assertRaisesRegex(ValueError, 'artifacts budget'):
                resources.check_space(batch/'second', 1)

    def test_overrun_stops_next_build_before_another_ticket_and_keeps_the_failure(self):
        batch = self.root/'local/task/runs'
        with resources.reserve_space(batch, 1, retained=4096/resources.GIB) as env, patch.dict(os.environ, env):
            old = self.write(batch/'first/boot.img')
            with self.assertRaisesRegex(ValueError, 'batch retention'):
                resources.check_space(batch/'second', 0.5)
            self.assertTrue(old.exists())
            self.assertFalse((batch/'second').exists())

    def test_nested_supervisors_and_concurrent_siblings_share_only_the_covered_estimate(self):
        self.disk.free = (resources.RESERVE+3) << 30
        out = self.base/'batch'
        with resources.reserve_space(out, 3) as env, patch.dict(os.environ, env):
            with resources.reserve_space(out/'one', 1, out/'cache', 1):
                resources.check_space(out/'two', 1)
                with self.assertRaisesRegex(ValueError, 'low space'):
                    resources.check_space(out/'three', 1.25)
                with self.assertRaisesRegex(ValueError, 'low space'):
                    resources.check_space(self.base/'unrelated', 0.5)
        with patch.dict(os.environ, env), self.assertRaisesRegex(ValueError, 'low space'):
            resources.check_space(out/'stale', 4)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_free_space_and_quota_credit_only_new_output_bytes(self):
        self.write('old/base')
        artifacts.retain(self.base, 'Kept before this batch', limit_gib=2)
        old = artifacts.used(artifacts.inventory())
        out = self.base/'new'
        capacity = 2 - old/resources.GIB
        with resources.reserve_space(out, capacity) as env, patch.dict(os.environ, env):
            current = self.write('new/first/result')
            self.disk.free = (resources.RESERVE+2)*resources.GIB - old - current.stat().st_blocks*512
            resources.check_space(out/'second', 1)
            with self.assertRaisesRegex(ValueError, 'low space'):
                resources.check_space(self.base/'outside', 0.01)

    def test_supervised_desktop_reuses_reserved_bytes_on_a_tight_external_volume(self):
        self.disk.free = (resources.RESERVE+6) << 30
        out = self.root/'extracted'/'desktop'
        with resources.reserve_space(out, 6) as env, patch.dict(os.environ, env):
            out.mkdir(parents=True)
            built = out/'retail'
            built.write_bytes(b'x'*16384)
            self.disk.free -= built.stat().st_blocks*512
            resources.check_space(out/'mesa', 1)
            with self.assertRaisesRegex(ValueError, 'low space'):
                resources.check_space(self.root/'other', 0.5)

    def test_clean_keeps_live_reservations_and_the_catalog(self):
        self.write('kept/base')
        artifacts.retain(self.base, 'Keep one build')
        catalog = artifacts.state()/artifacts.CATALOG
        old = catalog.read_bytes()
        with resources.reserve_space(self.root/'live', 1) as env:
            stale = artifacts.state()/('space-'+'f'*32)
            stale.touch(mode=0o600)
            scratch.main(['clean'])
            self.assertFalse(stale.exists())
            self.assertTrue((artifacts.state()/env[resources.PARENT]).is_file())
        self.assertEqual(catalog.read_bytes(), old)

    def test_separate_volume_cache_reservation_does_not_charge_the_output_twice(self):
        from types import SimpleNamespace
        out, cache = self.root/'out', self.root/'cache'

        def mock_volume(path):
            device = 2 if path == cache else 1
            return SimpleNamespace(stat=lambda: SimpleNamespace(st_dev=device))

        self.disk.free = (resources.RESERVE+2) << 30
        with patch.object(resources, 'volume', side_effect=mock_volume), resources.reserve_space(out, 1, cache, 2):
            resources.check_space(self.root/'other', 1)
            with self.assertRaisesRegex(ValueError, 'low space for cache'):
                resources.check_space(self.root/'other', 1, cache, 0.25)

    def test_cross_process_admission_crash_recovery_and_exception_release(self):
        code = """
import sys, pathlib, os
from tools.host import host_work, host_resources
root = pathlib.Path(sys.argv[1])
host_work.REGISTRY = root/'.harmattan-tmp'
with host_resources.reserve_space(root/'worker', 0.25):
    print('ready', flush=True)
    sys.stdin.readline()
    os._exit(9)
"""
        self.disk.free = int((resources.RESERVE+0.5)*resources.GIB)
        with subprocess.Popen([sys.executable, '-B', '-c', code, str(self.root)], cwd=ROOT,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as worker:
            self.assertEqual(worker.stdout.readline().strip(), 'ready')
            try:
                with self.assertRaisesRegex(ValueError, 'low space'):
                    with resources.reserve_space(self.root/'next', 0.5):
                        self.fail('concurrent build was admitted')
                resources.check_space(self.root/'next', 0.25)
            finally:
                worker.communicate('done\n', timeout=10)
            self.assertEqual(worker.returncode, 9)
        resources.check_space(self.root/'after', 0.5)
        self.assertTrue(artifacts.state().exists())
        with self.assertRaises(KeyboardInterrupt), resources.reserve_space(self.root/'retry', 0.5):
            raise KeyboardInterrupt
        self.assertFalse(artifacts.state().exists())
