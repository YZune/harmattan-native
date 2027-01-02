"""Offline PR1.3 inventory. Use tiny synthetic filesystems and no private inputs."""
import csv
import json
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import audit_pr13 as audit
from core.pr13 import action_routes, exclusions, local_actions as local, media_actions as media, session_services


def file(data=b'a', mode=0o644):
    return audit.File(stat.S_IFREG | mode, len(data), audit.sha(data))


def link(target):
    return audit.File(stat.S_IFLNK | 0o777, len(target), audit.sha(target.encode()), target)


def read_rows(directory, name):
    with (directory/(name+'.tsv')).open() as stream:
        return list(csv.DictReader(stream, delimiter='\t'))


class OverlaySnapshots(unittest.TestCase):
    def setUp(self):
        self.names = sorted(p[len('etc/init/'):-len('.conf')] for p in audit.review_queues()
                            if p not in exclusions.whiteout_paths())
        self.rows = [name+' stop/waiting' for name in self.names]

    @staticmethod
    def block(rows, phase='before', rc=0):
        return (f'UP control={phase} rc={rc}\n'+''.join(row+'\n' for row in rows)+
                f'UP end={phase}\n')

    def test_exact_lists_preserve_diagnostics_without_claiming_success(self):
        self.assertEqual({'etc/init/'+name+'.conf' for name in self.names},
                         audit.review_queues().keys()-exclusions.EXCLUDED_JOBS.keys())
        self.assertIn('dbus', self.names)
        self.assertIn('xsession/dbus', self.names)
        self.assertNotIn('bme', self.names)
        current = dict.fromkeys(self.names, 'stop/waiting')
        current.update({'dbus': 'start/running, process 12',
                        'xsession/dbus': 'start/running, process 14\n\tpost-start process 15',
                        'xsession/group-networks': 'start/post-start, (post-start) process 20',
                        'xsession/group-nw-apps': 'start/running'})
        report = ('unrelated output\n'+self.block(self.rows)+self.block([], 'level')+
                  self.block(['ohmd start/running, process 19'], 'ohm')+
                  self.block([f'{n} {s}' for n, s in reversed(current.items())], 'missing')+
                  self.block(self.rows, 'missing', 86)+self.block(self.rows, 'stalled')+
                  'UP shutdown=failed\n')
        actual = audit.overlay_job_snapshots(report)
        self.assertEqual([(s.phase, s.rc) for s in actual],
                         [('before', 0), ('missing', 0), ('missing', 86), ('stalled', 0)])
        self.assertEqual(actual[1].jobs, current)
        self.assertEqual(actual[0].jobs, dict.fromkeys(self.names, 'stop/waiting'))
        self.assertEqual(actual[2].jobs, actual[0].jobs)
        # A diagnostic may be the only available snapshot. No phase ordering
        # or active-service requirement belongs to this inventory check.
        self.assertEqual(audit.overlay_job_snapshots(self.block(self.rows, 'missing', 86)), [actual[2]])

    def test_reject_missing_duplicate_masked_extra_and_partial_rows(self):
        good = self.block(self.rows)
        for rows, reason in (
                ([], 'incomplete'), (self.rows[:-1], 'incomplete'),
                (self.rows+[self.rows[0]], 'duplicate'),
                (self.rows[:-1]+[self.rows[0]], 'duplicate'),
                (self.rows+['foreign stop/waiting'], 'unexpected'),
                (self.rows[:-1]+['bme stop/waiting'], 'unexpected'),
                (self.rows[:-1]+[self.names[-1]+' start/runn'], 'job row'),
                (self.rows[:-1]+[self.names[-1]+' start/running, process '], 'job row'),
                (self.rows[:-1]+[self.names[-1]+' start/running, process 0'], 'job row'),
                (self.rows+['\tpost-start process 14'], 'child process'),
                (['\tpost-start process 14']+self.rows, 'child process')):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                audit.overlay_job_snapshots(good+self.block(rows, 'missing')+good)

    def test_reject_absent_foreign_nested_or_unterminated_snapshots(self):
        ok = self.block(self.rows, 'session')
        for bad in ('', 'unrelated output\n', self.block([], 'stop'), self.block(self.rows, 'foreign'),
                    ok+self.block(self.rows, 'player'), ok+'UP end=session\n',
                    ok+ok.removesuffix('UP end=session\n'), ok+ok[:-1], ok.replace('\nUP end=', 'UP end='),
                    ok.replace('UP end=session', 'UP end=final'), ok.replace('rc=0', 'rc=256'),
                    ok.replace('rc=0', 'rc=0 extra'), ok.replace('UP end=session', ok+'UP end=session')):
            with self.subTest(length=len(bad)), self.assertRaises(ValueError):
                audit.overlay_job_snapshots(bad)

    def test_snapshot_inventory_follows_the_registration_and_masks(self):
        jobs = audit.review_queues() | {'etc/init/new.conf': 'session'}
        with patch.object(audit, 'review_queues', return_value=jobs):
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                audit.overlay_job_snapshots(self.block(self.rows))
            snapshot, = audit.overlay_job_snapshots(self.block(self.rows+['new stop/waiting']))
            self.assertIn('new', snapshot.jobs)
        duplicate = sorted(exclusions.whiteout_paths()+[next(iter(exclusions.EXCLUDED_JOBS))])
        for masks in ([], duplicate):
            with patch.object(exclusions, 'whiteout_paths', return_value=masks), \
                    self.assertRaisesRegex(ValueError, 'job whiteouts'):
                audit.overlay_job_snapshots(self.block(self.rows))


class OverlayFixture:
    """Offline process and consumer joins with made-up namespace IDs."""

    def __init__(self):
        import bluetooth739
        import feedback
        import message_bus
        import upstart as u
        from core.pr13 import audio, first_use

        services = u.AUDIO_JOBS | u.FEEDBACK | u.NETWORK_JOBS
        pid = {n: i for i, n in enumerate(services, 100)}
        self.owners = {n: (i+900, i) for n, i in pid.items()}
        names = sorted(p[len('etc/init/'):-len('.conf')] for p in audit.review_queues()
                       if p not in exclusions.whiteout_paths())
        # Init's outer PID intentionally coincides with a different inner PID.
        data = ['synthetic\n']

        def emit(*lines):
            data.extend(line+'\n' for line in lines)

        def proc(role, path, module, inner, uid=1000, gid=None):
            emit(f'PROCESS {role} {path} pid={inner} QtGui=0 {module}=1 emulation=0',
                 f'OWNER {role} pid={inner} uid={uid} gid={uid if gid is None else gid}')

        def control(phase, *out):
            data.append(OverlaySnapshots.block(out, phase))

        def snapshot(phase, jobs=(), extra=(), groups=()):
            emit(f'UP init={phase} outer=101 inner=1 parent=1')
            states = dict.fromkeys(names, 'stop/waiting')
            if phase != 'stopped':
                for group in ('group-console', 'group-system', 'aegis', 'aegis-session', 'timeconfig'):
                    states[group] = 'start/running'
                if phase != 'before':
                    states['group-dbus'] = states['sysconfig-middle'] = 'start/running'
                if phase in ('devices', 'session', 'final'):
                    states['group-mce'] = states['sysconfig-late'] = 'start/running'
            for job in jobs:
                outer, inner = self.owners[job]
                emit(f'UP owner={phase} job={job} outer={outer} inner={inner} parent=101')
                states[job] = f'start/running, process {inner}'
            states.update({k: f'start/running, process {p}' for k, p in extra})
            states.update(dict.fromkeys(groups, 'start/running'))
            control(phase, *(n+' '+s for n, s in states.items()))

        def reply(label, result):
            emit('[OK] '+label+' rc=0', str(result))

        modules = audit._overlay_modules()
        ids = {'SystemBus': (30007, 30015), 'StartupFifo': (0,), 'SoundServer': (1002,)}
        proc('Upstart', '/run/pr13/merged/sbin/init', 'libnih.so.1', 101, 0)
        proc('UpstartBus', '/run/pr13/merged/sbin/init', 'libnih-dbus.so.1', 101, 0)
        snapshot('before')
        control('level')
        snapshot('system', ['dbus', 'gconfd'])
        emit('BUS_SOCKET SystemBus /var/run/dbus/system_bus_socket mode=140777 uid=0 gid=0 peer=100 peer_uid=0 peer_gid=0')
        control('request')
        snapshot('buses', ['dbus', 'gconfd', 'xsession/dbus'])
        emit('BUS_SOCKET SessionBus /tmp/bus mode=140777 uid=1000 gid=1000 peer=102 peer_uid=1000 peer_gid=1000',
             'SESSION published=102 address=1', 'SESSION_BUS=PASS')
        emit(*(f'module /modules/{module}.ko loaded' for module in bluetooth739.extra(False)))
        control('panel')
        snapshot('x', list(pid)[:4])
        control('mode')
        snapshot('dsme', list(pid)[:5])
        emit('DSME peer=104 uid=1000 gid=1000', 'Heartbeat pid=104')
        control('samples')
        snapshot('devices', list(pid)[:11])
        reply('OHM owner', pid['ohmd'])
        control('ohm', 'ohmd start/running, process '+str(pid['ohmd']))
        control('desktop')
        emit('OHM peer=106 uid=1000 gid=1000', 'OHM forwarded=1')
        for name, (role, path) in services.items():
            proc(role, u.OVERLAY_EARLY.get(role, path), modules[role], pid[name], *ids.get(role, ()))
        for role, job, module in (
                ('Swipe', 'xsession/mcompositor', 'libnokiaswipeextension.so'),
                ('XInput', 'xomap', 'mtev.so'), ('KeyboardRaster', 'xsession/meego-im-uiserver', 'libfajita-raster.so'),
                ('StreamRestore', 'pulseaudio', 'module-stream-restore.so'),
                ('AudioRouting', 'mce', 'libaudiorouting.so'), ('CellularNetwork', 'csd', 'libcsd-csnet.so'),
                ('OfflineRadio', 'mce', 'libradiostates.so'), ('LockAngle', u.DEVLOCK, 'libfajita-lock-orientation.so'),
                ('InternetPolicy', u.ICD, 'libicd_policy_one.so'), ('InternetNetwork', u.ICD, 'libicd_network_wlan.so')):
            proc(role, services[job][1], module, pid[job], 1002 if job == 'pulseaudio' else 1000)
        for job, channels in zip(u.GRAPHICS, (3, 2, 0, 1)):
            emit(f'DESK job={job} pid={pid[job]} group=ui channels={channels}')
        proc('Startup', '/usr/bin/MProgressIndicator', 'libGLESv2.so', 211)
        emit('DESK job=xsession/mprogressindicator pid=211 group=default channels=2',
             f'FIFO reader={pid[u.FIFO]} pipe=1', 'DESK player outer=1211 inner=211 parent=101')
        control('player', 'xsession/mprogressindicator start/running, process 211')
        emit(f"X pid=103 Home pid={pid['xsession/mthome']} bridge pid=401",
             f"WM start={pid['xsession/mcompositor']} renderer=402 hub=403", f'System UI pid={pid[u.SYSUI]}')
        reply('PR1.3 timed owner', pid[u.TIMED])
        hal = 'sim=109 ssc=110 phone=110 mce=105 csnet=0 status=ModemNotReady modem=Starting power=None phonet=None radios=1'
        reply('Offline session', 'HAL phase=session '+hal)
        reply('Lock plugin', 'HAL plugin=LockUIPlugin interface=1 bound=1')
        shared = [('xsession', 210), ('xsession/usetimed', 214)]
        snapshot('session', [n for n in pid if n not in u.NETWORK_JOBS and n != first_use.FEED],
                 [*shared, (u.PLAYER, 211), (u.LOAD, 212)])
        reply('DeviceLock owner', pid[u.DEVLOCK])
        reply('CellUI owner', pid[u.CELL])
        reply('PR1.3 bus owners', 'BUSES distinct=1')
        by_role = {role: pid[name] for name, (role, _) in services.items()}
        system = message_bus.ROUTES['system'] | feedback.ROUTES | {audio.TONES: 'ToneGenerator'}
        for side, routes in (('system', system), ('session', message_bus.ROUTES['session'])):
            for name, role in routes.items():
                if role in by_role:
                    emit(f'BUS {side} {name} pid={by_role[role]} other=0')
        emit('XSESSION ready=1 mute=1 imports=0 recover=1 text=7 media=2', 'MODE desktop=ready', 'EXIT bridge=0')
        reply('Offline final', 'HAL phase=final '+hal)
        reply('Networks final', f'NETWORK phase=final bluetooth={pid[u.BLUETOOTH]} adapters=0 powered=0 '
              f'icd={pid[u.ICD]} names=4 other=0 active=0 wlancond=0 context=disconnected')
        emit('SETUP marker=0', 'SETUP boot-complete=1', 'SETUP boot desktop=1 tutorial=1 cherry=0 operator=0 launcher=-')
        proc('Dialogs', '/usr/bin/applauncherd.bin', '/usr/bin/conndlgs', 301)
        proc('Sync', '/usr/bin/msyncd', 'libQtCore.so.4', 302)
        proc('Mission', '/usr/lib/telepathy/mission-control-5', 'libmissioncontrol-server', 303)
        proc('Invoker', '/usr/bin/invoker', u.OVERLAY_FIFO_LIBC, 304)
        for p in (305, 306):
            proc('MissionLauncher', '/usr/bin/mission-control', 'libdbus-1.so', p)
        emit('[OK] First use rc=0')
        clients = {'com.nokia.icd_ui': 301, 'com.nokia.conndlgs.launch': 301, 'com.meego.msyncd': 302,
                   'org.freedesktop.Telepathy.AccountManager': 303, 'org.freedesktop.Telepathy.MissionControl5': 303,
                   'com.nokia.FeedEngine': pid[first_use.FEED]}
        for name in (*first_use.SESSION_NAMES, 'com.nokia.FeedEngine', 'com.nokia.icd_ui'):
            if name != 'org.freedesktop.Telepathy.ChannelDispatcher':
                emit(f'SETUP bus={name} pid={clients.get(name, 0)} other=0')
        snapshot('final', services, [*shared, ('xsession/msyncd', 302), ('xsession/conndlgs', 304),
                                     ('xsession/mission-control', 306)],
                 'group-dbus group-dsme group-hal group-x group-mce xsession/group-desktop xsession/group-networks '
                 'xsession/group-nw-apps xsession/base-boot-done xsession/init-done'.split())
        control('stop', 'xomap stop/waiting')
        control('shutdown')
        control('power')
        snapshot('stopped')
        emit('SESSION cleared=1', 'VIEWER_EXIT=finished', 'END status=0 updates=9 touch=0 swipes=0 cancelled=0 errors=0')
        self.report = ''.join(data)

    @staticmethod
    def change_job(text, phase, job, value):
        head, start, rest = text.partition(f'UP control={phase} rc=0\n')
        block, end, tail = rest.partition(f'UP end={phase}\n')
        old, = [line for line in block.splitlines() if line.startswith(job+' ')]
        if old == job+' '+value:
            raise AssertionError('job state did not change '+job)
        return head+start+block.replace(old+'\n', job+' '+value+'\n')+end+tail

    @staticmethod
    def process(role, path, pid, library):
        return (f'PROCESS {role} {path} pid={pid} QtGui=0 {library}=1 emulation=0\n'
                f'OWNER {role} pid={pid} uid=1000 gid=1000\n')

    def standby_call(self):
        return (self.process('StandbyCall', '/usr/bin/applauncherd.bin', 309, '/usr/bin/call-ui') +
                self.process('StandbyBooster', '/usr/bin/applauncherd.bin', 309,
                             '/usr/lib/applauncherd/libmbooster.so'))

    def configured(self, *, daily=False):
        import linux739
        import upstart as u

        meta = dict(mode='panel', upstart='networks', pr13_setup='configured', kernel_release=linux739.RELEASE,
                    feedback=True, chinese=True, pr13_layer={}, pr13_overlay=dict(offline=not daily, boot_files=1),
                    hardware=dict(desktop=True, mcompositor=True, wifi=daily, seconds=150))
        text = self.report
        for job in (*u.LAUNCHES, *u.SIGNALS, u.boot.START_DESKTOP):
            text = self.change_job(text, 'final', job, 'start/running')
        text = self.change_job(text, 'final', 'xsession/applifed', 'start/running, process 307')
        standby = (self.process('Invoker', '/usr/bin/invoker', 307, u.OVERLAY_FIFO_LIBC) +
                   self.process('ApplicationLife', '/usr/bin/applauncherd.bin', 308, '/usr/bin/applifed.x') +
                   self.standby_call() +
                   'SETUP memory=10000 used=6000 watch=8500 system=9000\n')
        text = text.replace('SETUP marker=', standby+'SETUP marker=')
        text = text.replace('MODE desktop=', 'MPI cell-wait=observed first_boot=1\n'
                            'CELL_WAIT first_boot=1 start=10000 deadline=34000 check=34001 stamp=23000 root=1 allowed=1\n'
                            'MODE desktop=')
        return text, meta


class OverlayJobReceipt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = OverlayFixture()
        cls.owners, cls.report = cls.fixture.owners, cls.fixture.report

    change_job = staticmethod(OverlayFixture.change_job)

    def test_scoped_to_observed_pids_and_consumers(self):
        self.assertEqual(len(self.owners), 36)
        self.assertEqual(audit.overlay_job_receipt(self.report), self.owners)
        before, session = self.report.split('UP control=session rc=0\n')
        earlier = session.replace('xsession/mprogressindicator start/running, process 211',
                                  'xsession/mprogressindicator stop/waiting')
        earlier = earlier.replace('xsession/group-load-launcher start/running, process 212',
                                  'xsession/group-load-launcher stop/waiting')
        self.assertEqual(audit.overlay_job_receipt(before+'UP control=session rc=0\n'+earlier), self.owners)

    def test_restored_job_required_in_every_snapshot(self):
        snapshots = audit.overlay_job_snapshots(self.report)
        path = next(iter(exclusions.EXCLUDED_JOBS))
        row = path.removeprefix('etc/init/').removesuffix('.conf')+' stop/waiting\n'
        current = self.report
        for snapshot in snapshots:
            marker = 'UP end='+snapshot.phase+'\n'
            current = current.replace(marker, row+marker)

        def replace_row(replacement):
            # A job name can be a suffix of another (bme and no-bme).
            return current.replace('\n'+row, '\n'+replacement, 1)

        with patch.dict(exclusions.EXCLUDED_JOBS):
            del exclusions.EXCLUDED_JOBS[path]
            self.assertEqual(audit.overlay_job_receipt(current), self.owners)
            for bad, reason in ((self.report, 'incomplete'), (replace_row(''), 'incomplete'),
                                (replace_row(row*2), 'duplicate'),
                                (replace_row('foreign stop/waiting\n'), 'unexpected')):
                with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                    audit.overlay_job_receipt(bad)

    def changes(self, *edits):
        for old, replacement in edits:
            with self.subTest(marker=old, changed=replacement[:36]):
                self.assertTrue(old in self.report, old)
                with self.assertRaises(ValueError):
                    audit.overlay_job_receipt(self.report.replace(old, replacement, 1))

    def test_console_is_a_completed_group_from_before_runlevel_until_shutdown(self):
        for snapshot in audit.overlay_job_snapshots(self.report):
            phase = snapshot.phase
            prefix, boundary, rest = self.report.partition(f'UP control={phase} rc=0\n')
            for name in ('group-console', 'sysconfig-early', 'tracker-init', 'klogd', 'syslogd'):
                current = snapshot.jobs[name]
                wrong = 'stop/waiting' if current == 'start/running' else 'start/running'
                for state in (wrong, 'start/running, process 812', 'start/post-start, (post-start) process 813'):
                    with self.subTest(phase=phase, name=name, state=state), self.assertRaises(ValueError):
                        audit.overlay_job_receipt(prefix+boundary+rest.replace(
                            f'{name} {current}\n', f'{name} {state}\n', 1))
        self.changes(
            ('group-dbus stop/waiting', 'group-dbus start/running'),
            ('xsession/group-desktop stop/waiting', 'xsession/group-desktop start/running'),
            ('[OK] PR1.3 bus owners rc=0', '[FAIL] PR1.3 bus owners rc=4'),
            ('UP control=session rc=0', 'UP control=missing rc=0'))

    def test_system_and_device_configuration_require_their_real_groups_and_cleanup(self):
        states = {s.phase: s.jobs for s in audit.overlay_job_snapshots(self.report)}
        for phase, jobs in states.items():
            for name in ('group-dbus', 'sysconfig-middle', 'group-mce', 'sysconfig-late', 'ttyS0',
                         'group-system', 'aegis', 'aegis-session', 'timeconfig'):
                wrong = 'stop/waiting' if jobs[name] == 'start/running' else 'start/running'
                for value in (wrong, 'start/running, process 899', 'start/post-start, (post-start) process 900'):
                    with self.subTest(name=name, phase=phase, value=value), patch.dict(jobs, {name: value}):
                        with self.assertRaises(ValueError):
                            audit._overlay_startup(states)

    def test_completed_boot_is_observed_separately_from_job_lists(self):
        line = 'SETUP boot-complete=1\n'
        self.changes((line, ''), (line, line*2), (line, 'SETUP boot-complete=0\n'),
                     (line, 'SETUP boot-complete=-1\n'),
                     ('SETUP marker=0\n'+line, line+'SETUP marker=0\n'))
        self.assertEqual(len(audit.overlay_job_snapshots(self.report.replace(line, ''))), 9)

    def test_historical_before_list_without_the_console_group_must_be_idle(self):
        paths = ['etc/init/'+name+'.conf' for name in ('group-console', 'sysconfig-early', 'group-system',
                                                          'aegis', 'aegis-session', 'timeconfig', 'sysconfig-late',
                                                          'sysconfig-middle', 'ttyS0')]
        masks = {path: exclusions.UPSTART_ADAPTATIONS[path] for path in paths}
        historical = self.report
        for path in masks:
            name = path.removeprefix('etc/init/').removesuffix('.conf')
            for state in ('start/running', 'stop/waiting'):
                historical = historical.replace(name+' '+state+'\n', '')
        with patch.dict(exclusions.EXCLUDED_JOBS, masks):
            self.assertEqual(audit.overlay_job_receipt(historical), self.owners)
            with self.assertRaisesRegex(ValueError, 'active overlay job at before'):
                audit.overlay_job_receipt(historical.replace('group-dbus stop/waiting', 'group-dbus start/running', 1))

    def test_controls_and_shutdown(self):
        self.changes(
            ('UP init=before outer=101 inner=1', 'UP init=before outer=101 inner=2'),
            ('UP control=level rc=0\nUP end=level\n', ''),
            ('UP control=player rc=0', 'UP control=player rc=86'),
            ('UP control=power rc=0', 'UP control=power rc=00'),
            ('UP control=shutdown rc=0', 'UP control=shutdown rc=0\ninitctl: Event failed'),
            ('UP init=session ', 'UP init=final '),
            ('UP control=session rc=0', 'UP control=session rc=0\nrogue stop/waiting'),
            ('xsession/wlancond stop/waiting\nUP end=stopped', 'xsession/wlancond start/running\nUP end=stopped'),
            ('UP control=final rc=0', 'UP control=missing rc=0'),
            ('UP end=stopped\n', 'UP end=stopped\nUP shutdown=failed\n'),
            ('SESSION cleared=1', 'SESSION cleared=0'),
            ('MODE desktop=ready\n', ''),
            ('EXIT bridge=0', 'EXIT bridge=11'),
            ('VIEWER_EXIT=finished', 'VIEWER_EXIT=failed'),
            ('END status=0 updates=9', 'END status=0 updates=0'),
            ('END status=0 updates=9', 'END status=0 header=x'),
            ('END status=0 updates=9', 'END status=0 updates=9\nEND status=0 updates=9'))

    def test_panel_end_can_be_read_before_bridge_reap_or_after_viewer_exit(self):
        # xbridge writes MODE and END into the same file. The periodic
        # reader may collect the tail before waitpid, or at the next drain
        # after synchronous final checks and shutdown have finished.
        end = 'END status=0 updates=9 touch=0 swipes=0 cancelled=0 errors=0\n'
        base = self.report.removesuffix(end)
        self.assertNotEqual(base, self.report)
        kms = 'KMS flips=9 readbacks=1 restored=1\n'
        direct = 'GPU direct=9 targets=3\n'
        reads = 'GPU shared_reads=17\n'
        completed = 'GPU completed=9 dispatch_ms=20 fallback=0\n'
        tail = kms+direct+end+reads+completed
        early = base.replace('EXIT bridge=0\n', tail+'EXIT bridge=0\n')
        split = base.replace('EXIT bridge=0\n', kms+direct+'EXIT bridge=0\n') + end+reads+completed
        for text in (early, base+tail, split):
            self.assertEqual(audit.overlay_job_receipt(text), self.owners)

        for marker in ('MODE desktop=ready', '[OK] Offline final ', 'UP init=final ',
                       'SESSION cleared=1', 'VIEWER_EXIT=finished'):
            with self.subTest(before=marker), self.assertRaisesRegex(ValueError, 'order'):
                audit.overlay_job_receipt(base.replace(marker, tail+marker, 1))

        # The two reads can straddle teardown, but a single file cannot
        # deliver END before page restoration or after the GPU counters.
        for wrong in (end+kms+direct+reads+completed, kms+end+direct+reads+completed,
                      kms+direct+reads+end+completed, kms+direct+reads+completed+end):
            with self.subTest(tail=wrong), self.assertRaisesRegex(ValueError, 'order'):
                audit.overlay_job_receipt(early.replace(tail, wrong))
        for marker in (kms, direct, reads, completed):
            with self.subTest(duplicate=marker), self.assertRaises(ValueError):
                audit.overlay_job_receipt(early.replace(marker, marker*2))
            for text in (self.report, early):
                with self.subTest(first=marker, duplicate=marker in text), self.assertRaises(ValueError):
                    audit.overlay_job_receipt(marker+text)

        late_exit = early.replace('EXIT bridge=0\n', '').replace(
            'UP init=final ', 'EXIT bridge=0\nUP init=final ')
        for bad in (base, early+end, early.replace('EXIT bridge=0', 'EXIT bridge=11'),
                    early.replace('END status=0', 'END status=11'), early.replace('errors=0', 'errors=1'),
                    late_exit, early.replace('SESSION cleared=1\nVIEWER_EXIT=finished',
                                             'VIEWER_EXIT=finished\nSESSION cleared=1')):
            with self.assertRaises(ValueError):
                audit.overlay_job_receipt(bad)

    def test_current_offline_panel_joins_both_real_display_exits(self):
        import upstart as u
        text, meta = self.fixture.configured()
        pid = self.owners[u.APP_LAUNCHER][1]
        peer, bridge = 'EXIT screen-service=0\n', 'EXIT bridge=0\n'
        text = text.replace('xomap stop/waiting\nUP end=stop', 'xsession stop/waiting\nUP end=stop')
        text = text.replace('UP init=final ', f'LAUNCHER_SIGNAL pid={pid} sent=1\nUP init=final ')
        text = text.replace('launcher=-', f'launcher={pid}').replace(
            'MODE desktop=', 'PANEL controls=ready\nMPI exit status=0 signal=0\n'
            'EXIT startup-renderer=0\nMODE desktop=')
        self.assertFalse(u.offline_panel_lifecycle(meta))
        meta['pr13_overlay']['lifecycle'] = 1
        self.assertTrue(u.offline_panel_lifecycle(meta))
        self.assertFalse(u.offline_panel_lifecycle(meta | dict(mode='ui-check')))
        self.assertFalse(u.offline_panel_lifecycle(meta | dict(hardware=dict(wcn739='daily'))))
        for first, second in ((bridge, peer), (peer, bridge)):
            early = text.replace(bridge, first)
            late = early+second
            for valid in (late, early.replace(first, first+second)):
                self.assertTrue(u.receipt(valid, meta)['boot']['init_done'])
            for bad in (early, late+second, late+first, late.replace(first, ''),
                        late.replace(second, second.replace('=0', '=5')), late.replace(first, first.replace('=0', '=5')),
                        early.replace('UP init=final ', second+'UP init=final '),
                        late.replace(first, '').replace('MODE desktop=', first+'MODE desktop='),
                        late.replace(first, '').replace('MPI exit ', first+'MPI exit '),
                        late.replace('EXIT startup-renderer=0', 'EXIT startup-renderer=1')):
                self.assertRaises(ValueError, u.receipt, bad, meta)

    def test_configured_overlay_requires_retail_invokers_subscription_and_video_consumer(self):
        import upstart as u

        text, meta = self.fixture.configured()
        result = u.receipt(text, meta)
        self.assertTrue(result['setup']['standby'] and result['boot']['init_done'])
        for before, after in (('OWNER ApplicationLife pid=308', 'OWNER ApplicationLife pid=307'),
                              ('/usr/bin/call-ui=1', '/usr/bin/call-ui=0'),
                              ('libmbooster.so=1', 'libmbooster.so=0'),
                              ('OWNER StandbyCall pid=309', 'OWNER StandbyCall pid=308'),
                              ('pid=309', 'pid=308'),
                              ('watch=8500', 'watch=8000'), ('/usr/bin/applifed.x=1', '/usr/bin/applifed.x=0'),
                              ('OWNER Invoker pid=307', 'OWNER Invoker pid=305'),
                              ('PROCESS StartupFifo /bin/busybox', 'PROCESS StartupFifo /bin/sh'),
                              ('pid=127 QtGui=0 /lib/libc-2.10.1.so', 'pid=127 QtGui=0 /lib/libc.so'),
                              ('OWNER StartupFifo pid=', 'OWNER Unknown pid='),
                              ('FIFO reader=', 'FIFO VIDEO_END=1\nFIFO reader='),
                              ('CELL_WAIT ', 'CELL cell=1\nCELL_WAIT ')):
            self.assertIn(before, text)
            with self.subTest(change=before), self.assertRaises(ValueError):
                u.receipt(text.replace(before, after, 1), meta)
        for job in (*u.LAUNCHES, *u.SIGNALS, u.boot.START_DESKTOP, u.boot.INIT_DONE, 'xsession/applifed'):
            with self.subTest(job=job), self.assertRaises(ValueError):
                u.receipt(self.change_job(text, 'final', job, 'stop/waiting'), meta)

    def check_session_stop(self, old, case):
        import upstart as u

        options = dict(replay=case, standby=True)
        check = audit.overlay_job_receipt
        stop = old.replace('xomap stop/waiting\nUP end=stop', 'xsession stop/waiting\nUP end=stop')
        self.assertRaises(ValueError, check, old, lifecycle=True, **options)
        self.assertRaises(ValueError, check, stop, **options)
        self.assertRaises(ValueError, check, stop, lifecycle=True, **options)
        pid = self.owners[u.APP_LAUNCHER][1]
        sent = f'LAUNCHER_SIGNAL pid={pid} sent=1\n'
        stop = stop.replace('UP init=final ', sent+'UP init=final ')
        owner = f'launcher={pid}'
        self.assertRaises(ValueError, check, old.replace('launcher=-', owner), **options)
        stop = stop.replace('launcher=-', owner)
        summary = 'UP shutdown-events=1 matched=34 order=complete bus=post-stop\n'
        current = stop.replace('UP control=power ', summary+'UP control=power ')
        if case == 'power':
            for malformed in ('', 'ROM rehearsal\nROM rehearsal\n', 'ROM system_b\n'):
                self.assertRaises(ValueError, check, stop.replace('ROM rehearsal\n', malformed),
                                  lifecycle=True, **options)
            self.assertRaises(ValueError, check, stop, lifecycle=True, daily=True, **options)
        if case != 'desktop':
            self.assertTrue(check(stop, lifecycle=True, **options))
            self.assertRaises(ValueError, check, current, lifecycle=True, **options)
            return
        for bus in ('pending', 'stopping', 'post-stop', 'waiting'):
            self.assertTrue(check(current.replace('bus=post-stop', 'bus='+bus), lifecycle=True, **options))
        self.assertRaises(ValueError, check, current, **options)
        self.assertRaises(ValueError, check, current.replace(sent, ''), **options)
        no_signal = current.replace(sent, '')
        for bad in (stop, current.replace(summary, summary*2), current.replace(sent, sent*2),
                    current.replace(owner, 'launcher=-'), current.replace(owner, f'launcher={pid+1}'),
                    no_signal.replace('UP end=session', sent+'UP end=session'),
                    no_signal.replace('UP end=final', sent+'UP end=final'),
                    current.replace(' order=complete bus=post-stop', ''),
                    current.replace('events=1', 'events=0'), current.replace('matched=34', 'matched=0'),
                    current.replace('order=complete', 'order=xomap'), current.replace('bus=post-stop', 'bus=unknown'),
                    current.replace('xsession stop/waiting\nUP end=stop', 'xomap stop/waiting\nUP end=stop'),
                    current.replace('stop rc=0', 'stop rc=1'), current.replace('shutdown rc=0', 'shutdown rc=1'),
                    current.replace('power rc=0', 'power rc=1'), current.replace('UP end=stopped', 'UP end=final'),
                    stop.replace('UP control=shutdown ', summary+'UP control=shutdown ')):
            self.assertRaises(ValueError, check, bad, lifecycle=True, **options)

    def test_offline_power_requires_the_usb_rehearsal_and_complete_lifecycle(self):
        text, _ = self.fixture.configured()
        gate = ('PANEL controls=ready\nWM overlay_init_ms=39670\nWM replay_after=INIT_DONE\n'
                'UI_TEST image=0 label=home\nEXIT screen-service=0\n')
        log = 'UI_CHECK isolated=1\nROM rehearsal\n'+text.replace('EXIT bridge=', gate+'EXIT bridge=')
        self.check_session_stop(log, 'power')

    def test_overlay_core_replays_wait_for_observed_init_done(self):
        import launcher
        import retail_ui
        import upstart as u

        text, meta = self.fixture.configured()
        for case in sorted(retail_ui.CORE_REPLAYS):
            image = meta | dict(mode='ui-check', trace_version=2) | retail_ui.REPLAY_739[case]
            gate = 'WM overlay_init_ms=39670\nWM replay_after=INIT_DONE\nUI_TEST image=0 label=home\n'
            if case == 'settings':
                gate = launcher.LAST_STANDBY+'609\n'+gate
            if case == 'desktop':
                gate += 'EXIT clipboard-put=0\nEXIT clipboard-get=0\nEXIT birthday-check=0\n'
            replay = 'UI_CHECK isolated=1\n'+text.replace(
                'EXIT bridge=', 'PANEL controls=ready\n'+gate+'EXIT screen-service=0\nEXIT bridge=')
            with self.subTest(case=case):
                self.assertEqual(u.receipt(replay, image)['replay_after'], 'INIT_DONE')
                self.check_session_stop(replay, case)
                summary = 'UP shutdown-events=1 matched=12\n'
                annotated = replay.replace('UP control=power ', summary+'UP control=power ')
                if case == 'desktop':
                    self.assertEqual(u.receipt(annotated, image), u.receipt(replay, image))
                    for bad in (annotated.replace(summary, summary*2),
                                annotated.replace('events=1', 'events=2'),
                                annotated.replace('matched=12', 'matched=12 private'),
                                annotated.replace('shutdown rc=0', 'shutdown rc=1'),
                                replay.replace('UP control=shutdown ', summary+'UP control=shutdown ')):
                        self.assertRaises(ValueError, u.receipt, bad, image)
                else:
                    self.assertRaises(ValueError, u.receipt, annotated, image)
                late = replay.replace('EXIT bridge=0\n', '')+'EXIT bridge=0\n'
                self.assertEqual(u.receipt(late, image)['replay_after'], 'INIT_DONE')
                self.assertRaises(ValueError, u.receipt, late.replace('EXIT screen-service=0', ''), image)
                self.assertRaises(ValueError, u.receipt, late.replace('EXIT screen-service=0', 'EXIT screen-service=5'), image)
                self.assertRaises(ValueError, u.receipt, late.replace('EXIT bridge=0', 'EXIT bridge=1'), image)
                invalid = late.removesuffix('EXIT bridge=0\n').replace('UP init=final ', 'EXIT bridge=0\nUP init=final ')
                self.assertRaises(ValueError, u.receipt, invalid, image)
                u.check_replay_start(replay, [dict(kind='image', us=39670000)])
                self.assertRaises(ValueError, u.check_replay_start, replay, [dict(kind='step', us=39669999)])
                for marker in ('UI_CHECK isolated=1', 'WM overlay_init_ms=39670', 'WM replay_after=INIT_DONE',
                               'UI_TEST image=0', 'EXIT clipboard-put=0', launcher.LAST_STANDBY):
                    if marker in replay:
                        self.assertRaises(ValueError, u.receipt, replay.replace(marker, ''), image)
                self.assertRaises(ValueError, u.receipt, replay.replace('=39670', '=9990'), image)
                self.assertRaises(ValueError, u.receipt, replay, meta)

    def test_session_between_retail_network_starts(self):
        import upstart as u
        from core.pr13 import first_use

        change = self.change_job

        def running(job):
            return f'start/running, process {self.owners[job][1]}'

        post = 'start/post-start, (post-start) process '
        group = change(self.report, 'session', u.NETWORK_GROUP, post+'180')
        text = change(group, 'session', u.BLUETOOTH, running(u.BLUETOOTH))
        self.assertEqual(audit.overlay_job_receipt(text), self.owners)
        for phase, job, value in (
                ('session', u.NETWORK_GROUP, 'stop/waiting'),
                ('session', u.NETWORK_GROUP, 'start/running'),
                ('session', u.NETWORK_GROUP, post+str(self.owners[u.BLUETOOTH][1])),
                ('session', u.BLUETOOTH, 'start/running, process 179'),
                ('session', u.BLUETOOTH, 'start/pre-start, process 179'),
                ('session', u.ICD, 'start/running, process 179'),
                ('session', first_use.FEED, running(first_use.FEED)),
                ('session', u.NETWORK, 'start/running'),
                ('session', u.WLAN, 'start/running, process 181'),
                ('devices', u.NETWORK_GROUP, post+'180'),
                ('devices', u.BLUETOOTH, running(u.BLUETOOTH)),
                ('final', u.BLUETOOTH, 'start/running, process 179'),
                ('final', u.NETWORK_GROUP, post+'180'),
                ('stopped', u.BLUETOOTH, running(u.BLUETOOTH))):
            with self.subTest(phase=phase, job=job, value=value), self.assertRaises(ValueError):
                audit.overlay_job_receipt(change(text, phase, job, value))
        with self.assertRaises(ValueError):
            audit.overlay_job_receipt(change(group, 'session', u.ICD, running(u.ICD)))
        for bad in ('adapters=1 powered=0', 'adapters=0 powered=1'):
            with self.subTest(controller=bad), self.assertRaises(ValueError):
                audit.overlay_job_receipt(text.replace('adapters=0 powered=0', bad))

    def test_concurrent_network_groups_require_ordered_scans_and_final_processes(self):
        import upstart as u
        from core.pr13 import first_use

        optional = [u.BLUETOOTH, u.ICD, first_use.FEED]
        prior = ['xsession/msyncd', 'xsession/conndlgs', 'xsession/mission-control']
        final = next(s.jobs for s in audit.overlay_job_snapshots(self.report) if s.phase == 'final')
        start = self.report.index('UP owner=session ')
        end = self.report.index('UP control=session ')

        def scan(text, included):
            lines = [f'UP owner=session job={name} outer={outer} inner={inner} parent=101\n'
                     for name, (outer, inner) in self.owners.items() if name not in optional or name in included]
            return text[:start]+''.join(lines)+text[end:]

        def advance(text, *jobs):
            for job in jobs:
                text = self.change_job(text, 'session', job, final[job])
            return text

        post = 'start/post-start, (post-start) process 180'
        bluez = self.change_job(advance(self.report, u.BLUETOOTH), 'session', u.NETWORK_GROUP, post)
        pair = advance(self.report, u.NETWORK_GROUP, u.BLUETOOTH, u.ICD)
        full = advance(pair, u.NETWORK, *prior, first_use.FEED)
        for count, text in enumerate((self.report, bluez, pair, full)):
            for seen in range(4):
                with self.subTest(scan=seen, listed=count):
                    report = scan(text, optional[:seen])
                    if seen <= count:
                        self.assertEqual(audit.overlay_job_receipt(report), self.owners)
                    else:
                        with self.assertRaises(ValueError):
                            audit.overlay_job_receipt(report)
        for text in (advance(bluez, u.ICD), self.change_job(full, 'session', u.NETWORK, post),
                     advance(self.change_job(pair, 'session', u.NETWORK, post), *prior[:2])):
            self.assertEqual(audit.overlay_job_receipt(scan(text, optional[:2])), self.owners)
        for incomplete in ([u.ICD], [first_use.FEED], [u.BLUETOOTH, first_use.FEED]):
            with self.subTest(incomplete=incomplete), self.assertRaises(ValueError):
                audit.overlay_job_receipt(scan(full, incomplete))

        # A list can catch the PID-file preparation script even if the
        # preceding /proc scan did not yet see BlueZ. It cannot see ICD.
        pre = 'start/pre-start, process '
        preparing = self.change_job(bluez, 'session', u.ICD, pre+'181')
        for seen in range(4):
            with self.subTest(before_icd=seen):
                report = scan(preparing, optional[:seen])
                if seen <= 1:
                    self.assertEqual(audit.overlay_job_receipt(report), self.owners)
                else:
                    with self.assertRaises(ValueError):
                        audit.overlay_job_receipt(report)
        for phase, job, state in (
                ('session', u.BLUETOOTH, 'stop/waiting'),
                ('session', u.BLUETOOTH, 'start/running, process 182'),
                ('session', u.NETWORK_GROUP, 'stop/waiting'),
                ('session', u.NETWORK_GROUP, 'start/running'),
                ('session', u.NETWORK, 'start/post-start, (post-start) process 182'),
                ('session', 'xsession/ombengine', 'start/running, process 182'),
                ('session', u.ICD, 'start/pre-start'),
                ('session', u.ICD, 'start/pre-start, (pre-start) process 181'),
                ('session', u.ICD, 'start/post-start, process 181'),
                ('session', u.ICD, pre+'1'),
                ('session', u.ICD, pre+'180'),
                ('session', u.ICD, pre+str(self.owners[u.ICD][1])),
                ('session', u.ICD, pre+str(self.owners[first_use.FEED][1])),
                ('session', u.ICD, pre+'302'),
                ('devices', 'xsession/usetimed', 'start/running, process 181'),
                ('devices', u.ICD, pre+'182'),
                ('final', u.ICD, pre+'182'),
                ('stopped', u.ICD, pre+'182')):
            with self.subTest(phase=phase, job=job, state=state), self.assertRaises(ValueError):
                audit.overlay_job_receipt(self.change_job(preparing, phase, job, state))
        after_player = self.change_job(preparing, 'session', u.PLAYER, 'stop/waiting')
        with self.assertRaises(ValueError):
            audit.overlay_job_receipt(self.change_job(after_player, 'session', u.ICD, pre+'211'))

        complete = scan(full, optional)
        for phase in ('before', 'system', 'buses', 'x', 'dsme', 'devices'):
            for job in prior:
                with self.subTest(phase=phase, job=job), self.assertRaises(ValueError):
                    audit.overlay_job_receipt(self.change_job(complete, phase, job, final[job]))
        for job in [*optional, *prior, u.NETWORK, u.NETWORK_GROUP]:
            for state in ('stop/waiting', 'start/running, process 179'):
                with self.subTest(job=job, state=state), self.assertRaises(ValueError):
                    audit.overlay_job_receipt(self.change_job(complete, 'session', job, state))
        for job in optional:
            outer, inner = self.owners[job]
            row = f'UP owner=session job={job} outer={outer} inner={inner} parent=101\n'
            self.assertIn(row, complete)
            for wrong in (row*2, row.replace(str(outer), '1999'), row.replace(f'inner={inner}', 'inner=999'),
                          row.replace('parent=101', 'parent=1')):
                with self.subTest(job=job, wrong=wrong), self.assertRaises(ValueError):
                    audit.overlay_job_receipt(complete.replace(row, wrong))
        for marker in ('adapters=0', 'powered=0', 'active=0', 'wlancond=0'):
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                audit.overlay_job_receipt(complete.replace(marker, marker[:-1]+'1'))
        missing = complete[:complete.index('UP init=session ')]+complete[complete.index('UP control=session '):]
        for label in ('missing', 'stalled'):
            with self.subTest(label=label), self.assertRaises(ValueError):
                audit.overlay_job_receipt(missing.replace('=session rc=', '='+label+' rc=')
                                          .replace('UP end=session', 'UP end='+label))

    def test_namespace_and_job_replacement(self):
        self.changes(
            ('UP owner=system job=dbus outer=1000', 'UP owner=system job=dbus outer=1111'),
            ('UP owner=final job=gconfd outer=1001', 'UP owner=final job=gconfd outer=1000'),
            ('UP owner=final job=dbus outer=1000 inner=100 parent=101',
             'UP owner=final job=dbus outer=1000 inner=100 parent=1'),
            ('dbus start/running, process 100', 'dbus start/running, process 101'),
            ('xsession/init-done start/running', 'xsession/init-done stop/waiting'),
            ('xsession/usetimed start/running, process 214', 'xsession/usetimed start/running, process 215'),
            ('xsession/usetimed start/running, process 214', 'xsession/usetimed start/running, process 210'),
            ('DESK player outer=1211', 'DESK player outer=101'),
            ('/run/pr13/merged/sbin/init', '/sbin/init'),
            ('/run/pr13/merged/usr/bin/dbus-daemon', '/bin/dbus-daemon'),
            ('uid=30007 gid=30015', 'uid=1000 gid=1000'),
            ('peer=102 peer_uid=1000', 'peer=100 peer_uid=1000'),
            ('SESSION published=102', 'SESSION published=100'),
            ('libnokiaswipeextension.so=1', 'libnokiaswipeextension.so=0'))

    def test_wrong_consumer_or_failure_receipt(self):
        self.changes(
            ('BUS system com.nokia.mce pid=105', 'BUS session com.nokia.mce pid=105'),
            ('BUS system com.nokia.dsme pid=104', 'BUS system com.nokia.dsme pid=103'),
            ('HAL phase=final sim=109', 'HAL phase=final sim=110'),
            ('radios=1', 'radios=3'), ('LockUIPlugin interface=1', 'LockUIPlugin interface=0'),
            ('adapters=0 powered=0', 'adapters=1 powered=1'), ('names=4 other=0', 'names=4 other=1'),
            ('libicd_policy_one.so', 'wrong.so'), ('SETUP marker=0', 'SETUP marker=1'),
            ('SETUP bus=com.nokia.icd_ui pid=301', 'SETUP bus=com.nokia.icd_ui pid=304'),
            ('SETUP bus=com.nokia.FeedEngine pid=', 'SETUP bus=com.nokia.FeedEngine pid=0'),
            ('xsession/mission-control start/running, process 306', 'xsession/mission-control start/running, process 303'),
            ('XSESSION ready=1 mute=1 imports=0', 'XSESSION ready=1 mute=1 imports=1'))
        for line in ('[OK] other rc=-1', '[OK] other rc=00', '[OK] other rc=0 trailing', '[FAIL] other rc=0',
                     '[ERROR] other', 'EXIT Upstart=0', 'SESSION_BUS=FAIL', 'Home timeout', 'APPGLAPP TRUNCATED',
                     'CELL unexpected', 'HCI setup=1', 'UP control=stalled rc=0'):
            with self.subTest(line=line), self.assertRaises(ValueError):
                audit.overlay_job_receipt(self.report+line+'\n')


class HandoffTest(unittest.TestCase):
    def setUp(self):
        self.out = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = 'etc/board-jobs/'
        self.dbus = self.root+'xsession/dbus.conf'
        self.session = self.root+'xsession.conf'
        self.stop = self.root+'xsession/tracker-stop.conf'
        self.mapper = 'usr/share/dbus-1/services/com.nokia.mservicefw.service'
        store = 'usr/share/dbus-1/services/org.freedesktop.Tracker1.service'
        self.bus = 'etc/dbus-1/session.conf'
        self.system = 'etc/dbus-1/system.conf'
        send = 'dbus-send --system --type=signal /com/nokia/startup/signal com.nokia.startup.signal.'
        address = 'echo "export DBUS_SESSION_BUS_ADDRESS=$address" > /tmp/session_bus_address.user\n'
        default = 'RUNLEVEL=2\nXEVENT="XSESSION_DEFAULT_STARTING"\n'
        emit = 'initctl emit "$XEVENT"\n'
        level = send+'runlevel_switch_done "int32:$RUNLEVEL"\nend script\n'
        control = 'exec /usr/bin/tracker-control -t > /dev/null'
        self.stock = {
            self.mapper: 'Name=com.nokia.MServiceFw\nExec=/usr/bin/mservicemapper',
            store: 'Name=org.freedesktop.Tracker1\nExec=/usr/lib/tracker/tracker-store',
            'etc/init/xsession/dbus.conf': 'stop on stopped xsession\nrespawn limit 0 0\nreboot\n'
                'script\nexec 5>/tmp/dbus-info-address 6>/tmp/dbus-info-pid\n'
                'exec /usr/bin/aegis-exec -u user -l "exec dbus-daemon --session --nofork '
                '--print-address=5 --print-pid=6"\nend script\npost-start script\n'+address+'/usr/bin/aegis-session --set-dbus\n'+
                send+'session_started || true\nend script\n',
            'etc/init/xsession.conf': 'post-start script\nelse\n'+default+'fi\n'+emit+
                'echo "runlevel switched to $RUNLEVEL"\n'+level,
            'etc/init/xsession/tracker-stop.conf': 'start on stopped xsession\ntask\n'+
                control.replace('exec ', 'exec /usr/bin/aegis-exec -s -u user '),
        }
        self.data = self.stock | {
            self.dbus: 'start on fajita-session-requested\nstop on stopped xsession\nexec /init /bin/dbus-daemon\npost-start script\n'+
                address+send+'session_started\nend script\n',
            self.session: 'start on started xomap and stopped tracker-init RESULT=ok and fajita-desktop-ready\n'
                'post-start script\n'+default+emit+level,
            self.root+'fajita-startup-signals.conf': 'start on starting xsession/dbus\nexpect stop\nexec /init --launch',
            self.root+'fajita-startup-signals.sh': 'exec /bin/bus-check startup-signals',
            self.stop: 'start on stopped xsession\ntask\nexec /init --launch',
            self.stop.replace('.conf', '.sh'): control,
            self.root+'fajita-tracker-result.conf': 'start on stopped xsession/tracker-stop',
            self.bus: '<busconfig><servicedir>/usr/share/dbus-1/services</servicedir><policy context="default">'
                '<allow user="user"/><allow send_destination="*"/>'
                '<allow own="com.nokia.MServiceFw"/><allow own="org.freedesktop.Tracker1"/>'
                '</policy></busconfig>',
            self.system: '<busconfig><policy context="default"><allow user="root"/><deny send_type="signal" '
                'send_interface="com.nokia.startup.signal"/></policy><policy user="root"><deny send_type="signal"/>'+
                ''.join('<allow send_type="signal" send_path="/com/nokia/startup/signal" '
                        f'send_interface="com.nokia.startup.signal" send_member="{name}"/>'
                        for name in ('session_started', 'runlevel_switch_done'))+'</policy></busconfig>',
        }
        self.retail = {path: file(mode=0o755) for path in ('usr/bin/dbus-send', 'usr/bin/dbus-daemon', 'usr/bin/tracker-control',
                        'usr/bin/mservicemapper', 'usr/lib/tracker/tracker-store', 'usr/bin/timed',
                        'lib/dsme/state.so', 'usr/lib/libcontentaction.so.0.0.0', 'usr/lib/tracker/tracker-miner-fs')}
        self.files = self.retail.copy()
        self.files['bin/dbus-daemon'] = self.files.pop('usr/bin/dbus-daemon')
        self.files['lib/libcontentaction.so.0'] = self.files.pop('usr/lib/libcontentaction.so.0.0.0')
        self.facts = dict(upstart='networks', pr13_setup='configured', **audit.handoff_markers(b'', b''))
        self.image = (self.files, {}, self.data, self.facts)

    def rows(self):
        return audit.static_handoffs(self.retail, self.stock, self.image)

    def test_projection_does_not_claim_runtime_or_count_the_consumer_as_a_launcher(self):
        self.facts.update(audit.handoff_markers(b'/usr/bin/mservicemapper\0/usr/lib/tracker/tracker-store', b''))
        self.data[self.root+'sample.sh'] = ('# /usr/bin/mservicemapper\n'
                                           'dbus-send StartServiceByName string:org.freedesktop.Tracker1.Miner.Files\n'
                                           'exec /usr/lib/tracker/tracker-miner-fs')
        report = audit.handoffs(self.out, self.retail, self.stock, {'after': self.image}, {}, {}, None)
        self.assertEqual(len(report['after']), 4)
        for row in read_rows(self.out, 'handoffs'):
            self.assertEqual((row['state'], row['capture'], row['runtime']), ('projected', 'not-requested', 'unobserved'))

    def test_historical_isolated_and_first_use_are_distinct(self):
        self.facts.update(pr13_setup='fresh')
        self.assertEqual({(row['setup'], row['state']) for row in self.rows().values()}, {('fresh', 'projected')})
        self.facts.update(audit.handoff_markers(b'/tmp/mapper.log /tmp/store.log',
                                                b'session_started\0runlevel_switch_done\0'))
        self.data.pop(self.root+'fajita-startup-signals.conf')
        self.data.pop(self.stop)
        self.assertEqual({row['state'] for row in self.rows().values()}, {'legacy'})
        self.facts.update(upstart=None, pr13_setup=None)
        self.assertEqual({row['state'] for row in self.rows().values()}, {'isolated'})
        self.facts.update(upstart='system')
        self.assertEqual(self.rows()['Mapper']['state'], 'partial-upstart')

    def test_overlay_stock_declarations_and_wildcards_do_not_prove_runtime(self):
        self.facts['overlay'] = {}
        self.data['etc/init/xsession/group-desktop.conf'] = 'start xsession/dbus || true'
        self.data[self.bus] = ('<busconfig><standard_session_servicedirs/>'
                               '<policy context="default"><allow own="*"/></policy></busconfig>')
        self.files.update(self.retail)
        rows = self.rows()
        self.assertEqual(rows['session_started']['trigger'], 'xsession/group-desktop.conf')
        self.assertEqual(rows['Mapper']['state'], 'declared')
        self.assertEqual(rows['TrackerStore']['state'], 'declared')
        self.assertEqual(set(audit.observed_handoffs({}, rows).values()), {'unobserved'})
        self.data.pop('etc/init/xsession/group-desktop.conf')
        self.assertIn('trigger', self.rows()['session_started']['gaps'])

    def test_overlay_handoffs_match_publishers_even_after_board_lifecycle_edits(self):
        self.facts['overlay'] = {}
        self.files.update(self.retail)
        bus, session = 'etc/init/xsession/dbus.conf', 'etc/init/xsession.conf'
        self.data[bus] = ('start on fajita-session-requested\n'+self.stock[bus].replace(
            'respawn limit 0 0\nreboot\n', 'respawn limit 3 300\n').replace(
            'stop on stopped xsession', 'stop on stopped xsession or core_shutdown'))
        self.data[session] = ('start on started xomap and stopped tracker-init RESULT=ok and fajita-desktop-ready\n'
                              +self.stock[session])
        self.data[self.system] = ('<busconfig><policy context="default">'
                                  '<allow send_type="signal"/></policy></busconfig>')
        rows = self.rows()
        self.assertEqual({r['state'] for r in rows.values()}, {'declared'})
        self.assertEqual(set(audit.observed_handoffs({}, rows).values()), {'unobserved'})
        for path, old, new, key, gap in (
                (bus, '--set-dbus', '--debug', 'session_started', 'command'),
                (bus, 'post-start script', 'post-stop script', 'session_started', 'command'),
                (bus, 'session_bus_address.user', 'other', 'session_started', 'command'),
                (bus, '--print-pid=6', '--print-pid=5', 'Mapper', 'session'),
                (bus, '-u user', '-u root', 'TrackerStore', 'session'),
                (bus, 'exec 5>', 'exec 7>', 'session_started', 'session'),
                (bus, 'stopped xsession or core_shutdown', 'core_shutdown', 'Mapper', 'session'),
                (bus, 'or core_shutdown', 'and core_shutdown', 'TrackerStore', 'session'),
                (bus, 'or core_shutdown', 'or startup', 'Mapper', 'session'),
                (session, 'RUNLEVEL=2', 'RUNLEVEL=5', 'runlevel_switch_done', 'command'),
                (session, 'initctl emit', 'echo', 'runlevel_switch_done', 'command'),
                (self.system, 'send_type="signal"', 'send_type="method_call"', 'session_started', 'policy'),
                (self.system, '</busconfig>', '<policy context="mandatory"><deny send_type="signal" '
                 'send_member="session_started"/></policy></busconfig>', 'session_started', 'policy')):
            with self.subTest(old=old), patch.dict(self.data, {path: self.data[path].replace(old, new)}):
                result = self.rows()
                self.assertIn(gap, result[key]['gaps'].split('|'))
                other = 'session_started' if key == 'runlevel_switch_done' else 'runlevel_switch_done'
                if path != self.system:
                    self.assertEqual(result[other]['state'], 'declared')

    def test_each_handoff_requires_a_retail_client_input(self):
        for key, client in (('session_started', 'usr/bin/timed'), ('runlevel_switch_done', 'lib/dsme/state.so'),
                            ('Mapper', 'lib/libcontentaction.so.0'), ('TrackerStore', 'usr/lib/tracker/tracker-miner-fs')):
            with self.subTest(key=key), patch.dict(self.files):
                self.files.pop(client)
                row = self.rows()[key]
                self.assertEqual((row['state'], row['gaps'], row['client_input']), ('gap', 'client_input', client))
                self.files[client] = file(b'wrong', mode=0o755)
                self.assertEqual(self.rows()[key]['gaps'], 'client_input')

    def test_signal_order_owner_payload_and_permissions(self):
        for path, old, new, key, gap in (
                (self.session, 'RUNLEVEL=2', 'RUNLEVEL=5', 'runlevel_switch_done', 'command'),
                (self.session, 'int32:', 'string:', 'runlevel_switch_done', 'command'),
                (self.dbus, 'session_bus_address.user', 'later', 'session_started', 'command'),
                (self.dbus, 'fajita-session-requested', 'startup', 'session_started', 'trigger'),
                (self.system, 'user="root"', 'user="user"', 'session_started', 'policy'),
                (self.system, 'deny send_type', 'allow send_type', 'runlevel_switch_done', 'policy')):
            with self.subTest(old=old), patch.dict(self.data, {path: self.data[path].replace(old, new)}):
                self.assertIn(gap, self.rows()[key]['gaps'].split('|'))
        self.data[self.root+'duplicate.sh'] = self.data[self.dbus]
        self.assertIn('publisher', self.rows()['session_started']['gaps'])
        self.facts['screen_signals'] = ['runlevel_switch_done']
        self.assertEqual(self.rows()['runlevel_switch_done']['state'], 'gap')

    def test_activation_declaration_target_rule_stop_and_duplicate_launch(self):
        for path, value, key, gap in (
                (self.mapper, self.data[self.mapper]+' --wrapped', 'Mapper', 'declaration'),
                (self.mapper+'.service', self.data[self.mapper], 'Mapper', 'declaration'),
                (self.bus, self.data[self.bus].replace('MServiceFw', 'Other'), 'Mapper', 'policy'),
                (self.bus, self.data[self.bus].replace('allow send_', 'deny send_'), 'Mapper', 'policy'),
                (self.bus, self.data[self.bus].replace('services', 'other'), 'TrackerStore', 'directory'),
                (self.dbus, self.data[self.dbus].replace('stopped', 'stopping'), 'Mapper', 'session'),
                (self.stop, self.data[self.stop].replace('stopped', 'stopping'), 'TrackerStore', 'stop'),
                (self.stop.replace('.conf', '.sh'), 'exec /usr/bin/tracker-control', 'TrackerStore', 'stop'),
                (self.root+'manual.sh', 'dbus-send StartServiceByName string:com.nokia.MServiceFw', 'Mapper', 'manual'),
                (self.root+'manual.conf', 'exec /usr/lib/tracker/tracker-store', 'TrackerStore', 'manual')):
            with self.subTest(path=path), patch.dict(self.data, {path: value}):
                self.assertIn(gap, self.rows()[key]['gaps'].split('|'))
        self.files['usr/bin/mservicemapper'] = file(b'other', mode=0o755)
        self.files.pop('usr/bin/tracker-control')
        self.assertIn('target', self.rows()['Mapper']['gaps'])
        self.assertIn('stop', self.rows()['TrackerStore']['gaps'])

    def test_paired_capture_rejects_misbound_stale_missing_and_failed_receipts(self):
        manifest = json.dumps(dict(mode='ui-check', sha256='image', probe='example')).encode()
        self.facts['manifest'] = audit.sha(manifest)
        (self.out/'manifest.json').write_bytes(manifest)
        ticket = self.out/'ui-check-requested'
        activation = dict(Mapper=dict(pid=20, state='active', exited=True, ready=False), resolved=True, tracker_stop='ok',
                          TrackerStore=dict(pid=15, state='active', exited=True, ready=True))
        ui = dict(upstart=dict(startup_signals=audit.original.STARTUP_SIGNALS), buses=dict(activation=activation))
        result = dict(paired_return=dict(slots_unchanged=True), retail_ui=ui)
        args = self.out, self.out/'status', self.out/'rootfs', self.facts, self.rows()
        with patch.object(audit.hardware, 'launch_mode', return_value='ui-check'), \
                patch.object(audit.verify, 'check_paired_return') as paired, \
                patch.object(audit.verify, 'main', return_value=result) as review:
            self.assertEqual(audit.capture_handoffs(*args), ('missing', {}))
            ticket.write_text('other\n')
            self.assertEqual(audit.capture_handoffs(*args), ('rejected', {}))
            ticket.write_text('image\n')
            paired.side_effect = ValueError('wrong return')
            self.assertEqual(audit.capture_handoffs(*args), ('rejected', {}))
            review.assert_not_called()
            paired.side_effect = None
            state, observations = audit.capture_handoffs(*args)
            self.assertEqual(state, 'verified')
            paired.assert_called_with(json.loads(manifest), self.out, self.out/'status')
            self.assertEqual(review.call_args.args[0], [str(self.out), '--rootfs', str(self.out/'rootfs'),
                             '--capture', str(self.out/'status'), '--check-shader', '--require-hardware',
                             '--probe', 'example'])
            self.assertEqual(observations, dict(session_started='published', runlevel_switch_done='published',
                             Mapper='later+exited+resolved', TrackerStore='ready+exited+stop'))
            activation.update(Mapper=dict(pid=0, state='idle', exited=False, ready=False), resolved=False)
            self.assertEqual(audit.capture_handoffs(*args)[1]['Mapper'], 'idle')
            activation['tracker_stop'] = 'error'
            self.assertEqual(audit.capture_handoffs(*args), ('failed', {}))
            review.side_effect = ValueError('hardware failed')
            self.assertEqual(audit.capture_handoffs(*args), ('failed', {}))
            (self.out/'manifest.json').write_bytes(manifest+b'\n')
            self.assertEqual(audit.capture_handoffs(*args), ('rejected', {}))

    def test_required_projection_exempts_only_the_baseline_and_preserves_reports(self):
        args = ['--rootfs', 'rootfs', '--image', 'before=a', '--image', f'after={self.out}/image',
                '--baseline', 'before', '--require-handoffs']
        before = (*self.image[:3], self.facts | dict(pr13_setup=None))
        with patch.object(audit, 'desktop', side_effect=[before, self.image]*3), \
                patch.object(audit, 'scan', return_value=(self.retail, self.stock, {}, 0)), \
                patch.object(audit, 'inventory', return_value=dict(retail_entries=1,
                             action_routes=dict(before={}, after={}))), \
                patch.object(audit, 'compare_defaults', return_value={}), \
                patch.object(audit, 'compare_startup', return_value={}), patch('builtins.print'):
            audit.main(args+['--out', str(self.out/'ok')])
            with self.assertRaisesRegex(ValueError, 'capture not verified'):
                audit.main(args+['--capture', 'after=missing', '--out', str(self.out/'missing')])
            result = json.loads((self.out/'missing/summary.json').read_bytes())
            self.assertEqual(result['handoffs']['after']['Mapper']['capture'], 'missing')
            self.files.pop('usr/bin/timed')
            with self.assertRaisesRegex(ValueError, 'incomplete handoffs'):
                audit.main(args+['--out', str(self.out/'gap')])
            self.assertTrue((self.out/'gap/handoffs.tsv').is_file())
            for extra in (['other=c'], ['after=a', 'after=b']):
                with self.assertRaisesRegex(ValueError, 'one capture'):
                    audit.main(args+['--out', str(self.out/'bad')]+[f'--capture={item}' for item in extra])


class ActionRoutesTest(unittest.TestCase):
    def setUp(self):
        self.out = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.gallery = 'galleryserviceaction.desktop'
        self.playlist = 'musicsuiteplaylistinterface.desktop'
        self.plugin = media.PLUGINS+'lib'+media.GALLERY+'.so'
        self.bus = 'etc/dbus-1/session.conf'
        self.texts = {media.CACHE: 'cache', media.DEFAULTS: '',
                      session_services.MAPPER_SERVICE: 'Name=com.nokia.MServiceFw\nExec=/usr/bin/mservicemapper'}
        for target, (service, method, count) in media.ACTIONS.items():
            self.texts[media.DEFAULTS] += ''.join(f'{target}/{i}={target}\n' for i in range(count))
            name = '' if service == media.GALLERY else 'X-Maemo-Service='+service+'\n'
            self.texts[media.APPS+target] = name+'X-Maemo-Method='+method+'\nNotShowIn=X-MeeGo;'
            program, bus = media.SERVICES[service]
            self.texts[media.BUS+bus] = f'Name={service}\nExec=/usr/bin/invoker /usr/bin/{program}'
            self.texts[media.PLUGINS+service+'.xml'] = (
                f'<xml><name>{service}</name><filepath>/{media.PLUGINS}lib{service}.so</filepath>'
                f'<interface><name>{method.rpartition(".")[0]}</name></interface></xml>')
        self.retail = dict.fromkeys((*media.mounts(True), session_services.MAPPER, 'usr/bin/invoker',
                                    'usr/bin/gallery', 'usr/bin/music-suite', 'usr/share/mime/mime.cache',
                                    'usr/lib/libcontentaction.so.0'), file(mode=0o755))
        self.retail.update({path: file(text.encode()) for path, text in self.texts.items()})
        self.retail[media.ALIAS] = link('../file/magic.mgc')
        self.data = self.texts | {self.bus:
            '<busconfig><servicedir>/usr/share/dbus-1/services</servicedir><policy context="default">'
            '<allow user="user"/><allow send_destination="*"/><allow own="com.nokia.MServiceFw"/>'+
            ''.join(f'<allow own="{s}"/>' for s in media.SERVICES)+'</policy></busconfig>'}
        self.files = self.retail | {'lib/libtest.so': file()}
        self.files['lib/libcontentaction.so.0'] = self.files.pop('usr/lib/libcontentaction.so.0')
        self.image = (self.files, {}, self.data, dict(pr13_media=True, probe='media'))
        self.needed = {self.plugin: ['libtest.so']}

    def rows(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        return audit.default_routes(directory, self.retail, self.texts, self.needed, {'new': self.image})['new']

    def test_compare_missing_bound_and_packed(self):
        paths = media.mounts(True)
        old = ({p: f for p, f in self.files.items() if p not in paths and p != media.ALIAS},
               {}, {p: v for p, v in self.data.items() if p not in paths}, {})
        layer = (*[d.copy() for d in old[:3]], dict(layer=dict(media=list(paths)), probe='media'))
        audit.project_layer(self.retail, self.texts, self.needed, layer)
        rows = audit.default_routes(self.out, self.retail, self.texts, self.needed,
                                    {'old': old, 'layer': layer, 'packed': self.image})
        for label, source in [('old', 'absent'), ('layer', 'read-only-bind'), ('packed', 'packaged')]:
            self.assertEqual({r['source'] for r in rows[label].values()}, {source})
            self.assertEqual({r['state'] for r in rows[label].values()}, {'gap' if label == 'old' else 'projected'})
        gallery = rows['old'][self.gallery]
        self.assertEqual(gallery['first_gap'], 'target:'+media.APPS+self.gallery)
        self.assertIn('plugin:'+self.plugin, gallery['gaps'])
        self.assertEqual(gallery['match'], 'mservice')
        self.assertEqual(len(read_rows(self.out, 'action-routes')), 9)

    def test_missing_media_inputs_report_the_first_broken_edge(self):
        for path, kind in (
                (media.APPS+self.gallery, 'target'), (media.CACHE, 'table'),
                (media.PLUGINS+media.GALLERY+'.xml', 'xml'), (self.plugin, 'plugin'),
                (session_services.MAPPER, 'program'), ('usr/bin/invoker', 'program'),
                ('usr/bin/gallery', 'program'), (media.TOOL, 'client'), (media.MAGIC, 'runtime'),
                (media.EXTRACTOR, 'runtime'), (media.ALIAS, 'link')):
            with self.subTest(path=path), patch.dict(self.files):
                del self.files[path]
                target = self.playlist if kind in ('link', 'runtime') else self.gallery
                self.assertEqual(self.rows()[target]['first_gap'], kind+':'+path)
        del self.files['lib/libtest.so']
        self.assertEqual(self.rows()[self.gallery]['first_gap'], 'needed:'+self.plugin+':libtest.so')
        del self.files['lib/libcontentaction.so.0']
        self.assertEqual(self.rows()[self.gallery]['first_gap'], 'client:usr/lib/libcontentaction.so.0')

    def test_rewritten_registration_permissions_and_alias(self):
        activation = media.BUS+media.SERVICES[media.GALLERY][1]
        for key, value, expected in (
                (media.DEFAULTS, self.data[media.DEFAULTS].replace(self.gallery+'/0=', 'other='),
                 'trigger:'+self.gallery+'/0'),
                (self.bus, self.data[self.bus].replace(media.GALLERY, 'other'), 'policy:'+media.GALLERY),
                (self.bus, self.data[self.bus].replace('services', 'elsewhere'), 'directory:com.nokia.MServiceFw'),
                (activation, self.data[activation]+' --other', 'activation:'+activation),
                (media.BUS+'duplicate.service', self.data[activation], 'activation:'+media.GALLERY)):
            with self.subTest(key=key), patch.dict(self.data, {key: value}):
                self.assertEqual(self.rows()[self.gallery]['first_gap'], expected)
        self.files[media.ALIAS] = link('/'+media.MAGIC)
        self.files['usr/bin/gallery'] = file(mode=0o644)
        rows = self.rows()
        self.assertEqual(rows[self.gallery]['first_gap'], 'mode:usr/bin/gallery')
        self.assertEqual(rows[self.playlist]['first_gap'], 'link:'+media.ALIAS)

    def test_session_file_modes_use_the_applicable_class(self):
        self.files['usr/bin/gallery'] = file(mode=0o700)
        self.files[self.plugin] = file(mode=0o600)
        self.assertEqual(self.rows()[self.gallery]['first_gap'], 'mode:'+self.plugin)
        self.files[self.plugin].gid = 1000
        self.files[self.plugin].mode = 0o100640
        self.assertEqual(self.rows()[self.gallery]['first_gap'], 'mode:usr/bin/gallery')
        self.files['usr/bin/gallery'].uid = 1000
        self.assertEqual(self.rows()[self.gallery]['state'], 'projected')
        self.files['usr/bin/gallery'].mode = 0o100455
        self.assertEqual(self.rows()[self.gallery]['first_gap'], 'mode:usr/bin/gallery')
        self.files['lib/libtest.so'] = file(mode=0o600)
        self.assertEqual(self.rows()[self.gallery]['first_gap'], 'needed:'+self.plugin+':libtest.so')

    def test_exec_must_identify_the_program(self):
        path = media.APPS+'custom.desktop'
        self.texts[media.DEFAULTS] += 'application/sample=custom.desktop\n'
        self.data[media.DEFAULTS] = self.texts[media.DEFAULTS]
        for command in ('', 'relative', 'relative /usr/bin/gallery', 'invoker --type=m'):
            with self.subTest(command=command):
                self.data[path] = self.texts[path] = 'Exec='+command
                self.files[path] = self.retail[path] = file(self.texts[path].encode())
                row = self.rows()['custom.desktop']
                self.assertEqual(row['state'], 'unresolved')
                self.assertIn('exec:'+path, row['retail_unresolved'])

    def test_service_launch_keeps_the_desktop_exec_but_checks_the_activation_programs(self):
        name = 'web-search-generic.desktop'
        path = media.APPS+name
        service = media.BUS+'com.nokia.browser.service'
        self.texts[media.DEFAULTS] += 'x-maemo-urischeme/x-web-search='+name+'\n'
        self.data[media.DEFAULTS] = self.texts[media.DEFAULTS]
        self.data[self.bus] = self.data[self.bus].replace('</policy>', '<allow own="com.nokia.browser"/></policy>')
        entry = 'Type=Application\nX-Maemo-Service=com.nokia.browser\nExec=/usr/bin/browser\n'
        command = 'Name=com.nokia.browser\nExec=/usr/bin/invoker --type=m /usr/bin/grob -prestart'
        for source, text in ((path, entry), (service, command)):
            self.data[source] = self.texts[source] = text
            self.files[source] = self.retail[source] = file(text.encode())
        self.files['usr/bin/grob'] = self.retail['usr/bin/grob'] = file(mode=0o755)
        audit.default_routes(self.out, self.retail, self.texts, self.needed, {'new': self.image})
        row, = [r for r in read_rows(self.out, 'action-routes') if r['target'] == name]
        self.assertEqual(row['desktop_exec'], '/usr/bin/browser')
        self.assertEqual(row['programs'], 'usr/bin/invoker|usr/bin/grob')
        self.assertEqual((row['state'], row['retail_unresolved']), ('projected', ''))
        for program in ('usr/bin/invoker', 'usr/bin/grob'):
            with self.subTest(program=program), patch.dict(self.files):
                del self.files[program]
                self.assertEqual(self.rows()[name]['first_gap'], 'program:'+program)
        with patch.dict(self.data, {service: command.replace('grob', 'browser')}):
            self.assertEqual(self.rows()[name]['first_gap'], 'activation:'+service)
        for field in ('X-Maemo-Method=com.nokia.browser.open', 'X-Maemo-Method=', 'X-Osso-Service=other'):
            with self.subTest(field=field):
                self.data[path] = self.texts[path] = entry+field
                self.files[path] = self.retail[path] = file(self.texts[path].encode())
                self.assertEqual(self.rows()[name]['retail_unresolved'], 'usr/bin/browser')

    def test_bus_interface_is_distinct_from_a_bus_name_and_ambiguous_candidates_are_retained(self):
        name = 'show.desktop'
        self.texts[media.APPS+name] = 'X-Maemo-Method=example.MessagingIf.show'
        service = media.BUS+'message.service'
        self.texts[service] = 'Name=example.Messaging\nInterface=example.MessagingIf\nExec=/usr/bin/example'
        row = dict(action_routes.declarations(self.texts, [name]))[name]
        self.assertEqual((row.match, row.service), ('bus-interface', 'example.Messaging'))
        self.texts[media.BUS+'other.service'] = self.texts[service].replace('Messaging\n', 'Other\n')
        row = dict(action_routes.declarations(self.texts, [name]))[name]
        self.assertEqual((row.match, row.service, row.candidates),
                         ('ambiguous', '', ('example.Messaging', 'example.Other')))
        self.texts[media.DEFAULTS] += 'x/search=search.desktop\n'
        self.texts[media.APPS+'search.desktop'] = 'Exec=/usr/bin/browser'
        self.retail[media.APPS+'search.desktop'] = file(b'Exec=/usr/bin/browser')
        search = self.rows()['search.desktop']
        self.assertEqual(search['retail_unresolved'], 'usr/bin/browser')
        self.assertNotIn('program:usr/bin/browser', search['gaps'])

    def test_required_actions_ignore_only_named_reference_and_preserve_summary(self):
        old = (*self.image[:3], {})
        args = ['--rootfs', 'rootfs', '--image', 'before=a', '--image', 'after=b', '--baseline', 'before']
        for mode, target in [('media', self.gallery), ('local_actions', local.MESSAGE)]:
            marker = 'pr13_'+mode
            flag = '--require-'+mode.replace('_', '-')
            routes = dict(before={}, after=self.rows() | {t: dict(state='projected') for t in local.ACTIONS})
            candidate = (*old[:3], self.image[3] | {marker: True})
            with self.subTest(mode=mode), patch.object(audit, 'desktop', side_effect=[old]*5+[candidate]), \
                    patch.object(audit, 'scan', return_value=(self.retail, self.texts, {}, 0)), \
                    patch.object(audit, 'inventory', return_value=dict(retail_entries=1, action_routes=routes)), \
                    patch.object(audit, 'handoffs', return_value=dict(before={}, after={})), \
                    patch.object(audit, 'compare_defaults', return_value={}), \
                    patch.object(audit, 'compare_startup', return_value={}), patch('builtins.print'):
                audit.main(args+[flag, '--out', str(self.out/(mode+'-ok'))])
                del routes['after'][target]
                for case, options in [('required', [flag]), ('automatic', [])]:
                    out = self.out/(mode+'-'+case)
                    with self.assertRaisesRegex(ValueError, 'incomplete .* routes for after'):
                        audit.main(args+options+['--out', str(out)])
                    self.assertTrue((out/'summary.json').is_file())

    def test_baseline_rejects_regressions_past_the_desktop_entry(self):
        old = (*self.image[:3], {})
        args = ['--rootfs', 'rootfs', '--image', 'before=a', '--image', 'after=b', '--baseline', 'before']
        before = {'existing.desktop': dict(state='projected'), 'missing.desktop': dict(state='gap')}
        routes = dict(before=before, after=before.copy())
        with patch.object(audit, 'desktop', return_value=old), \
                patch.object(audit, 'scan', return_value=(self.retail, self.texts, {}, 0)), \
                patch.object(audit, 'inventory', return_value=dict(retail_entries=1, action_routes=routes)), \
                patch.object(audit, 'handoffs', return_value=dict(before={}, after={})), \
                patch.object(audit, 'compare_defaults', return_value={}), \
                patch.object(audit, 'compare_startup', return_value={}), patch('builtins.print'):
            audit.main(args+['--out', str(self.out/'same')])
            for state in ('gap', 'unresolved'):
                routes['after']['existing.desktop'] = dict(state=state)
                routes['after']['missing.desktop'] = dict(state='projected')
                with self.assertRaisesRegex(ValueError, 'action regression'):
                    audit.main(args+['--out', str(self.out/state)])
                result = json.loads((self.out/state/'summary.json').read_bytes())
                self.assertEqual(result['action_regressions'], {'after': ['existing.desktop']})


class LocalActionsTest(unittest.TestCase):
    def setUp(self):
        self.bus = 'etc/dbus-1/session.conf'
        self.sms = local.SERVICES[local.MESSAGING][1]
        self.inbox = media.BUS+'com.nokia.messaging-ui.service'
        self.texts = {
            media.DEFAULTS: '', media.CACHE: '',
            session_services.MAPPER_SERVICE: 'Name=com.nokia.MServiceFw\nExec=/usr/bin/mservicemapper',
            session_services.STORE_SERVICE: 'Name=org.freedesktop.Tracker1\nExec=/usr/lib/tracker/tracker-store',
            local.XML: f'<service><name>{local.CONTACTS}</name><filepath>/{local.PLUGIN}</filepath>'
                       '<interface><name>com.nokia.maemo.meegotouch.ContactsInterface</name></interface></service>',
        }
        apps = []
        for target, (name, method, defaults, mimes) in local.ACTIONS.items():
            program, service = local.SERVICES[name]
            apps.append(program)
            alias = local.APP_NAMES[target]
            self.texts[media.DEFAULTS] += ''.join(f'{key}={target}\n' for key in sorted(defaults))
            self.texts[media.CACHE] += ''.join(f'{key}={target};\n' for key in sorted(mimes))
            self.texts[media.APPS+target] = ('NotShowIn=X-MeeGo;\nX-Maemo-Method='+method+
                                          '\nMimeType='+';'.join(sorted(mimes))+';')
            command = f'Exec=/usr/bin/invoker --type=m /{program} -prestart'
            self.texts[service] = f'Name={name}\nInterface={method.rpartition(".")[0]}\n'+command
            self.texts[media.BUS+alias+'.service'] = f'Name={alias}\nInterface=com.nokia.MApplicationIf\n'+command
            self.texts[media.APPS+Path(program).name+'.desktop'] = 'X-Maemo-Service='+alias
        self.retail = {path: file(text.encode()) for path, text in self.texts.items()}
        for path in (*apps, 'usr/bin/invoker', media.TOOL, session_services.MAPPER, session_services.STORE):
            self.retail[path] = file(mode=0o755)
        for path in (local.PLUGIN, local.TRACKER, local.HIGHLIGHT, 'usr/share/mime/mime.cache'):
            self.retail[path] = file()
        self.files = self.retail.copy()
        for lib in ('libcontentaction.so.0', 'libmaemomeegotouchcontactsinterface.so.1', 'libmessagingif0.so.0',
                    'libcommhistory.so.0'):
            self.files['lib/'+lib] = self.retail['usr/lib/'+lib] = file(lib.encode())
        names = ('com.nokia.MServiceFw', 'org.freedesktop.Tracker1', *local.SERVICES, *local.APP_NAMES.values())
        self.policy = ('<busconfig><servicedir>/usr/share/dbus-1/services</servicedir><policy context="default">'
                       '<allow user="user"/><allow send_destination="*"/>'+
                       ''.join(f'<allow own="{name}"/>' for name in names))
        call = 'send_destination="com.nokia.Messaging" send_type="method_call"'
        scope = call+' send_interface="com.nokia.MessagingIf"'
        self.deny = f'<deny {scope}/>'
        self.allow = f'<allow {scope} send_path="/" send_member="showMessage"/>'
        self.ping = f'<allow {call} send_path="/" send_member="ping"/>'
        self.data = self.texts | {self.bus: self.policy+self.deny+self.allow+self.ping+'</policy></busconfig>'}
        self.facts = dict(pr13_local_actions=True, radio='offline', probe='local_actions')

    def rows(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        image = (self.files, {}, self.data, self.facts)
        return audit.default_routes(directory, self.retail, self.texts, {}, {'candidate': image})['candidate']

    def test_defaults_and_cached_triggers_have_different_scopes(self):
        rows = self.rows()
        for target, counts in ((local.CONTACT, (4, 6)), (local.MESSAGE, (1, 3))):
            row = rows[target]
            self.assertEqual(row['state'], 'projected', row)
            self.assertEqual((len(row['keys'].split('|')), len(row['mime_keys'].split('|'))), counts)
            self.assertNotEqual(row['service'], row['app_service'])
            for field, path, kind in (('keys', media.DEFAULTS, 'trigger'), ('mime_keys', media.CACHE, 'mime')):
                for key in row[field].split('|'):
                    with self.subTest(key=key), patch.dict(self.data, {path: self.data[path].replace(key+'=', 'wrong=')}):
                        self.assertEqual(self.rows()[target]['first_gap'], kind+':'+key)
        self.assertEqual(rows[local.MESSAGE]['match'], 'bus-interface')
        self.assertEqual(rows[local.CONTACT]['match'], 'mservice')

    def test_daily_already_has_messaging_activation_but_still_needs_both_targets(self):
        self.facts = dict(radio='daily')
        self.data[self.bus] = self.policy+'<allow own="com.nokia.Messaging.Context"/></policy></busconfig>'
        self.files['usr/share/telepathy/clients/Messaging.client'] = file()
        del self.files[media.TOOL]
        self.assertEqual({row['state'] for row in self.rows().values()}, {'projected'})
        for target in local.ACTIONS:
            del self.files[media.APPS+target]
        self.assertEqual(self.rows()[local.MESSAGE]['gaps'], 'target:'+media.APPS+local.MESSAGE)
        self.assertEqual(self.rows()[local.CONTACT]['gaps'], 'target:'+media.APPS+local.CONTACT)

    def test_conflicting_or_missing_registration_cannot_fall_back_to_the_same_program(self):
        for path, value, target in (
                (self.sms, self.data[self.inbox], local.MESSAGE),
                (self.sms, self.data[self.sms].replace('MessagingIf', 'MApplicationIf'), local.MESSAGE),
                (self.inbox, self.data[self.sms], local.MESSAGE),
                (media.BUS+'dup.service', self.data[self.sms].replace('Name=com.nokia.Messaging', 'Name=other'),
                 local.MESSAGE),
                (media.BUS+'dup.service', 'Name=com.nokia.Messaging\nExec=/usr/bin/other', local.MESSAGE),
                (media.PLUGINS+'other.xml', self.data[local.XML], local.CONTACT),
                (local.XML, self.data[local.XML].replace('ContactsInterface', 'Other'), local.CONTACT)):
            with self.subTest(path=path), patch.dict(self.data, {path: value}):
                self.assertEqual(self.rows()[target]['state'], 'gap')

    def test_per_target_inputs_and_actual_client_modes(self):
        for target, paths in (
                (local.CONTACT, (local.HIGHLIGHT, local.PLUGIN, 'lib/libmaemomeegotouchcontactsinterface.so.1')),
                (local.MESSAGE, (local.TRACKER, session_services.STORE, self.inbox, 'lib/libmessagingif0.so.0',
                                 'lib/libcommhistory.so.0'))):
            for path in paths:
                with self.subTest(path=path), patch.dict(self.files, {path: file(b'wrong')}):
                    rows = self.rows()
                    self.assertEqual(rows[target]['state'], 'gap')
                    self.assertEqual(rows[next(t for t in rows if t != target)]['state'], 'projected')
        for path in (session_services.MAPPER, media.TOOL, 'usr/bin/invoker', 'lib/libcontentaction.so.0'):
            with self.subTest(path=path), patch.dict(self.files, {path: file(mode=0o700)}):
                self.assertEqual({row['state'] for row in self.rows().values()}, {'gap'})

    def test_offline_scope_and_rule_order(self):
        allowed = self.deny+self.allow+self.ping
        for rules in ('', self.allow+self.deny+self.ping, self.deny+self.allow,
                      allowed.replace('showMessage', 'other'), allowed.replace('ping', 'Ping'),
                      allowed.replace('send_path="/"', '', 1), allowed.replace('send_member="ping"', ''),
                      allowed.replace(self.ping, self.ping.replace('send_path="/"', 'send_path="/other"')),
                      allowed.replace(self.ping, self.allow.replace('showMessage', 'ping')),
                      allowed+'<allow send_destination="*"/>',
                      allowed+'<allow own="com.nokia.Messaging.Context"/>',
                      allowed+'<allow own="org.freedesktop.Telepathy.Client.Messaging"/>'):
            with self.subTest(rules=rules), patch.dict(self.data, {self.bus: self.policy+rules+'</policy></busconfig>'}):
                self.assertEqual(self.rows()[local.MESSAGE]['state'], 'gap')
        self.files['usr/share/telepathy/clients/Messaging.client'] = file()
        self.assertEqual(self.rows()[local.MESSAGE]['first_gap'], 'transport:'+local.MESSAGING)


class OverlayTest(unittest.TestCase):
    def setUp(self):
        self.out = Path(self.enterContext(tempfile.TemporaryDirectory()))
        # Exercise lost triggers even when the board keeps their original jobs.
        self.enterContext(patch.dict(exclusions.EXCLUDED_JOBS, {
            path: exclusions.Exclusion(path, 'board-superseded-early', 'Synthetic lost trigger', 'Restore in fixture')
            for path in ('etc/init/sysconfig-early.conf', 'etc/init/group-console.conf', 'etc/init/runlevel-switch.conf')
        }))
        self.games = sorted(e.path for e in exclusions.OPTIONAL_GAMES)
        self.masks = exclusions.whiteout_paths(excluded_games=self.games)
        self.service = 'usr/share/dbus-1/services/sample.service'
        self.policy = 'etc/dbus-1/session.d/sample.conf'
        self.target = media.APPS+'sample.desktop'
        self.texts = {
            'etc/init.conf': 'mandatory /etc/init/bme.conf\nmandatorybinary /sbin/reboot',
            'etc/init/sysconfig-early.conf': 'start on startup',
            'etc/init/group-console.conf': 'start on stopped sysconfig-early\nstart tracker-init || true',
            'etc/init/runlevel-switch.conf': 'initctl emit --no-wait ohm-running',
            'etc/init/group-dbus.conf': 'start on runlevel [25]\nstart sysconfig-middle\nstart no-bme || true',
            'etc/init/group-x.conf': 'start on started stserver-normal\nstart sgx\nstart xomap',
            'etc/init/tracker-init.conf': 'task',
            'etc/init/xomap.conf': 'respawn',
            'etc/init/xsession.conf': 'start on started xomap and stopped tracker-init',
            'etc/init/xsession/mwelcome.conf': 'start on CELLUI_READY and ohm-running and GROUP_DESKTOP_DONE',
            'etc/init/xsession/group-load-launcher.conf': '/etc/init/xsession/load-launcher.sh 0 1 xsession bugreporter',
            'etc/dbus-1/system.conf': '<busconfig><includedir>system.d</includedir></busconfig>',
            'etc/dbus-1/system.d/hal.conf': '<busconfig><policy><allow own="masked"/></policy></busconfig>',
            'etc/dbus-1/session.conf': '<busconfig><standard_session_servicedirs/><includedir>session.d</includedir>'
                                      '<include ignore_missing="yes">session-local.conf</include></busconfig>',
            self.policy: '<busconfig><policy><allow own="old"/></policy></busconfig>',
            self.service: 'Name=sample\nExec=/usr/bin/sample',
            self.target: 'Exec=/usr/bin/sample',
            media.DEFAULTS: 'x/test=sample.desktop\n', media.CACHE: 'x/test=sample.desktop;\n',
            'var/lib/dpkg/status': '',
        }
        self.retail = {path: file() for path in self.masks}
        self.retail.update({path: file(text.encode()) for path, text in self.texts.items()})
        self.retail.update({'usr/bin/sample': file(mode=0o755), self.games[0]+'/data': file(),
                            self.games[0]+'-other/data': file()})
        self.data = {
            'etc/board-jobs/xsession.conf': 'start on outer-only',
            'etc/pr13.whiteouts': '\n'.join(self.masks)+'\n',
            'pr13-board/etc/init.conf': 'mandatory /etc/init/group-dbus.conf\nmandatorybinary /usr/bin/sample',
            'pr13-board/'+self.policy: '<busconfig><policy><allow own="sample"/></policy></busconfig>',
            'pr13-board/etc/dbus-1/session-local.conf': '<busconfig><policy><allow own="local"/></policy></busconfig>',
            'pr13-board/'+self.service: 'Name=sample\nExec=/usr/bin/other',
            'pr13-board/etc/init/group-dbus.conf': self.texts['etc/init/group-dbus.conf']+'\n# board',
        }
        self.files = {path: file(text.encode()) for path, text in self.data.items()}
        self.facts = dict(layer=dict(excluded_games=self.games), upstart='networks',
                          overlay=dict(whiteouts=len(self.masks), excluded_games=self.games))
        self.image = (self.files, {'bin/outer-only': 'usr/bin/sample'}, self.data, self.facts)

    def test_desktop_reads_guest_bus_policies_without_outer_system_bus(self):
        # Keep the early session client configuration distinct from the guest.
        session, system = ('etc/dbus-1/'+bus+'.conf' for bus in ('session', 'system'))
        tree = audit.image.Tree()
        tree.file('init', b'init')
        tree.file('bin/screen-service', b'screen')
        tree.file(session, b'<busconfig><policy><allow own="outer"/></policy></busconfig>')
        tree.file('pr13-board/'+system, b'<busconfig><policy><allow own="guest"/></policy></busconfig>')
        for name, text in self.data.items():
            tree.file(name, text.encode())
        boot = bytes(12)
        wire = audit.zlib.compress(b'x', wbits=31)
        tree.file(audit.hardware.BOOT, f'{audit.sha(wire)} {len(wire)} 1\n644 1 /lib/demo\n'.encode())
        (self.out/'boot.img').write_bytes(boot)
        (self.out/'manifest.json').write_bytes(b'{}')
        meta = dict(kernel_release='7.3.9-test', sha256=audit.sha(boot), mode='panel', chinese=True,
                    sources={}, compression='xz', hardware=dict(desktop=True, mcompositor=True, seconds=120),
                    pr13_layer=self.facts['layer'])
        with patch.object(audit.verify, 'check_retail_build', return_value=(meta, None, 0)), \
                patch.object(audit.image, 'verified_tree', return_value=tree), \
                patch.object(audit.hardware, 'wire_bytes', return_value=wire):
            for profile in (dict(offline=True), dict(offline=True, boot_files=1),
                            dict(offline=False, boot_files=1)):
                meta['pr13_overlay'] = self.facts['overlay'] | profile
                image = audit.desktop(self.out, None)
                placement = audit.project_overlay(self.retail, self.texts, image)
                self.assertEqual(placement[session], 'retail-lower')
                self.assertEqual(placement[system], 'board-override')
                self.assertEqual(image[2][session], self.texts[session])
                self.assertTrue(audit.declares_owner(audit.bus_config(image[2], 'system'), 'guest'))
                self.assertFalse(audit.declares_owner(audit.bus_config(image[2], 'session'), 'outer'))
                coverage = audit.overlay_coverage(self.retail, image[3])
                self.assertEqual(coverage['whiteout_paths'], len(self.masks))
            # A legacy additive archive still needs both local configurations.
            del meta['pr13_overlay'], meta['pr13_layer']
            with self.assertRaisesRegex(ValueError, 'unknown target'):
                audit.desktop(self.out, None)
            tree.link(system, '/'+session)
            self.assertEqual(audit.desktop(self.out, None)[2][system], tree.resolve(session).decode())

    def test_missing_guest_policy_never_falls_back_to_outer_configuration(self):
        path = 'etc/dbus-1/system.conf'
        self.files[path] = self.retail.pop(path)
        self.data[path] = self.texts.pop(path)
        with self.assertRaisesRegex(ValueError, 'missing merged D-Bus configuration'):
            audit.project_overlay(self.retail, self.texts, self.image)

    def test_inventory_uses_merged_root_for_jobs_policies_services_and_apps(self):
        self.facts['native_event_markers'] = audit.native_event_markers(
            b'runlevel\0RUNLEVEL=2\0PREVLEVEL=N\0ohm-running\0/run/up-ohm\0fajita-x-ready\0')
        self.assertEqual(self.facts['native_event_markers'], ['fajita-x-ready', 'ohm-running', 'runlevel'])
        self.assertFalse(audit.native_event_markers(b'runlevel\0ohm-running\0fajita-x-ready-later\0'))
        result = audit.inventory(self.out, self.retail, self.texts, {}, len(self.retail), {'ram': self.image})
        self.assertNotIn('etc/board-jobs/xsession.conf', self.files)
        self.assertNotIn('bin/outer-only', self.image[1])
        self.assertEqual(result['effective_jobs']['ram']['adapted'], 1)
        self.assertEqual(result['activation']['session']['ram']['declared_with_rule'], 1)
        self.assertEqual(result['activation']['system']['ram']['explicit'], 0)
        self.assertEqual(read_rows(self.out, 'activation-overrides')[0]['effective_exec'], '/usr/bin/other')
        self.assertEqual(result['associations']['defaults.list']['ram']['no_target'], 0)
        self.assertEqual(result['action_routes']['ram']['sample.desktop']['source'], 'retail-lower')
        placement = {r['path']: r['placement'] for r in read_rows(self.out, 'coverage-ram')}
        self.assertEqual(placement[self.games[0]+'/data'], 'pruned-game')
        self.assertEqual(placement[self.games[0]+'-other/data'], 'retail-lower')
        self.assertEqual(placement['etc/init/bme.conf'], 'whiteout')
        self.assertEqual(placement[self.policy], 'board-override')
        self.assertEqual(placement['etc/dbus-1/session-local.conf'], 'board-added')
        self.assertEqual({r.get('own') for r in audit.bus_config(self.data, 'session').iter('allow')},
                         {'sample', 'local'})
        first = self.facts['first_job_gaps']
        self.assertNotIn('etc/init.conf', first)
        self.assertEqual(first['startup']['missing'], 'sysconfig-early')
        self.assertEqual(first['group-dbus']['missing'], 'sysconfig-middle')
        self.assertEqual(first['group-x']['condition'], 'started stserver-normal')
        self.assertEqual(first['xsession']['missing'], 'group-console')
        self.assertEqual(first['xsession/mwelcome']['missing'], 'runlevel-switch')
        self.assertEqual(first['xsession/mwelcome']['init_marker'], 'ohm-running')
        self.assertEqual(first['xsession']['init_marker'], '')
        skipped = {r['missing_job_reference']: r['relation'] for r in read_rows(self.out, 'overlay-job-gaps')
                   if not r['first']}
        self.assertEqual(skipped['no-bme'], 'optional-start')
        self.assertEqual(skipped['xsession/bugreporter'], 'launcher')

    def test_mandatory_and_lost_event_edges_follow_actual_overrides(self):
        self.files.pop('pr13-board/etc/init.conf')
        audit.project_overlay(self.retail, self.texts, self.image)
        self.data['etc/init/adapter.conf'] = 'start on startup\nstart tracker-init\ninitctl emit ohm-running'
        gaps = list(audit.overlay_job_gaps(self.files, self.texts, self.data))
        self.assertEqual([(k, p) for name, k, p, _ in gaps if name == 'etc/init.conf'],
                         [('mandatory', 'etc/init/bme.conf'), ('mandatorybinary', 'sbin/reboot')])
        self.assertFalse({'startup', 'xsession', 'xsession/mwelcome'} & {name for name, *_ in gaps})

    def test_unreviewed_mask_or_board_collision_is_not_counted_as_coverage(self):
        with patch.dict(self.data, {'etc/pr13.whiteouts': self.data['etc/pr13.whiteouts']+'usr/bin/sample\n'}):
            with self.assertRaisesRegex(ValueError, 'whiteouts'):
                audit.project_overlay(self.retail, self.texts, self.image)
        self.files['pr13-board/etc/init/bme.conf'] = file()
        with self.assertRaisesRegex(ValueError, 'excluded path'):
            audit.project_overlay(self.retail, self.texts, self.image)

    def test_merged_jobs_are_exactly_retail_minus_registered_exclusions(self):
        extra = 'pr13-board/etc/init/foreign.conf'
        with patch.dict(self.files, {extra: file()}), patch.dict(self.data, {extra: 'task'}), \
                self.assertRaisesRegex(ValueError, 'overlay job declaration'):
            audit.project_overlay(self.retail, self.texts, self.image)
        with patch.dict(self.texts), self.assertRaisesRegex(ValueError, 'overlay job declaration'):
            del self.texts['etc/init/xomap.conf']
            audit.project_overlay(self.retail, self.texts, self.image)


class InventoryTest(unittest.TestCase):
    def test_inode_walk_and_non_ascii_names(self):
        fs = Mock()
        fs.read.side_effect = ['/2/040755/0/0/.//\n/6/040755/0/0/系统 dir//\n',
                               '/6/040755/0/0/.//\n/7/100644/1/2/a b/4/\n/7/100644/1/2/hardlink/4/\n']
        rows = list(audit.walk(fs))
        self.assertEqual([p for p, _, _ in rows], ['系统 dir', '系统 dir/a b', '系统 dir/hardlink'])
        self.assertEqual([n for _, n, _ in rows], [6, 7, 7])
        self.assertEqual(rows[1][2].gid, 2)
        fs.read.assert_called_with('ls -p <6>')
        fs.read.side_effect = ['/2/040755/0/0/.//\n/2/040755/0/0/cycle//\n']
        with self.assertRaisesRegex(ValueError, 'repeated directory'):
            list(audit.walk(fs))
        fs.read.side_effect = ['']
        with self.assertRaisesRegex(ValueError, 'missing directory'):
            list(audit.walk(fs))

    def test_link_targets_are_not_host_paths(self):
        fs = Mock()
        fs.read.side_effect = ['Fast link dest: "abc"\n', 'EXTENTS:\n']
        items = {3: link('abc'), 4: link('../bin/foo')}
        with patch.object(audit, 'read_originals', return_value=[b'../bin/foo']) as read:
            audit.archive_links(fs, items)
            read.assert_called_once_with(fs.fs, [(4, 10)])
        self.assertEqual(items[4].digest, audit.sha(b'../bin/foo'))
        tree = {'bin/foo': file(), 'lib/abc': items[4], 'lib/alias': items[3],
                'loop': link('/loop'), 'dangling': link('/bin/sh')}
        self.assertEqual(audit.resolve(tree, 'lib/alias'), 'bin/foo')
        self.assertIsNone(audit.resolve(tree, 'loop'))
        self.assertIsNone(audit.resolve(tree, 'dangling'))

    def test_path_categories(self):
        self.assertEqual(audit.compare(None, None), '')
        self.assertEqual(audit.compare(None, file()), 'added')
        self.assertEqual(audit.compare(file(), None), 'absent')
        self.assertEqual(audit.compare(file(), link('/old')), 'type')
        self.assertEqual(audit.compare(link('a'), link('b')), 'changed')
        self.assertEqual(audit.compare(file(), file(b'b')), 'changed')
        self.assertEqual(audit.compare(file(), file(mode=0o755)), 'metadata')
        self.assertEqual(audit.compare(file(), file()), 'same')
        directory = audit.File(stat.S_IFDIR | 0o755)
        self.assertEqual(audit.compare(directory, audit.File(directory.mode, digest=audit.sha(b''))), 'same')
        self.assertEqual(audit.compare(directory, audit.File(directory.mode, uid=1)), 'metadata')

    def test_hardware_plan_rejects_truncation_and_escapes(self):
        wire = b'wire'
        plan = audit.hardware.descriptor(wire, [('lib/a b', b'hi')])
        records = list(audit.unpack_extension(plan, b'hi', wire))
        self.assertEqual((records[0][0], records[0][2]), ('lib/a b', b'hi'))
        for bad in (plan.replace(b'lib/', b'../'), plan.replace(b' 2 /', b' 1 /'),
                    plan.replace(b' 2 /', b' 5 /'), plan[1:]):
            with self.assertRaises(ValueError):
                list(audit.unpack_extension(bad, b'hi', wire))

    def test_job_chain_and_dynamic_launch(self):
        self.assertEqual(len(audit.review_queues()), 147)
        self.assertEqual(audit.job('start   on  startup\n/etc/init/xsession/load-launcher.sh\t0   1 xsession \\\n'
                                   '\talpha  beta\ninitctl   start\t--no-wait  direct || true')[0:4],
                         ['startup', '', '', 'direct|xsession/alpha|xsession/beta'])
        self.assertEqual(audit.job('start on A and B\nstop on C\nrespawn\nstart --no-wait xsession/p\n'
                                   '# start phantom\ninitctl emit --no-wait DONE'),
                         ['A and B', 'C', 'DONE', 'xsession/p', 'yes'])
        self.assertEqual(audit.job('/etc/init/xsession/load-launcher.sh 0 1 xsession first second')[3],
                         'xsession/first|xsession/second')
        self.assertEqual(audit.job('/etc/init/xsession/load-launcher.sh 0 1 apps `ls -1 /apps | sed x`')[3], '')

    def test_effective_directory_is_independent_of_packaged_retail_jobs(self):
        names = ('xsession/init-done', 'xsession/base-boot-done', 'xsession/mission-control')
        texts = {'etc/init/'+name+'.conf': 'start on ORIGINAL' for name in names}
        retail = {path: file(text.encode()) for path, text in texts.items()}
        data = {'etc/board-jobs/'+name+'.conf': 'start on '+event for name, event in
                zip((*names[:2], 'fajita-observer'), ('ORIGINAL', 'DESKTOP_VISIBLE', 'INIT_DONE'), strict=True)}
        files = retail | {path: file(text.encode()) for path, text in data.items()}
        self.assertTrue(all(audit.keep_text(p) for p in data))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            counts = audit.effective_jobs(out, retail, texts, {
                'configured': (files, {}, data, dict(upstart='networks')),
                'legacy': (retail, {}, texts, {})})
            self.assertEqual(counts['configured'], {'identical': 1, 'adapted': 1, 'board-only': 1, 'unmatched': 1})
            self.assertEqual(counts['legacy'], {'no-upstart': 3})
            rows = {r['job']: r for r in read_rows(out, 'effective-jobs') if r['profile'] == 'configured'}
            self.assertEqual(rows[names[1]]['board_start_on'], 'DESKTOP_VISIBLE')
            self.assertEqual(rows[names[2]]['comparison'], 'unmatched')
            with self.assertRaisesRegex(ValueError, 'supervisor'):
                audit.effective_jobs(out, retail, texts, {'bad': (files, {}, data, {})})

    def test_baseline_detects_a_loss_even_when_another_handler_appears(self):
        apps = 'usr/share/applications/'
        defaults = apps+'defaults.list'
        stock = {defaults: 'x/a=a.desktop\nx/b=b.desktop\n'}
        images = {'old': ({apps+'a.desktop': file()}, {}, stock, {}),
                  'new': ({apps+'b.desktop': file()}, {}, stock, {}),
                  'both': ({apps+n+'.desktop': file() for n in 'ab'}, {}, stock, {}),
                  'moved': ({apps+'a.desktop': file()}, {}, {defaults: 'x/a=b.desktop\nx/b=b.desktop\n'}, {})}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            counts = audit.compare_defaults(out, stock, images, 'old')
            self.assertEqual(counts, {'new': 3, 'resolved': 2})
            rows = read_rows(out, 'defaults-delta')
            self.assertIn(dict(profile='new', change='new', key='x/a', target='a.desktop', gap='missing'), rows)
            self.assertEqual([r['change'] for r in rows if r['profile'] == 'both'], ['resolved'])

    def test_startup_equivalence_includes_jobs_helpers_activation_and_bus_permissions(self):
        reference = {
            'etc/board-jobs/xsession/init-done.conf': file(b'start on READY'),
            'etc/board-jobs/xsession/start.sh': file(b'helper', 0o755),
            'etc/board-prestart.conf': file(b'contacts'),
            'etc/board-browser.service': file(b'Exec=/usr/bin/grob'),
            'etc/dbus-1/session.conf': file(b'policy'),
            'usr/share/dbus-1/services/a.service': file(b'Name=a'),
            'bin/xbridge': file(b'original'),
        }
        new = reference | {'bin/xbridge': file(b'replay')}
        changed = new | {
            'etc/board-jobs/xsession/start.sh': file(b'helper'),
            'etc/board-jobs/xsession/other.conf': file(b'start on READY'),
            'etc/board-prestart.conf': file(b'contacts\nextra'),
            'etc/board-browser.service': file(b'Exec=/other'),
            'etc/dbus-1/session.conf': file(b'wider policy'),
            'usr/share/dbus-1/services/b.service': file(b'Name=b'),
        }
        del changed['etc/board-jobs/xsession/init-done.conf']
        images = {key: (files, {}, {}, dict(upstart='networks', pr13_setup='configured', radio='offline'))
                  for key, files in [('reference', reference), ('replay', new), ('changed', changed)]}
        images['online'] = (reference, {}, {}, dict(upstart='networks', pr13_setup='configured', radio='daily'))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            self.assertEqual(audit.compare_startup(out, images, 'reference'), {'changed': 7, 'online': 1})
            rows = read_rows(out, 'startup-delta')
            self.assertEqual({r['change'] for r in rows if r['profile'] == 'changed'},
                             {'added', 'absent', 'metadata', 'changed'})
            self.assertEqual([r['path'] for r in rows if r['profile'] == 'online'], ['radio'])

    def test_activation_overrides_keep_the_original_service_name(self):
        import upstart
        path, override = upstart.BROWSER, upstart.BROWSER_RAM
        stock = {path: 'Name=com.nokia.browser\nExec=/usr/bin/grob'}
        data = stock | {override: 'Name=com.nokia.browser\nExec=/usr/bin/invoker /usr/bin/grob'}
        images = {'offline': ({p: file(v.encode()) for p, v in data.items()}, {}, data, {})}
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(audit.activation_overrides(Path(tmp), stock, images), {'offline': 1})
            row, = read_rows(Path(tmp), 'activation-overrides')
            self.assertEqual(row['effective_exec'], '/usr/bin/invoker /usr/bin/grob')
            data[override] = 'Name=another.name\nExec=/usr/bin/invoker /usr/bin/grob'
            with self.assertRaisesRegex(ValueError, 'activation replacement'):
                audit.activation_overrides(Path(tmp), stock, images)

    def test_exact_activation_name_with_dos_line_endings(self):
        self.assertEqual(audit.values('Name[en]=alias\r\nName = test.name\r\nExec=/bin/run\r\n', 'Name'),
                         ['test.name'])
        self.assertEqual(audit.values('Name=\nExec=/bin/run\n', 'Name'), [])

    def test_messaging_override_belongs_only_to_the_new_standby_queue(self):
        import upstart
        path, override = local.MESSAGING_SERVICE, upstart.MESSAGING_RAM
        command = '/usr/bin/invoker --type=m /usr/bin/messaging-ui -prestart'
        original = 'Name=com.nokia.Messaging\nExec='+command+'\n'
        stock = {path: original}
        current = stock | {override: original.replace('--type=m', '--type=m --respawn 0')}

        def check(folder, data, **facts):
            files = {p: file(v.encode()) for p, v in data.items()}
            return audit.activation_overrides(folder, stock, {'offline': (files, {}, data, facts)})

        with tempfile.TemporaryDirectory() as tmp, patch.dict(local.INPUTS, {path: audit.sha(original.encode())}):
            out = Path(tmp)
            (out/'archive').mkdir()
            self.assertEqual(check(out/'archive', stock), {})
            self.assertEqual(check(out, current, pr13_local_actions=True), {'offline': 1})
            row, = read_rows(out, 'activation-overrides')
            self.assertEqual(row['retail_exec'], command)
            self.assertEqual(row['effective_exec'].replace(' --respawn 0', ''), command)
            self.assertRaises(ValueError, check, out, current)
            for invalid in (stock, current | {path: current[override]}, current | {override: original}):
                self.assertRaises(ValueError, check, out, invalid, pr13_local_actions=True)

    def test_independent_views_of_moved_elf_hidden_action_and_bus(self):
        table = 'usr/share/applications/'
        handler = table+'only.desktop'
        bus = 'usr/share/dbus-1/services/example.service'
        texts = {table+'defaults.list': 'x/a=only.desktop\nx/a=only.desktop\n',
                 table+'mimeinfo.cache': 'x/a=only.desktop;second.desktop;\n',
                 handler: 'NotShowIn=X-MeeGo;\nX-Maemo-Method=example.open\n',
                 bus: 'Name=test\nExec=/usr/bin/example\n',
                 'var/lib/dpkg/status': 'Package: sample\nStatus: install ok installed\nVersion: 1',
                 'var/lib/dpkg/info/sample.list': '/usr/bin/example\n/'+handler}
        retail = {key: file(text.encode()) for key, text in texts.items()}
        retail['usr/bin/example'] = file(mode=0o755)
        packed = {'bin/new': file(), table+'second.desktop': file(), 'lib/x': link('/lib/y'), 'lib/y': file()}
        data = {'etc/dbus-1/session.conf': '<busconfig><policy><allow own="test"/></policy></busconfig>',
                'etc/dbus-1/system.conf': '<busconfig/>'}
        names = {'bin/new': 'usr/bin/example'}
        images = {'first': (packed, names, data, {}), 'second': ({}, {}, data, {})}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            result = audit.inventory(out, retail, texts, {'usr/bin/example': ['x']}, 1, images)
            self.assertEqual(result['profiles']['first']['selected_off_path'], 1)
            self.assertEqual(result['associations']['defaults.list']['first']['no_target'], 1)
            self.assertEqual(result['associations']['mimeinfo.cache']['first']['no_target'], 0)
            self.assertEqual(result['profiles']['first']['packages']['partial'], 1)
            self.assertEqual(read_rows(out, 'needed')[0]['first'], 'lib/y')
            all_paths = {row['path']: row for row in read_rows(out, 'files')}
            self.assertEqual(all_paths['bin/new']['second'], '')
            self.assertEqual(all_paths['usr/bin/example']['first_dest'], 'bin/new')
            self.assertEqual(all_paths['usr/bin/example']['first'], 'absent')
            service, = read_rows(out, 'activation')
            self.assertEqual((service['first'], service['first_own']), ('', 'yes'))
            names['bin/new'] = handler
            with self.assertRaisesRegex(ValueError, 'original mismatch'):
                audit.inventory(out, retail, texts, {}, 1, images)


    def test_overlay_coverage_summary(self):
        retail = {
            'opt/gof2/a': audit.File(0o100644),
            'opt/gof2/b': audit.File(0o100644),
            'etc/init/bme.conf': audit.File(0o100644),
            'usr/bin/gallery': audit.File(0o100755),
        }
        facts = {'overlay': {'excluded_games': ['opt/gof2']}}
        cov = audit.overlay_coverage(retail, facts)
        self.assertEqual(cov['retail_paths'], 4)
        self.assertEqual(cov['excluded_game_paths'], 2)
        self.assertEqual(cov['whiteout_paths'], 1)
        self.assertEqual(cov['effective_paths'], 1)
        self.assertIsNone(audit.overlay_coverage(retail, {}))
        facts['overlay']['whiteouts'] = len(audit.exclusions.whiteout_paths()) + 1
        with self.assertRaisesRegex(ValueError, 'whiteout count'):
            audit.overlay_coverage(retail, facts)


if __name__ == '__main__':
    unittest.main()
