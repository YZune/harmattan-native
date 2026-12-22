"""Offline selection, ABI and pairing restrictions for the 7.3.9 RAM kernel."""
from contextlib import redirect_stderr
import io
import json
from pathlib import Path
import shlex
import shutil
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
import build
import build_linux739
import board_fixture
import hardware
from image import sha
import linux739
import packages
import retail_ui
import tfa739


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

    def setUp(self):
        self.lock = json.loads((SRC/'inputs.json').read_bytes())
        self.pins = self.lock['linux739']
        self.args = dict(linux_739=Path('bundle'), panel_usb=True, hardware=True, mcompositor=True)
        self.info = dict(wifi=False, desktop=True, mcompositor=True)
        self.meta = dict(mode='panel', usb_id='paired', ams641rw=True, panel_state=True,
                         hardware=self.info, kernel_release=linux739.RELEASE,
                         dtb_sha256=self.pins['panel_dtb'], kernel_sha256=self.pins['vmlinuz'])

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

    def test_named_replay_expands_to_the_existing_739_flags(self):
        base = ['--rootfs', 'original', '--packages', 'packages', '--out', 'new']
        explicit = ['--linux-739', 'bundle']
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
            for flags in ([], [*explicit, '--session-seconds', '120'], [*explicit, '--retina'],
                          [*explicit, '--probe', 'appgl'], [*explicit, '--resident'],
                          [*explicit, '--performance'], [*explicit, '--threads'], [*explicit, '--rehearse-rom']):
                with self.assertRaises(SystemExit):
                    parse(*flags, '--replay-739', 'desktop')
                create.assert_not_called()
            with self.assertRaises(SystemExit):
                parse(*explicit, '--replay-739', 'power')

    def test_explicit_selection_only(self):
        original = self.lock['vmlinuz']
        linux739.configure(SimpleNamespace(), self.lock)
        linux739.verify(dict(kernel_sha256=original), self.lock)
        self.assertEqual(self.lock['vmlinuz'], hardware.CRASHDUMP_KERNEL)
        self.assertIn('6.16.7-sdm845 ', linux739.banner({}))
        args = SimpleNamespace(**self.args)
        linux739.configure(args, self.lock)
        self.assertEqual(args.ams641rw, Path('bundle/fajita_ams641rw.ko'))
        self.assertEqual(args.panel_state, Path('bundle/fajita_panel_state.ko'))
        self.assertNotEqual(self.lock['vmlinuz'], original)
        self.assertIn('7.3.9-sdm845 ', linux739.banner(self.meta))
        other = json.loads((SRC/'inputs.json').read_bytes())
        linux739.verify(self.meta, other)
        self.assertEqual(self.lock, other)

    def test_forbidden_builds(self):
        for name in ('standalone_a', 'standalone_b', 'resident', 'install_plan', 'companion_pair',
                     'mydocs_from', 'storage_survey', 'boot_audit', 'userdata_check', 'rescue_copy',
                     'wifi', 'wlan_driver_check', 'wifi_scan_check', 'wifi_connection_check',
                     'usb_network', 'modem_check', 'hot_kernel', 'hot_display', 'panel_driver',
                     'live_session', 'crash_review', 'acoustic_check', 'ams641rw', 'panel_state',
                     'hardware', 'panel_usb', 'mcompositor'):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'paired offline'):
                linux739.configure(SimpleNamespace(**(self.args | {name: name not in self.args})), self.lock)

    def test_manifest_cannot_mix_release_or_scope(self):
        for extra in (dict(mode='standalone'), dict(usb_id=None), dict(kernel_release='other'),
                      dict(kernel_sha256=self.lock['vmlinuz']), dict(dtb_sha256=self.lock['dtb']),
                      dict(panel_state=False), dict(module_trials={}), dict(mydocs={}), dict(maintenance={})):
            with self.subTest(fields=extra.keys()), self.assertRaises(ValueError):
                linux739.verify(self.meta | extra, self.lock)
        for extra in (dict(wifi=True), dict(modem_check='preflight'), dict(storage_survey=True),
                      dict(resident=True), dict(resident=True, rom=dict(source='partition'))):
            with self.subTest(fields=extra.keys()), self.assertRaises(ValueError):
                linux739.verify(self.meta | dict(hardware=self.info | extra), self.lock)
        with self.assertRaisesRegex(ValueError, 'missing'):
            linux739.verify(dict(kernel_sha256=self.pins['vmlinuz']), self.lock)
        self.info.update(resident=True, rom=dict(source='usb'))
        linux739.verify(self.meta | dict(mode='ui-check'), self.lock)
        for name in packages.POWER_MODULES:
            self.assertEqual(self.lock['packages']['kernel.apk']['power'][name],
                             self.pins['modules'][name+'.ko']['sha256'])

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

    def test_module_and_container_are_independently_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'kernel.tar'
            ok_module = board_fixture.build_module('ok', linux739.RELEASE)
            old_module = board_fixture.build_module('old', linux739.DEFAULT)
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

    def test_config_keeps_arm32_and_excludes_radio_drivers(self):
        base = (b'CONFIG_QCOM_IPA=m\n# CONFIG_COMPAT is not set\nCONFIG_RD_XZ=y\n'
                b'CONFIG_REGULATOR_QCOM_REFGEN=m\nCONFIG_CPU_IDLE_GOV_MENU=y\n'
                b'# CONFIG_CPU_IDLE_GOV_TEO is not set\n')
        seed = build_linux739.seed_config(base)
        self.assertEqual(seed, build_linux739.seed_config(seed.encode()))
        self.assertNotIn('CONFIG_REGULATOR_QCOM_REFGEN=m', seed)
        self.assertNotIn('CONFIG_CPU_IDLE_GOV_MENU=y', seed)
        for key in ('ARM64_4K_PAGES', 'COMPAT', 'KUSER_HELPERS', 'RELR', 'RD_XZ', 'USB_CONFIGFS_ACM',
                    'REGULATOR_QCOM_REFGEN', 'TASK_DELAY_ACCT', 'CPU_IDLE_GOV_TEO'):
            self.assertIn('CONFIG_'+key+'=y', seed.splitlines())
        for key in ('QCOM_Q6V5_MSS', 'QCOM_IPA', 'ATH10K', 'CPU_IDLE_GOV_MENU'):
            self.assertIn('CONFIG_'+key+'=n', seed.splitlines())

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

    def test_gallery_does_not_break_ties_by_changing_the_dates(self):
        names = [f'  Photo{i}.jpg' for i in range(7)]
        reference = '[OK] PR1.3 photo metadata rc=0\nResults:\n'+'\n'.join(names)+'\n\n'
        observed = '[OK] Observed creation dates rc=0\nResults:\n'+''.join(
            f'{name}, {i+1}, 2011-11-09T14:15:53Z\n' for i, name in enumerate(reversed(names)))+'\n'
        linux739.check_photo_dates(observed+reference)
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
