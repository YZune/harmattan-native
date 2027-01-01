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


CSD = (b'for PLUGIN in $PLUGINDIR/*\n    if [ -e $PIDFILE ]; then\ncmt-reset\nfi\n    PID=$$\n'
       b'    if [ -n "$OOM_ADJUST" ]; then\necho $OOM_ADJUST > /proc/$PID/oom_adj\nfi\n'
       b'    test "$CONSOLE" = 1 || echo quiet\nexec $DAEMON -z $PLUGINS\n')


def source(system=False, desktop=False, shell=False, haptics=False, policy=False, ohm=False, fifo=False, cell=False, hal=False):
    tree = Tree()
    mandatory = ['mandatorybinary /sbin/initctl', 'mandatorybinary /usr/lib/gconf2/gconfd-2',
                 'mandatory /etc/init/xsession/load-launcher.sh']
    if fifo:
        mandatory.extend(('mandatory /etc/init/xsession/fifo-to-initctl.conf', 'mandatory /'+stock.FIFO))
        tree.file('etc/init/xsession/fifo-to-initctl.conf', b'stop on stopping xsession\nrespawn\n'
                  b'respawn limit 3 300\noom -3\nexec /etc/init/xsession/fifo-to-initctl.sh\n')
        if not cell:
            tree.file('etc/init/xsession/ui-startup/start-celluid.conf', b'start on VIDEO_END\n')
        tree.file(board.ROOT+board.FIFO_SCRIPT, b'reader', 0o755)
        tree.link('usr/bin/cut', '/bin/busybox')
    if hal:
        tree.file('usr/lib/csd/csd.sh', CSD)
        tree.file('etc/init/group-hal.conf', b'start on started stserver-normal\nstop on core_shutdown\n'
                  b'start csd\nstart sscd\n')
        mandatory.append('mandatory /etc/init/group-hal.conf')
        for name, command in (('csd', 'respawn limit 10 300\nexpect stop\nexec $CSD start'),
                              ('sscd', 'respawn limit 3 300\nexec /usr/sbin/sscd --no-info $SSC_OPTIONS')):
            mandatory.extend(['mandatorybinary /usr/sbin/'+name, 'mandatory /etc/init/'+name+'.conf'])
            tree.file('etc/init/'+name+'.conf', ('stop on core_shutdown\nreboot\nrespawn\n'+command+'\n').encode())
    if cell:
        for launcher, (event, job) in board.LAUNCHES.items():
            program = board.CELL_JOBS[job][1]
            args = ' -remote-theme' if job == board.DEVLOCK else ''
            mandatory += ['mandatorybinary '+program, 'mandatory /etc/init/'+job+'.conf',
                          'mandatory /etc/init/'+launcher+'.conf']
            tree.file('etc/init/'+job+'.conf', (
                'stop on stopping xsession\nrespawn\nrespawn limit 3 300\nreboot\nnice -2\noom -2\n'
                'test $UPSTART_JOB_RESPAWNED -eq 1 && PAR1=""\n'
                f'exec /usr/bin/aegis-exec -s -u user -l "exec {program}{args} $PAR1"\n').encode())
            tree.file('etc/init/'+launcher+'.conf', (
                f'start on {event}\nstop on stopping xsession\nif [ ! $RUNLEVEL -eq 2 ] ; then\n'
                'for i in 1 2 3; do\nsleep 5\n/usr/bin/aegis-exec -s -u user -l "dbus-send --session '
                f'--print-reply --reply-timeout=10000 --dest=com.nokia.{job.split("/")[-1]} '
                '--type=\\"method_call\\" /org/maemo/m com.nokia.MApplicationIf.launch" || failed=1\n').encode())
    if ohm:
        mandatory.extend(('mandatorybinary /usr/sbin/ohmd', 'mandatory /etc/init/ohmd.conf'))
        tree.file('etc/init/ohmd.conf', b'stop on stopping dbus\nrespawn\nrespawn limit 3 300\nreboot\noom -10\n'
                  b'export TZ=twilightzone\nexec /usr/sbin/ohmd --no-daemon\n')
    if policy:
        for name in (board.TIMED, board.KEYS):
            mandatory.extend(('mandatorybinary '+board.POLICY[name][1], 'mandatory /etc/init/'+name+'.conf'))
    if shell:
        for name in (board.THEME, board.SYSUI):
            mandatory.extend(('mandatorybinary '+board.SHELL[name][1], 'mandatory /etc/init/'+name+'.conf'))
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
        tree.file('etc/init/group-mce.conf', b'start on started stserver-normal\nstart mce\nstart ohmd\nstart sensord\n')
        tree.file('etc/init/xsession/group-desktop.conf',
                  b'start on XSESSION_DEFAULT_STARTING\nstop on stopping xsession\nstart xsession/dbus\n'
                  b'start --no-wait xsession/mprogressindicator || true\nstart --no-wait xsession/fifo-to-initctl\nstart xsession/timed || true\n'
                  b'start xsession/mthemedaemon || true\nstart xsession/policy-cfd || true\n'
                  b'start xsession/applauncherd PAR1=--boot-mode || true\nstart xsession/mcompositor || true\n'
                  b'sleep 1\nstart xsession/sysuid || true\nstart xsession/qmkeyd || true\n'
                  b'start xsession/devicelockd PAR1=-prestart || true\nsleep 1\nstart xsession/mpi-animation || true\n'
                  b'start xsession/meego-im-uiserver || true\n'
                  b'start xsession/mthome PAR1=-prestart || true\nsleep 3\ninitctl emit --no-wait DESKTOP_READY\n'
                  b'start xsession/celluid PAR1=-prestart || true\nsleep 1\nstart xsession/immvibed || true\nstart xsession/ngfd || true\n'
                  b'start xsession/mfeedbackd || true\nsleep 1\nsleep 1\ninitctl emit --no-wait GROUP_DESKTOP_DONE\n')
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
            if name == 'xsession/mcompositor':
                data += 'if [ $UPSTART_JOB_RESPAWNED -eq 1 ]; then\ninitctl emit  --no-wait mcompositor-restarted\nfi\n'
            if name == 'xsession/meego-im-uiserver':
                data = 'start on mcompositor-restarted\n'+data.replace('stopping xsession', 'stopping xsession/mcompositor')
            if name in ('xomap', 'xsession/mthome'):
                data += 'expect stop\n'
            tree.file('etc/init/'+name+'.conf', (data+'exec '+program+' -sigstop\n').encode())
    if shell:
        jobs = {n: board.SHELL[n] for n in (board.THEME, board.APP_LAUNCHER, board.SYSUI)}
        for name, (_, path) in (jobs | board.ANIMATION | board.FEEDBACK).items():
            text = 'stop on stopping xsession\nexec '+path.removesuffix('.bin')+'\n'
            if name != board.PLAYER:
                text += 'respawn\nrespawn limit 3 300\nreboot\n'
            tree.file('etc/init/'+name+'.conf', text.encode())
        for name, signal in zip(board.SIGNALS, ('-16', '-SIGUSR2', '-SIGUSR1'), strict=True):
            tree.file('etc/init/'+name+'.conf', ('start on CELLUI_READY and ohm-running and GROUP_DESKTOP_DONE\nstop on stopping xsession\nkill '+signal+'\n').encode())
    if policy:
        for name, entry in ((board.TIMED, 'DAEMON=/usr/bin/timed\nexec $DAEMON $TIMED_OPTS'),
                            (board.CONTEXT, 'exec /usr/sbin/pcfd -c /etc/pcfd.conf'),
                            (board.KEYS, 'exec /usr/sbin/qmkeyd2')):
            stop = 'stopping xsession' if name == board.CONTEXT else 'core_shutdown'
            text = f'stop on {stop}\nrespawn\nrespawn limit 3 300\nreboot\noom -2\n{entry}\n'
            tree.file('etc/init/'+name+'.conf', text.encode())
    board.install(tree, system=system, desktop=desktop, shell=shell, haptics=haptics, policy=policy, ohm=ohm,
                  fifo=fifo, cell=cell, hal=hal)
    return tree


def example(history=True, system=False, desktop=False, *, shell=False, haptics=False, policy=False, rejoin=False,
            media=True, ohm=False, service_recovery=False, fifo=False, cell=False, hal=False):
    services = board.DESKTOP if desktop else board.HANDOFF if system else board.SERVICES
    group_names = board.DESKTOP_GROUPS if desktop else board.SYSTEM_GROUPS if system else board.GROUPS
    if shell:
        services = (board.HAL_JOBS if hal else board.CELL_JOBS if cell else board.FIFO_JOBS if fifo else board.OHM if ohm else board.POLICY if policy else board.SHELL) | (board.FEEDBACK if haptics else {})
        group_names = (*board.SHELL_GROUPS, board.PLAYER, board.PLAYER_RESULT)
        if fifo:
            group_names += (board.VIDEO_END,)
        if cell:
            group_names += (*board.LAUNCHES, board.LOCK_DONE)
        if hal:
            group_names += ('group-hal',)
    rows = []
    wm, ime = 'xsession/mcompositor', 'xsession/meego-im-uiserver'
    replacements = {wm: (105, 62), ime: (107, 64)} if rejoin else {}

    def inner(job):
        order = list(services)
        if cell:
            order.remove(board.DEVLOCK)
            order.remove(board.CELL)
            order.insert(order.index(ime), board.DEVLOCK)
            order.insert(order.index('xsession/mthome')+1, board.CELL)
        pid = 7+order.index(job)
        first = 17 if hal else 15
        if fifo and job == board.FIFO:
            return first
        return pid + (fifo and pid >= first)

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
                outer, pid = 30+index, inner(name)
                if phase == 'final' and name in replacements:
                    outer, pid = replacements[name]
                rows.append(f'UP owner={phase} job={name} outer={outer} inner={pid} parent=18')
                lines.append(f'{name} start/running, process {pid}')
            else:
                lines.append(name+' stop/waiting')
        for name in group_names:
            if shell and name == board.PLAYER and phase == 'session':
                lines.append(name+' start/running, process 60')
            else:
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
        if hal:
            running.append('group-hal')
        snapshot('devices', 6+desktop+ohm+2*hal, running)
        if ohm:
            process('OHMTransport', '/usr/sbin/ohmd', inner('ohmd'), 'libfajita-ohm-event.so')
            rows.extend(['[OK] OHM owner rc=0', str(inner('ohmd'))])
            process('OHMStartup', '/usr/sbin/ohmd', inner('ohmd'), 'libohm_upstart.so')
            ctl('ohm', [f'ohmd start/running, process {inner("ohmd")}'])
        if shell:
            running.extend(['xsession', 'xsession/group-desktop', *board.SIGNALS])
            ctl('desktop')
            if ohm:
                rows.extend([f'OHM peer={inner("ohmd")} uid=1000 gid=1000', 'OHM forwarded=1'])
            def dispatch(name, group='default', channels=0):
                rows.append(f'DESK job={name} pid={inner(name)} group={group} channels={channels}')

            rows.extend(['DESK job=xsession/mprogressindicator pid=60 group=default channels=2',
                         'MPI start=60 renderer=51'])
            dispatch(board.THEME)
            rows.append(f'THEME pid={inner(board.THEME)} ready=1')
            dispatch(board.APP_LAUNCHER, 'apps')
            dispatch(wm, 'ui', 2)
            rows.append(f'WM start={inner(wm)} renderer=53 hub=54')
            dispatch(board.SYSUI, 'ui')
            rows.append(f'System UI pid={inner(board.SYSUI)}')
            rows.append('MPI animation=1')
            dispatch(ime, 'ui')
            rows.append(f'LAUNCHER pid={inner(board.APP_LAUNCHER)} ready=1')
            dispatch('xsession/mthome', 'ui', 1)
            if fifo:
                rows.append(f'FIFO reader={inner(board.FIFO)} pipe=1')
            rows.append('DESK player outer=100 inner=60 parent=18')
            ctl('player', ['xsession/mprogressindicator start/running, process 60'])
            rows.extend(['[OK] Desktop Home launch rc=0', f"X pid=10 Home pid={inner('xsession/mthome')} bridge pid=56",
                         'DESK ready ms=3004', f'DESK normal pid={inner(board.APP_LAUNCHER)} sent=1'])
            if haptics:
                for name in board.FEEDBACK:
                    dispatch(name)
        elif desktop:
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
    if media and not history and not haptics and not rejoin:
        from core.pr13.media_actions import mounts
        rows.append(f'UP media={len(mounts(True))} ro=1')
    if not desktop:
        ctl('home')
    if shell:
        ctl('welcome', ['xsession/mwelcome start/running'] if cell else [])
        rows.append('MPI welcome=1 ms=6030')
    running.append(board.NETWORK)
    snapshot('session', len(services), running)
    modules = ['libexpat.so', 'lib', 'libexpat.so', '/lib/dsme/dbusproxy.so',
               '/usr/lib/mce/modules/libdisplay.so', 'libsensorfw.so.1'] if system else []
    names = board.BUS_NAMES | dict(dsme='system com.nokia.dsme', mce='system com.nokia.mce',
                                   sensord='system com.nokia.SensorService')
    if desktop:
        modules.insert(3, 'dummy_drv.so')
        if shell:
            modules.extend(['libQtSvg.so.4', 'libapplauncherd.so', 'libmcompositor.so.1',
                            'libsysuid-screenlock-nokia.so', 'libmeego-keyboard.so', 'libfajita-paint.so'])
            modules.extend(['lib']*7 + ['pparam_Maemo_RM-696.so', 'libngfd_dbus.so', 'libmeegofeedback-vibra.so'])
            if ohm:
                modules.insert(inner('ohmd')-7, 'libohm_resource.so')
                names['ohmd'] = 'system org.freedesktop.ohm'
                process('PlaybackPolicy', '/usr/sbin/ohmd', inner('ohmd'), 'libohm_media.so')
                for name in ('system org.maemo.resource.manager', 'session org.maemo.Playback.Manager'):
                    rows.append(f'BUS {name} pid={inner("ohmd")} other=0')
                for role, lib in (('KeyTransport', 'libfajita-qmkeys.so'), ('KeyClient', 'libqmsystem2.so.1'),
                                  ('VolumeBar', 'libsysuid-volume-nokia.so')):
                    process(role, '/usr/bin/sysuid', inner(board.SYSUI), lib)
            if hal:
                modules[8:8] = ['libcsd-sim1.so', 'libisi.so.1']
                process('CellularNetwork', '/usr/sbin/csd', inner('csd'), 'libcsd-csnet.so')
                process('OfflineRadio', '/sbin/mce', inner('mce'), 'libradiostates.so')
                process('LockAngle', '/usr/bin/devicelockd', inner(board.DEVLOCK), 'libfajita-lock-orientation.so')
                status = (f'sim={inner("csd")} ssc={inner("sscd")} phone={inner("sscd")} mce={inner("mce")} '
                          'csnet=0 status=ModemNotReady modem=Starting power=None phonet=None radios=0')
                rows.extend(['[OK] Offline session rc=0', 'HAL phase=session '+status,
                             '[OK] Lock plugin rc=0', 'HAL plugin=LockUIPlugin interface=1 bound=1'])
            if policy:
                for name, module in ((board.TIMED, 'libtimed.so.0'), (board.CONTEXT, 'libcontextprovider.so.0'),
                                     (board.KEYS, 'libQtNetwork.so.4')):
                    modules.insert(list(services).index(name), module)
                if fifo:
                    modules.insert(list(services).index(board.FIFO), 'libc.so.6')
                if cell:
                    for name, module in ((board.DEVLOCK, 'libMssfCryptoQt.so.0'), (board.CELL, 'libcellular-qt.so.1')):
                        modules.insert(list(services).index(name), module)
                        rows.extend(['[OK] '+services[name][0]+' owner rc=0', str(inner(name))])
                names[board.CONTEXT] = 'system com.nokia.policy.pcfd'
                process('TimeDevice', '/usr/bin/timed', inner(board.TIMED), 'libfajita-time-device.so')
                rows.extend(['[OK] PR1.3 timed owner rc=0', str(inner(board.TIMED)), 'POLICY input=1 manager=1 context=1'])
            process('Startup', '/usr/bin/MProgressIndicator', 60, 'libGLESv2.so')
        else:
            modules.extend(['libmcompositor.so.1', 'libmeego-keyboard.so', 'libfajita-paint.so'])
        names['xsession/mcompositor'] = 'session org.maemo.mcompositor.context'
        process('XInput', '/usr/bin/Xorg', 10, 'mtev.so')
        process('Swipe', '/usr/bin/mcompositor', inner(wm), 'libnokiaswipeextension.so')
        if not rejoin:
            process('KeyboardRaster', '/usr/bin/meego-im-uiserver', inner(ime), 'libfajita-raster.so')
    for index, (name, (role, path)) in enumerate(services.items()):
        pid = inner(name) if system else 30+index
        if rejoin and name == ime:
            continue
        process(role, path, pid, modules[index] if index < len(modules) else 'lib', 0 if name == board.FIFO else 1000)
        if name in names:
            rows.append(f'BUS {names[name]} pid={pid} other=0')
    rows.append('XSESSION ready=1 mute=0 imports=0 recover=1 text=7 media=2')
    if shell:
        if fifo:
            rows.append(f'FIFO VIDEO_END={inner(board.FIFO)} player=60')
            running.append(board.VIDEO_END)
        if hal:
            rows.extend([f'WM flight_decline={inner(board.CELL)} ms=160', 'WM sim_banner_ms=1100',
                         'UI_TEST image=0 label=home front=home',
                         '[OK] Offline final rc=0', 'HAL phase=final '+status])
        if cell:
            rows.append('CELL cell=18.58 18.61 1 lock=18.60 18.65 1 done=18.64')
            running.extend([*board.LAUNCHES, board.LOCK_DONE])
        rows.extend(['DESK stopped ok=1 gone=1 requested=1', 'MPI reaped=1'])
    if rejoin:
        process('AppGLHub', '/bin/app-gles-hub', 54, 'ld-musl-aarch64.so.1')
        process('Freedreno', '/bin/gles-worker', 53, 'libgallium-25.2.7.so')
        rows.append('MPI eos=1 errors=0')
        process('InitialKeyboard', '/usr/bin/meego-im-uiserver', inner(ime), 'libmeego-keyboard.so')
        process('InitialRaster', '/usr/bin/meego-im-uiserver', inner(ime), 'libfajita-raster.so')
        rows.extend([f'REJOIN injected={ime} pid={inner(ime)}', f'REJOIN job={ime} pid=59 group=ui channels=0'])
        ctl('ime-rejoined', [f'{ime} start/running, process 59'])
        rows.append(f'REJOIN owner={ime} outer=104 inner=59 parent=18')
        process('RestartedKeyboard', '/usr/bin/meego-im-uiserver', 59, 'libmeego-keyboard.so')
        process('RestartedRaster', '/usr/bin/meego-im-uiserver', 59, 'libfajita-raster.so')
        rows.extend(['[OK] Recovered IME owner rc=0', '59', f'REJOIN injected={wm} pid={inner(wm)}',
                     'WM gl_log lines=18 skipped=0 complete=1', 'REJOIN retired=53 idle=1',
                     f'REJOIN job={wm} pid=62 group=ui channels=2', 'WM start=62 renderer=61 hub=54',
                     f'REJOIN job={ime} pid=64 group=ui channels=0'])
        ctl('wm-rejoined', [f'{wm} start/running, process 62'])
        rows.extend(['REJOIN event=mcompositor-restarted pid=62', f'REJOIN owner={wm} outer=105 inner=62 parent=18'])
        ctl('ime-followed', [f'{ime} start/running, process 64'])
        rows.extend([f'REJOIN owner={ime} outer=107 inner=64 parent=18',
                     '[OK] Recovered WM owner rc=0', '62', '[OK] Dependent IME owner rc=0', '64'])
        for role, module in [('Compositor', 'libmcompositor.so.1'), ('Swipe', 'libnokiaswipeextension.so'),
                             ('Graphics', 'libGLESv2.so')]:
            process('Recovered'+role, '/usr/bin/mcompositor', 62, module)
        process('RecoveredFreedreno', '/bin/gles-worker', 61, 'libgallium-25.2.7.so')
        rows.extend(['REJOIN ready=1', 'WM key_shadow=note pid=64', 'WM key_shadow=text pid=64'])
        process('Keyboard', '/usr/bin/meego-im-uiserver', 64, 'libmeego-keyboard.so')
        process('KeyboardRaster', '/usr/bin/meego-im-uiserver', 64, 'libfajita-raster.so')
    rows.append('END status=0 updates=1')
    snapshot('final', len(services), running)
    if service_recovery:
        def sample(phase, peer):
            client = inner(board.SYSUI)
            rows.append(f'KEYS sample={phase} client={client} peer={peer} input=1')
            for action in ('connected', 'delivery', 'delivery'):
                for token in (1, 2, 3):
                    rows.append(f'KEYS {action} client={client} token={token} peer={peer}')

        faults = [(board.TIMED, 'time', 'RenewedTime', 'libtimed.so.0'),
                  (board.CONTEXT, 'context', 'RenewedContext', 'libcontextprovider.so.0'),
                  (board.KEYS, 'keys', 'RenewedKeys', 'libQtNetwork.so.4')]
        if ohm:
            faults.append(('ohmd', 'ohm', 'RenewedOHM', 'libohm_resource.so'))
        for new, (name, label, role, module) in enumerate(faults, 72):
            if name == board.KEYS and ohm:
                sample(0, inner(name))
            if name == 'ohmd':
                rows.append('OHM playback=1 polls=13')
            rows.append(f'POLICY restarted={name} old={inner(name)} outer={new+70} inner={new} parent=18')
            path = services[name][1]
            process(role, path, new, module)
            if name == board.TIMED:
                process('RenewedClock', path, new, 'libfajita-time-device.so')
            if name == 'ohmd':
                process('RenewedStartup', path, new, 'libohm_upstart.so')
                process('RenewedMedia', path, new, 'libohm_media.so')
                for owner in ('OHM', 'resource', 'playback'):
                    rows.extend([f'[OK] Renewed {owner} owner rc=0', str(new)])
            elif name == board.KEYS:
                if ohm:
                    sample(1, new)
                else:
                    rows.append(f'POLICY reopened=1 peer={new} previous=0')
            else:
                rows.extend([f'[OK] Renewed {label} owner rc=0', str(new)])
            ctl(label+'-restarted', [f'{name} start/running, process {new}'])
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


class FirstUse(unittest.TestCase):
    def test_setup_needs_network_jobs_and_a_matching_session(self):
        valid = meta() | dict(upstart='networks', probe='feedback', pr13_setup='configured')
        board.check_mode(valid)
        for changed in (dict(upstart='hal'), dict(pr13_setup=None), dict(pr13_setup=True),
                        dict(pr13_setup='fresh'), dict(probe='history'), dict(mode='panel')):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                board.check_mode(valid | changed)
        for mode in board.SETUP_MODES:
            board.check_mode(dict(upstart=board.BLUETOOTH_MODE, pr13_setup=mode, chinese=True,
                                  kernel_source='argument', kernel_release=meta()['kernel_release'],
                                  mode='panel', feedback=True, hardware=dict(wcn739='online', seconds=300,
                                  baseband_causes=True, baseband_gw=True, baseband_rf=True, wifi=False,
                                  desktop=True, mcompositor=True, retail_ui=True, startup_muted=True,
                                  sha256='0'*64, bytes=1)))

    def test_configured_offline_ram_requires_normal_panel_and_no_replay(self):
        valid = meta() | dict(mode='panel', feedback=True, upstart='networks', pr13_setup='configured')
        del valid['probe']
        board.check_mode(valid)
        self.assertTrue(board.offline_desktop(valid))
        for change in (dict(probe='feedback'), dict(performance=True), dict(feedback=False),
                       dict(pr13_setup='fresh'), dict(companion=True), dict(pr13_layer='layer'),
                       *(dict(hardware=valid['hardware'] | {key: True})
                         for key in ('resident', 'wcn739', 'wifi', 'rom'))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                board.check_mode(valid | change)

    def test_overlay_preserves_retail_activation_and_seeds_the_merged_root(self):
        from unittest.mock import patch
        valid = dict(mode='panel', upstart='networks', pr13_setup='configured', feedback=True,
                     kernel_release=meta()['kernel_release'], hardware=meta()['hardware'],
                     pr13_layer={}, pr13_overlay=dict(offline=True))
        board.check_mode(valid)
        for change in (dict(upstart='hal'), dict(pr13_setup='tutorial'), dict(pr13_overlay=None),
                       dict(pr13_overlay=dict(offline=False)), dict(pr13_layer=None), dict(pr13_layer=dict(media=[])),
                       dict(pr13_media=True), dict(pr13_local_actions=True), dict(probe='media', mode='ui-check'),
                       dict(hardware=valid['hardware'] | dict(resident=True)),
                       dict(hardware=valid['hardware'] | dict(wcn739='daily'))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                board.check_mode(valid | change)

        tree = Tree()
        with patch.object(board, 'projection', side_effect=AssertionError('legacy job projection')):
            board.install(tree, setup='configured', networks=True, overlay=True)
        self.assertFalse({board.PRESTART_RAM, board.BROWSER_RAM, board.MESSAGING_RAM}.intersection(tree.rows))
        self.assertFalse(any(path.startswith('etc/board-') for path in tree.rows))
        for path, data in board.setup_files('configured').items():
            self.assertEqual(tree.resolve('pr13-board/'+path), data)
        init = b'/run/pr13/merged\0/modules/overlay.ko\0'
        tree.file('init', init)
        shim = 'pr13-board/usr/bin/aegis-exec'
        tree.file(shim, b'\x7fELF\x01', 0o755)
        board.verify_overlay(tree, True)
        for path in ('etc/board-init.conf', board.ROOT+'dbus.conf'):
            with self.subTest(path=path), patch.dict(tree.rows, {path: tree.rows['init']}), self.assertRaises(ValueError):
                board.verify_overlay(tree, True)
        with self.assertRaises(ValueError):
            board.verify_overlay(tree, False)
        for path in (shim, 'pr13-board/'+board.ACCEPTED):
            item = tree.rows.pop(path)
            with self.subTest(path=path), self.assertRaises(ValueError):
                board.verify_overlay(tree, True)
            tree.rows[path] = item
        for data in (b'/modules/overlay.ko\0', b'/run/pr13/merged\0',
                     init+b'/etc/board-jobs\0', init+b'/etc/board-init.conf\0'):
            del tree.rows['init']
            tree.file('init', data)
            with self.subTest(data=data), self.assertRaises(ValueError):
                board.verify_overlay(tree, True)

    def test_configured_replay_excludes_other_probes_and_power(self):
        import retail_ui
        base = dict(upstart='networks', pr13_setup='configured', trace_version=2, mode='ui-check',
                    kernel_release='7.3.9-sdm845', feedback=True, chinese=True,
                    hardware=dict(wifi=False, desktop=True, mcompositor=True, retail_ui=True, seconds=150))
        for fields in ({}, dict(motion_check=True), dict(desktop_check=True), dict(apps_check=True),
                       dict(probe='interaction'), dict(probe='media', pr13_media=True),
                       dict(probe='local_actions', pr13_media=True, pr13_local_actions=True)):
            valid = base | fields
            board.check_mode(valid)
            self.assertTrue(board.offline_desktop(valid))
            self.assertFalse(board.controller(valid))
            self.assertTrue(board.bluetooth_jobs(valid))
            for change in (dict(pr13_setup='fresh'), dict(pr13_setup=None), dict(upstart='hal'),
                           dict(pr13_layer={}), dict(performance=True), dict(power_check=True), dict(retina=True)):
                with self.subTest(fields=fields, change=change), self.assertRaises(ValueError):
                    board.check_mode(valid | change)
        for probe in ('keyboard', 'history', 'raster', 'services', 'media', 'local_actions'):
            self.assertFalse(retail_ui.core_replay(base | dict(probe=probe)))
            with self.assertRaises(ValueError):
                board.check_mode(base | dict(probe=probe))

    def test_messaging_standby_is_only_bound_with_packed_actions(self):
        from dataclasses import replace
        from unittest.mock import patch
        from core.pr13 import local_actions as local
        path = local.MESSAGING_SERVICE
        ram = board.MESSAGING_RAM
        service = (b'Name=com.nokia.Messaging\nInterface=com.nokia.MessagingIf\n'
                   b'Exec=/usr/bin/invoker --type=m /usr/bin/messaging-ui -prestart\n')
        self.enterContext(patch.dict(local.INPUTS, {path: board.sha(service)}))
        tree = Tree()
        tree.file(path, service)
        tree.file('init', b'init', 0o755)
        archive = dict(upstart='networks', mode='panel', pr13_setup='configured', feedback=True,
                       kernel_release=meta()['kernel_release'], hardware=meta()['hardware'])
        daily = archive | dict(hardware=archive['hardware'] | dict(wcn739='daily'))
        # A historical daily image already had the activation, without a bind.
        board.verify_messaging_standby(tree, daily)
        packed = archive | dict(pr13_media=True, pr13_local_actions=True)
        board.check_mode(packed)
        with self.assertRaises(ValueError):
            board.verify_messaging_standby(tree, packed)
        for setup in (None, 'fresh', 'tutorial', 'cherry'):
            self.assertRaises(ValueError, board.messaging_standby, tree, setup)
        flag = board.messaging_standby(tree, 'configured')
        self.assertEqual(flag, f'-DPR13_MESSAGING_BIND="/{ram}","/{path}"')
        self.assertEqual(tree.resolve(path), service)
        self.assertEqual(tree.resolve(ram), service.replace(b'--type=m', b'--type=m --respawn 0'))
        for missing in (ram, path):
            tree.rows['init'] = replace(tree.rows['init'], data=('/'+missing+'\0').encode())
            self.assertRaises(ValueError, board.verify_messaging_standby, tree, packed)
        tree.rows['init'] = replace(tree.rows['init'], data=f'/{ram}\0/{path}\0'.encode())
        board.verify_messaging_standby(tree, packed)
        board.verify_messaging_standby(tree, packed | dict(hardware=daily['hardware']))
        for wrong in (daily, archive, packed | dict(pr13_local_actions=1), packed | dict(pr13_media=False),
                      packed | dict(upstart=board.NETWORK_MODEM), packed | dict(pr13_setup='tutorial'),
                      packed | dict(hardware=dict(wcn739='station')), packed | dict(pr13_layer={})):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                board.verify_messaging_standby(tree, wrong)
        for name in (path, ram):
            entry = tree.rows.pop(name)
            self.assertRaises(ValueError, board.verify_messaging_standby, tree, packed)
            for changed in (replace(entry, mode=0o100755),
                            replace(entry, data=entry.data.replace(b'MessagingIf', b'MApplicationIf')),
                            replace(entry, data=entry.data.replace(b'-prestart', b'--delay 0'))):
                tree.rows[name] = changed
                self.assertRaises(ValueError, board.verify_messaging_standby, tree, packed)
            tree.rows[name] = entry

    def test_media_mount_receipts_are_specific_to_the_retail_layer(self):
        import retail_ui
        packed = meta() | dict(upstart='networks', probe='media', pr13_setup='configured',
                               pr13_media=True, trace_version=2, feedback=True, chinese=True)
        packed['hardware'].update(seconds=150, retail_ui=True)
        layered = meta() | dict(upstart='hal', probe='media', pr13_layer={})
        for image, binds, allowance in ((packed, False, 30), (layered, True, 0)):
            board.check_mode(image)
            self.assertIs(board.media_binds(image), binds)
            self.assertEqual(retail_ui.boot_allowance(image), allowance)
        for change in (dict(pr13_media=False), dict(pr13_media=1), dict(trace_version=1),
                       dict(feedback=False), dict(pr13_layer={}), dict(upstart='hal')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                board.check_mode(packed | change)
        # The archived isolated lifecycle still needs the explicit ro=1 receipt.
        with self.assertRaises(ValueError):
            board.receipt(example(False, media=False), meta() | dict(probe='media', pr13_layer={}))

    def test_replay_uses_the_guest_clock_and_separate_startup_budget(self):
        import retail_ui
        meta = dict(upstart='networks', pr13_setup='configured', mode='ui-check', motion_check=True)
        self.assertEqual(retail_ui.boot_allowance(meta), 30)
        self.assertEqual(retail_ui.boot_allowance({k: v for k, v in meta.items() if k != 'motion_check'}), 45)
        origin = 'WM replay_after=INIT_DONE\n'
        image = 'UI_TEST image=0 label=home\n'
        standby = 'BOOST app=13 pid=603\n'
        board.check_replay_gate(standby+origin+image, settings=True)
        board.check_replay_gate(origin+image+standby, settings=False)
        for bad in (origin+image, origin+standby+image, standby*2+origin+image,
                    standby+image+origin, standby+origin*2+image, standby+image):
            with self.assertRaises(ValueError):
                board.check_replay_gate(bad, settings=True)
        self.assertEqual(retail_ui.CHECK_SECONDS, 150)
        for changes in (dict(upstart=None), dict(pr13_setup=None), dict(mode='panel'),
                        dict(power_check=True), dict(performance=True)):
            self.assertEqual(retail_ui.boot_allowance(meta | changes), 0)
        text = 'SETUP INIT_DONE=62.98 INIT_DONE\n'
        steps = [dict(kind='page', us=30443766), dict(kind='step', us=64598963), dict(kind='image', us=64751492)]
        board.check_replay_start(text, steps)
        stock = 'WM overlay_init_ms=62980\n'
        board.check_replay_start(stock, steps)
        for log in (stock*2, stock+text, stock.replace('62980', '62983'), stock.replace('62980', '0'),
                    stock.replace('62980', '64600')):
            with self.assertRaisesRegex(ValueError, 'INIT_DONE'):
                board.check_replay_start(log, steps)
        for log, events in (('', steps), (text*2, steps), (text, []),
                            (text, steps+[dict(kind='image', us=62979999)]),
                            (text, steps+[dict(kind='step', us=62970000)])):
            with self.assertRaisesRegex(ValueError, 'INIT_DONE'):
                board.check_replay_start(log, events)

    def test_clock_pair_matches_device_image_times(self):
        log = ('WM clock=home image=0 utc=1704067161\n'
               'WM clock=again image=36 utc=1704067272\n'
               'SETUP INIT_DONE=65.37 INIT_DONE\n')
        frames = [dict(kind='image', index=0, us=67138145), dict(kind='image', index=36, us=177712481)]
        board.check_replay_start(log, frames)
        for bad in (log.replace('7272', '7273'), log.replace('image=36', 'image=35'),
                    log.replace('WM clock=home', 'missing')):
            with self.assertRaisesRegex(ValueError, 'clock'):
                board.check_replay_start(bad, frames)

    def test_first_use_session_policy_is_separate_from_settings(self):
        import build
        from core.pr13.first_use import SESSION_NAMES
        import xml.etree.ElementTree as ET

        def names(setup):
            xml = build.session_bus(True, True, extended=True, cell=True, setup=setup)
            return {rule.get('own') for rule in ET.fromstring(xml).iter('allow') if rule.get('own')}

        original = names(None)
        self.assertEqual(names('fresh'), names('configured'))
        self.assertEqual(names('fresh') - original, set(SESSION_NAMES))
        self.assertNotIn('com.nokia.internetsettings', names('fresh'))
        self.assertNotIn('org.freedesktop.Telepathy.ConnectionManager.ring', names('fresh'))

    def test_setup_uses_observed_events_and_bus_owners(self):
        import re
        from core.pr13.first_use import APPLICATIONS, FEED

        def read(text, branch='configured', acl_pid=None, overlay=False):
            def once(prefix, pattern):
                lines = re.findall('^'+re.escape(prefix)+r'(.*)$', text, re.M)
                match = len(lines) == 1 and re.fullmatch(pattern, lines[0])
                if not match:
                    raise ValueError(prefix)
                return match

            def process(name, *args):
                return dict(Sync=80, Dialogs=120, Mission=130, MissionACL=acl_pid, Wizard=66, ApplicationLife=125,
                            MissionLauncher=82)[name]
            return board.setup_receipt(text, branch, {FEED: (160, 83)}, process, once,
                                       mission_acl=acl_pid is not None, overlay=overlay)

        def sample(fresh):
            peers = {'com.nokia.icd_ui': 120, 'com.nokia.mstartup': 0, 'com.meego.msyncd': 80,
                     'com.nokia.conndlgs.launch': 120, 'org.freedesktop.Telepathy.MissionControl5': 130,
                     'org.freedesktop.Telepathy.AccountManager': 130, 'com.ovi.mb.notifications': 0,
                     'com.nokia.FeedEngine': 83, 'com.nokia.omb': 0, 'com.nokia.asdbus': 0,
                     'com.nokia.cherry': 0, 'com.nokia.OviStartup': 0, 'com.nokia.swipe-tutorial': 0}
            lines = ['NETWORK event=44.10 NETWORKS_STARTED', '[OK] First use rc=0']
            if fresh:
                peers = {k: 66 if k == 'com.nokia.mstartup' else 0 for k in peers}
                lines += ['SETUP suw-check=yes', 'SETUP marker=1', 'SETUP start-suw=44.11 44.15 1',
                          'SETUP memory=- used=- watch=- system=-']
            else:
                lines += ['SETUP suw-check=no', 'SETUP marker=0', 'SETUP MSTARTUP_DONE=44.12 MSTARTUP_DONE',
                          'SETUP NETWORK_APPS_STARTED=46.40 NETWORK_APPS_STARTED',
                          'SETUP qmf-gate=0 skip', 'SETUP memory=1000 used=30 watch=850 system=900',
                          'SETUP fajita-result-active-syncd=failed 5', 'SETUP fajita-result-messageserver=ok',
                          'SETUP fajita-result-ombengine=ok']
                for pid in (81, 86):
                    lines += [f'PROCESS Invoker /usr/bin/invoker pid={pid} QtGui=0 libc.so.6=1 emulation=0',
                              f'OWNER Invoker pid={pid} uid=1000 gid=1000']
                for i, n in enumerate(APPLICATIONS):
                    lines.append(f"SETUP nw-{n.split('/')[-1]}={44+(i>=2)}.{20+i} {80+i} 0")
            lines += [f'SETUP bus={n} pid={pid} other=0' for n, pid in peers.items()]
            return '\n'.join(lines)+'\n'

        configured, fresh = sample(False), sample(True)
        self.assertTrue(read(configured)['completed'])
        merged = configured.replace('libc.so.6=1', board.OVERLAY_FIFO_LIBC+'=1')
        self.assertEqual(read(merged, overlay=True), read(configured))
        for sample_text, overlay in ((configured, True), (merged, False),
                                     (merged.replace(board.OVERLAY_FIFO_LIBC+'=1', board.OVERLAY_FIFO_LIBC+'=0', 1), True)):
            with self.assertRaisesRegex(ValueError, 'Invoker'):
                read(sample_text, overlay=overlay)
        self.assertTrue(read(configured, acl_pid=130)['completed'])
        with self.assertRaisesRegex(ValueError, 'adapter owner'):
            read(configured, acl_pid=131)
        with self.assertRaisesRegex(ValueError, 'network application owner'):
            read(configured.replace('AccountManager pid=130', 'AccountManager pid=131'), acl_pid=130)
        self.assertFalse(read(fresh, 'fresh')['completed'])
        for before, after in (('44.12', '44.01'), ('46.40', '45.40'), ('pid=120', 'pid=45'),
                              ('OWNER Invoker pid=81', 'OWNER Invoker pid=82'), ('uid=1000', 'uid=0'),
                              ('watch=850', 'watch=1'), ('failed 5', 'failed 127'),
                              ('0 skip', '0 start'), ('suw-check=no', 'suw-check=yes'),
                              ('nw-feedengine', 'other'), ('other=0', 'other=1')):
            with self.subTest(before=before), self.assertRaises(ValueError):
                read(configured.replace(before, after))
        for changed in (fresh+'PROCESS Sync /usr/bin/msyncd pid=109\n',
                        fresh+'SETUP MSTARTUP_DONE=44.21 MSTARTUP_DONE\n',
                        fresh.replace('start-suw', 'absent'), fresh.replace('pid=66', 'pid=0')):
            with self.assertRaises(ValueError):
                read(changed, 'fresh')

    def test_setup_observes_cell_and_lock_before_the_load_queue_finishes(self):
        video, end = 'FIFO VIDEO_END=', 'UP end=session'
        early = video+'\nUP init=session outer=6\nUP owner=session job=xsession/tonegend outer=80'
        self.assertFalse(board.video_before_session('UP init=session outer=6'))
        self.assertTrue(board.video_before_session(early))
        self.assertEqual(board.session_checks(early, 'cell', 'lock', True),
                         ('MPI welcome=1 ', 'cell', 'lock', video, end))
        for other in (early.replace('tonegend', 'other'), early[len(video):]+video):
            self.assertEqual(board.session_checks(other, 'cell', 'lock', True),
                             ('MPI welcome=1 ', 'cell', 'lock', end, video))
        self.assertEqual(board.session_checks(early, 'cell', 'lock', False),
                         ('MPI welcome=1 ', 'cell', 'lock', video, end))
        self.assertEqual(board.session_checks('', 'cell', 'lock', False),
                         (end, 'cell', 'lock', video))

    def test_bluetooth_prestart_needs_lock_and_ordered_transient_processes(self):
        states = {job: 'start/running' for job in (*board.LAUNCHES, board.LOCK_DONE)}
        states.update({board.NETWORK_GROUP: 'start/post-start, (post-start) process 50',
                       board.BLUETOOTH: 'start/pre-start, process 51',
                       board.ICD: 'stop/waiting', board.NETWORK_EVENT: 'stop/waiting'})
        owners = {board.CELL: (100, 30), board.BLUETOOTH: (150, 70), board.ICD: (160, 80)}
        self.assertEqual(board.bluetooth_prestart(states, owners),
                         {*board.LAUNCHES, board.LOCK_DONE, board.NETWORK_GROUP, board.BLUETOOTH})
        for job, bad in [*((job, 'stop/waiting') for job in (*board.LAUNCHES, board.LOCK_DONE)),
                         (board.NETWORK_GROUP, 'start/running'),
                         (board.BLUETOOTH, 'start/running, process 51'),
                         (board.BLUETOOTH, 'start/pre-start, process 50'),
                         (board.BLUETOOTH, 'start/pre-start, process 71'),
                         (board.ICD, 'start/running, process 80'), (board.NETWORK_EVENT, 'start/running')]:
            with self.subTest(job=job, value=bad), self.assertRaises(ValueError):
                board.bluetooth_prestart(states | {job: bad}, owners)
        with self.assertRaises(ValueError):
            board.bluetooth_prestart(states, owners | {board.WLAN: (120, 51)})

    def test_startup_signals_require_each_job_and_each_wire_message_once(self):
        import re

        def read(log, setup='configured'):
            def once(prefix, pattern):
                rows = re.findall('^'+re.escape(prefix)+'(.*)$', log, re.M)
                row = len(rows) == 1 and re.fullmatch(pattern, rows[0])
                if not row:
                    raise ValueError(prefix)
                return row
            return board.startup_receipt(setup, 17, once)

        early = ('SETUP session-published=xsession/dbus 17\nSETUP runlevel-published=xsession 2\n'
                 'SETUP startup-signals=pid=16 session_started=:1.5/- runlevel_switch_done=:1.120/2')
        completed = early+' desktop_visible=:1.142/- base_boot_done=:1.143/- init_done=:1.155/2'
        self.assertEqual(read(completed), (16, stock.STARTUP_SIGNALS))
        # The desktop job queues the event before sending the signal.
        overlap = completed.replace(' desktop_visible=:1.142/-', '').replace(
            ' init_done=', ' desktop_visible=:1.142/- init_done=')
        self.assertEqual(read(overlap), (16, stock.STARTUP_SIGNALS))
        for mode in ('fresh', 'cherry', 'tutorial'):
            self.assertEqual(read(early, mode)[1], {'session_started': 'xsession/dbus',
                                                    'runlevel_switch_done': 'xsession'})
            with self.assertRaises(ValueError):
                read(completed, mode)
        for before, after in (('=xsession/dbus', '=screen-service'), ('=xsession 2', '=xsession 5'),
                              ('dbus 17', 'dbus 16'), ('pid=16', 'pid=18'), (':1.5/-', ':1.5/2'),
                              (':1.120/2', ':1.5/2'), (':1.120/2', ':1.120/-'), (':1.155/2', ':1.155/5'),
                              ('runlevel_switch_done', 'session_started'),
                              ('session_started=:1.5/- runlevel_switch_done=:1.120/2',
                               'runlevel_switch_done=:1.120/2 session_started=:1.5/-'),
                              ('base_boot_done=:1.143/- init_done=:1.155/2',
                               'init_done=:1.155/2 base_boot_done=:1.143/-')):
            with self.subTest(before=before, after=after), self.assertRaises(ValueError):
                read(completed.replace(before, after))
        for field in completed.splitlines()[:2] + completed.splitlines()[2].split()[2:]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                read(completed.replace(field, '').replace('  ', ' ').rstrip())
            with self.subTest(field=field), self.assertRaises(ValueError):
                read(completed.replace(field, field+('\n' if field.startswith('SETUP') else ' ')+field))

    def test_base_boot_requires_events_real_home_and_matching_launcher(self):
        from core.pr13 import desktop_boot as boot

        def read(log, mode='configured', *, monitored=False):
            def once(prefix, pattern):
                import re
                rows = re.findall('^'+re.escape(prefix)+'(.*)$', log, re.M)
                row = len(rows) == 1 and re.fullmatch(pattern, rows[0])
                if not row:
                    raise ValueError(prefix)
                return row

            def process(name, *args):
                return {'Tutorial': 31, 'Cherry': 32}[name]

            return board.boot_receipt('\n'+log, mode, {board.APP_LAUNCHER: (88, 12)}, process, once,
                                      startup_signals=monitored)

        def event(name, stamp):
            return f'SETUP {name}={stamp} {name}\n'

        start = event('LOAD_LAUNCHER_DONE', '38.90')
        waiting = 'SETUP boot-complete=0\n'
        apps = ('SETUP nw-conndlgs=39.20 75 0\n'+event('CONNDLGS_READY', '39.30')+
                event('NETWORK_APPS_STARTED', '41.20')+event('OPERATOR_STARTUP_DONE', '41.23'))
        skip = 'SETUP cherry-check=no\n'+event('CHERRYUI_DONE', '41.24')
        finish = ('SETUP fajita-result-swipe-tutorial=ok  \n'+event('SWIPE_TUTORIAL_DONE', '41.25')+'SETUP start-desktop=41.26 41.28 1\n'+
                  event('DESKTOP_VISIBLE', '41.29')+event('BASE_BOOT_DONE', '41.30')+
                  'SETUP launcher-normal=41.31 12 BASE_BOOT_DONE\n'
                  'SETUP fajita-result-group-ext-apps=ok  \n'+event('EXT_APPS_STARTED', '44.32')+
                  'SETUP init-signal=2\n'+event('INIT_DONE', '44.33')+'SETUP boot-complete=1\n')
        completed = (start+apps+skip+finish+
                     'SETUP boot desktop=1 tutorial=1 cherry=0 operator=0 launcher=12\n')
        self.assertEqual(read(completed)['launcher_ms'], 110)
        self.assertEqual(read(completed.replace('SETUP init-signal=2\n', ''), monitored=True), read(completed))
        with self.assertRaises(ValueError):
            read(completed, monitored=True)
        self.assertEqual(read(completed)['init_ms'], 3030)
        self.assertEqual(read(completed)['ext_ms'], 3020)
        for key in (*board.BOOT_EVENTS.values(), 'start-desktop', 'launcher-normal', 'fajita-result-swipe-tutorial',
                    'fajita-result-group-ext-apps', 'init-signal', 'boot-complete'):
            with self.assertRaises(ValueError):
                read(completed.replace(key+'=', 'absent='))
            with self.assertRaises(ValueError):
                read(completed+next(row for row in completed.splitlines() if row.startswith('SETUP '+key+'='))+'\n')
        for before, after in (('41.23', '41.19'), ('39.30', '41.29'), ('38.90', '41.35'),
                              ('41.30', '41.26'), ('41.31', '41.28'), ('41.28 1', '41.28 2'),
                              ('41.31 12', '41.31 77'), ('desktop=1', 'desktop=0'),
                              ('operator=0', 'operator=1'), ('launcher=12', 'launcher=7'),
                              ('44.32', '44.29'), ('44.33', '44.31'), ('init-signal=2', 'init-signal=3'),
                              ('boot-complete=1', 'boot-complete=0'), ('group-ext-apps=ok', 'group-ext-apps=failed 1')):
            with self.subTest(before=before), self.assertRaises(ValueError):
                read(completed.replace(before, after))
        tutorial = (start+waiting+apps+skip+'SETUP bus=com.nokia.swipe-tutorial pid=31 other=0\n'
                    'SETUP boot desktop=0 tutorial=0 cherry=0 operator=0 launcher=-\n')
        with self.assertRaises(ValueError):
            read(tutorial.replace('pid=31', 'pid=32'), 'tutorial')
        self.assertFalse(read(tutorial, 'tutorial')['visible'])
        pending = (waiting+'SETUP cherry-check=yes\nSETUP bus=com.nokia.cherry pid=32 other=0\n'
                   'SETUP bus=com.nokia.OviStartup pid=0 other=0\n'
                   'SETUP boot desktop=0 tutorial=0 cherry=1 operator=0 launcher=-\n')
        self.assertFalse(read(start+pending, 'fresh')['visible'])
        cherry = start+apps+pending+'SETUP start-cherry=41.24 41.26 1\n'
        self.assertFalse(read(cherry, 'cherry')['visible'])
        for log, mode in ((start+pending, 'fresh'), (cherry, 'cherry'), (tutorial, 'tutorial')):
            self.assertFalse(read(log, mode)['init_done'])
            for extra in (event('DESKTOP_VISIBLE', '41.50'), finish, 'SETUP launcher-normal=41.25 12 BASE_BOOT_DONE\n',
                          event('EXT_APPS_STARTED', '44.32'), event('INIT_DONE', '44.33'), 'SETUP init-signal=2\n',
                          'SETUP fajita-result-group-ext-apps=ok  \n'):
                with self.assertRaises(ValueError):
                    read(log+extra, mode)
        self.assertEqual(board.setup_files('fresh'), {})
        self.assertEqual(board.setup_files('cherry'), {board.ACCEPTED: b''})
        self.assertNotIn(boot.TUTORIAL_DONE, board.setup_files('tutorial'))
        self.assertEqual(board.setup_files('configured')[boot.TUTORIAL_DONE], b'')

    def check_boot_counter(self, early, final):
        def section(job):
            body = job[job.index('# Maintain bootcount'):].split('\nend script', 1)[0]
            return body.replace('/var/local/', './').replace('/var/run/', './')

        with tempfile.TemporaryDirectory() as d:
            counter, marker = Path(d, 'bootcount'), Path(d, 'first-boot')

            def run(job, expected, first):
                subprocess.run(['/bin/bash', '-ec', section(job)], check=True, cwd=d, timeout=5,
                               env=dict(PATH='/usr/bin:/bin'))
                self.assertEqual(counter.read_text().split(), expected.split())
                self.assertEqual(marker.exists(), first)

            run(early, '1 0 0 0', True)
            Path(d, 'uniq_id').write_text('a'*32+'\n')
            run(final, '1 1 1 '+'a'*32, False)
            run(final, '1 1 1 '+'a'*32, False)
            run(early, '2 1 0 '+'a'*32, False)
            Path(d, 'uniq_id').write_text('b'*32+'\n')
            run(final, '2 2 1 '+'b'*32, False)

    def check_external_apps(self, job, loader):
        # Run the original enumeration and queue on the host, substituting
        # the load sample, runlevel, sleeps and Upstart calls at the boundary.
        body = job.split('\nscript\n', 1)[1].split('\nend script', 1)[0]
        body = body.replace('/etc/init/apps/', './').replace('/proc/uptime', '/dev/null')
        body = body.replace('exec /etc/init/xsession/load-launcher.sh', 'launch')
        loader = loader.replace('cat /proc/stat', 'echo "cpu 0 0 0 $((PREV_TOTAL+100))"')
        loader = loader.replace('/var/run/', './')
        script = ('runlevel() { echo N "$RUN"; }\n'+
                  'sleep() { echo pause "$@"; }\nstart() { echo job "$@"; }\n'
                  'launch() { echo args "$@";\n'+loader+'\n}\n'+body)
        with tempfile.TemporaryDirectory() as d:
            def run(level):
                rows = subprocess.check_output(['/bin/bash', '-c', script], cwd=d, text=True, timeout=5,
                                               env=dict(PATH='/usr/bin:/bin', RUN=str(level)))
                return [s for s in rows.splitlines() if s.startswith(('pause ', 'args ', 'job '))]

            self.assertEqual(run(2), ['pause 3', 'args 0 1 apps'])
            for name in ('beta.conf', 'alpha.conf'):
                Path(d, name).touch()
            self.assertEqual(run(2), ['pause 3', 'args 0 1 apps alpha beta',
                                      'job apps/alpha', 'pause 1', 'job apps/beta', 'pause 1'])
            self.assertEqual(run(3), [])

    def test_status_area_under_home_and_during_setup(self):
        phases = ('home', 'lost', 'back')
        clients = ['CELLULAR phase='+s for s in phases]
        bars = [4, 0, 3]
        for front in (51, 67):
            icons = [board.ANTENNA[4], board.NO_GSM, board.ANTENNA[3]] if front == 51 else [board.ANTENNA[bars[0]]]*3
            report = ''.join(f'{client}\nWIZARD phase={phase} active={front} focus={front} size=854x480 '
                             f'status=43 equal=1 pixmap=854x72 a={icon} b={icon}\n'
                             for client, phase, icon in zip(clients, phases, icons, strict=True))
            peers = (51, front, 43)
            board.check_wizard_views(report, peers, bars, clients)
            with self.assertRaises(ValueError):
                board.check_wizard_views(report, peers, [2, 0, 3], clients)
            for owners in (None, (51, front, front), (51, 70, 43), (51, front, 44)):
                with self.assertRaises(ValueError):
                    board.check_wizard_views(report, owners, bars, clients)
            for key, bad in ((f'focus={front}', 'focus=58'), ('equal=1', 'equal=0'), ('854x480', '480x854'),
                             ('b='+icons[1], 'b='+board.ANTENNA[1]), ('phase=back', 'phase=lost')):
                with self.assertRaises(ValueError):
                    board.check_wizard_views(report.replace(key, bad), peers, bars, clients)

    def test_only_daily_can_request_the_stock_pin_ui(self):
        import message_bus as bus
        from unittest.mock import patch
        import xml.etree.ElementTree as ET

        data = b'<busconfig><policy context="default"><allow user="*"/></policy></busconfig>'
        with patch.dict(bus.PIN, {bus.ORIGINAL: ('/system.conf', board.sha(data))}):
            for managed in (True, False):
                doc = ET.fromstring(bus.system_bus(data, cell=True, hal=True, networks=True,
                                    bluetooth=True, setup='configured', mobile=True, phone=True, managed=managed))
                rules = doc.findall('policy/allow[@send_destination="com.nokia.cellui.pin"]')
                self.assertEqual([rule.attrib for rule in rules], [dict(send_type='method_call',
                    send_destination='com.nokia.cellui.pin', send_path='/com/nokia/cellui/pin',
                    send_interface='com.nokia.cellui.pin.PinCodeQuery', send_member='LaunchPinQuery')] if managed else [])
                self.assertFalse(any('pin' in rule.get('send_member', '').lower() and rule not in rules
                                     for rule in doc.findall('policy/allow')))

    def test_system_jobs_can_only_connect_and_publish_boot_signals(self):
        import message_bus as bus
        from unittest.mock import patch
        import xml.etree.ElementTree as ET

        data = b'<busconfig><policy context="default"><allow user="*"/></policy></busconfig>'
        with patch.dict(bus.PIN, {bus.ORIGINAL: ('/system.conf', board.sha(data))}):
            for mode in (None, *board.SETUP_MODES):
                doc = ET.fromstring(bus.system_bus(data, cell=True, hal=True, networks=True, setup=mode))
                root = doc.find('policy[@user="root"]')
                self.assertEqual(root is not None, bool(mode))
                self.assertEqual(doc.find('policy/allow[@user="root"]') is not None, bool(mode))
                if not mode:
                    continue
                self.assertIsNotNone(root.find('deny[@own="*"]'))
                self.assertIsNotNone(doc.find('policy[@context="default"]/deny[@send_type="signal"]'
                                               '[@send_interface="com.nokia.startup.signal"]'))
                self.assertEqual({n.get('send_type') for n in root.findall('deny[@send_type]')},
                                 {'method_call', 'signal', 'error', 'method_return'})
                self.assertEqual([r.attrib for r in root.findall('allow')], [
                    dict(send_type='method_call', send_destination='org.freedesktop.DBus',
                         send_interface='org.freedesktop.DBus', send_member='Hello'),
                    *(dict(send_type='signal', send_path='/com/nokia/startup/signal',
                           send_interface='com.nokia.startup.signal', send_member=name)
                      for name in ('session_started', 'runlevel_switch_done', 'desktop_visible',
                                   'base_boot_done', 'init_done'))])
                legacy = ET.fromstring(bus.system_bus(data, cell=True, hal=True, networks=True, setup=mode,
                                                       startup_signals=False))
                self.assertIsNone(legacy.find('policy[@context="default"]/deny[@send_interface="com.nokia.startup.signal"]'))
                self.assertEqual([r.get('send_member') for r in legacy.findall('policy[@user="root"]/allow')],
                                 ['Hello', 'desktop_visible', 'base_boot_done', 'init_done'])

    def test_first_use_input_locks_and_jobs(self):
        from core.pr13 import first_use as fu

        self.assertEqual((len(fu.INPUTS), len(fu.LATE), fu.EXTRA_BYTES), (125, 40, 11851187))
        self.assertEqual(board.NETWORK, fu.GROUP)
        for name in (set(fu.APPLICATIONS) - {fu.FEED}) | {fu.WIZARD, fu.START}:
            self.assertIn('etc/init/'+name+'.conf', fu.INPUTS)
        for path, (src, size, digest) in fu.INPUTS.items():
            self.assertTrue(src.startswith('/') and size > 0)
            self.assertRegex(digest, r'^[0-9a-f]{64}$')
            if path in fu.LATE:
                self.assertEqual(fu.LATE[path], dict(size=size, sha256=digest))

    @unittest.skipUnless(os.environ.get('HARMATTAN_TEST_ROOTFS'), 'original PR1.3 ext4 is not available')
    def test_retail_first_use_jobs(self):
        import json
        import message_bus
        from core.pr13 import first_use as fu, session_services
        from core.pr13.retail import Retail
        lock = json.loads((Path(board.__file__).parent/'inputs.json').read_bytes())
        retail = Retail(Path(os.environ['HARMATTAN_TEST_ROOTFS']), lock['retail_rootfs'])
        for dest, (src, _, _) in fu.INPUTS.items():
            retail.include(src, dest, executable=dest in fu.LATE)
        pins = session_services.INPUTS | stock.TRACKER_STOP_INPUTS
        for path in pins:
            retail.include('/'+path, executable=not path.endswith(('.service', '.conf')))
        contents = {}
        retail.extract(contents)
        service = contents[retail.index[fu.ACTIVATION][1]]
        self.assertEqual(board.mission_activation(service), service.replace(
            b'Exec=/usr/lib/telepathy/', b'Exec=/bin/busybox env LD_PRELOAD=/usr/lib/libfajita-call-mc.so /usr/lib/telepathy/'))
        with self.assertRaises(ValueError):
            board.mission_activation(service + b'Exec=/bin/sh\n')
        self.assertEqual(retail.index.keys(), fu.INPUTS.keys() | pins.keys())
        for name in fu.INPUTS:
            src, ino, size, executable = retail.index[name]
            self.assertEqual(fu.INPUTS[name], (src, size, board.sha(contents[ino])))
            self.assertEqual(executable, name in fu.LATE)
        tree = Tree()
        for path, digest in pins.items():
            source, inode, size, executable = retail.index[path]
            self.assertEqual(source, '/'+path)
            self.assertEqual((len(contents[inode]), board.sha(contents[inode])), (size, digest))
            self.assertEqual(executable, not path.endswith(('.service', '.conf')))
            tree.file(path, contents[inode], 0o755 if executable else 0o644)
        tree.file('init', b''.join(('/'+program+'\0').encode()
                                    for _, program in session_services.SERVICES.values()), 0o755)
        sources = {n: dict(source='/'+n, sha256=d) for n, d in pins.items()}
        message_bus.verify_session_services(tree, dict(sources=sources))
        jobs, scripts = {}, {}
        board.tracker_jobs(jobs, lambda name: tree.resolve('etc/init/'+name+'.conf').decode(), scripts)
        self.assertIn('start on stopped xsession\n', jobs[stock.TRACKER_STOP])

        def job(n):
            return retail.read('cat /etc/init/'+n+'.conf')
        session, runlevel = stock.startup_publications(job)
        projected = {n: 'start on started xsession\n' for n in (board.LOAD, board.NETWORK)}
        board.system_jobs(projected, job, False, publication=session)
        board.desktop_jobs(projected, job, publication=runlevel)
        dbus = projected['xsession/dbus']
        self.assertIn('start on fajita-session-requested', dbus)
        self.assertLess(dbus.index(' > /tmp/session_bus_address.user'), dbus.index(session))
        self.assertIn('signal.session_started\n', dbus)
        self.assertIn('RUNLEVEL=2\n  XEVENT="XSESSION_DEFAULT_STARTING"\n  initctl emit "$XEVENT"\n  dbus-send',
                      projected['xsession'])
        self.assertIn('signal.runlevel_switch_done "int32:$RUNLEVEL"', projected['xsession'])
        for old in ('RUNLEVEL=2', 'initctl emit "$XEVENT"', 'session_bus_address.user', 'signal.session_started'):
            with self.subTest(old=old), self.assertRaises(ValueError):
                stock.startup_publications(lambda n: job(n).replace(old, 'missing'))
        result = {fu.FEED: 'exec /init /usr/bin/feedengine\n'}
        scripts = {}
        for mode, event in ((None, 'GROUP_DESKTOP_DONE'), ('fresh', 'BASE_BOOT_DONE'),
                            ('configured', 'BASE_BOOT_DONE')):
            signals = {}
            board.shell_jobs(signals, job, False, False, mode)
            signal = signals[board.SIGNALS[2]]
            self.assertIn('start on '+event+'\n', signal)
            self.assertNotIn('NETWORK_APPS_STARTED', signal)
            self.assertIn('exec /init --signal "$4"\nend script', signal)
        board.first_use_jobs(result, job, scripts, 'fresh')
        boot = board.boot
        self.assertNotIn('aegis-exec', ''.join(result.values()))
        board.completion_jobs(result, job, scripts, 'env RUNLEVEL=2\nenv PREVLEVEL=N\n')
        self.assertNotIn(board.INIT_SIGNAL, result)
        self.assertIn('start on starting xsession/dbus', result[board.STARTUP_MONITOR])
        self.assertIn('expect stop', result[board.STARTUP_MONITOR])
        self.assertEqual(scripts[board.ROOT+board.STARTUP_MONITOR+'.sh'], b'exec /bin/bus-check startup-signals\n')
        for member, name in stock.STARTUP_SIGNALS.items():
            self.assertEqual([k for k, v in (projected | result).items()
                              for _ in range(v.count('com.nokia.startup.signal.'+member))], [name])
        self.assertTrue(set(boot.JOBS).issubset(result))
        self.assertEqual(retail.listing('/'+boot.APPS_DIR), {})
        self.assertEqual(result[boot.EXT_APPS], 'env RUNLEVEL=2\nenv PREVLEVEL=N\n'+job(boot.EXT_APPS))
        self.assertIn('start on EXT_APPS_STARTED', result[boot.INIT_DONE])
        self.assertIn('com.nokia.startup.signal.init_done "int32:$RUNLEVEL"', result[boot.INIT_DONE])
        self.assertIn('initctl emit --no-wait INIT_DONE', result[boot.INIT_DONE])
        self.assertIn('start on startup', result[boot.EARLY])
        self.assertIn('dd 2>/dev/null if=/dev/urandom', result[boot.LATE])
        for excluded in ('/etc/init.d/rcS', '/sysctl', 'mknod', 'apt-desktop', 'scaling_governor', 'sysinfoclient'):
            self.assertNotIn(excluded, result[boot.EARLY]+result[boot.LATE]+result[boot.INIT_DONE])
        self.check_boot_counter(result[boot.EARLY], result[boot.INIT_DONE])
        self.check_external_apps(result[boot.EXT_APPS], retail.read('cat /etc/init/xsession/load-launcher.sh'))
        for name in (boot.OPERATOR, boot.BASE):
            self.assertEqual(result[name], job(name))
        self.assertIn('start on OPERATOR_STARTUP_DONE and CONNDLGS_READY', result[boot.START_CHERRY])
        self.assertIn('test "$(/bin/busybox cat /run/cherry-check)" = no', result[boot.START_CHERRY])
        self.assertIn('exec /usr/bin/ovi-startup "$PAR1"', scripts[board.ROOT+boot.CHERRY+'.sh'].decode())
        self.assertIn('exec /usr/bin/swipe-tutorial', scripts[board.ROOT+boot.TUTORIAL+'.sh'].decode())
        self.assertIn('exec /init --launch > /run/start-desktop\nend script', result[boot.START_DESKTOP])
        self.assertIn('test -s /run/start-desktop || exit 1', result[boot.START_DESKTOP])
        self.assertIn(b'--dest=com.nokia.meegotouchhome ', scripts[board.ROOT+boot.START_DESKTOP+'.sh'])
        self.assertIn('initctl emit --no-wait LOAD_LAUNCHER_DONE', result[board.LOAD])
        self.assertTrue(result[board.NETWORK].endswith(job(board.NETWORK)))
        self.assertEqual(result[board.NETWORK].count('sleep 1'), 2)
        self.assertIn('start on NETWORKS_STARTED', result[fu.START])
        self.assertIn('exec /init --checker', result[fu.WIZARD])
        self.assertIn('start on stopped xsession/mstartup', result[board.WIZARD_STOP])
        post = result[board.WIZARD_STOP].split('script\n')[1]
        self.assertIn('[ "$RESULT" = ok ] && [ -s /run/start-suw ] && '
                      '[ -f /var/mstartup/settings_accepted_by_user ]; then', post)
        self.assertIn('cat /run/suw-check)" = no || exit 1', result[fu.START])
        # Run the generated shell guard. Stopping an unconfirmed wizard at
        # shutdown can report RESULT=ok without a completed first use.
        condition = post.strip().splitlines()[0]
        for path in ('/var/run/suw-started', '/run/start-suw', '/'+board.ACCEPTED):
            condition = condition.replace(path, Path(path).name)
        self.assertNotIn('/', condition)
        with tempfile.TemporaryDirectory() as root:
            def complete(result='ok'):
                return subprocess.run(['sh', '-c', condition+' exit 0; fi; exit 1'],
                                      cwd=root, env={'RESULT': result}).returncode == 0
            Path(root, 'suw-started').touch()
            Path(root, 'start-suw').write_text('1.20 1.21 1\n')
            self.assertFalse(complete())
            Path(root, Path(board.ACCEPTED).name).touch()
            self.assertFalse(complete('failed'))
            self.assertTrue(complete())
            Path(root, 'start-suw').write_text('')
            self.assertFalse(complete())
        # A normal shutdown can stop a prestarted Cherry before its
        # activation. Run the actual guard with each missing prerequisite.
        condition = result[board.CHERRY_STOP].split('script\n', 1)[1].strip().splitlines()[0]
        for path in ('/var/run/cherry-started', '/run/start-cherry', '/'+boot.CHERRY_STATE):
            condition = condition.replace(path, Path(path).name)
        self.assertNotIn('/', condition)
        with tempfile.TemporaryDirectory() as root:
            Path(root, 'cherry-started').touch()
            Path(root, 'start-cherry').touch()
            Path(root, 'state').write_text('999/0/1/3\n')
            self.assertFalse(complete())
            Path(root, 'start-cherry').write_text('1.20 1.21 1\n')
            self.assertFalse(complete('failed'))
            self.assertTrue(complete())
            Path(root, 'state').write_text('')
            self.assertFalse(complete())
        self.assertIn('start on MSTARTUP_DONE', result[board.NETWORK])
        self.assertEqual([n for n, v in result.items() if 'aegis-exec' in v], [boot.OPERATOR])
        self.assertIn(b'/usr/bin/qmftool -q', scripts[board.ROOT+'xsession/messageserver.sh'])
        self.assertIn(b'--type=m --wait-term', scripts[board.ROOT+'xsession/conndlgs.sh'])
        self.assertIn(b'com.nokia.MApplicationIf.launch', scripts[board.ROOT+fu.START+'.sh'])
        browser = retail.read('cat /'+board.BROWSER).encode()
        self.assertEqual(board.browser_activation(browser).replace(b' --respawn 0', b''), browser)
        with self.assertRaises(ValueError):
            board.browser_activation(browser.replace(b'-prestart', b''))
        from core.pr13.local_actions import MESSAGING_SERVICE
        messaging = retail.read('cat /'+MESSAGING_SERVICE).encode()
        self.assertEqual(board.messaging_activation(messaging), messaging.replace(b'--type=m', b'--type=m --respawn 0'))
        with self.assertRaises(ValueError):
            board.messaging_activation(retail.read('cat /usr/share/dbus-1/services/com.nokia.messaging-ui.service').encode())
        prestart = retail.read('cat /'+board.PRESTART).encode()
        trimmed = board.standby_entries(prestart)
        self.assertEqual(trimmed.splitlines(), [s for s in prestart.splitlines() if b'name="camera-ui"' not in s])
        for bad in (trimmed, prestart+prestart, prestart.replace(b'CameraService', b'Other')):
            with self.assertRaises(ValueError):
                board.standby_entries(bad)
        self.assertEqual(len(fu.APPLICATIONS), 8)
        self.assertTrue(set(fu.APPLICATIONS) <= result.keys())


class Upstart(unittest.TestCase):
    def test_original_tracker_stop_runs_once_as_user_only_after_xsession(self):
        from unittest.mock import patch
        name = stock.TRACKER_STOP
        task = ('start on stopped xsession\n\nconsole output\ntask\n\n'
                'exec /usr/bin/aegis-exec -s -u user /usr/bin/tracker-control -t > /dev/null\n')
        jobs, scripts = {}, {}
        with patch.dict(stock.TRACKER_STOP_INPUTS, {stock.PREFIX+name+'.conf': board.sha(task.encode())}):
            board.tracker_jobs(jobs, {name: task}.__getitem__, scripts)
            self.assertEqual(jobs[name], task.split('exec /usr/bin/')[0]+'exec /init --launch\n')
            self.assertEqual(scripts, {board.ROOT+name+'.sh': b'exec /usr/bin/tracker-control -t > /dev/null\n'})
            receipt = jobs[board.TRACKER_RESULT]
            self.assertIn('start on stopped xsession/tracker-stop\ntask\n', receipt)
            self.assertIn('echo "$RESULT" >> /run/tracker-result\n', receipt)
            for change in (task.replace('stopped', 'stopping'), task.replace('-u user', '-u root'),
                           task.replace('-t ', '-k '), task.replace('task\n', 'respawn\n')):
                self.assertRaises(ValueError, board.tracker_jobs, {}, {name: change}.__getitem__, {})

    def test_tracker_stop_cannot_be_dropped_independently_of_startup_signals(self):
        entries = {board.STARTUP_CONF, *stock.TRACKER_STOP_INPUTS,
                   board.ROOT+stock.TRACKER_STOP+'.conf', board.ROOT+stock.TRACKER_STOP+'.sh',
                   board.ROOT+board.TRACKER_RESULT+'.conf'}
        for setup in board.SETUP_MODES:
            self.assertFalse(board.session_activation(dict(pr13_setup=setup, entries={})))
            self.assertTrue(board.session_activation(dict(pr13_setup=setup, entries=entries)))
            for missing in entries:
                self.assertRaises(ValueError, board.session_activation,
                                  dict(pr13_setup=setup, entries=entries-{missing}))
        self.assertRaises(ValueError, board.session_activation, dict(entries=entries))

    def test_audio_jobs_are_paired_and_bound_to_hal(self):
        jobs = board.audio.JOBS
        self.assertTrue(board.supervised_audio(dict(upstart='networks', sources=jobs)))
        self.assertFalse(board.supervised_audio(dict(upstart='hal', sources={})))
        with self.assertRaises(ValueError):
            board.supervised_audio(dict(upstart='fifo', sources=jobs))
        for name in jobs:
            with self.assertRaises(ValueError):
                board.supervised_audio(dict(upstart='hal', sources={name: jobs[name]}))

    def test_original_audio_lifetimes_and_load_order(self):
        jobs = {
            'group-hal': 'start on started stserver-normal\nstop on core_shutdown\n'
                         'start hal\nstart pulseaudio\nstart infoserver\nstart csd\nstart sscd\n',
            'pulseaudio': 'stop on core_shutdown\nrespawn\nrespawn limit 3 300\nreboot\noom -2\n'
                          'exec /usr/bin/pulseaudio --system --high-priority\n',
            'xsession/tonegend': 'start on cellmo-sim-ready\nstop on stopping xsession or cellmo-sim-ready\n'
                                 'nice 5\nrespawn\nrespawn limit 3 300\noom -1\n'
                                 'exec /usr/bin/tonegend $signal_option -b 100 -r 20 > /dev/null\n',
            'csd': 'stop on core_shutdown\nexpect stop\nexec $CSD start',
            'sscd': 'stop on core_shutdown\nexec /usr/sbin/sscd --no-info $SSC_OPTIONS',
        }
        active = {}
        board.hal_jobs(active, jobs.__getitem__, True)
        self.assertIn('start pulseaudio\n  start csd\n  start sscd\n', active['group-hal'])
        self.assertIn('exec /usr/bin/pulseaudio --system -n -F /etc/pulse/fajita.pa', active['pulseaudio'])
        self.assertIn('stop on stopping xsession or cellmo-sim-ready', active['xsession/tonegend'])
        for name in ('pulseaudio', 'xsession/tonegend'):
            self.assertIn('respawn limit 3 300', active[name])
            self.assertNotIn('reboot', active[name])
        queue = 'tracker-miner ohm-session-agent contactsd commhistoryd clipboard smartsearch tonegend'
        line = '/'+stock.LAUNCHER+' 0 1 xsession '+queue
        self.assertEqual(board.load_queue(line, True), queue)
        self.assertEqual(board.load_queue(line, False), queue.removesuffix(' tonegend'))
        with self.assertRaises(ValueError):
            board.load_queue(line.replace('smartsearch tonegend', 'tonegend smartsearch'), True)
        for name, token in [('group-hal', 'start pulseaudio'), ('pulseaudio', 'stop on core_shutdown'),
                            ('xsession/tonegend', 'respawn limit 3 300')]:
            changed = jobs | {name: jobs[name].replace(token, '')}
            with self.assertRaises(ValueError):
                board.hal_jobs({}, changed.__getitem__, True)

    def test_original_csd_discovery_and_hal_lifecycle(self):
        from dataclasses import replace
        from unittest.mock import patch
        options = dict(system=True, desktop=True, shell=True, policy=True, ohm=True, fifo=True, cell=True, hal=True)
        with (patch.dict(stock.HAL_INPUTS, {'usr/lib/csd/csd.sh': board.sha(CSD)}),
              patch.object(stock, 'FIFO_SHA256', board.sha(b'reader'))):
            tree = source(**options)
            board.check_jobs(tree, **options)
            self.assertEqual(len(tree.resolve('etc/board-init.conf').splitlines()), 50)
            group = tree.resolve(board.ROOT+'group-hal.conf')
            self.assertIn(board.DEVICE_TRIGGER.encode(), group)
            self.assertIn(b'start csd\n  start sscd', group)
            script = tree.resolve(board.ROOT+'csd.sh')
            self.assertIn(b'for PLUGIN in $PLUGINDIR/', script)
            self.assertIn(b'exec $DAEMON -z $PLUGINS', script)
            for token in (b'cmt-reset', b'/oom_adj'):
                self.assertNotIn(token, script)
            for path in ('csd.conf', 'sscd.conf', 'group-hal.conf', 'csd.sh'):
                key = board.ROOT+path
                row = tree.rows[key]
                self.assertNotIn(b'reboot', row.data)
                tree.rows[key] = replace(row, data=row.data+b'\n')
                with self.subTest(job=path), self.assertRaises(ValueError):
                    board.check_jobs(tree, **options)
                tree.rows[key] = row
            with self.assertRaises(ValueError):
                board.csd_script(CSD+b'changed')
            with self.assertRaises(ValueError):
                board.projection(tree, **(options | dict(cell=False)))

    def test_provider_pids_and_lock_plugin_are_both_required(self):
        options = dict(system=True, desktop=True, shell=True, policy=True, ohm=True, fifo=True, cell=True, hal=True)
        for probe in ('keyboard', 'feedback'):
            candidate = meta() | dict(upstart='hal', probe=probe)
            text = example(False, **options, haptics=probe == 'feedback', media=False)
            result = board.receipt(text, candidate)
            self.assertEqual(len(result['services']), 32 if probe == 'feedback' else 29)
            self.assertEqual(result['jobs_stopped'], 51 if probe == 'feedback' else 48)
            self.assertEqual(result['offline']['decline_ms'], 160)
            for token in ('libcsd-sim1.so', 'libcsd-csnet.so', 'libisi.so.1', 'libradiostates.so',
                          'group-hal start/running', 'libfajita-lock-orientation.so', 'LockUIPlugin',
                          'interface=1', 'bound=1', 'HAL phase=session', 'HAL phase=final', 'csnet=0',
                          'status=ModemNotReady', 'radios=0', 'phonet=None', 'modem=Starting', 'power=None',
                          'WM flight_decline=', 'sim=15', 'phone=16', 'ssc=16', 'mce=12', 'ms=160', 'sim_banner_ms=1100'):
                self.assertIn(token, text)
                with self.subTest(token=token), self.assertRaises(ValueError):
                    board.receipt(text.replace(token, 'changed', 1), candidate)
            for extra in ('HAL phase=final extra', 'WM flight_decline=1 ms=10'):
                with self.assertRaises(ValueError):
                    board.receipt(text+extra+'\n', candidate)
            with self.assertRaises(ValueError):
                board.receipt(text.replace('ms=160', 'ms=4500'), candidate)

    def test_hal_read_permissions_and_radio_defaults(self):
        from collections import Counter
        from unittest.mock import patch
        from xml.etree import ElementTree as ET
        import message_bus as bus
        import wcn_station as station

        def rules(data):
            return Counter((n.tag, tuple(sorted(n.attrib.items())))
                           for n in ET.fromstring(data).findall('./policy/*'))

        data = b'<busconfig><policy context="default"><allow user="*"/></policy></busconfig>'
        with patch.dict(bus.PIN, {bus.ORIGINAL: ('/system.conf', board.sha(data))}):
            before = rules(bus.system_bus(data, cell=True))
            after = rules(bus.system_bus(data, cell=True, hal=True))
            self.assertFalse(before-after)
            added = [(tag, dict(attributes)) for tag, attributes in (after-before).elements()]
            self.assertEqual(len(added), 11)
            names = {attrs['own'] for tag, attrs in added if tag == 'allow' and 'own' in attrs}
            self.assertEqual(names, {'com.nokia.'+x for x in ('csd', 'csd.SIM', 'csd.CSNet',
                                                              'csd.ContextProvider', 'SSC.Modem', 'phone.SSC')})
            calls = [v for tag, v in added if tag == 'allow' and 'own' not in v]
            self.assertEqual(sorted(v['send_member'] for v in calls), ['Get', 'GetAll', 'GetProperties', 'GetSIMStatus'])
            for call in calls:
                self.assertEqual(set(call), {'send_type', 'send_destination', 'send_path', 'send_interface', 'send_member'})
                self.assertTrue(call['send_path'].startswith('/com/nokia/'))
                self.assertIn(call['send_destination'], names)
            self.assertEqual([v['send_member'] for tag, v in added if tag == 'deny'], ['req_radio_states_change'])
            for option in ({}, {'cell': True, 'mobile': True}, {'cell': True, 'station': True}):
                with self.assertRaises(ValueError):
                    bus.system_bus(data, hal=True, **option)
        settings = b'ExampleRadioState=true\n'*5 + b'OtherRadioState=false\n'
        with patch.dict(station.PINS, {station.RADIOS: ('/settings', board.sha(settings))}):
            self.assertEqual(station.offline_radios(settings), settings.replace(b'true', b'false'))
            with self.assertRaises(ValueError):
                station.offline_radios(settings+b'ExtraRadioState=true\n')

    def test_modem_driver_scope_and_mce_states(self):
        from unittest.mock import patch
        import wcn_station as station
        ini = b''.join(key+b'RadioState=true\n' for key in (b'Master', b'Cellular', b'WLAN'))
        ini += b''.join(key+b'RadioState=false\n' for key in (b'Bluetooth', b'NFC', b'FMTX'))
        with patch.dict(station.PINS, {station.RADIOS: ('/settings', board.sha(ini))}):
            master = station.ram_radios(ini)
            self.assertEqual(master.count(b'=true'), 1)
            self.assertIn(b'MasterRadioState=true', master)
            self.assertEqual(station.modem_radios(ini), ini.replace(b'WLANRadioState=true', b'WLANRadioState=false'))
            self.assertRaises(ValueError, station.modem_radios, ini+b'ExtraRadioState=true\n')
            self.assertNotIn(b'=true', station.offline_radios(ini))
        script = CSD.replace(b'exec $DAEMON', b'    exec ${NICE:+nice} $DAEMON')
        with patch.dict(stock.HAL_INPUTS, {'usr/lib/csd/csd.sh': board.sha(script)}):
            offline = board.csd_script(script)
            self.assertNotIn(b'LD_PRELOAD', offline)
            live = board.csd_script(script, modem=True)
            export = b'    export LD_PRELOAD=/usr/lib/libfajita-uim.so\n'
            self.assertIn(export+b'    exec ', live)
            self.assertEqual(live.replace(export, b''), offline)

    def test_feedback_and_network_replays_defer_the_photo_library(self):
        import retail_ui
        for generation in ('cell', 'hal', 'hal-graphics', 'hal-recovery', *board.NETWORK_OFFLINE):
            for probe in ('feedback', 'media', 'keyboard', 'history'):
                enabled = board.feedback_pack(dict(upstart=generation, probe=probe))
                files = retail_ui.desktop_files(upstart_feedback=enabled)
                expected = {'lib/libnokia_facedetection.so.1'} if generation in board.NETWORK_OFFLINE or (generation, probe) == ('hal', 'feedback') else set()
                self.assertEqual(files.keys() - retail_ui.DESKTOP_FILES.keys(), expected)
        self.assertEqual(retail_ui.desktop_files(station_rom=True), retail_ui.desktop_files(upstart_feedback=True))

    def test_volume_replay_targets_only_the_private_reader(self):
        with tempfile.TemporaryDirectory() as folder:
            up = ['-DPR13_UPSTART']
            overlay = [*up, '-DPR13_OVERLAY']
            for flags in ([], up, overlay, [*up, '-DDESKTOP_CHECK'], [*overlay, '-DPROBE_INTERACTION'],
                          [*overlay, '-DDESKTOP_CHECK', '-DEXPECT_PRIVATE_KEYS'],
                          [*overlay, '-DAPPS_CHECK', '-DEXPECT_PRIVATE_KEYS']):
                binary = Path(folder)/'volume-keys'
                subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-O2', *flags,
                                Path(__file__).with_name('volume_keys.c'), '-o', binary], check=True)
                subprocess.run([binary], check=True)

    def test_replay_key_namespace_rejects_mixed_writers(self):
        shared = b'/proc/1/root/dev/input/gpio-keys\0'
        private = b'/proc/1/root/dev/.qmkeyd/gpio-keys\0'
        reader = shared + private + b'REPLAY_KEYS /proc/%d/root/dev/input/gpio-keys\0'
        board.verify_replay_keys(reader, private, compact=True, keys=True)
        board.verify_replay_keys(shared, shared, compact=True, keys=True, historical=True)
        with self.assertRaises(ValueError):
            board.verify_replay_keys(shared, shared, compact=True, keys=True)
        board.verify_replay_keys(shared, b'', compact=True, keys=False)
        for init, bridge in ((reader, shared), (reader, shared+private), (reader, b''),
                             (shared, private), (private, private), (shared+private, private)):
            with self.assertRaises(ValueError):
                board.verify_replay_keys(init, bridge, compact=True, keys=True, historical=True)
        for compact, keys in ((False, True), (True, False)):
            with self.assertRaises(ValueError):
                board.verify_replay_keys(reader, private, compact=compact, keys=keys, historical=True)

    def test_replay_key_bind_is_private_and_checked_after_mount(self):
        folder = Path(board.__file__).parent
        source = (folder/'sysuid.h').read_text()
        namespace = source[source.index('static int replay_key_namespace'):].split('#endif')[0]
        code = r"""
#include <assert.h>
#include <fcntl.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#define EV_KEY 1
#define EV_SYN 0
#define SYN_REPORT 0
#include "volume_keys.h"

enum { CLONE_NEWNS = 4, MS_PRIVATE = 8, MS_REC = 16, MS_BIND = 32 };
static int calls, fault;
static int fake_unshare(int flags) {
    assert(!calls && flags == CLONE_NEWNS);
    ++calls;
    return fault == 1;
}
static int fake_mount(const char *src, const char *dst, void *type, int flags, void *data) {
    assert(!type && !data && (calls == 1 || calls == 2));
    if (calls == 1)
        assert(!src && !strcmp(dst, "/") && flags == (MS_PRIVATE | MS_REC));
    else
        assert(!strcmp(src, "/dev/.qmkeyd/gpio-keys") && !strcmp(dst, "/dev/input/gpio-keys") &&
               flags == MS_BIND);
    return fault == ++calls;
}
static int fake_stat(const char *path, struct stat *st) {
    *st = (struct stat){.st_mode=S_IFDIR | 0700, .st_ino=1};
    if (!strcmp(path, "/proc/1/root"))
        st->st_ino += fault == 4;
    else if (!strcmp(path, REPLAY_KEY_DIR))
        st->st_mode |= fault == 5 ? 0050 : 0;
    else if (strcmp(path, "/")) {
        st->st_mode = S_IFIFO | 0640;
        st->st_gid = 1000;
        if (!strcmp(path, REPLAY_PAD)) {
            st->st_ino = fault == 6 ? 2 : 3;
            if (fault == 7)
                st->st_mode = S_IFCHR | 0640;
        } else if (!strcmp(path, GPIO_KEYS_SOURCE)) {
            st->st_ino = fault == 11 ? 2 : 3;
        } else if (!strcmp(path, VOLUME_PAD)) {
            st->st_ino = calls == 3 && fault != 8 ? 3 : 2;
            if (fault == 9)
                st->st_mode |= 0020;
        } else {
            assert(!strcmp(path, GPIO_KEYS));
            st->st_ino = fault == 10 ? 3 : 2;
        }
    }
    return 0;
}
#define unshare fake_unshare
#define mount fake_mount
#define stat(path, st) fake_stat(path, st)
#define lstat(path, st) fake_stat(path, st)
""" + namespace + r"""
int main(void) {
    for (fault = 0; fault <= 11; ++fault) {
        calls = 0;
        assert(replay_key_namespace() == (fault == 0));
        assert(calls == (fault == 0 || fault == 8 || fault == 10 ? 3 : fault <= 3 ? fault : 0));
    }
}
"""
        with tempfile.TemporaryDirectory() as root:
            subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-DPR13_UPSTART', '-DPR13_OVERLAY',
                            '-DUI_CHECK', '-DAPPS_CHECK', '-I', folder, '-x', 'c', '-', '-o', 'mount-test'],
                           cwd=root, text=True, input=code, check=True)
            subprocess.run(['./mount-test'], cwd=root, check=True)

    def test_lock_orientation_abi(self):
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder)/'orientation'
            source = Path(__file__).with_name('lock-orientation.c')
            subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-O2',
                            source, source.parents[1]/source.name, '-o', binary], check=True)
            subprocess.run([binary], check=True)

    def test_ohm_event_abi(self):
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder)/'ohm-event'
            subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-O2',
                            Path(__file__).with_name('ohm-event.c'), '-o', binary], check=True)
            subprocess.run([binary], check=True)

    def test_native_owner_parser(self):
        import toolchain
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder)/'roles'
            for crate, flags in [('upstart/lib.rs', []), ('upstart/lib.rs', ['--cfg', 'pr13_wireless']),
                                 ('upstart/lib.rs', ['--cfg', 'pr13_networks', '--cfg', 'pr13_setup']),
                                 ('upstart/lib.rs', ['--cfg', 'pr13_networks', '--cfg', 'pr13_setup',
                                                    '--cfg', 'pr13_overlay']),
                                 ('upstart/lib.rs', ['--cfg', 'pr13_networks', '--cfg', 'pr13_setup',
                                                    '--cfg', 'pr13_overlay', '--cfg', 'daily', '--cfg', 'pr13_bluetooth']),
                                 ('upstart/lib.rs', ['--cfg', 'pr13_networks', '--cfg', 'daily']),
                                 ('player_pcm/lib.rs', []), ('qmkeys/lib.rs', []), ('uim/lib.rs', []), ('memnotify.rs', [])]:
                subprocess.run([toolchain.rustc(), '--edition=2024', '-Dwarnings', '--test', *flags,
                                Path(board.__file__).parent/crate, '-o', binary], check=True)
                subprocess.run([binary], check=True, capture_output=True)

    @unittest.skipIf(sys.platform == 'win32', 'requires Unix descriptor APIs')
    def test_launcher_signal_and_exit_are_bound_to_the_first_handoff(self):
        jobs = (Path(board.__file__).parent/'desktop_jobs.h').read_text()
        start = jobs.index('#define LAUNCHER_OWNER')
        identity = jobs[start:jobs.index('static void jobs_launcher_loss', start)]
        signal = jobs[jobs.index('static int jobs_signal'):jobs.index('static int jobs_exec')]
        # Simulate pidfd opens with distinct files. Exercise the real identity,
        # signal reservation and exit bindings without signalling any process.
        code = r"""
#define _GNU_SOURCE
#include <assert.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#define PR13_OVERLAY 1
#define UP_LAUNCHER 0
#define LAUNCHER "/usr/bin/applauncherd.bin"
#define MPI_PROGRAM "unused"
#define SIGUSR1 10
enum { SYS_pidfd_open = 1, SYS_pidfd_send_signal };
struct mpi_exit { int code, signal; };
static int jobs_handle[1], next, reads, sends, parent = 1, caught = 512, fail;
static const char *program = LAUNCHER;
static int up_owned_log(const char *path, unsigned uid, struct stat *st) {
    int fd = open(path, O_RDONLY | O_NOFOLLOW);
    assert(!uid && fd >= 0 && !fstat(fd, st));
    return fd;
}
static int pidfd_exit(int fd, struct mpi_exit *result) {
    assert(fd == jobs_handle[0] && result);
    return ++reads;
}
static int up_signal(const char *job, const char *value, int *pid) {
    assert(job && value);
    *pid = 41;
    return SIGUSR1;
}
static int kernel(int op, int fd, int sig, ...) {
    if (op == SYS_pidfd_open) {
        assert(fd == 41 && sig == 0);
        return dup(next);
    }
    assert(op == SYS_pidfd_send_signal && fd >= 0 && sig == SIGUSR1);
    ++sends;
    return fail;
}
static FILE *status_file(void) {
    FILE *f = tmpfile();
    assert(f && fprintf(f, "PPid: %d\nSigCgt: %x\n", parent, caught) > 0);
    rewind(f);
    return f;
}
#define syscall kernel
#define readlink(path, exe, n) snprintf(exe, n, "%s", program)
#define fopen(path, mode) status_file()
""" + (identity+signal).replace('/run/', '') + r"""
#undef PR13_OVERLAY
#define jobs_signal legacy_signal
""" + signal.replace('/run/', '') + r"""
#undef jobs_signal
int main(void) {
    launcher_peer = 41;
    jobs_handle[0] = open("pinned", O_RDWR | O_CREAT | O_EXCL, 0600);
    next = open("reused", O_RDWR | O_CREAT | O_EXCL, 0600);
    assert(jobs_launcher_owner(jobs_handle[0], launcher_peer, 1));
    assert(!jobs_launcher_owner(next, 41, 1));
    assert(!jobs_launcher_owner(jobs_handle[0], 42, 0));
    assert(jobs_signal("job", "41") == 125);
    struct mpi_exit result;
    assert(!jobs_launcher_exit(42, &result) && !reads);
    assert(jobs_launcher_exit(41, &result) == 1 && reads == 1);
    next = jobs_handle[0];
    parent = 3;
    assert(jobs_signal("job", "41") == 125);
    parent = 1;
    caught = 0;
    assert(jobs_signal("job", "41") == 125);
    caught = 512;
    program = "other";
    assert(jobs_signal("job", "41") == 125 && !sends);
    program = LAUNCHER;
    assert(jobs_signal("job", "41") == 0 && sends == 1);
    assert(jobs_signal("job", "41") == 125 && sends == 1);
    assert(!unlink("up-signal-10"));
    fail = -1;
    assert(jobs_signal("job", "41") == 125 && sends == 2);
    assert(jobs_signal("job", "41") == 125 && sends == 2);
    struct stat st;
    assert(!stat("up-signal-10", &st) && !st.st_size);
    /* Historical builds sent first and only then tried the receipt. */
    fail = 0;
    assert(legacy_signal("job", "41") == 125 && sends == 3);
}
"""
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder)/'launcher'
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-x', 'c', '-', '-o', exe],
                           input=code, text=True, check=True)
            subprocess.run([exe], cwd=folder, check=True, timeout=5)

    def test_overlay_launcher_accepts_only_the_signalled_original_owner(self):
        from audit_pr13 import _OverlayReceipt

        sent = 'LAUNCHER_SIGNAL pid=19 sent=1\n'
        before, after = '\nUP end=session\n', 'UP init=final outer=2 inner=1 parent=1\n'
        good = before+sent+after
        board._overlay_launcher(_OverlayReceipt(good), 19, True)
        board._overlay_launcher(_OverlayReceipt(''), 19, False)
        for report, current in (('', True), (good, False), (good.replace(sent, sent*2), True),
                                ('\n'+sent+before+after, True), (before+after+sent, True),
                                (good.replace('sent=1', 'sent=0'), True), (good.replace('19', '191'), True),
                                (good+'EXIT applauncherd=19 status=0 signal=0\n', True),
                                (good+'REJOIN job=xsession/applauncherd pid=55 group=apps channels=0\n', True)):
            with self.subTest(report=report), self.assertRaises(ValueError):
                board._overlay_launcher(_OverlayReceipt(report), 19, current)

    def test_ohm_is_between_mce_and_sensors(self):
        options = dict(system=True, desktop=True, shell=True, policy=True, ohm=True)
        tree = source(**options)
        active = board.projection(tree, **options)
        self.assertIn(b'start mce\n  start ohmd\n  start sensord', active[board.ROOT+'group-mce.conf'])
        self.assertIn(b'stop on stopping dbus\nrespawn\nrespawn limit 3 300\noom -10\nexec /init /usr/sbin/ohmd',
                      active[board.ROOT+'ohmd.conf'])
        self.assertIn(b'start on ohm-running and GROUP_DESKTOP_DONE and fajita-welcome-ready',
                      active[board.ROOT+board.SIGNALS[1]+'.conf'])
        self.assertEqual(len(active['etc/board-init.conf'].splitlines()), 37)
        self.assertNotIn(b'reboot', active[board.ROOT+'ohmd.conf'])
        board.check_jobs(tree, **options)
        for haptics in (False, True):
            probe = 'feedback' if haptics else 'keyboard'
            candidate = meta() | dict(upstart='ohm', probe=probe)
            text = example(False, True, True, shell=True, policy=True, ohm=True, haptics=haptics, media=False)
            result = board.receipt(text, candidate)
            self.assertEqual(len(result['services']), 27 if haptics else 24)
            self.assertEqual(result['jobs_stopped'], 41 if haptics else 38)
            for old in ('OHM owner rc=0', 'org.freedesktop.ohm pid=', 'org.maemo.resource.manager pid=',
                        'org.maemo.Playback.Manager pid=', 'UP control=ohm ', 'libfajita-qmkeys.so',
                        'UP owner=devices job=ohmd', 'libohm_media.so', 'libohm_upstart.so',
                        'libfajita-ohm-event.so', 'OHM peer=', 'OHM forwarded='):
                self.assertIn(old, text)
                with self.subTest(old=old), self.assertRaises(ValueError):
                    board.receipt(text.replace(old, 'missing'), candidate)

    def test_wireless_group_keeps_the_original_event_and_icd_lifecycle(self):
        self.assertEqual(set(board.ICD_INPUTS), {stock.PREFIX+n+'.conf' for n in (board.NETWORK_GROUP, board.ICD)})

    @unittest.skipUnless(os.environ.get('HARMATTAN_TEST_ROOTFS'), 'original PR1.3 ext4 is not available')
    def test_retail_wireless_group(self):
        import json
        from core.pr13.retail import Retail
        lock = json.loads((Path(board.__file__).parent/'inputs.json').read_bytes())
        retail = Retail(Path(os.environ['HARMATTAN_TEST_ROOTFS']), lock['retail_rootfs'])
        jobs = {}
        for path, digest in board.ICD_INPUTS.items():
            text = retail.read('cat /'+path)
            self.assertEqual(board.sha(text.encode()), digest)
            jobs[path.removeprefix(stock.PREFIX).removesuffix('.conf')] = text
        result = {}
        board.network_jobs(result, jobs.__getitem__, wireless=True)
        self.assertEqual(set(result), {board.ICD, board.NETWORK_GROUP, board.NETWORK_EVENT})
        self.assertEqual(result[board.NETWORK_GROUP], jobs[board.NETWORK_GROUP])
        icd = result[board.ICD]
        self.assertIn('stop on stopping xsession\nnice 5\nrespawn\nrespawn limit 10 100\noom -1\n', icd)
        self.assertEqual(icd.count('exec /init /usr/sbin/icd2\n'), 1)
        self.assertIn('exec /init --wait-icd\nend script', icd)
        self.assertNotIn('start on ', icd)
        for path, digest in stock.WLAN_INPUTS.items():
            source = retail.read('cat /'+path)
            self.assertEqual(board.sha(source.encode()), digest)
            if path == stock.WLAN_JOB:
                jobs[board.WLAN] = source
        jobs[board.BLUETOOTH] = retail.read('cat /'+stock.PREFIX+board.BLUETOOTH+'.conf')
        board.network_jobs(result, jobs.__getitem__, wireless=True, bluetooth=True, wlan=True)
        self.assertNotIn('--wait-icd', result[board.ICD])
        self.assertIn('start on fajita-wlan-requested and fajita-wlan-ready\n', result[board.WLAN])
        self.assertIn('respawn limit 3 300\n', result[board.WLAN])
        self.assertEqual(result[board.NETWORK_GROUP], jobs[board.NETWORK_GROUP])
        self.assertNotIn('eapd', ''.join(result.values()))
        with self.assertRaises(ValueError):
            board.network_jobs({}, lambda name: jobs[name].replace('NETWORKS_STARTED', 'EARLY'), wireless=True)
        with self.assertRaises(ValueError):
            board.network_jobs({}, lambda name: jobs[name].replace('10 100', '10 200'), wireless=True)

    def test_live_desktops_use_networks_and_recheck_older_fifo_reports(self):
        options = dict(system=True, desktop=True, shell=True, policy=True, ohm=True, fifo=True)
        tree = source(**options)
        expected = board.projection(tree, **options)
        current = board.projection(tree, **options, wireless=True)
        task = current.pop(board.ROOT+board.DIALOGS_READY+'.conf')
        self.assertIn(b'start on CONNDLGS_READY\ntask\n', task)
        self.assertEqual(current, expected)
        for name in ('csd', 'sscd', board.DEVLOCK, board.CELL, board.ICD, board.BLUETOOTH):
            self.assertNotIn(board.ROOT+name+'.conf', current)
        hw = dict(desktop=True, mcompositor=True, retail_ui=True, startup_muted=True, seconds=300,
                  wifi=False, sha256='0'*64, bytes=123)
        for radio in (dict(wcn739='daily', baseband_causes=True, baseband_gw=True, baseband_rf=True),
                      dict(wcn739='station', wcn_interactive=True, wcn_settings=True, wcn_target_check=True)):
            candidate = dict(upstart='fifo', mode='panel', feedback=True, hardware=hw | radio,
                             kernel_release=meta()['kernel_release'])
            board.check_mode(candidate)
            self.assertTrue(board.feedback_pack(candidate))
            self.assertTrue(board.interactive_panel(candidate))
            current = candidate | dict(upstart='networks')
            board.check_mode(current)
            self.assertTrue(board.live_icd(current))
            self.assertFalse(board.offline_desktop(current))
            self.assertFalse(board.bluetooth_jobs(current))
            self.assertFalse(board.live_icd(candidate))
            for change in (dict(pr13_setup='configured'), dict(feedback=False),
                           dict(probe='feedback'), dict(hardware=hw | radio | dict(resident=True)),
                           dict(hardware=hw | radio | dict(wcn_settings_check=True))):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    board.check_mode(candidate | change)
                if radio['wcn739'] == 'daily' and change == dict(pr13_setup='configured'):
                    unified = current | change
                    board.check_mode(unified)
                    self.assertTrue(board.controller(unified))
                    self.assertTrue(board.bluetooth_jobs(unified))
                    self.assertTrue(board.live_icd(unified))
                    with self.assertRaises(ValueError):
                        board.check_mode(unified | dict(pr13_setup='fresh'))
                else:
                    with self.subTest(change=change), self.assertRaises(ValueError):
                        board.check_mode(current | change)
            text = example(False, **options, haptics=True, media=False)
            with self.assertRaises(ValueError):
                board.receipt(text, current)
            text = text.replace('fajita-video-end ', board.DIALOGS_READY+' stop/waiting\nfajita-video-end ')
            result = board.receipt(text, candidate)
            self.assertEqual(len(result['services']), 28)
            self.assertEqual(result['jobs_stopped'], 44)
            # The early X path may overlap the first DSP read only on daily.
            sample = 'SENSOR ready=1 wait=500\n'
            early_x = text.replace(sample, '').replace('UP control=mode ', sample+'UP control=mode ')
            if radio['wcn739'] == 'daily':
                self.assertEqual(board.receipt(early_x, candidate), result)
            else:
                with self.assertRaises(ValueError):
                    board.receipt(early_x, candidate)
            late = text.replace(sample, '').replace('UP control=desktop ', sample+'UP control=desktop ')
            with self.assertRaises(ValueError):
                board.receipt(late, candidate)
            with self.assertRaises(ValueError):
                board.receipt(text.replace(board.DIALOGS_READY+' stop/waiting', 'icd2 start/running'), candidate)

    def test_overlay_rejects_old_projected_cell_and_fifo_handoff(self):
        candidate = dict(mode='panel', upstart='networks', pr13_setup='configured', feedback=True,
                         kernel_release=meta()['kernel_release'], hardware=meta()['hardware'],
                         pr13_layer={}, pr13_overlay=dict(offline=True),
                         entries=dict.fromkeys((*stock.TRACKER_STOP_INPUTS, 'pr13-board/etc/init/xsession/dbus.conf')))
        text = example(False, system=True, desktop=True, shell=True, policy=True, ohm=True, fifo=True,
                       cell=True, hal=True, haptics=True, media=False)+'SETUP marker=0\n'
        with self.assertRaisesRegex(ValueError, 'wrong UI startup trace'):
            board.receipt(text, candidate)
        with self.assertRaisesRegex(ValueError, 'unexpected FIFO trace'):
            board.receipt('\n'.join(line for line in text.splitlines() if not line.startswith('CELL ')), candidate)

    def test_fifo_lifecycle_and_handoff(self):
        options = dict(system=True, desktop=True, shell=True, policy=True, ohm=True, fifo=True)
        tree = source(**options)
        active = board.projection(tree, **options)
        self.assertIn(b'start --no-wait xsession/mprogressindicator\n  start --no-wait xsession/fifo-to-initctl\n'
                      b'  start xsession/timed', active[board.ROOT+'xsession/group-desktop.conf'])
        self.assertIn(b'stop on stopping xsession\nrespawn\nrespawn limit 3 300\noom -3\nexec /'+stock.FIFO.encode(),
                      active[board.ROOT+board.FIFO+'.conf'])
        self.assertNotIn(board.ROOT+'xsession/ui-startup/start-celluid.conf', active)
        self.assertIn(b'start on VIDEO_END', active[board.ROOT+board.VIDEO_END+'.conf'])
        for probe, haptics in (('keyboard', False), ('feedback', True)):
            candidate = meta() | dict(upstart='fifo', probe=probe)
            text = example(False, **options, haptics=haptics, media=False)
            result = board.receipt(text, candidate)
            self.assertEqual(len(result['services']), 28 if haptics else 25)
            self.assertEqual(result['jobs_stopped'], 43 if haptics else 40)
            with self.assertRaisesRegex(ValueError, 'PROCESS StartupFifo'):
                board.receipt(text.replace('libc.so.6=1', board.OVERLAY_FIFO_LIBC+'=1'), candidate)
            for noise in ('FIFO early=1', 'GALLERY watch=2 ms=42', 'EXIT GalleryWatch=0'):
                with self.assertRaises(ValueError):
                    board.receipt(text+noise+'\n', candidate)
            with self.assertRaises(ValueError):
                board.receipt(text, candidate | dict(upstart='ohm'))
            for old in ('FIFO reader=15 pipe=1', 'FIFO VIDEO_END=15 player=60', 'OWNER StartupFifo',
                        'UP owner=final job=xsession/fifo-to-initctl', 'fajita-video-end start/running',
                        'xsession/fifo-to-initctl start/running, process 15'):
                self.assertIn(old, text)
                with self.subTest(old=old), self.assertRaises(ValueError):
                    board.receipt(text.replace(old, 'missing', 1), candidate)

    def test_cell_prestarts_require_real_welcome_and_completion(self):
        options = dict(system=True, desktop=True, shell=True, policy=True, ohm=True, fifo=True, cell=True)
        tree = source(**options)
        jobs = board.projection(tree, **options)
        group = jobs[board.ROOT+'xsession/group-desktop.conf']
        self.assertIn(b'start xsession/qmkeyd\n  start xsession/devicelockd PAR1=-prestart', group)
        self.assertIn(b'echo 1 > /run/DESKTOP_READY\n  start xsession/celluid PAR1=-prestart', group)
        self.assertIn(b'start on CELLUI_READY and ohm-running and GROUP_DESKTOP_DONE',
                      jobs[board.ROOT+'xsession/mwelcome.conf'])
        self.assertIn(b'start on DEVICE_LOCK_DONE', jobs[board.ROOT+board.LOCK_DONE+'.conf'])
        for launcher, (event, target) in board.LAUNCHES.items():
            self.assertIn(f'start on {event} and runlevel RUNLEVEL=2'.encode(), jobs[board.ROOT+launcher+'.conf'])
            script = jobs[board.ROOT+launcher+'.sh']
            self.assertIn(b'com.nokia.MApplicationIf.launch', script)
            self.assertIn(b'--dest=com.nokia.'+target.split('/')[-1].encode(), script)
            self.assertNotIn(b'emit', script)
            with self.assertRaises(ValueError):
                board.launch_script(tree.resolve('etc/init/'+launcher+'.conf').decode().replace('10000', '1'), target)
        for probe, haptics in (('keyboard', False), ('feedback', True)):
            candidate = meta() | dict(upstart='cell', probe=probe)
            text = example(False, **options, haptics=haptics, media=False)
            result = board.receipt(text, candidate)
            self.assertEqual(len(result['services']), 30 if haptics else 27)
            self.assertEqual(result['jobs_stopped'], 48 if haptics else 45)
            self.assertEqual(result['ui_startup'], dict(cell_attempt=1, lock_attempt=1,
                                                        cell_ms=30, lock_ms=50, done_ms=60))
            for old, invalid in (('18.64', '17.90'), ('18.58', '18.61'), ('18.64', '18.6'),
                                 ('18.61', '18.57'), ('18.65', '18.59'), ('18.64', 'garbage')):
                with self.assertRaises(ValueError):
                    board.receipt(text.replace(old, invalid), candidate)
            for old in ('xsession/mwelcome start/running', '[OK] CellUI owner', '[OK] DeviceLock owner',
                        'OWNER DeviceLock', 'OWNER CellUI', 'libcellular-qt.so.1', 'libMssfCryptoQt.so.0',
                        *(name+' start/running' for name in (*board.LAUNCHES, board.LOCK_DONE))):
                self.assertIn(old, text)
                with self.subTest(old=old), self.assertRaises(ValueError):
                    board.receipt(text.replace(old, 'missing', 1), candidate)

    def test_cell_jobs_are_bound_to_mode_user_and_original_triggers(self):
        from dataclasses import replace
        from unittest.mock import patch
        import build

        options = dict(system=True, desktop=True, shell=True, policy=True, ohm=True, fifo=True, cell=True)
        tree = source(**options)
        with self.assertRaises(ValueError):
            board.projection(tree, **(options | dict(fifo=False)))
        self.assertNotIn(board.ROOT+'xsession/group-networks.conf', tree.rows)
        self.assertNotIn(board.ROOT+'xsession/disable-notifications.conf', tree.rows)
        self.assertEqual(len(tree.resolve('etc/board-init.conf').splitlines()), 45)
        paths = {
            'xsession/mwelcome.conf': b'CELLUI_READY',
            'xsession/devicelockd.conf': b'respawn limit 3 300',
            'xsession/celluid.conf': b'exec /init /usr/bin/celluid',
            'xsession/ui-startup/start-celluid.conf': b'VIDEO_END',
            'xsession/ui-startup/start-devlock.conf': b'runlevel RUNLEVEL=2',
            'xsession/ui-startup/start-celluid.sh': b'--dest=com.nokia.celluid',
            'xsession/ui-startup/start-devlock.sh': b'--dest=com.nokia.devicelockd',
            board.LOCK_DONE+'.conf': b'start on DEVICE_LOCK_DONE',
        }
        with patch.object(stock, 'FIFO_SHA256', board.sha(b'reader')):
            board.check_jobs(tree, **options)
            for name, token in paths.items():
                key = board.ROOT+name
                row = tree.rows[key]
                self.assertIn(token, row.data)
                tree.rows[key] = replace(row, data=row.data.replace(token, b'changed'))
                with self.subTest(job=name), self.assertRaises(ValueError):
                    board.check_jobs(tree, **options)
                tree.rows[key] = row
        for cell in (False, True):
            bus = build.session_bus(True, True, extended=True, cell=cell)
            for name in ('celluid', 'devicelockd'):
                self.assertEqual(bus.count(f'<allow own="com.nokia.{name}"/>'.encode()), int(cell))

    @unittest.skipIf(sys.platform == 'win32', 'requires Unix descriptors')
    def test_overlay_qmkeys_reads_only_new_fixed_events_from_the_owned_log(self):
        src = Path(__file__).resolve().parents[1]
        startup = (src/'startup_session.h').read_text()
        start = startup.index('static int up_owned_log(')
        owned = startup[start:startup.index('#elif', start)].replace('st->st_uid != uid', 'st->st_uid != getuid()+uid')
        jobs = (src/'upstart.h').read_text()
        start = jobs.index('int up_key_receipt(')
        reader = jobs[start:jobs.index('\n}', start)+2].replace('"/tmp/', '"')
        code = r'''
#define _GNU_SOURCE
#include <assert.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#define say printf
static int system_ui = 13, key_pid = 17;
static int key_reader_ready(void) { return 1; }
''' + owned + reader + r'''
int main(void) {
    assert(!up_key_receipt(0));
    FILE *log = fopen("sysuid.log", "w");
    assert(log);
    fputs("KEYLINK unrelated client=13 token=1 peer=17\n", log);
    fputs("KEYLINK connected client=13 token=1 peer=17\n", log);
    assert(!fflush(log) && !chmod("sysuid.log", 0666) && !up_key_receipt(0));
    assert(!chmod("sysuid.log", 0600) && up_key_receipt(0));
    fputs("KEYLINK delivery client=13 token=1 peer=17\n", log);
    assert(!fclose(log) && up_key_receipt(1));
}
'''
        with tempfile.TemporaryDirectory() as root:
            subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-DPR13_OVERLAY', '-DDESKTOP_CHECK',
                            '-x', 'c', '-', '-o', 'keys'], cwd=root, text=True, input=code, check=True)
            out = subprocess.check_output(['./keys'], cwd=root, text=True)
        self.assertEqual(out.splitlines(), [
            'REPLAY_KEYS sample=0 client=13 peer=17 input=1', 'REPLAY_KEYS connected client=13 token=1 peer=17',
            'REPLAY_KEYS sample=1 client=13 peer=17 input=1', 'REPLAY_KEYS delivery client=13 token=1 peer=17'])

    def test_original_subscribers_must_receive_both_presses(self):
        def sample(phase, peer):
            return [f'KEYS sample={phase} client=10 peer={peer} input=1',
                    *(f'KEYS {action} client=10 token={token} peer={peer}'
                      for action in ('connected', 'delivery', 'delivery') for token in (1, 2, 3))]
        rows = ['UP end=context-restarted', *sample(0, 11), 'POLICY restarted='+board.KEYS+' old=11',
                *sample(1, 12), 'UP control=keys-restarted rc=0']
        text = '\n'.join(rows)
        self.assertEqual(board.key_delivery(text, 10, 11, 12), 3)
        for bad in (text.replace('token=2 peer=12', 'token=4 peer=12'), text.replace('peer=12', 'peer=11'),
                    text.replace('client=10', 'client=21'), text.replace('input=1', 'input=0'),
                    text.replace(rows[-2], ''), text.replace('delivery', 'connected'),
                    text.replace(rows[7], ''), text.replace(rows[-1], ''),
                    '\n'.join([*rows[:10], rows[11], rows[10], *rows[12:]]),
                    '\n'.join([*rows[:-2], rows[-1], rows[-2]])):
            with self.assertRaises(ValueError):
                board.key_delivery(bad, 10, 11, 12)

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

    def test_daily_report_size_is_independent_of_a_touch_prompt(self):
        import receiver
        for stage, seconds, expected in (('daily', 300, True), ('daily', 1800, True),
                                         ('mobile', 300, False), ('mobile', 420, True),
                                         ('station', 300, False), ('daily', 299, False)):
            self.assertEqual(receiver.interactive_report(dict(wcn739=stage, seconds=seconds)), expected)
        self.assertTrue(receiver.interactive_report(dict(wcn_interactive=True)))
        with tempfile.TemporaryDirectory() as tmp:
            rid = 'HT6CC00114455'
            hw = dict(wcn739='daily', seconds=300)
            reader = receiver.Capture(rid, Path(tmp), panel=True, interactive=receiver.interactive_report(hw))
            prefix = reader.head.ljust(49100, b'x')
            reader.add(reader.begin + prefix + reader.end)
            larger = prefix.ljust(131071, b'y')
            with self.assertRaisesRegex(ValueError, 'invalid report'):
                receiver.Capture(rid, Path(tmp), panel=True).add(reader.begin + larger + reader.end)
            reader.add(reader.begin + larger + reader.end)
            self.assertEqual(reader.report, larger)
            with self.assertRaisesRegex(ValueError, 'invalid report'):
                reader.add(reader.begin + larger + b'z' + reader.end)

    def test_upstart_report_capacity(self):
        import receiver
        for generation, probes in [('system', ('history', 'media')), ('desktop', ('history', 'media', 'keyboard')),
                                   ('shell', ('history', 'media', 'keyboard', 'feedback')),
                                   ('policy', ('history', 'media', 'keyboard', 'feedback')), ('recovery', ('keyboard',)),
                                   ('policy-recovery', ('keyboard',)), ('ohm', ('keyboard', 'history', 'media', 'feedback')),
                                   ('ohm-graphics', ('keyboard',)), ('ohm-recovery', ('keyboard',)),
                                   ('fifo', ('keyboard', 'media', 'history', 'feedback')),
                                   ('hal', ('keyboard', 'media', 'history', 'feedback')),
                                   ('hal-graphics', ('keyboard',)), ('hal-recovery', ('keyboard',)),
                                   ('cell', ('keyboard', 'media', 'history', 'feedback')),
                                   ('cell-graphics', ('keyboard',)), ('cell-recovery', ('keyboard',)),
                                   ('fifo-graphics', ('keyboard',)), ('fifo-recovery', ('keyboard',))]:
            for probe in probes:
                self.assertTrue(receiver.wide_ui_report(meta() | dict(upstart=generation, probe=probe)))
        for mode in board.RECOVERY_MODES:
            for probe in ('feedback', 'history', 'media'):
                self.assertFalse(receiver.wide_ui_report(meta() | dict(upstart=mode, probe=probe)))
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

    def test_shell_lifetime_and_mode(self):
        candidate = meta() | dict(upstart='shell')
        text = example(True, True, True, shell=True)
        result = board.receipt(text, candidate)
        self.assertEqual((len(result['services']), result['jobs_stopped']), (20, 34))
        board.receipt(example(False, True, True, shell=True), candidate | dict(probe='media', pr13_layer={}))
        feedback = example(False, True, True, shell=True, haptics=True)
        result = board.receipt(feedback, candidate | dict(probe='feedback'))
        self.assertEqual((len(result['services']), result['jobs_stopped']), (23, 37))
        self.assertEqual(result['feedback_owner'], (50, 27))
        with self.assertRaises(ValueError):
            board.receipt(feedback, candidate | dict(probe='keyboard'))
        for old, new in [('normal pid=15', 'normal pid=16'), ('outer=100 inner=60', 'outer=100 inner=61'),
                         ('normal pid=15 sent=1', 'normal pid=15 sent=0'),
                         ('group=apps', 'group=ui'), ('THEME pid=14', 'THEME pid=19'),
                         ('System UI pid=17', 'System UI pid=15'), ('MPI reaped=1', 'MPI reaped=0'),
                         ('gone=1', 'gone=0'), ('MPI start=60', 'MPI start=61'),
                         ('xsession/mwelcome start/running', 'xsession/mwelcome stop/waiting'),
                         ('UP control=player rc=0', 'UP control=player rc=1')]:
            self.assertIn(old, text)
            with self.subTest(old=old), self.assertRaises(ValueError):
                board.receipt(text.replace(old, new, 1), candidate)

    def test_policy_and_replacement_owners(self):
        candidate = meta() | dict(upstart='policy')
        for haptics in (False, True):
            text = example(not haptics, True, True, shell=True, policy=True, haptics=haptics)
            result = board.receipt(text, candidate | dict(probe='feedback' if haptics else 'history'))
            self.assertEqual((len(result['services']), result['jobs_stopped']), (26, 40) if haptics else (23, 37))
        text = example(False, True, True, shell=True, policy=True, rejoin=True)
        manifest = candidate | dict(upstart='recovery', probe='keyboard')
        result = board.receipt(text, manifest)
        self.assertEqual(result['graphics_recovery'], ['xsession/mcompositor', 'xsession/meego-im-uiserver'])
        with self.assertRaises(ValueError):
            board.receipt(text, manifest | dict(upstart='policy'))
        for old, new in [('POLICY input=1', 'POLICY input=0'), ('timed owner rc=0\n14', 'timed owner rc=0\n15'),
                         ('com.nokia.policy.pcfd pid=16', 'com.nokia.policy.pcfd pid=17'),
                         ('REJOIN retired=53', 'REJOIN retired=61'), ('renderer=61 hub=54', 'renderer=53 hub=54'),
                         ('renderer=61 hub=54', 'renderer=61 hub=55'), ('outer=105 inner=62', 'outer=41 inner=62'),
                         ('Recovered WM owner rc=0\n62', 'Recovered WM owner rc=0\n18'),
                         ('Recovered IME owner rc=0\n59', 'Recovered IME owner rc=0\n21'),
                         ('Dependent IME owner rc=0\n64', 'Dependent IME owner rc=0\n59'),
                         ('REJOIN event=mcompositor-restarted pid=62', 'REJOIN event=mcompositor-restarted pid=18'),
                         ('pid=62 group=ui channels=2', 'pid=62 group=ui channels=0'),
                         ('UP owner=final job=xomap outer=33', 'UP owner=final job=xomap outer=34'),
                         ('UP end=ime-rejoined', 'UP end=wrong'), ('REJOIN ready=1', 'REJOIN ready=0')]:
            self.assertIn(old, text)
            with self.subTest(old=old), self.assertRaises(ValueError):
                board.receipt(text.replace(old, new, 1), manifest)

    def test_history_requires_live_window_and_real_close(self):
        report = ('CPU render_mask=f0 clients=5\nCPU phone=338 core=4 threads=11\n'
                  'UI_TEST image=4 label=phone front=call-history window=1a lock=0\n' +
                  ''.join(f'WM sample=call-history id=1a listed=1 state={s}\n' for s in (2, 0, 2)))
        steps = [('map', 0), ('step', 7), ('step', 6), ('step', 7), ('unmap', 0),
                 ('step', 6), ('map', 0), ('step', 7)]
        events = [dict(seq=i, kind=k, action=a, window=12 if a == 6 else 26)
                  for i, (k, a) in enumerate(steps)]
        board.check_phone_handoff(report, events)
        board.check_phone_handoff(report.replace('listed=1 state=0', 'listed=0 state=0'), events)
        with self.assertRaises(ValueError):
            board.check_phone_handoff(report.replace('core=4', 'core=0'), events)
        for change in ('state=-1', 'state=1', 'state=2', 'state=0 extra'):
            with self.assertRaises(ValueError):
                board.check_phone_handoff(report.replace('state=0', change), events)
        for i, edits in ((4, dict(kind='destroy')), (4, dict(seq=6)), (5, dict(action=2)),
                         (6, dict(window=27)), (6, dict(seq=5)), (3, dict(window=12))):
            with self.subTest(i=i, edits=edits), self.assertRaises(ValueError):
                board.check_phone_handoff(report, [*events[:i], events[i] | edits, *events[i+1:]])

    def test_direct_policy_respawn(self):
        candidate = meta() | dict(upstart='policy-recovery', probe='keyboard')
        text = example(False, True, True, shell=True, policy=True, media=False, service_recovery=True)
        result = board.receipt(text, candidate)
        self.assertEqual(result['policy_recovery'], [board.TIMED, board.CONTEXT, board.KEYS])
        self.assertFalse(result['key_input_before_subscription'])
        report = board.desktop_service_report(text + 'EXIT ohmd=1\n', result)
        self.assertEqual([line for line in report.splitlines() if line.startswith('POLICY ')],
                         ['POLICY input=1 manager=1 context=1'])
        self.assertTrue(report.endswith('EXIT ohmd=1\n'))
        self.assertEqual(board.desktop_service_report(text, None), text)
        with self.assertRaises(ValueError):
            board.receipt(text+'POLICY reopened=1 peer=74 previous=0\n', candidate)
        with self.assertRaises(ValueError):
            board.desktop_service_report(text.replace('POLICY reopened=', 'OTHER '), result)
        self.assertFalse(result['clipboard_recovery'])
        with self.assertRaises(ValueError):
            board.receipt(text, candidate | dict(upstart='policy'))
        for old, new in [('peer=74', 'peer=20'), ('old=14', 'old=72'), ('outer=143', 'outer=142'), ('reopened=1', 'reopened=0'),
                         ('Renewed time owner rc=0\n72', 'Renewed time owner rc=0\n14'),
                         ('Renewed context owner rc=0\n73', 'Renewed context owner rc=0\n16'),
                         ('UP control=keys-restarted rc=0', 'UP control=keys-restarted rc=1')]:
            self.assertIn(old, text)
            with self.assertRaises(ValueError):
                board.receipt(text.replace(old, new), candidate)

    def test_ohm_and_existing_key_clients_after_respawn(self):
        candidate = meta() | dict(upstart='ohm-recovery', probe='keyboard')
        text = example(False, True, True, shell=True, policy=True, media=False, ohm=True, service_recovery=True)
        result = board.receipt(text, candidate)
        self.assertEqual(result['policy_recovery'], [board.TIMED, board.CONTEXT, board.KEYS, 'ohmd'])
        self.assertEqual(result['key_clients_reconnected'], 3)
        self.assertNotIn('key_input_before_subscription', result)
        self.assertNotIn('POLICY restarted=', board.desktop_service_report(text, result))
        for old, new in [('polls=13', 'polls=27'), ('RenewedMedia', 'missing'), ('RenewedStartup', 'missing'),
                         ('ohmd start/running, process 75', 'ohmd start/running, process 13'),
                         ('Renewed resource owner rc=0\n75', 'Renewed resource owner rc=0\n13'),
                         ('Renewed playback owner rc=0\n75', 'Renewed playback owner rc=0\n13'),
                         ('token=2 peer=74', 'token=4 peer=74'), ('client=20', 'client=10'),
                         ('token=2 peer=21', 'token=2 peer=74')]:
            self.assertIn(old, text)
            with self.subTest(old=old), self.assertRaises(ValueError):
                board.receipt(text.replace(old, new), candidate)
        for mode in ('ohm', 'ohm-graphics', 'policy-recovery'):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                board.receipt(text, candidate | dict(upstart=mode))

    def test_policy_jobs(self):
        for haptics in (False, True):
            tree = source(True, True, True, haptics, policy=True)
            options = dict(system=True, desktop=True, shell=True, haptics=haptics, policy=True)
            board.check_jobs(tree, **options)
            data = board.projection(tree, **options)
            self.assertEqual(len(data), 41 if haptics else 38)
            wm = data[board.ROOT+'xsession/mcompositor.conf']
            self.assertIn(b'if [ $UPSTART_JOB_RESPAWNED -eq 1 ]; then', wm)
            self.assertIn(b'initctl emit --no-wait mcompositor-restarted', wm)
            ime = data[board.ROOT+'xsession/meego-im-uiserver.conf']
            self.assertIn(b'start on mcompositor-restarted', ime)
            self.assertIn(b'stop on stopping xsession/mcompositor', ime)
            self.assertEqual(len(data['etc/board-init.conf'].splitlines()), 35)
            group = data[board.ROOT+'xsession/group-desktop.conf']
            steps = [group.index(name.encode()) for name in (board.PLAYER, board.TIMED, board.THEME,
                     board.CONTEXT, board.APP_LAUNCHER, 'xsession/mcompositor', board.SYSUI, board.KEYS,
                     board.SIGNALS[0], 'xsession/meego-im-uiserver', 'xsession/mthome')]
            self.assertEqual(steps, sorted(steps))
            for name in (board.TIMED, board.CONTEXT, board.KEYS):
                job = data[board.ROOT+name+'.conf']
                self.assertIn(b'respawn limit 3 300\noom -2\n', job)
                self.assertNotIn(b'reboot', job)
                self.assertIn(('exec /init '+board.POLICY[name][1]+'\n').encode(), job)
                self.assertIn(b'stop on stopping xsession' if name == board.CONTEXT else b'stop on core_shutdown', job)
            with self.assertRaises(ValueError):
                board.check_jobs(tree, **(options | dict(policy=False)))
        board.check_mode(meta() | dict(upstart='recovery', probe='keyboard'))
        for probe in ('history', 'feedback', 'media'):
            with self.assertRaises(ValueError):
                board.check_mode(meta() | dict(upstart='recovery', probe=probe))
        with self.assertRaises(ValueError):
            board.check_mode(meta() | dict(upstart='recovery', probe='media', pr13_layer={}))

    def test_shell_jobs(self):
        for haptics in (False, True):
            tree = source(True, True, True, haptics)
            board.check_jobs(tree, system=True, desktop=True, shell=True, haptics=haptics)
            group = tree.resolve(board.ROOT+'xsession/group-desktop.conf')
            steps = [group.index(word) for word in (
                b'--no-wait xsession/mprogressindicator', b'xsession/mthemedaemon', b'PAR1=--boot-mode',
                b'xsession/mcompositor', b'xsession/sysuid', b'xsession/mpi-animation',
                b'xsession/meego-im-uiserver', b'xsession/mthome', b'DESKTOP_READY', b'GROUP_DESKTOP_DONE')]
            self.assertEqual(steps, sorted(steps))
            self.assertNotIn(b'BASE_BOOT_DONE', group)
            self.assertIn(b'initctl emit --no-wait GROUP_DESKTOP_DONE', group)
            self.assertIn(b'start on stopped xsession/mprogressindicator\ntask\n',
                          tree.resolve(board.ROOT+board.PLAYER_RESULT+'.conf'))
            self.assertIn(b'start on GROUP_DESKTOP_DONE and fajita-welcome-ready\n',
                          tree.resolve(board.ROOT+'xsession/mwelcome.conf'))
            self.assertIn(b'start on GROUP_DESKTOP_DONE\n',
                          tree.resolve(board.ROOT+'xsession/signal-applauncherd.conf'))
            for name in board.FEEDBACK:
                self.assertEqual(name.encode() in group, haptics)
                self.assertEqual(board.ROOT+name+'.conf' in tree.rows, haptics)
            for name in board.SIGNALS:
                task = tree.resolve(board.ROOT+name+'.conf')
                self.assertNotIn(b'pgrep', task)
                self.assertIn(b'/sbin/initctl status', task)
            with self.assertRaises(ValueError):
                board.check_jobs(tree, system=True, desktop=True, shell=True, haptics=not haptics)

    def test_paired_offline_only(self):
        board.check_mode(meta())
        board.check_mode(meta() | dict(upstart='system'))
        board.check_mode(meta() | dict(upstart='desktop', probe='keyboard'))
        for mode in board.RECOVERY_MODES:
            diagnostic = meta() | dict(upstart=mode, probe='keyboard')
            board.check_mode(diagnostic)
            for other in (dict(probe='history'), dict(probe='feedback'), dict(pr13_layer={}),
                          dict(probe='media', pr13_layer={})):
                with self.subTest(mode=mode, other=other), self.assertRaises(ValueError):
                    board.check_mode(diagnostic | other)
        board.check_mode(meta() | dict(upstart='shell', probe='feedback'))
        board.check_mode(meta() | dict(upstart='shell', probe='media', pr13_layer={}))
        for params in (dict(upstart='system', probe='keyboard'),
                       dict(upstart='desktop', probe='feedback'),
                       dict(upstart='shell', probe='media'),
                       dict(upstart='shell', probe='feedback', pr13_layer={}),
                       dict(upstart='shell', probe='feedback', feedback_test=True),
                       dict(upstart='shell', probe='keyboard', feedback=True),
                       dict(upstart='shell', probe='history', desktop_check=True),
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
                                  (profile | dict(upstart='desktop'), meta() | dict(upstart='shell')),
                                  (profile | dict(upstart='shell'), meta() | dict(upstart='desktop')),
                                  (profile | dict(upstart='shell'), meta() | dict(upstart='policy')),
                                  (profile | dict(upstart='desktop'), meta())]:
            with self.assertRaisesRegex(ValueError, 'unpaired Upstart'):
                paired_boot.check_target(request, manifest, panel=True)
        for pinned in board.POLICY_MODES:
            for actual in board.POLICY_MODES:
                if pinned == actual:
                    continue
                with self.subTest(pinned=pinned, actual=actual), self.assertRaisesRegex(ValueError, 'unpaired Upstart'):
                    paired_boot.check_target(profile | dict(upstart=pinned),
                                             meta() | dict(upstart=actual, probe='keyboard'), panel=True)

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

    @unittest.skipUnless(os.environ.get('HARMATTAN_TEST_ROOTFS'), 'original PR1.3 ext4 is not available')
    def test_retail_job_graph(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)/'trace'
            board.trace(Path(os.environ['HARMATTAN_TEST_ROOTFS']), output)
            with (output/'jobs.tsv').open() as stream:
                jobs = list(csv.DictReader(stream, delimiter='\t'))
            self.assertEqual(len(jobs), 147)
            self.assertNotIn('projection', jobs[0])
            self.assertTrue({'xsession/base-boot-done', 'xsession/init-done', 'xsession/mission-control'} <=
                            {j['job'] for j in jobs if j['review'] and len(j['sha256']) == 64})
            data = (output/'edges.tsv').read_text()
            self.assertIn('xsession\tpossible emit\tXSESSION_DEFAULT_STARTING\n', data)
            self.assertIn('xsession/init-done\temit\tINIT_DONE\n', data)
            self.assertEqual(data.count('\tload\t'), 22)
            for edge in ('start on\tDEVICE_LOCK_DONE', 'start\txsession/bluetoothd',
                         'start\txsession/icd2', 'emit\tNETWORKS_STARTED'):
                self.assertIn(board.NETWORK_GROUP+'\t'+edge+'\n', data)
            self.assertEqual([line for line in data.splitlines() if line.endswith('\tstart on\tVIDEO_END')],
                             ['xsession/ui-startup/start-celluid\tstart on\tVIDEO_END'])
            for name, (event, _) in board.LAUNCHES.items():
                self.assertIn(f'{name}\tstart on\t{event}\n', data)
            for event in ('CELLUI_READY', 'VIDEO_END', 'PIN_CODE_DONE', 'DEVICE_LOCK_DONE'):
                self.assertIn(f'/{stock.FIFO}\tfifo emit\t{event}\n', data)
            self.assertIn('xsession/mwelcome\tstart on\tCELLUI_READY and ohm-running and GROUP_DESKTOP_DONE\n', data)
            self.assertIn('xsession/group-networks\tstart on\tDEVICE_LOCK_DONE\n', data)
            self.assertIn('xsession/group-desktop\tstart\txsession/wlancond\n', data)
            for group in ('group-hal', 'group-mce'):
                self.assertIn(f'{group}\tstart on\tstarted stserver-normal\n', data)
            for daemon in ('csd', 'sscd'):
                self.assertIn(f'group-hal\tstart\t{daemon}\n', data)
