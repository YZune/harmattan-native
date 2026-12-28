# SPDX-License-Identifier: GPL-2.0-only
"""Select the PR1.3 launcher's ARM32 closure and its original data in RAM."""
import re
import stat

import gui
import pr13
from core.pr13 import retail
import compositor
from tools.host.checks import require, sha
from tools.host.newc import Tree

CRYPTO = 'lib/libcrypto.so.0.9.8'
HOME = 'usr/bin/meegotouchhome'
THEME = 'usr/bin/mthemedaemon'
CONFIG = 'usr/lib/gconf2/gconfd-2'
BUS = 'bin/dbus-daemon'
CALC = 'usr/bin/calc'
LAUNCHER = 'etc/xdg/meegotouchhome-nokia/launcherbuttons.data'
GCONF = 'usr/share/dbus-1/system-services/org.gnome.GConf.service'
PINS = compositor.ORIGINALS | {
    GCONF: '04c9ae6fb512ce793eba3ec47e317584aff137ffd8566f35c75e3768dcf6acaa',
    CRYPTO: '0e35eebb1978de16c37b6b67aaf49c03f69f679dfa18ccdeecf922d0a00df0cf',
    HOME: 'ed36fd7097327d490ec8ea5ada334d37382573a2cbb1fb81907ee9e899cb0f76',
    'lib/libmeegotouchhome.so.1': '36142e5e8ff5334ec05a1cd870e32241f97ddeddf341d4d45f054fe262b0bbd7',
    THEME: 'c45f9fa270f6a289f872c701a7faf940249f5a364a49eaa9e96baf260f94e518',
    CONFIG: '347041a8535d369d9025eb2f3fcbae8b81cc0ffbfd8568e3c0445b7017d685c6',
    BUS: 'c91d27f5e2ec397719afb8aae1ee746c9a82b472be42cd6f81334d1678abf782',
    LAUNCHER: 'c1bc251d93d427bb637109397212440a6bdee7374e4954482ed615299c39938c',
}
FONTS = (b'<fontconfig><dir>/usr/share/fonts/nokia</dir><dir>/usr/share/fonts/dejavu</dir>'
         b'<cachedir>/tmp</cachedir><alias><family>sans-serif</family><prefer>'
         b'<family>Nokia Pure Text</family><family>MHeiGB18030C-Medium</family></prefer></alias>'
         b'</fontconfig>\n')

# Keep the shipped grid order, scalable launcher resources, and quick-launch
# destinations. Presence of an entry does not imply that the app is installed.
ENTRIES = """
accountsui browser calc calendar call-history camera-ui clock contacts duicontrolpanel feedreader
gallery mail maps messaging-ui music-suite nokia-drive-qml notes office-tools-frontpage search userguide video-suite
""".split()


def original_files(rootfs):
    source = retail.Retail(rootfs, pr13.original_digest())
    compositor.select(source)
    source.resources(False)
    source.include('/usr/bin/dbus-daemon', BUS, True)
    source.include('/usr/share/dbus-1/services/gconf.service', GCONF)
    source.include('/usr/lib/libcrypto.so.0.9.8', CRYPTO, True)
    for path in (THEME, HOME, CONFIG, CALC, 'usr/bin/gconftool-2', 'lib/libnss_files.so.2',
                 'usr/lib/qt4/plugins/sqldrivers/libqsqlite.so', 'usr/lib/libgconf2/2/libgconfbackend-xml.so'):
        source.include('/'+path, executable=True)
    for path in ('usr/share/contextkit/core.context', 'usr/share/contextkit/types/core.types',
                 'usr/share/contextkit/providers/org.maemo.mcompositor.context',
                 'usr/share/fonts/nokia/MHei18030C5.ttf'):
        source.include('/'+path)
    source.subtree('/usr/share/l10n/meegotouch', lambda n: n.endswith('_zh.qm'))
    source.subtree('/usr/share/themes/blanco/meegotouch/icons',
                   lambda n: n.startswith('icon-l-') and n.endswith('.png'))
    for name in ENTRIES:
        source.include('/usr/share/applications/'+name+'.desktop')
    tree = Tree()
    source.install(tree)
    # Exclude application service activation, the calendar database and
    # PowerVR implementations. Shared ARM32 imports use the original SONAMEs.
    skip = ('usr/share/dbus-1/services/', 'home/', 'lib/libEGL.so', 'lib/libGLESv2.so', 'lib/libsrv_um.so')
    files = {k: (v.data, stat.S_IMODE(v.mode)) for k, v in tree.rows.items()
             if stat.S_ISREG(v.mode) and not k.startswith(skip)}
    for k, expected in PINS.items():
        require(k in files and sha(files[k][0]) == expected, 'unexpected PR1.3 input '+k)
    for k in files.keys() & (pr13.ORIGINALS.keys() | gui.ORIGINALS.keys()):
        pin = (pr13.ORIGINALS | gui.ORIGINALS)[k]
        require(sha(files.pop(k)[0]) == pin[2], 'mismatched shared input '+k)
    return files


def bus(kind, path):
    # Only the original GConf service is activatable on the system bus.
    service = ('<servicedir>/usr/share/dbus-1/system-services</servicedir>' if kind == 'system' else '')
    require(kind in ('system', 'session'), 'unexpected D-Bus type')
    return (f'<busconfig><type>{kind}</type>{service}<listen>unix:path={path}</listen>'
            '<auth>EXTERNAL</auth><policy context="default"><allow user="user"/>'
            '<allow own="*"/><allow send_destination="*"/><allow receive_sender="*"/>'
            '</policy></busconfig>\n').encode()


def settings(tag):
    require(re.fullmatch('[0-9a-f]{16}', tag), 'invalid desktop tag')
    return {
        'etc/passwd': b'root:x:0:0:root:/:/bin/false\nuser:x:1000:1000:user:/home/user:/bin/sh\n',
        'etc/group': b'root:x:0:\nuser:x:1000:\n',
        'etc/nsswitch.conf': b'passwd: files\ngroup: files\nhosts: files\n',
        'etc/hosts': b'127.0.0.1 localhost\n',
        'etc/ld-musl-aarch64.path': b'/xl/lib\n',
        'etc/dbus-1/session.conf': bus('session', '/tmp/bus'),
        'etc/dbus-1/system.conf': bus('system', '/var/run/dbus/system_bus_socket'),
        'var/lib/dbus/machine-id': (sha(tag.encode())[:32]+'\n').encode(),
    }
