"""Original PR1.3 Angry Birds Free With Magic payload for the shared desktop."""
import hashlib
import stat

import compositor
from image import require, sha


BINARY = 'opt/rovio/angrybirdsfreemagic/bin/angrybirdsfreemagic'
DESKTOP = 'usr/share/applications/angrybirdsfreemagic.desktop'
SERVICE = 'usr/share/dbus-1/services/com.rovio.angrybirdsfreemagic.service'
# The package service name is com.rovio, while D-Bus Name and the desktop
# X-Maemo-Service use com.nokia. Keep both original names unchanged.
BUS_NAME = 'com.nokia.angrybirdsfreemagic'
ICON = 'opt/rovio/angrybirdsfreemagic/share/icons/AngryBirds_Orig_Free_80x80.png'
ROOT = 'opt/rovio/angrybirdsfreemagic'
DATA = ROOT + '/data'
DATA_DIR = 'var/opt/rovio/angrybirdsfreemagic'
DOC = 'usr/share/doc/angrybirdsfreemagic'
SYS_POLICY = 'usr/share/policy/etc/syspart.conf.d/angrybirdsfreemagic.conf'
PULSE_POLICY = 'usr/share/policy/etc/pulse/xpolicy.conf.d/angrybirdsfreemagic.conf'
LIB = 'lib/libQtConnectivity.so.1'
DRIVERS = {'usr/lib/libEGL.so': compositor.APP_EGL, 'usr/lib/libGLESv2.so': compositor.APP_ADAPTER}

# The game opens /opt/rovio/angrybirdsfreemagic/data and saves in
# /var/opt/rovio/angrybirdsfreemagic. The session chowns the latter to
# uid/gid 1000, so keep the archive mode private instead of postinst 0777.
ORIGINALS = {
    BINARY: (0o755, 1659328, 'bb7e77ad1bcf21ab538c8a31e414d39a3423fb1aca8f2cdb7ab78b552554a03e', '/' + BINARY),
    DESKTOP: (0o644, 324, 'ead26edd3e3c8d6f31033a3f92ed8a411af92453f0346608dca47b63cb97282d', '/' + DESKTOP),
    SERVICE: (0o644, 133, '118a378c75265963253673fbeed79b1687ce35dc5cc3ef23f3b6aa3ee1ff4209', '/' + SERVICE),
    ICON: (0o644, 16002, '0d78dff0c9a5fa194ff001051279e357f44daf0e03d1ec4ccf432c9a33f376ea', '/' + ICON),
    LIB: (0o755, 665920, 'ca6c8cabe2493a37f4c10717ad3d658cec10cbd892039f81337d868483251420',
          '/usr/lib/libQtConnectivity.so.1.2.1'),  # symlink target on PR1.3 ext4
}

# These two executables arrive after the authenticated pack transfer and
# before Home starts. Keep their full sizes and hashes in the loader plan.
LATE = {name: dict(size=ORIGINALS[name][1], sha256=ORIGINALS[name][2]) for name in (BINARY, LIB)}

# Complete selected regular-file set: the 284 data resources, the original
# binary and icon, the desktop entry and the D-Bus service file.
PAYLOAD_COUNT = 288
DATA_COUNT = 284
PAYLOAD_SHA256 = '4ac3385877252901865b5270f62b0c4b78ab3c94000935c6b00a8cb8884e9d6a'


def _manifest(files):
    digest, count = hashlib.sha256(), 0
    for name, mode, size, item_sha in sorted(files):
        digest.update(f'/{name}\0{mode:o}\0{size}\0{item_sha}\n'.encode('ascii'))
        count += 1
    return count, digest.hexdigest()


def select(retail):
    """Select only the original application, entry points and complete data tree."""
    retail.include('/' + BINARY, executable=True)
    retail.include('/' + DESKTOP)
    retail.include('/' + SERVICE)
    retail.include('/' + ICON)
    retail.subtree('/' + DATA)


def install(tree):
    """Create a private game data directory for the session's uid 1000 chown."""
    tree.directory('var/opt')
    tree.directory('var/opt/rovio')
    tree.directory(DATA_DIR, 0o700)


def _game(name):
    return (name in (DESKTOP, SERVICE, DATA_DIR) or name == ROOT or
            name.startswith((ROOT + '/', DATA_DIR + '/')))


def _parents(name):
    parts = name.split('/')
    return ['/'.join(parts[:i]) for i in range(1, len(parts))]


def verify(tree, meta, enabled):
    """Verify original provenance, contents, modes, directories and scope."""
    require(enabled is False or enabled is True, 'invalid Angry Birds flag')
    sources = meta.get('sources') or {}
    rows = tree.rows
    for prefix in (DOC, SYS_POLICY, PULSE_POLICY):
        require(not any(name == prefix or name.startswith(prefix + '/')
                        for name in (*rows, *sources)),
                'unexpected Angry Birds documentation or policy source ' + prefix)
    if not enabled:
        require(not any(_game(name) for name in (*rows, *sources)),
                'unexpected Angry Birds file')
        return
    require(ORIGINALS.keys() <= rows.keys(), 'missing PR1.3 Angry Birds original')

    files = []
    for name, item in rows.items():
        game = name == DESKTOP or name == SERVICE or name.startswith(ROOT + '/')
        if not (game or name == LIB):
            continue
        if game and name not in ORIGINALS and stat.S_ISDIR(item.mode):
            continue
        mode, size, digest, origin = ORIGINALS.get(name, (0o644, None, None, '/' + name))
        require(stat.S_ISREG(item.mode) and item.mode == stat.S_IFREG | mode,
                'wrong Angry Birds entry or permissions ' + name)
        actual = len(item.data), sha(item.data)
        require(sources.get(name) == dict(source=origin, sha256=actual[1]) and
                (size is None or actual == (size, digest)),
                'changed PR1.3 Angry Birds input ' + name)
        if game:
            files.append((name, mode, actual[0], actual[1]))
    require(b'X-Maemo-Service=' + BUS_NAME.encode() + b'\n' in tree.resolve(DESKTOP) and
            b'Exec=/opt/rovio/angrybirdsfreemagic/bin/angrybirdsfreemagic '
            b'-graphicssystem meego\n' in tree.resolve(DESKTOP) and
            b'Name=' + BUS_NAME.encode() + b'\n' in tree.resolve(SERVICE) and
            b'com.rovio' not in tree.resolve(SERVICE),
            'unexpected Angry Birds desktop or D-Bus service names')
    require(_manifest(files) == (PAYLOAD_COUNT, PAYLOAD_SHA256),
            'changed PR1.3 Angry Birds payload')
    require({name for name in sources if _game(name)} == {name for name, *_ in files},
            'unexpected Angry Birds source set')

    required = set().union(*(_parents(name) for name, *_ in files
                             if name.startswith(ROOT + '/')))
    game_dirs = {name for name, item in rows.items()
                 if (name == ROOT or name.startswith(ROOT + '/')) and stat.S_ISDIR(item.mode)}
    require(all(name in rows and rows[name].mode == stat.S_IFDIR | 0o755 for name in required) and
            game_dirs == {name for name in required if name == ROOT or name.startswith(ROOT + '/')},
            'unexpected Angry Birds directories')
    require(rows.get(DATA_DIR) is not None and rows[DATA_DIR].mode == stat.S_IFDIR | 0o700 and
            not any(name.startswith(DATA_DIR + '/') for name in rows) and
            all(rows.get(name) is not None and rows[name].mode == stat.S_IFDIR | 0o755
                for name in _parents(DATA_DIR)),
            'wrong Angry Birds writable data directory')


def verify_profile(tree, meta):
    """Tie the original files, driver aliases and the probe to the same build."""
    overlay = 'pr13_overlay' in meta
    enabled = meta.get('angry_birds', False)
    probe = meta.get('probe') == 'angrybirds'
    verify(tree, meta, enabled)
    init, bridge = tree.resolve('init'), tree.resolve('bin/xbridge')
    pack = tree.resolve('bin/load-pack') if 'bin/load-pack' in tree.rows else b''
    if overlay:
        # Only the two checked mount paths may refer to the save directory.
        path = ('/'+DATA_DIR).encode()
        if 'pr13_data' in meta and meta['pr13_data']['phase'] != 'recover':
            for prefix in (b'/run/pr13/merged', b'/proc/1/root'):
                target = prefix + path + b'\0'
                require(target in init, 'missing persistent Free with Magic mount')
                init = init.replace(target, b'')
        require(path not in init and ('/'+DATA+'/').encode() not in pack
                and (b'angrybirdsfreemagic' in bridge) == probe,
                'wrong Free with Magic OverlayFS components')
    else:
        require((('/'+DATA_DIR).encode() in init) == (b'angrybirdsfreemagic' in bridge) ==
                (('/'+DATA+'/').encode() in pack) == enabled, 'wrong Free with Magic desktop components')
    require((not probe or enabled or overlay) and ('bin/game-audio' in tree.rows) == (b'/run/game-view' in init) ==
            (b'/run/game-view' in bridge) == probe, 'wrong game probe profile')
    for alias, driver in DRIVERS.items():
        if overlay:
            require(alias not in tree.rows, 'unexpected outer driver alias '+alias)
        else:
            require((alias in tree.rows and stat.S_ISLNK(tree.rows[alias].mode)
                     and tree.target(alias) == driver) == enabled, 'wrong application driver alias '+alias)
