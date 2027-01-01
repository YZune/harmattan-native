"""Offline, subtractive D-Bus projection for the locked PR1.3 filesystem."""
from xml.etree import ElementTree as ET

from core.pr13 import exclusions, upstart
from tools.host.checks import require

SYSTEM_CONF = 'etc/dbus-1/system.conf'
SYSTEM_LOCAL = 'etc/dbus-1/system-local.conf'
SESSION_CONF = 'etc/dbus-1/session.conf'
SESSION_LOCAL = 'etc/dbus-1/session-local.conf'
SYSTEM_D = 'etc/dbus-1/system.d/'
SESSION_D = 'etc/dbus-1/session.d/'
RETAIL_HELPER = '/usr/lib/dbus-1.0/dbus-daemon-launch-helper'
SYSTEM_INFO_HELPER = '/usr/bin/aegis-dbus-launch'
SYSTEM_INFO_POLICY = SYSTEM_D+'sysinfod.conf'
OHM_POLICY = SYSTEM_D+'ohm.conf'
NETWORK_MANAGER_POLICY = SYSTEM_D+'NetworkManager.conf'
RESOURCE_CLIENT = 'org.maemo.resource.client'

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

# The board's /init handoff drops to the session UID before executing
# these specific programs. A retail job without that handoff keeps its
# original owner, even if another job for the same bus was adapted.
USER_HANDOFFS = {
    'csd': '/usr/sbin/csd',
    'mce': '/sbin/mce',
    'sscd': '/usr/sbin/sscd',
    'xsession/timed': '/usr/bin/timed',
    'sensord': '/usr/sbin/sensord',
    'ohmd': '/usr/sbin/ohmd',
    'xsession/bluetoothd': '/usr/sbin/bluetoothd',
    'xsession/icd2': '/usr/sbin/icd2',
}
OWNER_JOBS = {
    'csd-base::csd-base': 'csd', 'mce::mce': 'mce',
    'ssc-daemon::ssc-daemon': 'sscd', 'timed::timed': 'xsession/timed',
}
UNIX_OWNERS = {
    SYSTEM_D+'sensorfw.conf': ('sensord', ('com.nokia.SensorService',)),
    OHM_POLICY: ('ohmd', ('org.freedesktop.ohm', 'org.maemo.resource.manager',
                          'com.nokia.NonGraphicFeedback1')),
    SYSTEM_D+'bluetooth.conf': ('xsession/bluetoothd', ('org.bluez',)),
    # libicd_network_nm.so requests this fourth name in the ICD2 process.
    # The other three names already use the original icd2.conf defaults.
    NETWORK_MANAGER_POLICY: ('xsession/icd2', ('org.freedesktop.NetworkManager',)),
}
BATTERY = SYSTEM_D+'hald-addon-bme.conf'
BME = 'com.nokia.bme'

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


# Only the retail clients with a live 6T service behind them. Keep the
# original send and receive rules together. SIM locks and settings stay closed.
RING_POLICY = SESSION_D+'aegis.telepathy-ring.conf'
RING_MANAGER = 'org.freedesktop.Telepathy.ConnectionManager.ring'
# The retail SIM1 dispatcher has 20 methods at /com/nokia/csd/sim.
# GetSIMStatus, GetIMSI and GetICCID use the daily adapter. These other
# methods enter libsim with a native transaction list or lock-state field
# beyond the adapter's callback table. Phonebook has a separate object.
UNSUPPORTED_UIM = (
    'GetServiceProviderName', 'GetHPLMN', 'GetLanguages', 'GetAuth',
    'VerifyPIN', 'PINAttemptsLeft', 'ChangePIN', 'EnablePINQuery', 'DisablePINQuery',
    'GetPINQueryState', 'VerifyPUK', 'PUKAttemptsLeft', 'GetSIMLockStatus', 'UnlockSIMLock',
    'GetMessageWaitingIndicationStatus', 'SetMessageWaitingIndicationStatus',
    'GetMMSIssuerConnectivityParameters',
)
DAILY_CELLULAR = frozenset((
    SYSTEM_D+'aegis.csd-call.conf', SYSTEM_D+'aegis.csd-gprs.conf', SYSTEM_D+'aegis.csd-csnet.conf',
    SYSTEM_D+'aegis.csd-sms.conf', SYSTEM_D+'aegis.ssc-daemon.conf',
    SESSION_D+'aegis.call-ui.conf', SESSION_D+'aegis.messaging-ui.conf', RING_POLICY,
))


def translate_aegis_policy(xml_bytes: bytes, *, source_path: str, user_jobs=frozenset(), daily=False) -> bytes:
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
            owner = 'user' if session or OWNER_JOBS.get(creds) in user_jobs else SYSTEM_OWNERS.get(creds)
            require(owner, f'unmapped system service owner in {source_path}')
        else:
            owner = 'user' if creds in (SESSION_CLIENTS if session else SYSTEM_CLIENTS) else None
            if daily and creds == 'Cellular' and source_path in DAILY_CELLULAR:
                if source_path == RING_POLICY:
                    # Mission Control requests the tel account from the running ring manager.
                    require([rule.attrib for rule in policy] == [{'send_destination': RING_MANAGER}],
                            'unexpected retail Telepathy ring grant')
                owner = 'user'
            if daily and source_path == SYSTEM_D+'aegis.mce.conf' and creds == 'mce::DeviceModeControl' and all(
                    r.get('send_member') == 'req_radio_states_change' for r in policy):
                owner = 'user'
        if owner is None:
            # No board equivalent for e.g. dataWipe or TimeBackup.
            # The original default deny remains in place.
            root.remove(policy)
        else:
            del policy.attrib['creds']
            policy.set('user', owner)
        changed = True
    return _serialize(root) if changed else xml_bytes


def _move_owners(raw, source, names, *, volume_keys=False):
    """Move the daemon's names. Keep OHM Manager restricted to root."""
    root = _parse(raw, source)
    moved = ET.Element('policy', user='user')
    pending = set(names)
    for policy in root.findall('policy'):
        original = len(policy)
        for rule in policy.findall('allow[@own]'):
            name = rule.get('own')
            if name in names:
                require(name in pending and len(rule.attrib) == 1 and policy.attrib == {'user': 'root'},
                        'unexpected Unix owner in '+source)
                if source == OHM_POLICY and name == 'org.maemo.resource.manager':
                    require(source in exclusions.DBUS_ADAPTATIONS and
                            [(r.tag, r.attrib) for r in policy] == [
                                ('allow', {'own': name}), ('allow', {'send_interface': RESOURCE_CLIENT})],
                            'unexpected retail OHM resource policy')
                pending.remove(name)
                policy.remove(rule)
                moved.append(rule)
        if original and not len(policy):
            root.remove(policy)
    require(not pending, 'missing Unix owner in '+source)
    if source == OHM_POLICY:
        # MProgressIndicator uses GLib set 0. In sysuid the two stock
        # volume plugins construct Qt ScaleButtonResource sets. The
        # libresourceqt counter starts at 1, so their IDs are 1 and 2.
        # OHM addresses a unique bus name. Pin each grant by object path.
        for number in ((0, 1, 2) if volume_keys else (0,)):
            ET.SubElement(moved, 'allow', send_type='method_call', send_interface=RESOURCE_CLIENT,
                          send_member='grant', send_path=f'/org/maemo/resource/client{number}')
    root.append(moved)
    return _serialize(root)


def _battery_policy(raw):
    """The HAL add-on forwards battery status signals from the read-only RAM endpoint."""
    root = _parse(raw, BATTERY)
    owner = root.find('policy[@user="root"]')
    default = root.find('policy[@context="default"]')
    require(len(root) == 2 and owner is not None and default is not None and
            [(r.tag, r.attrib) for r in owner] ==
            [('allow', {'own': BME}), ('allow', {'send_interface': BME+'.signal'})] and
            default.find('deny[@own="'+BME+'"]') is not None and
            default.find('deny[@send_interface="'+BME+'.signal"]') is not None,
            'unexpected retail battery policy')
    owner.set('user', 'user')
    owner[1].attrib.update(send_type='signal', send_path='/com/nokia/bme/signal')
    for key, value in (('send_destination', BME), ('send_interface', BME+'.request')):
        rule = default.find(f'allow[@{key}="{value}"]')
        require(rule is not None, 'missing retail battery request rule')
        default.remove(rule)
    return _serialize(root)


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


def build_system_conf(original_system_conf: bytes, *, system_info=False) -> bytes:
    """Retain messagebus and EXTERNAL. Interpose only for the offline SystemInfo handoff."""
    root = _configuration(original_system_conf, 'system')
    require([el.text for el in root.findall('user')] == ['messagebus'] and
            [el.text for el in root.findall('auth')] == ['EXTERNAL'] and
            [el.text for el in root.findall('listen')] == ['unix:path=/var/run/dbus/system_bus_socket'] and
            [el.text for el in root.findall('servicehelper')] == [RETAIL_HELPER],
            'unexpected retail system bus identity, helper or socket')
    if system_info:
        root.find('servicehelper').text = SYSTEM_INFO_HELPER
    # The retail syslogd job stops when /sbin/syslogd is absent. Keep diagnostics on stderr.
    for child in root.findall('syslog'):
        root.remove(child)
    return _serialize(root)


def build_system_local_conf(*, offline: bool = True, daily: bool = False, battery: bool = False, bluez: bool = False,
                            split_gprs: bool = True) -> bytes:
    """Apply offline limits after default, group, user and retail mandatory grants."""
    require(type(daily) is bool and offline is (not daily), 'expected an offline RAM session or daily desktop')
    root = ET.Element('busconfig')
    if daily and split_gprs:
        # On the N9 the same bus connection owns csd and csd.GPRS. The
        # separate RMNET provider does not inherit the csd-base grant.
        # It also checks the live ICD2 sender for every context method.
        user = ET.SubElement(root, 'policy', user='user')
        for path, members in (('/com/nokia/csd/gprs', ('Get', 'GetAll')),
                              ('/com/nokia/csd/gprs/context1', ('Set', 'GetAll'))):
            for member in members:
                ET.SubElement(user, 'allow', send_type='method_call', send_destination='com.nokia.csd.GPRS',
                              send_path=path, send_interface='org.freedesktop.DBus.Properties', send_member=member)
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
            if daily and member in ('req_radio_states_change', 'RequestRadio'):
                continue
            ET.SubElement(safety, 'deny', send_type='method_call', send_destination=service,
                          send_interface=interface, send_member=member)
    if daily:
        require(SYSTEM_LOCAL in exclusions.DAILY_ADAPTATIONS, 'missing daily UIM policy registration')
        # Match the exact object even if the caller uses a different CSD
        # bus name or omits the interface. Keep the retail signal policy.
        for member in UNSUPPORTED_UIM:
            ET.SubElement(safety, 'deny', send_type='method_call', send_path='/com/nokia/csd/sim',
                          send_member=member)
    for service in (BME, 'com.nokia.usb_moded', 'com.nokia.simlock', 'com.nokia.package_manager'):
        if service != BME or not battery:
            ET.SubElement(safety, 'deny', own=service)
        ET.SubElement(safety, 'deny', send_type='method_call', send_destination=service)
    if battery:
        # MCE's libbattery.so only requests a status broadcast. Keep the
        # blanket method denial above for every other path, interface or call.
        ET.SubElement(safety, 'allow', send_type='method_call', send_destination=BME,
                      send_path='/com/nokia/bme/request', send_interface=BME+'.request',
                      send_member='status_info_req')
    if bluez and offline:
        # The offline protocol stack has no controller. bus-check only
        # enumerates adapters, and requires an empty result at both checks.
        ET.SubElement(safety, 'deny', send_type='method_call', send_destination='org.bluez')
        ET.SubElement(safety, 'allow', send_type='method_call', send_destination='org.bluez',
                      send_path='/', send_interface='org.bluez.Manager', send_member='ListAdapters')
    if offline:
        ET.SubElement(safety, 'deny', send_type='method_call', send_destination='com.nokia.wlancond')
    return _serialize(root)


def build_session_conf(original_session_conf: bytes) -> bytes:
    """Publish the local socket expected by the supervisor and session clients."""
    root = _configuration(original_session_conf, 'session')
    listeners = root.findall('listen')
    require([el.text for el in listeners] == ['unix:tmpdir=/var/tmp'], 'unexpected retail session socket')
    listeners[0].text = 'unix:path=/tmp/bus'
    return _serialize(root)


def build_session_local_conf(*, daily=False) -> bytes:
    root = ET.Element('busconfig')
    if daily:
        return _serialize(root)
    safety = ET.SubElement(root, 'policy', context='mandatory')
    ET.SubElement(safety, 'deny', send_type='method_call', send_destination='com.nokia.Messaging',
                  send_interface='com.nokia.MessagingIf', send_member='sendSMS')
    return _serialize(root)


def project_dbus_tree(retail_files: dict[str, bytes], *, jobs: dict[str, bytes] | None = None,
                      offline: bool = True, daily: bool = False, system_info: bool = False,
                      volume_keys: bool = False, split_gprs: bool = True) -> dict[str, bytes]:
    """Generate only changed files. Keep all other policies and activation declarations."""
    require(type(daily) is bool and offline is (not daily), 'expected an offline RAM session or daily desktop')
    require(SYSTEM_CONF in retail_files and SESSION_CONF in retail_files,
            'missing retail system.conf or session.conf')
    if system_info:
        require(SYSTEM_INFO_POLICY in retail_files and SYSTEM_INFO_POLICY not in exclusions.EXCLUDED_DBUS_SYSTEM_CONFS
                and {SYSTEM_CONF, SYSTEM_INFO_POLICY} <= exclusions.DBUS_ADAPTATIONS.keys(),
                'missing SystemInfo activation policy')
    jobs = jobs or {}
    user_jobs = {job for job, program in USER_HANDOFFS.items()
                 if 'exec /init '+program in upstart.lines(jobs.get(upstart.PREFIX+job+'.conf', b'').decode())}
    if volume_keys:
        require('ohmd' in user_jobs and OHM_POLICY in retail_files and
                all('exec /init '+program in upstart.lines(jobs.get(upstart.PREFIX+'xsession/'+job+'.conf', b'').decode())
                    for job, program in (('sysuid', '/usr/bin/sysuid'), ('qmkeyd', '/usr/sbin/qmkeyd2'))),
                'volume keys require the OHM, sysuid and qmkeyd handoffs')
    battery = 'mce' in user_jobs and BATTERY in retail_files and BATTERY not in exclusions.EXCLUDED_DBUS_SYSTEM_CONFS
    bluez = 'xsession/bluetoothd' in user_jobs and SYSTEM_D+'bluetooth.conf' in retail_files
    if daily:
        require(bluez and {'mce', 'sscd', 'xsession/icd2'} <= user_jobs and
                b'exec /init /usr/sbin/wlancond' in jobs.get(upstart.WLAN_JOB, b'') and
                b'pre-start exec /init --configure-bt' in jobs[upstart.PREFIX+'xsession/bluetoothd.conf'],
                'daily RAM needs the original radio jobs and their board handoffs')
    result = {
        SYSTEM_CONF: build_system_conf(retail_files[SYSTEM_CONF], system_info=system_info),
        SYSTEM_LOCAL: build_system_local_conf(offline=offline, daily=daily, battery=battery, bluez=bluez,
                                             split_gprs=split_gprs),
        SESSION_CONF: build_session_conf(retail_files[SESSION_CONF]),
        SESSION_LOCAL: build_session_local_conf(daily=daily),
    }
    for path, raw in sorted(retail_files.items()):
        if (path.startswith((SYSTEM_D, SESSION_D)) and path.endswith('.conf') and
                path not in exclusions.EXCLUDED_DBUS_SYSTEM_CONFS):
            translated = translate_aegis_policy(raw, source_path=path, user_jobs=user_jobs, daily=daily)
            if path in UNIX_OWNERS and UNIX_OWNERS[path][0] in user_jobs:
                translated = _move_owners(translated, path, UNIX_OWNERS[path][1], volume_keys=volume_keys)
            if system_info and path == SYSTEM_INFO_POLICY:
                translated = _move_owners(translated, path, ('com.nokia.SystemInfo',))
            if battery and path == BATTERY:
                translated = _battery_policy(translated)
            if translated != raw:
                result[path] = translated
    return result
