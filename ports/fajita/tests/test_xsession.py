"""PR1.3 load-launcher jobs and the isolated desktop data replay."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import image
import xsession as session


class Session(unittest.TestCase):
    proof = 'XSESSION ready=1 mute=0 imports=0 recover=1 text=7 media=2\n'
    steps = ['EXIT clipboard-put=0\n', 'EXIT clipboard-get=0\n', 'EXIT birthday-check=0\n']

    def test_live_queries_and_stopped_jobs(self):
        for mute in (0, 1):
            text = self.proof.replace('mute=0', f'mute={mute}')
            self.assertEqual(session.check_runtime(text, replay=False),
                             dict(mute=bool(mute), active_imports=0, observer_filters=4,
                                  clipboard_replay=False, birthday_replay=False))
        for field in ('ready=0', 'mute=-1', 'imports=-1', 'imports=1', 'recover=0', 'text=3', 'media=6'):
            key = field.split('=')[0]
            old = next(x for x in self.proof.split() if x.startswith(key+'='))
            self.assertRaises(ValueError, session.check_runtime, self.proof.replace(old, field), replay=False)
        for job in ('contactsd', 'clipboard', 'commhistoryd', 'ohm-session-agent'):
            self.assertRaises(ValueError, session.check_runtime, self.proof+f'EXIT {job}=0\n', replay=False)
        for text in ('', self.proof*2, self.proof.rstrip()+' extra\n'):
            self.assertRaises(ValueError, session.check_runtime, text, replay=False)

    def test_replay_only_after_successful_writer_and_reader_exit(self):
        put, get, birthday = self.steps
        replay = self.proof+put+get+birthday
        result = session.check_runtime(replay, replay=True)
        self.assertTrue(result['clipboard_replay'] and result['birthday_replay'])
        for bad in ('', get+put+birthday, put+get, put+birthday, get+birthday, put+get+get+birthday):
            self.assertRaises(ValueError, session.check_runtime, self.proof+bad, replay=True)
        for step in self.steps:
            self.assertRaises(ValueError, session.check_runtime, self.proof+step, replay=False)
            failed = replay.replace(step, step.replace('=0', '=6'))
            self.assertRaises(ValueError, session.check_runtime, failed, replay=True)

    def test_history_must_finish_in_its_own_probe(self):
        evidence = ('PROCESS HistoryWriter /bin/history-check pid=42 QtGui=1 libcommhistory.so.0=1 emulation=0\n'
                    'WM history=phone pid=45\nEXIT history-check=0\n')
        session.check_runtime(self.proof+evidence, replay=False, history=True)
        for row in evidence.splitlines(True):
            self.assertRaises(ValueError, session.check_runtime, self.proof+row, replay=False)
            self.assertRaises(ValueError, session.check_runtime, self.proof+evidence.replace(row, ''),
                              replay=False, history=True)
        for bad in (evidence+evidence, evidence.replace('check=0', 'check=10')):
            self.assertRaises(ValueError, session.check_runtime, self.proof+bad, replay=False, history=True)
        for role in ('HistoryContacts', 'HistoryOwner'):
            self.assertRaises(ValueError, session.check_runtime, self.proof+f'OWNER {role} pid=42 uid=1000 gid=1000\n',
                              replay=False)
        self.assertRaises(ValueError, session.check_runtime, self.proof+''.join(self.steps)+evidence,
                          replay=True, history=True)

    def test_pinned_jobs_and_isolation(self):
        tree = image.Tree()
        pins, sources, late = {}, {}, {}
        for path, item in session.PINS.items():
            self.assertEqual(item['source'], '/'+path)
            data = path.encode()
            sources[path] = dict(source='/'+path, sha256=image.sha(data))
            pins[path] = dict(sources[path], size=len(data))
            if path in session.LATE:
                late[path] = data
            else:
                tree.file(path, data)
        meta = dict(sources=sources)
        init = (b'/usr/bin/ohm-session-agent /usr/bin/contactsd /usr/bin/commhistoryd /usr/bin/clipboard '
                b'DBUS_SESSION_BUS_PID /tmp/session_bus_address.user /usr/lib/libfajita-contactsd.so')
        tree.file('init', init, 0o755)
        tree.file('bin/bus-check', b'GetMute hasActiveImports ObserverChannelFilter Recover '
                  b'/home/user/.cache/contactsd/calendar.stamp', 0o755)
        tree.file(session.ADAPTER, b'/usr/bin/contactsd /proc/self/exe TrackerReadAccess '
                  b'TrackerWriteAccess /home/user/.cache', 0o755)
        with patch.dict(session.PINS, pins, clear=True):
            session.verify(tree, meta, late)
            for path in late:
                self.assertRaises(ValueError, session.verify, tree, meta, late | {path: b'wrong'})
            for path in ('usr/lib/contactsd-1.0/plugins/libsim.so', 'usr/share/telepathy/clients/Extra.client',
                         'usr/share/dbus-1/services/org.freedesktop.Telepathy.Client.Extra.service'):
                self.assertRaises(ValueError, session.verify, tree, meta, late | {path: b'extra'})
            for path in ('usr/share/dbus-1/services/com.nokia.CommHistory.service',
                         'usr/share/telepathy/clients/CommHistory.client', session.ADAPTER):
                entry = tree.rows[path]
                with patch.dict(tree.rows, {path: image.Entry(entry.mode, entry.data+b'creds_getpeer')}):
                    self.assertRaises(ValueError, session.verify, tree, meta, late)
            replay = dict(meta, desktop_check=True)
            self.assertRaises(ValueError, session.verify, tree, replay, late)
            tree.file(session.CHECK, b'QClipboard /usr/bin/tracker-sparql nco:birthDate '
                      b'Birthday-Nokia DateDeleted sqlite3_open_v2', 0o755)
            self.assertRaises(ValueError, session.verify, tree, meta, late)
            self.assertRaises(ValueError, session.verify, tree, replay, late)
            tree.rows['init'] = image.Entry(0o100755, init+b' /bin/session-check')
            session.verify(tree, replay, late)
            self.assertRaises(ValueError, session.verify, tree, meta, late)
