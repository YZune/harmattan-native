import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build
import desktop
import drive
import launcher
import probes
import retail_ui


class DriveTests(unittest.TestCase):
    def test_drive_pages_and_flow(self):
        self.assertEqual(set(drive.PAGES), set(drive.DRIVE_SHOTS))
        page = bytes(480*854*3)
        with self.assertRaises(ValueError):
            drive.check_frame('drive_terms', page)
        with self.assertRaises(ValueError):
            drive.check_frame('drive', page)
        text = ('OWNER Drive pid=41 uid=1000 gid=1000\n'
                'PROCESS Drive /usr/bin/drive-qml pid=41 QtGui=1 '
                'libQtDeclarative.so.4=1 emulation=0\n'
                'WM drive=drive_terms pid=41\n'
                'WM drive=drive pid=41\n'
                '[OK] PR1.3 Drive service rc=0\n41\n\n')
        self.assertEqual(drive.check_flow(text), dict(drive=41))
        for old, new in (
                ('OWNER Drive pid=41', 'OWNER Drive pid=42'),
                ('OWNER Drive pid=41 uid=1000 gid=1000\n', ''),
                ('PROCESS Drive /usr/bin/drive-qml pid=41',
                 'PROCESS Drive /usr/bin/applauncherd.bin pid=41'),
                ('PROCESS Drive /usr/bin/drive-qml pid=41',
                 'PROCESS Drive /usr/bin/drive-qml pid=42'),
                ('WM drive=drive_terms pid=41', 'WM drive=other pid=41'),
                ('WM drive=drive pid=41', 'WM drive=drive pid=52'),
                ('PR1.3 Drive service rc=0\n41', 'PR1.3 Drive service rc=2\n41'),
                ('PR1.3 Drive service rc=0\n41\n\n', 'PR1.3 Drive service rc=0\n52\n\n'),
                ('WM drive=drive_terms pid=41\nWM drive=drive pid=41\n',
                 'WM drive=drive_terms pid=41\n')):
            with self.subTest(change=old), self.assertRaises(ValueError):
                drive.check_flow(text.replace(old, new, 1))

    def test_clean_desktop_lifecycle_and_account(self):
        with self.assertRaises(ValueError):
            drive.check_account(bytes(480*854*3))
        text = ('OWNER Drive pid=41 uid=1000 gid=1000\n'
                'PROCESS Drive /usr/bin/drive-qml pid=41 QtGui=1 libQtDeclarative.so.4=1 emulation=0\n'
                'WM drive=drive_account pid=41\nWM drive=drive_resume pid=41\nWM drive=drive_reopen pid=52\n'
                '[OK] PR1.3 Drive service rc=0\n41\n\n'
                'X_WINDOW 40000d nokia-drive-qml/Drive-qml xy=0,0 wh=854x480 depth=24 override=0 class=1\n'
                'X_WINDOW 1400011 oviplugin/Oviplugin xy=0,0 wh=854x480 depth=24 override=0 class=1\n'
                'X_WINDOW 1c00011 oviplugin/Oviplugin xy=0,0 wh=854x480 depth=24 override=0 class=1\n')
        self.assertEqual(drive.check_clean_flow(text), dict(drive=41, reopened=52, account=True))
        for old, new in (('OWNER Drive pid=41 uid=1000 gid=1000\n', ''),
                         ('PROCESS Drive /usr/bin/drive-qml pid=41',
                          'PROCESS Drive /usr/bin/applauncherd.bin pid=41'),
                         ('WM drive=drive_resume pid=41', 'WM drive=drive_resume pid=52'),
                         ('WM drive=drive_reopen pid=52', 'WM drive=drive_reopen pid=41'),
                         ('WM drive=drive_reopen pid=52\n', ''),
                         ('[OK] PR1.3 Drive service rc=0\n41', '[OK] PR1.3 Drive service rc=0\n52'),
                         ('X_WINDOW 1c00011 oviplugin/Oviplugin',
                          'X_WINDOW 1c00011 other/Other'),
                         ('X_WINDOW 40000d nokia-drive-qml/Drive-qml',
                          'X_WINDOW 40000d other/Other')):
            with self.subTest(change=old), self.assertRaises(ValueError):
                drive.check_clean_flow(text.replace(old, new, 1))
        self.assertEqual(probes.CASES['drive_clean'][3],
                         ('usr/lib/AccountSetup/bin/oviplugin',) * 3)

    def test_drive_inputs_and_launch_entry(self):
        self.assertIn('usr/bin/drive-qml', drive.FILES)
        for name in ('usr/lib/drive-qml/views/splash.qml',
                     'usr/lib/drive-qml/views/main.qml',
                     'usr/lib/drive-qml/components/Application.qml',
                     'usr/lib/drive-qml/components/DialogWelcome.qml',
                     'usr/lib/drive-qml/views/assistancePage.qml',
                     'usr/lib/drive-qml/resources/icon_drive.png'):
            self.assertIn(name, drive.ASSETS)
        self.assertIn('usr/share/applications/nokia-drive-qml.desktop', launcher.ENTRIES)
        self.assertEqual(launcher.ENTRIES['usr/share/applications/nokia-drive-qml.desktop'],
                         '8bd6dcb186919edca60711b0b2c121612b1f815bb4d5c5e4be36120a9d922d60')
        self.assertNotIn('usr/bin/drive-qml', launcher.APPS)
        self.assertNotIn('drive', desktop.APPS)
        self.assertEqual(probes.DRIVE_ROLES, {'drive_terms': 'drive-qml', 'drive': 'drive-qml'})
        self.assertEqual(probes.CASES['drive'][3], ())
        self.assertEqual(retail_ui.CLASSES['drive-qml'], 'nokia-drive-qml/Drive-qml')
        policy = build.session_bus(True, True, extended=True)
        self.assertEqual(policy.count(b'own="com.nokia.Drive"'), 1)
        self.assertNotIn(b'own="*"', policy)


if __name__ == '__main__':
    unittest.main()
