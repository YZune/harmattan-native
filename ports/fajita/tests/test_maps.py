import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build
import desktop
import launcher
import maps
import probes
import retail_ui


class MapsTests(unittest.TestCase):
    def test_maps_page_pin_and_flow(self):
        self.assertEqual(set(maps.PAGES), set(maps.MAPS_SHOTS))
        page = bytes(480*854*3)
        with self.assertRaises(ValueError):
            maps.check_frame('maps', page)
        text = ('[OK] PR1.3 maps sso rc=0\n'
                'PROCESS Maps /usr/bin/maps pid=41 QtGui=1 libQtDeclarative.so.4=1 emulation=0\n'
                'OWNER Maps pid=41 uid=1000 gid=1000\n'
                'WM maps=maps pid=41\n')
        self.assertEqual(maps.check_flow(text), dict(maps=41))
        for old, new in (
                ('[OK] PR1.3 maps sso rc=0\n', ''),
                ('[OK] PR1.3 maps sso rc=0\n', '[OK] PR1.3 maps sso rc=0\n[OK] PR1.3 maps sso rc=0\n'),
                ('OWNER Maps pid=41', 'OWNER Maps pid=42'),
                ('OWNER Maps pid=41 uid=1000 gid=1000\n', ''),
                ('PROCESS Maps /usr/bin/maps pid=41', 'PROCESS Maps /usr/bin/applauncherd.bin pid=41'),
                ('PROCESS Maps /usr/bin/maps pid=41', 'PROCESS Maps /usr/bin/maps pid=42'),
                ('WM maps=maps pid=41', 'WM maps=other pid=41'),
                ('WM maps=maps pid=41', 'WM maps=maps pid=52')):
            with self.subTest(change=old), self.assertRaises(ValueError):
                maps.check_flow(text.replace(old, new, 1))

    def test_clean_desktop_account_and_locked_flow(self):
        page = bytes(480*854*3)
        for check in (maps.check_account, maps.check_locked):
            with self.assertRaises(ValueError):
                check(page)
        text = ('OWNER Maps pid=41 uid=1000 gid=1000\n'
                'PROCESS Maps /usr/bin/maps pid=41 QtGui=1 libQtDeclarative.so.4=1 emulation=0\n'
                'WM maps=maps_account pid=41\nWM maps=maps_cancelled pid=41\n'
                'WM maps=maps_resume pid=41\nWM maps=maps_relaunch pid=41\n'
                'X_WINDOW 400032 maps/Maps xy=0,0 wh=854x480 depth=24 override=0 class=1\n'
                'X_WINDOW 1400011 oviplugin/Oviplugin xy=0,0 wh=854x480 depth=24 override=0 class=1\n')
        self.assertEqual(maps.check_clean_flow(text), dict(maps=41, account=True))
        for old, new in (('OWNER Maps pid=41 uid=1000 gid=1000\n', ''),
                         ('PROCESS Maps /usr/bin/maps pid=41',
                          'PROCESS Maps /usr/bin/applauncherd.bin pid=41'),
                         ('WM maps=maps_resume pid=41', 'WM maps=maps_resume pid=42'),
                         ('WM maps=maps_relaunch pid=41\n', ''),
                         ('X_WINDOW 1400011 oviplugin/Oviplugin', 'X_WINDOW 1400011 other/Other'),
                         ('X_WINDOW 400032 maps/Maps', 'X_WINDOW 400032 other/Other')):
            with self.subTest(change=old), self.assertRaises(ValueError):
                maps.check_clean_flow(text.replace(old, new, 1))
        self.assertEqual(probes.CASES['maps_clean'][3],
                         ('usr/bin/maps', 'usr/lib/AccountSetup/bin/oviplugin', 'usr/bin/maps', 'usr/bin/maps'))

    def test_maps_inputs_and_boosted_launch(self):
        for name in ('usr/bin/maps', 'usr/lib/nokia-maps/resource.db',
                     'usr/lib/nokia-maps/initial.cdt', 'usr/lib/nokia-maps/mwconfig',
                     'usr/lib/nokia-maps/NokiaMapsThai.ttf'):
            self.assertIn(name, maps.FILES)
        for name in ('usr/lib/qt4/imports/MapsPlugin/libMapsPlugin.so',
                     'usr/lib/qt4/imports/noasso/libqmlplugin-noa.so',
                     'usr/lib/syncshareplugin/imports/libqtsyncshareplugin.so',
                     'usr/share/maps/qml/MapsMain.qml'):
            self.assertIn(name, maps.ASSETS)
        self.assertEqual(desktop.APPS['maps'], 'com.nokia.maps')
        self.assertIn('usr/share/applications/maps.desktop', launcher.ENTRIES)
        self.assertIn('usr/share/dbus-1/services/com.nokia.maps.service', launcher.ENTRIES)
        self.assertIn('usr/lib/applauncherd/libebooster.so', launcher.RUNTIME)
        self.assertEqual(launcher.RUNTIME['usr/lib/applauncherd/libebooster.so'],
                         '2c3935dd88da328ea353b0b7a8176ae64bb5d34d877e29ef7997523b80b16fc6')
        self.assertEqual(launcher.APPS[-1], 'usr/bin/maps')
        self.assertEqual(probes.MAPS_ROLES, {'maps': 'maps'})
        self.assertEqual(probes.CASES['maps'][3], ('maps',))
        self.assertEqual(retail_ui.CLASSES['maps'], 'maps/Maps')
        policy = build.session_bus(True, True, extended=True)
        for name in ('com.nokia.maps', 'com.ovi.maps'):
            self.assertEqual(policy.count(f'own="{name}"'.encode()), 1)
        self.assertNotIn(b'own="*"', policy)


if __name__ == '__main__':
    unittest.main()
