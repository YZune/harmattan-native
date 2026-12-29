"""The guest owns job lifetimes. No phone, original jobs or USB inputs required."""
import csv
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import upstart as board
from core.pr13 import upstart as stock
from tools.host.newc import Tree


def meta():
    return dict(upstart=True, mode='ui-check', probe='history', kernel_release='7.3.9-sdm845',
                hardware=dict(desktop=True, mcompositor=True, wifi=False))


def source(system=False, desktop=False):
    tree = Tree()
    mandatory = ['mandatorybinary /sbin/initctl', 'mandatorybinary /usr/lib/gconf2/gconfd-2',
                 'mandatory /etc/init/xsession/load-launcher.sh']
    if system:
        mandatory.extend(('mandatorybinary /sbin/mce', 'mandatorybinary /usr/sbin/sensord'))
    if desktop:
        mandatory.extend('mandatorybinary '+p for _, p in board.GRAPHICS.values())
        mandatory.extend('mandatory /etc/init/'+name+'.conf' for name in ('group-x', *board.GRAPHICS))
    for name in (['gconfd', 'dbus', 'xsession/dbus', 'dsme', 'mce', 'sensord', *board.SYSTEM_GROUPS]
                 if system else ['gconfd', *board.GROUPS]):
        mandatory.append('mandatory /etc/init/'+name+'.conf')
    tree.file('etc/init.conf', ('\n'.join(mandatory)+'\nmandatory /etc/init/check_wipe.conf\n').encode())
    tree.file('etc/init/group-dbus.conf', b'start on runlevel [25]\nstart dbus\nstart gconfd\nstart no-bme\n')
    tree.file('etc/init/xsession.conf', b'start on started xomap and stopped tracker-init\n'
              b'stop on stopping xomap\nXEVENT=XSESSION_DEFAULT_STARTING\n')
    tree.file('etc/init/'+board.NETWORK+'.conf', b'start xsession/feedengine\n')
    tree.file(board.ROOT+'xsession/load-launcher.sh', b'script', 0o755)
    names = 'tracker-miner ohm-session-agent contactsd extra commhistoryd clipboard smartsearch'
    tree.file('etc/init/'+board.LOAD+'.conf', ('start on GROUP_DESKTOP_DONE\n/'+stock.LAUNCHER+' 0 1 xsession '+names+'\n').encode())
    for name, (_, program) in board.SERVICES.items():
        data = f'stop on stopping xsession\nexec {program}\nnice 5\nrespawn\nrespawn limit 3 300\nreboot\n'
        tree.file('etc/init/'+name+'.conf', data.encode())
    if system:
        tree.file('etc/init/group-dsme.conf', b'start on runlevel [2345]\nstart dsme\n')
        tree.file('etc/init/group-mce.conf', b'start on started stserver-normal\nstart mce\nstart sensord\n')
        tree.file('etc/init/xsession/group-desktop.conf',
                  b'start on XSESSION_DEFAULT_STARTING\nstop on stopping xsession\nstart xsession/dbus\n'
                  b'start xsession/mcompositor || true\nsleep 1\nsleep 1\nstart xsession/meego-im-uiserver || true\n'
                  b'start xsession/mthome PAR1=-prestart || true\nsleep 3\ninitctl emit --no-wait DESKTOP_READY\n'
                  b'sleep 1\nsleep 1\nsleep 1\ninitctl emit --no-wait GROUP_DESKTOP_DONE\n')
        for name, stop, command in (
            ('dbus', 'dsme_shutdown', '/usr/bin/dbus-daemon --system --nofork'),
            ('xsession/dbus', 'stopped xsession', 'dbus-daemon --session --nofork --print-address=5 --print-pid=6'),
            ('dsme', 'dsme_shutdown', '/sbin/dsme -p /lib/dsme/libstartup.so'),
            ('mce', 'stopping dbus', '/sbin/mce --force-syslog'),
            ('sensord', 'core_shutdown', '/usr/sbin/sensord'),
        ):
            data = f'stop on {stop}\nexec {command}\n'
            if name.endswith('dbus'):
                data += 'oom -9\nrespawn\nrespawn limit 0 0\nreboot\n'
            elif name != 'dsme':
                data += 'respawn\nrespawn limit 3 300\nreboot\n'
            tree.file('etc/init/'+name+'.conf', data.encode())
    if desktop:
        tree.file('etc/init/group-x.conf', b'start sgx\nstart xomap\n')
        tree.file('etc/init/tracker-init.conf', b'task\nmkdir -p /home/user/.cache/tracker\n')
        for name, (_, program) in board.GRAPHICS.items():
            stop = 'sgx' if name == 'xomap' else 'xsession'
            data = f'stop on stopping {stop}\nrespawn\nrespawn limit 3 300\nreboot\n'
            if name in ('xomap', 'xsession/mthome'):
                data += 'expect stop\n'
            tree.file('etc/init/'+name+'.conf', (data+'exec '+program+' -sigstop\n').encode())
    board.install(tree, system=system, desktop=desktop)
    return tree


def example(history=True, system=False, desktop=False):
    services = board.DESKTOP if desktop else board.HANDOFF if system else board.SERVICES
    group_names = board.DESKTOP_GROUPS if desktop else board.SYSTEM_GROUPS if system else board.GROUPS
    rows = []

    def process(role, path, pid, module='lib', uid=1000):
        rows.append(f'PROCESS {role} {path} pid={pid} QtGui=0 {module}=1 emulation=0')
        rows.append(f'OWNER {role} pid={pid} uid={uid} gid={uid}')

    if not system:
        process('SystemBus', '/bin/dbus-daemon', 17)
        rows.append('[OK] PR1.3 system bus rc=0')
    process('Upstart', '/sbin/init', 18, 'libnih.so.1', 0)
    process('UpstartBus', '/sbin/init', 18, 'libnih-dbus.so.1', 0)

    def ctl(phase, lines=()):
        rows.extend([f'UP control={phase} rc=0', *lines, 'UP end='+phase])

    def snapshot(phase, count, groups=()):
        rows.append(f'UP init={phase} outer=18 inner=1 parent=1')
        lines = []
        for index, name in enumerate(services):
            if index < count:
                rows.append(f'UP owner={phase} job={name} outer={30+index} inner={7+index} parent=18')
                lines.append(f'{name} start/running, process {7+index}')
            else:
                lines.append(name+' stop/waiting')
        for name in group_names:
            lines.append(name+(' start/running' if name in groups else ' stop/waiting'))
        ctl(phase, lines)

    snapshot('before', 0)
    ctl('level')
    running = ['group-dbus']
    snapshot('system', 2 if system else 1, running)
    if system:
        rows.append('[OK] PR1.3 system bus rc=0')
        ctl('request')
        if not desktop:
            running.extend(['xsession', 'xsession/group-desktop'])
        snapshot('buses', 3, running)
        rows.extend(['SESSION published=9 address=1', 'SESSION_BUS=PASS',
                     'DSP accelerometer=input5/event5', 'SENSOR ready=1 wait=500'])
        if desktop:
            rows.append('PANEL_INPUT setup=1')
            ctl('panel')
            rows.append('DESK job=xomap pid=10 group=ui channels=3')
            running.append('group-x')
            snapshot('x', 4, running)
        ctl('mode')
        running.append('group-dsme')
        snapshot('dsme', 4+desktop, running)
        rows.extend([f'DSME peer={10+desktop} uid=1000 gid=1000', f'Heartbeat pid={10+desktop}',
                     'SENSOR input=5 poll=1'])
        ctl('samples')
        running.append('group-mce')
        snapshot('devices', 6+desktop, running)
        if desktop:
            running.extend(['xsession', 'xsession/group-desktop'])
            rows.extend(['THEME pid=94 ready=1', 'MPI start=52 renderer=51'])
            ctl('desktop')
            rows.extend(['DESK job=xsession/mcompositor pid=14 group=ui channels=2',
                         'WM start=14 renderer=53 hub=54', 'System UI pid=55', 'MPI animation=1',
                         'DESK job=xsession/meego-im-uiserver pid=15 group=ui channels=0',
                         'LAUNCHER pid=99 ready=1', 'DESK job=xsession/mthome pid=16 group=ui channels=1',
                         '[OK] Desktop Home launch rc=0', 'X pid=10 Home pid=16 bridge pid=56',
                         'DESK ready ms=3004', 'MPI welcome=1 ms=6030'])
    else:
        process('SessionBus', '/bin/dbus-daemon', 19)
        rows.append('SESSION_BUS=PASS')
        running.append('xsession')
    if not history:
        from core.pr13.media_actions import mounts
        rows.append(f'UP media={len(mounts(True))} ro=1')
    if not desktop:
        ctl('home')
    running.append(board.NETWORK)
    snapshot('session', len(services), running)
    modules = ['libexpat.so', 'lib', 'libexpat.so', '/lib/dsme/dbusproxy.so',
               '/usr/lib/mce/modules/libdisplay.so', 'libsensorfw.so.1'] if system else []
    names = board.BUS_NAMES | dict(dsme='system com.nokia.dsme', mce='system com.nokia.mce',
                                   sensord='system com.nokia.SensorService')
    if desktop:
        modules.insert(3, 'dummy_drv.so')
        modules.extend(['libmcompositor.so.1', 'libmeego-keyboard.so', 'libfajita-paint.so'])
        names['xsession/mcompositor'] = 'session org.maemo.mcompositor.context'
        process('XInput', '/usr/bin/Xorg', 10, 'mtev.so')
        process('Swipe', '/usr/bin/mcompositor', 14, 'libnokiaswipeextension.so')
        process('KeyboardRaster', '/usr/bin/meego-im-uiserver', 15, 'libfajita-raster.so')
    for index, (name, (role, path)) in enumerate(services.items()):
        pid = (7 if system else 30)+index
        process(role, path, pid, modules[index] if index < len(modules) else 'lib')
        if name in names:
            rows.append(f'BUS {names[name]} pid={pid} other=0')
    rows.append('XSESSION ready=1 mute=0 imports=0 recover=1 text=7 media=2')
    rows.append('END status=0 updates=1')
    snapshot('final', len(services), running)
    if history:
        for index, phase in enumerate(('again1', 'again2', 'again3', 'limited', 'manual')):
            outer, inner = (0, 0) if index == 3 else (120+index, 99+index)
            state = 'xsession/clipboard '+(f'start/running, process {inner}' if inner else 'stop/waiting')
            if phase == 'manual':
                ctl('start', [state])
            rows.append(f'UP clipboard={index} outer={outer} inner={inner}')
            ctl(phase, [state])
    ctl('stop', ['xomap stop/waiting' if desktop else 'xsession stop/waiting'])
    ctl('shutdown')
    if system:
        ctl('power')
    snapshot('stopped', 0)
    if system:
        rows.append('SESSION cleared=1')
    rows.append('VIEWER_EXIT=finished')
    return '\n'.join(rows)+'\n'


class Upstart(unittest.TestCase):
    def test_native_owner_parser(self):
        import toolchain
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder)/'roles'
            subprocess.run([toolchain.rustc(), '--edition=2024', '-Dwarnings', '--test',
                            Path(board.__file__).parent/'upstart/lib.rs', '-o', binary], check=True)
            subprocess.run([binary], check=True, capture_output=True)

    def test_declared_and_conditional_edges(self):
        text = ('# start cold\nstart on started xomap and stopped tracker-init\n'
                'XEVENT="A"\nXEVENT="B"\ninitctl emit "$XEVENT"\necho "start wrong"\n'
                'start --no-wait worker || true\nstop worker\n/'+stock.LAUNCHER+' 0 1 xsession a \\\n b\n')
        self.assertEqual(list(stock.edges(text)), [
            ('start on', 'started xomap and stopped tracker-init'), ('dynamic emit', '$XEVENT'),
            ('possible emit', 'A'), ('possible emit', 'B'), ('start', 'worker'), ('stop', 'worker'),
            ('load', 'xsession/a'), ('load', 'xsession/b')])
        with self.assertRaises(ValueError):
            stock.load_order('/'+stock.LAUNCHER+' 0 1 xsession worker worker')

    def test_closed_projection(self):
        tree = source()
        board.check_jobs(tree)
        row = tree.resolve(board.ROOT+'xsession/clipboard.conf')
        self.assertIn(b'nice 5\nrespawn\nrespawn limit 3 300', row)
        self.assertNotIn(b'reboot', row)
        self.assertNotIn(b'extra', tree.resolve(board.ROOT+board.LOAD+'.conf'))
        self.assertNotIn(b'check_wipe', tree.resolve('etc/board-init.conf'))
        tree.file(board.ROOT+'extra.conf', b'start on startup\n')
        with self.assertRaises(ValueError):
            board.check_jobs(tree)
        for name in ('sbin/start', 'etc/board-init.conf', board.ROOT+'group-dbus.conf'):
            tree = source()
            tree.rows[name] = tree.rows['etc/init.conf']
            with self.assertRaises(ValueError):
                board.check_jobs(tree)

    def test_system_projection(self):
        tree = source(True)
        board.check_jobs(tree, system=True)
        def job(name):
            return tree.resolve(board.ROOT+name+'.conf').decode()

        self.assertEqual(len(tree.resolve('etc/board-init.conf').splitlines()), 18)
        self.assertIn('start dbus\n  start gconfd', job('group-dbus'))
        self.assertIn('start xsession/dbus', job('xsession/group-desktop'))
        self.assertIn('read address < /tmp/dbus-info-address', job('xsession/dbus'))
        self.assertIn('read pid < /tmp/dbus-info-pid', job('xsession/dbus'))
        self.assertIn('post-stop exec /bin/busybox rm -f /tmp/session_bus_address.user', job('xsession/dbus'))
        self.assertIn('start mce\n  start sensord', job('group-mce'))
        self.assertIn('fajita-sensors-ready', job('group-mce'))
        self.assertIn('fajita-mode-ready', job('group-dsme'))
        self.assertIn('stop on stopping dbus', job('mce'))
        self.assertNotIn('respawn', job('dsme'))
        for name in board.HANDOFF:
            self.assertNotIn('reboot', job(name))
            self.assertNotIn('respawn limit 0 0', job(name))
        for path in ('dbus', 'xsession/dbus', 'group-dsme', 'group-mce', 'sensord'):
            tree = source(True)
            tree.rows[board.ROOT+path+'.conf'] = tree.rows['etc/init.conf']
            with self.assertRaises(ValueError):
                board.check_jobs(tree, system=True)

    def test_system_lifecycle(self):
        candidate = meta() | dict(upstart='system')
        text = example(system=True)
        result = board.receipt(text, candidate)
        self.assertEqual((result['services'], result['jobs_stopped']), (list(board.HANDOFF), 20))
        media = candidate | dict(probe='media', pr13_layer={})
        self.assertTrue(board.receipt(example(False, True), media)['media_binds'])
        for old, new in [
            ('UP control=mode rc=0', 'UP control=mode rc=86'),
            ('group-dsme stop/waiting', 'group-dsme start/running'),
            ('xsession/group-desktop start/running', 'xsession/group-desktop stop/waiting'),
            ('SENSOR ready=1', 'SENSOR ready=0'),
            ('SENSOR input=5', 'SENSOR input=6'),
            ('input5/event5', 'input5/event4'),
            ('DSME peer=10', 'DSME peer=33'),
            ('Heartbeat pid=10', 'Heartbeat pid=8'),
            ('SESSION published=9', 'SESSION published=7'),
            ('SESSION cleared=1', 'SESSION cleared=0'),
            ('xsession/dbus start/running, process 9', 'xsession/dbus start/post-start, process 9'),
            ('pid=9 QtGui=', 'pid=32 QtGui='),
            ('mce outer=34 inner=11', 'mce outer=33 inner=11'),
            ('SensorService pid=12 other=0', 'SensorService pid=35 other=0'),
            ('UP control=power rc=0', 'UP control=power rc=1'),
            ('dsme start/running, process 10', 'dsme start/running, process 12'),
        ]:
            with self.subTest(old=old):
                self.assertIn(old, text)
                with self.assertRaises(ValueError):
                    board.receipt(text.replace(old, new, 1), candidate)
        with self.assertRaises(ValueError):
            board.receipt(example(), candidate)
        with self.assertRaises(ValueError):
            board.receipt(text, meta())

    def test_desktop_lifecycle(self):
        meta3 = meta() | dict(upstart='desktop')
        text = example(system=True, desktop=True)
        result = board.receipt(text, meta3)
        self.assertEqual((len(result['services']), result['jobs_stopped']), (17, 26))
        media = example(False, True, True)
        board.receipt(media, meta3 | dict(probe='media', pr13_layer={}))
        keyboard = ''.join(row for row in media.splitlines(True) if not row.startswith('UP media='))
        board.receipt(keyboard, meta3 | dict(probe='keyboard'))
        with self.assertRaises(ValueError):
            board.receipt(media, meta3 | dict(probe='keyboard'))
        with self.assertRaises(ValueError):
            board.receipt(text, meta() | dict(upstart='system'))
        for old, new in [('DESK job=xomap pid=10', 'DESK job=xomap pid=30'),
                         ('group=ui channels=2', 'group=apps channels=2'),
                         ('group=ui channels=1', 'group=ui channels=2'),
                         ('mthome outer=39', 'mthome outer=38'),
                         ('libnokiaswipeextension.so=1', 'libnokiaswipeextension.so=0'),
                         ('KeyboardRaster pid=15', 'KeyboardRaster pid=14'),
                         ('org.maemo.mcompositor.context pid=14', 'org.maemo.mcompositor.context pid=15'),
                         ('DESK ready ms=3004', 'DESK ready ms=7000'),
                         ('MPI welcome=1 ms=6030', 'MPI welcome=1 ms=5999'),
                         ('Desktop Home launch rc=0', 'Desktop Home launch rc=1'),
                         ('group-x start/running', 'group-x stop/waiting'),
                         ('UP control=panel rc=0', 'UP control=panel rc=1')]:
            with self.subTest(old=old):
                self.assertIn(old, text)
                with self.assertRaises(ValueError):
                    board.receipt(text.replace(old, new, 1), meta3)

    def test_desktop_projection(self):
        tree = source(True, True)
        board.check_jobs(tree, system=True, desktop=True)
        self.assertEqual(len(tree.resolve('etc/board-init.conf').splitlines()), 27)
        for name in board.GRAPHICS:
            data = tree.resolve(board.ROOT+name+'.conf')
            self.assertEqual(b'expect stop' in data, name in ('xomap', 'xsession/mthome'))
            self.assertNotIn(b'reboot', data)
        self.assertNotIn(b'sgx', tree.resolve(board.ROOT+'group-x.conf'))
        self.assertIn(b'started xomap and stopped tracker-init', tree.resolve(board.ROOT+'xsession.conf'))
        self.assertIn(b'start on GROUP_DESKTOP_DONE', tree.resolve(board.ROOT+board.LOAD+'.conf'))
        job = tree.resolve(board.ROOT+'xsession/group-desktop.conf')
        steps = [job.index(token) for token in (b'XSESSION_DEFAULT_STARTING', b'start xsession/mcompositor',
                 b'start xsession/meego-im-uiserver', b'start xsession/mthome PAR1=-prestart',
                 b'DESKTOP_READY', b'GROUP_DESKTOP_DONE')]
        self.assertEqual(sorted(steps), steps)
        with self.assertRaises(ValueError):
            board.check_jobs(tree, system=True)

    def test_upstart_report_capacity(self):
        import receiver
        for generation, probes in [('system', ('history', 'media')), ('desktop', ('history', 'media', 'keyboard'))]:
            for probe in probes:
                self.assertTrue(receiver.wide_ui_report(meta() | dict(upstart=generation, probe=probe)))
        current = meta() | dict(upstart='desktop')
        for manifest in (meta(), current | dict(upstart='other'), current | dict(mode='panel'),
                         current | dict(desktop_check=True), current | dict(probe='phone'),
                         current | dict(upstart='system', probe='keyboard'), dict(mode='ui-check', probe='history')):
            self.assertFalse(receiver.wide_ui_report(manifest))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            rid = 'HT6CC00114455'
            reader = receiver.Capture(rid, out, ui=receiver.wide_ui_report(current))
            marker = b'\nVIEWER_EXIT=finished\n'
            report = reader.head.ljust(65535 - len(marker), b'x') + marker
            wire = reader.begin + report + reader.end
            with self.assertRaisesRegex(ValueError, 'invalid report'):
                receiver.Capture(rid, out, ui=receiver.wide_ui_report(meta())).add(wire)
            reader.add(wire)
            self.assertEqual(reader.report, report)
            with self.assertRaisesRegex(ValueError, 'invalid report'):
                reader.add(reader.begin + report + b'\n' + reader.end)

    def test_paired_offline_only(self):
        board.check_mode(meta())
        board.check_mode(meta() | dict(upstart='system'))
        board.check_mode(meta() | dict(upstart='desktop', probe='keyboard'))
        for params in (dict(upstart='system', probe='keyboard'),
                       dict(upstart='desktop', probe='keyboard', pr13_layer={}),
                       dict(upstart='desktop', probe='desktop')):
            with self.assertRaises(ValueError):
                board.check_mode(meta() | params)
        for value in (False, 'true', 'all', None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                board.check_mode(meta() | dict(upstart=value))
        for extra in [dict(upstart=1), dict(mode='panel'), dict(probe='video'), dict(kernel_release='other'),
                      dict(hardware=meta()['hardware'] | dict(wifi=True)), dict(companion=True), dict(performance=True)]:
            with self.assertRaises(ValueError):
                board.check_mode(meta() | extra)
        import paired_boot
        ab = {'current-slot': 'b'}
        for slot in ('a', 'b'):
            ab['slot-unbootable:'+slot] = 'no'
            ab['slot-successful:'+slot] = 'yes'
            ab['slot-retry-count:'+slot] = '0'
        profile = dict(model='oneplus,fajita', serial_sha256='1'*64, image_sha256='2'*64, ab=ab)
        for request, manifest in [(profile, meta()), (profile | dict(upstart=True), {}),
                                  (profile | dict(upstart=True), meta() | dict(upstart='system')),
                                  (profile | dict(upstart='system'), meta() | dict(upstart='desktop')),
                                  (profile | dict(upstart='desktop'), meta() | dict(upstart='system')),
                                  (profile | dict(upstart='desktop'), meta())]:
            with self.assertRaisesRegex(ValueError, 'unpaired Upstart'):
                paired_boot.check_target(request, manifest, panel=True)

    def test_cross_check_lifecycle(self):
        text = example()
        result = board.receipt(text, meta())
        self.assertEqual((len(result['services']), result['jobs_stopped']), (8, 12))
        self.assertTrue(result['clipboard_recovery'])
        media = example(False)
        manifest = meta() | dict(probe='media', pr13_layer={})
        self.assertTrue(board.receipt(media, manifest)['media_binds'])
        with self.assertRaises(ValueError):
            board.receipt(media.replace(' ro=1', ' ro=0'), manifest)
        with self.assertRaises(ValueError):
            board.receipt(example(False), meta())
        board.receipt('normal session\n', {})
        with self.assertRaises(ValueError):
            board.receipt('SESSION published=15 address=1\n', {})
        with self.assertRaises(ValueError):
            board.receipt(text+'DSME peer=10 uid=1000 gid=1000\n', meta())
        with self.assertRaises(ValueError):
            board.receipt(text, {})
        for old, new in [('inner=1 parent=1', 'inner=2 parent=1'), ('libnih.so.1=1', 'libnih.so.1=0'),
                         ('outer=120 inner=99', 'outer=35 inner=12'),
                         ('outer=0 inner=0', 'outer=123 inner=102'),
                         ('parent=18', 'parent=1'), ('process 10', 'process 8'),
                         ('pid=32 uid=1000', 'pid=32 uid=0'), ('GConf pid=30 other=0', 'GConf pid=31 other=0'),
                         ('UP end=stopped', 'UP end=broken'), ('UP control=stop rc=0', 'UP control=stop rc=1'),
                         ('gconfd stop/waiting', 'gconfd start/running, process 7'),
                         ('VIEWER_EXIT=finished', 'EXIT Upstart=0\nVIEWER_EXIT=finished')]:
            with self.subTest(old=old), self.assertRaises(ValueError):
                board.receipt(text.replace(old, new, 1), meta())

    def test_auxiliary_scripts_and_inventory(self):
        from audit_pr13 import review_queues
        self.assertEqual(len(review_queues()), 147)
        fifo = 'VIDEO_END | PIN_CODE_DONE)\ninitctl emit --no-wait "$a"\nstop xsession/smartsearch'
        self.assertEqual(list(stock.script_edges(stock.FIFO, fifo)),
                         [('fifo emit', 'VIDEO_END'), ('fifo emit', 'PIN_CODE_DONE'),
                          ('dynamic emit', '$a'), ('stop', 'xsession/smartsearch')])
        self.assertEqual(list(stock.edges('/sbin/initctl --quiet emit BASE_OK')), [('emit', 'BASE_OK')])
        self.assertEqual(list(stock.edges('RUNLEVEL=2\n/sbin/telinit $RUNLEVEL')),
                         [('runlevel', '$RUNLEVEL'), ('possible runlevel', '2')])
        if not os.environ.get('HARMATTAN_TEST_ROOTFS'):
            return
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)/'trace'
            board.trace(Path(os.environ['HARMATTAN_TEST_ROOTFS']), output)
            with (output/'jobs.tsv').open() as stream:
                jobs = list(csv.DictReader(stream, delimiter='\t'))
            self.assertEqual(len(jobs), 147)
            self.assertEqual({j['job'] for j in jobs if j['projection'] != 'excluded'},
                             set(board.DESKTOP) | set(board.DESKTOP_GROUPS))
            data = (output/'edges.tsv').read_text()
            self.assertIn('xsession\tpossible emit\tXSESSION_DEFAULT_STARTING\n', data)
            self.assertIn('xsession/init-done\temit\tINIT_DONE\n', data)
            self.assertEqual(data.count('\tload\t'), 22)
