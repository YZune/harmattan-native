"""PR1.3 control panel and sysuid screen lock for the offline hardware build."""
import json
import time
import re
from pathlib import Path
import desktop
from image import require, sha

CHECK_SECONDS = 150
DCP = 'usr/bin/duicontrolpanel.launch'
LOCK = 'usr/lib/meegotouch/applicationextensions/libsysuid-screenlock-nokia.so'
MAIN = 'usr/share/applications/duicontrolpanel.desktop'
ORIGINAL_ENTRY = 'etc/duicontrolpanel.desktop'
EXTENSION = 'usr/share/meegotouch/applicationextensions/sysuid-screenlock.desktop'
PLUGIN = 'usr/lib/duicontrolpanel/applets/'
CLOSE_ICON = 'usr/share/themes/blanco/meegotouch/icons/icon-m-framework-close-thumbnail.png'
PINS = {
    CLOSE_ICON: '2969b00432b89497fdd7e2736de08883a2a3267ee955e12f530b8f5303b6581e',
    ORIGINAL_ENTRY: 'c412db68b90f6d53e41ecf2ae61c7c79f5d48ad103a7fbbf9245a618fb95805d',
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
DESKTOP_FILES = LATE | desktop.LATE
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
SERVICES = ('com.nokia.DuiControlPanel', 'com.nokia.systemui.ScreenLock', 'com.nokia.mce',
            'com.meego.inputmethodpluginmanager1', 'com.nokia.profiled', 'com.nokia.time') + tuple(
                'org.freedesktop.thumbnails.'+name for name in THUMBNAILS)


def launcher(original):
    """Use the shipped Exec line on every tap. The D-Bus shortcut requests
    mainPage even when a systemwide wallpaper editor is still open."""
    shortcut = b'X-Maemo-Service=com.nokia.DuiControlPanel\n'
    require(original.count(shortcut) == 1, 'unexpected Settings desktop entry')
    return original.replace(shortcut, b'')


def select(retail, chinese):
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
    retail.include('/'+MAIN, ORIGINAL_ENTRY)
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
    require(('resident' not in info or (installed is True and extended and 'performance' not in meta
            and isinstance(info.get('rom'), dict) and info['rom'].get('source') ==
            ('partition' if meta.get('mode') == 'standalone' else 'usb')))
            and ('power_check' not in meta or installed) and
            (not installed or not test or meta.get('power_check') is True), 'wrong resident mode')
    replays = {'desktop_check', 'apps_check', 'power_check', 'motion_check'} & meta.keys()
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
    fields = {'bytes', 'seconds', 'sha256', 'wifi', 'retail_ui'}
    if 'mcompositor' in info:
        require(info['mcompositor'] is True and extended and not installed and 'performance' not in meta
                and all(meta.get(key) is True for key in ('page_flip', 'gpu_layers', 'card_cache',
                                                          'card_filter', 'card_worker')),
                'wrong original compositor mode')
        fields.add('mcompositor')
    if extended:
        fields.add('desktop')
    if installed:
        fields.update(('resident', 'rom'))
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


def verify(tree, meta):
    enabled = mode(meta)
    desktop.verify(tree, meta)
    for name in (DCP, LOCK, MAIN, ORIGINAL_ENTRY, EXTENSION, 'bin/screen-service', 'usr/lib/libfajita-dcp.so',
                 'usr/lib/libfajita-profile.so'):
        require((name in tree.rows) == enabled, 'wrong retail UI contents '+name)
    init = tree.resolve('init')
    require(all((marker in init) == ('performance' in meta) for marker in
                (b'drm-engine-gpu:', b'/sys/class/devfreq/5000000.gpu/cur_freq')) and
            all((marker in init) == enabled for version, enabled in
                [(1, 'performance' in meta and 'threads' not in meta), (2, 'threads' in meta)]
                for marker in (f'---PERF v{version} '.encode(), f'PERFORMANCE v={version} samples='.encode())) and
            (b'schedstat' in init) == ('threads' in meta), 'performance monitor mismatch')
    bridge = tree.resolve('bin/xbridge')
    flipping = 'page_flip' in meta
    require((not flipping or (enabled and meta.get('gpu_layers') and meta['page_flip'] is True)) and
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
    require((not filtering or (cache and meta.get('gpu_layers') and meta['card_filter'] is True)) and
            (b'GPU cards=' in bridge) == filtering and
            (b'GPU offscreen=2' in bridge) == (filtering and meta['mode'] == 'ui-check'),
            'unexpected card filter or offscreen test')
    if cache:
        module = tree.resolve(paint)
        require((b'QThreadPool' in module) == worker and
                (b'checked=%lu unavailable=%lu native=%lu' in bridge) == (worker and meta['mode'] == 'ui-check'),
                'unexpected background card checks')
        require(all((b'FAJITA_CARD_FD' in program) == filtering for program in (module, init, bridge)),
                'incomplete private card channel')
        require(all(marker in module for marker in (b'XDamageCreate', b'XDamageSubtract',
                b'_ZN8QPainter8fillPathERK12QPainterPathRK6QBrush', b'_ZN7QPixmap13fromX11PixmapEmNS_9ShareModeE'))
                and all((b'_FAJITA_CARD_COUNTS' in program) == (meta['mode'] == 'ui-check')
                        for program in (module, bridge)), 'incomplete Home image cache')
    require((b'STAGES %ld' in bridge) == ('threads' in meta and 'workload' in meta),
            'thread replay monitor mismatch')
    require((b'WORKLOAD %s %s ' in bridge) == ('workload' in meta), 'workload monitor mismatch')
    invoker = tree.resolve('usr/bin/invoker')
    require((b'/bin/screen-service' in init) == enabled and
            (b'/usr/lib/libfajita-profile.so' in init) == enabled and
            (b'/usr/bin/duicontrolpanel.launch' in invoker) == enabled and
            (b'/usr/lib/libfajita-dcp.so' in invoker) == enabled and
            (b'duicontrolpanel.launch' in bridge) == enabled, 'retail UI client mismatch')
    if not enabled:
        return
    require(set(PINS) | set(LATE) | {EXTENSION} <= meta['sources'].keys(),
            'missing original Settings or screen lock records')
    for name, digest in PINS.items():
        require(sha(tree.resolve(name)) == digest, 'changed original UI input '+name)
    service = tree.resolve('bin/screen-service')
    replay = meta['mode'] == 'ui-check'
    sound_probe = replay and meta['hardware'].get('mcompositor', False) and not any(
        meta.get(mode) for mode in ('motion_check', 'desktop_check', 'apps_check'))
    require((b'WM sound_slider=' in bridge) == sound_probe, 'unexpected Sound replay timing')
    require((b'UI_CHECK isolated=1' in init) == replay and
            (b'UI_TEST image=' in bridge) == replay and
            (b'/run/ui-key' in init) == (b'/run/ui-key' in bridge) == replay and
            b'appletPage' not in service, 'wrong retail UI test entry points')
    require(all(x in service for x in (b'tklock_open', b'tklock_close', b'/run/fajita',
            b'/system/osso/dsm/display/display_brightness')) and
            b'Extension=libsysuid-screenlock-nokia.so' in tree.resolve(EXTENSION) and
            meta['sources'][ORIGINAL_ENTRY]['source'] == '/'+MAIN and
            tree.resolve(MAIN) == launcher(tree.resolve(ORIGINAL_ENTRY)),
            'incomplete DCP or screen lock service')
    plugins = {PLUGIN+'lib'+k+'.so' for k in APPLETS}
    desktops = {'usr/lib/duicontrolpanel/'+k+'.desktop' for row in APPLETS.values() for k in row}
    require({k for k in tree.rows if k.startswith('usr/lib/duicontrolpanel/') and k.endswith(('.so', '.desktop'))}
            == plugins | desktops and plugins | desktops <= meta['sources'].keys(),
            'unexpected control panel applet')


def check_desktop_services(text):
    """Use post-run service reports for interactive sessions and all UI replays."""
    jobs = re.findall(r'^EXIT (gallery-index|events)=(.*)$', text, re.M)
    require(jobs == [('gallery-index', '0'), ('events', '0')],
            'missing or failed media index or local Events')
    # The renderer can exit normally on closing Music. The original D-Bus
    # service activates it again when the player is reopened.
    require(not re.search(r'^EXIT (?:tracker-store|media-service)=(?!0$)', text, re.M),
            'media service failure')


def check_locks(text):
    """Count only completed, acknowledged transitions with a matching X layer."""
    rows = [line for line in text.splitlines() if line.startswith(('LOCK ', 'STANDBY '))]
    require(rows and not re.search(r'^EXIT (?:System UI|screen-service)=(?!0$)', text, re.M),
            'missing lock or incomplete transition')
    opens = closes = cursor = 0
    standby = False
    while cursor < len(rows):
        if rows[cursor].startswith('STANDBY '):
            change = re.fullmatch(r'STANDBY request=(0|1) cause=(idle|key|double|setting)', rows[cursor])
            require(change and opens > closes and (change[1] == '1') == (not standby) ==
                    (change[2] == 'idle') and rows[cursor+1:cursor+2] == ['STANDBY visible='+change[1]],
                    'unconfirmed standby transition')
            standby = not standby
            cursor += 2
            continue
        standby = False
        enabled = int(opens == closes)
        if enabled:
            cause = re.fullmatch(r'LOCK cause=(initial|key|idle) delay=(15|30|60|120|180)', rows[cursor])
            require(cause and (cause[1] == 'initial') == (opens == 0), 'unexpected lock cause')
            cursor += 1
        opens += enabled
        closes += 1-enabled
        require(rows[cursor:cursor+2] == [f'LOCK request={enabled}',
                f'LOCK visible={enabled} opens={opens} closes={closes}'],
                'unconfirmed screen lock transition')
        cursor += 2
    return dict(opened=opens, unlocked=closes)


SYSTEM_CLIENTS = {
    'ScreenLock': ('usr/bin/sysuid', 'libsysuid-screenlock-nokia.so'),
    'Profile': ('usr/bin/sysuid', 'libfajita-profile.so'),
    'ScreenService': ('bin/screen-service', 'libgconf-2.so'),
}


def client_owners(text, roles):
    owners = {}
    for role, (program, module) in roles.items():
        lines = re.findall(rf'^PROCESS {role} (.*)$', text, re.M)
        gui = int(role not in ('ScreenService', 'Store', 'Freedreno'))
        parsed = re.fullmatch(rf'/{re.escape(program)} pid=([1-9]\d*) QtGui={gui} '
                              rf'{re.escape(module)}=1 emulation=0', lines[0]) if len(lines) == 1 else None
        require(parsed and int(parsed[1]) > 1 and re.findall(rf'^OWNER {role} (.*)$', text, re.M) ==
                [f'pid={parsed[1]} uid=1000 gid=1000'], 'unverified ARM client '+role)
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
    if not meta.get('card_cache') or meta.get('mode') != 'ui-check':
        require(not lines and not re.search(r'^(PROCESS|OWNER) HomePaint ', text, re.M),
                'unexpected card metrics')
        return server or None
    client_owners(text, {'HomePaint': ('usr/bin/meegotouchhome', 'libfajita-paint.so')})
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
        native = meta['hardware'].get('mcompositor')
        require(report.get('compositor') if native else timing['composition']['frames'],
                'missing window composition')
        require(not cards.get('mismatch'), 'card reference mismatch')
        if meta.get('desktop_check') or meta.get('apps_check') or meta.get('motion_check'):
            require(cards.get('gpu'), 'missing GPU card rendering')


def check_clients(text):
    return client_owners(text, SYSTEM_CLIENTS | {
        'DCP': (DCP, 'libduicontrolpanel.so'),
        'Brightness': (DCP, 'libdisplayapplet.so'),
        'ControlPanelAdapter': (DCP, 'libfajita-dcp.so'),
    })


SHOTS = ('home lock cancel unlocked settings light phone display timeout short_timeout battery language '
         'clock hour_menu twelve region input apps calendar notification privacy events tones about wallpaper preview '
         'editor_home reopened discarded chosen applied root over_dcp standby single woken resumed '
         'final_home last_lock last_home').split()


# Small invariant bands from the Chinese PR1.3 portrait renderer. Match the
# page headings and changed choices independently of the clock, charge,
# date, XIDs and the wallpaper thumbnails loaded asynchronously by Tumbler.
TITLES = {
    'home': '0186fdc225f096f99895af3f3c1f2f992b10fa147332afd4cfdeb297002a5401',
    'settings': '42143f6cce632a0d69d8dc0ac7e6ac242cc66a6bb738996f8913bdbff3f33c00',
    'phone': '10af2c6fae02ad77ec4b88a97d2914dfe3b64eecd482a99a9f41fc30f05996d3',
    'display': 'bcc91572494921f391df6f386baed46f94730128bc2d2c0f3454ae418c3fe1bd',
    'battery': '0bb2b04ab44b5e603e2c6cafb0d3d9634f27a4e554ea75cdc0fe20ea9de73785',
    'input': '087651cc634be03b491d310db020b1c68ba50209f07110bcdba9d9137a3e178f',
    'language': 'fc7d6e761283bffc06e783bd1e3e6ea910949c7e8371186082f33707b70e1094',
    'apps': '8743cbe9951ef60da07fbd749167b584d4d69cdced870ec0954da8b0d02fd7bc',
    'region': '47d9ae44351e73c4347e651c7a34f96f0f510e98a6e6f218d5aee4a5121ff9f9',
    'clock': '395f0f57d71759ea6995ad865fe2e8811b75c03f504fabe68fced37455fb5769',
    'notification': 'a947803db5127d91c6b15eb2bd81247774749e5cf606b4edf346be572722ed4a',
    'tones': '6159a942a6967f191b745615ebeacb48279048ee0c2428de18e8454cd30c4bc9',
    'calendar': 'df225f4b66b3bc47605bdddd2a5b2d8ea860f429be8937f06c9e791ae6b1a593',
    'about': 'd319ebc4a9cfb9f76e92d1c80d8e9ca5c4abac7e6af5314af8d665a93da45d2e',
    'wallpaper': '79219c612978578dd25b095ec562feae9289e9a314f89652588c450b818512c5',
}
BANDS = {
    'lock': (240, 780, '3b09dfd230e36e3ccc39e551d082792ef271abf096d4cc821ccce4561c96c581'),
    'display': (96, 177, '9661f4ff59fcacdf3b40319939c8f39ad4534e8d0bdb76b81c4accb1e32858db'),
    'short_timeout': (96, 177, '0f2df1ccfcd1e2b2ef698c2fa0d06543e773afaf9f9a495545f22ccfe21a2c19'),
    'timeout': (249, 306, '3c09470592d64d069e6856052b953a4983eb475bac019690e6c55ea9e1cd5727'),
    'clock': (270, 340, 'fab8045431b60baffc553f4f4bb519b784dd01966fc3ac0c6440e1ade1a2cbde'),
    'hour_menu': (338, 402, 'cef3c5ade9f0a4ead5af6d7324ed7aab1731a88eb3723ca482064ffa5b478eca'),
    'twelve': (270, 340, 'db15532d77ab2935c23274e74ffca7ef7703d4ae5eba1b1c011c3bd293760e46'),
    'about': (147, 200, '0f55ece36468f8bc1334d29277e93d3177097fd353339bbca3262a2aa15ef3d8'),
    'battery': (300, 397, 'a4f4d18163c73263de04b524d15d795b5f91972e9936735e7a34f5ecd63cdf4e'),
    'notification': (103, 171, 'e25e5436786b48d31f475f4b881070fca9b08cc56ffd70e92ad61c60f1df9c9f'),
    'privacy': (103, 171, 'b688dde0f302eec786a2ac7728dbf620a1043f575d8e542c15caac16765b88eb'),
    'events': (103, 171, '97a2b65c9c29e76f09858c16685e1ec1b4ae4f75cc668dd28df6f50d5038f3bf'),
    'preview': (0, 114, '0cbbededff845c68f8532a5aa0a3dfddf14e721729c97911c067de01e5d3de58'),
    'chosen': (240, 780, '5b0144e414f057adc0350e96eea973487215978fb5153e524adb8e6e62d871a2'),
    'over_dcp': (240, 780, '837dfa7ad56d7becbac1ced25c288ddcbf71eaad8b77c83e697bf08700e18615'),
}


# The 270-degree PR1.3 raster path independently positions text and
# controls. Home, lock and chosen wallpaper still share their references.
NATIVE_TITLES = {
    'settings': 'd03f89742e6c071371a8aa7c97943173d4d53eb26c2523f66f5d37475c06bcfa',
    'phone': '457fcae7342c82381e0fa571d0810db6cd265432d183d983ddfb46597a2068ce',
    'display': '18ef3737281176cb03001ea6ae2207132f1b556b1ff8eb04a1f41fd8a453aa4e',
    'battery': '2e0220c3fda2fff3d787402d32d8f0f1fe7af197c0265ab47e5b45dec8144c2c',
    'language': '8a6618cc0b84462d4e105c4be593c76d66bb70b0ec6f292e08c3ae72a5dddeb4',
    'clock': 'd0fbb1b1d62ef037268e754c0fa36f276443312a57deb1c876ea870b0642ebc7',
    'region': 'f51fb7d93dd35260c7aa45ef0d79fc1d4905f484c3d464f3cfdab5a1d895451e',
    'input': '906c88c975a356695e513ab9beb38e68e036d0fa788cff33c160e6e4eb6e381b',
    'apps': '3d35e5e8d6e26b24ac99668876647c7a28a923152a8410f8619419c62b5b01df',
    'calendar': 'f381cda8d592bc7a7909ff2d47a300f54d4c74c3382ad38fde453cd657428676',
    'notification': '6423529b89b713ed4f4ab7aa79f33a37b92fb96b6ca8e5563e63372ffa4816ff',
    'tones': 'e9cbc879c4fc1f57e9241d9c3e42b7f5acab240efa5b52a4c8a9dc7adc626fab',
    'about': '59077d2fc611f22665056393068324ba6cd988b82645d7c0baa68089dcb44624',
    'wallpaper': '421b19644fb092848435ea62fdcd44b11ae37cc03a95aa2d90e1f2fb28d8eb97',
}
NATIVE_BANDS = {
    'display': 'c4500fdc2b3b5307622ac4ae6d13f44af174dbfc5bcf724746f52b325d1c8087',
    'timeout': 'a4d35c9996f49ccbe702ed45708a5c8c5ae0bebf57628cd4a8087eda58a6d302',
    'short_timeout': '7ec44756fbc28be92ce99ef67bd1bd102549922a5cb738d19b961000d22459a5',
    'battery': 'd212c53ee85817443f2d69ace00c9ce88aae5f5a0267526d4ae0b7489bf76dd2',
    'clock': '7c6617eae8c2632139e0a940954a83856bf143a0c67ceee557d5faa9c5e63335',
    'hour_menu': 'd97cc9b2f1dbc631ea6db4fa17feec548d7c916521a112cab20332f46f6428ef',
    'twelve': '2616ba80240254748618e92fc5ea029dd01d04e3550263eec937a9825f2f4b32',
    'notification': 'e2f46d51bbdf78a60401bfc81a012a63f8a3071344d5169b2d8e43e96ac06023',
    'privacy': '94ec0e0ff9bf454df0fd6ee6d1b5ff917bf54273ea18e2e8141886d75d2c02ee',
    'events': '7ebbd3f2a5465176aa3b5676c8142072ef2f577d57ca158c15e2d4b85f559907',
    'about': '3e562874861a1c172db44c1dbcf880c77b18ea5538942c5a9228a0b2d767c472',
    'preview': 'bdbb7219f9bf0955909710cca758835b86069cce30ee3f394f00602420f3b3b5',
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


def without_calendar(rgb):
    blank = bytearray(rgb)
    for row in range(60, 140):
        start = (row*480 + 143)*3
        blank[start:start+240] = bytes(240)
    return bytes(blank)


def check_calendar(rgb, text, *, first=True):
    samples = re.findall(r'^CLOCK source=host sample=([0-9]{10}) realtime=[0-9]{10}$', text, re.M)
    require(len(samples) == 1, 'missing session time')
    local = int(samples[0]) + 8*3600
    # Allow a Shanghai midnight during startup or the 150 s replay.
    days = {time.gmtime(local + seconds).tm_mday for seconds in (0, 60 if first else 210)}
    icon = b''.join(rgb[row*1440+143*3:row*1440+223*3] for row in range(60, 140))
    require(sha(icon) in {CALENDAR_DATES[day-1] for day in days}, 'wrong Calendar icon or day')


def body_digest(label, rgb, text, launcher_shots):
    if label in launcher_shots:
        check_calendar(rgb, text, first=label == 'home')
        rgb = without_calendar(rgb)
    return sha(rgb[36*1440:])


def check_render(label, rgb, *, extended=False, composited=False):
    require(len(rgb) == 480*854*3, 'wrong portrait size')
    if label == 'home' and extended:
        rgb = without_calendar(rgb)
    if label in TITLES:
        # The transient scroll indicator occupies columns 471 to 474.
        heading = b''.join(rgb[y*1440:y*1440+468*3] for y in range(36, 96))
        expected = desktop.HOME_HEADING if label == 'home' and extended else TITLES[label]
        if composited:
            expected = NATIVE_TITLES.get(label, expected)
        require(sha(heading) == expected, 'wrong PR1.3 page '+label)
    if label == 'tones' and extended:
        # PR1.3 can place this 448-pixel widget flush left or inset 16 px.
        # Compare the entire profile and step-two slider in either position.
        expected = ('ab335fd14e7baab3f1982d89b84b14fa294bde4f002636ef775520f4c5f7e0f6' if composited else
                    'b85d391125253cfca890c5481150b149380a6ba0d22840226c710ff9b7f3e713')
        require(any(sha(b''.join(rgb[y*1440+3*x:y*1440+3*(x+448)] for y in range(96, 234))) == expected
                    for x in (0, 16)), 'wrong Sound profile or volume slider')
    if label in BANDS:
        first, end, digest = BANDS[label]
        if composited:
            digest = NATIVE_BANDS.get(label, digest)
        band = rgb[first*1440:end*1440]
        if label == 'about':
            # The same transient scroll indicator as in the heading can
            # still be fading over this otherwise black four-pixel strip.
            band = b''.join(band[y:y+471*3] + bytes(12) + band[y+475*3:y+1440]
                            for y in range(0, len(band), 1440))
        require(sha(band) == digest, 'wrong PR1.3 content '+label)
    if label in ('home', 'settings', 'root', 'last_home'):
        require(bright_pixels(rgb, 373, 0, 107, 36) >= 40, 'missing status time '+label)
    if label in ('lock', 'cancel', 'over_dcp', 'woken', 'last_lock'):
        require(bright_pixels(rgb, 225, 42, 250, 128) >= 900 and
                bright_pixels(rgb, 208, 170, 267, 50) >= 200, 'missing lock time or date '+label)
    if label in ('standby', 'single'):
        # The stock standby clock moves periodically. Allow the full
        # portrait surface while rejecting a blank panel or wallpaper.
        require(rgb.count(0) * 100 >= len(rgb) * 95 and bright_pixels(rgb, 0, 0, 480, 854) >= 1300,
                'missing PR1.3 standby clock '+label)


HOME_SHOTS = ('home', 'lock', 'cancel', 'unlocked', 'editor_home', 'final_home', 'last_lock', 'last_home')
ROLES = {name: 'home' if name in HOME_SHOTS else 'duicontrolpanel.launch' for name in SHOTS}
LOCK_SHOTS = ('lock', 'cancel', 'over_dcp', 'standby', 'single', 'woken', 'last_lock')
CLASSES = {'home': 'meegotouchhome/Meegotouchhome',
           'calc': 'calc/Calc', 'notes': 'notes/Notes', 'clock': 'clock/Clock',
           'organiser': 'organiser/Organiser',
           'fajita-settings': 'fajita-settings/Fajita-settings',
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
    canvas = '854x480' if 'WM observer=1 composite=0.4' in text.splitlines() else '480x854'
    for line in text.splitlines():
        if line.startswith('UI_CHECK '):
            require(not isolated and line == 'UI_CHECK isolated=1', 'wrong UI check marker')
            isolated = True
        elif line.startswith('X_WINDOW '):
            window = re.fullmatch(rf'X_WINDOW ([1-9a-f][0-9a-f]*) (\S+) xy=0,0 wh={canvas} .*', line)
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


def verified_frames(session, images, *, originals=None):
    from verify import reverse_rgb, fnv32

    checksums = json.loads((session/'frames.json').read_bytes())
    require(len(images) == len(list(session.glob('frame-*.png'))) and
            set(checksums) == {str(i) for i in range(len(images))}, 'wrong UI replay length')
    for index, (label, window, lock, digest) in enumerate(images):
        data = (session/f'frame-{index:02}.png').read_bytes()
        require(sha(data) == checksums[str(index)], 'wrong PNG '+label)
        rgb = reverse_rgb(data)
        require(fnv32(rgb) == digest, 'readback mismatch '+label)
        if originals is not None:
            originals[label] = data
        yield label, window, lock, rgb


def check_sound_steps(text, *, composited=False):
    # Correlate the Settings image with the board service, independently
    # of what the original applet paints in its own cached state.
    rows = re.findall(r'^MAIN_VOLUME (.*)$|^UI_TEST image=\d+ label=(tones) .*$', text, re.M)
    require([step or label for step, label in rows] == ['read=1', 'set=2', 'tones', 'set=1'],
            'unconfirmed Sound volume changes')
    if composited:
        target = re.findall(r'^WM (sound_slider=.*)$', text, re.M)
        event = len(target) == 1 and re.fullmatch(
            r'sound_slider=(0|16) stable_ms=(\d+) tap_ms=(\d+)', target[0])
        require(event and 0 < int(event[2]) <= int(event[3])-250 and 4000 <= int(event[3]) <= 6000 and
                text.index('MAIN_VOLUME read=1') < text.index('WM '+target[0]) <
                text.index('MAIN_VOLUME set=2'), 'missing or moving Sound slider')
        return int(event[3])


def check_session(session, text, *, extended=False):
    locks = check_locks(text)
    require(locks == dict(opened=3, unlocked=3), 'incomplete lock replay')
    require(re.findall(r'^LOCK cause=(.*)$', text, re.M) ==
            ['initial delay=60', 'idle delay=15', 'key delay=15'], 'wrong lock controls')
    require(re.findall(r'^STANDBY request=(.*)$', text, re.M) ==
            ['1 cause=idle', '0 cause=double'], 'wrong standby controls')
    clients = check_clients(text)
    images = replay_images(text)
    composited = 'WM observer=1' in text
    tapped = check_sound_steps(text, composited=composited) if extended else None
    frames = {}
    launcher = ('home', 'unlocked', 'editor_home', 'final_home', 'last_home') if extended else ()
    for label, window, lock, rgb in verified_frames(session, images):
        check_render(label, rgb, extended=extended, composited=composited)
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
    gallery = frames['wallpaper']
    require(gallery['window'] == frames['discarded']['window'] == frames['applied']['window']
            and all(frames[k]['window'] != gallery['window'] for k in ('preview', 'chosen'))
            and frames['preview']['window'] == frames['reopened']['window']
            and frames['preview']['body'] == frames['reopened']['body'] == frames['chosen']['body']
            and gallery['tiles'] == frames['discarded']['tiles'] != frames['applied']['tiles'],
            'wallpaper editor preview, cancellation or save failed')
    require(all(frames[k]['window'] == frames['root']['window'] and
                frames[k]['lock'] == frames['over_dcp']['lock'] for k in ('standby', 'single', 'woken')),
            'standby changed the lock or underlying application')
    require(frames['over_dcp']['background'] == frames['woken']['background'] ==
            frames['last_lock']['background'] !=
            frames['lock']['background'], 'wallpaper change not reflected in both locks')
    return dict(**locks, clients=clients, frames=len(frames), brightness=2, timeout=15,
                clock_format=12, wallpaper_changed=True, standby_clock=True, double_tap=True,
                **({'sound_tap_ms': tapped} if tapped else {}))
