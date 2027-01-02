"""Exercise pairing, a one-use clock stamp, and return checking without device access."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
from paired_fixture import configured_overlay, evidence_directory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import image
import linux739
import paired_boot as pb
import verify


class Pairing(unittest.TestCase):
    def setUp(self):
        self.blob = image.MAGIC.ljust(64, b'\0') + image.CMDLINE.ljust(512,b'\0') + bytes(4096)
        self.device = 'TestOnly123'
        ab = {'current-slot':'b'}
        for slot in ('a','b'):
            ab['slot-unbootable:'+slot] = 'no'
            ab['slot-successful:'+slot] = 'no'
            ab['slot-retry-count:'+slot] = '7'
        self.profile = dict(model='oneplus,fajita', ab=ab, serial_sha256=image.sha(self.device.encode()),
                            image_sha256=image.sha(self.blob))
        self.state = pb.FIXED | ab | {'battery-voltage':'3890'}
        self.meta = dict(mode='interactive', usb_id=None, system_ui=True, heartbeat=True, display_cycle=True,
                         compression='xz',sha256=image.sha(self.blob))

    def ram_replay(self):
        pack = dict(desktop=True, mcompositor=True, retail_ui=True, wifi=False,
                    seconds=150, sha256='3'*64, bytes=7)
        meta = self.meta | dict(mode='ui-check', kernel_release=linux739.RELEASE, hardware=pack,
            display_cycle=False, display_recommit=False, display_recovery=True, panel_state=True,
            ams641rw=True, page_flip=True, card_cache=True, card_filter=True, card_worker=True,
            chinese=True, organiser=True, keyboard=True, usb_id='HT6ABCDEF0000', run_id='HT61111111111')
        profile = self.profile | dict(panel_usb_id=meta['usb_id'], hardware_sha256=pack['sha256'],
                                      wifi_calibration_readonly=False, ui_check=True)
        return meta, profile

    def current_panel(self):
        meta = self.meta | dict(mode='panel', kernel_release=linux739.RELEASE,
                                usb_id='HT6ABCDEF0000', run_id='HT61111111111',
                                display_cycle=False, ams641rw=True, panel_state=True,
                                display_recovery=True, display_recommit=True)
        profile = self.profile | dict(panel_usb_id=meta['usb_id'])
        return meta, profile

    def test_probes_need_both_a_matching_pin_and_the_explicit_launch_option(self):
        import rescue
        meta, profile = self.current_panel()
        probe = dict(phase='write', token='a'*32, pin='b'*64)
        profile.update(ab=rescue.RESIDENT, pr13_data=probe)
        phone = pb.PairedPhone(profile, Path(sys.executable))
        with self.assertRaisesRegex(ValueError, 'data-probe-once'):
            phone.boot_once(Path('unused'), meta, data_probe=True)
        meta.update(pr13_data=probe)
        with self.assertRaisesRegex(ValueError, 'data-probe-once'):
            phone.boot_once(Path('unused'), meta)
        for changes in (dict(token='c'*32), dict(pin='c'*64), dict(phase='clean')):
            with self.assertRaisesRegex(ValueError, 'different data probe'):
                pb.check_target(profile, meta | dict(pr13_data=probe | changes), panel=True)
        with self.assertRaisesRegex(ValueError, 'unpaired data probe'):
            pb.check_target(profile, self.current_panel()[0], panel=True)
        self.assertFalse(phone.sent)

    def test_wcn_requires_separate_launch_and_the_right_proof(self):
        import wcn739
        for stage, pin in (('host-driver', 'wcn_services_sha256'), ('station', 'wcn_driver_sha256')):
            meta, profile = self.ram_replay()
            meta.update(mode='panel', kernel_source='argument', feedback=True,
                        kernel_sha256=wcn739.KERNEL['vmlinuz'], dtb_sha256=wcn739.KERNEL['panel_dtb'])
            meta['hardware'].update(wcn739=stage, startup_muted=True, seconds=wcn739.STAGES[stage])
            if stage == 'station':
                meta['hardware']['wcn_target_check'] = True
            del profile['ui_check']
            profile.update(wcn739=stage, wifi_calibration_readonly=True)
            with self.assertRaises(ValueError):
                pb.check_target(profile, meta, panel=True)
            profile[pin] = '7'*64
            pb.check_target(profile, meta, panel=True)
            for changes in ({pin: meta['sha256']}, {'wcn739': 'driver'}, {'preflight_sha256': '8'*64},
                            {'wifi_calibration_readonly': False}, {'wifi_driver_only': True}):
                with self.assertRaises(ValueError):
                    pb.check_target(profile | changes, meta, panel=True)
            self.assertIsNone(pb.check_preflight(profile, meta, None))
            with self.assertRaises(ValueError):
                pb.check_preflight(profile, meta, Path('unused'))
            source = pb.check_driver if stage == 'station' else pb.check_wlfw
            with self.assertRaises(ValueError):
                source(profile, meta, None)
            phone = pb.PairedPhone(profile, Path(sys.executable))
            with self.assertRaises(ValueError):
                phone.boot_once(Path('unused'), meta, host_mode='wcn-driver', panel_out=Path('unused/status'))
            if stage == 'station':
                daily = profile | dict(wcn_interactive=True)
                with self.assertRaises(ValueError):
                    pb.check_target(daily, meta, panel=True)
                meta['hardware']['wcn_interactive'] = True
                pb.check_target(daily, meta, panel=True)
                for wrong in (profile, daily | dict(wcn_web=True), daily | dict(wcn_interactive=1)):
                    with self.assertRaises(ValueError):
                        pb.check_target(wrong, meta, panel=True)
                del meta['hardware']['wcn_interactive']
                del meta['hardware']['wcn_target_check']
                with self.assertRaisesRegex(ValueError, 'must verify the requested SSID'):
                    phone.boot_once(Path('unused'), meta, host_mode='wcn-station', panel_out=Path('unused/status'))

    def test_only_paired_daily_boot_infers_station_authorization(self):
        import wcn739
        meta, profile = self.ram_replay()
        meta.update(mode='panel', kernel_source='environment', feedback=True,
                    kernel_sha256=wcn739.KERNEL['vmlinuz'], dtb_sha256=wcn739.KERNEL['panel_dtb'])
        meta['hardware'].update(wcn739='station', startup_muted=True, seconds=600,
                                wcn_target_check=True, wcn_interactive=True)
        del profile['ui_check']
        profile.update(wcn739='station', wifi_calibration_readonly=True, wcn_driver_sha256='7'*64)
        with evidence_directory() as tmp, patch.object(pb.os, 'umask'), \
                patch.object(verify, 'check_retail_build', return_value=(meta, (), 1)) as checked, \
                patch.object(pb, 'PairedPhone') as handset, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            build = Path(tmp)
            pinned = build/'profile'
            argv = [tmp, '--profile', str(pinned), '--panel-status', str(build/'status'),
                    '--fastboot', 'unused', '--driver-evidence', str(build/'driver'),
                    '--rootfs', str(build/'original'), '--boot']
            pinned.write_text(json.dumps(profile))
            with self.assertRaises(SystemExit):
                pb.main(argv)
            checked.assert_not_called()
            pinned.write_text(json.dumps(profile | dict(wcn_interactive=True)))
            with self.assertRaises(SystemExit):
                pb.main(argv+['--wcn-web'])
            handset.assert_not_called()
            device = handset.return_value
            device.check.return_value = (self.device, self.state)
            device.boot_once.side_effect = ValueError('mock transfer')
            with self.assertRaisesRegex(ValueError, 'mock transfer'):
                pb.main(argv)
            checked.assert_called_with(build, build/'original', check_shader=True)
            device.check.assert_called_once()
            device.boot_once.assert_called_once()
            self.assertEqual(device.boot_once.call_args.kwargs['host_mode'], 'wcn-station')
            self.assertEqual(device.boot_once.call_args.kwargs['driver'], build/'driver')

    def test_daily_overlay_is_bound_to_the_pair_without_an_extra_radio_switch(self):
        import bluetooth739
        import wcn739
        meta, profile = self.ram_replay()
        wire = b'daily'
        meta.update(configured_overlay(wire, daily=True), mode='panel', kernel_source='environment',
                    kernel_sha256=wcn739.KERNEL['vmlinuz'], dtb_sha256=bluetooth739.PANEL)
        meta['hardware'].update(wcn739='daily', startup_muted=True, seconds=600,
                                baseband_causes=True, baseband_gw=True, baseband_rf=True)
        del profile['ui_check']
        profile.update(wcn739='daily', wifi_calibration_readonly=True, upstart='networks',
                       pr13_sha256=image.sha(wire))
        pb.check_target(profile, meta, panel=True)
        for key in ('pr13_sha256', 'wcn739', 'wifi_calibration_readonly', 'upstart'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                pb.check_target({k: v for k, v in profile.items() if k != key}, meta, panel=True)
        with self.assertRaisesRegex(ValueError, 'wrong paired PR1.3'):
            pb.check_target(profile | dict(pr13_sha256='a'*64), meta, panel=True)
        with self.assertRaisesRegex(ValueError, 'unpaired PR1.3'):
            pb.check_target({k: v for k, v in profile.items() if k != 'pr13_sha256'},
                            {k: v for k, v in meta.items() if k != 'pr13_layer'}, panel=True)
        with evidence_directory() as tmp, patch.object(pb.os, 'umask'), \
                patch.object(verify, 'check_retail_build', return_value=(meta, (), 1)) as checked, \
                patch.object(pb.PairedPhone, 'check', return_value=(self.device, self.state)) as preflight, \
                patch.object(pb.PairedPhone, '_transfer', side_effect=ValueError('mock transfer')) as transfer, \
                patch.object(pb.host_work, 'check'), patch.object(pb.host_resources, 'check_space'), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            build = Path(tmp)
            (build/'boot.img').write_bytes(self.blob)
            (build/'profile').write_text(json.dumps(profile))
            (build/'retail.z').write_bytes(wire)
            argv = [tmp, '--profile', str(build/'profile'), '--panel-status', str(build/'status'),
                    '--fastboot', sys.executable, '--rootfs', str(build/'original'), '--boot']
            with self.assertRaisesRegex(ValueError, 'mock transfer'):
                pb.main(argv)
            checked.assert_called_once_with(build, build/'original', check_shader=True)
            preflight.assert_called_once()
            self.assertEqual(transfer.call_args.args[-1], 'wcn-daily')
            self.assertEqual(transfer.call_args.kwargs['layer'].length, len(wire))
            self.assertEqual([p.name for p in build.glob('*-requested')], ['wcn-daily-requested'])
            (build/'status').rmdir()
            with self.assertRaises(FileExistsError):
                pb.main(argv)
            with self.assertRaises(SystemExit):
                pb.main([*argv, '--wcn-daily-once'])
            transfer.assert_called_once()

    def test_core_profile_rechecks_the_lower_before_pairing(self):
        import replay_driver
        meta, expected = self.ram_replay()
        wire = b'apps'
        meta.update(configured_overlay(wire), apps_check=True, trace_version=2)
        with evidence_directory() as tmp, patch.object(replay_driver.acceptance, 'recorded_manifest',
                return_value=(meta, {})), patch.object(replay_driver.hardware, 'wire_bytes'):
            build = Path(tmp)
            (build/'boot.img').write_bytes(self.blob)
            (build/'retail.z').write_bytes(wire)
            phone = self.profile | dict(panel_usb_id=meta['usb_id'])
            profile = replay_driver.profile_for(phone, build, 'apps', {}, build/'original')
            self.assertEqual(profile, expected | dict(upstart='networks', pr13_sha256=image.sha(wire)))
            (build/'retail.z').write_bytes(b'drift')
            with self.assertRaisesRegex(ValueError, 'wrong paired PR1.3'):
                replay_driver.profile_for(phone, build, 'apps', {}, build/'original')

    def test_replay_matches_case_and_keeps_probe_isolation(self):
        meta, _ = self.ram_replay()
        with tempfile.TemporaryDirectory() as tmp:
            build = Path(tmp)
            def check(m, case):
                return pb.replay_arguments(m, build, build/'status', build/'original', case)

            for case in ('settings', 'desktop', 'apps', 'motion', 'appgl', 'raster', 'retina',
                         *pb.probe_groups.GROUPS):
                fields = {'settings': {}, 'appgl': dict(probe='appgl'), 'raster': dict(probe='raster'),
                          **{k: dict(probe=k) for k in pb.probe_groups.GROUPS},
                          'retina': dict(probe='raster', retina=True)}.get(case, {case+'_check': True})
                if case in ('motion', 'desktop', 'apps', 'interaction', 'settings'):
                    with self.assertRaisesRegex(ValueError, 'configured core'):
                        check(meta | fields, case)
                    fields.update(upstart='networks', pr13_setup='configured', trace_version=2, feedback=True)
                    for bad in (dict(upstart='hal'), dict(pr13_setup='fresh'), dict(feedback=False),
                                dict(hardware=meta['hardware'] | dict(wcn739='daily'))):
                        with self.assertRaises(ValueError):
                            check(meta | fields | bad, case)
                argv = check(meta | fields, case)
                self.assertIn('--require-hardware', argv)
                self.assertIn('--check-shader', argv)
                self.assertEqual('--motion-out' in argv, case == 'motion')
                self.assertEqual('--probe' in argv, 'probe' in fields)
                if 'probe' in fields:
                    self.assertEqual(argv[argv.index('--probe')+1], fields['probe'])
                with self.assertRaisesRegex(ValueError, 'different'):
                    check(meta | fields, 'raster' if case == 'retina' else 'retina')
            for change in (dict(kernel_release='other'), dict(mode='panel'), dict(power_check=True),
                           dict(performance=True), dict(live_session={}), dict(hot_time=True),
                           dict(hardware=meta['hardware'] | dict(wifi=True)),
                           dict(hardware=meta['hardware'] | dict(resident=True, rom={}))):
                with self.assertRaisesRegex(ValueError, 'ordinary'):
                    check(meta | change, 'settings')
            (build/'motion-review').mkdir()
            with self.assertRaisesRegex(ValueError, 'fresh'):
                check(meta | dict(motion_check=True, upstart='networks', pr13_setup='configured',
                                  trace_version=2, feedback=True), 'motion')

    def test_local_actions_need_the_configured_desktop_and_both_sets_of_inputs(self):
        meta, _ = self.ram_replay()
        meta.update(probe='local_actions', pr13_local_actions=True, pr13_media=True, upstart='networks',
                    pr13_setup='configured', feedback=True, trace_version=2)
        paths = (Path('run'), Path('run/status'), Path('retail'), 'local_actions')
        self.assertEqual(pb.replay_arguments(meta, *paths)[-2:], ['--probe', 'local_actions'])
        for delta in (dict(pr13_local_actions=False), dict(pr13_media=1), dict(pr13_layer={}),
                      dict(upstart='cell'), dict(pr13_setup='fresh')):
            with self.subTest(changed=delta), self.assertRaises(ValueError):
                pb.replay_arguments(meta | delta, *paths)

    def test_media_replay_is_either_configured_or_a_separate_layer_experiment(self):
        meta, _ = self.ram_replay()
        meta.update(probe='media')
        paths = (Path('run'), Path('run/status'), Path('retail'))
        packed = meta | dict(pr13_media=True, upstart='networks', pr13_setup='configured',
                             feedback=True, trace_version=2)
        self.assertEqual(pb.replay_arguments(packed, *paths, 'media')[-2:], ['--probe', 'media'])
        for invalid in (meta, packed | dict(pr13_layer={}), packed | dict(upstart='cell'),
                        packed | dict(pr13_setup='fresh')):
            with self.assertRaises(ValueError):
                pb.replay_arguments(invalid, *paths, 'media')
        ui = dict(frames=15, compositor=dict(renderer='FD630'), diagnostic='media')
        result = dict(retail_ui=ui, hardware=dict(presentation=dict(scanout=dict(readbacks=16, flips=1000))),
                      paired_return=dict(slots_unchanged=True, elapsed=180))
        self.assertIn('diagnostic only', pb.replay_summary('media', result, layer=True))
        with self.assertRaisesRegex(ValueError, 'configured Upstart'):
            pb.replay_summary('media', result)
        ui['upstart'] = self.configured()
        self.assertIn('configured Upstart through INIT_DONE', pb.replay_summary('media', result))

    def test_game_summary_requires_configured_upstart_only_on_overlay(self):
        ui = dict(frames=14, compositor=dict(renderer='FD630'), diagnostic='angrybirds')
        result = dict(retail_ui=ui, hardware=dict(presentation=dict(scanout=dict(readbacks=15, flips=1000))),
                      paired_return=dict(slots_unchanged=True, elapsed=170))
        self.assertIn('diagnostic only', pb.replay_summary('angrybirds', result))
        for chain in ({}, self.configured(), self.configured() | dict(overlay=True, replay_after='BASE_BOOT_DONE')):
            ui['upstart'] = chain
            with self.assertRaisesRegex(ValueError, 'configured Upstart'):
                pb.replay_summary('angrybirds', result, layer=True)
        ui['upstart'] = self.configured() | dict(overlay=True)
        self.assertIn('angrybirds replay, configured Upstart through INIT_DONE on OverlayFS',
                      pb.replay_summary('angrybirds', result, layer=True))

    def test_comparison_requires_explicit_pairing_and_capture_flags(self):
        meta, _ = self.ram_replay()
        regular = meta | dict(probe='appgl')
        comparison = regular | dict(gles_reference='4'*64)
        paths = (Path('build'), Path('status'), Path('original'))
        self.assertIn('--compare-gles',
                      pb.replay_arguments(comparison, *paths, 'appgl', compare=True))
        for m, case, compare in [(regular, 'appgl', True), (comparison, 'appgl', False),
                                 (comparison | dict(probe='raster'), 'raster', True)]:
            with self.assertRaisesRegex(ValueError, 'compare-gles'):
                pb.replay_arguments(m, *paths, case, compare=compare)

    def test_old_core_image_is_read_only_even_outside_the_batch(self):
        meta, profile = self.ram_replay()
        for extra in ({}, dict(motion_check=True), dict(probe='interaction')):
            with self.assertRaisesRegex(ValueError, 'configured core replay'):
                pb.check_target(profile, meta | extra, panel=True)

    def test_complete_capture_accelerates_only_return_polling(self):
        meta, profile = self.ram_replay()
        meta['probe'] = 'appgl'
        for interrupted in (False, True):
            phone = pb.PairedPhone(profile, Path(sys.executable))
            error = ValueError('missing') if interrupted else None
            with evidence_directory() as tmp, \
                    patch.object(phone, '_command', return_value='OKAY OKAY') as cmd, \
                    patch.object(phone, 'check', return_value=(self.device, self.state)) as checked, \
                    patch.object(phone, 'connected', side_effect=[None, None, self.device]), \
                    patch.object(pb.hardware, 'transfer_bytes', return_value=b'payload'), \
                    patch.object(pb.time, 'sleep') as sleep, \
                    patch.object(pb.receiver, 'listen', side_effect=error) as capture:
                root = Path(tmp)
                (root/'boot.img').write_bytes(self.blob)
                phone.boot_once(root, meta, panel_out=root/'out', host_mode='ui-check')
                delay = 2 if interrupted else .25
                self.assertEqual([c.args[0] for c in sleep.call_args_list], [2, delay, delay])
                self.assertEqual(checked.call_count, 2)
                self.assertIs(phone.panel_error, error)
                capture.assert_called_once()
                cmd.assert_called_once()

    @staticmethod
    def configured():
        return dict(setup=dict(branch='configured', completed=True), boot=dict(init_done=True),
                    replay_after='INIT_DONE')

    def test_replay_summary_separates_probe_and_standard_results(self):
        result = dict(retail_ui=dict(frames=6, compositor=dict(renderer='FD630'), diagnostic='appgl'),
                      hardware=dict(presentation=dict(scanout=dict(readbacks=10, flips=785))),
                      paired_return=dict(slots_unchanged=True, elapsed=95))
        line = pb.replay_summary('appgl', result)
        self.assertIn('appgl diagnostic only', line)
        self.assertIn('FD630, 6 images, 10 readbacks, 785 flips', line)
        with self.assertRaises(ValueError):
            pb.replay_summary('settings', result)
        for case, group in pb.probe_groups.GROUPS.items():
            members = list(group)
            grouped = result['retail_ui'] | dict(diagnostic=case, members=members)
            if case == 'interaction':
                grouped['upstart'] = self.configured()
            kind = 'replay' if case == 'interaction' else 'diagnostic only'
            self.assertIn(kind+' (' + ', '.join(members) + ')',
                          pb.replay_summary(case, result | dict(retail_ui=grouped)))
            for bad in (None, members[:-1], members[::-1], members + members[:1]):
                with self.assertRaisesRegex(ValueError, 'members'):
                    pb.replay_summary(case, result | dict(retail_ui=grouped | dict(members=bad)))
        del result['retail_ui']['diagnostic']
        for chain in ({}, self.configured() | dict(boot=dict(init_done=False)),
                      self.configured() | dict(replay_after='BASE_BOOT_DONE')):
            result['retail_ui']['upstart'] = chain
            for layer in (False, True):
                with self.assertRaisesRegex(ValueError, 'configured Upstart'):
                    pb.replay_summary('desktop', result, layer=layer)
        result['retail_ui']['upstart'] = self.configured()
        self.assertIn('desktop replay, configured Upstart through INIT_DONE', pb.replay_summary('desktop', result))
        with self.assertRaisesRegex(ValueError, 'configured Upstart'):
            pb.replay_summary('desktop', result, layer=True)
        result['retail_ui']['upstart']['overlay'] = True
        self.assertIn('configured Upstart through INIT_DONE on OverlayFS',
                      pb.replay_summary('desktop', result, layer=True))
        result['paired_return']['slots_unchanged'] = False
        with self.assertRaises(ValueError):
            pb.replay_summary('desktop', result)

    def test_replay_summary_distinguishes_home_age_and_settings_scroll(self):
        timing = dict(scanout=dict(readbacks=15, flips=902),
                      motion=dict(home=dict(submissions_per_second=59.53, p95_ms=18)),
                      queue=dict(home=dict(p95_ms=34)))
        ui = dict(frames=11, compositor=dict(renderer='FD630'), diagnostic='raster',
                  raster=dict(fps=36.92, p95_ms=40, frames=116, doubled=115))
        result = dict(retail_ui=ui, hardware=dict(presentation=timing),
                      paired_return=dict(slots_unchanged=True, elapsed=100))
        line = pb.replay_summary('retina', result)
        self.assertIn('Home 59.53 fps, P95 interval 18 ms, P95 age 34 ms', line)
        self.assertIn('Settings scroll 36.92 fps, P95 interval 40 ms, 115/116 at 2x', line)
        ui['raster'].update(doubled=0, fps=55.0)
        normal = pb.replay_summary('raster', result)
        self.assertIn('Settings scroll 55.00 fps', normal)
        self.assertNotIn('at 2x', normal)
        del ui['diagnostic'], ui['raster']
        ui['upstart'] = self.configured()
        motion = pb.replay_summary('motion', result)
        self.assertIn('age 34 ms', motion)
        self.assertNotIn('Settings scroll', motion)

    def test_replay_one_boot_only_after_full_preflight(self):
        meta, profile = self.ram_replay()
        meta['probe'] = 'appgl'
        with evidence_directory() as tmp, patch.object(pb.os, 'umask'), \
                patch.object(verify, '_inspect_image', return_value=(meta, ())) as image_check, \
                patch.object(verify, 'compare_retail', return_value=10) as retail, \
                patch.object(verify, 'main') as capture, patch.object(pb, 'PairedPhone') as handset, \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            build = Path(tmp)
            (build/'profile').write_text(json.dumps(profile))
            (build/'manifest.json').write_text(json.dumps(meta))
            status = build/'status'
            argv = [tmp, '--profile', str(build/'profile'), '--panel-status', str(status),
                    '--fastboot', 'unused', '--rootfs', str(build/'original'), '--replay-739', 'appgl']
            for flags in ([], ['--check-phone'], ['--boot'], ['--boot', '--driver-desk-once']):
                with self.assertRaises(SystemExit):
                    pb.main(argv+flags)
            argv += ['--boot', '--ui-check-once']
            retail.side_effect = ValueError('bad original')
            with self.assertRaisesRegex(ValueError, 'bad original'):
                pb.main(argv)
            image_check.assert_called_once_with(build, meta, check_shader=True)
            retail.assert_called_once_with(meta, build/'original')
            self.assertIsNot(image_check.call_args.args[1]['hardware'], retail.call_args.args[0]['hardware'])
            handset.assert_not_called()
            retail.side_effect = None
            image_check.side_effect = ValueError('bad shader')
            with self.assertRaisesRegex(ValueError, 'bad shader'):
                pb.main(argv)
            handset.assert_not_called()
            self.assertFalse(status.exists())
            self.assertFalse((build/'ui-check-requested').exists())
            image_check.side_effect = None
            phone = handset.return_value
            phone.check.side_effect = ValueError('unexpected battery')
            with self.assertRaisesRegex(ValueError, 'unexpected battery'):
                pb.main(argv)
            phone.boot_once.assert_not_called()
            phone.check.side_effect = None
            phone.check.return_value = self.device, self.state
            phone.boot_once.side_effect = TimeoutError
            with self.assertRaises(TimeoutError):
                pb.main(argv)
            phone.boot_once.assert_called_once()
            capture.assert_not_called()
            phone.boot_once.reset_mock()
            phone.boot_once.side_effect = None
            phone.boot_once.return_value = self.state, self.state, 98
            phone.panel_error = None
            status.mkdir()
            capture.side_effect = ValueError('bad capture')
            with self.assertRaisesRegex(ValueError, 'bad capture'):
                pb.main(argv)
            phone.boot_once.assert_called_once()
            self.assertEqual(phone.boot_once.call_args.kwargs['host_mode'], 'ui-check')
            self.assertTrue((status/'return.json').is_file())
            capture.assert_called_once_with(pb.replay_arguments(meta, build, status, build/'original', 'appgl'))

    def test_prepare_rechecks_base_and_final_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            build = Path(tmp)
            base = build/'boot.img'
            out = build/'one-use.img'
            base.write_bytes(self.blob + b'changed')
            with self.assertRaisesRegex(ValueError, 'image changed'):
                pb.clock_image.prepare(build, self.meta, out)
            self.assertFalse(out.exists())
            base.write_bytes(self.blob)
            check = pb.clock_image.verify_copy
            def corrupt(source, path, *args):
                with path.open('r+b') as copy:
                    copy.seek(64)
                    copy.write(b'?')
                return check(source, path, *args)
            with patch.object(pb.clock_image, 'verify_copy', corrupt), self.assertRaisesRegex(ValueError, 'stamped image'):
                pb.clock_image.prepare(build, self.meta, out)
            with self.assertRaises(FileExistsError):
                pb.clock_image.prepare(build, self.meta, out)
            utc, digest = pb.clock_image.prepare(build, self.meta, build/'fresh.img')
            self.assertEqual(digest, image.sha(pb.clock_image.stamp(self.blob, utc)))

    def test_sealed_clock_source_and_streaming_fallback_are_independent(self):
        data = self.blob + bytes(2 << 20)
        with tempfile.TemporaryDirectory() as tmp:
            build = Path(tmp)
            base = build/'boot.img'
            base.write_bytes(data)
            base.chmod(0o400)
            for platform in (sys.platform, 'unsupported'):
                out = build/(platform+'.img')
                with patch.object(sys, 'platform', platform):
                    utc, digest = pb.clock_image.prepare(build, self.meta | dict(sha256=image.sha(data)), out)
                self.assertFalse(out.samefile(base))
                self.assertEqual(out.read_bytes(), pb.clock_image.stamp(data, utc))
                self.assertEqual(digest, image.file_sha(out))
                self.assertEqual(base.stat().st_mode & 0o777, 0o400)
                self.assertEqual(base.read_bytes(), data)

    def test_no_standalone_image_can_be_paired(self):
        for meta in (self.meta | dict(mode='standalone'), self.meta | dict(hardware=dict(embedded=True))):
            with self.assertRaisesRegex(ValueError, 'standalone'):
                pb.check_target(self.profile, meta)

    def test_usb_network_is_a_distinct_profile(self):
        extra = dict(wifi=False, sha256='3'*64, seconds=120, usb_network=True)
        profile = self.profile | dict(panel_usb_id='HT6ABCDEF0000', hardware_sha256='3'*64,
                                      wifi_calibration_readonly=False, usb_network=True)
        meta = self.meta | dict(mode='panel', usb_id=profile['panel_usb_id'], run_id='HT61111111111',
                                display_cycle=False, ams641rw=True, panel_state=True, display_recovery=True,
                                display_recommit=True, hardware=extra)
        pb.check_target(profile, meta, panel=True)
        for change in (dict(usb_network=False), dict(usb_network=1), dict(wifi=True),
                       dict(storage_survey=True), dict(acoustic_check=True), dict(rom={})):
            with self.assertRaisesRegex(ValueError, 'USB network'):
                pb.check_target(profile, meta | dict(hardware=extra | change), panel=True)
        for invalid in (None, False, 1):
            with self.assertRaisesRegex(ValueError, 'USB network'):
                pb.check_target(profile | dict(usb_network=invalid), meta, panel=True)
        with self.assertRaisesRegex(ValueError, 'USB network'):
            pb.check_target(profile, self.meta)

    def test_size_query_only_after_opt_in_and_pairing(self):
        phone = pb.PairedPhone(self.profile, Path(sys.executable))
        self.profile.update(panel_usb_id='HT6ABCDEF0000', hardware_sha256='3'*64,
                            wifi_calibration_readonly=False)
        survey = dict(sha256='3'*64, seconds=120, wifi=False, storage_survey=True)
        meta = self.meta | dict(mode='panel', usb_id=self.profile['panel_usb_id'], run_id='HT61111111111',
                                display_cycle=False, ams641rw=True, panel_state=True, display_recovery=True,
                                display_recommit=True, hardware=survey)
        with self.assertRaisesRegex(ValueError, 'survey'):
            pb.check_target(self.profile, meta, panel=True)
        with patch.object(phone, 'check') as check:
            with self.assertRaisesRegex(ValueError, 'unpaired'):
                phone.check_layout({})
            check.assert_not_called()
        self.profile.update(storage_survey=True)
        pb.check_target(self.profile, meta, panel=True)
        audit = meta | dict(hardware=survey | dict(boot_audit=True))
        peer = self.profile | dict(boot_audit=True)
        pb.check_target(peer, audit, panel=True)
        for client, image in ((self.profile, audit), (peer, meta), (peer | dict(boot_audit=1), audit)):
            with self.assertRaisesRegex(ValueError, 'unpaired boot audit'):
                pb.check_target(client, image, panel=True)
        for change in (dict(seconds=121), dict(storage_survey=1), dict(storage_survey=False)):
            with self.assertRaises(ValueError):
                pb.check_target(self.profile, meta | dict(hardware=survey | change), panel=True)
        def reply(*args):
            self.assertEqual(args[:3], ('-s', self.device, 'getvar'))
            self.assertIn(args[3], ['partition-size:'+label for label in pb.layout.SIZES])
            return args[3] + ': 0x04000000\n'
        with patch.object(phone, 'check', return_value=(self.device, self.state)) as check, \
                patch.object(phone, '_command', side_effect=reply) as cmd:
            table = {name: dict(bytes=67108864) for name in pb.layout.SIZES}
            sizes, before, after = phone.check_layout(table)
            self.assertEqual(before, after)
            self.assertEqual(sizes, dict.fromkeys(pb.layout.SIZES, 67108864))
            self.assertEqual(check.call_count, 2)
            self.assertEqual(cmd.call_count, 7)
            table['boot_a']['bytes'] //= 2
            with self.assertRaisesRegex(ValueError, 'different partition'):
                phone.check_layout(table)
            self.assertEqual(cmd.call_count, 8)
        for bad in ('0x', '-1', '0x1001', '0x0', '99999999999999999', '0x1000 OKAY'):
            with self.assertRaises(ValueError):
                pb.layout.fastboot_size(bad)

    def test_selection_and_ambiguous_reply(self):
        other = 'other\tfastboot\n'
        row = self.device+'\tfastboot\n'
        digest = self.profile['serial_sha256']
        self.assertIsNone(pb.match_device(other, digest))
        self.assertEqual(pb.match_device(other+row, digest), self.device)
        with self.assertRaises(ValueError):
            pb.match_device(row+row, digest)
        self.assertEqual(pb.value('current-slot: b\nFinished.\n','current-slot'),'b')
        for text in ('wrong: 0\n','current-slot: b\ncurrent-slot: a\n'):
            with self.assertRaises(ValueError):
                pb.value(text,'current-slot')

    def test_all_flags_and_power(self):
        pb.validate_profile(self.profile)
        pb.validate_phone(self.profile,self.state)
        for key in self.state:
            with self.assertRaises(ValueError):
                pb.validate_phone(self.profile,self.state|{key:'unknown'})
        for voltage in ('3650','3749','4501','3811 mV'):
            with self.assertRaises(ValueError):
                pb.validate_phone(self.profile,self.state|{'battery-voltage':voltage})
        for key,value in [('current-slot','d'), ('slot-unbootable:b','yes'),
                          ('slot-retry-count:a','0'), ('slot-successful:a','invalid')]:
            with self.assertRaises(ValueError):
                pb.validate_profile(self.profile|{'ab':self.profile['ab']|{key:value}})

    def test_interactive_only(self):
        pb.check_target(self.profile,self.meta)
        for key,bad in [('mode','diagnostic'), ('app_cycle',True), ('shell_views',True), ('usb_id','anything'),
                        ('wait_on_usb',True), ('kernel_power',True), ('system_ui',False),
                        ('compression','zstd'), ('heartbeat',False), ('sha256','x'*64),
                        ('mode','panel'), ('display_cycle',False), ('display_cycle',1)]:
            with self.assertRaises(ValueError):
                pb.check_target(self.profile,self.meta|{key:bad})
        old = self.meta.copy()
        del old['display_cycle']
        with self.assertRaisesRegex(ValueError, 'wake sequence'):
            pb.check_target(self.profile,old)

    def test_panel_must_have_exactly_one_display_path(self):
        profile = self.profile | dict(panel_usb_id='HT6ABCDEF0000')
        meta = self.meta | dict(mode='panel', usb_id=profile['panel_usb_id'], run_id='HT61111111111',
                                display_cycle=False, ams641rw=True, panel_state=True,
                                display_recovery=True, display_recommit=True)
        pb.check_target(profile, meta, panel=True)
        for key, value in [('display_cycle', True), ('display_cycle', 0), ('ams641rw', False),
                           ('ams641rw', 1), ('panel_state', False), ('display_recommit', False),
                           ('display_recovery', False), ('usb_id', 'HT6ABCDEF0001')]:
            with self.subTest(field=key), self.assertRaises(ValueError):
                pb.check_target(profile, meta | {key: value}, panel=True)
        with self.assertRaises(ValueError):
            pb.check_target(profile, meta | dict(mode='interactive', usb_id=None))

    def test_disposable_path_stops_before_receipt_or_device_access(self):
        meta, profile = self.ram_replay()
        meta['probe'] = 'appgl'
        phone = pb.PairedPhone(profile, Path(sys.executable))
        with evidence_directory() as tmp, patch.object(phone, '_command') as command:
            base = Path(tmp)
            (base/'boot.img').write_bytes(self.blob)
            scratch = base/('.harmattan-work-'+'a'*32)
            scratch.mkdir()
            (base/'alias').symlink_to(scratch)
            for build, out in ((base, base/'alias/status'), (scratch, base/'status'),
                               (base, base/'.harmattan-cache/new')):
                with self.assertRaisesRegex(ValueError, 'outside scratch'):
                    phone.boot_once(build, meta, panel_out=out, host_mode='ui-check')
                self.assertFalse((build/'ui-check-requested').exists())
                self.assertFalse(out.exists())
                with self.assertRaisesRegex(ValueError, 'outside scratch'):
                    pb.receiver.listen(meta, build if build == scratch else out)
            command.assert_not_called()

    def test_low_space_does_not_consume_a_one_use_replay(self):
        meta, profile = self.ram_replay()
        meta['probe'] = 'appgl'
        phone = pb.PairedPhone(profile, Path(sys.executable))
        with evidence_directory() as tmp, patch.object(phone, '_command') as command, \
                patch('shutil.disk_usage') as disk:
            build = Path(tmp)
            disk.return_value.free = (pb.host_resources.RESERVE << 30) + (128 << 20)
            with self.assertRaisesRegex(ValueError, 'low space'):
                phone.boot_once(build, meta, panel_out=build/'status', host_mode='ui-check')
            self.assertFalse(list(build.iterdir()))
            command.assert_not_called()

    def test_boot_command_is_scoped_and_one_shot(self):
        meta, profile = self.current_panel()
        phone = pb.PairedPhone(profile,Path(sys.executable))
        connected = iter([True,False,True,True])
        sent = []
        def command(*args,**kwargs):
            if args == ('devices',):
                return self.device+'\tfastboot\n' if next(connected) else ''
            self.assertEqual(args[:2],('-s',self.device))
            self.assertEqual(len(args),4)
            if args[2] == 'getvar':
                return args[3]+': '+self.state[args[3]]+'\n'
            self.assertEqual(args[2],'boot')
            sent.append(Path(args[3]))
            self.assertIn(b' HARMATTAN_UTC=', sent[-1].read_bytes())
            return 'Sending OKAY\nBooting OKAY\n'
        with evidence_directory() as tmp, patch.object(phone,'_command',command), \
             patch.object(pb.time,'sleep',return_value=None), \
             patch.object(pb.receiver,'listen',return_value=None):
            folder = Path(tmp)
            (folder/'boot.img').write_bytes(self.blob)
            before,after,_ = phone.boot_once(folder,meta,panel_out=folder/'out')
            self.assertEqual(before,after)
            self.assertEqual(len(sent),1)
            self.assertFalse(sent[0].exists())
            self.assertEqual((folder/'boot.img').read_bytes(),self.blob)
            with self.assertRaisesRegex(ValueError, 'already attempted'):
                phone.boot_once(folder,meta,panel_out=folder/'again')

    def test_panel_launcher_requires_a_second_pinned_id_and_explicit_mode(self):
        profile = self.profile|dict(panel_usb_id='HT60011223344')
        meta = self.meta|dict(mode='panel',usb_id=profile['panel_usb_id'],run_id='HT6FF00112233')
        pb.check_target(profile,meta,panel=True)
        with self.assertRaises(ValueError):
            pb.check_target(profile,meta)
        with self.assertRaises(ValueError):
            pb.check_target(self.profile,meta,panel=True)
        for changes in (dict(usb_id='HT60011223345'),dict(run_id=meta['usb_id']),
                        dict(mode='diagnostic'),dict(usb_id=None),dict(mode='interactive'),
                        dict(app_cycle=True),dict(kernel_power=True),dict(shell_views=True)):
            with self.assertRaises(ValueError):
                pb.check_target(profile,meta|changes,panel=True)

    def test_private_command_timeout(self):
        phone = pb.PairedPhone(self.profile, Path(sys.executable))
        error = pb.subprocess.TimeoutExpired(['fake', '-s', self.device, 'getvar', 'product'], 1)
        with patch.object(pb.subprocess, 'run', side_effect=error), self.assertRaises(TimeoutError) as failed:
            phone._command('-s', self.device, 'getvar', 'product')
        self.assertNotIn(self.device, str(failed.exception))

    def test_usb_inventory_failure_preserves_return_checks(self):
        meta, profile = self.current_panel()
        phone = pb.PairedPhone(profile, Path(sys.executable))
        messages = []
        with evidence_directory() as tmp, patch.object(phone, '_command', return_value='OKAY OKAY') as cmd, \
                patch.object(phone, 'check', return_value=(self.device, self.state)) as checked, \
                patch.object(phone, 'connected', side_effect=[None, self.device]), patch.object(pb.time, 'sleep'), \
                patch.object(pb.subprocess, 'check_output', side_effect=pb.subprocess.CalledProcessError(1, 'ioreg')):
            folder = Path(tmp)
            (folder/'boot.img').write_bytes(self.blob)
            phone.boot_once(folder, meta, panel_out=folder/'status', progress=messages.append)
            self.assertIsInstance(phone.panel_error, pb.subprocess.CalledProcessError)
            self.assertEqual(checked.call_count, 2)
            self.assertEqual(cmd.call_count, 1)
            self.assertEqual(len(messages), 1)
            self.assertIn('report interrupted', messages[0])

    def test_missing_status_still_checks_return_and_never_reboots_again(self):
        meta, profile = self.current_panel()
        phone = pb.PairedPhone(profile,Path(sys.executable))
        with evidence_directory() as tmp, patch.object(phone,'_command',return_value='OKAY OKAY') as cmd, \
                patch.object(phone,'check',return_value=(self.device,self.state)) as checked, \
                patch.object(phone,'connected',side_effect=[None,None,self.device]), \
                patch.object(pb.time,'sleep'), patch.object(pb.receiver,'listen',side_effect=ValueError('missing')) as capture:
            root = Path(tmp)
            (root/'boot.img').write_bytes(self.blob)
            before,after,_ = phone.boot_once(root,meta,panel_out=root/'out')
            self.assertEqual(before,after)
            self.assertEqual(checked.call_count,2)
            self.assertEqual(cmd.call_count,1)
            self.assertEqual(cmd.call_args.args[:3],('-s',self.device,'boot'))
            self.assertEqual(capture.call_count,1)
            self.assertGreater(capture.call_args.kwargs['expected_utc'],0)
            info = pb.json.loads((root/'out'/'request.json').read_bytes())
            self.assertEqual(info['host_utc'],capture.call_args.kwargs['expected_utc'])
            self.assertEqual(info['boot_sha256'],pb.sha(pb.clock_image.stamp(self.blob,info['host_utc'])))
            self.assertEqual(info['before'],self.state)
            self.assertNotIn(self.device,pb.json.dumps(info))
            self.assertIsInstance(phone.panel_error,ValueError)
            with self.assertRaisesRegex(ValueError,'already attempted'):
                phone.boot_once(root,meta,panel_out=root/'again')

    def test_concurrent_launcher_stops_before_usb_access(self):
        meta, profile = self.current_panel()
        phone = pb.PairedPhone(profile,Path(sys.executable))
        with evidence_directory() as tmp, patch.object(phone,'_command') as send:
            folder = Path(tmp)
            (folder/'boot.img').write_bytes(self.blob)
            with (folder/'boot.img').open('rb') as other:
                pb.fcntl.flock(other, pb.fcntl.LOCK_EX | pb.fcntl.LOCK_NB)
                with self.assertRaisesRegex(ValueError, 'in progress'):
                    phone.boot_once(folder, meta, panel_out=folder/'out')
            send.assert_not_called()
        self.assertFalse(phone.sent)

    def test_state_change_fails_before_any_boot_command(self):
        meta, profile = self.current_panel()
        phone = pb.PairedPhone(profile,Path(sys.executable))
        def command(*args, **kwargs):
            if args == ('devices',):
                return self.device+'\tfastboot\n'
            self.assertEqual(args[2], 'getvar')
            return args[3]+': '+self.state[args[3]]+'\n'
        self.state['slot-unbootable:a'] = 'yes'
        with evidence_directory() as tmp, patch.object(phone,'_command',command):
            folder = Path(tmp)/'build'
            folder.mkdir()
            (folder/'boot.img').write_bytes(self.blob)
            with self.assertRaisesRegex(ValueError,'slot-unbootable:a'):
                phone.boot_once(folder, meta, panel_out=Path(tmp)/'out')
        self.assertFalse(phone.sent)

    def test_rejection_is_not_retried(self):
        meta, profile = self.current_panel()
        phone = pb.PairedPhone(profile,Path(sys.executable))
        with evidence_directory() as tmp, \
             patch.object(phone,'check',return_value=(self.device,self.state)), \
             patch.object(phone,'_command',return_value='Sending OKAY\nBooting FAILED\n') as send:
            folder = Path(tmp)/'build'
            folder.mkdir()
            (folder/'boot.img').write_bytes(self.blob)
            with self.assertRaisesRegex(ValueError, 'not acknowledged'):
                phone.boot_once(folder, meta, panel_out=Path(tmp)/'status')
            with self.assertRaisesRegex(ValueError, 'already attempted'):
                phone.boot_once(folder, meta, panel_out=Path(tmp)/'again')
            self.assertEqual(send.call_count,1)
            self.assertEqual([p.name for p in folder.iterdir()],['boot.img'])

    def test_hardware_capture_binds_utc_and_return(self):
        import json
        import verify
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder/'boot.img').write_bytes(self.blob)
            utc = 1700000000
            meta = self.meta | dict(run_id='sample', hardware=dict(seconds=120))
            req = dict(before=self.state, sha256=meta['sha256'], run_id='sample', host_utc=utc,
                       boot_sha256=image.sha(pb.clock_image.stamp(self.blob, utc)))
            report = f'CLOCK source=host sample={utc} realtime={utc}\n'
            ret = dict(before=self.state, after=self.state, image=meta['sha256'], elapsed=146)
            def check(request=req, returned=ret, text=report):
                for name, values in [('request', request), ('return', returned)]:
                    (folder/(name+'.json')).write_text(json.dumps(values))
                (folder/'report.txt').write_text(text)
                return verify.check_paired_return(meta, folder, folder)
            self.assertEqual(check()['battery_mv'], [3890, 3890])
            verify.check_paired_return(meta, folder, folder, expected_ab=self.profile['ab'])
            with self.assertRaisesRegex(ValueError, 'different A/B states'):
                verify.check_paired_return(meta, folder, folder, expected_ab=self.profile['ab'] | {'current-slot':'a'})
            for key, value in [('elapsed', 15), ('image', '0'*64), ('before', {}),
                               ('after', self.state | {'slot-retry-count:a': '3'}),
                               ('after', self.state | {'slot-unbootable:b': 'yes'}),
                               ('after', self.state | {'battery-voltage': '3420'})]:
                with self.subTest(key=key), self.assertRaises(ValueError):
                    check(returned=ret | {key: value})
            for key, value in [('boot_sha256', 'b'*64), ('host_utc', utc+1), ('run_id', 'older')]:
                with self.subTest(key=key), self.assertRaises(ValueError):
                    check(request=req | {key: value})
            with self.assertRaises(ValueError):
                check(text=report+report)
            with self.assertRaises(ValueError):
                check(text=report.replace(str(utc), str(utc-100)))
