import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build
import desktop
import launcher
import probes
import retail_ui
import transfer


class TransferTests(unittest.TestCase):
    def test_transfer_page_pin_and_flow(self):
        self.assertEqual(set(transfer.PAGES), set(transfer.TRANSFER_SHOTS))
        page = bytes(480*854*3)
        with self.assertRaises(ValueError):
            transfer.check_frame('transfer', page)
        text = ('OWNER Transfer pid=41 uid=1000 gid=1000\n'
                'OWNER TransferUI pid=41 uid=1000 gid=1000\n'
                'WM transfer=transfer pid=41\n'
                '[OK] PR1.3 Transfer service rc=0\n41\n\n')
        self.assertEqual(transfer.check_flow(text), dict(transfer=41))
        for old, new in (
                ('OWNER Transfer pid=41', 'OWNER Transfer pid=42'),
                ('OWNER TransferUI pid=41', 'OWNER TransferUI pid=52'),
                ('WM transfer=transfer pid=41', 'WM transfer=transfer pid=52'),
                ('PR1.3 Transfer service rc=0\n41', 'PR1.3 Transfer service rc=2\n41'),
                ('PR1.3 Transfer service rc=0\n41\n\n', 'PR1.3 Transfer service rc=0\n52\n\n'),
                ('OWNER Transfer pid=41 uid=1000 gid=1000\n', '')):
            with self.subTest(change=old), self.assertRaises(ValueError):
                transfer.check_flow(text.replace(old, new, 1))

    def test_transfer_inputs_direct_entry_and_bus_names(self):
        self.assertIn('usr/bin/transfer-ui', transfer.FILES)
        self.assertIn('usr/lib/transfer-ui/implementations/libdefault.so', transfer.FILES)
        self.assertIn('usr/share/transfer-ui/settings/tuisettings', transfer.FILES)
        self.assertIn('usr/share/transfer-ui/clients/com.nokia.FeedTransfer', transfer.FILES)
        self.assertIn('usr/share/transfer-ui/clients/com.nokia.as-info-ui', transfer.FILES)
        self.assertIn('usr/share/applications/transfer-ui.desktop', launcher.ENTRIES)
        self.assertIn('usr/share/dbus-1/services/com.meego.transferui.service', launcher.ENTRIES)
        self.assertNotIn('usr/bin/transfer-ui', launcher.APPS)
        self.assertEqual(probes.TRANSFER_ROLES, {'transfer': 'transfer-ui'})
        self.assertEqual(probes.CASES['transfer'][3], ())
        self.assertEqual(retail_ui.CLASSES['transfer-ui'], 'transfer-ui/Transfer-ui')
        self.assertEqual(transfer.CLIENTS, {
            'Transfer': ('usr/bin/transfer-ui', 'libnokia-transfer-widgets.so.1'),
            'TransferUI': ('usr/bin/transfer-ui', 'libdefault.so'),
        })
        policy = build.session_bus(True, True, extended=True)
        for name in ('com.meego.transferui', 'com.meego.transfer-ui.interface'):
            self.assertIn(name, desktop.SERVICES)
            self.assertEqual(policy.count(f'own="{name}"'.encode()), 1)
        self.assertNotIn(b'own="*"', policy)


if __name__ == '__main__':
    unittest.main()
