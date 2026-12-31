"""Read the retail defaults, service descriptors and activation rules together."""
from collections import Counter
import shlex
from xml.etree import ElementTree

from tools.host.checks import require

APPS = 'usr/share/applications/'
DEFAULTS = APPS+'defaults.list'
CACHE = APPS+'mimeinfo.cache'
PLUGINS = 'usr/lib/maemo-meegotouch-services/'
BUS = 'usr/share/dbus-1/services/'
PREFIX = 'com.nokia.maemo.meegotouch.'
GALLERY = PREFIX+'GalleryInterface'
MUSIC = PREFIX+'MusicSuiteService'
SERVICES = {
    GALLERY: ('gallery', 'com.nokia.maemo.meegotouch.galleryinterface.service'),
    MUSIC: ('music-suite', 'com.nokia.musicsuitepublic.service'),
}
EXTRACTOR = 'usr/lib/tracker-0.10/extract-modules/libextract-playlist.so'
# MusicSuite checks the 'text' prefix of magic_file() before choosing playPlaylist.
# libmagic's compiled-in search path reaches the original DB via this relative link.
MAGIC = 'usr/share/file/magic.mgc'
ALIAS = 'usr/share/misc/magic.mgc'
RUNTIME = frozenset((EXTRACTOR, MAGIC, 'etc/magic'))
TOOL = 'usr/bin/lca-tool'
# Digest of sorted "path sha256\n" rows from the locked ext4. Keep the
# replay-only command separate from the files used by real applications.
FILES_SHA256 = '5df112ff06ad75c0b4a745944e839d5dfafe2318f0024b9044701108d3bed337'
TOOL_SHA256 = '1902d3a2620d49ba1177fdbbf924ee68db612cd2efc5920ca0bc05deffb721fc'
ACTIONS = {
    'galleryserviceaction.desktop': (GALLERY, GALLERY+'.showMediaInFullScreen', 15),
    'musicsuiteinterface.desktop': (MUSIC, PREFIX+'MusicSuiteInterface.play', 27),
    'musicsuiteplaylistinterface.desktop': (MUSIC, PREFIX+'MusicSuiteInterface.playPlaylist', 6),
}


def properties(data):
    result = {}
    for line in data.splitlines():
        key, sep, value = line.partition('=')
        if sep and not key.startswith('#'):
            require(key not in result or result[key] == value, 'conflicting retail key '+key)
            result[key] = value
    return result


def projection(texts, available, *, probe):
    """Start with every default. Select all actions for the two reviewed providers."""
    defaults = properties(texts[DEFAULTS])
    counts = Counter(value.rstrip(';') for value in defaults.values())
    selected = set(RUNTIME)
    for entry, amount in counts.items():
        path = APPS+entry
        data = properties(texts[path])
        method = data.get('X-Maemo-Method', '')
        service = data.get('X-Maemo-Service', method.rpartition('.')[0])
        if service not in SERVICES:
            continue
        require(ACTIONS.get(entry) == (service, method, amount) and
                'X-MeeGo' in data.get('NotShowIn', '').split(';'), 'unreviewed retail media entry '+entry)
        selected.add(path)
    require(selected == RUNTIME | {APPS+name for name in ACTIONS}, 'incomplete media action selection')
    for service, (application, activation) in SERVICES.items():
        path = PLUGINS+service+'.xml'
        xml = ElementTree.fromstring(texts[path])
        plugin = PLUGINS+'lib'+service+'.so'
        require(xml.findtext('name') == service and xml.findtext('filepath') == '/'+plugin and
                all(method.rpartition('.')[0] in {i.text for i in xml.findall('interface/name')}
                    for name, method, _ in ACTIONS.values() if name == service),
                'wrong MServiceFw provider '+service)
        selected.update((path, plugin))
        bus = properties(texts[BUS+activation])
        command = shlex.split(bus.get('Exec', ''))
        require(bus.get('Name') == service and command[:1] == ['/usr/bin/invoker'] and
                '/usr/bin/'+application in command and available(BUS+activation) and
                available('usr/bin/'+application), 'missing retail activation '+service)
    for path in (DEFAULTS, CACHE, 'usr/share/mime/mime.cache', 'usr/bin/invoker', 'usr/bin/mservicemapper',
                 BUS+'com.nokia.mservicefw.service'):
        require(available(path), 'missing media dependency '+path)
    if probe:
        selected.add(TOOL)
    return tuple(sorted(selected))


def mounts(probe):
    paths = set(RUNTIME) | {APPS+name for name in ACTIONS}
    for service in SERVICES:
        paths.update((PLUGINS+service+'.xml', PLUGINS+'lib'+service+'.so'))
    if probe:
        paths.add(TOOL)
    return tuple(sorted(paths))
