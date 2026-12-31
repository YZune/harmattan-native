"""Offline, subtractive D-Bus projection for the locked PR1.3 filesystem."""
from xml.etree import ElementTree as ET

from core.pr13 import exclusions
from tools.host.checks import require

SYSTEM_CONF = 'etc/dbus-1/system.conf'
SYSTEM_LOCAL = 'etc/dbus-1/system-local.conf'
SESSION_CONF = 'etc/dbus-1/session.conf'
SESSION_LOCAL = 'etc/dbus-1/session-local.conf'
SYSTEM_D = 'etc/dbus-1/system.d/'
SESSION_D = 'etc/dbus-1/session.d/'

# The retail system jobs for CSD, MCE, NPED, SSC and timed exec directly
# from Upstart. devicelockd uses aegis-exec -u user. Other principals follow
# User= in the original system-services/*.service activation declarations.
SYSTEM_OWNERS = {
    'csd-base::csd-base': 'root',
    'mce::mce': 'root',
    'npe-maemo0::npe-maemo0': 'root',
    'ssc-daemon::ssc-daemon': 'root',
    'timed::timed': 'root',
    'devicelock::DeviceLockServiceOwn': 'user',
    'duicontrolpanel-certificatesapplet::duicontrolpanel-certificatesapplet': 'user',
    'odnp-fpcd::odnp-fpcd': 'user',
    'odnp::odnp': 'user',
    'ota-settings::ota-settings': 'root',
    'positioningd::positioningd': 'user',
    'slpgwd::slpgwd': 'user',
}

# Keep the local user session's Tracker store, miner, extractor and screen
# lock consumers. Unix accounts cannot express arbitrary Aegis capabilities.
SESSION_CLIENTS = frozenset((
    'TrackerReadAccess', 'TrackerWriteAccess', 'tracker::tracker-miner-fs-access',
    'tracker::tracker-extract-access', 'system-ui-screenlock-nokia::ScreenLockEventPublish',
))
SYSTEM_CLIENTS = frozenset(('mce::SensorControl', 'mce::TKLockControl'))


def _parse(xml_bytes: bytes, source_path: str) -> ET.Element:
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as error:
        raise ValueError(f'malformed D-Bus policy {source_path}: {error}') from error
    require(root.tag == 'busconfig', f'expected <busconfig> root in {source_path}')
    return root


def _serialize(root: ET.Element) -> bytes:
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding='utf-8') + b'\n'


def translate_aegis_policy(xml_bytes: bytes, *, source_path: str) -> bytes:
    """Preserve each retail deny. Scope supported exceptions to Unix identities."""
    root = _parse(xml_bytes, source_path)
    session = source_path.startswith(SESSION_D)
    changed = False
    denied = []
    for policy in root.findall('policy'):
        if policy.get('context') == 'default':
            denied.extend(rule.attrib for rule in policy.findall('deny'))
        if 'creds' not in policy.attrib:
            continue
        # Every gated grant in the locked input has a matching earlier deny.
        # Never turn an unknown layout or an unsupported grant into public access.
        creds = policy.get('creds')
        require(creds and len(policy.attrib) == 1 and len(policy) and
                all(rule.tag == 'allow' and rule.attrib in denied for rule in policy),
                f'unexpected Aegis grant in {source_path}')
        if any('own' in rule.attrib for rule in policy):
            require(all(set(rule.attrib) == {'own'} and rule.get('own') not in ('', '*') for rule in policy),
                    f'unexpected owner in {source_path}')
            owner = 'user' if session else SYSTEM_OWNERS.get(creds)
            require(owner, f'unmapped system service owner in {source_path}')
        else:
            owner = 'user' if creds in (SESSION_CLIENTS if session else SYSTEM_CLIENTS) else None
        if owner is None:
            # No board equivalent for e.g. Cellular, dataWipe or TimeBackup.
            # The original default deny remains in place.
            root.remove(policy)
        else:
            del policy.attrib['creds']
            policy.set('user', owner)
        changed = True
    return _serialize(root) if changed else xml_bytes


def _configuration(xml_bytes: bytes, kind: str) -> ET.Element:
    root = _parse(xml_bytes, kind+'.conf')
    require([el.text for el in root.findall('type')] == [kind] and
            [el.text for el in root.findall('includedir')] == [kind+'.d'] and
            root.find(f'standard_{kind}_servicedirs') is not None,
            f'unexpected retail {kind} bus declarations')
    # The local file is no longer optional. Load it after all retail policies,
    # including mandatory rules from system.d, and reject duplicate includes.
    name = kind+'-local.conf'
    local = [el for el in root.findall('include') if el.text == name]
    require(len(local) == 1, f'expected exactly one {name} include')
    root.remove(local[0])
    ET.SubElement(root, 'include').text = name
    return root


def build_system_conf(original_system_conf: bytes) -> bytes:
    """Retain the messagebus account, EXTERNAL authentication and launch helper."""
    root = _configuration(original_system_conf, 'system')
    require([el.text for el in root.findall('user')] == ['messagebus'] and
            [el.text for el in root.findall('auth')] == ['EXTERNAL'] and
            [el.text for el in root.findall('listen')] == ['unix:path=/var/run/dbus/system_bus_socket'] and
            [el.text for el in root.findall('servicehelper')] == ['/usr/lib/dbus-1.0/dbus-daemon-launch-helper'],
            'unexpected retail system bus identity, helper or socket')
    # syslogd is an explicit RAM exclusion. Keep startup diagnostics on stderr.
    for child in root.findall('syslog'):
        root.remove(child)
    return _serialize(root)


def build_system_local_conf(*, offline: bool = True) -> bytes:
    """Apply offline limits after default, group, user and retail mandatory grants."""
    require(offline is True, 'subtractive D-Bus requires an offline RAM session')
    root = ET.Element('busconfig')
    # system.conf already permits signals and normal bus traffic, and
    # pulseaudio-system.conf grants the server name specifically to pulse.
    safety = ET.SubElement(root, 'policy', context='mandatory')
    # A call can omit its interface. Scope each deny to the service as well,
    # so unrelated calls without an interface remain usable.
    for service, interface, members in (
            ('com.nokia.dsme', 'com.nokia.dsme.request', ('req_shutdown', 'req_reboot', 'req_powerup')),
            ('com.nokia.mce', 'com.nokia.mce.request', ('req_trigger_powerkey_event', 'req_radio_states_change')),
            ('com.nokia.devicelock', 'com.nokia.devicelock', ('dataWipe', 'setPassword', 'setState')),
            ('com.nokia.SSC.Modem', 'com.nokia.SSC.Modem', ('RequestRadio',))):
        for member in members:
            ET.SubElement(safety, 'deny', send_type='method_call', send_destination=service,
                          send_interface=interface, send_member=member)
    for service in ('com.nokia.bme', 'com.nokia.usb_moded', 'com.nokia.simlock', 'com.nokia.package_manager'):
        ET.SubElement(safety, 'deny', own=service)
        ET.SubElement(safety, 'deny', send_type='method_call', send_destination=service)
    ET.SubElement(safety, 'deny', send_type='method_call', send_destination='com.nokia.wlancond')
    return _serialize(root)


def build_session_conf(original_session_conf: bytes) -> bytes:
    """Publish the local socket expected by the supervisor and session clients."""
    root = _configuration(original_session_conf, 'session')
    listeners = root.findall('listen')
    require([el.text for el in listeners] == ['unix:tmpdir=/var/tmp'], 'unexpected retail session socket')
    listeners[0].text = 'unix:path=/tmp/bus'
    return _serialize(root)


def build_session_local_conf() -> bytes:
    root = ET.Element('busconfig')
    safety = ET.SubElement(root, 'policy', context='mandatory')
    ET.SubElement(safety, 'deny', send_type='method_call', send_destination='com.nokia.Messaging',
                  send_interface='com.nokia.MessagingIf', send_member='sendSMS')
    return _serialize(root)


def project_dbus_tree(retail_files: dict[str, bytes], *, offline: bool = True) -> dict[str, bytes]:
    """Generate only changed files. Keep all other policies and activation declarations."""
    require(SYSTEM_CONF in retail_files and SESSION_CONF in retail_files,
            'missing retail system.conf or session.conf')
    result = {
        SYSTEM_CONF: build_system_conf(retail_files[SYSTEM_CONF]),
        SYSTEM_LOCAL: build_system_local_conf(offline=offline),
        SESSION_CONF: build_session_conf(retail_files[SESSION_CONF]),
        SESSION_LOCAL: build_session_local_conf(),
    }
    for path, raw in sorted(retail_files.items()):
        if (path.startswith((SYSTEM_D, SESSION_D)) and path.endswith('.conf') and
                path not in exclusions.EXCLUDED_DBUS_SYSTEM_CONFS):
            translated = translate_aegis_policy(raw, source_path=path)
            if translated != raw:
                result[path] = translated
    return result
