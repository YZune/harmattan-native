"""PR1.3 system bus, separate from desktop application activation."""
import re
import stat
from xml.etree import ElementTree as ET

import connectivity
import probe_groups
import wcn739
import wcn_station
import wcn_settings
import desktop
import device_mode
import feedback
import sensors
import sysuid
import xsession
from core.pr13 import audio, local_actions as local, media_actions as media, session_services, upstart as original_jobs
from image import require, sha

SYSTEM = 'etc/dbus-1/system.conf'
SESSION = 'etc/dbus-1/session.conf'
ORIGINAL = 'etc/dbus-1/system.original'
GCONF = 'usr/share/dbus-1/system-services/org.gnome.GConf.service'
ANGLES = 'usr/share/contextkit/providers/org.maemo.mcompositor.context'
PIN = {
    ANGLES: ('/'+ANGLES, 'd0041292285875c8b214c40af75c05f01861f3dac06cfd82f73f8d62a0256531'),
    ORIGINAL: ('/'+SYSTEM, 'e461c3ac17a3e979fe8545cd22d8080f2cc206cb881802f192ee94ba43bfd202'),
    GCONF: ('/usr/share/dbus-1/services/gconf.service',
            '04c9ae6fb512ce793eba3ec47e317584aff137ffd8566f35c75e3768dcf6acaa'),
    'bin/dbus-daemon': ('/usr/bin/dbus-daemon', 'c91d27f5e2ec397719afb8aae1ee746c9a82b472be42cd6f81334d1678abf782'),
    'usr/lib/gconf2/gconfd-2': ('/usr/lib/gconf2/gconfd-2',
                               '347041a8535d369d9025eb2f3fcbae8b81cc0ffbfd8568e3c0445b7017d685c6'),
}
PULSE = 'org.pulseaudio.Server'
SYSTEM_NAMES = (('org.gnome.GConf', 'com.nokia.system_ui', desktop.INFO_BUS, sensors.SERVICE, 'com.nokia.bme')
                + device_mode.SERVICES + sysuid.SERVICES)


PHONE_NAMES = ('org.freedesktop.Telepathy.ConnectionManager.ring',
               'org.freedesktop.Telepathy.Connection.ring.tel.ring',
               'org.freedesktop.Telepathy.MissionControl5', 'org.freedesktop.Telepathy.AccountManager',
               'org.freedesktop.Telepathy.ChannelDispatcher', 'org.freedesktop.Telepathy.Client.CallUi',
               'Com.Nokia.Telephony.CallUi', 'com.nokia.CallUi.Context', 'com.nokia.call-ui')
PHONE = {
    'usr/lib/telepathy/telepathy-ring':
        '36a5a45670c1017bd2b9d1de6bad8b5bef52db2baeb90aa79d09d8a26c6baf17',
    'usr/lib/telepathy/mission-control-5':
        '1133bee914b6bc2cd56378fc84b7892ff504798035faf29bde51061dac4e4184',
    'usr/lib/mission-control-plugins.0/mcp-ring-tel-ring.so':
        'bd6dbf8e89b5dce39aafd0d69e4c174a11200a7ea0cd0b4f08118f5593a48c84',
    'usr/bin/call-ui':
        'c72a82e45533532ceca96b9b81c1400192dfe1b007319911838e9e83a94c6428',
    'usr/share/telepathy/managers/ring.manager':
        'e885f2ec975c65bff0aae4d2a4883b45ffc6299500bc3f5734b1d4e848901d8c',
    'usr/share/telepathy/clients/CallUi.client':
        'a78633c45c4bf8c48fc00e93c4d15e1fffe6c9e07a1cc588f5f9ae75c8dad913',
    'var/lib/mission-control-5/ring.default-sms-encoding.cfg':
        '0e716a5fef4e6dc1bcfff22ad52f73ca4eee3f4ea8292f4a1918daa32592889f',
    'usr/share/themes/base/meegotouch/call-ui/call-ui.conf':
        '304f463cf3acab081a3a3a8b9fbc77dc3e85c82a97fe34649bfaaa80bb7b6133',
    'usr/share/themes/base/meegotouch/call-ui/style/call-ui.css':
        'a3e896a7f7a0ffaa4919d9d1ddc0dbfee348a5ae59208bd44a4856fedd3d2369',
    'usr/share/themes/base/meegotouch/call-ui/style/carmode-call-ui.css':
        '0b3e6cf14ffac7b57821a46f089feefb382836ab1e880bf603820ca66fa32ed6',
}


LOCAL_NAMES = (local.MESSAGING,)
SMS_CLIENT = 'org.freedesktop.Telepathy.Client.Messaging'
SMS_CONTEXT = local.MESSAGING+'.Context'
SMS_NAMES = (SMS_CLIENT, *LOCAL_NAMES, SMS_CONTEXT)
SMS_SERVICE = media.BUS+SMS_CLIENT+'.service'
SMS = {
    'usr/share/telepathy/clients/Messaging.client':
        '36f9fec52f1e5f6fe549c7a9bb9ae38b57b5b49ee66b00a25c8ed3940febbaa3',
    SMS_SERVICE:
        'd28e22b1cab0dcd93f9a1dc4f138ca79a435cdec773eff2f6315c1e6ebf9bc29',
    local.MESSAGING_SERVICE: local.INPUTS[local.MESSAGING_SERVICE],
}


def local_policy(data):
    # The two names share an owner. Scope the deny to MessagingIf calls so
    # MApplicationIf, introspection, replies and signals keep their policy.
    interface, _, member = local.ACTIONS[local.MESSAGE][1].rpartition('.')
    call = f'send_destination="{local.MESSAGING}" send_type="method_call"'
    scope = f'{call} send_interface="{interface}"'
    anchor = b'    <allow send_destination="*"/>'
    require(data.count(anchor) == 1, 'unexpected session send policy')
    # The PR1.3 daemon matches an interface deny even if the call omits
    # its interface. applifed prestarts this service with lowercase ping.
    rules = (f'\n    <deny {scope}/>'
             f'\n    <allow {scope} send_path="/" send_member="{member}"/>'
             f'\n    <allow {call} send_path="/" send_member="ping"/>')
    return data.replace(anchor, anchor+rules.encode())


def select_phone(retail, *, daily=False):
    if daily:
        for path in SMS:
            retail.include('/'+path)
    for path in PHONE:
        retail.include('/'+path, executable=path.startswith(('usr/lib/', 'usr/bin/')))


def select(retail):
    # The firmware also ships the same GConf entry without User=root.
    for name in (ORIGINAL, GCONF, ANGLES):
        retail.include(PIN[name][0], name)


def system_bus(original, *, haptics=False, probe=None, wcn_driver=False, station=False, settings=False, mobile=False, phone=False, cell=False, hal=False, networks=False, bluetooth=False, setup=None, managed=False, radio_settings=False, sound=False, startup_signals=True):
    """Keep the original system transport, limits and default-deny policy.
    No Aegis, privileged service helper or unrelated system.d services here."""
    require(not settings or station, 'WLAN settings require a real station')
    require(not radio_settings or (managed and mobile and phone and networks and bluetooth and
                                   cell and hal and setup == 'configured'),
            'local radio controls require the daily network group')
    require(sha(original) == PIN[ORIGINAL][1], 'changed system bus configuration')
    bus = ET.fromstring(original)
    for child in list(bus):
        if child.tag not in ('type', 'listen', 'auth', 'limit', 'policy'):
            bus.remove(child)
    ET.SubElement(bus, 'servicedir').text = '/usr/share/dbus-1/system-services'
    policy = bus.find('policy')
    policy.find('allow[@user="*"]').set('user', 'user')
    ET.SubElement(policy, 'allow', user='pulse')
    pulse = ET.SubElement(bus, 'policy', user='pulse')
    ET.SubElement(pulse, 'deny', own='*')
    ET.SubElement(pulse, 'allow', own=PULSE)
    ET.SubElement(pulse, 'deny', send_type='method_call')
    ET.SubElement(pulse, 'allow', send_destination='org.freedesktop.DBus')
    for name in SYSTEM_NAMES + (tuple(feedback.ROUTES) if haptics else ()):
        ET.SubElement(policy, 'allow', own=name)
        if name != 'com.nokia.time':
            ET.SubElement(policy, 'allow', send_destination=name)
    if sound:
        require(hal, 'Tonegend requires the HAL jobs')
        ET.SubElement(policy, 'allow', own=audio.TONES)
        if haptics:
            for member in ('StartEventTone', 'StopTone'):
                ET.SubElement(policy, 'allow', send_type='method_call', send_destination=audio.TONES,
                              send_path='/com/Nokia/Telephony/Tones', send_member=member)
    if cell:
        require(not (station or wcn_driver or mobile or phone) or (hal and (not networks or (mobile and bluetooth and setup == 'configured')) and probe is None and
                ((station and settings and wcn_driver and not (mobile or phone)) or
                 (mobile and phone and not (station or wcn_driver)))), 'Cell UI needs the retail HAL')
        # Ownership only. No system method permissions, remote lock or wipe.
        for name in ('com.nokia.cellui.pin', 'com.nokia.cellular_ui', 'com.nokia.oma_cp_ui', 'com.nokia.devicelock'):
            ET.SubElement(policy, 'allow', own=name)
    # Directed callbacks address the client's unique connection name.
    for interface in ('org.gnome.GConf.Client', 'org.gnome.GConf.Server', 'org.gnome.GConf.Database',
                      'org.maemo.resource.client', 'org.maemo.contextkit.Property'):
        ET.SubElement(policy, 'allow', send_interface=interface)
    if haptics:
        ET.SubElement(policy, 'allow', send_interface=feedback.SERVICE, send_member='Status',
                      send_path='/com/nokia/NonGraphicFeedback1')
    if station:
        require(wcn_driver and probe is None, 'a station needs a real, paired WLAN driver')
        wcn_station.policy(policy)
        if settings:
            wcn_settings.policy(policy)
    elif wcn_driver:
        require(probe is None, 'the real WLAN listener cannot run in replay')
        ET.SubElement(policy, 'allow', own='com.nokia.wlancond')
        ET.SubElement(policy, 'deny', send_type='method_call', send_destination='com.nokia.wlancond')
        ET.SubElement(policy, 'deny', send_type='method_call', send_interface='com.nokia.wlancond.request')
    if networks:
        require(hal and probe not in probe_groups.OFFLINE_ICD, 'unexpected parallel network launch')
        ET.SubElement(policy, 'allow', own='org.bluez')
        ET.SubElement(policy, 'allow', send_type='method_call', send_path='/',
                      send_interface='org.bluez.Manager', send_member='ListAdapters')
        if bluetooth:
            ET.SubElement(policy, 'allow', send_type='method_call', send_destination='org.bluez',
                          send_interface='org.bluez.Adapter', send_member='GetProperties')
    if radio_settings:
        # The stock Bluetooth widget looks up the adapter before using MCE.
        ET.SubElement(policy, 'allow', send_type='method_call', send_destination='org.bluez',
                      send_path='/', send_interface='org.bluez.Manager', send_member='DefaultAdapter')
        # Cellular::SystemControl::setPower uses SSC. The retail daemon
        # requests bit 2 through the same MCE filter as the other switches.
        ET.SubElement(policy, 'allow', send_type='method_call', send_destination='com.nokia.SSC.Modem',
                      send_path='/com/nokia/ssc/modem', send_interface='com.nokia.SSC.Modem',
                      send_member='RequestRadio')
    if setup:
        require(networks, 'dialogs require the original network group')
        if not mobile:
            ET.SubElement(policy, 'allow', own='com.nokia.icd_ui')
    if (networks and not mobile) or probe in probe_groups.OFFLINE_ICD:
        connectivity.policy(policy, probe)
    device_mode.restrict_bus(policy)
    if hal:
        require(cell, 'CSD requires Cell UI')
        if not station:
            ET.SubElement(policy, 'deny', send_type='method_call', send_interface='com.nokia.mce.request',
                          send_member='req_radio_states_change')
        for name in ('com.nokia.csd', 'com.nokia.csd.SIM', 'com.nokia.csd.CSNet', 'com.nokia.csd.ContextProvider',
                     'com.nokia.SSC.Modem', 'com.nokia.phone.SSC'):
            ET.SubElement(policy, 'allow', own=name)
        for name, path, interface, method in (
                ('com.nokia.csd.SIM', '/com/nokia/csd/sim', 'com.nokia.csd.SIM', 'GetSIMStatus'),
                ('com.nokia.csd.CSNet', '/com/nokia/csd/csnet', 'org.freedesktop.DBus.Properties', 'GetAll'),
                ('com.nokia.csd.CSNet', '/com/nokia/csd/csnet', 'org.freedesktop.DBus.Properties', 'Get'),
                ('com.nokia.SSC.Modem', '/com/nokia/ssc/modem', 'com.nokia.SSC.Modem', 'GetProperties')):
            ET.SubElement(policy, 'allow', send_type='method_call', send_destination=name,
                          send_path=path, send_interface=interface, send_member=method)
    if hal and mobile and managed:
        # SSC asks the stock Cell UI to display the PIN prompt. No code,
        # retry or SIM write method is authorized by this projection.
        ET.SubElement(policy, 'allow', send_type='method_call', send_destination='com.nokia.cellui.pin',
                      send_path='/com/nokia/cellui/pin', send_interface='com.nokia.cellui.pin.PinCodeQuery',
                      send_member='LaunchPinQuery')
    if hal and mobile:
        # CSD already supplies SIM and CSNet. Only the packet bearer needs
        # a new name. Keep card and network reads on the retail interfaces.
        ET.SubElement(policy, 'allow', own='com.nokia.csd.GPRS')
    elif probe == 'cellular' or mobile or phone:
        connectivity.cellular_policy(policy)
    if phone:
        require(not wcn_driver and probe is None, 'phone requires a paired RAM image')
        for service in ('com.nokia.csd.Call', 'com.nokia.SSC.Modem', 'com.nokia.CallUi.Context'):
            ET.SubElement(policy, 'allow', own=service)
        for service, iface, members in (
                ('com.nokia.csd.Call', 'com.nokia.csd.Call', ('GetCallInfoAll', 'GetEmergencyNumbers', 'CreateWith')),
                ('com.nokia.csd.Call', 'com.nokia.csd.Call.Instance', ('Answer', 'Release')),
                ('com.nokia.csd.SIM', 'com.nokia.csd.SIM.Identity', ('GetICCID', 'GetIMSI')),
                ('com.nokia.SSC.Modem', 'com.nokia.SSC.Modem', ('GetProperties',))):
            for member in members:
                ET.SubElement(policy, 'allow', send_destination=service, send_interface=iface, send_member=member)
    if mobile and phone:
        for name in ('com.nokia.csd.SMS', 'com.nokia.SMS.Ring'):
            ET.SubElement(policy, 'allow', own=name)
        for name, path, interface, methods in (
                ('com.nokia.csd.SMS', '/com/nokia/csd/sms', 'com.nokia.csd.SMS',
                 ('RefreshIncoming', 'Send', 'Remove')),
                ('com.nokia.SMS.Ring', '/com/nokia/sms/ring', 'com.nokia.ShortMessageHandler',
                 ('OutgoingStatus', 'IncomingTpdu'))):
            for method in methods:
                ET.SubElement(policy, 'allow', send_destination=name, send_interface=interface,
                              send_path=path, send_member=method)
    if mobile:
        require(not wcn_driver and probe is None, 'mobile requires its own RAM stage')
        for name in (*connectivity.SERVICES, 'com.nokia.icd_ui', *(('com.nokia.eap', 'com.nokia.wlancond') if phone else ())):
            ET.SubElement(policy, 'allow', own=name)
            ET.SubElement(policy, 'allow', send_destination=name)
        ET.SubElement(policy, 'allow', send_destination='com.nokia.csd.SIM',
                      send_interface='com.nokia.csd.SIM.Identity', send_member='GetIMSI')
        for iface in ('com.nokia.csd.GPRS', 'com.nokia.csd.GPRS.Context', 'org.freedesktop.DBus.Properties'):
            ET.SubElement(policy, 'allow', send_destination='com.nokia.csd.GPRS', send_interface=iface)
        ET.SubElement(policy, 'allow', send_type='method_call', send_destination='com.nokia.mce',
                      send_path='/com/nokia/mce/request', send_interface='com.nokia.mce.request',
                      send_member='req_radio_states_change')
    if setup:
        # Only the projected jobs publish on this interface. Do not inherit
        # session services' name or method grants for the root publishers.
        require(networks, 'startup signals require the network startup chain')
        if startup_signals:
            ET.SubElement(policy, 'deny', send_type='signal', send_interface='com.nokia.startup.signal')
        ET.SubElement(policy, 'allow', user='root')
        startup = ET.SubElement(bus, 'policy', user='root')
        ET.SubElement(startup, 'deny', own='*')
        for kind in ('method_call', 'method_return', 'error', 'signal'):
            ET.SubElement(startup, 'deny', send_type=kind)
        ET.SubElement(startup, 'deny', receive_type='method_call')
        ET.SubElement(startup, 'deny', receive_type='signal')
        ET.SubElement(startup, 'allow', send_type='method_call', send_destination='org.freedesktop.DBus',
                      send_interface='org.freedesktop.DBus', send_member='Hello')
        members = original_jobs.STARTUP_SIGNALS if startup_signals else ('desktop_visible', 'base_boot_done', 'init_done')
        for member in members:
            ET.SubElement(startup, 'allow', send_type='signal', send_path='/com/nokia/startup/signal',
                          send_interface='com.nokia.startup.signal', send_member=member)
    ET.indent(bus, space='  ')
    return ET.tostring(bus) + b'\n'


def install(tree, *, haptics=False, probe=None, wcn_driver=False, station=False, settings=False, mobile=False, phone=False, cell=False, hal=False, networks=False, bluetooth=False, setup=None):
    tree.file(SYSTEM, system_bus(tree.resolve(ORIGINAL), haptics=haptics, probe=probe, wcn_driver=wcn_driver,
                                 station=station, settings=settings, mobile=mobile, phone=phone, cell=cell, hal=hal, networks=networks, bluetooth=bluetooth, setup=setup,
                                 managed=mobile and phone and networks, radio_settings=mobile and bluetooth, sound=hal))
    tree.directory('var/run/dbus')


def verify(tree, meta):
    import upstart
    cell = meta.get('upstart') in upstart.CELL_MODES
    hal = meta.get('upstart') in upstart.HAL_MODES
    networks = upstart.bluetooth_jobs(meta)
    bluetooth = upstart.controller(meta)
    haptics = feedback.enabled(meta)
    probe = meta.get('probe')
    wcn_driver = (meta.get('hardware') or {}).get('wcn739') in wcn739.DRIVERS
    station = (meta.get('hardware') or {}).get('wcn739') == 'station'
    mobile = (meta.get('hardware') or {}).get('wcn739') in ('mobile', 'daily')
    phone = (meta.get('hardware') or {}).get('wcn739') in wcn739.HANDSET
    for entry in ('bin/telephony', 'usr/lib/libfajita-call-mc.so', 'usr/lib/libfajita-call-peer.so'):
        require((entry in tree.rows) == phone, 'wrong call adapter '+entry)
    require(('usr/lib/libfajita-call-pixmap.so' in tree.rows) ==
            ((meta.get('hardware') or {}).get('wcn739') in ('incoming', 'daily')), 'wrong CallUi raster adapter')
    verify_messaging(tree, meta, daily=mobile and phone)
    if phone:
        for path, pin in PHONE.items():
            require(meta['sources'].get(path) == dict(source='/'+path, sha256=pin) and
                    sha(tree.resolve(path)) == pin, 'wrong original phone input '+path)
    connectivity.verify(tree, meta)
    wcn_station.verify(tree, meta, station, dbus_send=cell, offline=hal and not (station or mobile))
    settings = (meta.get('hardware') or {}).get('wcn_settings', False)
    wcn_settings.verify(tree, meta, settings)
    if settings:
        import wcn_ui
        wcn_ui.verify_icons(tree, meta)
    for name, (path, digest) in PIN.items():
        require(meta['sources'].get(name) == dict(source=path, sha256=digest) and
                sha(tree.resolve(name)) == digest, 'changed PR1.3 bus input '+name)
    from core.pr13 import upstart as original
    # No privileged launch helper. The stock wrapper runs with the
    # system bus's existing user credentials and published session address.
    activation = {GCONF, desktop.INFO_SERVICE}
    if original.WLAN_JOB in tree.rows:
        activation.add(original.EAP_SERVICE)
    require(tree.resolve(SYSTEM) == system_bus(tree.resolve(ORIGINAL), haptics=haptics, probe=probe, wcn_driver=wcn_driver,
                                               station=station, settings=settings, mobile=mobile, phone=phone, cell=cell, hal=hal, networks=networks, bluetooth=bluetooth, setup=meta.get("pr13_setup"),
                                               managed=original.WLAN_JOB in tree.rows, sound=upstart.supervised_audio(meta),
                                               startup_signals=upstart.signal_inputs(tree, meta),
                                               radio_settings=wcn_station.independent_radios(tree, meta)) and
            'etc/bus.conf' not in tree.rows and 'usr/share/dbus-1/services/gconf.service' not in tree.rows and
            {p for p in tree.rows if p.startswith('usr/share/dbus-1/system-services/')} ==
            activation, 'unexpected system bus or activation policy')
    observer = tree.rows.get('bin/bus-check')
    init = tree.resolve('init')
    require(observer and stat.S_ISREG(observer.mode) and observer.mode & 0o111 and
            all(token in init for token in (b'/bin/bus-check', b'/var/run/dbus/system_bus_socket',
                                             b'--system', b'--session', b'--nofork')) and
            all(name.encode() in observer.data for services in ROUTES.values() for name in services) and
            all((name.encode() in observer.data) == haptics for name in feedback.ROUTES),
            'missing dual bus startup or observer')
    activated = upstart.session_activation(meta)
    require(all((token in init) == activated for token in (b'SESSION_STARTER ', b'TRACKER_STOP ')) and
            (b'SESSION_ACTIVATION ' in observer.data) == activated and
            (b'SESSION_RESOLVE ' in observer.data) == (activated and bool(meta.get('desktop_check'))),
            'wrong session activation observers')
    if activated:
        verify_session_services(tree, meta)


def verify_activations(tree, expected, field='Name'):
    declarations = [path for path in tree.rows if path.startswith(media.BUS) and path.endswith('.service')]
    for name, service in expected.items():
        rule = re.compile(rb'(?m)^[ \t]*'+field.encode()+rb'[ \t]*=[ \t]*'+re.escape(name.encode())+rb'[ \t\r]*$')
        matches = [path for path in declarations if rule.search(tree.resolve(path))]
        require(matches == ([service] if service else []), 'ambiguous session activation '+name)


def verify_messaging(tree, meta, *, daily):
    packed = meta.get('pr13_local_actions') is True
    sources = meta.get('sources', {})
    for path, pin in SMS.items():
        enabled = daily or (packed and path == local.MESSAGING_SERVICE)
        require((path in tree.rows) == enabled, 'wrong Messaging activation '+path)
        if packed:
            require((path in sources) == enabled and (not enabled or tree.rows[path].mode == 0o100644),
                    'wrong Messaging source or mode '+path)
        if enabled:
            require(sources.get(path) == dict(source='/'+path, sha256=pin) and
                    sha(tree.resolve(path)) == pin, 'changed original Messaging input '+path)
    if packed:
        names = {name: service for name, (_, service) in local.SERVICES.items()}
        names.update({name: media.BUS+name+'.service' for name in local.APP_NAMES.values()})
        names.update({SMS_CLIENT: SMS_SERVICE if daily else None, SMS_CONTEXT: None})
        verify_activations(tree, names)
        verify_activations(tree, {method.rpartition('.')[0]: names[name]
                                  for name, method, _, _ in local.ACTIONS.values()}, 'Interface')


def verify_session_services(tree, meta):
    init = tree.resolve('init')
    require(not any(token in init for token in (b'/tmp/mapper.log', b'/tmp/store.log', b'PR1.3 service mapper')),
            'manual session launcher remains')
    for path, digest in session_services.INPUTS.items():
        require(tree.rows[path].mode == (0o100644 if path.endswith('.service') else 0o100755) and
                meta['sources'].get(path) == dict(source='/'+path, sha256=digest) and
                sha(tree.resolve(path)) == digest, 'changed PR1.3 session input '+path)
    verify_activations(tree, {name: service for name, (service, _) in session_services.SERVICES.items()})
    for _, program in session_services.SERVICES.values():
        require(('/'+program+'\0').encode() in init, 'missing session process observer '+program)


# Compare the owner reported by each bus to the process and module
# independently observed by PID 1. One sysuid participates in both buses.
ROUTES = {
    'system': {
        'org.gnome.GConf': 'GConf', 'com.nokia.dsme': 'StateBus', 'com.nokia.mce': 'Display',
        sensors.SERVICE: 'SensorService', 'com.nokia.bme': 'BatteryAddon', PULSE: 'SoundServer',
        'com.nokia.time': 'TimeService', 'com.nokia.system_ui': 'ScreenLock',
        'org.freedesktop.ohm': 'Policy', 'org.maemo.resource.manager': 'Policy',
        'com.nokia.policy.pcfd': 'PolicyContext',
    },
    'session': {
        'com.nokia.MServiceFw': 'Mapper', 'org.freedesktop.Tracker1': 'TrackerStore',
        'org.freedesktop.Tracker1.Miner.Files': 'FileMiner',
        'org.freedesktop.Tracker1.Miner.Files.Index': 'FileMiner',
        'org.freedesktop.Tracker1.Miner.Applications': 'FileMiner',
        'org.freedesktop.Tracker1.Miner.Userguides': 'FileMiner',
        'com.nokia.systemui.ScreenLock': 'ScreenLock',
        'org.maemo.mcompositor.context': 'Compositor',
        **xsession.ROUTES,
    },
}
PROCESSES = {
    'BatteryAddon': ('usr/lib/hal/hald-addon-bme', 'libhal.so.1'),
    'SoundServer': ('usr/bin/pulseaudio', 'libpulsecore-0.9.19.so'),
    'SensorService': sensors.CLIENTS['SensorService'],
    'SystemBus': ('bin/dbus-daemon', 'libexpat.so'),
    'SessionBus': ('bin/dbus-daemon', 'libexpat.so'),
    'GConf': ('usr/lib/gconf2/gconfd-2', 'libgconf-2.so'),
    'Mapper': (session_services.MAPPER, 'libQtDBus.so'),
    'TrackerStore': (desktop.STORE, 'libtracker-data.so'),
    'FileMiner': (desktop.MINER, 'libtracker-miner-0.10.so'),
    **xsession.PROCESSES,
}


def check_activation(text, desktop_replay, *, overlay=False):
    """The miner needs the store. Mapper can remain dormant until a real lookup."""
    rows = re.findall(r'^SESSION_ACTIVATION (.*)$', text, re.M)
    order = ['[OK] PR1.3 services rc=0', '[OK] Activation cold rc=0']
    phases = {}
    for phase in ('cold', 'ready', 'final'):
        if phase == 'ready':
            order += ['PANEL_INPUT setup=1', 'UP end=session', '[OK] PR1.3 bus owners rc=0']
        elif phase == 'final':
            if desktop_replay:
                # A failed Desktop can still reach Activation final. Only
                # the late /run/ui-inspect step runs these Tracker queries.
                pictures = ['[OK] PR1.3 pictures rc=0', '[OK] PR1.3 photo metadata rc=0']
                if overlay:
                    require(re.findall(r'^\[\w+\] PR1\.3 (?:pictures|photo metadata) .*$', text, re.M) == pictures,
                            'missing or invalid Desktop photo queries before final activation')
                order += pictures
            order += ['[OK] Activation final rc=0']
        phases[phase] = {}
        for name in session_services.SERVICES:
            row = rows.pop(0) if rows else ''
            match = re.fullmatch(phase+' '+re.escape(name)+r' pid=(0|[1-9]\d*) available=1 other=0', row)
            require(match and int(match[1]) != 1, 'invalid session activation '+phase+' '+name)
            phases[phase][ROUTES['session'][name]] = int(match[1])
            order.append('SESSION_ACTIVATION '+row)
    require(not rows and not any(phases['cold'].values()) and phases['ready']['TrackerStore'] > 1 and
            all(not pid or phases['final'][role] == pid for role, pid in phases['ready'].items()),
            'prestarted, absent or replaced session owner')
    mapper = phases['final']['Mapper']
    lookups = [f'com.nokia.maemo.meegotouch.{service} pid={mapper}' for service in ('Contacts', 'ContentSearch')]
    require((not desktop_replay or mapper > 1) and re.findall(r'^SESSION_RESOLVE (.*)$', text, re.M) ==
            (lookups if desktop_replay else []), 'wrong mapper lookup or service reuse')
    if desktop_replay:
        order[-2:-2] = ['SESSION_RESOLVE '+lookup for lookup in lookups]
    # The retail overlay has no job writing /run/tracker-result. A zero
    # records the absence of the legacy "ok" receipt. Only the pinned
    # descriptor below witnesses TrackerStore exiting, without an exit code.
    result = 'result=0' if overlay else 'result=1'
    require(re.findall(r'^TRACKER_STOP (.*)$', text, re.M) == ['waiting=1', result],
            'unexpected overlay Tracker receipt' if overlay else 'missing or premature Tracker stop')
    if overlay:
        require(re.findall(r'^SESSION cleared=(.*)$', text, re.M) == ['1'] and
                not re.search(r'^UP shutdown=', text, re.M), 'uncleared overlay session')
    order += ['TRACKER_STOP waiting=1', 'UP init=final ', 'UP end=stopped', 'SESSION cleared=1',
              'TRACKER_STOP '+result, 'VIEWER_EXIT=finished']
    positions = [text.find('\n'+line) for line in order]
    require(positions[0] >= 0 and all(a < b for a, b in zip(positions, positions[1:])),
            'wrong session activation order')
    info = dict(resolved=desktop_replay, tracker_stop='unverified' if overlay else 'ok')
    starters, exits = [], []
    for role, pid in phases['final'].items():
        if pid:
            start = f'{role} pid={pid} session=1 pinned=1'
            end = f'{role} exited=1'
            starters.append(start)
            exits.append(end)
            pinned = text.find('\nSESSION_STARTER '+start)
            if overlay:
                require(text.index('TRACKER_STOP waiting=1') < text.find('\nPROCESS '+role+' ') <
                        text.find('\nOWNER '+role+' ') < pinned, 'wrong overlay activation observation '+role)
            require(text.index('TRACKER_STOP waiting=1') < pinned < text.index('UP init=final ') and
                    text.index('SESSION cleared=1') < text.find('\nSESSION_EXIT '+end) <
                    text.index('TRACKER_STOP '+result), 'wrong session process lifetime '+role)
        else:
            require(not re.search(r'^(?:OWNER|PROCESS) '+role+r' ', text, re.M), 'unowned service '+role)
        info[role] = dict(pid=pid, state='active' if pid else 'idle', ready=bool(phases['ready'][role]),
                          exited=bool(pid))
    require(sorted(re.findall(r'^SESSION_STARTER (.*)$', text, re.M)) == sorted(starters) and
            re.findall(r'^SESSION_EXIT (.*)$', text, re.M) == exits, 'wrong activation source or surviving process')
    return info


def check_runtime(text, *, haptics=False, fresh=False, sound=False, activation=False, desktop_replay=False,
                  overlay=False):
    """Also require negative lookups on the opposite bus. An aliased
    connection or service started on both sides cannot satisfy this."""
    import upstart
    labels = ('Activation cold', 'Activation final') if activation else ('PR1.3 service mapper',)
    for label in ('PR1.3 system bus', 'PR1.3 qdbus ListNames', 'PR1.3 services', *labels, 'PR1.3 bus owners'):
        require(re.findall(r'^\[\w+\] '+re.escape(label)+r'.*$', text, re.M) == ['[OK] '+label+' rc=0'],
                'missing bus check '+label)
    require(re.findall(r'^BUSES (.*)$', text, re.M) == ['distinct=1'] and
            not re.search(r'^EXIT (?:SystemBus|SessionBus|gconf|mapper|sensord|battery-hal|hald-addon-bme|tracker-store|tracker-miner-fs)=', text, re.M),
            'missing or stopped message bus service')
    expected_routes = ROUTES | {'system': ROUTES['system'] | feedback.ROUTES} if haptics else ROUTES
    if sound:
        expected_routes = expected_routes | {'system': expected_routes['system'] | {audio.TONES: 'ToneGenerator'}}
    if fresh:
        expected_routes = expected_routes | {'session': {n: r for n, r in ROUTES['session'].items()
                                                        if r != 'FeedEngine'}}
        require(not re.search(r'^(?:OWNER|PROCESS) FeedEngine ', text, re.M), 'premature FeedEngine')
    roles = set(PROCESSES).union(*(rows.values() for rows in expected_routes.values()))
    if fresh:
        roles.remove('FeedEngine')
    if activation:
        require('PR1.3 service mapper' not in text, 'unexpected manual session launch')
        info = check_activation(text, desktop_replay, overlay=overlay)
        expected_routes = expected_routes | {'session': {n: r for n, r in expected_routes['session'].items()
                                                          if n not in session_services.SERVICES}}
        if not info['Mapper']['pid']:
            roles.remove('Mapper')
    else:
        require(not re.search(r'^(?:SESSION_(?:ACTIVATION|STARTER|RESOLVE|EXIT)|TRACKER_STOP|\[\w+\] Activation) ',
                              text, re.M), 'unexpected session activation evidence')
    pids = {}
    for role in roles:
        owners = re.findall(r'^OWNER '+role+r' (.*)$', text, re.M)
        uid = gid = 1002 if role == 'SoundServer' else 1000
        if overlay and role == 'SystemBus':
            uid, gid = upstart.MESSAGEBUS
        m = len(owners) == 1 and re.fullmatch(rf'pid=([1-9]\d*) uid={uid} gid={gid}', owners[0])
        require(m and int(m[1]) > 1 and m[1] not in pids.values(), 'wrong service owner '+role)
        pids[role] = m[1]
        if role in PROCESSES:
            path, module = PROCESSES[role]
            gui = int(role in ('FileMiner', 'ContactsDaemon', 'History', 'Clipboard', 'FeedEngine'))
            program = upstart.OVERLAY_EARLY.get(role, '/'+path) if overlay else '/'+path
            expected = f'{program} pid={m[1]} QtGui={gui} {module}=1 emulation=0'
            require(re.findall(r'^PROCESS '+role+r' (.*)$', text, re.M) == [expected],
                    'missing original process '+role)
    upstart.check_bus_sockets(text, overlay, pids['SystemBus'], pids['SessionBus'])
    for label, (role, module) in xsession.MODULES.items():
        path = (PROCESSES | sysuid.CLIENTS)[role][0]
        expected = f'/{path} pid={pids[role]} QtGui={int(role != "Policy")} {module}=1 emulation=0'
        require(re.findall(r'^PROCESS '+label+r' (.*)$', text, re.M) == [expected] and
                re.findall(r'^OWNER '+label+r' (.*)$', text, re.M) == [f'pid={pids[role]} uid=1000 gid=1000'],
                'wrong session module owner '+label)
    expected = [f'{side} {service} pid={pids[role]} other=0' for side, routes in expected_routes.items()
                for service, role in routes.items()]
    require(sorted(re.findall(r'^BUS (.*)$', text, re.M)) == sorted(expected), 'wrong D-Bus service placement')
    counts = {side: len(routes) for side, routes in expected_routes.items()}
    if activation:
        for name in session_services.SERVICES:
            role = ROUTES['session'][name]
            require(int(pids.get(role, 0)) == info[role]['pid'], 'wrong session owner '+name)
            counts['session'] += int(role in pids)
        counts['activation'] = info
    return counts
