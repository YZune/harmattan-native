"""Original status menu, volume keys and the policy modules needed by sysuid."""
import json
from pathlib import Path
import re
import stat

import feedback
import upstart
from image import require, sha
from retail_pixels import decode

SHUTDOWN_STYLE = 'usr/share/themes/base/meegotouch/sysuid/style/shutdownscreen.css'
SHUTDOWN_LOGO = 'usr/share/themes/blanco/meegotouch/icons/icon-l-startup-nokia-logo-portrait.png'
SHUTDOWN_FRAME = '1ea1ecdf3d2e1bbe736e98a5314fe8a1f30ee3c9936ac58eb46d558b5ecf4c8f'
PIN = json.loads(Path(__file__).with_name('inputs.json').read_bytes())['sysuid']
BATTERY = 'usr/share/contextkit/providers/battery.context'
LATE = {p: lock for p, lock in PIN.items() if p.startswith('lib/')}
SERVICES = ('org.freedesktop.ohm', 'org.maemo.resource.manager', 'com.nokia.policy.pcfd')
PLUGINS = 'usr/lib/meegotouch/applicationextensions/'
DESCRIPTORS = 'usr/share/meegotouch/applicationextensions/'
OHM = 'usr/lib/ohm/'
DRES = 'etc/ohm/plugins.d/dres.ini'
POLICY = 'usr/share/policy/rules/noswap/'
CONFIG = 'usr/share/policy/etc/noswap/pcfd.conf'
MODULES = ('auth', 'dbus', 'delay', 'dres', 'media', 'resource', 'rule_engine', 'signaling')
# The stock Blanco VerticalView selects these seven. The base
# DropDownView can use the alarms extension, which is installed too.
MENU = {
    'Bluetooth': 'libstatusindicatormenu-bluetooth.so',
    'Call': 'libstatusindicatormenu-call.so',
    'Dlna': 'libstatusindicatormenu-dlna.so',
    'Internet': 'libstatusindicatormenu-internetconnection.so',
    'Presence': 'libstatusindicatormenu-presence.so',
    'Transfer': 'libtransfereventextension.so',
    'Media': 'libstatusindicatormenu-volume-nokia.so',
}
CLIENTS = {
    'VolumeBar': ('usr/bin/sysuid', 'libsysuid-volume-nokia.so'),
    'KeyService': ('usr/sbin/qmkeyd2', 'libQtNetwork.so.4'),
    'Policy': ('usr/sbin/ohmd', 'libohm_resource.so'),
    'PolicyContext': ('usr/sbin/pcfd', 'libcontextprovider.so.0'),
}
MENU_CLIENTS = {'Menu'+k: ('usr/bin/sysuid', v) for k, v in MENU.items()}


def select(retail, chinese):
    for path in PIN:
        if path in LATE or path in (DRES, BATTERY):
            continue
        retail.include('/'+path, executable=path.startswith(('usr/sbin/', 'usr/lib/')))
    retail.include('/'+BATTERY, 'etc/battery.original')
    retail.subtree('/usr/lib/swipl-5.6.50/library')
    # Load the original rules without the optional TCP debug port.
    retail.include('/'+DRES, 'etc/ohm/dres.original')
    retail.subtree('/usr/share/themes/base/meegotouch',
                   lambda n: n in ('libstatusindicatormenu-call', 'libtransfereventextension', 'libpresence0'))
    retail.subtree('/usr/share/themes/blanco/meegotouch/icons', lambda n: n.endswith('.png') and
                   n.startswith(('icon-m-status-menu-', 'icon-m-bluetooth', 'icon-m-settings-dlna',
                                 'icon-m-transfer-', 'icon-m-presence-', 'icon-s-transfer-',
                                 'icon-m-common-volume', 'icon-s-common-presence-')))
    langs = 'en(_US)?|zh' if chinese else 'en(_US)?'
    catalogs = 'connectivity|transfer|dlna|presence|offline|shutdown'
    retail.subtree('/usr/share/l10n/meegotouch',
                   lambda n: re.fullmatch(rf'({catalogs})(_({langs}))?\.qm', n))


def rules(data):
    require(sha(data) == PIN[DRES]['sha256'], 'unexpected decision policy')
    return b''.join(line for line in data.splitlines(True) if not line.startswith(b'console = '))


def battery_keys(data):
    # A negative charger status means "on battery" to battery-1. Do not
    # advertise that key or time estimates the fuel gauge cannot supply.
    require(sha(data) == PIN[BATTERY]['sha256'], 'unexpected battery descriptor')
    return b''.join(line for line in data.splitlines(True) if not any(
        b'name="Battery.'+name+b'"' in line for name in (b'OnBattery', b'TimeUntilLow', b'TimeUntilFull')))


def install(tree):
    tree.file(BATTERY, battery_keys(tree.resolve('etc/battery.original')))
    tree.file(DRES, rules(tree.resolve('etc/ohm/dres.original')))
    tree.link('etc/pcfd.conf', '/'+CONFIG)
    tree.link('usr/share/policy/rules/current', '/'+POLICY[:-1])


def verify(tree, meta):
    # Build the reference from the original CSS and 154x26 portrait
    # asset, independently of the observed device or compositor.
    require(b'image: "icon-l-startup-nokia-logo-portrait"' in tree.resolve(SHUTDOWN_STYLE),
            'unexpected shutdown image')
    logo = decode(tree.resolve(SHUTDOWN_LOGO), PIN[SHUTDOWN_LOGO]['sha256'], 154, 26, 3)
    frame = bytearray(480*854*3)
    for y in range(26):
        offset = (480*(414+y)+163)*3
        frame[offset:offset+154*3] = logo[y*154*3:(y+1)*154*3]
    require(sha(frame) == SHUTDOWN_FRAME, 'wrong shutdown reference')
    references = {DRES: 'etc/ohm/dres.original', BATTERY: 'etc/battery.original'}
    for path, record in PIN.items():
        key = references.get(path, path)
        src = meta['sources'].get(key, {})
        require(src.get('sha256') == record['sha256'] and (path in LATE or
                (src.get('source') == '/'+path and sha(tree.resolve(key)) == record['sha256'])),
                'missing or changed system UI input '+path)
    require(tree.resolve(BATTERY) == battery_keys(tree.resolve(references[BATTERY])),
            'unexpected battery provider keys')
    configs = {p for p in PIN if p.startswith('etc/ohm/')} | {'etc/ohm/dres.original'}
    modules = MODULES
    if meta.get('upstart') in upstart.OHM_MODES:
        modules += ('upstart',)
    if feedback.enabled(meta):
        configs.update(p for p in feedback.PINS if p.startswith('etc/ohm/'))
        modules += ('notification', 'vibra')
    require({p for p in tree.rows if p.startswith('etc/ohm/') and not stat.S_ISDIR(tree.rows[p].mode)}
            == configs, 'unexpected OHM configuration')
    require(tree.resolve(DRES) == rules(tree.resolve('etc/ohm/dres.original')) and
            tree.resolve('etc/pcfd.conf') == tree.resolve(CONFIG) and
            tree.rows['usr/share/policy/rules/current'].data == ('/'+POLICY[:-1]).encode() and
            stat.S_ISLNK(tree.rows['usr/share/policy/rules/current'].mode), 'wrong offline OHM policy')
    extensions = set(MENU.values()) | {'libstatusindicatormenu-alarms.so',
                                       'libsysuid-screenlock-nokia.so', 'libsysuid-volume-nokia.so'}
    for folder, expected in ((PLUGINS, {PLUGINS+p for p in extensions}),
                             (DESCRIPTORS, {p for p in PIN if p.startswith(DESCRIPTORS)}),
                             (OHM, {OHM+'libohm_'+n+'.so' for n in modules})):
        require({p for p in tree.rows if p.startswith(folder)} == expected, 'unexpected files in '+folder)
    require(b'[StatusIndicatorMenu]\ndefault = StatusIndicatorMenuVerticalView' in tree.resolve(
                'usr/share/themes/blanco/meegotouch/sysuid/sysuid.conf') and
            b'/statusindicatormenu-(volume|call|internetconnection|bluetooth|dlna|presence|transfer).desktop$'
            in tree.resolve('usr/bin/sysuid'), 'wrong menu layout or extension filter')
    policy = 'usr/lib/qmafw-plugin/policy/'
    require({p for p in tree.rows if p.startswith(policy)} ==
            {policy+'libqmafw-maemo-renderer-policy-plugin.so'},
            'wrong QMAFW playback policy')
    hardware = tree.resolve('bin/hardware')
    require(not any(b in hardware for b in (b'Volume keys', b'CONTROLS volume_steps=',
                                             b'CONTROLS volume_keys=')), 'duplicate hardware key handler')
    init = tree.resolve('init')
    require(all(('/'+path).encode() in init for path, _ in CLIENTS.values()) and
            b'/dev/input/gpio-keys' in init and b'libfajita-profile' not in init,
            'missing native volume key path')
