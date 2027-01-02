"""Edit only registered Upstart declarations in the PR1.3 RAM board layer."""
import re

from core.pr13 import audio, desktop_boot, exclusions, upstart
from tools.host.checks import require, sha


_PINS = (upstart.INPUTS | upstart.SYSTEM_INPUTS | upstart.DESKTOP_INPUTS | upstart.HAL_INPUTS |
         upstart.SHELL_INPUTS | upstart.POLICY_INPUTS | upstart.OHM_INPUTS | upstart.WLAN_INPUTS |
         upstart.NETWORK_INPUTS | upstart.CELL_INPUTS | upstart.FEEDBACK_INPUTS | audio.JOBS | {
             'etc/init/sysconfig-early.conf': desktop_boot.INPUTS['etc/init/sysconfig-early.conf'][2],
             'etc/init/sysconfig-middle.conf': '791d623c14c761b0ee94277b4668513173066215e8b3e2fd0f1356eb4c600741',
             'etc/init/sysconfig-late.conf': desktop_boot.INPUTS['etc/init/sysconfig-late.conf'][2],
             'etc/init/xsession/init-done.conf': desktop_boot.INPUTS['etc/init/xsession/init-done.conf'][2],
             'etc/init/ttyS0.conf': 'f9b4dcd4e51ec33379a98791e1f07554f5167ebe60a3d612f94c18e90cbe9e06',
             'etc/init/group-system.conf': 'e943162a7ef4bc9cddee799508b43ffa6c553e50362d279e859efc89387091e1',
             'etc/init/aegis.conf': '74d0339e40f85e5bcbf9e4fab8b8be3f378ae40b2c1502a75d4cfa3fac426dd8',
             'etc/init/aegis-session.conf': 'acf7a77e588d83f38451d8860ecaf23324eab14903c54cc4da6dae267c98be0a',
             'etc/init/timeconfig.conf': '963dff4a806aea38b7f395365e8eeebc0ab394337f4c9a14f9a9524bcf155727',
             'etc/init/group-console.conf': '478f86905154bbd7fdef9876281f0b321576751a3324083011f3d790850b420d',
             'etc/init/pvrsrv-watch.conf': '0e679fd19f7a2cab3c62fdbc2d084ae3dd2d54cc24952752e31ae3459f9d6442',
             'etc/init/xsession/contactsd.conf': '75bdfebed9a2542722f4939acf9d416c67509cf2fdb7f217729677f7d8e00025',
             'etc/init/xsession/wappushd.conf': 'c704aec94f780bd521530e9c86574461f77870617e5f7da94f5a070e54eee1b7',
         })
LAUNCHER_SIGNAL = upstart.PREFIX+'xsession/signal-applauncherd.conf'
INPUTS = {path: _PINS[path] for path in exclusions.UPSTART_ADAPTATIONS}
DAILY_INPUTS = INPUTS | {path: _PINS[path] for path in exclusions.DAILY_ADAPTATIONS
                         if path.startswith(upstart.PREFIX)}


def _edit(text, changes):
    """Match one complete statement per change. Keep all other bytes, including comments."""
    pending = dict(changes)
    output = []
    for line in text.splitlines(keepends=True):
        key = ' '.join(line.split())
        if key not in changes:
            output.append(line)
            continue
        require(key in pending, 'duplicate PR1.3 statement '+key)
        replacement = pending.pop(key)
        if replacement is not None:
            output.append(line[:len(line)-len(line.lstrip())]+replacement+'\n')
    require(not pending, 'missing PR1.3 statements '+str(sorted(pending)))
    return ''.join(output)


def _omit(text, first, resume):
    # Remove a whole block from the pinned declaration without rewriting
    # the surrounding script or interpreting nested shell conditionals.
    lines = text.splitlines(keepends=True)
    statements = [line.strip() for line in lines]
    require(statements.count(first) == statements.count(resume) == 1 and
            statements.index(first) < statements.index(resume), 'wrong PR1.3 block '+first)
    return ''.join(lines[:statements.index(first)]+lines[statements.index(resume):])


def _mandatory(text):
    hidden = set(exclusions.whiteout_paths())
    result = []
    for line in text.splitlines(keepends=True):
        match = re.fullmatch(r'mandatory(?:binary)?\s+/(\S+)', line.strip())
        if not match or match[1] not in hidden:
            result.append(line)
    return ''.join(result)


def _starts(text):
    """Filter literal starts by the job registry, preserving order and failure handling."""
    result = []
    for line in text.splitlines(keepends=True):
        match = re.fullmatch(r'start\s+(?:--no-wait\s+)?([\w/-]+)(?:\s+\|\|\s+true)?', line.strip())
        if not match or upstart.PREFIX+match[1]+'.conf' not in exclusions.EXCLUDED_JOBS:
            result.append(line)
    return ''.join(result)


def _bus(text, request=None):
    changes = {'reboot': None, '/sbin/reboot -f': None, 'respawn limit 0 0': 'respawn limit 3 300'}
    if request is None:
        # The shared RAM directory already exists at this point. Move the
        # original chown out of the mkdir branch, before PIDDIR is reused.
        owner = 'chown $DAEMONUSER:$DAEMONUSER $PIDDIR'
        stale = 'if [ -e $PIDFILE ]; then'
        changes.update({owner: None, stale: owner+'\n\t'+stale})
    else:
        # Start the real job on the board's early request. Keep its two FDs,
        # address export, startup signal and cleanup in the original scripts.
        # If X fails before xsession starts, it cannot produce its stopped
        # event. The normal shutdown still emits core_shutdown in that case.
        stop = 'stop on stopped xsession'
        changes[stop] = 'start on '+request+'\n'+stop+' or core_shutdown'
        # The daemon may have finished both writes before the watcher starts.
        # Keep the retail reads and retry even if inotify misses the event.
        wait = r'inotifywait $DBUS_DIR -e modify -t $DBUS_TIMEOUT -qq --includei $DBUS_PID\$'
        changes[wait] = ('if [ ! -s "$DBUS_DIR/$DBUS_ADDR" ] || [ ! -s "$DBUS_DIR/$DBUS_PID" ]; then\n'
                         '        '+wait+'\n    fi')
    return _edit(text, changes).replace(' -- WILL REBOOT DEVICE', '')


def rcs(data: bytes) -> bytes:
    # The supervisor prepares these mounts before exec of the guest init.
    # Keep utmp and the blocking BASE_OK publication from the locked script.
    text = _omit(data.decode(), 'if [ -L /var/run ]', ': > /var/run/utmp')
    text = _omit(text, '# Finalize SSU in case it has been interrupted by power failure',
                 '/sbin/initctl --quiet emit BASE_OK')
    text = _omit(text, 'mount_devpts', 'exit 0')
    return _edit(text, {': > /var/run/utmp': (
        'set -e\n'
        'grep -q " / overlay rw," /proc/self/mounts\n'
        'grep -q " /tmp tmpfs rw," /proc/self/mounts\n'
        'grep -q " /dev tmpfs rw," /proc/self/mounts\n'
        'grep -q " /dev/shm " /proc/self/mounts\n'
        'test -d /var/run\n'
        'test ! -L /var/run\n'
        'chmod 1777 /var/run\n'
        'test -f /var/run/utmp\n'
        'test ! -L /var/run/utmp\n'
        ': > /var/run/utmp')}).encode()


def _timeconfig(text, zone_file=None):
    # The 6T already sampled UTC. Apply the same threshold without changing
    # the clock or consulting an RTC, a keyring or a fixed fallback date.
    text = _omit(text, '# RTC to system time', '# system time value and threshold')
    text = _omit(text, '# Take fallback date from certificates if available', 'echo "Current time settings:"')
    prepare = None
    if zone_file is not None:
        require(re.fullmatch(r'/usr/share/zoneinfo/[A-Za-z_]+/[A-Za-z0-9_+-]+', zone_file),
                'invalid board time zone')
        # The RAM upper starts without a link. On restart accept only the same zone.
        prepare = ('pre-start script\n'
                   '    if [ -L /etc/localtime ]; then\n'
                   f'        test "$(readlink /etc/localtime)" = {zone_file}\n'
                   '    else\n'
                   f'        /bin/ln -s {zone_file} /etc/localtime\n'
                   '    fi\n'
                   'end script')
    return _edit(text, {
        'console output': 'console output\nstop on core_shutdown',
        'pre-start exec /sbin/udevadm settle --exit-if-exists=/dev/rtc0': prepare,
        '# if the system time is too old, it\'s invalid and LOST_FILE is created': None,
        'if [ "$syst_value" -le "$thrs_value" ] && [ ! -f "$LOST_FILE" ] ; then':
            'if [ -f "$LOST_FILE" ] || ! [ "$syst_value" -gt "$thrs_value" ]; then',
        'echo "System time not valid !"': 'echo "System time not valid !"\n      exit 1\n    fi',
        'echo -n " Real time clock (UTC) : " ; TZ= hwclock -u -r': None})


def _middle(text):
    # The guest has a private UTS namespace. Preserve the product check, but
    # do not let sed hide a failed lookup or install its error as a hostname.
    text = _omit(text, '# Add SW version to shell prompt', 'end script')
    model = 'hostname="`$SID -p /component/product | sed \'s/-//\'`"'
    name = 'full_name="`$SID -p /component/product-name`"'
    return _edit(text, {
        'console output': 'console output\nstop on core_shutdown',
        model: ('if product=$($SID -p /component/product) && [ -n "$product" ] &&\n'
                '               hostname=$(printf "%s\\n" "$product" | sed \'s/-//\') && [ -n "$hostname" ]; then'),
        'echo $hostname > /etc/hostname': '    echo "$hostname" > /etc/hostname',
        'echo "127.0.0.1 $hostname localhost" > /etc/hosts': '    echo "127.0.0.1 $hostname localhost" > /etc/hosts',
        'chmod 644 /etc/hosts': '    chmod 644 /etc/hosts\n            fi',
        name: name+' || exit 1\n            test -n "$full_name" || exit 1',
        'hostname -F /etc/hostname': 'if [ -f /etc/hostname ] && [ -s /etc/hostname ]; then\n        hostname -F /etc/hostname\n    fi'})


def _late(text):
    # PID 1 owns the device nodes and FIFO. DSME uses dbusautoconnector.
    # Leave the user directories and original per-boot ID in disposable RAM.
    text = _omit(text, 'if [ ! -d /dev/pts ]; then', 'if [ -x /usr/bin/xdg-user-dirs-update ]; then')
    text = _omit(text, 'if [ ! -f /var/lib/apt-desktop/init-done ]; then', '# create unique boot id')
    return _edit(text, {'console output': 'console output\nstop on core_shutdown'})


def _init_done(text):
    # Neither the N9 release key nor CPU frequency controls are exposed.
    text = _omit(text, '# set scaling governor back to ondemand', '# Maintain bootcount file')
    return _edit(text, {'echo "`sysinfoclient -p /device/sw-release-ver`" >> /var/run/boot.log': None})


def _tracker(text):
    # Aegis supplementary groups are unavailable. The same session account
    # owns the private directories and runs Tracker, without recursive chown.
    changes = {'set +e': 'set -e',
               'chown user:metadata-users /home/user/.cache/tracker/*': None,
               'chmod 644 /home/user/.cache/tracker/*': None,
               'touch_dir() {': 'set +e\n    touch_dir() {'}
    for directory in ('/home/user/.cache/tracker', '/home/user/.local/share/tracker/data'):
        changes['chmod 070 '+directory] = 'chmod 0700 '+directory
        changes['chown metadata-user:metadata-users '+directory] = 'chown user:users '+directory
    return _edit(text, changes)


def _dsme_group(text, mode):
    # The heartbeat listener actually exists when the board sends mode.
    # waitfordsme and all later branches assume BME and N9 USB selection.
    # Only the original no-bme job handles the absence of bme.conf.
    text = _edit(text, {'start on runlevel [2345]':
                        'start on runlevel [2345] and '+mode+'\nstop on dsme_shutdown'})
    before, marker, body = text.partition('post-start script\n')
    script, end, after = body.partition('end script')
    start, = (line for line in script.splitlines(keepends=True) if line.strip() == 'start dsme')
    require(marker and end and 'initctl emit --no-wait BME_OK' in script, 'wrong PR1.3 DSME group')
    return before+marker+start+end+after


def _tone(text):
    # There is no SIM in the offline session. Follow the original empty-MCC
    # branch, leaving its trigger, queue position and lifecycle untouched.
    text, count = re.subn(r'^\s*imsi=`dbus-send [^\x60]*GetIMSI`.*?^\s*fi[ \t]*$',
                          '\n\tmcc=""', text, flags=re.M | re.S)
    require(count == 1, 'wrong PR1.3 tone generator SIM lookup')
    return _edit(text, {'exec /usr/bin/tonegend $signal_option -b 100 -r 20 > /dev/null':
                        'exec /init /usr/bin/tonegend > /dev/null'})


def _service_edits(pulse_command):
    """Keep the original scripts and job environment up to the adapter exec."""
    require(re.fullmatch(r'exec /usr/bin/pulseaudio --system(?: [-\w./=]+)+', pulse_command, re.ASCII),
            'invalid board PulseAudio command')
    # The adapter checks the Upstart job and its parent, then consumes PAR1
    # and UPSTART_JOB_RESPAWNED itself. Do not run it inside a user shell or
    # pipe its output through logger, which would change the parent PID.
    def user(command):
        return 'exec /usr/bin/aegis-exec -s -u user -l "exec '+command+'"'

    theme = '/usr/bin/mthemedaemon'
    ohm = '/usr/sbin/ohmd'
    log = ' > /var/log/ohmd_`date +%s`.log 2>&1'
    sound = 'exec /usr/bin/pulseaudio --system --high-priority --log-level='
    sound_log = ' > /var/log/pulseaudio_`date +%s`.log 2>&1'
    debug = ' --log-target=stderr --log-time=1'+sound_log
    cache = 'test -d $TIMED_DATA_DIR || mkdir -m 755 -p $TIMED_DATA_DIR'
    changes = {
        'mce': {'exec /sbin/mce --force-syslog': 'exec /init /sbin/mce',
                'test -d $RUNDIR || (rm -f $RUNDIR; mkdir $RUNDIR)':
                'test -d $RUNDIR || (rm -f $RUNDIR; mkdir $RUNDIR)\n    chown user:users $RUNDIR'},
        'ohmd': {'exec '+ohm+' --no-daemon': 'exec /init '+ohm,
                 'exec '+ohm+' --no-daemon -vvvv'+log: 'exec /init '+ohm+log},
        'sensord': {'exec /usr/sbin/sensord': 'exec /init /usr/sbin/sensord'},
        'csd': {'pre-start exec $CSD pre-start':
                'pre-start script\n    $CSD pre-start\n    chown user:users /var/run/csd\nend script',
                'exec $CSD start': 'exec /init /usr/sbin/csd'},
        'sscd': {'exec /usr/sbin/sscd --no-info $SSC_OPTIONS': 'exec /init /usr/sbin/sscd'},
        'xsession/bluetoothd': {'exec /usr/sbin/bluetoothd -n': 'exec /init /usr/sbin/bluetoothd'},
        'xsession/icd2': {'modprobe xt_IDLETIMER':
                          ': > /var/run/icd2.pid\n    chown user:users /var/run/icd2.pid',
                          'rmmod xt_IDLETIMER || true': None,
                          'exec /usr/sbin/icd2 -l2': 'exec /init /usr/sbin/icd2'},
        'xsession/timed': {cache: cache+'\n    mkdir -p $TIMED_DATA_DIR/aegis\n'
                           '    chown user:users $TIMED_DATA_DIR $TIMED_DATA_DIR/aegis',
                           'exec $DAEMON $TIMED_OPTS': 'exec /init /usr/bin/timed'},
        'xsession/qmkeyd': {'exec /usr/sbin/qmkeyd2': 'exec /init /usr/sbin/qmkeyd2'},
        'xsession/policy-cfd': {'exec /usr/sbin/pcfd -c /etc/pcfd.conf': 'exec /init /usr/sbin/pcfd'},
        'xsession/mthemedaemon': {user(theme): 'exec /init '+theme,
                                  user(theme+' 2>&1 | /usr/bin/logger -t mthemedaemon'): 'exec /init '+theme},
        # The board publishes /component/product-name only. A failed product
        # lookup aborts the retail sh -e script before the daemon handoff.
        # Verify the existing TouchSense parameters without relinking them.
        'xsession/immvibed': {
            'product_id=`sysinfoclient -p /component/product`': 'parameter=/etc/immvibed/pparam_Maemo',
            'if [ -e /etc/immvibed/pparam_Maemo_${product_id}.so ]; then':
                'if [ "$(readlink "$parameter")" != pparam_Maemo_RM-696.so ] || [ ! -f "$parameter" ]; then',
            'ln -sf /etc/immvibed/pparam_Maemo_${product_id}.so /etc/immvibed/pparam_Maemo': 'exit 1',
            'chown root:input /var/run/immvibed': 'chown user:users /var/run/immvibed',
            user('/usr/sbin/immvibed --no-fork'): 'exec /init /usr/sbin/immvibed'},
        'xsession/ngfd': {user('$DAEMON'): 'exec /init /usr/bin/ngfd'},
        'pulseaudio': {'pre-start exec /etc/pulse/pulseaudio_pre-start.sh': None,
                       sound+'0': pulse_command, sound+'4'+debug: pulse_command+sound_log},
    }
    for name, command in (
            ('mprogressindicator', '/usr/bin/MProgressIndicator'),
            ('applauncherd', '/usr/bin/applauncherd $PAR1'),
            ('mcompositor', '/usr/bin/mcompositor'),
            ('sysuid', '/usr/bin/sysuid -graphicssystem meego $PAR1'),
            ('meego-im-uiserver', '/usr/bin/meego-im-uiserver -remote-theme -use-self-composition'),
            ('mthome', '/usr/bin/meegotouchhome -remote-theme -upstart -graphicssystem meego $PAR1'),
            ('devicelockd', '/usr/bin/devicelockd -remote-theme $PAR1'),
            ('celluid', '/usr/bin/celluid $PAR1'),
            ('contactsd', '/usr/bin/contactsd'),
            ('mfeedbackd', '/usr/bin/meegofeedbackd --log --syslog')):
        target = command.split()[0]+('.bin' if name == 'applauncherd' else '')
        changes['xsession/'+name] = {user(command): 'exec /init '+target}
    require(changes.keys() | {audio.TONE} == exclusions.EXEC_HANDOFFS.keys() | {audio.PULSE},
            'unregistered service handoff')
    for name in exclusions.REBOOT_JOBS:
        changes.setdefault(name, {})['reboot'] = None
    return changes


def project(files: dict[str, bytes], *, session: str, mode: str, sensors: str, panel: str,
            desktop: str, pulse_command: str, daily=False, zone_file=None) -> dict[str, bytes]:
    """Return only changed paths, never an allow-list of the jobs to load."""
    events = (session, mode, sensors, panel, desktop)
    require(all(re.fullmatch(r'[a-z][a-z0-9-]*', name) for name in events) and len(set(events)) == len(events),
            'invalid or repeated board readiness event')
    inputs = DAILY_INPUTS if daily else INPUTS
    for path, digest in inputs.items():
        require(path in files and sha(files[path]) == digest, 'wrong retail Upstart input '+path)
    result = {'etc/init.conf': _mandatory(files['etc/init.conf'].decode())}

    def job(name):
        return files[upstart.PREFIX+name+'.conf'].decode()

    def save(name, text):
        result[upstart.PREFIX+name+'.conf'] = text

    save('sysconfig-early', _edit(job('sysconfig-early'), {
        '/sbin/sysctl -p /etc/default/sysctl >/dev/null': None}))
    for name in ('group-system', 'aegis', 'aegis-session'):
        original = _starts(job(name)) if name == 'group-system' else job(name)
        save(name, _edit(original, {'console output': 'console output\nstop on core_shutdown'}))
    save('timeconfig', _timeconfig(job('timeconfig'), zone_file))
    save('group-console', _edit(_starts(job('group-console')), {
        'start on stopped sysconfig-early': 'start on stopped sysconfig-early RESULT=ok\nstop on core_shutdown'}))
    flags = 'RDFLAGS=rd_flags=$(sysinfoclient -p /device/rd-flags 2> /dev/null)'
    serial = 'echo $RDFLAGS | grep -q serial-console || exit 99'
    save('ttyS0', _edit(job('ttyS0'), {flags: flags+' || exit 99',
                                      serial: serial+'\n   [ -c /dev/ttyS0 ] || exit 99'}))
    save('tracker-init', _tracker(job('tracker-init')))
    save('sysconfig-middle', _middle(job('sysconfig-middle')))
    save('sysconfig-late', _late(job('sysconfig-late')))
    save('xsession/init-done', _init_done(job('xsession/init-done')))
    save('dbus', _bus(job('dbus')))
    save('xsession/dbus', _bus(job('xsession/dbus'), session))
    save('xsession/group-desktop', _edit(_starts(job('xsession/group-desktop')), {
        'start xsession/dbus || true': None,
        'start xsession/wlancond || true': 'initctl emit --no-wait fajita-wlan-requested' if daily else None,
        'start xsession/wappushd || true': None}))
    save(audio.TONE, _tone(job(audio.TONE)))
    save('group-dbus', _edit(_starts(job('group-dbus')), {
        'start on runlevel [25]': 'start on runlevel [25]\nstop on core_shutdown'}))
    save('gconfd', _edit(job('gconfd'), {
        'reboot': None, 'exec /usr/lib/gconf2/gconfd-2': 'exec /usr/bin/aegis-exec -u user /usr/lib/gconf2/gconfd-2'}))
    save('group-dsme', _dsme_group(job('group-dsme'), mode))
    # The board adapter uses the existing dsme-server and its real heartbeat
    # socket instead of querying the absent CAL service or arming N9 watchdogs.
    dsme, count = re.subn(r'^script\n.*?^end script$', 'exec /init /sbin/dsme-server', job('dsme'), flags=re.M | re.S)
    require(count == 1, 'wrong PR1.3 DSME script')
    save('dsme', dsme)
    old = 'start on started stserver-normal'
    ready = 'start on started group-dsme and '+sensors
    save('group-mce', _edit(_starts(job('group-mce')), {old: ready}))
    save('group-hal', _edit(_starts(job('group-hal')), {old: ready, 'modprobe bridgedriver': None}))
    save('group-x', _edit(_starts(job('group-x')), {old: 'start on '+panel}))
    # No debugfs mountpoint in this guest. The original script exits cleanly
    # in that case. Leave abnormal exits under the original restart limit.
    save('pvrsrv-watch', _edit(job('pvrsrv-watch'), {
        'respawn limit 3 30': 'respawn limit 3 30\nnormal exit 0'}))
    # Retain expect stop, nice, post-stop and the retail restart limit.
    xomap = job('xomap')
    xorg, = (line for line in upstart.lines(xomap) if line.startswith('exec /usr/bin/Xorg ') and '-sigstop' in line)
    save('xomap', _edit(xomap, {'reboot': None, 'stop on stopping sgx': 'stop on stopping group-x',
                                 xorg: 'exec /init /usr/bin/Xorg'}))
    join = 'start on started xomap and stopped tracker-init'
    save('xsession', _edit(job('xsession'), {join: join+' RESULT=ok and '+desktop}))
    # Keep the original event and status guard. A forked booster may
    # still have its parent's argv[0] during the original pgrep.
    name = 'xsession/signal-applauncherd'
    save(name, _edit(job(name), {
        'status=$(initctl status xsession/applauncherd | cut -d" " -f 2)':
            'set -- $(/sbin/initctl status xsession/applauncherd)',
        'if [ $status = "start/running," ]; then':
            'if [ "$#" = 4 ] && [ "$1" = xsession/applauncherd ] && [ "$2" = start/running, ] && [ "$3" = process ]; then',
        'kill -SIGUSR1 `pgrep applauncherd.bin`': 'exec /init --signal "$4"'}))
    for name, edits in _service_edits(pulse_command).items():
        save(name, _edit(job(name), edits))
    if daily:
        # The console can lose an earlier exit when a service respawns.
        # Keep the first Upstart result and the original post-stop exit status.
        csd = upstart.PREFIX+'csd.conf'
        result[csd] = _edit(result[csd], {
            'post-stop exec $CSD post-stop':
            'post-stop script\n'
            '    (umask 077 && set -C && echo "$RESULT $PROCESS $EXIT_STATUS $EXIT_SIGNAL" > /run/csd-exit) || true\n'
            '    exec $CSD post-stop\nend script'})
        # Keep the stock group, order, sleep and publication. Observe the
        # two owners from its post-start process after a successful emit.
        group = 'xsession/group-networks'
        emit = 'initctl emit --no-wait NETWORKS_STARTED'
        save(group, _edit(job(group), {
            'post-start script': 'post-start script\n    read begin rest < /proc/uptime',
            emit: (emit+' || exit 1\n    read now rest < /proc/uptime\n'
                   '    echo "$now NETWORKS_STARTED" > /run/networks-started\n'
                   '    echo "$begin" > /run/networks-begin\n'
                   '    exec /init --networks > /run/network-owners')}))
        bluez = upstart.PREFIX+'xsession/bluetoothd.conf'
        result[bluez] = _edit(result[bluez], {
            'console output': 'console output\npre-start exec /init --configure-bt'})
        result[upstart.WLAN_JOB] = _edit(result[upstart.WLAN_JOB], {
            'console output': 'console output\nstart on fajita-wlan-requested and fajita-wlan-ready',
            'exec /usr/sbin/wlancond': 'exec /init /usr/sbin/wlancond'})
    require(result.keys() == inputs.keys() and not result.keys() & set(exclusions.whiteout_paths()),
            'unregistered or hidden Upstart adaptation')
    return {path: text.encode() for path, text in result.items()}
