"""Host checks for the RM-696 ABI, board inputs and PR1.3 consumers."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from xml.etree import ElementTree as ET

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import image
import sensors


class Sensors(unittest.TestCase):
    def test_initial_and_changed_channels_per_open(self):
        with tempfile.TemporaryDirectory() as work:
            exe = Path(work)/'apds'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            Path(__file__).with_name('apds.c'), '-o', exe], check=True)
            subprocess.run([exe], check=True)

    def test_board_files(self):
        locked = json.loads((SRC/'inputs.json').read_bytes())['hardware']
        self.assertEqual(locked['apds']['source'], {k: image.file_sha(SRC/k)
                         for k in ('apds_sample.h', 'fajita_apds.c')})
        self.assertEqual({p for p in sensors.PACK if p.startswith('lib/firmware/')},
                         {sensors.FW+k for k in ('slpi.mbn', 'slpir.jsn', 'slpius.jsn')})
        trees = []
        for name, value in (('a', b''), ('a', b'1'), ('b', b'1')):
            tree = image.Tree()
            tree.file(sensors.ROOT+name, value)
            trees.append(sensors.registry(tree))
        self.assertEqual(len(set(trees)), 3)
        tree.file(sensors.ROOT+'tool', b'1', 0o755)
        self.assertRaises(ValueError, sensors.registry, tree)

    def test_context_keys(self):
        source = b'<provider>\n<key name="Screen.TopEdge"/>\n<key name="Screen.IsCovered"/>\n' \
                 b'<key name="Environment.IsDark"/>\n<key name="Environment.IsBright"/>\n</provider>'
        result = ET.fromstring(sensors.provider(source))
        self.assertEqual([key.get('name') for key in result], ['Environment.IsDark', 'Environment.IsBright'])

    def report(self):
        rows = ['DRIVER group=sensors count=2 errno=0', 'DSP slpi=1 rpc=1 reader=1',
                'DSP ssc light=1 changes=0 proximity=1 edges=0', 'SENSOR ready=1 wait=8123',
                'EXIT sensor-check=0', 'SENSOR client=meego lux=0 near=0 dark=1 bright=0']
        for role, (path, module) in sensors.CLIENTS.items():
            rows.append(f'OWNER {role} pid=87 uid=1000 gid=1000')
            rows.append(f'PROCESS {role} /{path} pid=87 QtGui=0 {module}=1 emulation=0')
        return '\n'.join(rows)+'\n'

    def test_steady_state_is_not_event_evidence(self):
        text = self.report()
        snapshot = sensors.check_runtime(text)
        self.assertFalse(snapshot['near'])
        self.assertTrue(snapshot['dark'])
        self.assertRaises(ValueError, sensors.require_events, snapshot)
        self.assertRaises(ValueError, sensors.check_runtime, text, lock_probe=True)
        for bad in [text.replace('ready=1', 'ready=0'), text.replace('sensor-check=0', 'sensor-check=7'),
                    text.replace('wait=8123', f'wait={sensors.START_SECONDS * 1000 + 1}'),
                    text+'SENSOR ready=1 wait=8123\n',
                    text.replace('near=0', 'near=2'), text.replace('lux=0', 'lux=10'),
                    text.replace('meego', 'dummy'), text.replace('reader=1', 'reader=0'),
                    text.replace('group=sensors', 'group=audio'), text.replace('proximity=1', 'proximity=0'),
                    text.replace('pid=87', 'pid=88', 2), text.replace('alsadaptor.so=1', 'alsadaptor.so=0'),
                    text+'EXIT sensord=1\n', text+'DSP slpi=1 rpc=0 reader=1\n', text+text]:
            self.assertRaises(ValueError, sensors.check_runtime, bad)

    def test_context_thresholds(self):
        for lux, dark, bright in ((9, 1, 0), (10, 0, 0), (290, 0, 0), (291, 0, 1)):
            with self.subTest(lux=lux):
                text = self.report().replace('lux=0 near=0 dark=1 bright=0',
                                             f'lux={lux} near=1 dark={dark} bright={bright}')
                self.assertTrue(sensors.check_runtime(text)['near'])
                for key, expected in [('dark', dark), ('bright', bright)]:
                    self.assertRaises(ValueError, sensors.check_runtime,
                                      text.replace(f'{key}={expected}', f'{key}={1-expected}'))

    def test_event_proof(self):
        text = self.report() + ('DSP ssc light=4 changes=2 proximity=5 edges=2\n'
                                'SENSOR observed changes=1 edges=2\n')
        sensors.require_events(sensors.check_runtime(text, lock_probe=True))
        self.assertRaises(ValueError, sensors.require_events, sensors.check_runtime(
            text.replace('observed changes=1 edges=2', 'observed changes=1 edges=1')))
        for bad in [text.replace('observed changes=1', 'observed changes=3'),
                    text.replace('light=4', 'light=2'), text.replace('sensor-check=0', 'sensor-check=1'),
                    text+'DSP ssc light=4 changes=3 proximity=5 edges=2\n',
                    text+'DSP ssc light=5 changes=2 proximity=4 edges=2\n',
                    text+'SENSOR observed changes=1 edges=2\n']:
            self.assertRaises(ValueError, sensors.check_runtime, bad)
