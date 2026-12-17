import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import accounts
import build
import desktop
import launcher
import probes
import retail_ui


class AccountsTests(unittest.TestCase):
    def test_frame_pins_cover_every_accounts_view(self):
        self.assertEqual(set(accounts.PAGES), set(accounts.ACCOUNTS_SHOTS))
        self.assertEqual(len(set(accounts.PAGES.values())), 4)
        self.assertEqual(accounts.PAGES['email_return'], accounts.PAGES['providers_more'])
        for digest in accounts.PAGES.values():
            self.assertRegex(digest, r'^[0-9a-f]{64}$')
        page = bytes(480*854*3)
        for key in accounts.PAGES:
            with self.subTest(key=key), self.assertRaises(ValueError):
                accounts.check_frame(key, page)
        with self.assertRaises(ValueError):
            accounts.check_frame('unknown', page)

    def test_flow_binds_accounts_window_provider_and_database(self):
        lines = ['OWNER Accounts pid=41 uid=1000 gid=1000']
        for key in accounts.ACCOUNTS_SHOTS:
            lines.append(f'WM accounts={key} pid={52 if key == "email_setup" else 41}')
        lines += ['PROCESS AccountsProvider /usr/bin/applauncherd.bin pid=52 QtGui=1 '
                  'libNAccountPlugin.so.1=1 emulation=0',
                  'OWNER AccountsProvider pid=52 uid=1000 gid=1000',
                  '[OK] PR1.3 AccountsUI owner rc=0', '41', '',
                  '[OK] PR1.3 AccountPlugin email rc=0', '52', '',
                  'ACCOUNTS db=12288']
        text = '\n'.join(lines) + '\n'
        self.assertEqual(accounts.check_flow(text), dict(database=12288))
        for old, new in (
                ('OWNER Accounts pid=41', 'OWNER Accounts pid=42'),
                ('email_setup pid=52', 'email_setup pid=41'),
                ('providers_more pid=41', 'providers_more pid=52'),
                ('OWNER AccountsProvider pid=52', 'OWNER AccountsProvider pid=41'),
                ('AccountPlugin email rc=0', 'AccountPlugin email rc=2'),
                ('\n52\n\n', '\n41\n\n'),
                ('email_return pid=41', 'email_return pid=52'),
                ('\n41\n\n', '\n43\n\n'),
                ('ACCOUNTS db=12288', 'ACCOUNTS db=0'),
                ('ACCOUNTS db=12288\n', ''),
                ('OWNER Accounts pid=41 uid=1000 gid=1000\n', '')):
            with self.subTest(change=old), self.assertRaises(ValueError):
                accounts.check_flow(text.replace(old, new, 1))

    def test_provider_services_packages_and_launcher_are_complete(self):
        self.assertEqual(accounts.PROVIDER_SERVICES,
                         tuple('com.nokia.AccountPlugin.'+name for name in accounts.PROVIDERS))
        self.assertTrue(set(accounts.PROVIDER_SERVICES) <= set(desktop.SERVICES))
        policy = build.session_bus(True, True, extended=True).decode()
        for service in accounts.PROVIDER_SERVICES:
            self.assertEqual(policy.count(f'<allow own="{service}"/>'), 1)
        for provider in accounts.PROVIDERS:
            self.assertIn(f'usr/share/accounts/providers/{provider}.provider', accounts.FILES)
        self.assertEqual(probes.ACCOUNTS_ROLES['email_setup'], 'emailplugin')
        self.assertEqual(probes.ACCOUNTS_ROLES['email_return'], 'accounts-ui')
        self.assertEqual(retail_ui.CLASSES['emailplugin'], 'emailplugin/Emailplugin')
        for app in launcher.SETUP_APPS:
            self.assertTrue(app.startswith('usr/lib/AccountSetup/bin/'))
            self.assertIn(app, accounts.FILES)
            wrapper = 'usr/lib/AccountSetup/'+Path(app).name
            self.assertIn(wrapper, accounts.FILES)
        self.assertIn('usr/lib/AccountSetup/noasso/libqmlplugin-noa.so', accounts.FILES)

    def test_wrapper_scripts_keep_execute_bits_without_elf_parsing(self):
        self.assertTrue(accounts.executable('usr/lib/AccountSetup/emailplugin'))
        self.assertTrue(accounts.executable('usr/lib/AccountSetup/bin/emailplugin'))
        self.assertTrue(accounts.executable('usr/lib/AccountSetup/noasso/libqmlplugin-noa.so'))
        self.assertFalse(accounts.executable('usr/lib/AccountSetup/noasso/qmldir'))

        class Retail:
            calls = []

            def include(self, source, target=None, executable=False):
                self.calls.append((source, target, executable))

        retail = Retail()
        accounts.select(retail, True)
        modes = {(source, executable) for source, _, executable in retail.calls}
        self.assertIn(('/usr/lib/AccountSetup/emailplugin', True), modes)
        self.assertIn(('/usr/lib/AccountSetup/bin/emailplugin', True), modes)
        self.assertIn(('/usr/lib/AccountSetup/noasso/qmldir', False), modes)


if __name__ == '__main__':
    unittest.main()
