"""Host storage invariants for a serial batch, including unsuccessful runs."""
import argparse
import json
import os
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

    def candidate_checkout(self):
        # Exercise the real Git inventory even when running from a source archive.
        root = self.root/'checkout'
        port = root/'ports/fajita'
        port.mkdir(parents=True)
        for name in ('build.py', 'verify.py'):
            (port/name).write_text(f'# {name}\n')
        self.enterContext(patch.dict(os.environ, {k: v for k, v in os.environ.items()
                                                  if not k.startswith('GIT_')}, clear=True))
        subprocess.run(['git', 'init', '-q'], cwd=root, check=True)
        subprocess.run(['git', 'add', '--', 'ports'], cwd=root, check=True)
        self.enterContext(patch.object(jobs, '__file__', str(port/'acceptance.py')))
        return port

    def test_candidate_tracks_working_sources_but_excludes_tests_and_docs(self):
        port = self.candidate_checkout()
        initial = jobs.candidate()
        (port/'README.md').touch()
        (port/'tests').mkdir()
        (port/'tests/test_build.py').touch()
        self.assertEqual(jobs.candidate(), initial)
        (port/'adapter.rs').touch()
        added = jobs.candidate()
        self.assertNotEqual(added['source'], initial['source'])
        (port/'verify.py').write_text('# changed\n')
        edited = jobs.candidate()
        self.assertNotEqual(edited['source'], added['source'])
        self.assertNotEqual(edited['verifier'], added['verifier'])
        self.assertEqual(edited['builder'], initial['builder'])

    def test_matrix_includes_consecutive_desktops_and_separate_power(self):
        runs = jobs.plan('full')['runs']
        self.assertEqual(len(runs), 23)
        self.assertEqual(runs[-1], '23-power')
        self.assertEqual([int(n[:2]) for n in runs if n.endswith('-desktop')], [11, 12, 13, 14])
        for stage, expected in [('quick', 2), ('graphics', 4), ('power', 1)]:
            self.assertEqual(len(jobs.plan(stage)['runs']), expected)
            self.assertEqual(jobs.plan(stage, 3)['retained_mib'], (expected+3)*384)

    def test_sessions_and_order_are_part_of_batch_review(self):
        self.candidate_checkout()
        self.assertEqual(jobs.plan('core')['runs'], ['01-motion', '02-interaction', '03-settings',
                         '04-desktop', '05-desktop', '06-desktop', '07-desktop', '08-apps'])
        sessions = list(jobs.plan('full')['sessions'].values())
        self.assertEqual(sessions.count('configured-ram'), 8)
        self.assertEqual(sessions.count('isolated-ram'), 14)
        self.assertEqual(sessions[-1], 'configured-usb-power')
        self.out.mkdir()
        plan = jobs.plan('quick') | dict(candidate={}, started=100)
        jobs.record(self.out/'plan.json', plan)
        jobs.record(self.out/'exit.json', dict(driver_status=0))
        for name in plan['runs']:
            (self.out/name).mkdir()
        with self.assertRaisesRegex(ValueError, 'stage'):
            jobs.review(self.out, None, stage='full')
        first = dict(image='a', started=101, elapsed=60)
        second = dict(image='b', started=170, elapsed=60)
        for row, ok in ((second, True), (second | dict(image='a'), False), (second | dict(started=130), False)):
            with patch.object(jobs, 'review_run', side_effect=[first, row]):
                self.assertIs(jobs.review(self.out, None)['replays_complete'], ok)
        (self.out/'02-motion').rmdir()
        report = jobs.review(self.out, None)
        self.assertFalse(report['replays_complete'])
        self.assertEqual(report['runs']['01-appgl']['status'], 'failed')
        self.assertEqual(report['runs']['02-motion']['status'], 'untested')
        self.assertEqual(report['runs']['02-motion']['expected_session'], 'configured-ram')

    def test_review_binds_the_image_and_rechecks_the_capture(self):
        import paired_boot
        run = self.root/'01-motion'
        status = run/'status'
        status.mkdir(parents=True)
        meta = dict(mode='ui-check', chinese=True, motion_check=True, sha256='2'*64, upstart='networks',
                    pr13_setup='configured', kernel_sha256='3'*64, dtb_sha256='4'*64, retail_sha256='5'*64,
                    hardware=dict(sha256='6'*64, wifi=False, seconds=150))
        jobs.record(run/'manifest.json', meta)
        jobs.record(run/'candidate.json', dict(candidate={}, case='motion', manifest=jobs.file_sha(run/'manifest.json')))
        jobs.record(status/'request.json', dict(host_utc=101))
        (run/'ui-check-requested').write_text(meta['sha256']+'\n')
        chain = dict(boot=dict(init_done=True), services=['xsession/mthome'])
        result = dict(retail_ui=dict(upstart=chain, frames=44), paired_return=dict(slots_unchanged=True, elapsed=169))
        with patch.object(verify, 'main', return_value=result) as check, patch.object(paired_boot, 'replay_summary') as match:
            rootfs = self.root/'original'
            row = jobs.review_run(run, 'motion', {}, rootfs)
            self.assertEqual(row['services'], chain['services'])
            self.assertEqual((row['frames'], row['radio'], row['session']), (44, 'offline', 'configured-ram'))
            match.assert_called_once_with('motion', result)
            check.assert_called_once_with([str(run), '--capture', str(status), '--rootfs', str(rootfs),
                                           '--check-shader', '--require-hardware'])
            check.side_effect = ValueError('sensor mismatch')
            observed = {}
            with patch.object(jobs, 'startup_observation', return_value=dict(init_done=True)):
                with self.assertRaisesRegex(ValueError, 'sensor mismatch'):
                    jobs.review_run(run, 'motion', {}, rootfs, observations=observed)
            self.assertEqual(observed, dict(startup_only=dict(init_done=True)))
            observed = {}
            with patch.object(jobs, 'startup_observation', side_effect=ValueError('bad trace')):
                with self.assertRaisesRegex(ValueError, 'sensor mismatch'):
                    jobs.review_run(run, 'motion', {}, rootfs, observations=observed)
            self.assertEqual(observed, dict(startup_error='bad trace'))
            check.side_effect = None
            for case, identity in (('desktop', {}), ('motion', {'source': 'other'})):
                with self.assertRaisesRegex(ValueError, 'candidate'):
                    jobs.review_run(run, case, identity, rootfs)
            (run/'ui-check-requested').write_text('a'*64+'\n')
            with self.assertRaisesRegex(ValueError, 'ticket'):
                jobs.review_run(run, 'motion', {}, rootfs)
            (run/'manifest.json').write_text('{}')
            with self.assertRaisesRegex(ValueError, 'candidate'):
                jobs.review_run(run, 'motion', {}, rootfs)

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
            self.free.free = 32 << 30
            self.out.mkdir()
            with self.assertRaises(FileExistsError):
                jobs.batch(self.out, jobs.plan('quick'), ['driver'])
            command.assert_not_called()

    def test_excess_retention_records_the_driver_result_and_preserves_evidence(self):
        self.candidate_checkout()
        budget = jobs.plan('quick') | dict(retained_mib=1)
        capture = self.out/'capture'

        def driver(*args, **kwargs):
            capture.write_bytes(b'x'*(2 << 20))
            return 0

        with patch.object(host_work, 'execute', driver), self.assertRaisesRegex(ValueError, 'retention'):
            jobs.batch(self.out, budget, ['driver'])
        result = json.loads((self.out/'exit.json').read_bytes())
        self.assertEqual(result['driver_status'], 0)
        self.assertGreater(result['retention_overrun_bytes'], 1 << 20)
        self.assertTrue(capture.is_file())

    def test_failed_batch_keeps_requests_but_no_cold_cache_or_comparisons(self):
        self.candidate_checkout()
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

    def build(self, args, assemble):
        with jobs.image_output(args) as build:
            assemble(build)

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
                self.build(self.replay(power=power), interrupted)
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

            self.build(args, assemble)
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
                patch.object(jobs.host_resources, 'reserve_space', wraps=jobs.host_resources.reserve_space) as space:
            self.build(args, cold)
        space.assert_called_once_with(args.out, 0.5, args.build_cache, 0, store=None)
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
                            self.build(args, self.assembled)
                        self.assertEqual((self.out/'unmatched/boot.img').read_bytes(), b'boot')
                        self.assertFalse((self.out/'matched.json').exists())
                    else:
                        self.build(args, self.assembled)
                        self.assertEqual({p.name for p in self.out.iterdir()},
                                         {'reference.json', 'rebuild.json', 'matched.json'})
                    self.assertEqual(check.call_count, 2)
                self.assertTrue((ref/'request.json').is_file())
                self.assertTrue((ref/'boot.img').is_file())
                self.assertFalse(self.registry.exists())

    def test_desktop_and_radio_across_52_runs_keep_five_unique_packs(self):
        from image import sha
        root = self.root/'artifacts'
        objects = root/jobs.image_store.DIRECTORY
        packs = set()
        boots = set()
        for index in range(52):
            args = self.replay()
            args.replay_739 = None
            args.wcn_739 = 'voice' if index else None
            base = self.root/'local' if index % 2 else root
            args.out = base/f'batch-{index//4}'/f'run-{index}'
            args.run_id = f'fixed-{index}' if index % 2 else None
            with jobs.image_output(args) as build:
                build.out.mkdir()
                boot = f'boot-{index}'.encode()
                pack = f'pack-{index % 5}'.encode()
                build.write_product(build.out/'boot.img', boot)
                build.write_product(build.out/'hardware.gz', pack)
                if index >= 5:
                    self.assertTrue((build.out/'hardware.gz').samefile(objects/sha(pack)))
                meta = dict(sha256=sha(boot), hardware=dict(sha256=sha(pack)))
                jobs.record(build.out/'manifest.json', meta)
            packs.add((args.out/'hardware.gz').stat().st_ino)
            boots.add((args.out/'boot.img').stat().st_ino)
            self.assertEqual(jobs.image_store.recover(args.out), 0)
        self.assertEqual((len(packs), len(boots)), (5, 52))
        self.assertEqual(len(list(objects.iterdir())), 52*2+5)
        self.assertFalse(self.registry.exists())

    def test_local_store_uses_its_own_volume_and_finds_the_legacy_sibling(self):
        from image import sha
        args = self.replay()
        args.out = self.root/'local/task/batch/first'
        args.image_store = args.out.parent/jobs.image_store.DIRECTORY
        primary = self.root/'artifacts'/jobs.image_store.DIRECTORY
        self.assertEqual(jobs.image_store.default_store(args.out), primary)
        with patch.object(jobs.host_resources, 'volume') as volume:
            volume.side_effect = lambda p: other if p == primary else args.out.parent
            other = volume.return_value
            other.stat.return_value.st_dev = -1
            args.out.parent.mkdir(parents=True)
            self.assertEqual(jobs.image_store.default_store(args.out), self.root/'local'/jobs.image_store.DIRECTORY)
        with jobs.image_output(args) as build:
            self.assembled(build)
            meta = dict(sha256=sha(b'boot'), hardware=dict(sha256=sha(b'pack')))
            (build.out/'manifest.json').write_text(json.dumps(meta))
        (args.out/'hardware.gz').unlink()
        self.assertEqual(jobs.image_store.recover(args.out, restore=True), 1)
        self.assertEqual((args.out/'hardware.gz').read_bytes(), b'pack')

    def test_resident_generated_envelopes_share_storage_but_keys_remain_private(self):
        from image import sha
        import rom
        objects = self.root/jobs.image_store.DIRECTORY
        for standalone in (False, True):
            args = self.replay()
            args.replay_739 = None
            args.out = self.root/('candidate' if standalone else 'rehearsal')
            args.standalone_a = rom.MIN_SEED if standalone else None
            args.rehearse_rom = not standalone
            args.companion = True
            with jobs.image_output(args) as build:
                build.out.mkdir()
                key = args.out/'companion.key'
                key.write_bytes(b'key')
                key.chmod(0o600)
                build.write_product(build.out/'boot.img', b'boot')
                hw = dict(sha256=sha(b'pack'), bytes=4, resident=True)
                hw['rom'] = rom.save(build.out, b'pack', hw, source='partition' if standalone else 'usb',
                                     seed=args.standalone_a, write_product=build.write_product)
                jobs.record(build.out/'manifest.json', dict(hardware=hw, sha256=sha(b'boot'),
                                                            mode='standalone' if standalone else 'panel'))
            self.assertEqual(key.stat().st_nlink, 1)
            self.assertFalse((objects/sha(b'key')).exists())
            self.assertFalse('companion.key' in json.loads((args.out/'image-set.json').read_bytes()))
            self.assertEqual(jobs.image_store.recover(args.out), 0)
        self.assertTrue((self.root/'candidate/system_b.img').samefile(self.root/'rehearsal/system_b.img'))
        self.assertTrue((self.root/'candidate/boot.img').samefile(self.root/'rehearsal/boot.img'))

    def test_scratch_copies_share_only_a_live_lease_and_leave_no_store(self):
        from image import sha
        args = self.replay()
        args.replay_739 = None
        args.out = self.root/(host_work.PREFIX+'fake')/'image'
        with self.assertRaisesRegex(ValueError, 'active'):
            self.build(args, self.assembled)
        with host_work.session(self.root) as work:
            for run in ('first', 'second'):
                args.out = work/run
                with jobs.image_output(args) as build:
                    self.assembled(build)
                    meta = dict(sha256=sha(b'boot'), hardware=dict(sha256=sha(b'pack')))
                    (build.out/'manifest.json').write_text(json.dumps(meta))
                self.assertEqual({p.name for p in args.out.iterdir()}, {'boot.img', 'hardware.gz', 'manifest.json'})
            self.assertTrue((work/'first/hardware.gz').samefile(work/'second/hardware.gz'))
            args.image_store = self.root/'retained'
            with self.assertRaisesRegex(ValueError, 'disposable'):
                self.build(args, self.assembled)
            self.assertFalse(args.image_store.exists())
        self.assertFalse(work.exists())

    def test_store_and_output_must_be_separate_and_quota_precedes_creation(self):
        args = self.replay()
        args.image_store = args.out/'objects'
        with self.assertRaisesRegex(ValueError, 'separate'):
            self.build(args, self.assembled)
        self.assertFalse(args.out.exists())
        args.image_store = self.root/'objects'
        args.out = self.root/'artifacts'/'new'
        with patch.object(jobs.host_resources.artifacts, 'DEFAULT_GIB', 0), \
                self.assertRaisesRegex(ValueError, 'budget'):
            self.build(args, self.assembled)
        self.assertFalse(args.out.exists())
        self.assertFalse(args.image_store.exists())
