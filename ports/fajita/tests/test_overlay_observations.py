"""Bound and redact component evidence independently of the capture verdict."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import audit_pr13 as audit
import compositor
import feedback
import message_bus
import paired_boot
import pulse_service
import receiver
import startup_audio
import upstart
import xserver


class OverlayObservations(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.status = self.folder/'status'
        self.status.mkdir()
        self.report = self.status/'report.txt'
        boot = audit.image.MAGIC.ljust(64, b'\0') + audit.image.CMDLINE.ljust(512, b'\0') + bytes(4096)
        (self.folder/'boot.img').write_bytes(boot)
        digest = audit.sha(boot)
        (self.folder/'pr13-requested').write_text(digest+'\n')
        layer = dict(raw_bytes=2*audit.pr13_layer.retail_layer.PAGE, bytes=512, nonempty_page_bytes=4096)
        entries = [*audit.original.TRACKER_STOP_INPUTS, audit.pr13_layer.BOARD_DIR+'/etc/init/xsession/dbus.conf']
        self.meta = dict(mode='panel', run_id='sample', sha256=digest, hardware=dict(seconds=120),
                         pr13_layer=layer, pr13_overlay=dict(whiteouts=1), upstart='networks',
                         pr13_setup='configured', feedback=True, entries=dict.fromkeys(entries),
                         sources=dict.fromkeys(upstart.audio.JOBS))
        data = json.dumps(self.meta).encode()
        (self.folder/'manifest.json').write_bytes(data)
        self.facts = dict(manifest=audit.sha(data))
        state = paired_boot.FIXED | {'current-slot': 'b', 'battery-voltage': '3890'}
        for slot in ('a', 'b'):
            state.update({'slot-unbootable:'+slot: 'no', 'slot-successful:'+slot: 'no',
                          'slot-retry-count:'+slot: '7'})
        stamped = audit.sha(paired_boot.clock_image.stamp(boot, 1700000000))
        request = dict(sha256=digest, boot_sha256=stamped, run_id='sample', host_utc=1700000000, before=state)
        returned = dict(before=state, after=state, image=digest, elapsed=123)
        (self.status/'request.json').write_text(json.dumps(request))
        (self.status/'return.json').write_text(json.dumps(returned))
        self.text = ('HARMATTAN-RAM sample\nCLOCK source=host sample=1700000000 realtime=1700000000\n'
                     'PACK ready\nPR13 request=1\nPACK result=0\nPR13 loader_kib=3\n'
                     'PR13 ext4=ro pages=2 wire=512 allocated=4096 ms=1000 first_us=10\n'
                     'PR13 overlay=1 pages=2 whiteouts=1 merged=1 ms=1000 first_us=10\n'
                     'SESSION_BUS=PASS\nMODE desktop=ready\nSENSOR mismatch private\n'
                     'EXIT bridge=0\nVIEWER_EXIT=finished\n'
                     'END status=0 updates=5 touch=0 swipes=0 cancelled=0 errors=0\n'
                     'GPU completed=5 dispatch_ms=123 fallback=0\n')
        self.report.write_text(self.text)
        self.enterContext(patch.object(audit.hardware, 'launch_mode', return_value=None))
        self.enterContext(patch.object(audit.pr13_layer, 'check_mode', return_value=layer))
        self.review = self.enterContext(patch.object(audit.verify, 'main', side_effect=ValueError('private')))

    def audit(self):
        observations = {}
        state, evidence = audit.capture_handoffs(self.folder, self.status, self.folder/'rootfs',
                                                  self.facts, {}, observations=observations)
        self.assertEqual(evidence, {})
        self.assertNotEqual(state, 'verified')
        return observations

    def test_component_results_survive_failed_verification_without_private_data(self):
        service = dict(pid=87211, state='active', ready=True, exited=True)
        buses = dict(system=14, session=14, activation=dict(Mapper=service, TrackerStore=service,
                                                            tracker_stop='unverified'))
        owners = {'xsession/immvibed': (87210, 87209)}
        with patch.object(audit, 'overlay_job_receipt', return_value=owners), \
                patch.object(message_bus, 'check_runtime', return_value=buses) as check_bus, \
                patch.object(pulse_service, 'check_runtime', return_value=dict(pid=87212)), \
                patch.object(startup_audio, 'inspect_overlay_animation', side_effect=ValueError('private')), \
                patch.object(feedback, 'check_runtime', return_value={}) as check_feedback:
            observed = self.audit()
            check_bus.assert_called_once_with(self.text, haptics=True, sound=True, overlay=True, activation=True,
                                              desktop_replay=False)
            self.review.assert_called_once()
            self.assertEqual(observed['jobs'], dict(state='observed', owners=1))
            self.assertEqual(observed['buses']['tracker_stop'], 'unverified')
            self.assertTrue(observed['buses']['TrackerStore']['exited'])
            self.assertEqual(observed['feedback']['state'], 'unverified')
            check_feedback.assert_not_called()
            self.assertEqual(observed['sensors']['state'], 'failed')
            self.assertEqual(observed['startup_animation']['state'], 'failed')
            self.assertNotRegex(json.dumps(observed), 'private|8721|87209|pid|sample')
            self.report.write_text(self.text.replace('EXIT bridge', 'PROCESS FeedbackWakeup witness\nEXIT bridge'))
            self.assertEqual(self.audit()['feedback']['state'], 'observed')
            self.assertEqual(check_feedback.call_args.kwargs['upstart_owner'], (87210, 87209))

    def test_animation_exports_only_known_flags_and_reasons(self):
        proof = dict(owners=True, pidfd=True, fifo=True, window=True, scanout=True, pipeline=True,
                     desktop=True, audio=False, issues=['audio', 'signal-unobserved', 'private'],
                     facts=dict(pid=87523), raw='private')
        with patch.object(startup_audio, 'inspect_overlay_animation', return_value=proof):
            result = self.audit()['startup_animation']
        self.assertTrue(result['pipeline'])
        self.assertFalse(result['audio'])
        self.assertEqual(result['issues'], ['audio', 'signal-unobserved'])
        self.assertNotRegex(json.dumps(result), '87523|private|facts')

    def test_compositor_needs_its_own_swap_checkpoint(self):
        proof = ('X pid=25 Home pid=28 bridge pid=32\nPANEL_INPUT setup=1\n'
                 'XORG release=10905000 screen=854x480 depth=24 xi=1\nXORG concurrent_scanout=1\n'
                 'WM observer=1 composite=0.4\nWM start=30 renderer=29 hub=31\n'
                 'GLES renderer=FD630 size=854x480 pixel=ok\nGLES linear=1 bgra=1\n'
                 'GLES texture_image=1\nEGL live_pixmap=1\nEGL surface=854x480 depth=32\n'
                 'EGL projection=854x480 location=0\nEGL transfer=24\n'
                 'GLES swaps=3 draws=2 uploads=13 programs=6 errors=0\n')
        clients = xserver.CLIENTS | {
            'Compositor': (compositor.PROGRAM, 'libmcompositor.so.1'),
            'Swipe': (compositor.PROGRAM, 'libnokiaswipeextension.so'),
            'Graphics': (compositor.PROGRAM, 'libGLESv2.so'),
            'Freedreno': (compositor.WORKER, 'libgallium-25.2.7.so'),
            'AppGLHub': (compositor.HUB, 'ld-musl-aarch64.so.1')}
        for role, (program, module) in clients.items():
            pid = {compositor.PROGRAM: 30, compositor.WORKER: 29, compositor.HUB: 31}.get(program, 25)
            proof += (f'PROCESS {role} /{program} pid={pid} QtGui={int(pid == 30)} {module}=1 emulation=0\n'
                      f'OWNER {role} pid={pid} uid=1000 gid=1000\n')
        base = self.text.replace('updates=5', 'updates=221').replace('completed=5', 'completed=221')
        for swaps in (None, 9, 10):
            checkpoint = f'GLES swaps={swaps} draws=8 uploads=25 programs=6 errors=0\n' if swaps else ''
            log = proof+checkpoint+f'WM gl_log lines={9 if swaps else 8} skipped=0 complete=1\n'
            self.report.write_text(base.replace('EXIT bridge=0', log+'EXIT bridge=0'))
            observed = self.audit()
            expected = dict(state='observed', swaps_at_least=10) if swaps == 10 else dict(state='failed')
            self.assertEqual(observed['compositor'], expected)
            self.assertEqual(observed['sensors']['state'], 'failed')

    def test_bad_mount_wrong_run_oversize_and_premature_exit_have_no_observations(self):
        limit = receiver.report_limit(False, modem_jobs=True)
        with patch.object(audit, '_overlay_observations') as inspect:
            for text in (self.text.replace('merged=1', 'merged=0'), self.text.replace('sample\n', 'other\n'),
                         self.text.replace('EXIT bridge=0', 'EXIT bridge=1'),
                         self.text.replace('EXIT bridge=0', 'Early return: power key\nEXIT bridge=0'),
                         self.text.replace('status=0', 'status=7'), self.text.split('GPU completed')[0],
                         self.text[:-1], self.text+'\0\n', self.text.ljust(limit-1)+'\n'):
                self.report.write_text(text)
                self.assertFalse(self.audit())
            inspect.assert_not_called()

    def test_wrong_or_changed_request_return_and_report_are_never_exported(self):
        with patch.object(audit, '_overlay_observations') as inspect:
            for name, field in [('request.json', 'run_id'), ('return.json', 'image'), ('return.json', 'after')]:
                path = self.status/name
                original = path.read_bytes()
                data = json.loads(original)
                if field == 'after':
                    data[field]['current-slot'] = 'a'
                else:
                    data[field] = 'wrong'
                path.write_text(json.dumps(data))
                self.assertFalse(self.audit())
                path.write_bytes(original)
            self.review.assert_not_called()
            for path in (self.status/'request.json', self.status/'return.json', self.report,
                         self.folder/'manifest.json', self.folder/'pr13-requested'):
                original = path.read_bytes()
                def changed(_):
                    path.write_bytes(original+b'\n')
                    raise ValueError('failed')
                self.review.side_effect = changed
                self.assertFalse(self.audit())
                path.write_bytes(original)
            inspect.assert_not_called()

    def test_summary_keeps_failed_verdict_and_separate_observations(self):
        out = self.folder/'out'
        args = ['--image', 'desk='+str(self.folder), '--rootfs', 'synthetic',
                '--capture', 'desk='+str(self.status), '--out', str(out)]
        facts = self.facts | dict(overlay=self.meta['pr13_overlay'], first_job_gaps=[])
        inventory = dict(profiles={'desk': dict(placement={})})
        with patch.object(audit, 'desktop', return_value=({}, {}, {}, facts)), \
                patch.object(audit, 'scan', return_value=({}, {}, {}, 0)), \
                patch.object(audit, 'inventory', return_value=inventory), \
                patch.object(audit, 'overlay_coverage', return_value={}), \
                patch.object(audit, 'static_handoffs', return_value={'TrackerStore': dict.fromkeys(
                    'setup bus declaration trigger provider client_input policy stop_contract manual gaps state'.split())}), \
                patch.object(audit, '_overlay_observations', return_value={'sensors': {'state': 'failed'}}):
            with self.assertRaisesRegex(ValueError, 'capture not verified'):
                audit.main(args)
        summary = json.loads((out/'summary.json').read_bytes())
        self.assertEqual(summary['handoffs']['desk']['TrackerStore']['capture'], 'failed')
        self.assertEqual(summary['handoffs']['desk']['TrackerStore']['runtime'], 'unobserved')
        self.assertEqual(summary['observations'], {'desk': {'sensors': {'state': 'failed'}}})
