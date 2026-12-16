"""The paired haptics probe must prove both PR1.3 routes all the way to the driver."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import feedback
import image
import packages
import retail_ui
import sysuid
import vibra


def capture():
    rows = ['VIBRA preparing', 'module /fajita_vibra.ko loaded', 'VIBRA device=1']
    pids = {}
    clients = feedback.CLIENTS | {'Policy': sysuid.CLIENTS['Policy'],
                                  'Keyboard': retail_ui.KEYBOARD_CLIENTS['Keyboard'],
                                  'KeyboardFeedback': ('usr/bin/meego-im-uiserver', 'libmeegofeedback.so.0')}
    for role, (path, module) in clients.items():
        pid = pids.setdefault(path, 101+len(pids))
        qt = int(path == 'usr/bin/meego-im-uiserver')
        rows += [f'PROCESS {role} /{path} pid={pid} QtGui={qt} {module}=1 emulation=0',
                 f'OWNER {role} pid={pid} uid=1000 gid=1000']
    pid = pids['usr/sbin/immvibed']
    for phase, nr, on in [('initial', 0, 0), ('unlocked', 2, 1), ('notification', 8, 3),
                          ('note', 9, 4), ('text', 33, 8), ('final', 36, 9)]:
        if phase == 'notification':
            rows.append('EXIT ngf-check=0')
        rows.append(f'VIBRA {phase} pid={pid} slots=32 requests={nr} starts={on} stops={on} '
                    f'peak={12 if on else 0} active=0 errors=0')
    return '\n'.join(rows+['FEEDBACK request=1 reply=1 player=1 maps=1'])+'\n'


class Haptics(unittest.TestCase):
    def test_board_source_and_cycles(self):
        pin = json.loads((SRC/'inputs.json').read_bytes())['hardware']['vibra']
        self.assertEqual(pin['source'], {p: image.file_sha(SRC/p) for p in ('vibra_ff.h', 'vibra_wave.h')})
        self.assertRaisesRegex(ValueError, 'wrong SDM845', vibra.adapt, b'changed', pin)
        with tempfile.TemporaryDirectory() as work:
            exe = Path(work)/'vibra'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            Path(__file__).with_name('vibra.c'), '-o', exe], check=True)
            subprocess.run([exe], check=True)

    def test_offline_policy_and_assets(self):
        data = b'[general]\nplugins = dbus;gst;callstate;immvibe\n\n[keytypes]\nimmvibe.lookup = BOOLEAN\n'
        with patch.dict(feedback.PINS, {feedback.CONFIG: dict(sha256=image.sha(data))}):
            config = feedback.offline(data)
            self.assertEqual(config, b'[general]\nplugins = dbus;transform;resource;profile;immvibe\n'
                             b'sink-order = immvibe\n\n[keytypes]\nimmvibe.lookup = BOOLEAN\n')
            self.assertRaisesRegex(ValueError, 'configuration', feedback.offline, data+b' ')
        self.assertLessEqual(set(feedback.LINKS.values()), feedback.PINS.keys())
        self.assertIn('usr/share/sounds/vibra/tct_warning.ivt', feedback.PINS)
        self.assertIn('usr/share/ngfd/events.d/warning_tacticon.ini', feedback.PINS)
        self.assertIn('etc/init/xsession/mfeedbackd.conf', feedback.PINS)
        self.assertEqual({name.split('/')[-1] for name in feedback.PINS if name.startswith('usr/lib/ngf/')},
                         {'libngfd_'+n+'.so' for n in ('dbus', 'transform', 'resource', 'profile', 'immvibe')})

    def test_bank_layout(self):
        silence = bytes(306)
        def half(n):
            return ((1 << n)-1).to_bytes(306)
        bank = b''.join(half(n) + silence for n in [*range(29), 1558])
        bank += silence + half(1) + silence + half(1558)
        feedback.verify_waves(bank)
        for bad in (bank[:-1], bank[612:] + bank[:612], bank[:612]*2 + bank[1224:],
                    bank[:-612] + bank[612:1224]):
            self.assertRaises(ValueError, feedback.verify_waves, bad)

    def test_isolation_and_module_lock(self):
        from test_display import fake_tree
        import ams641rw
        original, panel = fake_tree(), fake_tree(ams641rw.PANEL)
        lock = dict(vmlinuz=image.sha(b'kernel'), dtb=image.sha(original), modules={}, panel_state={},
                    ams641rw=dict(dtb_sha256=image.sha(panel), sha256=image.sha(b'normal'),
                                  state_sha256=image.sha(b'state')),
                    hardware=dict(modules={'algif_hash.ko': image.sha(b'hash')},
                                  vibra=dict(sha256=image.sha(b'driver'))), **{'uinput.ko': image.sha(b'input')})
        tree = image.Tree()
        for name, data in [('uinput', b'input'), ('algif_hash', b'hash'), ('fajita_panel_state', b'state'),
                           ('fajita_ams641rw', b'normal')]:
            tree.file(name+'.ko', data, 0o600)

        def check(**opts):
            packages.verify_payload(tree, lock, b'kernel', panel, False, True, True, True, desktop=True, **opts)

        check()
        self.assertRaisesRegex(ValueError, 'unexpected modules', check, haptics=True)
        tree.file(feedback.MODULE, b'driver', 0o600)
        check(haptics=True)
        self.assertRaisesRegex(ValueError, 'unexpected modules', check)
        self.assertRaisesRegex(ValueError, 'haptics driver mode', check, haptics=True, resident=True)
        tree.rows[feedback.MODULE] = image.Entry(0o100600, b'changed')
        self.assertRaisesRegex(ValueError, 'changed kernel module', check, haptics=True)

    def test_original_owners_and_two_disjoint_readbacks(self):
        text = capture()
        self.assertEqual(feedback.check_runtime(text),
                         dict(requests=36, starts=9, notification=2, keyboard=4, peak=12))
        for old, new in [('ngf-check=0', 'ngf-check=4'), ('slots=32', 'slots=31'),
                         ('active=0', 'active=3'), ('errors=0', 'errors=2'), ('peak=12', 'peak=19'),
                         ('starts=8 stops=8', 'starts=7 stops=7'), ('starts=3 stops=3', 'starts=1 stops=1'),
                         ('stops=9', 'stops=8'), ('notification pid=', 'notification pid=9'),
                         ('requests=33', 'requests=10'), ('reply=1', 'reply=0'), ('player=1', 'player=0'),
                         ('maps=1', 'maps=0'), ('NotificationProfile /usr/bin/ngfd', 'NotificationProfile /other'),
                         ('libohm_notification.so=1', 'libohm_notification.so=0'), ('libngfd_immvibe.so=1', ''),
                         ('libmeegofeedback-vibra.so=1', ''), ('libmeegofeedback.so.0=1', ''),
                         ('VIBRA text', 'VIBRA note'), ('VIBRA preparing', 'EXIT immvibed=0\nVIBRA preparing')]:
            with self.subTest(old=old), self.assertRaises(ValueError):
                feedback.check_runtime(text.replace(old, new, 1))
