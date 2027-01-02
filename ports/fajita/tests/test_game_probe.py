"""Reject incomplete, cross-process or static Free with Magic evidence."""
from pathlib import Path
import sys
import unittest

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import angrybirds
import build
import game_probe
import probes
import retail_ui


class GameProbe(unittest.TestCase):
    labels = probes.CASES['angrybirds'][1].split()[1:-1]
    frames = dict(startup=dict(body='first'), menu=dict(window='a99', body='second'))

    def setUp(self):
        rows = []
        for role, (program, module) in game_probe.CLIENTS.items():
            rows.extend((f'PROCESS {role} /{program} pid=35 QtGui=1 {module}=1 emulation=0',
                         f'OWNER {role} pid=35 uid=1000 gid=1000'))
        rows.append('UI_TEST image=4 label=game_scrolled front=home')
        rows.extend(f'WM game={key} pid=35' for key in self.labels)
        rows.extend(('AUDIO flow written=9600 hw=8640 app=9600 state=3 peak=256',
                     'AUDIO gaps=0 interrupted=0',
                     '[OK] PR1.3 game playback rc=0',
                     'GAME stream=7 client=5 sink=0 rate=16000 channels=1 mute=0',
                     'GAME playback_pid=35',
                     '[OK] PR1.3 game owner rc=0', '35',
                     'GAMEGL APPGLES hub=1',
                     'GAMEGL APPGLES worker=52 app=35',
                     'GAMEGL APPGLES start worker=52 app=35',
                     'GAMEGL GLES worker=52 texture_image=1',
                     'GAMEGL GLES worker=52 linear=1 bgra=1',
                     'GAMEGL GLES worker=52 renderer=FD630 size=854x480 pixel=ok'))
        for swaps in (1, 2, 3, 10, 100, 200):
            uploads = 2 if swaps < 100 else 37
            rows.append(f'GAMEGL GLES worker=52 swaps={swaps} draws={swaps*2} uploads={uploads} programs=5 errors=0')
        rows.extend(('WM leave=angrybirdsfreemagic id=a99 mapped=1', 'UI_TEST image=13 label=final_home front=home'))
        self.text = '\n'.join(rows)+'\n'

    def check(self, text):
        retail_ui.client_owners(text, game_probe.CLIENTS)
        return game_probe.check_flow(text, self.frames, self.labels)

    def test_original_service_on_every_new_desktop(self):
        base = build.session_bus(True, True, extended=True, game=False)
        game = build.session_bus(True, True, extended=True)
        self.assertNotIn(angrybirds.BUS_NAME.encode(), base)
        self.assertEqual(game.count(b'<allow own="'+angrybirds.BUS_NAME.encode()+b'"/>'), 1)

    def test_one_client_must_own_the_window_bus_sound_and_graphics(self):
        self.assertEqual(self.check(self.text)['swaps'], 200)
        for old, new in (
            ('OWNER GameGL pid=35', 'OWNER GameGL pid=33'), ('uid=1000', 'uid=0'),
            ('GamePolicy /opt/', 'GamePolicy /usr/'), ('libQtConnectivity.so.1=1', 'libQtConnectivity.so.1=0'),
            ('WM game=flight pid=35', 'WM game=flight pid=42'), ('\n35\n', '\n37\n'),
            ('[OK] PR1.3 game owner', '[FAIL] PR1.3 game owner'), ('[OK]', '[FAIL]'),
            ('playback_pid=35', 'playback_pid=77'), ('mute=0', 'mute=1'), ('peak=256', 'peak=0'),
            ('gaps=0', 'gaps=1'), ('mapped=1', 'mapped=0'), ('app=35', 'app=13'),
            ('start worker=52', 'start worker=53'), ('FD630', 'unknown'), ('swaps=10 ', 'swaps=11 '),
            ('draws=400', 'draws=1'), ('uploads=37', 'uploads=0'), ('errors=0', 'errors=1'),
        ):
            with self.subTest(old=old), self.assertRaises(ValueError):
                self.check(self.text.replace(old, new, 1))
        for extra in ('GAMEGL TRUNCATED', 'GAMEGL INVALID', 'WM game=stage pid=35',
                      'GAME playback_pid=35', 'GAMEGL APPGLES hub=1', 'GAMEGL GLES worker=52 error=1'):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                self.check(self.text+extra+'\n')
        with self.assertRaises(ValueError):
            game_probe.check_flow(self.text, self.frames | dict(startup=self.frames['menu']), self.labels)

    def test_reject_blank_gameplay_or_wrong_dimensions(self):
        blank = bytes(854*1440)
        for label in self.labels:
            with self.subTest(label=label):
                self.assertRaises(ValueError, game_probe.check_frame, label, blank, '')
                self.assertRaises(ValueError, game_probe.check_frame, label, blank[:-1], '')

    def test_allows_unrelated_prestarted_worker_in_hub_log(self):
        other = '\n'.join((
            'GAMEGL APPGLES worker=50 app=20',
            'GAMEGL APPGLES start worker=50 app=20',
            'GAMEGL GLES worker=50 texture_image=1',
            'GAMEGL GLES worker=50 linear=1 bgra=1',
            'GAMEGL GLES worker=50 renderer=FD630 size=854x480 pixel=ok',
        )) + '\n'
        combined = self.text.replace('GAMEGL APPGLES hub=1\n', 'GAMEGL APPGLES hub=1\n' + other, 1)
        self.assertEqual(self.check(combined)['swaps'], 200)
        for bad in (
            combined + 'GAMEGL APPGLES hub=1\n',
            combined + 'GAMEGL GLES worker=50 swaps=1 draws=1 uploads=1 programs=1 errors=1\n',
            combined + 'GAMEGL UNEXPECTED\n',
        ):
            with self.subTest(bad=bad.splitlines()[-1]), self.assertRaises(ValueError):
                self.check(bad)
