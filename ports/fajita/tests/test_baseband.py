"""Run the Rust observer with fake QRTR, then verify its actual redacted events."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(SRC/'tests'))
import baseband
import hardware
import linux739
import paired_boot
import receiver
import toolchain
import verify
import wcn739
from test_wcn739 import stage_meta

CURRENT = dict(causes=True, gw=True)


def fixture(stage):
    meta = stage_meta(stage) | dict(sha256=('a' if stage == 'preflight' else 'b')*64,
        run_id='HT6' + ('B' if stage == 'preflight' else 'C')*10, system_ui=True, heartbeat=True,
        display_cycle=False, display_recommit=False, display_recovery=True, compression='xz',
        page_flip=True, card_cache=True, card_filter=True, card_worker=True, organiser=True, keyboard=True)
    ab = dict.fromkeys(paired_boot.AB_KEYS, 'no')
    ab.update({'current-slot': 'a', 'slot-retry-count:a': '3', 'slot-retry-count:b': '3'})
    profile = dict(model='oneplus,fajita', serial_sha256='1'*64, panel_usb_id=meta['usb_id'], ab=ab,
                   image_sha256=meta['sha256'], hardware_sha256=meta['hardware']['sha256'],
                   wifi_calibration_readonly=stage != 'preflight', wcn739=stage)
    if stage in wcn739.WITH_PREFLIGHT:
        profile['preflight_sha256'] = 'a'*64
    return meta, profile


def journal(lines):
    online = lines[13:15] if len(lines) == 25 else []
    if online:
        del lines[13:15]
    rf = len(lines) == 23
    reports = [
        (25000, 'HARDWARE session=300 wifi=0\nPACK ready\nWCN739 stage=baseband\nPACK result=0\n'
                'RADIO_LOG ready=1\nMODEM deferred=1\nCONTROLS ready=1\nPANEL controls=ready\n'
                'OWNER Compositor pid=30\nWM observer=1 composite=0.4\nOWNER Swipe pid=30\n'
                'EXIT music-check=0\nDSP running=1 card=1 control=1 pd=1 tftp=1\n'
                'GPU device=630 backend=turnip compare=exact\nAUDIO pcm=2 rate=48000 frames=8192 drained=1\n'
                'WCN739 settings=1\nGLES swaps=10 errors=0'),
        (45000, 'MODEM awaiting=host'),
        (45100, 'MODEM host_check=1\nMODEM requested=host'),
        (45800, 'DRIVER group=modem count=2 errno=0\nMODEM calibration_ram=1 driver=1\n'
                'DRIVER group=ipa count=1 errno=0\nMODEM services=1 recovery=disabled'),
        (46800, 'MODEM start_errno=0\nMODEM started=1'),
        (52000, 'RADIO_WINDOW ms=4000 samples=41 max_gap_ms=100\nMODEM ready=1 ipa=1 link_down=1'),
        (72100, lines[0]), (272100, lines[-1]), (320000, 'VIEWER_EXIT=finished'),
    ]
    if rf:
        stage = 'online' if online else 'activation'
        reports[0] = (25000, reports[0][1].replace('stage=baseband', 'stage='+stage))
        if online:
            reports.append((112100, '\n'.join(online)))
        reports.extend([(73300, '\n'.join(lines[1:9])), (82100, '\n'.join(lines[9:11])),
                        (92100, '\n'.join(lines[11:13])), (172100, lines[13]),
                        (173000, '\n'.join(lines[14:19])), (252100, '\n'.join(lines[19:22]))])
    else:
        reports.extend([(73300, '\n'.join(lines[1:8])), (172100, lines[8]),
                        (173000, '\n'.join(lines[9:14]))])
    reports.extend((52000+i*10000, f'MODEM monitor running=1 rmtfs=1 ipa=1 link_down=1 ms={i*10000}')
                   for i in range(27))
    data = bytearray(b'header\n')
    rows = []
    for ms, line in sorted(reports, key=lambda entry: entry[0]):
        data.extend((line+'\n').encode())
        rows.append(dict(size=len(data), ms=ms, sha256=hardware.sha(data)))
    return data.decode(), rows


class Baseband(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            test = Path(tmp)/'observer'
            subprocess.run([toolchain.rustc(), '--edition=2024', '-Dwarnings', '--test',
                            SRC/'baseband/lib.rs', '-o', test], check=True)
            subprocess.run([test], capture_output=True, check=True)
            def capture(name):
                output = subprocess.check_output([test, '--exact', 'tests::'+name,
                                                  '--nocapture', '--test-threads=1'], text=True)
                return journal(['BASEBAND '+line.split('BASEBAND ', 1)[1]
                                for line in output.splitlines() if 'BASEBAND ' in line])
            cls.text, cls.rows = capture('complete_snapshot')
            cls.active, cls.active_rows = capture('primary_activation')
            cls.online, cls.online_rows = capture('primary_then_online')
            cls.errors, _ = capture('card_errors_and_imsa_failures_are_separate')
            output = subprocess.check_output([test, '--exact', 'tests::error_classes_are_bounded_even_for_vendor_values',
                                              '--nocapture', '--test-threads=1'], text=True)
            marker = 'QMI rejected cause='
            cls.causes = {line.partition(marker)[2] for line in output.splitlines() if marker in line}

    def test_resident_session_outlives_ram_and_reuses_voice_transaction_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            test = Path(tmp)/'timing'
            for flags in ([], ['--cfg', 'resident']):
                cmd = [toolchain.rustc(), '--edition=2024', '-Dwarnings', '--test', *flags, '-o', test]
                subprocess.run([*cmd, '--cfg', 'daily', '--cfg', 'mobile_live', SRC/'baseband/timing.rs'],
                               env=dict(os.environ, FAJITA_MOBILE_EXTRA_MS='300000'), check=True)
                subprocess.run([test], check=True, capture_output=True)

    def test_upstart_publishes_only_confirmed_card_samples(self):
        with tempfile.TemporaryDirectory() as tmp:
            test = Path(tmp)/'upstart-observer'
            subprocess.run([toolchain.rustc(), '--edition=2024', '-Dwarnings', '--test', '--cfg', 'pr13_upstart',
                            SRC/'baseband/lib.rs', '-o', test], check=True)
            subprocess.run([test], check=True, capture_output=True)
            def actual(name):
                output = subprocess.check_output([test, '--exact', '--nocapture', 'tests::'+name], text=True)
                # Supply only the DPM endpoint and the hardware envelope.
                report = '\n'.join(s for s in output.splitlines() if s.startswith(('BASEBAND ', 'SERVING ')))
                report = report.replace('online=1\n', 'online=1 data=1\n', 1).replace(
                    'BASEBAND dms_before=', 'BASEBAND endpoint=dpm versions=1/0\nBASEBAND dms_before=')
                return report

            report = actual('daily_without_a_subscription_keeps_wlan_and_the_serving_feed')
            locked = actual('locked_card_is_observed_without_provisioning')
            searching = actual('daily_registration_can_arrive_after_ninety_seconds_or_never')
        monitor = 'MODEM monitor running=1 rmtfs=1 ipa=1 link_down=1 wlfw=1 ms='
        for reason, events in [('unavailable', searching), ('locked', locked), ('absent', report)]:
            current = '\n'+monitor+'0\nMOBILE wlan-ready\n'+events+'\n'+monitor+'276000\n'
            receipt = baseband.check_daily(current)
            self.assertEqual(receipt['baseband']['cellular'], reason)
            self.assertEqual(receipt['mobile']['sim_present'], reason != 'absent')
            self.assertFalse(receipt['ims']['registered'])
            self.assertRaises(ValueError, baseband.check_daily, current+'MOBILE request\n')
            if reason == 'locked':
                self.assertRaises(ValueError, baseband.check_daily, current.replace('cards=pin', 'cards=ready'))
        text = '\n'+monitor+'0\nMOBILE wlan-started\n'+report+'\n'+monitor+'276000\n'
        result = baseband.check_daily(text)
        self.assertFalse(result['mobile']['sim_present'])
        self.assertFalse(result['voice']['listening'])
        self.assertEqual(result['baseband']['queries'], 4)
        for wrong in ['ready', 'initializing', 'pin', 'puk', 'unknown', 'error-parity']:
            self.assertRaises(ValueError, baseband.check_daily, text.replace('cards=absent', 'cards='+wrong))
        for extra in ['MOBILE profile', 'MOBILE dial', 'BASEBAND data=begin', 'IMSD pdn=up',
                      'PHONE stage=listen', 'BASEBAND cellular=absent']:
            self.assertRaises(ValueError, baseband.check_daily, text+extra+'\n')
        self.assertRaises(ValueError, baseband.check_daily, text.replace('online=skipped', 'online=accepted'))
        import upstart
        prefix = 'sim=12 ssc=13 phone=13 mce=11 csnet=12 status=ModemNotReady modem='
        plugin = 'HAL plugin=LockUIPlugin interface=1 bound=1'
        text += ('[OK] Modem session rc=0\nHAL phase=session '+prefix+
                 'Starting power=None phonet=None radios=15 card=None net=None service=None registration=Unknown coverage=Unknown\n'
                 '[OK] Lock plugin rc=0\n'+plugin+'\n[OK] Modem final rc=0\nHAL phase=final '+prefix+
                 'Inactive power=PowerOn phonet=None radios=15 card=None net=PowerOff service=NoCoverage '
                 'registration=NoCoverage coverage=NoCoverage\n')
        self.assertFalse(upstart.daily_serving_receipt(text, 12, 13, 11, plugin, bluetooth=True)['registered'])
        for events, label, detail in (
                (searching, 'Ok', 'card=Ready net=Pending service=None registration=Searching coverage=NoCoverage'),
                (locked, 'PINRequired', 'card=PinRequired net=None service=None registration=Unknown coverage=Unknown')):
            current = text.replace(report, events).replace('MOBILE wlan-started', 'MOBILE wlan-ready')
            current = current.partition('HAL phase=final ')[0] + 'HAL phase=final ' + prefix.partition('status=')[0]
            current += 'status='+label+' modem=Normal power=PowerOn phonet=None radios=15 '+detail+'\n'
            self.assertFalse(upstart.daily_serving_receipt(current, 12, 13, 11, plugin, bluetooth=True)['registered'])
            self.assertRaises(ValueError, upstart.daily_serving_receipt,
                              current.replace('status='+label, 'status=ModemNotReady'), 12, 13, 11, plugin,
                              bluetooth=True)
        with self.assertRaises(ValueError):
            upstart.daily_serving_receipt(text.replace('ready=0', 'ready=1', 1), 12, 13, 11, plugin, bluetooth=True)

    def test_live_role_requires_its_own_paired_image(self):
        import upstart
        meta, profile = fixture('online')
        meta.update(upstart=upstart.LIVE_MODEM, chinese=True)
        upstart.check_mode(meta)
        for old in (None, upstart.ONLINE, 'hal'):
            with self.assertRaises(ValueError):
                paired_boot.check_target(profile | dict(upstart=old), meta, panel=True)
        profile.update(upstart=upstart.LIVE_MODEM)
        paired_boot.check_target(profile, meta, panel=True)
        self.assertIsNone(paired_boot.check_preflight(profile, meta, None))
        for stage in ('baseband', 'activation', 'data', 'daily', 'station'):
            with self.assertRaises(ValueError):
                upstart.check_mode(meta | dict(hardware=stage_meta(stage)['hardware']))

    def test_cellular_ram_pairing_is_distinct_from_both_earlier_roles(self):
        import upstart
        meta, profile = fixture('online')
        meta.update(upstart=upstart.CELLULAR, chinese=True)
        upstart.check_mode(meta)
        profile.update(upstart=upstart.CELLULAR)
        paired_boot.check_target(profile, meta, panel=True)
        self.assertIsNone(paired_boot.check_preflight(profile, meta, None))
        for older in ('hal', upstart.ONLINE, upstart.LIVE_MODEM):
            self.assertRaises(ValueError, paired_boot.check_target, profile | dict(upstart=older), meta, panel=True)
            self.assertRaises(ValueError, paired_boot.check_target, profile, meta | dict(upstart=older), panel=True)
            for line in ('TRANSITION ms=18000 mode=low accepted=1', 'CELLULAR phase=home'):
                self.assertRaises(ValueError, upstart.receipt, line+'\n', dict(upstart=older))

    def test_serving_usb_timing(self):
        import upstart
        first = b'SERVING ms=60500 mode=2 ready=1 registration=1'
        second = first.replace(b'60500', b'70500')
        bus = b'HAL phase=refresh registration=Home'
        decision = b'BASEBAND online=accepted'
        data = b'\n'.join((decision, first, second, bus))

        def check(a, b, c, report=data):
            times = {decision: 61100, first: a, second: b, bus: c}
            upstart.serving_timeline(report, times.__getitem__, 1000)

        check(61500, 71500, 75000)
        for missing in (decision, first):
            self.assertRaises(ValueError, check, 61500, 71500, 75000, data.replace(missing, b''))
        for times in [(66500, 66500, 75000), (61500, 77000, 78000), (61500, 71500, 87500)]:
            self.assertRaises(ValueError, check, *times)

    def test_early_modem_clock_keeps_later_independent_checks(self):
        data = self.online.encode()
        monitor = b'MODEM monitor running=1 rmtfs=1 ipa=1 link_down=1 ms='
        startup = b'\n'.join([monitor+b'0', monitor+b'10100', b'UP end=session', monitor+b'20200'])
        self.assertEqual(baseband.desktop_origin(startup), 10100)
        self.assertRaises(ValueError, baseband.desktop_origin, data)
        ticks = [i*10100 for i in range(31)]
        hardware.check_monitor(ticks, 240000, 300, origin=10100)
        self.assertRaises(ValueError, hardware.check_monitor, ticks, 240000, 300)
        self.assertRaises(ValueError, hardware.check_monitor, ticks+[313100], 240000, 300, origin=10100)
        lines = [s for s in data.splitlines() if s.startswith(b'BASEBAND ')]
        times = [100, *([3000]*8), *([4000]*4), 5500, 5700, 120100, *([120600]*5),
                 *([200500]*3), 220200]
        self.assertEqual(len(lines), len(times))
        arrivals = dict(zip(lines, times, strict=True))
        samples = [(0, 0), (300900, 300900)]
        flags = dict(activation=True, rf=True, online=True, early_cell=True)
        baseband.check_live(data, arrivals.__getitem__, samples, **flags)
        for idx, late in [(0, 3500), (14, 60000), (15, 126000), (17, 119900),
                          (21, 190000), (24, 227000)]:
            with self.subTest(idx=idx), self.assertRaises(ValueError):
                baseband.check_live(data, (arrivals | {lines[idx]: late}).__getitem__, samples, **flags)
        for change in ('early_cell', 'online', 'activation', 'rf'):
            with self.subTest(change=change), self.assertRaises(ValueError):
                baseband.check_live(data, arrivals.__getitem__, samples, **(flags | {change: False}))

    def test_early_cellular_usb_reads_require_fresh_samples(self):
        import upstart
        decision = b'BASEBAND online=accepted'
        first = b'SERVING ms=5600 mode=2 ready=1 registration=1 bars=4 detached=0'
        for phase in (b'session', b'home', b'lost', b'back'):
            bus = b'HAL phase='+phase+b' registration=Home'
            data = b'\n'.join((decision, first, bus))
            times = {decision: 6000, first: 6600, bus: 7100}
            upstart.serving_timeline(data, times.__getitem__, 1000, early_cell=True)
            times[bus] = 23000
            with self.assertRaises(ValueError):
                upstart.serving_timeline(data, times.__getitem__, 1000, early_cell=True)

    def online_jobs(self):
        from test_upstart import example
        jobs = example(False, system=True, desktop=True, shell=True, policy=True, ohm=True,
                       fifo=True, cell=True, hal=True, haptics=True, media=False)
        jobs = jobs.replace('Offline session', 'Modem session').replace('Offline final', 'Modem final')
        jobs = jobs.replace('radios=0', 'radios=3')
        radio = []
        for line in self.online.splitlines():
            if line.startswith(('BASEBAND nas=', 'BASEBAND nas_late=')):
                line = (line.split('=')[0] + '=ok state=registered cs=attached ps=attached '
                        'radio=lte roaming=no cmcc=matched')
            if line.startswith(('BASEBAND ', 'MODEM monitor ', 'MODEM host_check=')):
                radio.append(line)
        initial = next(line for line in jobs.splitlines() if line.startswith('HAL phase=session'))
        jobs = jobs.replace('[OK] Modem session', 'PROCESS UIM /usr/sbin/csd pid=15 QtGui=0 libfajita-uim.so=1 '
                            'emulation=0\nOWNER UIM pid=15 uid=1000 gid=1000\n[OK] Modem session')
        return jobs, initial, radio

    def test_online_upstart_requires_paired_sim_observation(self):
        import upstart
        meta, profile = fixture('online')
        meta.update(upstart=upstart.ONLINE, chinese=True)
        upstart.check_mode(meta)
        self.assertRaises(ValueError, paired_boot.check_target, profile, meta, panel=True)
        profile.update(upstart=upstart.ONLINE)
        paired_boot.check_target(profile, meta, panel=True)
        self.assertIsNone(paired_boot.check_preflight(profile, meta, None))
        for stage in ('preflight', 'baseband', 'activation', 'data', 'daily', 'station'):
            with self.subTest(stage=stage), self.assertRaises(ValueError):
                upstart.check_mode(meta | dict(hardware=stage_meta(stage)['hardware']))
        for update in (dict(mode='ui-check'), dict(probe='keyboard'), dict(pr13_layer={}),
                       dict(maintenance={}), dict(feedback=False), dict(upstart='hal')):
            with self.assertRaises(ValueError):
                upstart.check_mode(meta | update)
        jobs, initial, radio = self.online_jobs()
        snapshot = initial.replace('session', 'snapshot').replace('ModemNotReady', 'Ok')
        at = radio.index('BASEBAND stable=1')
        radio[at:at] = ['[OK] Modem snapshot rc=0', snapshot]
        jobs = jobs[:jobs.index('WM flight_decline=')] + '\n'.join(radio)+'\n'+jobs[jobs.index('[OK] Modem final'):]
        self.assertEqual(upstart.receipt(jobs, meta)['modem']['sim'], 'Ok')
        for token in ('status=Ok', 'HAL phase=snapshot', 'HAL phase=final', 'sim=15', 'libfajita-uim.so=1',
                      'radios=3', 'ModemNotReady', 'gw_primary=first', 'cards=ready', 'BASEBAND nas_late=',
                      'MODEM host_check=1', 'BASEBAND complete=1'):
            self.assertIn(token, jobs)
            with self.subTest(token=token), self.assertRaises(ValueError):
                upstart.receipt(jobs.replace(token, 'wrong', 1), meta)
        for extra in (snapshot, 'CONTACT count=1', 'WM flight_decline=20 ms=10'):
            with self.assertRaises(ValueError):
                upstart.receipt(jobs+extra+'\n', meta)

    def test_live_modem_follows_the_same_owners_and_fresh_registration(self):
        import upstart
        meta, _ = fixture('online')
        meta.update(upstart=upstart.LIVE_MODEM, chinese=True)
        jobs, initial, radio = self.online_jobs()
        startup = initial.replace('csnet=0', 'csnet=15')
        online = (startup[:startup.index('status=')]+'status=Ok modem=Normal power=PowerOn phonet=None radios=3 '
                  'card=Ready net=Registered service=Normal registration=Home coverage=FullService')
        startup += ' card=None net=None service=None registration=Unknown coverage=Unknown'
        jobs = jobs.replace(initial, startup)
        jobs = jobs.replace('[OK] Modem session', 'PROCESS SSCDriver /usr/sbin/sscd pid=16 QtGui=0 libfajita-ssc.so=1 '
                            'emulation=0\nOWNER SSCDriver pid=16 uid=1000 gid=1000\n[OK] Modem session')
        body = []
        for line in radio:
            body.append(line)
            if line.startswith('BASEBAND online='):
                body.append('SERVING ms=60500 mode=2 ready=1 registration=1')
            if line.startswith('MODEM monitor '):
                ms = int(line.split('ms=')[1])
                if ms >= 70000:
                    body.append(f'SERVING ms={ms+500} mode=2 ready=1 registration=1')
            for marker, phase in [('BASEBAND uim=', 'refresh'), ('BASEBAND complete=1', 'snapshot')]:
                if line.startswith(marker):
                    body.extend([f'[OK] Modem {phase} rc=0', online.replace('session', phase)])
        jobs = (jobs[:jobs.index('WM flight_decline=')] + '\n'.join(body) + '\n[OK] Modem final rc=0\n' +
                online.replace('session', 'final') + '\n' + jobs[jobs.index('CELL '):])
        self.assertEqual(upstart.receipt(jobs, meta)['modem']['samples'], 21)
        with self.assertRaises(ValueError):
            upstart.receipt(jobs, meta | dict(upstart=upstart.ONLINE))
        for token in ('csnet=15','libfajita-ssc.so=1','HAL phase=refresh', 'registration=Home', 'coverage=FullService',
                      'card=Ready', 'power=PowerOn', 'net=Registered', 'phonet=None', 'SERVING ms=70500'):
            self.assertIn(token, jobs)
            with self.subTest(token=token), self.assertRaises(ValueError):
                upstart.receipt(jobs.replace(token, 'wrong', 1), meta)
        for before, after in [('ready=1 registration=1', 'ready=0 registration=1'),
                              ('registration=Home', 'registration=Roaming'), ('csnet=15', 'csnet=16'),
                              ('roaming=no', 'roaming=yes'), ('cs=attached ps=attached', 'cs=detached ps=detached')]:
            with self.assertRaises(ValueError):
                upstart.receipt(jobs.replace(before, after), meta)

    def test_cell_ui_online_before_video_and_real_loss_and_recovery(self):
        import upstart
        meta, _ = fixture('online')
        meta.update(upstart=upstart.CELLULAR, chinese=True)
        jobs, initial, radio = self.online_jobs()
        prefix = initial.split('status=')[0].replace('csnet=0', 'csnet=15')
        normal = ('status=Ok modem=Normal power=PowerOn phonet=None radios=3 card=Ready net=Registered '
                  'service=Normal registration=Home coverage=FullService')
        lost = ('status=Ok modem=Inactive power=PowerOn phonet=None radios=3 card=Ready net=PowerOff '
                'service=NoCoverage registration=NoCoverage coverage=NoCoverage')

        def read(phase, bars, tile='unused'):
            state = ('AtHome registration=home service=full-service' if bars else
                     'NoCoverage registration=no-service service=no-coverage')
            label = 'Reception' if tile != 'unused' else 'Modem '+phase
            return [f'[OK] {label} rc=0', prefix.replace('session', phase)+(normal if bars else lost),
                    f'CELLULAR phase={phase} provider=15 client={state} bars={bars} tile={tile}']

        def sample(ms, bars=5):
            return (f'SERVING ms={ms} mode=2 ready=1 registration=1 bars={bars} detached=0' if bars else
                    f'SERVING ms={ms} mode=1 ready=1 registration=0 bars=0 detached=1')

        at = next(i for i, line in enumerate(radio) if line.startswith('BASEBAND online='))+1
        early = [line for line in radio[:at] if not line.startswith('MODEM monitor ') or line.endswith(' ms=0')]
        early.extend([sample(5500, 4), sample(15500, 4)])
        jobs = '\n'.join(early)+'\n'+jobs
        jobs = jobs.replace('[OK] Modem session rc=0\n'+initial,
                            'PROCESS SSCDriver /usr/sbin/sscd pid=16 QtGui=0 libfajita-ssc.so=1 emulation=0\n'
                            'OWNER SSCDriver pid=16 uid=1000 gid=1000\n'+'\n'.join(read('session', 4)))
        body = [*read('home', 4, upstart.ANTENNA[4]), sample(20000), 'TRANSITION ms=20500 mode=low accepted=1',
                sample(21500, 0), *read('lost', 0, upstart.NO_GSM), sample(27000, 0),
                'TRANSITION ms=27500 mode=online accepted=1', sample(30000),
                *read('back', 5, upstart.ANTENNA[5]), 'WCN739 settings=1']
        for line in radio:
            if line in early:
                continue
            body.append(line)
            if line.startswith('MODEM monitor '):
                ms = int(line.split('ms=')[1])
                if ms >= 40000:
                    body.append(sample(ms))
            for marker, phase in [('BASEBAND uim=', 'refresh'), ('BASEBAND complete=1', 'snapshot')]:
                if line.startswith(marker):
                    body.extend(read(phase, 5))
        jobs = (jobs[:jobs.index('WM flight_decline=')] + '\n'.join(body+read('final', 5)) + '\n' +
                jobs[jobs.index('CELL '):])
        result = upstart.receipt(jobs, meta)
        self.assertEqual(result['modem']['bars'], [4, 0, 5])
        self.assertEqual(result['modem']['recovered_ms'], 30000)
        for before, after in [('done=18.64', 'done=28.64'), ('18.61 1', '18.61 2'),
                              ('provider=15', 'provider=16'), ('client=AtHome', 'client=Unknown'),
                              (upstart.NO_GSM, upstart.ANTENNA[0]), ('detached=1', 'detached=0'),
                              ('mode=low accepted=1', 'mode=low accepted=0'), ('ms=27500', 'ms=20501'),
                              ('SERVING ms=5500', 'invalid ms=5500'), ('ms=5500', 'ms=16500'),
                              ('phase=back', 'phase=lost'), ('bars=4 tile=', 'bars=2 tile='),
                              ('service=no-coverage', 'service=full-service'), (sample(30000), sample(30000, 0)),
                              ('WCN739 settings=1', 'WCN739 settings=0')]:
            self.assertIn(before, jobs)
            with self.subTest(before=before), self.assertRaises(ValueError):
                upstart.receipt(jobs.replace(before, after), meta)

    def test_host_vocabulary_matches_rust(self):
        self.assertEqual(self.causes, set(baseband.GW_REJECTION.split('|')))
        for name in self.causes:
            value = self.errors.replace('not-supported', name)
            self.assertEqual(baseband.observation(value, **CURRENT)['services']['cause'], name)

    def test_bounded_causes_and_legacy_captures(self):
        data = hardware.check_modem_report(self.errors, 'baseband', 300, **CURRENT)['baseband']
        self.assertEqual(data['uim']['cards'], ['error-no-atr', 'error-possibly-removed'])
        self.assertEqual(data['registration'], dict(result='rejected', cause='device-not-ready'))
        self.assertEqual(data['services'], dict(result='rejected', cause='not-supported'))
        self.assertEqual(data['queries'], 4)
        self.assertRaises(ValueError, baseband.observation, self.errors)
        self.assertEqual(data['uim']['gw_primary'], 'none')
        self.assertEqual(data['uim']['gw_secondary'], 'none')
        legacy = self.errors.replace(' gw=1', '').replace(' gw_primary=none gw_secondary=none', '')
        prior = baseband.observation(legacy, causes=True)
        self.assertNotIn('gw_primary', prior['uim'])
        self.assertEqual(prior['services'], data['services'])
        self.assertRaises(ValueError, baseband.observation, self.errors, causes=True)
        self.assertRaises(ValueError, baseband.observation, legacy, **CURRENT)
        self.assertRaises(ValueError, baseband.observation, legacy.replace('not-supported', 'no-subscription'),
                          causes=True)
        for field, old in [(' listing=1 causes=1', ' listing=1'), ('error-no-atr', 'error'),
                           ('error-possibly-removed', 'error'), (' cause=device-not-ready', ''),
                           (' cause=not-supported', '')]:
            self.assertIn(field, self.errors)
            self.assertRaises(ValueError, baseband.observation, self.errors.replace(field, old), **CURRENT)
            legacy = legacy.replace(field, old)
        archived = hardware.check_modem_report(legacy, 'baseband', 300)['baseband']
        self.assertEqual(archived['uim']['cards'], ['error', 'error'])
        self.assertEqual(archived['registration'], dict(result='rejected'))
        self.assertEqual(archived['services'], dict(result='rejected'))
        self.assertRaises(ValueError, baseband.observation, legacy, **CURRENT)
        self.assertRaises(ValueError, baseband.observation, legacy.replace('error,error', 'error-no-atr,error'))
        self.assertRaises(ValueError, baseband.observation, legacy.replace('rejected', 'rejected cause=other'))

    def test_provisioning_indices_cannot_substitute_for_application_state(self):
        result = self.text.replace('cards=ready,absent', 'cards=initializing,error-no-atr')
        result = result.replace('gw_primary=none', 'gw_primary=first')
        status = baseband.observation(result, **CURRENT)['uim']
        self.assertEqual(status, dict(result='ok', cards=['initializing', 'error-no-atr'],
                                      gw_primary='first', gw_secondary='none'))
        unresolved = result.replace('gw_primary=first', 'gw_primary=unresolved')
        self.assertEqual(baseband.observation(unresolved, **CURRENT)['uim']['gw_primary'], 'unresolved')
        for old, bad in [('gw_primary=first', 'gw_primary=second'), ('gw_secondary=none', 'gw_secondary=second'),
                         ('gw_primary=first', 'gw_primary=0'), ('initializing', 'absent'),
                         ('initializing', 'present'), (' gw_secondary=none', ''), (' gw=1', ''),
                         ('gw_primary=first', 'gw_primary=first aid=secret')]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                baseband.observation(result.replace(old, bad), **CURRENT)
        one = result.replace('initializing,error-no-atr', 'ready')
        self.assertRaises(ValueError, baseband.observation, one.replace('first', 'second'), **CURRENT)
        self.assertRaises(ValueError, baseband.observation, result, gw=True)

    def test_unsafe_or_unredacted_causes_are_rejected(self):
        for field, invalid in [('error-no-atr', ('error-3', 'error-fault', 'error-voltage-mismatch', 'puk')),
                               ('device-not-ready', ('52', 'vendor', 'pin-restricted', 'other code=0'))]:
            for bad in invalid:
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    baseband.observation(self.errors.replace(field, bad), **CURRENT)
        locked = self.errors.replace('device-not-ready', 'pin-restricted')
        locked = locked.replace('rejected cause=not-supported', 'locked').replace('queries=4', 'queries=3')
        self.assertEqual(baseband.observation(locked, **CURRENT)['services'], dict(result='locked'))

    def test_status_format_is_exclusive_to_baseband(self):
        pins = linux739.llvm739.current(json.loads((SRC/'inputs.json').read_bytes())['linux739'])
        for stage in wcn739.STAGES:
            meta = stage_meta(stage)
            for flag in (True, False, 1, '1', None):
                meta['hardware']['baseband_causes'] = flag
                if stage in wcn739.OBSERVERS and flag is True:
                    linux739.check_mode(meta, pins)
                else:
                    with self.subTest(stage=stage, flag=flag), self.assertRaises(ValueError):
                        linux739.check_mode(meta, pins)
        self.assertRaises(ValueError, wcn739.stage, dict(baseband_causes=True))
        self.assertRaises(ValueError, wcn739.stage, dict(baseband_gw=True))
        meta, profile = fixture('baseband')
        meta['hardware']['baseband_gw'] = True
        self.assertRaises(ValueError, linux739.check_mode, meta, pins)
        meta['hardware']['baseband_causes'] = True
        linux739.check_mode(meta, pins)
        paired_boot.check_target(profile, meta, panel=True)
        for flag in (False, 1, '1', None):
            meta['hardware']['baseband_gw'] = flag
            self.assertRaises(ValueError, linux739.check_mode, meta, pins)

    def test_primary_activation(self):
        meta, profile = fixture('activation')
        meta['hardware']['baseband_rf'] = True
        paired_boot.check_target(profile, meta, panel=True)
        self.assertRaises(ValueError, paired_boot.check_target, profile | dict(wcn739='baseband'), meta, panel=True)
        self.assertRaises(ValueError, paired_boot.check_preflight, profile, meta, None)
        report = hardware.check_modem_report(self.active, 'activation', 300, rf=True, **CURRENT)['baseband']
        self.assertEqual(report['before']['gw_primary'], 'none')
        self.assertEqual(report['activation'], 'accepted')
        self.assertEqual(report['uim']['gw_primary'], 'first')
        self.assertRaises(ValueError, baseband.observation, self.active, **CURRENT)
        skipped = self.active.replace('activation=accepted', 'activation=skipped')
        self.assertEqual(baseband.observation(skipped, activation=True, rf=True, **CURRENT)['activation'], 'skipped')
        # A successful transaction alone says nothing about readiness.
        unchanged = self.active.replace('ready,absent gw_primary=first', 'initializing,absent gw_primary=none')
        state = baseband.observation(unchanged, activation=True, rf=True, **CURRENT)
        self.assertEqual((state['activation'], state['uim']['gw_primary']), ('accepted', 'none'))
        for unsafe in (self.text, self.active.replace('gw_primary=none', 'gw_primary=first'),
                       self.active.replace('initializing', 'pin'), self.active.replace('initializing', 'ready'),
                       self.active.replace('activation=accepted', 'activation=accepted aid=secret'),
                       self.active.replace('activation=accepted', 'activation=accepted\nBASEBAND activation=accepted')):
            self.assertRaises(ValueError, baseband.observation, unsafe, activation=True, rf=True, **CURRENT)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out/'report.txt').write_text(self.active)
            (out/'timeline.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in self.active_rows))
            verify.check_timeline(out, meta['hardware'])
            self.assertRaises(ValueError, verify.check_timeline, out, stage_meta('baseband')['hardware'])

    def data_report(self):
        lines = self.online.splitlines()
        for i, line in enumerate(lines):
            if line.startswith('BASEBAND endpoint=wds'):
                lines[i] = 'BASEBAND endpoint=wds versions=1/0'
            if line.startswith(('BASEBAND nas=', 'BASEBAND nas_late=')):
                lines[i] = (line.split('=')[0] + '=ok state=registered cs=attached ps=attached '
                            'radio=lte roaming=no cmcc=matched')
            if line.startswith('MODEM monitor ') and line.endswith(' ms=130000'):
                lines[i] = line.replace('link_down=1', 'link_down=0')
        text = '\n'.join(lines)+'\n'
        text = text.replace('stage=online', 'stage=data').replace('group=ipa count=1', 'group=ipa count=2')
        text = text.replace('online=1\n', 'online=1 data=1\n', 1).replace(
            'BASEBAND dms_before=', 'BASEBAND endpoint=dpm versions=1/0\nBASEBAND dms_before=')
        text = text.replace('MODEM monitor running=1 rmtfs=1 ipa=1 link_down=0 ms=130000',
                            '\n'.join('BASEBAND '+v for v in baseband.DATA[:-1]) +
                            '\nMODEM monitor running=1 rmtfs=1 ipa=1 link_down=0 ms=130000\nBASEBAND '+baseband.DATA[-1])
        return text

    def test_cellular_role(self):
        meta, profile = fixture('data')
        paired_boot.check_target(profile, meta, panel=True)
        self.assertIsNone(paired_boot.check_preflight(profile, meta, None))
        self.assertRaises(ValueError, paired_boot.check_target, profile | dict(wcn739='online'), meta, panel=True)
        text = self.data_report()

        def check(report):
            return hardware.check_modem_report(report, 'data', 300, rf=True, **CURRENT)['baseband']
        self.assertEqual(check(text)['data'], dict(ipv4=True, dns=True, https=2, released=True))
        for old, new in [('status=0', 'status=1'), ('tx=1 rx=1', 'tx=1 rx=0'), ('cmcc=matched', 'cmcc=other'), ('roaming=no', 'roaming=yes'),
                         ('link_down=0', 'link_down=1'), ('data=started', 'data=started\nBASEBAND data=started'),
                         ('data=stopped', 'data=aborted'), ('endpoint=dpm versions=1/0', 'endpoint=dpm versions=2/1')]:
            self.assertRaises(ValueError, check, text.replace(old, new))
        self.assertRaises(ValueError, hardware.check_modem_report, text, 'online', 300, rf=True, **CURRENT)

    def test_daily_startup_uses_first_complete_live_record(self):
        logo = b'boot\nBOOT_LOGO readback=1 stride=4352 ms=985\n'
        present = logo+b'PRESENT updates=1 contacts=0\n'
        desktop = present+b'MODE desktop=ready\n'
        ims = desktop+b'IMSD registration=ok state=registered access=wwan\n'
        data = ims+b'MOBILE libconic\n'
        report = data+b'PHONE stage=listen\nMOBILE libconic\n'
        times = [(1, len(logo)-1), (2, len(logo)), (3, len(present)-1), (4, len(present)),
                 (5, len(desktop)), (6, len(ims)), (7, len(data)), (8, len(report))]
        self.assertEqual(baseband.daily_startup_ms(report, times),
                         dict(logo=2, present=4, desktop=5, data=7, ims=6, incoming=8))
        for field in (b'readback=1', b'updates=1'):
            self.assertRaises(ValueError, baseband.daily_startup_ms, report.replace(field, field+b'0'), times)
        self.assertRaises(ValueError, baseband.daily_startup_ms, report, times[:-1])
        self.assertRaises(ValueError, baseband.daily_startup_ms, report.replace(b'wwan', b'wlan'), times)

    def test_sms_setup_traffic_and_restoration(self):
        idle = ('PHONE stage=listen\nPHONE sms=ring\nPHONE sms=ready\n'
                'PHONE sms=restored\nBASEBAND stable=1\n')
        self.assertEqual(baseband.check_sms(idle)['received_segments'], 0)
        traffic = idle.replace('PHONE sms=restored', 'PHONE sms=submitted\nPHONE sms=accepted\n'
                               'PHONE sms=ring-sent parts=1\nPHONE sms=received\nPHONE sms=received\n'
                               'PHONE sms=ring-received parts=2\nPHONE sms=restored')
        self.assertEqual(baseband.check_sms(traffic), dict(ready=True, restored=True, accepted_segments=1,
                         received_segments=2, incoming_callbacks=1, outgoing_callbacks=1))
        for key in ('submitted', 'accepted', 'ready', 'ring-sent parts=1', 'ring-received parts=2', 'restored', 'received'):
            self.assertRaises(ValueError, baseband.check_sms, traffic.replace('PHONE sms='+key+'\n', ''))
        for parts in (0, 1, 3, 13):
            self.assertRaises(ValueError, baseband.check_sms, traffic.replace('parts=2', f'parts={parts}'))
        two = traffic.replace('PHONE sms=ring-sent', 'PHONE sms=submitted\nPHONE sms=accepted\nPHONE sms=ring-sent')
        self.assertRaises(ValueError, baseband.check_sms, two)
        self.assertEqual(baseband.check_sms(two.replace('parts=1', 'parts=2'))['accepted_segments'], 2)
        for key in ('timeout', 'ring-error', 'send-error', 'ring-sent', 'accepted'):
            self.assertRaises(ValueError, baseband.check_sms, idle.replace('ready', 'ready\nPHONE sms='+key))

    def daily_report(self):
        text = self.data_report().replace('voice versions=1/0', 'voice versions=2/0')
        for flag in '10':
            text = text.replace('ipa=1 link_down='+flag, 'ipa=1 link_down='+flag+' wlfw=1')
        text = text.replace('BASEBAND data=dpm\nBASEBAND data=qmap4\n',
                            'MOBILE wlan-started\nMOBILE wlan-owner\nMOBILE profile\nMOBILE icd2\n'
                            'IMSD pdn=dpm\nIMSD pdn=qmap4\nIMSD link=up\nIMSD pdn=up\nMOBILE dial\n')
        text = text.replace('BASEBAND data=https1', 'MOBILE connected\nMOBILE libconic\n'
                            'IMSD registration=ok state=registered access=wwan\n'
                            'PHONE stage=listen\nBASEBAND data=https1')
        text = text.replace('BASEBAND stable=1', 'MOBILE disconnected\nMOBILE deleted\n'
                            'IMSD pdn=stopped\nIMSD stopped=1\nBASEBAND stable=1')
        return text

    def managed_daily_report(self):
        text = self.daily_report().replace('MOBILE wlan-started\nMOBILE wlan-owner', 'MOBILE wlan-ready')
        text = text.replace('MOBILE dial', 'MOBILE create\nMOBILE apn\nMOBILE dial')
        text = text.replace('MOBILE libconic\n', '').replace('BASEBAND data=traffic tx=1 rx=1',
                                                            'BASEBAND data=traffic tx=0 rx=0')
        for probe in ('https1', 'https2'):
            text = text.replace('BASEBAND data='+probe+' status=0\n', '')
        return text

    def test_daily_overlay_joins_modem_wireless_and_retail_groups(self):
        import bluetooth739
        import upstart as u
        from test_audit_pr13 import OverlayFixture

        fixture = OverlayFixture()
        text, meta = fixture.configured(daily=True)
        peer = fixture.process('CallPeer', u.OVERLAY_EARLY['SessionBus'], 102, '/usr/lib/libfajita-call-peer.so')
        text = text.replace('SESSION_BUS=PASS', peer+'SESSION_BUS=PASS')
        meta.update(hardware=stage_meta('daily')['hardware'])
        text = fixture.change_job(text, 'final', u.WLAN, 'start/running, process 310')
        text = text.replace('UP control=final ', f'UP owner=final job={u.WLAN} outer=1210 inner=310 parent=101\n'
                            'UP control=final ')
        text = text.replace('UP control=mode ', 'DSP accelerometer=1\nSENSOR ready=1 lux=8\nUP control=mode ')

        def modules(live):
            return ''.join(f'module /modules/{n}.ko loaded\n' for n in bluetooth739.extra(live, wlan=live))

        bluez, icd = (fixture.owners[n][1] for n in u.NETWORK_JOBS)
        additions = (fixture.process('WLAN', '/usr/sbin/wlancond', 310, 'libnl.so.1') +
                     fixture.process('MissionACL', '/usr/lib/telepathy/mission-control-5', 303, 'libfajita-call-mc.so') +
                     fixture.process('UIM', '/usr/sbin/csd', 109, 'libfajita-uim.so') +
                     fixture.process('SSCDriver', '/usr/sbin/sscd', 110, 'libfajita-ssc.so') +
                     fixture.process('InternetGPRS', '/usr/sbin/icd2', icd, 'libicd_network_gprs.so'))
        text = text.replace(modules(False), modules(True)+additions)
        radio = ''.join(line for line in self.managed_daily_report().splitlines(keepends=True)
                        if not line.startswith(('OWNER ', 'VIEWER_EXIT=')))
        end = int(radio.rsplit('MODEM monitor ', 1)[1].splitlines()[0].split('ms=')[1])
        radio += ''.join(f'SERVING ms={ms} mode=2 ready=1 registration=1 bars=4 detached=0\n'
                         for ms in range(3500, end, 10000))
        prefix = 'sim=109 ssc=110 phone=110 mce=105 csnet=109 status='
        online = (prefix+'Ok modem=Normal power=PowerOn phonet=None radios=15 card=Ready net=Registered '
                  'service=Normal registration=Home coverage=FullService')
        text = text.replace('[OK] Offline ', '[OK] Modem ')
        text = text.replace('csnet=0 status=ModemNotReady modem=Starting power=None phonet=None radios=1',
                            'csnet=109 status=ModemNotReady modem=Starting power=None phonet=None radios=15 '
                            'card=None net=None service=None registration=Unknown coverage=Unknown')
        final = ''.join(
            f'[OK] {label} rc=0\nHAL phase={phase} {online}\n'
            for label, phase in (('Daily snapshot', 'snapshot'), ('Daily refresh', 'refresh'), ('Modem final', 'final'))
        )
        reply = f'bluetooth={bluez} adapters=1 powered=1 icd={icd} names=4 other=0 wlancond=1 wlan_pid=310'
        network = ('HCI phase=started error=0 bus=3 up=1 running=1 raw=0\nHCI setup=1\n'
                   'HCI phase=final error=0 bus=3 up=1 running=1 raw=0\n'
                   'NETWORK begin=34.59\nNETWORK event=35.60 NETWORKS_STARTED\nNETWORK phase=started '+reply+'\n'
                   '[OK] Networks final rc=0\nNETWORK phase=final '+reply+'\n')
        tail = text.partition('NETWORK phase=final ')[2].partition('\n')[2]
        text = text.partition('[OK] Modem final ')[0]+radio+final+network+tail
        result = u.receipt(text, meta)
        self.assertTrue(result['modem']['registered'] and result['networks']['powered'])
        with self.assertRaisesRegex(ValueError, 'unexpected standby CallUi'):
            u.receipt(text.replace('SETUP marker=', fixture.standby_call()+'SETUP marker='), meta)
        # Boosted daily CallUi requires StandbyCall == StandbyBooster in the session report.
        import pr13_layer
        boosted_meta = meta | {'entries': meta.get('entries', {}) | {
            f'{pr13_layer.BOARD_DIR}/{u.PRESTART}': {'sha256': pr13_layer.PRESTART_CALL_SHA256}}}
        with self.assertRaisesRegex(ValueError, 'wrong overlay process count StandbyCall'):
            u.receipt(text, boosted_meta)
        self.assertEqual(
            u.receipt(text.replace('SETUP marker=', fixture.standby_call()+'SETUP marker='), boosted_meta),
            result)
        self.assertEqual(result['networks']['delay_ms'], 1010)
        for invalid in (text.replace(peer, ''), text.replace(peer, peer+peer),
                        text.replace(peer, peer.replace('pid=102', 'pid=100')),
                        text.replace(peer, '')+peer,
                        text.replace(peer, peer.replace('/usr/lib/libfajita-call-peer.so=1', 'libfajita-call-peer.so=1'))):
            self.assertRaises(ValueError, u.receipt, invalid, meta)
        # The driver can signal WLAN between the live /proc snapshot
        # and initctl list, or before both, independently of BlueZ.
        active = fixture.change_job(text, 'session', u.WLAN, 'start/running, process 310')
        self.assertEqual(u.receipt(active, meta), result)
        owner = f'UP owner=session job={u.WLAN} outer=1210 inner=310 parent=101\n'
        current = active.replace('UP control=session ', owner+'UP control=session ')
        self.assertEqual(u.receipt(current, meta), result)
        self.assertRaises(ValueError, u.receipt, current.replace('outer=1210', 'outer=1211', 1), meta)
        self.assertRaises(ValueError, u.receipt, text.replace('UP control=session ', owner+'UP control=session '), meta)
        for before, after in (('wlan_pid=310', 'wlan_pid=311'), ('NETWORK begin=34.59', 'NETWORK begin=34.95'),
                              ('NETWORK event=', 'NETWORK begin=34.59\nNETWORK event='),
                              ('OWNER UIM pid=109', 'OWNER UIM pid=111'), ('radios=15', 'radios=1'),
                              ('libicd_network_gprs.so=1', 'libicd_network_gprs.so=0'),
                              ('OWNER MissionACL pid=303', 'OWNER MissionACL pid=302'), ('HCI setup=1', ''),
                              ('adapters=1 powered=1', 'adapters=0 powered=0'), ('MOBILE wlan-ready', '')):
            self.assertIn(before, text)
            with self.subTest(change=before), self.assertRaises(ValueError):
                u.receipt(text.replace(before, after, 1), meta)

    def test_overlay_transfer_precedes_the_entire_daily_radio_window(self):
        info = stage_meta('daily')['hardware'] | dict(seconds=300)
        text = self.managed_daily_report()
        modules = ''.join(f'WLAN inserting={i}\nWLAN inserted={i}\n' for i in range(1, 8))
        text = text.replace('MODEM ready=', modules+'MODEM ready=')
        data = bytearray()
        rows = []
        milestones = {'MODEM awaiting=host': 80_000, 'MODEM requested=host': 80_100,
                      'MODEM started=1': 81_000, 'MODEM ready=1 ipa=1 link_down=1 wlfw=1': 85_000,
                      'VIEWER_EXIT=finished': 358_000}
        for line in text.splitlines():
            data.extend((line+'\n').encode())
            if line.startswith('MODEM monitor '):
                ms = 90_000+int(line.split(' ms=')[1])
            elif line in milestones:
                ms = milestones[line]
            else:
                continue
            rows.append(dict(size=len(data), ms=ms, sha256=hardware.sha(data)))
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            (out/'report.txt').write_bytes(data)
            (out/'timeline.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in rows))
            verify.check_timeline(out, info, transfer_ms=38_000)
            for wrong in (0, -1, 19_999, 58_001, 90_000):
                self.assertRaises(ValueError, verify.check_timeline, out, info, transfer_ms=wrong)
            rows[-2]['ms'] += 5001
            (out/'timeline.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in rows))
            self.assertRaises(ValueError, verify.check_timeline, out, info, transfer_ms=38_000)

    def test_daily_waits_for_icd2_and_never_probes(self):
        text = self.managed_daily_report()
        idle = '\n'.join(row for row in text.split('\n') if
                         (not row.startswith('BASEBAND data=') or row == 'BASEBAND data=begin') and
                         row not in ('MOBILE dial', 'MOBILE connected', 'MOBILE disconnected',
                                     'MOBILE deleted', 'MOBILE create', 'MOBILE apn'))
        for count, log in enumerate((idle, text)):
            receipt = baseband.check_daily(log)
            self.assertFalse(receipt['mobile']['libconic'])
            self.assertEqual(receipt['voice'], dict(listening=True))
            self.assertEqual(receipt['baseband']['data'], dict(ipv4=bool(count), dns=bool(count),
                             https=0, released=True, contexts=count))
            for bad in ('MOBILE request', 'MOBILE restore-request', 'MOBILE scan', 'MOBILE libconic',
                        'MOBILE browser-open', 'BASEBAND data=https1 status=0', 'MOBILE dial'):
                self.assertRaises(ValueError, baseband.check_daily, log+'\n'+bad+'\n')
        self.assertRaises(ValueError, baseband.check_daily, text.replace('MOBILE create\n', ''))
        self.assertRaises(ValueError, baseband.check_daily, idle.replace('MOBILE profile\n', ''))

    def test_daily_outgoing_call_lifecycle(self):
        base = self.managed_daily_report()
        call = ('PHONE stage=create\n'
                'VOICE dial=sent\n'
                'VOICE dial=accepted\n'
                'VOICE state=originating mode=lte type=ip\n'
                'PHONE audio=duplex\n'
                'VOICE state=alerting mode=lte type=ip\n'
                'VOICE state=active mode=lte type=ip\n'
                'PHONE stage=release\n'
                'VOICE hangup=sent\n'
                'VOICE hangup=accepted\n'
                'PHONE audio=closed\n'
                'VOICE end=local\n'
                'VOICE idle=after\n')
        with_call = base.replace('PHONE stage=listen\n', 'PHONE stage=listen\n' + call, 1)
        self.assertEqual(baseband.check_daily(with_call)['voice'], dict(listening=True, outgoing=1))
        routed = call.replace('VOICE state=active mode=lte type=ip\n',
                              'VOICE state=active mode=lte type=ip\n'
                              'PHONE volume=2\n'
                              'PHONE audio=speaker\n'
                              'PHONE volume=5\n'
                              'PHONE audio=earpiece\n', 1)
        with_route = base.replace('PHONE stage=listen\n', 'PHONE stage=listen\n' + routed, 1)
        self.assertEqual(baseband.check_daily(with_route)['voice'], dict(listening=True, outgoing=1))
        with_respawn = base.replace(
            'PHONE stage=listen\n',
            'PHONE stage=listen\n' + call +
            'PHONE ui-exit=killed\nPHONE diagnostic=18\nPHONE stage=ui-restart\nPHONE stage=ui-ready\n' + call,
            1)
        self.assertEqual(baseband.check_daily(with_respawn)['voice'], dict(listening=True, outgoing=2))
        two_calls = base.replace('PHONE stage=listen\n', 'PHONE stage=listen\n' + call + call, 1)
        self.assertEqual(baseband.check_daily(two_calls)['voice'], dict(listening=True, outgoing=2))
        rejected = base.replace('PHONE stage=listen\n',
                                'PHONE stage=listen\nPHONE stage=create\nVOICE dial=sent\n'
                                'VOICE rejected=call-failed\n', 1)
        self.assertEqual(baseband.check_daily(rejected)['voice'], dict(listening=True, outgoing=1))
        # Incoming calls (answered, missed, and following an outgoing call).
        answered_in = ('VOICE state=incoming mode=lte type=ip\n'
                       'PHONE stage=answer\n'
                       'VOICE answer=sent\n'
                       'VOICE answer=accepted\n'
                       'VOICE state=active mode=lte type=ip\n'
                       'PHONE audio=duplex\n'
                       'PHONE volume=3\n'
                       'PHONE stage=release\n'
                       'VOICE hangup=sent\n'
                       'VOICE hangup=accepted\n'
                       'PHONE audio=closed\n'
                       'VOICE end=local\n'
                       'VOICE idle=after\n')
        missed_in = ('VOICE state=incoming mode=lte type=ip\n'
                     'VOICE end=no-answer\n'
                     'VOICE idle=after\n')
        self.assertEqual(
            baseband.check_daily(base.replace('PHONE stage=listen\n', 'PHONE stage=listen\n' + answered_in, 1))['voice'],
            dict(listening=True, incoming=1))
        self.assertEqual(
            baseband.check_daily(base.replace('PHONE stage=listen\n', 'PHONE stage=listen\n' + missed_in, 1))['voice'],
            dict(listening=True, incoming=1))
        self.assertEqual(
            baseband.check_daily(base.replace('PHONE stage=listen\n', 'PHONE stage=listen\n' + call + answered_in, 1))['voice'],
            dict(listening=True, outgoing=1, incoming=1))
        # Answer intent followed by remote hangup before VOICE answer=sent is valid.
        for tail in (
            'VOICE end=normal\nVOICE idle=after\n',
            'VOICE state=disconnecting mode=lte type=ip\nVOICE end=normal\nVOICE idle=after\n',
            'VOICE idle=after\n',
        ):
            early_end = 'VOICE state=incoming mode=lte type=ip\nPHONE stage=answer\n' + tail
            with self.subTest(early_end=tail):
                self.assertEqual(
                    baseband.check_daily(base.replace('PHONE stage=listen\n', 'PHONE stage=listen\n' + early_end, 1))['voice'],
                    dict(listening=True, incoming=1))
        # Notifications/idle=before emitted before listen remain allowed.
        prefixed = 'VOICE notifications=enabled\nVOICE idle=before\n' + with_call
        self.assertEqual(baseband.check_daily(prefixed)['voice'], dict(listening=True, outgoing=1))
        unanswered_active = answered_in.replace(
            'PHONE stage=answer\nVOICE answer=sent\nVOICE answer=accepted\n', '')
        unanswered_audio_only = answered_in.replace(
            'PHONE stage=answer\nVOICE answer=sent\nVOICE answer=accepted\nVOICE state=active mode=lte type=ip\n', '')
        for bad in (
            with_call.replace('VOICE idle=after\n', ''),
            with_call.replace('PHONE audio=closed\n', ''),
            with_call.replace('PHONE stage=create\n', ''),
            with_call.replace('VOICE dial=accepted\n', 'VOICE dial=accepted number=10086\n'),
            base.replace('PHONE stage=listen\n', 'PHONE stage=listen\n' + call.replace(
                'VOICE state=active mode=lte type=ip\n',
                'VOICE state=active mode=lte type=ip\nPHONE stage=answer\nVOICE answer=sent\nVOICE answer=accepted\n'), 1),
            base.replace('PHONE stage=listen\n', 'PHONE stage=listen\n' + answered_in.replace('VOICE answer=accepted\n', ''), 1),
            base.replace('PHONE stage=listen\n', 'PHONE stage=listen\n' + answered_in.replace('VOICE answer=sent\nVOICE answer=accepted\n', ''), 1),
            base.replace('PHONE stage=listen\n', 'PHONE stage=listen\n' + answered_in.replace('PHONE stage=answer\n', ''), 1),
            base.replace('PHONE stage=listen\n', 'PHONE stage=listen\n' + unanswered_active, 1),
            base.replace('PHONE stage=listen\n', 'PHONE stage=listen\n' + unanswered_audio_only, 1),
            base.replace('IMSD registration=', call + 'IMSD registration=', 1),
            base.replace('PHONE stage=listen\n', 'PHONE stage=listen\nPHONE audio=speaker\n', 1),
            base.replace('PHONE stage=listen\n', 'PHONE stage=listen\nPHONE volume=3\n', 1),
            base.replace('IMSD registration=', 'PHONE stage=ui-restart\nIMSD registration=', 1),
            rejected.replace('call-failed', '10086'),
        ):
            self.assertRaises(ValueError, baseband.check_daily, bad)

    def test_daily_serving_reads_must_follow_the_same_two_providers(self):
        import upstart
        text = self.daily_report()
        end = int(text.rsplit('MODEM monitor ', 1)[1].splitlines()[0].split('ms=')[1])
        prefix = 'sim=12 ssc=13 phone=13 mce=11 csnet=12 status='
        plugin = 'HAL plugin=LockUIPlugin interface=1 bound=1'
        text += ('[OK] Modem session rc=0\nHAL phase=session '+prefix+
                 'ModemNotReady modem=Starting power=None phonet=None radios=7 card=None '
                 'net=None service=None registration=Unknown coverage=Unknown\n'
                 '[OK] Lock plugin rc=0\n'+plugin+'\n')
        for ms in range(3500, end, 10000):
            text += f'SERVING ms={ms} mode=2 ready=1 registration=1 bars=4 detached=0\n'
        for label, phase in (('Daily snapshot', 'snapshot'), ('Daily refresh', 'refresh'), ('Modem final', 'final')):
            text += (f'[OK] {label} rc=0\nHAL phase={phase} '+prefix+
                     'Ok modem=Normal power=PowerOn phonet=None radios=7 card=Ready net=Registered '
                     'service=Normal registration=Home coverage=FullService\n')

        def check(report):
            return upstart.daily_serving_receipt(report, 12, 13, 11, plugin)

        self.assertEqual(check(text)['max_gap_ms'], 10000)
        for old, new in (('ms=13500 mode=', 'ms=33500 mode='), ('ssc=13', 'ssc=12'), ('csnet=12', 'csnet=10'),
                         ('registration=Home', 'registration=Unknown'), ('Daily refresh', 'Modem refresh'),
                         ('ready=1 registration=1', 'ready=0 registration=1'), ('detached=0', 'detached=1')):
            with self.subTest(old=old), self.assertRaises(ValueError):
                check(text.replace(old, new, 1))

    def test_daily_shared_format_and_live_services(self):
        text = self.daily_report()
        self.assertTrue(baseband.check_daily(text)['voice']['listening'])
        resumed = text.replace('IMSD pdn=stopped',
                               'MOBILE dial\nBASEBAND data=resume\nBASEBAND data=mux\n'
                               'BASEBAND data=ipv4\nBASEBAND data=started\nBASEBAND data=up dns=1 route=1\n'
                               'MOBILE connected\nBASEBAND data=traffic tx=1 rx=1\n'
                               'BASEBAND data=stopped link_down=1\nMOBILE disconnected\n'
                               'MOBILE deleted\nIMSD pdn=stopped')
        self.assertEqual(baseband.check_daily(resumed)['baseband']['data']['contexts'], 2)
        self.assertRaises(ValueError, baseband.check_daily, resumed.replace('MOBILE deleted\n', '', 1))
        self.assertRaises(ValueError, baseband.check_daily, resumed.replace('data=resume', 'data=begin'))
        self.assertRaises(ValueError, baseband.check_daily, text+'MOBILE resolver=wlan\n')
        for old, new in [('IMSD pdn=qmap4', 'IMSD pdn=qmap4\nBASEBAND data=qmap4'),
                         ('access=wwan', 'access=wlan'), ('https2 status=0', 'https2 status=60'),
                         ('MOBILE libconic', 'MOBILE fault=36'), ('wlan-owner', 'wlan-error'),
                         ('IMSD pdn=stopped', 'IMSD pdn=rejected'), ('stage=listen', 'stage=ui')]:
            self.assertRaises(ValueError, baseband.check_daily, text.replace(old, new))

    def test_ims_requests_are_private_and_optional(self):
        text = ('\nIMSD published=1\nIMSD local=1\nBASEBAND snapshot=1\n'
                'IMSD stopped=1\nBASEBAND stable=1\n')
        self.assertEqual(baseband.check_ims(text), dict(ipv4=0, ipv6=0))
        active = text.replace('IMSD stopped', 'IMSD request=ims-v6\nIMSD stopped')
        self.assertEqual(baseband.check_ims(active), dict(ipv4=0, ipv6=1))
        for old, new in [('ims-v6', 'private'), ('local=1', 'local=0'), ('stopped=1', 'request=other')]:
            self.assertRaises(ValueError, baseband.check_ims, active.replace(old, new))

    def test_ims_bearer_lifetime(self):
        steps = 'begin dpm qmap4 mux ipv6 started up stopped'.split()
        text = ('\nIMSD published=1\nIMSD local=1\nIMSD request=ims-v6\n' +
                ''.join('IMSD pdn='+s+'\n' for s in steps[:-1]) +
                'IMSD bind=accepted\nIMSD binding=default\n'
                'IMSD registration=ok state=registered access=wwan\n'
                'IMSD services=ok sms=available voice=available sms_access=wwan voice_access=wwan\n'
                'IMSD settings-bind=accepted\nIMSD settings=ok registration=yes voice=yes sms=yes\n'
                'IMSD domain=ims lte=yes ims=yes gsm=none\nBASEBAND snapshot=1\n'
                'IMSD pdn=stopped\nIMSD stopped=1\nBASEBAND stable=1\n')
        ims = baseband.check_ims(text)
        self.assertEqual(ims['ipv6'], 1)
        self.assertTrue(ims['connected'] and ims['released'])
        row = ('IMSD flow=up status=ok tx=grew rx=same txb=grew rxb=same '
               'txerr=zero rxerr=unknown txdrop=reset rxdrop=nonzero\n')
        sampled = text.replace('IMSD pdn=stopped', row*6+'IMSD pdn=stopped')
        up = 'MODEM monitor running=1 rmtfs=1 ipa=1 link_down=0 ms=70000\n'
        down = 'MODEM monitor running=1 rmtfs=1 ipa=1 link_down=1 ms=200000\n'
        active = sampled.replace('IMSD pdn=up\n', 'IMSD link=up\nIMSD pdn=up\n'+up).replace(
            'IMSD pdn=stopped\n', 'IMSD link=down tx=0 rx=1\nIMSD pdn=stopped\n'+down)
        self.assertIn('interface', baseband.check_ims(active))
        for wrong in [active.replace(up, down), active.replace('link=up', 'link=down'),
                      active.replace(down, up), sampled+up, active.replace('rx=1', 'rx=123')]:
            self.assertRaises(ValueError, baseband.check_ims, wrong)
        self.assertEqual(len(baseband.check_ims(sampled)['flow']), 6)
        self.assertRaises(ValueError, baseband.check_ims, sampled.replace('tx=grew', 'tx=123'))
        for place in ['IMSD pdn=up', 'IMSD stopped=1']:
            self.assertRaises(ValueError, baseband.check_ims, text.replace(place, row+place))
        self.assertRaises(ValueError, baseband.check_ims, sampled.replace(row, row*2))
        self.assertIn('registration=ok state=registered access=wwan', ims['queries'])
        for old, new in [('request=ims-v6', 'request=other'), ('voice=yes', 'voice=secret'),
                         ('pdn=up', 'pdn=up address=secret'), ('pdn=mux', 'pdn=qmap4'),
                         ('pdn=stopped', 'request=stop'), ('access=wwan', 'access=private')]:
            self.assertRaises(ValueError, baseband.check_ims, text.replace(old, new))

    def test_one_voice_call(self):
        text = ('\nBASEBAND snapshot=1\nVOICE idle=before\nVOICE dial=sent\nVOICE dial=accepted\n'
                'VOICE state=originating mode=lte\nVOICE state=active mode=gsm\nVOICE hangup=sent\n'
                'VOICE hangup=accepted\nVOICE idle=after\nBASEBAND complete=1 queries=9\n')
        self.assertEqual(baseband.check_voice(text)['radio'], 'gsm')
        with_end = text.replace('VOICE idle=before', 'VOICE notifications=enabled\nVOICE idle=before').replace(
            'VOICE idle=after', 'VOICE end=local\nVOICE idle=after')
        self.assertEqual(baseband.check_voice(with_end),
                         dict(active=True, radio='gsm', released=True, notifications='enabled', end='local'))
        ip = with_end.replace('originating mode=lte', 'originating mode=lte type=voice').replace(
            'active mode=gsm', 'active mode=lte type=ip')
        self.assertEqual(baseband.check_voice(ip)['type'], 'ip')
        self.assertRaises(ValueError, baseband.check_voice, ip.replace('type=ip', 'type=private'))
        self.assertRaises(ValueError, baseband.check_voice, ip.replace('state=active', 'state=alerting'))
        self.assertRaises(ValueError, baseband.check_voice, with_end.replace('end=local', 'end=private'))
        lost = text.replace('VOICE state=active mode=gsm\nVOICE hangup=sent\nVOICE hangup=accepted\n', '')
        with self.assertRaisesRegex(ValueError, 'ended before conversation'):
            baseband.check_voice(lost)
        for old, new in [('active', 'alerting'), ('idle=after', 'idle=before'),
                         ('dial=sent', 'dial=sent\nVOICE dial=sent'), ('mode=gsm', 'mode=gsm secret'),
                         ('hangup=accepted', 'rejected=other')]:
            self.assertRaises(ValueError, baseband.check_voice, text.replace(old, new))

    def test_outbound_destination(self):
        for value in ('', '10086', '112', '12345678901', '1300000000#', '13000000000\n'):
            self.assertRaises(ValueError, receiver.Dial, value)
        target = receiver.Dial('13000000000')
        online = b'\nBASEBAND online=accepted\n'
        self.assertFalse(target.pending(b''))
        self.assertFalse(target.pending(online+b'\nEarly return: failure\n'))
        self.assertTrue(target.pending(online))
        with patch('receiver.os.write', return_value=12) as write:
            target.write(1)
            write.assert_called_once_with(1, b'D13000000000')
        self.assertFalse(target.pending(online))

    def test_incoming_confirmation(self):
        record = b"""
VOICE notifications=enabled
VOICE idle=before
PHONE stage=bus
PHONE stage=manager
PHONE stage=account
PHONE stage=ui
PHONE stage=interface
PHONE stage=listen
"""
        self.assertFalse(baseband.check_incoming(record.decode()+'PHONE stage=no-offer\n')['offered'])
        offer = b'PHONE offer=0123456789abcdef\nVOICE state=incoming mode=lte type=ip\n'
        with tempfile.TemporaryDirectory() as d:
            pickup = receiver.Pickup(Path(d))
            (Path(d)/'answer-1111111111111111').mkdir()
            self.assertFalse(pickup.pending(record+offer))
            request = Path(d)/'answer-0123456789abcdef'
            request.mkdir()
            for stale in (record, record+offer*2, record+offer+b'VOICE idle=after\n',
                          record+offer+b'VOICE state=waiting mode=lte type=ip\n'):
                self.assertFalse(pickup.pending(stale))
            self.assertTrue(pickup.pending(record+offer))
            with patch('receiver.os.write', side_effect=[3, 6]) as write:
                pickup.write(1)
                write.assert_called_with(1, b'A'+bytes.fromhex('0123456789abcdef'))
                pickup.write(1)
                write.assert_called_with(1, bytes.fromhex('456789abcdef'))
            request.mkdir()
            self.assertFalse(pickup.pending(record+offer))
            request.rmdir()
            acoustic = receiver.Pickup(Path(d))
            (Path(d)/'defer-ui').mkdir()
            self.assertTrue(acoustic.pending(record))
            with patch('receiver.os.write', return_value=1) as write:
                acoustic.write(1)
                write.assert_called_once_with(1, b'W')
            self.assertFalse(acoustic.pending(record+offer))
            (Path(d)/'answer-acoustic-0123456789abcdef').mkdir()
            self.assertTrue(acoustic.pending(record+offer))
            self.assertEqual(acoustic.frame, b'P'+bytes.fromhex('0123456789abcdef'))
            repeat = receiver.Pickup(Path(d))
            (Path(d)/'answer-repeat-0123456789abcdef').mkdir()
            self.assertFalse(repeat.pending(record))
            self.assertTrue(repeat.pending(record+offer))
            self.assertEqual(repeat.frame, b'R'+bytes.fromhex('0123456789abcdef'))
            cues = receiver.Pickup(Path(d))
            (Path(d)/'answer-cues-0123456789abcdef').mkdir()
            self.assertFalse(cues.pending(record+offer+b'VOICE idle=after\n'))
            self.assertTrue(cues.pending(record+offer))
            self.assertEqual(cues.frame, b'C'+bytes.fromhex('0123456789abcdef'))
            conditional = receiver.Pickup(Path(d))
            deferred = record+b'PHONE stage=deferred\n'+offer
            request = Path(d)/'answer-acoustic-if-exited-0123456789abcdef'
            request.mkdir()
            self.assertFalse(conditional.pending(deferred))
            (Path(d)/'defer-ui').mkdir()
            self.assertTrue(conditional.pending(record))
            with patch('receiver.os.write', return_value=1):
                conditional.write(1)
            self.assertFalse(conditional.pending(record+offer))
            self.assertFalse(conditional.pending(deferred+b'VOICE idle=after\n'))
            self.assertFalse(conditional.pending(deferred.replace(b'01234567', b'00000000')))
            self.assertTrue(conditional.pending(deferred))
            self.assertFalse(request.exists())
            with patch('receiver.os.write', return_value=9) as write:
                conditional.write(1)
                write.assert_called_once_with(1, b'F'+bytes.fromhex('0123456789abcdef'))
            request.mkdir()
            self.assertFalse(conditional.pending(deferred))
        success = (record+offer).decode()+"""PHONE diagnostic=29
PHONE diagnostic=28
PHONE stage=pickup
PHONE stage=answer
VOICE answer=sent
VOICE answer=accepted
PHONE audio=duplex
VOICE state=active mode=lte type=ip
PHONE audio=closed
VOICE idle=after
"""
        self.assertTrue(baseband.check_incoming(success)['active'])
        self.assertTrue(baseband.check_incoming(success.replace('PHONE stage=pickup\n',''))['active'])
        measured = success.replace('PHONE audio=closed', 'PHONE meter=started\nPHONE stage=cue\n'
                                   'PHONE meter=both\nVOICE state=disconnecting mode=lte type=ip\nPHONE audio=closed')
        self.assertTrue(baseband.check_incoming(measured)['active'])
        stock = measured.replace('PHONE stage=answer', 'PHONE stage=ui-answer\nPHONE stage=answer')
        cue = baseband.check_incoming(stock.replace('meter=both', 'meter=cue'))
        self.assertTrue(cue['call_ui'] and cue['ring'] and cue['remote_pickup'] and cue['released'])
        self.assertFalse(cue['direct'])
        self.assertEqual(cue['meter'], 'cue')
        self.assertIsNone(cue['repeat'])
        def repeated(row):
            return row.replace('meter=started', 'meter=repeat').replace(
                'meter=both', 'stage=cue\nPHONE repeat=done early=1 speech=0 late=1')
        playback = stock.replace('meter=started','probe=playback').replace('meter=both','stage=cue')
        played = baseband.check_incoming(playback)
        self.assertTrue(played['playback_only'] and played['call_ui'] and played['ring'])
        self.assertIsNone(played['repeat'])
        self.assertIsNone(played['meter'])
        for invalid in ('PHONE stage=pickup\n','PHONE stage=ui-answer\n','PHONE stage=cue\n'):
            self.assertRaises(ValueError, baseband.check_incoming, playback.replace(invalid, '', 1))
        self.assertRaises(ValueError, baseband.check_incoming,
                          playback.replace('probe=playback','probe=playback\nPHONE meter=started'))
        comparison = repeated(stock)
        self.assertEqual(baseband.check_incoming(comparison)['repeat'], dict(
            early=True, speech=False, late=True))
        for invalid in ('PHONE stage=pickup\n', 'PHONE stage=cue\n', 'late=1', 'meter=repeat'):
            self.assertRaises(ValueError, baseband.check_incoming, comparison.replace(invalid, '', 1))
        self.assertRaises(ValueError, baseband.check_incoming, comparison.replace('late=1','late=2'))
        self.assertRaises(ValueError, baseband.check_incoming,
                          stock.replace('PHONE stage=answer', 'PHONE stage=direct-answer'))
        deferred = measured.replace('PHONE offer=', 'PHONE stage=deferred\nPHONE offer=')
        self.assertRaises(ValueError, baseband.check_incoming, deferred)
        deferred = deferred.replace('PHONE stage=answer', 'PHONE stage=ui-answer\nPHONE stage=answer')
        self.assertEqual(baseband.check_incoming(deferred)['meter'], 'both')
        fallback = deferred.replace('PHONE stage=answer', 'PHONE ui-exit=segv\nPHONE stage=direct-answer')
        self.assertFalse(baseband.check_incoming(fallback)['call_ui'])
        self.assertRaises(ValueError, baseband.check_incoming, repeated(fallback))
        self.assertRaises(ValueError, baseband.check_incoming, fallback.replace('PHONE ui-exit=segv\n', ''))
        self.assertRaises(ValueError, baseband.check_incoming, measured.replace('meter=both','meter=read'))
        for bad in ('PHONE diagnostic=28', 'PHONE stage=answer', 'VOICE answer=accepted', 'PHONE audio=closed'):
            self.assertRaises(ValueError, baseband.check_incoming, success.replace(bad+'\n', ''))

    def test_phone_call_evidence(self):
        text = """\nBASEBAND snapshot=1
VOICE notifications=enabled
VOICE idle=before
PHONE stage=bus
PHONE stage=manager
PHONE stage=account
PHONE stage=ui
PHONE stage=interface
PHONE stage=request
PHONE diagnostic=20
PHONE diagnostic=28
PHONE diagnostic=29
PHONE stage=create
VOICE dial=sent
VOICE dial=accepted
VOICE state=originating mode=lte type=ip
PHONE audio=duplex
VOICE state=alerting mode=lte type=ip
VOICE state=active mode=lte type=ip
PHONE stage=release
VOICE hangup=sent
VOICE hangup=accepted
PHONE audio=closed
VOICE end=local
VOICE idle=after
BASEBAND complete=1 queries=9\n"""
        self.assertTrue(baseband.check_phone(text)['handset_prepared'])
        for key in ('PHONE diagnostic=28', 'PHONE diagnostic=29', 'PHONE stage=create', 'PHONE stage=release', 'PHONE audio=closed',
                    'VOICE state=active mode=lte type=ip', 'PHONE audio=duplex'):
            self.assertRaises(ValueError, baseband.check_phone, text.replace(key+'\n', ''))
        for wrong in (text.replace('type=ip', 'type=voice'), text+'PHONE private=1\n',
                      text.replace('stage=account', 'stage=manager')):
            self.assertRaises(ValueError, baseband.check_phone, wrong)

    def test_mobile_radio(self):
        steps = ''.join(f'WLAN inserting={n}\nWLAN inserted={n}\n' for n in range(1, 8))
        text = self.data_report().replace('stage=data', 'stage=mobile').replace(
            'MODEM ready=', steps+'DRIVER group=wifi count=7 errno=0\nMODEM ready=')
        for flag in '10':
            text = text.replace('ipa=1 link_down='+flag, 'ipa=1 link_down='+flag+' wlfw=1 wlan_down=1')
        for marker, events in (
                ('begin', 'bus profile icd2 attached sim mce scan iap dialogs request create apn dial'),
                ('up dns=1 route=1', 'connected libconic settings browser-open properties browser-sample stop-request disconnect'),
                ('stopped link_down=1', 'disconnected deleted')):
            line = 'BASEBAND data='+marker+'\n'
            text = text.replace(line, line+''.join('MOBILE '+e+'\n' for e in events.split()))

        def check(report):
            return hardware.check_modem_report(report, 'mobile', 300, rf=True, **CURRENT)

        self.assertTrue(check(text)['mobile']['libconic'])
        for old, new in [('wlan_down=1 ms=0', 'wlan_down=0 ms=0'), ('wlfw=1 ', ''),
                         ('WLAN inserted=7', ''), ('WLAN inserting=2', 'WLAN inserting=3'),
                         ('group=wifi count=7', 'group=wifi count=6'), ('WLAN inserted=1', 'WIFI scan=1')]:
            self.assertRaises(ValueError, check, text.replace(old, new))

    def test_mobile_sequence(self):
        lines = ["BASEBAND data=begin",
                 *('MOBILE '+item for item in 'bus profile icd2 attached sim mce scan iap dialogs request sim-status create apn parameter dial'.split()),
                 "BASEBAND data=dpm", "BASEBAND data=up dns=1 route=1",
                 *('MOBILE '+item for item in 'connected libconic settings browser-open properties browser-sample stop-request disconnect'.split()),
                 "BASEBAND data=stopped link_down=1", "MOBILE disconnected", "MOBILE deleted"]
        text = '\n'+'\n'.join(lines)+'\n'
        self.assertTrue(baseband.check_mobile(text)['libconic'])
        self.assertTrue(baseband.check_mobile(text+'MOBILE bars=5\n')['libconic'])
        self.assertRaises(ValueError, baseband.check_mobile, text+'MOBILE bars=6\n')
        radio = 'MOBILE domain=3gpp lte=no ims=yes gsm=power-save\nMOBILE preference=cs-only\n'
        self.assertTrue(baseband.check_mobile(text+radio)['libconic'])
        self.assertRaises(ValueError, baseband.check_mobile, text+radio+radio)
        self.assertRaises(ValueError, baseband.check_mobile, text+radio.replace('3gpp', 'raw'))
        live = text
        for item in ('settings', 'browser-open', 'browser-sample', 'properties'):
            live = live.replace('MOBILE '+item+'\n', '')
        self.assertRaises(ValueError, baseband.check_mobile, live)
        self.assertRaises(ValueError, baseband.check_mobile, text, interactive=True)
        self.assertFalse(baseband.check_mobile(live, interactive=True)['browser_requested'])
        manual = live.replace('MOBILE stop-request\n', 'CONTACT count=1 ready=1\n')
        self.assertTrue(baseband.check_mobile(manual, interactive=True)['disconnected'])
        self.assertRaises(ValueError, baseband.check_mobile, '\nCONTACT count=1 ready=1\n'+manual, interactive=True)
        self.assertRaises(ValueError, baseband.check_mobile, manual.replace('MOBILE disconnect\n', ''), interactive=True)
        for line in lines:
            if line not in ('MOBILE sim-status', 'MOBILE parameter'):
                self.assertRaises(ValueError, baseband.check_mobile, text.replace(line+'\n', ''))
        for extra in ('fault=143', 'libconic', 'dial', 'unknown', 'mce', 'iap'):
            self.assertRaises(ValueError, baseband.check_mobile, text+'MOBILE '+extra+'\n')
        self.assertRaises(ValueError, baseband.check_mobile, text+'MOBILE properties\n')
        wrong = text.replace('MOBILE dial\nBASEBAND data=dpm', 'BASEBAND data=dpm\nMOBILE dial')
        self.assertRaises(ValueError, baseband.check_mobile, wrong)

    def test_mobile_desktop(self):
        import receiver
        meta, profile = fixture('mobile')
        for seconds in (420, 601, 1800):
            hw = meta['hardware'] | dict(seconds=seconds)
            desktop = meta | dict(hardware=hw)
            paired_boot.check_target(profile, desktop, panel=True)
            sender = receiver.Sender(desktop, b'x', 1, host_mode='wcn-mobile')
            proof = sender.ready.removesuffix(b'MOBILE_DESK ready=1\n')
            self.assertTrue(sender.pending(sender.ready))
            self.assertFalse(sender.pending(proof))
            self.assertFalse(sender.pending(sender.ready+b'MOBILE_DESK ready=1\n'))
            self.assertFalse(receiver.Sender(meta, b'x', 1, host_mode='wcn-mobile').pending(sender.ready))
        for seconds in (299, 301, 419, 1801, 420.0, True):
            self.assertRaises(ValueError, wcn739.stage, meta['hardware'] | dict(seconds=seconds))
        for stage in ('online', 'baseband', 'data'):
            self.assertFalse(wcn739.duration(stage, 420))
        self.assertFalse(wcn739.duration('mobile', 420, web=True))
        self.assertFalse(wcn739.duration('mobile', 420, interactive=True))

    def test_mobile_profile(self):
        meta, profile = fixture('mobile')
        paired_boot.check_target(profile, meta, panel=True)
        self.assertIsNone(paired_boot.check_preflight(profile, meta, None))
        for stage in ('data', 'online', 'baseband', 'station'):
            self.assertRaises(ValueError, paired_boot.check_target, profile | dict(wcn739=stage), meta, panel=True)

    def test_direct_online_role(self):
        meta, profile = fixture('online')
        paired_boot.check_target(profile, meta, panel=True)
        self.assertIsNone(paired_boot.check_preflight(profile, meta, None))
        self.assertRaises(ValueError, paired_boot.check_preflight, profile, meta, Path('unexpected'))
        for change in (dict(wcn739='activation'), dict(preflight_sha256='a'*64), dict(wifi_calibration_readonly=False)):
            self.assertRaises(ValueError, paired_boot.check_target, profile | change, meta, panel=True)
        for stage in ('activation', 'modem', 'baseband'):
            other, old = fixture(stage)
            self.assertRaises(ValueError, paired_boot.check_preflight, old, other, None)
        report = hardware.check_modem_report(self.online, 'online', 300, rf=True, **CURRENT)['baseband']
        self.assertEqual(report['primary']['gw_primary'], 'first')
        self.assertEqual(report['online'], 'accepted')
        self.assertRaises(ValueError, hardware.check_modem_report, self.online, 'activation', 300, rf=True, **CURRENT)
        for old, new in [('primary=ok cards=ready', 'primary=ok cards=initializing'),
                         ('online=accepted', 'online=accepted\nBASEBAND online=accepted'),
                         ('restricted=unknown', 'restricted=yes'), ('mode=shutting-down', 'mode=online')]:
            self.assertRaises(ValueError, hardware.check_modem_report, self.online.replace(old, new),
                              'online', 300, rf=True, **CURRENT)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out/'report.txt').write_text(self.online)
            (out/'timeline.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in self.online_rows))
            verify.check_timeline(out, meta['hardware'])

    def test_radio_samples(self):
        flags = dict(activation=True, rf=True, **CURRENT)
        result = baseband.observation(self.active, **flags)
        self.assertEqual(result['queries'], 9)
        self.assertEqual(result['dms_before']['reason'], 'host-image,pri-version')
        self.assertEqual(result['dms']['mode'], 'online')
        self.assertEqual(result['dms_late']['restricted'], 'no')
        self.assertEqual(result['nas_before']['state'], 'unregistered')
        self.assertEqual(result['nas_late']['state'], 'unregistered')
        for old, new in [('mode=offline', 'mode=online'), ('reason=unknown', 'reason=123'),
                         ('host-image,pri-version', 'host-image,host-image'),
                         ('dms_late=', 'dms='), ('nas_late=', 'nas='), ('queries=9', 'queries=8')]:
            self.assertRaises(ValueError, baseband.observation, self.active.replace(old, new), **flags)
        self.assertRaises(ValueError, baseband.observation, self.active, activation=True, **CURRENT)
        for stage in ('modem', 'baseband', 'preflight', 'station'):
            self.assertRaises(ValueError, wcn739.stage, stage_meta(stage)['hardware'] | dict(baseband_rf=True))

    def test_actual_status_and_monitor(self):
        hw = hardware.check_modem_report(self.text, 'baseband', 300, **CURRENT)
        self.assertEqual(hw['modem_observed_ms'], 260000)
        result = hw['baseband']
        self.assertEqual(result['endpoints']['wds'], ['2/1'])
        self.assertEqual(result['uim']['cards'], ['ready', 'absent'])
        self.assertEqual(result['nas']['radio'], 'lte')
        self.assertEqual(result['nas']['cmcc'], 'matched')
        self.assertEqual(result['registration']['state'], 'registered')
        self.assertEqual(result['services']['voice'], 'unavailable')
        self.assertEqual(result['queries'], 4)
        ordinary = self.text.replace('stage=baseband', 'stage=modem')
        self.assertRaises(ValueError, hardware.check_modem_report, ordinary, 'modem', 300)
        for bad in ('CONTACT count=1', 'WLAN permit=1', 'BASEBAND extra=1', 'WIFI scan=ready',
                    'MODEM started=1', 'Early return: stop', 'RADIO_LOG event=kernel ms=5'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                hardware.check_modem_report(self.text+bad+'\n', 'baseband', 300, **CURRENT)

    def test_network_match_needs_registration_and_cannot_contain_identifiers(self):
        possible = self.text.replace('cmcc=matched', 'cmcc=possible')
        self.assertEqual(baseband.observation(possible, **CURRENT)['nas']['cmcc'], 'possible')
        old = self.text.replace(' cmcc=matched', '')
        self.assertNotIn('cmcc', baseband.observation(old, **CURRENT)['nas'])
        legacy = self.text.replace(' causes=1 gw=1', '').replace(' gw_primary=none gw_secondary=none', '')
        self.assertRaises(ValueError, baseband.observation, legacy)
        for bad in ('cmcc=46000', 'cmcc=other', 'cmcc=matched cmcc=possible', 'operator=name'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                baseband.observation(self.text.replace('cmcc=matched', bad), **CURRENT)
        for state in ('denied', 'unknown', 'searching', 'unregistered'):
            with self.subTest(state=state), self.assertRaises(ValueError):
                baseband.observation(self.text.replace('nas=ok state=registered', 'nas=ok state='+state),
                                     **CURRENT)

    def test_no_claim_for_unknown_or_missing_service(self):
        text = self.text.replace('endpoint=imsa versions=1/0', 'endpoint=imsa versions=missing')
        self.assertRaises(ValueError, baseband.observation, text, **CURRENT)
        text = '\n'.join(line.partition('=')[0]+'=missing' if line.startswith(
            ('BASEBAND registration=', 'BASEBAND services=')) else line for line in text.split('\n'))
        text = text.replace('queries=4', 'queries=2')
        result = baseband.observation(text, **CURRENT)
        self.assertEqual(result['registration'], dict(result='missing'))
        self.assertFalse(result['endpoints']['imsa'])
        text = text.replace('versions=missing', 'versions=1/0,1/0').replace('=missing', '=unselected')
        self.assertEqual(baseband.observation(text, **CURRENT)['services'], dict(result='unselected'))
        self.assertRaises(ValueError, baseband.observation, text.replace('1/0,1/0', '1/0,1/1'), **CURRENT)

    def test_rejects_missing_or_unredacted_evidence(self):
        for line in self.text.splitlines():
            if line.startswith('BASEBAND '):
                for bad in ('', line+'\n'+line, line+' private'):
                    with self.subTest(line=line, bad=bad), self.assertRaises(ValueError):
                        baseband.observation(self.text.replace(line, bad), **CURRENT)
        for old, bad in [('1/0', '256/0'), ('1/0', '1/16777216'), ('1/0', '1/00'),
                         ('endpoint=wms', 'endpoint=wds'), ('queries=4', 'queries=3'),
                         ('cards=ready', 'cards=pin'), ('radio=lte', 'radio=online'),
                         ('voice=unavailable', 'voice=yes'), ('link_down=1', 'link_down=0'),
                         ('MODEM awaiting=host', 'MODEM confirm=volume-keys'),
                         ('MODEM start_errno=0', 'MODEM start_errno=1')]:
            self.assertIn(old, self.text)
            with self.subTest(old=old, bad=bad), self.assertRaises(ValueError):
                hardware.check_modem_report(self.text.replace(old, bad), 'baseband', 300, **CURRENT)

    def test_live_prefixes(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out/'report.txt').write_text(self.text)
            def check(rows):
                (out/'timeline.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in rows))
                return verify.check_timeline(out, stage_meta('baseband')['hardware'])
            self.assertEqual(len(check(self.rows)), len(self.rows))
            for drops in ({72100,73300}, {172100,173000}, {272100}, {46800}, {52000}):
                with self.subTest(drops=drops), self.assertRaises(ValueError):
                    check([r for r in self.rows if r['ms'] not in drops])

    def test_separate_one_use_role_and_preflight(self):
        self.assertIn('baseband', wcn739.WITH_PREFLIGHT)
        self.assertNotIn('baseband', wcn739.FIRMWARE)
        self.assertNotIn('baseband', wcn739.DIRECT)
        pre, prior = fixture('preflight')
        meta, profile = fixture('baseband')
        paired_boot.check_target(profile, meta, panel=True)
        for change in (dict(wcn739='modem'), dict(wcn_web=True), dict(wifi_calibration_readonly=False),
                       dict(preflight_sha256=meta['sha256']), dict(wcn_driver_sha256='f'*64)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                paired_boot.check_target(profile | change, meta, panel=True)
        self.assertRaises(ValueError, paired_boot.check_preflight, profile, meta, None)
        receipt = ('BOOT\nWCN739 settings=1\nGLES swaps=10 errors=0\nOWNER Swipe pid=3\n'
                   'END status=0 updates=10 touch=0 swipes=0 cancelled=0 errors=0\n')
        result = dict(kernel_errors=0, radio_reports=2, hardware=dict(modem_check='preflight', modem_powered=False))
        with tempfile.TemporaryDirectory() as tmp, patch.object(verify, 'check_build', return_value=pre), \
                patch.object(verify, 'check_panel', return_value=result), patch.object(verify, 'check_paired_return'), \
                patch.object(hardware, 'require_active'), patch.object(paired_boot.time, 'time', return_value=4000):
            folder = Path(tmp)
            status = folder/'status'
            status.mkdir()
            (folder/'wcn-preflight-requested').write_text(pre['sha256']+'\n')
            (folder/'profile.json').write_text(json.dumps(prior))
            def check(text=receipt, when=3400):
                (status/'request.json').write_text(json.dumps(dict(host_utc=when)))
                (status/'report.txt').write_text(text)
                return paired_boot.check_preflight(profile, meta, folder)
            spent = check()
            self.assertEqual(spent, status/'power-requested')
            for invalid in (receipt+'CONTACT count=1\n', receipt.replace('touch=0', 'touch=1'),
                            receipt.replace('Swipe', 'other'), receipt.replace('settings=1', 'settings=0')):
                self.assertRaises(ValueError, check, invalid)
            for when in (399, 4001):
                self.assertRaises(ValueError, check, when=when)
            spent.touch()
            self.assertRaises(ValueError, check)

    def test_client_root_is_child_only_and_precedes_the_credentials(self):
        # Compile the actual fork branch with Linux bindings replaced by probes.
        # No system call here can change the host process root or credentials.
        src = (SRC/'baseband/mobile.rs').read_text()
        start = src.index('    fn spawn_app(')
        spawn = src[start:src.index('    #[cfg(all(phone, not(all(daily, pr13_overlay))))]', start)]
        calls = r'''
use std::{ffi::{c_char, CStr}, ptr::null};
fn mode() -> String { std::env::args().nth(1).unwrap() }
fn fork() -> i32 { if mode() == "parent" { 23 } else { 0 } }
#[cfg(all(daily, pr13_overlay))]
fn chroot(path: *const c_char) -> i32 {
    assert_eq!(unsafe { CStr::from_ptr(path) }, c"/proc/1/root");
    print!("root ");
    i32::from(mode() == "root")
}
#[cfg(all(daily, pr13_overlay))]
fn chdir(path: *const c_char) -> i32 {
    assert_eq!(unsafe { CStr::from_ptr(path) }, c"/");
    print!("cwd ");
    i32::from(mode() == "cwd")
}
fn open(path: *const c_char, flags: i32) -> i32 {
    assert_eq!(unsafe { CStr::from_ptr(path) }, c"/dev/null");
    assert_eq!(flags, 2);
    9
}
fn dup2(src: i32, dst: i32) -> i32 { print!("{src}>{dst} "); 0 }
fn setgroups(n: usize, groups: *const u32) -> i32 { assert!(n == 0 && groups.is_null()); print!("clear "); 0 }
fn setgid(gid: u32) -> i32 { print!("gid={gid} "); 0 }
fn setuid(uid: u32) -> i32 { print!("uid={uid} "); 0 }
#[cfg(not(all(daily, pr13_overlay)))]
fn sched_getaffinity(_: i32, _: usize, mask: &mut u64) -> i32 { *mask = 6; 0 }
#[cfg(not(all(daily, pr13_overlay)))]
fn sched_setaffinity(_: i32, _: usize, mask: &u64) -> i32 { assert_eq!(*mask, 2); 0 }
unsafe fn execve(path: *const c_char, _: *const *const c_char, _: *const *const c_char) {
    println!("{}", unsafe { CStr::from_ptr(path) }.to_str().unwrap());
    std::process::exit(0)
}
fn _exit(code: i32) -> ! { println!("exit={code}"); std::process::exit(0) }
fn main() { println!("pid={}", spawn_app(7, mode() == "ui", mode() == "voice")); }
'''
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'spawn'
            for switches in ((), ('daily',), ('pr13_overlay',), ('daily', 'pr13_overlay')):
                flags = [part for name in ('inbound', *switches) for part in ('--cfg', name)]
                subprocess.run([toolchain.rustc(), '--edition=2024', '-Dwarnings', *flags, '-', '-o', exe],
                               check=True, input=calls+spawn, text=True)
                def observed(mode):
                    return subprocess.check_output([exe, mode], text=True).strip()

                self.assertEqual(observed('parent'), 'pid=23')
                prefix = ''
                if len(switches) == 2:
                    self.assertEqual(observed('root'), 'root exit=93')
                    self.assertEqual(observed('cwd'), 'root cwd exit=93')
                    prefix = 'root cwd '
                    # Daily OverlayFS ignores ui=true; applauncherd owns CallUi.
                    self.assertEqual(observed('ui'), prefix+'7>0 9>1 9>2 clear gid=1000 uid=1000 /bin/mobile')
                else:
                    self.assertEqual(observed('ui'), prefix+'9>0 9>1 9>2 clear gid=6086 uid=1000 /usr/bin/call-ui')
                for mode, path in (('voice', 'telephony'), ('data', 'mobile')):
                    self.assertEqual(observed(mode), prefix+'7>0 9>1 9>2 clear gid=1000 uid=1000 /bin/'+path)

    def test_linux_socket_abi(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'observer'
            lib = toolchain.rust_library(Path(tmp), 'baseband', target=None)
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', SRC/'tests/baseband_abi.c',
                            lib, '-o', exe], check=True)
            for case, reason in [('short', 'send'), ('family', 'address'), ('address', 'address'),
                                 ('oversize', 'size'), ('receive', 'receive'), ('revoke', 'guard')]:
                with self.subTest(case=case):
                    events = subprocess.check_output([exe, case], text=True)
                    self.assertEqual(events.count('BASEBAND failed='), 1)
                    self.assertTrue(events.endswith('BASEBAND failed='+reason+'\n'))
                    self.assertEqual(events.count('rejected cause=device-not-ready'), 4 if case == 'revoke' else 0)
                    self.assertEqual('BASEBAND stable=1\n' in events, case == 'revoke')

    def test_local_cellular_request_after_wlan_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'observer'
            lib = toolchain.rust_library(Path(tmp), 'baseband', target=None, resident=True)
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-DLOCAL_REQUEST',
                            SRC/'tests/baseband_abi.c', lib, '-o', exe], check=True)
            for case in ('waiting', 'revoke'):
                events = subprocess.check_output([exe, case], text=True)
                self.assertEqual(events.count('BASEBAND listing='), int(case == 'revoke'))
                self.assertTrue(events.endswith('BASEBAND failed=guard\n'))
                self.assertNotIn('BASEBAND stable=1', events)

    def test_real_caller_and_permit(self):
        for mode, conflict in (('WCN739_BASEBAND', 'WCN739_ACTIVATION'), ('WCN739_ACTIVATION', 'WCN739_BASEBAND'),
                               ('WCN739_ONLINE', 'WCN739_ACTIVATION')):
            with self.subTest(mode=mode):
                self.check_caller(mode, conflict)

    def check_caller(self, mode, other):
        flags = ['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-DFAJITA_LINUX_739=1',
                 '-DWITH_RETAIL_UI=1', '-DWITH_MCOMPOSITOR=1', f'-D{mode}=1', '-DUI_SECONDS=300']
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'service'
            for name in ('events', 'host_power', 'modem'):
                subprocess.run([*flags, SRC/f'tests/{name}.c', '-o', exe], check=True)
                if name == 'host_power':
                    for case in ('normal', 'hot', 'offline', 'crash', 'lost', 'wlan', 'contact', 'driver'):
                        subprocess.run([exe, case], check=True)
                else:
                    subprocess.run([exe], capture_output=True, check=True)
            for case in ('allow', 'absent', 'untrusted', 'link', 'late', 'busy'):
                subprocess.run([exe], env=dict(os.environ, HOST_TEST=case), check=True)
            for conflict in (other, 'WCN739_MODEM', 'WCN739_PREFLIGHT', 'WCN739_SERVICES', 'WCN739_DRIVER',
                             'WITH_WIFI', 'WITH_USB_NET', 'WITH_ROM', 'WITH_RESIDENT', 'UI_CHECK'):
                with self.subTest(conflict=conflict):
                    run = subprocess.run([*flags, '-D'+conflict+'=1', '-fsyntax-only', SRC/'tests/events.c'],
                                         capture_output=True)
                    self.assertNotEqual(run.returncode, 0)
