"""Board projection of the locked PR1.3 Upstart jobs for RAM and resident desktops."""
import argparse
import json
from pathlib import Path
import re
import stat

from image import require, sha
import linux739
import startup_audio
from core.pr13 import audio, desktop_boot as boot, local_actions as local, upstart as original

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
# The locked rootfs has only /usr/bin/dbus-daemon. The historical RAM
# projection copied it to /bin and launched both instances as the user.
OVERLAY_BUSES = {
    'dbus': ('SystemBus', '/usr/bin/dbus-daemon'),
    'xsession/dbus': ('SessionBus', '/usr/bin/dbus-daemon'),
}
OVERLAY_ROOT = '/run/pr13/merged'
# The retail loader follows /lib/libc.so.6. procfs reports its target,
# unlike the historical RAM projection which copied the file by soname.
OVERLAY_FIFO_LIBC = '/lib/libc-2.10.1.so'
MESSAGEBUS = (30007, 30015)
OVERLAY_EARLY = {
    'Upstart': OVERLAY_ROOT+'/sbin/init',
    'UpstartBus': OVERLAY_ROOT+'/sbin/init',
    'GConf': OVERLAY_ROOT+SERVICES['gconfd'][1],
    **{role: OVERLAY_ROOT+path for role, path in OVERLAY_BUSES.values()},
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
TIMED = 'xsession/timed'
CONTEXT = 'xsession/policy-cfd'
KEYS = 'xsession/qmkeyd'
POLICY = {
    **dict(list(SHELL.items())[:7]),
    TIMED: ('TimeService', '/usr/bin/timed'),
    THEME: SHELL[THEME],
    CONTEXT: ('PolicyContext', '/usr/sbin/pcfd'),
    **dict(list(SHELL.items())[8:11]),
    KEYS: ('KeyService', '/usr/sbin/qmkeyd2'),
    **dict(list(SHELL.items())[11:]),
}
OHM = {
    **dict(list(POLICY.items())[:6]),
    'ohmd': ('Policy', '/usr/sbin/ohmd'),
    **dict(list(POLICY.items())[6:]),
}
FIFO = 'xsession/fifo-to-initctl'
FIFO_SCRIPT = FIFO+'.sh'
FIFO_JOBS = OHM | {FIFO: ('StartupFifo', '/bin/busybox')}
DEVLOCK = 'xsession/devicelockd'
CELL = 'xsession/celluid'
# Stock Cell UI waits for a modem response before releasing PIN_CODE_DONE.
CELL_WAIT_MS = 10_000
CELL_JOBS = FIFO_JOBS | {
    DEVLOCK: ('DeviceLock', '/usr/bin/devicelockd'),
    CELL: ('CellUI', '/usr/bin/celluid'),
}
HAL_JOBS = {
    **dict(list(CELL_JOBS.items())[:8]),
    'csd': ('Cellular', '/usr/sbin/csd'),
    'sscd': ('ModemState', '/usr/sbin/sscd'),
    **dict(list(CELL_JOBS.items())[8:]),
}
# Older reports have no audio jobs. Keep their slot order for offline checks.
AUDIO_JOBS = {
    **dict(list(HAL_JOBS.items())[:8]),
    audio.PULSE: ('SoundServer', '/usr/bin/pulseaudio'),
    **dict(list(HAL_JOBS.items())[8:]),
    audio.TONE: ('ToneGenerator', '/usr/bin/tonegend'),
}


def supervised_audio(meta):
    # Old image receipts contain neither job. A partial handoff is invalid.
    jobs = audio.JOBS.keys() & meta.get('sources', {}).keys()
    if (meta.get('pr13_overlay') or {}).get('boot_files') == 1:
        from pr13_layer import BOARD_DIR
        require(not jobs and meta.get('upstart') in HAL_MODES and
                f'{BOARD_DIR}/etc/init/pulseaudio.conf' in meta.get('entries', {}),
                'missing OverlayFS audio job')
        return True
    require(not jobs or (jobs == audio.JOBS.keys() and meta.get('upstart') in HAL_MODES),
            'incomplete Upstart audio jobs')
    return bool(jobs)


LOCK_ORIENTATION = 'usr/lib/libfajita-lock-orientation.so'
LOCK_UI = 'usr/lib/devicelock/liblockui.so'
LAUNCHES = {
    'xsession/ui-startup/start-celluid': ('VIDEO_END', CELL),
    'xsession/ui-startup/start-devlock': ('PIN_CODE_DONE', DEVLOCK),
}
LOCK_DONE = 'fajita-device-lock-done'
VIDEO_END = 'fajita-video-end'
DIALOGS_READY = 'fajita-wlan-dialogs'
KEY_CLIENT = 'usr/lib/libfajita-qmkeys.so'
OHM_EVENT = 'usr/lib/libfajita-ohm-event.so'
FEEDBACK = {
    'xsession/immvibed': ('TouchSense', '/usr/sbin/immvibed'),
    'xsession/ngfd': ('Notification', '/usr/bin/ngfd'),
    'xsession/mfeedbackd': ('Feedback', '/usr/bin/meegofeedbackd'),
}
ANIMATION = {PLAYER: ('Startup', '/usr/bin/MProgressIndicator')}
SIGNALS = ('xsession/mpi-animation', 'xsession/mwelcome', 'xsession/signal-applauncherd')
LOAD = 'xsession/group-load-launcher'
NETWORK = 'xsession/group-nw-apps'
NETWORK_GROUP = 'xsession/group-networks'
NETWORK_EVENT = 'fajita-networks-started'
BLUETOOTH = 'xsession/bluetoothd'
ICD = 'xsession/icd2'
WLAN = 'xsession/wlancond'
WLAN_JOBS = {WLAN: ('WLAN', '/usr/sbin/wlancond')}
# Read-only compatibility with the first paired cellular capture.
DAILY = 'daily-networks'
# The Settings kernel has no matching HCI export. The retail group already
# tolerates an unavailable Bluetooth job, then starts the same ICD2 as on N9.
ICD_INPUTS = {original.PREFIX+n+'.conf': original.NETWORK_INPUTS[original.PREFIX+n+'.conf']
                for n in (NETWORK_GROUP, ICD)}
NETWORK_JOBS = {
    BLUETOOTH: ('BlueZ', '/usr/sbin/bluetoothd'),
    ICD: ('Internet', '/usr/sbin/icd2'),
}
ROOT = 'etc/board-jobs/'
TRACKER_RESULT = 'fajita-tracker-result'
EXECUTABLES = {path.replace(original.PREFIX, ROOT): pin for path, pin in original.EXECUTABLES.items()}
DEVICE_TRIGGER = 'start on started group-dsme and fajita-sensors-ready\nstop on core_shutdown\n'
COMMON = 'console output\nenv PATH=/sbin:/usr/sbin:/usr/bin:/bin\n'


def select(retail, *, hal=True, networks=False, setup=None, wireless=False, overlay=False):
    if setup:
        from core.pr13 import first_use
        for path in original.TRACKER_STOP_INPUTS:
            retail.include('/'+path, executable=path == original.TRACKER_CONTROL)
        directory = retail.lookup('/'+boot.APPS_DIR)
        require(directory and directory[1] == 0o40755 and not retail.listing('/'+boot.APPS_DIR),
                'unexpected retail third-party job directory')
        for name in BOOT_APPLETS:
            require(retail.resolve('/'+name)[0] == '/bin/busybox', 'wrong boot applet '+name)
        for path, (source, _, _) in first_use.INPUTS.items():
            retail.include(source, path, executable=path in first_use.LATE)
    retail.include('/'+original.FIFO, original.FIFO if overlay else ROOT+FIFO_SCRIPT, executable=True)
    if networks and wireless:
        for path in original.WLAN_INPUTS:
            retail.include('/'+path, executable=path == 'usr/bin/eapd')
    for path in original.NETWORK_INPUTS if networks else ICD_INPUTS if wireless else ():
        retail.include('/'+path, executable=path.startswith('usr/sbin/'))
    if hal:
        for path in audio.JOBS | audio.DAEMONS:
            retail.include('/'+path, executable=path.startswith('usr/'))
        retail.include(audio.MAINLOOP_SOURCE[0], audio.MAINLOOP, executable=True)
    for path in original.HAL_INPUTS if hal else ():
        retail.include('/'+path, executable=path.startswith('usr/sbin/') or path.endswith('.so'))
    for path in original.CELL_INPUTS if hal else ():
        retail.include('/'+path, executable=path.startswith(('usr/bin/', 'usr/lib/')))
    for path in original.FIFO_INPUTS:
        retail.include('/'+path)
    for path, (source, _) in (original.EXECUTABLES if overlay else EXECUTABLES).items():
        retail.include('/'+source, path, executable=True)
    # Startup audio already selects the player, wave and welcome inputs.
    for path in original.INPUTS | original.SYSTEM_INPUTS | original.DESKTOP_INPUTS | original.SHELL_INPUTS | original.POLICY_INPUTS | original.OHM_INPUTS:
        if path in ('etc/init/'+name+'.conf' for name in (PLAYER, *SIGNALS[:2])):
            continue
        if path != 'etc/init/xsession/dbus.conf':  # Already selected by xsession.
            retail.include('/'+path, executable=path == original.OHM_PLUGIN)


def session_activation(meta):
    """Retained images with the old two manual launchers have neither job."""
    entries = meta.get('entries', {})
    if 'pr13_overlay' in meta:
        from pr13_layer import BOARD_DIR
        compact = meta['pr13_overlay'].get('boot_files') == 1
        require(meta.get('pr13_setup') == 'configured' and
                all((path in entries) != compact for path in original.TRACKER_STOP_INPUTS) and
                f'{BOARD_DIR}/etc/init/xsession/dbus.conf' in entries and
                not any(path.startswith(ROOT) for path in entries), 'wrong OverlayFS session activation')
        return True
    present = STARTUP_CONF in entries
    components = (*original.TRACKER_STOP_INPUTS, ROOT+original.TRACKER_STOP+'.conf',
                  ROOT+original.TRACKER_STOP+'.sh', ROOT+TRACKER_RESULT+'.conf')
    require(all((path in entries) == present for path in components) and
            (not present or meta.get('pr13_setup') in SETUP_MODES), 'unexpected Tracker stop profile')
    return present


def tracker_jobs(result, job, scripts):
    name = original.TRACKER_STOP
    command = 'exec /usr/bin/tracker-control -t > /dev/null\n'
    original_command = command.replace('exec ', 'exec /usr/bin/aegis-exec -s -u user ')
    data = job(name)
    require(data.endswith('start on stopped xsession\n\nconsole output\ntask\n\n'+original_command)
            and sha(data.encode()) == original.TRACKER_STOP_INPUTS[original.PREFIX+name+'.conf'],
            'wrong original Tracker stop task')
    # The same UID-1000 bridge as other session scripts. Only a separate
    # stopped listener receives RESULT from PR1.3. Keep duplicate events.
    result[name] = data.removesuffix(original_command)+'exec /init --launch\n'
    scripts[ROOT+name+'.sh'] = command.encode()
    result[TRACKER_RESULT] = (COMMON+'start on stopped '+name+'\ntask\n'
                              'script\n  echo "$RESULT" >> /run/tracker-result\nend script\n')


def system_jobs(result, job, ohm, setup=None, *, publication=None):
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
        '      echo "export DBUS_SESSION_BUS_ADDRESS=$address" > /tmp/session_bus_address.user\n'+
        ('      '+publication+'\n'
         '      printf "%s %s" "$UPSTART_JOB" "$pid" >> /run/session-published\n' if publication else '')+
        '      exit 0\n    fi\n    /bin/busybox sleep 1\n  done\n  exit 1\nend script\n'
        'post-stop exec /bin/busybox rm -f /tmp/session_bus_address.user /tmp/dbus-info-address /tmp/dbus-info-pid\n')
    result['group-dbus'] = (COMMON+'start on runlevel [25]\nstop on core_shutdown\n'
                            'post-start script\n  start dbus\n  start gconfd\nend script\n')
    result['xsession'] = COMMON+'start on fajita-session-requested\nstop on core_shutdown\n'
    result['xsession/group-desktop'] = (COMMON+'start on started xsession\nstop on stopping xsession\n'
                                        'post-start exec /sbin/start xsession/dbus\n')
    result['group-dsme'] = (COMMON+'start on runlevel [2345] and fajita-mode-ready\nstop on dsme_shutdown\n'
                            'post-start exec /sbin/start dsme\n')
    if ohm:
        lines = list(original.lines(job('ohmd')))
        lifecycle = [line for line in lines if line.startswith(('stop on ', 'respawn', 'oom '))]
        require(lifecycle == ['stop on stopping dbus', 'respawn', 'respawn limit 3 300', 'oom -10']
                and 'export TZ=twilightzone' in lines and 'exec /usr/sbin/ohmd --no-daemon' in lines,
                'changed OHM lifecycle or normal command')
        order = [line for line in original.lines(job('group-mce'))
                 if line in ('start mce', 'start ohmd', 'start sensord')]
        require(order == ['start mce', 'start ohmd', 'start sensord'], 'changed OHM dependencies')
        result['ohmd'] = COMMON+'\n'.join(lifecycle)+'\nexec /init /usr/sbin/ohmd\n'
    else:
        order = ['start mce', 'start sensord']
    if setup:
        require(job('group-mce').index('start sysconfig-late') < job('group-mce').index('start mce'),
                'wrong boot ID initialization order')
        order.insert(0, 'start '+boot.LATE)
    result['group-mce'] = (COMMON+DEVICE_TRIGGER+
                           'post-start script\n  '+'\n  '.join(order)+'\nend script\n')
    for name in (LOAD, NETWORK):
        result[name] = result[name].replace('start on started xsession', 'start on fajita-home-started')


def shell_jobs(result, job, haptics, policy, setup):
    """Follow group-desktop's normal user path without starting private N9 power jobs."""
    programs = {name: SHELL[name] for name in (THEME, APP_LAUNCHER, SYSUI)} | ANIMATION
    if policy:
        programs.update({name: POLICY[name] for name in (TIMED, CONTEXT, KEYS)})
        require('exec /usr/sbin/pcfd -c /etc/pcfd.conf' in job(CONTEXT) and
                'exec /usr/sbin/qmkeyd2' in job(KEYS) and 'exec $DAEMON $TIMED_OPTS' in job(TIMED),
                'unexpected policy job arguments')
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
    if policy:
        # The RAM tree prepares the cache and its private aegis directory before login.
        result[TIMED] += ('pre-start script\n  test -x /usr/bin/timed\n'
                          '  test -d /var/cache/timed/aegis\nend script\n')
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
            (SIGNALS[2], 'BASE_BOOT_DONE' if setup else 'GROUP_DESKTOP_DONE', APP_LAUNCHER, '-SIGUSR1')):
        if setup and name == SIGNALS[2]:
            require('start on '+trigger in original.lines(job(name)), 'wrong launcher boot mode')
        require('kill '+signal in job(name) and 'stop on stopping xsession' in job(name),
                'changed session signal '+name)
        # Resolve the exact main process from retail initctl, never pgrep by name.
        result[name] = (COMMON+('start on '+trigger+'\n' if trigger else '')+
                        'stop on stopping xsession\npost-start script\n'
                        '  set -- $(/sbin/initctl status '+target+')\n'
                        '  test "$2" = "start/running,"\n  test "$3" = process\n'
                        '  exec /init --signal "$4"\nend script\n')
        if setup and name == SIGNALS[2]:
            result[name] = result[name].replace(
                'exec /init --signal "$4"', 'read now rest < /proc/uptime\n'
                '  echo "$now $4 $UPSTART_EVENTS" >> /run/launcher-normal\n  exec /init --signal "$4"')


def fifo_jobs(result, job):
    # The board pre-creates the pipe with group write access. Keep the
    # reader's command, parent and restart policy, omit chmod a+w.
    lines = list(original.lines(job(FIFO)))
    lifecycle = ['stop on stopping xsession', 'respawn', 'respawn limit 3 300', 'oom -3']
    command = 'exec /'+original.FIFO
    require([line for line in lines if line in lifecycle] == lifecycle and command in lines and
            'start on VIDEO_END' in original.lines(job('xsession/ui-startup/start-celluid')),
            'changed retail FIFO lifecycle')
    result[FIFO] = COMMON+'\n'.join([*lifecycle, command, ''])
    # Record the two live Upstart PIDs before the board stops the movie.
    result[VIDEO_END] = (COMMON+'start on VIDEO_END\nstop on stopping xsession\npost-start script\n'
                         '  initctl status '+FIFO+' > /run/up-video\n'
                         '  initctl status '+PLAYER+' >> /run/up-video\nend script\n')


def csd_script(data, *, modem=False):
    # Keep the original defaults, variant lookup, plugin discovery and -z
    # command. Upstart owns OOM adjustment. A stale PID must never trigger
    # an N9 baseband reset on the 6T, even after a service failure.
    require(sha(data) == original.HAL_INPUTS['usr/lib/csd/csd.sh'], 'changed CSD launcher')
    start, reset, tail = data.partition(b'    if [ -e $PIDFILE ]')
    crash, pid, tail = tail.partition(b'    PID=$$')
    prepare, oom, tail = tail.partition(b'    if [ -n "$OOM_ADJUST" ]')
    adjust, console, launch = tail.partition(b'    test "$CONSOLE"')
    require(reset and pid and oom and console and b'cmt-reset' in crash and b'/oom_adj' in adjust and
            b'for PLUGIN in $PLUGINDIR/' in start and b'$DAEMON -z' in launch, 'unexpected CSD script')
    if modem:
        command = b'    exec ${NICE:'
        require(launch.count(command) == 1, 'unexpected CSD exec')
        launch = launch.replace(command, b'    export LD_PRELOAD=/usr/lib/libfajita-uim.so\n'+command)
    return start+pid+prepare+console+launch


PULSE_COMMAND = ('exec /usr/bin/pulseaudio --system -n -F /etc/pulse/fajita.pa -p /lib '
                 '--daemonize=no --use-pid-file=no --high-priority=no --realtime=no '
                 '--disallow-module-loading=yes --disallow-exit=yes --log-target=stderr')
OVERLAY_PULSE_COMMAND = PULSE_COMMAND.replace(' -p /lib ', ' -p /usr/lib/pulse-0.9.19/modules ')


def audio_jobs(result, job):
    # Keep the original restart limits. The N9 pre-start script, Aegis,
    # global reboot and SIM identity lookup have no role on this adapter.
    pulse = list(original.lines(job(audio.PULSE)))
    tone = list(original.lines(job(audio.TONE)))
    life = ('start on ', 'stop on ', 'respawn', 'nice ', 'oom ')
    server = [s for s in pulse if s.startswith(life)]
    generator = [s for s in tone if s.startswith(life)]
    require(server == ['stop on core_shutdown', 'respawn', 'respawn limit 3 300', 'oom -2'] and
            any(s.startswith('exec /usr/bin/pulseaudio --system ') for s in pulse) and
            generator == ['start on cellmo-sim-ready', 'stop on stopping xsession or cellmo-sim-ready',
                          'nice 5', 'respawn', 'respawn limit 3 300', 'oom -1'] and
            'exec /usr/bin/tonegend $signal_option -b 100 -r 20 > /dev/null' in tone, 'changed sound jobs')
    result[audio.PULSE] = COMMON+'\n'.join(server)+'\n'+PULSE_COMMAND+'\n'
    result[audio.TONE] = COMMON+'\n'.join(generator)+'\nexec /init /usr/bin/tonegend\n'


def hal_jobs(result, job, sound):
    lines = list(original.lines(job('group-hal')))
    starts = (['start pulseaudio'] if sound else []) + ['start csd', 'start sscd']
    require('start on started stserver-normal' in lines and 'stop on core_shutdown' in lines and
            [line for line in lines if line in starts] == starts,
            'changed HAL group')
    # Both original groups follow the same stserver-normal event.
    result['group-hal'] = (COMMON+DEVICE_TRIGGER+
                           'post-start script\n  '+'\n  '.join(starts)+'\nend script\n')
    if sound:
        audio_jobs(result, job)
    for name in ('csd', 'sscd'):
        source = list(original.lines(job(name)))
        lifecycle = [line for line in source if line.startswith(
            ('stop on ', 'respawn', 'normal exit ', 'expect ', 'oom '))]
        require('stop on core_shutdown' in lifecycle and ('expect stop' in lifecycle) == (name == 'csd')
                and ('exec $CSD start' if name == 'csd' else 'exec /usr/sbin/sscd --no-info $SSC_OPTIONS') in source,
                'changed HAL service '+name)
        result[name] = COMMON+'\n'.join([*lifecycle, 'exec /init '+HAL_JOBS[name][1], ''])
    # Map the csd account to the offline service uid. Keep the PID file in RAM.
    result['csd'] += ('pre-start script\n  /bin/busybox mkdir -p -m 0750 /var/run/csd\n'
                      '  /bin/busybox chown 1000:1000 /var/run/csd\nend script\n'
                      'pre-stop exec /bin/busybox rm -f /var/run/csd/pid\n')


def wlan_job(job):
    # The N9 desktop starts wlancond after wl1271 calibration. The 6T
    # equivalent is asynchronous and may arrive after login on resident.
    lines = list(original.lines(job(WLAN)))
    life = [s for s in lines if s.startswith(('stop on ', 'nice ', 'respawn', 'oom '))]
    program = WLAN_JOBS[WLAN][1]
    require(life == ['stop on stopping xsession', 'nice 5', 'respawn', 'respawn limit 3 300', 'oom -2']
            and 'exec '+program in lines and not any(s.startswith('start on ') for s in lines),
            'changed WLAN job')
    return (COMMON+'start on fajita-wlan-requested and fajita-wlan-ready\n'+'\n'.join(life)+
            '\nexec /init '+program+'\n')


def network_jobs(result, job, *, bluetooth=False, wireless=False, wlan=False):
    """Keep the unmodified group as the sole source of NETWORKS_STARTED."""
    group = job(NETWORK_GROUP)
    require(sha(group.encode()) == original.NETWORK_INPUTS[original.PREFIX+NETWORK_GROUP+'.conf'],
            'changed network start order or event')
    result[NETWORK_GROUP] = group
    for name, (_, program) in NETWORK_JOBS.items():
        if wireless and not bluetooth and name == BLUETOOTH:
            continue
        lines = list(original.lines(job(name)))
        life = [s for s in lines if s.startswith(('stop on ', 'nice ', 'respawn', 'oom '))]
        limit = '3 300' if name == BLUETOOTH else '10 100'
        command = 'exec '+program+(' -n' if name == BLUETOOTH else ' -l2')
        require(life == ['stop on stopping xsession', 'nice 5', 'respawn', 'respawn limit '+limit, 'oom -1']
                and command in lines and not any(s.startswith('start on ') for s in lines),
                'changed network job '+name)
        # Replace Aegis and the N9 IDLETIMER module hooks. The live
        # ICD keeps its data interfaces. Offline ICD runs in isolation.
        result[name] = COMMON+'\n'.join(life)+'\nexec /init '+program+'\n'
    if bluetooth:
        result[BLUETOOTH] += 'pre-start exec /init --configure-bt\n'
    result[ICD] += ('pre-start script\n  : > /var/run/icd2.pid\n'
                    '  /bin/busybox chown 1000:1000 /var/run/icd2.pid\nend script\n')
    if wlan:
        result[WLAN] = wlan_job(job)
    elif wireless:
        # The isolated station diagnostic retains its explicit owner barrier.
        # Also reproduce the jobs of archived combined images on verification.
        result[ICD] = result[ICD].replace('end script\n', '  exec /init --wait-icd\nend script\n')
    # Observe this event separately from daemon readiness. The retail
    # script intentionally continues even if either start command fails.
    result[NETWORK_EVENT] = (COMMON+'start on NETWORKS_STARTED\nstop on stopping xsession\n'
                             'post-start script\n  read now rest < /proc/uptime\n'
                             '  echo "$now $UPSTART_EVENTS" > /run/networks-started\n'
                             '  exec /init --networks > /run/network-owners\nend script\n')



# Unlike a desktop replay, real first use can remain in the wizard indefinitely.
SETUP_EVENTS = {'fajita-setup-done': 'MSTARTUP_DONE', 'fajita-apps-started': 'NETWORK_APPS_STARTED'}
SETUP_STOPS = {'fajita-result-'+n: 'xsession/'+n for n in
               ('active-syncd', 'messageserver', 'applifed', 'ombengine', 'swipe-tutorial', 'group-ext-apps')}
VKB = 'fajita-update-vkb'
ACCEPTED = 'var/mstartup/settings_accepted_by_user'
WIZARD_STOP = 'fajita-wizard-stopped'
PRESTART = 'etc/prestart/nokia.conf'
PRESTART_RAM = 'etc/board-prestart.conf'
BROWSER = 'usr/share/dbus-1/services/com.nokia.browser.service'
BROWSER_RAM = 'etc/board-browser.service'
MESSAGING_RAM = 'etc/board-messaging.service'
MISSION_RAM = 'etc/board-mission.service'


def mission_activation(source):
    # Scope the existing Cellular label translation to the retail server
    # regardless of which client first asks the session bus for it.
    from core.pr13.first_use import ACTIVATION, INPUTS
    require(sha(source) == INPUTS[ACTIVATION][2], 'unexpected Mission Control service')
    return source.replace(b'Exec=', b'Exec=/bin/busybox env LD_PRELOAD=/usr/lib/libfajita-call-mc.so ')


def standby_activation(source, program):
    # The retail invoker's delay applies to the next M booster. Use the
    # stock boot delay without keeping the launcher in boot mode.
    command = f'Exec=/usr/bin/invoker --type=m /{program} -prestart'.encode()
    require(source.count(command) == 1, 'unexpected standby command '+program)
    return source.replace(command, command.replace(b'--type=m', b'--type=m --respawn 0'))


def browser_activation(source):
    return standby_activation(source, 'usr/bin/grob')


def messaging_activation(source):
    require(sha(source) == local.INPUTS[local.MESSAGING_SERVICE], 'unexpected Messaging activation')
    return standby_activation(source, local.SERVICES[local.MESSAGING][0])


def messaging_standby(tree, setup):
    # The restored com.nokia.Messaging prestart adds a three-second wait
    # ahead of Fenix. Keep the original service and bind only in the guest.
    require(setup == 'configured' and local.MESSAGING_SERVICE in tree.rows and
            tree.rows[local.MESSAGING_SERVICE].mode == 0o100644, 'wrong Messaging standby input')
    tree.file(MESSAGING_RAM, messaging_activation(tree.resolve(local.MESSAGING_SERVICE)))
    return f'-DPR13_MESSAGING_BIND="/{MESSAGING_RAM}","/{local.MESSAGING_SERVICE}"'


def standby_entries(source):
    # In this isolated session the camera service maps a foreground
    # viewfinder on -prestart, covering the first user-requested application.
    line = b'    <application name="camera-ui" service="com.nokia.maemo.CameraService" priority="4"/>\n'
    require(source.count(line) == 1, 'unexpected camera prestart definition')
    return source.replace(line, b'')


# Select the diagnostic observation point. The guest jobs themselves use
# the original checks and events, independently of the chosen RAM inputs.
SETUP_HANDOFF = {'fresh': '/run/start-suw', 'cherry': '/run/start-cherry',
                 'tutorial': '/run/CHERRYUI_DONE', 'configured': '/run/up-signal-10'}
SETUP_MODES = tuple(SETUP_HANDOFF)
CHERRY_FINISHED = b'999/0/1/3\n'
CHERRY_STOP = 'fajita-cherry-stopped'
BOOT_APPLETS = ('bin/dd', 'usr/bin/md5sum')
INIT_SIGNAL = 'fajita-init-signal'
STARTUP_MONITOR = 'fajita-startup-signals'
STARTUP_CONF = ROOT+STARTUP_MONITOR+'.conf'
BOOT_EVENTS = {
    'fajita-load-done': 'LOAD_LAUNCHER_DONE',
    'fajita-operator-done': 'OPERATOR_STARTUP_DONE',
    'fajita-dialogs-ready': 'CONNDLGS_READY',
    'fajita-cherry-done': 'CHERRYUI_DONE',
    'fajita-tutorial-done': 'SWIPE_TUTORIAL_DONE',
    'fajita-desktop-visible': 'DESKTOP_VISIBLE',
    'fajita-base-done': 'BASE_BOOT_DONE',
    'fajita-ext-apps': 'EXT_APPS_STARTED',
    'fajita-init-done': 'INIT_DONE',
}


def load_queue(data, sound):
    requested = list(SERVICES)[1:-1] + ([audio.TONE] if sound else [])
    selected = [n for n in original.load_order(data) if n in requested]
    require(selected == requested, 'changed projected launcher order')
    return ' '.join(n.split('/')[1] for n in selected)


def completion_jobs(result, job, scripts, level, *, startup_signals=True):
    """Keep PR1.3 event producers and joins inside the Upstart namespace."""
    load = job(LOAD)
    require('LOAD_LAUNCHER_DONE' in load and 'start on GROUP_DESKTOP_DONE' in load, 'wrong load launcher')
    # Use the same projected queue as the other RAM replays. Keep the
    # emergency check and the original runlevel and completion body.
    begin = load.index('  /'+original.LAUNCHER)
    end = load.index('  RUNLEVEL=', begin)
    queue = load_queue(load, audio.TONE in result)
    result[LOAD] = level+load[:begin]+'  /'+original.LAUNCHER+' 0 1 xsession '+queue+'\n'+load[end:]

    require('start on NETWORK_APPS_STARTED' in job(boot.START_OPERATOR) and
            'start '+boot.OPERATOR in original.lines(job(boot.START_OPERATOR)), 'wrong operator trigger')
    operator = job(boot.OPERATOR)
    require('if [ -x /'+boot.OPERATOR_PROGRAM+' ]; then' in operator and
            'initctl emit --no-wait OPERATOR_STARTUP_DONE' in operator, 'changed operator job')
    # This PR1.3 edition ships the job but no optional executable.
    result[boot.START_OPERATOR] = level+job(boot.START_OPERATOR)
    result[boot.OPERATOR] = operator
    for name, event in BOOT_EVENTS.items():
        result[name] = (COMMON+'start on '+event+'\nstop on stopping xsession\n'
                        'post-start script\n  read now rest < /proc/uptime\n'
                        '  echo "$now $UPSTART_EVENTS" >> /run/'+event+'\nend script\n')

    cherry = job(boot.CHERRY)
    require('"/usr/bin/cherry-checker"' in cherry and '"exec /usr/bin/cherry $PAR1"' in cherry and
            'initctl emit --no-wait CHERRYUI_DONE' in cherry, 'changed Cherry startup')
    result[boot.CHERRY] = (COMMON+'stop on stopping xsession\nnice -2\npre-start script\n'
                           '  /bin/busybox mkdir -p /var/lib/cherry\n'
                           '  /bin/busybox chown 1000:1000 /var/lib/cherry\n'
                           '  exec /init --checker > /run/cherry-check\nend script\n'
                           'script\n  answer=$(/bin/busybox cat /run/cherry-check)\n'
                           '  if [ "$answer" = yes ]; then\n    touch /var/run/cherry-started\n'
                           '    exec /init --launch\n  fi\n  /bin/busybox rm -f /var/run/cherry-started\n'
                           '  test "$answer" = no\nend script\n')
    # The stock cherry wrapper only invokes ovi-startup as user via Aegis.
    scripts[ROOT+boot.CHERRY+'.sh'] = b'exec /usr/bin/ovi-startup "$PAR1"\n'
    guard = 'if  [ -f /var/run/cherry-started ]; then'
    post = cherry[cherry.index('post-stop script'):]
    require(post.count(guard) == 1, 'unexpected Cherry post-stop')
    post = post.replace(guard, 'if [ -f /var/run/cherry-started ] && [ "$RESULT" = ok ] && '
                        '[ -s /run/start-cherry ] && [ -s /var/lib/cherry/state ]; then')
    result[CHERRY_STOP] = (COMMON+'start on stopped '+boot.CHERRY+'\ntask\n'+
                           post.replace('post-stop script', 'script', 1).replace('rm -f ', '/bin/busybox rm -f '))

    start = job(boot.START_CHERRY)
    absent = 'if [ ! -f /var/run/cherry-started ]; then'
    require('start on OPERATOR_STARTUP_DONE and CONNDLGS_READY' in original.lines(start) and
            start.count(absent) == 1, 'wrong Cherry launch conditions')
    result[boot.START_CHERRY] = (level+start[:start.index('for i in 1 2 3; do')].replace(
        absent, absent+'\n        test "$(/bin/busybox cat /run/cherry-check)" = no || exit 1')+
        'exec /init --launch > /run/start-cherry\nend script\n')
    scripts[ROOT+boot.START_CHERRY+'.sh'] = launch_script(start, 'cherry')

    tutorial = job(boot.TUTORIAL)
    exec_line = 'exec /usr/bin/aegis-exec -s -u user -l "exec /usr/bin/swipe-tutorial"'
    require('start on CHERRYUI_DONE' in original.lines(tutorial) and tutorial.count(exec_line) == 1 and
            'initctl emit --no-wait SWIPE_TUTORIAL_DONE' in tutorial, 'changed tutorial job')
    result[boot.TUTORIAL] = tutorial.replace(exec_line, 'exec /init --launch')
    scripts[ROOT+boot.TUTORIAL+'.sh'] = b'exec /usr/bin/swipe-tutorial\n'

    desktop = job(boot.START_DESKTOP)
    require('start on SWIPE_TUTORIAL_DONE' in original.lines(desktop) and
            'initctl emit --no-wait DESKTOP_VISIBLE' in desktop and 'signal.desktop_visible' in desktop,
            'wrong desktop completion')
    scripts[ROOT+boot.START_DESKTOP+'.sh'] = launch_script(desktop, 'meegotouchhome')
    # Require success before the job may publish the original markers.
    tail = desktop.index('echo "`cat /proc/uptime` DESKTOP_VISIBLE')
    # An exec in pre-start keeps the user launcher a direct child of
    # Upstart. Retain the original job's post-start for its publications.
    prefix = desktop[:desktop.index('for i in 1 2 3; do')]
    result[boot.START_DESKTOP] = (level+prefix.replace('post-start script', 'pre-start script')+
                                  'exec /init --launch > /run/start-desktop\nend script\n\n'
                                  'post-start script\n    test -s /run/start-desktop || exit 1\n    '+desktop[tail:])
    result[boot.BASE] = job(boot.BASE)
    require('start on LOAD_LAUNCHER_DONE and DESKTOP_VISIBLE and NETWORK_APPS_STARTED'
            in original.lines(result[boot.BASE]) and 'signal.base_boot_done' in result[boot.BASE] and
            'initctl emit --no-wait BASE_BOOT_DONE' in result[boot.BASE], 'wrong base boot join')

    # PID 1 already provides the devices, writable RAM and startup FIFO.
    # Take the counter and per-boot ID producers from their original jobs.
    early = job(boot.EARLY)
    late = job(boot.LATE)
    result[boot.EARLY] = early[:early.index('   /etc/init.d/rcS')]+early[early.index('   # Maintain bootcount'):]
    result[boot.LATE] = ('stop on core_shutdown\n'+late[:late.index('    if [ ! -d /dev/pts')]+
                         late[late.index('    # create unique boot id'):])

    # Even when the retail apps directory is empty the loader must run.
    # post-stop emits EXT_APPS_STARTED on failure too. Observe RESULT separately.
    result[boot.EXT_APPS] = level+job(boot.EXT_APPS)
    final = job(boot.INIT_DONE)
    # End the log at the INIT_DONE record. The release queries and N9
    # pmconfig governor write between it and the counter are board-specific.
    result[boot.INIT_DONE] = level+final[:final.index('  echo "----')]+final[final.index('  # Maintain bootcount'):]
    if startup_signals:
        # "starting" and expect stop hold the session bus until AddMatch
        # succeeds. No session connection, polling delay or fallback sender.
        result[STARTUP_MONITOR] = (COMMON+'start on starting xsession/dbus\nstop on stopping xsession\n'
                                   'expect stop\nscript\n  exec /init --launch > /run/startup-signals\nend script\n')
        scripts[ROOT+STARTUP_MONITOR+'.sh'] = b'exec /bin/bus-check startup-signals\n'
    else:
        # Reconstruct retained images with the old INIT_DONE-only observer.
        result[INIT_SIGNAL] = (COMMON+'start on BASE_BOOT_DONE\nstop on stopping xsession\ntask\n'
                               'script\n  exec /init --launch > /run/init-signal\nend script\n')
        scripts[ROOT+INIT_SIGNAL+'.sh'] = b'exec /bin/bus-check init-signal\n'


def first_use_jobs(result, job, scripts, setup):
    from core.pr13.first_use import APPLICATIONS, FEED, START, WIZARD
    # The private PID namespace receives a real runlevel 2 event but does
    # not run utmp. Pass its level to PR1.3 runlevel's environment interface.
    level = 'env RUNLEVEL=2\nenv PREVLEVEL=N\n'
    group = job(NETWORK)
    require([s for s in original.lines(group) if s.startswith('start xsession/')] ==
            ['start '+name+(' PAR1=0' if name.endswith('/messageserver') else '')+' || true'
             for name in APPLICATIONS], 'wrong network application order')
    result[NETWORK] = level+group
    for name, event in SETUP_EVENTS.items():
        result[name] = (COMMON+'start on '+event+'\nstop on stopping xsession\n'
                        'post-start script\n  read now rest < /proc/uptime\n'
                        '  echo "$now $UPSTART_EVENTS" >> /run/'+event+'\nend script\n')
    for name, target in SETUP_STOPS.items():
        result[name] = (COMMON+'start on stopped '+target+'\ntask\nscript\n'
                        '  echo "$RESULT $EXIT_STATUS $EXIT_SIGNAL" >> /run/'+name+'\nend script\n')
    source = job(WIZARD)
    start = job(START)
    require('touch /var/run/suw-started' in source and 'start on NETWORKS_STARTED' in start and
            'initctl emit --no-wait MSTARTUP_DONE' in source and 'initctl emit --no-wait MSTARTUP_DONE' in start,
            'wrong first-use decision or completion')
    # Aegis is unavailable. Run the real checker as user before testing its
    # output in the stock root job. Keep the two original completion paths.
    prepare = ('pre-start script\n  /bin/busybox mkdir -p /var/mstartup\n'
               '  /bin/busybox chown 1000:1000 /var/mstartup\n'
               '  /bin/busybox rm -f /var/mstartup/restart_xsession\n'
               '  exec /init --checker > /run/suw-check\nend script\n')
    post = source[source.index('post-stop script'):].replace(
        '/usr/bin/aegis-exec -s -u user -l "exec /usr/bin/update-vkb-config"', 'start '+VKB
    ).replace('rm -f ', '/bin/busybox rm -f ')
    # PR1.3 uses two spaces here. A silent no-op would release the next
    # group when stopping xsession also stops an untouched wizard.
    guard = 'if  [ -f /var/run/suw-started ]; then'
    absent = 'if [ ! -f /var/run/suw-started ]; then'
    require(post.count(guard) == start.count(absent) == 1, 'changed first-use guards')
    post = post.replace(guard, 'if [ -f /var/run/suw-started ] && [ "$RESULT" = ok ] && '
                        '[ -s /run/start-suw ] && [ -f /var/mstartup/settings_accepted_by_user ]; then')
    # PR1.3 exports RESULT to stopped listeners, not the job's own post-stop.
    result[WIZARD_STOP] = (COMMON+'start on stopped '+WIZARD+'\ntask\n'+
                           post.replace('post-stop script', 'script', 1))
    result[VKB] = COMMON+'task\nexec /init --launch\n'
    scripts[ROOT+VKB+'.sh'] = b'exec /usr/bin/update-vkb-config\n'
    result[WIZARD] = (COMMON+'stop on stopping xsession\nnice -2\n'+prepare+
                      'script\n  answer=$(/bin/busybox cat /run/suw-check)\n'
                      '  if [ "$answer" = yes ]; then\n    : > /var/run/suw-started\n'
                      '    exec /init --launch\n  fi\n  /bin/busybox rm -f /var/run/suw-started\n'
                      '  test "$answer" = no\nend script\n')
    scripts[ROOT+WIZARD+'.sh'] = b'exec /usr/bin/mstartup "$PAR1"\n'
    result[START] = (level+start[:start.index('for i in 1 2 3; do')].replace(
        absent, absent+'\n        test "$(/bin/busybox cat /run/suw-check)" = no || exit 1')+
        'exec /init --launch > /run/start-suw\nend script\n')
    scripts[ROOT+START+'.sh'] = launch_script(start, WIZARD)
    for name, program in APPLICATIONS.items():
        stamp = ('  read now rest < /proc/uptime\n'
                 '  echo "$now $$ $UPSTART_JOB_RESPAWNED" >> /run/nw-'+name.split('/')[-1]+'\n')
        if name == FEED:
            cmd = 'exec /init '+program
            result[name] = result[name].replace(cmd, 'script\n'+stamp+'  '+cmd+'\nend script')
            continue
        lines = list(original.lines(job(name)))
        life = [s for s in lines if s.startswith(('start on ', 'stop on ', 'respawn', 'nice ', 'oom ', 'normal exit '))]
        require(any(program in s for s in lines) and 'stop on stopping xsession' in life,
                'unexpected network application '+name)
        command = 'exec '+program
        redirect = ''
        if name == 'xsession/conndlgs':
            command = 'exec /usr/bin/invoker --type=m --wait-term '+program
        if name == 'xsession/active-syncd':
            command = 'test -x '+program+' || exit 0\nexec '+program+' -D --check'
        if name == 'xsession/messageserver':
            # Under the original user's uid the QMF directories need no chown.
            command = ('test "$PAR1" = 0 || PAR1=1\n'
                       'QDIR=/home/user/.qmf\nTDIR=$QDIR/tmp\n'
                       '/bin/busybox mkdir -p "$TDIR" || exit 1\n'
                       '/bin/busybox rm -fr "$TDIR"/*\n'
                       'if /usr/bin/qmftool -q >/dev/null 2>&1; then\n'
                       '  echo "$PAR1 start"\n  MAIL_BOOT_NO_WAIT=$PAR1 exec '+program+' >/dev/null\n'
                       'fi\necho "$PAR1 skip"\nexit 255')
            redirect = ' > /run/qmf-gate'
        if name == 'xsession/active-syncd':
            stamp += ('  /bin/busybox mkdir -p /var/lock\n  : > /var/lock/as-daemon.pid\n'
                      '  /bin/busybox chown 1000:1000 /var/lock/as-daemon.pid\n')
        if name == 'xsession/applifed':
            stamp += ('  for d in /syspart/system/applications/standby /syspart; do\n'
                      '  /bin/busybox mkdir -p "$d"\n'
                      '  limit=memory.limit_in_bytes\n'
                      '  if [ "$d" = /syspart ]; then limit=memory.memsw.limit_in_bytes; fi\n'
                      '  for n in $limit memory.memsw.usage_in_bytes registered; do\n'
                      '    : > "$d/$n"\n    /bin/busybox chown 1000:1000 "$d/$n"\n  done\n'
                      '  if [ ! -p "$d/cgroup.event_control" ]; then\n'
                      '    /bin/busybox mkfifo "$d/cgroup.event_control"\n  fi\n'
                      '  /bin/busybox chown 1000:1000 "$d/cgroup.event_control"\n  done\n'
                      '  : > /var/run/applifed.lock\n'
                      '  /bin/busybox chown 1000:1000 /var/run/applifed.lock\n')
        result[name] = COMMON+'\n'.join(life)+'\nscript\n'+stamp+'  exec /init --launch'+redirect+'\nend script\n'
        scripts[ROOT+name+'.sh'] = (command+'\n').encode()


def cell_jobs(result, job):
    """Project the user-mode prestarts and the two stock session calls."""
    welcome = 'start on CELLUI_READY and ohm-running and GROUP_DESKTOP_DONE'
    require(welcome in original.lines(job(SIGNALS[1])), 'wrong welcome dependencies')
    result[SIGNALS[1]] = result[SIGNALS[1]].replace(
        'start on GROUP_DESKTOP_DONE and fajita-welcome-ready', welcome)
    for launcher, (event, name) in LAUNCHES.items():
        source = list(original.lines(job(name)))
        lifecycle = ['stop on stopping xsession', 'respawn', 'respawn limit 3 300', 'nice -2', 'oom -2']
        program = CELL_JOBS[name][1]
        args = ' -remote-theme' if name == DEVLOCK else ''
        require([line for line in source if line in lifecycle] == lifecycle and
                'test $UPSTART_JOB_RESPAWNED -eq 1 && PAR1=""' in source and
                f'exec /usr/bin/aegis-exec -s -u user -l "exec {program}{args} $PAR1"' in source,
                'unexpected prestart '+name)
        result[name] = COMMON+'\n'.join([*lifecycle, 'exec /init '+program, ''])
        launch = list(original.lines(job(launcher)))
        require(all(line in launch for line in ('start on '+event, lifecycle[0],
                'if [ ! $RUNLEVEL -eq 2 ] ; then', 'for i in 1 2 3; do', 'sleep 5')),
                'unexpected launch '+launcher)
        # The PID namespace already receives the real runlevel event. No utmp
        # or Aegis in this RAM session. The child drops to user before sh.
        result[launcher] = (COMMON+'start on '+event+' and runlevel RUNLEVEL=2\n'+lifecycle[0]+
                            '\npost-start script\n  exec /init --launch > /run/'+launcher.split('/')[-1]+
                            '\nend script\n')
    # Passive receipt. The group subscribes independently to the same event.
    result[LOCK_DONE] = (COMMON+'start on DEVICE_LOCK_DONE\nstop on stopping xsession\n'
                         'post-start script\n  read now rest < /proc/uptime\n'
                         '  echo "$now" > /run/device-lock-done\nend script\n')


def launch_script(source, target):
    dest = 'com.nokia.'+target.split('/')[-1]
    command = ('dbus-send --session --print-reply --reply-timeout=10000 --dest='+dest+
               ' --type="method_call" /org/maemo/m com.nokia.MApplicationIf.launch')
    require('/usr/bin/aegis-exec -s -u user -l "'+command.replace('"', r'\"')+'" || failed=1'
            in original.lines(source), 'unexpected D-Bus launch '+target)
    # Preserve the retail retries. Exhaustion fails the job instead of
    # force-starting an unobserved replacement without -prestart.
    return ('for i in 1 2 3; do\n  read start rest < /proc/uptime\n'
            '  if /usr/bin/'+command+' >/dev/null; then\n'
            '    read end rest < /proc/uptime\n    echo "$start $end $i"\n    exit 0\n  fi\n'
            '  test "$i" -eq 3 || /bin/busybox sleep 5\ndone\nexit 1\n').encode()


def desktop_jobs(result, job, *, shell=False, haptics=False, policy=False, fifo=False, cell=False, setup=None,
                 publication=None):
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
        command = 'exec /init '+program+'\n'
        if policy and name == 'xsession/mcompositor':
            # Preserve the N9 respawn branch and its non-blocking event. The
            # shell execs the adapter so the marker names the actual main PID.
            condition = 'if [ $UPSTART_JOB_RESPAWNED -eq 1 ]; then'
            emit = 'initctl emit --no-wait mcompositor-restarted'
            require(condition in source and emit in ' '.join(source.split()), 'missing compositor restart')
            command = ('script\n  '+condition+'\n    '+emit+'\n    echo "$$" > /run/wm-restarted\n'
                       '  fi\n  '+command+'end script\n')
        if policy and name == 'xsession/meego-im-uiserver':
            trigger = 'start on mcompositor-restarted'
            require(trigger in source and 'stop on stopping xsession/mcompositor' in lifecycle,
                    'missing keyboard dependency')
            lifecycle.insert(0, trigger)
        result[name] = COMMON+'\n'.join(lifecycle)+'\n'+command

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
                          'stop on stopping xomap\n')
    if publication:
        # The board emits fajita-desktop-ready asynchronously. Original
        # initctl can wait here while the board hands off graphics channels.
        result['xsession'] += ('post-start script\n  '+'\n  '.join(publication)+'\n'
                               '  printf "%s %s" "$UPSTART_JOB" "$RUNLEVEL" >> /run/runlevel-published\nend script\n')
    else:
        result['xsession'] += 'post-start exec /sbin/initctl emit --no-wait XSESSION_DEFAULT_STARTING\n'

    # Retain the N9 job order, normal (non-first-use) waits and two real
    # desktop events. The adapter hands over each channel at device readiness.
    group = list(original.lines(job('xsession/group-desktop')))
    commands = ['start on XSESSION_DEFAULT_STARTING', 'stop on stopping xsession']
    if shell:
        shell_jobs(result, job, haptics, policy, setup)
        commands.append('start --no-wait xsession/mprogressindicator || true')
        if fifo:
            fifo_jobs(result, job)
            commands.append('start --no-wait '+FIFO)
        if policy:
            commands.append('start xsession/timed || true')
        commands.append('start xsession/mthemedaemon || true')
        if policy:
            commands.append('start xsession/policy-cfd || true')
        commands.append('start xsession/applauncherd PAR1=--boot-mode || true')
    commands += ['start xsession/mcompositor || true', 'sleep 1']
    if shell:
        commands.append('start xsession/sysuid || true')
        if policy:
            commands.append('start xsession/qmkeyd || true')
        if cell:
            cell_jobs(result, job)
            commands.append('start '+DEVLOCK+' PAR1=-prestart || true')
    commands.append('sleep 1')
    if shell:
        commands.append('start xsession/mpi-animation || true')
    if setup:
        commands.append('start --no-wait xsession/mstartup PAR1=-prestart || true')
        commands.append('start --no-wait '+boot.CHERRY+' PAR1=-prestart || true')
    commands += ['start xsession/meego-im-uiserver || true', 'start xsession/mthome PAR1=-prestart || true',
                 'sleep 3', 'initctl emit --no-wait DESKTOP_READY']
    if cell:
        commands.append('start '+CELL+' PAR1=-prestart || true')
    commands.append('sleep 1')
    if haptics:
        commands.extend('start '+name+' || true' for name in FEEDBACK)
    if WLAN in result:
        commands.append('start '+WLAN+' || true')
    commands.append('sleep 1')
    if setup:
        commands += ['if [ -f /var/run/first-boot ]; then', f'sleep {boot.FIRST_BOOT_WAIT}',
                     'else', f'sleep {boot.DESKTOP_WAIT}', 'fi']
    else:
        commands.append('sleep 1')
    commands.append('initctl emit --no-wait GROUP_DESKTOP_DONE')
    pos = 0
    for line in commands:
        pos = group.index(line, pos)+1
    script = []
    for command in commands[2:]:
        command = command.removesuffix(' || true')
        if command.startswith('sleep '):
            command = '/bin/busybox '+command
        if command == 'start '+WLAN:
            script.append('  initctl emit --no-wait fajita-wlan-requested')
            continue
        script.append('  '+command)
        if command.startswith('initctl emit '):
            script.append('  echo 1 > /run/'+command.split()[-1])
    result['xsession/group-desktop'] = COMMON+'\n'.join(
        commands[:2]+['post-start script', *script, 'end script', ''])
    require('start on GROUP_DESKTOP_DONE' in job(LOAD), 'unexpected retail load trigger')
    for name in (LOAD, NETWORK):
        result[name] = result[name].replace('start on fajita-home-started', 'start on GROUP_DESKTOP_DONE')


def projection(tree, *, system=False, desktop=False, shell=False, haptics=False, policy=False, ohm=False, fifo=False, cell=False, wireless=False, hal=False, modem=False, networks=False, bluetooth=False, setup=None, startup_signals=True):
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
    sound = hal and 'etc/init/pulseaudio.conf' in tree.rows
    sequence = load_queue(job(LOAD), sound)
    require('start xsession/feedengine' in job(NETWORK), 'changed offline feed group')
    # This event describes the actual board handoff. No artificial device
    # lock, network, desktop-visible or init-done signals.
    require('start on started xomap and stopped tracker-init' in job('xsession'), 'changed X session')
    result['xsession'] = COMMON+'start on fajita-home-started\nstop on core_shutdown\n'
    trigger = COMMON+'start on started xsession\nstop on stopping xsession\n'
    result[LOAD] = (trigger+'task\nexec /'+original.LAUNCHER+' 0 1 xsession '+
                    sequence+'\n')
    result[NETWORK] = trigger+'post-start exec /sbin/start xsession/feedengine\n'
    bus_signal, runlevel = original.startup_publications(job) if setup and startup_signals else (None, None)
    if system:
        system_jobs(result, job, ohm, setup, publication=bus_signal)
    if hal:
        require(cell, 'HAL group requires Cell UI')
        hal_jobs(result, job, sound)
    live_icd = wireless and hal
    if networks or live_icd:
        require(hal and (not wireless or (networks == bluetooth and
                (not networks or (modem and setup == 'configured')))), 'networks require device lock and HAL')
        network_jobs(result, job, bluetooth=bluetooth, wireless=live_icd,
                     wlan=live_icd and bluetooth and original.WLAN_JOB in tree.rows)
    require(not modem or hal, 'UIM requires the original CSD job')
    require(not cell or fifo, 'Cell UI requires the FIFO')
    require(not fifo or ohm, 'FIFO requires the OHM generation')
    require(not ohm or policy, 'OHM requires the policy jobs')
    require((not shell or desktop) and (not (haptics or policy) or shell), 'wrong shell generation')
    if desktop:
        require(system, 'desktop requires the system service generation')
        desktop_jobs(result, job, shell=shell, haptics=haptics, policy=policy, fifo=fifo, cell=cell, setup=setup,
                     publication=runlevel)
    if wireless and not modem:
        require(fifo and cell == hal, 'wrong live desktop service group')
        # The PR1.3 reader is the only consumer. Let conndlgs use the
        # same FIFO as the startup player, even when it starts much later.
        result[DIALOGS_READY] = (COMMON+'start on CONNDLGS_READY\ntask\n'
                                 'script\n  echo "$UPSTART_EVENTS" > /run/wcn-dialogs-ready\nend script\n')
    if ohm and not cell:
        # Cold boot receives ohm-running from libohm_upstart, independently
        # of the later load-launcher session agent. No board event fallback.
        require('ohm-running' in job(SIGNALS[1]), 'missing welcome dependency on OHM')
        result[SIGNALS[1]] = result[SIGNALS[1]].replace(
            'start on GROUP_DESKTOP_DONE', 'start on ohm-running and GROUP_DESKTOP_DONE')
    mandatory = {line.strip() for line in tree.resolve('etc/init.conf').decode().splitlines()}
    selected = ['mandatorybinary /sbin/initctl', 'mandatorybinary /usr/lib/gconf2/gconfd-2',
                'mandatory /etc/init/xsession/load-launcher.sh']
    if system:
        selected += ['mandatorybinary /sbin/mce', 'mandatorybinary /usr/sbin/sensord']
    if desktop:
        selected += ['mandatorybinary '+program for _, program in GRAPHICS.values()]
    if shell:
        selected += ['mandatorybinary '+SHELL[n][1] for n in (THEME, SYSUI)]
    if policy:
        selected += ['mandatorybinary '+POLICY[n][1] for n in (TIMED, KEYS)]
    if ohm:
        selected.append('mandatorybinary /usr/sbin/ohmd')
    if fifo:
        selected.append('mandatory /'+original.FIFO)
    if hal:
        selected += ['mandatorybinary '+HAL_JOBS[name][1] for name in ('csd', 'sscd')]
    if sound:
        selected.append('mandatorybinary /usr/bin/pulseaudio')
    if WLAN in result:
        selected.append('mandatorybinary '+WLAN_JOBS[WLAN][1])
    if networks:
        selected += ['mandatorybinary '+program for _, program in NETWORK_JOBS.values()]
    elif live_icd:
        selected.append('mandatorybinary '+NETWORK_JOBS[ICD][1])
    scripts = {}
    if cell:
        selected += ['mandatorybinary '+CELL_JOBS[name][1] for name in (CELL, DEVLOCK)]
        scripts = {ROOT+name+'.sh': launch_script(job(name), target)
                   for name, (_, target) in LAUNCHES.items()}
    if hal:
        scripts[ROOT+'csd.sh'] = csd_script(tree.resolve('usr/lib/csd/csd.sh'), modem=modem)
    if setup:
        require(networks and setup in SETUP_MODES, 'wrong first-use profile')
        first_use_jobs(result, job, scripts, setup)
        completion_jobs(result, job, scripts, 'env RUNLEVEL=2\nenv PREVLEVEL=N\n', startup_signals=startup_signals)
        if startup_signals:
            require(original.TRACKER_CONTROL in tree.rows, 'missing Tracker control binary')
            tracker_jobs(result, job, scripts)
        selected += ['mandatorybinary /usr/bin/mstartup-checker', 'mandatorybinary /usr/bin/mstartup']
    selected += ['mandatory /etc/init/'+n+'.conf' for n in result]
    manifest = [line for line in selected if line in mandatory]
    require(len(manifest) == 2*sound + (64 if WLAN in result else 62 if setup else 53 if networks else 51 if live_icd else 50 if hal else 45 if cell else 39 if fifo else 37 if ohm else 35 if policy else 31 if shell else 27 if desktop else 18 if system else 8), 'unexpected mandatory list')
    return scripts | {ROOT+name+'.conf': value.encode() for name, value in result.items()} | {
        'etc/board-init.conf': ('\n'.join(manifest)+'\n').encode()}


def setup_files(setup):
    files = {}
    if setup and setup != 'fresh':
        files[ACCEPTED] = b''
    if setup in ('configured', 'tutorial'):
        files[boot.CHERRY_STATE] = CHERRY_FINISHED
    if setup == 'configured':
        files[boot.TUTORIAL_DONE] = b''
    return files


def install(tree, *, system=True, desktop=False, shell=False, haptics=False, policy=False, ohm=False, fifo=False, cell=False, wireless=False, hal=False, modem=False, networks=False, bluetooth=False, setup=None, overlay=False):
    # Resume points are inputs to the original checks in disposable RAM only.
    if setup:
        tree.directory('var/local')
        if not overlay:
            tree.directory(ROOT+'apps')
        for name in BOOT_APPLETS:
            tree.link(name, '/bin/busybox')
    for name, data in setup_files(setup).items():
        tree.file(name, data, 0o644)
    if overlay:
        # The merged guest has its own /var. Leave retail standby and D-Bus
        # activation files intact and seed only the configured user state.
        from pr13_layer import BOARD_DIR
        require(setup == 'configured' and networks and not (wireless or bluetooth or modem),
                'OverlayFS requires the configured offline desktop')
        for name, data in setup_files(setup).items():
            tree.file(f'{BOARD_DIR}/{name}', data)
    elif setup == 'configured':
        tree.file(PRESTART_RAM, standby_entries(tree.resolve(PRESTART)))
        tree.file(BROWSER_RAM, browser_activation(tree.resolve(BROWSER)))
        if wireless and bluetooth:
            from core.pr13.first_use import ACTIVATION
            tree.file(MISSION_RAM, mission_activation(tree.resolve(ACTIVATION)))
    for alias in ('start', 'stop'):
        tree.link('sbin/'+alias, '/sbin/initctl', relative=True)
    if overlay:
        return
    for path, value in projection(tree, system=system, desktop=desktop, shell=shell, haptics=haptics, policy=policy, ohm=ohm, fifo=fifo, cell=cell, wireless=wireless, hal=hal, modem=modem, networks=networks, bluetooth=bluetooth, setup=setup).items():
        tree.file(path, value)


ONLINE = 'hal-online'
LIVE_MODEM = 'hal-network'
CELLULAR = 'hal-cellular'
NETWORK_MODEM = 'networks-cellular'
BLUETOOTH_MODE = 'networks-bluetooth'
NETWORK_OFFLINE = ('networks', 'networks-graphics', 'networks-recovery')
NETWORK_MODES = (*NETWORK_OFFLINE, NETWORK_MODEM, BLUETOOTH_MODE)
EARLY_CELL = (CELLULAR, NETWORK_MODEM, BLUETOOTH_MODE)
MODEM_MODES = (ONLINE, LIVE_MODEM, *EARLY_CELL)
HAL_MODES = (DAILY, *MODEM_MODES, *NETWORK_OFFLINE, 'hal', 'hal-graphics', 'hal-recovery')
CELL_MODES = ('cell', 'cell-graphics', 'cell-recovery', *HAL_MODES)
FIFO_MODES = ('fifo', 'fifo-graphics', 'fifo-recovery', *CELL_MODES)
OHM_MODES = ('ohm', 'ohm-graphics', 'ohm-recovery', *FIFO_MODES)
GRAPHICS_RECOVERY = ('recovery', 'ohm-graphics', 'fifo-graphics', 'cell-graphics', 'hal-graphics', 'networks-graphics')
SERVICE_RECOVERY = ('policy-recovery', 'ohm-recovery', 'fifo-recovery', 'cell-recovery', 'hal-recovery', 'networks-recovery')
RECOVERY_MODES = (*GRAPHICS_RECOVERY, *SERVICE_RECOVERY)
POLICY_MODES = (DAILY, 'policy', 'ohm', 'fifo', 'cell', 'hal', 'networks', *MODEM_MODES, *RECOVERY_MODES)
SHELL_MODES = ('shell', *POLICY_MODES)
GENERATIONS = ('system', 'desktop', *SHELL_MODES)


def resident_desktop(meta):
    return ((meta.get('hardware') or {}).get('resident') is True and
            meta.get('upstart') == 'networks' and meta.get('mode') in ('panel', 'standalone', 'ui-check'))


def wireless_desktop(meta):
    # fifo is retained only for checking earlier paired images.
    if resident_desktop(meta):
        return 'wcn739' in meta['hardware']
    return meta.get('mode') == 'panel' and (meta.get('upstart') in ('fifo', DAILY) or
           (meta.get('upstart') == 'networks' and 'wcn739' in (meta.get('hardware') or {})))


def live_icd(meta):
    return wireless_desktop(meta) and meta['upstart'] != 'fifo'


def daily_desktop(meta):
    return ((resident_desktop(meta) or meta.get('mode') == 'panel') and meta.get('upstart') == 'networks' and
            (meta.get('hardware') or {}).get('wcn739') == 'daily' and meta.get('pr13_setup') == 'configured')


def controller(meta):
    return meta.get('upstart') == BLUETOOTH_MODE or daily_desktop(meta)


def bluetooth_jobs(meta):
    return controller(meta) or (meta.get('upstart') in NETWORK_MODES and not live_icd(meta))


def offline_desktop(meta):
    import retail_ui
    return ((resident_desktop(meta) or meta.get('mode') == 'panel' or retail_ui.core_replay(meta)) and
            meta.get('upstart') == 'networks' and not wireless_desktop(meta))


def interactive_panel(meta):
    return ((meta.get('mode') == 'panel' and (offline_desktop(meta) or wireless_desktop(meta))) or
            meta.get('upstart') in MODEM_MODES)


def feedback_pack(meta):
    return (interactive_panel(meta) or meta.get('upstart') in NETWORK_OFFLINE or
            (meta.get('upstart') == 'hal' and meta.get('probe') == 'feedback'))


def media_binds(meta):
    """Only the isolated layer replay propagates mounts into the guest."""
    return meta.get('probe') == 'media' and 'pr13_layer' in meta


def messaging_binds(meta):
    if 'pr13_local_actions' not in meta:
        return False
    require(meta['pr13_local_actions'] is True and meta.get('pr13_media') is True and
            meta.get('pr13_setup') == 'configured' and 'pr13_layer' not in meta and
            (offline_desktop(meta) or daily_desktop(meta)), 'wrong Messaging standby profile')
    return True


def verify_messaging_standby(tree, meta):
    enabled = messaging_binds(meta)
    init = tree.resolve('init')
    if 'pr13_overlay' in meta:
        from pr13_layer import BOARD_DIR
        standby = meta['pr13_overlay'].get('boot_files') == 1
        require(not enabled and (f'{BOARD_DIR}/{PRESTART}' in tree.rows) == standby and
                not any(f'{BOARD_DIR}/{path}' in tree.rows for path in (local.MESSAGING_SERVICE, BROWSER)),
                'unexpected OverlayFS standby override')
    require((MESSAGING_RAM in tree.rows) == enabled and
            all((('/'+path+'\0').encode() in init) == enabled for path in (MESSAGING_RAM, local.MESSAGING_SERVICE)),
            'inconsistent Messaging standby bind')
    if enabled:
        require(local.MESSAGING_SERVICE in tree.rows and tree.rows[local.MESSAGING_SERVICE].mode == 0o100644 and
                tree.rows[MESSAGING_RAM].mode == 0o100644 and
                tree.resolve(MESSAGING_RAM) == messaging_activation(tree.resolve(local.MESSAGING_SERVICE)),
                'wrong Messaging standby activation')


def check_mode(meta):
    import retail_ui
    messaging_binds(meta)
    hw = meta.get('hardware') or {}
    generation = meta.get('upstart')
    overlay = 'pr13_overlay' in meta
    if overlay:
        daily = daily_desktop(meta)
        resident = hw.get('resident') is True
        require((daily or offline_desktop(meta)) and
                ((daily and resident_desktop(meta) and not {'companion', 'mydocs'}.intersection(meta)) if resident else
                 (meta.get('mode') == 'panel' or retail_ui.replay_case(meta) in retail_ui.CORE_REPLAYS)) and
                isinstance(meta['pr13_overlay'], dict) and meta['pr13_overlay'].get('offline') is (not daily) and
                isinstance(meta.get('pr13_layer'), dict) and 'media' not in meta['pr13_layer'] and
                not {'pr13_media', 'pr13_local_actions'}.intersection(meta),
                'OverlayFS requires a configured RAM desktop or offline core replay')
    if hw.get('resident'):
        import wcn739
        mode = meta.get('mode')
        rom = hw.get('rom')
        require(resident_desktop(meta) and meta.get('pr13_setup') == 'configured' and
                meta.get('kernel_release') == linux739.RELEASE and meta.get('feedback') is True and
                hw.get('desktop') is True and hw.get('mcompositor') is True and hw.get('wifi') is False and
                isinstance(rom, dict) and rom.get('source') == ('partition' if mode == 'standalone' else 'usb') and
                (mode == 'ui-check') == (meta.get('power_check') is True) and
                (mode != 'ui-check' or 'companion' not in meta) and
                ('mydocs' not in meta or (mode == 'standalone' and 'companion' in meta)) and
                ('pr13_layer' in meta) == overlay and
                not ((linux739.REPLAY_META - {'power_check'}) | {'maintenance',
                     'live_session', 'rescue_copy', 'camera'}).intersection(meta) and
                wcn739.stage(hw) in (None, 'daily') and
                ('wcn739' in hw or set(hw) <= linux739.DESKTOP_INFO | {'resident', 'rom'}),
                'invalid resident Upstart desktop')
        return
    if wireless_desktop(meta):
        import wcn739
        stage = wcn739.paired_stage(hw)
        require(('pr13_setup' not in meta or daily_desktop(meta)) and
                (generation != DAILY or stage == 'daily') and
                meta.get('kernel_release') == linux739.RELEASE and meta.get('feedback') is True and
                (stage == 'daily' or (stage == 'station' and hw.get('wcn_settings') is True)) and
                not {'resident', 'rom', 'wcn_web', 'wcn_settings_check'}.intersection(hw) and
                ('pr13_layer' in meta) == overlay and
                not (linux739.REPLAY_META | {'maintenance', 'companion', 'mydocs',
                     'live_session', 'rescue_copy', 'camera'}).intersection(meta),
                'invalid live RAM desktop')
        return
    if retail_ui.core_replay(meta):
        require(offline_desktop(meta) and meta.get('pr13_setup') == 'configured' and
                meta.get('feedback') is True and meta.get('chinese') is True and
                meta.get('kernel_release') == linux739.RELEASE and hw.get('wifi') is False and
                hw.get('desktop') is True and hw.get('mcompositor') is True and
                hw.get('seconds') == retail_ui.CHECK_SECONDS and meta.get('trace_version') == 2 and
                set(hw) <= linux739.DESKTOP_INFO | {'startup_muted'} and
                ('pr13_layer' in meta) == overlay and
                not {'maintenance', 'companion', 'mydocs', 'live_session', 'rescue_copy',
                     'camera', 'power_check', 'performance', 'threads', 'workload', 'feedback_test',
                     'retina', 'gles_reference'}.intersection(meta), 'invalid configured core replay')
        return
    if offline_desktop(meta):
        require(meta.get('pr13_setup') == 'configured' and meta.get('feedback') is True and
                meta.get('kernel_release') == linux739.RELEASE and hw.get('wifi') is False and
                hw.get('desktop') and hw.get('mcompositor') and
                set(hw) <= linux739.DESKTOP_INFO | {'startup_muted'} and
                ('pr13_layer' in meta) == overlay and
                not (linux739.REPLAY_META | {'maintenance', 'companion', 'mydocs',
                     'live_session', 'rescue_copy', 'camera', 'power_check'}).intersection(meta),
                'invalid offline RAM desktop')
        return
    if 'pr13_setup' in meta:
        require(meta['pr13_setup'] in SETUP_MODES and
                (generation in (NETWORK_MODEM, BLUETOOTH_MODE) or
                 (meta['pr13_setup'] == 'configured' and generation == 'networks' and meta.get('probe') == 'feedback')),
                'invalid first-use mode')
    if generation in MODEM_MODES:
        import wcn739
        require(meta.get('mode') == 'panel' and meta.get('feedback') is True and meta.get('chinese') is True and
                meta.get('kernel_release') == linux739.RELEASE and meta.get('kernel_source') == 'argument' and
                wcn739.paired_stage(hw) == 'online' and not (linux739.REPLAY_META |
                {'pr13_layer', 'maintenance', 'performance', 'live_session', 'companion', 'rescue_copy',
                 'mydocs', 'camera', 'power_check'}).intersection(meta),
                'Upstart modem needs a dedicated online RAM panel')
        return
    probes = ('history',)
    if generation in RECOVERY_MODES:
        require('pr13_layer' not in meta, 'recovery needs a separate replay')
        probes = ('keyboard',)
    elif 'pr13_layer' in meta:
        probes = ('media',)
    elif generation in SHELL_MODES:
        probes = ('history', 'keyboard', 'feedback')
    elif generation == 'desktop':
        probes = ('history', 'keyboard')
    require((generation is True or generation in GENERATIONS) and meta.get('mode') == 'ui-check' and
            meta.get('probe') in probes and
            meta.get('kernel_release') == linux739.RELEASE and
            hw.get('wifi') is False and hw.get('desktop') and hw.get('mcompositor') and
            set(hw) <= linux739.DESKTOP_INFO | {'startup_muted'} and
            not {'maintenance', 'performance', 'live_session', 'companion', 'rescue_copy',
                 'feedback', 'feedback_test', 'desktop_check'}.intersection(meta),
            'Upstart needs a dedicated paired offline RAM replay')


OVERLAY_RUNTIME = frozenset((
    'run', 'run/pr13', 'run/up-input', 'tmp', 'home', 'home/user/MyDocs', 'var/run/dbus', 'var/run/pulse',
    'proc', 'sys', 'sys/class', 'sys/class/backlight', 'sys/class/input',
    'dev', 'dev/null', 'dev/zero', 'dev/random', 'dev/urandom', 'dev/shm', 'dev/input', 'dev/fb0',
))


DAILY_RUNTIME = frozenset(('var/run/dhcp-params.conf', 'var/run/resolv.conf.wlan0'))


def radio_overrides():
    """Only these regular, locked N9 targets may be covered by an adapter."""
    import wcn_station as station
    return {
        station.HOOK: (station.HOOK, '429945d0aecd6dc56c57350ce5166714c1ec7564f8aee892ca8f91ba28e5feff'),
        station.MCE_SUBSCRIBER: (station.MCE_SUBSCRIBER, station.MCE_CONTEXT[station.MCE_SUBSCRIBER]),
        'etc/gprs/icd-gprs-up.sh': ('bin/mobile', 'b2b844cb58892446496210943a95376fa2a8d719b3867f90adb7995b1bb0e5dc'),
        'etc/gprs/icd-gprs-down.sh': ('bin/mobile', '6c1b3a586374998f833ffa12104410f04315a37dfb52ccf562caab77ea689b0f'),
    }


def overlay_bindings(*, daily=False, slide=False):
    """Only board interfaces used from the retail PID and mount namespace.

    The two EGL aliases bind the respective GLES inode directly. No link
    or directory is followed, and the outer GL workers stay outside.
    """
    import compositor
    import desktop
    import device_mode
    import launcher
    import xserver
    import xsession
    files = (
        'init', 'bin/bus-check', xserver.CONFIG, xserver.DRIVER,
        *(f'usr/lib/libfajita-{name}.so' for name in device_mode.ADAPTERS),
        OHM_EVENT, KEY_CLIENT, 'usr/lib/libfajita-lock-orientation.so',
        launcher.ADAPTER, xsession.ADAPTER, 'usr/lib/libfajita-dcp.so',
        'usr/lib/libfajita-raster.so', 'usr/lib/libfajita-paint.so',
        compositor.ADAPTER, compositor.APP_ADAPTER,
        'usr/lib/libfajita-mpi.so', *startup_audio.DECODER,
        desktop.PLAYBACK, 'usr/lib/libfajita-query.so', 'usr/lib/libfajita-media.so',
    )
    if slide:
        files += (xsession.SLIDE,)
    if daily:
        import wcn_station
        files += ('bin/mobile', 'bin/telephony', wcn_station.MCE_ORIGINAL,
                  *(f'usr/lib/libfajita-{role}.so' for role in ('uim', 'ssc', 'call-mc', 'call-peer', 'call-pixmap')))
    pairs = tuple((name, name) for name in files) + (
        (compositor.ADAPTER, compositor.EGL), (compositor.APP_ADAPTER, compositor.APP_EGL))
    require(len({target for _, target in pairs}) == len(pairs) and all(
        re.fullmatch(r'[a-zA-Z0-9_./+-]+', path)
        and all(part not in ('', '.', '..') for part in path.split('/'))
        and path not in OVERLAY_RUNTIME
        for pair in pairs for path in pair), 'invalid OverlayFS adapter path')
    return pairs


def check_overlay_targets(retail, *, daily=False, slide=False):
    """Refuse to hide any retail file or traverse a link in its parent chain."""
    from pr13_layer import MOUNTPOINTS
    libc = retail.resolve('/lib/libc.so.6')
    require(isinstance(libc, tuple) and len(libc) == 3 and libc[0] == OVERLAY_FIFO_LIBC,
            'unexpected retail FIFO reader libc target')
    from core.pr13 import exclusions
    from core.pr13.retail import read_originals
    targets = {name for _, name in overlay_bindings(daily=daily, slide=slide)}
    pins = {}
    if daily:
        pins = {name: digest for name, (_, digest) in radio_overrides().items()}
        pins['etc/resolv.conf'] = '388b5f50173389e3c7648e1c2180883dd1c27ae7739f7b9f9de82b293f3a3b6f'
        require(pins.keys() <= exclusions.DAILY_ADAPTATIONS.keys(), 'unregistered 6T radio handoff')
        targets.update(DAILY_RUNTIME | {'var/run/wlancond.pid', 'var/run/eap.pid'})
        bt = retail.lookup('/var/lib/bluetooth')
        require(bt and bt[1] == 0o40755 and not retail.listing('/var/lib/bluetooth'),
                'unexpected retail Bluetooth state')
    for name in targets | pins.keys():
        for path in reversed(Path(name).parents[:-1]):
            entry = retail.lookup('/'+str(path))
            require((entry and stat.S_ISDIR(entry[1])) or (not entry and str(path) in MOUNTPOINTS),
                    'missing or unsafe OverlayFS parent '+str(path))
        entry = retail.lookup('/'+name)
        if name in pins:
            require(entry and stat.S_ISREG(entry[1]) and
                    read_originals(retail.fs, [(entry[0], entry[2])], hashes=True) == [pins[name]],
                    'changed retail radio target '+name)
        else:
            require(entry is None, 'OverlayFS adapter would replace retail '+name)


def verify_overlay_bindings(tree, late=None, *, daily=False, slide=False):
    """Verify boot sources and, when unpacked, the existing startup decoder."""
    import xserver
    from pr13_layer import BOARD_DIR
    import wcn_station
    pairs = overlay_bindings(daily=daily, slide=slide)
    runtime = OVERLAY_RUNTIME
    if daily:
        pairs += tuple((source, path) for path, (source, _) in radio_overrides().items())
        runtime |= DAILY_RUNTIME
    init = tree.resolve('init')
    require((OVERLAY_FIFO_LIBC+'\0').encode() in init, 'missing OverlayFS FIFO reader libc target')
    # Retained daily builds predate the three read-only sysfs mounts.
    attributes = (b'wlan0/carrier', b'rmnet0/statistics/rx_bytes', b'rmnet0/statistics/tx_bytes')
    leaves = set(re.findall(rb'/run/pr13/net/([^\0]+)\0', init))
    if leaves or b'/run/pr13/net\0' in init:
        require(daily and b'/run/pr13/net\0' in init and
                leaves == {*attributes, b'wlan0', b'rmnet0', b'rmnet0/statistics'} and
                all(b'/proc/1/root/sys/class/net/'+name+b'\0' in tree.resolve('bin/hardware')
                    for name in attributes), 'wrong live network attributes')
        runtime |= {'sys/class/net'}
    destinations = set(re.findall(OVERLAY_ROOT.encode()+rb'/([^\0]+)\0', init))
    require(destinations == {name.encode() for name in runtime | {dst for _, dst in pairs}},
            'wrong OverlayFS adapter mount table')
    for src, target in pairs:
        require(f'{BOARD_DIR}/{target}' not in tree.rows, 'conflicting OverlayFS adapter '+target)
        if daily and src == wcn_station.MCE_ORIGINAL:
            # The checked board input table binds the original before this adapter.
            require(src not in tree.rows and ('/run/pr13/lower/'+wcn_station.MCE_SUBSCRIBER+'\0/'+src+'\0').encode()
                    in tree.resolve('bin/load-pack'), 'missing original MCE subscriber')
            continue
        if late is not None and src in startup_audio.DECODER:
            require(src not in tree.rows and src in late and sha(late[src]) == startup_audio.DECODER[src]['sha256'],
                    'wrong OverlayFS startup decoder '+src)
            continue
        file = tree.rows.get(src)
        if src == xserver.CONFIG:
            require(file and file.mode == 0o100644 and file.data == (xserver.SRC/'xorg.conf').read_bytes(),
                    'wrong OverlayFS Xorg layout')
        else:
            arch = 2 if src in ('init', wcn_station.HOOK) else 1
            require(file and file.mode == 0o100755 and file.data.startswith(b'\x7fELF'+bytes([arch])),
                    'missing or invalid OverlayFS adapter '+src)


def verify_overlay_phone(tree, *, daily):
    """Only the daily hardware service forks ARM clients in the guest root."""
    from pr13_layer import BOARD_DIR, CALL_UI_ENTRY
    shim = tree.resolve(BOARD_DIR+'/usr/bin/aegis-exec')
    login = (b'export LD_PRELOAD=/usr/lib/libfajita-call-peer.so\n'
             b'exec dbus-daemon --session --nofork --print-address=5 --print-pid=6\0')
    require((login in shim) == (b'libfajita-call-peer.so' in shim) == daily,
            'wrong OverlayFS session bus peer adapter')
    service = tree.resolve('bin/hardware')
    require((b'/proc/1/root\0' in service) == daily, 'wrong OverlayFS cellular client root')
    if daily:
        from core.pr13.dbus_subtractive import RING_MANAGER
        client = tree.resolve('bin/telephony')
        require(all(name+b'\0' in service for name in (
            b'/bin/mobile', b'/bin/telephony',
            b'DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/bus',
            b'DBUS_SYSTEM_BUS_ADDRESS=unix:path=/var/run/dbus/system_bus_socket')) and
            all(name+b'\0' in client for name in (
                b'/usr/lib/telepathy/telepathy-ring', RING_MANAGER.encode(), b'/proc/%d/exe',
                b'dbus_bus_start_service_by_name', b'dbus_bus_get_unix_user', b'dbus_message_has_sender',
                b'/bin/telephony', b'--activate-ring', b'AddMatch', b'NameHasOwner', b'NameOwnerChanged',
                b'DBUS_STARTER_BUS_TYPE', b'DBUS_STARTER_ADDRESS', b'GetConnectionUnixUser', b'execv'))
            and b"arg0='com.nokia.csd.SMS'\0" in client and b'setenv\0' not in client,
            'missing OverlayFS cellular client or service binding')
        manual = [name+b'\0' in service for name in (
            b'/usr/bin/call-ui', b'PULSE_SERVER=unix:/run/pulse/native',
            b'LD_PRELOAD=/usr/lib/libfajita-call-pixmap.so')]
        session = tree.resolve('usr/lib/libfajita-session.so') if 'usr/lib/libfajita-session.so' in tree.rows else b''
        peer = tree.resolve('usr/lib/libfajita-call-peer.so') if 'usr/lib/libfajita-call-peer.so' in tree.rows else b''
        pixmap = tree.resolve('usr/lib/libfajita-call-pixmap.so') if 'usr/lib/libfajita-call-pixmap.so' in tree.rows else b''
        boosted = [
            b'/usr/bin/call-ui\0' in session,
            b'/usr/lib/libfajita-call-pixmap.so\0' in session,
            b'fajita_call_pixmap_create\0' in session,
            b'/usr/bin/call-ui\n\0' in peer,
            b'fajita_call_pixmap_create\0' in pixmap,
            b'/usr/bin/applauncherd.bin\0' in client and b'/usr/bin/call-ui\n\0' in client
            and b'/usr/lib/applauncherd/libmbooster.so\n\0' in client,
        ]
        prestart = BOARD_DIR + '/' + PRESTART
        if prestart in tree.rows:
            boosted.append(CALL_UI_ENTRY in tree.resolve(prestart))
        if all(manual):
            require(not any(boosted), 'mixed OverlayFS CallUi generation')
        elif any(manual):
            raise ValueError('mixed OverlayFS CallUi generation')
        else:
            require(all(boosted) and b'PHONE stage=ui-restart\n' not in service,
                    'mixed OverlayFS CallUi generation')


def verify_replay_keys(init, bridge, *, compact, keys, historical=False):
    """Accept the original shared FIFO only as a matched historical pair."""
    original = b'/proc/1/root/dev/input/gpio-keys\0'
    private = b'/proc/1/root/dev/.qmkeyd/gpio-keys\0'
    isolated = private in init
    require((historical or isolated == (compact and keys)) and (private in bridge) == isolated and (not keys or original in init) and
            (not isolated or (compact and keys and b'REPLAY_KEYS ' in init and
                              b'/proc/%d/root/dev/input/gpio-keys\0' in init)) and
            (original in bridge) == (keys and not isolated), 'wrong replay volume key namespace')


def verify_overlay(tree, overlay):
    """Bind the advertised guest root to the actual namespace entry code."""
    from pr13_layer import BOARD_DIR, OVERLAY_MODULE
    init = tree.resolve('init')
    shim = f'{BOARD_DIR}/usr/bin/aegis-exec'
    require(((OVERLAY_ROOT+'\0').encode() in init) == (('/'+OVERLAY_MODULE+'\0').encode() in init) ==
            (shim in tree.rows) == overlay, 'inconsistent OverlayFS guest root')
    if overlay:
        require(tree.rows[shim].mode == 0o100755 and tree.resolve(shim).startswith(b'\x7fELF\x01') and
                'etc/board-init.conf' not in tree.rows and ROOT.rstrip('/') not in tree.rows and
                not any(name.startswith(ROOT) for name in tree.rows) and
                b'/etc/board-jobs\0' not in init and b'/etc/board-init.conf\0' not in init,
                'unexpected OverlayFS shim or legacy job bind')
        for name, data in setup_files('configured').items():
            path = f'{BOARD_DIR}/{name}'
            require(path in tree.rows and tree.rows[path].mode == 0o100644 and tree.resolve(path) == data,
                    'wrong OverlayFS first-use input '+name)


def signal_inputs(tree, meta):
    """Verify the actual retail signal publishers, including board edits."""
    entries = meta.get('entries', {})
    if 'pr13_overlay' not in meta:
        return STARTUP_CONF in tree.rows
    from core.pr13 import overlay_jobs
    from pr13_layer import BOARD_DIR
    for signal, job in original.STARTUP_SIGNALS.items():
        path = original.PREFIX+job+'.conf'
        if path in overlay_jobs.INPUTS:
            path = f'{BOARD_DIR}/{path}'
        elif meta['pr13_overlay'].get('boot_files') == 1:
            # The unchanged publisher is in the locked layer, never a second
            # executable in the outer root or the board's lower directory.
            require(path not in entries and f'{BOARD_DIR}/{path}' not in entries,
                    'unexpected duplicate OverlayFS publisher '+signal)
            continue
        require(path in entries and path in tree.rows and tree.rows[path].mode == 0o100644 and
                ('com.nokia.startup.signal.'+signal).encode() in tree.resolve(path),
                'missing OverlayFS signal publisher '+signal)
    return True


def verify_overlay_lifecycle(init, meta):
    from pr13_layer import lifecycle
    current = lifecycle(meta)
    require((b'/run/launcher-owner' in init) == current == (b'LAUNCHER_SIGNAL pid=' in init),
            'wrong OverlayFS launcher handoff')
    require((b'UP shutdown-events=%d matched=%d order=%s bus=%s\n' in init) == current,
            'wrong OverlayFS shutdown observer')


def verify(tree, meta):
    import retail_ui
    verify_messaging_standby(tree, meta)
    overlay = 'pr13_overlay' in meta
    verify_overlay(tree, overlay)
    compact = overlay and meta['pr13_overlay'].get('boot_files') == 1
    if overlay:
        verify_overlay_lifecycle(tree.resolve('init'), meta)
    replay_gate = retail_ui.core_replay(meta) or (compact and meta.get('power_check') is True)
    if compact:
        bridge = tree.resolve('bin/xbridge')
        require((b'/proc/1/root/var/run/boot.log' in bridge) == (b'WM overlay_init_ms=' in bridge) ==
                replay_gate and b'/run/INIT_DONE' not in bridge,
                'wrong original OverlayFS replay completion check')
    enabled = 'upstart' in meta
    if enabled:
        require((b'WM replay_after=INIT_DONE' in tree.resolve('bin/xbridge')) == replay_gate,
                'wrong replay startup gate')
        require((b'UP media=%zu ro=1' in tree.resolve('init')) == media_binds(meta),
                'wrong Upstart media mount checks')
        if retail_ui.configured_replay(meta):
            music = retail_ui.replay_case(meta) == 'apps'
            require(('bin/music-audio' in tree.rows) == music and
                    (b'/bin/music-audio' in tree.resolve('init')) == music and
                    (b'player_pcm_observe' in tree.resolve('usr/lib/libfajita-media.so')) == music and
                    (b'AUDIO silence=' in tree.resolve('bin/hardware')) == music, 'wrong playback observer')
        if compact or retail_ui.configured_replay(meta):
            keys = retail_ui.configured_replay(meta) and retail_ui.replay_case(meta) in ('desktop', 'apps')
            verify_replay_keys(tree.resolve('init'), tree.resolve('bin/xbridge'), compact=compact, keys=keys,
                               historical=True)
        waits = retail_ui.configured_replay(meta) and retail_ui.replay_case(meta) == 'settings'
        for binary in ('init', 'bin/xbridge'):
            require((b'/run/ui-standby-ready' in tree.resolve(binary)) == waits,
                    'wrong Settings standby observation')
    from core.pr13 import first_use
    setup = meta.get('pr13_setup')
    standby = setup == 'configured' and not overlay
    # The storage-only maintenance and rescue images have no desktop bus client.
    bus = tree.resolve('bin/bus-check') if 'bin/bus-check' in tree.rows else b''
    require((bool(bus) or not (enabled or retail_ui.mode(meta))) and
            ('pr13_setup' not in meta or (setup in SETUP_MODES and
            (meta.get('upstart') in (NETWORK_MODEM, BLUETOOTH_MODE) or
             (setup == 'configured' and meta.get('upstart') == 'networks' and
              (meta.get('probe') == 'feedback' or offline_desktop(meta) or daily_desktop(meta))))))
            and (b'--checker' in tree.resolve('init')) == bool(setup)
            and (b'WIZARD phase=' in bus) == bool(setup and meta.get('upstart') in MODEM_MODES)
            and all((k in tree.rows) == (not compact and k in setup_files(setup)) for k in setup_files('configured'))
            and (PRESTART_RAM in tree.rows) == standby
            and (BROWSER_RAM in tree.rows) == standby
            and (BROWSER_RAM.encode() in tree.resolve('init')) == standby
            and (PRESTART_RAM.encode() in tree.resolve('init')) == standby
            and ('usr/bin/mstartup-checker' in tree.rows) == (bool(setup) and not compact), 'unexpected first-use profile')
    if setup and not compact:
        if meta.get('upstart') in MODEM_MODES:
            require(SETUP_HANDOFF[setup].encode() in tree.resolve('init'), 'wrong reception checkpoint')
        if standby:
            require(tree.rows[BROWSER_RAM].mode == 0o100644 and
                    tree.resolve(BROWSER_RAM) == browser_activation(tree.resolve(BROWSER)), 'wrong standby delay')
            require(tree.rows[PRESTART_RAM].mode == 0o100644 and
                    tree.resolve(PRESTART_RAM) == standby_entries(tree.resolve(PRESTART)), 'unexpected prestart override')
        for name, data in setup_files(setup).items():
            require(tree.rows[name].mode == 0o100644 and tree.resolve(name) == data, 'wrong RAM fixture '+name)
        require(not {boot.OPERATOR_PROGRAM, 'usr/bin/aegis-exec', 'usr/bin/pa-sms-sender',
                     'var/dont_start_suw'}.intersection(tree.rows) and
                b'Desktop Home launch' not in tree.resolve('init'), 'unexpected first-use shortcut or payload')
        for path, (source, size, digest) in first_use.INPUTS.items():
            data = tree.resolve(path)
            require(len(data) == size and sha(data) == digest and
                    meta['sources'].get(path) == dict(source=source, sha256=digest) and
                    tree.rows[path].mode == (0o100755 if path in first_use.LATE else 0o100644),
                    'wrong first-use input '+path)
    networks = bluetooth_jobs(meta)
    wireless = live_icd(meta)
    daily = wireless and meta['hardware']['wcn739'] == 'daily'
    managed = original.WLAN_JOB in tree.rows or (daily and compact)
    # Archived daily images directly forked a second server. Keep them
    # readable, but never mix that client with the new activation path.
    shared = MISSION_RAM in tree.rows
    if compact:
        from pr13_layer import BOARD_DIR
        verify_overlay_phone(tree, daily=daily)
        mission = f'{BOARD_DIR}/{first_use.ACTIVATION}'
        require(not shared and MISSION_RAM.encode() not in tree.resolve('init') and
                (mission in tree.rows) == daily and
                (not daily or (b'dbus_bus_start_service_by_name' in tree.resolve('bin/telephony') and
                               b'/usr/lib/telepathy/mission-control-5' not in tree.resolve('bin/telephony'))),
                'wrong OverlayFS Mission Control activation')
    else:
        require(shared == (MISSION_RAM.encode() in tree.resolve('init')) ==
                (daily and b'dbus_bus_start_service_by_name' in tree.resolve('bin/telephony')),
                'inconsistent Mission Control activation')
    if shared:
        require(daily_desktop(meta) and tree.rows[MISSION_RAM].mode == 0o100644 and
                tree.resolve(MISSION_RAM) == mission_activation(tree.resolve(first_use.ACTIVATION)) and
                b'/usr/lib/telepathy/mission-control-5' not in tree.resolve('bin/telephony'),
                'wrong daily Mission Control service')
    require((not managed or daily_desktop(meta)) and
            all((path in tree.rows) == (managed and not compact) for path in original.WLAN_INPUTS) and
            (b'fajita-wlan-ready' in tree.resolve('init')) == managed, 'wrong WLAN activation inputs')
    if managed:
        require(b'--wait-icd' not in tree.resolve('init') and b'/usr/bin/eapd.real' not in tree.resolve('init')
                and b'/run/icd-wlan-only' not in tree.resolve('bin/bus-check')
                and (compact or tree.rows['usr/bin/eapd'].mode == 0o100755), 'unexpected daily network launcher')
    if setup:
        screen = tree.resolve('bin/screen-service')
        current = signal_inputs(tree, meta)
        require((STARTUP_CONF in meta.get('entries', {})) == (current and not overlay) and
                (b'startup-signals\0' in tree.resolve('bin/bus-check')) == current and
                (overlay or (b'/etc/init/fajita-startup-signals.sh\0' in tree.resolve('init')) == current) and
                all((name.encode()+b'\0' in screen) == (not current and name in
                    ('session_started', 'runlevel_switch_done')) for name in original.STARTUP_SIGNALS),
                'wrong startup signal publishers or observer')
    require((b'HCI phase=' in tree.resolve('init')) == controller(meta) and
            all((k in tree.rows) == (not compact and (networks or wireless and k in ICD_INPUTS))
                for k in original.NETWORK_INPUTS) and
            (b'/run/networks-started' in tree.resolve('init')) == (networks or wireless) and
            (b'ListAdapters' in bus) == networks,
            'wrong network group generation')
    modem = daily or meta.get('upstart') in MODEM_MODES
    live = daily or meta.get('upstart') in (LIVE_MODEM, *EARLY_CELL)
    ssc = 'usr/lib/libfajita-ssc.so'
    require((ssc in tree.rows) == live and (ssc.encode() in tree.resolve('init')) == live,
            'wrong SSC driver for Upstart mode')
    if modem:
        cycle = meta.get('upstart') in EARLY_CELL
        if cycle:
            verify_antenna(tree, meta)
        require(all((b'/run/registration-check' in tree.resolve(target)) == cycle
                    for target in ('init', 'bin/hardware')) and
                (b'TRANSITION ms=' in tree.resolve('bin/hardware')) == cycle and
                (b'CELLULAR phase=' in tree.resolve('bin/bus-check')) == cycle,
                'wrong radio transition or status bar observer')
    if live:
        require((compact or sha(tree.resolve('usr/sbin/sscd')) == original.HAL_INPUTS['usr/sbin/sscd']) and
                b'/run/csd-uim' in tree.resolve(ssc) and b'SERVING ms=' in tree.resolve('bin/hardware') and
                (b'Daily refresh' if daily else b'Modem refresh') in tree.resolve('init'), 'missing live modem transport')
    adapter = 'usr/lib/libfajita-uim.so'
    publisher = 'bin/hardware' in tree.rows and b'/run/csd-uim' in tree.resolve('bin/hardware')
    require((adapter in tree.rows) == modem and publisher == modem,
            'wrong SIM driver for Upstart mode')
    if modem:
        require(b'/run/csd-uim' in tree.resolve(adapter) and (b'Daily snapshot' if daily else b'Modem snapshot') in tree.resolve('init'),
                'missing paired SIM observation')
    if interactive_panel(meta):
        require(all(k in tree.resolve('init') for k in (b'/var/lib/mce', b'KeyboardRaster', b'HomePaint')),
                'missing RAM radio state or panel observers')
    require(all((key in tree.rows) == (enabled and not compact) for key in ('sbin/init', 'sbin/initctl')) and
            all((key in tree.rows) == (enabled and not overlay) for key in ('etc/board-init.conf', ROOT.rstrip('/'))) and
            (b'/sbin/initctl' in tree.resolve('init')) == enabled,
            'unexpected Upstart bootstrap')
    hal = meta.get('upstart') in HAL_MODES
    cell = meta.get('upstart') in CELL_MODES
    fifo = meta.get('upstart') in FIFO_MODES
    ohm = meta.get('upstart') in OHM_MODES
    require((LOCK_ORIENTATION in tree.rows) == hal and
            all((path in tree.rows) == (hal and not compact) for path in (LOCK_UI, 'usr/sbin/csd', 'usr/sbin/sscd'))
            and (LOCK_ORIENTATION.encode() in tree.resolve('init')) == hal, 'wrong HAL generation')
    require(all((path in tree.rows) == (cell and not compact) for path in ('usr/bin/celluid', 'usr/bin/devicelockd')) and
            (b'--launch\0' in tree.resolve('init')) == cell, 'wrong cellular UI generation')
    reader = original.FIFO if overlay else ROOT+FIFO_SCRIPT
    init = tree.resolve('init')
    require((reader in tree.rows) == (fifo and not compact) and (b'/run/up-video' in init) == (fifo and not overlay) and
            (not overlay or (b'/run/mpi-result' not in init and b'/tmp/mpi-done' in init and
                             b'MPI exit status=%d signal=%d' in init)),
            'wrong FIFO generation')
    require((KEY_CLIENT in tree.rows) == ohm and (b'/usr/lib/libfajita-qmkeys.so' in tree.resolve('init')) == ohm,
            'wrong key client generation')
    require((original.OHM_PLUGIN in tree.rows) == (ohm and not compact) and (OHM_EVENT in tree.rows) == ohm and
            (b'/usr/lib/libfajita-ohm-event.so' in tree.resolve('init')) == ohm,
            'wrong OHM plugin generation')
    if not enabled:
        return
    check_mode(meta)
    if fifo:
        import launcher
        trace = meta.get('probe') == 'media'
        require(not trace or meta.get('trace_version') == 2, 'Gallery replay needs an X window trace')
        require(all((key in tree.resolve(path)) == trace for path, key in (
                ('init', b'GALLERY trigger='), ('bin/bus-check', b'/run/gallery-done'),
                ('bin/bus-check', b'NameOwnerChanged'), (launcher.ADAPTER, b'gallery_route'),
                (launcher.ADAPTER, b'GALLERY %s='))), 'wrong Gallery activation observer')
    require((b'POLICY restarted=' in tree.resolve('init')) == (meta['upstart'] in SERVICE_RECOVERY),
            'unexpected policy fault injection')
    if ohm:
        event = tree.resolve(OHM_EVENT)
        require((compact or tree.rows[original.OHM_PLUGIN].mode == 0o100755) and event.startswith(b'\x7fELF\x01') and
                all(k in event for k in (b'g_spawn_async', b'/sbin/initctl', b'ohm-running', b'/run/up-ohm')) and
                all(k in tree.resolve('init') for k in (b'ohm-event', b'ohm-running', b'/run/up-ohm')),
                'missing private OHM event transport')
        client = tree.resolve(KEY_CLIENT)
        observer = b'REPLAY_KEYS ' in tree.resolve('init')
        require((not observer or (compact and retail_ui.configured_replay(meta) and
                                  retail_ui.replay_case(meta) in ('desktop', 'apps'))) and
                client.startswith(b'\x7fELF\x01') and b'/tmp/qmkeyd' in client and
                b'MeeGo::QmKeysPrivate' in client and
                (b'KEYLINK ' in client) == (observer or meta['upstart'] in SERVICE_RECOVERY),
                'wrong Qt key client adapter')
    history = meta['upstart'] in ('policy', 'ohm', 'fifo', 'cell', 'hal', 'networks') and meta.get('probe') == 'history'
    require((b'/proc/self/fd/%d/cpu%d/cpu_capacity' in tree.resolve('init')) == history and
            (b'WM sample=%s id=' in tree.resolve('bin/xbridge')) == history and
            (b'WM sample=%u x=' in tree.resolve('bin/xbridge')) == bool(meta.get('motion_check')),
            'unexpected history CPU or X observation adapter')
    recovery = meta['upstart'] in GRAPHICS_RECOVERY
    if recovery:
        require(meta.get('trace_version') == 2 and meta.get('frame_slots') == 2 and meta.get('screen_dma') == 1,
                'graphics recovery needs the full DMA and scanout trace')
    require((b'REJOIN injected=' in tree.resolve('init')) == recovery and
            all((b'/tmp/graphics-ready' in tree.resolve(path)) == recovery for path in ('init', 'bin/xbridge')),
            'unexpected graphics fault injection')
    if compact:
        # The policy lock already verified the exact set of board jobs.
        # No independently projected original can override them here.
        require(session_activation(meta) and supervised_audio(meta) and
                all(k in init for k in (b'fajita-desktop-ready', b'fajita-sensors-ready',
                                        b'/proc/1/root/dev/input/gpio-keys')) and
                b'fajita-welcome-ready' not in init and b'Desktop Home launch' not in init,
                'wrong OverlayFS activation or service generation')
        return
    for path, (source, digest) in (original.EXECUTABLES if overlay else EXECUTABLES).items():
        require(tree.rows[path].mode == 0o100755 and sha(tree.resolve(path)) == digest and
                meta['sources'][path] == dict(source='/'+source, sha256=digest), 'wrong Upstart program '+path)
    policy = meta['upstart'] in POLICY_MODES
    shell = meta['upstart'] in SHELL_MODES
    desktop = shell or meta['upstart'] == 'desktop'
    haptics = meta.get('feedback') is True or meta.get('probe') == 'feedback'
    require((b'fajita-welcome-ready' in tree.resolve('init')) == (shell and not cell), 'wrong shell generation')
    system = desktop or meta['upstart'] == 'system'
    require((b'fajita-desktop-ready' in tree.resolve('init')) == desktop, 'wrong desktop job generation')
    require((b'fajita-sensors-ready' in tree.resolve('init')) == system, 'wrong Upstart job generation')
    inputs = original.INPUTS | (original.SYSTEM_INPUTS if system else {}) | (original.DESKTOP_INPUTS if desktop else {})
    activated = session_activation(meta)
    for path in original.TRACKER_STOP_INPUTS:
        mode = 0o100755 if path == original.TRACKER_CONTROL else 0o100644
        require((path in tree.rows) == activated and (not activated or tree.rows[path].mode == mode),
                'wrong Tracker stop input '+path)
    if activated:
        inputs |= original.TRACKER_STOP_INPUTS
    if shell:
        inputs |= original.SHELL_INPUTS
        require((b'/proc/1/root/dev/input/gpio-keys' in tree.resolve('init')) == policy, 'wrong policy generation')
        if policy:
            inputs |= original.POLICY_INPUTS
        if ohm:
            inputs |= original.OHM_INPUTS
        if hal:
            inputs |= original.HAL_INPUTS
            supervised = supervised_audio(meta)
            for name in (*audio.JOBS, *audio.DAEMONS, audio.MAINLOOP):
                require((name in tree.rows) == (name in meta['sources']) == supervised,
                        'inconsistent audio projection '+name)
            if supervised:
                inputs |= audio.JOBS | audio.DAEMONS
                source, digest = audio.MAINLOOP_SOURCE
                require(meta['sources'].get(audio.MAINLOOP) == dict(source=source, sha256=digest) and
                        sha(tree.resolve(audio.MAINLOOP)) == digest, 'changed PulseAudio GLib mainloop')
        if managed:
            inputs |= original.WLAN_INPUTS
        if wireless:
            inputs |= ICD_INPUTS
        if networks:
            inputs |= original.NETWORK_INPUTS
            path, digest = original.BLUEZ
            require(sha(tree.resolve('lib/libbluetooth.so.3')) == digest and
                    meta['sources'].get('lib/libbluetooth.so.3') == dict(source=path, sha256=digest) and
                    tree.target('bin/sleep') == 'bin/busybox', 'wrong network library or clock')
        if cell:
            inputs |= original.CELL_INPUTS
        if fifo:
            inputs |= original.FIFO_INPUTS
            require(meta['sources'].get(reader) ==
                    dict(source='/'+original.FIFO, sha256=original.FIFO_SHA256), 'wrong FIFO reader provenance')
        if haptics:
            inputs |= original.FEEDBACK_INPUTS
    for path, digest in inputs.items():
        require(sha(tree.resolve(path)) == digest and
                meta['sources'].get(path) == dict(source='/'+path, sha256=digest), 'wrong Upstart input '+path)
    bluetooth = controller(meta)
    check_jobs(tree, system=system, desktop=desktop, shell=shell, haptics=haptics, policy=policy, ohm=ohm, fifo=fifo, cell=cell, wireless=wireless_desktop(meta), hal=hal, modem=modem, networks=networks, bluetooth=bluetooth, setup=setup, overlay=overlay)


def check_jobs(tree, *, system=False, desktop=False, shell=False, haptics=False, policy=False, ohm=False, fifo=False, cell=False, wireless=False, hal=False, modem=False, networks=False, bluetooth=False, setup=None, overlay=False):
    for alias in ('sbin/start', 'sbin/stop'):
        require(alias in tree.rows and tree.rows[alias].mode == 0o120777 and
                tree.target(alias) == 'sbin/initctl', 'unbound initctl alias')
    directories = {ROOT.rstrip('/'), ROOT+'xsession'}
    if cell:
        directories.add(ROOT+'xsession/ui-startup')
    if setup:
        directories.add(ROOT+'apps')
        require(tree.rows['var/local'].mode == 0o40755 and
                not any(p.startswith('var/local/') for p in tree.rows) and
                'var/run/first-boot' not in tree.rows and
                all(tree.target(name) == 'bin/busybox' for name in BOOT_APPLETS),
                'unexpected initial boot state')
    if fifo:
        reader = original.FIFO if overlay else ROOT+FIFO_SCRIPT
        require(reader in tree.rows and tree.rows[reader].mode == 0o100755 and
                sha(tree.resolve(reader)) == original.FIFO_SHA256 and
                tree.target('usr/bin/cut') == 'bin/busybox', 'unbound FIFO reader')
    if overlay:
        from core.pr13 import overlay_jobs
        from pr13_layer import BOARD_DIR
        # pr13_layer independently verifies the content against the policy
        # lock. Only registered retail jobs may be changed in the guest.
        prefix = BOARD_DIR+'/'
        selected = {name[len(prefix):] for name, row in tree.rows.items()
                    if (name == prefix+'etc/init.conf' or name.startswith(prefix+original.PREFIX))
                    and not stat.S_ISDIR(row.mode)}
        # Only the historical, non-compact panel reaches this branch.
        require(selected == overlay_jobs.INPUTS.keys()-{overlay_jobs.LAUNCHER_SIGNAL} and
                all(tree.rows[prefix+path].mode == 0o100644 for path in selected),
                'unexpected OverlayFS Upstart overrides')
        return
    active = projection(tree, system=system, desktop=desktop, shell=shell, haptics=haptics, policy=policy, ohm=ohm, fifo=fifo, cell=cell, wireless=wireless, hal=hal, modem=modem, networks=networks, bluetooth=bluetooth, setup=setup,
                        startup_signals=STARTUP_CONF in tree.rows)
    expected = directories | {ROOT+'xsession/load-launcher.sh'} | {p for p in active if p.startswith(ROOT)}
    if fifo:
        expected.add(ROOT+FIFO_SCRIPT)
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


def graphics_receipt(text, owners, init, seen, player, process, once):
    """Tie each replacement to its own handoff, both PID views and the surviving desktop."""
    wm, ime = 'xsession/mcompositor', 'xsession/meego-im-uiserver'
    starts = re.findall(r'^WM start=(\d+) renderer=(\d+) hub=(\d+)$', text, re.M)
    require(len(starts) == text.count('WM start=') == 2, 'expected exactly two render sessions')
    (old, worker, hub), (new, renderer, same) = [tuple(map(int, row)) for row in starts]
    require(old == owners[wm][1] and hub == same and
            process('Freedreno', '/bin/gles-worker', 1000, r'libgallium-25\.2\.7\.so') == worker and
            process('AppGLHub', '/bin/app-gles-hub', 1000, r'ld-musl-aarch64\.so\.1') == hub,
            'wrong initial graphics processes')
    reserved = {v[1] for v in owners.values()} | {player}
    require(len({worker, renderer, hub}) == 3 and not {worker, renderer, hub} & reserved,
            'renderer was reused or collided with a service')
    reserved.update((worker, renderer, hub))
    rows = re.findall(r'^REJOIN owner=(\S+) outer=(\d+) inner=(\d+) parent=(\d+)$', text, re.M)
    require([row[0] for row in rows] == [ime, wm, ime], 'wrong keyboard restart sequence')
    controls = {}
    identities = []
    for (name, outer, inner, parent), label in zip(rows, ('ime-rejoined', 'wm-rejoined', 'ime-followed'), strict=True):
        outer, inner = int(outer), int(inner)
        require(int(parent) == init and outer > 1 and outer not in seen and inner > 1 and inner not in reserved,
                'reused graphics identity '+name)
        seen.append(outer)
        reserved.add(inner)
        identities.append((outer, inner))
        controls[label] = f'{name} start/running, process {inner}'
    (first_outer, first), (wm_outer, second), (ime_outer, third) = identities
    replacements = {wm: identities[1], ime: identities[2]}
    for label, pid in (('Recovered IME', first), ('Recovered WM', second), ('Dependent IME', third)):
        require(re.findall(r'^\[OK\] '+label+r' owner rc=0\n(\d+)$', text, re.M) == [str(pid)],
                'wrong bus owner after graphics restart '+label)
    events = [f'REJOIN injected={ime} pid={owners[ime][1]}',
              f'REJOIN job={ime} pid={first} group=ui channels=0',
              f'REJOIN owner={ime} outer={first_outer} inner={first} parent={init}',
              f'REJOIN injected={wm} pid={old}', f'REJOIN retired={worker} idle=1',
              f'REJOIN job={wm} pid={second} group=ui channels=2',
              f'REJOIN job={ime} pid={third} group=ui channels=0',
              f'REJOIN event=mcompositor-restarted pid={second}',
              f'REJOIN owner={wm} outer={wm_outer} inner={second} parent={init}',
              f'REJOIN owner={ime} outer={ime_outer} inner={third} parent={init}', 'REJOIN ready=1']
    require(re.findall('^REJOIN .*$', text, re.M) == events, 'unexpected graphics handoff')
    require(process('RestartedKeyboard', GRAPHICS[ime][1], 1000, r'libmeego-keyboard\.so') ==
            process('RestartedRaster', GRAPHICS[ime][1], 1000, r'libfajita-raster\.so') == first,
            'wrong independent keyboard restart')
    require(new == replacements[wm][1] and
            process('RecoveredCompositor', GRAPHICS[wm][1], 1000, r'libmcompositor\.so\.1') ==
            process('RecoveredSwipe', GRAPHICS[wm][1], 1000, r'libnokiaswipeextension\.so') ==
            process('RecoveredGraphics', GRAPHICS[wm][1], 1000, r'libGLESv2\.so') == new and
            process('RecoveredFreedreno', '/bin/gles-worker', 1000, r'libgallium-25\.2\.7\.so') == renderer,
            'wrong replacement compositor or renderer')
    require(process('Keyboard', GRAPHICS[ime][1], 1000, r'libmeego-keyboard\.so') ==
            process('KeyboardRaster', GRAPHICS[ime][1], 1000, r'libfajita-raster\.so') == replacements[ime][1],
            'wrong replacement keyboard')
    order = ['MPI reaped=1', 'MPI eos=1 errors=0', 'PROCESS InitialKeyboard ', *events[:2],
             'UP control=ime-rejoined ', 'UP end=ime-rejoined', events[2], '[OK] Recovered IME owner ',
             events[3], 'WM gl_log ', events[4], events[5], f'WM start={new} renderer={renderer} hub={hub}',
             events[6], 'UP control=wm-rejoined ', 'UP end=wm-rejoined', events[7], events[8],
             'UP control=ime-followed ', 'UP end=ime-followed', events[9], '[OK] Recovered WM owner ',
             '[OK] Dependent IME owner ', events[10], 'WM key_shadow=note ', 'WM key_shadow=text ', 'UP init=final ']
    points = [text.find(item) for item in order]
    require(min(points) >= 0 and points == sorted(points), 'graphics probe did not follow reattachment')
    return replacements, controls


def check_phone_handoff(text, events):
    """Require direct X observations plus a real unmap/remap of the retained Phone window."""
    rows = re.findall(r'^WM sample=call-history (.*)$', text, re.M)
    frames = re.findall(r'^UI_TEST image=\d+ label=phone front=call-history window=([0-9a-f]+) ', text, re.M)
    require(len(frames) == 1 and len(rows) == 3, 'missing Phone handoff samples')
    window = frames[0]
    for row, state in zip(rows, (2, 0, 2), strict=True):
        require(re.fullmatch(rf'id={window} listed=[01] state={state}', row),
                'wrong Phone window or X map state')
    # The guest's masked sysfs used to make the launcher fall back to
    # the first allowed core. Compare with the board's measured fast set.
    masks = re.findall(r'^CPU render_mask=([0-9a-f]+) clients=5$', text, re.M)
    pins = re.findall(r'^CPU phone=\d+ core=([0-7]) threads=[1-9]\d*$', text, re.M)
    require(len(masks) == len(pins) == 1 and int(masks[0], 16) & (1 << int(pins[0])),
            'Phone did not inherit a high capacity core')
    import replay_trace
    replay_trace.phone_handoff(events, int(window, 16))


def key_delivery(text, client, old, new):
    """Require the same live sysuid subscriptions on both sides of the respawn."""
    markers = [f'KEYS sample={i} client={client} peer={peer} input=1' for i, peer in enumerate((old, new))]
    samples = list(re.finditer(r'^KEYS .*$', text, re.M))
    rows = [row[0] for row in samples]
    require(rows and rows[0] == markers[0] and rows.count(markers[1]) == 1, 'missing key input samples')
    split = rows.index(markers[1])
    sessions = []
    for peer, sample in ((old, rows[1:split]), (new, rows[split+1:])):
        connected, delivered = set(), {}
        for line in sample:
            match = re.fullmatch(rf'KEYS (connected|delivery) client={client} token=([1-9]\d*) peer={peer}', line)
            require(match, 'wrong key client or peer')
            token = int(match[2])
            if match[1] == 'connected':
                require(token not in connected, 'duplicate key connection')
                connected.add(token)
            else:
                require(token in connected, 'key event before connection')
                delivered[token] = delivered.get(token, 0)+1
        # The three volume, menu and lock subscriptions in this locked sysuid
        # build each receive one press and release. No key values are logged.
        require(len(connected) == 3 and delivered == dict.fromkeys(connected, 2),
                'missing or duplicate key delivery to original clients')
        sessions.append(connected)
    require(sessions[0] == sessions[1], 'existing key subscription replaced')
    # A press and release have identical text. Check the last occurrence,
    # including a release that might have arrived outside the sample window.
    require(0 <= text.find('UP end=context-restarted') < samples[0].start() and
            samples[split-1].start() < text.find('POLICY restarted='+KEYS+' ') < samples[split].start() and
            samples[-1].start() < text.find('UP control=keys-restarted'), 'out-of-order key samples')
    return len(sessions[0])


def desktop_service_report(text, verified):
    """Leave the common desktop check its single pre-fault POLICY observation."""
    if not verified or 'policy_recovery' not in verified:
        return text
    # receipt() checked each replacement. Never hide other status or exit records.
    report, removed = re.subn(r'^POLICY (?:restarted|reopened)=.*\n', '', text, flags=re.M)
    require(removed == 4, 'unexpected service recovery report count')
    return report


def launch_receipt(text, once):
    # A reply and the next event can arrive in either order. The
    # signal cannot precede the call that releases its prestart.
    stamp = r'(\d+\.\d{2})'
    receipt = once('CELL ', f'cell={stamp} {stamp} ([123]) lock={stamp} {stamp} ([123]) done={stamp}')
    start, reply, attempt, lock, answer, retry, done = (
        int(field.replace('.', '')) for field in receipt.groups())
    require(0 < start <= lock <= done and start <= reply and lock <= answer and
            text.find('FIFO VIDEO_END=') < text.find('CELL ') < text.find('UP init=final '),
            'invalid Cell UI or device lock launch receipt')
    return dict(cell_attempt=attempt, lock_attempt=retry, cell_ms=(reply-start)*10,
                lock_ms=(answer-lock)*10, done_ms=(done-start)*10)


def serving_timeline(data, received, origin, *, early_cell=False):
    """Cross-check device sample times and bus reads with their first USB delivery."""
    decisions = re.findall(rb'^BASEBAND online=(?:accepted|skipped)$', data, re.M)
    require(len(decisions) == 1, 'missing online decision for serving samples')
    start = received(decisions[0])
    last = None
    phases = b'refresh|snapshot|final'
    if early_cell:
        phases += b'|session|home|lost|back'
    for match in re.finditer(rb'^(?:SERVING ms=(\d+)|HAL phase=(?:'+phases+rb')) .+$', data, re.M):
        arrival = received(match[0])
        if match[1]:
            # The polling clock starts when the online decision completes.
            # Allow one transaction deadline plus one second for delivery.
            if last is None:
                require(0 <= arrival-start <= 6000, 'missing initial serving sample')
            require((last is None or arrival > last) and abs(arrival-origin-int(match[1])) <= 5000,
                    'late or batched serving samples')
            last = arrival
        else:
            require(last is not None and 0 <= arrival-last < 16_000, 'stale SSC or CSNet readback')
    require(last is not None, 'missing live serving samples')


def serving_receipt(text, csd, ssc, mce, plugin, status):
    """Match the hardware clock and every retail readback independently."""
    rows = list(re.finditer(r'^SERVING ms=(\d+) mode=([012]) ready=([01]) registration=([0-5])$', text, re.M))
    times = [int(r[1]) for r in rows]
    monitors = re.findall(r'^MODEM monitor running=1 rmtfs=1 ipa=1 link_down=1 ms=(\d+)$', text, re.M)
    require(monitors and len(rows) == len(re.findall('^SERVING ', text, re.M)) and len(rows) >= 16 and
            60_000 <= times[0] <= 96_000 and abs(int(monitors[-1])-times[-1]) <= 15_000 and
            all(5000 <= b-a <= 16_000 for a, b in zip(times, times[1:])) and
            all(r[4] == '0' or (r[2], r[3]) == ('2', '1') for r in rows), 'missing or stale serving samples')
    prefix = f'sim={csd} ssc={ssc} phone={ssc} mce={mce} csnet={csd} status='
    session = ('HAL phase=session '+prefix+'ModemNotReady modem=Starting power=None phonet=None radios=3 '
               'card=None net=None service=None registration=Unknown coverage=Unknown')
    expected = [session, plugin]
    for phase in ('refresh', 'snapshot', 'final'):
        when = text.find('HAL phase='+phase+' ')
        recent = [r for r in rows if r.start() < when]
        require(recent and recent[-1][4] in ('1', '2'), 'no live registration before '+phase)
        home = recent[-1][4] == '1'
        if phase != 'final':
            nas = status['nas' if phase == 'refresh' else 'nas_late']
            require(nas.get('roaming') == ('no' if home else 'yes') and
                    'attached' in (nas.get('cs'), nas.get('ps')), 'registration disagrees with NAS')
        name = 'Home' if home else 'Roaming'
        expected.append(f'HAL phase={phase} '+prefix+'Ok modem=Normal power=PowerOn phonet=None radios=3 '
                        f'card=Ready net=Registered service=Normal registration={name} coverage=FullService')
    require(re.findall(r'^HAL .+$', text, re.M) == expected and '[OK] Lock plugin rc=0\n'+plugin in text and
            all(f'[OK] Modem {phase} rc=0\n'+reading in text for phase, reading in zip(
                ('session', 'refresh', 'snapshot', 'final'), (session, *expected[2:]), strict=True)),
            'wrong SSC or CSNet owner, property or readback')
    order = [text.find(tag) for tag in (*session_checks(text, session, plugin, False), 'MODEM host_check=1',
             'BASEBAND primary=', 'BASEBAND online=', rows[0][0], 'BASEBAND uim=', expected[2],
             'BASEBAND nas_late=', 'BASEBAND complete=1', expected[3], 'BASEBAND stable=1', rows[-1][0],
             expected[4], 'CELL ')]
    require(min(order) >= 0 and order == sorted(order), 'unexpected live service order')
    return dict(sim='Ok', modem='online', registered=True, csnet=True, radios=3, plugin='LockUIPlugin',
                samples=len(times), first_ms=times[0], last_ms=times[-1],
                max_gap_ms=max(b-a for a, b in zip(times, times[1:])))


# SHA-1 of the RGB crop of each pinned 20px Blanco icon on black. The
# observer hashes the same rotated X pixels as the offline cellular replay.
ANTENNA = (
    'b09d8f3dcd9ee13d9f701538d3d7441a68ec7660',
    '7780e7627606e745839dc3e59b6f92dd02407ba1',
    '1ee22778130d54089453cf4959500308a4b5d07b',
    '13c88356c51d15f1478b3d5ea6bfe0e321af53a9',
    '60f46acbc13b70bcc42dd69aef914ef44af3f14e',
    'fbe03f9a5a398141e5229679ae69a27a58a57a77',
)
NO_GSM = '478d1ea229eb8661f62c5622362f38b1cabe921e'


def verify_antenna(tree, meta):
    import hashlib
    import retail_pixels
    icons = {f'network{level}': expected for level, expected in enumerate(ANTENNA)}
    icons['no-gsm-connection'] = NO_GSM
    for name, expected in icons.items():
        path = retail_pixels.ICONS + f'icon-s-status-{name}.png'
        source = meta['sources'][path]
        rgba = retail_pixels.decode(tree.resolve(path), source['sha256'], 20, 20, 4)
        rgb = bytes((rgba[i+c]*rgba[i+3]+127)//255 for i in range(0, len(rgba), 4) for c in range(3))
        require(source['source'] == '/'+path and hashlib.sha1(rgb).hexdigest() == expected,
                'wrong Blanco signal indicator')


# RGB of the 20x20 black area covered by the full-screen first-use wizard.
COVERED_TILE = 'c3812f2105099071c24141a994a9d5087199dbf7'


def check_wizard_views(text, owners, bars, clients):
    if not owners:
        require('WIZARD phase=' not in text, 'unexpected wizard surface')
        return
    home, front, sysuid = owners
    require(min(owners) > 1 and sysuid not in (home, front), 'wrong status area owners')
    # With a setup client covering Home, the two hidden Sysuid strips
    # keep the pre-loss antenna. Verify both against the actual modem.
    # Never count a covered strip as a visible icon.
    require(0 < bars[0] < len(ANTENNA), 'missing initial antenna')
    views = []
    for phase, level in zip(('home', 'lost', 'back'), bars, strict=True):
        icon = (ANTENNA[level] if level else NO_GSM) if front == home else ANTENNA[bars[0]]
        views.append(f'WIZARD phase={phase} active={front} focus={front} size=854x480 status={sysuid} '
                     f'equal=1 pixmap=854x72 a={icon} b={icon}')
    require(re.findall(r'^WIZARD .+$', text, re.M) == views and
            all(client+'\n'+view+'\n' in text for client, view in zip(clients, views, strict=True)),
            'wrong foreground process or status area')


def video_before_session(text):
    return 0 <= text.find('FIFO VIDEO_END=') < text.find('UP init=session ')


def bluetooth_prestart(states, owners, *, overlay=False):
    """The lock released group-networks while Tonegend was still loading."""
    group = re.fullmatch(r'start/post-start, \(post-start\) process (\d+)', states[NETWORK_GROUP])
    config = re.fullmatch(r'start/pre-start, process (\d+)', states[BLUETOOTH])
    completed = LAUNCHES if overlay else (*LAUNCHES, LOCK_DONE)
    require(group and config and all(states[job] == 'start/running' for job in completed) and
            states[ICD] == 'stop/waiting' and (overlay or states[NETWORK_EVENT] == 'stop/waiting'),
            'incomplete Bluetooth pre-start sequence')
    parent, child = int(group[1]), int(config[1])
    require(owners[CELL][1] < parent < child < owners[BLUETOOTH][1] < owners[ICD][1] and
            not {parent, child}.intersection(pid for _, pid in owners.values()),
            'invalid Bluetooth pre-start processes')
    return {NETWORK_GROUP, BLUETOOTH, *LAUNCHES, LOCK_DONE}


def session_checks(text, session, plugin, setup):
    # With Tonegend the load queue can outlast the movie, with or without
    # setup. The HAL and lock plugin must still be checked before VIDEO_END.
    end, video = 'UP end=session', 'FIFO VIDEO_END='
    sound = 'UP owner=session job='+audio.TONE+' ' in text
    if not setup and not sound:
        return end, session, plugin, video
    early_video = sound and video_before_session(text)
    return 'MPI welcome=1 ', session, plugin, *((video, end) if early_video else (end, video))


def cellular_receipt(text, csd, ssc, mce, plugin, status, *, bluetooth=False, wizard=None):
    radios = 11 if bluetooth else 3
    import baseband
    baseband.check_home(status)
    rows = list(re.finditer(r'^SERVING ms=(\d+) mode=([012]) ready=([01]) registration=([0-5]) '
                            r'bars=([0-5]) detached=([01])$', text, re.M))
    times = [int(r[1]) for r in rows]
    # Check the payload as well as its label. Losing the first label could
    # otherwise let a later warm-up sample stand in for the original.
    require(len(rows) == text.count('\nSERVING ') == text.count(' detached=') and len(rows) >= 25 and
            0 < times[0] < 16000 and times[-1] >= 240000 and
            all(0 < b-a < 16000 for a, b in zip(times, times[1:])), 'missing live coverage')
    for row in rows:
        attached = row[4] in ('1', '2')
        require((not attached or (row[2], row[3], row[6]) == ('2', '1', '0')) and
                (row[5] == '0' or attached), 'inconsistent NAS or signal')
    mode = list(re.finditer(r'^TRANSITION ms=(\d+) mode=(low|online) accepted=1$', text, re.M))
    require([m[2] for m in mode] == ['low', 'online'] and text.count('\nTRANSITION ') == 2 and
            0 < int(mode[0][1]) < int(mode[1][1]) < 100000, 'wrong RF transition sequence')
    for command in mode:
        before = [r for r in rows if r.start() < command.start()]
        after = [r for r in rows if r.start() > command.start()]
        require(before and after and int(before[-1][1]) <= int(command[1]) < int(after[0][1]),
                'RF command outside its sample interval')
    require(int(mode[1][1])-int(mode[0][1]) >= 6000, 'incomplete low power interval')
    prefix = f'sim={csd} ssc={ssc} phone={ssc} mce={mce} csnet={csd} status=Ok modem='
    expected = []
    clients = []
    bars = []
    for phase in ('session', 'home', 'lost', 'back', 'refresh', 'snapshot', 'final'):
        where = text.find('HAL phase='+phase+' ')
        recent = [r for r in rows if r.start() < where]
        require(recent, 'no serving evidence before '+phase)
        row = recent[-1]
        if phase == 'lost':
            require(row.start() > mode[0].start(), 'loss predates RF suspension')
        if phase == 'back':
            require(row.start() > mode[1].start(), 'registration predates RF restoration')
        strength = int(row[5])
        if phase == 'lost':
            require(row.groups()[1:] == ('1', '1', '0', '0', '1'), 'no physical network loss')
            state = (f'Inactive power=PowerOn phonet=None radios={radios} card=Ready net=PowerOff '
                     'service=NoCoverage registration=NoCoverage coverage=NoCoverage')
            context = 'NoCoverage registration=no-service service=no-coverage'
        else:
            require(row[4] == '1' and strength, 'no home registration for '+phase)
            state = (f'Normal power=PowerOn phonet=None radios={radios} card=Ready net=Registered '
                     'service=Normal registration=Home coverage=FullService')
            context = 'AtHome registration=home service=full-service'
        tile = 'unused'
        label = 'Modem '+phase
        if phase in ('home', 'lost', 'back'):
            bars.append(strength)
            tile = NO_GSM if phase == 'lost' else ANTENNA[strength]
            if wizard and wizard[0] != wizard[1]:
                tile = COVERED_TILE
            label = 'Reception'
        hal = f'HAL phase={phase} '+prefix+state
        client = f'CELLULAR phase={phase} provider={csd} client={context} bars={strength} tile={tile}'
        require(f'[OK] {label} rc=0\n{hal}\n{client}\n' in text, 'wrong retail state or icon at '+phase)
        expected.append(hal)
        clients.append(client)
    check_wizard_views(text, wizard, bars, clients[1:4])
    require(re.findall(r'^HAL .+$', text, re.M) == [expected[0], plugin, *expected[1:]] and
            '[OK] Lock plugin rc=0\n'+plugin in text and re.findall(r'^CELLULAR .+$', text, re.M) == clients,
            'unexpected cellular report')
    order = [text.find(x) for x in ('MODEM host_check=1', 'BASEBAND online=', rows[0][0],
             *session_checks(text, expected[0], plugin, wizard), expected[1], mode[0][0], expected[2], mode[1][0],
             expected[3], 'WCN739 settings=1', 'BASEBAND uim=', expected[4], 'BASEBAND complete=1',
             expected[5], 'BASEBAND stable=1', rows[-1][0], expected[6], 'CELL ')]
    require(min(order) >= 0 and order == sorted(order), 'wrong Cell UI or network sequence')
    return dict(sim='Ok', modem='online', registered=True, csnet=True, radios=radios, plugin='LockUIPlugin',
                samples=len(rows), first_ms=times[0], last_ms=times[-1], bars=bars,
                visible_icons=0 if wizard and wizard[0] != wizard[1] else 3,
                max_gap_ms=max(b-a for a, b in zip(times, times[1:])),
                registered_ms=next(int(r[1]) for r in rows if r[4] == '1'),
                low_ms=int(mode[0][1]), restore_ms=int(mode[1][1]),
                lost_ms=next(int(r[1]) for r in rows if r.start() > mode[0].start() and r[6] == '1'),
                recovered_ms=next(int(r[1]) for r in rows if r.start() > mode[1].start() and r[4] == '1'))


def hal_receipt(text, owners, process, once, *, modem=False, live=False, cellular=False, bluetooth=False, setup=None, ram=False, replay=False, daily=False, station=False, preview=False, factory=False):
    csd, ssc, mce, cell, lock = (owners[n][1] for n in ('csd', 'sscd', 'mce', CELL, DEVLOCK))
    require(owners['dsme'][1] < csd < ssc < owners[FIFO][1], 'wrong group-hal service order')
    require(process('CellularNetwork', HAL_JOBS['csd'][1], 1000, r'libcsd-csnet\.so') == csd and
            process('OfflineRadio', HAL_JOBS['mce'][1], 1000, r'libradiostates\.so') == mce and
            process('LockAngle', HAL_JOBS[DEVLOCK][1], 1000, r'libfajita-lock-orientation\.so') == lock,
            'wrong offline module owner')
    # Offline and retained snapshot captures have no QMI feed for SSC.
    prefix = f'sim={csd} ssc={ssc} phone={ssc} mce={mce} csnet=0 status='
    suffix = f'modem=Starting power=None phonet=None radios={3 if modem else 5 if station else int(ram)}'
    state = prefix+'ModemNotReady '+suffix
    plugin = 'HAL plugin=LockUIPlugin interface=1 bound=1'
    session = 'HAL phase=session '+state
    final = 'HAL phase=final '+state
    snapshot = 'HAL phase=snapshot '+prefix+'Ok '+suffix
    label = 'Modem' if modem else 'Offline'
    if not live:
        require(re.findall(r'^HAL .+$', text, re.M) == [session, plugin, *([snapshot] if modem else []), final] and
                f'[OK] {label} session rc=0\n'+session in text and f'[OK] {label} final rc=0\n'+final in text and
                '[OK] Lock plugin rc=0\n'+plugin in text, 'wrong HAL source or lock UI binding')
    if daily:
        require(process('UIM', HAL_JOBS['csd'][1], 1000, r'libfajita-uim\.so') == csd and
                process('SSCDriver', HAL_JOBS['sscd'][1], 1000, r'libfajita-ssc\.so') == ssc,
                'wrong daily UIM or SSC owner')
        if preview:
            # Same GPRS, SIM and SSC owners as daily RAM, no driver permit.
            radios = 7 if factory else 1
            state = (f'sim={csd} ssc={ssc} phone={ssc} mce={mce} csnet={csd} status=ModemNotReady '
                     f'modem=Starting power=None phonet=None radios={radios} card=None net=None '
                     'service=None registration=Unknown coverage=Unknown')
            session, final = ('HAL phase='+phase+' '+state for phase in ('session', 'final'))
            require(re.findall(r'^HAL .+$', text, re.M) == [session, plugin, final] and
                    '[OK] Modem session rc=0\n'+session in text and '[OK] Modem final rc=0\n'+final in text and
                    '[OK] Lock plugin rc=0\n'+plugin in text, 'wrong idle daily desktop HAL')
            return dict(sim='ModemNotReady', modem='Starting', csnet=True, radios=radios, plugin='LockUIPlugin')
        return daily_serving_receipt(text, csd, ssc, mce, plugin, bluetooth=bluetooth)
    if modem:
        import baseband
        require(process('UIM', HAL_JOBS['csd'][1], 1000, r'libfajita-uim\.so') == csd and
                (live or '[OK] Modem snapshot rc=0\n'+snapshot in text) and
                not re.search(r'^(?:WM (?:flight_decline|sim_banner_ms)=|CONTACT |UI_TEST )', text, re.M),
                'wrong SIM driver owner or unexpected input')
        status = baseband.observation(text, causes=True, gw=True, activation=True, rf=True, online=True)
        for name in ('primary', 'uim'):
            card = status[name]
            require(card.get('gw_primary') == 'first' and card.get('gw_secondary') == 'none' and
                    card['cards'][0] == 'ready' and (len(card['cards']) == 1 or card['cards'][1] in
                    ('absent', 'error-no-atr')), 'CSD status lacks primary UIM evidence')
        require(status['online'] in ('accepted', 'skipped') and all(
                status['dms'+key].get('mode') == 'online' and
                status['nas'+key].get('state') == 'registered' for key in ('', '_late')),
                'modem registration unconfirmed')
        if live:
            require(process('SSCDriver', HAL_JOBS['sscd'][1], 1000, r'libfajita-ssc\.so') == ssc,
                    'wrong SSC driver owner')
            if cellular:
                wizard = None
                if setup:
                    home = owners['xsession/mthome'][1]
                    if setup == 'configured':
                        front = home
                    else:
                        role, path = {'fresh': ('Wizard', '/usr/bin/mstartup'),
                                      'cherry': ('Cherry', '/usr/bin/ovi-startup'),
                                      'tutorial': ('Tutorial', '/usr/bin/swipe-tutorial')}[setup]
                        front = process(role, path, 1000)
                        require(home != front, 'Home owns setup window')
                    wizard = home, front, owners[SYSUI][1]
                return cellular_receipt(text, csd, ssc, mce, plugin, status, bluetooth=bluetooth, wizard=wizard)
            return serving_receipt(text, csd, ssc, mce, plugin, status)
        order = [text.find(tag) for tag in (*session_checks(text, session, plugin, False), 'MODEM host_check=1',
                 'BASEBAND primary=', 'BASEBAND uim=', 'BASEBAND nas_late=', 'BASEBAND complete=1',
                 snapshot, 'BASEBAND stable=1', final, 'CELL ')]
        require(min(order) >= 0 and order == sorted(order), 'unexpected SIM observation window')
        return dict(sim='Ok', modem='online', registered=True, csnet=False, radios=3, plugin='LockUIPlugin')
    if ram:
        order = [text.find(label) for label in (*session_checks(text, session, plugin, setup), final, 'CELL ')]
        require(min(order) >= 0 and order == sorted(order) and
                not re.search(r'^WM (?:flight_decline|sim_banner_ms)=', text, re.M) and
                bool(re.search(r'^UI_TEST ', text, re.M)) == replay,
                'wrong offline desktop startup')
        return dict(sim='ModemNotReady', modem='Starting', csnet=False, radios=1, plugin='LockUIPlugin')
    prompt = once('WM flight_decline=', rf'{cell} ms=(\d+)')
    delay = int(prompt[1])
    banner = int(once('WM sim_banner_ms=', r'(\d+)')[1])
    order = [text.find(label) for label in (*session_checks(text, session, plugin, setup),
                                           'WM flight_decline=', 'WM sim_banner_ms=', 'UI_TEST image=0 label=home ', final, 'CELL ')]
    require(0 < delay < 4500 and 0 < banner-delay < 6000 and min(order) >= 0 and order == sorted(order), 'wrong offline prompt sequence')
    return dict(sim='ModemNotReady', modem='Starting', csnet=False, radios=0,
                decline_ms=delay, banner_ms=banner, plugin='LockUIPlugin')


def daily_serving_receipt(text, csd, ssc, mce, plugin, *, bluetooth=False):
    """The bearer, QMI status feed and the original HAL must agree independently."""
    import baseband
    status = baseband.check_daily(text)['baseband']
    standby = status.get('cellular')
    rows = list(re.finditer(r'^SERVING ms=(\d+) mode=([012]) ready=([0-3]) registration=([0-5]) bars=([0-5]) detached=([01])$', text, re.M))
    times = [int(row[1]) for row in rows]
    monitors = re.findall(r'^MODEM monitor running=1 rmtfs=1 ipa=1 link_down=[01] wlfw=1 ms=(\d+)$', text, re.M)
    require(monitors and len(rows) == len(re.findall('^SERVING ', text, re.M)) and len(rows) >= 16 and
            abs(int(monitors[-1])-times[-1]) <= 15_000 and
            all(0 < b-a <= 16_000 for a, b in zip(times, times[1:])) and
            all(r[4] not in ('1', '2') or (r[2], r[3], r[6]) == ('2', '1', '0') for r in rows) and
            all((r[3] == '1' and r[2] == '2' or r[4] == '0') and
                (r[4] in ('1', '2') or r[5] == '0') for r in rows), 'missing or stale daily radio feed')
    prefix = f'sim={csd} ssc={ssc} phone={ssc} mce={mce} csnet={csd} status='
    radios = 15 if bluetooth else 7
    initial = ('HAL phase=session '+prefix+f'ModemNotReady modem=Starting power=None phonet=None radios={radios} '
               'card=None net=None service=None registration=Unknown coverage=Unknown')
    expected = [initial, plugin]
    labels = ['Modem session', 'Modem final']
    name = 'Ok'
    if standby:
        card = status.get('primary', status['before'])['cards'][0]
        sim = {'pin': '2', 'puk': '3'}.get(card, '0') if standby == 'locked' else str(int(standby == 'unavailable'))
        require(bluetooth and rows[-1].start() < text.find('HAL phase=final ') and
                all(row[3] == sim for row in rows), 'inconsistent standby SIM samples')
        mode, _, state = rows[-1].group(2, 3, 4)
        modem = ('Starting power=None', 'Inactive power=PowerOn', 'Normal power=PowerOn')[int(mode)]
        name, label = (('ModemNotReady', 'None'), ('Ok', 'Ready'), ('PINRequired', 'PinRequired'),
                       ('PUKRequired', 'Blocked'))[int(sim)]
        net, service, registration, coverage = (
            ('None', 'None', 'Unknown', 'Unknown'),
            ('Registered', 'Normal', 'Home', 'FullService'),
            ('Registered', 'Normal', 'Roaming', 'FullService'),
            ('Pending', 'None', 'Searching', 'NoCoverage'),
            ('Rejected', 'NoCoverage', 'Rejected', 'NoCoverage'),
            ('NoSelected', 'NoCoverage', 'NoCoverage', 'NoCoverage'),
        )[int(state)]
        if mode == '1':
            net, service, registration, coverage = 'PowerOff', 'NoCoverage', 'NoCoverage', 'NoCoverage'
        expected.append(f'HAL phase=final {prefix}{name} modem={modem} phonet=None radios={radios} '
                        f'card={label} net={net} service={service} registration={registration} coverage={coverage}')
    else:
        require(any(r[4] == '1' and int(r[5]) > 0 for r in rows), 'missing daily home signal')
        labels[1:1] = ['Daily snapshot', 'Daily refresh']
    for phase in (() if standby else ('snapshot', 'refresh', 'final')):
        recent = [row for row in rows if row.start() < text.find('HAL phase='+phase+' ')]
        require(recent and recent[-1][4] == '1' and status['nas' if phase == 'snapshot' else 'nas_late'].get('roaming') == 'no',
                'no home registration before '+phase)
        expected.append(f'HAL phase={phase} '+prefix+f'Ok modem=Normal power=PowerOn phonet=None radios={radios} '
                        'card=Ready net=Registered service=Normal registration=Home coverage=FullService')
    require(re.findall(r'^HAL .+$', text, re.M) == expected and '[OK] Lock plugin rc=0\n'+plugin in text and
            all('[OK] '+label+' rc=0\n'+row in text for label, row in zip(
                labels, (initial, *expected[2:]), strict=True)),
            'wrong daily SSC, SIM1 or CSNet readback')
    return dict(sim='absent' if standby == 'absent' else name,
                registered=rows[-1][4] in ('1', '2'), csnet=True, samples=len(times), first_ms=times[0],
                last_ms=times[-1], max_gap_ms=max(b-a for a, b in zip(times, times[1:])))


def check_bluetooth(text, once, bluetooth, *, wlan=False):
    import bluetooth739
    modules = bluetooth739.extra(bluetooth, wlan=wlan)
    lines = re.findall(r'^module /modules/('+'|'.join(map(re.escape, bluetooth739.MODULES))+r')\.ko (.+)$', text, re.M)
    require(lines == [(n, 'loaded') for n in modules], 'wrong Bluetooth driver load order')
    samples = [f'HCI phase={p} error=0 bus=3 up=1 running=1 raw=0' for p in ('started', 'final')]
    if bluetooth:
        setup = once('HCI setup=', r'[01]')
        samples.insert(1, 'HCI setup='+setup[0])
    require(re.findall(r'^HCI .+$', text, re.M) == (samples if bluetooth else []),
            'unpowered or unexpected Bluetooth controller')


def wireless_receipt(text, owners, process, once, *, daily, bluetooth=False, overlay=False, preview=False):
    icd = owners[ICD][1]
    plugins = [('Policy', r'libicd_policy_one\.so'), ('Network', r'libicd_network_wlan\.so')]
    if daily:
        plugins.append(('GPRS', r'libicd_network_gprs\.so'))
    require(owners[CELL][1] < icd and all(
        process('Internet'+role, NETWORK_JOBS[ICD][1], 1000, lib) == icd
        for role, lib in plugins), 'wrong live ICD owner or plugins')
    stamp = once('NETWORK event=', r'(\d+\.\d{2}) NETWORKS_STARTED')
    if overlay:
        # DEVICE_LOCK_DONE starts group-networks. Sample its own post-start
        # entry, before either daemon, and the successful NETWORKS_STARTED.
        done = once('NETWORK begin=', r'(\d+\.\d{2})')
        start = once('CELL_WAIT ', r'first_boot=1 start=(\d+) deadline=\d+ check=\d+ stamp=\d+ root=1 allowed=1')
        require(daily and bluetooth and (WLAN in owners) != preview and not re.search(r'^(?:CELL |FIFO VIDEO_END=)', text, re.M) and
                0 < int(start[1]) < int(done[1].replace('.', ''))*10, 'stale or mixed network startup')
        begin = ['NETWORK begin='+done[0]]
    else:
        done = once('CELL ', r'cell=.+ done=(\d+\.\d{2})')
        begin = []
    delay = (int(stamp[1].replace('.', ''))-int(done[1].replace('.', '')))*10
    if preview:
        require(overlay and daily and bluetooth and owners[CELL][1] < owners[BLUETOOTH][1] < icd,
                'wrong preview network owners')
        check_bluetooth(text, once, False)
        idle = (f'bluetooth={owners[BLUETOOTH][1]} adapters=0 powered=0 icd={icd} names=4 other=0 '
                'active=0 wlancond=0 context=disconnected')
        require(980 <= delay < 62_000 and re.findall(r'^NETWORK .+$', text, re.M) == [
                *begin, 'NETWORK event='+stamp[0], 'NETWORK phase=started '+idle, 'NETWORK phase=final '+idle]
                and '[OK] Networks final rc=0\nNETWORK phase=final '+idle+'\n' in text and
                0 <= text.find('MPI cell-wait=observed ') < text.index('NETWORK begin=') <
                text.index('NETWORK phase=final ') < text.find('UP init=final '),
                'unexpected activity in resident radio preview')
        return dict(delay_ms=delay, icd=icd, wlancond=False, gprs=False, adapters=0,
                    powered=False, context='disconnected')
    suffix = f'icd={icd} names=4 other=0 wlancond=1'
    managed = WLAN in owners
    require(managed == ('MOBILE wlan-ready\n' in text), 'wrong WLAN startup path')
    if managed:
        require(daily and bluetooth and owners[WLAN][1] != icd, 'wrong WLAN job')
        suffix += f' wlan_pid={owners[WLAN][1]}'
    if bluetooth:
        bluez = owners[BLUETOOTH][1]
        require(daily and owners[CELL][1] < bluez < icd, 'wrong live Bluetooth owner')
        check_bluetooth(text, once, True, wlan=True)
        suffix = f'bluetooth={bluez} adapters=1 powered=1 '+suffix
    else:
        require(not re.search(r'^(?:HCI |(?:PROCESS|OWNER) BlueZ )', text, re.M), 'unexpected BlueZ')
    require(980 <= delay < 62_000 and re.findall(r'^NETWORK .+$', text, re.M) == [*begin, 'NETWORK event='+stamp[0],
            'NETWORK phase=started '+suffix, 'NETWORK phase=final '+suffix] and
            '[OK] Networks final rc=0\nNETWORK phase=final '+suffix+'\n' in text,
            'wrong live network group or duplicate ICD owner')
    absent = daily and '\nBASEBAND cellular=absent\n' in text
    clients = ('MOBILE profile\n', 'MOBILE icd2\n', 'MOBILE libconic\n') if daily else (
               'WCN_STA services=1\n', 'WCN_STA owners=1\n')
    if managed:
        # Group completion is independent of registration and packet use.
        # The driver can attach before or after NETWORKS_STARTED.
        clients = ()
    elif absent:
        require(bluetooth and 'MOBILE wlan-started\n' in text and 'MOBILE profile\n' not in text,
                'wrong no-card ICD clients')
        clients = ()
    order = (('MPI cell-wait=observed ', 'NETWORK begin=', 'NETWORK event=', 'NETWORK phase=final ', 'UP init=final ')
             if overlay else ('FIFO VIDEO_END=', *clients, 'NETWORK event=', 'NETWORK phase=final ', 'CELL cell='))
    points = [text.find(s) for s in order]
    require(min(points) >= 0 and points == sorted(points), 'wrong live ICD client order')
    gprs = 'MOBILE profile\n' in text if managed else daily and not absent
    result = dict(delay_ms=delay, icd=icd, wlancond=True, gprs=gprs)
    if bluetooth:
        result.update(adapters=1, powered=True)
    return result


def network_receipt(text, owners, process, once, *, cellular, bluetooth=False):
    """The group emits the event even if either service failed. Verify both replies twice."""
    bluez, icd = (owners[name][1] for name in NETWORK_JOBS)
    check_bluetooth(text, once, bluetooth)
    require(owners[CELL][1] < bluez < icd and
            process('InternetPolicy', NETWORK_JOBS[ICD][1], 1000, r'libicd_policy_one\.so') == icd and
            process('InternetNetwork', NETWORK_JOBS[ICD][1], 1000, r'libicd_network_wlan\.so') == icd,
            'wrong network start order or ICD plugins')
    if cellular:
        require(process('InternetGPRS', NETWORK_JOBS[ICD][1], 1000, r'libicd_network_gprs\.so') == icd,
                'missing GPRS plugin')
    stamp = once('NETWORK event=', r'(\d+\.\d{2}) NETWORKS_STARTED')
    done = once('CELL ', r'cell=.+ done=(\d+\.\d{2})')
    delay = (int(stamp[1].replace('.', ''))-int(done[1].replace('.', '')))*10
    require(980 <= delay < 10000, 'wrong network group delay')
    adapters = f'adapters={int(bluetooth)} powered={int(bluetooth)}'
    require(re.findall(r'^NETWORK phase=\w+ bluetooth=\d+ (adapters=\d+ powered=\d+) ', text, re.M)
            == [adapters, adapters], 'wrong BlueZ adapter count or power state')
    reply = (f'bluetooth={bluez} {adapters} icd={icd} names=4 other=0 '
             'active=0 wlancond=0 context=disconnected')
    require(re.findall(r'^NETWORK .+$', text, re.M) == [
            'NETWORK event='+stamp[1]+' NETWORKS_STARTED',
            'NETWORK phase=started '+reply, 'NETWORK phase=final '+reply] and
            '[OK] Networks final rc=0\nNETWORK phase=final '+reply+'\n' in text and
            text.index('FIFO VIDEO_END=') < text.index('NETWORK event=') < text.index('NETWORK phase=final ') <
            text.index('CELL cell='), 'missing retail network owners or stale reply')
    return dict(delay_ms=delay, adapters=int(bluetooth), powered=bluetooth,
                icd_active=0, context='disconnected')


def check_memory_subscription(once):
    memory = once('SETUP memory=', r'(\d+) used=(\d+) watch=(\d+) system=(\d+)')
    total, used, threshold, system = map(int, memory.groups())
    require(0 < used <= total and threshold == total // 100 * 85 and
            system == total // 100 * 90, 'wrong memory subscription')


def setup_receipt(text, setup, owners, process, once, *, mission_acl=False, overlay=False):
    """Check both original branches independently of the completion event."""
    from core.pr13.first_use import APPLICATIONS, FEED
    fresh = setup == 'fresh'
    once('SETUP suw-check=', 'yes' if fresh else 'no')
    once('SETUP marker=', str(int(fresh)))
    once('[OK] First use ', 'rc=0')
    bus = re.findall(r'^SETUP bus=(\S+) pid=(\d+) other=0$', text, re.M)
    peers = {n: int(p) for n, p in bus}
    from core.pr13.first_use import SESSION_NAMES
    expected = (set(SESSION_NAMES) - {'org.freedesktop.Telepathy.ChannelDispatcher'}) | {
        'com.nokia.icd_ui', 'com.nokia.FeedEngine'}
    require(len(bus) == text.count('\nSETUP bus=') == len(expected) and peers.keys() == expected,
            'wrong first-use peers')

    def stamp(s):
        return int(s.replace('.', '')) * 10

    start = stamp(once('NETWORK event=', r'(\d+\.\d{2}) NETWORKS_STARTED')[1])
    if fresh:
        once('SETUP memory=', '[-] used=- watch=- system=-')
        launch = once('SETUP start-suw=', r'(\d+\.\d{2}) (\d+\.\d{2}) ([123])')
        wizard = process('Wizard', '/usr/bin/mstartup', 1000)
        require(peers.get('com.nokia.mstartup') == wizard and sum(v for n, v in peers.items() if n not in boot.CHERRY_NAMES) == wizard and
                start <= stamp(launch[1]) <= stamp(launch[2]) and
                not re.search(r'^PROCESS (?:Sync|Dialogs|Mission(?:Launcher)?|ApplicationLife|FeedEngine|'
                              r'ActiveSync|MessageServer|Notifications) ', text, re.M) and
                not re.search(r'^SETUP (?:nw-|MSTARTUP_DONE|NETWORK_APPS_STARTED|qmf-gate|fajita-result-)', text, re.M),
                'premature network application or missing wizard')
        return dict(branch=setup, wizard=wizard, launch_ms=stamp(launch[2])-start, completed=False)
    require('SETUP start-suw=' not in text and peers.get('com.nokia.mstartup') == 0, 'unexpected wizard launch')
    done, end = [stamp(once('SETUP '+n+'=', r'(\d+\.\d{2}) '+n)[1]) for n in SETUP_EVENTS.values()]
    launches = {}
    for n in APPLICATIONS:
        row = once('SETUP nw-'+n.split('/')[-1]+'=', r'(\d+\.\d{2}) (\d+) 0')
        launches[n] = stamp(row[1]), int(row[2])
    times, pids = zip(*launches.values())
    require(start <= done <= times[0] and list(times) == sorted(times) and times[2]-times[1] >= 990 and
            end-times[-1] >= 990 and list(pids) == sorted(set(pids)) and pids[0] > 1,
            'wrong network application order or timing')
    libc = re.escape(OVERLAY_FIFO_LIBC if overlay else 'libc.so.6')
    for job in ('xsession/conndlgs', 'xsession/applifed'):
        pid = launches[job][1]
        once('PROCESS Invoker /usr/bin/invoker pid='+str(pid)+' ', f'QtGui=0 {libc}=1 emulation=0')
        once('OWNER Invoker pid='+str(pid)+' ', 'uid=1000 gid=1000')
    require(not re.search(r'^PROCESS (?:Wizard|ActiveSync|MessageServer|Notifications) ', text, re.M),
            'unexpected first-use or idle account process')
    require(peers.get('com.nokia.FeedEngine') == owners[FEED][1] == launches[FEED][1] and
            peers.get('com.meego.msyncd') == process('Sync', '/usr/bin/msyncd', 1000) == pids[0] and
            peers.get('com.nokia.icd_ui') == peers.get('com.nokia.conndlgs.launch') ==
            process('Dialogs', '/usr/bin/applauncherd.bin', 1000, '/usr/bin/conndlgs') and
            peers.get('org.freedesktop.Telepathy.MissionControl5') ==
            peers.get('org.freedesktop.Telepathy.AccountManager') ==
            process('Mission', '/usr/lib/telepathy/mission-control-5', 1000),
            'wrong network application owner')
    if mission_acl:
        require(process('MissionACL', '/usr/lib/telepathy/mission-control-5', 1000, r'libfajita-call-mc\.so')
                == peers['org.freedesktop.Telepathy.MissionControl5'], 'wrong Mission Control adapter owner')
    once('SETUP qmf-gate=', '0 skip')
    # Stock --check calls exit(5) on the no-account path. Keep the Upstart
    # failure receipt distinct from a successful stop or a missing binary.
    once('SETUP fajita-result-active-syncd=', r'failed 5 *')
    for n in ('messageserver', 'ombengine'):
        once('SETUP fajita-result-'+n+'=', 'ok *')
    require('SETUP fajita-result-applifed=' not in text, 'applifed stopped')
    require(process('MissionLauncher', '/usr/bin/mission-control', 1000) == pids[2] and
            all(not peers[n] for n in ('com.nokia.asdbus', 'com.ovi.mb.notifications', 'com.nokia.omb')),
            'unexpected idle account service')
    process('ApplicationLife', '/usr/bin/applauncherd.bin', 1000, '/usr/bin/applifed.x')
    check_memory_subscription(once)
    return dict(branch=setup, completed=True, applications=list(launches), elapsed_ms=end-start)


def startup_receipt(setup, session_pid, once):
    """Join job publications to the unprivileged system-bus observer."""
    once('SETUP session-published=', f'xsession/dbus {session_pid}')
    once('SETUP runlevel-published=', 'xsession 2')
    record = once('SETUP startup-signals=', r'pid=(\d+) (.+)')
    observer = int(record[1])
    require(1 < observer < session_pid, 'startup observer did not precede session bus')
    expected = dict(session_started='-', runlevel_switch_done='2')
    if setup == 'configured':
        expected.update(desktop_visible='-', base_boot_done='-', init_done='2')
    senders, observed = set(), {}
    for item in record[2].split(' '):
        row = re.fullmatch(r'([a-z_]+)=(:\d+\.\d+)/(-|2)', item)
        require(row and row[1] not in observed and row[2] not in senders and expected.get(row[1]) == row[3],
                'duplicate or invalid startup signal')
        observed[row[1]] = original.STARTUP_SIGNALS[row[1]]
        senders.add(row[2])
    # The stock desktop job queues DESKTOP_VISIBLE before dbus-send.
    # Its signal and the end of the desktop group can race other jobs.
    order = list(observed)
    require(observed.keys() == expected.keys() and order[0] == 'session_started' and
            ('init_done' not in observed or order.index('base_boot_done') < order.index('init_done')),
            'missing or out-of-order startup signal')
    return observer, observed


def boot_receipt(text, setup, owners, process, once, *, startup_signals=False):
    """Check the joins, the user applications and the actual pidfd handoff."""
    visible = setup == 'configured'
    cherry = setup in ('fresh', 'cherry')
    launcher = owners[APP_LAUNCHER][1]
    once('SETUP cherry-check=', 'yes' if cherry else 'no')
    once('SETUP boot ', f'desktop={int(visible)} tutorial={int(visible)} cherry={int(cherry)} '
                        f'operator=0 launcher={launcher if visible else "-"}')

    def stamp(s):
        return int(s.replace('.', '')) * 10

    def optional(name, expected, pattern):
        key = 'SETUP '+name+'='
        if not expected:
            require('\n'+key not in text, 'premature '+name)
            return None
        return once(key, pattern)

    def event(name, expected):
        match = optional(name, expected, r'(\d+\.\d{2}) '+name)
        return stamp(match[1]) if match else None

    def launch(name, expected):
        match = optional(name, expected, r'(\d+\.\d{2}) (\d+\.\d{2}) 1')
        if match:
            begin, end = stamp(match[1]), stamp(match[2])
            require(begin <= end and end-begin <= 10000, 'bad first launch '+name)
            return begin, end

    optional('fajita-result-swipe-tutorial', visible, 'ok *')
    apps = setup != 'fresh'
    load = event('LOAD_LAUNCHER_DONE', True)
    network = event('NETWORK_APPS_STARTED', apps)
    operator = event('OPERATOR_STARTUP_DONE', apps)
    dialogs = event('CONNDLGS_READY', apps)
    decision = event('CHERRYUI_DONE', not cherry)
    swipe = event('SWIPE_TUTORIAL_DONE', visible)
    shown = event('DESKTOP_VISIBLE', visible)
    base = event('BASE_BOOT_DONE', visible)
    external = event('EXT_APPS_STARTED', visible)
    done = event('INIT_DONE', visible)
    optional('fajita-result-group-ext-apps', visible, 'ok *')
    optional('init-signal', visible and not startup_signals, '2')
    once('SETUP boot-complete=', str(int(visible)))
    normal = optional('launcher-normal', visible, rf'(\d+\.\d{{2}}) {launcher} BASE_BOOT_DONE')
    welcome = launch('start-cherry', setup == 'cherry')
    home = launch('start-desktop', visible)
    peers = {n: int(v) for n, v in re.findall(r'^SETUP bus=(\S+) pid=(\d+) other=0$', text, re.M)}
    if cherry:
        pid = process('Cherry', '/usr/bin/ovi-startup', 1000, r'libphoneactivation\.so')
        require(peers.get('com.nokia.cherry') == pid and peers.get('com.nokia.OviStartup') in (0, pid),
                'unexpected Cherry owner')
    else:
        require(not any(peers.get(n) for n in boot.CHERRY_NAMES) and 'PROCESS Cherry ' not in text,
                'unexpected Cherry process')
    if setup == 'tutorial':
        pid = process('Tutorial', '/usr/bin/swipe-tutorial', 1000, r'libQtDeclarative\.so')
        require(peers.get(boot.TUTORIAL_NAME) == pid, 'unexpected tutorial owner')
    else:
        require(not peers.get(boot.TUTORIAL_NAME) and 'PROCESS Tutorial ' not in text, 'unexpected tutorial')
    if apps:
        request = stamp(once('SETUP nw-conndlgs=', r'(\d+\.\d{2}) \d+ 0')[1])
        require(operator >= network and dialogs >= request and
                max(operator, dialogs) <= (welcome[0] if welcome else decision), 'wrong Cherry prerequisites')
    result = dict(visible=visible, operator_binary=False, init_done=visible)
    if visible:
        require(decision <= swipe <= home[0] <= home[1] <= shown and
                max(load, shown, network) <= base <= stamp(normal[1]), 'early desktop or launcher release')
        require(base + 3000 <= external <= done, 'early external group or init completion')
        result.update(ext_apps=0, ext_ms=external-base, init_ms=done-base, runlevel=2,
                      home_ms=home[1]-home[0], visible_ms=shown-network, base_ms=base-network,
                      launcher_ms=stamp(normal[1])-network)
    return result


def check_replay_gate(text, *, settings):
    marker = 'WM replay_after=INIT_DONE'
    gates = re.findall(r'^WM replay_after=.*$', text, re.M)
    require(gates == [marker] and text.index(marker) < text.find('UI_TEST '),
            'core replay began before init completion')
    if settings:
        import launcher
        matches = list(re.finditer('^'+re.escape(launcher.LAST_STANDBY)+r'[1-9]\d*$', text, re.M))
        require(len(matches) == 1 and matches[0].start() < text.index(marker),
                'Settings replay before final standby dispatch')


def offline_panel_lifecycle(meta):
    import pr13_layer
    return (meta.get('mode') == 'panel' and meta['pr13_overlay'].get('offline') is True
            and not daily_desktop(meta) and pr13_layer.lifecycle(meta))


def overlay_display_exit(text, *, replay, preview=False):
    """Either successful display child can start shutdown. Reap both exactly once."""
    def marker(prefix, value):
        rows = list(re.finditer('^'+re.escape(prefix)+r'(.*)$', text, re.M))
        require(len(rows) == 1 and rows[0][1] == value, 'invalid replay '+prefix)
        return rows[0].start()

    controls = marker('PANEL controls=', 'ready')
    bridge = marker('EXIT bridge=', '0')
    screen = marker('EXIT screen-service=', '0')
    final = marker('[OK] Modem final ' if preview else '[OK] Offline final ', 'rc=0')
    finished = marker('VIEWER_EXIT=', 'finished')
    first, second = sorted((bridge, screen))
    # screen-service reports controls after its first successful settings
    # exchange, independently of Home. Both processes must still be live.
    # No waitpid polling runs between the final HAL read and VIEWER_EXIT.
    if replay:
        require(marker('UI_CHECK ', 'isolated=1') < controls and
                0 <= text.find('UI_TEST image=0 ') < first, 'wrong replay display exit order')
    else:
        require(not re.search(r'^(?:UI_CHECK |UI_TEST )', text, re.M) and
                marker('MPI exit ', 'status=0 signal=0') < marker('EXIT startup-renderer=', '0') < first and
                marker('MODE desktop=', 'ready') < first, 'wrong panel display exit order')
    require(controls < first < final < finished and (second < final or finished < second),
            'wrong overlay display exit order')
    return 'EXIT bridge=0' if first == bridge else 'EXIT screen-service=0'


def replay_init_us(text):
    if re.search(r'^WM overlay_init_ms=', text, re.M):
        stamp = re.findall(r'^WM overlay_init_ms=(.*)$', text, re.M)
        require(len(stamp) == 1 and re.fullmatch(r'[1-9]\d{0,7}0', stamp[0]) and
                not re.search(r'^SETUP INIT_DONE=', text, re.M),
                'invalid or mixed OverlayFS INIT_DONE timestamp')
        return int(stamp[0])*1000
    done = re.findall(r'^SETUP INIT_DONE=(\d+\.\d{2}) INIT_DONE$', text, re.M)
    require(len(done) == 1, 'missing or repeated INIT_DONE timestamp')
    return int(done[0].replace('.', '')) * 10000


def check_replay_start(text, events):
    """The report is buffered. Compare device clocks as well as the bridge marker."""
    done = replay_init_us(text)
    times = [e['us'] for e in events if e['kind'] in ('step', 'image')]
    require(times and done <= min(times), 'scripted input or readback before INIT_DONE')
    clocks = re.findall(r'^WM clock=\w+ image=(\d+) utc=(\d+)$', text, re.M)
    if clocks:
        # The bridge reads whole UTC seconds just before each traced readback.
        images = {e['index']: e['us'] for e in events if e['kind'] == 'image'}
        require(len(clocks) == 2 and all(int(i) in images for i, _ in clocks),
                'missing clock readback in trace')
        (a, start), (b, end) = clocks
        elapsed = images[int(b)] - images[int(a)]
        require(abs(elapsed - (int(end) - int(start)) * 1_000_000) <= 1_000_000,
                'clock interval differs from replay trace')


def check_bus_sockets(text, overlay, system=None, session=None):
    """Tie both Unix listeners to the daemon PIDs in the worker's namespace."""
    expected = []
    if overlay:
        require(system and session and int(system) > 1 and int(session) > 1 and int(system) != int(session),
                'missing or aliased OverlayFS bus PID')
        for role, path, pid, owner in (('SystemBus', '/var/run/dbus/system_bus_socket', system, 0),
                                       ('SessionBus', '/tmp/bus', session, 1000)):
            expected.append(f'BUS_SOCKET {role} {path} mode=140777 uid={owner} gid={owner} '
                            f'peer={pid} peer_uid={owner} peer_gid={owner}')
    require(re.findall(r'^BUS_SOCKET.*$', text, re.M) == expected, 'wrong bus socket or listener')


def service_process(once, role, path, uid, module=r'[^ ]+'):
    row = once('PROCESS '+role+' ', re.escape(path)+r' pid=(\d+) QtGui=[01] '+module+'=1 emulation=0')
    pid = int(row[1])
    require(pid > 1, 'invalid service PID')
    once('OWNER '+role+' ', f'pid={pid} uid={uid} gid={uid}')
    return pid


def _overlay_launcher(report, pid, current):
    evidence = [line for line in report.lines if line.startswith('LAUNCHER_SIGNAL')]
    expected = [f'LAUNCHER_SIGNAL pid={pid} sent=1'] if current else []
    require(pid > 1 and evidence == expected and
            not re.search(r'^(?:EXIT applauncherd=|REJOIN job=xsession/applauncherd\b)', report.text, re.M),
            'missing, replaced or misdirected original launcher')
    if current:
        report.order('UP end=session', 'LAUNCHER_SIGNAL ', 'UP init=final ')


def _overlay_receipt(text, meta):
    """The retail group owns its events. No synthetic launch files exist."""
    import audit_pr13
    import pr13_layer
    import retail_ui

    replay = retail_ui.replay_case(meta) if retail_ui.configured_replay(meta) else None
    if meta.get('power_check'):
        replay = 'power'
    standby = meta['pr13_overlay'].get('boot_files') == 1
    daily = daily_desktop(meta)
    require(standby or not (replay or daily), 'incomplete overlay image')
    require(not re.search(r'^(?:SETUP (?!memory=|marker=|boot-complete=|boot |bus=)|'
                          r'DESK (?:ready |normal |stopped )|\[OK\] Desktop Home launch )', text, re.M),
            'unexpected synthetic overlay startup evidence')
    import launcher
    owners, final, details = audit_pr13.overlay_session(text, replay=replay, standby=standby, daily=daily,
                                                       lifecycle=pr13_layer.lifecycle(meta), preview=resident_desktop(meta),
                                                       call_standby=launcher.standby_call(meta))
    # Tie both launch jobs and the video consumer to the same completed
    # session as bootcount. The two bus replies were matched to the
    # supervised celluid and devicelockd processes by overlay_job_receipt.
    require(all(final[name] == 'start/running' for name in (
        *LAUNCHES, *SIGNALS, boot.START_DESKTOP, boot.INIT_DONE)) and
        re.findall(r'^SETUP boot-complete=(.*)$', text, re.M) == ['1'],
        'missing retail UI launch or boot completion')
    result = dict(guest_pid=1, services=list(owners), jobs_stopped=len(final),
                  clipboard_recovery=False, media_binds=False, overlay=True,
                  setup=dict(branch='configured', completed=True, standby=standby),
                  boot=dict(visible=True, init_done=True), feedback_owner=owners['xsession/immvibed'], **details)
    if replay:
        done = replay_init_us(text)
        start = re.findall(r'^CELL_WAIT first_boot=1 start=(\d+) ', text, re.M)
        require(len(start) == 1 and 0 < int(start[0])*1000 < done, 'stale retail INIT_DONE')
        result['replay_after'] = 'INIT_DONE'
    return result


def receipt(text, meta):
    """Match initctl's view, kernel namespace IDs, mappings and the two bus observers."""
    hal = meta.get('upstart') in HAL_MODES
    cell = meta.get('upstart') in CELL_MODES
    fifo = meta.get('upstart') in FIFO_MODES
    ohm = meta.get('upstart') in OHM_MODES
    wireless = live_icd(meta)
    daily = wireless and meta['hardware']['wcn739'] == 'daily'
    networks = wireless or bluetooth_jobs(meta)
    from core.pr13.first_use import APPLICATIONS, START, WIZARD, FEED
    setup = meta.get('pr13_setup')
    fresh = setup == 'fresh'
    startup_signals = STARTUP_CONF in meta.get('entries', {})
    require((not startup_signals or setup) and startup_signals ==
            bool(re.search(r'^SETUP (?:startup-signals|session-published|runlevel-published)=', text, re.M)),
            'wrong startup signal receipt generation')
    require(bool(re.search(r'^SETUP ', text, re.M)) == bool(setup), 'wrong setup evidence generation')
    if not networks:
        require(not re.search(r'^(?:HCI (?:setup=|phase=)|NETWORK |(?:PROCESS|OWNER) (?:BlueZ|Internet(?:Network|Policy|GPRS)?) )',
                              text, re.M), 'unexpected network group report')
    if meta.get('upstart') not in EARLY_CELL:
        require(not re.search(r'^(?:CELLULAR |TRANSITION |\[OK\] Reception )', text, re.M),
                'unexpected cellular transition')
    if not daily and meta.get('upstart') not in (LIVE_MODEM, *EARLY_CELL):
        require(not re.search(r'^(?:SERVING |(?:PROCESS|OWNER) SSCDriver |HAL phase=refresh |\[OK\] Modem refresh )',
                              text, re.M), 'unexpected live serving report')
    if not daily and meta.get('upstart') not in MODEM_MODES:
        require(not re.search(r'^(?:(?:PROCESS|OWNER) UIM |HAL phase=snapshot |\[OK\] Modem snapshot )',
                              text, re.M), 'unexpected SIM observation')
    policy_test = meta.get('upstart') in SERVICE_RECOVERY
    if not hal:
        require(not re.search(r'^(?:HAL |WM (?:flight_decline|sim_banner_ms)=|(?:PROCESS|OWNER) (?:CellularNetwork|ModemState|OfflineRadio|LockAngle) )',
                              text, re.M), 'unexpected offline state provider')
    overlay = 'pr13_overlay' in meta
    require(len(re.findall(r'^CELL ', text, re.M)) == int(cell and not overlay), 'wrong UI startup trace')
    expected_fifo = ['reader'] if overlay else ['reader', 'VIDEO_END'] if fifo else []
    require(re.findall(r'^FIFO ([^=\n]*)', text, re.M) == expected_fifo, 'unexpected FIFO trace')
    if not fifo or meta.get('probe') != 'media':
        require(not re.search(r'^(?:GALLERY |EXIT GalleryWatch=)', text, re.M), 'unexpected Gallery trace')
    if not ohm:
        require(not re.search(r'^(?:OHM (?:peer|forwarded)=|PROCESS OHM(?:Startup|Transport) )', text, re.M),
                'unexpected OHM event transport')
    if not (policy_test and ohm):
        require(not re.search(r'^(?:KEYS |OHM playback=)', text, re.M), 'unexpected recovery observation')
    if not policy_test:
        require(not re.search(r'^(?:POLICY (?:restarted|reopened)=|(?:PROCESS|OWNER) Renewed)', text, re.M),
                'unexpected policy restart')
    rejoin = meta.get('upstart') in GRAPHICS_RECOVERY
    if not rejoin:
        require(not re.search(r'^(?:REJOIN |(?:PROCESS|OWNER) (?:Recovered|RestartedKeyboard|RestartedRaster|InitialKeyboard|InitialRaster))', text, re.M),
                'unexpected graphics restart')
    policy = meta.get('upstart') in POLICY_MODES
    shell = meta.get('upstart') in SHELL_MODES
    desktop = shell or meta.get('upstart') == 'desktop'
    haptics = shell and (meta.get('feedback') is True or meta.get('probe') == 'feedback')
    if not desktop:
        require(not re.search(r'^DESK ', text, re.M), 'unexpected desktop handoff')
    if not desktop and meta.get('upstart') != 'system':
        require(not re.search(r'^(?:SESSION (?:published|cleared)|DSME peer|SENSOR input)=', text, re.M),
                'unexpected system handoff')
    if not overlay:
        check_bus_sockets(text, False)
        require(not re.search(r'^(?:WM overlay_init_ms=|CELL_WAIT |MPI cell-wait=)', text, re.M),
                'unexpected overlay observations')
    if 'upstart' not in meta:
        require(not overlay, 'OverlayFS requires Upstart')
        require(not re.search(r'^(UP |(?:PROCESS|OWNER) Upstart)', text, re.M), 'unexpected Upstart session')
        return
    check_mode(meta)
    if overlay:
        return _overlay_receipt(text, meta)

    def once(prefix, pattern):
        lines = re.findall('^'+re.escape(prefix)+r'(.*)$', text, re.M)
        row = len(lines) == 1 and re.fullmatch(pattern, lines[0])
        require(row, 'missing or invalid '+prefix)
        return row

    def process(role, path, uid, module=r'[^ ]+'):
        return service_process(once, role, path, uid, module)

    init = process('Upstart', '/sbin/init', 0, r'libnih\.so\.1')
    require(init == process('UpstartBus', '/sbin/init', 0, r'libnih-dbus\.so\.1'),
            'inconsistent init mappings')
    system = desktop or meta['upstart'] == 'system'
    sound = hal and supervised_audio(meta)
    services = DESKTOP if desktop else HANDOFF if system else SERVICES
    groups = DESKTOP_GROUPS if desktop else SYSTEM_GROUPS if system else GROUPS
    if shell:
        services = (AUDIO_JOBS if sound else HAL_JOBS if hal else CELL_JOBS if cell else FIFO_JOBS if fifo else OHM if ohm else POLICY if policy else SHELL) | (FEEDBACK if haptics else {})
        groups = (*SHELL_GROUPS, PLAYER, PLAYER_RESULT)
        if fifo:
            groups += (VIDEO_END,)
        if wireless_desktop(meta) and not daily:
            groups += (DIALOGS_READY,)
        if cell:
            groups += (*LAUNCHES, LOCK_DONE)
        if hal:
            groups += ('group-hal',)
    if setup:
        groups += (*boot.JOBS, CHERRY_STOP, STARTUP_MONITOR if startup_signals else INIT_SIGNAL, *BOOT_EVENTS)
        if session_activation(meta):
            groups += (original.TRACKER_STOP, TRACKER_RESULT)
        groups += (START, WIZARD, WIZARD_STOP, VKB, *SETUP_EVENTS, *SETUP_STOPS, *(n for n in APPLICATIONS if n != FEED or fresh))
        if fresh:
            services.pop(FEED)
    initial_count = len(services)
    managed = original.WLAN_JOB in meta.get('sources', {})
    if networks:
        services = services | (NETWORK_JOBS if bluetooth_jobs(meta) else {ICD: NETWORK_JOBS[ICD]})
        groups += (NETWORK_GROUP, NETWORK_EVENT)
        if managed:
            if resident_desktop(meta):
                groups += (WLAN,)  # No WLAN permit on USB rehearsal.
            else:
                services |= WLAN_JOBS
    routes = BUS_NAMES | {'ohmd': 'system org.freedesktop.ohm', CONTEXT: 'system com.nokia.policy.pcfd',
                          'dsme': 'system com.nokia.dsme', 'mce': 'system com.nokia.mce',
                          'sensord': 'system com.nokia.SensorService',
                          'xsession/mcompositor': 'session org.maemo.mcompositor.context'}
    if sound:
        routes.update({audio.TONE: 'system '+audio.TONES, audio.PULSE: 'system org.pulseaudio.Server'})
    modules = {audio.TONE: r'libpulse-mainloop-glib\.so\.0', audio.PULSE: r'libpulsecore-0\.9\.19\.so',
               'csd': r'libcsd-sim1\.so', 'sscd': r'libisi\.so\.1',
               CELL: r'libcellular-qt\.so\.1', DEVLOCK: r'libMssfCryptoQt\.so\.0',
               FIFO: r'libc\.so\.6',
               'ohmd': r'libohm_resource\.so', 'dbus': r'libexpat\.so', 'xsession/dbus': r'libexpat\.so',
               'dsme': r'/lib/dsme/dbusproxy\.so', 'mce': r'/usr/lib/mce/modules/libdisplay\.so',
               'sensord': r'libsensorfw\.so\.1', 'xomap': r'dummy_drv\.so',
               'xsession/mcompositor': r'libmcompositor\.so\.1',
               'xsession/meego-im-uiserver': r'libmeego-keyboard\.so',
               'xsession/mthome': r'libfajita-paint\.so'}
    modules.update({THEME: r'libQtSvg\.so\.4', APP_LAUNCHER: r'libapplauncherd\.so',
                    SYSUI: r'libsysuid-screenlock-nokia\.so', 'xsession/immvibed': r'pparam_Maemo_RM-696\.so',
                    'xsession/ngfd': r'libngfd_dbus\.so', 'xsession/mfeedbackd': r'libmeegofeedback-vibra\.so'})
    modules.update({TIMED: r'libtimed\.so\.0', CONTEXT: r'libcontextprovider\.so\.0', KEYS: r'libQtNetwork\.so\.4'})
    modules.update({BLUETOOTH: r'libbluetooth\.so\.3', WLAN: r'libnl\.so\.1', ICD: r'libconnsettings\.so\.0'})
    seen = [init]
    if not system:
        seen.extend(process(role, '/bin/dbus-daemon', 1000) for role in ('SystemBus', 'SessionBus'))
    owners = {}
    for name, (role, program) in services.items():
        if rejoin and role == 'Keyboard':
            role = 'InitialKeyboard'
        pid = process(role, program, 0 if name == FIFO else 1002 if name == audio.PULSE else 1000, modules.get(name, r'[^ ]+'))
        if name in routes:
            once('BUS '+routes[name]+' ', f'pid={pid} other=0')
        first = 'final' if name in NETWORK_JOBS or name == WLAN or (setup and name == FEED) else 'session'
        row = once('UP owner='+first+' job='+name+' ', rf'outer=(\d+) inner=(\d+) parent={init}')
        outer, inner = int(row[1]), int(row[2])
        require(outer > 1 and pid == (inner if system else outer), 'wrong PID view '+name)
        seen.append(outer)
        owners[name] = outer, inner
    if sound:
        server = owners[audio.PULSE][1]
        require(owners['dsme'][1] < server < owners['csd'][1] and
                owners['xsession/smartsearch'][1] < owners[audio.TONE][1] and
                process('StreamRestore', AUDIO_JOBS[audio.PULSE][1], 1002, r'module-stream-restore\.so') == server and
                process('AudioRouting', '/sbin/mce', 1000, r'libaudiorouting\.so') == owners['mce'][1] and
                text.find('UP control=samples ') < text.find('AUDIO pr13=') < text.find('UP control=desktop '),
                'unconfirmed original audio handoff')
    if ohm:
        daemon = owners['ohmd'][1]
        once('BUS system org.maemo.resource.manager ', f'pid={daemon} other=0')
        once('BUS session org.maemo.Playback.Manager ', f'pid={daemon} other=0')
        once('OHM peer=', f'{daemon} uid=1000 gid=1000')
        once('OHM forwarded=', '1')
        require(process('OHMTransport', OHM['ohmd'][1], 1000, r'libfajita-ohm-event\.so') == daemon and
                process('OHMStartup', OHM['ohmd'][1], 1000, r'libohm_upstart\.so') == daemon and
                process('PlaybackPolicy', OHM['ohmd'][1], 1000, r'libohm_media\.so') == daemon and
                re.findall(r'^\[OK\] OHM owner rc=0\n(\d+)$', text, re.M) == [str(daemon)] and
                text.find('UP end=devices') < text.find('[OK] OHM owner') < text.find('UP control=ohm ') and
                text.find('UP end=desktop') < text.find('OHM peer=') < text.find('OHM forwarded=') <
                text.find('UP control=welcome '),
                'OHM did not own the policy chain before desktop launch')
        for role, lib in (('KeyTransport', r'libfajita-qmkeys\.so'), ('KeyClient', r'libqmsystem2\.so\.1'),
                          ('VolumeBar', r'libsysuid-volume-nokia\.so')):
            require(process(role, OHM[SYSUI][1], 1000, lib) == owners[SYSUI][1], 'wrong sysuid key owner')
    if system:
        once('SESSION published=', f"{owners['xsession/dbus'][1]} address=1")
        once('DSME peer=', f"{owners['dsme'][1]} uid=1000 gid=1000")
        once('Heartbeat pid=', str(owners['dsme'][1]))
        once('SESSION cleared=', '1')
        once('SENSOR ready=', r'1 wait=\d+')
        accel = once('DSP accelerometer=', r'input([0-9]|1[0-5])/event\1')
        once('SENSOR input=', f'{accel[1]} poll=1')
        ordered = list(CELL_JOBS if hal else services)[:17 if ohm else 16 if policy else 13 if shell else 10 if desktop else 6]
        order = [owners[name][1] for name in ordered]
        require(order == sorted(order), 'wrong system start order')
    require(len(set(seen)) == len(seen) and len({i for _, i in owners.values()}) == len(owners) and
            min(i for _, i in owners.values()) > 1, 'duplicate or invalid service owner')
    if desktop:
        x, wm, ime, home = [owners[name][1] for name in GRAPHICS]
        for (name, (_, program)), count in zip(GRAPHICS.items(), (3, 2, 0, 1), strict=True):
            once('DESK job='+name+' ', f'pid={owners[name][1]} group=ui channels={count}')
        require(process('Swipe', GRAPHICS['xsession/mcompositor'][1], 1000, r'libnokiaswipeextension\.so') == wm and
                process('XInput', GRAPHICS['xomap'][1], 1000, r'mtev\.so') == x and
                process('InitialRaster' if rejoin else 'KeyboardRaster', GRAPHICS['xsession/meego-im-uiserver'][1], 1000,
                        r'libfajita-raster\.so') == ime, 'inconsistent desktop modules')
        once('X pid=', rf'{x} Home pid={home} bridge pid=\d+')
        if not rejoin:
            once('WM start=', rf'{wm} renderer=\d+ hub=\d+')
        ready = int(once('DESK ready ms=', r'(\d+)')[1])
        welcome = int(once('MPI welcome=', r'1 ms=(\d+)')[1])
        startup_audio.check_welcome(welcome, first_boot=bool(setup))
        require(0 < ready < welcome and (not setup or welcome-ready >= 3000+boot.FIRST_BOOT_EXTRA_MS), 'incorrect group-desktop event timing')
        require(all(owners[n][1] > home for n in list(SERVICES)[1:] if n in owners), 'session work preceded Home')
    if shell:
        player = process('Startup', ANIMATION[PLAYER][1], 1000, r'libGLESv2\.so')
        row = once('DESK player ', rf'outer=(\d+) inner={player} parent={init}')
        require(int(row[1]) > 1 and int(row[1]) not in seen and player not in {i for _, i in owners.values()},
                'invalid player identity')
        seen.append(int(row[1]))
        if fifo:
            reader = owners[FIFO][1]
            once('FIFO reader=', f'{reader} pipe=1')
            once('FIFO VIDEO_END=', f'{reader} player={player}')
            require(owners['ohmd'][1] < reader < owners[TIMED][1] and
                    text.find('DESK job='+PLAYER+' ') < text.find('FIFO reader=') < text.find('UP end=player') and
                    text.find('MPI welcome=1 ') < text.find('FIFO VIDEO_END=') < text.find('DESK stopped '),
                    'wrong FIFO event order')
        if cell:
            startup_metrics = launch_receipt(text, once)
            if meta['upstart'] in EARLY_CELL:
                require(startup_metrics['cell_attempt'] == startup_metrics['lock_attempt'] == 1 and
                        max(startup_metrics[k] for k in ('cell_ms', 'lock_ms', 'done_ms')) < CELL_WAIT_MS,
                        'Cell UI or device lock missed its initial launch window')
            for name in (DEVLOCK, CELL):
                role = services[name][0]
                require(re.findall(r'^\[OK\] '+role+r' owner rc=0\n(\d+)$', text, re.M) ==
                        [str(owners[name][1])], 'wrong session bus owner '+role)
            require(owners[KEYS][1] < owners[DEVLOCK][1] < ime < home < owners[CELL][1] <
                    min(owners[n][1] for n in (FEEDBACK if haptics else list(SERVICES)[1:])),
                    'wrong device lock or Cell UI prestart order')
        once('MPI start=', rf'{player} renderer=\d+')
        once('DESK stopped ', 'ok=1 gone=1 requested=1')
        once('MPI reaped=', '1')
        once('THEME pid=', f'{owners[THEME][1]} ready=1')
        once('System UI pid=', str(owners[SYSUI][1]))
        once('LAUNCHER pid=', f'{owners[APP_LAUNCHER][1]} ready=1')
        once('DESK normal pid=', f'{owners[APP_LAUNCHER][1]} sent={0 if setup else 1}')
        once('DESK job='+PLAYER+' ', f'pid={player} group=default channels=2')
        extra = {THEME: 'default', APP_LAUNCHER: 'apps', SYSUI: 'ui'}
        if policy:
            timed = owners[TIMED][1]
            require(process('TimeDevice', POLICY[TIMED][1], 1000, r'libfajita-time-device\.so') == timed and
                    re.findall(r'^\[OK\] PR1\.3 timed owner rc=0\n(\d+)$', text, re.M) == [str(timed)],
                    'wrong time adapter or D-Bus owner')
            once('POLICY input=', '1 manager=1 context=1')
        if haptics:
            extra.update(dict.fromkeys(FEEDBACK, 'default'))
            pids = [owners[n][1] for n in FEEDBACK]
            require(home < min(pids) and pids == sorted(pids), 'wrong feedback order')
        for name, group in extra.items():
            once('DESK job='+name+' ', f'pid={owners[name][1]} group={group} channels=0')
        require(len(re.findall('^DESK ', text, re.M)) == len(extra)+9, 'unexpected shell dispatch')
    launcher = [owners[name][1] for name in list(SERVICES)[1:-1]]
    require(launcher == sorted(launcher), 'wrong load-launcher order')

    replacements, controls = {}, {}
    if rejoin:
        replacements, controls = graphics_receipt(text, owners, init, seen, player, process, once)
    recovery = {}
    if policy_test:
        known = {i for _, i in owners.values()} | {player}
        order = ['UP end=final']
        faults = [(TIMED, 'time', 'RenewedTime'), (CONTEXT, 'context', 'RenewedContext'),
                  (KEYS, 'keys', 'RenewedKeys')]
        if ohm:
            faults.append(('ohmd', 'ohm', 'RenewedOHM'))
            once('OHM playback=', r'1 polls=([1-9]|1[0-9]|2[0-6])')
        for name, label, role in faults:
            marker = 'POLICY restarted='+name+' '
            row = once(marker, rf'old={owners[name][1]} outer=(\d+) inner=(\d+) parent={init}')
            outer, inner = map(int, row.groups())
            require(outer > 1 and outer not in seen and inner not in known and
                    process(role, services[name][1], 1000, modules[name]) == inner,
                    'wrong replacement policy owner '+name)
            seen.append(outer)
            known.add(inner)
            if name == 'ohmd':
                order.append('OHM playback=1 ')
            order.extend((marker, 'PROCESS '+role+' '))
            if name == TIMED:
                require(process('RenewedClock', POLICY[name][1], 1000, r'libfajita-time-device\.so') == inner,
                        'time device not reloaded')
            if name == 'ohmd':
                require(process('RenewedStartup', OHM[name][1], 1000, r'libohm_upstart\.so') == inner,
                        'missing renewed OHM startup plugin')
                require(process('RenewedMedia', OHM[name][1], 1000, r'libohm_media\.so') == inner,
                        'missing renewed media policy')
                for service in ('OHM', 'resource', 'playback'):
                    owner = f'[OK] Renewed {service} owner rc=0'
                    require(re.findall('^'+re.escape(owner)+r'\n(\d+)$', text, re.M) == [str(inner)],
                            'missing renewed '+service+' owner')
                    order.append(owner)
            elif name == KEYS and ohm:
                clients = key_delivery(text, owners[SYSUI][1], owners[KEYS][1], inner)
                order.append('KEYS sample=1 ')
            elif name == KEYS:
                reopened = once('POLICY reopened=', rf'1 peer={inner} previous=([01])')
                order.append('POLICY reopened=1')
            else:
                owner = f'[OK] Renewed {label} owner rc=0'
                require(re.findall('^'+re.escape(owner)+r'\n(\d+)$', text, re.M) == [str(inner)],
                        'missing new bus owner '+name)
                order.append(owner)
            phase = label+'-restarted'
            recovery[phase] = (None, f'{name} start/running, process {inner}')
            order.append('UP control='+phase+' ')
        points = [text.find(item) for item in order]
        require(min(points) >= 0 and points == sorted(points) and
                len(re.findall('^POLICY ', text, re.M)) == 5,
                'unexpected policy fault sequence')
    if meta.get('probe') == 'history':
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
    if startup_signals:
        observer, publications = startup_receipt(setup, owners['xsession/dbus'][1], once)
    panel = ('panel', 'x') if desktop else ()
    early = ('request', 'buses', *panel, 'mode', 'dsme', 'samples', 'devices') if system else ()
    if ohm:
        early += ('ohm',)
    release = 'desktop' if desktop else 'home'
    power = ('power',) if system else ()
    startup = ('player', 'welcome') if shell else ()
    blocks = ('before', 'level', 'system', *early, release, *startup, 'session', *controls, 'final', *recovery,
              'stop', 'shutdown', *power, 'stopped')
    counts = dict(before=0, system=2 if system else 1, buses=3, x=4, dsme=4+desktop, devices=6+desktop+ohm+2*hal+sound,
                  session=initial_count, final=len(owners), stopped=0)
    expected, offset = [], 0
    stop = 'xomap stop/waiting' if desktop else 'xsession stop/waiting'
    for phase in blocks:
        current = owners | replacements if phase == 'final' else owners
        if phase == ('welcome' if shell else 'session' if desktop else 'home') and media_binds(meta):
            from core.pr13.media_actions import mounts
            expected.append(f'UP media={len(mounts(True))} ro=1')
        if phase in counts:
            expected.append(f'UP init={phase} outer={init} inner=1 parent=1')
            active = set(list(owners)[:counts[phase]])
            if setup and phase == 'session':
                active.discard(FEED)
            for name, (outer, inner) in current.items():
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
        if phase in controls:
            require(lines == [controls[phase]], 'unconfirmed graphics recovery '+phase)
            continue
        if cell and phase == 'welcome':
            require(lines == [SIGNALS[1]+' start/running'], 'missing CELLUI_READY or welcome')
            continue
        if phase == 'ohm':
            require(lines == ['ohmd start/running, process '+str(owners['ohmd'][1])], 'wrong OHM job')
            continue
        if phase == 'player':
            require(lines == [PLAYER+' start/running, process '+str(player)], 'wrong player job')
            continue
        if phase in recovery:
            require(lines == [recovery[phase][1]], 'unconfirmed recovery '+phase)
            continue
        if phase not in counts:
            require(lines == ([stop] if phase == 'stop' else []), 'unexpected '+phase+' output')
            continue
        states = {line.partition(' ')[0]: line.partition(' ')[2] for line in lines}
        require(len(states) == len(lines) and states.keys() == owners.keys() | set(groups), 'unexpected active job')
        early_video = sound and phase == 'session' and video_before_session(text)
        starting = set()
        if early_video:
            require(states[PLAYER] == 'stop/waiting' and states[VIDEO_END] == 'start/running' and
                    text.index('MPI reaped=1') < text.index('UP init=session '), 'incomplete early VIDEO_END')
            if daily and managed and not resident_desktop(meta) and states[BLUETOOTH] != 'stop/waiting':
                starting = bluetooth_prestart(states, owners)
        for name, state in states.items():
            if name in starting:
                continue
            wanted = 'stop/waiting'
            if name in active:
                wanted = 'start/running, process '+str(current[name][1])
            elif startup_signals and name == STARTUP_MONITOR and 'xsession/dbus' in active:
                wanted = 'start/running, process '+str(observer)
            elif shell and name == PLAYER and phase == 'session':
                require(state in ('stop/waiting', 'start/running, process '+str(player)), 'wrong animation owner')
                continue
            elif setup and name in (SIGNALS[2], boot.BASE, boot.START_DESKTOP, boot.INIT_DONE):
                wanted = 'start/running' if setup == 'configured' and phase == 'final' else 'stop/waiting'
            elif setup in ('cherry', 'fresh') and name == boot.CHERRY and phase in ('session', 'final'):
                wanted = 'start/running, process '+str(process('Cherry', '/usr/bin/ovi-startup', 1000))
            elif setup == 'tutorial' and name == boot.TUTORIAL and phase == 'final':
                wanted = 'start/running, process '+str(process('Tutorial', '/usr/bin/swipe-tutorial', 1000))
            elif setup and name in BOOT_EVENTS and phase in ('session', 'final'):
                if phase == 'session' and BOOT_EVENTS[name] == 'LOAD_LAUNCHER_DONE':
                    require(state in ('start/running', 'stop/waiting'), 'wrong load completion state')
                    continue
                if phase == 'final' and '\nSETUP '+BOOT_EVENTS[name]+'=' in text:
                    wanted = 'start/running'
            elif setup and name in (boot.START_OPERATOR, boot.START_CHERRY) and not fresh and phase == 'final':
                wanted = 'start/running'
            elif setup and name == NETWORK:
                wanted = 'start/running' if not fresh and phase == 'final' else 'stop/waiting'
            elif setup and phase == 'final' and (name == START or (name in SETUP_EVENTS and not fresh)):
                wanted = 'start/running'
            elif setup and name == WIZARD and fresh and phase in ('session', 'final'):
                wanted = 'start/running, process '+str(process('Wizard', '/usr/bin/mstartup', 1000))
            elif setup and phase == 'final' and not fresh and name in APPLICATIONS:
                row = once('SETUP nw-'+name.split('/')[-1]+'=', r'(\d+\.\d+) (\d+) 0')
                if name not in ('xsession/active-syncd', 'xsession/messageserver', 'xsession/ombengine'):
                    wanted = 'start/running, process '+row[2]
            elif networks and name in (NETWORK_GROUP, NETWORK_EVENT) and phase == 'final':
                wanted = 'start/running'
            elif hal and name == 'group-hal' and phase in ('devices', 'session', 'final'):
                wanted = 'start/running'
            elif cell and (name in LAUNCHES or name == LOCK_DONE) and phase in ('session', 'final'):
                # The load queue can outlast the player. Only VIDEO_END releases
                # Cell UI, and neither observation releases the device lock.
                released = early_video and LAUNCHES.get(name) == ('VIDEO_END', CELL)
                wanted = 'start/running' if phase == 'final' or released else 'stop/waiting'
            elif fifo and name == VIDEO_END and phase in ('session', 'final'):
                require(state == ('start/running' if phase == 'final' or states[PLAYER] == 'stop/waiting'
                                  else 'stop/waiting'), 'wrong VIDEO_END state')
                continue
            elif ((shell and name in SIGNALS and phase in ('session', 'final')) or
                  (name == 'group-dbus' and active) or
                  (name == 'group-x' and 'xomap' in active) or
                  (name in ('xsession', 'xsession/group-desktop') and
                   ('xsession/mthome' if desktop else 'xsession/dbus') in active) or
                  (name == 'group-dsme' and 'dsme' in active) or (name in ('group-mce', boot.LATE) and 'mce' in active) or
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
    samples = ('SENSOR ready=1 ',)
    if wireless_desktop(meta) and meta['hardware']['wcn739'] == 'daily':
        # The daily view can start X once the DSP writers exist. Their
        # first sample still gates group-mce and the rest of the desktop.
        require(0 <= text.find('DSP accelerometer=') < text.find('SENSOR ready=1 ') <
                text.find('UP control=mode '), 'wrong daily sample barrier')
        samples = ()
    start = (('UP init=before ', 'UP end=system', '[OK] PR1.3 system bus rc=0', 'UP control=request ',
              'UP end=buses', 'SESSION published=', 'SESSION_BUS=PASS', 'DSP accelerometer=', *samples, *display, 'UP control=mode ',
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
        if setup:
            require('Desktop Home launch' not in text, 'manual Home activation')
            sequence = tuple(s for s in sequence if 'Desktop Home launch' not in s)
        require(text.index('MPI welcome=1 ') < text.index('MPI reaped=1') < text.index('UP init=final '),
                'wrong animation lifecycle')
    points = (*start, *sequence,
              'UP end=session', 'XSESSION ready=1 ',
              'UP init=final ', 'UP end=stopped', *(('SESSION cleared=1',) if system else ()),
              'VIEWER_EXIT=finished')
    order = [text.find(point) for point in points]
    require(min(order) >= 0 and order == sorted(order), 'wrong Upstart handoff order')
    result = dict(guest_pid=1, services=list(owners), jobs_stopped=len(owners)+len(groups),
                  clipboard_recovery=meta.get('probe') == 'history', media_binds=media_binds(meta))
    preview = daily and resident_desktop(meta)
    if hal:
        modem = daily or meta['upstart'] in MODEM_MODES
        result['modem' if modem else 'offline'] = hal_receipt(
            text, owners, process, once, modem=modem, daily=daily, station=wireless and not daily,
            live=daily or meta['upstart'] in (LIVE_MODEM, *EARLY_CELL),
            cellular=meta['upstart'] in EARLY_CELL, bluetooth=controller(meta), setup=setup, ram=offline_desktop(meta),
            replay=meta.get('mode') == 'ui-check', preview=preview)
    if wireless and not preview:
        result['networks'] = wireless_receipt(text, owners, process, once, daily=daily, bluetooth=controller(meta))
    elif networks:
        result['networks'] = network_receipt(text, owners, process, once, cellular=modem,
                                             bluetooth=meta['upstart'] == BLUETOOTH_MODE)
    if cell:
        result['ui_startup'] = startup_metrics
    if policy_test:
        result['policy_recovery'] = [name for name, _, _ in faults]
        if ohm:
            result['key_clients_reconnected'] = clients
        else:
            result['key_input_before_subscription'] = reopened[1] == '1'
    if rejoin:
        result['graphics_recovery'] = list(replacements)
    import retail_ui
    if retail_ui.core_replay(meta) or (overlay and meta.get('power_check')):
        check_replay_gate(text, settings=retail_ui.replay_case(meta) == 'settings')
        result['replay_after'] = 'INIT_DONE'
    if setup:
        result['setup'] = setup_receipt(text, setup, owners, process, once,
                                        mission_acl=MISSION_RAM in meta.get('entries', {}))
        result['boot'] = boot_receipt(text, setup, owners, process, once, startup_signals=startup_signals)
        if startup_signals:
            result['startup_signals'] = publications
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
        variables = sorted(set(re.findall(r'\$\{?([A-Z][A-Z0-9_]+)', '\n'.join(original.lines(text)))))
        jobs.append((name, queues[path], sha(data), ' '.join(variables)))
    for script in (original.RC, original.FIFO):
        data = fs.read('cat /'+script)
        edges.extend(('/'+script, action, target) for action, target in original.script_edges(script, data))
    out.mkdir(parents=True, exist_ok=False)
    table(out, 'jobs', ['job', 'review', 'sha256', 'variables'], jobs)
    table(out, 'edges', ['source', 'action', 'reference'], edges)
    print(f'{len(jobs)} jobs, {len(edges)} references')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rootfs', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    trace(args.rootfs, args.out)
