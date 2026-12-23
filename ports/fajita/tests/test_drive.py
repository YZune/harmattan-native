import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build
import desktop
import drive
import launcher
import probes
import retail_ui


class DriveTests(unittest.TestCase):
    @staticmethod
    def clean_text():
        return (
            'DRIVE dispatch_markers=1\n'
            'DRIVE clean=absent\n'
            'BOOST invoker=91 pid=61\nBOOST app=30 pid=61\n'
            'DRIVE stage=account pid=41 window=40000d ovi_pid=61 ovi_window=1400011\n'
            'PROCESS Drive /usr/bin/drive-qml pid=41 QtGui=1 libQtDeclarative.so.4=1 emulation=0\n'
            'OWNER Drive pid=41 uid=1000 gid=1000\n'
            'PROCESS DriveOvi /usr/bin/applauncherd.bin pid=61 QtGui=1 '
            'libQtDeclarative.so.4=1 emulation=0\n'
            'OWNER DriveOvi pid=61 uid=1000 gid=1000\n'
            'PROCESS DriveOviPlugin /usr/bin/applauncherd.bin pid=61 QtGui=1 oviplugin=1 emulation=0\n'
            'OWNER DriveOviPlugin pid=61 uid=1000 gid=1000\n'
            '[OK] PR1.3 Drive service rc=0\n41\n\n'
            'BOOST invoker=93 pid=62\nBOOST app=30 pid=62\n'
            'DRIVE stage=resume pid=41 window=40000d ovi_pid=61 ovi_window=1400011\n'
            'PROCESS Drive /usr/bin/drive-qml pid=41 QtGui=1 libQtDeclarative.so.4=1 emulation=0\n'
            'OWNER Drive pid=41 uid=1000 gid=1000\n'
            'PROCESS DriveOvi /usr/bin/applauncherd.bin pid=61 QtGui=1 '
            'libQtDeclarative.so.4=1 emulation=0\n'
            'OWNER DriveOvi pid=61 uid=1000 gid=1000\n'
            'PROCESS DriveOviPlugin /usr/bin/applauncherd.bin pid=61 QtGui=1 oviplugin=1 emulation=0\n'
            'OWNER DriveOviPlugin pid=61 uid=1000 gid=1000\n'
            '[OK] PR1.3 Drive service rc=0\n41\n\n'
            'DRIVE temp_dispatch pid=62 gone=1\n'
            'BOOST invoker=92 pid=72\nBOOST app=30 pid=72\n'
            'DRIVE stage=reopen pid=52 window=40000e ovi_pid=72 ovi_window=1c00011\n'
            'PROCESS Drive /usr/bin/drive-qml pid=52 QtGui=1 libQtDeclarative.so.4=1 emulation=0\n'
            'OWNER Drive pid=52 uid=1000 gid=1000\n'
            'PROCESS DriveOvi /usr/bin/applauncherd.bin pid=72 QtGui=1 '
            'libQtDeclarative.so.4=1 emulation=0\n'
            'OWNER DriveOvi pid=72 uid=1000 gid=1000\n'
            'PROCESS DriveOviPlugin /usr/bin/applauncherd.bin pid=72 QtGui=1 oviplugin=1 emulation=0\n'
            'OWNER DriveOviPlugin pid=72 uid=1000 gid=1000\n'
            '[OK] PR1.3 Drive service rc=0\n52\n\n'
            'WM drive=drive_account pid=41\nWM drive=drive_resume pid=41\n'
            'WM drive=drive_reopen pid=52\n'
            'WM drive_owner=drive_account window=40000d pid=41 ovi_window=1400011 ovi_pid=61\n'
            'WM drive_owner=drive_resume window=40000d pid=41 ovi_window=1400011 ovi_pid=61\n'
            'WM drive_owner=drive_reopen window=40000e pid=52 ovi_window=1c00011 ovi_pid=72\n'
            'X_WINDOW 40000d nokia-drive-qml/Drive-qml xy=0,0 wh=854x480 depth=24 override=0 class=1\n'
            'X_WINDOW 40000e nokia-drive-qml/Drive-qml xy=0,0 wh=854x480 depth=24 override=0 class=1\n'
            'X_WINDOW 1400011 oviplugin/Oviplugin xy=0,0 wh=854x480 depth=24 override=0 class=1\n'
            'X_WINDOW 1c00011 oviplugin/Oviplugin xy=0,0 wh=854x480 depth=24 override=0 class=1\n'
            'DRIVE exit label=drive_exit_home pid=41 gone=1 ovi_pid=61 ovi_gone=1 ovi_window=0\n'
            'WM drive_exit=drive_exit_home ovi_window=0 ovi_pid=0\n'
            'DRIVE exit label=drive_exit_home2 pid=52 gone=1 ovi_pid=72 ovi_gone=1 ovi_window=0\n'
            'WM drive_exit=drive_exit_home2 ovi_window=0 ovi_pid=0\n')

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
        text = self.clean_text()
        self.assertEqual(drive.check_clean_flow(text, True), dict(drive=41, reopened=52, account=True))
        # Historical reports generated before dispatch-marker tracking remain
        # verifiable under the same stage and booster identity rules.
        legacy = text.replace('DRIVE dispatch_markers=1\n', '').replace(
            'DRIVE temp_dispatch pid=62 gone=1\n', '')
        self.assertEqual(drive.check_clean_flow(legacy, False), dict(drive=41, reopened=52, account=True))
        with self.assertRaises(ValueError):
            drive.check_clean_flow(legacy, True)
        with self.assertRaises(ValueError):
            drive.check_clean_flow(text, False)
        with self.assertRaises(ValueError):
            drive.check_clean_flow(text, None)
        for old, new in (
                ('DRIVE clean=absent\n', 'DRIVE clean=present\n'),
                ('DRIVE stage=reopen pid=52', 'DRIVE stage=reopen pid=2'),
                ('DRIVE stage=resume pid=41 window=40000d', 'DRIVE stage=resume pid=52 window=40000d'),
                ('DRIVE stage=resume pid=41 window=40000d ovi_pid=61',
                 'DRIVE stage=resume pid=41 window=4000ff ovi_pid=61'),
                ('PROCESS DriveOvi /usr/bin/applauncherd.bin pid=72',
                 'PROCESS DriveOvi /usr/bin/other pid=72'),
                ('PROCESS DriveOviPlugin /usr/bin/applauncherd.bin pid=72 QtGui=1 oviplugin=1',
                 'PROCESS DriveOviPlugin /usr/bin/applauncherd.bin pid=72 QtGui=1 oviplugin=0'),
                ('BOOST app=30 pid=72\n', 'BOOST app=30 pid=73\n'),
                ('BOOST invoker=92 pid=72\n', ''),
                ('OWNER DriveOvi pid=72 uid=1000', 'OWNER DriveOvi pid=72 uid=0'),
                ('PROCESS Drive /usr/bin/drive-qml pid=52', 'PROCESS Drive /usr/bin/drive-qml pid=53'),
                ('WM drive=drive_reopen pid=52', 'WM drive=drive_reopen pid=2'),
                ('WM drive_owner=drive_reopen window=40000e pid=52',
                 'WM drive_owner=drive_reopen window=40000e pid=2'),
                ('WM drive_owner=drive_reopen window=40000e pid=52 ovi_window=1c00011 ovi_pid=72',
                 'WM drive_owner=drive_reopen window=40000e pid=52 ovi_window=1c00011 ovi_pid=2'),
                ('X_WINDOW 40000e nokia-drive-qml/Drive-qml', 'X_WINDOW 40000e other/Other'),
                ('X_WINDOW 1c00011 oviplugin/Oviplugin', 'X_WINDOW 1c00011 other/Other'),
                ('[OK] PR1.3 Drive service rc=0\n52', '[OK] PR1.3 Drive service rc=0\n41'),
                ('DRIVE exit label=drive_exit_home pid=41 gone=1',
                 'DRIVE exit label=drive_exit_home pid=41 gone=0'),
                ('DRIVE exit label=drive_exit_home2 pid=52 gone=1 ovi_pid=72 ovi_gone=1',
                 'DRIVE exit label=drive_exit_home2 pid=52 gone=1 ovi_pid=72 ovi_gone=0'),
                ('WM drive_exit=drive_exit_home2 ovi_window=0',
                 'WM drive_exit=drive_exit_home2 ovi_window=1c00011'),
                ('DRIVE exit label=drive_exit_home2 pid=52 gone=1 ovi_pid=72 ovi_gone=1 ovi_window=0\n',
                 '')):
            with self.subTest(change=old), self.assertRaises(ValueError):
                drive.check_clean_flow(text.replace(old, new, 1), True)
        temp = 'BOOST invoker=93 pid=62\nBOOST app=30 pid=62\n'
        resume = 'DRIVE stage=resume pid=41 window=40000d ovi_pid=61 ovi_window=1400011\n'
        extra_bad = (
            text.replace(temp, ''),
            text.replace('BOOST invoker=93 pid=62\n', ''),
            text.replace('BOOST app=30 pid=62\n', ''),
            text.replace(temp, temp + 'BOOST invoker=94 pid=63\nBOOST app=30 pid=63\n'),
            text.replace(temp, temp + 'BOOST app=31 pid=63\n'),
            text.replace(temp, 'BOOST invoker=93 pid=61\nBOOST app=30 pid=61\n'),
            text.replace(temp, 'BOOST invoker=93 pid=41\nBOOST app=30 pid=41\n'),
            text.replace('BOOST invoker=93 pid=62\n', 'BOOST invoker=91 pid=62\n'),
            text.replace('BOOST invoker=92 pid=72\nBOOST app=30 pid=72\n',
                         'BOOST invoker=92 pid=73\nBOOST app=30 pid=73\n'),
            text.replace('BOOST invoker=93 pid=62\nBOOST app=30 pid=62\n', '')
                .replace(resume, resume + temp),
            text.replace('DRIVE dispatch_markers=1\n', ''),
            text.replace('DRIVE temp_dispatch pid=62 gone=1\n', ''),
            text.replace('DRIVE temp_dispatch pid=62 gone=1\n',
                         'DRIVE temp_dispatch pid=62 gone=0\n'),
            text.replace('DRIVE temp_dispatch pid=62 gone=1\n',
                         'DRIVE temp_dispatch pid=63 gone=1\n'),
            text.replace('DRIVE temp_dispatch pid=62 gone=1\n',
                         'DRIVE temp_dispatch pid=62 gone=1\n'
                         'DRIVE temp_dispatch pid=62 gone=1\n'),
            text.replace('DRIVE temp_dispatch pid=62 gone=1\n', '')
                .replace('DRIVE stage=account pid=41 window=40000d ovi_pid=61 ovi_window=1400011\n',
                         'DRIVE stage=account pid=41 window=40000d ovi_pid=61 ovi_window=1400011\n'
                         'DRIVE temp_dispatch pid=62 gone=1\n'),
            text.replace('DRIVE temp_dispatch pid=62 gone=1\n', '')
                .replace('DRIVE exit label=drive_exit_home pid=41',
                         'DRIVE temp_dispatch pid=62 gone=1\n'
                         'DRIVE exit label=drive_exit_home pid=41'),
            text.replace('DRIVE dispatch_markers=1\n', '').replace(
                'DRIVE temp_dispatch pid=62 gone=1\n', ''),
        )
        for bad in extra_bad:
            with self.subTest(bad_boost=bad[:120]), self.assertRaises(ValueError):
                drive.check_clean_flow(bad, True)
        self.assertEqual(probes.CASES['drive_clean'][3],
                         ('usr/lib/AccountSetup/bin/oviplugin',) * 3)

    def test_dispatch_marker_capability_is_independent_of_report(self):
        new = (b'init\nDRIVE dispatch_markers=1\n'
               b'DRIVE temp_dispatch pid=%u gone=%d\n')
        self.assertTrue(drive.dispatch_marker_capability(new))
        for bad in (b'DRIVE dispatch_markers=1\n', b'DRIVE temp_dispatch pid=%u gone=%d\n',
                    b'new build with tracking records stripped'):
            with self.subTest(init=bad), self.assertRaises(ValueError):
                drive.dispatch_marker_capability(bad)
        with patch.object(drive, 'sha', return_value=next(iter(drive.LEGACY_INIT))):
            self.assertFalse(drive.dispatch_marker_capability(b'historical init'))

    def test_probes_entry_enforces_tracking_capability(self):
        from types import SimpleNamespace
        text = self.clean_text()
        text = ('PROBE case=drive_clean isolated=1\n' + text +
                'LOCK mode=locked delay=30\nSTANDBY visible=1\nSTANDBY visible=0\n'
                'UI_TEST image=0 label=home front=home window=1 lock=0 phase=0 hash=00000000\n'
                'WM probe=drive_clean ms=70000\n'
                'END status=0 updates=1 touch=0 swipes=1 cancelled=0 errors=0\n')
        meta = dict(mode='ui-check', probe='drive_clean', drive_dispatch_markers=True,
                    ams641rw=True, organiser=True, system_ui=True, keyboard=True, chinese=True,
                    page_flip=True, card_cache=True, card_filter=True, card_worker=True,
                    hardware=dict(bytes=42, sha256='1'*64, seconds=150, wifi=False,
                                  retail_ui=True, desktop=True, mcompositor=True))
        labels = (['home', 'lock', 'unlocked', 'early'] +
                  probes.CASES['drive_clean'][1].split())
        home = {'home', 'unlocked', 'early', 'drive_home', 'drive_exit_home',
                'drive_exit_home2', 'final_home'}
        blank = bytes(480*854*3)
        def frames(session, images, **kwargs):
            return [(key, '1' if key in home else '2', '0', blank) for key in labels]
        with patch.multiple(probes.ui,
                            client_owners=lambda *a: [],
                            replay_images=lambda *a, **k: [],
                            verified_frames=frames,
                            check_locks=lambda *a: dict(opened=1, unlocked=1),
                            body_digest=lambda *a: 'body'), \
             patch.object(probes.ui.launcher, 'check_runtime',
                          return_value=dict(launches=list(probes.CASES['drive_clean'][3]))), \
             patch.object(probes.ui.device_mode, 'check_keys', lambda *a: None), \
             patch.object(probes.desk, 'check_render', autospec=True, return_value=None), \
             patch.object(probes.drive, 'check_account', lambda *a: None):
            result = probes.check_session(SimpleNamespace(), text, meta)
            self.assertEqual(result['drive'], dict(drive=41, reopened=52, account=True))
            for bad in (text.replace('DRIVE dispatch_markers=1\n', '').replace(
                            'DRIVE temp_dispatch pid=62 gone=1\n', ''),
                        text.replace('DRIVE temp_dispatch pid=62 gone=1\n', ''),
                        text.replace('DRIVE dispatch_markers=1\n', '')):
                with self.subTest(bad=bad[-160:]), self.assertRaises(ValueError):
                    probes.check_session(SimpleNamespace(), bad, meta)
            legacy = text.replace('DRIVE dispatch_markers=1\n', '').replace(
                'DRIVE temp_dispatch pid=62 gone=1\n', '')
            self.assertEqual(probes.check_session(
                SimpleNamespace(), legacy, dict(meta, drive_dispatch_markers=False))['drive'],
                dict(drive=41, reopened=52, account=True))
            with self.assertRaises(ValueError):
                probes.check_session(SimpleNamespace(), text, dict(meta, drive_dispatch_markers=False))
            with self.assertRaises(ValueError):
                probes.check_session(SimpleNamespace(), legacy, dict(meta, drive_dispatch_markers=None))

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
