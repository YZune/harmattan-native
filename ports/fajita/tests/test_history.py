"""Communication history must traverse the retail models on one live desktop."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import image
import probes
import retail_ui as ui
import xsession


class History(unittest.TestCase):
    def test_writer_is_exclusive_to_history_and_uses_the_pinned_abi(self):
        tree = image.Tree()
        tree.file('init', b'init')
        tree.file('bin/xbridge', b'bridge')
        tree.file(xsession.ADAPTER, b'contactsd')
        tree.file(xsession.HISTORY_LIB, b'pr13')
        library = dict(source='/usr/lib/libcommhistory.so.0.0.1', sha256=image.sha(b'pr13'))
        base = dict(sources={xsession.HISTORY_LIB: library})
        meta = dict(base, probe='history')
        payload = (b'libcommhistory.so.0 EventModel8addEvent GroupModel8addGroup EventModel11deleteEvent '
                   b'GroupModel12deleteGroups /usr/bin/tracker-sparql com.nokia.commhistory /CommHistoryModel '
                   b'eventsAdded eventDeleted groupsAdded groupsDeleted commhistory:call-channels '
                   b'commhistory:message-channels /run/history-recent /run/history-call /run/history-messages '
                   b'libQtContacts.so.1 QContactManager11saveContact QContactManager13removeContact '
                   b'nco:PersonContact nco:nameGiven nco:phoneNumber tracker:id GroupModel9getGroups '
                   b'GroupModel5group Group14unreadMessages Group11lastEventId com.nokia.messaging-ui '
                   b'12serviceOwner 10servicePid groupsUpdatedFull nmo:isRead /run/history-caller /run/history-renamed_call '
                   b'/run/history-sender /run/history-renamed_sender /run/history-unread- /run/history-opened '
                   b'/run/history-thread /run/history-conversation /run/history-received')
        check = xsession.verify_history
        with patch.object(xsession, 'HISTORY_SHA', library['sha256']):
            check(tree, base, {})
            with patch.dict(tree.rows, {xsession.ADAPTER: image.Entry(0o100755, b'/bin/history-check')}):
                self.assertRaises(ValueError, check, tree, base, {})
            self.assertRaises(ValueError, check, tree, meta, {})
            self.assertRaises(ValueError, check, tree, base, {xsession.HISTORY_CHECK: payload})
            tree.file(xsession.HISTORY_CHECK, payload, 0o755)
            self.assertRaises(ValueError, check, tree, meta, {})
            tree.rows['init'] = image.Entry(0o100755, b'/bin/history-check')
            tree.rows['bin/xbridge'] = image.Entry(0o100755, b'WM history= /run/history-unread-%lu')
            self.assertRaises(ValueError, check, tree, meta, {})
            tree.rows[xsession.ADAPTER] = image.Entry(0o100755, b'/bin/history-check')
            check(tree, meta, {})
            with patch.dict(tree.rows, {'bin/xbridge': image.Entry(0o100755, b'WM history= /run/history-unread')}):
                self.assertRaises(ValueError, check, tree, meta, {})
            for other in (base, dict(base, probe='phone'), dict(base, desktop_check=True)):
                self.assertRaises(ValueError, check, tree, other, {})
            for field in payload.split():
                with patch.dict(tree.rows, {xsession.HISTORY_CHECK: image.Entry(0o100755, payload.replace(field, b''))}):
                    self.assertRaises(ValueError, check, tree, meta, {})
            for bad in (b'libtelepathy', b'--update', b'dbus_connection_send', b'libsqlite3',
                        b'markAsReadGroup', b'modifyEvent', b'modifyGroup'):
                with patch.dict(tree.rows, {xsession.HISTORY_CHECK: image.Entry(0o100755, payload + bad)}):
                    self.assertRaises(ValueError, check, tree, meta, {})
            with patch.dict(library, source='/usr/lib/other'):
                self.assertRaises(ValueError, check, tree, meta, {})
            tree.rows[xsession.HISTORY_LIB] = image.Entry(0o100755, b'other')
            self.assertRaises(ValueError, check, tree, meta, {})

    def test_one_process_per_client_and_independent_writer(self):
        rows = []
        pids = {}
        for role, (app, module) in probes.HISTORY_CLIENTS.items():
            pid = pids.setdefault(app, len(pids)+40)
            actual = ui.launcher.DAEMON if app in ui.launcher.APPS else app
            rows.append(f'PROCESS {role} /{actual} pid={pid} QtGui=1 {module}=1 emulation=0')
            rows.append(f'OWNER {role} pid={pid} uid=1000 gid=1000')
            if app != actual:
                rows.append(f'BOOSTED {role} /{app} pid={pid}')
        text = '\n'.join(rows)+'\n'
        ui.client_owners(text, probes.HISTORY_CLIENTS)
        for row in rows:
            self.assertRaises(ValueError, ui.client_owners, text.replace(row, ''), probes.HISTORY_CLIENTS)
        for role in ('CallStore', 'HistoryStore', 'MessageHistory', 'CallContacts', 'MessageContacts',
                     'HistoryContacts', 'HistoryOwner'):
            lines = [line.replace('pid=', 'pid=9') if f' {role} ' in line else line for line in rows]
            self.assertRaises(ValueError, ui.client_owners, '\n'.join(lines), probes.HISTORY_CLIENTS)
        same = text.replace('pid='+str(pids[xsession.HISTORY_CHECK]), 'pid='+str(pids['usr/bin/commhistoryd']))
        self.assertRaises(ValueError, ui.client_owners, same, probes.HISTORY_CLIENTS)

    def test_same_subscribers_from_empty_through_deletion(self):
        text = ('OWNER Phone pid=40 uid=1000 gid=1000\nOWNER Messages pid=41 uid=1000 gid=1000\n'
                'FRONT messaging-ui id=180004a\n')
        for pid, keys in ((40, 'phone recent call caller renamed_call cleared'),
                          (41, 'messages sender renamed_sender thread unread opened updated '
                               'conversation received empty_thread inbox')):
            text += ''.join(f'WM history={key} pid={pid}\n' for key in keys.split())
        self.assertEqual(probes.check_history(text), dict(calls=1, groups=1, messages=3, renames=2,
                                                         unread=[1, 0], cleared=True))
        for bad in ('call pid=40', 'renamed_call pid=40', 'renamed_sender pid=41', 'unread pid=41',
                    'opened pid=41', 'received pid=41', 'thread pid=41', 'updated pid=41', 'inbox pid=41'):
            self.assertRaises(ValueError, probes.check_history, text.replace(bad, bad[:-2]+'42'))
        self.assertRaises(ValueError, probes.check_history, text+'FRONT messaging-ui id=180004a\n')
        self.assertRaises(ValueError, probes.check_history, text.replace('thread', 'updated'))
        for before, after in (('caller', 'renamed_call'), ('sender', 'renamed_sender'), ('unread', 'updated')):
            swapped = text.replace('='+before+' ', '=swap ').replace('='+after+' ', '='+before+' ')
            self.assertRaises(ValueError, probes.check_history, swapped.replace('=swap ', '='+after+' '))

    def test_only_status_bar_may_change(self):
        keys = set('recent call caller renamed_call sender renamed_sender thread unread updated '
                   'conversation received empty_thread inbox'.split())
        self.assertEqual(keys, set(probes.HISTORY))
        self.assertEqual(len(set(probes.HISTORY.values())), len(keys))
        rgb = bytearray(854*1440)
        with patch.dict(probes.HISTORY, recent=image.sha(rgb[36*1440:])):
            rgb[36*1440-1] = 1
            probes.check_history_frame('recent', rgb)
            probes.check_history_frame('cleared', rgb)
            self.assertRaises(ValueError, probes.check_history_frame, 'call', rgb)
            rgb[36*1440] = 1
            self.assertRaises(ValueError, probes.check_history_frame, 'recent', rgb)
        with patch.dict(probes.HISTORY, conversation=image.sha(rgb[36*1440:])):
            probes.check_history_frame('opened', rgb)
            probes.check_history_frame('conversation', rgb)
            rgb[36*1440] = 0
            self.assertRaises(ValueError, probes.check_history_frame, 'opened', rgb)
