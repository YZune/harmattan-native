import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import launcher
import mail
import probes
import retail_ui


class MailTests(unittest.TestCase):
    def test_frame_pins_cover_every_mail_view(self):
        self.assertEqual(set(mail.PAGES), set(mail.MAIL_SHOTS))
        self.assertEqual(len(set(mail.PAGES.values())), 2)
        page = bytes(480*854*3)
        for key in mail.PAGES:
            with self.subTest(key=key), self.assertRaises(ValueError):
                mail.check_frame(key, page)
        with self.assertRaises(ValueError):
            mail.check_frame('unknown', page)

    def test_flow_binds_mail_and_account_setup_handoff(self):
        text = ('OWNER Mail pid=41 uid=1000 gid=1000\n'
                'WM mail=mail pid=41\n'
                'OWNER MailPlugin pid=41 uid=1000 gid=1000\n'
                'OWNER MailAccounts pid=52 uid=1000 gid=1000\n'
                '[OK] PR1.3 Mail owner rc=0\n41\n\n'
                '[OK] PR1.3 AccountsUI owner rc=0\n52\n\n')
        self.assertEqual(mail.check_flow(text), dict(mail=41, accounts=52))
        for old, new in (
                ('OWNER Mail pid=41', 'OWNER Mail pid=42'),
                ('WM mail=mail pid=41', 'WM mail=mail pid=52'),
                ('OWNER MailPlugin pid=41', 'OWNER MailPlugin pid=52'),
                ('OWNER MailAccounts pid=52', 'OWNER MailAccounts pid=41'),
                ('PR1.3 Mail owner rc=0\n41', 'PR1.3 Mail owner rc=2\n41'),
                ('PR1.3 AccountsUI owner rc=0\n52', 'PR1.3 AccountsUI owner rc=0\n41'),
                ('[OK] PR1.3 AccountsUI owner rc=0\n52\n\n', ''),
                ('OWNER Mail pid=41 uid=1000 gid=1000\n', '')):
            with self.subTest(change=old), self.assertRaises(ValueError):
                mail.check_flow(text.replace(old, new, 1))

    def test_mail_inputs_and_launcher_mapping(self):
        self.assertIn('usr/bin/fenix', mail.FILES)
        self.assertIn('usr/lib/fenixplugin/libfenixmeegotouch.so', mail.FILES)
        self.assertIn('usr/bin/messageserver', mail.FILES)
        self.assertIn('usr/lib/qmf/contentmanagers/libqmfstoragemanager.so', mail.FILES)
        self.assertIn('usr/lib/qmf/messageservices/libimap.so', mail.FILES)
        self.assertIn('usr/bin/fenix', launcher.APPS)
        self.assertIn('usr/share/applications/mail.desktop', launcher.ENTRIES)
        self.assertIn('usr/share/dbus-1/services/com.nokia.fenix.service', launcher.ENTRIES)
        self.assertEqual(probes.MAIL_ROLES, {'mail': 'mail', 'mail_accounts': 'accounts-ui'})
        self.assertEqual(retail_ui.CLASSES['mail'], 'mail/Mail')
        self.assertTrue(mail.executable('usr/bin/messageserver.sh'))
        self.assertTrue(mail.executable('usr/lib/fenixplugin/libfenixmeegotouch.so'))


if __name__ == '__main__':
    unittest.main()
