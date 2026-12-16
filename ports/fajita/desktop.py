"""Offline PR1.3 desktop clients and their session-local Tracker store."""
from pathlib import Path
import json
import re
import stat
from urllib.parse import quote

from image import require, sha

CONTACTS = 'usr/bin/contacts'
GALLERY = 'usr/bin/gallery'
GUIDE = 'usr/bin/userguide'
STORE = 'usr/lib/tracker/tracker-store'
QUERY = 'usr/bin/tracker-sparql'
CONTACT_ENGINE = 'usr/lib/qt4/plugins/contacts/libqtcontacts_tracker.so'
VOLUME = 'usr/lib/meegotouch/applicationextensions/libstatusindicatormenu-volume-nokia.so'
INDICATOR = 'usr/share/meegotouch/applicationextensions/statusindicatormenu-volume.desktop'
PLAYBACK = 'usr/lib/libfajita-playlist.so'
CALENDAR = 'usr/share/applications/calendar.desktop'
DAILY = 'home/user/.local/share/calendar.desktop'
# The board is checked against the device tree before starting any client.
# libsysinfo reads this public field from sysinfod's unprivileged cache.
MODEL = 'var/cache/sysinfod/values'
MODEL_VALUE = b'/component/product-name=OnePlus 6T\n'
SYSINFO = 'usr/bin/sysinfo_service'
INFO_BUS = 'com.nokia.SystemInfo'
INFO_SOURCE = '/usr/share/dbus-1/system-services/'+INFO_BUS+'.service'
INFO_SERVICE = 'usr/share/dbus-1/services/'+INFO_BUS+'.service'
INFO_ORIGINAL = 'etc/systeminfo.original'
INFO_DIGEST = '354385ad5d3f6aae8de91c555178dd7daa7ce472ec62a4fca90099f56054cdee'
SHORTCUTS = {
    f'etc/xdg/meegotouchhome-nokia/applications/quicklaunchbar{i}.desktop':
        '/usr/share/applications/'+name+'.desktop'
    for i, name in enumerate(('call-history', 'messaging-ui', 'camera-ui', 'browser'))
}
HOME_STYLE = 'usr/share/themes/base/meegotouch/libmeegotouchhome/style/'
HOME_HEADING = '65b552330307c96554ef785429b387dbb374d72e309e8a6fab2be5ace215643c'
APPS = {'call-history': 'com.nokia.telephony.callhistory', 'messaging-ui': 'com.nokia.messaging-ui',
        'camera-ui': 'com.nokia.maemo.CameraService', 'browser': 'com.nokia.browser',
        'contacts': 'com.nokia.contacts', 'gallery': 'com.nokia.Gallery',
        'userguide': 'com.nokia.userguide', 'music-suite': 'com.nokia.music-suite'}
PLAYLIST_STEM = 'mafw'+'0'*11+'40008000'+'0'*16
PLAYLISTS = tuple('com.nokia.mafw.playlist.'+PLAYLIST_STEM+format(n, 'x')
                  for n in range(16))
SERVICES = (INFO_BUS, *APPS.values(), 'com.nokia.maemo.meegotouch.Contacts',
            'com.nokia.maemo.meegotouch.GalleryInterface', 'org.freedesktop.Tracker1',
            'org.freedesktop.Tracker1.Miner.Files', 'com.nokia.maemo.meegotouch.MusicSuiteService',
            'com.nokia.mafw.plugin.libqmafw_gst_renderer_plugin',
            'com.nokia.mafw.context_provider.libqmafw_gst_renderer',
            'com.nokia.mafw.renderer.MafwGstRendererPlugin.mafw_gst_renderer',
            'com.nokia.mafw.renderer.MafwGstRendererPlugin.mafw_gst_internal_video_renderer',
            *PLAYLISTS)
# Only the seeded gallery and music replays use a media catalogue.
# Durations are rounded to whole seconds. Dates are factory file mtimes.
TRACKS = (
    ('Nokia tune', 18, '2011-05-03T07:23:05Z'),
    ('Message 1', 3, '2011-06-16T08:19:25Z'),
    ('Calendar 1', 10, '2011-06-16T08:23:09Z'),
    ('Clock 1', 30, '2011-05-03T07:23:05Z'),
    ('Marbles', 3, '2011-05-03T07:23:05Z'),
)
_inputs = json.loads(Path(__file__).with_name('inputs.json').read_bytes())
MUSIC_FILES = _inputs['music_pack']
QUICK_FILES = _inputs['quick_launch_pack']
LATE = _inputs['desktop_pack'] | MUSIC_FILES | QUICK_FILES
PINS = {
    SYSINFO: '301d798c88f62953325c7d13c6edd311a79c30bd8630c1a67c17237bbd03f43e',
    CONTACTS: 'b68b6686ad4d9b705224170ca8bb0979fe111497b4cb32c7d0840f1c27c4fc6f',
    GALLERY: 'c7ae6fe9613affd78408497990e55a7e42cb2bc07be081ef833fd08bce550135',
    GUIDE: '19687aef4f8b78b208c916915c713b90797f298a23bacd0b9f991ab599dd6db4',
    STORE: 'fa51d39ca10302af9998d548062674565fd8155b254a4ef3caab2b46cb0000cb',
    QUERY: 'b17696495d400f32e0d1e48ebd3774144ce34770e2b224037141b8408872f633',
    CONTACT_ENGINE: 'bbc06dcb64a47d1b8c437cfcb9c0595b2935d763091daef85ec4fc21ff52fca4',
    VOLUME: '8d21e0157f82e9b5332547d179d60d473e908d1723339fdf99e2c90a76392f91',
}


def songs():
    rows = ['  <urn:artist:nokia> a nmm:Artist ; nmm:artistName "Nokia" .',
            '  <urn:album:tones> a nmm:MusicAlbum ; nie:title "Nokia N9" ; nmm:albumArtist <urn:artist:nokia> .']
    for i, (title, seconds, created) in enumerate(TRACKS, 1):
        url = f'file:///etc/tone{i}.mp3'
        rows.append(f'  <{url}> a nfo:FileDataObject, nmm:MusicPiece, nfo:Audio ; nie:url "{url}" ; '
                    f'nie:contentCreated "{created}" ; nie:title "{title}" ; '
                    f'nmm:performer <urn:artist:nokia> ; nmm:musicAlbum <urn:album:tones> ; '
                    f'nfo:duration {seconds} ; nmm:trackNumber {i} ; nfo:fileName "tone{i}.mp3" ; '
                    f'nie:mimeType "audio/mpeg" ; tracker:available true .')
    return rows


def select(retail, chinese):
    retail.include(INFO_SOURCE, INFO_ORIGINAL)
    for link, target in SHORTCUTS.items():
        require(retail.resolve('/'+link)[0] == target, 'unexpected quick launch target '+link)
    for name in QUICK_FILES:
        if name.startswith(('usr/bin/', 'usr/lib/')):
            retail.include('/'+name, executable=True)
    for module in ('gestures', 'shaders'):
        retail.include('/usr/lib/qt4/imports/Qt/labs/'+module+'/qmldir')
    for prefix in ('', 'schemas/'):
        root = '/etc/gconf/gconf.xml.defaults/'+prefix+'apps/'
        for app in ('grob', 'camera-ui', 'call-history'):
            retail.subtree(root+app)
    retail.include('/usr/share/libqcamera/libqcamera.gep')
    retail.include('/etc/camera-ui-settings.ini')
    retail.subtree('/usr/share/grob')
    for name in MUSIC_FILES:
        if name.startswith(('usr/bin/', 'usr/lib/')):
            retail.include('/'+name, executable=True)
    retail.include('/usr/share/qmafw/mafw-gst-renderer-plugin.conf')
    retail.include('/usr/share/dbus-1/services/com.nokia.mafw.plugin.libqmafw_gst_renderer_plugin.service')
    for name in PINS:
        retail.include('/'+name, executable=True)
    for plugin in ('sparqldrivers/libqsparqltracker', 'sparqldrivers/libqsparqltrackerdirect',
                   'contacts/libqtcontacts_aggregated', 'imageformats/libqgif'):
        retail.include('/usr/lib/qt4/plugins/'+plugin+'.so', executable=True)
    for name in APPS:
        retail.include('/usr/share/applications/'+name+'.desktop')
    for name in (INDICATOR, 'etc/xdg/Nokia/Contacts.ini', 'etc/xdg/Nokia/gallery.conf',
                 'usr/share/dbus-1/services/org.freedesktop.Tracker1.service'):
        retail.include('/'+name)
    retail.subtree('/usr/share/tracker/ontologies')
    retail.subtree('/usr/share/tracker/languages')
    contents = '/usr/share/userguide/contents'
    for sub in ('en', 'en_US', 'css') + (('zh',) if chinese else ()):
        retail.subtree(contents+'/'+sub)
    retail.include(contents+'/index.cfg')
    retail.include(contents+'/FOSS_notices.txt')
    retail.subtree(contents+'/images', lambda n: n.endswith(('.jpg', '.png')) and '.mp4.' not in n)
    for theme in ('base', 'blanco'):
        retail.subtree('/usr/share/themes/'+theme+'/meegotouch',
                       lambda n: n in APPS or n in ('libcontactswidgets', 'libgallerycore', 'libmediasuite',
                                                     'grob', 'libdialerui0', 'libmessagingwidgets0',
                                                     'libcontentmanager', 'libmcontentwidgets', 'librecipients-editor2',
                                                     'libvideo-widget-meegotouch', 'libemoticontransform0',
                                                     'libAccountPlugin', 'libSignOnUI'))
    base = '/usr/share/themes/blanco/meegotouch/'
    retail.include('/usr/share/themes/base/meegotouch/icons/icon-m-web-search-generic.png')
    for name in ('icon-s-voicemail', 'icon-l-content-voicemail', 'icon-s-facebook-card-chat',
                 'icon-l-documents', 'icon-l-maps', 'icon-l-ovi-music'):
        retail.include(base+'icons/'+name+'.png')
    retail.include(base+'images/video/meegotouch-video-background.png')
    retail.subtree(base+'images', lambda n: n in APPS or n in ('music', 'callui', 'empty-state-background', 'search'))
    retail.subtree(base+'images/splash',
                   lambda n: n.startswith(('meegotouch-gallery-', 'meegotouch-user-guide-', 'meegotouch-music-')))
    retail.subtree(base+'icons', lambda n: re.match(
        r'icon-[lsm]-(contact|gallery|photo|image|user-guide|favorite|favourite|volume|alarm|'
        r'telephony|browser|grob|conversation|messaging|camera|content-call|content-chat|'
        r'music|media|play|pause|shuffle|repeat|add-|album|artist|song|'
        r'content-avatar|content-photoalbum|telephony-contact|common-video-playback|viewfinder-camera|'
        r'common-search|common-add|common-favorite|call|chat|email|sms|invitation|telephony-add)', n))
    langs = 'en(_US)?|zh' if chinese else 'en(_US)?'
    catalogs = ('contacts|gallery|volume|status|music|telephony|messaging|camera|grob|'
                'recipientedit|content-item|search|tagging|locationfw|accountssso|saveas')
    retail.subtree('/usr/share/l10n/meegotouch',
                   lambda n: re.fullmatch(rf'({catalogs})(_({langs}))?\.qm', n))


def media_index(sources, *, music=False):
    names = sorted(name for name in sources if name.startswith('usr/share/backgrounds/'))
    require(len(names) == 30, 'incomplete original wallpaper set')
    rows = songs() if music else []
    # All 30 wallpapers have the same mtime on the locked PR1.3 volume.
    for name in ([] if music else names):
        filename = name.split('/')[-1]
        require(re.fullmatch(r'[A-Za-z0-9_ -]+\.jpg', filename), 'unexpected wallpaper name')
        url = 'file:///home/user/MyDocs/Pictures/'+quote(filename)
        rows.append(f'  <{url}> a nfo:FileDataObject, nmm:Photo ; nie:url "{url}" ; '
                    f'nie:contentCreated "2011-11-09T14:15:53Z" ; '
                    f'nfo:fileName "{filename}" ; nie:mimeType "image/jpeg" ; tracker:available true .')
    return ('INSERT {\n'+'\n'.join(rows)+'\n}\n').encode()


def info_service(original):
    # Activate the stock reader on the private bus as the session user.
    require(sha(original) == INFO_DIGEST and original.endswith(b'User=root\n'),
            'unexpected SystemInfo service')
    return original.removesuffix(b'User=root\n')


def install(tree, sources, *, fixtures, music):
    tree.file(MODEL, MODEL_VALUE)
    tree.file(INFO_SERVICE, info_service(tree.resolve(INFO_ORIGINAL)))
    # Home copies these four XDG defaults into its per-session launcher.
    for link, target in SHORTCUTS.items():
        tree.link(link, target)
    # Home assigns positions by full system path. The stock entry resolves
    # to the factory bytes until make_home overlays the session tmpfs.
    tree.link(DAILY, '/etc/calendar.desktop')
    tree.link(CALENDAR, '/'+DAILY)
    for name in ('date', 'sleep', 'mv'):
        tree.link('bin/'+name, '/bin/busybox')
    if fixtures:
        tree.file('etc/media.rq', media_index(sources, music=music))


def check_home_style(tree):
    custom = HOME_STYLE+'custom.css'
    require(b'@import "custom.css";' in tree.resolve(HOME_STYLE+'libmeegotouchhome.css') and
            b'launch-timeout: 5000;' in tree.resolve(HOME_STYLE+'libmeegotouchhome-default.css') and
            custom not in tree.rows, 'wrong Home launch timeout')


def verify(tree, meta):
    enabled = (meta.get('hardware') or {}).get('desktop', False)
    for_desktop = (*PINS, INDICATOR, PLAYBACK, MODEL, INFO_ORIGINAL, INFO_SERVICE, *SHORTCUTS)
    require(all((name in tree.rows) == enabled for name in for_desktop),
            'unexpected desktop application set')
    if not enabled:
        return
    fixtures = meta.get('desktop_check') or meta.get('apps_check') or False
    require(tree.resolve(MODEL) == MODEL_VALUE, 'unexpected system information cache')
    require(meta['sources'].get(INFO_ORIGINAL) == dict(source=INFO_SOURCE, sha256=INFO_DIGEST) and
            tree.resolve(INFO_SERVICE) == info_service(tree.resolve(INFO_ORIGINAL)) and
            INFO_SOURCE[1:] not in tree.rows and 'usr/sbin/sysinfod' not in tree.rows,
            'unexpected SystemInfo activation')
    require(('etc/media.rq' in tree.rows) == fixtures and 'bin/events' not in tree.rows and
            (not fixtures or tree.resolve('etc/media.rq') == media_index(meta['sources'], music=meta.get('apps_check'))),
            'unexpected desktop content')
    require(set(PINS) | set(LATE) | {INDICATOR} <= meta['sources'].keys(), 'missing desktop sources')
    require(all(stat.S_ISLNK(tree.rows[link].mode) and tree.rows[link].data == target.encode()
                and tree.resolve(link) for link, target in SHORTCUTS.items()),
            'wrong Home quick launch entries')
    check_home_style(tree)
    icons = 'usr/share/themes/blanco/meegotouch/icons/icon-l-calendar-'
    require(meta['sources']['etc/calendar.desktop']['source'] == '/'+CALENDAR and
            all(stat.S_ISLNK(tree.rows[name].mode) and tree.rows[name].data == ('/'+target).encode()
                for name, target in ((CALENDAR, DAILY), (DAILY, 'etc/calendar.desktop'))) and
            tree.resolve(CALENDAR).count(b'\nIcon=icon-l-calendar\n') == 1 and
            all(icons+f'{day:02}.png' in meta['sources'] for day in range(1, 32)),
            'incomplete Calendar launcher')
    for name, digest in PINS.items():
        require(sha(tree.resolve(name)) == digest, 'changed original program '+name)
    if meta['chinese']:
        recipients = 'usr/share/l10n/meegotouch/recipientedit_zh.qm'
        require(recipients in meta['sources'] and sha(tree.resolve(recipients)) ==
                'be2db8cd130397730dc3641ca2bfc591231a438e9e0e6016aa66e8a693c64902',
                'missing original Chinese recipient labels')
    for name, pin in (MUSIC_FILES | QUICK_FILES).items():
        origin = meta['sources'][name]
        require(origin['sha256'] == pin['sha256'] and
                (name.startswith('lib/') or origin['source'] == '/'+name), 'changed desktop input '+name)
    for i, (title, _, _) in enumerate(TRACKS, 1):
        require(meta['sources'][f'etc/tone{i}.mp3']['source'] == '/usr/share/sounds/ring-tones/'+title+'.mp3',
                'wrong decoder test input')
    init = tree.resolve('init')
    require(b'GST_REGISTRY_FORK' in init and b'/home/user/.cache/registry.arm.bin' in init,
            'missing local GStreamer registry')
    bridge = tree.resolve('bin/xbridge')
    adapter = tree.resolve('usr/lib/libfajita-session.so')
    service = tree.resolve('bin/screen-service')
    require(b'PULSE_DBUS_SERVER' in init and b'PULSE_DBUS_SERVER' in adapter and
            all(b'/home/user/.cache/fajita-volume.id' in binary for binary in (service, adapter)) and
            b'com.Nokia.MainVolume1' in service and (b'MAIN_VOLUME ' in bridge) == (meta['mode'] == 'ui-check'),
            'missing local volume controls or unexpected reporting')
    for key, shot, module in (('desktop_check', b'switch_to_contacts', b'MenuMedia'),
                              ('motion_check', b'editing_cards', b'MotionCalc'),
                              ('apps_check', b'notes_again', b'DailyNotes')):
        require((shot in bridge) == (module in init) == meta.get(key, False), 'wrong replay entry points')
    require((b'UI_TEST failed=mute' in bridge) == meta.get('apps_check', False),
            'wrong Music replay mode')
    require(b'/usr/bin/qmafw-dbus-wrapper' in init and (b'/run/index-ready' in init) == fixtures and
            b'org.freedesktop.Tracker1.Miner.Files' in service and
            ('/'+PLAYBACK).encode() in adapter and
            PLAYLIST_STEM.encode() in tree.resolve(PLAYBACK) and
            b'_ZN12MafwPlaylist16getNewPlaylistIdEv' in tree.resolve(PLAYBACK), 'missing music integration')
    require(all(tree.resolve('bin/'+command) == tree.resolve('bin/busybox')
                for command in ('date', 'sleep', 'mv')) and
            b'/usr/bin/calendar_update_icon.sh' in service and b'icon-l-calendar-' not in service and
            not any(token in service for token in (b'firstTimeLaunch', b'first_run=', b'faceRecognition',
                                                    b'org.harmattan.Fajita.Desktop', b'fajita-settings')) and
            b'/bin/events' not in init and (b'/etc/media.rq' in init) == fixtures and
            (b'/home/user/MyDocs/Pictures' in init) == bool(meta.get('desktop_check')) and
            (b'/usr/bin/tracker-sparql' in init) == fixtures and
            b'TrackerReadAccess' in adapter and b'TrackerWriteAccess' in adapter and
            'usr/lib/libfajita-contacts.so' not in tree.rows and
            'home/user/.local/share/contacts.ram' not in tree.rows and
            b'Extension=libstatusindicatormenu-volume-nokia.so' in tree.resolve(INDICATOR),
            'incomplete desktop services')
