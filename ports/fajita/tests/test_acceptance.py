"""Host storage invariants for a serial batch, including unsuccessful runs."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

PORT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PORT))
import acceptance as jobs
from shared import host_work
import verify
from paired_fixture import evidence_directory


class Acceptance(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(evidence_directory())).resolve()
        self.registry = self.root/'.harmattan-tmp'
        self.enterContext(patch.object(host_work, 'REGISTRY', self.registry))
        self.free = self.enterContext(patch('shutil.disk_usage')).return_value
        self.free.free = 32 << 30
        self.out = self.root/'out'

    def test_matrix_includes_consecutive_desktops_and_separate_power(self):
        runs = jobs.plan('full')['runs']
        self.assertEqual(len(runs), 23)
        self.assertEqual(runs[-1], '23-power')
        self.assertEqual([int(n[:2]) for n in runs if n.endswith('-desktop')], [11, 12, 13, 14])
        for stage, expected in [('quick', 2), ('graphics', 4), ('power', 1)]:
            self.assertEqual(len(jobs.plan(stage)['runs']), expected)
            self.assertEqual(jobs.plan(stage, 3)['retained_mib'], (expected+3)*320)

    def test_low_resource_cache_budget_is_also_used_in_the_plan(self):
        for value in (0, 32, 1024):
            with patch.dict('os.environ', HARMATTAN_CACHE_MIB=str(value)):
                self.assertEqual(jobs.plan('quick')['cache_mib'], value)
                self.assertEqual(jobs.plan('power')['cache_mib'], 0)
        with patch.dict('os.environ', HARMATTAN_CACHE_MIB='-1'), self.assertRaises(ValueError):
            jobs.plan('full')

    def test_no_partial_start_on_low_space_or_existing_output(self):
        self.free.free = 6 << 30
        with patch.object(host_work, 'execute') as command:
            with self.assertRaisesRegex(ValueError, 'low space'):
                jobs.batch(self.out, jobs.plan('full'), ['driver'])
            self.assertFalse(self.out.exists())
            self.out.mkdir()
            with self.assertRaises(FileExistsError):
                jobs.batch(self.out, jobs.plan('quick'), ['driver'])
            command.assert_not_called()

    def test_failed_batch_keeps_requests_but_no_cold_cache_or_comparisons(self):
        code = """
from pathlib import Path
import os
root = Path(os.environ['HARMATTAN_BATCH'])
(root/'request.json').touch()
cache = Path(os.environ['HARMATTAN_CACHE'])
cache.mkdir()
(cache/'object').touch()
(Path(os.environ['TMPDIR'])/'copy.img').touch()
raise SystemExit(9)
"""
        self.assertEqual(jobs.batch(self.out, jobs.plan('full'), [sys.executable, '-B', '-c', code]), 9)
        self.assertEqual({p.name for p in self.out.iterdir()}, {'request.json', 'plan.json', 'exit.json'})
        self.assertEqual(json.loads((self.out/'exit.json').read_text()), {'driver_status': 9})
        self.assertFalse(self.registry.exists())

    def test_crashed_batch_recovers_inside_out_without_consuming_a_second_request(self):
        script = """
import os,sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from shared import host_work
root = Path(sys.argv[2])
host_work.REGISTRY=root/'.harmattan-tmp'
with host_work.session(root, 'batch') as batch:
    (batch/'cache').mkdir()
    (root/'ui-check-requested').touch()
    with host_work.session(root) as tx:
        (tx/'one-use.img').touch()
        os._exit(8)
"""
        result = subprocess.run([sys.executable, '-B', '-c', script, str(PORT), str(self.root)])
        self.assertEqual(result.returncode, 8)
        host_work.check(clean=True)
        self.assertEqual(list(self.root.iterdir()), [self.root/'ui-check-requested'])

    def replay(self, *, power=False):
        return argparse.Namespace(out=self.out, rootfs=self.root/'original', panel_usb='paired', image_store=None,
                                  compare_with=None, replay_739=None if power else 'appgl',
                                  power_check=power, run_id=None, build_cache=None)

    def assembled(self, args):
        args.out.mkdir()
        write = getattr(args, 'write_product', jobs.image_store.write_product)
        write(args.out/'boot.img', b'boot')
        write(args.out/('system_b.img' if args.power_check else 'hardware.gz'), b'pack')
        (args.out/'manifest.json').write_bytes(b'{}')
        (args.out/'manifest.json').chmod(0o600)

    def test_failed_staging_drops_images_without_writing_a_manifest(self):
        def interrupted(args):
            self.assembled(args)
            raise KeyboardInterrupt
        for power in (True, False):
            with self.assertRaises(KeyboardInterrupt):
                jobs.build_replay(self.replay(power=power), interrupted)
            self.assertEqual(list(self.out.iterdir()), [])
            self.out.rmdir()
        self.assertFalse(self.registry.exists())

    def test_new_replays_reuse_the_store_before_publication(self):
        from image import sha
        objects = self.root/'shared'
        for i in range(2):
            args = self.replay()
            args.out = self.root/f'run-{i}'
            args.image_store = objects

            def assemble(build):
                self.assembled(build)
                if i:
                    self.assertTrue((build.out/'hardware.gz').samefile(objects/sha(b'pack')))
                meta = dict(sha256=sha(b'boot'), hardware=dict(sha256=sha(b'pack')))
                (build.out/'manifest.json').write_text(json.dumps(meta))

            jobs.build_replay(args, assemble)
            self.assertEqual(jobs.image_store.recover(args.out, objects), 0)
        self.assertEqual(len(list(objects.iterdir())), 3)

    def test_cached_recipe_starts_empty_and_does_not_modify_warm_cache(self):
        args = self.replay()
        args.out = self.root/'reference'
        self.assembled(args)
        args.compare_with, args.out = args.out, self.out
        args.build_cache = self.root/'warm'
        args.build_cache.mkdir()
        marker = args.build_cache/'existing'
        marker.touch()

        def cold(build):
            self.assertEqual(jobs.host_resources.cache_mib(comparison=bool(build.compare_with)), 0)
            self.assertFalse(build.build_cache.is_relative_to(args.build_cache))
            self.assertEqual(list(build.build_cache.iterdir()), [])
            (build.build_cache/'compiled').touch()
            self.assembled(build)

        with patch.object(verify, 'check_retail_build', return_value=(dict(run_id='old', usb_id='paired'), {}, 1)), \
                patch.object(jobs.host_resources, 'check_space') as space:
            jobs.build_replay(args, cold)
        space.assert_called_once_with(args.out, 0.5, args.build_cache, 0)
        self.assertEqual(list(args.build_cache.iterdir()), [marker])

    def test_power_and_ram_comparisons_only_remove_identical_verified_copies(self):
        for power in (True, False):
            for mismatch in (True, False):
                self.out = self.root/f'case-{power}-{mismatch}'
                args = self.replay(power=power)
                ref = self.root/(self.out.name+'-base')
                args.out = ref
                self.assembled(args)
                args.out, args.compare_with = self.out, ref
                (ref/'request.json').touch()
                if mismatch:
                    (ref/'boot.img').write_bytes(b'other')
                meta = dict(run_id='prior', usb_id='paired', power_check=power)
                with patch.object(verify, 'check_retail_build', return_value=(meta, {}, 1)) as check:
                    if mismatch:
                        with self.assertRaisesRegex(ValueError, 'changed rebuild'):
                            jobs.build_replay(args, self.assembled)
                        self.assertEqual((self.out/'unmatched/boot.img').read_bytes(), b'boot')
                        self.assertFalse((self.out/'matched.json').exists())
                    else:
                        jobs.build_replay(args, self.assembled)
                        self.assertEqual({p.name for p in self.out.iterdir()},
                                         {'reference.json', 'rebuild.json', 'matched.json'})
                    self.assertEqual(check.call_count, 2)
                self.assertTrue((ref/'request.json').is_file())
                self.assertTrue((ref/'boot.img').is_file())
                self.assertFalse(self.registry.exists())
