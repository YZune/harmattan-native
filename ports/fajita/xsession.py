"""Offline jobs from the PR1.3 X session's load launcher."""
import json
from pathlib import Path
import re
import stat

import probe_groups
from image import require, sha
from shared import cross

PINS = json.loads(Path(__file__).with_name('inputs.json').read_bytes())['xsession']
LATE = {p: dict(size=v['size'], sha256=v['sha256']) for p, v in PINS.items()
        if p.startswith(('usr/bin/', 'usr/lib/'))}
ADAPTER = 'usr/lib/libfajita-contactsd.so'
CHECK = 'bin/session-check'
SLIDE = 'usr/lib/libfajita-slide-check.so'
HISTORY_CHECK = 'bin/history-check'
ACTION_CHECK = 'bin/local-actions'
FEEDS_CHECK = 'bin/feeds-check'
FEED_UTILITY = 'usr/bin/feed-utility'
FEED_UTILITY_SHA = '5402c8c70e8bae96d4ddb90352736e4063f80b48907fefb68d8d5e74143ee049'
SEARCH_CHECK = 'bin/search-check'
HISTORY_LIB = 'lib/libcommhistory.so.0'
HISTORY_SHA = '7e36dc5de9abb80e789304ec5c36c436dc80cd2d578d6581ae8b98eed5e671f0'
ROUTES = {
    'com.nokia.FeedEngine': 'FeedEngine',
    'org.freedesktop.ohm_session_agent': 'SessionAgent',
    'org.maemo.Playback.Manager': 'Policy',
    'com.nokia.contactsd': 'ContactsDaemon',
    'com.nokia.CommHistory': 'History',
    'org.freedesktop.Telepathy.Client.CommHistory': 'History',
}
PROCESSES = {
    'FeedEngine': ('usr/bin/feedengine', 'libFeedsCore.so.1'),
    'SmartSearch': ('usr/bin/smartsearch', 'libtracker-sparql-0.10.so'),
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


def verify_feeds(tree, meta, late):
    enabled = 'feeds' in probe_groups.members(meta.get('probe'))
    init, bridge = tree.resolve('init'), tree.resolve('bin/xbridge')
    require((FEED_UTILITY in meta['sources']) == (b'/bin/feeds-check' in init)
            == (b'WM feeds=' in bridge) == (b'/run/feeds-read' in bridge)
            == (b'/run/feeds-read' in init) == enabled, 'wrong feed replay')
    for name in (FEED_UTILITY, FEEDS_CHECK):
        require(name not in late and (name in tree.rows) == enabled and
                (not enabled or tree.rows[name].mode == 0o100755), 'misplaced feed probe '+name)
    if enabled:
        require(meta['sources'][FEED_UTILITY] == dict(source='/'+FEED_UTILITY, sha256=FEED_UTILITY_SHA)
                and sha(tree.resolve(FEED_UTILITY)) == FEED_UTILITY_SHA, 'wrong PR1.3 feed utility')
        check = tree.resolve(FEEDS_CHECK)
        require(all(k in check for k in (b'/usr/bin/feed-utility', b'/usr/bin/tracker-sparql',
                                          b'com.nokia.FeedReader', b'com.nokia.FeedEngine',
                                          b'nie:isLogicalPartOf', b'nmo:isRead', b'https://example.invalid/one',
                                          b'/tmp/feeds-XXXXXX.xml', b'rssatom', b'unsubscribe',
                                          b'FEEDS subscriptions=2,3,2'))
                and not any(k in check for k in (b'--update', b'INSERT ', b'DELETE ', b'sqlite3_')),
                'wrong feed data path')


def verify_search(tree, meta, late):
    enabled = meta.get('probe') == 'search'
    init, bridge = tree.resolve('init'), tree.resolve('bin/xbridge')
    marker = b'/run/search-indexed'
    require(SEARCH_CHECK not in late and (SEARCH_CHECK in tree.rows) == (b'/bin/search-check' in init)
            == (b'WM search=' in bridge) == (marker in init) == (marker in bridge) == enabled,
            'misplaced search diagnostic or missing local result guard')
    if enabled:
        reader = tree.resolve(SEARCH_CHECK)
        require(tree.rows[SEARCH_CHECK].mode == 0o100755 and
                all(k in reader for k in (b'sqlite3_open_v2', b'sqlite3_prepare_v2', b'/home/user/.cache/tracker/meta.db',
                                           b'/home/user/.smartsearch/vtvmc.db', b'nfo:SoftwareApplication',
                                           b'calc.desktop', b'KEYWORDS', b'nco:PersonContact', b'FIRST_NAME')) and
                not any(k in reader for k in (b'INSERT ', b'UPDATE ', b'DELETE ', b'sqlite3_exec', b'tracker-sparql')),
                'wrong search index reader')


def verify_local_actions(tree, meta, late):
    enabled = meta.get('probe') == 'local_actions'
    init, bridge = tree.resolve('init'), tree.resolve('bin/xbridge')
    require(ACTION_CHECK not in late and (ACTION_CHECK in tree.rows) ==
            (b'/bin/local-actions' in init) == (b'/bin/local-actions' in tree.resolve(ADAPTER)) ==
            (b'/run/local-contact' in init) == (b'LOCAL showmessage=' in init) ==
            (b'LOCAL highlight=' in init) == (b'LOCAL messaging=' in init) ==
            (b'/run/local-contact' in bridge) == (b'/run/local-message' in bridge) ==
            (b'/run/local-%s' in bridge) ==
            (b'WM local=' in bridge) == enabled, 'misplaced local action writer or replay')
    if not enabled:
        return
    writer = tree.resolve(ACTION_CHECK)
    # The pinned linker and compiler each emit their revision URL in
    # .comment. Ignore at most one complete NUL-delimited record of each
    # kind. Keep the URL forbidden when used on its own or in other text.
    for note in (cross.CLANG, cross.CLANG.replace('clang version ', 'Linker: LLD ', 1)):
        writer = writer.replace(b'\0'+note.encode()+b'\0', b'\0', 1)
    required = (
        b'getuid', b'geteuid', b'getgid', b'getegid', b'getgroups', b'statfs', b'unsetenv',
        b'libQtContacts.so.1', b'QContactManager11saveContact', b'QContactManager13removeContact',
        b'nco:PersonContact', b'nco:nameGiven', b'nco:phoneNumber', b'tracker:id', b'2025550146\0',
        b'libcommhistory.so.0', b'EventModel8addEvent', b'GroupModel8addGroup', b'GroupModel12deleteGroups',
        b'GroupModel9getGroups', b'GroupModel5group', b'Group14unreadMessages', b'Group11lastEventId',
        b'com.nokia.commhistory', b'/CommHistoryModel', b'eventsAdded', b'groupsAdded', b'groupsDeleted',
        b'groupsUpdatedFull', b'groupsUpdated\0', b'com.nokia.contacts', b'com.nokia.maemo.meegotouch.Contacts',
        b'com.nokia.Messaging', b'com.nokia.messaging-ui', b'12serviceOwner', b'10servicePid', b'10serviceUid',
        b'/usr/bin/tracker-sparql', b'nmo:SMSMessage', b'nmo:isRead', b'nmo:isSent false',
        b'conversation:%', b'message:%1\0', b'tel:%1\0', b'/usr/bin/lca-tool', b'--string', b'--tracker',
        b'--printdefault', b'--triggerdefault', b'opencontactcardforphonenumber\0', b'showmessage\0',
        b'/run/local-card', b'/run/local-message', b'/run/local-opened', b'/run/local-updated', b'LOCAL read=',
        b'LOCAL highlight=', b'LOCAL messaging=', b'LOCAL signal=', b'LOCAL tracker=',
    )
    forbidden = (
        b'--update', b'libtelepathy', b'dbus_connection_send', b'libsqlite3', b'markAsRead',
        b'modifyEvent', b'modifyGroup', b'--file', b'--scheme', b'--trigger\0', b'--triggerdesktop',
        b'--setmimedefault', b'openContactCardForPhoneNumber', b'showMessage', b'/usr/bin/invoker',
        b'/usr/bin/messaging-ui', b'/usr/bin/contacts', b'callto:', b'sms:', b'wtai:', b'/run/history-',
        b'http:', b'https:', b'mailto:',
    )
    require(tree.rows[ACTION_CHECK].mode == 0o100755 and all(word in writer for word in required)
            and b'tel:' not in writer.replace(b'tel:%1\0', b'') and not any(word in writer for word in forbidden),
            'wrong local action data path')


def verify_history(tree, meta, late):
    verify_local_actions(tree, meta, late)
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
    for name, pin in PINS.items():
        data = late.get(name) if name in LATE else tree.resolve(name)
        require((name in tree.rows) != (name in LATE) and
                meta['sources'].get(name) == dict(source='/'+name, sha256=pin['sha256']) and
                data and len(data) == pin['size'] and sha(data) == pin['sha256'],
                'wrong PR1.3 session input '+name)
    files = {p for p, entry in tree.rows.items() if not stat.S_ISDIR(entry.mode)} | late.keys()
    for prefix in ('usr/share/feedengine/', 'usr/lib/feedengine/', 'usr/lib/feedreader/',
                   'etc/xdg/feedreader/', 'etc/xdg/feedengine/', 'usr/share/smartsearch/',
                   'usr/lib/contactsd-1.0/', 'usr/share/telepathy/clients/',
                   'usr/share/dbus-1/services/org.freedesktop.Telepathy.'):
        expected = {n for n in PINS if n.startswith(prefix)}
        if meta.get('pr13_setup'):
            from core.pr13 import first_use
            if first_use.ACTIVATION.startswith(prefix):
                expected.add(first_use.ACTIVATION)
        if (meta.get('hardware') or {}).get('wcn739') in ('phone', 'incoming', 'daily') and prefix == 'usr/share/telepathy/clients/':
            expected.add(prefix+'CallUi.client')
        if (meta.get('hardware') or {}).get('wcn739') == 'daily':
            import message_bus
            expected.update(name for name in message_bus.SMS if name.startswith(prefix))
        require({n for n in files if n.startswith(prefix)} == expected,
                'unexpected session component in '+prefix)
    verify_clients(tree, meta, late)


def verify_clients(tree, meta, late):
    replay = bool(meta.get('desktop_check'))
    init = tree.resolve('init')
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
    slide = meta.get('keyboard_slide', False)
    require(SLIDE not in late and (SLIDE in tree.rows) == (('/'+SLIDE).encode() in init) ==
            (b'IME_SLIDE ' in init) == slide, 'wrong keyboard animation observer')
    if slide:
        observer = tree.resolve(SLIDE)
        require(all(k in observer for k in (b'QAbstractAnimation5start', b'finished()', b'IME_SLIDE ',
                                            b'clock_gettime', b'QMetaObject7connect')) and
                not any(k in observer for k in (b'setCurrentTime', b'setDuration', b'setEasingCurve', b'setDirection')),
                'invalid Qt slide observer')
    require(CHECK not in late and (CHECK in tree.rows) == (('/'+CHECK).encode() in init) == replay,
            'session data probe outside desktop replay or missing')
    if replay:
        client = tree.resolve(CHECK)
        require(stat.S_ISREG(tree.rows[CHECK].mode) and tree.rows[CHECK].mode & 0o111 and
                all(k in client for k in (b'QClipboard', b'/usr/bin/tracker-sparql', b'nco:birthDate',
                                          b'Birthday-Nokia', b'DateDeleted', b'sqlite3_open_v2')),
                'wrong replay session client')


def check_search_peer(text, *, query):
    owners = re.findall(r'^OWNER SmartSearch pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
    require(len(owners) == 1 and int(owners[0]) > 1, 'missing SmartSearch owner')
    pid = owners[0]
    expected = [f'phase=startup pid={pid} listener=1 peers=0 tracker=1 indexed=1']
    if query:
        expected.append(f'phase=query pid={pid} listener=1 peers=1 tracker=1 indexed=1')
    require(re.findall(r'^SEARCH (.*)$', text, re.M) == expected and
            bool(re.search(r'^WM search=', text, re.M)) == query,
            'wrong SmartSearch listener, index or client connection')


def check_runtime(text, *, replay, history=False, local_actions=False):
    records = re.findall(r'^XSESSION (.*)$', text, re.M)
    proof = len(records) == 1 and re.fullmatch(r'ready=1 mute=([01]) imports=0 recover=1 text=7 media=2', records[0])
    require(proof and not re.search(r'^EXIT (?:ohm-session-agent|contactsd|commhistoryd|clipboard|smartsearch|feedengine)=', text, re.M),
            'incomplete session interfaces or stopped job')
    exits = re.findall(r'^EXIT (clipboard-put|clipboard-get|birthday-check)=(.*)$', text, re.M)
    require(exits == ([('clipboard-put', '0'), ('clipboard-get', '0'), ('birthday-check', '0')] if replay else []),
            'missing clipboard transfer or birthday change, or unexpected test data')
    require(not (replay and history) and
            re.findall(r'^EXIT history-check=(.*)$', text, re.M) == (['0'] if history else []) and
            bool(re.search(r'^WM history=', text, re.M)) == history and
            bool(re.search(r'^(?:PROCESS|OWNER) History(?:Writer|Store|Contacts|Owner) ', text, re.M)) == history,
            'incomplete history replay or unexpected history writer')
    require(not (local_actions and (replay or history)) and
            re.findall(r'^EXIT local-actions=(.*)$', text, re.M) == (['0'] if local_actions else []) and
            bool(re.search(r'^WM local=', text, re.M)) == local_actions and
            bool(re.search(r'^LOCAL ', text, re.M)) == local_actions and
            bool(re.search(r'^(?:PROCESS|OWNER) Local(?:Writer|Store|Contacts|Owner) ', text, re.M)) == local_actions,
            'incomplete local actions or unexpected local writer')
    return dict(mute=bool(int(proof[1])), active_imports=0, observer_filters=4,
                clipboard_replay=replay, birthday_replay=replay)
