"""The base driver must go through the same synchronous callbacks as updates."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import panel_dev as panel

BASE = '0,10,0,10,50,1,1,0,0,2,4,3,0,384'


class PanelDriver(unittest.TestCase):
    def test_owner(self):
        text = 'PANEL_EPOCHS '+BASE+'\n'
        self.assertEqual(panel.check(text)[0]['brightness'], 4)
        for bad in ('', text*2, text.rstrip()+';'+BASE+'\n'):
            with self.assertRaises(ValueError):
                panel.check(bad)

    def test_malformed_and_inactive_driver(self):
        for index, value in enumerate([1, 0, 100, 2, 9, 0, 0, 1, 1, 0, 0, 0, 1, 1024]):
            row = BASE.split(',')
            row[index] = str(value)
            with self.assertRaises(ValueError):
                panel.history(','.join(row))
        for bad in (BASE+',0', BASE[2:], BASE+'x', BASE+';'):
            with self.assertRaises(ValueError):
                panel.history(bad)

    def test_six_driver_operations(self):
        row = '0,10,0,10,50,2,2,1,1,2,6,5,0,384'
        text = ('DCS phase=online seq=1\nPANEL_CYCLE elapsed=780 prepared=2 enabled=2\n'
                'DCS phase=warm seq=2\nDEVICES_SAMPLED\nPANEL_EPOCHS '+row+'\n')
        self.assertEqual(panel.check(text, True)[0]['disable'], 1)
        with self.assertRaises(ValueError):
            panel.check(text)
        for a, b in [('780', '340'), ('prepared=2', 'prepared=1'), ('warm', 'cold'), (row, BASE),
                     (',1,1,2,', ',1,0,2,'), ('PANEL_CYCLE', 'NO_CYCLE')]:
            with self.assertRaises(ValueError):
                panel.check(text.replace(a, b), True)
