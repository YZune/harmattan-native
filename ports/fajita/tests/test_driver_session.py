# SPDX-License-Identifier: GPL-2.0-only
"""Retained display revisions must outlive their own acknowledgement."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import driver_checks
import driver_update
import live_session
import panel_dev

REPORT = """PANEL_EPOCHS 0,10,50,10,30,1,1,0,0,2,4,3,0,384;1,50,400040,53,400032,0,0,0,0,0,3,3,0,384;0,400040,0,400045,400050,0,0,0,0,0,1,1,0,384
DRIVER_REV loaded=1 prior=0 us=47
DRIVER_REV selected=1 us=52
DRIVER_REV accepted=1 page=1 us=62 proof=1,55,55,1,1,0,384,0
DRIVER_REV retired=0 current=1 us=64
DRIVER_REV loaded=0 prior=1 us=400022
DRIVER_REV held=1 page=2 us=400036 proof=1,55,400031,3,3,0,384,350000
DRIVER_REV selected=0 us=400042
DRIVER_REV accepted=0 page=3 us=400056
DRIVER_REV retired=1 current=0 us=400059
"""


class DriverSession(unittest.TestCase):
    def check(self, text, restart=False):
        rows = [dict(verified=45, done=65, seq=1, target='driver')]
        events = [dict(kind='page', read_us=t, us=t+2) for t in (57, 400033, 400052)]
        driver_checks.check(text, panel_dev.check(text, live=True), rows,
                            dict(verified=400020, done=400060), events, restart)
        return rows[0]

    def test_activation(self):
        r = self.check(REPORT)
        self.assertEqual((r['external'], r['resident_us'], r['middle_us']), (3, 399990, 350000))
        for a, b in [('held=1', 'held=0'), ('page=2', 'page=1'), ('400031', '400010'),
                     ('400031,3,3', '400031,1,1'), ('400040,0,400045', '400041,0,400045'),
                     ('350000', '150'), ('retired=1', 'retired=2'), ('400022', '400032'),
                     ('selected=1', 'selected=0'), ('page=3', 'page=4'), ('0,384,0', '1,384,0')]:
            with self.subTest(a=a), self.assertRaises(ValueError):
                self.check(REPORT.replace(a, b))

    def test_all_six_operations(self):
        with self.assertRaises(ValueError):
            self.check(REPORT, True)
        switched = REPORT.replace('0,0,0,0,0,3,3', '1,1,1,1,1,3,3')
        with self.assertRaises(ValueError):
            self.check(switched)
        with self.assertRaises(ValueError):
            self.check(switched.replace('selected=1 us=52', 'selected=1 us=52\nDRIVER_REV cycle=1 start=52 end=53'), True)

    def test_separate_receiver(self):
        key, nonce = bytes(32), bytes(16)
        packet = live_session.encode(key, nonce, 1, 5, bytes(1024), b'X'*32)
        for mode in live_session.DRIVERS:
            self.assertEqual(live_session.decode(mode, key, nonce, 1, packet)[0], 5)
        for mode in ('display', 'kernel', 'link'):
            with self.assertRaises(ValueError):
                live_session.decode(mode, key, nonce, 1, packet)
        for kind in (1, 2, 3, 6, 4):
            with self.assertRaises(ValueError):
                live_session.decode('driver', key, nonce, 1,
                                    live_session.encode(key, nonce, 1, kind, bytes(1024), b'X'*32))

    def test_interactive_pages(self):
        text = """DRIVER_DESK paired=1
DCS phase=settled seq=4
LIVE opened=desk nonce=x
DRIVER_PAGE page=101 read=57 done=59 clock=0
DRIVER_PAGE page=102 read=400033 done=400035 clock=0
DRIVER_PAGE page=104 read=400052 done=400054 clock=0
DRIVER_END us=400100
END status=0 updates=105 errors=0
"""
        pages, end = driver_checks.desktop(text, 46, 1)
        locked = text.replace('DRIVER_PAGE page=102', 'STANDBY visible=1\nDRIVER_PAGE page=102')
        locked = locked.replace('400035 clock=0', '400035 clock=1').replace('400054 clock=0', '400054 clock=1')
        self.assertTrue(driver_checks.desktop(locked, 46, 1)[0][102]['standby'])
        self.assertEqual((list(pages), end), ([101, 102, 104], 400100))
        for a, b in [('104', '106'), ('102', '101'), ('400100', '400053'), ('57', '20'),
                     ('clock=0', 'clock=1'), ('DRIVER_PAGE', 'DRIVER'), ('DRIVER_DESK', 'UI_CHECK')]:
            with self.assertRaises(ValueError):
                driver_checks.desktop(text.replace(a, b), 46, 1)

    def test_source_boundary(self):
        body = b'#include "panel_context.h"\n'+b''.join(b'static const '+k+b';\n' for k in panel_dev.TABLES)
        driver_update.review(body)
        for bad in [body+body, body+b'#include "binding.c"', body+b'module_init(other);',
                    body+b'mipi_dsi_attach(dsi);', body+b'\0', body[:57]]:
            with self.assertRaises(ValueError):
                driver_update.review(bad)
        for bad in (0, 9):
            with self.assertRaises(ValueError):
                driver_update.name(bad)
