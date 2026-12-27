"""Offline ICD2 checks are separate from the retired radio experiments."""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import connectivity as icd
from image import Tree, sha
import device_mode
import probe_groups
import probes
import toolchain


class Connectivity(unittest.TestCase):
    def test_cellular_adapter(self):
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder)/'states'
            subprocess.run([toolchain.rustc(), '--edition=2024', '-Dwarnings', '--test',
                            SRC/'cellular/lib.rs', '-o', binary], check=True)
            subprocess.run([binary], check=True, capture_output=True)

    def test_cellular_uses_lock_and_only_reads_the_sim_and_network(self):
        self.assertEqual(probes.CASES['cellular'], probes.CASES['lock'])
        self.assertEqual(probe_groups.defines('cellular'),
                         ['-DPROBE_NAME="cellular"', '-DPROBE_CELLULAR=1',
                          '-DPROBE_CONNECTIVITY=1', '-DPROBE_LOCK=1'])
        rules = ET.Element('policy')
        icd.policy(rules, 'cellular')
        device_mode.restrict_bus(rules)
        self.assertFalse(rules.findall('allow[@send_destination="com.nokia.csd.CSNet"]'))
        icd.cellular_policy(rules)
        self.assertEqual({a.get('own') for a in rules.findall('allow[@own]')},
                         set(icd.SERVICES) | {'com.nokia.csd.'+name for name in
                                              ('SIM', 'GPRS', 'CSNet', 'ContextProvider')})
        entries = [a for a in rules.findall('allow[@send_destination]')
                   if a.get('send_destination').startswith('com.nokia.csd.')]
        self.assertEqual([a.get('send_member') for a in entries],
                         ['GetSIMStatus', 'GetHPLMN', 'Get', 'GetAll', 'Get', 'GetAll'])
        for rule in entries:
            target = rule.get('send_destination').split('.')[-1]
            self.assertEqual(rule.get('send_type'), 'method_call')
            self.assertEqual(rule.get('send_path'), '/com/nokia/csd/'+target.lower())
            self.assertIn(rule.get('send_interface'), ('com.nokia.csd.SIM', 'com.nokia.csd.SIM.Identity')
                          if target == 'SIM' else ('org.freedesktop.DBus.Properties',))
        self.assertIsNotNone(rules.find('deny[@send_member="req_radio_states_change"]'))

    def test_only_cellular_includes_the_unmodified_gprs_chain(self):
        for name in (None, 'connectivity', 'wlancond', 'cellular'):
            retail = Mock()
            icd.select(retail, name)
            files = {call.args[0][1:] for call in retail.include.call_args_list}
            extra = set(icd.CELLULAR) if name == 'cellular' else set()
            self.assertEqual(files, (set(icd.PINS)-set(icd.LIBRARIES)) | extra)
        self.assertEqual(len(icd.CELLULAR), 4)
        self.assertTrue(all('/GPRS/' in k or k == icd.CELL_PROVIDER or k.endswith('/libicd_network_gprs.so')
                            for k in icd.CELLULAR))

    def test_cellular_pixels_cover_home_lock_and_removal(self):
        icons = {'network4': (20, '', sha(bytes([1])*1200), sha(bytes([2])*1200)),
                 'no-simcard': (26, '', '', sha(bytes([3])*1560))}
        with patch.dict(icd.CELL_ICONS, icons):
            for key, color in (('home', 1), ('lock', 2), ('cancel', 2), ('unlocked', 1),
                               ('early', 1), ('locked_again', 3)):
                with self.subTest(key=key):
                    rgb = bytearray([color])*(480*854*3)
                    icd.check_cellular_icon(key, rgb)
                    # Change one channel on the right edge, including the
                    # six extra columns of the absent-SIM artwork.
                    rgb[3*(480*24+39+(26 if color == 3 else 20))-1] ^= 1
                    with self.assertRaises(ValueError):
                        icd.check_cellular_icon(key, rgb)
            for label in ('home', 'unexpected'):
                with self.assertRaises(ValueError):
                    icd.check_cellular_icon(label, b'')

    def test_offline_board(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            binary = root/'board'
            # Only the host test build accepts a fixture. The phone always reads /sys.
            subprocess.run([toolchain.rustc(), '--edition=2024', '-Dwarnings', '--test',
                            SRC/'connectivity.rs', '-o', binary], check=True)

            def put(file, data):
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(data)

            tree = root/'firmware/devicetree/base'
            put(tree/'compatible', b'oneplus,fajita\0qcom,sdm845\0')
            for node, name in [('remoteproc@4080000', 'sdm845-mss-pil'), ('ipa@1e40000', 'sdm845-ipa'),
                               ('wifi@18800000', 'wcn3990-wifi')]:
                put(tree/'soc@0'/node/'status', b'disabled\0')
                put(tree/'soc@0'/node/'compatible', ('qcom,'+name+'\0').encode())
            removed = tree/'reserved-memory/removed-region@88f00000'
            region = tree/'reserved-memory/rmtfs-region@f5b00000'
            put(removed/'reg', struct.pack('>QQ', 0x88f00000, 0x1c00000))
            put(region/'reg', struct.pack('>QQ', 0xf5b00000, 0x202000))
            for file in (removed/'no-map', region/'no-map', region/'qcom,use-guard-pages'):
                put(file, b'')
            put(region/'compatible', b'qcom,rmtfs-mem\0')
            put(region/'qcom,client-id', struct.pack('>I', 1))
            put(region/'qcom,vmid', struct.pack('>I', 15))
            export = root/'class/rmtfs/qcom_rmtfs_mem1'
            put(export/'client_id', b'1\n')
            put(export/'phys_addr', b'0x00000000f5b01000\n')
            put(export/'size', b'0x0000000000200000\n')
            (root/'module').mkdir()
            (root/'class/net/lo').mkdir(parents=True)
            subprocess.run([binary], cwd=root, check=True, capture_output=True)

    def test_isolation(self):
        self.assertEqual(probes.CASES['connectivity'], probes.CASES['lock'])
        self.assertEqual(probe_groups.defines('connectivity'),
                         ['-DPROBE_NAME="connectivity"', '-DPROBE_CONNECTIVITY=1', '-DPROBE_LOCK=1'])
        self.assertNotIn('-DPROBE_CONNECTIVITY=1', probe_groups.defines('lock'))
        rules = ET.Element('policy')
        icd.policy(rules)
        self.assertEqual([a.get('send_member') for a in rules.findall('allow[@send_type]')], ['state_req'])
        deny = rules.find('deny[@send_member="req_radio_states_change"]')
        self.assertEqual(deny.get('send_path'), '/com/nokia/mce/request')
        self.assertIsNone(rules.find('allow[@own="com.nokia.wlancond"]'))
        self.assertFalse(rules.findall('allow[@send_destination]'))
        tree = Tree()
        tree.file('init', b'')
        tree.file('bin/bus-check', b'')
        icd.verify(tree, {})
        for path in (icd.ICD, icd.WLAN, icd.BOARD, icd.PROVIDER, *icd.CELLULAR, 'bin/cellular',
                     'usr/lib/icd2/libicd_network_wlan.so',
                     'home/user/.gconf/system/osso/connectivity/IAP/example/%gconf.xml'):
            tree.file(path, b'')
            with self.assertRaises(ValueError):
                icd.verify(tree, {})
            del tree.rows[path]

    def test_wlancond_has_no_station_or_connection_permission(self):
        self.assertEqual(probe_groups.defines('wlancond'),
                         ['-DPROBE_NAME="wlancond"', '-DPROBE_WLANCOND=1',
                          '-DPROBE_CONNECTIVITY=1', '-DPROBE_LOCK=1'])
        rules = ET.Element('policy')
        icd.policy(rules, 'wlancond')
        self.assertIsNotNone(rules.find('allow[@own="com.nokia.wlancond"]'))
        self.assertFalse(rules.findall('allow[@send_destination]'))
        self.assertEqual([a.get('send_member') for a in rules.findall('allow[@send_type]')], ['state_req'])
        self.assertEqual(tuple(icd.CONTROL), ('rfkill', 'cfg80211'))
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ValueError, 'need the pinned'):
                icd.install_control(Tree(), Path(folder))
            wrong = Path(folder)/'net/rfkill/rfkill.ko'
            wrong.parent.mkdir(parents=True)
            wrong.write_bytes(b'wrong module')
            with self.assertRaisesRegex(ValueError, 'wrong offline'):
                icd.install_control(Tree(), Path(folder))

    def test_no_phy_is_distinct_from_online_and_version_only(self):
        lines = self.evidence().splitlines()
        lines[3:3] = ['module /rfkill.ko loaded', 'module /cfg80211.ko loaded',
                      '[OK] PR1.3 wlancond rc=0', 'ICD_WLAN foreground=1 exit=1 blocked=no-interface']
        lines[-2] = lines[-2].replace('drivers=0', 'nl80211=1 phy=0')
        lines[-1] = lines[-1].replace('connectivity', 'wlancond')
        text = '\n'.join(lines).replace('nl80211=0', 'nl80211=1')
        result = icd.check_runtime(text, 'wlancond')
        self.assertEqual((result['wlancond'], result['active']), ('no-interface', 0))
        with self.assertRaises(ValueError):
            icd.check_runtime(text)
        for token in ('rfkill.ko', 'cfg80211.ko', 'exit=1', 'no-interface', 'phy=0', 'nl80211=1'):
            with self.subTest(token=token), self.assertRaises(ValueError):
                icd.check_runtime(text.replace(token, 'changed', 1), 'wlancond')
        with self.assertRaises(ValueError):
            icd.check_runtime(self.evidence(), 'wlancond')

    @staticmethod
    def evidence():
        board = 'BOARD mss=disabled ipa=disabled wcn=disabled rmtfs=guarded drivers=0 net=lo\n'
        report = '[OK] PR1.3 board before rc=0\nICD_VERSION wlancond=4.0.105+0m8\n'+board
        for stage in ('before', 'after'):
            if stage == 'after':
                report += 'UI_TEST image=0 label=home front=home\nUI_TEST image=5 label=zero front=calc\n'
                report += 'ICD_NAMESPACE pid=44 isolated=1\n'
                for role, module in [('Connectivity', 'libconnsettings.so.0'),
                                     *(('Icd_network_'+n, 'libicd_network_'+n+'.so') for n in icd.NETWORK),
                                     *(('Icd_policy_'+n, 'libicd_policy_'+n+'.so') for n in icd.POLICIES)]:
                    report += f'PROCESS {role} /usr/sbin/icd2 pid=44 QtGui=0 {module}=1 emulation=0\n'
                    report += f'OWNER {role} pid=44 uid=1000 gid=1000\n'
            report += f'[OK] PR1.3 ICD {stage} rc=0\nICD_NETLINK nlctrl=1 nl80211=0\n'
            report += ''.join(f'ICD_BUS {name} pid=44 other=0\n' for name in icd.SERVICES)
            report += f'ICD {stage} active=0 wlancond=0 context=disconnected\n'
        return report+'[OK] PR1.3 board after rc=0\n'+board+'WM probe=connectivity ms=27369\n'

    def test_cellular_evidence_links_observers_and_disconnected_icd(self):
        report = self.evidence().replace('WM probe=connectivity', 'UI_TEST image=6 label=locked_again front=calc\n'
                                        'WM probe=cellular')
        report = report.replace('[OK] PR1.3 ICD before', (
            '[OK] PR1.3 cellular ready rc=0\nCELL ready pid=43 system=4 session=0\n'
            '[OK] PR1.3 cellular before rc=0\n'
            'CELL GPRS GetAll pid=44\n'
            'CELL before pid=43 states=19 sim=1/4/5/0 owner_change=1 stale=0 home=4 packet=0\n'
            '[OK] PR1.3 ICD before'))
        report = report.replace('PROCESS Icd_policy_merge', (
            'PROCESS Icd_network_gprs /usr/sbin/icd2 pid=44 QtGui=0 libicd_network_gprs.so=1 emulation=0\n'
            'OWNER Icd_network_gprs pid=44 uid=1000 gid=1000\nPROCESS Icd_policy_merge'))
        report = report.replace('[OK] PR1.3 ICD after', (
            'CELL_NAMESPACE pid=43 isolated=1\n'
            'PROCESS Cellular /bin/cellular pid=43 QtGui=0 libcontextprovider.so.0=1 emulation=0\n'
            'OWNER Cellular pid=43 uid=1000 gid=1000\n[OK] PR1.3 cellular after rc=0\n'
            'CELL after pid=43 states=3 home=4 loss=0 absent=0 packet=0\n[OK] PR1.3 ICD after'))
        check = icd.check_runtime(report, 'cellular')
        self.assertEqual(check['network_modules'], 6)
        self.assertEqual(check['cellular']['checkpoints'], 22)
        self.assertFalse(check['cellular']['packet_data'])
        for old, new in [('pid=43', 'pid=44'), ('session=0', 'session=1'), ('system=4', 'system=3'),
                         ('GetAll pid=44', 'GetAll pid=43'), ('owner_change=1', 'owner_change=0'),
                         ('stale=0', 'stale=1'), ('packet=0', 'packet=1'),
                         ('sim=1/4/5/0', 'sim=1/5/4/0'), ('libicd_network_gprs.so=1', 'libicd_network_gprs.so=0'),
                         ('image=6 label=locked_again', 'image=6 label=lock'),
                         ('states=19', 'states=18'), ('states=3', 'states=2'), ('absent=0', 'absent=4'),
                         ('pid=43 isolated=1', 'pid=43 isolated=0'), ('context=disconnected', 'context=connected'),
                         ('cellular after rc=0', 'cellular after rc=45')]:
            with self.subTest(old=old), self.assertRaises(ValueError):
                icd.check_runtime(report.replace(old, new), 'cellular')
        for suffix in ('CELL failed step=0\n', 'EXIT cellular=0\n', 'CELL ready pid=43 system=4 session=0\n'):
            with self.assertRaises(ValueError):
                icd.check_runtime(report+suffix, 'cellular')
        with self.assertRaises(ValueError):
            icd.check_runtime(report, 'connectivity')
        with self.assertRaises(ValueError):
            icd.check_runtime(self.evidence(), 'cellular')

    def test_requires_same_process_and_two_offline_observations(self):
        report = self.evidence()
        self.assertTrue(icd.check_runtime(report)['offline'])
        for token in ('mss=disabled', 'rmtfs=guarded', 'net=lo', 'nlctrl=1', 'nl80211=0', 'ICD before',
                      'ICD after', 'active=0', 'wlancond=0', 'other=0', 'pid=44', 'uid=1000', 'emulation=0',
                      'libicd_network_wlan.so=1', 'libicd_network_ipv4.so=1', 'com.nokia.icd2.context',
                      'libicd_policy_always_online.so=1', 'isolated=1', 'context=disconnected',
                      'org.freedesktop.NetworkManager', 'wlancond=4.0.105+0m8', 'image=5 label=zero'):
            with self.subTest(token=token), self.assertRaises(ValueError):
                icd.check_runtime(report.replace(token, 'invalid', 1))
        before = report.index('[OK] PR1.3 ICD before')
        net = report.index('ICD_NAMESPACE')
        after = report.index('[OK] PR1.3 ICD after')
        swapped = report[:before]+report[net:after]+report[before:net]+report[after:]
        for bad in (report+report, report+'EXIT icd2=0\n', report+'BOARD rejected=driver\n', swapped,
                    report+'ICD_BUS extra pid=44 other=0\n', report+'[FAIL] PR1.3 ICD after rc=1\n'):
            with self.assertRaises(ValueError):
                icd.check_runtime(bad)


if __name__ == '__main__':
    unittest.main()
