"""RAM-only PR1.3 IAP, its transport and sustained connection evidence."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import hardware
import receiver
import toolchain
import verify
import wcn_station


class Station(unittest.TestCase):
    record = (b'session\nWCN739 stage=station\nPACK result=0\nMODEM awaiting=host\nWLAN permit=1\n'
              b'MODEM requested=host\nWLAN inserted=7\nWCN_DAEMON owner=1\nWCN_DAEMON owner=2\n'
              b'WCN_STA services=1\nEXIT wcn-services=0\nWCN_STA owners=1\nWCN_STA input=1\n')

    def test_resident_station_transitions(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'station'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-DWCN739_RESIDENT',
                            '-DWCN739_STATION', '-DWCN739_SETTINGS', SRC/'tests/resident_station.c',
                            '-o', exe], check=True)
            subprocess.run([exe], check=True)

    def test_original_helpers(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ('connect', 'lease', 'web', 'mce', 'radio'):
                output = Path(tmp)/name
                subprocess.run([toolchain.rustc(), '--edition=2024', '-Dwarnings', '--test',
                                SRC/'wcn739'/(name+'.rs'), '-o', output], check=True)
                subprocess.run([output], check=True, capture_output=True)

    def test_https_curl_callback_and_rust_abi(self):
        if not shutil.which('pkg-config') or subprocess.run(
                ['pkg-config', '--atleast-version=7.85.0', 'libcurl']).returncode:
            self.skipTest('needs host libcurl 7.85+ and pkg-config for the socket callbacks')
        flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'libcurl'], text=True))
        with tempfile.TemporaryDirectory() as tmp:
            lib, exe = Path(tmp)/'libweb.a', Path(tmp)/'callbacks'
            subprocess.run([toolchain.rustc(), '--edition=2024', '-Dwarnings', '--crate-type=staticlib',
                            '-Cpanic=abort', '-Copt-level=s', '-Clto=fat', '-Ccodegen-units=1',
                            SRC/'wcn739/web.rs', '-o', lib], check=True)
            subprocess.run(['cc', '-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror',
                            SRC/'tests/wcn_web.c', lib, *flags, '-o', exe], check=True)
            subprocess.run([exe], check=True, timeout=5)

    def test_only_bound_station_accepts_one_frame(self):
        frame = wcn_station.StationInput(b'test', b'example phrase')
        raw = bytes(frame.frame)
        self.assertEqual(len(raw), 106)
        self.assertEqual(raw[:10], b'W739IAP1\x04\x0e')
        record = self.record
        for invalid in (record.replace(b'station', b'host-driver'), record[:-1], record+record,
                        record.replace(b'WLAN inserted=7', b'WLAN inserted=6'), record+b'EXIT wcn-eap=0\n',
                        record+b'Early return: stopped\n', record+b'WCN_DAEMON failed=1\n'):
            self.assertFalse(frame.pending(invalid))
        self.assertTrue(frame.pending(record))
        r, w = os.pipe()
        with os.fdopen(r, 'rb') as reader, os.fdopen(w, 'wb') as writer:
            frame.write(writer.fileno())
            self.assertEqual(reader.read(106), raw)
        self.assertFalse(frame.pending(record))
        self.assertEqual(frame.frame, bytearray(106))
        for ssid, phrase in ((b'', b'abcdefgh'), (b'x'*33, b'abcdefgh'), (b'x', b'a'*64), (b'x', b'abcdefg'),
                             (b'\0', b'abcdefgh'), (b'x', b'abcdefgh\n')):
            with self.assertRaises(ValueError):
                wcn_station.StationInput(ssid, phrase)

    def test_partial_frame_stops_on_fault_or_close(self):
        frame = wcn_station.StationInput(b'test', b'example phrase')
        with patch('os.write', return_value=17):
            frame.write(-1)
        self.assertEqual(frame.sent, 17)
        self.assertTrue(frame.pending(self.record+b'DRIVER reset=0 auth=0 timeouts=0 fatal=0\n'))
        for event in (b'CONTACT count=1', b'DRIVER reset=1', b'DRIVER events crashes=1',
                      b'RADIO_LOG event=ath_error ms=123', b'MODEM host_check=0', b'EXIT bridge=0',
                      b'WLAN permit=0', b'WCN_STA client=1', b'VIEWER_EXIT=finished'):
            self.assertFalse(frame.pending(self.record+event+b'\n'), event)
        self.assertFalse(frame.pending(self.record.replace(b'EXIT wcn-services=0', b'EXIT wcn-services=1')))
        with patch('os.write', return_value=0), self.assertRaises(ValueError):
            frame.write(-1)
        frame.close()
        self.assertFalse(frame.pending(self.record))
        self.assertEqual(frame.frame, bytearray(106))
        with self.assertRaises(ValueError):
            frame.write(-1)

    def test_connection_acceptance_needs_both_kernel_checks(self):
        result = dict(modem_check='station', wifi_connection_only=True, wlancond_owner=True, conic_connected=True,
                      calibration_ram=True, wlan0=True, associated=True, ipv4_lease=True, driver_observed_ms=60000,
                      connection_observed_ms=60000, bands_ghz=['5', '5'], target_verified=True)
        with patch.object(hardware, 'require_desktop'):
            hardware.require_active(result, connected=True)
            archived = result | dict(bands_ghz=[], target_verified=False)
            hardware.require_active(archived)
            with self.assertRaises(ValueError):
                hardware.require_active(archived, connected=True)
            for change in (dict(wlancond_owner=False), dict(conic_connected=False), dict(bands_ghz=['5']),
                           dict(target_verified=False), dict(driver_observed_ms=59999), dict(ipv4_lease=False)):
                with self.assertRaises(ValueError):
                    hardware.require_active(result | change, connected=True)

    def test_live_station_timeline(self):
        # Verify the timing independently of the report parser. Each entry is
        # a complete prefix seen by the host, including the service checks.
        events = {
            1000: 'PACK ready\nWCN739 stage=station', 45000: 'MODEM awaiting=host',
            45200: 'WLAN permit=1\nMODEM requested=host', 47000: 'MODEM services=1 recovery=disabled',
            48000: 'MODEM started=1', 53000: 'MODEM ready=1 ipa=1 wlfw=1',
            125100: 'WCN_DAEMON started=1', 128200: 'WCN_DAEMON owner=1', 158200: 'WCN_DAEMON owner=2',
            161900: 'WCN_STA owners=1\nWCN_STA input=1', 162100: 'WCN_STA client=1',
            162200: 'WCN_STA iap=1\nWCN_STA request=1', 174500: 'WCN_STA connected=1',
            174600: 'WCN_STA target=1 band=5', 234600: 'WCN_STA owners=2',
            239600: 'WCN_STA target=2 band=5', 630000: 'VIEWER_EXIT=finished',
        }
        for i in range(1, 8):
            events[53000+i*500] = f'WLAN inserting={i}'
            events[53100+i*500] = f'WLAN inserted={i}'
        for ms in range(0, 570000, 10000):
            stage = 'idle' if ms < 100000 else 'up' if ms < 110000 else 'lease'
            events[65000+ms] = (f'WLAN monitor down=1 ms={ms}' if ms <= 60000
                                else f'WCN_LINK state={stage} ms={ms}')
        report, rows = bytearray(), []
        for ms, event in sorted(events.items()):
            report.extend((event+'\n').encode())
            rows.append(dict(ms=ms, size=len(report), sha256=hardware.sha(report)))
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder/'report.txt').write_bytes(report)

            def check(entries):
                (folder/'timeline.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in entries))
                info = dict(seconds=600, wcn739='station', wcn_target_check=True)
                return verify.check_timeline(folder, info)

            self.assertEqual(len(check(rows)), len(rows))
            for when, replacement in ((239600, 236000), (234600, 232000), (174600, 180000)):
                # Collapse adjacent prefixes as necessary to preserve order.
                altered = [r | dict(ms=replacement) if r['ms'] == when else r for r in rows
                           if not when < r['ms'] < replacement]
                with self.assertRaisesRegex(ValueError, 'incomplete live original|missing live nl80211'):
                    check(altered)
            with self.assertRaises(ValueError):
                check([r for r in rows if r['ms'] != 161900])

    def test_interactive_requires_live_lease_before_first_contact(self):
        events = [(1000, 'WCN739 stage=station\nWCN_DESK ready=1\nPACK result=0'),
                  (35000, 'REFRESH phase=first updates=180 content=1'),
                  (36600, 'REFRESH phase=settled updates=210 content=1'),
                  (48000, 'WLAN permit=1'), (172500, 'WCN_STA connected=1'),
                  (172600, 'WCN_STA target=1 band=5'), (174000, 'WCN_LINK state=lease ms=110000'),
                  (174100, 'WCN_DESK touch=1'), (174200, 'CONTACT count=1 ready=1'),
                  (237500, 'WCN_STA target=2 band=5'), (292500, 'WCN_DESK target=1 band=5'),
                  (304000, 'WCN_LINK state=lease ms=240000')]
        text, times = 'header\n', []
        for ms, line in events:
            text += line+'\n'
            times.append((ms, len(text)))
        self.assertEqual(wcn_station.interactive_results(text)['extra_bands_ghz'], ['5'])
        for before in ('WCN_STA target=1', 'WCN_LINK state=lease', 'WCN_DESK touch=1'):
            with self.assertRaises(ValueError):
                wcn_station.interactive_results(text.replace(before, 'CONTACT count=1 ready=1\n'+before, 1))
        for old in ('WCN_DESK ready=1', 'WCN_STA target=1', 'WCN_LINK state=lease', 'WCN_DESK touch=1',
                    'WCN_DESK target=1 band=5'):
            with self.assertRaises(ValueError):
                wcn_station.interactive_results(text.replace(old, 'WCN_DESK unknown=1', 1))
        check = wcn_station.interactive_timeline
        check(text.encode(), times, [174000, 304000], 172500)
        # A settled refresh can share a USB prefix with the later permit.
        check(text.encode(), times[:2]+times[3:], [174000, 304000], 172500)
        for row in (1, 10):
            with self.assertRaises(ValueError):
                check(text.encode(), times[:row]+times[row+1:], [174000, 304000], 172500)
        with self.assertRaises(ValueError):
            check(text.encode(), times[:7]+times[9:], [174000, 304000], 172500)
        with self.assertRaises(ValueError):
            check(text.encode(), times, [174000, 430000], 172500)

    def test_public_responses_and_timing(self):
        for seconds in (600, 1800):
            count = (seconds-240)//120
            lease, connected = 174000, 172500
            events = [(1000, 'WCN739 stage=station\nWCN_WEB ready=1\nPACK result=0'),
                      (35000, 'REFRESH phase=first updates=180 content=1'),
                      (36600, 'REFRESH phase=settled updates=210 content=1'),
                      (48000, 'WLAN permit=1'),
                      (lease+2500, 'WCN_WEB open=1'), (lease+50500, 'WCN_WEB open=2'),
                      (lease+18500, 'WCN_WEB page=1 browser=1 engine=1'),
                      (lease+66500, 'WCN_WEB page=2 browser=1 engine=1'),
                      (lease+15500, 'WCN_WEB frame=0 bytes=25000'),
                      (lease+31500, 'WCN_WEB frame=1 bytes=25000'),
                      (lease+90250, 'WCN_WEB qt=0 rc=138 ms=250'),
                      (lease+144900, 'WCN_WEB qt=1 rc=29 ms=900'),
                      (lease+168800, 'WCN_WEB qt=2 rc=75 ms=800')]
            for i, due in enumerate([0, 24000]+[120000*j for j in range(1, count+1)], 1):
                events.append((lease+due+320, f'WCN_WEB https={i} site={2-i%2} rc=0 ms=320'))
            for i in range(1, count+1):
                events.append((connected+120000*i, 'WCN_WEB target=1 band=5'))
            for i in range(1, 1+(seconds-240)//300):
                events.append((lease+300000*i, f'EXIT web-owners=0\nWCN_WEB owners={i}'))
            report, times = '\n', []
            for ms, line in sorted(events):
                report += line+'\n'
                times.append((ms, len(report)))
            result = wcn_station.web_results(report, seconds)
            self.assertTrue(result['internet_continuous'])
            self.assertEqual(result['https_verified'], count+2)
            failed = wcn_station.web_results(report.replace('rc=0', 'rc=92', 1), seconds)
            self.assertTrue(failed['internet_verified'])
            partial = report.replace('rc=0', 'rc=15', 1).replace('rc=0', 'rc=60', 1)
            sites = wcn_station.web_results(partial, seconds)['https_by_site']
            self.assertEqual(sites['www.apple.com']['unexpected_body'], 1)
            self.assertEqual(sites['example.com']['timeouts'], 1)
            self.assertEqual(sum(site['verified'] for site in sites.values()), count)
            self.assertFalse(failed['internet_continuous'])
            self.assertFalse(wcn_station.web_results(report.replace('rc=0', 'rc=47'), seconds)['internet_verified'])
            for bad in (report.replace('site=2', 'site=1'), report.replace('target=1', 'target=0', 1),
                        report+'WCN_WEB owners=other\n',
                        report.replace('owners=1', 'owners=2'), report.replace('https=1 ', 'https=2 ')):
                with self.assertRaises(ValueError):
                    wcn_station.web_results(bad, seconds)
            wcn_station.web_timeline(report.encode(), times, seconds, lease, connected)
            for old, new in [('frame=1', 'frame=2'), ('page=1', 'page=2'), ('permit=1', 'permit=0'),
                             ('phase=first', 'phase=other'), ('qt=1', 'qt=0')]:
                with self.assertRaises(ValueError):
                    wcn_station.web_timeline(report.replace(old, new).encode(), times, seconds, lease, connected)
            with self.assertRaises(ValueError):
                wcn_station.web_timeline(report.encode(), times[-1:], seconds, lease, connected)

    def test_low_brightness_standby_uses_live_lease_and_request_boundaries(self):
        def observe(events):
            data, times = bytearray(), []
            for ms, rows in events:
                data.extend((rows+'\n').encode())
                times.append((ms, len(data)))
            return wcn_station.standby_results(data, times)

        lock = 'LOCK visible=1 opens=1 closes=0'
        dim = 'LIGHT target=128 status=0'
        standby = 'STANDBY visible=1'
        restore = 'LIGHT target=512 status=0'
        lease = 'WCN_LINK state=lease ms=10000'
        events = [(1000, lease), (2000, dim), (3000, lock), (4500, standby),
                  (4550, 'WCN_WEB https=1 site=1 rc=0 ms=100'),  # Began before standby.
                  (6200, 'WCN_WEB https=2 site=2 rc=60 ms=800'),
                  (7300, 'WCN_WEB https=3 site=1 rc=0 ms=90'), (11000, lease),
                  (11200, 'WCN_WEB https=4 site=2 rc=0 ms=90\n'+restore)]
        self.assertEqual(observe(events), dict(observed_ms=6500, https_requests=2, https_verified=1))
        for missing in (lock, dim, standby):
            self.assertIsNone(observe([(t, line) for t, line in events if line != missing]))
        for wake in (restore, 'STANDBY visible=0', 'LOCK visible=0 opens=1 closes=1'):
            self.assertIsNone(observe(events[:-2]+[(9000, wake), (11000, lease)]))
        # A second standby cannot silently bridge a wake or credit earlier requests.
        restart = [(7500, 'STANDBY visible=0'), (9300, standby), (11000, lease)]
        self.assertEqual(observe(events[:-2]+restart), dict(observed_ms=1700, https_requests=0, https_verified=0))
        self.assertEqual(observe([(100, dim+'\n'+lock+'\n'+standby), (1200, lease), (11200, lease)]),
                         dict(observed_ms=10000, https_requests=0, https_verified=0))

    def test_retail_tls_is_not_the_transport_result(self):
        series = ('\nWCN_WEB qt=0 rc=138 ms=280\nWCN_WEB qt=1 rc=29 ms=825\n'
                  'WCN_WEB qt=2 rc=75 ms=1200\n')
        self.assertEqual(wcn_station.qt_results(series, True),
                         dict(qt_ca_count=138, qt_ca_status=0, qt_tls_results=[29, 75], qt_tls_ms=[825, 1200]))
        unsupported = wcn_station.qt_results(series.replace('138', '253'), True)
        self.assertIsNone(unsupported['qt_ca_count'])
        self.assertEqual(unsupported['qt_ca_status'], 253)
        for bad in ('', series+series, series.replace('rc=29', 'rc=334'), series.replace('qt=2', 'qt=1'),
                    series.replace('ms=825', 'ms=16001'), series+'WCN_WEB qt=other\n'):
            with self.assertRaises(ValueError):
                wcn_station.qt_results(bad, True)
        with self.assertRaises(ValueError):
            wcn_station.qt_results(series, False)

    def test_panel_receives_only_the_named_browser_readbacks(self):
        from test_port import packet
        body = packet(bytes(3241*2340))
        run = 'HT6'+'A'*10
        meta = b'\nWCN_WEB ready=1\nWCN_STA connected=1\nWCN_WEB open=1\n'
        png = f'\n---PNG {run} 0 {len(body)}---\n'.encode()+body
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for active, receipt in ((False, meta), (True, meta.replace(b'open=1', b'open=2')),
                                    (True, meta.replace(b'connected=1', b'connected=0'))):
                trial = receiver.Capture(run, root, panel=True, web=active)
                trial.report = trial.head + receipt
                with self.assertRaises(ValueError):
                    trial.add(png)
            daily = receiver.Capture(run, root, panel=True, interactive=True)
            daily.report = daily.head + meta
            with self.assertRaises(ValueError):
                daily.add(png)
            self.assertFalse(list(root.glob('*.png')))
            trial = receiver.Capture(run, root, panel=True, web=True)
            trial.report = trial.head + meta
            trial.add(png[:100])
            trial.add(png[100:])
            with self.assertRaises(ValueError):
                trial.add(png)
            (root/'frames.json').write_text(json.dumps(trial.files))
            report = (f'\nWCN_WEB frame=0 bytes={len(body)}\nWCN_WEB page=1 browser=1 engine=1\n'
                      'WCN_WEB page=2 browser=1 engine=0\n')
            self.assertEqual(wcn_station.check_frames(root, report),
                             dict(frames=1, grob=[False, False], qt_web_process=[False, False],
                                  engine_modules=[[], []]))
            evidence = ('\nPROCESS WebEngine /usr/bin/QtWebProcess pid=100 QtGui=1 libQtWebKit=1 emulation=0\n'
                        'OWNER WebEngine pid=100 uid=1000 gid=1000\n')
            for sample, ok in [(evidence, True), (evidence+evidence, False),
                               (evidence.replace('pid=100', 'pid=1'), False),
                               (evidence.replace('uid=1000', 'uid=0'), False),
                               (evidence.replace('pid=100', 'pid=101', 1), False)]:
                observed = report.replace('\nWCN_WEB page=2', sample+'WCN_WEB page=2')
                self.assertEqual(wcn_station.check_frames(root, observed)['qt_web_process'], [ok, False])
            ssl = evidence.replace('WebEngine', 'WebTLS').replace('libQtWebKit', 'libssl.so')
            for sample, expected in [(ssl, ['libssl.so']), (ssl.replace('pid=100', 'pid=101'), []),
                                     (ssl.replace('libssl.so=1', 'libssl.so=0'), []), (ssl+ssl, [])]:
                observed = report.replace('\nWCN_WEB page=2', evidence+sample+'WCN_WEB page=2')
                self.assertEqual(wcn_station.check_frames(root, observed)['engine_modules'], [expected, []])
            (root/'frame-00.png').write_bytes(body[:-1])
            with self.assertRaises(ValueError):
                wcn_station.check_frames(root, report)

    def test_only_sustained_lease_with_two_service_checks(self):
        report = ('\nWCN_DAEMON eligible=1\nWCN_LINK state=idle ms=70000\nWCN_LINK state=up ms=80000\n'
                  'WCN_LINK state=up ms=90000\nWCN_DAEMON owner=2\nWCN_STA services=1\nEXIT wcn-services=0\n'
                  'WCN_STA owners=1\nWCN_STA input=1\nWCN_STA client=1\nWCN_STA iap=1\nWCN_STA request=1\n'
                  'WCN_LINK state=carrier ms=100000\nWCN_STA connected=1\n')
        report += ''.join(f'WCN_LINK state=lease ms={t}000\n' for t in range(110, 170, 10))
        report += 'EXIT wcn-services=0\nWCN_STA owners=2\nWCN_LINK state=lease ms=170000\n'
        self.assertEqual(hardware.check_pr13_connection(report, 60000)['connection_observed_ms'], 60000)
        verified = report.replace('WCN_STA connected=1\n', 'WCN_STA connected=1\nWCN_STA target=1 band=5\n')
        verified = verified.replace('WCN_STA owners=2\n', 'WCN_STA owners=2\nWCN_STA target=2 band=5\n')
        result = hardware.check_pr13_connection(verified, 60000, target=True)
        self.assertTrue(result['target_verified'])
        self.assertEqual(result['bands_ghz'], ['5', '5'])
        self.assertEqual(result['lease_samples'], 7)
        self.assertEqual(result['max_lease_interval_ms'], 10000)
        second = ('WCN_CHANGE left=1\nEXIT wcn-security=0\nEXIT wcn-reactivate=0\n'
                  'WCN_LINK state=up ms=180000\nWCN_CHANGE target=1 band=5\n'
                  + ''.join(f'WCN_LINK state=lease ms={t}000\n' for t in range(190, 260, 10)))
        check = dict(target=True, interactive=True, settings_check=True)
        rejoined = hardware.check_pr13_connection(verified+second, 60000, **check)
        self.assertEqual(rejoined['connection_observed_ms'], 60000)
        self.assertEqual(rejoined['rejoined_ms'], 60000)
        self.assertEqual(rejoined['lease_samples'], 7)
        self.assertEqual(rejoined['rejoined_samples'], 7)
        for invalid in (second.replace('state=up', 'state=carrier'), second.replace('target=1', 'target=0'),
                        second.replace('lease ms=210', 'idle ms=210'), second.partition('WCN_LINK state=lease ms=250')[0]):
            with self.assertRaises(ValueError):
                hardware.check_pr13_connection(verified+invalid, 60000, **check)
        with self.assertRaises(ValueError):
            hardware.check_pr13_connection(verified+second, 60000, interactive=True, target=True)
        for invalid in (report, verified.replace('target=2', 'target=1'), verified.replace('band=5', 'band=0')):
            with self.assertRaises(ValueError):
                hardware.check_pr13_connection(invalid, 60000, target=True)
        for wrong in (report.replace('owners=2', 'owners=1'), report.replace('connected=1', 'network=1'),
                      report.replace('lease ms=130', 'idle ms=130'), report.replace('idle ms=700', 'carrier ms=700'),
                      report.replace('lease ms=110', 'carrier ms=110'), report+'EXIT wcn-icd=0\n'):
            with self.assertRaises(ValueError):
                hardware.check_pr13_connection(wrong, 60000)
