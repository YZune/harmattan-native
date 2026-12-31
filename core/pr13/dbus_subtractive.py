"""Subtractive D-Bus configuration projection from the locked PR1.3 retail tree.

Instead of stripping system.conf and allow-listing individual interfaces and
methods, this keeps the original retail system.conf, session.conf, system.d/,
and session.d/ policies by default, translates Aegis creds="..." rules for
standard Linux 7.3.9 dbus-daemon, drops only explicitly excluded system.d
configs, and enforces explicit safety <deny> overrides in system-local.conf.
"""
from xml.etree import ElementTree as ET

from core.pr13 import exclusions, upstart
from tools.host.checks import require

SYSTEM_CONF = 'etc/dbus-1/system.conf'
SYSTEM_LOCAL = 'etc/dbus-1/system-local.conf'
SESSION_CONF = 'etc/dbus-1/session.conf'
SESSION_LOCAL = 'etc/dbus-1/session-local.conf'
SYSTEM_D = 'etc/dbus-1/system.d/'
SESSION_D = 'etc/dbus-1/session.d/'
STARTUP_PATH = '/com/nokia/startup/signal'
STARTUP_IFACE = 'com.nokia.startup.signal'
PULSE_BUS = 'org.pulseaudio.Server'


def _serialize(root: ET.Element) -> bytes:
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding='utf-8') + b'\n'


def translate_aegis_policy(xml_bytes: bytes, *, source_path: str) -> bytes:
    """Convert Aegis <policy creds="..."> blocks into context="default".

    Retail Aegis policies emit a preceding <policy context="default"><deny .../>
    followed by <policy creds="pkg::token"><allow .../>. Standard Linux dbus-daemon
    lacks Aegis LSM and would silently drop creds="..." policies, leaving only the
    denies active. Translating creds -> context="default" preserves retail access
    semantics while system-local.conf applies explicit safety denies last.
    """
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as error:
        raise ValueError(f'malformed D-Bus policy {source_path}: {error}') from error
    require(root.tag == 'busconfig', f'expected <busconfig> root in {source_path}')
    changed = False
    for policy in root.findall('.//policy'):
        if 'creds' in policy.attrib:
            del policy.attrib['creds']
            policy.set('context', 'default')
            changed = True
    return _serialize(root) if changed else xml_bytes


def build_system_conf(original_system_conf: bytes) -> bytes:
    """Adapt retail system.conf minimally for non-Aegis Linux 7.3.9."""
    try:
        root = ET.fromstring(original_system_conf)
    except ET.ParseError as error:
        raise ValueError(f'malformed retail system.conf: {error}') from error
    require(root.tag == 'busconfig', 'expected <busconfig> root in retail system.conf')
    require(root.find('includedir') is not None and
            any(el.text == 'system.d' for el in root.findall('includedir')),
            'retail system.conf missing system.d include')
    require(any(el.text == 'system-local.conf' for el in root.findall('include')),
            'retail system.conf missing system-local.conf include')
    for child in list(root):
        if child.tag in ('user', 'servicehelper', 'syslog'):
            root.remove(child)
        elif child.tag == 'include' and child.get('if_selinux_enabled'):
            root.remove(child)
    return _serialize(root)


def build_system_local_conf(*, offline: bool = True) -> bytes:
    """Emit safety overrides loaded last by retail system.conf."""
    root = ET.Element('busconfig')

    root_policy = ET.SubElement(root, 'policy', user='root')
    ET.SubElement(root_policy, 'allow', own=STARTUP_IFACE)
    for member in sorted(upstart.STARTUP_SIGNALS):
        ET.SubElement(root_policy, 'allow', send_type='signal',
                      send_path=STARTUP_PATH, send_interface=STARTUP_IFACE,
                      send_member=member)

    pulse_policy = ET.SubElement(root, 'policy', user='pulse')
    ET.SubElement(pulse_policy, 'allow', own=PULSE_BUS)
    ET.SubElement(pulse_policy, 'allow', send_destination='org.freedesktop.DBus')

    # Explicit safety denies applied last to override any translated policy in system.d/.
    safety = ET.SubElement(root, 'policy', context='default')
    for member in ('req_shutdown', 'req_reboot', 'req_powerup'):
        ET.SubElement(safety, 'deny', send_type='method_call',
                      send_destination='com.nokia.dsme',
                      send_interface='com.nokia.dsme.request',
                      send_member=member)
    for service in ('com.nokia.bme', 'com.nokia.usb_moded',
                    'com.nokia.simlock', 'com.nokia.package_manager'):
        ET.SubElement(safety, 'deny', own=service)
        ET.SubElement(safety, 'deny', send_type='method_call', send_destination=service)

    if offline:
        ET.SubElement(safety, 'deny', send_type='method_call',
                      send_interface='com.nokia.mce.request',
                      send_member='req_radio_states_change')
        ET.SubElement(safety, 'deny', send_type='method_call',
                      send_destination='com.nokia.wlancond')
        ET.SubElement(safety, 'deny', send_type='method_call',
                      send_interface='com.nokia.wlancond.request')

    return _serialize(root)


def build_session_conf(original_session_conf: bytes) -> bytes:
    """Keep retail session.conf semantics and ensure session.d/ + session-local.conf."""
    try:
        root = ET.fromstring(original_session_conf)
    except ET.ParseError as error:
        raise ValueError(f'malformed retail session.conf: {error}') from error
    require(root.tag == 'busconfig', 'expected <busconfig> root in retail session.conf')
    listen = root.find('listen')
    require(listen is not None, 'retail session.conf missing <listen>')
    listen.text = 'unix:tmpdir=/var/tmp'
    if not any(el.text == 'session.d' for el in root.findall('includedir')):
        ET.SubElement(root, 'includedir').text = 'session.d'
    if not any(el.text == 'session-local.conf' for el in root.findall('include')):
        ET.SubElement(root, 'include', ignore_missing='yes').text = 'session-local.conf'
    return _serialize(root)


def build_session_local_conf() -> bytes:
    """Local session override slot (intentionally minimal in subtractive baseline)."""
    root = ET.Element('busconfig')
    return _serialize(root)


def project_dbus_tree(retail_files: dict[str, bytes], *, offline: bool = True) -> dict[str, bytes]:
    """Generate the board-layer /etc/dbus-1/ overrides from retail D-Bus files."""
    require(SYSTEM_CONF in retail_files and SESSION_CONF in retail_files,
            'missing retail system.conf or session.conf')
    result: dict[str, bytes] = {
        SYSTEM_CONF: build_system_conf(retail_files[SYSTEM_CONF]),
        SYSTEM_LOCAL: build_system_local_conf(offline=offline),
        SESSION_CONF: build_session_conf(retail_files[SESSION_CONF]),
        SESSION_LOCAL: build_session_local_conf(),
    }
    excluded = set(exclusions.EXCLUDED_DBUS_SYSTEM_CONFS)
    for path, raw in sorted(retail_files.items()):
        if path.startswith(SYSTEM_D) and path.endswith('.conf'):
            if path in excluded:
                continue
            translated = translate_aegis_policy(raw, source_path=path)
            if translated != raw:
                result[path] = translated
        elif path.startswith(SESSION_D) and path.endswith('.conf'):
            translated = translate_aegis_policy(raw, source_path=path)
            if translated != raw:
                result[path] = translated
    return result
