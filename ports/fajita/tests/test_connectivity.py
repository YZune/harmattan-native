"""Offline ICD2 checks are separate from the retired radio experiments."""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from xml.etree import ElementTree as ET

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import connectivity as icd
from image import Tree
import probe_groups
import probes
import toolchain


class Connectivity(unittest.TestCase):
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
        for path in (icd.ICD, icd.WLAN, icd.BOARD, icd.PROVIDER, 'usr/lib/icd2/libicd_network_wlan.so',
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
