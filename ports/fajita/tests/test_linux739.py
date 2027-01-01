"""Offline selection, ABI and pairing restrictions for the 7.3.9 RAM kernel."""
from contextlib import redirect_stderr, redirect_stdout
import gzip
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import board
import bluetooth739
import build
import build_linux739
import board_fixture
import check_rom
import commission
import companion_link
import drive
import hardware
from image import PAGE, Tree, sha
import linux739
import llvm739
import packages
from paired_fixture import evidence_directory
import rescue
import resident
import retail_ui
import rom
import tfa739
import verify
import wcn739


class RamKernel(unittest.TestCase):
    def test_only_transfer_can_overlap_panel_observation(self):
        bus = 'SESSION_BUS=PASS\nPOWER ok\n'
        ready = 'PACK ready\nUI_CHECK isolated=1\n'
        sampled = 'DCS phase=online ok\nDEVICES_SAMPLED\n'
        result, drivers = 'PACK result=0\n', 'DRIVER group=common\n'
        for head in (bus+ready+sampled, bus+sampled+ready):
            linux739.check_ram_transfer('\n'+head+result+drivers)
        linux739.check_ram_transfer('\n'+bus+sampled+ready+result+drivers, desktop=True)
        with self.assertRaisesRegex(ValueError, 'transfer'):
            linux739.check_ram_transfer('\n'+bus+ready+sampled+result+drivers, desktop=True)
        for bad in (ready+bus+sampled+result+drivers, bus+ready+result+sampled+drivers,
                    bus+ready+sampled+drivers+result, bus+ready+sampled+sampled+result+drivers,
                    bus+ready+result+drivers, bus+sampled+ready+drivers):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                linux739.check_ram_transfer('\n'+bad)
        power = 'POWER ok\n'
        bus = 'SESSION_BUS=PASS\n'
        mounted = 'PR13 overlay=1 pages=345\n'
        for loader in (result+mounted, mounted+result):
            for early in (True, False):
                head = ready+sampled if early else sampled+ready
                transfer = '\n'+power+head+loader+bus+drivers
                linux739.check_ram_transfer(transfer, desktop=not early, overlay=True)
                with self.assertRaises(ValueError):
                    linux739.check_ram_transfer(transfer)
        for bad in (bus+ready+sampled+result+mounted+drivers, ready+sampled+mounted+bus+result+drivers,
                    ready+sampled+result+bus+mounted+drivers, ready+sampled+result+mounted+drivers+bus):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                linux739.check_ram_transfer('\n'+power+bad, overlay=True)

    def setUp(self):
        self.lock = json.loads((SRC/'inputs.json').read_bytes())
        self.pins = self.lock['linux739'] = llvm739.current(self.lock['linux739'])
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.bundle = root/'bundle'
        self.bundle.mkdir()
        for name in linux739.BUNDLE_FILES:
            (self.bundle/name).write_bytes(b'fixture '+name.encode())
        self.packages = root/'packages'
        self.packages.mkdir()
        shutil.copytree(self.bundle, self.packages/'linux-739')
        self.env_bundle = root/'env-bundle'
        shutil.copytree(self.bundle, self.env_bundle)
        self.env = patch.dict(os.environ, {}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        os.environ.pop(linux739.BUNDLE_ENV, None)
        os.environ.pop(linux739.WCN_BUNDLE_ENV, None)
        os.environ.pop('HARMATTAN_OVERLAY_739', None)
        self.args = dict(linux_739=self.bundle, panel_usb=True, hardware=True,
                         mcompositor=True)
        self.info = dict(wifi=False, desktop=True, mcompositor=True, retail_ui=True)
        self.meta = dict(mode='panel', usb_id='paired', ams641rw=True, panel_state=True,
                         hardware=self.info, kernel_release=linux739.RELEASE,
                         dtb_sha256=self.pins['panel_dtb'], kernel_sha256=self.pins['vmlinuz'])

    def build_args(self, **over):
        defaults = dict(
            linux_739=None, linux_739_source=None, kernel_release=None,
            packages=self.packages, rootfs=Path('original'), out=Path('new'),
            panel_usb='HT6ABCDEF0123', hardware=Path('hw'), mcompositor=Path('prefix'),
            session_seconds=150, ams641rw=None, panel_state=None, standalone_a=None,
            resident=False, storage_survey=False, boot_audit=False, userdata_check=False,
            rescue_copy=False, install_plan=None, rehearse_rom=False, power_check=False,
            ui_check=False, probe=None, desktop_check=False, apps_check=False,
            motion_check=False, feedback_test=False, performance=False, threads=False,
            companion=False, companion_pair=None, mydocs_from=None, system_bank=0,
            wifi=False, wifi_scan_check=False, wlan_driver_check=False,
            wifi_connection_check=False, usb_network=False, modem_check=None,
            acoustic_check=False, hot_time=None, hot_kernel=None, hot_display=None,
            panel_driver=False, panel_cycle=False, driver_cycle=False,
            transport_owner=None, live_session=None, crash_review=None,
            standalone_b=None, self_contained=None, diagnostic_usb=None, chinese=False,
            keyboard=False, system_ui=True, organiser=False, touch_context=Path('headers'),
            power_context=Path('headers'), replay_739=None)
        defaults.update(over)
        return SimpleNamespace(**defaults)

    def test_binary_touch_stream_leaves_records_pollable(self):
        if not shutil.which('pkg-config') or subprocess.run(
                ['pkg-config', '--exists', 'glib-2.0']).returncode:
            self.skipTest('needs host GLib and pkg-config for the touchscreen FIFO test')
        flags = shlex.split(subprocess.check_output(
            ['pkg-config', '--cflags', '--libs', 'glib-2.0'], text=True))
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'mode-input'
            subprocess.run(['cc', '-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror',
                            '-DFAJITA_LINUX_739=1', SRC/'tests/mode_input.c', *flags, '-ldl',
                            '-o', exe], check=True)
            subprocess.run([exe], cwd=tmp, check=True, timeout=10)

    def test_wlan_defaults_to_debug_and_resident_desktops(self):
        args = ['--rootfs', 'original', '--packages', str(self.packages), '--out', 'new',
                '--hardware', 'hw', '--mcompositor', 'prefix', '--panel-usb', 'HT6'+'A'*10,
                '--power-context', 'headers', '--touch-context', 'headers']
        with patch.object(build, 'create') as create, redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            def parse(*flags):
                create.reset_mock()
                build.main([*args, *flags])
                create.assert_called_once()
                return create.call_args.args[0]

            os.environ[linux739.BUNDLE_ENV] = str(self.env_bundle)
            for flags in ([], ['--resident', '--rehearse-rom']):
                with self.subTest(flags=flags), self.assertRaises(SystemExit), redirect_stderr(io.StringIO()) as errors:
                    parse(*flags)  # No fallback to the radio-free bundle.
                self.assertIn(linux739.WCN_BUNDLE_ENV, errors.getvalue())
                self.assertIn('build_linux739.py --wcn-739 --wcn-settings', errors.getvalue())
                self.assertIn('--offline', errors.getvalue())
                self.assertNotIn(linux739.BUNDLE_ENV, errors.getvalue())
            default = self.packages/'linux-739-wcn'
            shutil.copytree(self.bundle, default)
            for flags in (['--offline'], ['--offline', '--startup-sound'], ['--session-seconds', '180']):
                self.assertTrue(linux739.ram_desktop(parse(*flags)))
            for flags in (['--offline', '--resident', '--rehearse-rom'], ['--offline', '--feedback-test'],
                          ['--offline', '--ui-check'], ['--offline', '--probe', 'feedback']):
                self.assertFalse(linux739.ram_desktop(parse(*flags)))
            daily = parse()
            self.assertFalse(daily.wcn_interactive)
            self.assertEqual((daily.wcn_739, daily.session_seconds, daily.linux_739), ('daily', 600, default))
            linux739._check_build_args(daily)
            with tempfile.TemporaryDirectory() as hw:
                # Availability of the module cannot change the desktop.
                self.assertEqual(parse('--hardware', hw).wcn_739, 'daily')
                (Path(hw)/'rmnet.ko').touch()
                combined = parse('--hardware', hw)
                self.assertFalse(combined.wcn_interactive)
                self.assertEqual((combined.wcn_739, combined.session_seconds, combined.linux_739),
                                 ('daily', 600, default))
                linux739._check_build_args(combined)
                self.assertEqual(parse('--hardware', hw, '--resident', '--rehearse-rom').wcn_739, 'daily')
                self.assertIsNone(parse('--hardware', hw, '--offline').wcn_739)
                self.assertIsNone(parse('--hardware', hw, '--session-seconds', '120').wcn_739)
            os.environ[linux739.WCN_BUNDLE_ENV] = str(self.bundle)
            for seconds in (300, 480, 1800):
                selected = parse('--session-seconds', str(seconds))
                self.assertFalse(selected.wcn_interactive)
                self.assertEqual((selected.wcn_739, selected.linux_739), ('daily', self.bundle))
                linux739._check_build_args(selected)
            for extra in ([], ['--companion']):
                selected = parse('--resident', '--rehearse-rom', *extra)
                self.assertFalse(selected.wcn_interactive)
                self.assertEqual((selected.wcn_739, selected.linux_739), ('daily', self.bundle))
                linux739._check_build_args(selected)
            for other in (['--resident', '--rehearse-rom', '--power-check', '--session-seconds', '150'],
                          ['--offline'], ['--offline', '--session-seconds', '600'], ['--session-seconds', '299'],
                          ['--replay-739', 'angrybirds'], ['--desktop-check'],
                          ['--replay-739', 'settings'], ['--performance'], ['--companion'],
                          ['--startup-sound'], ['--offline', '--resident', '--rehearse-rom'], ['--storage-survey', '--boot-audit'],
                          ['--retina'], ['--feedback-test'], ['--probe', 'wlancond']):
                with self.subTest(other=other):
                    offline = parse(*other)
                    self.assertFalse(offline.wcn_interactive)
                    self.assertIsNone(offline.wcn_739)
                    self.assertEqual(offline.linux_739, self.env_bundle)
            self.assertFalse(parse('--wcn-739', 'station', '--session-seconds', '600').wcn_interactive)
            for flags in (['--wcn-739', 'station'], ['--wcn-web']):
                with self.assertRaises(SystemExit):
                    parse('--offline', *flags)

    def test_core_builds_select_the_configured_job_graph_before_packaging(self):
        from contextlib import nullcontext
        import check_gles

        class LayoutSeen(Exception):
            pass

        def stage(args):
            args.write_product = None
            if args.pr13_overlay:
                args.pr13_layer = args.pr13_layer or Path('retail.z')
            return nullcontext(args)

        # Stop at filesystem layout. No private headers, firmware or real
        # output are necessary to test the actual build mode selection.
        root = Path(self.tmp.name)
        flags = ['--rootfs', 'original', '--packages', str(self.packages), '--hardware', 'hw',
                 '--mcompositor', 'prefix', '--panel-usb', 'HT6ABCDEF0123',
                 '--power-context', 'headers', '--touch-context', 'headers']
        with patch.object(build, 'json') as inputs, patch.object(os, 'umask'), \
                patch.dict(os.environ, {'HARMATTAN_BT_739': str(root)}), \
                patch.object(build.acceptance, 'image_output', side_effect=stage), \
                patch.object(build, 'layout', side_effect=LayoutSeen) as layout, redirect_stdout(io.StringIO()):
            inputs.loads.side_effect = lambda data: json.loads(data) | {
                'context_sdk': dict(headers={}, hardware_headers={}, retail_ui_headers={})}
            (self.packages/'overlay.ko').write_bytes(b'module')
            self.enterContext(patch.object(packages, 'OVERLAY_SIZE', len(b'module')))
            self.enterContext(patch.object(packages, 'OVERLAY_SHA256', sha(b'module')))
            for i, case in enumerate(check_gles.replay_cases()):
                expected = case in ('motion', 'interaction', 'settings', 'desktop', 'apps')
                for offline in ([], ['--offline']):
                    output = root/f'run-{i}-{len(offline)}'
                    layout.reset_mock()
                    with self.subTest(case=case, offline=offline), self.assertRaises(LayoutSeen):
                        build.main([*flags, '--out', str(output), *offline, '--replay-739', case])
                    layout.assert_called_once()
                    actual = layout.call_args.kwargs
                    self.assertEqual((actual['cell'], actual['setup']),
                                     (expected, 'configured' if expected else None))
                    self.assertFalse(actual['local_actions'])
            # The old, explicit media experiment still has its private mounts.
            for i, (options, expected) in enumerate((
                    ([], (True, 'configured', False)),
                    (['--pr13-layer', 'retail.z'], (True, 'configured', False)),
                    (['--pr13-layer', 'retail.z', '--pr13-media'], (False, None, False)),
                    (['--pr13-layer', 'retail.z', '--pr13-overlay'], (True, 'configured', False)),
                    (['--pr13-layer', 'retail.z', '--pr13-overlay', '--pr13-upstart',
                      '--overlay-module', str(self.packages/'overlay.ko')], (True, 'configured', False)))):
                layout.reset_mock()
                with self.subTest(options=options), self.assertRaises(LayoutSeen):
                    build.main([*flags, '--out', str(root/f'panel-{i}'), '--offline', *options])
                layout.assert_called_once()
                actual = layout.call_args.kwargs
                self.assertEqual((actual['cell'], actual['setup'], actual['local_actions']), expected)
            shutil.copytree(self.bundle, self.packages/'linux-739-wcn')
            with self.assertRaises(LayoutSeen):
                build.main([*flags, '--out', str(root/'daily')])
            self.assertFalse(layout.call_args.kwargs['local_actions'])
            self.assertTrue(layout.call_args.kwargs['phone'])
            self.assertEqual(layout.call_args.kwargs['setup'], 'configured')
            for data in (b'other!', b'short'):
                (self.packages/'overlay.ko').write_bytes(data)
                layout.reset_mock()
                with self.assertRaisesRegex(ValueError, 'overlay.ko'):
                    build.main([*flags, '--out', str(root/'tampered'), '--offline',
                                '--pr13-layer', 'retail.z', '--pr13-overlay'])
                layout.assert_not_called()

    def test_overlay_kernel_export_and_init_order(self):
        for flag in ('wcn_739', 'wcn_settings', 'rmnet'):
            with self.subTest(flag=flag), self.assertRaisesRegex(ValueError, 'offline kernel'):
                build_linux739.build(SimpleNamespace(overlay=True, **{flag: True}))
        mode = board.mode_for(linux739.RELEASE, self.info, ams=True, panel_state=True, overlay=True)
        init = [path for stage, path, _ in board.load_plan(mode) if stage == 'init']
        self.assertEqual(init, ['fajita_ams641rw.ko', 'modules/overlay.ko', 'gpi.ko', 'rmi_core.ko',
                                'rmi_i2c.ko', 'bq27xxx_battery.ko', 'bq27xxx_battery_i2c.ko'])

    def test_overlay_allows_only_the_ram_panels_and_core_replays(self):
        options = dict(pr13_layer=Path('retail.z'), pr13_overlay=True, offline=True)
        linux739._check_build_args(self.build_args(**options))
        linux739._check_build_args(self.build_args(pr13_overlay=True, offline=False, wcn_739='daily',
                                                   session_seconds=600))
        for case in retail_ui.CORE_REPLAYS:
            fields = retail_ui.REPLAY_739[case] | dict(ui_check=case == 'settings')
            for named in (None, case):
                args = self.build_args(pr13_overlay=True, offline=True, replay_739=named, **fields)
                linux739._check_build_args(args)
        for change in (dict(offline=False), dict(pr13_media=True),
                       dict(pr13_overlay=False, overlay_module=Path('overlay.ko')),
                       dict(pr13_setup='fresh'), dict(pr13_bluetooth=True), dict(wcn_739='daily'),
                       dict(probe='media'), dict(replay_739='media'), dict(ui_check=True, motion_check=True),
                       dict(probe='interaction', apps_check=True), dict(retina=True),
                       dict(resident=True, rehearse_rom=True), dict(storage_survey=True, boot_audit=True),
                       dict(camera=Path('camera')), dict(companion=True), dict(performance=True)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                linux739._check_build_args(self.build_args(**(options | change)))
        for change in (dict(pr13_layer={}), dict(upstart='networks', pr13_setup='configured', feedback=True),
                       dict(pr13_layer={}, upstart='networks', kernel_release=linux739.LEGACY_RELEASE)):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'OverlayFS'):
                linux739.check_mode(self.meta | dict(pr13_overlay={}) | change, self.pins)

    def test_overlay_module_is_pinned_independently_of_the_manifest(self):
        from test_display import fake_tree
        import ams641rw
        import pr13_layer
        original, panel = fake_tree(), fake_tree(ams641rw.PANEL)
        lock = dict(vmlinuz=sha(b'kernel'), dtb=sha(original), modules={}, panel_state={},
                    ams641rw=dict(dtb_sha256=sha(panel), sha256=sha(b'panel'), state_sha256=sha(b'state')),
                    hardware=dict(modules={'algif_hash.ko': sha(b'hash')}, vibra=dict(sha256=sha(b'vibra'))),
                    **{'uinput.ko': sha(b'input')})
        tree = Tree()
        for name, data in [('uinput', b'input'), ('algif_hash', b'hash'), ('fajita_panel_state', b'state'),
                           ('fajita_ams641rw', b'panel'), ('fajita_vibra', b'vibra')]:
            tree.file(name+'.ko', data, 0o600)

        def check(**changes):
            options = dict(desktop=True, haptics=True, bt_stack=True, overlay=True) | changes
            packages.verify_payload(tree, lock, b'kernel', panel, False, True, True, True, **options)

        with self.assertRaisesRegex(ValueError, 'OverlayFS kernel'):
            check()
        self.enterContext(patch.dict(llvm739.OFFLINE, vmlinuz=lock['vmlinuz']))
        self.enterContext(patch.object(packages, 'OVERLAY_SHA256', sha(b'module')))
        with self.assertRaisesRegex(ValueError, 'unexpected modules'):
            check()
        tree.file(pr13_layer.OVERLAY_MODULE, b'module')
        check()
        for change in (dict(overlay=False), dict(bluetooth=True), dict(haptics=False),
                       dict(bt_stack=False), dict(resident=True), dict(daily_board=True)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                check(**change)
        del tree.rows[pr13_layer.OVERLAY_MODULE]
        tree.file(pr13_layer.OVERLAY_MODULE, b'changed')
        with self.assertRaisesRegex(ValueError, 'changed kernel module'):
            check()

    def test_named_replay_expands_to_the_existing_739_flags(self):
        base = ['--rootfs', 'original', '--packages', str(self.packages), '--out', 'new',
                '--hardware', 'hw', '--mcompositor', 'prefix', '--panel-usb', 'HT6ABCDEF0123',
                '--power-context', 'headers', '--touch-context', 'headers']
        explicit = ['--linux-739', str(self.bundle)]
        with patch.object(build, 'create') as create, redirect_stderr(io.StringIO()):
            def parse(*args):
                create.reset_mock()
                build.main([*base, *args])
                create.assert_called_once()
                values = vars(create.call_args.args[0]).copy()
                values.pop('replay_739')
                return values

            for case in retail_ui.REPLAY_739:
                flags = {'settings': ['--ui-check'], 'desktop': ['--desktop-check'],
                         'motion': ['--motion-check'], 'apps': ['--apps-check'],
                         'retina': ['--probe', 'raster', '--retina']}.get(case, ['--probe', case])
                with self.subTest(case=case):
                    self.assertEqual(parse(*explicit, '--replay-739', case),
                                     parse(*explicit, '--session-seconds', '150', '--chinese',
                                           '--parallel-xz', *flags))
                    selected = parse(*explicit, '--replay-739', case)
                    self.assertEqual(build.use_bilinear(SimpleNamespace(**selected)),
                                     case not in ('retina', 'density'))
            nearest = parse(*explicit, '--replay-739', 'motion', '--nearest')
            self.assertFalse(build.use_bilinear(SimpleNamespace(**nearest)))
            with self.assertRaises(SystemExit):
                parse(*explicit, '--replay-739', 'motion', '--nearest', '--bilinear')
            # The default bundle under PACKAGES/linux-739 needs no kernel option.
            default = parse('--replay-739', 'motion')
            selected = parse(*explicit, '--replay-739', 'motion')
            self.assertEqual(default['kernel_release'], linux739.RELEASE)
            self.assertEqual(default['linux_739_source'], 'packages')
            self.assertEqual(selected['linux_739_source'], 'argument')
            self.assertEqual(default['linux_739'], self.packages/'linux-739')
            self.assertEqual(selected['linux_739'], self.bundle)
            for values in (default, selected):
                values.pop('linux_739'); values.pop('linux_739_source')
            self.assertEqual(default, selected)
            for flags in ([*explicit, '--session-seconds', '120'], [*explicit, '--retina'],
                          [*explicit, '--probe', 'appgl'], [*explicit, '--resident'],
                          [*explicit, '--performance'], [*explicit, '--threads'],
                          [*explicit, '--rehearse-rom'], [*explicit, '--storage-survey'],
                          [*explicit, '--rescue-copy'], [*explicit, '--companion'],
                          [*explicit, '--probe', 'launch', '--hot-time', 'trial']):
                with self.assertRaises(SystemExit):
                    parse(*flags, '--replay-739', 'desktop')
                create.assert_not_called()
            with self.assertRaises(SystemExit):
                parse(*explicit, '--replay-739', 'power')
            legacy = ['--ams641rw', 'a.ko', '--panel-state', 'p.ko']
            with self.assertRaises(SystemExit):
                parse(*legacy, '--replay-739', 'motion')
            # Environment selection, explicit priority and a missing environment bundle.
            with patch.dict(os.environ, {linux739.BUNDLE_ENV: str(self.env_bundle)}):
                env_selected = parse('--replay-739', 'motion')
            self.assertEqual(env_selected['linux_739'], self.env_bundle)
            self.assertEqual(env_selected['linux_739_source'], 'environment')
            missing_env = Path(self.tmp.name)/'missing-env'
            with patch.dict(os.environ, {linux739.BUNDLE_ENV: str(missing_env)}):
                explicit_wins = parse(*explicit, '--replay-739', 'motion')
                self.assertEqual(explicit_wins['linux_739'], self.bundle)
                self.assertEqual(explicit_wins['linux_739_source'], 'argument')
                create.reset_mock()
                with redirect_stderr(io.StringIO()) as err:
                    with self.assertRaises(SystemExit):
                        build.main([*base, '--replay-739', 'motion'])
                self.assertIn('missing 7.3.9 kernel bundle', err.getvalue())
                create.assert_not_called()

    def test_default_explicit_missing_and_legacy_selection(self):
        original = self.lock['vmlinuz']
        with self.assertRaisesRegex(ValueError, 'missing 7.3.9 kernel bundle'):
            linux739.configure(SimpleNamespace(), self.lock)
        self.assertEqual(self.lock['vmlinuz'], original)
        linux739.verify(dict(kernel_sha256=original), self.lock)
        self.assertEqual(self.lock['vmlinuz'], hardware.CRASHDUMP_KERNEL)
        self.assertIn('6.16.7-sdm845 ', linux739.banner({}))
        self.assertEqual(linux739.release_of({}), linux739.LEGACY_RELEASE)
        with self.assertRaises(ValueError):
            linux739.release_of(dict(kernel_release='other'))
        with self.assertRaisesRegex(ValueError, 'retired'):
            linux739.configure(self.build_args(kernel_release=linux739.LEGACY_RELEASE),
                               json.loads((SRC/'inputs.json').read_bytes()))

        # Default: PACKAGES/linux-739, with the selection source recorded.
        lock = json.loads((SRC/'inputs.json').read_bytes())
        args = self.build_args()
        self.assertEqual(linux739.configure(args, lock), linux739.RELEASE)
        self.assertEqual(args.linux_739, self.packages/'linux-739')
        self.assertEqual(args.linux_739_source, 'packages')
        self.assertEqual(args.kernel_release, linux739.RELEASE)
        self.assertEqual(args.ams641rw, self.packages/'linux-739/fajita_ams641rw.ko')
        self.assertEqual(args.panel_state, self.packages/'linux-739/fajita_panel_state.ko')
        self.assertEqual(lock['vmlinuz'], self.pins['vmlinuz'])
        self.assertNotEqual(lock['vmlinuz'], original)
        # An explicit release selector still uses the package default, never Path(None).
        lock = json.loads((SRC/'inputs.json').read_bytes())
        args = self.build_args(kernel_release=linux739.RELEASE)
        delattr(args, 'linux_739')
        self.assertEqual(linux739.configure(args, lock), linux739.RELEASE)
        self.assertEqual(args.linux_739, self.packages/'linux-739')
        self.assertEqual(args.linux_739_source, 'packages')

        # Environment path overrides the package default.
        lock = json.loads((SRC/'inputs.json').read_bytes())
        args = self.build_args()
        with patch.dict(os.environ, {linux739.BUNDLE_ENV: str(self.env_bundle)}):
            self.assertEqual(linux739.configure(args, lock), linux739.RELEASE)
        self.assertEqual(args.linux_739, self.env_bundle)
        self.assertEqual(args.linux_739_source, 'environment')

        # Explicit --linux-739 overrides the environment and package default.
        lock = json.loads((SRC/'inputs.json').read_bytes())
        args = self.build_args(linux_739=self.bundle)
        with patch.dict(os.environ, {linux739.BUNDLE_ENV: str(Path(self.tmp.name)/'missing-env')}):
            self.assertEqual(linux739.configure(args, lock), linux739.RELEASE)
        self.assertEqual(args.linux_739_source, 'argument')
        self.assertIn('7.3.9-sdm845 ', linux739.banner(self.meta))

        # Missing and incomplete bundles fail before choosing a fallback.
        missing = Path(self.tmp.name)/'missing'
        missing.mkdir()
        for kwargs in (dict(packages=missing), dict(linux_739=missing/'absent')):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, 'missing 7.3.9 kernel bundle'):
                linux739.configure(self.build_args(**kwargs), json.loads((SRC/'inputs.json').read_bytes()))
        with patch.dict(os.environ, {linux739.BUNDLE_ENV: str(missing/'absent')}):
            with self.assertRaisesRegex(ValueError, 'missing 7.3.9 kernel bundle'):
                linux739.configure(self.build_args(), json.loads((SRC/'inputs.json').read_bytes()))
        with self.assertRaisesRegex(ValueError, 'incomplete 7.3.9 kernel bundle'):
            linux739.configure(self.build_args(linux_739=missing), json.loads((SRC/'inputs.json').read_bytes()))
        partial = Path(self.tmp.name)/'partial'
        partial.mkdir()
        (partial/'kernel.tar').write_bytes(b'x')
        with self.assertRaisesRegex(ValueError, 'incomplete 7.3.9 kernel bundle'):
            linux739.configure(self.build_args(linux_739=partial), json.loads((SRC/'inputs.json').read_bytes()))

        # The old explicit pair is retired; neither full nor partial legacy input selects a kernel.
        lock = json.loads((SRC/'inputs.json').read_bytes())
        for kwargs in (
                dict(linux_739=None, packages=missing, ams641rw=Path('a.ko'),
                     panel_state=Path('p.ko')),
                dict(linux_739=None, packages=missing, ams641rw=Path('a.ko')),
                dict(linux_739=None, packages=missing, panel_state=Path('p.ko')),
                dict(linux_739=None, packages=missing, ams641rw=0, panel_state=0),
                dict(linux_739=None, packages=missing, ams641rw=False, panel_state=False)):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, 'retired'):
                linux739.configure(self.build_args(**kwargs), lock)
        self.assertEqual(lock['vmlinuz'], original)
        for kwargs in (dict(linux_739=self.bundle, ams641rw=Path('a.ko'),
                            panel_state=Path('p.ko')),
                       dict(linux_739=self.bundle, ams641rw=Path('a.ko')),
                       dict(linux_739=self.bundle, panel_state=Path('p.ko'))):
            with self.subTest(mixed=kwargs), self.assertRaisesRegex(ValueError, 'do not mix'):
                linux739.configure(self.build_args(**kwargs), json.loads((SRC/'inputs.json').read_bytes()))
        for kwargs in (dict(kernel_release=linux739.LEGACY_RELEASE),
                       dict(kernel_release=linux739.LEGACY_RELEASE, linux_739=self.bundle),
                       dict(kernel_release='other'), dict(kernel_release=0)):
            with self.subTest(release=kwargs), self.assertRaises(ValueError):
                linux739.configure(self.build_args(**kwargs), json.loads((SRC/'inputs.json').read_bytes()))
        for value in (0, '', 'bad-source'):
            with self.subTest(source=value), self.assertRaises(ValueError):
                linux739.configure(self.build_args(linux_739=self.bundle, linux_739_source=value),
                                   json.loads((SRC/'inputs.json').read_bytes()))
        # A claimed source must match the bundle and stay stable on repeated resolution.
        for source, explicit, path, environment in (
                ('packages', None, self.packages/'linux-739', {}),
                ('environment', None, self.env_bundle,
                 {linux739.BUNDLE_ENV: str(self.env_bundle)}),
                ('argument', self.bundle, self.bundle,
                 {linux739.BUNDLE_ENV: str(Path(self.tmp.name)/'missing-env')})):
            with self.subTest(source=source), patch.dict(os.environ, environment):
                args = self.build_args(linux_739=explicit, linux_739_source=source)
                linux739.resolve(args)
                self.assertEqual(args.linux_739, path)
                self.assertEqual(args.linux_739_source, source)
                linux739.resolve(args)
                self.assertEqual(args.linux_739, path)
                self.assertEqual(args.linux_739_source, source)
        for explicit, source, environment in (
                (self.bundle, 'packages', {}),
                (self.bundle, 'environment', {linux739.BUNDLE_ENV: str(self.env_bundle)}),
                (None, 'argument', {}), (None, 'environment', {}),
                (self.packages/'linux-739', 'environment',
                 {linux739.BUNDLE_ENV: str(self.env_bundle)})):
            with self.subTest(mismatch=(explicit, source)), \
                    patch.dict(os.environ, environment), \
                    self.assertRaisesRegex(ValueError, 'selection source'):
                linux739.resolve(self.build_args(linux_739=explicit, linux_739_source=source))
        with self.assertRaises(ValueError):
            linux739.configure(self.build_args(linux_739=0), json.loads((SRC/'inputs.json').read_bytes()))
        with self.assertRaises(ValueError):
            linux739.configure(self.build_args(packages=0), json.loads((SRC/'inputs.json').read_bytes()))
        # configure has no pre-resolved bypass and never turns a missing bundle into Path(None).
        for release in (linux739.LEGACY_RELEASE, linux739.RELEASE):
            with self.subTest(resolved=release), self.assertRaises(TypeError):
                linux739.configure(self.build_args(), lock, resolved=release)
        with self.assertRaisesRegex(ValueError, 'missing 7.3.9 kernel bundle'):
            linux739.configure(self.build_args(kernel_release=linux739.RELEASE,
                                               linux_739=None, packages=missing),
                               json.loads((SRC/'inputs.json').read_bytes()))

        # Verify still preserves the 6.16.7 lock and selects 739 only with its manifest.
        other = json.loads((SRC/'inputs.json').read_bytes())
        linux739.verify(self.meta, other)
        self.assertEqual(other['vmlinuz'], self.pins['vmlinuz'])
        old = json.loads((SRC/'inputs.json').read_bytes())
        linux739.verify(dict(kernel_release=linux739.LEGACY_RELEASE,
                             kernel_sha256=original), old)
        self.assertEqual(old['vmlinuz'], original)
        self.lock = json.loads((SRC/'inputs.json').read_bytes())

    def test_main_fails_early_on_missing_bundle_and_rejects_retired_options(self):
        missing = Path(self.tmp.name)/'missing'
        missing.mkdir()
        base = ['--rootfs', 'original', '--packages', str(missing), '--out', 'new']
        with patch.object(build, 'create') as create, redirect_stderr(io.StringIO()) as err:
            with self.assertRaises(SystemExit):
                build.main([*base, '--mcompositor', 'prefix', '--hardware', 'hw',
                            '--panel-usb', 'HT6ABCDEF0123'])
            self.assertIn('missing 7.3.9 kernel bundle', err.getvalue())
            create.assert_not_called()
        valid = ['--rootfs', 'original', '--packages', str(self.packages), '--out', 'new',
                 '--mcompositor', 'prefix', '--hardware', 'hw',
                 '--panel-usb', 'HT6ABCDEF0123']
        with patch.object(build, 'create') as create, redirect_stderr(io.StringIO()), \
                patch.dict(os.environ, {linux739.BUNDLE_ENV: str(self.env_bundle)}):
            build.main([*valid, '--chinese', '--session-seconds', '150'])
            create.assert_called_once()
            values = vars(create.call_args.args[0])
            self.assertEqual(values['kernel_release'], linux739.RELEASE)
            self.assertEqual(values['linux_739'], self.env_bundle)
            self.assertEqual(values['linux_739_source'], 'environment')
        retired = (
            ['--ams641rw', 'a.ko', '--panel-state', 'p.ko'],
            ['--ams641rw', 'a.ko'],
            ['--panel-state', 'p.ko'],
            ['--ams641rw', '0', '--panel-state', '0'],
            ['--panel-state', '0'],
            ['--probe', 'launch', '--hot-time', 'trial'],
            ['--hot-kernel', 'a.ko', 'b.ko'],
            ['--hot-display', 'a.ko', 'b.ko'],
            ['--live-session', 'display'],
            ['--panel-driver'], ['--panel-cycle'], ['--driver-cycle'],
            ['--transport-owner', 'owner'],
            ['--wifi'], ['--wifi-scan-check'], ['--wlan-driver-check'],
            ['--wifi-connection-check'], ['--usb-network'],
            ['--modem-check', 'power'], ['--acoustic-check'],
            ['--crash-review', 'request.json'],
        )
        for options in retired:
            with self.subTest(retired=options), patch.object(build, 'create') as create, \
                    redirect_stderr(io.StringIO()) as err:
                with self.assertRaises(SystemExit):
                    build.main([*valid, *options])
                self.assertIn('retired' if ('--ams641rw' in options or '--panel-state' in options
                                            or '--hot-time' in options) else 'forbids',
                              err.getvalue())
                create.assert_not_called()
        for options in (['--ams', '0', '--panel-st', 'p.ko'],
                        ['--modem', 'power'], ['--live', 'link'],
                        ['--panel'], ['--hot-k', 'a.ko', 'b.ko'],
                        ['--hot-d', 'a.ko', 'b.ko'], ['--wifi-s'],
                        ['--driver-c'], ['--trans', 'owner']):
            with self.subTest(abbreviation=options), patch.object(build, 'create') as create, \
                    redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    build.main([*valid, *options])
                create.assert_not_called()
        absent = str(Path(self.tmp.name)/'absent')
        for options in (['--linux-739', absent], ['--packages', absent]):
            with self.subTest(missing=options), patch.object(build, 'create') as create, \
                    redirect_stderr(io.StringIO()) as err:
                with self.assertRaises(SystemExit):
                    build.main([*valid, *options])
                self.assertIn('7.3.9 kernel bundle', err.getvalue())
                create.assert_not_called()
        with patch.object(build, 'create') as create, redirect_stderr(io.StringIO()) as err, \
                patch.dict(os.environ, {linux739.BUNDLE_ENV: str(missing/'absent')}):
            with self.assertRaises(SystemExit):
                build.main([*valid, '--out', 'new2'])
            self.assertIn('missing 7.3.9 kernel bundle', err.getvalue())
            create.assert_not_called()

    def test_help_lists_only_the_supported_739_build(self):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as stop:
                build.main(['--help'])
        self.assertEqual(stop.exception.code, 0)
        text = out.getvalue()
        self.assertIn('--linux-739', text)
        self.assertIn('7.3.9', text)
        for token in ('--ams641rw', '--panel-state', '--hot-time', '--hot-kernel',
                      '--hot-display', '--live-session', '--panel-driver',
                      '--panel-cycle', '--driver-cycle', '--transport-owner',
                      '--crash-review', '--wifi', '--wlan-driver-check',
                      '--wifi-scan-check', '--wifi-connection-check',
                      '--modem-check', '--acoustic-check', '--usb-network',
                      '6.16.7', 'legacy'):
            self.assertNotIn(token, text)

    def test_direct_api_rejects_retired_inputs_before_output(self):
        root = Path(self.tmp.name)
        missing = root/'missing'
        missing.mkdir()
        out = root/'not-created'
        cases = (
            dict(ams641rw=Path('a.ko'), panel_state=Path('p.ko')),
            dict(ams641rw=Path('a.ko')),
            dict(panel_state=Path('p.ko')),
            dict(ams641rw=0), dict(panel_state=0),
            dict(ams641rw=False, panel_state=False),
            dict(kernel_release=linux739.LEGACY_RELEASE),
            dict(kernel_release='other'),
            dict(linux_739=0),
            dict(linux_739=missing/'absent'),
            dict(packages=missing),
            dict(hot_time=[]), dict(hot_time=0),
            dict(hot_kernel=(Path('a'), Path('b'))),
            dict(hot_display=0),
            dict(live_session='link'),
            dict(panel_driver=0),
            dict(wifi=0),
            dict(modem_check=0),
            dict(acoustic_check=True),
            dict(usb_network=True),
            dict(crash_review=Path('request.json')),
            dict(standalone_b=1), dict(self_contained=1), dict(diagnostic_usb=1),
        )
        for options in cases:
            with self.subTest(options=options):
                args = self.build_args(out=out, **options)
                with self.assertRaises(ValueError):
                    build.create(args)
                self.assertFalse(out.exists())

    def test_repeated_image_build_stops_before_writing_on_a_full_disk(self):
        # A clean export inherits the outer checkout's scratch TMPDIR.
        root = Path(self.enterContext(evidence_directory()))
        out = root/'new-image'
        args = self.build_args(out=out, keyboard=True, organiser=True, chinese=True, run_id=None)
        (self.packages/'overlay.ko').touch()
        with patch('shutil.disk_usage') as disk, patch.object(os, 'umask'), \
                patch.object(packages, 'overlay_module'), \
                patch.dict(os.environ, HARMATTAN_BT_739=str(self.packages),
                           HARMATTAN_PR13_LAYER='', HARMATTAN_PR13_CACHE=''):
            disk.return_value.free = 256 << 20
            with self.assertRaisesRegex(ValueError, 'low space'):
                build.create(args)
            self.assertEqual(list(root.iterdir()), [])

    def test_build_modes_and_forbidden_mixes(self):
        allowed = {
            'desktop': {},
            'replay': dict(probe='appgl'),
            'power': dict(resident=True, rehearse_rom=True, ui_check=True, power_check=True),
            'rom-usb': dict(resident=True, rehearse_rom=True, session_seconds=180),
            'companion': dict(companion=True, chinese=True),
            'standalone': dict(standalone_a=1500000000, resident=True, system_bank=1,
                               panel_usb=None),
            'standalone-mydocs': dict(standalone_a=1500000000, resident=True, system_bank=1,
                                      panel_usb=None, companion=True, companion_pair=Path('pair'),
                                      mydocs_from=(Path('survey'), Path('capture'))),
            'survey-desktop': dict(storage_survey=True, boot_audit=True, session_seconds=120),
            'survey-userdata': dict(storage_survey=True, boot_audit=True, userdata_check=True,
                                    session_seconds=120),
            'rescue': dict(mcompositor=None, storage_survey=True, boot_audit=True,
                           rescue_copy=True, session_seconds=120),
            'maintenance': dict(mcompositor=None, install_plan=Path('plan'), session_seconds=120),
        }
        for name, options in allowed.items():
            with self.subTest(allowed=name):
                lock = json.loads((SRC/'inputs.json').read_bytes())
                args = self.build_args(**options)
                self.assertEqual(linux739.configure(args, lock), linux739.RELEASE)

        forbidden_radio = {
            'wifi': dict(wifi=True), 'scan': dict(wifi_scan_check=True),
            'driver': dict(wlan_driver_check=True), 'connection': dict(wifi_connection_check=True),
            'usb-network': dict(usb_network=True), 'modem': dict(modem_check='power'),
            'acoustic': dict(acoustic_check=True),
            'hot-kernel': dict(hot_kernel=(Path('a'), Path('b'))),
            'hot-display': dict(hot_display=(Path('a'), Path('b'))),
            'panel-driver': dict(panel_driver=True), 'panel-cycle': dict(panel_cycle=True),
            'driver-cycle': dict(driver_cycle=True), 'transport': dict(transport_owner=Path('t')),
            'live': dict(live_session='link'), 'crash-review': dict(crash_review=Path('r')),
        }
        for name, options in forbidden_radio.items():
            with self.subTest(forbidden=name), self.assertRaisesRegex(ValueError, 'forbids'):
                linux739.configure(self.build_args(**options), json.loads((SRC/'inputs.json').read_bytes()))
        for value in ([Path('t')], 0, False, []):
            with self.subTest(hot_time_value=value), self.assertRaisesRegex(ValueError, 'retired'):
                linux739.configure(self.build_args(hot_time=value),
                                   json.loads((SRC/'inputs.json').read_bytes()))
        # The retired 6.16.7 entry cannot be selected through its old driver pair.
        with self.assertRaisesRegex(ValueError, 'retired'):
            linux739.configure(self.build_args(linux_739=None, ams641rw=Path('a.ko'),
                                               panel_state=Path('p.ko')),
                               json.loads((SRC/'inputs.json').read_bytes()))

        bad = {
            'no-hardware': (dict(hardware=None), 'hardware pack'),
            'no-panel': (dict(panel_usb=None), 'paired panel'),
            'no-compositor': (dict(mcompositor=None), 'requires --mcompositor'),
            'survey-no-audit': (dict(storage_survey=True, session_seconds=120), 'boot audit'),
            'survey-desktop-no-audit': (dict(storage_survey=True, session_seconds=120), 'boot audit'),
            'survey-desktop-replay': (dict(storage_survey=True, boot_audit=True, ui_check=True,
                                           session_seconds=120), 'storage survey'),
            'survey-nonretail': (dict(mcompositor=None, storage_survey=True, boot_audit=True,
                                      session_seconds=120), 'rescue-copy'),
            'survey-nonretail-no-audit': (dict(mcompositor=None, storage_survey=True,
                                               session_seconds=120), 'rescue-copy'),
            'survey-nonretail-userdata': (dict(mcompositor=None, storage_survey=True, boot_audit=True,
                                               userdata_check=True, session_seconds=120), 'rescue-copy'),
            'standalone-panel': (dict(standalone_a=1500000000, resident=True,
                                      panel_usb='HT6ABCDEF0123'), 'standalone candidate'),
            'standalone-no-resident': (dict(standalone_a=1500000000, panel_usb=None), 'standalone candidate'),
            'standalone-mydocs-no-companion': (dict(standalone_a=1500000000, resident=True,
                                                    mydocs_from=(Path('s'), Path('c'))), 'isolated'),
            'maintenance-retail': (dict(install_plan=Path('plan'), session_seconds=120), 'maintenance'),
            'maintenance-survey': (dict(mcompositor=None, install_plan=Path('plan'), storage_survey=True,
                                        session_seconds=120), 'maintenance'),
            'maintenance-rescue': (dict(mcompositor=None, install_plan=Path('plan'), rescue_copy=True,
                                        session_seconds=120), 'maintenance'),
            'maintenance-resident': (dict(mcompositor=None, install_plan=Path('plan'), resident=True,
                                          session_seconds=120), 'maintenance'),
            'maintenance-seconds': (dict(mcompositor=None, install_plan=Path('plan'),
                                         session_seconds=180), 'maintenance'),
            'rescue-no-audit': (dict(mcompositor=None, storage_survey=True, rescue_copy=True,
                                     session_seconds=120), 'rescue copy'),
            'rescue-companion': (dict(mcompositor=None, storage_survey=True, boot_audit=True,
                                      rescue_copy=True, companion=True, session_seconds=120),
                                 'rescue copy'),
            'survey-companion': (dict(mcompositor=None, storage_survey=True, boot_audit=True,
                                      companion=True, session_seconds=120), 'storage survey'),
            'rescue-userdata': (dict(mcompositor=None, storage_survey=True, boot_audit=True,
                                     rescue_copy=True, userdata_check=True, session_seconds=120), 'rescue copy'),
            'power-not-rehearsal': (dict(resident=True, panel_usb=None, power_check=True), 'paired'),
            'power-not-resident': (dict(power_check=True, rehearse_rom=True), 'power check'),
            'userdata-no-survey': (dict(userdata_check=True), 'userdata check'),
            'audit-no-survey': (dict(boot_audit=True), 'userdata check'),
        }
        for name, (options, message) in bad.items():
            with self.subTest(bad=name), self.assertRaisesRegex(ValueError, message):
                linux739.configure(self.build_args(**options), json.loads((SRC/'inputs.json').read_bytes()))

    def test_direct_scanout_uses_two_jobs_and_three_targets(self):
        old = self.meta | dict(frame_slots=2, page_flip=True)
        linux739.check_mode(old, self.pins)
        direct = old | dict(scanout_targets=3)
        linux739.check_mode(direct, self.pins)
        dma = direct | dict(screen_dma=1)
        linux739.check_mode(dma, self.pins)
        for invalid in (old | dict(screen_dma=1), dma | dict(screen_dma=True), dma | dict(screen_dma=2),
                        dma | dict(screen_dma=1.0), dma | dict(retina=True), dma | dict(probe='density')):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'shared screen'):
                linux739.check_mode(invalid, self.pins)
        for change in (dict(scanout_targets=2), dict(scanout_targets=3.0), dict(scanout_targets=True),
                       dict(frame_slots=3), dict(page_flip=False), dict(page_flip=1),
                       dict(kernel_release=linux739.LEGACY_RELEASE)):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'direct scanout'):
                linux739.check_mode(direct | change, self.pins)

    def test_game_is_shared_by_debug_and_resident_desktops(self):
        panel = self.meta | dict(angry_birds=True)
        trial = self.info | dict(resident=True, rom=dict(source='usb'))
        native = self.info | dict(resident=True, rom=dict(source='partition'))
        for fields in ({}, dict(retina=True), dict(performance=True, threads=True),
                       dict(companion='a'*64, companion_touch=True),
                       dict(mode='ui-check', probe='angrybirds'), dict(mode='ui-check', probe='appgl'),
                       dict(mode='ui-check', motion_check=True),
                       dict(hardware=trial), dict(hardware=trial, mode='ui-check', power_check=True),
                       dict(hardware=native, mode='standalone', usb_id=None)):
            with self.subTest(fields=fields):
                linux739.check_mode(panel | fields, self.pins)
        # Retained captures can predate the shared launcher. A game replay cannot.
        linux739.check_mode(self.meta, self.pins)
        for bad in (panel | dict(angry_birds=1), panel | dict(angry_birds=False),
                    self.meta | dict(mode='ui-check', probe='angrybirds'),
                    panel | dict(mode='ui-check', probe='angrybirds', motion_check=True),
                    panel | dict(hardware=trial, mode='ui-check', probe='angrybirds')):
            with self.subTest(meta=bad), self.assertRaises(ValueError):
                linux739.check_mode(bad, self.pins)

    def test_compared_system_includes_jobs_and_exact_wire_bytes(self):
        payload = b'packed PR1.3 bytes'
        ram = Path(self.tmp.name)/'ram'
        candidate = Path(self.tmp.name)/'partition'
        ram.mkdir()
        candidate.mkdir()
        wire = dict(bytes=len(payload), sha256=sha(payload))
        (ram/hardware.NAME).write_bytes(payload)
        blob = rom.wrap(payload, wire)
        (candidate/rom.NAME).write_bytes(blob)
        descriptor = dict(target=rom.TARGET, source='partition', capacity=rom.CAPACITY, seed=rom.MIN_SEED,
                          bytes=len(blob), sha256=sha(blob))
        other = self.meta | dict(hardware=self.info | wire, upstart='networks', pr13_setup='configured',
                                 chinese=True, retail_sha256='a'*64, sources={'a': 1}, system_files={'b': 2},
                                 entries={'etc/board-init.conf': 1, 'etc/board-jobs/mce.conf': 2})
        installed = other | dict(mode='standalone', hardware=self.info | wire | dict(resident=True, rom=descriptor))
        self.assertEqual(verify.compare_ram(candidate, installed, ram, other), len(payload))
        for change in (dict(mode='ui-check'), dict(pr13_setup='fresh'), dict(kernel_sha256='0'*64),
                       dict(system_files={}), dict(sources={}), dict(chinese=False),
                       dict(entries=other['entries'] | {'etc/board-jobs/mce.conf': 3}),
                       dict(hardware=other['hardware'] | dict(wcn739='daily'))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                verify.compare_ram(candidate, installed, ram, other | change)
        seed = 'etc/mce/mce-radio-states.ini'
        def daily(meta, defaults):
            return meta | dict(hardware=meta['hardware'] | dict(wcn739='daily'),
                               entries=meta['entries'] | {seed: defaults})
        self.assertEqual(verify.compare_ram(candidate, daily(installed, 1), ram, daily(other, 1)), len(payload))
        with self.assertRaisesRegex(ValueError, 'MCE radio defaults'):
            verify.compare_ram(candidate, daily(installed, 1), ram, daily(other, 2))
        jobs = {'pr13-board/etc/init.conf': 3, 'pr13-board/etc/init/mce.conf': 4}
        import pr13_layer
        def layers(resident):
            ov = pr13_layer.overlay_counts(daily=True, resident=resident) | dict(boot_files=1)
            return dict(pr13_overlay=ov, pr13_layer={'sha256': 'a'*64})
        overlay = daily(installed, 1) | layers(True) | dict(entries=jobs)
        paired = daily(other, 1) | layers(False) | dict(entries=jobs | {'pr13-board/'+seed: 1})
        for build in (paired, overlay):
            del build['system_files']
        self.assertEqual(verify.compare_ram(candidate, overlay, ram, paired), len(payload))
        for change in (dict(pr13_layer={}), dict(pr13_overlay={}), dict(entries=jobs),
                       dict(entries=paired['entries'] | {'pr13-board/etc/init/mce.conf': 5})):
            with self.subTest(change=change), self.assertRaises(ValueError):
                verify.compare_ram(candidate, overlay, ram, paired | change)
        (ram/hardware.NAME).write_bytes(payload[::-1])
        other['hardware']['sha256'] = sha(payload[::-1])
        with self.assertRaisesRegex(ValueError, 'payload bytes'):
            verify.compare_ram(candidate, installed, ram, other)

    def test_storage_can_match_the_resident_board_without_wlan_payloads(self):
        platform = self.meta | dict(kernel_source='argument', kernel_sha256=wcn739.KERNEL['vmlinuz'],
                                    dtb_sha256=wcn739.KERNEL['panel_dtb'])
        audit = dict(wifi=False, seconds=120, storage_survey=True, boot_audit=True)
        survey = platform | dict(hardware=self.info | audit | dict(userdata_check=True))
        for meta in (survey, survey | dict(dtb_sha256=bluetooth739.PANEL),
                     platform | dict(hardware=audit, rescue_copy='a'*64),
                     platform | dict(hardware=dict(wifi=False, seconds=120), maintenance={})):
            self.assertTrue(linux739.storage_board(meta))
            linux739.check_mode(meta, self.pins)
            info = meta['hardware']
            self.assertNotIn('wcn739', info)
            mode = board.mode_for(linux739.RELEASE, info, ams=True, panel_state=True)
            self.assertFalse(mode.baseband or mode.wireless_stack or mode.ipa_present)
            self.assertFalse(set(board.expected_groups(mode)) & {'modem', 'ipa', 'wifi'})
        for bad in (platform, survey | dict(kernel_source='environment'),
                    survey | dict(kernel_sha256=self.pins['vmlinuz']),
                    survey | dict(dtb_sha256=self.pins['panel_dtb']),
                    survey | dict(hardware=survey['hardware'] | dict(boot_audit=False)),
                    survey | dict(hardware=survey['hardware'] | dict(wcn739='station')),
                    survey | dict(hardware=survey['hardware'] | dict(wifi=True))):
            with self.subTest(fields=sorted(bad)), self.assertRaises(ValueError):
                linux739.check_mode(bad, self.pins)
        with self.assertRaisesRegex(ValueError, '--daily-board'):
            linux739.configure(self.build_args(linux_739=self.bundle, offline=True, daily_board=True), self.lock)
        args = self.build_args(linux_739=self.bundle, storage_survey=True, offline=True, daily_board=True,
                               boot_audit=True, session_seconds=120)
        with patch.object(linux739, 'file_sha', return_value=wcn739.SETTINGS_ARCHIVE):
            linux739.configure(args, self.lock)
        self.assertEqual(self.lock['packages']['kernel.tar']['sha256'], wcn739.SETTINGS_ARCHIVE)
        self.assertEqual(self.lock['vmlinuz'], wcn739.KERNEL['vmlinuz'])
        self.assertFalse(getattr(args, 'wcn_739', None))

    def test_camera_needs_a_dedicated_ram_image(self):
        ordinary = self.meta | dict(hardware=self.info | dict(camera=True))
        replay = ordinary | dict(mode='ui-check', probe='camera')
        linux739.check_mode(ordinary, self.pins)
        linux739.check_mode(replay, self.pins)
        linux739.check_mode(replay | dict(hardware=self.info | dict(camera=True, camera_flash=True)), self.pins)
        for invalid in (ordinary | dict(hardware=self.info | dict(camera_flash=True)),
                        ordinary | dict(hardware=self.info | dict(camera=True, camera_flash=1)),
                        ordinary | dict(probe='camera'), replay | dict(hardware=self.info),
                        replay | dict(probe='appgl'), replay | dict(desktop_check=True),
                        ordinary | dict(hardware=self.info | dict(camera=1)),
                        ordinary | dict(hardware=self.info | dict(camera=True, resident=True))):
            with self.assertRaises(ValueError):
                linux739.check_mode(invalid, self.pins)

    def test_manifest_modes_and_forged_metadata(self):
        def check(meta=None, info=None):
            meta = self.meta if meta is None else meta
            if info is not None:
                meta = meta | dict(hardware=info)
            linux739.check_mode(meta, self.pins)

        check()
        check(self.meta | dict(mode='ui-check'))
        check(self.meta | dict(mode='ui-check', probe='appgl'))
        check(self.meta | dict(bilinear=True))
        for field in ('desktop_check', 'apps_check', 'motion_check', 'performance'):
            check(self.meta | dict(mode='ui-check', bilinear=True, **{field: True}))
        for invalid in (dict(bilinear=1), dict(bilinear=False),
                        dict(retina=True, bilinear=True), dict(probe='density', bilinear=True)):
            with self.assertRaisesRegex(ValueError, 'bilinear'):
                check(self.meta | invalid)
        check(self.meta | dict(mode='ui-check', desktop_check=True))
        check(self.meta | dict(mode='ui-check', desktop_check=True, keyboard_bands=True))
        for invalid in (dict(keyboard_slide=True), dict(desktop_check=True, keyboard_slide=True),
                        dict(desktop_check=True, keyboard_bands=True, keyboard_slide=1),
                        dict(desktop_check=True, keyboard_bands=True, keyboard_slide=True)):
            with self.assertRaisesRegex(ValueError, 'keyboard slide'):
                check(self.meta | dict(mode='ui-check') | invalid)
        for invalid in (dict(keyboard_bands=True), dict(desktop_check=True, keyboard_bands=1),
                        dict(apps_check=True, keyboard_bands=True)):
            with self.assertRaisesRegex(ValueError, 'keyboard bands'):
                check(self.meta | dict(mode='ui-check') | invalid)
        slot = dict(bytes=1024, sha256='a'*64)
        for key in ('desktop_check', 'apps_check', 'motion_check'):
            check(self.meta | dict(mode='ui-check', **{key: True}))
        power_info = self.info | dict(resident=True, rom=dict(source='usb'))
        check(self.meta | dict(mode='ui-check', power_check=True, hardware=power_info))
        check(self.meta | dict(hardware=power_info))
        check(self.meta | dict(mode='ui-check', power_check=True, hardware=power_info, bilinear=True))
        standalone_info = self.info | dict(resident=True, rom=dict(source='partition', bank=1))
        standalone = (self.meta | dict(mode='standalone', usb_id=None, hardware=standalone_info,
                                       companion='a'*64, companion_touch=True,
                                       companion_id='HT6ABCDEF0123'))
        check(standalone)
        check(standalone | dict(mydocs=dict(pin='b'*64, create=True)))
        survey_info = dict(wifi=False, desktop=True, mcompositor=True, retail_ui=True,
                           storage_survey=True, boot_audit=True, seconds=120)
        check(self.meta | dict(hardware=survey_info))
        check(self.meta | dict(hardware=survey_info | dict(userdata_check=True)))
        plain_info = dict(wifi=False, seconds=120, storage_survey=True, boot_audit=True)
        check(self.meta | dict(hardware=dict(wifi=False, seconds=120,
                                             storage_survey=True, boot_audit=True),
                               rescue_copy='a'*64))
        check(self.meta | dict(hardware=dict(wifi=False, seconds=120), maintenance={}))
        check(self.meta | dict(hardware=self.info | dict(startup_muted=True)))
        check(self.meta | dict(feedback_test=True))
        check(self.meta | dict(kernel_source='packages'))
        # Unmarked historical manifests and the original lock remain 6.16.7.
        old = self.meta | dict(kernel_release=linux739.LEGACY_RELEASE,
                               kernel_sha256=self.lock['vmlinuz'], dtb_sha256=self.lock['dtb'])
        check(old)
        unmarked = dict(old)
        unmarked.pop('kernel_release')
        check(unmarked)
        check(dict(kernel_sha256=self.lock['vmlinuz']))
        check(old | dict(mode='ui-check', probe='launch', trace_version=1, hot_time=[slot]))
        for extra in (dict(mode='standalone', usb_id=None), dict(mode='standalone'),
                      dict(usb_id=None), dict(usb_id=''), dict(kernel_release='other'),
                      dict(kernel_release=linux739.LEGACY_RELEASE),
                      dict(kernel_sha256=self.lock['vmlinuz']), dict(dtb_sha256=self.lock['dtb']),
                      dict(panel_state=False), dict(panel_state=1),
                      dict(ams641rw=False), dict(module_trials={}), dict(live_session={}),
                      dict(hot_time=[]), dict(panel_driver='split'), dict(driver_cycle=True),
                      dict(crash_review_utc=1700000000), dict(mydocs={}),
                      dict(maintenance={}), dict(rescue_copy='a'*64), dict(companion='a'*64),
                      dict(companion='a'*64, companion_touch=True, companion_id='HT6ABCDEF0123'),
                      dict(feedback_test=True, mode='ui-check'),
                      dict(desktop_check=True, probe='appgl', mode='ui-check'),
                      dict(mode='ui-check', power_check=True),
                      dict(app_cycle=True), dict(shell_views=True), dict(wait_on_usb=True),
                      dict(kernel_power=True), dict(trace_version=1, mode='ui-check'),
                      dict(probe='unknown', mode='ui-check'),
                      dict(unknown='x'), dict(kernel_source='other'),
                      dict(kernel_bundle='/bundle'), dict(kernel_bundle=5),
                      dict(desktop_check=1),
                      dict(mode='diagnostic')):
            with self.subTest(fields=extra.keys()), self.assertRaises(ValueError):
                check(self.meta | extra)
        for extra in (dict(wifi=True), dict(wifi='no'), dict(modem_check='preflight'),
                      dict(usb_network=True), dict(acoustic_check=True), dict(embedded=True),
                      dict(manual_wifi=True), dict(modem_ipa=True), dict(host_recheck=True),
                      dict(wifi_scan_only=True), dict(wifi_driver_only=True),
                      dict(wifi_connection_only=True), dict(station_events=True),
                      dict(resident=False), dict(resident=True),
                      dict(resident=True, rom=dict(source='partition')),
                      dict(rom=dict(source='usb')), dict(storage_survey=True),
                      dict(boot_audit=True), dict(userdata_check=True),
                      dict(unknown=True), dict(mcompositor=False), dict(retail_ui=False),
                      dict(desktop=False)):
            with self.subTest(info=extra.keys()), self.assertRaises(ValueError):
                check(self.meta | dict(hardware=self.info | extra))
        for hot in ([slot], [slot, slot], [dict(slot, bytes=512)],
                    [dict(slot, sha256='A'*64)]):
            with self.subTest(hot_time=len(hot)), self.assertRaisesRegex(
                    ValueError, 'retired'):
                check(self.meta | dict(mode='ui-check', probe='launch', trace_version=2,
                                       hot_time=hot))
        # Missing fields and mismatched versions.
        for meta in (self.meta | dict(hardware=self.info | dict(retail_ui=False)),
                     self.meta | dict(hardware=dict(wifi=False, desktop=True, retail_ui=True)),
                     self.meta | dict(kernel_release=linux739.LEGACY_RELEASE),
                     self.meta | dict(dtb_sha256=self.lock['dtb'])):
            with self.assertRaises(ValueError):
                check(meta)
        # Storage, rescue and maintenance matrices.
        negatives = [
            (self.meta | dict(hardware=survey_info | dict(boot_audit=False)), 'boot audit'),
            (self.meta | dict(hardware=survey_info, companion='a'*64, companion_touch=True),
             'storage survey'),
            (self.meta | dict(hardware=survey_info, probe='appgl'), 'storage survey'),
            (self.meta | dict(hardware=survey_info | dict(resident=True, rom=dict(source='usb'))),
             'storage survey'),
            (self.meta | dict(hardware=survey_info | dict(unknown=True)), 'storage survey'),
            (self.meta | dict(hardware=plain_info | dict(userdata_check=True)), 'storage survey'),
            (self.meta | dict(hardware=plain_info), 'rescue_copy'),
            (self.meta | dict(hardware=plain_info | dict(boot_audit=False)), 'rescue_copy'),
            (self.meta | dict(hardware=dict(wifi=False, seconds=120, storage_survey=True)),
             'non-desktop storage survey'),
            (self.meta | dict(hardware=plain_info | dict(mcompositor=True)), 'non-desktop'),
            (self.meta | dict(hardware=plain_info, rescue_copy='a'*64, maintenance={}),
             'maintenance'),
            (self.meta | dict(hardware=plain_info, rescue_copy='a'*64, mydocs={}), 'non-desktop'),
            (self.meta | dict(hardware=dict(wifi=False, seconds=120), maintenance={},
                              rescue_copy='a'*64), 'maintenance'),
            (self.meta | dict(hardware=dict(wifi=False, seconds=120), maintenance=1),
             'maintenance'),
            (self.meta | dict(hardware=self.info | dict(wifi=False, rom=dict(source='partition')),
                              mode='standalone', usb_id=None), 'standalone'),
            (dict(standalone, companion=None), 'companion'),
            (dict(standalone, companion_id=None), 'companion'),
            (dict(standalone, companion_touch=None), 'companion'),
            (dict({k: v for k, v in standalone.items()
                   if k not in ('companion', 'companion_touch', 'companion_id')},
                  mydocs={}), 'MyDocs'),
            (dict(standalone, power_check=True), 'standalone'),
            (dict(standalone, probe='appgl'), 'standalone'),
            (self.meta | dict(hardware=survey_info, power_check=True), 'storage survey'),
        ]
        for meta, message in negatives:
            with self.subTest(negative=(meta.get('mode'), message)), \
                    self.assertRaisesRegex(ValueError, message):
                check(meta)

    def test_non_desktop_survey_requires_rescue_marker_on_build_and_manifest(self):
        lock = json.loads((SRC/'inputs.json').read_bytes())
        ordinary = self.build_args(mcompositor=None, storage_survey=True, boot_audit=True,
                                   session_seconds=120)
        with self.assertRaisesRegex(ValueError, r'--rescue-copy.*--mcompositor PREFIX'):
            linux739.configure(ordinary, lock)
        with self.assertRaisesRegex(ValueError, r'--rescue-copy.*--mcompositor PREFIX'):
            linux739.configure(self.build_args(mcompositor=None, storage_survey=True,
                                               session_seconds=120), lock)
        blocked = Path(self.tmp.name)/'blocked-survey'
        with redirect_stderr(io.StringIO()), \
                self.assertRaisesRegex(ValueError, r'--rescue-copy.*--mcompositor PREFIX'):
            build.main(['--rootfs', str(Path('original')), '--packages', str(self.packages),
                        '--out', str(blocked), '--hardware', 'hw',
                        '--panel-usb', 'HT6ABCDEF0123',
                        '--storage-survey', '--boot-audit'])
        self.assertFalse(blocked.exists())
        rescue = self.build_args(mcompositor=None, storage_survey=True, boot_audit=True,
                                 rescue_copy=True, session_seconds=120)
        self.assertEqual(linux739.configure(rescue, lock), linux739.RELEASE)
        maintenance = self.build_args(mcompositor=None, install_plan=Path('plan'),
                                      session_seconds=120)
        self.assertEqual(linux739.configure(maintenance, lock), linux739.RELEASE)

        info = dict(wifi=False, seconds=120, storage_survey=True, boot_audit=True)
        meta = self.meta | dict(hardware=info, rescue_copy='a'*64)
        linux739.verify(meta, lock)
        verify._check_manifest(meta, b'', lock)
        for name, broken, message in (
                ('removed-marker', {k: v for k, v in meta.items() if k != 'rescue_copy'},
                 'rescue_copy'),
                ('no-audit', meta | dict(hardware=info | dict(boot_audit=False)),
                 'rescue copy')):
            with self.subTest(manifest=name):
                with self.assertRaisesRegex(ValueError, message):
                    linux739.verify(broken, lock)
                with self.assertRaisesRegex(ValueError, message):
                    verify._check_manifest(broken, b'', lock)
        with self.assertRaisesRegex(ValueError, 'non-desktop'):
            verify._check_manifest(self.meta | dict(hardware=info), b'', lock)

    def test_direct_media_requires_a_configured_desktop_and_keeps_archived_panels(self):
        panel = self.meta | dict(upstart='networks', pr13_setup='configured', feedback=True)
        linux739.check_mode(panel, self.pins)
        linux739.check_mode(panel | dict(pr13_media=True), self.pins)
        linux739.check_mode(panel | dict(pr13_media=True, pr13_local_actions=True), self.pins)
        for changed in (dict(pr13_local_actions=True), dict(pr13_media=True, pr13_local_actions=1),
                        dict(mode='ui-check', probe='local_actions', pr13_media=True)):
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError, 'local actions'):
                linux739.check_mode(panel | changed, self.pins)
        for changed in (dict(pr13_media=1), dict(pr13_media=False), dict(pr13_media=True, pr13_layer={}),
                        dict(pr13_media=True, pr13_setup='fresh'), dict(pr13_media=True, upstart='hal'),
                        dict(mode='ui-check', probe='media')):
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError, 'packed media'):
                linux739.check_mode(panel | changed, self.pins)

    def test_manifest_rejections_are_explicit(self):
        # Keep the large negative matrix focused on expected failure classes.
        for meta in (
            self.meta | dict(mode='standalone'),
            self.meta | dict(usb_id=None),
            self.meta | dict(kernel_release='other'),
            self.meta | dict(kernel_release=linux739.LEGACY_RELEASE),
            self.meta | dict(kernel_sha256=self.lock['vmlinuz']),
            self.meta | dict(dtb_sha256=self.lock['dtb']),
            self.meta | dict(panel_state=False),
            self.meta | dict(module_trials={}),
            self.meta | dict(mydocs={}),
            self.meta | dict(maintenance={}),
            self.meta | dict(rescue_copy='a'*64),
            self.meta | dict(drive_dispatch_markers=True),
            self.meta | dict(unknown=True),
        ):
            with self.assertRaises(ValueError):
                linux739.check_mode(meta, self.pins)
        for info in (
            dict(wifi=True), dict(modem_check='preflight'), dict(usb_network=True),
            dict(embedded=True), dict(acoustic_check=True), dict(unknown=True),
            dict(storage_survey=True), dict(resident=True),
        ):
            with self.assertRaises(ValueError):
                linux739.check_mode(self.meta | dict(hardware=self.info | info), self.pins)
        with self.assertRaisesRegex(ValueError, 'missing'):
            linux739.verify(dict(kernel_sha256=self.pins['vmlinuz']), self.lock)
        fresh = json.loads((SRC/'inputs.json').read_bytes())
        linux739.verify(self.meta, fresh)
        self.assertNotIn('kernel.apk', fresh['packages'])
        self.assertEqual(fresh['packages']['kernel.tar']['release'], linux739.RELEASE)
        self.assertEqual(fresh['packages']['kernel.tar']['sha256'], self.pins['archive'])
        self.assertEqual(set(fresh['packages']['kernel.tar']['power']),
                         set(packages.POWER_MODULES))
        for name in packages.POWER_MODULES:
            self.assertEqual(fresh['packages']['kernel.tar']['power'][name],
                             self.pins['modules'][name+'.ko']['sha256'])

    def test_input_lock_remains_usable_for_archives_only(self):
        previous = json.loads((SRC/'inputs.json').read_bytes())
        old = previous['linux739']
        current = llvm739.current(old)
        self.assertEqual(old['board_sources'], current['board_sources'])
        self.assertEqual(old['sources'], current['sources'])
        self.assertEqual(old['panel_dtb'], current['panel_dtb'])
        self.assertNotEqual(old['vmlinuz'], current['vmlinuz'])
        self.assertEqual(current, llvm739.current(current))
        historical = self.meta | dict(kernel_sha256=old['vmlinuz'])
        linux739.verify(historical, previous)
        self.assertEqual(previous['packages']['kernel.tar']['sha256'], old['archive'])
        with self.assertRaisesRegex(ValueError, 'kernel'):
            linux739.check_mode(historical, current)
        with self.assertRaisesRegex(ValueError, 'kernel'):
            linux739.check_mode(self.meta, old)
        fresh = json.loads((SRC/'inputs.json').read_bytes())
        linux739.select(fresh)
        self.assertEqual(fresh['linux739'], current)
        self.assertNotEqual(fresh['packages']['kernel.tar'], previous['packages']['kernel.tar'])

    def test_drive_clean_capability_follows_original_manifest_validation(self):
        compressed = gzip.compress(b'\0' * 56 + b'ARMd')
        dtb = b'dtb'
        kernel = compressed + dtb
        header = bytearray(PAGE)
        struct.pack_into('<I', header, 8, len(kernel))
        data = bytes(header) + kernel
        run_id = 'HT6ABCDEF0124'
        base_init = b'/lib/dsme/iphb.so\n/lib/dsme/heartbeat.so\nMODE pulse=\n'
        markers = b'DRIVE dispatch_markers=1\nDRIVE temp_dispatch pid=%u gone=%d\n'

        def image(init, *, probe='drive_clean', release=linux739.RELEASE,
                  kernel_sha=None, dtb_sha=None, extra=None):
            tree = Tree()
            tree.file('init', init)
            tree.file('bin/xbridge', b'')
            tree.file('var/lib/dbus/machine-id', (sha(run_id.encode())[:32]+'\n').encode())
            meta = dict(
                mode='ui-check', probe=probe, usb_id='HT6ABCDEF0123', run_id=run_id,
                hardware=dict(wifi=False, desktop=True, mcompositor=True,
                              retail_ui=True, seconds=150),
                kernel_release=release,
                kernel_sha256=kernel_sha or self.pins['vmlinuz'],
                dtb_sha256=dtb_sha or self.pins['panel_dtb'],
                panel_state=True, ams641rw=True, bytes=len(data),
                sha256=sha(data), entries=tree.manifest())
            if extra:
                meta.update(extra)
            folder = Path(self.tmp.name)/'drive-clean'
            folder.mkdir(exist_ok=True)
            (folder/'boot.img').write_bytes(data)

            def fake_sha(value):
                if value == dtb:
                    return meta['dtb_sha256']
                if value == compressed:
                    return meta['kernel_sha256']
                return sha(value)

            return folder, tree, meta, fake_sha

        # Capability is derived only after the raw manifest passes linux739.verify.
        legacy_sha = next(iter(drive.LEGACY_INIT))
        for init, capability_sha, expected in (
                (base_init + markers, None, True),
                (base_init, legacy_sha, False)):
            raw = self.meta | dict(mode='ui-check', probe='drive_clean')
            if capability_sha is None:
                derived = verify._check_manifest(
                    raw, init, json.loads((SRC/'inputs.json').read_bytes()))
            else:
                with patch.object(drive, 'sha', return_value=capability_sha):
                    derived = verify._check_manifest(
                        raw, init, json.loads((SRC/'inputs.json').read_bytes()))
            self.assertIs(derived['drive_dispatch_markers'], expected)
            self.assertNotIn('drive_dispatch_markers', raw)

        folder, tree, meta, fake_sha = image(base_init + markers)
        with patch.object(verify, 'sha', side_effect=fake_sha), \
                patch.object(verify, 'check_dtb'), \
                patch.object(verify, 'verified_tree', return_value=tree):
            with self.assertRaisesRegex(ValueError, 'wrong RAM display activation path'):
                verify._inspect_image(folder, meta, check_shader=False)
        self.assertNotIn('drive_dispatch_markers', meta)

        folder, tree, meta, fake_sha = image(base_init)
        with patch.object(verify, 'sha', side_effect=fake_sha), \
                patch.object(verify, 'check_dtb'), \
                patch.object(verify, 'verified_tree', return_value=tree), \
                patch.object(drive, 'sha', return_value=legacy_sha):
            with self.assertRaisesRegex(ValueError, 'wrong RAM display activation path'):
                verify._inspect_image(folder, meta, check_shader=False)
        self.assertNotIn('drive_dispatch_markers', meta)

        folder, tree, meta, fake_sha = image(base_init + markers, probe='drive')
        with patch.object(verify, 'sha', side_effect=fake_sha), \
                patch.object(verify, 'check_dtb'), \
                patch.object(verify, 'verified_tree', return_value=tree), \
                patch.object(drive, 'dispatch_marker_capability') as capability:
            with self.assertRaisesRegex(ValueError, 'wrong RAM display activation path'):
                verify._inspect_image(folder, meta, check_shader=False)
            capability.assert_not_called()
        self.assertNotIn('drive_dispatch_markers', meta)

        # A field written into the disk manifest is rejected before derivation.
        for release, kernel_sha, dtb_sha, field, message in (
                (linux739.RELEASE, None, None, True, 'unexpected 7.3.9 manifest fields'),
                (linux739.RELEASE, None, None, False, 'unexpected 7.3.9 manifest fields'),
                (linux739.LEGACY_RELEASE, 'a'*64, 'b'*64, False,
                 'unexpected Drive dispatch marker field')):
            folder, tree, meta, fake_sha = image(
                base_init + markers, release=release, kernel_sha=kernel_sha,
                dtb_sha=dtb_sha, extra={'drive_dispatch_markers': field})
            with patch.object(verify, 'sha', side_effect=fake_sha), \
                    patch.object(verify, 'check_dtb'), \
                    patch.object(verify, 'verified_tree', return_value=tree), \
                    patch.object(drive, 'dispatch_marker_capability') as capability:
                with self.assertRaisesRegex(ValueError, message):
                    verify._inspect_image(folder, meta, check_shader=False)
                capability.assert_not_called()
            self.assertIs(meta['drive_dispatch_markers'], field)

    def test_cross_version_evidence_cannot_mix(self):
        # Same-kernel comparison accepts unmarked historical manifests as 6.16.7.
        first = dict(kernel_release=linux739.LEGACY_RELEASE,
                     kernel_sha256='a'*64, dtb_sha256='b'*64)
        second = dict(first)
        self.assertTrue(linux739.same_kernel(first, second))
        self.assertTrue(linux739.same_kernel({k: v for k, v in first.items()
                                              if k != 'kernel_release'}, first))
        self.assertFalse(linux739.same_kernel(
            first, dict(first, kernel_release=linux739.RELEASE)))
        self.assertFalse(linux739.same_kernel(first, dict(first, kernel_sha256='c'*64)))

        # ROM feasibility rejects a cross-version rehearsal.
        wire = b'known test payload'
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            info = dict(wifi=False, seconds=120, bytes=len(wire), sha256=sha(wire))
            trial = rom.save(Path(a), wire, info, source='usb', seed=None)
            native = rom.save(Path(b), wire, info, source='partition', seed=rom.MIN_SEED)
        base = dict(bytes=59000000, sha256='0'*64)
        candidate = base | dict(mode='standalone', hardware=info | dict(rom=native, resident=True),
                                kernel_release=linux739.RELEASE, kernel_sha256='a'*64, dtb_sha256='b'*64)
        rehearsal = base | dict(mode='panel', hardware=info | dict(rom=trial, resident=True),
                                kernel_release=linux739.RELEASE, kernel_sha256='a'*64, dtb_sha256='b'*64)
        cap = {key: rom.BOOT_CAPACITY if 'boot' in key else rom.CAPACITY
               for key in ('boot_a', 'boot_b', 'system_a', 'system_b', 'vendor_a', 'vendor_b', 'userdata')}
        survey = {key: dict(bytes=n, type='android' if 'boot' in key else 'ext')
                  for key, n in cap.items()}
        cross = rehearsal | dict(kernel_sha256='c'*64)
        with self.assertRaisesRegex(ValueError, 'rehearsal does not match candidate'):
            rom.feasibility(candidate, cross, survey, cap, 'a')
        with self.assertRaisesRegex(ValueError, 'kernel'):
            check_rom.compare_sessions(candidate, cross)

        # Commission maintenance tools must use the candidate's kernel.
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder/'receipt.json').write_text(json.dumps(dict(build=str(folder))))
            with patch.object(verify, 'check_build', return_value=self.meta):
                with self.assertRaisesRegex(ValueError, 'kernel differs'):
                    commission.check_step(folder, 'boot', {}, {}, expected=self.meta | dict(
                        kernel_sha256='c'*64))
        # MyDocs survey and companion rehearsal bind the selected kernel.
        with patch.object(check_rom, 'evidence', return_value=(
                self.meta | dict(usb_id='HT6ABCDEF0123', hardware=self.info | dict(userdata_check=True),
                                 kernel_sha256='c'*64),
                {'partitions': {'userdata': dict(type='f2fs', bytes=118112366592)},
                 'userdata_check': dict(encrypted=False, superblock=0, checkpoint=0,
                                        free_mib=100, pin='a'*64)},
                rescue.RESIDENT)):
            with self.assertRaisesRegex(ValueError, 'kernel'):
                resident.mydocs_evidence(folder, folder, 'HT6ABCDEF0123',
                                         release=linux739.RELEASE, lock=self.lock)
        rehearsal_meta = dict(
            mode='panel', chinese=True, ams641rw=True, companion='1'*64, companion_touch=True,
            hardware=dict(mcompositor=True, wifi=False, resident=True, desktop=True,
                          retail_ui=True, rom=dict(source='usb'), seconds=150),
            kernel_release=linux739.RELEASE, kernel_sha256='a'*64, dtb_sha256='b'*64)
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(verify, 'check_build', return_value=rehearsal_meta):
            with self.assertRaisesRegex(ValueError, 'kernel'):
                companion_link.rehearsal_pair(Path(tmp), 150, release=linux739.RELEASE,
                                              lock=self.lock)

    def test_board_accepts_dedicated_non_desktop_739_modes(self):
        mode = board.mode_for(linux739.RELEASE, dict(wifi=False, seconds=120),
                              ams=True, panel_state=True)
        self.assertEqual(mode.release, linux739.RELEASE)
        self.assertFalse(mode.desktop)
        groups = board.expected_groups(mode)
        self.assertNotIn('sensors', groups)
        self.assertEqual(list(groups), ['common', 'audio'])
        for info in (dict(wifi=True, seconds=120), dict(wifi=False, seconds=120, usb_network=True),
                     dict(wifi=False, seconds=120, embedded=True),
                     dict(wifi=False, seconds=120, acoustic_check=True),
                     dict(wifi=False, seconds=120, mcompositor=True)):
            with self.subTest(info=info), self.assertRaises(ValueError):
                board.mode_for(linux739.RELEASE, info, ams=True)
        with self.assertRaises(ValueError):
            board.mode_for(linux739.RELEASE, dict(wifi=False, seconds=120), ams=False)

    def test_mode_flags_keep_kernel_and_mydocs_combinations_separate(self):
        pin = 'a'*64
        storage = dict(pin=pin, create=True)
        self.assertEqual(build.mode_init_flags(linux739.RELEASE, True, False), ['-DFAJITA_FB_ACTIVATE=1'])
        self.assertEqual(build.mode_init_flags(linux739.RELEASE, False, False), [])
        self.assertEqual(build.mode_init_flags(linux739.RELEASE, True, True), [
            '-DMYDOCS_CHECK=1', '-DFAJITA_FB_ACTIVATE=1'])
        self.assertEqual(build.mode_init_flags(linux739.RELEASE, True, False, storage), [
            '-DFAJITA_FB_ACTIVATE=1', '-DMYDOCS_PIN="'+pin+'"', '-DMYDOCS_CREATE=1'])
        for release in (linux739.LEGACY_RELEASE, None, 'other'):
            with self.subTest(retired=release), self.assertRaisesRegex(ValueError, '7.3.9'):
                build.mode_init_flags(release, True, False)
        with self.assertRaisesRegex(ValueError, 'one MyDocs'):
            build.mode_init_flags(linux739.RELEASE, True, True, storage)

    def test_complete_offline_driver_set_and_audio_order(self):
        old = hardware.groups(False)['audio'].copy()
        groups = hardware.groups(False, wcd_common=True)
        audio = groups['audio']
        pos = audio.index('snd-soc-wcd934x')
        self.assertEqual(audio[pos-2:pos], ['soundwire-bus', 'snd-soc-wcd-common'])
        self.assertEqual(hardware.groups(False)['audio'], old)
        linux739.select(self.lock)
        modules = self.pins['modules']
        for name in ['algif_hash', *groups['common'], *audio]:
            filename = name+'.ko'
            self.assertEqual(self.lock['hardware']['modules'][filename], modules[filename]['sha256'])
        expected = set(self.lock['modules']) | {name+'.ko' for name in (
            *groups['common'], *audio, *packages.POWER_MODULES, 'fastrpc', 'algif_hash', 'uinput',
            'fajita_ams641rw', 'fajita_panel_state', 'fajita_vibra', 'fajita_apds', 'fajita_accel')}
        self.assertEqual(set(modules), expected)

    def test_select_uses_explicit_kernel_tar_and_strict_power(self):
        lock = json.loads((SRC/'inputs.json').read_bytes())
        self.assertIn('kernel.apk', lock['packages'])
        self.assertNotIn('kernel.tar', lock['packages'])
        linux739.select(lock)
        self.assertNotIn('kernel.apk', lock['packages'])
        pin = lock['packages']['kernel.tar']
        self.assertEqual(pin['release'], linux739.RELEASE)
        self.assertEqual(pin['sha256'], self.pins['archive'])
        self.assertEqual(set(pin['power']), set(packages.POWER_MODULES))
        for name in packages.POWER_MODULES:
            self.assertEqual(pin['power'][name], self.pins['modules'][name+'.ko']['sha256'])
        # The input lock keeps its original historical package pin.
        raw = json.loads((SRC/'inputs.json').read_bytes())
        self.assertIn('kernel.apk', raw['packages'])
        self.assertNotIn('kernel.tar', raw['packages'])
        # Selection also succeeds when the in-memory package map has neither key.
        lock['packages'].pop('kernel.tar')
        self.assertNotIn('kernel.apk', lock['packages'])
        linux739.select(lock)
        self.assertIn('kernel.tar', lock['packages'])
        self.assertNotIn('kernel.apk', lock['packages'])

    def test_verify_payload_requires_739_power_pins_without_legacy_fallback(self):
        names = tuple(packages.POWER_MODULES)
        raw = {name: b'data-'+name.encode() for name in names}
        tree = Tree()
        modules = {}
        for name, data in raw.items():
            tree.file(name+'.ko', data, 0o600)
            modules[name+'.ko'] = sha(data)
        power = {name: modules[name+'.ko'] for name in names}
        lock = dict(vmlinuz=sha(b'kernel'), dtb=sha(b'dtb'), modules=modules,
                    packages={'kernel.tar': dict(release=linux739.RELEASE, sha256='a'*64,
                                                 power=power)})
        packages.verify_payload(tree, lock, b'kernel', b'dtb', True)
        for missing in names:
            shortened = {name: digest for name, digest in power.items() if name != missing}
            broken = lock | {'packages': {'kernel.tar': lock['packages']['kernel.tar'] | {
                'power': shortened}}}
            with self.subTest(missing=missing), self.assertRaisesRegex(
                    ValueError, r'7\.3\.9 power module pins'):
                packages.verify_payload(tree, broken, b'kernel', b'dtb', True)
        old_only = lock | {'packages': {'kernel.apk': dict(
            release=linux739.RELEASE, sha256='a'*64, power=power)}}
        with self.assertRaisesRegex(ValueError, r'kernel\.tar'):
            packages.verify_payload(tree, old_only, b'kernel', b'dtb', True)
        # Historical 6.16.7 verification keeps using the old verified digests.
        with patch.dict(packages.POWER_MODULES, {'old-power': (sha(b'old'), b'')}, clear=True):
            old_tree = Tree()
            old_tree.file('old-power.ko', b'old', 0o600)
            old_lock = dict(vmlinuz=sha(b'kernel'), dtb=sha(b'dtb'),
                            modules={'old-power.ko': sha(b'old')},
                            packages={'kernel.apk': {'source': 'legacy.apk',
                                                     'sha256': 'a'*64}})
            packages.verify_payload(old_tree, old_lock, b'kernel', b'dtb', True)

    def test_module_and_container_are_independently_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'kernel.tar'
            ok_module = board_fixture.build_module('ok', linux739.RELEASE)
            old_module = board_fixture.build_module('old', linux739.LEGACY_RELEASE)
            with tarfile.open(path, 'x:') as archive:
                for name, data in [('ok', ok_module), ('old', old_module)]:
                    info = tarfile.TarInfo('modules/'+name+'.ko')
                    info.size = len(data)
                    archive.addfile(info, io.BytesIO(data))
            pin = dict(release=linux739.RELEASE, sha256=sha(path.read_bytes()))
            with packages.kernel_archive(path, pin) as archive:
                names = archive.getnames()
                self.assertEqual(packages.kernel_module(archive, names, pin, 'ok'), ok_module)
                with self.assertRaisesRegex(ValueError, 'kernel mismatch'):
                    packages.kernel_module(archive, names, pin, 'old')
            path.write_bytes(b'wrong')
            with self.assertRaisesRegex(ValueError, 'archive'):
                packages.kernel_archive(path, pin)

    def test_real_config_keeps_arm32_hardware_modes_and_radio_off(self):
        pins = self.pins
        root = SRC/'kernel739'
        actual = {path.relative_to(root).as_posix() for path in root.rglob('*')
                  if path.is_file() or path.is_symlink()}
        self.assertEqual(actual, set(pins['board_sources']) | {'fajita.config'})
        self.assertFalse(any(path.is_symlink() for path in root.rglob('*')))
        config, _ = build_linux739.board_inputs(root, pins)
        self.assertEqual(config, (root/'fajita.config').read_bytes())
        self.assertEqual(sha(config), pins['config'])
        values = board.parse_config(config)
        mode = board.mode_for(
            linux739.RELEASE, dict(desktop=True, mcompositor=True, wifi=False),
            ams=True, panel_state=True, haptics=True, kernel_power=True)
        board.verify_config_values(values, mode)
        for key in ('ARM64_4K_PAGES', 'COMPAT', 'KUSER_HELPERS', 'RELR', 'RD_XZ',
                    'USB_CONFIGFS_ACM', 'REGULATOR_QCOM_REFGEN', 'TASK_DELAY_ACCT',
                    'DEBUG_INFO_NONE', 'CPU_IDLE_GOV_TEO', 'CRYPTO_USER_API_AEAD',
                    'CRYPTO_USER_API', 'IKCONFIG', 'F2FS_FS', 'NETFILTER_NETLINK',
                    'MULTIPLEXER', 'CRYPTO_LIB_CURVE25519_GENERIC'):
            with self.subTest(enabled=key):
                self.assertEqual(values.get(key), 'y')
        for key in ('CRYPTO_USER_API_HASH', 'SND_SOC_TFA98XX', 'QCOM_FASTRPC'):
            with self.subTest(module=key):
                self.assertEqual(values.get(key), 'm')
        for key in ('LOCALVERSION_AUTO', 'DEBUG_INFO_DWARF_TOOLCHAIN_DEFAULT',
                    'DEBUG_INFO_REDUCED', 'KALLSYMS_ALL', 'KVM', 'XEN',
                    'FUNCTION_TRACER', 'WERROR', 'QCOM_Q6V5_MSS', 'QCOM_IPA',
                    'ATH10K', 'ATH10K_SNOC', 'INPUT_QCOM_PMI8998_HAPTICS',
                    'DRM_PANEL_SAMSUNG_S6E3FC2X01', 'IPV6',
                    'NETFILTER_XT_TARGET_TCPMSS', 'NETFILTER_XT_MATCH_TCPMSS',
                    'CPU_IDLE_GOV_MENU'):
            with self.subTest(disabled=key):
                self.assertIn(values.get(key), (None, 'n'))

    def test_board_inputs_reject_changed_missing_and_extra_files(self):
        pins = self.pins
        root = SRC/'kernel739'

        def copy_tree(folder):
            target = Path(folder)/'kernel739'
            shutil.copytree(root, target)
            return target

        with self.subTest(case='config-pin'):
            with self.assertRaises(ValueError):
                build_linux739.board_inputs(root, dict(pins, config='0'*64))
        with self.subTest(case='source-pin'):
            changed = dict(pins)
            changed['board_sources'] = dict(pins['board_sources'])
            name = next(name for name in changed['board_sources'] if name.startswith('tfa98xx/'))
            changed['board_sources'][name] = '0'*64
            with self.assertRaises(ValueError):
                build_linux739.board_inputs(root, changed)
        for case, mutate in (
                ('changed-config', lambda folder: (folder/'fajita.config').write_bytes(
                    (folder/'fajita.config').read_bytes()+b'\n')),
                ('missing-config', lambda folder: (folder/'fajita.config').unlink()),
                ('changed-source', lambda folder: (folder/'fajita_vibra.c').write_bytes(
                    (folder/'fajita_vibra.c').read_bytes()+b'/* changed */\n')),
                ('missing-source', lambda folder: (folder/'fajita_vibra.c').unlink()),
                ('extra-root-file', lambda folder: (folder/'extra.c').write_bytes(b'extra\n')),
                ('extra-nested-file', lambda folder: (folder/'tfa98xx'/'extra.c').write_bytes(
                    b'extra\n'))):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                tree = copy_tree(tmp)
                mutate(tree)
                with self.assertRaises(ValueError):
                    build_linux739.board_inputs(tree, pins)

    def test_board_inputs_reject_symlinks_and_path_traversal(self):
        pins = self.pins
        root = SRC/'kernel739'

        def copy_tree(folder):
            target = Path(folder)/'kernel739'
            shutil.copytree(root, target)
            return target

        with tempfile.TemporaryDirectory() as tmp:
            tree = copy_tree(tmp)
            outside = Path(tmp)/'outside-source.c'
            outside.write_bytes((tree/'fajita_vibra.c').read_bytes())
            # Replace a real source and the config with matching-looking links.
            source = tree/'fajita_vibra.c'
            source.unlink()
            source.symlink_to(outside)
            with self.subTest(symlink='source'), self.assertRaisesRegex(
                    ValueError, 'symlink in kernel739 board inputs'):
                build_linux739.board_inputs(tree, pins)
            source.unlink()
            source.write_bytes(outside.read_bytes())
            config = tree/'fajita.config'
            original = config.read_bytes()
            external = Path(tmp)/'outside.config'
            external.write_bytes(original)
            config.unlink()
            config.symlink_to(external)
            with self.subTest(symlink='config'), self.assertRaisesRegex(
                    ValueError, 'symlink in kernel739 board inputs'):
                build_linux739.board_inputs(tree, pins)

        with tempfile.TemporaryDirectory() as tmp:
            tree = copy_tree(tmp)
            external = Path(tmp)/'outside-tfa98xx'
            shutil.move(str(tree/'tfa98xx'), external)
            (tree/'tfa98xx').symlink_to(external, target_is_directory=True)
            with self.subTest(symlink='directory'), self.assertRaisesRegex(
                    ValueError, 'symlink in kernel739 board inputs'):
                build_linux739.board_inputs(tree, pins)

        with tempfile.TemporaryDirectory() as tmp:
            tree = copy_tree(tmp)
            link = Path(tmp)/'kernel739-link'
            link.symlink_to(tree, target_is_directory=True)
            with self.subTest(symlink='root'), self.assertRaisesRegex(
                    ValueError, 'invalid kernel739 board input directory'):
                build_linux739.board_inputs(link, pins)

        with tempfile.TemporaryDirectory() as tmp:
            tree = copy_tree(tmp)
            escape = Path(tmp)/'outside.c'
            escape.write_bytes(b'outside\n')
            digest = sha(escape.read_bytes())
            victim = next(name for name in pins['board_sources']
                          if name.startswith('tfa98xx/'))
            for key in ('../outside.c', 'tfa98xx/../../outside.c', str(escape)):
                with self.subTest(traversal=key):
                    changed = dict(pins)
                    changed['board_sources'] = dict(pins['board_sources'])
                    del changed['board_sources'][victim]
                    changed['board_sources'][key] = digest
                    self.assertEqual(len(changed['board_sources']), 38)
                    with self.assertRaises(ValueError) as caught:
                        build_linux739.board_inputs(tree, changed)
                    self.assertRegex(str(caught.exception), 'path')
                    self.assertNotIn('board sources', str(caught.exception))
            self.assertEqual(escape.read_bytes(), b'outside\n')

        with tempfile.TemporaryDirectory() as tmp:
            tree = copy_tree(tmp)
            changed = dict(pins)
            changed['board_sources'] = dict(pins['board_sources'])
            victim = next(name for name in changed['board_sources']
                          if name.startswith('tfa98xx/') and name != 'tfa98xx/tfa98xx.c')
            digest = changed['board_sources'].pop(victim)
            changed['board_sources']['tfa98xx/TFA98XX.c'] = digest
            self.assertEqual(len(changed['board_sources']), 38)
            with self.subTest(collision='case'), self.assertRaisesRegex(
                    ValueError, 'duplicate kernel739 board source path with different case'):
                build_linux739.board_inputs(tree, changed)

    def test_builder_has_no_legacy_source_or_apk_options(self):
        out = io.StringIO()
        with patch.object(sys, 'argv', ['build_linux739.py', '--help']), \
                redirect_stdout(out), redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as stop:
                build_linux739.main()
        self.assertEqual(stop.exception.code, 0)
        text = out.getvalue()
        self.assertIn('--inputs', text)
        self.assertIn('--out', text)
        for token in ('--old-source', '--kernel-apk', '6.16.7'):
            self.assertNotIn(token, text)
        root = Path(self.tmp.name)
        base = ['--inputs', str(root/'inputs'),
                '--llvm', str(root/'llvm'), '--make', str(root/'make'),
                '--out', str(root/'out')]
        missing = root/'missing-legacy'
        with patch.object(build_linux739, 'build') as build_call, \
                patch.object(build_linux739.host_work, 'REGISTRY', root/'.harmattan-tmp'), \
                patch('shutil.disk_usage') as disk, \
                patch.dict(os.environ, {'SDM_SOURCE': str(missing),
                                        'LINUX_INPUTS': str(missing)}), \
                patch.object(sys, 'argv', ['build_linux739.py', *base]):
            disk.return_value.free = (build_linux739.host_resources.RESERVE+7) << 30
            build_linux739.main()
            build_call.assert_called_once()
            args = build_call.call_args.args[0]
            self.assertFalse(hasattr(args, 'old_source'))
            self.assertFalse(hasattr(args, 'kernel_apk'))
        for option in ('--old-source', '--kernel-apk'):
            with self.subTest(option=option), \
                    patch.object(build_linux739, 'build') as build_call, \
                    patch.object(sys, 'argv', ['build_linux739.py', *base, option,
                                               str(root/'old')]), \
                    redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    build_linux739.main()
                build_call.assert_not_called()

    def test_pd_mapper_finds_every_remoteproc_directory(self):
        names = {dsp: f'qcom/sdm845/oneplus6/{dsp}.mbn'
                 for dsp in ('adsp', 'cdsp', 'slpi')}

        def make(node_names, statuses=None):
            statuses = statuses or {}

            def node(compatible, firmware, status='okay'):
                props = [('compatible', compatible.encode()+b'\0'),
                         ('firmware-name', (firmware + '\0').encode())]
                if status is not None:
                    props.append(('status', (status + '\0').encode()))
                return {'props': props, 'children': []}

            children = [
                ('remoteproc-adsp',
                 node('qcom,sdm845-adsp-pas',
                      node_names['adsp'], statuses.get('adsp', 'okay'))),
                ('remoteproc-cdsp',
                 node('qcom,sdm845-cdsp-pas',
                      node_names['cdsp'], statuses.get('cdsp', 'okay'))),
                ('soc@0', {'props': [], 'children': [
                    ('remoteproc@5c00000',
                     node('qcom,sdm845-slpi-pas',
                          node_names['slpi'], statuses.get('slpi', 'okay')))]}),
            ]
            return board_fixture.build_fdt([], children)

        dtb = make(names)
        build_linux739.check_remote_firmware(dtb)
        for dsp in names:
            self.assertIn(f'&{dsp}_pas {{ firmware-name = "{names[dsp]}"; }};',
                          build_linux739.BOARD)
        for dsp in names:
            bad = dict(names)
            bad[dsp] = bad[dsp].replace('oneplus6', 'OnePlus/enchilada')
            with self.subTest(wrong_path=dsp), \
                    self.assertRaisesRegex(ValueError, 'remoteproc firmware'):
                build_linux739.check_remote_firmware(make(bad))
        swapped = dict(names)
        swapped['adsp'], swapped['slpi'] = swapped['slpi'], swapped['adsp']
        with self.assertRaisesRegex(ValueError, 'remoteproc firmware'):
            build_linux739.check_remote_firmware(make(swapped))
        with self.assertRaisesRegex(ValueError, 'remoteproc firmware'):
            build_linux739.check_remote_firmware(
                make(names, {'cdsp': 'disabled'}))

    def test_amplifier_exports_only_read_only_driver_state(self):
        pair = ''.join(f'debugfs_create_file("{key}-state", 0400, ...);\n'
                       f'.read = tfa98xx_dbgfs_{key}_state_get,\n' for key in ('fw', 'dsp'))
        tfa739.check_status(pair)
        for unsafe in (pair.replace('0400', '0600'), pair.replace('fw-state', 'other'),
                       pair.replace('dsp_state_get', 'fw_state_get'),
                       pair+'debugfs_create_file("rpc", 0400, ...);', pair+'device_create_bin_file(...);',
                       pair+'.write = tfa98xx_dbgfs_dsp_state_set,'):
            with self.subTest(unsafe=unsafe), self.assertRaisesRegex(ValueError, 'status interface'):
                tfa739.check_status(unsafe)

    def test_x_read_waits_for_a_free_scanout_slot(self):
        first = dict(kind='page', read_us=1, us=100)
        second = dict(kind='page', read_us=10, us=200)
        third = dict(kind='page', read_us=100, us=300)
        fourth = dict(kind='page', read_us=201, us=400)
        events = [first, second, dict(kind='swap'), third, fourth]
        linux739.check_read_queue(events)
        for bad in (events[:3], events[:3]+[third | dict(read_us=99), fourth],
                    events[:-1]+[fourth | dict(read_us=199)]):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'scanout queue'):
                linux739.check_read_queue(bad)

    def test_accelerometer_precedes_audio_and_retains_its_evdev_number(self):
        common = 'DRIVER group=common count=7 errno=0\n'
        sensors = 'DRIVER group=sensors count=3 errno=0\n'
        audio = 'DRIVER group=audio count=32 errno=0\n'
        groups = common+sensors+audio
        record = 'DSP accelerometer=input5/event5\n'
        for i in (0, 5, 6, 15):
            linux739.check_sensor_order(groups+record.replace('5', str(i)))
        for bad in (common+audio+sensors+record, common+sensors+record,
                    groups.replace('3 errno=0', '3 errno=1')+record):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'load order'):
                linux739.check_sensor_order(bad)
        for bad in ('', record*2, record.replace('5', '16'), record.replace('event5', 'event6')):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'unpaired'):
                linux739.check_sensor_order(groups+bad)

    def test_gallery_copy_retains_every_factory_name_and_relative_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            test = Path(tmp)/'test'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            SRC/'tests/gallery_seed.c', '-o', test], check=True)
            subprocess.run([test], cwd=tmp, check=True)

    def test_overlay_gallery_publishes_one_complete_photo_at_a_time(self):
        import toolchain
        with tempfile.TemporaryDirectory() as tmp:
            test = Path(tmp)/'order'
            subprocess.run([toolchain.rustc(), '--edition=2024', '-Dwarnings', '--test',
                            SRC/'gallery_order/lib.rs', '-o', test], check=True)
            subprocess.run([test], check=True, capture_output=True)
        root = b'/home/user/MyDocs/.gallery-pending\0'
        client = root + b'\0'.join([b'/org/freedesktop/Tracker1/Miner/Files/Index', b'IndexFile',
                                    b'org.freedesktop.Tracker1.Miner.Files.Index', b'setAutoStartService',
                                    b'libQtDBus.so.4', b'Autumn.jpg', b'Water-Drops.jpg', b'__lxstat', b'rename', b''])
        linux739.check_gallery_fixture(root, client, ordered=True)
        linux739.check_gallery_fixture(b'', b'', ordered=True, historical=True)
        for init, check in ((b'', client), (root, b''), (root, client.replace(b'IndexFile', b'indexfile')),
                            (root, client.replace(b'setAutoStartService', b''))):
            with self.assertRaises(ValueError):
                linux739.check_gallery_fixture(init, check, ordered=True, historical=True)
        with self.assertRaises(ValueError):
            linux739.check_gallery_fixture(b'', b'', ordered=True)
        with self.assertRaises(ValueError):
            linux739.check_gallery_fixture(root, client, ordered=False)

    def test_gallery_does_not_break_ties_by_changing_the_dates(self):
        names = [f'  Photo{i}.jpg' for i in range(7)]
        reference = '[OK] PR1.3 photo metadata rc=0\nResults:\n'+'\n'.join(names)+'\n\n'
        observed = '[OK] Observed creation dates rc=0\nResults:\n'+''.join(
            f'{name}, {i+1}, 2011-11-09T14:15:53Z\n' for i, name in enumerate(reversed(names)))+'\n'
        linux739.check_photo_dates(observed+reference)
        linux739.check_photo_dates(observed+reference, ordered=True)
        for changed in (observed.replace('Photo0', 'TMP').replace('Photo1', 'Photo0').replace('TMP', 'Photo1'),
                        observed.replace(', 1,', ', 9,')):
            linux739.check_photo_dates(changed+reference)
            with self.assertRaises(ValueError):
                linux739.check_photo_dates(changed+reference, ordered=True)
        for bad in ('', observed*2, observed.replace('53Z', '54Z', 1), observed.replace('2, ', '1, '),
                    observed.replace('Photo0', 'Another'), observed.replace('[OK]', '[FAIL]')):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'Gallery'):
                linux739.check_photo_dates(bad+reference)

    def test_keyboard_timestamps_are_actual_reads_and_keep_loop_latency_limits(self):
        trace = ('WM key_clock=0 loop=30260 begin_us=30269241 end_us=30269448\n'
                 'WM key_frame=0 ms=30269 keys=black\n'
                 'WM key_clock=1 loop=30489 begin_us=30489315 end_us=30489455\n'
                 'WM key_frame=1 ms=30489 keys=paint\n'
                 'WM key_paint ms=30489 keys=paint\n'
                 'WM key_clock=2 loop=30835 begin_us=30838603 end_us=30838775\n'
                 'WM key_frame=2 ms=30838 keys=settled\n'
                 'WM key_reads=175 longest_us=19200 scenes=24 waits=57\n'
                 'WM key_settled ms=30838 keys=settled\n')
        linux739.check_keyboard_clock(trace)
        for bad in (trace.replace('ms=30269', 'ms=30260'), trace.replace('loop=30835', 'loop=30839'),
                    trace.replace('key_clock=1', 'key_clock=2'), trace.replace('begin_us=', 'start='),
                    trace.replace('key_reads=175', 'key_reads=2'), trace.replace('key_reads=', 'count='),
                    trace.replace('19200', '0'), trace.replace('19200', '700000'),
                    trace.replace('19200', '1000'), trace+'WM key_reads=175 longest_us=19200 scenes=24 waits=57\n',
                    trace.replace(' scenes=24', ''), trace.replace('scenes=24', 'scenes=0'),
                    trace.replace('scenes=24', 'scenes=175'),
                    trace.replace(' waits=57', ''), trace.replace('waits=57', 'waits=151'),
                    trace.replace('end_us=30269448', 'end_us=30489316'),
                    trace.replace('end_us=30269448', 'end_us=30269240'), trace.split('\n', 1)[1],
                    trace.replace('key_paint ms=30489', 'key_paint ms=30861'),
                    trace.replace('key_settled ms=30838', 'key_settled ms=31261')):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'keyboard observation'):
                linux739.check_keyboard_clock(bad)

    def test_input_damage_is_independent_of_the_keyboard_pixel_observer(self):
        idle = 'WM ime_damage=0 waits=0 budget_us=0 elapsed_us=0\n'
        no_wait = idle.replace('damage=0', 'damage=20')
        busy = 'WM ime_damage=11 waits=2 budget_us=24000 elapsed_us=24110\n'
        linux739.check_ime_damage(idle, desktop=False)
        linux739.check_ime_damage(no_wait, desktop=True)
        linux739.check_ime_damage(busy, desktop=True)
        for bad in ('', idle, busy*2, busy+'WM ime_damage=?\n',
                    busy.replace('24000', '24001'), busy.replace('damage=11', 'damage=1'),
                    busy.replace('24110', '0'), busy.replace('24000', '0'),
                    no_wait.replace('elapsed_us=0', 'elapsed_us=200')):
            with self.assertRaisesRegex(ValueError, 'input damage'):
                linux739.check_ime_damage(bad, desktop=True)

    def test_launch_metrics(self):
        empty = ('WM launch n=0 cold=0 resume=0 switch=0 active_p50=0 flip_p50=0 settle_p50=0\n'
                 'WM response n=0 p50=0 p95=0 max=0\n')
        good = ('WM launch n=2 cold=1 resume=1 switch=0 active_p50=140 flip_p50=190 settle_p50=340\n'
                'WM launch_ms k=c,r a=140,150 f=190,210 s=340,500\n'
                'WM response n=2 p50=18 p95=45 max=45\n')
        good_inc = ('WM launch n=2 cold=1 resume=1 switch=0 active_p50=140 flip_p50=190 settle_p50=340 incomplete=1\n'
                    'WM launch_ms k=c,r a=140,150 f=190,210 s=340,500\n'
                    'WM response n=2 p50=18 p95=45 max=45\n')
        linux739.check_launch_metrics(empty)
        linux739.check_launch_metrics(good)
        linux739.check_launch_metrics(good_inc)
        for bad in (
            '',
            'WM launch n=1 cold=1 resume=0 switch=0 active_p50=200 flip_p50=100 settle_p50=300\n'
            'WM launch_ms k=c a=200 f=100 s=300\n'
            'WM response n=0 p50=0 p95=0 max=0\n',
            'WM launch n=1 cold=0 resume=0 switch=0 active_p50=100 flip_p50=100 settle_p50=100\n'
            'WM launch_ms k=c a=100 f=100 s=100\n'
            'WM response n=0 p50=0 p95=0 max=0\n',
            'WM launch n=2 cold=2 resume=0 switch=0 active_p50=140 flip_p50=190 settle_p50=340\n'
            'WM launch_ms k=c,r a=140,150 f=190,210 s=340,500\n'
            'WM response n=0 p50=0 p95=0 max=0\n',
            'WM launch n=2 cold=1 resume=1 switch=0 active_p50=140 flip_p50=190 settle_p50=340\n'
            'WM launch_ms k=c a=140 f=190 s=340\n'
            'WM response n=0 p50=0 p95=0 max=0\n',
            'WM launch n=0 cold=0 resume=0 switch=0 active_p50=0 flip_p50=0 settle_p50=0\n'
            'WM launch_ms k=c a=1 f=2 s=3\n'
            'WM response n=0 p50=0 p95=0 max=0\n',
            'WM launch n=0 cold=0 resume=0 switch=0 active_p50=0 flip_p50=0 settle_p50=0\n'
            'WM response n=1 p50=50 p95=40 max=60\n',
            good + 'WM response n=0 p50=0 p95=0 max=0\n',
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                linux739.check_launch_metrics(bad)

    def test_boost_summary(self):
        base = ('WM cpuidle cpu0=WFI:1,cpu-sleep-0-0:811 cpu4=WFI:1,cpu-sleep-1-0:885\n'
                'GOV cgroups ui=8 apps=1\n')
        good = (base + 'BOOST app=1 pid=300\n'
                'WM boost idle=5000 act=1000 launch=2000 tr=3 pro=1 dem=1 qos=1 gpu=1 err=0 off=0\n')
        idle = (base +
                'WM boost idle=5000 act=0 launch=0 tr=0 pro=0 dem=0 qos=0 gpu=0 err=0 off=0\n')
        linux739.check_boost(good, replay=True)
        linux739.check_boost(idle, replay=False)
        for bad in (
            '',
            idle,  # replay=True must reject all-zero counters
            base + 'GOV unavailable=mount errno=1\n'
            'WM boost idle=5000 act=1000 launch=2000 tr=2 pro=1 dem=1 qos=1 gpu=1 err=0 off=0\n',
            base + 'GOV assign_failed=/usr/bin/Xorg group=ui errno=13\n'
            'WM boost idle=5000 act=1000 launch=2000 tr=2 pro=1 dem=1 qos=1 gpu=1 err=0 off=0\n',
            'WM cpuidle cpu0=WFI:1 cpu4=WFI:1\nGOV cgroups ui=5 apps=1\n'
            'WM boost idle=5000 act=1000 launch=2000 tr=2 pro=1 dem=1 qos=1 gpu=1 err=0 off=0\n',
            'WM cpuidle cpu0=WFI:1 cpu4=WFI:1\nGOV cgroups ui=8 apps=0\n'
            'WM boost idle=5000 act=1000 launch=2000 tr=2 pro=1 dem=1 qos=1 gpu=1 err=0 off=0\n',
            base + 'BOOST app=1 pid=300\n'
            'WM boost idle=5000 act=1000 launch=2000 tr=2 pro=0 dem=0 qos=1 gpu=1 err=0 off=0\n',
            base + 'WM boost idle=5000 act=1000 launch=2000 tr=1 pro=1 dem=1 qos=1 gpu=1 err=0 off=0\n',
            base + 'WM boost idle=5000 act=1000 launch=2000 tr=2 pro=1 dem=1 qos=1 gpu=1 err=1 off=0\n',
            base + 'WM boost idle=5000 act=1000 launch=2000 tr=2 pro=1 dem=1 qos=1 gpu=1 err=0 off=4\n',
            base + 'WM boost idle=0 act=1000 launch=2000 tr=2 pro=1 dem=1 qos=1 gpu=1 err=0 off=0\n',
            good * 2,
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                linux739.check_boost(bad, replay=True)

    def test_movie_sink_reports_single_disabled_expose_redraw(self):
        line = 'MPI expose=0\n'
        linux739.check_movie_sink(line)
        for bad in ('', line*2, 'MPI expose=1\n', 'MPI expose=00\n', line+'MPI expose=1\n'):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'movie redraw'):
                linux739.check_movie_sink(bad)

    def test_playback_requires_full_q6asm_periods_and_real_progress(self):
        ring = 'AUDIO q6asm prepared=7680 period=960\n'
        flow = 'AUDIO flow written=15360 hw=7680 app=15360 state=3 peak=981\n'
        linux739.check_playback(ring+flow)
        linux739.check_playback((ring+flow)*2)
        for bad in (flow, ring, ring+flow*2, ring.replace('7680', '11520')+flow,
                    ring.replace('960', '1024')+flow, ring+flow.replace('7680', '0'),
                    ring+flow.replace('7680', '6720'), ring+flow.replace('7680', '7681'),
                    ring+flow.replace('15360', '15359'), ring+flow.replace('state=3', 'state=4')):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'Q6ASM'):
                linux739.check_playback(bad)

    def test_sdm845_display_only_changes_matching_drivers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clk = root/'drivers/clk/qcom/dispcc-sdm845.c'
            gmu = root/'drivers/gpu/drm/msm/adreno/a6xx_gmu.c'
            hfi = gmu.with_name('a6xx_hfi.c')
            clk.parent.mkdir(parents=True)
            gmu.parent.mkdir(parents=True)
            flags = '.flags = CLK_SET_RATE_PARENT | CLK_OPS_PARENT_ENABLE,\n\t\t.ops = &clk_pixel_ops,\n'
            other = flags.replace('clk_pixel_ops', 'clk_other_ops')
            call = ('\tret |= a6xx_gmu_rpmh_dep_votes_init(&gpu->pdev->dev, gmu->dep_arc_votes,\n'
                    '\t\tgmu->gpu_freqs, gmu->nr_gpu_freqs);')
            table = ('if (adreno_is_a8xx(adreno_gpu))\n\t\treturn a8xx_hfi_send_perf_table(gmu);\n'
                     'entry->data[base+1] = gmu->dep_arc_votes[i];\n')
            clk.write_text(flags+other)
            with self.assertRaisesRegex(ValueError, 'pixel clock'):
                build_linux739.sdm845_display(root)
            clk.write_text(flags*2+other)
            gmu.write_text('keep_gx();\n'+call+'\nkeep_cx();\n')
            hfi.write_text(table+'also_send(gmu->dep_arc_votes);')
            with self.assertRaisesRegex(ValueError, 'dependency vote'):
                build_linux739.sdm845_display(root)
            self.assertEqual(clk.read_text(), flags*2+other)
            hfi.write_text(table)
            build_linux739.sdm845_display(root)
            self.assertEqual(clk.read_text(), flags.replace(' | CLK_OPS_PARENT_ENABLE', '')*2+other)
            self.assertEqual(gmu.read_text(), 'keep_gx();\n\tif (adreno_is_a8xx(adreno_gpu))\n\t'
                             +call.replace('\n', '\n\t')+'\nkeep_cx();\n')
            self.assertEqual(hfi.read_text(), table)

    def test_bundle_rejects_missing_builtin_display_supply(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            obj = work/'obj'
            obj.mkdir()
            for mode, builtins in [
                ('m', 'kernel/drivers/regulator/qcom-refgen-regulator.ko'),
                ('y', 'kernel/drivers/regulator/qcom-rpmh-regulator.ko'),
            ]:
                (obj/'.config').write_text(f'\nCONFIG_REGULATOR_QCOM_REFGEN={mode}\n')
                (obj/'modules.builtin').write_text(builtins+'\n')
                with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, 'DSI reference supply'):
                    build_linux739.bundle(work, work/'bundle')
                self.assertFalse((work/'bundle').exists())
            (obj/'modules.builtin').write_text('kernel/drivers/regulator/qcom-refgen-regulator.ko\n')
            with self.assertRaisesRegex(ValueError, 'scheduler counters'):
                build_linux739.bundle(work, work/'bundle')
