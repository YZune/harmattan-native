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
GRAPHICS = {
    'xomap': ('XServer', '/usr/bin/Xorg'),
    'xsession/mcompositor': ('Compositor', '/usr/bin/mcompositor'),
    'xsession/meego-im-uiserver': ('Keyboard', '/usr/bin/meego-im-uiserver'),
    'xsession/mthome': ('HomePaint', '/usr/bin/meegotouchhome'),
}
DESKTOP = {
    **dict(list(HANDOFF.items())[:3]),
    'xomap': GRAPHICS['xomap'],
    **dict(list(HANDOFF.items())[3:6]),
    **GRAPHICS,
    **dict(list(HANDOFF.items())[6:]),
}
# The order is also the native observer ABI. The player is transient.
THEME = 'xsession/mthemedaemon'
APP_LAUNCHER = 'xsession/applauncherd'
SYSUI = 'xsession/sysuid'
PLAYER = 'xsession/mprogressindicator'
PLAYER_RESULT = 'fajita-player-result'
SHELL = {
    **dict(list(DESKTOP.items())[:7]),
    THEME: ('Theme', '/usr/bin/mthemedaemon'),
    APP_LAUNCHER: ('Launcher', '/usr/bin/applauncherd.bin'),
    'xsession/mcompositor': GRAPHICS['xsession/mcompositor'],
    SYSUI: ('ScreenLock', '/usr/bin/sysuid'),
    **dict(list(DESKTOP.items())[8:]),
}
FEEDBACK = {
    'xsession/immvibed': ('TouchSense', '/usr/sbin/immvibed'),
    'xsession/ngfd': ('Notification', '/usr/bin/ngfd'),
    'xsession/mfeedbackd': ('Feedback', '/usr/bin/meegofeedbackd'),
}
ANIMATION = {PLAYER: ('Startup', '/usr/bin/MProgressIndicator')}
SIGNALS = ('xsession/mpi-animation', 'xsession/mwelcome', 'xsession/signal-applauncherd')
LOAD = 'xsession/group-load-launcher'
NETWORK = 'xsession/group-nw-apps'
ROOT = 'etc/board-jobs/'
EXECUTABLES = {path.replace(original.PREFIX, ROOT): pin for path, pin in original.EXECUTABLES.items()}
COMMON = 'console output\nenv PATH=/sbin:/usr/sbin:/usr/bin:/bin\n'


def select(retail):
    for path, (source, _) in EXECUTABLES.items():
        retail.include('/'+source, path, executable=True)
    # Startup audio already selects the player, wave and welcome inputs.
    for path in original.INPUTS | original.SYSTEM_INPUTS | original.DESKTOP_INPUTS | original.SHELL_INPUTS:
        if path in ('etc/init/'+name+'.conf' for name in (PLAYER, *SIGNALS[:2])):
            continue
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


def shell_jobs(result, job, haptics):
    """Follow group-desktop's normal user path without starting private N9 power jobs."""
    programs = {name: SHELL[name] for name in (THEME, APP_LAUNCHER, SYSUI)} | ANIMATION
    if haptics:
        programs.update(FEEDBACK)
    for name, (_, program) in programs.items():
        source = job(name)
        lines = [s for s in original.lines(source) if s.startswith(
            ('stop on ', 'respawn', 'nice ', 'oom ', 'normal exit '))]
        entry = program.removesuffix('.bin') if name == APP_LAUNCHER else program
        require(entry in source and sum(s.startswith('stop on ') for s in lines) == 1 and
                ('respawn limit 3 300' in lines) == (name != PLAYER), 'changed shell job '+name)
        result[name] = COMMON+'\n'.join(lines)+'\nexec /init '+program+'\n'
    # The board also checks the socket type and uid before releasing the launcher.
    result[THEME] += ('pre-start exec /bin/busybox ln -sf /var/run/m.mthemedaemon /tmp/m.mthemedaemon\n')
    # Only normal completion following the genuine VIDEO_END will be accepted.
    result[PLAYER] += 'normal exit 0\n'
    # PR1.3 supplies RESULT to listeners of stopped, not to post-stop.
    result[PLAYER_RESULT] = (COMMON+'start on stopped xsession/mprogressindicator\ntask\n'
                             'script\n  echo "$RESULT" > /run/mpi-result\nend script\n')
    for name, trigger, target, signal in (
            (SIGNALS[0], '', PLAYER, '-16'),
            (SIGNALS[1], 'GROUP_DESKTOP_DONE and fajita-welcome-ready', PLAYER, '-SIGUSR2'),
            (SIGNALS[2], 'GROUP_DESKTOP_DONE', APP_LAUNCHER, '-SIGUSR1')):
        require('kill '+signal in job(name) and 'stop on stopping xsession' in job(name),
                'changed session signal '+name)
        # Resolve the exact main process from retail initctl, never pgrep by name.
        result[name] = (COMMON+('start on '+trigger+'\n' if trigger else '')+
                        'stop on stopping xsession\npost-start script\n'
                        '  set -- $(/sbin/initctl status '+target+')\n'
                        '  test "$2" = "start/running,"\n  test "$3" = process\n'
                        '  exec /init --signal "$4"\nend script\n')


def desktop_jobs(result, job, *, shell=False, haptics=False):
    """Use the retail X session events without pretending the SGX or cellular stack ran."""
    for name, (_, program) in GRAPHICS.items():
        source = job(name)
        lifecycle = [s for s in original.lines(source)
                     if s.startswith(('stop on ', 'respawn', 'expect ', 'nice ', 'oom '))]
        require(program in source and 'respawn limit 3 300' in lifecycle and
                ('expect stop' in lifecycle) == (name in ('xomap', 'xsession/mthome')),
                'unexpected desktop service '+name)
        if name == 'xomap':
            require('-sigstop' in source, 'Xorg readiness not declared')
            lifecycle[lifecycle.index('stop on stopping sgx')] = 'stop on stopping group-x'
        result[name] = COMMON+'\n'.join(lifecycle)+'\nexec /init '+program+'\n'

    # The offline pack cannot load until both buses pass ListNames. Leave
    # publication in the original bus job, but request it before Xorg.
    result['xsession/dbus'] += 'start on fajita-session-requested\n'
    require('start xomap' in job('group-x') and 'stop on stopping xomap' in job('xsession') and
            'XSESSION_DEFAULT_STARTING' in job('xsession') and 'task' in job('tracker-init') and
            '/home/user/.cache/tracker' in job('tracker-init'), 'changed desktop prerequisites')
    result['tracker-init'] = (COMMON+'start on fajita-session-requested\ntask\nscript\n'
                              '  /bin/busybox mkdir -p /home/user/.cache/tracker /home/user/.local/share/tracker/data\n'
                              '  /bin/busybox chown 1000:1000 /home/user/.cache/tracker '
                              '/home/user/.local/share/tracker /home/user/.local/share/tracker/data\nend script\n')
    result['group-x'] = (COMMON+'start on fajita-x-ready\nstop on core_shutdown\n'
                         'post-start exec /sbin/start xomap\n')
    result['xsession'] = (COMMON+'start on started xomap and stopped tracker-init RESULT=ok and fajita-desktop-ready\n'
                          'stop on stopping xomap\npost-start exec /sbin/initctl emit --no-wait XSESSION_DEFAULT_STARTING\n')

    # Retain the N9 job order, normal (non-first-use) waits and two real
    # desktop events. The adapter hands over each channel at device readiness.
    group = list(original.lines(job('xsession/group-desktop')))
    commands = ['start on XSESSION_DEFAULT_STARTING', 'stop on stopping xsession']
    if shell:
        shell_jobs(result, job, haptics)
        commands += ['start --no-wait xsession/mprogressindicator || true',
                     'start xsession/mthemedaemon || true',
                     'start xsession/applauncherd PAR1=--boot-mode || true']
    commands += ['start xsession/mcompositor || true', 'sleep 1']
    if shell:
        commands.append('start xsession/sysuid || true')
    commands.append('sleep 1')
    if shell:
        commands.append('start xsession/mpi-animation || true')
    commands += ['start xsession/meego-im-uiserver || true', 'start xsession/mthome PAR1=-prestart || true',
                 'sleep 3', 'initctl emit --no-wait DESKTOP_READY', 'sleep 1']
    if haptics:
        commands.extend('start '+name+' || true' for name in FEEDBACK)
    commands += ['sleep 1', 'sleep 1', 'initctl emit --no-wait GROUP_DESKTOP_DONE']
    pos = 0
    for line in commands:
        pos = group.index(line, pos)+1
    script = []
    for command in commands[2:]:
        command = command.removesuffix(' || true')
        if command.startswith('sleep '):
            command = '/bin/busybox '+command
        script.append('  '+command)
        if command.startswith('initctl emit '):
            script.append('  echo 1 > /run/'+command.split()[-1])
    result['xsession/group-desktop'] = COMMON+'\n'.join(
        commands[:2]+['post-start script', *script, 'end script', ''])
    require('start on GROUP_DESKTOP_DONE' in job(LOAD), 'unexpected retail load trigger')
    for name in (LOAD, NETWORK):
        result[name] = result[name].replace('start on fajita-home-started', 'start on GROUP_DESKTOP_DONE')


def projection(tree, *, system=False, desktop=False, shell=False, haptics=False):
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
    require((not shell or desktop) and (not haptics or shell), 'wrong shell generation')
    if desktop:
        require(system, 'desktop requires the system service generation')
        desktop_jobs(result, job, shell=shell, haptics=haptics)
    mandatory = {line.strip() for line in tree.resolve('etc/init.conf').decode().splitlines()}
    selected = ['mandatorybinary /sbin/initctl', 'mandatorybinary /usr/lib/gconf2/gconfd-2',
                'mandatory /etc/init/xsession/load-launcher.sh']
    if system:
        selected += ['mandatorybinary /sbin/mce', 'mandatorybinary /usr/sbin/sensord']
    if desktop:
        selected += ['mandatorybinary '+program for _, program in GRAPHICS.values()]
    if shell:
        selected += ['mandatorybinary '+SHELL[n][1] for n in (THEME, SYSUI)]
    selected += ['mandatory /etc/init/'+n+'.conf' for n in result]
    manifest = [line for line in selected if line in mandatory]
    require(len(manifest) == (31 if shell else 27 if desktop else 18 if system else 8), 'unexpected mandatory list')
    return {ROOT+name+'.conf': value.encode() for name, value in result.items()} | {
        'etc/board-init.conf': ('\n'.join(manifest)+'\n').encode()}


def install(tree, *, system=True, desktop=False, shell=False, haptics=False):
    for alias in ('start', 'stop'):
        tree.link('sbin/'+alias, '/sbin/initctl', relative=True)
    for path, value in projection(tree, system=system, desktop=desktop, shell=shell, haptics=haptics).items():
        tree.file(path, value)


def check_mode(meta):
    hw = meta.get('hardware') or {}
    generation = meta.get('upstart')
    probes = ('history',)
    if 'pr13_layer' in meta:
        probes = ('media',)
    elif generation == 'shell':
        probes = ('history', 'keyboard', 'feedback')
    elif generation == 'desktop':
        probes = ('history', 'keyboard')
    require((generation is True or generation in ('system', 'desktop', 'shell')) and meta.get('mode') == 'ui-check' and
            meta.get('probe') in probes and
            meta.get('kernel_release') == linux739.RELEASE and
            hw.get('wifi') is False and hw.get('desktop') and hw.get('mcompositor') and
            set(hw) <= linux739.DESKTOP_INFO | {'startup_muted'} and
            not {'maintenance', 'performance', 'live_session', 'companion', 'rescue_copy',
                 'feedback', 'feedback_test', 'desktop_check'}.intersection(meta),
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
    shell = meta['upstart'] == 'shell'
    desktop = shell or meta['upstart'] == 'desktop'
    haptics = meta['probe'] == 'feedback'
    require((b'fajita-welcome-ready' in tree.resolve('init')) == shell, 'wrong shell generation')
    system = desktop or meta['upstart'] == 'system'
    require((b'fajita-desktop-ready' in tree.resolve('init')) == desktop, 'wrong desktop job generation')
    require((b'fajita-sensors-ready' in tree.resolve('init')) == system, 'wrong Upstart job generation')
    inputs = original.INPUTS | (original.SYSTEM_INPUTS if system else {}) | (original.DESKTOP_INPUTS if desktop else {})
    if shell:
        inputs |= original.SHELL_INPUTS
        if haptics:
            inputs |= original.FEEDBACK_INPUTS
    for path, digest in inputs.items():
        require(sha(tree.resolve(path)) == digest and
                meta['sources'].get(path) == dict(source='/'+path, sha256=digest), 'wrong Upstart input '+path)
    check_jobs(tree, system=system, desktop=desktop, shell=shell, haptics=haptics)


def check_jobs(tree, *, system=False, desktop=False, shell=False, haptics=False):
    active = projection(tree, system=system, desktop=desktop, shell=shell, haptics=haptics)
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
DESKTOP_GROUPS = (*SYSTEM_GROUPS, 'group-x', 'tracker-init')
SHELL_GROUPS = (*DESKTOP_GROUPS, *SIGNALS)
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
    shell = meta.get('upstart') == 'shell'
    desktop = shell or meta.get('upstart') == 'desktop'
    haptics = shell and meta.get('probe') == 'feedback'
    if not desktop:
        require(not re.search(r'^DESK ', text, re.M), 'unexpected desktop handoff')
    if not desktop and meta.get('upstart') != 'system':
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
    system = desktop or meta['upstart'] == 'system'
    services = DESKTOP if desktop else HANDOFF if system else SERVICES
    groups = DESKTOP_GROUPS if desktop else SYSTEM_GROUPS if system else GROUPS
    if shell:
        services = SHELL | (FEEDBACK if haptics else {})
        groups = (*SHELL_GROUPS, PLAYER, PLAYER_RESULT)
    routes = BUS_NAMES | {'dsme': 'system com.nokia.dsme', 'mce': 'system com.nokia.mce',
                          'sensord': 'system com.nokia.SensorService',
                          'xsession/mcompositor': 'session org.maemo.mcompositor.context'}
    modules = {'dbus': r'libexpat\.so', 'xsession/dbus': r'libexpat\.so',
               'dsme': r'/lib/dsme/dbusproxy\.so', 'mce': r'/usr/lib/mce/modules/libdisplay\.so',
               'sensord': r'libsensorfw\.so\.1', 'xomap': r'dummy_drv\.so',
               'xsession/mcompositor': r'libmcompositor\.so\.1',
               'xsession/meego-im-uiserver': r'libmeego-keyboard\.so',
               'xsession/mthome': r'libfajita-paint\.so'}
    modules.update({THEME: r'libQtSvg\.so\.4', APP_LAUNCHER: r'libapplauncherd\.so',
                    SYSUI: r'libsysuid-screenlock-nokia\.so', 'xsession/immvibed': r'pparam_Maemo_RM-696\.so',
                    'xsession/ngfd': r'libngfd_dbus\.so', 'xsession/mfeedbackd': r'libmeegofeedback-vibra\.so'})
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
        order = [owners[name][1] for name in list(services)[:13 if shell else 10 if desktop else 6]]
        require(order == sorted(order), 'wrong system start order')
    require(len(set(seen)) == len(seen) and len({i for _, i in owners.values()}) == len(owners) and
            min(i for _, i in owners.values()) > 1, 'duplicate or invalid service owner')
    if desktop:
        x, wm, ime, home = [owners[name][1] for name in GRAPHICS]
        for (name, (_, program)), count in zip(GRAPHICS.items(), (3, 2, 0, 1), strict=True):
            once('DESK job='+name+' ', f'pid={owners[name][1]} group=ui channels={count}')
        require(process('Swipe', GRAPHICS['xsession/mcompositor'][1], 1000, r'libnokiaswipeextension\.so') == wm and
                process('XInput', GRAPHICS['xomap'][1], 1000, r'mtev\.so') == x and
                process('KeyboardRaster', GRAPHICS['xsession/meego-im-uiserver'][1], 1000,
                        r'libfajita-raster\.so') == ime, 'inconsistent desktop modules')
        once('X pid=', rf'{x} Home pid={home} bridge pid=\d+')
        once('WM start=', rf'{wm} renderer=\d+ hub=\d+')
        ready = int(once('DESK ready ms=', r'(\d+)')[1])
        welcome = int(once('MPI welcome=', r'1 ms=(\d+)')[1])
        require(0 < ready < welcome and 6000 <= welcome < 8000, 'incorrect group-desktop event timing')
        require(all(owners[n][1] > home for n in list(SERVICES)[1:]), 'session work preceded Home')
    if shell:
        player = process('Startup', ANIMATION[PLAYER][1], 1000, r'libGLESv2\.so')
        row = once('DESK player ', rf'outer=(\d+) inner={player} parent={init}')
        require(int(row[1]) > 1 and int(row[1]) not in seen and player not in {i for _, i in owners.values()},
                'invalid player identity')
        seen.append(int(row[1]))
        once('MPI start=', rf'{player} renderer=\d+')
        once('DESK stopped ', 'ok=1 gone=1 requested=1')
        once('MPI reaped=', '1')
        once('THEME pid=', f'{owners[THEME][1]} ready=1')
        once('System UI pid=', str(owners[SYSUI][1]))
        once('LAUNCHER pid=', f'{owners[APP_LAUNCHER][1]} ready=1')
        once('DESK normal pid=', f'{owners[APP_LAUNCHER][1]} sent=1')
        once('DESK job='+PLAYER+' ', f'pid={player} group=default channels=2')
        extra = {THEME: 'default', APP_LAUNCHER: 'apps', SYSUI: 'ui'}
        if haptics:
            extra.update(dict.fromkeys(FEEDBACK, 'default'))
            pids = [owners[n][1] for n in FEEDBACK]
            require(home < min(pids) and pids == sorted(pids), 'wrong feedback order')
        for name, group in extra.items():
            once('DESK job='+name+' ', f'pid={owners[name][1]} group={group} channels=0')
        require(len(re.findall('^DESK ', text, re.M)) == len(extra)+9, 'unexpected shell dispatch')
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
    panel = ('panel', 'x') if desktop else ()
    early = ('request', 'buses', *panel, 'mode', 'dsme', 'samples', 'devices') if system else ()
    release = 'desktop' if desktop else 'home'
    power = ('power',) if system else ()
    startup = ('player', 'welcome') if shell else ()
    blocks = ('before', 'level', 'system', *early, release, *startup, 'session', 'final', *recovery,
              'stop', 'shutdown', *power, 'stopped')
    counts = dict(before=0, system=2 if system else 1, buses=3, x=4, dsme=4+desktop, devices=6+desktop,
                  session=len(owners), final=len(owners), stopped=0)
    expected, offset = [], 0
    stop = 'xomap stop/waiting' if desktop else 'xsession stop/waiting'
    for phase in blocks:
        if phase == ('welcome' if shell else 'session' if desktop else 'home') and meta['probe'] == 'media':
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
        if phase == 'player':
            require(lines == [PLAYER+' start/running, process '+str(player)], 'wrong player job')
            continue
        if phase in recovery:
            require(lines == [recovery[phase][1]], 'unconfirmed clipboard recovery '+phase)
            continue
        if phase not in counts:
            require(lines == ([stop] if phase == 'stop' else []), 'unexpected '+phase+' output')
            continue
        states = {line.partition(' ')[0]: line.partition(' ')[2] for line in lines}
        require(len(states) == len(lines) and states.keys() == owners.keys() | set(groups), 'unexpected active job')
        for name, state in states.items():
            wanted = 'stop/waiting'
            if name in active:
                wanted = 'start/running, process '+str(owners[name][1])
            elif shell and name == PLAYER and phase == 'session':
                require(state in ('stop/waiting', 'start/running, process '+str(player)), 'wrong animation owner')
                continue
            elif ((shell and name in SIGNALS and phase in ('session', 'final')) or
                  (name == 'group-dbus' and active) or
                  (name == 'group-x' and 'xomap' in active) or
                  (name in ('xsession', 'xsession/group-desktop') and
                   ('xsession/mthome' if desktop else 'xsession/dbus') in active) or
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
    display = ('PANEL_INPUT setup=1', 'UP control=panel ', 'DESK job=xomap ', 'UP end=x') if desktop else ()
    start = (('UP init=before ', 'UP end=system', '[OK] PR1.3 system bus rc=0', 'UP control=request ',
              'UP end=buses', 'SESSION published=', 'SESSION_BUS=PASS', 'DSP accelerometer=', 'SENSOR ready=1 ', *display, 'UP control=mode ',
              'UP end=dsme', 'DSME peer=', 'Heartbeat pid=', 'SENSOR input=', 'UP control=samples ', 'UP end=devices')
             if system else ('[OK] PR1.3 system bus rc=0', 'UP init=before ', 'UP end=system', 'SESSION_BUS=PASS'))
    sequence = ('THEME pid=', 'MPI start=', 'UP control=desktop ', 'DESK job=xsession/mcompositor ',
                'WM start=', 'System UI pid=', 'MPI animation=1', 'DESK job=xsession/meego-im-uiserver ',
                'LAUNCHER pid=', 'DESK job=xsession/mthome ', '[OK] Desktop Home launch rc=0',
                'DESK ready ms=', 'MPI welcome=1 ') if desktop else ('UP control=home ',)
    if shell:
        sequence = ('UP control=desktop ', 'DESK job='+PLAYER+' ', 'MPI start=', 'DESK job='+THEME+' ',
                    'THEME pid=', 'DESK job='+APP_LAUNCHER+' ', 'DESK job=xsession/mcompositor ', 'WM start=',
                    'DESK job='+SYSUI+' ', 'System UI pid=', 'MPI animation=1', 'DESK job=xsession/meego-im-uiserver ',
                    'LAUNCHER pid=', 'DESK job=xsession/mthome ', 'DESK player ', 'UP end=player',
                    '[OK] Desktop Home launch rc=0', 'DESK ready ms=', 'DESK normal pid=', 'UP end=welcome',
                    'MPI welcome=1 ')
        require(text.index('MPI welcome=1 ') < text.index('MPI reaped=1') < text.index('UP init=final '),
                'wrong animation lifecycle')
    points = (*start, *sequence,
              'UP end=session', 'XSESSION ready=1 ',
              'UP init=final ', 'UP end=stopped', *(('SESSION cleared=1',) if system else ()),
              'VIEWER_EXIT=finished')
    order = [text.find(point) for point in points]
    require(min(order) >= 0 and order == sorted(order), 'wrong Upstart handoff order')
    result = dict(guest_pid=1, services=list(owners), jobs_stopped=len(owners)+len(groups),
                  clipboard_recovery=bool(recovery), media_binds=meta.get('probe') == 'media')
    if haptics:
        result['feedback_owner'] = owners['xsession/immvibed']
    return result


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
        role = 'service' if name in SHELL | FEEDBACK | ANIMATION else 'group' if name in SHELL_GROUPS else 'excluded'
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
