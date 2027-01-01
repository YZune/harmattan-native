"""The two local defaults must reach their original UI owners on one session."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import image
import probes
import retail_ui
import toolchain
import xsession
from shared import cross


class LocalActionReplay(unittest.TestCase):
    def test_production_policy(self):
        with tempfile.TemporaryDirectory() as folder:
            test = Path(folder)/'replay'
            subprocess.run([toolchain.rustc(), '--edition=2024', '-Dwarnings', '--test',
                            SRC/'local_actions/lib.rs', '-o', test], check=True)
            subprocess.run([test], check=True, capture_output=True)

    def test_writer_excludes_history_and_forced_dispatch(self):
        tree = image.Tree()
        tree.file('init', b'/bin/local-actions /run/local-contact LOCAL showmessage= LOCAL highlight= LOCAL messaging=')
        tree.file('bin/xbridge', b'/run/local-contact /run/local-message /run/local-%s WM local=')
        tree.file(xsession.ADAPTER, b'/bin/local-actions')
        payload = (
            b'getuid geteuid getgid getegid getgroups statfs unsetenv libcommhistory.so.0 EventModel8addEvent '
            b'GroupModel8addGroup GroupModel12deleteGroups /usr/bin/tracker-sparql com.nokia.commhistory '
            b'/CommHistoryModel eventsAdded groupsAdded groupsDeleted groupsUpdatedFull groupsUpdated\0 libQtContacts.so.1 '
            b'QContactManager11saveContact QContactManager13removeContact nco:PersonContact nco:nameGiven '
            b'nco:phoneNumber tracker:id 2025550146\0 GroupModel9getGroups GroupModel5group Group14unreadMessages '
            b'Group11lastEventId com.nokia.contacts com.nokia.maemo.meegotouch.Contacts com.nokia.messaging-ui '
            b'com.nokia.Messaging 12serviceOwner 10servicePid 10serviceUid nmo:SMSMessage nmo:isRead nmo:isSent false '
            b'conversation:%2 message:%1\0 tel:%1\0 /usr/bin/lca-tool --string --tracker --printdefault --triggerdefault '
            b'opencontactcardforphonenumber\0 showmessage\0 /run/local-card /run/local-message /run/local-opened '
            b'/run/local-updated LOCAL highlight= LOCAL messaging= LOCAL tracker= LOCAL signal= LOCAL read=')
        tree.file(xsession.ACTION_CHECK, payload, 0o755)
        meta = dict(probe='local_actions')
        check = xsession.verify_local_actions
        check(tree, meta, {})
        url = b'https://github.com/llvm/llvm-project'
        clang = cross.CLANG.encode()
        linker = f'Linker: LLD {cross.VERSION} ({url.decode()} {cross.REVISION})'.encode()
        notes = b'\0'+linker+b'\0rustc version 1.100.1\0'+clang+b'\0'
        with patch.dict(tree.rows, {xsession.ACTION_CHECK: image.Entry(0o100755, payload+notes)}):
            check(tree, meta, {})
        for bad in (notes+url, notes+b'https://example.invalid/', notes+notes,
                    notes.replace(cross.REVISION.encode(), b'0'*40), notes.replace(url, url+b'/other'),
                    b'\0prefix '+clang+b'\0', b'\0'+linker+b' suffix\0'):
            with patch.dict(tree.rows, {xsession.ACTION_CHECK: image.Entry(0o100755, payload+bad)}):
                self.assertRaises(ValueError, check, tree, meta, {})
        for probe in ('media', 'history', None):
            self.assertRaises(ValueError, check, tree, dict(probe=probe), {})
        self.assertRaises(ValueError, check, tree, meta, {xsession.ACTION_CHECK: payload})
        for key in ('init', 'bin/xbridge', xsession.ADAPTER, xsession.ACTION_CHECK):
            with patch.dict(tree.rows, {key: image.Entry(0o100755, b'other')}):
                self.assertRaises(ValueError, check, tree, meta, {})
        for bad in (b'--trigger\0', b'--triggerdesktop', b'--scheme', b'--update', b'/usr/bin/invoker',
                    b'openContactCardForPhoneNumber', b'showMessage', b'markAsRead', b'modifyEvent',
                    b'sms:', b'tel:1', b'callto:', b'http:', b'https:'):
            with patch.dict(tree.rows, {xsession.ACTION_CHECK: image.Entry(0o100755, payload + bad)}):
                self.assertRaises(ValueError, check, tree, meta, {})
        for field in (b'getuid', b'--string', b'--tracker', b'--printdefault', b'--triggerdefault',
                      b'com.nokia.messaging-ui', b'com.nokia.Messaging', b'groupsUpdatedFull', b'message:%1',
                      b'tel:%1', b'2025550146', b'/run/local-card', b'/run/local-opened', b'nmo:isRead',
                      b'nmo:isSent false', b'LOCAL messaging=', b'groupsUpdated\0', b'10serviceUid',
                      b'/run/local-updated', b'LOCAL tracker=', b'LOCAL signal='):
            with patch.dict(tree.rows, {xsession.ACTION_CHECK: image.Entry(0o100755, payload.replace(field, b''))}):
                self.assertRaises(ValueError, check, tree, meta, {})

    def test_no_implicit_writers_in_normal_sessions(self):
        base = 'XSESSION ready=1 mute=0 imports=0 recover=1 text=7 media=2\n'
        rows = ('WM local=card pid=31\n', 'OWNER LocalWriter pid=17 uid=1000 gid=1000\n',
                'LOCAL read=67 service=52 ui=52 sender=52\n', 'EXIT local-actions=0\n')
        text = base+''.join(rows)
        check = xsession.check_runtime
        check(text, replay=False, local_actions=True)
        for row in rows:
            self.assertRaises(ValueError, check, base+row, replay=False)
            self.assertRaises(ValueError, check, text.replace(row, ''), replay=False, local_actions=True)
        for bad in (text+rows[-1], text.replace('local-actions=0', 'local-actions=22'),
                    text+'EXIT history-check=0\n', text+'WM history=opened pid=52\n'):
            self.assertRaises(ValueError, check, bad, replay=False, local_actions=True)

    def test_both_standby_owners_and_exact_unread_event(self):
        apps = retail_ui.launcher.ALL_APPS
        self.assertEqual(probes.CASES['local_actions'][3], ())
        contact = f"BOOST app={apps.index('usr/bin/contacts')+1} pid=31\n"
        launch = f"BOOST app={apps.index('usr/bin/messaging-ui')+1} pid=52\n"
        show = 'LOCAL showmessage=67 previous=43 group=25\n'
        start = 'LOCAL highlight=15 ui=31\n'
        front = 'FRONT messaging-ui id=180004a\n'
        inbox = ('UI_TEST image=7 label=updated front=messaging-ui window=180004a lock=0\n'
                 'WM local=updated pid=52\n')
        tracker = 'LOCAL tracker=67 read=1 previous=1 model=1\n'
        signal = 'LOCAL signal=2 group=25 sender=52 uid=1000\n'
        read = 'LOCAL read=67 service=52 ui=52 sender=52\n'
        cleared = 'EXIT local-actions=0\n'
        text = ('WM replay_after=INIT_DONE\n'+launch+contact+'UI_TEST image=3 label=early front=home window=1\n'+
                start+'FRONT contacts id=2200020\nLOCAL opencontactcardforphonenumber=15 service=31 ui=31\n'
                'UI_TEST image=4 label=card front=contacts window=2200020 lock=0\nWM local=card pid=31\n'
                'UI_TEST image=5 label=contact_home front=home window=1\nLOCAL messaging=52 ui=52\n'+show+front+
                'UI_TEST image=6 label=opened front=messaging-ui window=180004a lock=0\nWM local=opened pid=52\n'
                'OWNER AddressBook pid=31 uid=1000 gid=1000\nOWNER Messages pid=52 uid=1000 gid=1000\n'+
                inbox+tracker+signal+read+cleared)
        check = probes.check_local_actions
        self.assertEqual(check(text, probes.LOCAL_CARD)['notification'], 'groupsUpdatedFull')
        self.assertEqual(check(text.replace('signal=2', 'signal=1'), probes.LOCAL_CARD)['notification'],
                         'groupsUpdated')
        # A direct conversation capture alone left the target unread. Report
        # the actual failure even though this short report lacks later rows.
        opened = text.split(inbox)[0]
        unread = ('LOCAL tracker=67 read=0 previous=1 model=0\n'
                  'LOCAL signal=0 group=25 sender=0 uid=-1\nEXIT local-actions=22\n')
        with self.assertRaisesRegex(ValueError, 'wrong SMS Tracker readback'):
            check(opened+unread, probes.LOCAL_CARD)
        for row, stage in ((show, 'SMS default action'), (tracker, 'SMS Tracker readback'),
                           (signal, 'SMS group notification'), (read, 'SMS read acknowledgement'),
                           (cleared, 'local action cleanup')):
            with self.subTest(row=row), self.assertRaisesRegex(ValueError, 'missing '+stage):
                check(text.split(row)[0], probes.LOCAL_CARD)
        # The first capture showed the correct number on an unknown-contact
        # save form. None of the other receipts can turn it into a known card.
        temporary = 'a47a28c65d9bec9f2c614d6c532532b31e2158839358f28c04574e6f7fda4c96'
        with self.assertRaisesRegex(ValueError, 'contact card body'):
            check(text, temporary)
        with patch.object(probes, 'LOCAL_CARD', 'a'*64):
            self.assertEqual(check(text, 'a'*64)['unread'], [1, 0])
            self.assertRaises(ValueError, check, text, 'b'*64)
            for bad in (text+launch, text+show, text.replace(show+front, front+show),
                        text.replace(launch, '').replace(show, show+launch),
                        text.replace(contact, '').replace(start, start+contact),
                        text.replace('messaging=52', 'messaging=0'), text.replace('messaging=52', 'messaging=-1'),
                        text.replace('messaging=52 ui=52', 'messaging=52 ui=53'),
                        text.replace('highlight=15', 'highlight=18'), text.replace('id=2200020', 'id=2200021'),
                        text.replace('window=180004a', 'window=180004b'), text+front, text.replace(inbox, ''),
                        text.replace(inbox, inbox.replace('180004a', '180004b')),
                        text.replace('updated pid=52', 'updated pid=51'),
                        text.replace(cleared, 'EXIT local-actions=25\n'),
                        text.replace('INIT_DONE', 'startup'), text.replace('service=31', 'service=32'),
                        text.replace('ui=31', 'ui=52'), text.replace('service=52', 'service=53'),
                        text.replace('ui=52', 'ui=31'), text.replace('sender=52', 'sender=31'),
                        text.replace('read=67', 'read=43'), text.replace('previous=43', 'previous=67'),
                        text.replace('tracker=67', 'tracker=43'), text.replace('read=1', 'read=0'),
                        text.replace('model=1', 'model=0'), text.replace('previous=1', 'previous=0'),
                        text.replace('signal=2', 'signal=0'), text.replace('signal=2', 'signal=3'),
                        text.replace('signal=2 group=25', 'signal=1 group=26'),
                        text.replace('sender=52 uid=1000', 'sender=52 uid=0'),
                        text.replace('sender=52 uid=1000', 'sender=31 uid=1000'),
                        text.replace('opened pid=52', 'opened pid=51'), text.replace('card pid=31', 'card pid=52'),
                        text.replace('pid=52 uid=1000', 'pid=52 uid=0'), text.replace(contact, '')):
                self.assertRaises(ValueError, check, bad, 'a'*64)
