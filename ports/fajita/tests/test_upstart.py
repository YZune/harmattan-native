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


def source():
    tree = Tree()
    mandatory = ['mandatorybinary /sbin/initctl', 'mandatorybinary /usr/lib/gconf2/gconfd-2',
                 'mandatory /etc/init/xsession/load-launcher.sh']
    for name in ['gconfd', *board.GROUPS]:
        mandatory.append('mandatory /etc/init/'+name+'.conf')
    tree.file('etc/init.conf', ('\n'.join(mandatory)+'\nmandatory /etc/init/check_wipe.conf\n').encode())
    tree.file('etc/init/group-dbus.conf', b'start on runlevel [25]\nstart gconfd\nstart no-bme\n')
    tree.file('etc/init/xsession.conf', b'start on started xomap and stopped tracker-init\n')
    tree.file('etc/init/'+board.NETWORK+'.conf', b'start xsession/feedengine\n')
    tree.file(board.ROOT+'xsession/load-launcher.sh', b'script', 0o755)
    names = 'tracker-miner ohm-session-agent contactsd extra commhistoryd clipboard smartsearch'
    tree.file('etc/init/'+board.LOAD+'.conf', ('/'+stock.LAUNCHER+' 0 1 xsession '+names+'\n').encode())
    for name, (_, program) in board.SERVICES.items():
        data = f'stop on stopping xsession\nexec {program}\nnice 5\nrespawn\nrespawn limit 3 300\nreboot\n'
        tree.file('etc/init/'+name+'.conf', data.encode())
    board.install(tree)
    return tree


def example(history=True):
    rows = []

    def process(role, path, pid, module='lib', uid=1000):
        rows.append(f'PROCESS {role} {path} pid={pid} QtGui=0 {module}=1 emulation=0')
        rows.append(f'OWNER {role} pid={pid} uid={uid} gid={uid}')

    process('SystemBus', '/bin/dbus-daemon', 17)
    rows.append('[OK] PR1.3 system bus rc=0')
    process('Upstart', '/sbin/init', 18, 'libnih.so.1', 0)
    process('UpstartBus', '/sbin/init', 18, 'libnih-dbus.so.1', 0)

    def ctl(phase, lines=()):
        rows.extend([f'UP control={phase} rc=0', *lines, 'UP end='+phase])

    def snapshot(phase, count, groups=()):
        rows.append(f'UP init={phase} outer=18 inner=1 parent=1')
        lines = []
        for index, name in enumerate(board.SERVICES):
            if index < count:
                rows.append(f'UP owner={phase} job={name} outer={30+index} inner={7+index} parent=18')
                lines.append(f'{name} start/running, process {7+index}')
            else:
                lines.append(name+' stop/waiting')
        for name in board.GROUPS:
            lines.append(name+(' start/running' if name in groups else ' stop/waiting'))
        ctl(phase, lines)

    snapshot('before', 0)
    ctl('level')
    snapshot('system', 1, ['group-dbus'])
    process('SessionBus', '/bin/dbus-daemon', 19)
    rows.append('SESSION_BUS=PASS')
    if not history:
        from core.pr13.media_actions import mounts
        rows.append(f'UP media={len(mounts(True))} ro=1')
    ctl('home')
    running = ['group-dbus', 'xsession', board.NETWORK]
    snapshot('session', 8, running)
    for index, (name, (role, path)) in enumerate(board.SERVICES.items()):
        process(role, path, 30+index)
        if name in board.BUS_NAMES:
            rows.append(f'BUS {board.BUS_NAMES[name]} pid={30+index} other=0')
    rows.append('XSESSION ready=1 mute=0 imports=0 recover=1 text=7 media=2')
    rows.append('END status=0 updates=1')
    snapshot('final', 8, running)
    if history:
        for index, phase in enumerate(('again1', 'again2', 'again3', 'limited', 'manual')):
            outer, inner = (0, 0) if index == 3 else (120+index, 99+index)
            state = 'xsession/clipboard '+(f'start/running, process {inner}' if inner else 'stop/waiting')
            if phase == 'manual':
                ctl('start', [state])
            rows.append(f'UP clipboard={index} outer={outer} inner={inner}')
            ctl(phase, [state])
    ctl('stop', ['xsession stop/waiting'])
    ctl('shutdown')
    snapshot('stopped', 0)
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

    def test_paired_offline_only(self):
        board.check_mode(meta())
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
        for request, manifest in [(profile, meta()), (profile | dict(upstart=True), {})]:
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
                             set(board.SERVICES) | set(board.GROUPS))
            data = (output/'edges.tsv').read_text()
            self.assertIn('xsession\tpossible emit\tXSESSION_DEFAULT_STARTING\n', data)
            self.assertIn('xsession/init-done\temit\tINIT_DONE\n', data)
            self.assertEqual(data.count('\tload\t'), 22)
