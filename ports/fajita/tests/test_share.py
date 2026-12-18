import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build
import desktop
import launcher
import probes
import share
import retail_ui


class ShareTests(unittest.TestCase):
    def test_share_page_pin_and_flow(self):
        self.assertEqual(set(share.PAGES), set(share.SHARE_SHOTS))
        page = bytes(480*854*3)
        with self.assertRaises(ValueError):
            share.check_frame('share', page)
        text = ('OWNER Share pid=41 uid=1000 gid=1000\n'
                'OWNER ShareCommon pid=41 uid=1000 gid=1000\n'
                'WM share=share pid=41\n'
                '[OK] PR1.3 Share service rc=0\n41\n\n')
        self.assertEqual(share.check_flow(text), dict(share=41))
        for old, new in (
                ('OWNER Share pid=41', 'OWNER Share pid=42'),
                ('OWNER ShareCommon pid=41', 'OWNER ShareCommon pid=52'),
                ('WM share=share pid=41', 'WM share=share pid=52'),
                ('PR1.3 Share service rc=0\n41', 'PR1.3 Share service rc=2\n41'),
                ('PR1.3 Share service rc=0\n41\n\n', 'PR1.3 Share service rc=0\n52\n\n'),
                ('OWNER Share pid=41 uid=1000 gid=1000\n', '')):
            with self.subTest(change=old), self.assertRaises(ValueError):
                share.check_flow(text.replace(old, new, 1))

    def test_share_inputs_launcher_and_bus_names(self):
        self.assertIn('usr/bin/share-ui', share.FILES)
        self.assertIn('usr/lib/share-ui/implementations/libdefault.so', share.FILES)
        self.assertIn('usr/lib/share-ui/plugins/libnokia.so', share.FILES)
        self.assertIn('usr/lib/share-ui/plugins/libmms-share-plugin.so', share.FILES)
        self.assertIn('usr/bin/share-ui', launcher.APPS)
        self.assertIn('usr/share/applications/share-ui.desktop', launcher.ENTRIES)
        self.assertIn('usr/share/dbus-1/services/com.nokia.ShareUi.service', launcher.ENTRIES)
        self.assertEqual(probes.SHARE_ROLES, {'share': 'share-ui'})
        self.assertEqual(retail_ui.CLASSES['share-ui'], 'share-ui/Share-ui')
        self.assertEqual(share.CLIENTS, {
            'Share': ('usr/bin/share-ui', 'libshare-widgets.so.0'),
            'ShareCommon': ('usr/bin/share-ui', 'libshare-ui-common.so.0'),
        })
        self.assertIn('com.nokia.ShareUi', desktop.SERVICES)
        self.assertIn('com.nokia.share-ui', desktop.SERVICES)
        policy = build.session_bus(True, True, extended=True)
        self.assertEqual(policy.count(b'own="com.nokia.ShareUi"'), 1)
        self.assertEqual(policy.count(b'own="com.nokia.share-ui"'), 1)
        self.assertNotIn(b'own="*"', policy)


if __name__ == '__main__':
    unittest.main()
