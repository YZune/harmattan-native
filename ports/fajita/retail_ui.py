"""PR1.3 control panel and sysuid screen lock for the offline hardware build."""
import json
import time
import re
from pathlib import Path
import angrybirds
import desktop
import device_mode
import launcher
import launcher_grid
import linux739
import wcn739
import wcn_settings
import probe_groups
import sensors
import startup_audio
import pulse_service
import feedback
import sysuid
import xserver
import xsession
import retail_pixels as pixels
from image import require, sha

CHECK_SECONDS = 150
PROBES = ('wallpaper', 'phone', 'history', 'search', 'feeds', 'office', 'video', 'accounts', 'mail', 'sync', 'share', 'transfer', 'appgl', 'terminal', 'angrybirds', 'camera', 'maps', 'drive', 'maps_clean', 'drive_clean', 'keyboard', 'feedback', 'launch', 'lock', 'clock', 'density', 'raster')
PROBES += tuple(probe_groups.GROUPS) + probe_groups.OFFLINE_ICD + ('media', 'local_actions')
# The same selectors drive the image builder and the paired 7.3.9 launcher.
# Settings is the original UI check without an additional manifest selector.
REPLAY_739 = {
    'settings': {},
    'desktop': {'desktop_check': True},
    'apps': {'apps_check': True},
    'motion': {'motion_check': True},
    'retina': {'probe': 'raster', 'retina': True},
    **{name: {'probe': name} for name in PROBES},
}
CORE_REPLAYS = frozenset(('motion', 'interaction', 'settings', 'desktop', 'apps'))
# The consumer checks are additional to the eight core runs. The older
# read-only media layer never used the configured desktop.
CONFIGURED_REPLAYS = CORE_REPLAYS | {'media', 'local_actions'}


def action_inputs(meta):
    probe = meta.get('probe')
    return (probe not in ('media', 'local_actions') or
            ('pr13_layer' not in meta and meta.get('pr13_media') is True and
             (probe != 'local_actions' or meta.get('pr13_local_actions') is True)))


def replay_case(fields, *, arguments=False):
    """Map both expanded build arguments and verified manifests to the same case."""
    selectors = {k: fields[k] for k in ('desktop_check', 'motion_check', 'apps_check', 'probe', 'retina')
                 if (fields.get(k) if arguments else k in fields)}
    return next((name for name, options in REPLAY_739.items() if selectors == options), None)


def core_replay(meta):
    return (meta.get('mode') == 'ui-check' and not meta.get('power_check') and
            not meta.get('performance') and replay_case(meta) in CONFIGURED_REPLAYS and
            action_inputs(meta))


def configured_replay(meta):
    return (core_replay(meta) and meta.get('upstart') == 'networks' and
            meta.get('pr13_setup') == 'configured')


def replay_boot_seconds(case):
    # The bridge budgets six seconds before the script (twelve for Settings).
    # Upstart needed 32.6 s to reach INIT_DONE. Settings also waits for the
    # standby queue, still busy at its first tap 8.65 s into the script.
    return 45 if case == 'settings' else 30


def boot_allowance(meta):
    return replay_boot_seconds(replay_case(meta)) if configured_replay(meta) else 0


DCP = 'usr/bin/duicontrolpanel.launch'
LOCK = 'usr/lib/meegotouch/applicationextensions/libsysuid-screenlock-nokia.so'
MAIN = 'usr/share/applications/duicontrolpanel.desktop'
EXTENSION = 'usr/share/meegotouch/applicationextensions/sysuid-screenlock.desktop'
PLUGIN = 'usr/lib/duicontrolpanel/applets/'
PINS = {
    'lib/libQtSystemInfo.so.1': 'b57c66cbe4d00ffa0cb962f86185ee76497db8ad7c45bd2259bd8b634f88d1ca',
    'lib/libsysinfo.so.0': 'b2f4ffb1a72fb94adc0fc70bd0bea88469d9142421ebff4cf5f437d6a01cdefd',
    'lib/libqmsystem2.so.1': '8eab00e349f35d9d8417ccb773c8d121fbbcf5beda4808607d8dd1f5fd411153',
    'lib/libbmeipc.so.0': '9d1163139a9f0650b62cf15bf19c578e9c849207cba823f974f36f8a89b43e09',
    **pixels.PINS,
    'usr/share/themes/base/meegotouch/libmeegotouchcore/style/mdialoganimationstyle.css':
        '8e713e93fa99d6717651575c533ec749d7a5268d3c26ffbc1906bf880cc5ea93',
    MAIN: 'c412db68b90f6d53e41ecf2ae61c7c79f5d48ad103a7fbbf9245a618fb95805d',
    'usr/share/backgrounds/Blue lights.jpg': '6b37d344c0e9da96bf8a6b7d56b65a4ddcf1787cb9e4073d11b11eb086ad7908',
    DCP: '1db02048ea83075ebaf3802a8a7a10ced307a88b7bff03d08224feb33adb6dfc',
    LOCK: 'd87a14d19452def63f9187247f0c64c15330f5571a5d1bcaf367cb984fc229ae',
    'lib/libduicontrolpanel.so.0': '97deb49252883ac5cd5b56da14b36bc1e9b857b9be17599cdc0d397bb2f81164',
    'usr/bin/duicontrolpanel-briefsupplier': '4377fc75f28e1d33cbb2fa8737d68999354a7b58aa270075dd5b6ad6f273fb2b',
    PLUGIN+'libdisplayapplet.so': '6c850c9b4d667a7efee79629d72500ee583176322cd5b4a41098d552d06f4dd9',
    PLUGIN+'libbatteryapplet.so': '1247b6e06d3326ba549e5a9104c12204ad8f54293fa60792f7f47919b56ca65c',
    'usr/bin/sysuid': '6f80aef6204815ba235ab1336d0f2ef86891f32202275129dc583903159c0465',
    'usr/bin/profiled': 'b6bfa82b3f98e8371115c56e201e24bd05065f70ddd5836d5c7d476704f3475f',
    'usr/lib/tumbler-1/tumblerd': '340d0701712e1254e1e23445b4cd993d1e11b1cc4b4a8bd760acee019d13d712',
    PLUGIN+'libwallpaperapplet2.so': 'fc62ae89d7221cddeedb90f345c29e1549f9203b3aa8a1f9ca243708b8be213b',
    PLUGIN+'libmimsettingsapplet.so': 'db9de62249890814b085e0c83b1074d4cd5a65245ac5ca56ee33d488df88a4c5',
    PLUGIN+'libregionformat.so': '9edaed9a24c37e24835bee876ec6f6828bff572149033891cf59554094fb11c6',
    PLUGIN+'libdatetimeapplet.so': '95c3da6fb75306d8f00447720f27e6f70e70f442a0631dc066bcca03822efe11',
    PLUGIN+'libcalendarsettings.so': 'e96575aad2fbf41fe454db7c275937719a5510f712c1db3f3b4d88c14b4dc604',
    PLUGIN+'libeventfeedupdateapplet.so': '2b8e423b898d8a6f7da9cd2f7e19c9586f122e805e3fd9a92f317857ad82f359',
    PLUGIN+'libprivatemodeapplet.so': '049d23b5659873d1db6e6d01faaa790b949b77312017807be5174c1d2a8a1b9e',
    PLUGIN+'libsoundsettingsapplet.so': '985eef71ea02eb6b5e18a38b32c9eebd63e365474a038be567222d68c3068e52',
    PLUGIN+'libaboutapplet.so': '4c7be0854b1a758acd45a66ffefc318b3f4ff076f0181afc6f34b6cc22ddf411',
}
# PR1.3 Calendar/Gallery dependencies and the extra wallpapers arrive in
# the authenticated RAM extension. The initial Blue lights wallpaper remains
# local so the lock is usable even before the UI receives the extension.
LATE = json.loads(Path(__file__).with_name('inputs.json').read_bytes())['retail_ui_pack']
LEGACY_DESKTOP_FILES = (LATE | desktop.LATE | sysuid.LATE | xserver.LATE | sensors.LATE |
                        pulse_service.LATE | xsession.LATE | startup_audio.LATE)
DESKTOP_FILES = LEGACY_DESKTOP_FILES | angrybirds.LATE
# The station ROM and the offline Upstart feedback replay both need the
# boot space. Photo detection first runs after the authenticated pack loads.
RESIDENT_LATE = {
    'lib/libnokia_facedetection.so.1': dict(size=1241792,
        sha256='e5ccdb37f1354e6a2294f7a0c077fb73e2bd84c302bd1a3f112024d41f6c2c9e'),
}


def desktop_files(*, station_rom=False, upstart_feedback=False, setup=None, daily_zh=False):
    from core.pr13 import first_use, retail
    files = DESKTOP_FILES | RESIDENT_LATE if station_rom or upstart_feedback else DESKTOP_FILES
    if daily_zh:
        # The verified pack is present before the IM server can start.
        files = files | {retail.CHINESE_IME: retail.CHINESE_IME_PIN}
    return files | first_use.LATE if setup else files


APPLETS = {
    'displayapplet': ('brightness', 'display'),
    'batteryapplet': ('battery',),
    'wallpaperapplet2': ('wallpaper2',),
    'mimsettingsapplet': ('meegotouch-text-input-applet',),
    'regionformat': ('regionformat',),
    'datetimeapplet': ('datetime',),
    'calendarsettings': ('calendarsettings',),
    'eventfeedupdateapplet': ('eventfeedupdate',),
    'privatemodeapplet': ('privatemode',),
    'soundsettingsapplet': ('soundsettingsapplet',),
    'aboutapplet': ('about',),
}
CATEGORIES = ('phone', 'timendate', 'wallpaper', 'applications', 'sounds_n_vibra',
              'notificationsevents', 'notifications', 'eventsfeed', 'aboutmydevice')
THUMBNAILS = ('Cache1', 'Manager1', 'Thumbnailer1')
SERVICES = ('com.nokia.DuiControlPanel', 'com.nokia.DcpAppletLauncher', 'com.nokia.systemui.ScreenLock',
            'com.meego.inputmethodpluginmanager1', 'com.nokia.profiled', 'org.maemo.mcompositor.context') + tuple(
                'org.freedesktop.thumbnails.'+name for name in THUMBNAILS)


def select(retail, chinese):
    sysuid.select(retail, chinese)
    device_mode.select(retail)
    for name in (DCP, LOCK, 'usr/bin/duicontrolpanel-briefsupplier', 'usr/bin/profiled',
                 'usr/lib/tumbler-1/tumblerd'):
        retail.include('/'+name, executable=True)
    for name in ('tumbler-quill-thumbnailer.so', 'cache/tumbler-cache-plugin.so'):
        retail.include('/usr/lib/tumbler-1/plugins/'+name, executable=True)
    for name in ('defaultfilters', 'rotate', 'scale', 'crop'):
        retail.include('/usr/lib/qt4/plugins/quillimagefilters/lib'+name+'.so', executable=True)
    retail.subtree('/etc/profiled')
    retail.include('/etc/xdg/thumbnails/flavors.conf')
    for name in THUMBNAILS:
        retail.include('/usr/share/dbus-1/services/org.xfce.Tumbler.'+name+'.service')
    retail.include('/'+MAIN)
    for name in (EXTENSION, 'etc/duicontrolpanel.conf',
                 'usr/share/dbus-1/services/profiled.service',
                 'usr/share/dbus-1/services/com.nokia.duicontrolpanel.service'):
        retail.include('/'+name)
    for category in CATEGORIES:
        retail.include('/usr/share/duicontrolpanel/categories/'+category+'.cpcategory')
    for applet, desktops in APPLETS.items():
        retail.include('/'+PLUGIN+'lib'+applet+'.so', executable=True)
        for name in desktops:
            retail.include('/usr/lib/duicontrolpanel/'+name+'.desktop')
    retail.subtree('/usr/share/duicontrolpanel-datetimeapplet')
    for prefix in ('', 'schemas/'):
        root = '/etc/gconf/gconf.xml.defaults/'+prefix+'system'
        for part in ('', '/osso', '/osso/dsm', '/osso/dsm/display', '/osso/dsm/locks',
                     '/osso/dsm/energymanagement'):
            retail.include(root+part+'/%gconf.xml')
    for group in ('base', 'blanco'):
        theme = '/usr/share/themes/'+group+'/meegotouch'
        modules = {'duicontrolpanel', 'libsysuid-screenlock-nokia'} | {'lib'+k for k in APPLETS}
        retail.subtree(theme, lambda name: name in modules)
    blanco = '/usr/share/themes/blanco/meegotouch/'
    retail.subtree(blanco+'images/meegotouch-lockscreen')
    retail.include(blanco+'images/splash/meegotouch-settings-splash.jpg')
    retail.subtree(blanco+'icons', lambda name: name.startswith((
        'icon-l-settings', 'icon-l-sdk-connection.', 'icon-m-settings-', 'icon-m-bluetooth-device-root',
        'icon-m-lockscreen-', 'icon-m-energy-', 'icon-m-image-edit-', 'icon-s-image-edit-', 'icon-s-description',
        'icon-m-low-power-mode-', 'icon-l-about-nokia-logo', 'icon-m-profile-', 'icon-m-sound-')))
    retail.subtree('/usr/share/backgrounds', lambda n: n.endswith('.jpg'))
    catalogs = ('settings|display|energy|wallpaper|sounds|profiles|about-product|countries|'
                'language|dtpickers|systemui|devicelock|text-input-settings|date-time')
    langs = 'en(_US)?|zh' if chinese else 'en(_US)?'
    retail.subtree('/usr/share/l10n/meegotouch',
                   lambda n: re.fullmatch(rf'({catalogs})(_({langs}))?\.qm', n))


def mode(meta):
    info = meta.get('hardware') or {}
    test = meta.get('mode') == 'ui-check'
    extended = 'desktop' in info
    require('performance' not in meta or (meta['performance'] is True and extended),
            'performance sampling needs the offline desktop')
    require('threads' not in meta or (meta['threads'] is True and meta.get('performance')),
            'thread sampling needs performance monitoring')
    require(not extended or (info.get('retail_ui') is True and info['desktop'] is True),
            'invalid offline desktop mode')
    installed = info.get('resident', False)
    if 'bilinear' in meta:
        require(meta['bilinear'] is True and extended and meta.get('kernel_release') == linux739.RELEASE
                and 'retina' not in meta and meta.get('probe') != 'density', 'invalid bilinear desktop mode')
    require(('resident' not in info or (installed is True and extended and 'performance' not in meta
            and isinstance(info.get('rom'), dict) and info['rom'].get('source') ==
            ('partition' if meta.get('mode') == 'standalone' else 'usb')))
            and ('power_check' not in meta or installed) and
            (not installed or not test or meta.get('power_check') is True), 'wrong resident mode')
    if 'retina' in meta:
        require(meta['retina'] is True and extended and not installed and meta.get('chinese') is True and
                (meta.get('mode') == 'panel' or test and meta.get('probe') == 'raster') and
                not {'performance', 'feedback_test', 'live_session', 'maintenance', 'rescue_copy'}.intersection(meta)
                and not info.get('wifi') and 'storage_survey' not in info,
                'invalid Qt raster mode')
    if 'feedback' in meta:
        power_replay = test and installed and meta.get('power_check') is True
        require(meta['feedback'] is True and extended and
                (configured_replay(meta) or
                 ('probe' not in meta and (meta.get('mode') in ('panel', 'standalone') or power_replay))) and
                not {'feedback_test', 'performance', 'live_session'}.intersection(meta) and
                'storage_survey' not in info, 'invalid desktop haptics mode')
    if 'feedback_test' in meta:
        require(meta['feedback_test'] is True and meta.get('mode') == 'panel' and extended and
                not installed and not {'probe', 'performance', 'live_session', 'boot_audit'}.intersection(meta) and
                'storage_survey' not in info, 'invalid manual haptics test')
    replays = {'desktop_check', 'apps_check', 'power_check', 'motion_check'} & meta.keys()
    require('trace_version' not in meta or (type(meta['trace_version']) is int and
            (meta['trace_version'] == 1 or
             meta['trace_version'] == 2 and meta.get('kernel_release') == linux739.RELEASE) and
            test and extended and not installed and 'performance' not in meta),
            'unexpected UI trace mode')
    require('probe' not in meta or (meta['probe'] in PROBES and test and extended and
            not installed and not replays and 'performance' not in meta),
            'unexpected short diagnostic')
    if meta.get('probe') in probe_groups.GROUPS:
        require(meta.get('kernel_release') == linux739.RELEASE and info.get('mcompositor') is True,
                'grouped diagnostics require the 7.3.9 RAM desktop')
    require(not replays or (len(replays) == 1 and extended and test and meta[next(iter(replays))] is True),
            'unexpected desktop or application replay')
    require('workload' not in meta or (meta['workload'] is True and
            replays & {'desktop_check', 'apps_check'} and meta.get('performance')),
            'workload markers need a monitored desktop or application replay')
    require('motion_check' not in meta or info.get('mcompositor') is True,
            'motion replay without original compositor')
    if 'retail_ui' not in info:
        require(not test and 'mcompositor' not in info, 'UI check without retail services')
        return False
    fields = {'bytes', 'seconds', 'sha256', 'wifi', 'retail_ui', 'desktop', 'mcompositor'}
    require(info.get('mcompositor') is True and extended and 'gpu_layers' not in meta
            and not ('motion_check' in meta and 'performance' in meta)
            and all(meta.get(key) is True for key in ('page_flip', 'card_cache', 'card_filter', 'card_worker')),
            'the offline desktop requires the original compositor and scanout pipeline')
    if wcn739.stage(info):
        require(linux739.kernel_identity(meta) == (linux739.RELEASE, wcn739.board_for(meta)['vmlinuz'],
                wcn739.panel_for(meta)) and (meta.get('mode') == 'panel' or wcn739.resident(info)),
                'wrong WCN739 desktop')
        fields.add('wcn739')
        fields.update({'wcn_target_check', 'wcn_web', 'wcn_interactive', 'wcn_settings',
                       'wcn_settings_check', 'baseband_causes', 'baseband_gw', 'baseband_rf'}.intersection(info))
    if installed:
        fields.update(('resident', 'rom'))
    elif info.get('startup_muted') is True:
        fields.add('startup_muted')
    if info.get('camera') is True:
        require(meta.get('kernel_release') == linux739.RELEASE and not installed and
                not wcn739.stage(info) and (not test or meta.get('probe') == 'camera'),
                'camera requires the offline RAM desktop')
        fields.add('camera')
        if info.get('camera_flash') is True:
            fields.add('camera_flash')
    if 'boot_audit' in info:
        require(info['boot_audit'] is True and info.get('storage_survey') is True and
                info['seconds'] == 120 and meta.get('mode') == 'panel' and not installed and
                not {'performance', 'live_session', 'rescue_copy', 'maintenance'}.intersection(meta),
                'invalid read-only desktop audit')
        fields.update(('boot_audit', 'storage_survey'))
        if info.get('userdata_check') is True:
            fields.add('userdata_check')
    require(info['retail_ui'] is True and set(info) == fields
            and info['wifi'] is False and (meta.get('mode') in ('panel', 'ui-check')
                                            or (installed and meta.get('mode') == 'standalone'))
            and type(info['bytes']) is int and info['bytes'] > 0
            and isinstance(info['sha256'], str) and re.fullmatch(r'[0-9a-f]{64}', info['sha256'])
            and type(info['seconds']) is int and 120 <= info['seconds'] <= 1800
            and meta.get('ams641rw') is True and meta.get('organiser') is True
            and meta.get('keyboard') is True and meta.get('system_ui') is True
            and (not test or (info['seconds'] == CHECK_SECONDS and meta.get('chinese') is True)),
            'retail UI requires a separate offline hardware build')
    return True


def verify_home_cache(module):
    required = (b'XDamageCreate', b'XDamageSubtract',
                b'_ZN8QPainter8fillPathERK12QPainterPathRK6QBrush',
                b'_ZN7QPixmap13fromX11PixmapEmNS_9ShareModeE')
    require(all(symbol in module for symbol in required), 'incomplete Home image cache')
    require(not any(symbol in module for symbol in
                    (b'QApplication10allWidgets', b'setBackgroundBrush', b'setViewportUpdateMode')),
            'Home image cache must not change the viewport')


def verify_system_info(probe, adapter, *, overlay=False):
    require(all(symbol in probe for symbol in (
        b'com.nokia.SystemInfo', b'GetConfigValue', b'GetConfigKeys',
        b'/component/product-name', b'SYSTEM_INFO /usr/bin/sysinfo_service')),
        'missing SystemInfo service check')
    require((b'/run/pr13/merged/usr/bin/sysinfo_service\0' in probe) == overlay and
            (b'SYSTEM_INFO_ERROR step=' in probe) == overlay, 'wrong SystemInfo observer namespace')
    require(b'QSystemDeviceInfo' not in adapter and b'/proc/device-tree' not in adapter,
            'Settings must use the original QtSystemInfo methods')


def verify_battery(power, adapter):
    require(all(symbol in power for symbol in (
        b'libbmeipc.so.0', b'libqmsystem2.so.1', b'/tmp/.bmesrv', b'/tmp/.bmeevt',
        b'bmeipc_getcookie', b'bmeipc_recv', b'bmeipc_reply', b'capacity_level',
        b'BME verified capacity=', b'getRemainingCapacityPct', b'getBatteryCondition')),
        'missing BME endpoint or original gauge reader')
    require(b'QmBattery' not in adapter and b'bq27411' not in adapter,
            'Settings must use the original QmBattery methods')


def verify(tree, meta, *, samples=None):
    enabled = mode(meta)
    compact = samples is not None
    desktop.verify(tree, meta)
    for name in (DCP, LOCK, MAIN, EXTENSION, 'usr/sbin/qmkeyd2', 'usr/bin/timed'):
        require((name in tree.rows) == (enabled and not compact), 'wrong retail UI contents '+name)
    for name in ('bin/screen-service', 'usr/lib/libfajita-dcp.so', 'usr/lib/libfajita-time-device.so'):
        require((name in tree.rows) == enabled, 'wrong board UI contents '+name)
    init = tree.resolve('init')
    require(all((marker in init) == ('performance' in meta) for marker in
                (b'drm-engine-gpu:', b'/sys/class/devfreq/5000000.gpu/cur_freq')) and
            all((marker in init) == enabled for version, enabled in
                [(1, 'performance' in meta and 'threads' not in meta), (2, 'threads' in meta)]
                for marker in (f'---PERF v{version} '.encode(), f'PERFORMANCE v={version} samples='.encode())) and
            (b'schedstat' in init) == ('threads' in meta), 'performance monitor mismatch')
    bridge = tree.resolve('bin/xbridge')
    flipping = 'page_flip' in meta
    direct = 'scanout_targets' in meta
    require((not direct or flipping) and all((marker in bridge) == direct for marker in
            (b'GPU direct=', b'vkGetMemoryFdKHR', b'VK_EXT_external_memory_dma_buf')),
            'unexpected direct scanout path')
    require((not flipping or (enabled and meta['page_flip'] is True)) and
            all((marker in bridge) == flipping for marker in
                (b'KMS flips=', b'KMS unavailable=')),
            'unexpected presentation path')
    require(all((marker in bridge) == meta.get('motion_check', False)
                for marker in (b'opening_card', b'pan_left', b'WM drag=')) and
            (not meta.get('motion_check') or flipping), 'unexpected motion capture code')
    cache = 'card_cache' in meta
    paint = 'usr/lib/libfajita-paint.so'
    require((not cache or (enabled and meta['card_cache'] is True)) and
            (paint in tree.rows) == cache and (('/'+paint).encode() in init) == cache,
            'unexpected Home painting adapter')
    filtering = 'card_filter' in meta
    worker = 'card_worker' in meta
    require(not worker or (filtering and meta['card_worker'] is True), 'unexpected preview worker')
    require((not filtering or (cache and meta['card_filter'] is True)) and
            (b'GPU cards=' in bridge) == filtering and
            all((f'GPU offscreen={n}'.encode() in bridge) ==
                (filtering and meta['mode'] == 'ui-check' and n == meta.get('scanout_targets', 2))
                for n in (2, 3)),
            'unexpected card filter or offscreen test')
    if cache:
        module = tree.resolve(paint)
        verify_home_cache(module)
        require((b'QThreadPool' in module) == worker and
                (b'checked=%lu unavailable=%lu native=%lu' in bridge) == (worker and meta['mode'] == 'ui-check'),
                'unexpected background card checks')
        require(all((b'FAJITA_CARD_FD' in program) == filtering for program in (module, init, bridge)),
                'incomplete private card channel')
        require(all((b'_FAJITA_CARD_COUNTS' in program) == (meta['mode'] == 'ui-check')
                    for program in (module, bridge)), 'unexpected Home cache counters')
    require((b'STAGES %ld' in bridge) == ('threads' in meta and 'workload' in meta),
            'thread replay monitor mismatch')
    require((b'WORKLOAD %s %s ' in bridge) == ('workload' in meta), 'workload monitor mismatch')
    adapter = tree.resolve('usr/lib/libfajita-session.so') if enabled else b''
    require((b'/bin/screen-service' in init) == enabled and
            b'libfajita-profile.so' not in init and 'usr/lib/libfajita-profile.so' not in tree.rows and
            (b'/usr/bin/duicontrolpanel.launch' in adapter) == enabled and
            (b'/usr/bin/applifed.x' in adapter) == bool(meta.get('pr13_setup')) and
            (b'/syspart/cgroup.event_control' in adapter) == bool(meta.get('pr13_setup')) and
            (b'/usr/bin/conndlgs' in adapter) == bool(meta.get('pr13_setup') or (meta.get('hardware') or {}).get('wcn_settings')
                                                     or (meta.get('hardware') or {}).get('wcn739') in ('mobile', 'daily')) and
            (b'/usr/lib/libfajita-dcp.so' in init) == enabled and
            (b'duicontrolpanel.launch' in bridge) == enabled, 'retail UI client mismatch')
    if not enabled:
        return
    probe = tree.resolve('bin/power-context')
    settings = tree.resolve('usr/lib/libfajita-dcp.so')
    verify_battery(probe, settings)
    verify_system_info(probe, settings, overlay='pr13_overlay' in meta)
    if not compact:
        require(set(PINS) | set(LATE) | {EXTENSION} <= meta['sources'].keys(),
                'missing original Settings or screen lock records')
        for name, digest in PINS.items():
            require(sha(tree.resolve(name)) == digest, 'changed original UI input '+name)
        sysuid.verify(tree, meta)
        device_mode.verify(tree, meta)
        samples = tree
    pixels.verify_player(samples)
    pixels.verify_edit_shadow(samples)
    pixels.verify_keyboard(samples)
    service = tree.resolve('bin/screen-service')
    replay = meta['mode'] == 'ui-check'
    for version, path in ((1, b'/run/ui-trace'), (2, b'/run/ui-trace-v2')):
        require((f'UI_TRACE v={version} count='.encode() in init) == (path+b'\0' in bridge) ==
                (meta.get('trace_version') == version), 'wrong UI trace entry point')
    probe = meta.get('probe')
    for data, key in ((init, b'PROBE case='), (bridge, b'WM probe=')):
        require((key in data) == bool(probe) and (not probe or key + probe.encode() + b' ' in data),
                'wrong diagnostic entry point')
    for marker in (b'/run/sync-home', b'/run/share-home'):
        require((marker in init) == (marker in bridge) == (probe == 'services'),
                'wrong service handoff')
    require((b'raised_home\0' in bridge) == (probe == 'interaction'), 'wrong Calculator handoff')
    chain = probe_groups.CHAINS.get(probe, ())
    for index, marker in enumerate((b'/run/ui-next', b'/run/ui-phone', b'/run/ui-mail'), 1):
        require((marker in init) == (marker in bridge) == (index < len(chain)),
                'wrong diagnostic inspection')
    for previous, following in zip(chain, chain[1:]):
        require(probe_groups.home(previous).encode() + b'\0' in bridge and
                b'INSPECT next=' + following.encode() + b'\n' in init, 'wrong diagnostic handoff')
    raster = tree.resolve('usr/lib/libfajita-raster.so')
    require((b'/tmp/qt-raster-' in raster) == (b'/tmp/qt-raster-' in bridge) ==
            (b'_ZN8QPainter14drawStaticTextERK7QPointFRK11QStaticText' in raster) ==
            meta.get('retina', False), 'wrong Qt raster mode')
    if meta.get('retina'):
        require(not any(symbol in raster for symbol in
                        (b'QPicture', b'QGraphicsView6render', b'setCacheMode', b'invalidateScene')),
                'live Qt raster mode must preserve stock painting and caches')
    require((b'/run/density-' in raster) == (b'/run/density-' in bridge) ==
            (b'_ZN8QPicture4playEP8QPainter' in raster) == (probe == 'density'),
            'wrong density diagnostic mode')
    require((b'/run/ui-density' in init) == (b'/run/ui-density' in bridge) ==
            (probe in ('density', 'raster')), 'wrong density check for Settings')
    settings_probe = probe in (None, 'wallpaper') and replay and meta['hardware'].get('mcompositor', False) and not any(
        meta.get(mode) for mode in ('power_check', 'motion_check', 'desktop_check', 'apps_check'))
    require(all((path in program) == settings_probe for program in (bridge, init)
                for path in (b'/run/ui-battery', b'/run/ui-about', b'/run/ui-clock', b'/run/ui-twelve')),
            'wrong Settings applet inspection mode')
    home_owner = b'/run/ui-settings' in init
    require(home_owner == (b'/run/ui-settings' in bridge) and
            (not home_owner or (settings_probe and probe is None)) and
            (not (settings_probe and configured_replay(meta)) or home_owner),
            'wrong Settings home inspection mode')
    require((b'WM sound_slider=' in bridge) == (b'WM idle_ms=' in bridge) ==
            (b'WM sheet=' in bridge) == settings_probe,
            'unexpected Settings replay timing')
    clock_probe = replay and any(meta.get(mode) for mode in ('apps_check', 'desktop_check', 'motion_check'))
    require((b'WM clock=' in bridge) == clock_probe, 'wrong launcher clock inspection mode')
    require((b'UI_CHECK isolated=1' in init) == replay and
            (b'UI_TEST image=' in bridge) == replay and
            (b'/run/ui-key' in init) == (b'/run/ui-key' in bridge) == replay and
            b'appletPage' not in service, 'wrong retail UI test entry points')
    require(b'tklock_open' not in service and b'tklock_close' not in service and
            all(x in service for x in (b'tklock_mode_ind', b'display_status_ind', b'/run/fajita',
            b'/system/osso/dsm/display/display_brightness')) and
            (compact or (b'Extension=libsysuid-screenlock-nokia.so' in tree.resolve(EXTENSION) and
                         meta['sources'][MAIN]['source'] == '/'+MAIN)),
            'incomplete DCP or screen lock service')
    if compact:
        return
    plugins = {PLUGIN+'lib'+k+'.so' for k in APPLETS}
    desktops = {'usr/lib/duicontrolpanel/'+k+'.desktop' for row in APPLETS.values() for k in row}
    if (meta.get('hardware') or {}).get('wcn_settings') or (meta.get('hardware') or {}).get('wcn739') in ('mobile', 'daily'):
        plugins |= wcn_settings.DCP_FILES
        import wcn_station
        if wcn_station.independent_radios(tree, meta):
            plugins.update(k for k in wcn_settings.BLUETOOTH if k.startswith('usr/lib/duicontrolpanel/'))
    require({k for k in tree.rows if k.startswith('usr/lib/duicontrolpanel/') and k.endswith(('.so', '.desktop'))}
            == plugins | desktops and plugins | desktops <= meta['sources'].keys(),
            'unexpected control panel applet')


def check_desktop_services(text, *, fixtures):
    """Use post-run service reports for interactive sessions and all UI replays."""
    require(re.findall(r'^POLICY (.*)$', text, re.M) == ['input=1 manager=1 context=1'] and
            not re.search(r'^EXIT (?:qmkeyd2|pcfd|ohmd)=', text, re.M), 'incomplete original key or policy service')
    require(not re.search(r'^(?:GPU volume_frames|CONTROLS volume_(?:steps|keys))=', text, re.M),
            'extra key handler or volume overlay')
    jobs = re.findall(r'^EXIT (music-index|gallery-index|events)=(.*)$', text, re.M)
    require(jobs == ([('music-index', '0')] if fixtures else []),
            'unexpected desktop content or failed replay index')
    # The renderer can exit normally on closing Music. The original D-Bus
    # service activates it again when the player is reopened.
    for service, status in re.findall(r'^EXIT (tracker-store|tracker-miner-fs|media-service)=(.*)$', text, re.M):
        require(re.fullmatch(r'0|[1-9][0-9]{0,2}', status), f'invalid {service} exit status')
        require(service == 'media-service' and status == '0', f'{service} exited with status {status}')


def check_replay_progress(text):
    """A stopped replay may never reach the step that records loaded modules."""
    stop = re.search(r'^UI_TEST (failed|stopped)=([^\n]*)$', text, re.M)
    # Earlier images kept replaying on the lock surface. Report the failed
    # unlock before a subsequent menu or application timeout.
    unlock = re.search(r'^UI_TEST image=(\d{1,4}) label=unlocked front=home window=[0-9a-f]+ '
                       r'lock=([0-9a-f]+) phase=([0-3]) hash=[0-9a-f]{8}$',
                       text[:stop.start()] if stop else text, re.M)
    if unlock and (int(unlock[2], 16) or unlock[3] != '0'):
        raise ValueError(f'UI replay failed (unlock) at frame {unlock[1]} (unlocked)')
    if not stop:
        return
    reason = stop[2] if re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', stop[2]) else 'unknown'
    frames = re.findall(r'^UI_TEST image=(\d{1,4}) label=([a-zA-Z0-9_-]{1,64}) ', text[:stop.start()], re.M)
    where = ' after frame {} ({})'.format(*frames[-1]) if frames else ' before the first frame'
    if reason == 'idle-standby':
        # A delayed transition can arrive while the rest of the report is
        # draining. Describe it without crediting a missed fixed checkpoint.
        tail = text[stop.end():].partition('\nUI_TEST ')[0]
        events = [s for s in tail.splitlines() if s.startswith(('LOCK ', 'STANDBY '))]
        if (len(events) >= 5 and events[:2] == ['LOCK mode=locked delay=15', 'LOCK request=1'] and
                re.fullmatch(r'LOCK visible=1 opens=\d+ closes=\d+', events[2]) and
                events[3:5] == ['STANDBY request=1 cause=mode', 'STANDBY visible=1']):
            where += ', 15 s lock and standby reported after stop'
    raise ValueError(f'UI replay {stop[1]} ({reason}){where}')


def clock_probes(text, pattern):
    # Count every invocation, including failed or incomplete reports. A
    # pattern spanning two lines could skip the first of duplicate headers.
    header = re.compile(rf'^\[\w+\] ({pattern})(?: |$)')
    lines = text.splitlines()
    readings = []
    for i, line in enumerate(lines):
        probe = header.match(line)
        if probe:
            require(line == f'[OK] {probe[1]} rc=0' and i+1 < len(lines), 'incomplete clock probe')
            readings.append((probe[1], lines[i+1]))
    return readings


def check_mode_services(text):
    client_owners(text, device_mode.CLIENTS | SYSTEM_CLIENTS)
    device_mode.check_heartbeat(text)
    timed = clock_probes(text, r'PR1\.3 timed owner')
    require(len(timed) == 1 and not re.search(r'^EXIT timed=', text, re.M) and
            f'OWNER TimeService pid={timed[0][1]} uid=1000 gid=1000' in text.splitlines(),
            'unmatched time service owner')
    system_ui = re.findall(r'^System UI pid=(.*)$', text, re.M)
    require(len(system_ui) == 1 and
            f'OWNER ScreenLock pid={system_ui[0]} uid=1000 gid=1000' in text.splitlines(),
            'unmatched sysuid process')
    state = re.search(r'^PROCESS State /sbin/dsme-server pid=([1-9]\d*) ', text, re.M)
    require(state and re.findall(r'^Heartbeat pid=(.*)$', text, re.M) == [state[1]] and
            re.findall(r'^MODE desktop=(.*)$', text, re.M) == ['ready'] and
            not re.search(r'^EXIT (?:Heartbeat|mce)=', text, re.M), 'original mode services unavailable')


def check_lock_decoder(text):
    """Bind the full retail wallpaper to sysuid's actual Qt image plugin."""
    prefix = '/usr/lib/qt4/plugins/imageformats/'
    client_owners(text, {
        'LockDecoder': SYSTEM_CLIENTS['ScreenLock'],
        'LockAmJpeg': ('usr/bin/sysuid', prefix+'libamjpegplugin.so'),
    })
    owners = re.findall(r'^System UI pid=([1-9]\d*)$', text, re.M)
    require(len(owners) == 1 and re.findall(r'^WM jpeg_window=lock (.*)$', text, re.M) == ['pid='+owners[0]] and
            re.findall(r'^OWNER LockDecoder pid=(\d+) ', text, re.M) == owners and
            re.findall(r'^OWNER LockQtJpeg (.*)$', text, re.M) == [f'pid={owners[0]} uid=1000 gid=1000'] and
            re.findall(r'^PROCESS LockQtJpeg (.*)$', text, re.M) ==
            [f'/usr/bin/sysuid pid={owners[0]} QtGui=1 {prefix}libqjpeg.so=0 emulation=0'],
            'wrong retail lock decoder or window owner')
    start = text.find('UI_TEST image=1 label=lock ')
    require(0 <= start < text.find('PROCESS LockDecoder ') < text.find('PROCESS LockAmJpeg ') <
            text.find('PROCESS LockQtJpeg ') < text.find('WM jpeg_window=lock ') <
            text.find('UI_TEST image=2 '), 'lock decoder outside first lock sample')


def check_locks(text):
    """Count only completed, acknowledged transitions with a matching X layer."""
    rows = [line for line in text.splitlines() if line.startswith(('LOCK ', 'STANDBY '))]
    require((rows or 'MODE desktop=ready\n' in text) and
            not re.search(r'^EXIT (?:System UI|screen-service)=(?!0$)', text, re.M),
            'missing lock or incomplete transition')
    opens = closes = cursor = 0
    standby = False
    while cursor < len(rows):
        if rows[cursor].startswith('STANDBY '):
            change = re.fullmatch(r'STANDBY request=(0|1) cause=mode', rows[cursor])
            require(change and opens > closes and (change[1] == '1') == (not standby) and
                    rows[cursor+1:cursor+2] == ['STANDBY visible='+change[1]],
                    'unconfirmed standby transition')
            standby = not standby
            cursor += 2
            continue
        standby = False
        enabled = int(opens == closes)
        if enabled:
            require(re.fullmatch(r'LOCK mode=locked delay=(15|30|60|120|180)', rows[cursor]),
                    'missing MCE indication or unknown timeout')
            cursor += 1
        opens += enabled
        closes += 1-enabled
        require(rows[cursor:cursor+2] == [f'LOCK request={enabled}',
                f'LOCK visible={enabled} opens={opens} closes={closes}'],
                'unconfirmed screen lock transition')
        cursor += 2
    return dict(opened=opens, unlocked=closes)


KEYBOARD_CLIENTS = {
    'Keyboard': ('usr/bin/meego-im-uiserver', 'libmeego-keyboard.so'),
    'KeyboardRaster': ('usr/bin/meego-im-uiserver', 'libfajita-raster.so'),
}


SYSTEM_CLIENTS = {
    'BatteryPlugin': ('usr/bin/sysuid', 'battery-1.so'),
    'BatteryIPC': ('usr/bin/sysuid', 'libbmeipc.so.0'),
    'ScreenLock': ('usr/bin/sysuid', 'libsysuid-screenlock-nokia.so'),
    **sysuid.CLIENTS,
    'ScreenService': ('bin/screen-service', 'libgconf-2.so'),
}


def client_owners(text, roles, *, overlay=False):
    owners = {}
    for role, (program, module) in roles.items():
        lines = re.findall(rf'^PROCESS {role} (.*)$', text, re.M)
        gui = int(program != xserver.SERVER and role not in device_mode.CLIENTS and
                  role not in sensors.CLIENTS and role not in feedback.CLIENTS and
                  program != 'usr/bin/ngfd' and role not in
                  ('ScreenService', 'Store', 'Freedreno', 'AppGLHub', 'Policy', 'KeyService', 'PolicyContext'))
        if overlay and program == feedback.CLIENTS['Feedback'][0]:
            # The retail wakeup source links libQtGui.so.4 in this daemon.
            gui = 1
        boosted_app = program in launcher.ALL_APPS
        executable = launcher.DAEMON if boosted_app else program
        parsed = re.fullmatch(rf'/{re.escape(executable)} pid=([1-9]\d*) QtGui={gui} '
                              rf'{re.escape(module)}=1 emulation=0', lines[0]) if len(lines) == 1 else None
        require(parsed and int(parsed[1]) > 1 and re.findall(rf'^OWNER {role} (.*)$', text, re.M) ==
                [f'pid={parsed[1]} uid=1000 gid=1000'], 'unverified ARM client '+role)
        if boosted_app:
            require(re.findall(rf'^BOOSTED {role} (.*)$', text, re.M) == [f'/{program} pid={parsed[1]}'],
                    'missing application or M booster mapping '+role)
        owners[role] = parsed[1]
    programs = {program for program, _ in roles.values()}
    require(len({(roles[role][0], pid) for role, pid in owners.items()}) == len(programs) ==
            len(set(owners.values())), 'wrong process for a UI module')
    return list(owners)


def card_counts(meta, text):
    """The ARM32 Home cache is independent of xbridge GPU counters."""
    lines = re.findall(r'^CARDS (.*)$', text, re.M)
    filters = re.findall(r'^GPU cards=(.*)$', text, re.M)
    filtered = meta.get('card_filter')
    server = {}
    if filtered:
        row = len(filters) == 1 and re.fullmatch(r'(\d+) declined=(\d+)', filters[0])
        require(row, 'missing or malformed card renderer counters')
        server = dict(delivered=int(row[1]), declined=int(row[2]))
    else:
        require(not filters, 'unexpected GPU card renderer')
    # Interactive panels inspect Home as an Upstart job. Only a UI replay
    # requests the cache counters from inside the ARM32 process.
    import upstart
    panel = upstart.interactive_panel(meta)
    if panel:
        require(meta.get('mode') == 'panel' and meta.get('card_cache') is True and
                filtered is True and not lines, 'unexpected Upstart panel card metrics')
    elif not meta.get('card_cache') or meta.get('mode') != 'ui-check':
        require(not lines and not re.search(r'^(PROCESS|OWNER) HomePaint ', text, re.M),
                'unexpected card metrics')
        return server or None
    client_owners(text, {'HomePaint': ('usr/bin/meegotouchhome', 'libfajita-paint.so')})
    if panel:
        return server
    expected = meta.get('desktop_check') or meta.get('apps_check') or meta.get('motion_check')
    if not lines and not expected:
        return dict(cached=0, filtered=0, invalidated=0, **server)
    worker = meta.get('card_worker')
    suffix = r' gpu=(\d+) missed=(\d+) mismatch=(\d+)' if filtered else ''
    if worker:
        suffix += r' shared=(\d+) checked=(\d+) unavailable=(\d+) native=(\d+)'
    elif filtered:
        suffix += r'(?: shared=(\d+))?'
    row = len(lines) == 1 and re.fullmatch(r'cached=(\d+) filtered=(\d+) invalidated=(\d+)'+suffix, lines[0])
    require(row, 'missing or malformed Home card counters')
    hits, builds, changes, *extra = map(int, row.groups('0'))
    if filtered:
        gpu, missed, mismatch, shared, *checks = extra
        verified = 0
        if worker:
            verified, unavailable, native = checks
            # Validation replies are never rendered. A failed or pending
            # check leaves the original Qt brush in use.
            require(verified + unavailable + mismatch <= 4 and verified + mismatch <= native and
                    verified + mismatch <= shared and (not gpu or verified),
                    'inconsistent background card checks')
            server.update(checked=verified, unavailable=unavailable, native=native)
        if row[7] is not None:
            require(shared <= builds + verified + (mismatch if worker else 0), 'unexpected shared preview count')
            server['shared_inputs'] = shared
        require(gpu + verified + mismatch <= server['delivered'] and
                gpu + missed + (0 if worker else mismatch) <= builds and
                mismatch <= 4, 'inconsistent card renderer counters')
        server.update(gpu=gpu, missed=missed, mismatch=mismatch)
    require(all(n <= 0xffffffff for n in (hits, builds, changes, *extra)) and changes <= builds and
            (builds or (not expected and not hits and server.get('native'))) and
            (not expected or hits > 0), 'inconsistent Home card counters')
    return dict(cached=hits, filtered=builds, invalidated=changes, **server)


def require_graphics(meta, result):
    """Require both the display and preview paths exercised by this replay."""
    timing = result['hardware']['presentation']
    if meta.get('page_flip'):
        require(timing['scanout']['synchronised'], 'missing synchronised scanout')
    if meta.get('card_filter') and meta['mode'] == 'ui-check':
        report = result['retail_ui']
        cards = report['cards']
        require(meta['hardware'].get('mcompositor') and report.get('compositor'),
                'missing window composition')
        require(not cards.get('mismatch'), 'card reference mismatch')
        if meta.get('desktop_check') or meta.get('apps_check') or meta.get('motion_check'):
            require(cards.get('gpu'), 'missing GPU card rendering')


def check_system_info(text):
    rows = re.findall(r'^SYSTEM_INFO (.*)$', text, re.M)
    row = len(rows) == 1 and re.fullmatch(
        r'/usr/bin/sysinfo_service pid=([1-9]\d*) uid=1000 keys=1 model_bytes=10', rows[0])
    require(row and int(row[1]) > 1, 'unverified SystemInfo service')
    return dict(pid=int(row[1]), keys=1, model_bytes=10)


def check_battery(text):
    matches = re.findall(r'^BME (.*)$', text, re.M)
    row = len(matches) == 1 and re.fullmatch(
        r'verified capacity=(0|[1-9]\d?|100) charging=([01]) state=([0-3]) wear=unknown estimates=unknown',
        matches[0])
    require(row and '[OK] ContextKit directory rc=0' in text and
            '[OK] ContextKit subscriber rc=0' in text and 'EXIT Power context=' not in text,
            'missing original battery readers')
    level, charging, state = map(int, row.groups())
    # The original subscriber suppresses the charging indicator at full.
    indicator = charging if state != 3 else 0
    require((level == 0) == (state == 0) and re.findall(r'^CONTEXT (.*)$', text, re.M) ==
            [f'verified capacity={level} charging={indicator}'], 'inconsistent battery readings')
    hal = re.findall(r'^BATTERY_HAL (.*)$', text, re.M)
    data = len(hal) == 1 and re.fullmatch(
        rf'pid=([1-9]\d*) capacity={level} bars={level}/100 mv=(\d{{4}}) signal={level}', hal[0])
    saving = re.findall(r'^MCE psm=(.*)$', text, re.M)
    require(data and int(data[1]) > 1 and 3500 <= int(data[2]) <= 4500 and
            re.findall(r'^BUS system com\.nokia\.bme (.*)$', text, re.M) == [f'pid={data[1]} other=0'] and
            saving in (['0'], ['1']) and not re.search(r'^EXIT (?:battery-hal|hald-addon-bme)=', text, re.M),
            'unconfirmed original BME signals or power saving state')
    return dict(capacity=level, charging=charging, state=state, mv=int(data[2]), power_saving=saving == ['1'])


def check_applet(text, label, roles):
    # One DCP launch can open another. Bind the modules to the window
    # captured on this page, independently of the Settings home process.
    client_owners(text, SYSTEM_CLIENTS | roles)
    pid = re.search(rf'^OWNER {next(iter(roles))} pid=(\d+) ', text, re.M)[1]
    owners = list(re.finditer(rf'^WM applet={label} (.*)$', text, re.M))
    windows = list(re.finditer(rf'^UI_TEST image=\d+ label={label} front=duicontrolpanel\.launch '
                               r'window=([1-9a-f][0-9a-f]*) lock=0 phase=0 ', text, re.M))
    require(len(owners) == len(windows) == 1 and
            owners[0][1] == f'window={windows[0][1]} pid={pid}' and
            text.find('\nUI_TEST image=', owners[0].end()) == windows[0].start()-1,
            'unverified Settings applet '+label)
    return list(roles)


def check_editor_modules(text):
    """Use the live sheet owner. Settings can launch another DCP process."""
    clients = check_applet(text, 'preview', {'Wallpaper': (DCP, 'libwallpaperapplet2.so')})
    pid = re.search(r'^OWNER Wallpaper pid=(\d+) ', text, re.M)[1]
    for role, plugin in (('WallpaperAmJpeg', 'libamjpegplugin.so=1'), ('WallpaperQtJpeg', 'libqjpeg.so=0')):
        require(re.findall(rf'^OWNER {role} (.*)$', text, re.M) == [f'pid={pid} uid=1000 gid=1000'] and
                re.findall(rf'^PROCESS {role} (.*)$', text, re.M) ==
                [f'/{launcher.DAEMON} pid={pid} QtGui=1 /usr/lib/qt4/plugins/imageformats/{plugin} emulation=0'],
                'wrong wallpaper editor module '+role)
    return clients


def check_clients(text, *, configured=True):
    home = {
        'DCP': (DCP, 'libduicontrolpanel.so'),
        'Brightness': (DCP, 'libdisplayapplet.so'),
        'ControlPanelAdapter': (DCP, 'libfajita-dcp.so'),
    }
    # Historical isolated replays predate the Settings home window record.
    if configured or 'WM applet=settings ' in text:
        clients = list(SYSTEM_CLIENTS) + check_applet(text, 'settings', home)
    else:
        clients = client_owners(text, SYSTEM_CLIENTS | home)
    clients += check_applet(text, 'battery', {
        'Battery': (DCP, 'libbatteryapplet.so'),
        'BatteryAPI': (DCP, 'libqmsystem2.so.1'),
        'BatteryBackend': (DCP, 'libbmeipc.so.0'),
    })
    time_roles = {'DateTime': (DCP, 'libdatetimeapplet.so'), 'TimeAPI': (DCP, 'libqmsystem2.so.1'),
                  'TimeClient': (DCP, 'libtimed.so.0')}
    clients += check_applet(text, 'clock', time_roles)
    check_applet(text, 'twelve', time_roles)
    require(clock_probes(text, r'GConf \w+ format') ==
            [('GConf clock format', '24'), ('GConf twelve format', '12')],
            'expected PR1.3 24 to 12 hour format change')
    return clients + check_applet(text, 'about', {
        'About': (DCP, 'libaboutapplet.so'),
        'QtSystemInfo': (DCP, 'libQtSystemInfo.so.1'),
    })


SHOTS = ('home lock cancel unlocked settings light phone display timeout short_timeout standby single woken battery language '
         'clock hour_menu twelve region input apps calendar notification privacy events tones about wallpaper preview '
         'editor_home reopened discarded chosen applied root over_dcp resumed '
         'final_home last_lock last_home').split()


# Small invariant bands from the Chinese PR1.3 270-degree renderer. Match the
# page headings and changed choices independently of the clock, charge,
# date, XIDs and the wallpaper thumbnails loaded asynchronously by Tumbler.
TITLES = {
    'home': desktop.HOME_HEADING,
    'settings': 'd03f89742e6c071371a8aa7c97943173d4d53eb26c2523f66f5d37475c06bcfa',
    'phone': '457fcae7342c82381e0fa571d0810db6cd265432d183d983ddfb46597a2068ce',
    'display': '18ef3737281176cb03001ea6ae2207132f1b556b1ff8eb04a1f41fd8a453aa4e',
    'battery': '2e0220c3fda2fff3d787402d32d8f0f1fe7af197c0265ab47e5b45dec8144c2c',
    'input': '906c88c975a356695e513ab9beb38e68e036d0fa788cff33c160e6e4eb6e381b',
    'language': '8a6618cc0b84462d4e105c4be593c76d66bb70b0ec6f292e08c3ae72a5dddeb4',
    'apps': '3d35e5e8d6e26b24ac99668876647c7a28a923152a8410f8619419c62b5b01df',
    'region': 'f51fb7d93dd35260c7aa45ef0d79fc1d4905f484c3d464f3cfdab5a1d895451e',
    'clock': 'd0fbb1b1d62ef037268e754c0fa36f276443312a57deb1c876ea870b0642ebc7',
    'notification': '6423529b89b713ed4f4ab7aa79f33a37b92fb96b6ca8e5563e63372ffa4816ff',
    'tones': 'e9cbc879c4fc1f57e9241d9c3e42b7f5acab240efa5b52a4c8a9dc7adc626fab',
    'calendar': 'f381cda8d592bc7a7909ff2d47a300f54d4c74c3382ad38fde453cd657428676',
    'about': '59077d2fc611f22665056393068324ba6cd988b82645d7c0baa68089dcb44624',
    'wallpaper': '421b19644fb092848435ea62fdcd44b11ae37cc03a95aa2d90e1f2fb28d8eb97',
}
BANDS = {
    'lock': (240, 780, '3b09dfd230e36e3ccc39e551d082792ef271abf096d4cc821ccce4561c96c581'),
    'display': (96, 177, '999a3db5cc98d24a56c754ebc009c8572e76d321ee58e51b0a0a8a156d4d5c6b'),
    'short_timeout': (96, 177, '7ec44756fbc28be92ce99ef67bd1bd102549922a5cb738d19b961000d22459a5'),
    'timeout': (249, 306, 'a4d35c9996f49ccbe702ed45708a5c8c5ae0bebf57628cd4a8087eda58a6d302'),
    'clock': (270, 340, '7c6617eae8c2632139e0a940954a83856bf143a0c67ceee557d5faa9c5e63335'),
    'hour_menu': (338, 402, 'd97cc9b2f1dbc631ea6db4fa17feec548d7c916521a112cab20332f46f6428ef'),
    'twelve': (270, 340, '2616ba80240254748618e92fc5ea029dd01d04e3550263eec937a9825f2f4b32'),
    'about': (147, 200, '3e562874861a1c172db44c1dbcf880c77b18ea5538942c5a9228a0b2d767c472'),
    'battery': (300, 397, 'd212c53ee85817443f2d69ace00c9ce88aae5f5a0267526d4ae0b7489bf76dd2'),
    'notification': (103, 171, 'e2f46d51bbdf78a60401bfc81a012a63f8a3071344d5169b2d8e43e96ac06023'),
    'privacy': (103, 171, '94ec0e0ff9bf454df0fd6ee6d1b5ff917bf54273ea18e2e8141886d75d2c02ee'),
    'events': (103, 171, '7ebbd3f2a5465176aa3b5676c8142072ef2f577d57ca158c15e2d4b85f559907'),
    'preview': (0, 114, 'bdbb7219f9bf0955909710cca758835b86069cce30ee3f394f00602420f3b3b5'),
    'chosen': (240, 780, '5b0144e414f057adc0350e96eea973487215978fb5153e524adb8e6e62d871a2'),
    'over_dcp': (240, 780, '837dfa7ad56d7becbac1ced25c288ddcbf71eaad8b77c83e697bf08700e18615'),
}


def bright_pixels(rgb, x, y, width, height):
    count = 0
    for row in range(y, y+height):
        start = (row*480+x)*3
        for pos in range(start, start+width*3, 3):
            count += min(rgb[pos:pos+3]) >= 218
    return count


# SHA-256 of each PR1.3 icon-l-calendar-DD.png as 80x80 RGB on black.
# Qt premultiplies each channel as (x + (x >> 8) + 128) >> 8, x = alpha * c.
CALENDAR_DATES = (
    '22d447e0ac31b0805898313d60a19609bcdb04f97e9f3720c8ac7f1d9412d148',
    'fdd522729e220bd620098babd7ec73c07af3feafcf2b84fcee722cbbb779e682',
    '7c2b17446b09a06573c66399191b539cee37847a0da45665d49515ddbcddf242',
    '44fabf9f7ff540640a089d0a78d2c0b6cb9f2d65d4d5cb0c17cf8c8b57b2b053',
    'dcef24a8afbb2752f2d7389d67704f0ee141375ac87776e84fc8ddb66e3850cc',
    'dc3ee4b79db3dbd3464a975246190e396c8b48962dd1eb7f6db2ea2b2bfac67d',
    'c48304046b5d630a8687889b167683aa3ea9379616f8a221652b6a80be301bc8',
    '5241eac0f9e6ad62cd4029d461af85f0c12d5e4529c09e006bcef01118bfcaaa',
    '497193632252a5cdbbb3952b67e524ff9c2f9702caebdbae94dd34a4f33f0c16',
    '4d574bb42384f899ff4dda71120ba8f81f5b56e2c0b3059439fff61eb21fb62c',
    'aa316c77b1d2c2605046e15288f2ab4a1b503e60ce7e30aed9ba114b67ede49b',
    'c06dc84d318a4bdb5dcfba6937de8150b1231691f22e83389ea9baa8832ddcc7',
    '5d23e962086a0604614ef2bec86bcf5e1165b6d612be7fc470d3d68677619dcc',
    'eaf4bc41506d68d044f8675e2bdc461003d2bbf42e15785022e3720d4e084e5a',
    'e4e23e3279490dcd6010154a97c6e1f2af2da7c58e02dcbfcb5799bf774c1aee',
    '3d1d57d0c662b5621cb493f77dba628d3aa20de6007a139efdf3df76ef6f9755',
    '233328b2c0e26f02fe4c2775a56ffd374ded167e354f008d8a409911aa63121f',
    '4e333fb15ed4249cb5c63494c35daa4e067398e846c9e0ed0a2209463c3dcb74',
    '9d099686bdc19471f709a30437ea5b83fa6d22586583123773091cd4e0e38613',
    'd9cfe04a297f674bfcd73870e236fe4e429dc408c884e5f2858318374d63b115',
    '6ee0b8fa790def672453aca5830ea9046cc5f866effef2c05476405434cc2417',
    'a146b9a77ed776fa0af230d2a8839aa6820eaee19553a764fd4296096c9ea663',
    '7b21beb7aaf6b527279d184a41b6183d14d34e5bfe138c4e36ca8e4ded652dfb',
    '0974e2e7725ea0ccd47da4be95cdf363fd37b19c06e72926f230abeb14b11b0d',
    'bbfdfea6a52086b9ff6cfd4723785dfb605de6b5cf4fce64738fe03fff8c4e7b',
    '6e39e05bc8ee0f20d3dc3033ca790b03cf9e6167b062ade993d8c79ed7c48672',
    'f1793dfdd2bfdb0f4850b88fdec766d61603c2c9fd0123a03dca03fcd73d7e09',
    'cb0be3e2bd9c1d785451b108dbeebee58f902d69bacd0159c6b0697ca3ca0816',
    'a9393ab36e9a12cbb22bd23d403c9b5791e0efcaf35d725759efe89d57fc4fc1',
    'd1c0cd391bdcc69b90737204374eb5305183301c3ef7a029f34ef6cef8d18204',
    '51c6ea480fe4bedc513a3af80318ac2223603c675f9dcb126b572b00bb10bd56',
)


def without_calendar(rgb, *, scroll=0):
    blank = bytearray(rgb)
    # After a long scroll the date has left the viewport completely.
    for row in range(max(36, 208 - scroll), 288 - scroll):
        start = (row*480 + 257)*3
        blank[start:start+240] = bytes(240)
    return bytes(blank)


def home_clean(rgb, *, scroll=0):
    blank = bytearray(without_calendar(rgb, scroll=scroll))
    for row in range(36, 854):
        start = (row*480 + 470)*3
        blank[start:start+30] = bytes(30)
    return bytes(blank)


def launcher_scroll(text, role, app, labels):
    """Bind each native icon observation to its preceding readback."""
    previous, observed = None, []
    for label, tile in re.findall(r'^UI_TEST image=\d+ label=(\w+) |^WM tile=(.*)$', text, re.M):
        if label:
            previous = label
        else:
            observed.append((previous, tile))
    _, y = launcher_grid.tile(role, overlay=True)
    for scroll in launcher_grid.SCROLLS:
        if observed == [(label, f'{app} y={y-scroll}') for label in labels]:
            return scroll
    raise ValueError('missing or inconsistent original launcher icon '+app)


# Home shades the first ten rows under the status bar after a scroll.
TOP_SHADE = (157, 166, 177, 188, 198, 208, 218, 229, 239, 249)


def check_scroll_overlap(actual, reference, offset):
    for row in range(36, 854 - offset):
        src = row + offset
        expected = reference[src*1440:(src+1)*1440]
        if row < 36 + len(TOP_SHADE):
            factor = TOP_SHADE[row - 36]
            expected = bytes((value*factor + 127)//255 for value in expected)
        require(actual[row*1440:(row+1)*1440] == expected,
                'scrolled launcher does not match original Home')


def check_calendar(rgb, text, *, first=True, scroll=0):
    samples = re.findall(r'^CLOCK source=host sample=([0-9]{10}) realtime=[0-9]{10}$', text, re.M)
    require(len(samples) == 1, 'missing session time')
    local = int(samples[0]) + 8*3600
    # Allow a Shanghai midnight during startup or the 150 s replay.
    days = {time.gmtime(local + seconds).tm_mday for seconds in (0, 60 if first else 210)}
    icon = b''.join(rgb[row*1440+257*3:row*1440+337*3] for row in range(208 - scroll, 288 - scroll))
    require(sha(icon) in {CALENDAR_DATES[day-1] for day in days}, 'wrong Calendar icon or day')


def body_digest(label, rgb, text, launcher_shots):
    if label in launcher_shots:
        check_calendar(rgb, text, first=label == 'home')
        rgb = home_clean(rgb)
    return sha(rgb[36*1440:])


# The full launcher adds Music Store, Store, Facebook and Twitter above
# Settings. All four Blanco icons match their 80x80 sources over black.
# Use the same date and transient scrollbar treatment as older captures.
RETAIL_HOME = '9ab9714d5d62496c78dee408189321f6601eef3668688a55b39ff8ac6c8c1578'
# Blue lights.jpg through the original ARM JPEG plugin. The earlier
# selected-file layout had only libqjpeg.so. Keep the same 540 full rows.
RETAIL_LOCK = 'f065f8bff0638580b9b9842db6c4d0cc76c9c1abacbc5e62d5bbd2a0b2914d32'

# The PR1.3 GConf default selects the second row (30 s). The title
# alone can already match while the options are still moving.
TIMEOUT_DIALOG = '28b44d614f11f1ac2153fec5b9dcb125a6df252dfadf7e3fb5dd4e015f7277b7'
# Same full bands and dialog. The complete lower filesystem keeps Nokia
# Pure's hintslight rule, including the time values in the Display applet.
RETAIL_TIMEOUT_DIALOG = '5f568d75725948ae8cc41e1ff697cd7851f779e10191b1f6e0f360bed404c6eb'
RETAIL_BANDS = {
    'display': 'a6100a6dc18797640922b3de9f62ff206a8145ff8f8930fec749034a058ae369',
    'short_timeout': '9e318495e0b1a9234782f772469fb6dc1e871a1189ae33b6c3139d5992b03a79',
    'clock': '4e1b3481fe7e475fdcc90bf6a60f2d7e67eabe184ca1ec3c0b428d87fff76336',
    'twelve': 'eefea6b1609e5cf14c3e5c204c346e08480737a8c68a8dc19e09bc9a6a73d53c',
    'events': '72d75af11b05ce4ab653d01757d140b5ea90c2de4ef83e2d197ba38dbd0654e8',
    # About includes the offline factory fallback from the retail generator.
    'about': 'c26ed203f788bfae240f97e584a7f2631278ece2395c5159b78a13b7a2c71383',
    # The same retail Antti_Uotila.jpg through the original AM JPEG plugin.
    'preview': 'a6ddc77869286b12fac169bd51e376dd920f8b31cd25454cbb25307394d272b8',
    'chosen': '50fd9324ee1d50b90461b6de48b930ce0d014a20ce2adc66a2796af3348de008',
    'over_dcp': '2efbd3cc021728df4caa14651fbf5247e25a882032a5c00fa5d4790550f2151b',
}


def check_render(label, rgb, *, overlay=False):
    require(len(rgb) == 480*854*3, 'wrong portrait size')
    if label == 'home':
        if overlay:
            require(sha(home_clean(rgb)[36*1440:]) == RETAIL_HOME, 'wrong PR1.3 retail launcher')
        rgb = without_calendar(rgb)
    if label in TITLES:
        # The transient scroll indicator occupies columns 471 to 474.
        heading = b''.join(rgb[y*1440:y*1440+468*3] for y in range(36, 96))
        expected = TITLES[label]
        require(sha(heading) == expected, 'wrong PR1.3 page '+label)
    if label == 'tones':
        # PR1.3 can place this 448-pixel widget flush left or inset 16 px.
        # Compare the entire profile and step-two slider in either position.
        expected = 'ab335fd14e7baab3f1982d89b84b14fa294bde4f002636ef775520f4c5f7e0f6'
        require(any(sha(b''.join(rgb[y*1440+3*x:y*1440+3*(x+448)] for y in range(96, 234))) == expected
                    for x in (0, 16)), 'wrong Sound profile or volume slider')
    if label in BANDS:
        first, end, digest = BANDS[label]
        if overlay and label == 'lock':
            digest = RETAIL_LOCK
        elif overlay:
            digest = RETAIL_BANDS.get(label, digest)
        band = rgb[first*1440:end*1440]
        if label == 'about':
            # The same transient scroll indicator as in the heading can
            # still be fading over this otherwise black four-pixel strip.
            band = b''.join(band[y:y+471*3] + bytes(12) + band[y+475*3:y+1440]
                            for y in range(0, len(band), 1440))
        require(sha(band) == digest, 'wrong PR1.3 content '+label)
        if label == 'timeout':
            expected = RETAIL_TIMEOUT_DIALOG if overlay else TIMEOUT_DIALOG
            require(sha(rgb[249*1440:622*1440]) == expected, 'incomplete timeout dialog')
    if label in ('home', 'settings', 'root', 'last_home'):
        require(bright_pixels(rgb, 373, 0, 107, 36) >= 40, 'missing status time '+label)
    if label in ('lock', 'cancel', 'over_dcp', 'woken', 'last_lock'):
        require(bright_pixels(rgb, 225, 42, 250, 128) >= 900 and
                bright_pixels(rgb, 208, 170, 267, 50) >= 200, 'missing lock time or date '+label)
    if label in ('standby', 'single'):
        # The stock standby clock moves periodically. Allow the full
        # portrait surface while rejecting a blank panel or wallpaper.
        zero = rgb.count(0)
        bright = bright_pixels(rgb, 0, 0, 480, 854)
        require(zero * 100 >= len(rgb) * 95 and bright >= 1300,
                f'missing PR1.3 standby clock {label} (bright={bright}, zero bytes={zero}/{len(rgb)})')


HOME_SHOTS = ('home', 'lock', 'cancel', 'unlocked', 'editor_home', 'final_home', 'last_lock', 'last_home')
ROLES = {name: 'home' if name in HOME_SHOTS else 'duicontrolpanel.launch' for name in SHOTS}
LOCK_SHOTS = ('lock', 'cancel', 'over_dcp', 'standby', 'single', 'woken', 'last_lock')
CLASSES = {'home': 'meegotouchhome/Meegotouchhome',
           'calc': 'calc/Calc', 'notes': 'notes/Notes', 'clock': 'clock/Clock',
           'organiser': 'organiser/Organiser',
           'call-history': 'call-history/Call-history', 'messaging-ui': 'messaging-ui/Messaging-ui',
           'camera-ui': 'camera-ui/Camera-ui', 'grob': 'browser/Grob', 'search': 'search/Search',
           'feedreader': 'feedreader/Feedreader', 'office-tools': 'office-tools/Office-tools',
           'video-suite': 'video-suite/Video-suite',
           'accounts-ui': 'accounts-ui/Accounts-ui',
           'emailplugin': 'emailplugin/Emailplugin',
           'mail': 'mail/Mail',
           'sync-ui': 'sync-ui/Sync-ui',
           'share-ui': 'share-ui/Share-ui',
           'transfer-ui': 'transfer-ui/Transfer-ui',
           'appgl-test': 'appgl-test/Appgl-test',
           'meego-terminal': 'meego-terminal/Meego-terminal',
           'angrybirdsfreemagic': 'angrybirdsfreemagic/Angrybirdsfreemagic',
           'maps': 'maps/Maps',
           'drive-qml': 'nokia-drive-qml/Drive-qml',
           'fajita-power': 'fajita-power/Fajita-power',
           'duicontrolpanel.launch': 'duicontrolpanel.launch/Duicontrolpanel.launch',
           'contacts': 'contacts/Contacts', 'gallery': 'gallery/Gallery', 'userguide': 'userguide/Userguide',
           'music-suite': 'music-suite/Music-suite'}


def replay_images(text, *, shots=None, roles=ROLES, locked_shots=LOCK_SHOTS, swipes=2, cancelled=1):
    """Match each readback to the last confirmed state at capture time."""
    if shots is None:
        shots = SHOTS
    surfaces = {}
    front = None
    locked = standby = changing = isolated = finished = False
    images = []
    require(text.splitlines().count('WM observer=1 composite=0.4') == 1, 'missing original desktop observer')
    for line in text.splitlines():
        if line.startswith('UI_CHECK '):
            require(not isolated and line == 'UI_CHECK isolated=1', 'wrong UI check marker')
            isolated = True
        elif line.startswith('X_WINDOW '):
            window = re.fullmatch(r'X_WINDOW ([1-9a-f][0-9a-f]*) (\S+) xy=0,0 wh=854x480 .*', line)
            if window:
                surfaces[window[1]] = window[2]
        elif line.startswith('FRONT '):
            front = line
        elif line.startswith(('LOCK request=', 'STANDBY request=')):
            changing = True
        elif line.startswith('LOCK visible='):
            locked = line.startswith('LOCK visible=1 ')
            standby = changing = False
        elif line.startswith('STANDBY visible='):
            standby = line == 'STANDBY visible=1'
            changing = False
        elif line.startswith('END '):
            require(not finished and re.fullmatch(
                rf'END status=0 updates=[1-9]\d* touch=0 swipes={swipes} cancelled={cancelled} errors=0', line),
                'wrong UI check counters')
            finished = True
        elif line.startswith('UI_TEST '):
            index = len(images)
            require(isolated and not finished and not changing and index < len(shots),
                    'unexpected UI readback')
            label = shots[index]
            match = re.fullmatch(rf'UI_TEST image={index} label={label} front=([\w.-]+) window=([1-9a-f][0-9a-f]*) '
                                 r'lock=([0-9a-f]+) phase=([02]) hash=([0-9a-f]{8})', line)
            require(match, 'missing UI image '+label)
            role, window, lock, phase, digest = match.groups()
            require(role == roles[label] and front == f'FRONT {role} id={window}' and
                    surfaces.get(window) == CLASSES[role],
                    'wrong foreground '+label)
            require((phase == '2') == (int(lock, 16) != 0) == locked ==
                    (label in locked_shots) and
                    standby == (label in ('standby', 'single')) and
                    (not locked or surfaces.get(lock) == 'sysuid/Sysuid'), 'wrong lock layer '+label)
            images.append((label, window, lock, digest))
    require(finished and len(images) == len(shots), 'incomplete UI replay')
    return images


def clock_checks(text, images, last, *, configured_case=None, transfer_ms=0):
    """Match both launcher pages to the running session's wall clock."""
    rows = re.findall(r'^WM clock=(.*)$', text, re.M)
    source = re.findall(r'^CLOCK source=host sample=[0-9]{10} realtime=([0-9]{10})$', text, re.M)
    require(len(source) == 1 and len(rows) == 2, 'missing status clock samples')
    start = int(source[0])
    samples = {}
    for label, row in zip(('home', last), rows, strict=True):
        hit = re.fullmatch(rf'{label} image=(\d+) utc=(\d+)', row)
        require(hit and int(hit[1]) < len(images) and images[int(hit[1])][0] == label,
                'unmatched clock readback')
        samples[label] = int(hit[2])
    require(type(transfer_ms) is int and transfer_ms >= 0 and
            (not transfer_ms or configured_case in CORE_REPLAYS), 'unexpected replay transfer')
    if configured_case:
        import upstart
        # The layer receipt measures only transfer and read-only mount. Exclude
        # that interval and the observed post-Home wait from the first frame
        # budget. The script and the wall-clock samples keep their own limits.
        phases = re.findall(r'^PANEL_REPORT phase=(boot|home) uptime=(\d+)$', text, re.M)
        require([phase for phase, _ in phases] == ['boot', 'home'], 'missing panel clock anchors')
        boot, home = (int(ms) for _, ms in phases)
        done = upstart.replay_init_us(text) // 1000
        wait = max(0, done - home)
        require(0 < boot and boot + transfer_ms <= home <= boot + transfer_ms + 60_000 and
                boot + transfer_ms <= done and
                wait <= replay_boot_seconds(configured_case) * 1000 and
                start + (done - boot) // 1000 <= samples['home'] and
                samples[last] <= samples['home'] + CHECK_SECONDS, 'invalid startup clock interval')
        start += (transfer_ms + wait) // 1000
    require(start <= samples['home'] <= start+60 and
            samples['home']+90 <= samples[last] <= start+CHECK_SECONDS+60,
            'invalid clock observation interval')
    return samples


def check_status_time(rgb, utc, *, overlay=False):
    # The port uses Asia/Shanghai. sysuid asks QmHeartbeat for the next
    # minute plus one to two seconds. Include the capture's partial second.
    shown = pixels.status_time(rgb, overlay=overlay)
    stamps = (time.gmtime(utc+8*3600-offset) for offset in (0, 3))
    require(shown in {f'{v.tm_hour}:{v.tm_min:02d}' for v in stamps},
            f'stale status clock {shown} at UTC {utc}')


def verified_frames(session, images, *, originals=None, clocks=None, doubled=(), bilinear=False, overlay=False):
    from verify import reverse_rgb, fnv32

    checksums = json.loads((session/'frames.json').read_bytes())
    require(len(images) == len(list(session.glob('frame-*.png'))) and
            set(checksums) == {str(i) for i in range(len(images))}, 'wrong UI replay length')
    for index, (label, window, lock, digest) in enumerate(images):
        data = (session/f'frame-{index:02}.png').read_bytes()
        require(sha(data) == checksums[str(index)], 'wrong PNG '+label)
        rgb = reverse_rgb(data, double=label in doubled, bilinear=bilinear)
        require(fnv32(rgb) == digest, 'readback mismatch '+label)
        if clocks and label in clocks:
            check_status_time(rgb, clocks[label], overlay=overlay)
        if originals is not None:
            originals[label] = data
        yield label, window, lock, rgb


def check_settings_scrolls(text):
    """Each Settings list drag and its tap must start on a stationary active page."""
    events = iter(re.findall(r'^WM settings_target=(.*)$|'
                             r'^UI_TEST image=\d+ label=(battery|language|events|tones|about|wallpaper) ',
                             text, re.M))
    for expected in ('battery', (61500, 750), (62300, 204), 'language', 'events', (100400, 124),
                     (101400, 670), 'tones', (107900, 750), (108600, 684), 'about', (111200, 124),
                     (112000, 750), 'wallpaper'):
        record, label = next(events, ('', ''))
        if isinstance(expected, str):
            require(label == expected, 'misplaced Settings scroll')
            continue
        match = re.fullmatch(r'(\d+) y=(\d+) stable_ms=(\d+) wait_ms=(\d+)', record)
        require(match, 'missing Settings scroll target')
        when, y, stable, wait = map(int, match.groups())
        require((when, y) == expected and 250 <= stable <= wait <= 900,
                'misplaced, late or moving Settings scroll target')
    require(next(events, None) is None, 'unexpected Settings scroll target')


def check_scroll_intervals(text, trace):
    """Match the four drag-to-tap intervals against actual input steps."""
    # check_settings_scrolls has already pinned all eight times and rows.
    targets = [int(t) for t in re.findall(r'^WM settings_target=(\d+) ', text, re.M)]
    first = SHOTS.index('battery')
    last = SHOTS.index('wallpaper')
    current = -1
    steps = []
    for event in trace:
        if event['kind'] == 'image':
            current = event['index']
        elif event['kind'] == 'step' and first <= current < last:
            steps.append((current, event))
    # STROKE and TOUCH in Settings, without the Desktop volume action.
    drags = [i for i, (_, step) in enumerate(steps) if step['action'] == 3]
    require(len(drags) == 4 and len(targets) == 8, 'incomplete Settings drag trace')
    previous = 0
    for i, label, start, end in zip(drags, ('battery', 'events', 'tones', 'about'), targets[::2], targets[1::2]):
        require(i+1 < len(steps), 'missing Settings tap after drag')
        page, drag = steps[i]
        after, tap = steps[i+1]
        require(page == after == SHOTS.index(label) and tap['action'] == 1 and
                tap['step'] == drag['step']+1 and drag['us'] > previous and
                tap['us'] - drag['us'] >= (end-start)*1000,
                'short or interrupted Settings drag interval')
        previous = tap['us']


def check_sound_steps(text):
    # Correlate the Settings image with the board service, independently
    # of what the original applet paints in its own cached state.
    rows = re.findall(r'^MAIN_VOLUME (.*)$|^UI_TEST image=\d+ label=(tones) .*$', text, re.M)
    require([step or label for step, label in rows] == ['read=1', 'set=2', 'tones', 'set=1'],
            'unconfirmed Sound volume changes')
    target = re.findall(r'^WM (sound_slider=.*)$', text, re.M)
    event = len(target) == 1 and re.fullmatch(
        r'sound_slider=(0|16) stable_ms=(\d+) tap_ms=(\d+)', target[0])
    require(event and 0 < int(event[2]) <= int(event[3])-250 and 4000 <= int(event[3]) <= 6000 and
            text.index('MAIN_VOLUME read=1') < text.index('WM '+target[0]) <
            text.index('MAIN_VOLUME set=2'), 'missing or moving Sound slider')
    return int(event[3])


def check_idle(text):
    """Measure the idle lock from the last release in Display settings."""
    idle = text.partition(' label=short_timeout ')[2].partition(' label=battery ')[0]
    samples = re.findall(r'^WM idle_ms=(.*)$', text, re.M)
    times = re.fullmatch(r'(\d+) sample_ms=(\d+)', samples[0]) if len(samples) == 1 else None
    require(times and 15000 <= int(times[1]) <= int(times[2]) and
            'POWER_EDGE ' not in idle and 'LOCK mode=locked delay=15\n' in idle,
            'missing or premature idle lock')
    order = re.findall(r'^STANDBY visible=[01]$|^WM idle_ms=.*$| label=(?:standby|single|woken) ', idle, re.M)
    require(order == ['STANDBY visible=1', 'WM idle_ms='+samples[0], ' label=standby ',
                      ' label=single ', 'STANDBY visible=0', ' label=woken '],
            'wrong standby or double-tap order')
    return int(times[1])


# The first full-screen sheet draw still has the pressed button. These
# 37 x 36 RGB grids matched before and after the X11 lifetime change.
# Keeping a stale texture also avoids black pages but loses this feedback.
SHEET_PRESS = {'cancel': (4006519871, 403572), 'done': (3688950174, 400649)}
RETAIL_SHEET_PRESS = {'cancel': (2579834241, 403590), 'done': (2012731303, 400671)}


def sheet_motion(action, swaps, pages, *, overlay=False):
    """Follow the original 350 ms position animation through the display queue."""
    from motion_replay import steady_entry

    press = RETAIL_SHEET_PRESS if overlay else SHEET_PRESS
    require(swaps and swaps[0][2:] == press[action], 'wrong sheet press '+action)
    # Allow the same 35 ms timing tolerance as entry. The group can also
    # start with two stationary 60 Hz ticks before the first translation.
    gaps = [b[1]-a[1] for a, b in zip(swaps, swaps[1:])]
    require(315000 <= swaps[-1][1]-swaps[0][1] <= 420000 and steady_entry(gaps),
            'wrong sheet swap timing '+action)
    matches = []
    next_swap = 0
    for _, read, flip, tag, total in pages:
        for i in range(next_swap, len(swaps)):
            _, when, key, value = swaps[i]
            if when < read < flip <= when+50000 and (key, value) == (tag, total):
                matches.append((i, flip, tag))
                next_swap = i+1
                break
    # Identical stationary swaps can coalesce. Require moving samples
    # in order and both ends, independently of the later thumbnail reload.
    distinct = len({tag for _, _, tag in matches})
    require(distinct >= 14 and matches[0][2] == swaps[0][2] and matches[-1][2] == swaps[-1][2] and
            steady_entry([b[1]-a[1] for a, b in zip(matches, matches[1:])]),
            'missing sheet motion on active pages '+action)
    return dict(swaps=len(swaps), pages=len(pages), distinct=distinct,
                duration_us=swaps[-1][1]-swaps[0][1])


def check_sheets(text, tags, *, overlay=False):
    """A correct gallery at both endpoints can hide a black sheet during dismissal."""
    rows = iter(line for line in text.splitlines() if line.startswith(('UI_TEST image=', 'WM sheet=')))
    last_page = last_time = last_swap = last_draw = 0
    results = {}
    for action, first, last in (('cancel', 'reopened', 'discarded'), ('done', 'chosen', 'applied')):
        prefix = 'WM sheet='+action
        for line in rows:
            require(line.startswith('UI_TEST image='), 'unexpected sheet sample')
            if f' label={first} ' in line:
                break
        begin = re.fullmatch(prefix+r' begin=(\d+) swap=(\d+)', next(rows, ''))
        require(begin and int(begin[1]) > last_page and int(begin[2]) >= last_swap, 'missing sheet start '+first)
        last_page, last_swap = map(int, begin.groups())
        swaps, pages = [], []
        for line in rows:
            if line.startswith('UI_TEST image='):
                require(f' label={last} ' in line, 'wrong sheet endpoint '+last)
                break
            swap = re.fullmatch(prefix+r' swap=(\d+) us=(\d+) tag=(\d+) sum=(\d+)', line)
            if swap:
                number, when, tag, total = map(int, swap.groups())
                require(number == last_swap+1 and last_draw < when < 2**32
                        and tag < 2**32 and 0 < total < 37*36*3*255, 'missing or blank sheet swap '+action)
                swaps.append((number, when, tag, total))
                last_swap, last_draw = number, when
                continue
            sample = re.fullmatch(prefix+r' page=(\d+) read=(\d+) us=(\d+) tag=(\d+) sum=(\d+) ok=1', line)
            require(sample, 'unverified sheet page '+action)
            page, read, time_us, tag, total = map(int, sample.groups())
            require(page == last_page+1 and 0 < read < time_us < 2**32 and time_us > last_time and tag < 2**32 and
                    0 < total < 37*36*3*255, 'missing or blank sheet page '+action)
            last_page, last_time = page, time_us
            pages.append((page, read, time_us, tag, total))
        require(next(rows, '') == f'{prefix} end={last_page} swap={last_swap}' and pages and pages[-1][3] == tags[last] and
                len({p[3] for p in pages} - {tags[first], tags[last]}) >= 2, 'incomplete sheet transition '+action)
        results[action] = sheet_motion(action, swaps, pages, overlay=overlay)
    require(not any(line.startswith('WM sheet=') for line in rows), 'extra sheet samples')
    return results


def check_wallpaper(text, frames, tags, *, overlay=False):
    gallery = frames['wallpaper']
    sheets = check_sheets(text, tags, overlay=overlay)
    require(gallery['window'] == frames['discarded']['window'] == frames['applied']['window']
            and all(frames[k]['window'] != gallery['window'] for k in ('preview', 'chosen'))
            and frames['preview']['window'] == frames['reopened']['window']
            and frames['preview']['body'] == frames['reopened']['body'] == frames['chosen']['body']
            and gallery['tiles'] == frames['discarded']['tiles'] != frames['applied']['tiles'],
            'wallpaper editor preview, cancellation or save failed')
    return sheets


def check_session(session, text, *, bilinear=False, configured=True, overlay=False):
    from motion_replay import grid_tag

    locks = check_locks(text)
    require(locks == dict(opened=4, unlocked=4), 'incomplete lock replay')
    device_mode.check_keys(text, ('short',)*6)
    require(re.findall(r'^LOCK mode=locked delay=(.*)$', text, re.M) ==
            ['30', '15', '15', '15'], 'wrong PR1.3 lock controls')
    require(re.findall(r'^STANDBY visible=(.*)$', text, re.M) == ['1', '0']*4, 'wrong standby controls')
    idle_ms = check_idle(text)
    clients = check_clients(text, configured=configured)
    images = replay_images(text)
    if overlay:
        clients += check_editor_modules(text)
        check_settings_scrolls(text)
    tapped = check_sound_steps(text)
    frames = {}
    sheet_tags = {}
    launcher = ('home', 'unlocked', 'editor_home', 'final_home', 'last_home')
    for label, window, lock, rgb in verified_frames(session, images, bilinear=bilinear):
        check_render(label, rgb, overlay=overlay)
        if label in ('reopened', 'discarded', 'chosen', 'applied'):
            sheet_tags[label] = grid_tag(rgb)
        frames[label] = dict(window=window, lock=lock, body=body_digest(label, rgb, text, launcher),
                             tiles=sha(rgb[112*1440:268*1440]),
                             background=sha(rgb[240*1440:780*1440]))
    require(all(frames[k]['body'] == frames['home']['body'] and frames[k]['window'] == frames['home']['window']
                for k in ('unlocked', 'editor_home', 'final_home', 'last_home'))
            and frames['lock']['lock'] == frames['cancel']['lock']
            and frames['lock']['background'] == frames['cancel']['background'],
            'lock cancellation or return to Home failed')
    require(frames['settings']['window'] == frames['light']['window'] == frames['phone']['window']
            and frames['settings']['body'] != frames['light']['body']
            and frames['root']['body'] == frames['light']['body'] == frames['resumed']['body']
            and frames['root']['window'] == frames['over_dcp']['window'] == frames['resumed']['window']
            and 'LIGHT target=256 status=0\n' in text, 'brightness or DCP resume failed')
    sheets = check_wallpaper(text, frames, sheet_tags, overlay=overlay)
    require(all(frames[k]['window'] == frames['phone']['window'] and
                frames[k]['lock'] == frames['standby']['lock'] for k in ('standby', 'single', 'woken')),
            'standby changed the lock or underlying application')
    require(frames['over_dcp']['background'] == frames['last_lock']['background'] !=
            frames['lock']['background'] == frames['woken']['background'],
            'wallpaper change not reflected in both locks')
    return dict(**locks, clients=clients, frames=len(frames), brightness=2, timeout=15, idle_ms=idle_ms,
                clock_format=12, wallpaper_changed=True, standby_clock=True, double_tap=True,
                sound_tap_ms=tapped, sheets=sheets)
