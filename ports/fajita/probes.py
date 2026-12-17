"""Typed, short offline diagnostics. These never produce a full replay result."""
import re

import apps_replay as apps
import desktop_replay as desk
import retail_pixels as pixels
import retail_ui as ui
from image import require, sha

# Final readback time, subsequent shots, expected swipe returns, boosted apps.
CASES = {
    'phone': (42000, 'phone messages compose inbox final_home', 4, ('call-history', 'messaging-ui')),
    'history': (104500, 'phone recent call caller renamed_call cleared messages sender renamed_sender thread '
                       'unread opened updated conversation received empty_thread inbox final_home',
                4, ('call-history', 'messaging-ui')),
    'keyboard': (27000, 'notes note text stored', 0, ('notes',)),
    'clock': (25500, 'clock add_pressed alarm save_pressed save_released cancelled', 0, ('clock',)),
    'launch': (23800, 'zero calc_home raised', 1, ('calc',)),
    'lock': (25200, 'zero locked_again resumed', 0, ('calc',)),
    'wallpaper': (38500, 'settings light wallpaper preview editor_home reopened discarded chosen applied',
                  1, ('duicontrolpanel.launch',)),
}
CASES['feedback'] = CASES['keyboard']


# Include the full alarm list around the 42 x 43 Add button, or the full
# sheet header around Save. The clock hands and status time can move.
ADD_PRESSED = 'c85546ab286838dd108c6cbdcdd0e2e543bdb48b44d500cf85abb396983778d9'
SAVE_NORMAL = '51a850e07ec22dbef488a7412e9c1db45d736b99543a6ff3b0ea94256d7dc88c'
SAVE_PRESSED = '42526a9927523fa1f9670916018a3f9589ea5dd2fe46edcc054d2f336166b274'
RECIPIENTS = 'dd7bce00d9c544c23ca5e974f69cf1fce131a5752345c029d3accc5462c119eb'

# Whole 480 x 818 bodies below the live status bar. Deletion clears the
# thread in place. Back then shows the original empty list.
HISTORY_ROLES = {
    'Phone': 'phone recent call caller renamed_call cleared',
    'Messages': 'messages sender renamed_sender thread unread opened updated conversation received empty_thread inbox',
}
HISTORY_CLIENTS = {
    **desk.HISTORY_CLIENTS,
    'CallStore': ('usr/bin/call-history', 'libqsparqltrackerdirect.so'),
    'MessageStore': ('usr/bin/messaging-ui', 'libqsparqltrackerdirect.so'),
    'CallContacts': ('usr/bin/call-history', 'libqtcontacts_tracker.so'),
    'MessageContacts': ('usr/bin/messaging-ui', 'libqtcontacts_tracker.so'),
    'HistoryContacts': (ui.xsession.HISTORY_CHECK, 'libqtcontacts_tracker.so'),
    'HistoryOwner': (ui.xsession.HISTORY_CHECK, 'libfajita-contactsd.so'),
    'HistoryWriter': (ui.xsession.HISTORY_CHECK, 'libcommhistory.so.0'),
    'HistoryStore': (ui.xsession.HISTORY_CHECK, 'libqsparqltrackerdirect.so'),
    'History': ui.xsession.PROCESSES['History'],
}
HISTORY = {
    'recent': '2714a45b968582ae165f62e77b26233113f7bb27f822eba12cd37fb8b42a8788',
    'call': '05378ec6a17efaeaa9b134e5505f2322fedb514a796ebd43daab036b8dfa057d',
    'caller': 'd617267783159d4ef2cbcaf591b57cbd44e92df3a86ab8a2634b09a3b41fea13',
    'renamed_call': '70b7d6fe389909b708610d5a9dcf430741ebb909f3f1ec49333a4b7e51c888c5',
    'sender': 'ea7171eb581a2fb46de609f4952f94fa826d4a470c3c681a87249dc91cd26d9f',
    'renamed_sender': '03a23206c037ab8f93c1e4d9ae672b426f236d0eb05db02cc86d455a8dfa064e',
    'unread': 'd5fd3ae4d288779c33a6702d6af03a6284d00233dca74a8ba86b95266b451626',
    'thread': 'd43f7d9ba8b4a281bcc5c15fbf6c57275c5e23577fdfa1c3bfedce445287cc1c',
    'updated': '58ae603c21e1ccaff1b9199e7feeef566789895139b718e8dc4dda0515daf258',
    'conversation': 'd362b26aae4c28630ec81c0090725d3e0804ff4d1185a8ee49ef51f08e5147c9',
    'received': '931bd6d48b4a406b54c634d087eb725290fd031d586daa5b3263b32c54dac8f9',
    'empty_thread': 'b0bbb8f24565cf55dea96d6dfc66a0fa8542ec5df01b26c25b08b0de3648b5e5',
    'inbox': '31cd688eb6d977e860999d9e6605c5412dbf1fb2178485939ca713eb07837bfe',
}


def check_history_frame(key, rgb):
    reference = {'cleared': 'recent', 'opened': 'conversation'}.get(key, key)
    require(reference in HISTORY and sha(rgb[36*1440:]) == HISTORY[reference], 'wrong PR1.3 history view '+key)


def check_history(text):
    expected = []
    for role, shots in HISTORY_ROLES.items():
        pids = re.findall(rf'^OWNER {role} pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
        require(len(pids) == 1, 'missing history client '+role)
        expected.extend(f'{key} pid={pids[0]}' for key in shots.split())
    require(re.findall(r'^WM history=(.*)$', text, re.M) == expected and
            len(re.findall(r'^FRONT messaging-ui ', text, re.M)) == 1,
            'wrong history window owner or repeated Messaging activation')
    return dict(calls=1, groups=1, messages=3, renames=2, unread=[1, 0], cleared=True)


def check_recipients(rgb):
    # Check the whole sheet header and both labels. Only the blinking
    # caret and its antialiased edge at x=135..137 are time dependent.
    labels = desk.crop(rgb, 0, 108, 135, 180) + desk.crop(rgb, 138, 108, 480, 180)
    require(sha(rgb[36*1440:108*1440]+labels) == RECIPIENTS, 'wrong Messaging recipient labels or sheet header')


def check_clock(key, rgb):
    if key in ('clock', 'cancelled'):
        apps.check_render('clock', rgb)
    elif key == 'add_pressed':
        require(sha(rgb[508*1440:]) == ADD_PRESSED, 'wrong Clock Add press')
    else:
        expected = SAVE_PRESSED if key == 'save_pressed' else SAVE_NORMAL
        require(sha(rgb[36*1440:108*1440]) == expected, 'wrong Clock sheet header '+key)


def completion(meta, text):
    require(ui.mode(meta) and meta.get('probe') in CASES, 'not an isolated probe')
    name = meta['probe']
    rows = re.findall(r'^WM probe=(.*)$', text, re.M)
    row = len(rows) == 1 and re.fullmatch(name+r' ms=([1-9]\d{3,5})', rows[0])
    require(row and CASES[name][0]+2000 <= int(row[1]) < ui.CHECK_SECONDS*1000 and
            re.findall(r'^PROBE (.*)$', text, re.M) == ['case='+name+' isolated=1'] and
            0 < text.rfind('\nUI_TEST image=') < text.index('\nWM probe=') < text.index('\nEND status=0'),
            'missing, early or mixed diagnostic completion')
    return int(row[1])


def check_session(session, text, meta):
    from motion_replay import grid_tag

    name = meta['probe']
    elapsed = completion(meta, text)
    _, extra, swipes, dispatch = CASES[name]
    cancel = name in ('lock', 'wallpaper')
    shots = ['home', 'lock'] + (['cancel'] if cancel else []) + ['unlocked', 'early'] + extra.split()
    roles = dict.fromkeys(shots, 'home')
    clients = ui.SYSTEM_CLIENTS.copy()
    if name == 'wallpaper':
        roles.update({k: ui.ROLES[k] for k in extra.split()})
        applet = dict(Wallpaper=(ui.DCP, 'libwallpaperapplet2.so'), DCP=(ui.DCP, 'libduicontrolpanel.so'),
                      ControlPanelAdapter=(ui.DCP, 'libfajita-dcp.so'))
        ui.check_applet(text, 'wallpaper', applet)
        clients.update(applet)
    elif name == 'phone':
        roles.update(phone='call-history', messages='messaging-ui', compose='messaging-ui', inbox='messaging-ui')
        clients.update(desk.HISTORY_CLIENTS)
        clients['Recipients'] = ('usr/bin/messaging-ui', 'librecipients-editor2.so.1')
    elif name == 'history':
        for role, keys in HISTORY_ROLES.items():
            roles.update(dict.fromkeys(keys.split(), HISTORY_CLIENTS[role][0].split('/')[-1]))
        clients.update(HISTORY_CLIENTS)
    elif name == 'clock':
        roles.update(dict.fromkeys(extra.split(), 'clock'))
        clients.update(Clock=apps.CLIENTS['Clock'], ClockViews=('usr/bin/clock', 'libmeegotouchviews.so.0'))
    elif name in ('keyboard', 'feedback'):
        roles.update(dict.fromkeys(extra.split(), 'notes'))
        clients.update(ui.KEYBOARD_CLIENTS, ProbeNotes=apps.CLIENTS['DailyNotes'])
        pixels.check_shadow_sources(text, (('note', 523), ('text', 523)))
    else:
        roles.update(dict.fromkeys((k for k in extra.split() if k != 'calc_home'), 'calc'))
        clients.update(Calculator=apps.CLIENTS['Calculator'])
    owners = ui.client_owners(text, clients)
    launches = ui.launcher.check_runtime(text, meta)['launches']
    if name == 'wallpaper':
        # DCP may boost an additional settings page in a separate process.
        require(launches and set(launches) == {ui.DCP}, 'unexpected Settings dispatch')
    else:
        require(launches == ['usr/bin/'+app for app in dispatch], 'unexpected diagnostic dispatch')
    count = 2 if name == 'lock' else 1
    locks = ui.check_locks(text)
    require(locks == dict(opened=count, unlocked=count) and
            re.findall(r'^LOCK mode=locked delay=(.*)$', text, re.M) == ['30']*count and
            re.findall(r'^STANDBY visible=(.*)$', text, re.M) == ['1', '0']*count, 'wrong diagnostic lock sequence')
    ui.device_mode.check_keys(text, ('short',)*(count*2))
    images = ui.replay_images(text, shots=shots, roles=roles, locked_shots=('lock', 'cancel', 'locked_again'),
                              swipes=swipes, cancelled=int(cancel))
    frames, windows, tags = {}, {}, {}
    home = [k for k in shots if roles[k] == 'home' and k not in ('lock', 'cancel')]
    for key, window, lock, rgb in ui.verified_frames(session, images):
        if roles[key] != 'duicontrolpanel.launch':
            require(windows.setdefault(roles[key], window) == window, 'replaced diagnostic window '+key)
        if key in ('home', 'lock', 'locked_again'):
            desk.check_render(key, rgb)
        elif name == 'wallpaper' or key == 'cancel':
            ui.check_render(key, rgb)
        elif key in ('phone', 'messages') or (name == 'phone' and key == 'inbox'):
            desk.check_render('messages' if key == 'inbox' else key, rgb)
        elif key == 'compose':
            check_recipients(rgb)
        elif name == 'history' and key not in home:
            check_history_frame(key, rgb)
        elif roles[key] == 'clock':
            check_clock(key, rgb)
        elif key not in home:
            apps.check_render('zero' if key in ('raised', 'resumed') else key, rgb)
        if key in ('note', 'text'):
            require(rgb[523*1440:536*1440] == pixels.keyboard_shadow((255, 255, 255)) and
                    sha(rgb[536*1440:537*1440]) == pixels.NOTES_EDGE, 'wrong Notes shadow or edge')
        if key in ('reopened', 'discarded', 'chosen', 'applied'):
            tags[key] = grid_tag(rgb)
        frames[key] = dict(window=window, lock=lock, body=ui.body_digest(key, rgb, text, home),
                           tiles=sha(rgb[112*1440:268*1440]), background=sha(rgb[240*1440:780*1440]))
    require(all(frames[k]['body'] == frames['home']['body'] for k in home) and
            len(set(windows.values())) == len(windows), 'wrong Home return or shared window')
    if cancel:
        require(frames['cancel']['lock'] == frames['lock']['lock'] and
                frames['cancel']['background'] == frames['lock']['background'], 'lock cancellation failed')
    result = dict(diagnostic=name, elapsed_ms=elapsed, frames=len(frames), clients=owners, **locks)
    if name in ('phone', 'history'):
        desk.check_phone(text, windows['call-history'], windows['home'])
    if name == 'history':
        result['history'] = check_history(text)
    if name == 'clock':
        require(frames['alarm']['body'] == frames['save_released']['body'],
                'alarm sheet changed after moving off Save')
    if name == 'wallpaper':
        result['sheets'] = ui.check_wallpaper(text, frames, tags)
    return result
