"""The 6T bootstrap runs outside the retail chroot, including its hardware clients."""
import json
import re
import stat
from pathlib import Path

import compositor
import desktop
import feedback
import hardware
import launcher
import sensors
import startup_audio
import sysuid
import time_service
import upstart
import wcn_station
import xserver
import xsession
from image import Tree, require, sha, valid_name

LOGO = 'usr/share/MProgressIndicator/themes/custom/nokia-logo.jpg'
CALENDAR = 'home/user/.calendar/db'
# Executed by the board worker after the lower filesystem is authenticated.
# The PR1.3 daemons and desktop applications themselves run in the guest.
CLIENTS = (
    'sbin/initctl', 'usr/bin/qdbus', 'usr/bin/gconftool-2', 'usr/bin/update-contextkit-providers',
    'usr/lib/contextkit/subscriber-plugins/battery-1.so',
    'usr/lib/hal/hald-addon-bme', 'usr/lib/libgconf2/2/libgconfbackend-xml.so',
    'usr/lib/qt4/plugins/sensors/libqtsensors_meego.so', upstart.LOCK_UI,
)
DATA = (
    'etc/xdg/Nokia/Sensors.conf',  # Qt Mobility enumerates the registered [Default] backends.
    'etc/gconf/2/path', 'usr/bin/calendar_update_icon.sh', 'usr/lib/locale/locale-archive',
    'usr/lib/gconv/UTF-16.so', 'usr/lib/gconv/gconv-modules', 'usr/lib/gconv/gconv-modules.cache',
    'usr/share/contextkit/core.context', 'usr/share/contextkit/types/core.types',
    'usr/share/contextkit/providers/com.nokia.icd2.context',
    'usr/share/contextkit/providers/com.nokia.policy.pcfd.context',
    'usr/share/contextkit/providers/org.maemo.mcompositor.context',
    'etc/pulse/client.conf',
    'usr/share/zoneinfo/UTC', 'usr/share/zoneinfo/zone.tab',
)
# Load-time dependencies follow DT_NEEDED. Also account for dlopen and
# libraries directly linked by this port's ARM32 observers and adapters.
LIBS = (
    'libnss_files.so.2', 'libpulse-simple.so.0', 'libcontextprovider.so.0', 'libcontextsubscriber.so.0',
    'libbmeipc.so.0', 'libqmsystem2.so.1', 'libQtSensors.so.1', 'libQtNetwork.so.4',
    'libcreds.so.2', 'libmeegotouchcore.so.0', 'libXdamage.so.1', 'libxcb.so.1', 'libdbus-glib-1.so.2',
)
# These original objects verify symbol resolution for board plugins, but
# are neither installed in the outer root nor exposed through a bind.
GUEST_ELF = (xserver.SERVER, xserver.BASE+'libfb.so', compositor.PROGRAM, compositor.SWIPE,
             'usr/bin/MProgressIndicator', 'usr/bin/qmafw-dbus-wrapper',
             'usr/lib/qmafw-plugin/policy/libqmafw-maemo-renderer-policy-plugin.so',
             'usr/lib/qt4/plugins/sparqldrivers/libqsparqltracker.so',
             *(path for path in desktop.MUSIC_FILES if path.startswith('usr/lib/')))
EARLY = {
    'bin/busybox': '/bin/busybox',
    'lib/ld-linux.so.3': '/lib/ld-linux.so.3',
    'lib/libjpeg.so.62': '/usr/lib/libjpeg.so.62',
}
LOWER = '/run/pr13/lower'
WALLPAPERS = 'usr/share/backgrounds/'


def compact(meta):
    ov = meta.get('pr13_overlay')
    return isinstance(ov, dict) and type(ov.get('boot_files')) is int and ov['boot_files'] == 1


def _libraries(retail, names):
    for name in names:
        source = ('/lib/' if retail.lookup('/lib/'+name) else '/usr/lib/')+name
        retail.include(source, 'lib/'+name, True)


def _files(retail, contents):
    retail.link_dependencies(contents)
    retail.extract(contents)
    return {path: contents[node] for path, (_, node, _, _) in retail.index.items()}


def _table(mounts):
    """Keep the source and destination inseparable in the compiled loader."""
    require(isinstance(mounts, dict) and 0 < len(mounts) <= 256 and
            all(isinstance(k, str) and isinstance(v, str) for k, v in mounts.items()),
            'wrong PR1.3 client input table')
    result = []
    # Desktop used to install its lock wallpaper before the other 29.
    # Retain that directory creation order for gallery_seed_order().
    first = WALLPAPERS+'Blue lights.jpg'
    for dst in sorted(mounts, key=lambda path: WALLPAPERS if path == first else path):
        source = mounts[dst]
        require(valid_name(dst) and source.startswith('/') and valid_name(source[1:]) and
                not source.startswith('/opt/'), 'invalid PR1.3 board client path')
        result.append((LOWER+source+'\0/'+dst+'\0').encode('ascii'))
    return b''.join(result)


def check_calendar(retail):
    from core.pr13.exclusions import CALENDAR_ADAPTATIONS
    require(set(CALENDAR_ADAPTATIONS) == {desktop.CALENDAR} and
            retail.lookup('/usr/share/applications/.calendar-link') is None,
            'wrong Calendar handoff')
    for name in (desktop.CALENDAR, 'usr/bin/calendar_update_icon.sh'):
        item = retail.lookup('/'+name)
        require(item and stat.S_ISREG(item[1]) and
                sha(retail.read(f'cat "/{name}"').encode()) == launcher.ENTRIES[name],
                'changed Calendar input '+name)


class Inputs:
    """Original data for cross-linking, distinct from the archive being built."""

    def __init__(self, retail, tree, *, daily, music, photos):
        for name, source in EARLY.items():
            retail.include(source, name, True)
        # BusyBox and the logo run before the USB transfer. Qt waits for gconv.
        retail.include('/'+LOGO)
        check_calendar(retail)
        calendar = retail.lookup('/etc/skel/.calendar/db')
        require(calendar and stat.S_ISREG(calendar[1]) and calendar[2] == 2315264,
                'wrong PR1.3 Calendar seed')
        contents = {}
        for name, data in _files(retail, contents).items():
            source, _, _, executable = retail.index[name]
            tree.file(name, data, 0o755 if executable else 0o644)
            retail.origins[name] = dict(source=source, sha256=sha(data))
        for name in (*CLIENTS, *((desktop.QUERY,) if music or photos else ())):
            retail.include('/'+name, executable=True)
        _libraries(retail, LIBS)
        if daily:
            retail.include('/usr/bin/dbus-send', executable=True)
            retail.include(wcn_station.DNS_SOURCE, wcn_station.DNS, True)
            wcn_station.select_mce(retail)
            _libraries(retail, ('libconic.so.0', 'libconnsettings.so.0', 'libcellular-qt.so.1', 'libnl.so.1'))
        if photos:
            names = desktop.gallery_files(WALLPAPERS+n for n in retail.listing('/'+WALLPAPERS.rstrip('/'))
                                          if n.endswith('.jpg'))
            for name in sorted(names):
                retail.include('/'+WALLPAPERS+name)
        retail.include(time_service.ZONE_FILE, 'etc/localtime')
        for name in DATA:
            retail.include('/'+name)
        for i, tone in enumerate(hardware.TONES, 1):
            retail.include(desktop.RING_TONES+tone, f'etc/tone{i}.mp3')  # Numeric names for /bin/music.
        files = _files(retail, contents)
        self.mounts = {name: retail.index[name][0] for name in files if name not in retail.origins}
        for name, source in self.mounts.items():
            require(name not in tree.rows and stat.S_ISREG(retail.lookup(source)[1]),
                    'unexpected outer client input '+name)
            tree.directory(name.rsplit('/', 1)[0])
        for name in GUEST_ELF:
            retail.include('/'+name, executable=True)
        self.libraries = _files(retail, contents)
        self.modes = {name: 0o755 if row[3] else 0o644 for name, row in retail.index.items()}
        self.table = _table(self.mounts)

    def symbols(self, tree):
        """Supply a host-only view to the normal ELF and ABI checks."""
        view = Tree()
        view.rows.update(tree.rows)
        for name, data in self.libraries.items():
            view.file(name, data, self.modes[name])
        return view


def install(tree, retail, args, lock, scratch, *, shared, daily, photos, music):
    inputs = Inputs(retail, tree, daily=daily, photos=photos, music=music)
    sensors.install_drivers(tree, args.ams641rw, lock['hardware'])
    feedback.install_driver(tree, args.ams641rw, lock['hardware'])
    startup_audio.install_decoder(tree, args.hardware)
    xserver.install_driver(tree, args.xorg_inputs or args.packages/'xorg',
                           args.packages, args.touch_context, scratch, shared=shared)
    compositor.install(tree, args.mcompositor, scratch, overlay=True)
    tree.directory('var/run/dbus')
    tree.directory('var/cache/timed/aegis')
    tree.directory('var/run/single-instance-locks', 0o700)
    tree.file('var/run/applauncherd.lock', b'', 0o600)
    tree.file(desktop.MODEL, desktop.MODEL_VALUE)
    for path, adapt in ((sysuid.BATTERY, sysuid.battery_keys), (sensors.PROVIDER, sensors.provider)):
        tree.file(path, adapt(retail.read(f'cat "/{path}"').encode()))
    for name in ('date', 'sleep', 'mv', 'rm'):
        tree.link('bin/'+name, '/bin/busybox')
    tree.directory('usr/share/applications')
    if music:
        tree.file('etc/media.rq', desktop.music_index(overlay=True))
    if daily:
        tree.directory('etc/ssl/certs')
    from pr13_layer import BOARD_DIR
    for name, data in upstart.setup_files('configured').items():
        tree.file(BOARD_DIR+'/'+name, data)
    return inputs


# Pins for the early copies (destination, resolved original, digest, mode)
# and the NUL-delimited board mount tables. Neither manifest nor loader can
# authorize additional retail dependencies, even if changed together.
BOOT_SHA256 = '662a278e551a4cb38cebc8cd4c647f34c7d9f92f14b1710650d436174bb5d298'
TABLES = {
    'offline': '61456f8d48d7d545e278e3bb5209cf816c2f0276505249033723aaf2a0f6ce93',
    'apps': 'fc612fa404b099da49749052f96ea9c2f5ae676ce2cf39fef8db4d36bef5ce96',
    'desktop': '750290f54ff31f0ba384e0638747b69aeda8b2c135a5cf57bd5660b923c6b477',
    'daily': 'd0c3bcb8dcc415a695ed6fafccf907ab4c68eb7686152b7f2da483041821da21',
}


def check_qt(text):
    """Both stock Qt probes must complete after publication and before starting Upstart."""
    version = 'retail libc=2.10.1 Qt=4.7.4 pointer=4\n'
    query = '[OK] Qt version rc=0\n'+version
    check = '[OK] Qt threads + timer rc=0\n'+version+'thread=ok\n'
    timer = re.search(r'^qt_event_loop rc=0 elapsed_ms=(\d+)\nHARMATTAN_QTCORE_OK$', text, re.M)
    start = text.find(query)
    require(timer and 90 <= int(timer[1]) <= 5000 and text.count('] Qt version ') == 1 and
            text.count('] Qt threads + timer ') == 1 and text.count('HARMATTAN_QTCORE_OK') == 1 and
            0 <= text.find('\nPACK result=0\n') < start and
            0 <= text.find('\nPR13 overlay=1 ') < start < text.find(check) < timer.start() <
            text.find('\nUP control=before rc=0\n') and 'QIconvCodec' not in text[start:timer.end()],
            'missing, failed or out-of-order PR1.3 Qt bootstrap')


def verify_sources(tree, sources):
    require(isinstance(sources, dict) and set(sources) <= tree.rows.keys(), 'missing PR1.3 early input')
    record = {path: (info, oct(tree.rows[path].mode)) for path, info in sources.items()}
    require(sha(json.dumps(record, sort_keys=True).encode()) == BOOT_SHA256 and
            all(sha(tree.rows[name].data) == info['sha256'] for name, info in sources.items()),
            'unexpected PR1.3 early files, content or permissions')


def verify_mounts(tree, mounts, profile):
    table = _table(mounts)
    require(sha(table) == TABLES[profile] and tree.resolve('bin/load-pack').count(table+b'\0') == 1,
            'wrong PR1.3 board input table')
    for path in mounts:
        require(path not in tree.rows and all(str(parent) in tree.rows and
                tree.rows[str(parent)].mode == 0o40755 for parent in Path(path).parents[:-1]),
                'missing parent or duplicate PR1.3 client '+path)


def verify(tree, meta):
    daily = upstart.daily_desktop(meta)
    require(compact(meta) and not {'angry_birds', 'meego_terminal', 'system_files'}.intersection(meta) and
            all(meta.get(k) is True for k in ('keyboard', 'system_ui', 'organiser', 'qt_im_switcher',
                                               'heartbeat', 'service_mapper', 'power_context')),
            'wrong PR1.3 bootstrap profile')
    verify_sources(tree, meta['sources'])
    verify_inventory(tree, meta, daily=daily)
    profile = ('daily' if daily else 'desktop' if meta.get('desktop_check')
               else 'apps' if meta.get('apps_check') else 'offline')
    verify_mounts(tree, meta['pr13_overlay'].get('board_inputs'), profile)
    require(CALENDAR not in tree.rows and b'/run/pr13/lower/etc/skel/.calendar/db' in tree.resolve('init') and
            b'/home/user/.local/share/calendar.desktop' in tree.resolve('init') and
            b'/proc/1/root/usr/share/applications/calendar.desktop' in tree.resolve('init'),
            'wrong Calendar bootstrap source or guest launcher')
    require((wcn_station.MCE_SUBSCRIBER in tree.rows) == daily and
            (wcn_station.HOOK in tree.rows) == daily and ('bin/telephony' in tree.rows) == daily,
            'wrong PR1.3 wireless clients')


# Invariant files from the pinned X11 packages and DSP registry. These include
# aliases, so authenticate modes and link contents as well as regular files.
PACKAGE_TREES = {
    'usr/share/X11/': 'b313ea29e85781d5a5ec378ea57a83b99e4754ddd751dde627d39b18c3187830',
    'xl/lib/': '157e28a141ac67fa20209c66a698722c47f606219d2923624b4dfdb8e9c558c3',
    'lib/firmware/': '309b6fefdde832220411c73e591b12aef4a6d6eb2e0c17c50c0f9db24c6390df',
}
PROVIDERS = {
    sensors.PROVIDER: 'c3f053fdd3eb4295cf4231bde446520de61493179e0ec4aeff05a6df7747b3da',
    sysuid.BATTERY: '9a2137d2a386fc0000b1f2eb325e69b5b8d4d98fcd671decf66e66e43888d362',
}


def inventory(meta, daily):
    import message_bus
    import pr13_layer as board
    groups = hardware.groups(False, 'daily' if daily else None, wcd_common=True)
    files = {
        'bin/arm64', 'bin/armv7', 'bin/qt-smoke', 'bin/xbridge', 'bin/hardware', 'bin/load-pack',
        'bin/music', 'bin/startup-logo', 'bin/ssc-reader', 'bin/battery-hal', 'bin/sensor-check',
        'bin/screen-service', 'bin/power-context', 'bin/pulse-output', 'bin/sh', 'bin/mv', 'bin/date',
        'bin/sleep', 'bin/rm', 'usr/bin/xkbcomp', 'dev/console', 'dev/null', 'lib/ld-musl-aarch64.so.1',
        'etc/passwd', 'etc/group', 'etc/hosts', 'etc/nsswitch.conf', 'etc/ld-musl-aarch64.path',
        'etc/fonts/fonts.conf', 'etc/modules.sensors', *('etc/modules.'+g for g in groups),
        message_bus.SESSION, hardware.BOOT, board.PLAN, board.WHITEOUTS, board.MACHINE_ID, desktop.MODEL,
        'var/run/applauncherd.lock', compositor.WORKER, compositor.HUB, compositor.EGL, compositor.APP_EGL,
        *PROVIDERS, *meta['sources'],
    }
    slide = meta.get('keyboard_slide', False)
    files.update(src for src, _ in upstart.overlay_bindings(daily=daily, slide=slide)
                 if src not in startup_audio.DECODER and src != wcn_station.MCE_ORIGINAL)
    if daily:
        files.update((wcn_station.MCE_SUBSCRIBER, wcn_station.HOOK, hardware.DAILY_DECODER))
    if upstart.resident_desktop(meta):
        import resident
        files.add(resident.PROGRAM)
    if meta.get('apps_check'):
        files.update(('bin/music-audio', 'etc/media.rq'))
    if meta.get('probe') == 'angrybirds':
        files.add('bin/game-audio')
    if meta.get('desktop_check'):
        files.add(xsession.CHECK)
    return files


def verify_inventory(tree, meta, *, daily):
    from pr13_layer import BOARD_DIR
    # Kernel modules, the board lowerdir and hardware records have their
    # own complete inventories. Reject every other file not required here.
    actual = {k for k, v in tree.rows.items() if not stat.S_ISDIR(v.mode) and
              not (k.startswith(BOARD_DIR+'/') or k.endswith('.ko'))}
    for prefix, digest in PACKAGE_TREES.items():
        records = {k: meta['entries'][k] for k in actual if k.startswith(prefix) and k != hardware.DAILY_DECODER}
        require(sha(json.dumps(records, sort_keys=True).encode()) == digest, 'unexpected board files under '+prefix)
        actual.difference_update(records)
    expected = inventory(meta, daily)
    require(actual == expected, 'unexpected PR1.3 outer files '+str(sorted(actual ^ expected)[:5]))
    require(all(tree.rows[n].mode == 0o100644 and sha(tree.resolve(n)) == pin for n, pin in PROVIDERS.items()),
            'changed board ContextKit provider')
    for command in ('sh', 'mv', 'rm', 'sleep', 'date'):
        require(tree.target('bin/'+command) == 'bin/busybox', 'wrong BusyBox command '+command)
