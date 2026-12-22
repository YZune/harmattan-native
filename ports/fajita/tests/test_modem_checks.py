"""The physical tests must never be interchangeable. No USB or real inputs."""
import json
import os
from contextlib import ExitStack
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hardware
import image
import paired_boot
import radio_review
import receiver
import verify


def target(mode):
    pre = mode == 'preflight'
    info = dict(modem_check=mode, seconds=120 if pre else 300, wifi=False, bytes=3, sha256=image.sha(b'abc'))
    if mode in hardware.HOST_CHECKS:
        info['host_recheck'] = True
    meta = dict(mode='panel', run_id='HT6111100000A' if pre else 'HT6111100000B', usb_id='HT6222200000B',
                sha256=('a' if pre else 'b')*64, kernel_sha256=hardware.CRASHDUMP_KERNEL,
                dtb_sha256='c'*64, ams641rw=True, display_cycle=False, panel_state=True,
                display_recommit=True, display_recovery=True, system_ui=True, heartbeat=True,
                compression='xz', hardware=info)
    ab = dict.fromkeys(paired_boot.AB_KEYS, 'no')
    ab.update({'current-slot': 'a', 'slot-retry-count:a': '3', 'slot-retry-count:b': '3'})
    profile = dict(model='oneplus,fajita', serial_sha256='1'*64, panel_usb_id=meta['usb_id'], ab=ab,
                   image_sha256=meta['sha256'], hardware_sha256=info['sha256'],
                   wifi_calibration_readonly=not pre, modem_check=mode)
    if not pre:
        profile['preflight_sha256'] = 'a'*64
    return meta, profile


def scan_target():
    meta, profile = target('power')
    info = meta['hardware']
    del info['modem_check'], profile['modem_check']
    meta.update(sha256='d'*64, run_id='HT6111100000C')
    info.update(wifi=True, manual_wifi=True, wifi_scan_only=True, modem_ipa=True)
    profile.update(image_sha256=meta['sha256'], manual_wifi=True, wifi_scan_only=True,
                   modem_evidence_sha256='b'*64)
    return meta, profile


def driver_target():
    meta, profile = scan_target()
    del meta['hardware']['wifi_scan_only'], profile['wifi_scan_only'], profile['modem_evidence_sha256']
    meta['hardware']['wifi_driver_only'] = True
    profile.update(wifi_driver_only=True, wlfw_sha256='b'*64)
    return meta, profile


def guarded_scan_target():
    meta, profile = scan_target()
    del profile['modem_evidence_sha256']
    meta.update(sha256='e'*64, run_id='HT6111100000D')
    meta['hardware']['scan_recheck'] = True
    profile.update(image_sha256=meta['sha256'], preflight_sha256='f'*64,
                   driver_sha256='d'*64, scan_recheck=True)
    return meta, profile


def connection_target():
    meta, profile = guarded_scan_target()
    for row in (meta['hardware'], profile):
        del row['wifi_scan_only'], row['scan_recheck']
        row['wifi_connection_only'] = True
    del profile['driver_sha256']
    meta.update(run_id='HT6111100000E', sha256='2'*64)
    meta['hardware'].update(sha256=image.sha(b'def'), seconds=600, station_events=True)
    profile.update(image_sha256=meta['sha256'], hardware_sha256=meta['hardware']['sha256'],
                   scan_sha256='e'*64, preflight_sha256='3'*64)
    return meta, profile


def assert_retired_boot(case, phone, build, meta, *, panel_out, **options):
    """A legal historical 6.16.7 target is never launched or charged a new ticket."""
    with patch.object(paired_boot, 'check_target', wraps=paired_boot.check_target) as checked_target, \
            patch.object(phone, '_command') as command, \
            patch.object(phone, '_transfer') as transfer, \
            patch.object(paired_boot, 'check_preflight') as preflight, \
            patch.object(paired_boot, 'check_wlfw') as wlfw, \
            patch.object(paired_boot, 'check_driver') as driver, \
            patch.object(paired_boot, 'check_connection_source') as connection:
        with case.assertRaisesRegex(ValueError, r'retired 6\.16\.7-sdm845 boot launch'):
            phone.boot_once(build, meta, panel_out=panel_out, **options)
    checked_target.assert_called_once()
    for unused in (command, transfer, preflight, wlfw, driver, connection):
        unused.assert_not_called()
    case.assertFalse(phone.sent)
    case.assertFalse(panel_out.exists())


class ModemChecks(unittest.TestCase):
    def test_connection_is_separate_from_scan_station_and_web(self):
        meta, profile = connection_target()
        paired_boot.check_target(profile, meta, panel=True)
        self.assertTrue(hardware.radio_hold(meta))
        self.assertEqual(hardware.launch_mode(meta), 'wifi-connection')
        old = meta | dict(hardware=meta['hardware'].copy())
        del old['hardware']['station_events']
        self.assertTrue(hardware.connection_mode(old['hardware']))
        with self.assertRaises(ValueError):
            paired_boot.check_target(profile, old, panel=True)
        with self.assertRaises(ValueError):
            receiver.Sender(old, b'def', 1, host_mode='wifi-connection')
        for change in (dict(wifi_connection_only=1), dict(scan_sha256='3'*64), dict(scan_recheck=True),
                       dict(station_stop_sha256=meta['sha256']), dict(station_stop_sha256='e'*64),
                       dict(wifi_scan_only=True), dict(expired_scan_sha256='7'*64),
                       dict(preflight_sha256='2'*64), dict(manual_wifi=False), dict(wifi_calibration_readonly=False)):
            with self.assertRaises(ValueError):
                paired_boot.check_target(profile | change, meta, panel=True)
        for change in (dict(wifi_connection_only=1), dict(seconds=601), dict(wifi_scan_only=False),
                       dict(wifi_driver_only=True), dict(usb_network=True), dict(rom=True), dict(modem_ipa=False)):
            with self.assertRaises(ValueError):
                hardware.launch_mode(meta | dict(hardware=meta['hardware'] | change))
        for other in (None, 'passive-scan', 'wlan-driver', 'host-wlfw'):
            with self.assertRaises(ValueError):
                receiver.Sender(meta, b'def', 1, host_mode=other)
        sender = receiver.Sender(meta, b'def', 1, host_mode='wifi-connection')
        banner = b'\nHARDWARE session=600 wifi=1\nPACK ready\nWIFI_TEST connection=1 guarded=1 events=2\n'
        self.assertTrue(sender.pending(banner))
        for bad in (banner*2, banner.replace(b' events=2', b''), banner+b'WIFI_TEST passive=1\n', banner+b'PACK result=0\n',
                    banner.replace(b'connection', b'passive'), banner.replace(b' guarded=1', b'')):
            self.assertFalse(sender.pending(bad))
        files = set(hardware.paths(True, connection_only=True))
        self.assertEqual(files - set(hardware.paths(True, scan_only=True)), {
            'bin/netbox', 'bin/wpa_supplicant', 'xl/lib/libcrypto.so.3', 'xl/lib/libssl.so.3',
            'xl/lib/libnl-3.so.200', 'xl/lib/libnl-genl-3.so.200', 'xl/lib/libpcsclite.so.1'})
        self.assertTrue(files < set(hardware.paths(True)))
        self.assertNotIn(b'network=', hardware.WPA)
        for wifi, changes in ((False, {}), (True, dict(usb_network=True)), (True, dict(scan_only=True))):
            with self.assertRaises(ValueError):
                hardware.files(wifi, connection_only=True, **changes)

    def test_historical_connection_requires_scan_and_new_preflight_once(self):
        meta, profile = connection_target()
        scan, prior = guarded_scan_target()
        hw = dict(wifi_scan_only=True, scan_recheck=True, scan_bss=4, driver_observed_ms=30000,
                  scan_observed_ms=60000, associated=False, ipv4_lease=False)
        result = dict(radio_reports=32, kernel_errors=[], hardware=hw)
        with tempfile.TemporaryDirectory() as tmp, patch.object(verify, 'check_build', return_value=scan), \
                patch.object(verify, 'check_panel', return_value=result) as panel, \
                patch.object(verify, 'check_paired_return', return_value=dict(elapsed=325)), \
                patch.object(hardware, 'require_desktop'):
            d = Path(tmp)
            (d/'profile.json').write_text(json.dumps(prior))
            (d/'status').mkdir()
            (d/'status/request.json').write_text(json.dumps(dict(host_utc=1000)))
            pre = d/'fresh'
            (pre/'status').mkdir(parents=True)
            options = dict(preflight=pre)
            for folder, target_meta in ((None, meta), (d, scan)):
                with self.assertRaises(ValueError):
                    paired_boot.check_connection_source(profile, target_meta, folder, **options)
            for change in (dict(scan_sha256='9'*64), dict(serial_sha256='9'*64), dict(preflight_sha256='f'*64)):
                with self.assertRaises(ValueError):
                    paired_boot.check_connection_source(profile | change, meta, d, **options)
            for t in (1325, 1326):
                (pre/'status/request.json').write_text(json.dumps(dict(host_utc=t, sha256=profile['preflight_sha256'])))
                if t == 1325:
                    with self.assertRaisesRegex(ValueError, 'new preflight'):
                        paired_boot.check_connection_source(profile, meta, d, **options)
            for change in (dict(associated=True), dict(scan_recheck=False), dict(ipv4_lease=True),
                           dict(scan_bss=0), dict(scan_observed_ms=59999)):
                panel.return_value = result | dict(hardware=hw | change)
                with self.assertRaises(ValueError):
                    paired_boot.check_connection_source(profile, meta, d, **options)
            good = hw | dict(calibration_ram=True, wlan0=True)
            panel.return_value = result | dict(hardware=good)
            receipt = paired_boot.check_connection_source(profile, meta, d, **options)
            self.assertEqual(receipt, d/'status/connection-requested')
            phone = paired_boot.PairedPhone(profile, Path(__file__))
            (d/'boot.img').write_bytes(b'')
            fresh = d/'fresh-receipt'
            before = {p for p in d.rglob('*')}
            assert_retired_boot(self, phone, d, meta, panel_out=d/'session',
                                host_mode='wifi-connection', scan=d, **options)
            self.assertFalse(receipt.exists())
            self.assertFalse(fresh.exists())
            self.assertEqual({p for p in d.rglob('*')}, before)
            # Simulate the old consumed receipt: replay must still be refused.
            receipt.write_text(meta['sha256']+'\n')
            with self.assertRaisesRegex(ValueError, 'already'):
                paired_boot.check_connection_source(profile, meta, d, **options)

    def test_revised_station_needs_independent_approval_after_a_controlled_stop(self):
        meta, profile = connection_target()
        scan, prior = guarded_scan_target()
        old, original = connection_target()
        del old['hardware']['station_events']
        old.update(sha256='5'*64, run_id='HT6111100000F')
        original.update(image_sha256=old['sha256'], preflight_sha256='6'*64)
        profile['station_stop_sha256'] = old['sha256']
        paired_boot.check_target(profile, meta, panel=True)
        hw = dict(wifi_scan_only=True, scan_recheck=True, scan_bss=4, driver_observed_ms=30000, wlan0=True,
                  calibration_ram=True, scan_observed_ms=60000, associated=False, ipv4_lease=False)
        result = dict(radio_reports=32, kernel_errors=[], hardware=hw)
        with tempfile.TemporaryDirectory() as tmp, patch.object(verify, 'check_panel', return_value=result), \
                patch.object(verify, 'check_paired_return', return_value=dict(elapsed=325)), \
                patch.object(verify, 'check_station_stop', return_value=1500) as stop, \
                patch.object(hardware, 'require_desktop'):
            d = Path(tmp)
            pre, prev = d/'new', d/'old'
            for folder, ts, pair in [(d, 1000, prior), (prev, 1400, original), (pre, 1600, profile)]:
                (folder/'status').mkdir(parents=True)
                (folder/'profile.json').write_text(json.dumps(pair))
                (folder/'status/request.json').write_text(json.dumps(dict(host_utc=ts, sha256='3'*64)))
            receipt = d/'status/connection-requested'
            args = dict(station_stop=prev, preflight=pre)
            with patch.object(verify, 'check_build', side_effect=lambda path: {prev: old, d: scan}[path]):
                with self.assertRaises(ValueError):
                    paired_boot.check_connection_source(profile, meta, d, preflight=pre)
                receipt.write_text('9'*64+'\n')
                with self.assertRaises(ValueError):
                    paired_boot.check_connection_source(profile, meta, d, **args)
                receipt.write_text(old['sha256']+'\n')
                for change in (dict(station_stop_sha256='7'*64), dict(hardware_sha256='1'*64),
                               dict(serial_sha256='2'*64), dict(preflight_sha256='3'*64)):
                    (prev/'profile.json').write_text(json.dumps(original | change))
                    with self.assertRaises(ValueError):
                        paired_boot.check_connection_source(profile, meta, d, **args)
                (prev/'profile.json').write_text(json.dumps(original))
                stop.return_value = 1600
                with self.assertRaisesRegex(ValueError, 'new preflight'):
                    paired_boot.check_connection_source(profile, meta, d, **args)
                stop.return_value = 1500
                ticket = paired_boot.check_connection_source(profile, meta, d, **args)
                self.assertEqual(ticket, d/'status/connection-after-station-stop-requested')
                ticket.write_text(meta['sha256']+'\n')
                self.assertEqual(receipt.read_text(), old['sha256']+'\n')
                with self.assertRaisesRegex(ValueError, 'already'):
                    paired_boot.check_connection_source(profile, meta, d, **args)

    def test_historical_repeat_requires_same_guarded_client_and_unspent_success(self):
        old, prior = connection_target()
        names = ('init', 'var/lib/dbus/machine-id', 'bin/hardware', 'bin/xbridge',
                 'usr/bin/fajita-settings', 'etc/wpa.conf', 'etc/hardware.list')
        entries = {name: dict(sha256='1'*64, size=12, mode=0o755) for name in names}
        old.update(entries=entries, retail_sha256='9'*64)
        changed = {name: entries[name] | dict(sha256='2'*64) for name in names[:2]}
        meta = old | dict(run_id='HT6111100000F', sha256='5'*64, entries=entries | changed)
        profile = prior | dict(image_sha256=meta['sha256'], preflight_sha256='6'*64,
                               connection_sha256=old['sha256'])
        del profile['scan_sha256']
        paired_boot.check_target(profile, meta, panel=True)
        for change in (dict(scan_sha256='7'*64), dict(connection_sha256='6'*64), dict(connection_sha256=False),
                       dict(connection_sha256='5'*64), dict(station_stop_sha256='7'*64)):
            with self.assertRaises(ValueError):
                paired_boot.check_target(profile | change, meta, panel=True)
        paired_boot.check_matching_station(old, meta)
        for change in (dict(hardware=old['hardware'] | dict(sha256='0'*64)), dict(retail_sha256='5'*64),
                       dict(run_id=old['run_id']), dict(sha256=old['sha256']), dict(entries={}),
                       dict(entries=entries | dict(init=entries['init'] | dict(size=13))),
                       dict(entries=entries | {'bin/hardware': changed['init']})):
            with self.assertRaises(ValueError):
                paired_boot.check_matching_station(old, meta | change)
        hw = dict(wifi_connection_only=True, calibration_ram=True, wlan0=True, associated=True,
                  ipv4_lease=True, driver_observed_ms=30100, connection_observed_ms=60100)
        good = dict(radio_reports=65, kernel_errors=[], hardware=hw)
        with tempfile.TemporaryDirectory() as tmp, patch.object(verify, 'check_build', return_value=old), \
                patch.object(verify, 'check_panel', return_value=good) as panel, \
                patch.object(verify, 'check_paired_return', return_value=dict(elapsed=625)) as returned, \
                patch.object(hardware, 'require_desktop'):
            d = Path(tmp)
            pre = d/'fresh'
            (d/'profile.json').write_text(json.dumps(prior))
            (d/'status').mkdir()
            (d/'status/request.json').write_text(json.dumps(dict(host_utc=1000)))
            (pre/'status').mkdir(parents=True)
            args = dict(connection=d, preflight=pre)
            for scan, options in ((d, args), (None, dict(preflight=pre)), (None, dict(connection=d))):
                with self.assertRaises(ValueError):
                    paired_boot.check_connection_source(profile, meta, scan, **options)
            for change in (dict(serial_sha256='4'*64), dict(connection_sha256='7'*64),
                           dict(preflight_sha256=prior['preflight_sha256'])):
                with self.assertRaises(ValueError):
                    paired_boot.check_connection_source(profile | change, meta, None, **args)
            for t in (1625, 1626):
                (pre/'status/request.json').write_text(json.dumps(dict(host_utc=t, sha256='6'*64)))
                if t == 1625:
                    with self.assertRaisesRegex(ValueError, 'new preflight'):
                        paired_boot.check_connection_source(profile, meta, None, **args)
            for change in (dict(associated=False), dict(ipv4_lease=False), dict(wifi_connection_only=False),
                           dict(driver_observed_ms=29999), dict(connection_observed_ms=59999)):
                panel.return_value = good | dict(hardware=hw | change)
                with self.assertRaises(ValueError):
                    paired_boot.check_connection_source(profile, meta, None, **args)
            for change in (dict(kernel_errors=['fault']), dict(radio_reports=1)):
                panel.return_value = good | change
                with self.assertRaises(ValueError):
                    paired_boot.check_connection_source(profile, meta, None, **args)
            panel.return_value = good
            returned.side_effect = ValueError('missing paired return')
            with self.assertRaisesRegex(ValueError, 'missing paired return'):
                paired_boot.check_connection_source(profile, meta, None, **args)
            returned.side_effect = None
            ticket = paired_boot.check_connection_source(profile, meta, None, **args)
            self.assertEqual(ticket, d/'status/next-connection-requested')
            self.assertFalse(ticket.exists())
            phone = paired_boot.PairedPhone(profile, Path(__file__))
            (d/'boot.img').write_bytes(b'')
            fresh = pre/'status/power-requested'
            before = {p for p in d.rglob('*')}
            assert_retired_boot(self, phone, d, meta, panel_out=d/'session',
                                host_mode='wifi-connection', **args)
            self.assertFalse(ticket.exists())
            self.assertFalse(fresh.exists())
            self.assertEqual({p for p in d.rglob('*')}, before)
            # Simulate the old consumed receipt: replay must still be refused.
            ticket.write_text(meta['sha256']+'\n')
            with self.assertRaisesRegex(ValueError, 'already'):
                paired_boot.check_connection_source(profile, meta, None, **args)

    def test_archived_station_stop_needs_live_loading_and_a_matching_early_return(self):
        # The old parser's shared code cannot distinguish an event from
        # a socket error. Only the pre-list exit can be reviewed here.
        meta, profile = connection_target()
        del meta['hardware']['station_events']
        base = (image.MAGIC.ljust(64, b'\0') + image.CMDLINE).ljust(image.PAGE, b'\0')
        meta['sha256'] = image.sha(base)
        before = paired_boot.FIXED | profile['ab'] | {'battery-voltage': '3850'}
        utc = 1700000000
        request = dict(host_utc=utc, run_id=meta['run_id'], before=before, sha256=meta['sha256'],
                       boot_sha256=image.sha(paired_boot.clock_image.stamp(base, utc)))
        returned = dict(before=before, after=before, elapsed=95, image=meta['sha256'])
        power = 'POWER bq27411-0 capacity=50 voltage_uV=3840000 current_uA=10000 temp_dC=313 status=Charging\n'
        head = ('HARMATTAN-RAM '+meta['run_id']+'\nCLOCK source=host sample=1700000000 realtime=1700000001\n'
                'module /fajita_ams641rw.ko loaded\nfb0=1080,2340\ndisplay=msmdrmfb\nPANEL_REPORT phase=boot 1\n'
                'DISPLAY_INIT driver=ams641rw bound=1 prepared=1 enabled=1 active=1\n'
                'module /fajita_panel_state.ko loaded\nDCS phase=online seq=1\nDEVICES_SAMPLED\nDISPLAY stride=4352\n'
                'HARDWARE session=600 wifi=1\nPACK ready\nWIFI_TEST connection=1 guarded=1\nPACK result=0\n'
                'RADIO_LOG ready=1\nMODEM deferred=1\nCONTROLS ready=1\nEXIT settings-check=0\nEXIT music-check=0\n'
                'DSP running=1 card=1 control=1 pd=1 tftp=1\nGPU device=630 backend=turnip compare=exact\n'
                'AUDIO pcm=2 rate=48000 frames=8192 drained=1\nCONTACT count=1 ready=1\nWLAN armed=button\n'
                'WLAN permit=1\nMODEM requested=manual\nDRIVER group=modem count=2 errno=0\n'
                'MODEM calibration_ram=1 driver=1\nDRIVER group=ipa count=1 errno=0\n'
                'MODEM services=1 recovery=disabled\nMODEM start_errno=0\nMODEM started=1\n'
                'RADIO_WINDOW ms=4000 samples=41 max_gap_ms=100\nMODEM ready=1 ipa=1 wlfw=1\n')
        rows = [(35000, head+power)]
        for i in range(1, 8):
            rows.extend([(40000+i*400, f'WLAN inserting={i}\n'), (40300+i*400, f'WLAN inserted={i}\n')])
        rows.append((45000, 'DRIVER group=wifi count=7 errno=0\nMODEM running=1 rmtfs=1 interface=1\n'))
        rows.extend((48000+i*10000, f'WLAN monitor down=1 ms={i*10000}\n') for i in range(4))
        rows.append((79000, power+'WIFI station=starting\nWIFI supplicant=1 scan=started\n'))
        stop = 'WIFI failed=8\nEarly return: modem observation stopped\n'
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            status = folder/'status'
            status.mkdir()
            (folder/'boot.img').write_bytes(base)
            (status/'frames.json').write_text('{}')
            (status/'request.json').write_text(json.dumps(request))

            def check(chunks=rows, tail=stop, result=returned):
                data, journal = bytearray(), []
                for ms, chunk in chunks + [(82000, tail)]:
                    data.extend(chunk.encode())
                    journal.append(json.dumps(dict(ms=ms, size=len(data), sha256=image.sha(data))))
                (status/'report.txt').write_bytes(data)
                (status/'timeline.jsonl').write_text('\n'.join(journal)+'\n')
                (status/'return.json').write_text(json.dumps(result))
                return verify.check_station_stop(meta, folder, expected_ab=profile['ab'])

            self.assertEqual(check(), utc+95)
            with self.assertRaises(ValueError):
                verify.check_paired_return(meta, folder, status, expected_ab=profile['ab'])
            for extra in ('WIFI listed=1', 'WIFI association=requested', 'RADIO_LOG lost=1',
                          'WIFI lease=ipv4', 'GPU fallback step=185', 'HARDWARE session=600 wifi=1'):
                with self.subTest(extra=extra), self.assertRaises(ValueError):
                    check(tail=extra+'\n'+stop)
            for change in (dict(elapsed=10), dict(elapsed=600), dict(image='0'*64),
                           dict(after=before | {'current-slot': 'b'})):
                with self.assertRaises(ValueError):
                    check(result=returned | change)
            for i in (1, 16, 19):
                merged = (rows[i+1][0], rows[i][1]+rows[i+1][1])
                with self.subTest(i=i), self.assertRaises(ValueError):
                    check(chunks=rows[:i]+[merged]+rows[i+2:])
            with self.assertRaises(ValueError):
                check(tail=stop.replace('failed=8', 'failed=12'))

    def test_connection_driver_station_and_receipts(self):
        meta, _ = connection_target()
        with tempfile.TemporaryDirectory() as tmp:
            def run(name, *cases):
                exe = Path(tmp)/name
                subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-DWITH_WIFI_JOIN=1',
                                '-DUI_SECONDS=600', Path(__file__).with_name(name+'.c'), '-o', exe], check=True)
                for case in cases:
                    subprocess.check_output([exe, case])
                if name != 'host_power':
                    return subprocess.check_output([exe], text=True)
            run('events')
            run('host_power', 'normal', 'hot', 'offline', 'crash', 'lost', 'wlan', 'contact')
            startup = run('modem')
            events = run('station', 'event', 'lease', 'address', 'carrier', 'host', 'cipher', 'timeout')
        prefix = ('header\nHARDWARE session=600 wifi=1\nPACK ready\nWIFI_TEST connection=1 guarded=1 events=2\nPACK result=0\n'
                  'RADIO_LOG ready=1\nMODEM deferred=1\nCONTROLS ready=1\nEXIT settings-check=0\n'
                  'EXIT music-check=0\nDSP running=1 card=1 control=1 pd=1 tftp=1\n'
                  'GPU device=630 backend=turnip compare=exact\nAUDIO pcm=2 rate=48000 frames=8192 drained=1\n'
                  'CONTACT count=1 ready=1\nWLAN armed=button\nWLAN permit=1\nMODEM requested=manual\n')
        report = prefix + startup + events
        result = hardware.check_connection_report(report)
        self.assertEqual(result['driver_observed_ms'], 30000)
        self.assertEqual(result['connection_observed_ms'], 60000)
        self.assertEqual(result['listed_counts'], [2])
        self.assertTrue(result['associated'] and result['ipv4_lease'])
        with patch.object(hardware, 'require_desktop'):
            hardware.require_active(result, connected=True)
            for key in ('ipv4_lease', 'associated', 'connection_observed_ms', 'driver_observed_ms'):
                with self.assertRaises(ValueError):
                    hardware.require_active(result | {key: 0}, connected=True)
        end = ('VIEWER_EXIT=finished\nEXIT bridge=0\nGPU completed=500 dispatch_ms=310 fallback=0\n'
               'END status=0 updates=500 touch=14 swipes=2 cancelled=0 errors=0\n')
        self.assertEqual(receiver.hardware_ending((report+end).encode(), info=meta['hardware']), 'completed')
        with self.assertRaises(ValueError):
            receiver.hardware_ending((report+end).encode(), info=guarded_scan_target()[0]['hardware'])
        no_profile = 'WIFI scan=no_profile\n'
        clean = report.replace(no_profile, '')
        self.assertEqual(hardware.check_connection_report(clean), result)
        for event in ('WIFI scan=complete', 'WIFI listed=', 'WIFI association=requested'):
            with self.assertRaises(ValueError):
                hardware.check_connection_report(report.partition(event)[0])
        with self.assertRaises(ValueError):
            hardware.check_connection_report(report.replace(no_profile, no_profile*2))
        late = clean.replace('WIFI association=requested', no_profile+'WIFI association=requested')
        self.assertEqual(hardware.check_connection_report(late), result)
        with self.assertRaises(ValueError):
            hardware.check_connection_report(clean+no_profile)
        with self.assertRaisesRegex(hardware.ModemCheckError, 'failed=17'):
            hardware.check_connection_report(clean+'WIFI failed=17\n')
        for line in ('WLAN permit=1', 'CONTACT count=1 ready=1', 'WLAN inserted=2',
                     'WLAN monitor down=1 ms=30000', *events.replace(no_profile, '').splitlines()):
            with self.subTest(line=line), self.assertRaises(ValueError):
                hardware.check_connection_report(report.replace(line+'\n', ''))
        for line in ('WIFI association=requested', 'WIFI lease=ipv4', 'WIFI stopped=manual',
                     'WIFI monitor carrier=0 ms=70000', 'WIFI failed=6', 'WIFI name=private',
                     'GPU fallback step=185', 'RADIO_LOG lost=1', 'MODEM failed=6 services=63 ipa_link=0'):
            with self.subTest(extra=line), self.assertRaises(ValueError):
                hardware.check_connection_report(report+line+'\n')
        summary = radio_review.summarize((report+'WIFI listed=1 private\nWIFI ssid=private\n').encode(), [])
        self.assertNotIn('private', json.dumps(summary))
        self.assertEqual(sum(e['event'] == 'connected' for e in summary['events']), 7)

    def test_scan_requires_its_own_guarded_build_and_permission(self):
        meta, profile = guarded_scan_target()
        paired_boot.check_target(profile, meta, panel=True)
        self.assertTrue(hardware.radio_hold(meta))
        self.assertEqual(hardware.launch_mode(meta), 'passive-scan')
        for change in (dict(scan_recheck=False), dict(scan_recheck=1), dict(wifi_scan_only=1),
                       dict(wifi_driver_only=False), dict(wlfw_sha256='a'*64), dict(driver_sha256='f'*64),
                       dict(modem_evidence_sha256='b'*64), dict(modem_check='power'), dict(manual_wifi=False)):
            with self.assertRaises(ValueError):
                paired_boot.check_target(profile | change, meta, panel=True)
        for change in (dict(scan_recheck=1), dict(scan_recheck=False), dict(seconds=301),
                       dict(usb_network=False), dict(wifi_driver_only=True), dict(embedded=False)):
            with self.assertRaises(ValueError):
                receiver.Sender(meta | dict(hardware=meta['hardware'] | change), b'abc', 123, host_mode='passive-scan')
        for other in (scan_target()[0], driver_target()[0], meta | dict(kernel_sha256='7'*64)):
            with self.assertRaises(ValueError):
                receiver.Sender(other, b'abc', 123, host_mode='passive-scan')
        for wrong in (None, 'host-power', 'host-wlfw', 'wlan-driver'):
            with self.assertRaises(ValueError):
                receiver.Sender(meta, b'abc', 123, host_mode=wrong)
        sender = receiver.Sender(meta, b'abc', 123, host_mode='passive-scan')
        prefix = b'\nHARDWARE session=300 wifi=1\nPACK ready\n'
        banner = b'WIFI_TEST passive=1 guarded=1\n'
        self.assertTrue(sender.pending(prefix+banner))
        for tail in (b'', b'WIFI_TEST passive=1\n', banner*2, banner+b'WLAN_TEST driver=1\n',
                     banner+b'MODEM_TEST mode=power\n', banner+b'WIFI_TEST passive=1\n'):
            self.assertFalse(sender.pending(prefix+tail))

    def test_historical_scan_requires_driver_evidence_and_retired_boot(self):
        meta, profile = guarded_scan_target()
        prev, prior = driver_target()
        hw = dict(wifi_driver_only=True, wlan_down=True, driver_observed_ms=260000)
        result = dict(radio_reports=89, kernel_errors=[], hardware=hw)
        with tempfile.TemporaryDirectory() as tmp, patch.object(verify, 'check_build', return_value=prev), \
                patch.object(verify, 'check_panel', return_value=result), \
                patch.object(verify, 'check_paired_return') as checked, patch.object(hardware, 'require_active'):
            d = Path(tmp)
            (d/'profile.json').write_text(json.dumps(prior))
            (d/'status').mkdir()
            (d/'boot.img').write_bytes(b'dummy')
            for change in (dict(serial_sha256='0'*64), dict(driver_sha256='2'*64),
                           dict(hardware_sha256='1'*64), dict(preflight_sha256=prior['preflight_sha256'])):
                with self.assertRaises(ValueError):
                    paired_boot.check_driver(profile | change, meta, d)
            checked.assert_not_called()
            for change in (dict(radio_reports=0), dict(kernel_errors=['fault']),
                           dict(hardware=hw | dict(wlan_down=False)), dict(hardware=hw | dict(driver_observed_ms=59999))):
                with patch.dict(result, change), self.assertRaises(ValueError):
                    paired_boot.check_driver(profile, meta, d)
            ticket = paired_boot.check_driver(profile, meta, d)
            self.assertEqual(ticket, d/'status/scan-requested')
            phone = paired_boot.PairedPhone(profile, Path(sys.executable))
            before = {p for p in d.rglob('*')}
            with patch.object(phone, '_command') as command:
                with self.assertRaisesRegex(ValueError, 'need the matching build'):
                    phone.boot_once(d, meta, panel_out=d/'test', driver=d)
                with self.assertRaisesRegex(ValueError, 'need the matching build'):
                    phone.boot_once(d, meta, panel_out=d/'test', driver=d, host_mode='wlan-driver')
                assert_retired_boot(self, phone, d, meta, panel_out=d/'test',
                                    driver=d, host_mode='passive-scan')
                assert_retired_boot(self, phone, d, meta, panel_out=d/'test',
                                    host_mode='passive-scan')
                command.assert_not_called()
            self.assertFalse(ticket.exists())
            self.assertFalse((d/'other').exists())
            self.assertFalse((d/'test').exists())
            self.assertEqual({p for p in d.rglob('*')}, before)
            # Simulate the old consumed receipt: replay must still be refused.
            ticket.write_text(meta['sha256']+'\n')
            with self.assertRaisesRegex(ValueError, 'already'):
                paired_boot.check_driver(profile, meta, d)

    def test_historical_expired_scan_needs_original_driver_and_new_preflight_once(self):
        driver, paired = driver_target()
        old, original = guarded_scan_target()
        new = old | dict(sha256='8'*64, run_id='HT6111100000E')
        profile = original | dict(image_sha256=new['sha256'], preflight_sha256='9'*64,
                                  expired_scan_sha256=old['sha256'])
        paired_boot.check_target(profile, new, panel=True)
        for value in (False, '', profile['driver_sha256'], profile['preflight_sha256'], new['sha256']):
            with self.assertRaises(ValueError):
                paired_boot.check_target(profile | dict(expired_scan_sha256=value), new, panel=True)
        with self.assertRaises(ValueError):
            paired_boot.check_target(paired | dict(expired_scan_sha256=old['sha256']), driver, panel=True)
        hw = dict(wifi_driver_only=True, wlan_down=True, driver_observed_ms=260000)
        result = dict(radio_reports=89, kernel_errors=[], hardware=hw)
        with tempfile.TemporaryDirectory() as tmp, patch.object(verify, 'check_build') as build, \
                patch.object(verify, 'check_panel', return_value=result), patch.object(hardware, 'require_active'), \
                patch.object(verify, 'check_expired_scan') as expiry, \
                patch.object(verify, 'check_paired_return', return_value=dict(elapsed=325)):
            d, late, pre = [Path(tmp)/name for name in ('driver', 'late', 'pre')]
            for folder in (d, late, pre):
                (folder/'status').mkdir(parents=True)
            build.side_effect = {d: driver, late: old}.__getitem__
            (d/'profile.json').write_text(json.dumps(paired))
            (late/'profile.json').write_text(json.dumps(original))
            (late/'status/request.json').write_text(json.dumps(dict(host_utc=1000)))
            (pre/'status/request.json').write_text(json.dumps(dict(host_utc=1400, sha256=profile['preflight_sha256'])))
            first = d/'status/scan-requested'
            first.write_text(old['sha256']+'\n')
            options = dict(expired_scan=late, preflight=pre)
            for bad in ({}, dict(expired_scan=late), dict(preflight=pre)):
                with self.assertRaises(ValueError):
                    paired_boot.check_driver(profile, new, d, **bad)
            with self.assertRaises(ValueError):
                paired_boot.check_driver(original, old, d, **options)
            for change in (dict(serial_sha256='3'*64), dict(driver_sha256='4'*64),
                           dict(preflight_sha256=profile['preflight_sha256']), dict(expired_scan_sha256='3'*64)):
                (late/'profile.json').write_text(json.dumps(original | change))
                with self.assertRaises(ValueError):
                    paired_boot.check_driver(profile, new, d, **options)
            (late/'profile.json').write_text(json.dumps(original))
            expiry.assert_not_called()
            with patch.object(verify, 'check_expired_scan', side_effect=ValueError('radio activity')), \
                    self.assertRaisesRegex(ValueError, 'radio activity'):
                paired_boot.check_driver(profile, new, d, **options)
            (late/'status/request.json').write_text(json.dumps(dict(host_utc=1100)))
            with self.assertRaisesRegex(ValueError, 'new preflight'):
                paired_boot.check_driver(profile, new, d, **options)
            (late/'status/request.json').write_text(json.dumps(dict(host_utc=1000)))
            ticket = paired_boot.check_driver(profile, new, d, **options)
            self.assertEqual(ticket, d/'status/scan-after-expiry-requested')
            self.assertFalse(ticket.exists())
            (d/'boot.img').write_bytes(b'dummy')
            phone = paired_boot.PairedPhone(profile, Path(sys.executable))
            before = {p for p in Path(tmp).rglob('*')}
            assert_retired_boot(self, phone, d, new, panel_out=d/'test',
                                driver=d, host_mode='passive-scan', **options)
            self.assertEqual(first.read_text(), old['sha256']+'\n')
            self.assertFalse(ticket.exists())
            self.assertFalse((pre/'status/power-requested').exists())
            self.assertEqual({p for p in Path(tmp).rglob('*')}, before)
            # Simulate the old consumed receipt: replay must still be refused.
            ticket.write_text(new['sha256']+'\n')
            with self.assertRaisesRegex(ValueError, 'already'):
                paired_boot.check_driver(profile, new, d, **options)

    def test_driver_needs_its_own_image_authorization_and_banner(self):
        meta, profile = driver_target()
        paired_boot.check_target(profile, meta, panel=True)
        self.assertTrue(hardware.radio_hold(meta))
        for change in (dict(wifi_driver_only=1), dict(modem_check=None), dict(wifi_scan_only=False),
                       dict(wlfw_sha256='a'*64), dict(preflight_sha256='0'), dict(manual_wifi=False),
                       dict(wifi_calibration_readonly=False)):
            with self.assertRaises(ValueError):
                paired_boot.check_target(profile | change, meta, panel=True)
        for change in (dict(wifi_driver_only=False), dict(usb_network=False), dict(wifi_scan_only=True),
                       dict(host_recheck=True), dict(modem_check='host-wlfw'), dict(seconds=301)):
            with self.assertRaises(ValueError):
                receiver.Sender(meta | dict(hardware=meta['hardware'] | change), b'abc', 123, host_mode='wlan-driver')
        for auth in (None, 'host-power', 'host-wlfw'):
            with self.assertRaises(ValueError):
                receiver.Sender(meta, b'abc', 123, host_mode=auth)
        for other in (scan_target()[0], target('host-wlfw')[0], meta | dict(kernel_sha256='9'*64)):
            with self.assertRaises(ValueError):
                receiver.Sender(other, b'abc', 123, host_mode='wlan-driver')
        sender = receiver.Sender(meta, b'abc', 123, host_mode='wlan-driver')
        start = b'\nHARDWARE session=300 wifi=1\nPACK ready\n'
        banner = b'WLAN_TEST driver=1\n'
        self.assertTrue(sender.pending(start+banner))
        for row in (start, start+banner*2, start+banner+b'WIFI_TEST passive=1\n',
                    start+b'WIFI_TEST passive=1\n', start+banner+b'MODEM_TEST mode=host-power\n'):
            self.assertFalse(sender.pending(row))

    def test_historical_driver_evidence_is_bound_and_one_use(self):
        meta, profile = driver_target()
        previous, prior = target('host-wlfw')
        with self.assertRaises(ValueError):
            paired_boot.check_wlfw(profile, meta, None)
        hw = dict(modem_check='host-wlfw', modem_observed_ms=270000)
        result = dict(kernel_errors=[], hardware=hw, radio_reports=39)
        with tempfile.TemporaryDirectory() as tmp, patch.object(verify, 'check_build', return_value=previous), \
                patch.object(verify, 'check_panel', return_value=result), \
                patch.object(verify, 'check_paired_return'), patch.object(hardware, 'require_active'):
            root = Path(tmp)
            (root/'status').mkdir()
            (root/'profile.json').write_text(json.dumps(prior))
            with self.assertRaises(ValueError):
                paired_boot.check_wlfw(profile, meta, root)
            prior['preflight_sha256'] = 'e'*64
            (root/'profile.json').write_text(json.dumps(prior))
            for change in (dict(serial_sha256='3'*64), dict(wlfw_sha256='f'*64)):
                with self.assertRaises(ValueError):
                    paired_boot.check_wlfw(profile | change, meta, root)
            for change in (dict(kernel_errors=['fault']), dict(radio_reports=1),
                           dict(hardware=hw | dict(modem_observed_ms=239999))):
                with patch.dict(result, change), self.assertRaises(ValueError):
                    paired_boot.check_wlfw(profile, meta, root)
            ticket = paired_boot.check_wlfw(profile, meta, root)
            self.assertEqual(ticket, root/'status/driver-requested')
            (root/'boot.img').write_bytes(b'test')
            phone = paired_boot.PairedPhone(profile, Path(sys.executable))
            before = {p for p in root.rglob('*')}
            with patch.object(phone, '_command') as command:
                with self.assertRaisesRegex(ValueError, 'need the matching build'):
                    phone.boot_once(root, meta, panel_out=root/'test', wlfw=root)
                assert_retired_boot(self, phone, root, meta, panel_out=root/'test',
                                    wlfw=root, host_mode='wlan-driver')
                command.assert_not_called()
            self.assertFalse(ticket.exists())
            self.assertFalse((root/'other').exists())
            self.assertFalse((root/'test').exists())
            self.assertEqual({p for p in root.rglob('*')}, before)
            # Simulate the old consumed receipt: replay must still be refused.
            ticket.write_text(meta['sha256']+'\n')
            with self.assertRaisesRegex(ValueError, 'already'):
                paired_boot.check_wlfw(profile, meta, root)

    def test_driver_service_and_live_evidence_without_scanning(self):
        with tempfile.TemporaryDirectory() as tmp:
            for source, cases in [('host_power', ('normal', 'hot', 'offline', 'crash', 'lost', 'wlan', 'contact')),
                                  ('events', ()), ('modem', ())]:
                exe = Path(tmp)/source
                subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-DWITH_WLAN_DRIVER=1',
                                '-DUI_SECONDS=300', Path(__file__).with_name(source+'.c'), '-o', exe], check=True)
                for case in cases:
                    subprocess.run([exe, case], check=True)
                if not cases:
                    startup = subprocess.check_output([exe], text=True)
            for token in ('allow', 'absent', 'untrusted', 'link', 'late', 'busy'):
                subprocess.run([exe], env=dict(os.environ, HOST_TEST=token), check=True)
        prefix = ('header\nHARDWARE session=300 wifi=1\nPACK ready\nWLAN_TEST driver=1\nPACK result=0\n'
                  'RADIO_LOG ready=1\nMODEM deferred=1\nCONTROLS ready=1\nEXIT settings-check=0\n'
                  'EXIT music-check=0\nDSP running=1 card=1 control=1 pd=1 tftp=1\n'
                  'GPU device=630 backend=turnip compare=exact\nAUDIO pcm=2 rate=48000 frames=8192 drained=1\n'
                  'CONTACT count=1 ready=1\nWLAN armed=button\nWLAN permit=1\nMODEM requested=manual\n')
        report = prefix+startup
        result = hardware.check_driver_report(report)
        self.assertEqual(result['driver_observed_ms'], 60000)
        self.assertTrue(result['wlan_down'])
        self.assertFalse(result['associated'])
        qmi = 'RADIO_LOG event=ath_qmi ms=20000\n'
        self.assertEqual(hardware.check_driver_report(report+qmi), result)
        with self.assertRaisesRegex(ValueError, 'before the platform module'):
            hardware.check_driver_report(prefix+qmi+startup)
        with self.assertRaisesRegex(ValueError, 'invalid kernel observation'):
            hardware.check_driver_report(report+qmi+'RADIO_LOG event=ath_fw ms=19999\n')
        with self.assertRaisesRegex(ValueError, 'kernel observation'):
            hardware.check_driver_report(report.replace('RADIO_LOG ready=1\n', '')+'RADIO_LOG ready=1\n')
        for wrong in ('WLAN permit=1', 'WLAN armed=button', 'WLAN inserted=4', 'RADIO_WINDOW',
                      'CONTACT count=1 ready=1', 'ms=60000', 'MODEM requested=manual'):
            with self.assertRaises(ValueError):
                hardware.check_driver_report(report.replace(wrong, ''))
        for extra in ('WIFI scan=passive api=nl80211', 'WLAN permit=1', 'RADIO_LOG lost=1',
                      'WLAN monitor down=0 ms=70000', 'RADIO_LOG event=ath_error ms=111',
                      'MODEM failed=5 services=63 ipa_link=1 reason=host'):
            with self.assertRaises(ValueError):
                hardware.check_driver_report(report+extra+'\n')
        review = radio_review.summarize((report+'WLAN inserting=private\n').encode(), [])
        self.assertEqual(review['samples'], 7)
        self.assertEqual(sum(e['event']=='module_inserted' for e in review['events']), 7)
        self.assertNotIn('private', json.dumps(review))

    def test_offline_review_is_paired_redacted_and_never_a_return_receipt(self):
        meta, profile = target('host-wlfw')
        base = image.MAGIC.ljust(64, b'\0') + image.CMDLINE.ljust(512, b'\0') + bytes(4096)
        profile['image_sha256'] = meta['sha256'] = image.sha(base)
        utc = 1800000000
        state = paired_boot.FIXED | profile['ab'] | {'battery-voltage': '3890'}
        request = dict(run_id=meta['run_id'], host_utc=utc, sha256=meta['sha256'], before=state,
                       boot_sha256=image.sha(paired_boot.clock_image.stamp(base, utc)))
        first = (f'HARMATTAN-RAM {meta["run_id"]}\nCLOCK source=host sample={utc} realtime={utc}\n'
                 'PACK ready\nMODEM_TEST mode=host-wlfw\nPACK result=0\nMODEM started=1\n').encode()
        last = first + (b'RADIO_LOG event=remote ms=23042\nRADIO_LOG event=private ms=23500\n'
                        b'MODEM failed=4 services=31 ipa_link=1 reason=services\n'
                        b'GPU fallback step=185 vk_result=-4\nEarly return: private contents\n')
        with tempfile.TemporaryDirectory() as tmp, patch.object(verify, 'check_build', return_value=meta), \
                patch.object(paired_boot.PairedPhone, '_command') as command:
            build = Path(tmp)
            session = build/'status'
            session.mkdir()
            (build/'boot.img').write_bytes(base)
            (session/'request.json').write_text(json.dumps(request))
            with ExitStack() as files:
                journal = receiver.RadioJournal(session, files)
                journal.append(b'', first)
                journal.append(first, last)
            def inspect():
                result = radio_review.review(build, profile, session)
                for field in ('private', 'host_utc', meta['run_id'], meta['usb_id'], meta['sha256']):
                    self.assertNotIn(field, json.dumps(result))
                return result
            result = inspect()
            self.assertTrue(result['diagnostic_only'])
            self.assertIsNone(result['paired_return'])
            self.assertEqual(result['usb_reports'], 2)
            self.assertEqual(result['kernel_categories'], {'remote': 1})
            self.assertEqual(result['events'][-3]['reason'], 'services')
            self.assertEqual(result['events'][-2]['vk_result'], -4)
            self.assertEqual(result['events'][-1]['received_ms'], result['last_receipt_ms'])
            self.assertFalse((session/'return.json').exists())
            returned = dict(image=meta['sha256'], before=state, after=state, elapsed=217)
            (session/'return.json').write_text(json.dumps(returned))
            self.assertFalse(inspect()['paired_return']['within_duration'])
            with self.assertRaisesRegex(ValueError, 'duration'):
                verify.check_paired_return(meta, build, session)
            for key in ('image_sha256', 'hardware_sha256', 'panel_usb_id', 'modem_check'):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    radio_review.review(build, profile | {key: '0'*64}, session)
            for key, wrong in [('host_utc', utc-1), ('run_id', 'other'), ('boot_sha256', '0'*64)]:
                (session/'request.json').write_text(json.dumps(request | {key: wrong}))
                with self.assertRaises(ValueError):
                    inspect()
            (session/'request.json').write_text(json.dumps(request))
            (session/'report.txt').write_bytes(last.replace(b'host-wlfw', b'host-power'))
            with self.assertRaisesRegex(ValueError, 'banner'):
                inspect()
            (session/'report.txt').write_bytes(last.replace(b'remote', b'memory'))
            with self.assertRaisesRegex(ValueError, 'timeline'):
                inspect()
            command.assert_not_called()

    def test_historical_failure_does_not_invent_a_cause_or_a_time(self):
        data = (b'MODEM ready=1 ipa=1 wlfw=1\nDRIVER group=wifi count=7 errno=0\n'
                b'MODEM failed=5 services=63 ipa_link=1\nGPU fallback step=185\n'
                b'MODEM failed=5 services=63 ipa_link=1 reason=private\nWIFI private\n')
        review = radio_review.summarize(data, [])
        self.assertIsNone(review['usb_reports'])
        self.assertTrue(all(e['received_ms'] is None for e in review['events']))
        self.assertEqual([e['event'] for e in review['events']],
                         ['ipa_wlfw_ready', 'wlan_modules', 'modem_stop', 'gpu_fallback'])
        self.assertNotIn('reason', review['events'][2])
        self.assertIsNone(review['events'][3]['vk_result'])
        self.assertNotIn('private', json.dumps(review))

    def test_offline_review_preserves_numeric_diagnostics_without_log_text(self):
        first = (b'MODEM start_errno=110\nMODEM start_errno=111111111\n'
                 b'DRIVER group=wifi count=6 errno=125\nDRIVER group=private count=0 errno=2\n')
        data = first+b'RADIO_WINDOW ms=4010 samples=41 max_gap_ms=101\nMODEM failed=5 services=63 ipa_link=1 reason=mss\n'
        events = radio_review.summarize(data, [(7, len(first)), (14, len(data))])['events']
        self.assertEqual(events, [dict(event='start_error', received_ms=7, errno=110),
                                  dict(event='driver_error', received_ms=7, group='wifi', inserted=6, errno=125),
                                  dict(event='readiness_window', received_ms=14, duration_ms=4010,
                                       samples=41, max_gap_ms=101),
                                  dict(event='modem_stop', received_ms=14, failed=5, services=63,
                                       ipa_link=1, reason='mss')])

    def test_host_gate_requires_usb_battery_capture_and_launch_health(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'gate'
            service = Path(tmp)/'modem'
            for opts in ([], ['-DWITH_WLFW_CHECK=1']):
                cc = ['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', *opts]
                subprocess.run([*cc, Path(__file__).with_name('host_power.c'), '-o', exe], check=True)
                for case in ('normal', 'hot', 'offline', 'crash', 'lost', 'wlan', 'contact'):
                    subprocess.run([exe, case], check=True)
                subprocess.run([*cc, '-DWITH_MODEM_POWER=1', '-DWITH_HOST_POWER=1', '-DUI_SECONDS=300',
                                Path(__file__).with_name('modem.c'), '-o', service], check=True)
                for case in ('allow', 'absent', 'untrusted', 'link', 'late', 'busy'):
                    subprocess.run([service], env=dict(os.environ, HOST_TEST=case), check=True)
                startup = subprocess.check_output([service], text=True)
                self.assertEqual('link_down=1 wlfw=1' in startup, bool(opts))
                self.assertNotIn('DRIVER group=wifi', startup)

    def test_host_power_needs_separate_approval_at_boot_and_transfer(self):
        self.assertEqual(hardware.paths(False, modem_check='host-power'),
                         hardware.paths(False, modem_check='power'))
        base = b'\nHARDWARE session=300 wifi=0\nPACK ready\nMODEM_TEST mode='
        for mode in hardware.HOST_CHECKS:
            meta, profile = target(mode)
            paired_boot.check_target(profile, meta, panel=True)
            old = meta | dict(hardware={k: v for k, v in meta['hardware'].items() if k != 'host_recheck'})
            self.assertEqual(hardware.host_check(old), mode)
            with self.assertRaisesRegex(ValueError, 'offline review'):
                receiver.Sender(old, b'abc', 123, host_mode=mode)
            with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(ValueError, 'offline review'):
                paired_boot.PairedPhone(profile, Path(sys.executable)).boot_once(
                    Path(tmp), old, panel_out=Path(tmp)/'status', host_mode=mode)
            for bad in (False, None, 1, 'yes'):
                with self.assertRaises(ValueError):
                    hardware.modem_mode(meta['hardware'] | dict(host_recheck=bad))
            with self.assertRaises(ValueError):
                paired_boot.check_preflight(profile, meta, None)
            with self.assertRaises(ValueError):
                receiver.Sender(meta, None, 123, host_mode=mode)
            sender = receiver.Sender(meta, b'abc', 123, host_mode=mode)
            record = base+mode.encode()+b'\n'
            self.assertTrue(sender.pending(record))
            for tail in (b'WIFI_TEST passive=1\n', b'Early return: power key\n'):
                self.assertFalse(sender.pending(record+tail))
            for other in set(hardware.MODEM_SECONDS) - {mode}:
                self.assertFalse(sender.pending(base+other.encode()+b'\n'))
                with self.assertRaises(ValueError):
                    paired_boot.check_target(target(other)[1], meta, panel=True)
                with self.assertRaises(ValueError):
                    receiver.Sender(target(other)[0], b'abc', 123, host_mode=mode)
            for wrong in (None, True, *set(hardware.HOST_CHECKS) - {mode}):
                with self.assertRaises(ValueError):
                    receiver.Sender(meta, b'abc', 123, host_mode=wrong)
                with tempfile.TemporaryDirectory() as tmp:
                    folder = Path(tmp)
                    phone = paired_boot.PairedPhone(profile, Path(sys.executable))
                    with patch.object(phone, '_command') as command, self.assertRaisesRegex(ValueError, 'host-power-once'):
                        phone.boot_once(folder, meta, panel_out=folder/'out', host_mode=wrong)
                    command.assert_not_called()
                    self.assertFalse((folder/'out').exists())

    def test_host_power_requires_live_monitors_and_no_foreground_input(self):
        source = ('header\nPACK ready\nMODEM_TEST mode=host-power\nPACK result=0\nRADIO_LOG ready=1\n'
                  'MODEM deferred=1\nCONTROLS ready=1\nEXIT settings-check=0\nEXIT music-check=0\n'
                  'DSP running=1 card=1 control=1 pd=1 tftp=1\nGPU device=630 backend=turnip compare=exact\n'
                  'AUDIO pcm=2 rate=48000 frames=8192 drained=1\nMODEM awaiting=host\n'
                  'MODEM host_check=1\nMODEM requested=host\nDRIVER group=modem count=2 errno=0\n'
                  'MODEM calibration_ram=1 driver=1\nDRIVER group=ipa count=1 errno=0\n'
                  'MODEM services=1 recovery=disabled\nMODEM start_errno=0\nRADIO_LOG event=mss ms=25000\n'
                  'MODEM started=1\nMODEM ready=1 ipa=1 link_down=1\n')
        report = source+''.join(f'MODEM monitor running=1 rmtfs=1 ipa=1 link_down=1 ms={i*10000}\n'
                                for i in range(28))
        self.assertTrue(hardware.check_modem_report(report, 'host-power')['modem_powered'])
        wlfw = report.replace('host-power', 'host-wlfw').replace('link_down=1', 'link_down=1 wlfw=1')
        self.assertTrue(hardware.check_modem_report(wlfw+'RADIO_LOG event=wlfw ms=25001\n',
                                                   'host-wlfw')['modem_powered'])
        self.assertTrue(hardware.modem_duration('host-wlfw', 1800))
        for mode in ('power', 'host-power', 'preflight', 'other'):
            self.assertFalse(hardware.modem_duration(mode, 1800))
        window = 'RADIO_WINDOW ms=4020 samples=41 max_gap_ms=110\n'
        with self.assertRaisesRegex(ValueError, 'readiness window'):
            hardware.check_modem_report(wlfw, 'host-wlfw', measured=True)
        hardware.check_modem_report(wlfw.replace('MODEM ready=', window+'MODEM ready='),
                                    'host-wlfw', measured=True)
        long = wlfw.replace('MODEM ready=', window+'MODEM ready=')+''.join(
            f'MODEM monitor running=1 rmtfs=1 ipa=1 link_down=1 wlfw=1 ms={i*10000}\n' for i in range(28, 178))
        self.assertEqual(hardware.check_modem_report(long, 'host-wlfw', 1800)['modem_observed_ms'], 1770000)
        for bad in (wlfw, long.replace(window, ''), long.replace(window, window*2),
                    long.replace(window, '')+window, long.replace('ms=4020', 'ms=3900'),
                    long.replace('samples=41', 'samples=2'), long.replace('max_gap_ms=110', 'max_gap_ms=1001')):
            with self.assertRaises(ValueError):
                hardware.check_modem_report(bad, 'host-wlfw', 1800)
        for bad in (report, report.replace('host-power', 'host-wlfw'), wlfw.replace(' wlfw=1', '', 1),
                    wlfw.replace(' wlfw=1 ms=10000', ' ms=10000'), wlfw+'MODEM failed=6 services=31 ipa_link=1\n',
                    wlfw+'RADIO_LOG event=wlan ms=25001\n', wlfw+'DRIVER group=wifi count=7 errno=0\n',
                    wlfw+'WIFI scan=passive api=nl80211\n'):
            with self.assertRaises(ValueError):
                hardware.check_modem_report(bad, 'host-wlfw')
        for bad in (report.replace('requested=host', 'requested=button'), report.replace('host_check=1', 'host_check=0'),
                    report.replace('RADIO_LOG ready=1\n', ''), report+'RADIO_LOG event=remote ms=25001\n',
                    report+'CONTACT count=1 ready=1\n', report+'RADIO_LOG lost=1\n',
                    report+'RADIO_LOG event=ipa ms=24\n', report+'RADIO_LOG event=extra ms=25600\n',
                    report+'MODEM requested=host\n', report.replace('settings-check=0', 'settings-check=1'),
                    report+'RADIO_LOG event=wlfw ms=25001\n', report.partition(' ms=40000')[0].rsplit('\n', 1)[0]):
            with self.assertRaises(ValueError):
                hardware.check_modem_report(bad, 'host-power')

    def test_live_report_preserves_only_verified_prefixes_across_disconnect(self):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as files:
            out = Path(tmp)
            report = out/'report.txt'
            journal = receiver.RadioJournal(out, files)
            cap = receiver.Capture(target('power')[0]['run_id'], out, panel=True,
                                   expected_utc=1800000000, journal=journal, progress=lambda line: None)
            first = cap.head+b'CLOCK source=host sample=1800000000 realtime=1800000001\n'
            frame = cap.begin+first+cap.end
            with self.assertRaises(ValueError):
                cap.add(frame.replace(b'1800000000', b'1800000001'))
            self.assertEqual(report.read_bytes(), b'')
            for byte in frame:
                cap.add(bytes([byte]))
            cap.add(frame)
            self.assertEqual(report.read_bytes(), first)
            second = first+b'MODEM started=1\n'
            cap.add(cap.begin+second+cap.end)
            cap.add(cap.begin+second+b'UNFINISHED')
            self.assertEqual(report.read_bytes(), second)
            self.assertEqual([size for _, size in verify.check_timeline(out)], [len(first), len(second)])
            with self.assertRaises(FileExistsError):
                receiver.RadioJournal(out, files)
            files.close()
            report.write_bytes(second.replace(b'started=1', b'started=0'))
            with self.assertRaisesRegex(ValueError, 'timeline'):
                verify.check_timeline(out)
            report.write_bytes(second+b'EXTRA')
            with self.assertRaisesRegex(ValueError, 'timeline'):
                verify.check_timeline(out)

    def test_timeline_needs_live_samples_through_the_end(self):
        info = target('preflight')[0]['hardware']
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            data = b'header\n'
            rows = []
            for i in range(11):
                data += f'MODEM preflight host=1 offline=1 ms={i*10000}\n'.encode()
                rows.append(dict(size=len(data), ms=26000+i*10000, sha256=image.sha(data)))
            data += b'VIEWER_EXIT=finished\n'
            rows.append(dict(size=len(data), ms=132000, sha256=image.sha(data)))
            (out/'report.txt').write_bytes(data)
            def verify_rows(candidate):
                (out/'timeline.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in candidate))
                return verify.check_timeline(out, info)
            self.assertEqual(len(verify_rows(rows)), 12)
            for bad in (rows[-1:], rows[:1]+rows[-1:], rows[:2]+rows[3:],
                        [row | dict(ms=131000) for row in rows[:-1]]+rows[-1:],
                        rows[:-1]+[rows[-1] | dict(ms=145000)],
                        rows[:3]+[rows[3] | dict(ms=62000)]+rows[4:]):
                with self.assertRaisesRegex(ValueError, 'timeline'):
                    verify_rows(bad)

    def test_driver_timeline_distinguishes_each_load_from_its_completion(self):
        info = driver_target()[0]['hardware']
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            data = bytearray(b'header\n')
            rows = []

            def add(ms, line):
                data.extend((line+'\n').encode())
                rows.append(dict(size=len(data), ms=ms, sha256=image.sha(data)))

            for i in range(1, 8):
                add(40000+i*400, f'WLAN inserting={i}')
                add(40300+i*400, f'WLAN inserted={i}')
            for i in range(27):
                add(48000+i*10000, f'WLAN monitor down=1 ms={i*10000}')
            add(315000, 'VIEWER_EXIT=finished')
            (out/'report.txt').write_bytes(data)

            def check(receipts):
                (out/'timeline.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in receipts))
                return verify.check_timeline(out, info)

            self.assertEqual(len(check(rows)), len(rows))
            self.assertEqual(len(check(rows[:1]+rows[2:])), len(rows)-1)
            for i in range(0, 14, 2):
                with self.assertRaisesRegex(ValueError, 'live driver timeline'):
                    check(rows[:i]+rows[i+1:])
            with self.assertRaisesRegex(ValueError, 'timeline'):
                check(rows[:14]+rows[15:])

    def test_scan_needs_live_down_and_unassociated_windows(self):
        info = guarded_scan_target()[0]['hardware']
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            raw = bytearray()
            rows = []

            def log(ms, msg):
                raw.extend((msg+'\n').encode())
                rows.append(dict(ms=ms, size=len(raw), sha256=image.sha(raw)))

            for i in range(1, 8):
                log(30000+i*500, f'WLAN inserting={i}')
                log(30400+i*500, f'WLAN inserted={i}')
            for i in range(4):
                log(40000+i*10000, f'WLAN monitor down=1 ms={i*10000}')
            for i in range(24):
                log(80000+i*10000, f'WIFI monitor carrier=0 ms={i*10000}')
            log(315000, 'VIEWER_EXIT=finished')
            (out/'report.txt').write_bytes(raw)

            def check(sequence):
                (out/'timeline.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in sequence))
                return verify.check_timeline(out, info)

            self.assertEqual(len(check(rows)), len(rows))
            for idx in (12, 14, 15, 16, 17, 18, 25, 40):
                with self.subTest(idx=idx), self.assertRaisesRegex(ValueError, 'timeline'):
                    check(rows[:idx]+rows[idx+1:])
            with self.assertRaisesRegex(ValueError, 'timeline'):
                check(rows[:18]+rows[-1:])

    def test_connection_needs_live_lease_observation_until_return(self):
        info = connection_target()[0]['hardware']
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            data = bytearray()
            rows = []

            def log(ms, message):
                data.extend((message+'\n').encode())
                rows.append(dict(ms=ms, size=len(data), sha256=image.sha(data)))

            for i in range(1, 8):
                log(30000+i*500, f'WLAN inserting={i}')
                log(30400+i*500, f'WLAN inserted={i}')
            for i in range(4):
                log(40000+i*10000, f'WLAN monitor down=1 ms={i*10000}')
            for i in range(7):
                log(550000+i*10000, f'WIFI monitor carrier=1 ipv4=1 ms={i*10000}')
            log(615000, 'VIEWER_EXIT=finished')
            (out/'report.txt').write_bytes(data)

            def check(sequence):
                (out/'timeline.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in sequence))
                return verify.check_timeline(out, info)

            self.assertEqual(len(check(rows)), len(rows))
            for idx in (0, 14, 17, 18, 22, 24):
                with self.subTest(index=idx), self.assertRaises(ValueError):
                    check(rows[:idx]+rows[idx+1:])
            with self.assertRaises(ValueError):
                check(rows[:-1]+[rows[-1] | dict(ms=626000)])

    def test_expiry_needs_late_first_touch_and_continuous_journal(self):
        lines = ['header', 'DISPLAY stride=1', 'A', 'B', 'C', 'CONTACT count=1 ready=1', 'D', 'E',
                 'VIEWER_EXIT=finished']
        data = ''.join(line+'\n' for line in lines)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'report.txt').write_text(data)
            rows = []
            prefix = b''
            for ms, line in zip((5000, 12000, 61000, 113000, 160000, 202000, 250000, 280000, 312000), lines):
                prefix += (line+'\n').encode()
                rows.append(dict(ms=ms, size=len(prefix), sha256=image.sha(prefix)))

            def check(items):
                (root/'timeline.jsonl').write_text(''.join(json.dumps(x)+'\n' for x in items))
                return verify.check_expired_timeline(root, data)

            self.assertEqual(check(rows), len(rows))
            for bad in (rows[:3]+rows[4:], rows[:5]+[rows[5] | dict(ms=165000), rows[6] | dict(ms=220000)]+rows[7:],
                        rows[:-1]+[rows[-1] | dict(ms=302000)], rows[-1:]):
                with self.assertRaises(ValueError):
                    check(bad)
        with self.assertRaisesRegex(ValueError, 'not a scan'):
            hardware.require_active(dict(expired_scan=True))

    def test_idle_desktop_is_neither_a_scan_nor_a_report_interruption(self):
        prefix = ('header\nHARDWARE session=300 wifi=1\nPACK ready\n{}\nPACK result=0\n'
                  'RADIO_LOG ready=1\nMODEM deferred=1\nCONTROLS ready=1\nEXIT settings-check=0\n')
        end = ('END status=0 updates=301 touch=0 swipes=0 cancelled=0 errors=0\n'
               'GPU completed=301 dispatch_ms=2080 fallback=0\nEXIT bridge=0\nVIEWER_EXIT=finished\n')
        for target, banner in ((guarded_scan_target, 'WIFI_TEST passive=1 guarded=1'),
                               (driver_target, 'WLAN_TEST driver=1')):
            info = target()[0]['hardware']
            idle = prefix.format(banner)
            for touch in ('', 'CONTACT count=1 ready=1\n'):
                with self.assertRaisesRegex(hardware.ModemCheckError, 'no on-device confirmation'):
                    receiver.hardware_ending((idle+touch+end).encode(), info=info)
            for extra in ('', 'WLAN armed=button\n'+end, 'MODEM requested=manual\n'+end,
                          'RADIO_LOG lost=1\n'+end, 'WIFI scan=opening\n'+end,
                          'Early return: power key\n'+end, 'GPU fallback step=185\n'+end):
                with self.assertRaises(ValueError) as caught:
                    receiver.hardware_ending((idle+extra).encode(), info=info)
                self.assertNotIn('no on-device confirmation', str(caught.exception))

    def test_scan_crash_blocks_boot_and_transfer_even_with_full_pairing(self):
        meta, profile = scan_target()
        for change in (dict(seconds=299), dict(wifi=False), dict(manual_wifi=False), dict(modem_ipa=1),
                       dict(usb_network=False), dict(rom={}), dict(modem_check='power'), dict(wifi_scan_only=1)):
            with self.assertRaises(ValueError):
                hardware.scan_mode(meta['hardware'] | change)
        for kernel in (hardware.CRASHDUMP_KERNEL, 'e'*64):
            trial = meta | dict(kernel_sha256=kernel)
            self.assertTrue(hardware.radio_hold(trial))
            with self.assertRaisesRegex(ValueError, 'CrashDump'):
                receiver.Sender(trial, b'abc', 123)
            with tempfile.TemporaryDirectory() as tmp:
                phone = paired_boot.PairedPhone(profile, Path(sys.executable))
                with patch.object(phone, '_command') as command, self.assertRaisesRegex(ValueError, 'CrashDump'):
                    phone.boot_once(Path(tmp), trial, panel_out=Path(tmp)/'unused')
                command.assert_not_called()
                self.assertFalse(phone.sent)
                self.assertFalse((Path(tmp)/'unused').exists())
        # A radio-free image must also refuse a scan banner on the wire.
        sender = receiver.Sender(target('power')[0], b'abc', 123)
        self.assertFalse(sender.pending(b'\nHARDWARE session=300 wifi=0\nPACK ready\nMODEM_TEST mode=power\n'
                                        b'WIFI_TEST passive=1\n'))

    def test_scan_evidence_rejects_failure_retries_and_station_activity(self):
        prefix = ('header\nHARDWARE session=300 wifi=1\nPACK ready\nWIFI_TEST passive=1\nPACK result=0\n'
                  'MODEM deferred=1\nCONTROLS ready=1\nEXIT settings-check=0\n'
                  'AUDIO pcm=2 rate=48000 frames=8192 drained=1\nMODEM requested=manual\n'
                  'DRIVER group=modem count=2 errno=0\nMODEM calibration_ram=1 driver=1\n'
                  'DRIVER group=ipa count=1 errno=0\nMODEM services=1 recovery=disabled\n'
                  'MODEM start_errno=0\nMODEM started=1\n')
        wlan = ('MODEM ready=1 ipa=1 wlfw=1\nDRIVER group=wifi count=7 errno=0\n'
                'MODEM running=1 rmtfs=1 interface=1\nWIFI scan=passive api=nl80211\n'
                'WIFI scan=complete bss=12\n')
        samples = ''.join(f'WIFI monitor carrier=0 ms={i*10000}\n' for i in range(4))
        valid = prefix+wlan+samples
        end = ('END status=0 updates=311 touch=3 swipes=0 cancelled=0 errors=0\n'
               'GPU completed=301 dispatch_ms=2080 fallback=0\nEXIT bridge=0\nVIEWER_EXIT=finished\n')
        info = scan_target()[0]['hardware']
        self.assertEqual(receiver.hardware_ending((valid+end).encode(), info=info), 'completed')
        self.assertEqual(hardware.check_scan_report(valid)['scan_bss'], 12)
        for event in ('MODEM failed=4 services=31 ipa_link=1', 'MODEM failed=5 services=63 ipa_link=1',
                      'MODEM failed=5 services=63 ipa_link=1 reason=mss',
                      'MODEM failed=5 services=63 ipa_link=1 reason=deadline', 'WIFI failed=2'):
            with self.assertRaisesRegex(hardware.ModemCheckError, event):
                receiver.hardware_ending((prefix+event+'\n'+end).encode(), info=info)
        with self.assertRaises(ValueError) as caught:
            hardware.check_scan_report(valid+'MODEM failed=5 services=63 ipa_link=1 reason=unknown-data\n')
        self.assertNotIn('unknown-data', str(caught.exception))
        for bad in (prefix, prefix+wlan, valid.replace('wlfw=1', 'wlfw=0'), valid.replace('ms=20000', 'ms=0'),
                    valid.replace('carrier=0', 'carrier=1'), valid.replace('EXIT settings-check=0', ''),
                    valid+'WIFI scan=passive api=nl80211\n', valid+'MODEM requested=manual\n',
                    valid+'WIFI association=completed\n', valid+'WIFI lease=ipv4\n', valid+'WIFI name=x\n',
                    valid+'Early return: power key\n', valid+'WIFI_TEST passive=1\n'):
            with self.assertRaises(ValueError):
                receiver.hardware_ending((bad+end).encode(), info=info)

    def test_separate_inputs(self):
        plain = set(hardware.paths(False))
        pre = set(hardware.paths(False, modem_check='preflight'))
        power = set(hardware.paths(False, modem_check='power'))
        self.assertEqual(pre - plain, hardware.IPA_FILES | {'modules/reset-qcom-pdc.ko',
                                                             'modules/qcom_q6v5_mss.ko'})
        self.assertEqual(power - pre, {'bin/rmtfs'} | {hardware.QUALCOMM+n for n in
                         ('mba.mbn', 'modem.mbn', 'modemr.jsn', 'modemuw.jsn')})
        self.assertTrue(plain < pre < power < set(hardware.paths(True)))
        self.assertEqual(set(hardware.paths(False, modem_check='host-wlfw')),
                         power | {hardware.QUALCOMM+'wlanmdsp.mbn'})

    def test_paired_modes_and_transport(self):
        for mode in ('preflight', 'power'):
            meta, profile = target(mode)
            paired_boot.check_target(profile, meta, panel=True)
            info = meta['hardware']
            for change in (dict(wifi=True), dict(usb_network=True), dict(rom={}), dict(modem_check=[]),
                           dict(manual_wifi=True), dict(seconds=1800), dict(modem_check='other')):
                with self.assertRaises(ValueError):
                    hardware.modem_mode(info | change)
            for change in (dict(modem_check=None), dict(manual_wifi=True),
                           dict(wifi_calibration_readonly=mode == 'preflight')):
                with self.assertRaises(ValueError):
                    paired_boot.check_target(profile | change, meta, panel=True)
            sender = receiver.Sender(meta, b'abc', 123)
            base = f'\nHARDWARE session={info["seconds"]} wifi=0\nPACK ready\n'.encode()
            record = base + f'MODEM_TEST mode={mode}\n'.encode()
            self.assertTrue(sender.pending(record))
            self.assertFalse(sender.pending(base))
            self.assertFalse(sender.pending(record + b'MODEM_TEST mode=other\n'))
            ordinary = meta | dict(hardware={k: v for k, v in info.items() if k != 'modem_check'})
            self.assertFalse(receiver.Sender(ordinary, b'abc', 123).pending(record))

    def test_historical_preflight_is_required_and_one_use(self):
        pre, old = target('preflight')
        power, profile = target('power')
        with self.assertRaises(ValueError):
            paired_boot.check_preflight(profile, power, None)
        result = dict(kernel_errors=[], hardware=dict(modem_check='preflight'))
        with tempfile.TemporaryDirectory() as tmp, patch.object(verify, 'check_build', return_value=pre), \
                patch.object(verify, 'check_panel', return_value=result), \
                patch.object(verify, 'check_paired_return') as checked, patch.object(hardware, 'require_active'):
            folder = Path(tmp)
            (folder/'status').mkdir()
            (folder/'profile.json').write_text(json.dumps(old))
            for mode in hardware.HOST_CHECKS:
                host, auth = target(mode)
                for count in (None, 1, True, '2'):
                    result['radio_reports'] = count
                    with self.assertRaisesRegex(ValueError, 'journaled'):
                        paired_boot.check_preflight(auth, host, folder)
                result['radio_reports'] = 10
                self.assertEqual(paired_boot.check_preflight(auth, host, folder), folder/'status/power-requested')
            checked.reset_mock()
            for change in (dict(serial_sha256='3'*64), dict(preflight_sha256='0'*64)):
                with self.assertRaises(ValueError):
                    paired_boot.check_preflight(profile | change, power, folder)
            self.assertFalse(checked.called)
            receipt = paired_boot.check_preflight(profile, power, folder)
            self.assertTrue(checked.called)
            (folder/'boot.img').write_bytes(b'unit test')
            phone = paired_boot.PairedPhone(profile, Path(sys.executable))
            before = {p for p in folder.rglob('*')}
            with patch.object(phone, '_command') as command:
                assert_retired_boot(self, phone, folder, power, panel_out=folder/'power',
                                    preflight=folder)
                command.assert_not_called()
            self.assertFalse(receipt.exists())
            self.assertFalse((folder/'power').exists())
            self.assertEqual({p for p in folder.rglob('*')}, before)
            # Simulate the old consumed authorization: replay must still be refused.
            receipt.write_text(power['sha256']+'\n')
            with self.assertRaisesRegex(ValueError, 'already'):
                paired_boot.check_preflight(profile, power, folder)

    def test_modem_failure_survives_a_clean_session_end(self):
        # The first physical power test had a remote IPA announcement
        # but no link observation. A normal display exit can't fill it in.
        prefix = ('header\nPACK ready\nMODEM_TEST mode=power\nPACK result=0\n'
                  'MODEM deferred=1\nAUDIO pcm=2 rate=48000 frames=8192 drained=1\n'
                  'MODEM requested=button\nDRIVER group=modem count=2 errno=0\n'
                  'MODEM calibration_ram=1 driver=1\nDRIVER group=ipa count=1 errno=0\n'
                  'MODEM services=1 recovery=disabled\nMODEM start_errno=0\nMODEM started=1\n')
        end = ('END status=0 updates=311 touch=3 swipes=0 cancelled=0 errors=0\n'
               'GPU completed=301 dispatch_ms=2080 fallback=0\nEXIT bridge=0\nVIEWER_EXIT=finished\n')
        for detail in ('', ' ipa_link=0', ' ipa_link=-1', ' ipa_link=1', ' ipa_link=1 reason=qrtr'):
            report = prefix+'MODEM failed=4 services=31'+detail+'\n'+end
            with self.assertRaisesRegex(hardware.ModemCheckError, 'failed=4 services=31'+detail):
                receiver.hardware_ending(report.encode(), info=target('power')[0]['hardware'])
        with self.assertRaises(ValueError):
            hardware.check_modem_report(prefix+end, 'power')
        with self.assertRaises(ValueError):
            hardware.check_modem_report(prefix+'MODEM ready=1 ipa=1 wlfw=1\n'+end, 'power')

    def test_preflight_evidence_requires_sustained_offline_monitoring(self):
        text = """header
PACK ready
MODEM_TEST mode=preflight
PACK result=0
AUDIO pcm=2 rate=48000 frames=4096 drained=1
MODEM preflight memory=1 idle=1
DRIVER group=modem count=2 errno=0
MODEM preflight offline=1
DRIVER group=ipa count=1 errno=0
"""
        samples = ''.join(f'MODEM preflight host=1 offline=1 ms={i*10000}\n' for i in range(7))
        valid = text + samples
        self.assertFalse(hardware.check_modem_report(valid, 'preflight')['modem_powered'])
        for bad in (text, valid.replace('memory=1', 'memory=0'), valid.replace('ms=20000', 'ms=30000'),
                    valid+'WIFI listed=1\n', valid+'MODEM failed=4\n', valid+'MODEM start_errno=0\n'):
            with self.assertRaises(ValueError):
                hardware.check_modem_report(bad, 'preflight')
