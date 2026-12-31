"""Host checks for offline PR1.3 principals, activation and D-Bus policy projection."""
from pathlib import Path
import sys
import unittest
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from core.pr13 import dbus_subtractive as db, exclusions, identities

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
