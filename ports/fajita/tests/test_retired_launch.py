"""Retired 6.16.7 launch paths stay offline-readable and recoverable, never launchable."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sys
from paired_fixture import evidence_directory
import types
import unittest
from unittest import mock

SRC = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SRC), str(SRC/'tests')]
import check_rom
import clock_image
import commission
import desktop_boot as db
from shared import host_work
from image import CMDLINE, MAGIC, sha
import linux739
import paired_boot as pb
import verify


LEGACY = linux739.release_of({})
CURRENT = linux739.RELEASE
BLOB = MAGIC.ljust(64, b'\0') + CMDLINE.ljust(512, b'\0') + bytes(4096)
BAD_RELEASE_CASES = ('unmarked', 'legacy', 'unknown', 'null')


def release_meta(meta, case):
    if case == 'unmarked':
        return {k: v for k, v in meta.items() if k != 'kernel_release'}
    return meta | {'kernel_release': {'legacy': LEGACY, 'current': CURRENT,
                                      'unknown': 'other', 'null': None}[case]}


def panel_fixture():
    ab = {'current-slot': 'a', 'slot-successful:a': 'no', 'slot-successful:b': 'no'}
    for slot in 'ab':
        ab.update({'slot-unbootable:'+slot: 'no', 'slot-retry-count:'+slot: '7'})
    meta = dict(mode='panel', usb_id='HT6ABCDEF0000', run_id='HT61111111111', system_ui=True,
                heartbeat=True, display_cycle=False, ams641rw=True, panel_state=True,
                display_recovery=True, display_recommit=True, compression='xz', sha256=sha(BLOB))
    profile = dict(model='oneplus,fajita', ab=ab, serial_sha256=sha(b'TestOnly123'),
                   image_sha256=meta['sha256'], panel_usb_id=meta['usb_id'])
    return meta, profile


def plan_for(action='boot'):
    return ({k: sha(k.encode()) for k in commission.HASHES} |
            dict(length=40960, flags=63, action=action))


def write_manifest(folder, data):
    (folder/'manifest.json').write_text(json.dumps(data))


def write_build(root):
    build = root/'build'
    build.mkdir()
    (build/'boot.img').write_bytes(BLOB)
    return build


def tool_fixture(root, action='boot', release_case='legacy'):
    build = write_build(root)
    key = b'k'*32
    (build/'one-use.key').write_bytes(key)
    (build/'one-use.key').chmod(0o600)
    plan = plan_for(action)
    meta, _ = panel_fixture()
    meta = release_meta(meta | dict(kernel_sha256='a'*64, dtb_sha256='b'*64,
                                    maintenance={'plan': plan, 'key': sha(key)},
                                    hardware=dict(seconds=120, bytes=4, sha256='3'*64, wifi=False),
                                    sha256='2'*64), release_case)
    profile = dict(model='oneplus,fajita', serial_sha256='1'*64, panel_usb_id=meta['usb_id'],
                   ab=commission.expected_ab(plan), maintenance=sha(key),
                   image_sha256=meta['sha256'], hardware_sha256=meta['hardware']['sha256'],
                   wifi_calibration_readonly=False)
    candidate = root/'candidate'; candidate.mkdir()
    return build, plan, meta, profile, types.SimpleNamespace(
        candidate=candidate, rootfs=root/'rootfs')


class RetiredCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(evidence_directory()))
        self.meta, self.profile = panel_fixture()

    def folder(self, name):
        path = self.root/name
        path.mkdir()
        return path


class RetiredBoot(RetiredCase):
    def test_boot_once_rejects_retired_unknown_and_fake_before_side_effects(self):
        cases = [(label, release_meta(self.meta, label)) for label in BAD_RELEASE_CASES]
        cases += [('fake', self.meta | {'kernel_release': CURRENT+' '}),
                  ('bare', self.meta | {'kernel_release': '7.3.9'})]
        for label, meta in cases:
            with self.subTest(label=label):
                build = write_build(self.folder(label))
                phone = pb.PairedPhone(self.profile, Path(sys.executable))
                out, err = io.StringIO(), io.StringIO()
                status = self.root/('status-'+label)
                with mock.patch.object(phone, '_command') as command, \
                        mock.patch.object(phone, '_transfer') as transfer, \
                        mock.patch.object(pb.hardware, 'transfer_bytes') as wire, \
                        redirect_stdout(out), redirect_stderr(err):
                    with self.assertRaisesRegex(ValueError, 'retired|unrecognized'):
                        phone.boot_once(build, meta, panel_out=status)
                command.assert_not_called(); transfer.assert_not_called(); wire.assert_not_called()
                self.assertEqual((out.getvalue(), err.getvalue()), ('', ''))
                self.assertFalse(phone.sent)
                self.assertFalse(status.exists())
                self.assertEqual([p.name for p in build.iterdir()], ['boot.img'])

    def test_current_boot_and_transfer_require_exact_image_plan(self):
        pb.check_target(self.profile, self.meta, panel=True)
        current = self.meta | {'kernel_release': CURRENT}
        pb.check_target(self.profile, current, panel=True)
        phone = pb.PairedPhone(self.profile, Path(sys.executable))
        build = write_build(self.folder('boot'))
        with mock.patch.object(phone, '_command') as command, \
                mock.patch.object(phone, '_transfer', side_effect=RuntimeError('transfer reached')):
            with self.assertRaisesRegex(RuntimeError, 'transfer reached'):
                phone.boot_once(build, current, panel_out=self.root/'out')
        command.assert_not_called()
        legacy = self.meta | {'kernel_release': LEGACY}

        def planned(meta, plan):
            return meta | {'maintenance': {'key': 'a'*64, 'plan': plan}}

        def invoke(meta, plan, pattern=None, service=True):
            kwargs = {'service': types.SimpleNamespace(plan=plan)} if service else {}
            with mock.patch.object(phone, 'check',
                                   side_effect=RuntimeError('check reached')) as check, \
                    mock.patch.object(phone, '_command') as command:
                error = RuntimeError if pattern is None else ValueError
                with self.assertRaisesRegex(error, 'check reached' if pattern is None else pattern):
                    phone._transfer(self.root, meta, None, None, None, None, **kwargs)
                (check.assert_called_once if pattern is None else check.assert_not_called)()
                command.assert_not_called()

        boot, restore_boot, restore_system = (
            plan_for(a) for a in ('boot', 'restore-boot', 'restore-system'))
        rehearse, unknown = plan_for('rehearse'), plan_for('unlock')
        invoke(legacy, None, 'retired', service=False)
        invoke(planned(legacy, rehearse), rehearse, 'retired')
        for meta, plan in ((planned(legacy, restore_boot), restore_boot),
                           (planned(legacy, restore_system), restore_system),
                           (planned(current, rehearse), rehearse),
                           (planned(current, restore_boot), restore_boot)):
            with self.subTest(action=plan['action'], release=meta.get('kernel_release')):
                invoke(meta, plan)
        mismatches = (
            (planned(legacy, restore_boot), None),
            ({'kernel_release': LEGACY, 'maintenance': {'key': 'a'*64}}, restore_boot),
            (planned(legacy, boot), restore_boot),
            (planned(legacy, restore_boot), restore_boot | {'length': restore_boot['length'] + 4096}),
            (planned(legacy, restore_boot), restore_boot | {'extra': True}),
            (planned(legacy, restore_boot), {'action': 'restore-boot'}),
            (planned(current, restore_boot), restore_boot | {'flags': 127}),
        )
        for meta, plan in mismatches:
            with self.subTest(mismatch=plan):
                invoke(meta, plan, 'differs')
        invoke(planned(legacy, unknown), unknown, 'unexpected maintenance operation')
        invoke(planned(release_meta(self.meta, 'unknown'), restore_boot), restore_boot,
               'unrecognized kernel release')


class RetiredMaintenance(RetiredCase):
    def perform_rejects(self, root, action, release, manifest, pattern):
        build, plan, meta, profile, paths = tool_fixture(root, action, release)
        write_manifest(paths.candidate, manifest)
        with mock.patch.object(verify, 'check_build', return_value=meta), \
                mock.patch.object(verify, 'compare_retail') as compare, \
                mock.patch.object(pb, 'PairedPhone') as handset, \
                self.assertRaisesRegex(ValueError, pattern):
            commission.perform(paths, profile, plan, root/'history', build, Path(sys.executable))
        compare.assert_not_called(); handset.assert_not_called()
        return build

    def perform_archived_recovery(self, root, action, release):
        build, plan, meta, profile, paths = tool_fixture(root, action, release)
        write_manifest(paths.candidate, dict(kernel_sha256=meta['kernel_sha256'], dtb_sha256=meta['dtb_sha256']))
        with mock.patch.object(verify, 'check_build', return_value=meta), \
                mock.patch.object(verify, 'compare_retail', return_value=1) as compare, \
                mock.patch.object(pb, 'PairedPhone',
                                  side_effect=RuntimeError('device reached')) as handset:
            with self.assertRaisesRegex(RuntimeError, 'device reached'):
                commission.perform(paths, profile, plan, root/'history', build, Path(sys.executable))
        compare.assert_called_once(); handset.assert_called_once()
        return build

    def test_commission_rejects_retired_or_unknown_candidates_before_work(self):
        candidate = self.folder('candidate')
        context = self.root/'context.json'
        context.write_text(json.dumps({'candidate': str(candidate)}))
        with mock.patch.object(check_rom, 'compare') as compare:
            def context_check(action, label, manifest, error, pattern):
                write_manifest(candidate, manifest)
                with self.subTest(entry='context', action=action, case=label), \
                        self.assertRaisesRegex(error, pattern):
                    commission.checked_context(context, action, 63)
            for action in ('rehearse', 'system', 'boot', 'accept-a'):
                for label in BAD_RELEASE_CASES:
                    context_check(action, label, release_meta({}, label), ValueError, 'retired|unrecognized')
            compare.assert_not_called()
            write_manifest(candidate, {'kernel_release': CURRENT})
            compare.side_effect = RuntimeError('compare reached')
            with self.assertRaisesRegex(RuntimeError, 'compare reached'):
                commission.checked_context(context, 'rehearse', 63)
            for action in commission.RECOVERY:
                for label in ('unmarked', 'legacy'):
                    context_check(action, label, release_meta({}, label), RuntimeError, 'compare reached')
                context_check(action, 'unknown', {'kernel_release': 'other'}, ValueError, 'unrecognized')
        write_manifest(candidate, release_meta({}, 'legacy'))
        plan_file = self.root/'plan.json'
        with mock.patch.object(sys, 'argv', ['commission.py', '--context', str(context),
                                             '--history', str(self.root/'history'),
                                             '--action', 'rehearse', '--prepare', str(plan_file)]), \
                mock.patch.object(check_rom, 'compare') as compare, \
                self.assertRaisesRegex(ValueError, 'retired'):
            commission.main()
        compare.assert_not_called()
        self.assertFalse(plan_file.exists())
        for action in ('rehearse', 'system', 'boot', 'accept-a'):
            for label in BAD_RELEASE_CASES:
                with self.subTest(entry='perform', action=action, case=label):
                    tool_root = self.folder('perform-'+action+'-'+label)
                    build = self.perform_rejects(tool_root, action, 'legacy', release_meta({}, label),
                                                 'retired|unrecognized')
                    self.assertFalse((tool_root/'history'/action).exists())
                    self.assertFalse((build/'profile.json').exists())
                    self.assertFalse((build/'stage-requested').exists())

    def test_commission_allows_only_matching_archived_recovery(self):
        for action in commission.RECOVERY:
            for label in ('legacy', 'unmarked'):
                with self.subTest(action=action, release=label):
                    root = self.folder('recover-'+action+'-'+label)
                    build = self.perform_archived_recovery(root, action, label)
                    self.assertFalse((root/'history'/action).exists())
                    self.assertFalse((build/'stage-requested').exists())
        bad = ((dict(kernel_sha256='c'*64, dtb_sha256='b'*64),
                'maintenance inputs did not match'),
               (dict(kernel_release='other', kernel_sha256='a'*64, dtb_sha256='b'*64),
                'unrecognized kernel release'))
        for index, (manifest, pattern) in enumerate(bad):
            with self.subTest(reject=pattern):
                root = self.folder('reject-'+str(index))
                self.perform_rejects(root, 'restore-boot', 'legacy', manifest, pattern)

    def test_archived_legacy_receipt_still_matches_with_same_kernel_checks(self):
        build, plan, meta, profile, _ = tool_fixture(self.folder('tool'), 'boot')
        folder = self.folder('step')
        (build/'profile.json').write_text(json.dumps(profile))
        (build/'boot.img').write_bytes(BLOB)
        (build/'stage-requested').write_text(meta['sha256']+'\n')
        utc = 1700000000
        before = pb.FIXED | commission.expected_ab(plan) | {'battery-voltage': '3900'}
        digest = sha(commission.encode(plan))
        files = {
            'receipt.json': dict(build=str(build), digest=digest, stage='boot',
                                 status='verified', run_id=meta['run_id']),
            'request.json': dict(run_id=meta['run_id'], sha256=meta['sha256'], host_utc=utc,
                                 before=before, boot_sha256=sha(clock_image.stamp(BLOB, utc))),
            'return.json': dict(before=before, after=before, image=meta['sha256'], elapsed=45),
            'ready.json': dict(digest=digest, stage='boot', run_id=meta['run_id']),
        }
        for name, data in files.items():
            (folder/name).write_text(json.dumps(data))
        expected = dict(kernel_sha256='a'*64, dtb_sha256='b'*64)
        with mock.patch.object(verify, 'check_build', return_value=meta):
            commission.check_step(folder, 'boot', plan, profile, expected=expected)
            with self.assertRaisesRegex(ValueError, 'kernel differs'):
                commission.check_step(folder, 'boot', plan, profile, expected=expected | {'kernel_sha256': 'c'*64})


class RetiredDesktopAndImage(RetiredCase):
    def test_desktop_run_rejects_retired_and_unknown_before_payload_or_device(self):
        for label in BAD_RELEASE_CASES:
            with self.subTest(case=label):
                root = self.folder('desktop-'+label)
                candidate = root/'candidate'
                candidate.mkdir()
                history = root/'history'
                with mock.patch.object(verify, 'check_build', return_value=release_meta({}, label)), \
                        mock.patch.object(db, 'check_payload') as payload, \
                        mock.patch.object(pb, 'PairedPhone') as handset, \
                        self.assertRaisesRegex(ValueError, 'retired|unrecognized'):
                    db.run(types.SimpleNamespace(candidate=candidate),
                           {'model': 'oneplus,fajita', 'serial_sha256': '1'*64},
                           {'action': 'boot'}, history, 'trial', Path(sys.executable))
                payload.assert_not_called(); handset.assert_not_called()
                self.assertFalse(history.exists())
                self.assertEqual(list(candidate.iterdir()), [])
        root = self.folder('desktop-current')
        with mock.patch.object(verify, 'check_build', return_value={'kernel_release': CURRENT}), \
                mock.patch.object(db, 'check_payload', side_effect=RuntimeError('payload reached')):
            with self.assertRaisesRegex(RuntimeError, 'payload reached'):
                db.run(types.SimpleNamespace(candidate=root),
                       {'model': 'oneplus,fajita', 'serial_sha256': '1'*64},
                       {'action': 'boot'}, root/'history', 'trial', Path(sys.executable))

    def test_clock_image_rejects_retired_but_internal_prepare_remains(self):
        build = write_build(self.root)
        for label in BAD_RELEASE_CASES:
            out = self.root/(label+'.img')
            argv = ['clock_image.py', str(build), '--out', str(out)]
            with self.subTest(case=label), mock.patch.object(sys, 'argv', argv), \
                    mock.patch.object(verify, 'check_build', return_value=release_meta(self.meta, label)), \
                    mock.patch.object(clock_image, 'prepare') as prepare, \
                    mock.patch.object(clock_image.os, 'umask'), \
                    redirect_stdout(io.StringIO()):
                with self.assertRaisesRegex(ValueError, 'retired|unrecognized'):
                    clock_image.main()
            prepare.assert_not_called(); self.assertFalse(out.exists())
        utc = 1700000000
        with mock.patch.object(verify, 'check_build', return_value=self.meta | {'kernel_release': CURRENT}), \
                mock.patch.object(clock_image.time, 'time', return_value=utc), \
                mock.patch.object(clock_image.os, 'umask'), \
                redirect_stdout(io.StringIO()):
            argv = ['clock_image.py', str(build), '--out']
            with mock.patch.object(sys, 'argv', argv+[str(self.root/'current.img')]), \
                    self.assertRaisesRegex(ValueError, 'active'):
                clock_image.main()
            with host_work.session(self.root) as work:
                out = work/'current.img'
                with mock.patch.object(sys, 'argv', argv+[str(out)]):
                    clock_image.main()
                self.assertEqual(out.read_bytes(), clock_image.stamp(BLOB, utc))
            self.assertFalse(out.exists())
        with mock.patch.object(clock_image.time, 'time', return_value=utc):
            old_utc, digest = clock_image.prepare(build, self.meta, self.root/'old.img')
        self.assertEqual((old_utc, digest), (utc, sha(clock_image.stamp(BLOB, utc))))

    def test_mac_packaging_and_resident_reject_retired_before_output_or_compile(self):
        from mac import make_app
        build = write_build(self.root)

        def rejects(pattern, out, *, meta=None, checked=None, resident=None):
            argv = ['make_app.py', str(build), '--fastboot', str(self.root/'fastboot'), '--out', str(out)]
            if resident:
                argv += ['--resident', str(resident)]
            with mock.patch.object(make_app.platform, 'system', return_value='Darwin'), \
                    mock.patch.object(make_app.verify, 'check_build', return_value=meta, side_effect=checked), \
                    mock.patch.object(make_app.subprocess, 'run') as run, mock.patch.object(sys, 'argv', argv), \
                    self.assertRaisesRegex(ValueError, pattern):
                make_app.main()
            run.assert_not_called(); self.assertFalse(out.exists())

        for label in BAD_RELEASE_CASES:
            with self.subTest(mode='packaging', case=label):
                rejects('retired|unrecognized', self.root/('package-'+label+'.app'),
                        meta=release_meta({}, label))
        rejects('companion', self.root/'current.app', meta={'kernel_release': CURRENT})
        meta = self.meta | {'kernel_release': CURRENT, 'companion_touch': True}
        (build/'profile.json').write_text(json.dumps(self.profile))
        resident = self.folder('resident')
        for label in ('legacy', 'unmarked'):
            candidate_meta = release_meta(meta, label)

            def checked(path, *, check_shader=False, candidate_meta=candidate_meta):
                return meta if path == build.resolve() else candidate_meta

            with self.subTest(mode='resident', case=label):
                rejects('retired', self.root/('resident-'+label+'.app'),
                        checked=checked, resident=resident)


class RetiredLaunchCLI(RetiredCase):
    def test_help_hides_retired_authorizations_and_keeps_supported_controls(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            with self.assertRaises(SystemExit) as stop:
                pb.main(['--help'])
        self.assertEqual(stop.exception.code, 0)
        text = out.getvalue()
        for token in ('--check-phone', '--check-layout', '--boot', '--rescue-copy-once',
                      '--ui-check-once', '--replay-739', '--compare-gles'):
            self.assertIn(token, text)
        for token in ('--live-once --driver-desk-once --host-power-once --host-wlfw-once '
                      '--wlan-driver-once --passive-scan-once --wifi-connection-once '
                      '--preflight --wlfw-evidence --driver-evidence --scan-evidence '
                      '--connection-evidence --station-stop-evidence --expired-scan').split():
            self.assertNotIn(token, text)

    def test_retired_launch_errors_explain_retirement(self):
        phone = pb.PairedPhone(self.profile, Path(sys.executable))
        with mock.patch.object(phone, 'check') as check:
            with self.assertRaisesRegex(ValueError, 'retired'):
                phone.boot_once(Path('unused'), self.meta, panel_out=Path('unused'), host_mode='host-power')
            with self.assertRaisesRegex(ValueError, '--live-once is retired'):
                phone.boot_once(Path('unused'), self.meta, panel_out=Path('unused'), live=True)
            check.assert_not_called()


if __name__ == '__main__':
    unittest.main()
