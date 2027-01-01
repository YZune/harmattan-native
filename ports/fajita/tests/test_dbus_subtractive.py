"""Host checks for offline PR1.3 principals, activation and D-Bus policy projection."""
from pathlib import Path
import sys
import unittest
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from core.pr13 import dbus_subtractive as db, exclusions, identities, overlay_jobs

SYSTEM_XML = b"""<busconfig>
  <type>system</type>
  <user>messagebus</user>
  <servicehelper>/usr/lib/dbus-1.0/dbus-daemon-launch-helper</servicehelper>
  <syslog/>
  <standard_system_servicedirs/>
  <auth>EXTERNAL</auth>
  <listen>unix:path=/var/run/dbus/system_bus_socket</listen>
  <policy context="default">
    <deny own="*"/>
    <deny send_type="method_call"/>
    <allow send_type="signal"/>
  </policy>
  <includedir>system.d</includedir>
  <include ignore_missing="yes">system-local.conf</include>
  <include if_selinux_enabled="yes" selinux_root_relative="yes">contexts/dbus_contexts</include>
</busconfig>
"""

SESSION_XML = b"""<busconfig>
  <type>session</type>
  <listen>unix:tmpdir=/var/tmp</listen>
  <standard_session_servicedirs/>
  <policy context="default">
    <allow own="*"/>
    <allow send_destination="*"/>
  </policy>
  <includedir>session.d</includedir>
  <include ignore_missing="yes">session-local.conf</include>
  <limit name="service_start_timeout">120000</limit>
</busconfig>
"""


def gated(creds, rule):
    return (f'<busconfig><policy context="default"><deny {rule}/></policy>'
            f'<policy creds="{creds}"><allow {rule}/></policy></busconfig>').encode()


class DbusSubtractiveTests(unittest.TestCase):
    def test_systeminfo_only_moves_the_name_and_selects_the_offline_dispatcher(self):
        calls = [dict(send_destination='com.nokia.SystemInfo', send_interface=interface)
                 for interface in ('com.nokia.SystemInfo', 'org.freedesktop.DBus.Introspectable')]
        root = ET.Element('busconfig')
        ET.SubElement(ET.SubElement(root, 'policy', user='root'), 'allow', own='com.nokia.SystemInfo')
        default = ET.SubElement(root, 'policy', context='default')
        for rule in calls:
            ET.SubElement(default, 'allow', rule)
        policy = db.SYSTEM_INFO_POLICY
        source = {db.SYSTEM_CONF: SYSTEM_XML, db.SESSION_CONF: SESSION_XML,
                  policy: ET.tostring(root), db.SYSTEM_D+'unrelated.conf': b'<busconfig/>',
                  'usr/share/dbus-1/system-services/com.nokia.SystemInfo.service': b'unchanged',
                  'usr/share/dbus-1/system-services/other.service': b'unchanged'}
        before = db.project_dbus_tree(source)
        after = db.project_dbus_tree(source, system_info=True)
        self.assertNotIn(policy, before)
        self.assertEqual(set(after), {db.SYSTEM_CONF, db.SYSTEM_LOCAL, db.SESSION_CONF, db.SESSION_LOCAL, policy})
        self.assertEqual({p for p in after if after[p] != before.get(p)}, {db.SYSTEM_CONF, policy})
        self.assertEqual(set(exclusions.DBUS_ADAPTATIONS),
                         {db.SYSTEM_CONF, policy, db.OHM_POLICY, db.NETWORK_MANAGER_POLICY})
        self.assertFalse(set(exclusions.DBUS_ADAPTATIONS) & set(exclusions.whiteout_paths()))
        self.assertEqual(after[db.SYSTEM_CONF], before[db.SYSTEM_CONF].replace(
            b'/usr/lib/dbus-1.0/dbus-daemon-launch-helper', b'/usr/bin/aegis-dbus-launch'))
        projected = ET.fromstring(after[policy])
        self.assertEqual([p.attrib for p in projected], [{'context': 'default'}, {'user': 'user'}])
        self.assertEqual([(r.tag, r.attrib) for r in projected[0]], [('allow', rule) for rule in calls])
        self.assertEqual([(r.tag, r.attrib) for r in projected[1]], [('allow', {'own': 'com.nokia.SystemInfo'})])
        with self.assertRaisesRegex(ValueError, 'offline'):
            db.project_dbus_tree(source, system_info=True, offline=False)
        with self.assertRaisesRegex(ValueError, 'SystemInfo activation policy'):
            db.project_dbus_tree({k: v for k, v in source.items() if k != policy}, system_info=True)
        for invalid in (source[policy].replace(b'user="root"', b'user="pulse"'),
                        source[policy].replace(b'own="com.nokia.SystemInfo"', b'own="other"'),
                        source[policy].replace(b'context="default">', b'context="default"><allow own="com.nokia.SystemInfo"/>')):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'Unix owner'):
                db.project_dbus_tree(source | {policy: invalid}, system_info=True)

    def handoffs(self):
        # Use the production job edits, including both OHM branches.
        changes = overlay_jobs._service_edits('exec /usr/bin/pulseaudio --system --log-level=0')
        return {'etc/init/'+name+'.conf': '\n'.join(
            command for command in edits.values() if command and command.startswith('exec /init ')).encode()
            for name, edits in changes.items()}

    def test_projected_owners_follow_only_the_corresponding_user_exec(self):
        jobs = self.handoffs()
        for job, creds, service in (
                ('csd', 'csd-base::csd-base', 'com.nokia.csd.SIM'),
                ('mce', 'mce::mce', 'com.nokia.mce'),
                ('sscd', 'ssc-daemon::ssc-daemon', 'com.nokia.SSC.Modem'),
                ('xsession/timed', 'timed::timed', 'com.nokia.time')):
            with self.subTest(job=job):
                path = db.SYSTEM_D+'aegis.'+job.split('/')[-1]+'.conf'
                key = 'etc/init/'+job+'.conf'
                npe = db.SYSTEM_D+'aegis.npe-maemo0.conf'
                retail = {db.SYSTEM_CONF: SYSTEM_XML, db.SESSION_CONF: SESSION_XML,
                          path: gated(creds, f'own="{service}"'),
                          npe: gated('npe-maemo0::npe-maemo0', 'own="com.nokia.location.nped"')}
                for command, owner in ((jobs[key], 'user'), (b'# '+jobs[key], 'root'),
                                       (b'exec /init /sbin/other', 'root'),
                                       (jobs[key].replace(b'/init ', b''), 'root')):
                    actual = db.project_dbus_tree(retail, jobs=jobs | {key: command})
                    for source, uid in ((path, owner), (npe, 'root')):
                        root = ET.fromstring(actual[source])
                        self.assertEqual([p.attrib for p in root if p.find('allow[@own]') is not None],
                                         [{'user': uid}])
                        self.assertIsNotNone(root.find('policy[@context="default"]/deny[@own]'))

    def test_user_ohm_can_grant_only_the_player_and_verified_volume_resource_sets(self):
        sensor, ohm, dsme = [db.SYSTEM_D+name+'.conf' for name in ('sensorfw', 'ohm', 'dsme')]
        manager = 'org.freedesktop.ohm.Manager'
        names = ('org.freedesktop.ohm', 'org.maemo.resource.manager', 'com.nokia.NonGraphicFeedback1')
        client = 'org.maemo.resource.client'
        backend = 'com.nokia.NonGraphicFeedback1.Backend'
        grants = ''.join(f'<policy user="root"><allow own="{name}"/><allow send_interface="{interface}"/></policy>'
                         for name, interface in zip(names, (manager, client, backend), strict=True))
        retail = {
            db.SYSTEM_CONF: SYSTEM_XML, db.SESSION_CONF: SESSION_XML,
            sensor: b'<busconfig><policy user="root"><allow own="com.nokia.SensorService"/></policy></busconfig>',
            ohm: (f'<busconfig>{grants}'
                  f'<policy context="default"><deny send_interface="{manager}"/></policy></busconfig>').encode(),
            dsme: (b'<busconfig><policy context="default"><allow own="com.nokia.dsme"/></policy>'
                   b'<policy user="root"><allow send_member="req_shutdown"/></policy></busconfig>'),
        }
        before = db.project_dbus_tree(retail)
        self.assertFalse(set(before) & {dsme, ohm, sensor})
        jobs = self.handoffs()
        for command in (b'exec /usr/sbin/ohmd', b'# exec /init /usr/sbin/ohmd', b'exec /init /sbin/other'):
            self.assertNotIn(ohm, db.project_dbus_tree(retail, jobs=jobs | {'etc/init/ohmd.conf': command}))
        projected = db.project_dbus_tree(retail, jobs=jobs)
        self.assertNotIn(dsme, projected)
        self.assertEqual({p for p in projected if projected[p] != before.get(p)}, {sensor, ohm})
        for path, services in ((sensor, ['com.nokia.SensorService']), (ohm, list(names))):
            root = ET.fromstring(projected[path])
            expected = [dict(own=name) for name in services]
            if path == ohm:
                expected.append(dict(send_type='method_call', send_interface=client,
                                     send_member='grant', send_path='/org/maemo/resource/client0'))
            self.assertEqual([r.attrib for r in root.findall('policy[@user="user"]/allow')], expected)
            self.assertFalse(root.findall('policy[@user="root"]/allow[@own]'))
        actual = ET.fromstring(projected[ohm])
        self.assertEqual([r.attrib for r in actual.findall('policy[@user="root"]/allow')],
                         [dict(send_interface=x) for x in (manager, client, backend)])
        self.assertIsNotNone(actual.find(f'policy[@context="default"]/deny[@send_interface="{manager}"]'))
        volume = jobs | {'etc/init/xsession/sysuid.conf': b'exec /init /usr/bin/sysuid',
                         'etc/init/xsession/qmkeyd.conf': b'exec /init /usr/sbin/qmkeyd2'}
        with_keys = db.project_dbus_tree(retail, jobs=volume, volume_keys=True)
        self.assertEqual({k for k in with_keys if with_keys[k] != projected[k]}, {ohm})
        original = [r.attrib for r in actual.findall('policy[@user="user"]/*')]
        self.assertEqual([r.attrib for r in ET.fromstring(with_keys[ohm]).findall('policy[@user="user"]/*')],
                         original+[dict(send_type='method_call', send_interface=client,
                                        send_member='grant', send_path=f'/org/maemo/resource/client{n}')
                                   for n in (1, 2)])
        for job in ('ohmd', 'xsession/sysuid', 'xsession/qmkeyd'):
            with self.subTest(missing=job), self.assertRaisesRegex(ValueError, 'volume keys'):
                db.project_dbus_tree(retail, jobs=volume | {'etc/init/'+job+'.conf': b'# disabled'},
                                     volume_keys=True)
        callback = f'<allow send_interface="{client}"/>'.encode()
        for invalid in (b'', callback*2, callback.replace(b'client', b'other'),
                        callback.replace(b'<allow', b'<deny'), callback.replace(b'/>', b' send_member="other"/>')):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'OHM resource'):
                db.project_dbus_tree(retail | {ohm: retail[ohm].replace(callback, invalid)}, jobs=jobs)
        with self.assertRaisesRegex(ValueError, 'missing Unix owner'):
            db.project_dbus_tree(retail | {sensor: b'<busconfig/>'}, jobs=jobs)

    def test_only_offline_icd2_handoff_moves_the_network_manager_name(self):
        path = db.NETWORK_MANAGER_POLICY
        key = 'etc/init/xsession/icd2.conf'
        jobs = self.handoffs()
        name = 'org.freedesktop.NetworkManager'
        own = f'<allow own="{name}"/>'.encode()
        source = (b'<busconfig><policy context="default"><allow send_destination="org.freedesktop.NetworkManager"/>'
                  b'</policy><policy user="root">'+own+b'<allow own="other.name"/></policy>'
                  b'<limit name="max_replies_per_connection">512</limit></busconfig>')
        retail = {db.SYSTEM_CONF: SYSTEM_XML, db.SESSION_CONF: SESSION_XML, path: source}
        before = db.project_dbus_tree(retail)
        for command in (b'', b'exec /usr/sbin/icd2 -l2', b'# '+jobs[key], jobs[key]+b' -l2',
                        b'exec /init /usr/sbin/bluetoothd'):
            with self.subTest(command=command):
                self.assertEqual(db.project_dbus_tree(retail, jobs=jobs | {key: command}), before)
        projected = db.project_dbus_tree(retail, jobs=jobs)
        actual = ET.fromstring(projected.pop(path))
        self.assertEqual(projected, before)
        self.assertEqual([r.attrib for r in actual.findall('policy[@user="user"]/*')], [dict(own=name)])
        actual.remove(actual.find('policy[@user="user"]'))
        self.assertEqual(ET.tostring(actual), ET.tostring(ET.fromstring(source.replace(own, b''))))
        for invalid in (source.replace(own, b''), source.replace(own, own*2), source.replace(b'"root"', b'"user"')):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'Unix owner'):
                db.project_dbus_tree(retail | {path: invalid}, jobs=jobs)

    def test_offline_bluez_keeps_only_adapter_enumeration(self):
        path = db.SYSTEM_D+'bluetooth.conf'
        retail = {db.SYSTEM_CONF: SYSTEM_XML, db.SESSION_CONF: SESSION_XML,
                  path: (b'<busconfig><policy user="root"><allow own="org.bluez"/></policy>'
                         b'<policy context="default"><allow send_destination="org.bluez"/></policy></busconfig>')}
        self.assertNotIn(path, db.project_dbus_tree(retail))
        projected = db.project_dbus_tree(retail, jobs=self.handoffs())
        root = ET.fromstring(projected[path])
        self.assertEqual([p.attrib for p in root if p.find('allow[@own="org.bluez"]') is not None],
                         [{'user': 'user'}])
        mandatory = ET.fromstring(projected[db.SYSTEM_LOCAL]).find('policy[@context="mandatory"]')
        self.assertEqual([(r.tag, r.attrib) for r in mandatory if r.get('send_destination') == 'org.bluez'], [
            ('deny', dict(send_type='method_call', send_destination='org.bluez')),
            ('allow', dict(send_type='method_call', send_destination='org.bluez', send_path='/',
                           send_interface='org.bluez.Manager', send_member='ListAdapters'))])

    def test_daily_grants_are_limited_to_the_live_services_and_keep_the_offline_rules(self):
        for daily in (False, True):
            policies = db.build_system_local_conf(offline=not daily, daily=daily, bluez=True)
            self.assertIn(b'req_trigger_powerkey_event', policies)
            self.assertIn(b'dataWipe', policies)
            for key in (b'req_radio_states_change', b'RequestRadio', b'org.bluez', b'com.nokia.wlancond'):
                self.assertEqual(key in policies, not daily)
            self.assertEqual(b'sendSMS' in db.build_session_local_conf(daily=daily), not daily)
            for source, creds, member, live in (
                    ('aegis.csd-gprs.conf', 'Cellular', 'Connect', True),
                    ('aegis.csd-sim.conf', 'Cellular', 'Unlock', False),
                    ('aegis.mce.conf', 'mce::DeviceModeControl', 'req_trigger_powerkey_event', False),
                    ('aegis.mce.conf', 'mce::DeviceModeControl', 'req_radio_states_change', True)):
                raw = gated(creds, f'send_member="{member}"')
                rules = ET.fromstring(db.translate_aegis_policy(raw, source_path=db.SYSTEM_D+source, daily=daily))
                self.assertEqual(len(rules.findall('policy[@user="user"]/allow')), int(live and daily))
                self.assertEqual(len(rules.findall('policy[@context="default"]/deny')), 1)
        with self.assertRaisesRegex(ValueError, 'radio jobs'):
            db.project_dbus_tree({db.SYSTEM_CONF: SYSTEM_XML, db.SESSION_CONF: SESSION_XML},
                                 jobs={}, daily=True, offline=False)

    def test_only_live_split_bearer_has_scoped_property_calls(self):
        for daily, split in ((False, True), (True, False), (True, True)):
            policy = ET.fromstring(db.build_system_local_conf(offline=not daily, daily=daily, split_gprs=split))
            expected = []
            if daily and split:
                for suffix, methods in (('', ('Get', 'GetAll')), ('/context1', ('Set', 'GetAll'))):
                    for member in methods:
                        expected.append(dict(send_type='method_call', send_destination='com.nokia.csd.GPRS',
                                             send_path='/com/nokia/csd/gprs'+suffix,
                                             send_interface='org.freedesktop.DBus.Properties', send_member=member))
            self.assertEqual([r.attrib for r in policy.findall('policy[@user="user"]/allow')], expected)

    def test_daily_uim_denies_only_incompatible_sim1_calls_independent_of_destination(self):
        from unittest.mock import patch
        path = '/com/nokia/csd/sim'
        for daily in (True, False):
            conf = db.build_system_local_conf(offline=not daily, daily=daily)
            safety = ET.fromstring(conf).find('policy[@context="mandatory"]')
            rules = [r for r in safety if r.get('send_path', '').startswith(path)]
            if not daily:
                self.assertEqual(rules, [])
                continue
            self.assertEqual(len(rules), 17)
            members = {r.attrib['send_member'] for r in rules}
            self.assertEqual(len(members), 17)
            self.assertTrue({'GetHPLMN', 'GetMessageWaitingIndicationStatus', 'GetSIMLockStatus',
                             'GetServiceProviderName', 'GetMMSIssuerConnectivityParameters'} <= members)
            self.assertFalse(members & {'GetSIMStatus', 'GetIMSI', 'GetICCID', 'GetFDNStatus', 'Introspect'})
            for rule in rules:
                self.assertEqual(rule.tag, 'deny')
                self.assertEqual(rule.attrib, dict(send_type='method_call', send_path=path,
                                                   send_member=rule.get('send_member')))
        with patch.dict(exclusions.DAILY_ADAPTATIONS, clear=True), self.assertRaises(ValueError):
            db.build_system_local_conf(offline=False, daily=True)

    def test_daily_mission_control_grant_reaches_only_the_ring_manager(self):
        manager = 'org.freedesktop.Telepathy.ConnectionManager.ring'
        source = db.SESSION_D+'aegis.telepathy-ring.conf'
        raw = gated('Cellular', f'send_destination="{manager}"')
        for daily in (False, True):
            rules = ET.fromstring(db.translate_aegis_policy(raw, source_path=source, daily=daily))
            self.assertEqual([r.attrib for r in rules.findall('policy[@user="user"]/allow')],
                             [{'send_destination': manager}] if daily else [])
            self.assertEqual([r.attrib for r in rules.findall('policy[@context="default"]/deny')],
                             [{'send_destination': manager}])
        other = 'org.freedesktop.Telepathy.ConnectionManager.mmscm'
        raw = gated('Cellular', f'send_destination="{other}"')
        with self.assertRaisesRegex(ValueError, 'Telepathy ring grant'):
            db.translate_aegis_policy(raw, source_path=source, daily=True)
        rules = db.translate_aegis_policy(raw, source_path=db.SESSION_D+'aegis.mms-manager.conf', daily=True)
        self.assertNotIn(b'<allow', rules)

    def test_battery_allows_the_status_request_and_signals_without_charger_control(self):
        source = b'''<busconfig>
            <policy user="root"><allow own="com.nokia.bme"/><allow send_interface="com.nokia.bme.signal"/></policy>
            <policy context="default"><deny own="com.nokia.bme"/><allow send_destination="com.nokia.bme"/>
                <allow send_interface="com.nokia.bme.request"/><deny send_interface="com.nokia.bme.signal"/>
                <allow receive_sender="com.nokia.bme"/></policy></busconfig>'''
        base = {db.SYSTEM_CONF: SYSTEM_XML, db.SESSION_CONF: SESSION_XML}
        retail = base | {db.BATTERY: source}
        for inputs, jobs in ((base, self.handoffs()), (retail, {})):
            local = ET.fromstring(db.project_dbus_tree(inputs, jobs=jobs)[db.SYSTEM_LOCAL])
            self.assertIsNotNone(local.find('policy/deny[@own="com.nokia.bme"]'))
            self.assertFalse(local.findall('.//allow'))
        projected = db.project_dbus_tree(retail, jobs=self.handoffs())
        policy = ET.fromstring(projected[db.BATTERY])
        self.assertIsNone(policy.find('policy[@user="root"]'))
        self.assertEqual([r.attrib for r in policy.findall('policy[@user="user"]/allow')], [
            dict(own='com.nokia.bme'),
            dict(send_interface='com.nokia.bme.signal', send_type='signal', send_path='/com/nokia/bme/signal')])
        self.assertEqual([r.attrib for r in policy.findall('policy[@context="default"]/allow')],
                         [dict(receive_sender='com.nokia.bme')])
        local = ET.fromstring(projected[db.SYSTEM_LOCAL])
        mandatory = local.find('policy[@context="mandatory"]')
        self.assertIsNone(mandatory.find('deny[@own="com.nokia.bme"]'))
        rules = [(r.tag, r.attrib) for r in mandatory if r.get('send_destination') == 'com.nokia.bme']
        self.assertEqual(rules, [
            ('deny', dict(send_type='method_call', send_destination='com.nokia.bme')),
            ('allow', dict(send_type='method_call', send_destination='com.nokia.bme',
                           send_path='/com/nokia/bme/request', send_interface='com.nokia.bme.request',
                           send_member='status_info_req'))])
        with self.assertRaisesRegex(ValueError, 'unexpected retail battery policy'):
            db.project_dbus_tree(retail | {db.BATTERY: source.replace(b'user="root"', b'user="user"')},
                                 jobs=self.handoffs())

    def test_scoped_ownership_and_local_methods(self):
        for folder, creds, rule, user in (
                (db.SYSTEM_D, 'mce::mce', 'own="com.nokia.mce"', 'root'),
                (db.SYSTEM_D, 'devicelock::DeviceLockServiceOwn', 'own="com.nokia.devicelock"', 'user'),
                (db.SESSION_D, 'tracker::tracker', 'own="org.freedesktop.Tracker1"', 'user'),
                (db.SESSION_D, 'TrackerReadAccess', 'send_member="SparqlQuery"', 'user'),
                (db.SYSTEM_D, 'mce::SensorControl', 'send_member="req_als_enable"', 'user')):
            with self.subTest(creds=creds):
                source = gated(creds, rule)
                projected = db.translate_aegis_policy(source, source_path=folder+'test.conf')
                policies = ET.fromstring(projected).findall('policy')
                self.assertEqual([p.attrib for p in policies], [{'context': 'default'}, {'user': user}])
                self.assertEqual(policies[0][0].tag, 'deny')
                self.assertEqual(policies[1][0].tag, 'allow')
                self.assertEqual(policies[1][0].attrib, ET.fromstring(source)[1][0].attrib)

    def test_unmapped_grants_never_become_public(self):
        for creds, member in (('Cellular', 'sendSMS'), ('devicelock::State_WipeMMC', 'dataWipe'),
                              ('dsme::DeviceStateControl', 'req_reboot'), ('future', 'unknown')):
            with self.subTest(creds=creds):
                source = gated(creds, f'send_member="{member}"')
                root = ET.fromstring(db.translate_aegis_policy(source, source_path=db.SYSTEM_D+'test.conf'))
                self.assertEqual(len(root), 1)
                self.assertEqual(root[0].attrib, {'context': 'default'})
                self.assertEqual(root[0][0].tag, 'deny')
                self.assertEqual(root[0][0].get('send_member'), member)

    def test_safety_denials_follow_user_and_mandatory_grants(self):
        # Retail dsme grants root power requests and wlancond has mandatory grants.
        override = (b'<busconfig><policy user="root"><allow send_member="req_shutdown"/></policy>'
                    b'<policy context="mandatory"><allow send_destination="com.nokia.wlancond"/></policy>'
                    b'</busconfig>')
        retail = {db.SYSTEM_CONF: SYSTEM_XML, db.SESSION_CONF: SESSION_XML,
                  db.SYSTEM_D+'fixture.conf': override}
        projected = db.project_dbus_tree(retail)
        self.assertNotIn(db.SYSTEM_D+'fixture.conf', projected)
        for kind in ('system', 'session'):
            config = ET.fromstring(projected[f'etc/dbus-1/{kind}.conf'])
            self.assertEqual(config[-1].tag, 'include')
            self.assertEqual(config[-1].text, kind+'-local.conf')
            self.assertEqual(config[-1].attrib, {})
            self.assertIsNotNone(config.find(f'includedir[.="{kind}.d"]'))
            self.assertIsNotNone(config.find(f'standard_{kind}_servicedirs'))
        local = ET.fromstring(projected[db.SYSTEM_LOCAL])
        self.assertEqual([p.attrib for p in local], [{'context': 'mandatory'}])
        self.assertFalse(local.findall('.//allow'))
        self.assertTrue(all(rule.get('send_destination') for rule in local.findall('.//deny[@send_interface]')))
        for service in ('com.nokia.bme', 'com.nokia.usb_moded', 'com.nokia.simlock', 'com.nokia.package_manager'):
            self.assertIsNotNone(local.find(f'policy/deny[@own="{service}"]'))
            self.assertIsNotNone(local.find(f'policy/deny[@send_destination="{service}"]'))
        for member in ('req_shutdown', 'req_reboot', 'req_powerup', 'req_radio_states_change',
                       'req_trigger_powerkey_event', 'RequestRadio', 'dataWipe', 'setState', 'setPassword'):
            self.assertIsNotNone(local.find(f'policy/deny[@send_member="{member}"][@send_type="method_call"]'))
        self.assertIsNotNone(local.find('policy/deny[@send_destination="com.nokia.wlancond"]'))
        session = ET.fromstring(projected[db.SESSION_LOCAL])
        self.assertIsNotNone(session.find('policy[@context="mandatory"]/deny[@send_member="sendSMS"]'))
        with self.assertRaisesRegex(ValueError, 'offline'):
            db.project_dbus_tree(retail, offline=False)

    def test_project_only_changed_policies_and_keep_activation_and_accounts(self):
        excluded = next(iter(exclusions.EXCLUDED_DBUS_SYSTEM_CONFS))
        retail = {
            db.SYSTEM_CONF: SYSTEM_XML, db.SESSION_CONF: SESSION_XML,
            db.SYSTEM_D+'mce.conf': gated('mce::mce', 'own="com.nokia.mce"'),
            excluded: b'ignored',
            db.SESSION_D+'tracker.conf': gated('tracker::tracker', 'own="org.freedesktop.Tracker1"'),
            db.SYSTEM_D+'pulseaudio-system.conf':
                b'<busconfig><policy user="pulse"><allow own="org.pulseaudio.Server"/></policy></busconfig>',
            'usr/share/dbus-1/services/test.service': b'Name=com.test.service',
        }
        projected = db.project_dbus_tree(retail)
        self.assertEqual(set(projected), {db.SYSTEM_CONF, db.SYSTEM_LOCAL, db.SESSION_CONF, db.SESSION_LOCAL,
                                         db.SYSTEM_D+'mce.conf', db.SESSION_D+'tracker.conf'})
        system = ET.fromstring(projected[db.SYSTEM_CONF])
        self.assertEqual(system.findtext('user'), 'messagebus')
        self.assertEqual(system.findtext('auth'), 'EXTERNAL')
        self.assertEqual(system.findtext('servicehelper'), ET.fromstring(SYSTEM_XML).findtext('servicehelper'))
        self.assertEqual(system.findtext('listen'), 'unix:path=/var/run/dbus/system_bus_socket')
        self.assertIsNone(system.find('syslog'))
        self.assertIsNotNone(system.find('policy/allow[@send_type="signal"]'))
        session = ET.fromstring(projected[db.SESSION_CONF])
        self.assertEqual(session.findtext('listen'), 'unix:path=/tmp/bus')
        self.assertEqual(session.findtext('limit'), '120000')

    def test_wrong_principals_sockets_and_missing_includes_fail_closed(self):
        for old, new in ((b'messagebus', b'root'), (b'EXTERNAL', b'ANONYMOUS'),
                         (b'system.d', b'missing.d'), (b'system-local.conf', b'wrong.conf'),
                         (b'</listen>', b'</listen><listen>tcp:host=localhost</listen>')):
            with self.subTest(old=old), self.assertRaises(ValueError):
                db.build_system_conf(SYSTEM_XML.replace(old, new))
        with self.assertRaises(ValueError):
            db.build_session_conf(SESSION_XML.replace(b'</listen>', b'</listen><listen>unix:path=/tmp/extra</listen>'))
        with self.assertRaises(ValueError):
            db.build_session_conf(SESSION_XML.replace(b'session-local.conf', b'wrong.conf'))

    def test_malformed_or_unmatched_credential_policy_rejected(self):
        policy = gated('mce::mce', 'own="com.nokia.mce"')
        for source in (b'<broken', b'<other/>', policy.replace(b'deny', b'allow'),
                       policy.replace(b'creds=', b'user="root" creds='), policy.replace(b'mce::mce', b'unknown'),
                       policy.replace(b'com.nokia.mce', b'*')):
            with self.subTest(source=source), self.assertRaises(ValueError):
                db.translate_aegis_policy(source, source_path=db.SYSTEM_D+'test.conf')


class IdentitiesTests(unittest.TestCase):
    USERS = (b'root:sample:0:0:admin:/root:/bin/sh\n'
             b'user:!:29999:29999:desktop:/home/user:/bin/sh\n'
             b'agent:*:123:321:other:/var/empty:/bin/false\n'
             b'pulse:*:667:669:engine:/var/run/pulse:/bin/false\n'
             b'messagebus:!:30007:30015:system:/var/run/dbus:/bin/false\n')
    GROUPS = (b'root:*:0:\nusers:x:29999:\npulse:x:669:\npulse-access:x:670:user,root\n'
              b'messagebus:x:30015:\naudio:x:29:pulse\n')

    def test_only_two_identities_remapped_and_password_login_disabled(self):
        output = identities.project_accounts(self.USERS, self.GROUPS)
        self.assertEqual(output['etc/passwd'], self.USERS.replace(b'sample', b'!')
                         .replace(b':29999:29999:', b':1000:1000:').replace(b':667:669:', b':1002:1002:'))
        self.assertEqual(output['etc/group'], self.GROUPS.replace(b':29999:', b':1000:').replace(b':669:', b':1002:'))
        with self.assertRaisesRegex(ValueError, 'offline'):
            identities.project_accounts(self.USERS, self.GROUPS, offline=False)

    def test_reject_bad_primary_group_id_collisions_and_missing_principals(self):
        for users, groups in (
                (self.USERS.replace(b'29999:29999', b'29999:0'), self.GROUPS),
                (self.USERS.replace(b'123:321', b'1002:321'), self.GROUPS),
                (self.USERS.replace(b'123:321', b'123:29999'), self.GROUPS),
                (self.USERS, self.GROUPS.replace(b'29:pulse', b'1000:pulse')),
                (self.USERS, self.GROUPS.replace(b'users:', b'user:')),
                (self.USERS.replace(b'messagebus:', b'absent:'), self.GROUPS),
                (self.USERS + self.USERS, self.GROUPS), (self.USERS, self.GROUPS[:-1])):
            with self.subTest(users=users, groups=groups), self.assertRaises(ValueError):
                identities.project_accounts(users, groups)


if __name__ == '__main__':
    unittest.main()
