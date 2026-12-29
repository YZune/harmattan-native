"""Board projection of the locked PR1.3 Upstart jobs for the paired offline desktop."""
import argparse
import json
from pathlib import Path
import re
import stat

from image import require, sha
import linux739
from core.pr13 import upstart as original

SERVICES = {
    'gconfd': ('GConf', '/usr/lib/gconf2/gconfd-2'),
    'xsession/tracker-miner': ('FileMiner', '/usr/lib/tracker/tracker-miner-fs'),
    'xsession/ohm-session-agent': ('SessionAgent', '/usr/bin/ohm-session-agent'),
    'xsession/contactsd': ('ContactsDaemon', '/usr/bin/contactsd'),
    'xsession/commhistoryd': ('History', '/usr/bin/commhistoryd'),
    'xsession/clipboard': ('Clipboard', '/usr/bin/clipboard'),
    'xsession/smartsearch': ('SmartSearch', '/usr/bin/smartsearch'),
    'xsession/feedengine': ('FeedEngine', '/usr/bin/feedengine'),
}
# The first eight-service format remains readable for retained captures.
HANDOFF = {
    'dbus': ('SystemBus', '/bin/dbus-daemon'),
    'gconfd': SERVICES['gconfd'],
    'xsession/dbus': ('SessionBus', '/bin/dbus-daemon'),
    'dsme': ('StateBus', '/sbin/dsme-server'),
    'mce': ('Display', '/sbin/mce'),
    'sensord': ('SensorService', '/usr/sbin/sensord'),
    **SERVICES,
}
LOAD = 'xsession/group-load-launcher'
NETWORK = 'xsession/group-nw-apps'
ROOT = 'etc/board-jobs/'
EXECUTABLES = {path.replace(original.PREFIX, ROOT): pin for path, pin in original.EXECUTABLES.items()}
COMMON = 'console output\nenv PATH=/sbin:/usr/sbin:/usr/bin:/bin\n'


def select(retail):
    for path, (source, _) in EXECUTABLES.items():
        retail.include('/'+source, path, executable=True)
    for path in original.INPUTS | original.SYSTEM_INPUTS:
        if path != 'etc/init/xsession/dbus.conf':  # Already selected by xsession.
            retail.include('/'+path)


def system_jobs(result, job):
    """Keep the retail control flow where the corresponding board prerequisite exists."""
    for name, command in (
        ('dbus', '/usr/bin/dbus-daemon --system --nofork'),
        ('xsession/dbus', 'dbus-daemon --session --nofork --print-address=5 --print-pid=6'),
        ('dsme', '/sbin/dsme -p /lib/dsme/libstartup.so'),
        ('mce', '/sbin/mce --force-syslog'),
        ('sensord', '/usr/sbin/sensord'),
    ):
        data = job(name)
        require(command in data, 'unexpected retail service '+name)
        lifecycle = [s for s in original.lines(data)
                     if s.startswith(('stop on ', 'respawn', 'nice ', 'oom '))]
        require(sum(s.startswith('stop on ') for s in lifecycle) == 1 and
                ('respawn' in lifecycle) == (name != 'dsme'), 'changed job lifecycle '+name)
        # The N9 uses a device reboot with these two unlimited restart rules.
        # Bound them in RAM, and keep only the last oom assignment.
        if name.endswith('dbus'):
            lifecycle[lifecycle.index('respawn limit 0 0')] = 'respawn limit 3 300'
            if name == 'xsession/dbus':
                lifecycle.remove('oom -9')
        result[name] = COMMON+'\n'.join(lifecycle)+'\nexec /init '+HANDOFF[name][1]+'\n'
    require('start dbus' in job('group-dbus') and 'start xsession/dbus' in job('xsession/group-desktop') and
            'start on runlevel [2345]' in job('group-dsme') and 'start dsme' in job('group-dsme') and
            'start on started stserver-normal' in job('group-mce') and
            job('group-mce').index('start mce') < job('group-mce').index('start sensord'),
            'changed group prerequisites')
    # dbus.conf waits for the socket before start(8) returns. No reboot on timeout.
    result['dbus'] += ('post-start script\n'
                       '  for i in 1 2 3 4 5; do\n'
                       '    [ -S /var/run/dbus/system_bus_socket ] && exit 0\n'
                       '    /bin/busybox sleep 1\n  done\n  exit 1\nend script\n')
    # Keep the session job responsible for publishing and removing its address.
    # The daemon writes both values on the original descriptors. The board
    # validates them independently before it launches any session client.
    result['xsession/dbus'] += (
        'post-start script\n'
        '  for attempt in 1 2 3 4 5; do\n'
        '    if [ -s /tmp/dbus-info-address ] && [ -s /tmp/dbus-info-pid ]; then\n'
        '      read address < /tmp/dbus-info-address || true\n'
        '      read pid < /tmp/dbus-info-pid || true\n'
        '      [ -n "$address" ] && [ -n "$pid" ] || exit 1\n'
        '      /bin/busybox rm -f /tmp/session_bus_address.user\n'
        '      set -C\n'
        '      echo "export DBUS_SESSION_BUS_ADDRESS=$address" > /tmp/session_bus_address.user\n'
        '      exit 0\n    fi\n    /bin/busybox sleep 1\n  done\n  exit 1\nend script\n'
        'post-stop exec /bin/busybox rm -f /tmp/session_bus_address.user /tmp/dbus-info-address /tmp/dbus-info-pid\n')
    result['group-dbus'] = (COMMON+'start on runlevel [25]\nstop on core_shutdown\n'
                            'post-start script\n  start dbus\n  start gconfd\nend script\n')
    result['xsession'] = COMMON+'start on fajita-session-requested\nstop on core_shutdown\n'
    result['xsession/group-desktop'] = (COMMON+'start on started xsession\nstop on stopping xsession\n'
                                        'post-start exec /sbin/start xsession/dbus\n')
    result['group-dsme'] = (COMMON+'start on runlevel [2345] and fajita-mode-ready\nstop on dsme_shutdown\n'
                            'post-start exec /sbin/start dsme\n')
    result['group-mce'] = (COMMON+'start on started group-dsme and fajita-sensors-ready\nstop on core_shutdown\n'
                           'post-start script\n  start mce\n  start sensord\nend script\n')
    for name in (LOAD, NETWORK):
        result[name] = result[name].replace('start on started xsession', 'start on fajita-home-started')


def projection(tree, *, system=False):
    def job(name):
        return tree.resolve(original.PREFIX+name+'.conf').decode()

    result = {}
    # Retain the stock job names, priority, bounded respawn, exit and stop
    # declarations. UID selection and the session environment belong to this
    # board. Never inherit Nokia's whole-device reboot on job failure.
    for name, (_, program) in SERVICES.items():
        data = job(name)
        require(program in data and 'respawn limit 3 300' in data, 'unexpected service '+name)
        lines = [line.strip() for line in data.splitlines()
                 if line.startswith(('stop on ', 'respawn', 'nice ', 'normal exit ', 'oom '))]
        require(sum(s.startswith('stop on ') for s in lines) == 1 and 'respawn' in lines,
                'missing retail job lifecycle '+name)
        result[name] = COMMON+'\n'.join(lines)+'\nexec /init '+program+'\n'
    bus = job('group-dbus')
    require('start on runlevel [25]' in bus and 'start gconfd' in bus, 'changed runlevel group')
    result['group-dbus'] = COMMON+'start on runlevel [25]\nstop on core_shutdown\npost-start exec /sbin/start gconfd\n'
    sequence = [n for n in original.load_order(job(LOAD)) if n in SERVICES]
    require(sequence == list(SERVICES)[1:-1], 'changed projected launcher order')
    require('start xsession/feedengine' in job(NETWORK), 'changed offline feed group')
    # This event describes the actual board handoff. No artificial device
    # lock, network, desktop-visible or init-done signals.
    require('start on started xomap and stopped tracker-init' in job('xsession'), 'changed X session')
    result['xsession'] = COMMON+'start on fajita-home-started\nstop on core_shutdown\n'
    trigger = COMMON+'start on started xsession\nstop on stopping xsession\n'
    result[LOAD] = (trigger+'task\nexec /'+original.LAUNCHER+' 0 1 xsession '+
                    ' '.join(n.split('/')[1] for n in sequence)+'\n')
    result[NETWORK] = trigger+'post-start exec /sbin/start xsession/feedengine\n'
    if system:
        system_jobs(result, job)
    mandatory = {line.strip() for line in tree.resolve('etc/init.conf').decode().splitlines()}
    selected = ['mandatorybinary /sbin/initctl', 'mandatorybinary /usr/lib/gconf2/gconfd-2',
                'mandatory /etc/init/xsession/load-launcher.sh']
    if system:
        selected += ['mandatorybinary /sbin/mce', 'mandatorybinary /usr/sbin/sensord']
    selected += ['mandatory /etc/init/'+n+'.conf' for n in result]
    manifest = [line for line in selected if line in mandatory]
    require(len(manifest) == (18 if system else 8), 'unexpected mandatory list')
    return {ROOT+name+'.conf': value.encode() for name, value in result.items()} | {
        'etc/board-init.conf': ('\n'.join(manifest)+'\n').encode()}


def install(tree, *, system=True):
    for alias in ('start', 'stop'):
        tree.link('sbin/'+alias, '/sbin/initctl', relative=True)
    for path, value in projection(tree, system=system).items():
        tree.file(path, value)


def check_mode(meta):
    hw = meta.get('hardware') or {}
    require((meta.get('upstart') is True or meta.get('upstart') == 'system') and meta.get('mode') == 'ui-check' and
            meta.get('probe') == ('media' if 'pr13_layer' in meta else 'history') and
            meta.get('kernel_release') == linux739.RELEASE and
            hw.get('wifi') is False and hw.get('desktop') and hw.get('mcompositor') and
            set(hw) <= linux739.DESKTOP_INFO | {'startup_muted'} and
            not {'maintenance', 'performance', 'live_session', 'companion', 'rescue_copy'}.intersection(meta),
            'Upstart needs a dedicated paired offline RAM replay')


def verify(tree, meta):
    enabled = 'upstart' in meta
    require(all((key in tree.rows) == enabled for key in ('sbin/init', 'sbin/initctl',
                                                       'etc/board-init.conf', ROOT.rstrip('/'))) and
            (b'/sbin/initctl' in tree.resolve('init')) == enabled,
            'unexpected Upstart bootstrap')
    if not enabled:
        return
    check_mode(meta)
    for path, (source, digest) in EXECUTABLES.items():
        require(tree.rows[path].mode == 0o100755 and sha(tree.resolve(path)) == digest and
                meta['sources'][path] == dict(source='/'+source, sha256=digest), 'wrong Upstart program '+path)
    system = meta['upstart'] == 'system'
    require((b'fajita-sensors-ready' in tree.resolve('init')) == system, 'wrong Upstart job generation')
    for path, digest in (original.INPUTS | (original.SYSTEM_INPUTS if system else {})).items():
        require(sha(tree.resolve(path)) == digest and
                meta['sources'].get(path) == dict(source='/'+path, sha256=digest), 'wrong Upstart input '+path)
    check_jobs(tree, system=system)


def check_jobs(tree, *, system=False):
    active = projection(tree, system=system)
    for alias in ('sbin/start', 'sbin/stop'):
        require(alias in tree.rows and tree.rows[alias].mode == 0o120777 and
                tree.target(alias) == 'sbin/initctl', 'unbound initctl alias')
    directories = {ROOT.rstrip('/'), ROOT+'xsession'}
    expected = directories | {ROOT+'xsession/load-launcher.sh'} | {p for p in active if p.startswith(ROOT)}
    require({p for p in tree.rows if p.startswith(ROOT) or p == ROOT.rstrip('/')} == expected and
            all(tree.rows[p].mode == 0o40755 for p in directories), 'unexpected active Upstart input')
    for path, value in active.items():
        require(tree.rows[path].mode == 0o100644 and tree.resolve(path) == value, 'changed Upstart job '+path)


GROUPS = ('group-dbus', 'xsession', LOAD, NETWORK)
SYSTEM_GROUPS = (*GROUPS, 'group-dsme', 'group-mce', 'xsession/group-desktop')
BUS_NAMES = {
    'gconfd': 'system org.gnome.GConf',
    'xsession/tracker-miner': 'session org.freedesktop.Tracker1.Miner.Files',
    'xsession/ohm-session-agent': 'session org.freedesktop.ohm_session_agent',
    'xsession/contactsd': 'session com.nokia.contactsd',
    'xsession/commhistoryd': 'session com.nokia.CommHistory',
    'xsession/feedengine': 'session com.nokia.FeedEngine',
}


def receipt(text, meta):
    """Match initctl's view, kernel namespace IDs, mappings and the two bus observers."""
    if meta.get('upstart') != 'system':
        require(not re.search(r'^(?:SESSION (?:published|cleared)|DSME peer|SENSOR input)=', text, re.M),
                'unexpected system handoff')
    if 'upstart' not in meta:
        require(not re.search(r'^(UP |(?:PROCESS|OWNER) Upstart)', text, re.M), 'unexpected Upstart session')
        return
    check_mode(meta)

    def once(prefix, pattern):
        lines = re.findall('^'+re.escape(prefix)+r'(.*)$', text, re.M)
        row = len(lines) == 1 and re.fullmatch(pattern, lines[0])
        require(row, 'missing or invalid '+prefix)
        return row

    def process(role, path, uid, module=r'[^ ]+'):
        row = once('PROCESS '+role+' ', re.escape(path)+r' pid=(\d+) QtGui=[01] '+module+'=1 emulation=0')
        pid = int(row[1])
        require(pid > 1, 'invalid service PID')
        once('OWNER '+role+' ', f'pid={pid} uid={uid} gid={uid}')
        return pid

    init = process('Upstart', '/sbin/init', 0, r'libnih\.so\.1')
    require(init == process('UpstartBus', '/sbin/init', 0, r'libnih-dbus\.so\.1'),
            'inconsistent init mappings')
    system = meta['upstart'] == 'system'
    services = HANDOFF if system else SERVICES
    groups = SYSTEM_GROUPS if system else GROUPS
    routes = BUS_NAMES | {'dsme': 'system com.nokia.dsme', 'mce': 'system com.nokia.mce',
                          'sensord': 'system com.nokia.SensorService'}
    modules = {'dbus': r'libexpat\.so', 'xsession/dbus': r'libexpat\.so',
               'dsme': r'/lib/dsme/dbusproxy\.so', 'mce': r'/usr/lib/mce/modules/libdisplay\.so',
               'sensord': r'libsensorfw\.so\.1'}
    seen = [init]
    if not system:
        seen.extend(process(role, '/bin/dbus-daemon', 1000) for role in ('SystemBus', 'SessionBus'))
    owners = {}
    for name, (role, program) in services.items():
        pid = process(role, program, 1000, modules.get(name, r'[^ ]+'))
        if name in routes:
            once('BUS '+routes[name]+' ', f'pid={pid} other=0')
        row = once('UP owner=session job='+name+' ', rf'outer=(\d+) inner=(\d+) parent={init}')
        outer, inner = int(row[1]), int(row[2])
        require(outer > 1 and pid == (inner if system else outer), 'wrong PID view '+name)
        seen.append(outer)
        owners[name] = outer, inner
    if system:
        once('SESSION published=', f"{owners['xsession/dbus'][1]} address=1")
        once('DSME peer=', f"{owners['dsme'][1]} uid=1000 gid=1000")
        once('Heartbeat pid=', str(owners['dsme'][1]))
        once('SESSION cleared=', '1')
        once('SENSOR ready=', r'1 wait=\d+')
        accel = once('DSP accelerometer=', r'input([0-9]|1[0-5])/event\1')
        once('SENSOR input=', f'{accel[1]} poll=1')
        order = [owners[name][1] for name in list(HANDOFF)[:6]]
        require(order == sorted(order), 'wrong system start order')
    require(len(set(seen)) == len(seen) and len({i for _, i in owners.values()}) == len(owners) and
            min(i for _, i in owners.values()) > 1, 'duplicate or invalid service owner')
    launcher = [owners[name][1] for name in list(SERVICES)[1:-1]]
    require(launcher == sorted(launcher), 'wrong load-launcher order')

    recovery = {}
    if meta['probe'] == 'history':
        known = {i for _, i in owners.values()}
        for step, name in enumerate(('again1', 'again2', 'again3', 'limited', 'manual')):
            row = once(f'UP clipboard={step} ', r'outer=(\d+) inner=(\d+)')
            outer, inner = int(row[1]), int(row[2])
            if name == 'limited':
                require(outer == inner == 0, 'clipboard exceeded the retail restart limit')
                state = 'xsession/clipboard stop/waiting'
            else:
                require(outer > 1 and inner > 1 and outer not in seen and inner not in known,
                        'clipboard did not get a fresh owner')
                seen.append(outer)
                known.add(inner)
                state = f'xsession/clipboard start/running, process {inner}'
            if name == 'manual':
                recovery['start'] = (None, state)
            recovery[name] = (f'UP clipboard={step} outer={outer} inner={inner}', state)
    early = ('request', 'buses', 'mode', 'dsme', 'samples', 'devices') if system else ()
    power = ('power',) if system else ()
    blocks = ('before', 'level', 'system', *early, 'home', 'session', 'final', *recovery,
              'stop', 'shutdown', *power, 'stopped')
    counts = dict(before=0, system=2 if system else 1, buses=3, dsme=4, devices=6,
                  session=len(owners), final=len(owners), stopped=0)
    expected, offset = [], 0
    for phase in blocks:
        if phase == 'home' and meta['probe'] == 'media':
            from core.pr13.media_actions import mounts
            expected.append(f'UP media={len(mounts(True))} ro=1')
        if phase in counts:
            expected.append(f'UP init={phase} outer={init} inner=1 parent=1')
            active = set(list(owners)[:counts[phase]])
            for name, (outer, inner) in owners.items():
                if name in active:
                    expected.append(f'UP owner={phase} job={name} outer={outer} inner={inner} parent={init}')
        if phase in recovery and recovery[phase][0]:
            expected.append(recovery[phase][0])
        start, end = f'UP control={phase} rc=0', 'UP end='+phase
        expected.extend([start, end])
        match = re.search('^'+start+r'\n(.*?)^'+end+'$', text[offset:], re.M | re.S)
        require(match, 'failed or out-of-order initctl '+phase)
        offset += match.end()
        lines = match[1].splitlines()
        if phase in recovery:
            require(lines == [recovery[phase][1]], 'unconfirmed clipboard recovery '+phase)
            continue
        if phase not in counts:
            require(lines == (['xsession stop/waiting'] if phase == 'stop' else []), 'unexpected '+phase+' output')
            continue
        states = {line.partition(' ')[0]: line.partition(' ')[2] for line in lines}
        require(len(states) == len(lines) and states.keys() == owners.keys() | set(groups), 'unexpected active job')
        for name, state in states.items():
            wanted = 'stop/waiting'
            if name in active:
                wanted = 'start/running, process '+str(owners[name][1])
            elif ((name == 'group-dbus' and active) or
                  (name in ('xsession', 'xsession/group-desktop') and 'xsession/dbus' in active) or
                  (name == 'group-dsme' and 'dsme' in active) or (name == 'group-mce' and 'mce' in active) or
                  (name in ('xsession', NETWORK) and phase in ('session', 'final'))):
                wanted = 'start/running'
            elif name == LOAD and phase == 'session' and re.fullmatch(r'start/running, process \d+', state):
                require(1 < int(state.split()[-1]) < launcher[0], 'invalid load-launcher PID')
                continue
            require(state == wanted, 'wrong Upstart state '+phase+' '+name)
    require(re.findall('^UP .*$', text, re.M) == expected and not re.search('^EXIT Upstart', text, re.M),
            'incomplete Upstart lifecycle')
    once('END status=', r'0 .+')
    start = (('UP init=before ', 'UP end=system', '[OK] PR1.3 system bus rc=0', 'UP control=request ',
              'UP end=buses', 'SESSION published=', 'SESSION_BUS=PASS', 'DSP accelerometer=', 'SENSOR ready=1 ', 'UP control=mode ',
              'UP end=dsme', 'DSME peer=', 'Heartbeat pid=', 'SENSOR input=', 'UP control=samples ', 'UP end=devices')
             if system else ('[OK] PR1.3 system bus rc=0', 'UP init=before ', 'UP end=system', 'SESSION_BUS=PASS'))
    points = (*start,
              'UP control=home ', 'UP end=session', 'XSESSION ready=1 ',
              'UP init=final ', 'UP end=stopped', *(('SESSION cleared=1',) if system else ()),
              'VIEWER_EXIT=finished')
    order = [text.find(point) for point in points]
    require(min(order) >= 0 and order == sorted(order), 'wrong Upstart handoff order')
    return dict(guest_pid=1, services=list(owners), jobs_stopped=len(owners)+len(groups),
                clipboard_recovery=bool(recovery), media_binds=meta.get('probe') == 'media')


def trace(rootfs, out):
    """Reconcile every original job with the phase-one inventory before reporting edges."""
    from audit_pr13 import review_queues, table
    from core.pr13.retail import Retail, read_originals

    pin = json.loads(Path(__file__).with_name('inputs.json').read_bytes())['retail_rootfs']
    fs = Retail(rootfs, pin)
    pending, paths = ['/etc/init'], {}
    while pending:
        directory = pending.pop()
        for name, (inode, mode, size) in fs.listing(directory).items():
            path = directory+'/'+name
            if stat.S_ISDIR(mode):
                pending.append(path)
            elif name.endswith('.conf'):
                require(stat.S_ISREG(mode), 'unexpected Upstart input')
                paths[path[1:]] = inode, size
    queues = review_queues()
    require(paths.keys() == queues.keys(), 'retail job inventory changed')
    jobs, edges = [], []
    for path, data in zip(sorted(paths), read_originals(fs.fs, [paths[p] for p in sorted(paths)]), strict=True):
        name = path[len(original.PREFIX):-5]
        text = data.decode('utf-8')
        refs = list(original.edges(text))
        edges.extend((name, action, target) for action, target in refs)
        role = 'service' if name in HANDOFF else 'group' if name in SYSTEM_GROUPS else 'excluded'
        variables = sorted(set(re.findall(r'\$\{?([A-Z][A-Z0-9_]+)', '\n'.join(original.lines(text)))))
        jobs.append((name, queues[path], role, sha(data), ' '.join(variables)))
    for script in (original.RC, original.FIFO):
        data = fs.read('cat /'+script)
        edges.extend(('/'+script, action, target) for action, target in original.script_edges(script, data))
    out.mkdir(parents=True, exist_ok=False)
    table(out, 'jobs', ['job', 'review', 'projection', 'sha256', 'variables'], jobs)
    table(out, 'edges', ['source', 'action', 'reference'], edges)
    print(f'{len(jobs)} jobs, {len(edges)} references')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rootfs', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    trace(args.rootfs, args.out)
