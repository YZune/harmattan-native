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
    def test_input_units_and_apds_channels_per_open(self):
        with tempfile.TemporaryDirectory() as work:
            for name in ('apds', 'accel'):
                exe = Path(work)/name
                subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                                Path(__file__).with_name(name+'.c'), '-o', exe], check=True)
                subprocess.run([exe], check=True)

    def test_board_files(self):
        locked = json.loads((SRC/'inputs.json').read_bytes())['hardware']
        for name in ('apds', 'accel'):
            self.assertEqual(locked[name]['source'], {k: image.file_sha(SRC/k)
                             for k in (name+'_sample.h', 'fajita_'+name+'.c')})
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

    def test_held_sample_selection(self):
        with tempfile.TemporaryDirectory() as work:
            exe = Path(work)/'evidence'
            subprocess.run(['c++', '-std=c++98', '-Wall', '-Wextra', '-Werror',
                            Path(__file__).with_name('pose_evidence.cpp'), '-o', exe], check=True)
            subprocess.run([exe], check=True)

    def test_context_keys(self):
        keys = ['Screen.TopEdge', 'Screen.IsCovered', 'Position.IsFlat', 'Position.Stable',
                'Position.Shaky', 'Environment.IsDark', 'Environment.IsBright']
        source = ('<provider>\n' + ''.join(f'<key name="{name}"/>\n'
                  for name in keys + ['Location.Heading']) + '</provider>').encode()
        result = ET.fromstring(sensors.provider(source))
        self.assertEqual([key.get('name') for key in result], keys)

    def report(self):
        rows = ['DRIVER group=sensors count=3 errno=0', 'DSP slpi=1 rpc=1 reader=1',
                'DSP ssc light=1 changes=0 proximity=1 edges=0', 'SENSOR ready=1 wait=8123',
                'DSP accel samples=60', 'SENSOR desktop=270 window=270',
                'SENSOR pose=5 side=1 flat=1 covered=0 mg=-4,27,980',
                'SENSOR accel=10 turns=0 sides=0 stability=0',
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
        self.assertEqual(snapshot['orientation']['history'][0]['pose'], 'FaceUp')
        self.assertRaises(ValueError, sensors.require_orientation_events, snapshot)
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

    def test_orientation_path(self):
        text = self.report()
        for bad in (text.replace('count=3', 'count=2'), text.replace('samples=60', 'samples=0'),
                    text+'DSP accel samples=60\n', text+'DSP accel samples=50\n',
                    text.replace('accel=10', 'accel=1'), text.replace('turns=0', 'turns=2'),
                    text.replace('side=1', 'side=0'), text.replace('flat=1', 'flat=0'),
                    text.replace('covered=0', 'covered=1'), text.replace('pose=5', 'pose=0'),
                    text.replace('-4,27,980', '0,0,0'), text.replace('27,980', '27,-980'),
                    text.replace('mg=-4', 'mg=-16001'), text.replace('desktop=270', 'desktop=-1'),
                    text.replace('window=270', 'window=360'), text+'SENSOR desktop=0 window=0\n',
                    text.replace('liborientationinterpreter.so=1', 'liborientationinterpreter.so=0'),
                    text.replace('libaccelerometerchain.so=1', 'libaccelerometerchain.so=0'),
                    text.replace('libcontextsensor.so=1', 'libcontextsensor.so=0')):
            self.assertRaises(ValueError, sensors.check_runtime, bad)

    def test_pose_axes_and_top_edges(self):
        base = 'pose=5 side=1 flat=1 covered=0 mg=-4,27,980'
        for pose, side, axes in ((1, 1, '0,1000,0'), (2, 2, '0,-1000,0'),
                                 (3, 3, '-1000,0,0'), (4, 4, '1000,0,0'),
                                 (5, 4, '0,0,1000'), (6, 2, '0,0,-1000')):
            with self.subTest(pose=pose):
                row = f'pose={pose} side={side} flat={int(pose >= 5)} covered={int(pose == 6)} mg={axes}'
                text = self.report().replace(base, row)
                sensors.check_runtime(text)
                if pose <= 4:
                    self.assertRaises(ValueError, sensors.check_runtime,
                                      text.replace(f'side={side}', f'side={side%4+1}'))

    def test_hands_on_orientation_proof(self):
        upright = 'SENSOR pose=1 side=1 flat=0 covered=0 mg=11,982,-5\n'
        horizontal = 'SENSOR pose=4 side=4 flat=0 covered=0 mg=971,-40,-9\n'
        text = self.report().replace('turns=0 sides=0', 'turns=3 sides=2') + upright + horizontal + upright
        self.assertRaises(ValueError, sensors.require_orientation_events, sensors.check_runtime(text))
        text += 'SENSOR observed changes=0 edges=0\n'
        sensors.require_orientation_events(sensors.check_runtime(text))
        for bad in (text.replace('mg=971', 'mg=-971'), text.replace('mg=971', 'mg=200'),
                    text.replace('side=4', 'side=2'), text.replace('pose=4', 'pose=3'),
                    text.replace('mg=11,982', 'mg=11,-982', 1)):
            self.assertRaises(ValueError, sensors.require_orientation_events, sensors.check_runtime(bad))
        self.assertRaises(ValueError, sensors.check_runtime, text.replace(horizontal, ''))

    def test_return_to_portrait_after_context_catches_up(self):
        # The first manual run saw 805 mg before the edge switched, then
        # only 610 mg on the first sample with the new edge.
        raw = self.report().replace('turns=0 sides=0', 'turns=3 sides=2') + (
            'SENSOR pose=1 side=1 flat=0 covered=0 mg=-58,904,446\n'
            'SENSOR pose=4 side=4 flat=0 covered=0 mg=1016,-11,78\n'
            'SENSOR pose=1 side=4 flat=0 covered=0 mg=-200,805,693\n'
            'SENSOR pose=1 side=1 flat=0 covered=0 mg=-117,610,787\n')
        end = 'SENSOR observed changes=0 edges=0\n'
        self.assertRaises(ValueError, sensors.require_orientation_events, sensors.check_runtime(raw+end))
        held = 'SENSOR held=1 side=1 age=717 mg=4,977,42\n'
        result = sensors.check_runtime(raw+held+end)
        sensors.require_orientation_events(result)
        history = result['orientation']['history']
        self.assertEqual((len(history), history[-1]['mg'][1], history[-1]['held_mg'][1]), (5, 610, 977))
        for bad in (held+raw, raw+held+held, raw+held.replace('age=717', 'age=249'),
                    raw+held.replace('side=1', 'side=4'), raw+held.replace('held=1', 'held=4'),
                    raw+held.replace(',977,', ',799,'), raw+held.replace(',977,', ',-977,'),
                    raw+held.replace('4,977', '960,977'), raw.replace('accel=10', 'accel=5')+held,
                    raw.replace('EXIT sensor-check=0', '')+held):
            self.assertRaises(ValueError, sensors.check_runtime, bad+end)

    def test_both_turns_in_physical_order(self):
        def exercise(order, missing=None):
            text = self.report().replace('turns=0 sides=0', 'turns=5 sides=4').replace('accel=10', 'accel=20')
            for i, pose in enumerate(order):
                axes = {1: '0,1019,0', 4: '987,93,-114', 3: '-1014,16,104'}[pose]
                text += f'SENSOR pose={pose} side={pose} flat=0 covered=0 mg={axes}\n'
                if i != missing:
                    text += f'SENSOR held={pose} side={pose} age=800 mg={axes}\n'
            return sensors.check_runtime(text+'SENSOR observed changes=0 edges=0\n')

        correct = (1, 4, 1, 3, 1)
        sensors.require_orientation_events(exercise(correct), both_turns=True)
        for bad in (exercise((1, 3, 1, 4, 1)), exercise((1, 4, 1, 4, 1)), exercise(correct, missing=3)):
            sensors.require_orientation_events(bad)
            self.assertRaises(ValueError, sensors.require_orientation_events, bad, both_turns=True)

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
                    text+'SENSOR mismatch device=0,0 qt=-1,0 context=1,0\n',
                    text+'DSP ssc light=4 changes=3 proximity=5 edges=2\n',
                    text+'DSP ssc light=5 changes=2 proximity=4 edges=2\n',
                    text+'SENSOR observed changes=1 edges=2\n']:
            self.assertRaises(ValueError, sensors.check_runtime, bad)
