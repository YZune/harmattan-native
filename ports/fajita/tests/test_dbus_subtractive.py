"""Host checks for subtractive retail D-Bus policy translation and safety denies."""
from pathlib import Path
import sys
import unittest
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.pr13 import dbus_subtractive, exclusions

SYSTEM_XML = b"""<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>system</type>
  <user>messagebus</user>
  <servicehelper>/usr/lib/dbus-1.0/dbus-daemon-launch-helper</servicehelper>
  <syslog/>
  <standard_system_servicedirs/>
  <listen>unix:path=/var/run/dbus/system_bus_socket</listen>
  <policy context="default">
    <deny own="*"/>
    <deny send_type="method_call"/>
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
</busconfig>
"""

AEGIS_POLICY = b"""<busconfig>
  <policy context="default">
    <deny own="com.nokia.mce"/>
  </policy>
  <policy creds="mce::mce">
    <allow own="com.nokia.mce"/>
  </policy>
</busconfig>
"""


class DbusSubtractiveTests(unittest.TestCase):
    def test_translate_aegis_creds_to_default(self):
        out = dbus_subtractive.translate_aegis_policy(AEGIS_POLICY, source_path='etc/dbus-1/system.d/aegis.mce.conf')
        root = ET.fromstring(out)
        policies = root.findall('policy')
        self.assertEqual(len(policies), 2)
        self.assertTrue(all('creds' not in p.attrib and p.get('context') == 'default' for p in policies))
        self.assertIsNotNone(policies[1].find('allow[@own="com.nokia.mce"]'))

    def test_system_local_safety_denies_offline_and_online(self):
        offline = ET.fromstring(dbus_subtractive.build_system_local_conf(offline=True))
        self.assertIsNotNone(offline.find('policy[@user="root"]/allow[@own="com.nokia.startup.signal"]'))
        self.assertIsNotNone(offline.find('policy[@user="pulse"]/allow[@own="org.pulseaudio.Server"]'))
        for svc in ('com.nokia.bme', 'com.nokia.usb_moded', 'com.nokia.simlock', 'com.nokia.package_manager'):
            self.assertIsNotNone(offline.find(f'policy[@context="default"]/deny[@own="{svc}"]'))
        self.assertIsNotNone(offline.find('policy[@context="default"]/deny[@send_member="req_shutdown"]'))
        self.assertIsNotNone(offline.find('policy[@context="default"]/deny[@send_member="req_radio_states_change"]'))
        self.assertIsNotNone(offline.find('policy[@context="default"]/deny[@send_destination="com.nokia.wlancond"]'))

        online = ET.fromstring(dbus_subtractive.build_system_local_conf(offline=False))
        self.assertIsNotNone(online.find('policy[@context="default"]/deny[@send_member="req_shutdown"]'))
        self.assertIsNone(online.find('policy[@context="default"]/deny[@send_member="req_radio_states_change"]'))

    def test_project_dbus_tree_excludes_and_translates(self):
        excluded_path = next(iter(exclusions.EXCLUDED_DBUS_SYSTEM_CONFS))
        retail = {
            dbus_subtractive.SYSTEM_CONF: SYSTEM_XML,
            dbus_subtractive.SESSION_CONF: SESSION_XML,
            'etc/dbus-1/system.d/aegis.mce.conf': AEGIS_POLICY,
            excluded_path: AEGIS_POLICY,
            'etc/dbus-1/session.d/aegis.tracker.conf': AEGIS_POLICY,
            'etc/dbus-1/system.d/plain.conf': b'<busconfig><policy context="default"><allow own="x.y"/></policy></busconfig>',
        }
        projected = dbus_subtractive.project_dbus_tree(retail, offline=True)
        self.assertIn(dbus_subtractive.SYSTEM_CONF, projected)
        self.assertIn(dbus_subtractive.SYSTEM_LOCAL, projected)
        self.assertIn(dbus_subtractive.SESSION_CONF, projected)
        self.assertIn(dbus_subtractive.SESSION_LOCAL, projected)
        self.assertIn('etc/dbus-1/system.d/aegis.mce.conf', projected)
        self.assertIn('etc/dbus-1/session.d/aegis.tracker.conf', projected)
        self.assertNotIn(excluded_path, projected)
        self.assertNotIn('etc/dbus-1/system.d/plain.conf', projected)

        sys_root = ET.fromstring(projected[dbus_subtractive.SYSTEM_CONF])
        self.assertIsNone(sys_root.find('user'))
        self.assertIsNone(sys_root.find('servicehelper'))
        self.assertIsNone(sys_root.find('syslog'))
        self.assertIsNone(sys_root.find('include[@if_selinux_enabled]'))

        sess_root = ET.fromstring(projected[dbus_subtractive.SESSION_CONF])
        self.assertIsNotNone(sess_root.find('includedir[.="session.d"]'))
        self.assertIsNotNone(sess_root.find('include[.="session-local.conf"]'))

    def test_malformed_xml_rejected(self):
        with self.assertRaises(ValueError):
            dbus_subtractive.translate_aegis_policy(b'<broken', source_path='bad.conf')


if __name__ == '__main__':
    unittest.main()
