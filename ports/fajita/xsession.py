"""Offline jobs from the PR1.3 X session's load launcher."""
import json
from pathlib import Path
import re
import stat

from image import require, sha

PINS = json.loads(Path(__file__).with_name('inputs.json').read_bytes())['xsession']
LATE = {p: dict(size=v['size'], sha256=v['sha256']) for p, v in PINS.items()
        if p.startswith(('usr/bin/', 'usr/lib/'))}
ADAPTER = 'usr/lib/libfajita-contactsd.so'
CHECK = 'bin/session-check'
HISTORY_CHECK = 'bin/history-check'
HISTORY_LIB = 'lib/libcommhistory.so.0'
HISTORY_SHA = '7e36dc5de9abb80e789304ec5c36c436dc80cd2d578d6581ae8b98eed5e671f0'
ROUTES = {
    'org.freedesktop.ohm_session_agent': 'SessionAgent',
    'org.maemo.Playback.Manager': 'Policy',
    'com.nokia.contactsd': 'ContactsDaemon',
    'com.nokia.CommHistory': 'History',
    'org.freedesktop.Telepathy.Client.CommHistory': 'History',
}
PROCESSES = {
    'SessionAgent': ('usr/bin/ohm-session-agent', 'libdbus-1.so.3'),
    'ContactsDaemon': ('usr/bin/contactsd', 'libbirthdayplugin.so'),
    'History': ('usr/bin/commhistoryd', 'libcommhistory.so.0'),
    'Clipboard': ('usr/bin/clipboard', 'libQtGui.so.4'),
}
MODULES = {
    'PlaybackPolicy': ('Policy', 'libohm_media.so'),
    'ContactsEngine': ('ContactsDaemon', 'libqtcontacts_tracker.so'),
    'ContactsOwner': ('ContactsDaemon', 'libfajita-contactsd.so'),
    'ContactsCleanup': ('ContactsDaemon', 'libgarbagecollectorplugin.so'),
    'ContactsFixes': ('ContactsDaemon', 'libcontactshotfixesplugin.so'),
    'HistoryObserver': ('History', 'libtelepathy-qt4.so.1'),
}


def select(retail):
    for name, pin in PINS.items():
        retail.include(pin['source'], executable=name in LATE)


def verify_history(tree, meta, late):
    enabled = meta.get('probe') == 'history'
    init = tree.resolve('init')
    bridge = tree.resolve('bin/xbridge')
    require(HISTORY_CHECK not in late and (HISTORY_CHECK in tree.rows) == (b'/bin/history-check' in init)
            == (b'/bin/history-check' in tree.resolve(ADAPTER))
            == (b'/run/history-' in bridge) == (b'WM history=' in bridge) == enabled,
            'missing history replay or writer outside its diagnostic')
    require(meta['sources'].get(HISTORY_LIB) ==
            dict(source='/usr/lib/libcommhistory.so.0.0.1', sha256=HISTORY_SHA) and
            sha(tree.resolve(HISTORY_LIB)) == HISTORY_SHA, 'wrong PR1.3 CommHistory ABI')
    if enabled:
        require(tree.rows[HISTORY_CHECK].mode == 0o100755 and b'/run/history-unread-%lu' in bridge,
                'wrong history writer mode or missing window owner marker')
        writer = tree.resolve(HISTORY_CHECK)
        require(all(word in writer for word in (b'libcommhistory.so.0', b'EventModel8addEvent', b'GroupModel8addGroup',
                b'EventModel11deleteEvent', b'GroupModel12deleteGroups', b'/usr/bin/tracker-sparql',
                b'com.nokia.commhistory', b'/CommHistoryModel', b'eventsAdded', b'eventDeleted',
                b'groupsAdded', b'groupsDeleted', b'commhistory:call-channels', b'commhistory:message-channels',
                b'libQtContacts.so.1', b'QContactManager11saveContact', b'QContactManager13removeContact',
                b'nco:PersonContact', b'nco:nameGiven', b'nco:phoneNumber', b'tracker:id',
                b'GroupModel9getGroups', b'GroupModel5group', b'Group14unreadMessages', b'Group11lastEventId',
                b'com.nokia.messaging-ui', b'12serviceOwner', b'10servicePid', b'groupsUpdatedFull', b'nmo:isRead',
                b'/run/history-recent', b'/run/history-call', b'/run/history-messages', b'/run/history-thread',
                b'/run/history-caller', b'/run/history-renamed_call', b'/run/history-sender',
                b'/run/history-renamed_sender', b'/run/history-unread-', b'/run/history-opened',
                b'/run/history-conversation', b'/run/history-received')) and not any(word in writer for word in
                (b'--update', b'libtelepathy', b'dbus_connection_send', b'libsqlite3', b'markAsRead',
                 b'modifyEvent', b'modifyGroup')),
                'wrong history data path')


def verify(tree, meta, late):
    replay = bool(meta.get('desktop_check'))
    init = tree.resolve('init')
    for name, pin in PINS.items():
        data = late.get(name) if name in LATE else tree.resolve(name)
        require((name in tree.rows) != (name in LATE) and
                meta['sources'].get(name) == dict(source='/'+name, sha256=pin['sha256']) and
                data and len(data) == pin['size'] and sha(data) == pin['sha256'],
                'wrong PR1.3 session input '+name)
    files = {p for p, entry in tree.rows.items() if not stat.S_ISDIR(entry.mode)} | late.keys()
    for prefix in ('usr/lib/contactsd-1.0/', 'usr/share/telepathy/clients/',
                   'usr/share/dbus-1/services/org.freedesktop.Telepathy.'):
        require({n for n in files if n.startswith(prefix)} == {n for n in PINS if n.startswith(prefix)},
                'unexpected session component in '+prefix)
    adapter = tree.resolve(ADAPTER)
    observer = tree.resolve('bin/bus-check')
    require(all(('/'+path).encode() in init for path, _ in PROCESSES.values()) and
            b'DBUS_SESSION_BUS_PID' in init and b'/tmp/session_bus_address.user' in init and
            all(k in observer for k in (b'GetMute', b'hasActiveImports', b'ObserverChannelFilter',
                                        b'Recover', b'/home/user/.cache/contactsd/calendar.stamp')) and
            ('/'+ADAPTER).encode() in init and
            all(k in adapter for k in (b'/usr/bin/contactsd', b'/proc/self/exe', b'TrackerReadAccess',
                                       b'TrackerWriteAccess', b'/home/user/.cache')) and
            not any(k in adapter for k in (b'creds_confine2', b'creds_getpeer', b'metadata-users')),
            'missing session jobs or wrong Tracker owner mapping')
    require(CHECK not in late and (CHECK in tree.rows) == (('/'+CHECK).encode() in init) == replay,
            'session data probe outside desktop replay or missing')
    if replay:
        client = tree.resolve(CHECK)
        require(stat.S_ISREG(tree.rows[CHECK].mode) and tree.rows[CHECK].mode & 0o111 and
                all(k in client for k in (b'QClipboard', b'/usr/bin/tracker-sparql', b'nco:birthDate',
                                          b'Birthday-Nokia', b'DateDeleted', b'sqlite3_open_v2')),
                'wrong replay session client')


def check_runtime(text, *, replay, history=False):
    records = re.findall(r'^XSESSION (.*)$', text, re.M)
    proof = len(records) == 1 and re.fullmatch(r'ready=1 mute=([01]) imports=0 recover=1 text=7 media=2', records[0])
    require(proof and not re.search(r'^EXIT (?:ohm-session-agent|contactsd|commhistoryd|clipboard)=', text, re.M),
            'incomplete session interfaces or stopped job')
    exits = re.findall(r'^EXIT (clipboard-put|clipboard-get|birthday-check)=(.*)$', text, re.M)
    require(exits == ([('clipboard-put', '0'), ('clipboard-get', '0'), ('birthday-check', '0')] if replay else []),
            'missing clipboard transfer or birthday change, or unexpected test data')
    require(not (replay and history) and
            re.findall(r'^EXIT history-check=(.*)$', text, re.M) == (['0'] if history else []) and
            bool(re.search(r'^WM history=', text, re.M)) == history and
            bool(re.search(r'^(?:PROCESS|OWNER) History(?:Writer|Store|Contacts|Owner) ', text, re.M)) == history,
            'incomplete history replay or unexpected history writer')
    return dict(mute=bool(int(proof[1])), active_imports=0, observer_filters=4,
                clipboard_replay=replay, birthday_replay=replay)
