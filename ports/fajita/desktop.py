"""Offline PR1.3 desktop clients and their session-local Tracker store."""
from pathlib import Path
from urllib.parse import quote
import json
import re
import stat

from image import require, sha
from core.pr13 import local_actions as local, media_actions, session_services
import local_actions
import media_pack
import video
import accounts
import mail
import sync
import share
import transfer
import maps
import drive
import probe_groups

CONTACTS = 'usr/bin/contacts'
GALLERY = 'usr/bin/gallery'
GUIDE = 'usr/bin/userguide'
STORE = session_services.STORE
MINER = 'usr/lib/tracker/tracker-miner-fs'
EXTRACT = 'usr/lib/tracker/tracker-extract'
ACTION_DATA = {
    'usr/lib/maemo-meegotouch-services/com.nokia.OfficeToolsService.xml':
        '730f4369e9eb35a04db02186e8b8884e8dab934712b7965a6ce8365cd2039125',
    'usr/share/office-tools/data/link.pdf':
        'ffae9b69bd8dacdb8168f032356291a1734c8ba7aced23d26bf0fec474f34cf7',
    local.XML:
        '0bb426bf446d1b367c16118f6e788c2005e159b2950c965be036d22375366aa0',
    'usr/lib/maemo-meegotouch-services/com.nokia.maemo.meegotouch.ContentSearch.xml':
        '70e89d60f56a2f06f9155cdc7586afd8c56fdd099fd678dd60df468ca29255a4',
    local.TRACKER:
        'b9acfa4e7cd8505d35b6bf548e74e89fa41cfec53e91ebafb4c3c704d8062bd2',
    media_actions.DEFAULTS:
        '526a6e5d257574ab0e3b580df995d56a1fd63fb92b481552d1b3a9f6ee5d3e7d',
    media_actions.CACHE:
        'a9b0197e04da54f96c997f42040d19c17dfc60dca4b6e328fa7900b50005aa09',
    'usr/share/applications/opencontactcard.desktop':
        'db1070d2487052a0beb18495a0b168222fd1ef930956935ca76b083be7d6d599',
}
TRACKER_DATA = {
    'usr/share/tracker/miners/tracker-miner-applications.desktop':
        'deb86bd9fabd418b6625cfa073d28063479307ffd2c0aee8edcfd877c2c982c4',
    'usr/share/tracker/miners/tracker-miner-userguides.desktop':
        'acc836472b6e74d8170603e3a3646c9e5202d0cc2cc8efc4467341215c5db617',
    'usr/share/dbus-1/services/org.freedesktop.Tracker1.Miner.Applications.service':
        'a54edf35a99df7e2be81168bc7489200fa3564b398e76fbedc8a6759dd67364c',
    'usr/share/dbus-1/services/org.freedesktop.Tracker1.Miner.Userguides.service':
        '9d453c86906930cc3cb2c46b212be7cc99d8c16b3f866d0ad4fc2a2eb5ea6a58',
    'usr/share/mime/mime.cache': '2cea76add3db804e799b810b25c2c21b1138b541db7f65f41bf53d2fb82e7e3b',
    'usr/share/tracker/miners/tracker-miner-files.desktop':
        '589ba64fa4d02579313788eab94b5a952d7481736cb2c2f9fbdd352ddf6b7aa9',
    'usr/share/dbus-1/services/org.freedesktop.Tracker1.Extract.service':
        '852aa3a66b631d81b370e5b6d219ffb497331da5a3d13e3d667f9c7bd8a051c1',
    'usr/share/dbus-1/services/org.freedesktop.Tracker1.Miner.Files.service':
        '098fe39a468e84cc144e47711614952647510bfe600e31ef3fae80866b2edd27',
    session_services.STORE_SERVICE: session_services.INPUTS[session_services.STORE_SERVICE],
}
TRACKER_LIBS = {
    'lib/libtracker-miner-0.10.so.0': 'a6088d7ab84a4effeee1f76139d1f0d008d48ea2973ced412b72525d1efe81f3',
    'lib/libtracker-extract-0.10.so.0': '091d5756b2ef1987d1d45a911f4244b2a788dc8a7e6af2497a50b68aa56530ce',
}
QUERY = 'usr/bin/tracker-sparql'
# Factory names, one per line, sorted by descending EXIF creation time
# (file mtime for seven untagged JPEGs), then descending filename.
PHOTO_ORDER = 'd65a0d3bc0b150f35b470751a1d9acbd8d26908b2c548857aa187fbe8ded4b7e'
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
INFO_SERVICE = INFO_SOURCE[1:]
INFO_ORIGINAL = 'etc/systeminfo.original'
INFO_DIGEST = '354385ad5d3f6aae8de91c555178dd7daa7ce472ec62a4fca90099f56054cdee'
SHORTCUTS = {
    f'etc/xdg/meegotouchhome-nokia/applications/quicklaunchbar{i}.desktop':
        '/usr/share/applications/'+name+'.desktop'
    for i, name in enumerate(('call-history', 'messaging-ui', 'camera-ui', 'browser'))
}
HOME_STYLE = 'usr/share/themes/base/meegotouch/libmeegotouchhome/style/'
HOME_HEADING = 'a26ba74529f2c7445bd17f43ec31864fa634420f44777fe6236d0688a2464540'
APPS = {'accounts-ui': 'com.nokia.AccountsUI', 'fenix': 'com.nokia.fenix', 'office-tools': 'com.nokia.OfficeToolsService',
        'video-suite': 'com.nokia.VideoSuite', 'maps': 'com.nokia.maps',
        'feedreader': 'com.nokia.FeedReader', 'search': 'com.nokia.maemo.meegotouch.ContentSearch',
        'call-history': 'com.nokia.telephony.callhistory', 'messaging-ui': 'com.nokia.messaging-ui',
        'camera-ui': 'com.nokia.maemo.CameraService', 'browser': 'com.nokia.browser',
        'contacts': 'com.nokia.contacts', 'gallery': 'com.nokia.Gallery',
        'userguide': 'com.nokia.userguide', 'music-suite': 'com.nokia.music-suite'}
PLAYLIST_STEM = 'mafw'+'0'*11+'40008000'+'0'*16
PLAYLISTS = tuple('com.nokia.mafw.playlist.'+PLAYLIST_STEM+format(n, 'x')
                  for n in range(16))
# The front page dispatches each document to a separate M booster.
# These literal names (including 110) come from liboffice-tools-common.
OFFICE_VIEWERS = tuple('com.nokia.office-tools'+str(n) for n in (*range(1, 10), 110))
SERVICES = (*APPS.values(), 'com.nokia.accounts-ui', 'com.nokia.syncui', 'com.nokia.ShareUi', 'com.nokia.share-ui', 'com.meego.transferui', 'com.meego.transfer-ui.interface', 'com.ovi.maps', 'com.nokia.Drive', *accounts.PROVIDER_SERVICES, *OFFICE_VIEWERS, 'com.nokia.FeedEventUpdater', 'com.nokia.maemo.meegotouch.Contacts',
            'com.nokia.maemo.meegotouch.VideoSuiteService', 'com.nokia.video.Thumbnailer1',
            'com.nokia.maemo.meegotouch.GalleryInterface', 'org.freedesktop.Tracker1',
            'org.freedesktop.Tracker1.Miner.Files', 'org.freedesktop.Tracker1.Miner.Files.Index',
            'org.freedesktop.Tracker1.Miner.Applications', 'org.freedesktop.Tracker1.Miner.Userguides',
            'org.freedesktop.Tracker1.Extract', 'com.veveo.smartsearch',
            'com.nokia.maemo.meegotouch.MusicSuiteService',
            'com.nokia.mafw.plugin.libqmafw_gst_renderer_plugin',
            'com.nokia.mafw.context_provider.libqmafw_gst_renderer',
            'com.nokia.mafw.renderer.MafwGstRendererPlugin.mafw_gst_renderer',
            'com.nokia.mafw.renderer.MafwGstRendererPlugin.mafw_gst_internal_video_renderer',
            *PLAYLISTS)
MEDIA_LIST = b'#EXTM3U\n#EXTINF:10,Calendar 1\ntone3.mp3\n#EXTINF:30,Clock 1\ntone4.mp3\n'
RING_TONES = '/usr/share/sounds/ring-tones/'
# Only the Music replay inserts a fixed album.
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
OFFICE_FILES = _inputs['office_pack']
OFFICE_LATE = {name: dict(size=pin['size'], sha256=pin['sha256']) for name, pin in OFFICE_FILES.items()}
LATE = _inputs['desktop_pack'] | MUSIC_FILES | QUICK_FILES | OFFICE_LATE | video.LATE | accounts.LATE | mail.LATE | sync.LATE | share.LATE | transfer.LATE | maps.LATE | drive.LATE
OFFICE_DATA = {
    'usr/share/kde4/':
        'dbe485ce8872431271cf53602f0acc1d18e23a42188b8a78f2ae32b63018bf78',
    'usr/share/themes/base/meegotouch/office-tools/':
        '68326d128c48b485c62cd6c434c2359b27c373d0b47b6e85ad45034869f6e85d',
}
PINS = {
    'usr/lib/tracker-0.10/extract-modules/libextract-gstreamer.so':
        '9b425f4b32586a1c77410c576cccc9ff3d90eae8a3f20041c145a6e108594f62',
    'usr/bin/office-tools':
        '271e97ef17b6f3f80d7689af27079404b70abf6fd2437b9adc2c9f26a5a8d9de',
    'usr/lib/maemo-meegotouch-services/libcom.nokia.OfficeToolsService.so':
        '79a78205970c54a84c1c0829b639ef9ec1def3998dd0b9ad40b9ecb2e5b3632a',
    'usr/lib/tracker-0.10/extract-modules/libextract-msoffice-xml.so':
        '6ff97dee40f2e648ad2905f806fc31d82bbc9fe93da104a2211448cca5142d6e',
    'usr/lib/tracker-0.10/extract-modules/libextract-msoffice.so':
        'a9f3d1cd3b92cee3de8298e23e7e820bdcfcc1b4e03856f61c9527640b7ac4d3',
    'usr/lib/tracker-0.10/extract-modules/libextract-oasis.so':
        'ea8d2cf6562a746c9202d138be9f3a5dc086927633f3d1c31747487901c01e3d',
    'usr/lib/tracker-0.10/extract-modules/libextract-pdf.so':
        '22182e52cd70b1f7ecd8851808e049b9bc1fda65556404d213b6d82877f22c07',
    'usr/lib/tracker-0.10/extract-modules/libextract-text.so':
        '3492caa33c6d82ea14dfb90b2c2dbcd3357a6574c8d62a416247a78e783ee8d9',
    'usr/bin/feedreader':
        '565e19f73fa9f45f082d2832e5cd4aef8bf4127ee8276b9922ba0695417fac0d',
    local.PLUGIN:
        'd507b881fd24a35f6490eadf2b7941c0479cfe6abab43fd5d9b11d7d35e5fcb2',
    'usr/lib/maemo-meegotouch-services/libcom.nokia.maemo.meegotouch.ContentSearch.so':
        '2d05fb3ce708ca7b2f1d5ab73af114acc9ce4d0522d43d45c6c78e57aa61e035',
    'usr/bin/search': '54984465c7991bdeb638e14fd4cd64d9528daf02519eb6b5088b58c60353cebb',
    SYSINFO: '301d798c88f62953325c7d13c6edd311a79c30bd8630c1a67c17237bbd03f43e',
    CONTACTS: 'b68b6686ad4d9b705224170ca8bb0979fe111497b4cb32c7d0840f1c27c4fc6f',
    GALLERY: 'c7ae6fe9613affd78408497990e55a7e42cb2bc07be081ef833fd08bce550135',
    GUIDE: '19687aef4f8b78b208c916915c713b90797f298a23bacd0b9f991ab599dd6db4',
    MINER: 'c9375f893975c767b0b00d85e9609df4d42dcd6858c937d2a94678d196679bb6',
    EXTRACT: 'bba5492df008afc56f9d5af2fbb218998a94ccd878c54ace14750d6056ccfffd',
    'usr/lib/tracker-0.10/extract-modules/libextract-jpeg.so':
        '61512e6f4a620cce1a0fa5fd571302e4f0c0b85aa27a23b48fa53243ba096afb',
    'usr/lib/tracker-0.10/extract-modules/libextract-mp3.so':
        'c97edca0f03371d4574d1a8359ea5500f0061d0791cd6591ac6396fc3d654743',
    STORE: session_services.INPUTS[STORE],
    QUERY: 'b17696495d400f32e0d1e48ebd3774144ce34770e2b224037141b8408872f633',
    'usr/lib/qt4/plugins/sparqldrivers/libqsparqltracker.so':
        '1d461f8c88074a008ed2685d53753ec1efc38dd349156d0c2bc81271cb29e804',
    'usr/lib/qt4/plugins/sparqldrivers/libqsparqltrackerdirect.so':
        'b2476e1b3fdca0215fdde26f533f68fbdc3ed93d98a5958d34dcdcdd737c8435',
    CONTACT_ENGINE: 'bbc06dcb64a47d1b8c437cfcb9c0595b2935d763091daef85ec4fc21ff52fca4',
    VOLUME: '8d21e0157f82e9b5332547d179d60d473e908d1723339fdf99e2c90a76392f91',
}


def songs(*, overlay=False):
    rows = ['  <urn:artist:nokia> a nmm:Artist ; nmm:artistName "Nokia" .',
            '  <urn:album:tones> a nmm:MusicAlbum ; nie:title "Nokia N9" ; nmm:albumArtist <urn:artist:nokia> .']
    for i, (title, seconds, created) in enumerate(TRACKS, 1):
        # The original renderer and Music Suite both open this URL in the guest.
        name = title+'.mp3' if overlay else f'tone{i}.mp3'
        url = 'file://'+quote((RING_TONES if overlay else '/etc/')+name)
        rows.append(f'  <{url}> a nfo:FileDataObject, nmm:MusicPiece, nfo:Audio ; nie:url "{url}" ; '
                    f'nie:contentCreated "{created}" ; nie:title "{title}" ; '
                    f'nmm:performer <urn:artist:nokia> ; nmm:musicAlbum <urn:album:tones> ; '
                    f'nfo:duration {seconds} ; nmm:trackNumber {i} ; nfo:fileName "{name}" ; '
                    f'nie:mimeType "audio/mpeg" ; tracker:available true .')
    return rows


def select(retail, chinese):
    retail.include(INFO_SOURCE, INFO_ORIGINAL)
    video.select(retail, chinese)
    accounts.select(retail, chinese)
    mail.select(retail, chinese)
    sync.select(retail, chinese)
    share.select(retail, chinese)
    transfer.select(retail, chinese)
    maps.select(retail, chinese)
    drive.select(retail, chinese)
    for name in ('usr/share/applications/sync-ui.desktop', 'usr/share/dbus-1/services/com.nokia.syncui.service',
                 'usr/share/applications/share-ui.desktop', 'usr/share/dbus-1/services/com.nokia.ShareUi.service',
                 'usr/share/applications/transfer-ui.desktop', 'usr/share/dbus-1/services/com.meego.transferui.service',
                 'usr/share/applications/nokia-drive-qml.desktop'):
        retail.include('/'+name)
    for link, target in SHORTCUTS.items():
        require(retail.resolve('/'+link)[0] == target, 'unexpected quick launch target '+link)
    for name in OFFICE_FILES:
        if name.startswith('usr/lib/'):
            retail.include('/'+name, executable=True)
    # The original KDE service cache names the Calligra parts and filters.
    retail.subtree('/usr/share/kde4')
    for entry in ('office-tools-frontpage', 'office-tools-quickviewer'):
        retail.include('/usr/share/applications/'+entry+'.desktop')
    for name in QUICK_FILES:
        if name.startswith(('usr/bin/', 'usr/lib/')):
            retail.include('/'+name, executable=True)
    for module in ('gestures', 'shaders'):
        retail.include('/usr/lib/qt4/imports/Qt/labs/'+module+'/qmldir')
    for prefix in ('', 'schemas/'):
        root = '/etc/gconf/gconf.xml.defaults/'+prefix+'apps/'
        for app in ('grob', 'camera-ui', 'call-history', 'maps'):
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
    for plugin in ('contacts/libqtcontacts_aggregated', 'imageformats/libqgif'):
        retail.include('/usr/lib/qt4/plugins/'+plugin+'.so', executable=True)
    for name in APPS:
        retail.include('/usr/share/applications/'+{'accounts-ui': 'accountsui', 'fenix': 'mail'}.get(name, name)+'.desktop')
    for name in (INDICATOR, 'etc/xdg/Nokia/Contacts.ini', 'etc/xdg/Nokia/gallery.conf',
                 *ACTION_DATA, *TRACKER_DATA):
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
                                                     'libvideo-widget-meegotouch', 'libvsvideowidget',
                                                     'libvideosuitesettings', 'video', 'libemoticontransform0',
                                                     'libAccountPlugin', 'libNAccountPlugin', 'libSignOnUI', 'mail', 'emailplugin', 'synchronization', 'libnokia-share-widgets', 'libnokia-transfer-widgets', 'libtransfereventextension'))
    base = '/usr/share/themes/blanco/meegotouch/'
    retail.include('/usr/share/themes/base/meegotouch/icons/icon-m-web-search-generic.png')
    retail.include(base+'images/splash/meegotouch-search-splash.jpg')
    for name in ('icon-l-accounts', 'icon-l-accounts-main-view', 'icon-l-mail', 'icon-l-mail-main-view',
                 'icon-l-email', 'icon-l-email-main-view',
                 'icon-m-service-google', 'icon-m-service-google-calendar', 'icon-m-service-nokia-account',
                 'icon-m-service-twitter', 'icon-m-service-twitter-mention', 'icon-m-service-twitter-message',
                 'icon-m-service-facebook', 'icon-m-service-facebook-event', 'icon-m-service-facebook-message',
                 'icon-m-service-facebook-notification', 'icon-m-service-facebook-request',
                 'icon-m-email-mailbox', 'icon-m-service-mail-for-exchange', 'icon-m-service-caldav',
                 'icon-m-service-flickr', 'icon-m-service-picasa', 'icon-m-service-youtube',
                 'icon-m-service-dropbox', 'icon-m-service-sip', 'icon-m-service-skype',
                 'icon-m-common-drilldown-arrow', 'icon-m-common-drilldown-arrow-inverse',
                 'icon-m-common-drilldown-arrow-disabled', 'icon-m-common-drilldown-arrow-inverse-disabled',
                 'icon-m-common-presence-online', 'icon-m-common-presence-offline',
                 'icon-m-common-presence-busy', 'icon-m-common-presence-away',
                 'icon-m-common-presence-unknown',
                 'icon-l-documents-main-view', 'icon-l-rss', 'icon-l-rss-main-view',
                 'icon-m-content-feed', 'icon-m-content-feed-inverse',
                 'icon-l-search', 'icon-l-search-main-view', 'icon-s-voicemail', 'icon-l-content-voicemail', 'icon-s-facebook-card-chat',
                 'icon-l-documents', 'icon-l-maps', 'icon-l-maps-main-view', 'icon-m-ovi-service-maps',
                 'icon-l-drive', 'icon-l-drive-main-view', 'icon-s-common-drive', 'icon-s-common-drive-inverse',
                 'icon-l-ovi-music'):
        retail.include(base+'icons/'+name+'.png')
    retail.include(base+'images/video/meegotouch-video-background.png')
    retail.subtree(base+'images', lambda n: n in APPS or n in ('music', 'callui', 'empty-state-background', 'search', 'feeds-ui', 'accounts-ui', 'synchronization-ui', 'sharing'))
    retail.subtree(base+'images/splash',
                   lambda n: n.startswith(('meegotouch-gallery-', 'meegotouch-user-guide-',
                                           'meegotouch-office-tools-', 'meegotouch-music-', 'meegotouch-accounts-', 'meegotouch-email-', 'meegotouch-sharing-')))
    retail.subtree(base+'icons', lambda n: re.match(
        r'icon-[lsm]-(contact|gallery|photo|image|user-guide|favorite|favourite|volume|alarm|'
        r'telephony|browser|grob|conversation|messaging|camera|content-call|content-chat|'
        r'music|media|play|pause|shuffle|repeat|add-|album|artist|song|'
        r'content-avatar|content-photoalbum|content-file-unknown|telephony-contact|common-video-playback|viewfinder-camera|'
        r'common-search|common-add|common-favorite|call|chat|email|mail|fenix|voicemail|sms|invitation|telephony-add|videos-tv|sharing|share|transfer|notification-transfer)', n))
    langs = 'en(_US)?|zh' if chinese else 'en(_US)?'
    catalogs = ('contacts|gallery|volume|status|music|telephony|messaging|camera|grob|'
                'recipientedit|content-item|officetools|feeds|search|tagging|locationfw|accountssso|saveas|'
                'video|videosuitesettings|mail|google|ovi|twitter|facebook|activesync|calendar|flickr|picasa|'
                'youtube|dropbox|skype|transfer|synchronization|mapsAppName|drive|common')
    retail.subtree('/usr/share/l10n/meegotouch',
                   lambda n: re.fullmatch(rf'({catalogs})(_({langs}))?\.qm', n))


def gallery_files(sources):
    prefix = 'usr/share/backgrounds/'
    files = {name[len(prefix):] for name in sources if name.startswith(prefix)}
    require(len(files) == 30 and all(re.fullmatch(r'[A-Za-z0-9_ -]+\.jpg', name) for name in files),
            'unexpected PR1.3 wallpaper set')
    return files


def check_index(text, meta):
    """Read the original miner state and check the Gallery-only store query."""
    gallery = meta.get('desktop_check', False)
    replay = meta['mode'] == 'ui-check'
    labels = ['Files'] if replay else []
    if gallery:
        labels.extend(('pictures', 'photo metadata'))
    require(re.findall(r'^\[\w+\] PR1.3 (Files|pictures|photo metadata) .*$', text, re.M) == labels,
            'unexpected Tracker queries')
    if not replay:
        return
    state = re.search(r'^\[OK\] PR1.3 Files rc=0\n([^\n]+)\n\n', text, re.M)
    require(state, 'missing Tracker file miner reply')
    if not gallery:
        return
    require(state[1] == 'Idle' and '[OK] PR1.3 pictures rc=0\nResults:\n  30\n\n' in text,
            'incomplete original Gallery index')
    rows = re.search(r'^\[OK\] PR1.3 photo metadata rc=0\nResults:\n((?:  [^\n]+\n)+)\n', text, re.M)
    require(rows, 'missing Gallery metadata')
    names = [line[2:] for line in rows[1].splitlines()]
    import overlay_boot
    files = meta['pr13_overlay']['board_inputs'] if overlay_boot.compact(meta) else meta['sources']
    require(set(names) == gallery_files(files) and
            sha(('\n'.join(names)+'\n').encode()) == PHOTO_ORDER, 'wrong Gallery files or date order')
    return len(names)


def music_index(*, overlay=False):
    # The Music replay uses a fixed test album. Gallery uses the stock
    # file miner and extractor against actual, writable PR1.3 JPEGs.
    return ('INSERT {\n'+'\n'.join(songs(overlay=overlay))+'\n}\n').encode()


def info_service(original):
    # The system bus itself runs as the session user, without a privileged helper.
    require(sha(original) == INFO_DIGEST and original.endswith(b'User=root\n'),
            'unexpected SystemInfo service')
    return original.removesuffix(b'User=root\n')


def install(tree, *, music):
    tree.file(MODEL, MODEL_VALUE)
    tree.file(INFO_SERVICE, info_service(tree.resolve(INFO_ORIGINAL)))
    # Home copies these four XDG defaults into its per-session launcher.
    for link, target in SHORTCUTS.items():
        tree.link(link, target)
    # Home assigns positions by full system path. The stock entry resolves
    # to the factory bytes until make_home overlays the session tmpfs.
    tree.link(DAILY, '/etc/calendar.desktop')
    tree.link(CALENDAR, '/'+DAILY)
    # SmartSearch clears its own per-user index on first start using rm.
    for name in ('date', 'sleep', 'mv', 'rm'):
        tree.link('bin/'+name, '/bin/busybox')
    if music:
        tree.file('etc/media.rq', music_index())


def check_home_style(tree):
    custom = HOME_STYLE+'custom.css'
    require(b'@import "custom.css";' in tree.resolve(HOME_STYLE+'libmeegotouchhome.css') and
            b'launch-timeout: 5000;' in tree.resolve(HOME_STYLE+'libmeegotouchhome-default.css') and
            custom not in tree.rows, 'wrong Home launch timeout')


FEED_LIBS = {
    'lib/libFeedServices.so.1': ('/usr/lib/libFeedServices.so.1.0.0',
                                 'da193f9c359b284567fa3146ceaa0aa20a7e808c6ab016fcbff059131d05bca8'),
    'lib/libFeedTransferManager.so.1': ('/usr/lib/libFeedTransferManager.so.1.0.0',
                                        'a47e275c996ddce68f26c713f566f8222f0efe5b5d5b28fdfb3ff4172d63c5f9'),
    'lib/libFeedsCore.so.1': ('/usr/lib/libFeedsCore.so.1.0.0',
                              'cebed064134664a8ecae738a51e27dba68f8e31e3d6ba6be69c5319e71b2bb5c'),
    'lib/libFeedsPlugin.so.1': ('/usr/lib/libFeedsPlugin.so.1.0.0',
                                '7c85c3d33ddd45a06bb7c2444f0bf41d79ac0b01a5d2e59065220454e6ee4f1b'),
    'lib/libfeedtransferdialog.so.1': ('/usr/lib/libfeedtransferdialog.so.1.0.0',
                                       '885cca643091add61c57e3eeaa61d04f86c3ac5685c42c8c5bb343e24fa421bb'),
}
SEARCH_LIBS = {
    'lib/libcontentmanager.so.0': ('/usr/lib/libcontentmanager.so.0.4.0',
                                  'b592533cf6787508d7815198034392deb8b1af2d028fc993c7358c3264adea68'),
    'lib/libsmartsearch.so': ('/usr/lib/libsmartsearch.so.0.4.0',
                              'ee537f5b1973eabf4562f2fb664b0063d65685183326e1bfd7735a39186e7bda'),
}


def verify(tree, meta):
    import overlay_boot
    if overlay_boot.compact(meta):
        require(tree.resolve(MODEL) == MODEL_VALUE, 'unexpected system information cache')
        require(('etc/media.rq' in tree.rows) == bool(meta.get('apps_check')) and
                (not meta.get('apps_check') or tree.resolve('etc/media.rq') == music_index(overlay=True)),
                'unexpected desktop content')
        return verify_clients(tree, meta, overlay=True)
    media_pack.verify(tree, meta)
    local_actions.verify(tree, meta)
    enabled = (meta.get('hardware') or {}).get('desktop', False)
    for_desktop = (*PINS, INDICATOR, PLAYBACK, MODEL, INFO_ORIGINAL, INFO_SERVICE, *SHORTCUTS)
    require(all((name in tree.rows) == enabled for name in for_desktop),
            'unexpected desktop application set')
    if not enabled:
        return
    media = meta.get('probe') == 'media'
    require(('etc/MediaTest.m3u' in tree.rows) == media and
            (not media or (tree.resolve('etc/MediaTest.m3u') == MEDIA_LIST and
                           ('pr13_layer' in meta or 'pr13_media' in meta))),
            'unexpected local media fixtures')
    music = bool(meta.get('apps_check'))
    require(tree.resolve(MODEL) == MODEL_VALUE, 'unexpected system information cache')
    require(meta['sources'].get(INFO_ORIGINAL) == dict(source=INFO_SOURCE, sha256=INFO_DIGEST) and
            tree.resolve(INFO_SERVICE) == info_service(tree.resolve(INFO_ORIGINAL)) and
            'usr/share/dbus-1/services/'+INFO_BUS+'.service' not in tree.rows and
            'usr/sbin/sysinfod' not in tree.rows,
            'unexpected SystemInfo activation')
    require(('etc/media.rq' in tree.rows) == music and 'bin/events' not in tree.rows and
            (not music or tree.resolve('etc/media.rq') == music_index()),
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
    gallery_files(meta['sources'])
    for name, (origin, digest) in (SEARCH_LIBS | FEED_LIBS).items():
        require(meta['sources'].get(name) == dict(source=origin, sha256=digest) and
                sha(tree.resolve(name)) == digest, 'changed PR1.3 client library '+name)
    for name, digest in (PINS | ACTION_DATA | TRACKER_DATA | TRACKER_LIBS).items():
        origin = '/usr/'+name+'.1037.0' if name in TRACKER_LIBS else '/'+name
        require(meta['sources'].get(name) == dict(source=origin, sha256=digest) and
                sha(tree.resolve(name)) == digest, 'changed original desktop input '+name)
    tracker = PINS.keys() | TRACKER_DATA.keys()
    if 'pr13_media' in meta:
        tracker.add(media_actions.EXTRACTOR)
    for prefix in ('usr/share/dbus-1/services/org.freedesktop.Tracker1',
                   'usr/lib/tracker-0.10/extract-modules/', 'usr/share/tracker/miners/'):
        require({n for n in tree.rows if n.startswith(prefix)} ==
                {n for n in tracker if n.startswith(prefix)}, 'unexpected Tracker component')
    if meta['chinese']:
        recipients = 'usr/share/l10n/meegotouch/recipientedit_zh.qm'
        require(recipients in meta['sources'] and sha(tree.resolve(recipients)) ==
                'be2db8cd130397730dc3641ca2bfc591231a438e9e0e6016aa66e8a693c64902',
                'missing original Chinese recipient labels')
    for name, pin in OFFICE_FILES.items():
        require(meta['sources'].get(name) == dict(source=pin['source'], sha256=pin['sha256']),
                'changed Office library '+name)
    for prefix, expected in OFFICE_DATA.items():
        files = sorted(n for n in meta['sources'] if n.startswith(prefix))
        listing = ''.join(n+' '+meta['sources'][n]['sha256']+'\n' for n in files)
        require(sha(listing.encode()) == expected and all(meta['sources'][n]['source'] == '/'+n for n in files),
                'changed Office resources '+prefix)
    for name, pin in (MUSIC_FILES | QUICK_FILES).items():
        origin = meta['sources'][name]
        require(origin['sha256'] == pin['sha256'] and
                (name.startswith('lib/') or origin['source'] == '/'+name), 'changed desktop input '+name)
    for i, (title, _, _) in enumerate(TRACKS, 1):
        require(meta['sources'][f'etc/tone{i}.mp3']['source'] == '/usr/share/sounds/ring-tones/'+title+'.mp3',
                'wrong decoder test input')
    verify_clients(tree, meta)


def verify_clients(tree, meta, *, overlay=False):
    music = bool(meta.get('apps_check'))
    init = tree.resolve('init')
    require(all(item in init for item in (b'/home\0', b'mode=0755,size=96m', b'@/tmp/smartsearch-p2p',
                                          b'/home/user/.smartsearch/search_basic.ln', b'/proc/net/unix',
                                          b'/home/user/.cache/tracker/first-index.txt',
                                          b'/home/user/.cache/tracker/miner-applications-locale.txt')) and
            all((name in init) != overlay for name in (b'/usr/share/applications/defaults.list',
                                                       b'/usr/share/applications/mimeinfo.cache')),
            'missing session home or SmartSearch startup checks')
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
    require(b'/usr/bin/qmafw-dbus-wrapper' in init and b'/run/index-ready' not in init and
            b'org.freedesktop.Tracker1' not in service and ('/'+MINER).encode() in init and
            ('/'+PLAYBACK).encode() in adapter and
            PLAYLIST_STEM.encode() in tree.resolve(PLAYBACK) and
            b'_ZN12MafwPlaylist16getNewPlaylistIdEv' in tree.resolve(PLAYBACK), 'missing music integration')
    query = music or meta.get('desktop_check') or any(case in ('office', 'video', 'media') for case in probe_groups.members(meta.get('probe')))
    require(all(tree.resolve('bin/'+command) == tree.resolve('bin/busybox')
                for command in ('date', 'sleep', 'mv', 'rm')) and
            b'/usr/bin/calendar_update_icon.sh' in service and b'icon-l-calendar-' not in service and
            not any(token in service for token in (b'firstTimeLaunch', b'first_run=', b'faceRecognition',
                                                    b'org.harmattan.Fajita.Desktop', b'fajita-settings')) and
            b'/bin/events' not in init and (b'/etc/media.rq' in init) == music and
            (b'/home/user/MyDocs/Pictures' in init) ==
            (bool(meta.get('desktop_check')) or 'share' in probe_groups.members(meta.get('probe')) or meta.get('probe') == 'media') and
            (b'nfo:width 480 ; nfo:height 854 ; nie:contentCreated ?date' in init) == bool(meta.get('desktop_check')) and
            (b'/usr/bin/tracker-sparql' in init) == bool(query) and
            b'TrackerReadAccess' in adapter and b'TrackerWriteAccess' in adapter and
            'usr/lib/libfajita-contacts.so' not in tree.rows and
            'home/user/.local/share/contacts.ram' not in tree.rows and
            (overlay or b'Extension=libstatusindicatormenu-volume-nokia.so' in tree.resolve(INDICATOR)),
            'incomplete desktop services')
