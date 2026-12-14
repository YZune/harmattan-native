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
ADAPTER = 'usr/lib/libfajita-contacts.so'
PLAYBACK = 'usr/lib/libfajita-playlist.so'
BOOK = 'home/user/.local/share/contacts.ram'
CALENDAR = 'usr/share/applications/calendar.desktop'
DAILY = 'home/user/.local/share/calendar.desktop'
SHORTCUTS = {
    f'etc/xdg/meegotouchhome-nokia/applications/quicklaunchbar{i}.desktop':
        '/usr/share/applications/'+name+'.desktop'
    for i, name in enumerate(('contacts', 'gallery', 'calc', 'notes'))
}
HOME_STYLE = 'usr/share/themes/base/meegotouch/libmeegotouchhome/style/'
# Only the fallback manager needs a shorter icon launch timeout.
# With Nokia Swipe, Home can use its original style even on a fast raise.
CUSTOM_STYLE = b'LauncherButtonStyle {\n    launch-timeout: 600;\n}\n'
HOME_HEADING = '65377b52726eaa5a3d3299d0145844133d1699865391b142d75c061f08ea24f5'
APPS = {'contacts': 'com.nokia.contacts', 'gallery': 'com.nokia.Gallery',
        'userguide': 'com.nokia.userguide', 'music-suite': 'com.nokia.music-suite'}
PLAYLIST_STEM = 'mafw'+'0'*11+'40008000'+'0'*16
PLAYLISTS = tuple('com.nokia.mafw.playlist.'+PLAYLIST_STEM+format(n, 'x')
                  for n in range(16))
SERVICES = (*APPS.values(), 'com.nokia.maemo.meegotouch.Contacts',
            'com.nokia.maemo.meegotouch.GalleryInterface', 'org.freedesktop.Tracker1',
            'org.freedesktop.Tracker1.Miner.Files', 'com.nokia.maemo.meegotouch.MusicSuiteService',
            'com.nokia.mafw.plugin.libqmafw_gst_renderer_plugin',
            'com.nokia.mafw.context_provider.libqmafw_gst_renderer',
            'com.nokia.mafw.renderer.MafwGstRendererPlugin.mafw_gst_renderer',
            'com.nokia.mafw.renderer.MafwGstRendererPlugin.mafw_gst_internal_video_renderer',
            *PLAYLISTS)
# Match the numbered files used by 6T Controls.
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
LATE = _inputs['desktop_pack'] | MUSIC_FILES
PINS = {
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
        retail.include('/usr/share/applications/'+name+'.desktop', 'etc/'+name+'.desktop')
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
                       lambda n: n in APPS or n in ('libcontactswidgets', 'libgallerycore', 'libmediasuite'))
    base = '/usr/share/themes/blanco/meegotouch/'
    retail.include(base+'icons/icon-l-widget-gallery.png')
    retail.include(base+'images/video/meegotouch-video-background.png')
    retail.subtree(base+'images', lambda n: n in APPS or n == 'music')
    retail.subtree(base+'images/splash',
                   lambda n: n.startswith(('meegotouch-gallery-', 'meegotouch-user-guide-', 'meegotouch-music-')))
    retail.subtree(base+'icons', lambda n: re.match(
        r'icon-[lsm]-(contact|gallery|photo|image|user-guide|favorite|favourite|volume|alarm|'
        r'music|media|play|pause|shuffle|repeat|add-|album|artist|song|'
        r'content-avatar|content-photoalbum|telephony-contact|common-video-playback|viewfinder-camera|'
        r'common-search|common-add|common-favorite|call|chat|email|sms|invitation|telephony-add)', n))
    langs = 'en(_US)?|zh' if chinese else 'en(_US)?'
    retail.subtree('/usr/share/l10n/meegotouch',
                   lambda n: re.fullmatch(rf'(contacts|gallery|volume|status|music)(_({langs}))?\.qm', n))


def launcher(entry, service):
    # Keep the original Exec line and localised names. Home should return to
    # the current page through invoker instead of sending a new service call.
    shortcut = ('X-Maemo-Service='+service+'\n').encode()
    require(entry.count(shortcut) == 1, 'unexpected desktop service '+service)
    return entry.replace(shortcut, b'')


def media_index(sources):
    names = sorted(name for name in sources if name.startswith('usr/share/backgrounds/'))
    require(len(names) == 30, 'incomplete original wallpaper set')
    rows = songs()
    # All 30 wallpapers have the same mtime on the locked PR1.3 volume.
    for name in names:
        filename = name.split('/')[-1]
        require(re.fullmatch(r'[A-Za-z0-9_ -]+\.jpg', filename), 'unexpected wallpaper name')
        url = 'file:///home/user/MyDocs/Pictures/'+quote(filename)
        rows.append(f'  <{url}> a nfo:FileDataObject, nmm:Photo ; nie:url "{url}" ; '
                    f'nie:contentCreated "2011-11-09T14:15:53Z" ; '
                    f'nfo:fileName "{filename}" ; nie:mimeType "image/jpeg" ; tracker:available true .')
    return ('INSERT {\n'+'\n'.join(rows)+'\n}\n').encode()


def install(tree, sources, *, native=False):
    for name, service in APPS.items():
        original = tree.resolve('etc/'+name+'.desktop')
        tree.file('usr/share/applications/'+name+'.desktop', launcher(original, service))
    # Home copies these four XDG defaults into its per-session launcher.
    for link, target in SHORTCUTS.items():
        tree.link(link, target)
    # Home assigns positions by full system path. The stock entry resolves
    # to the factory bytes until make_home overlays the session tmpfs.
    tree.link(DAILY, '/etc/calendar.desktop')
    tree.link(CALENDAR, '/'+DAILY)
    if not native:
        tree.file(HOME_STYLE+'custom.css', CUSTOM_STYLE)
    tree.file('etc/media.rq', media_index(sources))


def check_home_style(tree, native):
    custom = HOME_STYLE+'custom.css'
    require(b'@import "custom.css";' in tree.resolve(HOME_STYLE+'libmeegotouchhome.css') and
            b'launch-timeout: 5000;' in tree.resolve(HOME_STYLE+'libmeegotouchhome-default.css') and
            (custom not in tree.rows if native else
             tree.resolve(custom) == CUSTOM_STYLE), 'wrong Home launch timeout')


def verify(tree, meta):
    enabled = (meta.get('hardware') or {}).get('desktop', False)
    for_desktop = (*PINS, INDICATOR, ADAPTER, PLAYBACK, 'etc/media.rq', 'bin/events', *SHORTCUTS)
    require(all((name in tree.rows) == enabled for name in for_desktop),
            'unexpected desktop application set')
    if not enabled:
        return
    require(set(PINS) | set(LATE) | {INDICATOR} <= meta['sources'].keys(), 'missing desktop sources')
    require(all(stat.S_ISLNK(tree.rows[link].mode) and tree.rows[link].data == target.encode()
                and tree.resolve(link) for link, target in SHORTCUTS.items()),
            'wrong Home quick launch entries')
    check_home_style(tree, meta['hardware'].get('mcompositor', False))
    icons = 'usr/share/themes/blanco/meegotouch/icons/icon-l-calendar-'
    require(meta['sources']['etc/calendar.desktop']['source'] == '/'+CALENDAR and
            all(stat.S_ISLNK(tree.rows[name].mode) and tree.rows[name].data == ('/'+target).encode()
                for name, target in ((CALENDAR, DAILY), (DAILY, 'etc/calendar.desktop'))) and
            tree.resolve(CALENDAR).count(b'\nIcon=icon-l-calendar\n') == 1 and
            all(icons+f'{day:02}.png' in meta['sources'] for day in range(1, 32)),
            'incomplete Calendar launcher')
    for name, digest in PINS.items():
        require(sha(tree.resolve(name)) == digest, 'changed original program '+name)
    for name, pin in MUSIC_FILES.items():
        origin = meta['sources'][name]
        require(origin['sha256'] == pin['sha256'] and
                (name.startswith('lib/') or origin['source'] == '/'+name), 'changed music input '+name)
    for i, (title, _, _) in enumerate(TRACKS, 1):
        require(meta['sources'][f'etc/tone{i}.mp3']['source'] == '/usr/share/sounds/ring-tones/'+title+'.mp3',
                'track order differs from 6T Controls')
    for name, service in APPS.items():
        original = 'etc/'+name+'.desktop'
        entry = 'usr/share/applications/'+name+'.desktop'
        require(meta['sources'][original]['source'] == '/'+entry and
                tree.resolve(entry) == launcher(tree.resolve(original), service) and
                ('/usr/bin/'+name).encode() in tree.resolve('usr/bin/invoker'),
                'invalid Home entry '+name)
    init = tree.resolve('init')
    bridge = tree.resolve('bin/xbridge')
    invoker = tree.resolve('usr/bin/invoker')
    service = tree.resolve('bin/screen-service')
    profile = tree.resolve('usr/lib/libfajita-profile.so')
    require(b'libQtDBus.so.4' in profile and b'get_status' in profile and
            b'/com/nokia/mafw/renderer/mafw_gst_renderer' in profile and
            all(title.encode() in profile for title, _, _ in TRACKS) and
            all('usr/share/themes/blanco/meegotouch/icons/icon-m-toolbar-mediacontrol-'+action+'-white.png'
                in meta['sources'] for action in ('previous', 'play', 'pause', 'next')),
            'missing status menu music controls')
    require(b'PULSE_DBUS_SERVER' in init and b'PULSE_DBUS_SERVER' in invoker and
            all(b'/home/user/.cache/fajita-volume.id' in binary for binary in (service, invoker)) and
            b'com.Nokia.MainVolume1' in service and (b'MAIN_VOLUME ' in bridge) == (meta['mode'] == 'ui-check'),
            'missing local volume controls or unexpected reporting')
    for key, shot, module in (('desktop_check', b'switch_to_contacts', b'StatusVolume'),
                              ('motion_check', b'editing_cards', b'MotionCalc'),
                              ('apps_check', b'notes_again', b'DailyNotes')):
        require((shot in bridge) == (module in init) == meta.get(key, False), 'wrong replay entry points')
    require((b'UI_TEST failed=mute' in bridge) == meta.get('apps_check', False),
            'wrong Music replay mode')
    require(b'/usr/bin/qmafw-dbus-wrapper' in init and b'/run/index-ready' in init and
            b'org.freedesktop.Tracker1.Miner.Files' in service and
            ('/'+PLAYBACK).encode() in invoker and
            PLAYLIST_STEM.encode() in tree.resolve(PLAYBACK) and
            b'_ZN12MafwPlaylist16getNewPlaylistIdEv' in tree.resolve(PLAYBACK), 'missing music integration')
    require(tree.resolve('etc/media.rq') == media_index(meta['sources']) and
            b'/bin/events' in init and b'com.nokia.home.EventFeed' in tree.resolve('bin/events') and
            b'org.harmattan.Fajita.Desktop' in service and b'/usr/bin/tracker-sparql' in init and
            ('/'+ADAPTER).encode() in invoker and
            b'qtcontacts:memory:id=session' in tree.resolve(ADAPTER) and
            ('/'+BOOK).encode() in tree.resolve(ADAPTER) and BOOK not in tree.rows and
            b'Extension=libstatusindicatormenu-volume-nokia.so' in tree.resolve(INDICATOR),
            'incomplete desktop services')
