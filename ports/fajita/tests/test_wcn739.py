"""Exercise the separate WCN RAM stages without a device or radio firmware."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import board
import hardware
import linux739
import receiver
import toolchain
import wcn739


def stage_meta(stage):
    return dict(mode='panel', kernel_release=linux739.RELEASE, kernel_source='argument',
                usb_id='HT6'+'A'*10, kernel_sha256=wcn739.KERNEL['vmlinuz'],
                dtb_sha256=wcn739.KERNEL['panel_dtb'], feedback=True, ams641rw=True, panel_state=True,
                hardware=dict(desktop=True, mcompositor=True, retail_ui=True, wifi=False,
                              seconds=wcn739.STAGES[stage], startup_muted=True, wcn739=stage,
                              bytes=1, sha256=hardware.sha(b'x'),
                              **(dict(baseband_causes=True, baseband_gw=True) if stage in wcn739.PROVISIONING else {}),
                              **(dict(baseband_rf=True) if stage in wcn739.ONLINE else {})))


class Wcn739(unittest.TestCase):
    def test_resident_settings_do_not_authorize_a_host_station(self):
        hw = dict(wcn739='station', seconds=600, wifi=False, desktop=True, mcompositor=True,
                  retail_ui=True, wcn_settings=True, bytes=1024, sha256='1'*64,
                  resident=True, rom=dict(source='usb'))
        self.assertEqual(wcn739.stage(hw), 'station')
        self.assertIsNone(wcn739.paired_stage(hw))
        installed = hw | dict(rom=dict(source='partition'))
        self.assertEqual(wcn739.paired_stage(installed), 'station')
        for extra in (dict(wcn_settings=False), dict(wcn_web=True), dict(wcn_interactive=True),
                      dict(wcn_target_check=True), dict(wcn_settings_check=True), dict(seconds=119),
                      dict(rom=dict(source='unknown')), dict(resident=False), dict(wifi=True)):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                wcn739.paired_stage(hw | extra)

    def test_resident_daily_uses_the_retail_graph_without_a_host_radio_request(self):
        import bluetooth739
        import upstart
        meta = stage_meta('daily') | dict(upstart='networks', pr13_setup='configured',
            chinese=True, angry_birds=True, dtb_sha256=bluetooth739.PANEL,
            organiser=True, keyboard=True, system_ui=True, page_flip=True, card_cache=True,
            card_filter=True, card_worker=True)
        hw = meta['hardware']
        del hw['startup_muted']
        hw.update(resident=True, rom=dict(source='usb', bytes=1, sha256=hardware.sha(b'x')))
        pins = linux739.llvm739.current(json.loads((SRC/'inputs.json').read_bytes())['linux739'])
        for seconds in (120, 600, 1800):
            hw['seconds'] = seconds
            upstart.check_mode(meta)
            linux739.check_mode(meta, pins)
            self.assertTrue(upstart.controller(meta))
            self.assertIsNone(wcn739.paired_stage(hw))
            sender = receiver.Sender(meta, b'x', 1)
            ready = f'\nHARDWARE session={seconds} wifi=0\nPACK ready\nWCN739 stage=daily\n'.encode()
            self.assertTrue(sender.pending(ready + b'ROM rehearsal\n'))
            self.assertFalse(sender.pending(ready + b'MOBILE_DESK ready=1\nROM rehearsal\n'))
            with self.assertRaises(ValueError):
                receiver.Sender(meta, b'x', 1, host_mode='wcn-daily')
            installed = meta | dict(mode='standalone', usb_id=None, hardware=hw | dict(rom=dict(source='partition')))
            linux739.check_mode(installed, pins)
            upstart.check_mode(installed)
        for change in (dict(power_check=True), dict(pr13_setup='fresh'), dict(mode='standalone'),
                       dict(upstart='fifo'), dict(probe='feedback'), dict(mode='ui-check', power_check=True)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                linux739.check_mode(meta | change, pins)
                upstart.check_mode(meta | change)
        for bad in (dict(wcn739='station'), dict(wcn_interactive=True), dict(wcn_web=True),
                    dict(startup_muted=True), dict(seconds=119), dict(seconds=1801), dict(wifi=True)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                wcn739.stage(hw | bad)

    def test_unpowered_rom_sender_requires_exact_station_and_rehearsal_banners(self):
        meta = stage_meta('station') | dict(organiser=True, keyboard=True, system_ui=True,
                                          page_flip=True, card_cache=True, card_filter=True,
                                          card_worker=True, chinese=True, angry_birds=True)
        hw = meta['hardware']
        del hw['startup_muted']
        hw.update(resident=True, wcn_settings=True, rom=dict(source='usb', bytes=1, sha256=hardware.sha(b'x')))
        for seconds, mode, prefix in ((600, None, b''), (150, 'ui-check', b'UI_CHECK isolated=1\n')):
            if mode:
                meta.update(mode=mode, power_check=True)
            hw['seconds'] = seconds
            sender = receiver.Sender(meta, b'x', 1, host_mode=mode)
            ready = f'\nHARDWARE session={seconds} wifi=0\nPACK ready\n'.encode() + prefix
            self.assertTrue(sender.pending(ready + b'WCN739 stage=station\nROM rehearsal\n'))
            for wrong in (b'', b'WCN739 stage=driver\n', b'WCN739 stage=station\nWCN_DESK ready=1\n'):
                self.assertFalse(sender.pending(ready + wrong + b'ROM rehearsal\n'))
            with self.assertRaises(ValueError):
                receiver.Sender(meta, b'x', 1, host_mode='wcn-station')

    def test_rehearsal_never_accepts_a_radio_start(self):
        quiet = 'BOOT\nRADIO_LOG ready=1\nMODEM deferred=1\n'
        hardware.verify_station_preview(quiet)
        for event in ('MODEM requested=settings', 'WCN_DESK switch=1', 'WLAN permit=1',
                      'WCN739 settings=1', 'WCN_STA services=1', 'DRIVER group=wifi count=1',
                      'RADIO_LOG lost=1', 'WCN_LINK state=lease', 'Early return: fault',
                      'BASEBAND complete=1', 'MOBILE libconic', 'HCI phase=started', 'MOBILE_DESK ready=1',
                      'SERVING ms=1', 'VOICE dial=sent', 'IMSD published=1', 'PHONE stage=listen'):
            with self.subTest(event=event), self.assertRaises(ValueError):
                hardware.verify_station_preview(quiet + event + '\n')
        self.assertRaises(ValueError, hardware.verify_station_preview, '')

    def test_separate_kernel_and_exclusive_roles(self):
        base = linux739.llvm739.current(json.loads((SRC/'inputs.json').read_bytes())['linux739'])
        original = copy.deepcopy(base)
        self.assertEqual(len(wcn739.pins(base)['modules']), len(base['modules']) + 10)
        self.assertEqual(original, base)
        for stage in wcn739.STAGES:
            meta = stage_meta(stage)
            linux739.check_mode(meta, base)
            self.assertEqual(hardware.launch_mode(meta), 'wcn-'+stage)
            sender = receiver.Sender(meta, b'x', 1, host_mode='wcn-'+stage)
            self.assertTrue(sender.pending(sender.ready))
            self.assertFalse(sender.pending(sender.ready+b'WCN739 stage=driver\n'))
            expected = f'WCN739 stage={stage}\n'.encode()
            if stage == 'daily':
                expected += b'MOBILE_DESK ready=1\n'
            self.assertTrue(sender.ready.endswith(expected))
            for other in (None, 'host-power', 'ui-check', 'wlan-driver', *('wcn-'+i for i in wcn739.STAGES)):
                if other != 'wcn-'+stage:
                    with self.assertRaises(ValueError):
                        receiver.Sender(meta, b'x', 1, host_mode=other)
            for changes in (dict(mode='standalone'), dict(mode='ui-check'), dict(kernel_source='packages'),
                            dict(kernel_sha256=base['vmlinuz']), dict(dtb_sha256=base['panel_dtb']),
                            dict(probe='wlancond'), dict(kernel_release=linux739.LEGACY_RELEASE)):
                if stage == 'daily' and changes == dict(kernel_source='packages'):
                    linux739.check_mode(meta | changes, base)
                else:
                    with self.assertRaises(ValueError):
                        linux739.check_mode(meta | changes, base)
            for changes in (dict(wifi=True), dict(usb_network=True), dict(wcn739='power'),
                            dict(modem_check='preflight'), dict(resident=True), dict(seconds=299 if stage == 'daily' else 419 if stage == 'mobile' else 601)):
                with self.assertRaises(ValueError):
                    linux739.check_mode(meta | dict(hardware=meta['hardware'] | changes), base)
            del meta['hardware']['wcn739']
            with self.assertRaises(ValueError):
                linux739.check_mode(meta, base)

    def test_web_needs_separate_profile_stage_and_duration(self):
        base = linux739.llvm739.current(json.loads((SRC/'inputs.json').read_bytes())['linux739'])
        meta = stage_meta('station')
        for seconds in wcn739.WEB_SECONDS:
            info = meta['hardware'] | dict(wcn_web=True, seconds=seconds, wcn_target_check=True)
            current = meta | dict(hardware=info)
            linux739.check_mode(current, base)
            sender = receiver.Sender(current, b'x', 1, host_mode='wcn-station')
            self.assertTrue(sender.pending(sender.ready))
            self.assertFalse(sender.pending(sender.ready.replace(b'WCN_WEB ready=1\n', b'')))
            for invalid in (dict(wcn_web=False), dict(wcn_target_check=False), dict(wcn739='host-driver'),
                            dict(seconds=1200), dict(seconds=True), dict(wifi=True), dict(usb_network=True)):
                with self.assertRaises(ValueError):
                    linux739.check_mode(current | dict(hardware=info | invalid), base)
        ordinary = receiver.Sender(meta, b'x', 1, host_mode='wcn-station')
        self.assertFalse(ordinary.pending(ordinary.ready+b'WCN_WEB ready=1\n'))
        with self.assertRaises(ValueError):
            wcn739.stage(meta['hardware'] | dict(seconds=1800))
        for stage in wcn739.STAGES:
            selected = hardware.paths(False, modem_check=stage, desktop=True, wcd_common=True)
            self.assertEqual('xl/lib/libcurl.so.4' in selected, stage in wcn739.DATA)
            self.assertEqual('modules/rmnet.ko' in selected, stage in ('ims', 'voice', 'phone', 'incoming', 'data', 'mobile', 'daily'))
            if stage in wcn739.DATA:
                self.assertTrue({'xl/lib/libssl.so.3', 'xl/lib/ca-certificates.crt'} <= set(selected))
                self.assertFalse({'bin/netbox', 'bin/wpa_supplicant', 'xl/lib/libxml2.so.2'} & set(selected))
            if stage != 'station':
                with self.assertRaises(ValueError):
                    hardware.paths(False, modem_check=stage, web=True, desktop=True)
        selected = hardware.paths(False, modem_check='station', web=True, desktop=True, wcd_common=True)
        self.assertTrue({'xl/lib/libcurl.so.4', 'xl/lib/libssl.so.3', 'xl/lib/ca-certificates.crt'} <= set(selected))
        self.assertTrue({'bin/wpa_supplicant', 'bin/netbox', 'bin/web-read'}.isdisjoint(selected))

    def test_minimum_payload(self):
        for stage in wcn739.STAGES:
            info = stage_meta(stage)['hardware']
            mode = board.mode_for(linux739.RELEASE, info, ams=True, panel_state=True, haptics=True)
            selected = hardware.paths(False, modem_check=stage, desktop=True, wcd_common=True)
            self.assertIn(board.IPA, selected)
            self.assertIn('modem', board.expected_groups(mode))
            self.assertEqual(mode.baseband, stage != 'preflight')
            self.assertEqual('bin/rmtfs' in selected, stage != 'preflight')
            for name in board.BASEBAND:
                self.assertEqual(name in selected, mode.baseband)
            self.assertEqual(board.WLANMDSP in selected, stage in wcn739.FIRMWARE)
            groups = board.expected_groups(mode)
            if stage in wcn739.WLAN_MODULES:
                self.assertTrue(set(board.WIRELESS_FIRMWARE).issubset(selected))
                self.assertEqual(groups['wifi'], wcn739.WLAN)
                self.assertEqual(groups['wifi'][-2:], ('pwrseq-qcom-wcn', 'ath10k_snoc'))
            else:
                self.assertFalse(set(board.WIRELESS_FIRMWARE).intersection(selected))
                self.assertNotIn('wifi', groups)
            self.assertNotIn('bin/wpa_supplicant', selected)

    def test_original_dialog_launch_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'dialogs'
            overlay = ['-DPR13_SETUP=1', '-DPR13_OVERLAY=1']
            for flags in ([], ['-DWCN739_SETTINGS=1'], ['-DWCN739_MOBILE=1'], overlay,
                          overlay + ['-DPR13_OFFLINE_DESKTOP=1'], overlay + ['-DWCN739_DAILY=1'],
                          overlay + ['-DPR13_OFFLINE_DESKTOP=1', '-DWCN739_DAILY=1']):
                subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', *flags,
                                SRC/'tests/invoker.c', '-o', exe], check=True)
                subprocess.run([exe], cwd=tmp, check=True)

    def test_local_consent(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'keys'
            subprocess.run([toolchain.rustc(), '--edition=2024', '-Dwarnings', '--test',
                            SRC/'wcn739/lib.rs', '-o', exe], check=True)
            subprocess.run([exe], check=True, capture_output=True)

    def test_authorized_modem_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'service'
            cc = ['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-DFAJITA_LINUX_739=1',
                  '-DWITH_RETAIL_UI=1', '-DWITH_MCOMPOSITOR=1', '-DWCN739_MODEM=1', '-DUI_SECONDS=300']
            subprocess.run([*cc, SRC/'tests/host_power.c', '-o', exe], check=True)
            for case in ('normal', 'hot', 'offline', 'crash', 'lost', 'wlan', 'contact', 'driver'):
                subprocess.run([exe, case], check=True)
            subprocess.run([*cc, SRC/'tests/modem.c', '-o', exe], check=True)
            for case in ('allow', 'absent', 'untrusted', 'link', 'late', 'busy'):
                subprocess.run([exe], env=dict(os.environ, HOST_TEST=case), check=True)
            startup = subprocess.check_output([exe], text=True)
        self.assertEqual(startup.count('MODEM start_errno='), 1)
        self.assertNotIn('wlfw', startup)
        self.assertNotIn('group=wifi', startup)

    def test_only_the_interactive_ath10k_core_changes(self):
        import build_linux739
        base = linux739.llvm739.current(json.loads((SRC/'inputs.json').read_bytes())['linux739'])
        ordinary = wcn739.pins(base)
        desktop = wcn739.pins(base, settings=True)
        self.assertEqual({k for k in desktop if ordinary[k] != desktop[k]}, {'modules', 'archive'})
        self.assertEqual(ordinary['modules'].keys(), desktop['modules'].keys())
        changed = {k for k in desktop['modules'] if ordinary['modules'][k] != desktop['modules'][k]}
        self.assertEqual(changed, {'ath10k_core.ko'})
        with tempfile.TemporaryDirectory() as directory:
            linux = Path(directory)
            source = linux/'drivers/net/wireless/ath/ath10k/mac.c'
            source.parent.mkdir(parents=True)
            block = 'if (cmd == DISABLE_KEY) {\n\t\tif (flags & WMI_KEY_GROUP) {'
            for bad in ('', block*2):
                source.write_text(bad)
                with self.assertRaises(ValueError):
                    build_linux739.wcn3990_disconnect(linux)
            source.write_text(block)
            build_linux739.wcn3990_disconnect(linux)
            self.assertIn('ar->hw_rev == ATH10K_HW_WCN3990', source.read_text())
            with self.assertRaises(ValueError):
                build_linux739.wcn3990_disconnect(linux)

    def test_settings_are_exclusive_to_the_paired_interactive_image(self):
        base = linux739.llvm739.current(json.loads((SRC/'inputs.json').read_bytes())['linux739'])
        meta = stage_meta('station')
        info = meta['hardware']
        info.update(wcn_target_check=True, wcn_interactive=True, wcn_settings=True)
        linux739.check_mode(meta, base)
        daily = receiver.Sender(meta, b'x', 1, host_mode='wcn-station')
        info['wcn_settings_check'] = True
        linux739.check_mode(meta, base)
        check = receiver.Sender(meta, b'x', 1, host_mode='wcn-station')
        self.assertEqual(check.ready, daily.ready + b'WCN_UI ready=1\n')
        self.assertTrue(check.pending(check.ready))
        self.assertFalse(check.pending(daily.ready))
        self.assertFalse(daily.pending(check.ready))
        for key in ('wcn_interactive', 'wcn_settings', 'wcn_target_check'):
            with self.assertRaises(ValueError):
                wcn739.stage({k: v for k, v in info.items() if k != key})
        for override in (dict(wcn_web=True), dict(wcn_settings=1), dict(wcn_settings_check=False),
                         dict(seconds=wcn739.SETTINGS_MIN - 1)):
            with self.assertRaises(ValueError):
                wcn739.stage(info | override)
        with tempfile.TemporaryDirectory() as tmp:
            rid = 'HT6'+'A'*10
            args = (rid, Path(tmp))
            header = f'---PNG {rid} 0 60---\n'.encode()
            for extra in (dict(interactive=False), dict(interactive=True, web=True), dict(interactive=True, ui=True)):
                with self.assertRaises(ValueError):
                    receiver.Capture(*args, panel=True, settings_check=True, **extra)
            for diagnostic, report in ((False, b''), (True, b'\nWCN_UI ready=1\n'), (True, b'\nWCN_DESK touch=1\n')):
                reader = receiver.Capture(*args, panel=True, interactive=True, settings_check=diagnostic)
                reader.report = report
                with self.assertRaises(ValueError):
                    reader.add(header)
            ready = receiver.Capture(*args, panel=True, interactive=True, settings_check=True)
            ready.report = b'\nWCN_UI ready=1\nWCN_DESK touch=1\n'
            ready.add(header)
            self.assertFalse(ready.files)

    def test_interactive_wlan_has_a_distinct_panel_and_receiver(self):
        base = linux739.llvm739.current(json.loads((SRC/'inputs.json').read_bytes())['linux739'])
        meta = stage_meta('station')
        info = meta['hardware']
        info.update(wcn_target_check=True, wcn_interactive=True)
        for seconds in (300, 400, 600, 1800):
            info['seconds'] = seconds
            for source in ('argument', 'environment', 'packages'):
                linux739.check_mode(meta | dict(kernel_source=source), base)
            sender = receiver.Sender(meta, b'x', 1, host_mode='wcn-station')
            self.assertTrue(sender.ready.endswith(b'WCN_DESK ready=1\n'))
            self.assertTrue(sender.pending(sender.ready))
            self.assertFalse(sender.pending(sender.ready.replace(b'WCN_DESK ready=1\n', b'')))
            self.assertFalse(sender.pending(sender.ready+b'WCN_DESK touch=1\n'))
        for change in (dict(seconds=299), dict(seconds=1801), dict(wcn_target_check=False),
                       dict(wcn_web=True), dict(wcn_interactive=1), dict(wcn739='host-driver')):
            with self.assertRaises(ValueError):
                linux739.check_mode(meta | dict(hardware=info | change), base)
        with tempfile.TemporaryDirectory() as tmp:
            args = ('HT6'+'A'*10, Path(tmp))
            reader = receiver.Capture(*args, panel=True, interactive=True)
            self.assertFalse(reader.web)
            self.assertEqual(reader.report_limit, 131072)
            for extra in (dict(web=True), dict(trace=True), dict(ui=True)):
                with self.assertRaises(ValueError):
                    receiver.Capture(*args, panel=True, interactive=True, **extra)

    def test_daily_mce_filter_uses_the_right_authority(self):
        with tempfile.TemporaryDirectory() as tmp:
            obj, exe = Path(tmp)/'radio.o', Path(tmp)/'filter'
            for resident in (False, True):
                subprocess.run([toolchain.rustc(), '--edition=2024', '--crate-type=lib', '--emit=obj',
                                '-Dwarnings', '-Cpanic=abort', '-Copt-level=s', '--cfg', 'mobile', '--cfg', 'daily',
                                *(['--cfg', 'resident'] if resident else []),
                                SRC/'wcn739/radio.rs', '-o', obj], check=True)
                subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                                *(['-DRESIDENT'] if resident else []), SRC/'tests/radio_input.c',
                                obj, '-o', exe], check=True)
                subprocess.run([exe], check=True)

    def run_resident_gate(self, exe, modem, case, first):
        # Share a private request file across both processes. Each hardware
        # poll has to finish before PID 1 advances the simulated clock.
        with tempfile.TemporaryDirectory(dir=exe.parent) as run:
            with subprocess.Popen([modem], cwd=run, env=dict(os.environ, HOST_TEST='gate'),
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE) as service:
                subprocess.run([exe, case, *([first] if first else [])], cwd=run,
                               stdin=service.stdout, stdout=service.stdin, timeout=10,
                               env=dict(os.environ, MODEM_PID=str(service.pid)), check=True)
            self.assertEqual(service.returncode, 0)

    def test_resident_power_follows_the_local_switch_without_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'resident'
            lib = Path(tmp)/'librequests.a'
            subprocess.run([toolchain.rustc(), '--edition=2024', '--crate-type=staticlib', '-Dwarnings',
                            '--cfg', 'pr13_networks', '--cfg', 'resident', '-Cpanic=abort', '-O',
                            SRC/'wcn739/requests.rs', '-o', lib], check=True)
            modem = Path(tmp)/'modem'
            daily_role = ['-DWCN739_DAILY', '-DWCN739_MOBILE', '-DWCN739_MOBILE_LIVE', '-DPR13_LIVE_ICD',
                          '-DPR13_UPSTART', '-DPR13_BLUETOOTH', '-DPR13_SETUP', '-DPR13_NETWORKS']
            common = ['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-DFAJITA_LINUX_739',
                      '-DWITH_RETAIL_UI', '-DWITH_MCOMPOSITOR', '-DWITH_RESIDENT', '-DWITH_ROM',
                      '-DUI_SECONDS=600', '-DWCN739_RESIDENT']
            standalone = ['-DINSTALLED_DESKTOP', '-DWITH_STANDALONE']
            wcn = toolchain.rust_library(Path(tmp), 'wcn739', target=None)
            subprocess.run([*common, *daily_role, *standalone, SRC/'tests/modem.c', wcn, '-o', modem], check=True)
            for case in ('cancel-wait', 'timeout', 'lost-marker'):
                with self.subTest(modem=case), tempfile.TemporaryDirectory(dir=tmp) as run:
                    subprocess.run([modem], cwd=run, env=dict(os.environ, HOST_TEST=case), check=True)
            for installed in (False, True):
                flags = standalone if installed else []
                for role in (['-DWCN739_DRIVER', '-DWCN739_STATION', '-DWCN739_SETTINGS'], daily_role):
                    daily = '-DWCN739_DAILY' in role
                    subprocess.run([*common, *role, *flags, SRC/'tests/host_power.c',
                                    *([lib, '-lpthread', '-ldl', '-lm'] if daily else []),
                                    '-o', exe], check=True)
                    cases = ('normal', 'expired', 'cancel', 'retry', 'delayed', 'hot', 'offline', 'crash', 'lost', 'driver')
                    if daily:
                        cases += ('peer', 'inflight', 'master-off', 'ready-off', 'cancel-fault', 'handover')
                    for first in (('wlan', 'cellular', 'bluetooth') if daily else (None,)):
                        for case in cases if installed else ('preview',):
                            with self.subTest(case=case, role=role, first=first):
                                self.run_resident_gate(exe, modem, case, first)

    def test_local_power_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'gate'
            for stage in (*wcn739.LOCAL, *wcn739.DIRECT, 'web', 'interactive'):
                flags = (['-DWCN739_DIRECT=1', '-DWCN739_DRIVER=1'] if stage in wcn739.DIRECT
                         else ['-DWCN739_'+stage.upper()+'=1'])
                if stage in ('web', 'interactive'):
                    flags = ['-DWCN739_DIRECT=1', '-DWCN739_DRIVER=1', '-DWCN739_STATION=1',
                             '-DWCN739_'+stage.upper()+'=1']
                duration = 1800 if stage == 'web' else 300
                subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-DFAJITA_LINUX_739=1',
                                '-DWITH_RETAIL_UI=1', '-DWITH_MCOMPOSITOR=1', f'-DUI_SECONDS={duration}',
                                *flags, SRC/'tests/host_power.c', '-o', exe], check=True)
                for case in ('normal', 'hot', 'offline', 'crash', 'lost', 'wlan', 'contact', 'driver'):
                    subprocess.run([exe, case], check=True)

    def test_listener_needs_real_time_binding_and_two_bus_checks(self):
        import verify
        rows = []
        data = bytearray(b'header\n')

        def add(ms, line):
            data.extend((line+'\n').encode())
            rows.append(dict(size=len(data), ms=ms, sha256=hardware.sha(data)))

        add(25000, 'HARDWARE session=300 wifi=0\nPACK ready\nWCN739 stage=driver\nPACK result=0\n'
                   'RADIO_LOG ready=1\nMODEM deferred=1\nCONTROLS ready=1\nPANEL controls=ready\n'
                   'OWNER Compositor pid=30\nWM observer=1 composite=0.4\nOWNER Swipe pid=30\n'
                   'EXIT music-check=0\nDSP running=1 card=1 control=1 pd=1 tftp=1\n'
                   'GPU device=630 backend=turnip compare=exact\nAUDIO pcm=2 rate=48000 frames=8192 drained=1\n'
                   'WCN739 settings=1\nGLES swaps=10 errors=0')
        add(45000, 'MODEM confirm=volume-keys')
        add(49800, 'MODEM confirmed=volume-keys\nWLAN permit=1\nMODEM requested=manual')
        add(50500, 'DRIVER group=modem count=2 errno=0\nMODEM calibration_ram=1 driver=1\n'
                   'DRIVER group=ipa count=1 errno=0\nMODEM services=1 recovery=disabled')
        add(51700, 'MODEM start_errno=0\nMODEM started=1')
        add(56700, 'RADIO_WINDOW ms=4000 samples=41 max_gap_ms=100\nMODEM ready=1 ipa=1 wlfw=1')
        for i in range(1, 8):
            add(56900+i*400, f'WLAN inserting={i}')
            add(57200+i*400, f'WLAN inserted={i}')
        add(64700, 'DRIVER group=wifi count=7 errno=0\nMODEM running=1 rmtfs=1 interface=1')
        for i in range(26):
            add(65000+i*10000, f'WLAN monitor down=1 ms={i*10000}')
            if i == 6:
                add(125100, 'WCN_DAEMON eligible=1\nWCN_DAEMON started=1')
                add(128200, 'EXIT wcn-owner=0\nWCN_DAEMON owner=1')
            if i == 9:
                add(158300, 'EXIT wcn-owner=0\nWCN_DAEMON owner=2')
        add(320000, 'VIEWER_EXIT=finished')
        text = data.decode()
        self.assertEqual(hardware.check_driver_start(text, scan=False, wcn=True), 250000)
        hardware.check_wlancond_owner(text)
        direct = text.replace('stage=driver', 'stage=host-driver').replace(
            'MODEM confirm=volume-keys\nMODEM confirmed=volume-keys', 'MODEM awaiting=host').replace(
            'MODEM requested=manual', 'MODEM requested=host')
        self.assertEqual(hardware.check_driver_start(direct, scan=False, wcn=True, direct=True), 250000)
        for bad in (text, direct.replace('MODEM awaiting=host', 'MODEM confirmed=volume-keys'),
                    direct.replace('WLAN permit=1', 'WLAN permit=0'), direct.replace('WLAN inserted=7', '')):
            with self.assertRaises(ValueError):
                hardware.check_driver_start(bad, scan=False, wcn=True, direct=True)
        with self.assertRaises(ValueError):
            hardware.check_driver_start(direct, scan=False, wcn=True)
        for event in ('MODEM confirmed=volume-keys', 'WLAN inserted=4', 'WLAN monitor down=1 ms=120000',
                      'MODEM services=1 recovery=disabled', 'WCN739 settings=1', 'WLAN permit=1'):
            with self.assertRaises(ValueError, msg=event):
                hardware.check_driver_start(text.replace(event, ''), scan=False, wcn=True)
        for error in ('EXIT wlancond=0', 'EXIT wcn-owner=1', 'WCN_DAEMON owner=1', 'WCN_DAEMON failed=1'):
            with self.assertRaises(ValueError, msg=error):
                hardware.check_wlancond_owner(text+error+'\n')
        for event in ('WCN_DAEMON owner=2', 'EXIT wcn-owner=0', 'WLAN monitor down=1 ms=60000'):
            with self.assertRaises(ValueError, msg=event):
                hardware.check_wlancond_owner(text.replace(event, ''))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out/'report.txt').write_bytes(data)

            def check(receipts):
                (out/'timeline.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in receipts))
                return verify.check_timeline(out, stage_meta('driver')['hardware'])

            self.assertEqual(len(check(rows)), len(rows))
            for drop in (45000, 51700, 128200):
                with self.assertRaises(ValueError, msg=drop):
                    check([row for row in rows if row['ms'] != drop])
            with self.assertRaises(ValueError):
                check([row for row in rows if row['ms'] not in (158300, 165000)])
