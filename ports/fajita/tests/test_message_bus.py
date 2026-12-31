"""The two original PR1.3 buses and their unprivileged service owners."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build
import feedback
import image
import message_bus as bus


class MessageBus(unittest.TestCase):
    def test_retail_system_transport_and_policy(self):
        original = b'''<busconfig>
          <type>system</type><user>messagebus</user><servicehelper>/example/helper</servicehelper>
          <pidfile>/var/run/dbus/pid</pidfile><standard_system_servicedirs/>
          <auth>EXTERNAL</auth><listen>unix:path=/var/run/dbus/system_bus_socket</listen>
          <policy context="default"><allow user="*"/><deny own="*"/><deny send_type="method_call"/>
          <allow send_destination="org.freedesktop.DBus"/></policy>
          <includedir>system.d</includedir><include>system-local.conf</include>
        </busconfig>'''
        with patch.dict(bus.PIN, {bus.ORIGINAL: ('/reference', image.sha(original))}):
            system = ET.fromstring(bus.system_bus(original))
            enabled = ET.fromstring(bus.system_bus(original, haptics=True)).find('policy')
            tones = 'com.Nokia.Telephony.Tones'
            with self.assertRaises(ValueError):
                bus.system_bus(original, sound=True)
            for haptics in (False, True):
                policy = ET.fromstring(bus.system_bus(original, cell=True, hal=True, sound=True,
                                                      haptics=haptics)).find('policy')
                self.assertEqual(len(policy.findall(f'allow[@own="{tones}"]')), 1)
                calls = [rule.attrib for rule in policy.findall(f'allow[@send_destination="{tones}"]')]
                self.assertEqual(calls, [dict(send_destination=tones, send_path='/com/Nokia/Telephony/Tones',
                                              send_type='method_call', send_member=member)
                                         for member in ('StartEventTone', 'StopTone')] if haptics else [])
            cellular = ET.fromstring(bus.system_bus(original, probe='cellular')).find('policy')
            mobile = ET.fromstring(bus.system_bus(original, mobile=True)).find('policy')
            phone = ET.fromstring(bus.system_bus(original, phone=True)).find('policy')
            daily = ET.fromstring(bus.system_bus(original, mobile=True, phone=True)).find('policy')
            unified = dict(mobile=True, phone=True, networks=True, bluetooth=True, setup='configured')
            for change in (dict(bluetooth=False), dict(setup='fresh'), dict(phone=False)):
                with self.assertRaises(ValueError):
                    bus.system_bus(original, cell=True, hal=True, **(unified | change))
            for hw in (dict(station=True, settings=True, wcn_driver=True), dict(mobile=True, phone=True), unified):
                policy = ET.fromstring(bus.system_bus(original, cell=True, hal=True, **hw)).find('policy')
                owners = [p.get('own') for p in policy.findall('allow')]
                for owner in ('com.nokia.csd.SIM', 'com.nokia.csd.CSNet', 'com.nokia.icd2', 'com.nokia.wlancond'):
                    self.assertEqual(owners.count(owner), 1)
                self.assertEqual('com.nokia.csd.GPRS' in owners, 'mobile' in hw)
                self.assertEqual(owners.count('org.bluez'), int(hw is unified))
                if hw is unified:
                    self.assertEqual(owners.count('com.nokia.icd_ui'), 1)
                self.assertFalse(policy.findall('allow[@send_member="DefaultAdapter"]'))
                self.assertFalse(policy.findall('allow[@send_member="RequestRadio"]'))
                # D-Bus uses the last applicable rule. Only the paired
                # MCE method may override the general radio restriction.
                routes = policy.findall('*[@send_member="req_radio_states_change"]')
                self.assertEqual([r.tag for r in routes], ['deny', 'allow'])
                self.assertEqual(routes[-1].get('send_destination'), 'com.nokia.mce')
                self.assertEqual(routes[-1].get('send_path'), '/com/nokia/mce/request')
                self.assertEqual(routes[-1].get('send_interface'), 'com.nokia.mce.request')
                with self.assertRaises(ValueError):
                    bus.system_bus(original, cell=True, hal=False, **hw)
            with self.assertRaisesRegex(ValueError, 'daily network group'):
                bus.system_bus(original, cell=True, hal=True, radio_settings=True, **unified)
            settings = ET.fromstring(bus.system_bus(original, cell=True, hal=True, managed=True,
                                                    radio_settings=True, **unified)).find('policy')
            lookup = settings.findall('allow[@send_member="DefaultAdapter"]')
            self.assertEqual([dict(r.attrib) for r in lookup], [
                dict(send_type='method_call', send_destination='org.bluez', send_path='/',
                     send_interface='org.bluez.Manager', send_member='DefaultAdapter')])
            self.assertFalse(settings.findall('allow[@send_interface="org.bluez.Adapter"][@send_member="SetProperty"]'))
            modem = settings.findall('allow[@send_destination="com.nokia.SSC.Modem"]')
            self.assertEqual([dict(r.attrib) for r in modem if r.get('send_member') != 'GetProperties'], [
                dict(send_type='method_call', send_destination='com.nokia.SSC.Modem',
                     send_path='/com/nokia/ssc/modem', send_interface='com.nokia.SSC.Modem',
                     send_member='RequestRadio')])
            for policy in (phone, mobile, cellular):
                self.assertNotIn(b'com.nokia.csd.SMS', ET.tostring(policy))
                self.assertNotIn(b'com.nokia.SMS.Ring', ET.tostring(policy))
            for service, path, iface, members in (
                    ('com.nokia.csd.SMS', '/com/nokia/csd/sms', 'com.nokia.csd.SMS',
                     {'RefreshIncoming', 'Send', 'Remove'}),
                    ('com.nokia.SMS.Ring', '/com/nokia/sms/ring', 'com.nokia.ShortMessageHandler',
                     {'OutgoingStatus', 'IncomingTpdu'})):
                self.assertIsNotNone(daily.find(f'allow[@own="{service}"]'))
                routes = daily.findall(f'allow[@send_destination="{service}"]')
                self.assertEqual({(item.get('send_path'), item.get('send_interface'), item.get('send_member'))
                                  for item in routes}, {(path, iface, member) for member in members})
            for name in bus.SMS_NAMES:
                for settings, handset in ((False, False), (False, True), (True, False), (True, True)):
                    config = build.session_bus(True, True, extended=True, phone=handset, settings=settings)
                    self.assertEqual(f'own="{name}"'.encode() in config, settings and handset)
            names = {rule.get('own') for rule in mobile.findall('allow')}
            self.assertTrue({'com.nokia.icd', 'com.nokia.icd2', 'com.nokia.csd.GPRS'} <= names)
            self.assertFalse({'com.nokia.wlancond', 'com.nokia.eap'} & names)
            radio = mobile.find('allow[@send_member="req_radio_states_change"]')
            self.assertEqual(radio.get('send_destination'), 'com.nokia.mce')
            self.assertEqual(radio.get('send_path'), '/com/nokia/mce/request')
            self.assertIsNone(cellular.find('allow[@send_member="GetIMSI"]'))
            self.assertRaises(ValueError, bus.system_bus, original, mobile=True, probe='cellular')
            self.assertRaises(ValueError, bus.system_bus, original, mobile=True, wcn_driver=True)
            for probe in (None, 'connectivity', 'wlancond', 'lock', 'phone'):
                ordinary = ET.fromstring(bus.system_bus(original, probe=probe)).find('policy')
                self.assertFalse([a for a in ordinary.findall('allow')
                                  if any('com.nokia.csd.' in value for value in a.attrib.values())])
                self.assertIsNotNone(ordinary.find('deny[@send_destination="com.nokia.csd.CSNet"]'))
            csnet = [rule for rule in cellular if rule.get('send_destination') == 'com.nokia.csd.CSNet']
            self.assertEqual([(rule.tag, rule.get('send_member')) for rule in csnet],
                             [('deny', None), ('allow', 'Get'), ('allow', 'GetAll')])
            self.assertIsNotNone(cellular.find('deny[@send_member="req_radio_states_change"]'))
            self.assertRaises(ValueError, bus.system_bus, original+b' ')
        self.assertEqual({a.get('own') for a in enabled.findall('allow[@own]')},
                         set(bus.SYSTEM_NAMES) | feedback.ROUTES.keys())
        callback = enabled.find(f'allow[@send_interface="{feedback.SERVICE}"]')
        self.assertEqual(callback.get('send_member'), 'Status')
        self.assertEqual(callback.get('send_path'), '/com/nokia/NonGraphicFeedback1')
        self.assertNotIn(feedback.SERVICE.encode(), ET.tostring(system))
        session = ET.fromstring(build.session_bus(True, True, extended=True))
        for root, kind, address, directory in (
                (system, 'system', '/var/run/dbus/system_bus_socket', 'system-services'),
                (session, 'session', '/tmp/bus', 'services')):
            self.assertEqual([n.text for n in root.findall('type')], [kind])
            self.assertEqual([n.text for n in root.findall('auth')], ['EXTERNAL'])
            self.assertEqual([n.text for n in root.findall('listen')], ['unix:path='+address])
            self.assertEqual([n.text for n in root.findall('servicedir')], ['/usr/share/dbus-1/'+directory])
            self.assertFalse({n.tag for n in root} & {'servicehelper', 'user', 'pidfile', 'include',
                                                     'includedir', 'standard_system_servicedirs'})
            policy = root.find('policy')
            self.assertEqual([n.get('user') for n in policy.findall('allow[@user]')],
                             ['user', 'pulse'] if kind == 'system' else ['user'])
            owned = [n.get('own') for n in policy.findall('allow[@own]')]
            self.assertNotIn('*', owned)
            self.assertEqual(len(owned), len(set(owned)))
            self.assertLessEqual(bus.ROUTES[kind].keys() - {bus.PULSE}, set(owned))
            self.assertNotIn(bus.PULSE, owned)
            if kind == 'system':
                self.assertEqual(set(owned), set(bus.SYSTEM_NAMES))
                pulse = system.find('policy[@user="pulse"]')
                self.assertIsNotNone(pulse.find('deny[@own="*"]'))
                self.assertEqual([n.get('own') for n in pulse.findall('allow[@own]')], ['org.pulseaudio.Server'])
                self.assertIsNotNone(pulse.find('deny[@send_type="method_call"]'))
                self.assertEqual([n.get('send_destination') for n in pulse.findall('allow[@send_destination]')],
                                 ['org.freedesktop.DBus'])
                self.assertIsNotNone(policy.find('deny[@own="*"]'))
                self.assertIsNotNone(policy.find('deny[@send_type="method_call"]'))
                self.assertIsNone(policy.find('allow[@send_destination="*"]'))
                self.assertIsNotNone(policy.find('deny[@send_member="req_shutdown"]'))
                self.assertIsNotNone(policy.find('deny[@send_destination="com.nokia.csd.CSNet"]'))
            else:
                self.assertFalse(set(bus.SYSTEM_NAMES) & set(owned))
                self.assertIn('com.nokia.calc', owned)
        self.assertIn(b'own="org.gnome.GConf"', build.session_bus(True))
        for name in bus.xsession.ROUTES:
            self.assertNotIn(name.encode(), build.session_bus(True))
            self.assertNotIn(name.encode(), build.session_bus(True, True))
            self.assertNotIn(name.encode(), ET.tostring(system))

    def test_owner_proof_uses_distinct_daemons_and_matches_loaded_modules(self):
        roles = set(bus.PROCESSES).union(*(v.values() for v in bus.ROUTES.values()))
        pids = {role: pid for pid, role in enumerate(sorted(roles), 120)}
        lines = ['[OK] PR1.3 '+label+' rc=0' for label in
                 ('system bus', 'qdbus ListNames', 'services', 'service mapper', 'bus owners')]
        lines.append('BUSES distinct=1')
        for role, (path, module) in bus.PROCESSES.items():
            gui = role in ('FileMiner', 'ContactsDaemon', 'History', 'Clipboard', 'FeedEngine')
            lines.append(f'PROCESS {role} /{path} pid={pids[role]} QtGui={int(gui)} '
                         f'{module}=1 emulation=0')
        for label, (role, module) in bus.xsession.MODULES.items():
            path = (bus.PROCESSES | bus.sysuid.CLIENTS)[role][0]
            lines.append(f'PROCESS {label} /{path} pid={pids[role]} QtGui={int(role != "Policy")} '
                         f'{module}=1 emulation=0')
            lines.append(f'OWNER {label} pid={pids[role]} uid=1000 gid=1000')
        for role, pid in pids.items():
            uid = 1002 if role == 'SoundServer' else 1000
            lines.append(f'OWNER {role} pid={pid} uid={uid} gid={uid}')
        for side, routes in bus.ROUTES.items():
            for name, role in routes.items():
                lines.append(f'BUS {side} {name} pid={pids[role]} other=0')
        text = '\n'.join(lines)+'\n'
        self.assertEqual(bus.check_runtime(text), {'system': 11, 'session': 14})
        extra = (f'OWNER Notification pid=700 uid=1000 gid=1000\n'
                 f'BUS system {feedback.SERVICE} pid={pids["Policy"]} other=0\n'
                 f'BUS system {feedback.BACKEND} pid=700 other=0\n')
        self.assertEqual(bus.check_runtime(text+extra, haptics=True), {'system': 13, 'session': 14})
        self.assertRaises(ValueError, bus.check_runtime, text+extra)
        for wrong in ('', extra.replace('BUS system', 'BUS session'),
                      extra.replace(f'pid={pids["Policy"]}', 'pid=700'), extra.replace('other=0', 'other=1')):
            self.assertRaises(ValueError, bus.check_runtime, text+wrong, haptics=True)
        for bad in (text.replace('distinct=1', 'distinct=0'), text.replace('other=0', 'other=1', 1),
                    text.replace('BUS system com.nokia.mce', 'BUS session com.nokia.mce'),
                    text.replace('BUS system com.nokia.SensorService', 'BUS session com.nokia.SensorService'),
                    text.replace('BUS session org.freedesktop.ohm_session_agent', 'BUS system org.freedesktop.ohm_session_agent'),
                    text.replace(f'Playback.Manager pid={pids["Policy"]}', f'Playback.Manager pid={pids["SessionAgent"]}'),
                    text.replace('Telepathy.Client.CommHistory pid=', 'Telepathy.Client.CommHistory pid=9'),
                    text.replace('OWNER ContactsOwner pid=', 'OWNER ContactsOwner pid=9'),
                    text.replace('libohm_media.so=1', 'libohm_media.so=0'),
                    text.replace('libbirthdayplugin.so=1', 'libbirthdayplugin.so=0'),
                    text.replace('libtelepathy-qt4.so.1=1', 'libtelepathy-qt4.so.1=0'),
                    text.replace('BUS session com.nokia.FeedEngine', 'BUS system com.nokia.FeedEngine'),
                    text.replace('libFeedsCore.so.1=1', 'libFeedsCore.so.1=0'),
                    text.replace('/usr/bin/clipboard', '/usr/bin/other'),
                    text.replace('BatteryAddon pid=', 'BatteryAddon pid=9', 1),
                    text.replace('uid=1002', 'uid=1000'),
                    text.replace('org.pulseaudio.Server pid=', 'org.pulseaudio.Server pid=9'),
                    text+'EXIT hald-addon-bme=1\n', text+'EXIT battery-hal=0\n',
                    text.replace('SensorService pid=', 'SensorService pid=9', 1), text+'EXIT sensord=0\n',
                    text.replace('bin/dbus-daemon', 'bin/other', 1),
                    text.replace('uid=1000', 'uid=0', 1),
                    text.replace('libtracker-miner-0.10.so=1', 'libtracker-miner-0.10.so=0'),
                    text.replace('Miner.Files pid=', 'Miner.Files pid=9'),
                    text.replace(f"pid={pids['SystemBus']}", f"pid={pids['SessionBus']}"),
                    text+'EXIT SessionBus=0\n', text+'EXIT tracker-miner-fs=1\n',
                    text+lines[-1]+'\n', text+'[FAIL] PR1.3 bus owners rc=4\n',
                    text.replace(lines[-1], '')):
            with self.assertRaises(ValueError):
                bus.check_runtime(bad)
