import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import launcher
import probes
import retail_ui
import sync


class SyncTests(unittest.TestCase):
    def test_sync_page_pin_and_flow(self):
        self.assertEqual(set(sync.PAGES), set(sync.SYNC_SHOTS))
        page = bytes(480*854*3)
        with self.assertRaises(ValueError):
            sync.check_frame('sync', page)
        text = ('OWNER Sync pid=41 uid=1000 gid=1000\n'
                'OWNER SyncTransfer pid=41 uid=1000 gid=1000\n'
                'WM sync=sync pid=41\n'
                '[OK] PR1.3 SyncUI owner rc=0\n41\n\n')
        self.assertEqual(sync.check_flow(text), dict(sync=41))
        for old, new in (
                ('OWNER Sync pid=41', 'OWNER Sync pid=42'),
                ('OWNER SyncTransfer pid=41', 'OWNER SyncTransfer pid=52'),
                ('WM sync=sync pid=41', 'WM sync=sync pid=52'),
                ('PR1.3 SyncUI owner rc=0\n41', 'PR1.3 SyncUI owner rc=2\n41'),
                ('PR1.3 SyncUI owner rc=0\n41\n\n', 'PR1.3 SyncUI owner rc=0\n52\n\n'),
                ('OWNER Sync pid=41 uid=1000 gid=1000\n', '')):
            with self.subTest(change=old), self.assertRaises(ValueError):
                sync.check_flow(text.replace(old, new, 1))

    def test_sync_inputs_and_launcher_mapping(self):
        self.assertIn('usr/bin/sync-ui', sync.FILES)
        self.assertIn('usr/share/synchronization/themes/synchronization.conf', sync.FILES)
        self.assertIn('usr/bin/sync-ui', launcher.APPS)
        self.assertIn('usr/share/applications/sync-ui.desktop', launcher.ENTRIES)
        self.assertIn('usr/share/dbus-1/services/com.nokia.syncui.service', launcher.ENTRIES)
        self.assertEqual(probes.SYNC_ROLES, {'sync': 'sync-ui'})
        self.assertEqual(retail_ui.CLASSES['sync-ui'], 'sync-ui/Sync-ui')


if __name__ == '__main__':
    unittest.main()
