"""Typed, short offline diagnostics. These never produce a full replay result."""
import re
import time

import apps_replay as apps
import desktop_replay as desk
import camera739
import office
import video
import accounts
import mail
import sync
import share
import transfer
import appgles
import game_probe
import launcher_grid
import terminal_app
import maps
import drive
import retail_pixels as pixels
import retail_ui as ui
import probe_groups
import connectivity
from image import require, sha

# Final readback time, subsequent shots, expected swipe returns, boosted apps.
CASES = {
    'media': (92500, 'photo photo_home next_photo next_home audio audio_home list_first list_second '
              'list_home audio_again final_home', 5, ('gallery', 'music-suite')),
    'local_actions': (47600, 'card contact_home opened updated final_home', 2, ()),
    'camera': (44700, 'camera_prompt viewfinder viewfinder_again shutter final_home', 1, ('camera-ui',)),
    'video': (54000, 'videos playing_a playing_b final_home', 1, ('video-suite',)),
    'mail': (47000, 'mail mail_accounts final_home', 1, ('fenix', 'accounts-ui')),
    'sync': (39000, 'sync final_home', 1, ('sync-ui',)),
    'share': (39000, 'share final_home', 1, ('share-ui',)),
    'transfer': (39000, 'transfer final_home', 1, ()),
    'services': (90600, 'sync sync_home share share_home transfer final_home', 3,
                 ('sync-ui', 'share-ui')),
    'interaction': (67900, 'zero locked_again resumed calc_home raised raised_home '
                    'clock add_pressed alarm save_pressed save_released cancelled clock_home '
                    'notes note text stored', 3, ('calc', 'clock', 'notes')),
    'terminal': (64600, 'menu terminal_scrolled terminal output minimized task resumed closed launcher fresh_shell final_home', 3, ()),
    'angrybirds': (57000, 'game_scrolled startup menu levels tutorial view stage flight landed final_home', 1, ()),
    'appgl': (39000, 'appgl final_home', 0, ()),
    'maps': (39000, 'maps final_home', 1, ('maps',)),
    'drive': (46000, 'drive_terms drive final_home', 1, ()),
    'maps_clean': (63500, 'maps_account maps_cancelled maps_home maps_resume maps_home2 maps_relaunch final_home', 3,
                   ('usr/bin/maps', 'usr/lib/AccountSetup/bin/oviplugin', 'usr/bin/maps', 'usr/bin/maps')),
    'drive_clean': (59500, 'drive_account drive_home drive_resume drive_exit_home drive_reopen '
                           'drive_exit_home2 final_home', 1,
                    ('usr/lib/AccountSetup/bin/oviplugin',) * 3),
    'accounts': (68500, 'accounts providers providers_more email_setup email_return final_home', 1,
                 ('accounts-ui', 'usr/lib/AccountSetup/bin/emailplugin')),
    'office': (71700, 'documents first_doc pdf_home first_list second_doc office_home office_return final_home',
               3, ('office-tools',)*3),
    'feeds': (56200, 'channels incoming articles post updated feed_home feed_return final_home', 2, ('feedreader',)),
    'search': (134500, 'book_intro contacts form name saved contact_home locked_again awake search matches zero five calc_home '
                      'resumed person card final_home', 3, ('contacts', 'search', 'calc')),
    'phone': (42000, 'phone messages compose inbox final_home', 4, ('call-history', 'messaging-ui')),
    'history': (104500, 'phone recent call caller renamed_call cleared messages sender renamed_sender thread '
                       'unread opened updated conversation received empty_thread inbox final_home',
                4, ('call-history', 'messaging-ui')),
    'keyboard': (27000, 'notes note text stored', 0, ('notes',)),
    'clock': (25500, 'clock add_pressed alarm save_pressed save_released cancelled', 0, ('clock',)),
    'raster': (43500, 'zero five calc_home settings middle settled final_home',
               2, ('calc', 'duicontrolpanel.launch')),
    'density': (40000, 'dense_home zero dense_calc five calc_home settings dense_settings final_home',
                2, ('calc', 'duicontrolpanel.launch')),
    'launch': (23800, 'zero calc_home raised', 1, ('calc',)),
    'lock': (25200, 'zero locked_again resumed', 0, ('calc',)),
    'wallpaper': (38500, 'settings light wallpaper preview editor_home reopened discarded chosen applied',
                  1, ('duicontrolpanel.launch',)),
}
CASES['feedback'] = CASES['keyboard']
CASES.update(dict.fromkeys(probe_groups.OFFLINE_ICD, CASES['lock']))


def chained_case(members):
    end, labels, returns, launches = CASES[members[0]]
    for previous, case in zip(members, members[1:]):
        duration, tail, swipes, dispatch = CASES[case]
        # The next client's first action follows a captured Home by 1 s.
        end += 1000 + duration - 13200
        labels = labels.removesuffix('final_home') + probe_groups.home(previous) + ' ' + tail
        returns += swipes
        launches += dispatch
    return end, labels, returns, launches


CASES.update({name: chained_case(chain) for name, chain in probe_groups.CHAINS.items()})


ACCOUNTS_ROLES = {**dict.fromkeys(('accounts', 'providers', 'providers_more', 'email_return'), 'accounts-ui'),
                  'email_setup': 'emailplugin'}
MAIL_ROLES = {'mail': 'mail', 'mail_accounts': 'accounts-ui'}
SYNC_ROLES = dict.fromkeys(sync.SYNC_SHOTS, 'sync-ui')
SHARE_ROLES = dict.fromkeys(share.SHARE_SHOTS, 'share-ui')
TRANSFER_ROLES = dict.fromkeys(transfer.TRANSFER_SHOTS, 'transfer-ui')
SERVICES = {'sync': sync, 'share': share, 'transfer': transfer}
SERVICE_ROLES = {'sync': SYNC_ROLES, 'share': SHARE_ROLES, 'transfer': TRANSFER_ROLES}
APPGL_ROLES = dict.fromkeys(appgles.APPGL_SHOTS, 'appgl-test')
MAPS_ROLES = dict.fromkeys(maps.MAPS_SHOTS, 'maps')
DRIVE_ROLES = dict.fromkeys(drive.DRIVE_SHOTS, 'drive-qml')
VIDEO_ROLES = dict.fromkeys(video.VIDEO_SHOTS, 'video-suite')
OFFICE_ROLES = dict.fromkeys('documents first_doc first_list second_doc office_return'.split(), 'office-tools')
OFFICE_CLIENTS = {
    'Office': ('usr/bin/office-tools', 'liboffice-tools-common.so.1'),
    'OfficeTracker': ('usr/bin/office-tools', 'libqtsparqltrackerlive.so.0'),
}
VIEWER_CLIENTS = {
    'PdfViewer': 'libpoppler-qt4.so.3', 'WordsViewer': 'libwordsprivate.so.9',
}
FEED_ROLES = dict.fromkeys('channels incoming articles post updated feed_return'.split(), 'feedreader')
FEED_CLIENTS = {
    'FeedReader': ('usr/bin/feedreader', 'libFeedsCore.so.1'),
    'FeedService': ('usr/bin/feedreader', 'libFeedServices.so.1'),
    'FeedTracker': ('usr/bin/feedreader', 'libqtsparqltrackerlive.so.0'),
}


PHONE_ROLES = dict(phone='call-history', messages='messaging-ui', compose='messaging-ui', inbox='messaging-ui')
PHONE_CLIENTS = dict(desk.HISTORY_CLIENTS, Recipients=('usr/bin/messaging-ui', 'librecipients-editor2.so.1'))
CLIENTS = {
    'phone': (PHONE_ROLES, PHONE_CLIENTS), 'mail': (MAIL_ROLES, mail.CLIENTS),
    'maps': (MAPS_ROLES, {}), 'drive': (DRIVE_ROLES, {}),
    'feeds': (FEED_ROLES, FEED_CLIENTS), 'accounts': (ACCOUNTS_ROLES, accounts.CLIENTS),
    'office': (OFFICE_ROLES, OFFICE_CLIENTS), 'video': (VIDEO_ROLES, video.CLIENTS),
    **{case: (SERVICE_ROLES[case], module.CLIENTS) for case, module in SERVICES.items()},
}


SEARCH_ROLES = {
    'book_intro': 'contacts', 'contacts': 'contacts', 'form': 'contacts', 'name': 'contacts', 'saved': 'contacts',
    'search': 'search', 'matches': 'search', 'zero': 'calc', 'five': 'calc', 'resumed': 'search', 'person': 'search',
    'card': 'contacts',
}
SEARCH_CLIENTS = {
    'Search': ('usr/bin/search', 'libcontentmanager.so.0'),
    'SearchIndex': ('usr/bin/search', 'libsmartsearch.so'),
    'Calculator': apps.CLIENTS['Calculator'],
    'AddressBook': desk.CLIENTS['AddressBook'],
    'BookInput': desk.CLIENTS['BookInput'],
    **ui.KEYBOARD_CLIENTS,
}


# The stock alphabetical list now puts Angry Birds before Browser and
# Calendar in row five. FD630 produces position-dependent rounding. Keep
# the old row and its exact daily references for archived captures.
LEGACY_SEARCH_ICON = (364, 428, 16, 80)
SEARCH_ICON = (444, 508, 16, 80)
# SHA-256 of each PR1.3 icon-l-calendar-DD.png scaled with
# QImage::scaled(64, 64, Qt::IgnoreAspectRatio, Qt::SmoothTransformation)
# onto #E0E1E2, rotated into portrait as Search paints it, and composited
# by PR1.3 mcompositor (GL_LINEAR, full-screen GL_TRIANGLE_FAN) onto FD630
# GBM_FORMAT_ARGB8888 (GBM_BO_USE_LINEAR).
SEARCH_CALENDAR_DATES = (
    '86f2e10847bc3100c28b2b6cd0ca9e1271f1c75db97882e92630f2435c449693',
    'c4f6314325b8dc79d6a76cd9e986e1c60645c0d7c1afc6c9a2e407ebc7c6d48f',
    '08946bdfe64f34b5d8ab831951515bed6a555494adcad72f3bc5537251cbc7c6',
    'affb7e7c366b9e1584805af689e181a55e2ab01632c8c154b4ff2c191e072510',
    '2d96fefe1dce2d3a63fb46779bec207e116ade47395abc7cdade09ac5e472b56',
    '3751b5f51c4177ab98c46171c86d65131ebae132cf4300dfa003c1e0ae9c3acf',
    'a81d904f01a0fbf4f6489138547f1545fb3b6f301d8fda751721fbae04f2d328',
    'b9ddec1cd672135a5da5d62e73793c744058735219575326e0561ec00d85cc3a',
    '20d3a01d46457bc374cf84a9e8bc6d69c1554245b9779ceed7066eb32dd05388',
    'd2f3934e9434c32dec9f5b37496ab3697d6c4316eb75a62f02c6e3f5f36d513c',
    'c1f59a70dbe2840fb038974b6189521a6714b0230c153d58e845f1875280bb6a',
    '7bba39de381db57c1376283f785a1721f8d48753d99f706464a1b36d2fe28259',
    '1a896dc15de65b44dd2802d163dc287ddfd6b85700a6df87e6e7367921726c07',
    'be5cb5a2d64c3697c8993a4dd7de49c341f20b824cff614ac5a7633fbfc1c216',
    '1ee8e00df9e83ef477616717fb7c47c8075c4ee3991e8ed60b74d01cf81e5b15',
    'e92efa40e07c64d70992b5496a4002eefb8929eac2fdc122c93a7c35f2727ab2',
    '2f93d715c0f759fff1e0f1d3fff96705d82ae57205c9e0b08e5d5ac903fa8ff6',
    '69194c690cdb515b8dae8ed56b535fae58493b5dcc6d0619c28d613a9df1137b',
    'f8513c85bd337802bcb0d2720b47cb172aea42d0bc678b8a82024c00204732e2',
    '399ff003dc6146de89ce150c7112ff1633c17826e9b0c159aa7bb09d7aa7a888',
    'ba99cf0365f7dc9912c64a067d2b3432883288901a4b30e41be7e576ece4a646',
    'd3a7b3c100a279c2d0d3fc263f9830d1c54f4bcd831716d3fab72898eeaafd28',
    'a9a84473d50728024d50e35023492695f217260777873953997e198411b237c9',
    '42adb690e9830132f8800f169817109623cc1cd9e8584552c655fadb65c9e005',
    '1b9dc3d3d063162edd7d3f2342eb3cd454880843b195a216c38c80ea6e59f0a5',
    '8e32fefef3812a566abec5b40727ad60e56f5385598216116b209c07eb4becea',
    'f798767da07ee7a0840b902b656c9a7be8ff465e116bfedb419b1a8e36c6e4e4',
    'bf506cce75a62b102dc087e3ef813ceb3d6fa7b7c4b8dff8f9c6fe08aec4982b',
    '6e4e4d22a6945c841b3ffa749f5746b8f7426f0b17a9a0a8c190e3b228d2ac8e',
    '1cf41f73b5e591dd153c5f16bb7fd1796fb4469fdc4ae1d312ca36cfe0963bc4',
    'f2c84ed6fe3edb36639a28d433adbb5eee1336a6c0fa6dea5875d0079ae12be4',
)
LEGACY_SEARCH_CALENDAR_DATES = (
    '2877066f4f1215c251025afbced7ba3e36b6b576096f94f703fe2fce9308ee0c',
    'cd4951b72b8b1f39d7e5daedc19ea44d649b581f3c44f18f0ab09519577811ca',
    '81aa058194a1fac63ce7a41a82e0f6adef523b6a733511a052b1213c918039a4',
    '30d76f6523b95b3a26beadb0c5f51af514999300f02f6a0e3dd39a9fe89d939d',
    '799a77dc15204c33222fa07d16c92f89696b3cee2f4dd5d175e8169ac4abb057',
    'd188dbcff248c7fb9562759198e8fe2b392a54e9acf77cb89bd6541a3383bc70',
    '2a6033905d3d510d031ccc88b2f98e51393c40fe7e0c1258b50ac28580911b9d',
    '803bee3f798a8d671586c99bff1529adb3c2cf546f5b18956b1180cb3e73d94b',
    'dff0af568cbdccdf391e9257fbdcbe5b5b3068776cd9f2a5b9d879a78c6e570e',
    'eb1d51e8fd3028eee71628de8fc30732f6e8677f780eb846936a22646208375f',
    '939dd189044323fcf6b1c34286e7a99da0beee8a4503c20a1f71ea7f6c3d60b6',
    '6ef1a8db4d3dcaff20c9fca2cc2d81c1076c981129b8cffc8ddb9808ebf3cc5a',
    '665bb68d34ca10390715dcc658905079791e131746cd24e0a3d184907304cd83',
    '2bb7eb798ef9f54704fd6a0408c765091831a03c98c5e8cd93a815585576da88',
    '53e86b8af0aa8585c32629412559976b6f8042f6715c2353e9737e0654dec6ae',
    'bfd32ca9bb89b1d0b2075c24641f736e227a851932b185d3eb79707e21918387',
    '56aae40dcf0345f2c0c8ddd676f3737203639b7d01b0786fde0030f7f6f68b9e',
    '17d1c24a058be7f3f9ffbaa248d526b0d954d24681f81597d866a81dfe809eb8',
    'af0833e41539a366e0cb058371da3915b2625e4f5529230e3a2b01d36d043be7',
    '9de76d312a8cfbafbfe7789b821483f11b1a17b00c311d89756145cf0511ce29',
    'f23aa718a9c105984a9fec4f8c833af805d7ce42aa2705bc847b235b375a57e6',
    '6141c698d69ee18dd2baf417d1b15ccbbc2c66eb570a0775e3f824db7247c8c7',
    'e4c782abf834ffdc1892a6cacf6aed9f4877845ca302856a14fb012eb2f05186',
    'f698b4b7d1c185fa9a25b88eb55d0a040086c99cbb7470858da952773bb21705',
    'aa0dfdbbf19c5d455c38ab387239ad877fe716d89d5206b3721733c30f2f1225',
    'f8ccba80042b36184d0559bae8f20565348c757288258d86d8d1ad15b09de5d0',
    '45096e25d0b1ce3f4c0d1b4cab9398a09b20a35d41d89b9d708feaeec3fb3164',
    '4aa1febda65bfb995c30386646ee1af94fef22d9a8c4b2d66b6fe7e6e30ef9a2',
    '248b1ce8c3909910f75f34f1d89f5ab7d5130ce6fdea63d48648c7431e53926c',
    '97660a5e52dac40c430507f3af2e696373e5529e6c050de3d3c1a1d023acd35a',
    '876e78957e45a1a8dc9795755a6f71ae24c9760a330db147b76e553484264aa8',
)
LEGACY_SEARCH_PAGES = {
    'search': (32, '301fb0cb81f67f72df5d7d3183d7f056f720c800a30f5dc5f524163c23e99465'),
    'matches': (95, 'cd16b179f44c1895259dcb18fffb51a21bb1ed2ce65eeefa0845d6eb3c765bc7'),
    'card': (None, '2d69092c6a78a2d5aaa31d347e33cea7a60be8a477a1a4d44a471d719948fc42'),
    'person': (65, '3316b9a65790f38683fd302634bde0e43140137f5c90183ba6d2064304522fc0'),
    'resumed': (32, '19b717eed242c1cec081572be9d9d7d0e7e36aba6bd6eed979d9cdb90362859a'),
}

SEARCH_PAGES = LEGACY_SEARCH_PAGES | {
    'search': (32, 'fa9b2f7b5b20d784080e32ea6d87702d56678e4e4fe8fcd2c297f367676b921a'),
    'resumed': (32, '6ee9d69da18f7608e6067f7c59caa0130a58304a0b964519def9d65de1678629'),
}

# Full PR1.3 page below the status area except the local publication time.
FEED_PAGES = {
    'channels': 'cd94d16c0e1fc500637d16d62e4340ae935fda0c5c8b1ce7b1f2386a9ddc5ff8',
    'incoming': '6fe9f1a3654ec2ea7bac52f2d4270e2b51f6619abb95845e37617db190b3cb16',
    'articles': '61b748c824cb558ffd0dbf15438d24d4e6e008c200c2b45c7bb1003a36c3673c',
    'post': '67564b37a20ae23a8129a380fe57af84c552475c2b74b080a7655d285a0b3078',
    'updated': '33bdca78de835851a817d5291aeed306c9cdba80cf219937a7aba8e4c8bb01a2',
}
FEED_PAGES['feed_return'] = FEED_PAGES['channels']


def feed_body(key, rgb):
    require(key in FEED_ROLES and len(rgb) == 854*1440, 'unknown feed page or wrong resolution')
    body = bytearray(rgb[36*1440:])
    if key in ('articles', 'updated', 'post'):
        x, y, w, h = (16, 131, 154, 21) if key == 'post' else (28, 211, 76, 18)
        for row in range(y, y+h):
            start = (row-36)*1440 + 3*x
            body[start:start+w*3] = bytes(w*3)
    return sha(body)


def check_feeds(text):
    pids = []
    for role in ('FeedReader', 'FeedEngine', 'TrackerStore'):
        ids = re.findall(rf'^OWNER {role} pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
        require(len(ids) == 1 and int(ids[0]) > 1 and ids[0] not in pids, 'wrong feed service owner '+role)
        pids.append(ids[0])
    reader = pids[0]
    require(re.findall(r'^WM feeds=(.*)$', text, re.M) ==
            [f'{shot} pid={reader}' for shot in FEED_ROLES], 'wrong FeedReader window owner')
    require(re.findall(r'^\[(\w+)\] PR1\.3 feed (.*)$', text, re.M) ==
            [('OK', 'prepare rc=0'), ('OK', 'read rc=0')], 'feed data check failed')
    reports = re.findall(r'^FEEDS (.*)$', text, re.M)
    fields = f'reader={reader} engine={pids[1]} store={pids[2]} defaults=2'
    first = len(reports) == 3 and re.fullmatch(rf'stage=prepare {fields} item=([1-9]\d*) read=0', reports[0])
    require(first and reports[1] == f'subscriptions=2,3,2 engine={pids[1]}' and
            reports[2] == f'stage=read {fields} item={first[1]} read=1',
            'missing feed item, changed subscription or missing read acknowledgement')
    require(text.index('WM feeds=channels ') < text.index('FEEDS stage=prepare ') < text.index('WM feeds=incoming ')
            < text.index('WM feeds=post ') < text.index('FEEDS subscriptions=')
            < text.index('FEEDS stage=read ') < text.index('WM feeds=feed_return '),
            'feed check outside the interaction')
    return dict(defaults=2, read=True, subscriptions=[2, 3, 2])


def search_body(key, rgb, *, game=True):
    require(len(rgb) == 854*1440 and key in SEARCH_PAGES, 'unknown search view or wrong resolution')
    body = bytearray(rgb)
    caret, _ = SEARCH_PAGES[key]
    if caret is not None:
        for y in range(60, 94):
            start = (480*y+caret)*3
            body[start:start+6] = bytes(6)
    if key in ('search', 'resumed'):
        top, bottom, left, right = SEARCH_ICON if game else LEGACY_SEARCH_ICON
        for y in range(top, bottom):
            start = (480*y+left)*3
            body[start:start+(right-left)*3] = bytes((right-left)*3)
    # The contact sheet fills the screen, including the status area.
    return sha(body if key == 'card' else body[36*1440:])


def search_calendar_icon(rgb, *, game=True):
    top, bottom, left, right = SEARCH_ICON if game else LEGACY_SEARCH_ICON
    return b''.join(rgb[(480*y+left)*3:(480*y+right)*3] for y in range(top, bottom))


def check_search_frame(key, rgb, when=None, *, game=True):
    pages = SEARCH_PAGES if game else LEGACY_SEARCH_PAGES
    icons = SEARCH_CALENDAR_DATES if game else LEGACY_SEARCH_CALENDAR_DATES
    require(search_body(key, rgb, game=game) == pages[key][1], 'wrong PR1.3 search view '+key)
    if key in ('search', 'resumed'):
        require(type(when) is int and 1325376000 <= when <= 2147480000,
                'missing PR1.3 search capture time')
        local = when + 8*3600
        days = {time.gmtime(local + seconds).tm_mday for seconds in (0, 210)}
        require(sha(search_calendar_icon(rgb, game=game)) in {icons[day-1] for day in days},
                'wrong PR1.3 search calendar icon or day')


def check_search(text):
    require(re.findall(r'^\[\w+\] PR1.3 search index (.*)$', text, re.M) == ['rc=0'],
            'missing successful search database check')
    rows = re.findall(r'^INDEX (.*)$', text, re.M)
    row = len(rows) == 1 and re.fullmatch(r'source=([1-9]\d*) indexed=\1 saved=([1-9]\d*) contact=\2', rows[0])
    require(row and row[1] != row[2], 'wrong application or contact index')
    pids = {}
    for key, label in (('search', 'Search'), ('calc', 'Calculator'), ('contacts', 'AddressBook')):
        found = re.findall(rf'^OWNER {label} pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
        require(len(found) == 1 and int(found[0]) > 1 and found[0] not in pids.values(), 'wrong Search owner '+key)
        pids[key] = found[0]
    require(re.findall(r'^WM search=(.*)$', text, re.M) ==
            [f'{shot} pid={pids[role]}' for shot, role in SEARCH_ROLES.items()], 'wrong search result owner')
    return dict(application='calc', contact=True)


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
LOCAL_CLIENTS = {
    'AddressBook': desk.CLIENTS['AddressBook'],
    **{key: HISTORY_CLIENTS[key] for key in ('Messages', 'MessageStore', 'MessageHistory',
                                            'MessageContacts', 'History')},
    **{'Local'+key: (ui.xsession.ACTION_CHECK, HISTORY_CLIENTS['History'+key][1])
       for key in ('Writer', 'Store', 'Contacts', 'Owner')},
}
# Reviewed Mira card and synthetic phone number, including the entire body
# below the live status bar. Bare digits instead open a temporary save form.
LOCAL_CARD = 'a8cc30f571be3b69c9893556ff05f7c6a4608bb76ff7ced780d017d2d4209fb8'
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


def check_local_actions(text, card_body):
    """Join both service aliases and the read signal to the actual UI clients."""
    def actor(role, *labels):
        app = LOCAL_CLIENTS[role][0]
        slot = ui.launcher.ALL_APPS.index(app)+1
        pids = re.findall(rf'^OWNER {role} pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
        boosts = list(re.finditer(rf'^BOOST app={slot} pid=(\d+)$', text, re.M))
        require(len(pids) == len(boosts) == 1 and int(pids[0]) > 1 and boosts[0][1] == pids[0],
                'wrong local action booster '+role)
        name = app.rsplit('/', 1)[1]
        fronts = list(re.finditer(rf'^FRONT {name} id=([1-9a-f][0-9a-f]*)$', text, re.M))
        require(len(fronts) == 1, 'wrong foreground activation '+name)
        positions = [fronts[0].start()]
        for label in labels:
            shots = list(re.finditer(rf'^UI_TEST image=\d+ label={label} front={name} window=([1-9a-f][0-9a-f]*) ',
                                     text, re.M))
            require(len(shots) == 1 and fronts[0][1] == shots[0][1] and
                    positions[-1] < shots[0].start(), 'wrong foreground action '+label)
            positions.append(shots[0].start())
        return pids[0], boosts[0].start(), *positions

    events = list(re.finditer(r'^LOCAL (.*)$', text, re.M))

    def receipt(index, pattern, stage):
        require(index < len(events), 'missing '+stage)
        row = re.fullmatch(pattern, events[index][1])
        require(row, 'wrong '+stage)
        return row

    card = receipt(0, r'highlight=([1-9]\d*) ui=([1-9]\d*)', 'contact highlight')
    book = card[2]
    receipt(1, f'opencontactcardforphonenumber={card[1]} service={book} ui={book}', 'contact card action or owner')
    require(card_body == LOCAL_CARD, 'wrong PR1.3 contact card body')
    view = receipt(2, r'messaging=([1-9]\d*) ui=\1', 'Messaging standby owner')[1]
    sms = receipt(3, r'showmessage=([1-9]\d*) previous=([1-9]\d*) group=([1-9]\d*)', 'SMS default action')
    require(sms[1] != sms[2], 'reused SMS event')
    receipt(4, f'tracker={sms[1]} read=1 previous=1 model=1', 'SMS Tracker readback or model')
    signal = receipt(5, rf'signal=([12]) group={sms[3]} sender={view} uid=1000', 'SMS group notification')
    receipt(6, f'read={sms[1]} service={view} ui={view} sender={view}', 'SMS read acknowledgement')
    require(len(events) == 7, 'extra local action receipt')
    contacts, book_start, card_front, card_shot = actor('AddressBook', 'card')
    require(contacts == book, 'wrong Contacts standby owner')
    owner, view_start, sms_front, sms_shot, inbox_shot = actor('Messages', 'opened', 'updated')
    windows = list(re.finditer(r'^WM local=(.*)$', text, re.M))
    require(owner == view != book and [row[1] for row in windows] ==
            [f'card pid={book}', f'opened pid={view}', f'updated pid={view}'], 'wrong local action windows')
    # The action client and the booster append to the same numeric log.
    # X readbacks are collected separately, so compare them across dwells.
    early = text.find(' label=early front=home ')
    home = text.find(' label=contact_home front=home ')
    require(0 <= text.find('WM replay_after=INIT_DONE\n') < early < events[0].start() < card_front and
            max(book_start, view_start) < events[0].start() and
            card_shot < windows[0].start() < home and card_front < events[1].start() < home and
            home < events[2].start() < events[3].start() < sms_front < sms_shot < events[4].start() and
            sms_shot < windows[1].start() < inbox_shot < windows[2].start(), 'wrong local action or standby order')
    require(re.findall(r'^EXIT local-actions=(.*)$', text, re.M) == ['0'], 'missing local action cleanup')
    return dict(contact=True, messages=2, unread=[1, 0], cleared=True,
                notification='groupsUpdatedFull' if signal[1] == '2' else 'groupsUpdated')


def check_recipients(rgb):
    # Check the whole sheet header and both labels. Only the blinking
    # caret and its antialiased edge at x=135..137 are time dependent.
    labels = desk.crop(rgb, 0, 108, 135, 180) + desk.crop(rgb, 138, 108, 480, 180)
    require(sha(rgb[36*1440:108*1440]+labels) == RECIPIENTS, 'wrong Messaging recipient labels or sheet header')


def check_clock(key, rgb, *, overlay=False):
    if key in ('clock', 'cancelled'):
        apps.check_render('clock', rgb, overlay=overlay)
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


# Verify the high-resolution frames separately. The 1x controls still
# pass all original PR1.3 checks. Only the live clock and date can vary.
DENSITY = {
    'dense_home': ('HomeRaster', 'early'),
    'dense_calc': ('CalcRaster', 'zero'),
    'dense_settings': ('SettingsRaster', 'settings'),
}


# Invariant regions of the two-pass Qt diagnostic, independent of the
# original 480 x 854 reference pins. Include the full Calculator display.
TERMINAL_DENSE_HOME = 'ad3aa77964bb023790d462aa0d2ab44145e37de39042bea2dee2cf1f2bbc5813'
LEGACY_DENSE_HOME = '05d850be0c040a3de376b6a03f4b198a30d56dae0b05121d91a6c0002e373ee4'
DENSITY_BODIES = {
    'dense_home': '3188b928d543af3aeae545f40c711e6521036ee5574b178a6eafee50f256b3ff',
    'dense_calc': '67f0d43a2a6853341170b64891a333d63b1193c8e9bc48e1445e455d53bf4e59',
    'dense_settings': 'f700ff9560ff718da8b004c703d3a921b8bf95e16fef6a983889b9143936263f',
}


def density_body(name, rgb):
    require(len(rgb) == 960*1708*3, 'wrong density resolution')
    if name == 'dense_home':
        # PR1.3's 80px calendar icon can affect one extra pixel on each
        # edge when Qt filters it. The control checks the original date.
        rgb = bytearray(rgb)
        for row in range(414, 578):
            start = (row*960 + 512)*3
            rgb[start:start+164*3] = bytes(164*3)
    # Calculator hides the status bar. Include its entire result area.
    first = 0 if name in ('dense_calc', 'zero', 'five') else 72*2880
    return sha(rgb[first:])


def check_density_events(text, frames):
    events = re.findall(r'^WM density(.*)$', text, re.M)
    require(len(events) == 2*len(DENSITY), 'missing density event')
    timing = {}
    for i, (name, (role, control)) in enumerate(DENSITY.items()):
        window = frames[control]['window']
        pid = re.findall(rf'^OWNER {role} pid=(\d+) ', text, re.M)
        require(len(pid) == 1 and window == frames[name]['window'], 'wrong density window '+name)
        shot = re.fullmatch(rf'={name} window={window} pid={pid[0]} us=([1-9]\d*) matched=2', events[2*i])
        held = re.fullmatch(r'_hold_us=([1-9]\d*)', events[2*i+1])
        require(shot and held, 'wrong density comparison '+name)
        timing[name] = dict(request_us=int(shot[1]), hold_us=int(held[1]))
    return timing


# Separate pins for the live Qt path. Compare every Calculator pixel,
# including the large result that Qt 4 sometimes drops at 2x. The first
# 36 logical rows in Settings are the live status bar.
RASTER_BODIES = {
    'zero': 'e717a05e5f816f311bfcc012807aabd2af6aa27e08cf7a6056c80ad6b4bbfb76',
    'five': '1997c1bdcb3c9011aaacb453d2ecccbcfe03812c1f306cb2c471893865f9e330',
    'settings': '079bee95e66c7061a1e6ae76677e6887bb965bf30f7b808f8004739b8c57f265',
}
RASTER_SHOTS = (*RASTER_BODIES, 'middle', 'settled')


def check_raster(text, images, enhanced):
    rows = re.findall(r'^WM raster_scroll (.*)$', text, re.M)
    row = len(rows) == 1 and re.fullmatch(
        r'frames=(\d+) doubled=(\d+) span_us=(\d+) p95_ms=(\d+) over_25ms=(\d+)', rows[0])
    require(row, 'missing raster scroll')
    count, doubled, span, p95, slow = map(int, row.groups())
    require(2 <= count and 2500000 <= span <= 3400000 and 0 <= doubled <= count and
            bool(doubled) == enhanced and 1 <= p95 <= 100 and 0 <= slow < count, 'invalid raster scroll')
    result = dict(frames=count, doubled=doubled, fps=round((count-1)*1e6/span, 2),
                  span_us=span, p95_ms=p95, over_25ms=slow)
    logs = re.findall(r'^WM render=(.*)$', text, re.M)
    totals = re.findall(r'^WM retina (.*)$', text, re.M)
    require(not re.search(r'^WM density', text, re.M), 'mixed density and raster probes')
    if not enhanced:
        require(not logs and not totals, 'unexpected raster output')
        return result
    end = len(totals) == 1 and re.fullmatch(r'frames=(\d+) runs=(\d+) diff=\d+ missed=\d+', totals[0])
    require(end and int(end[2]) >= int(end[1]) >= doubled and len(logs) == len(images), 'missing raster output')
    for log, (key, window, _, _) in zip(logs, images, strict=True):
        active = key in RASTER_SHOTS
        role = ('Calc' if key in ('zero', 'five') else 'Settings' if active else 'Home')+'Raster'
        owner = re.findall(rf'^OWNER {role} pid=([1-9]\d*) ', text, re.M)
        event = len(owner) == 1 and re.fullmatch(
            rf'{key} active={int(active)} id={window} pid={owner[0]} seq=(\d+) n=(\d+) '
            r'dev=(\d+) size=(\d+x\d+) flags=(\d+) runs=(\d+)', log)
        require(event and int(event[1]) > 0 and not int(event[1]) % 2 and
                (not active or (event[3] == '3' and event[4] == '854x480' and
                 int(event[5]) & 7 == 7 and 0 < int(event[6]) <= min(64, int(event[2])))),
                'wrong raster source '+key)
    return result


def scroll_offset(start, middle, scale):
    # The original list can lag the scripted finger. Match actual pixels
    # of the moving list, excluding the fixed status and bottom bars.
    stride = 1440*scale*scale
    region = middle[150*stride:590*stride]
    require(region and region != start[150*stride:590*stride], 'stationary Settings list')
    for dy in range(1, 161):
        if start.startswith(region, (150+dy)*stride):
            return dy
    raise ValueError('no matching Settings scroll position')


FLOWS = {case: module.check_flow for case, module in {
    **SERVICES, 'maps': maps, 'drive': drive, 'video': video, 'accounts': accounts, 'mail': mail,
}.items()}
FLOWS['feeds'] = check_feeds


def check_follow(name, text):
    # Each inspection belongs to the same dwell as in the standalone probe.
    rows = re.findall(r'^INSPECT next=(.*)$', text, re.M)
    if name not in probe_groups.CHAINS:
        require(not rows, 'unexpected second diagnostic')
        return
    chain = probe_groups.CHAINS[name]
    require(rows == list(chain[1:]), 'missing or unordered diagnostic inspections')
    for previous, case in zip(chain, rows):
        home = probe_groups.home(previous)
        before, after = {
            'drive': (home, 'drive_terms'), 'phone': ('compose', 'inbox'),
            'mail': ('mail_accounts', 'final_home'), 'accounts': ('email_setup', 'email_return'),
            'video': ('videos', 'playing_a'),
        }[case]
        start = text.find(f' label={home} front=home ')
        left = text.find(f' label={before} ')
        right = text.find(f' label={after} ')
        require(0 < start <= left < text.find(f'\nINSPECT next={case}\n') < right,
                'missing or mistimed diagnostic inspection ' + case)


def check_music_dispatch(text, pid):
    """Match the one Music booster to the first song, before playlist reuse."""
    slot = ui.launcher.ALL_APPS.index('usr/bin/music-suite')+1
    launches = list(re.finditer(rf'^BOOST app={slot} pid=(\d+)$', text, re.M))
    start = text.find('\nMEDIA action=2\n')
    photo = text.find('\nWM media=next_photo ')
    audio = text.find(f'\nWM media=audio pid={pid}\n')
    # PID 1 collects the booster log after the synchronous lca-tool calls.
    # This orders the observations, not the D-Bus method's internal steps.
    require(len(launches) == 1 and launches[0][1] == pid and
            0 <= photo < start < launches[0].start() < audio,
            'wrong Music dispatch or owner for first song')


# Original 80x80 AngryBirds_Orig_Free_80x80.png composited over black.
GAME_ICON = 'cebab6357d64f98db951fe4be193d7105306d61522eb04b1400c6bb930046915'


def check_game_scroll(rgb, home, text, *, trimmed):
    full, short = launcher_grid.SCROLLS
    scroll = short if trimmed else full
    ui.check_scroll_overlap(ui.home_clean(rgb, scroll=scroll), ui.home_clean(home), scroll)
    x, y, w, h = launcher_grid.icon_box('ANGRY_BIRDS_APP', overlay=True)
    matches = [offset for offset in launcher_grid.SCROLLS
               if sha(desk.crop(rgb, x, y-offset, x+w, y-offset+h)) == GAME_ICON]
    require(matches == [scroll], 'wrong or ambiguous Angry Birds icon')
    require(ui.launcher_scroll(text, 'ANGRY_BIRDS_APP', game_probe.ROLE, ('game_scrolled',)) == scroll,
            'wrong Angry Birds launch target')


def check_session(session, text, meta, *, phone_trace=None):
    import overlay_boot
    overlay = overlay_boot.compact(meta)
    game = meta.get('angry_birds', False)
    terminal = 'meego_terminal' in meta
    from motion_replay import grid_tag

    name = meta['probe']
    elapsed = completion(meta, text)
    check_follow(name, text)
    clock = re.search(r'^CLOCK source=host sample=(\d+) realtime=(\d+)$', text, re.M)
    when = int(clock[1]) if clock else None
    _, extra, swipes, dispatch = CASES[name]
    checks = probe_groups.interactions(name)
    cancel = 'lock' in checks or name == 'wallpaper'
    shots = ['home', 'lock'] + (['cancel'] if cancel else []) + ['unlocked', 'early'] + extra.split()
    roles = dict.fromkeys(shots, 'home')
    clients = ui.SYSTEM_CLIENTS.copy()
    if name == 'wallpaper':
        roles.update({k: ui.ROLES[k] for k in extra.split()})
        applet = dict(Wallpaper=(ui.DCP, 'libwallpaperapplet2.so'), DCP=(ui.DCP, 'libduicontrolpanel.so'),
                      ControlPanelAdapter=(ui.DCP, 'libfajita-dcp.so'))
        ui.check_applet(text, 'wallpaper', applet)
        clients.update(applet)
    elif name in ('density', 'raster'):
        roles.update(zero='calc', five='calc', dense_calc='calc',
                     settings='duicontrolpanel.launch', dense_settings='duicontrolpanel.launch')
        adapter = 'libfajita-raster.so'
        settings = dict(SettingsRaster=(ui.DCP, adapter), DCP=(ui.DCP, 'libduicontrolpanel.so'))
        if name == 'raster':
            roles.update(middle='duicontrolpanel.launch', settled='duicontrolpanel.launch')
        ui.check_applet(text, 'dense_settings' if name == 'density' else 'settings', settings)
        clients.update(HomeRaster=('usr/bin/meegotouchhome', adapter), Calculator=apps.CLIENTS['Calculator'],
                       CalcRaster=('usr/bin/calc', adapter), **settings)
    elif all(case in CLIENTS for case in checks):
        for case in checks:
            pages, modules = CLIENTS[case]
            roles.update(pages)
            clients.update(modules)
    elif name == 'media':
        roles.update(photo='gallery', next_photo='gallery', audio='music-suite', audio_again='music-suite',
                     list_first='music-suite', list_second='music-suite')
        clients.update(Gallery=desk.CLIENTS['Gallery'], Music=apps.CLIENTS['Music'],
                       MediaPlayer=('usr/bin/qmafw-dbus-wrapper', 'libqmafw-gst-renderer-plugin.so'),
                       Parser=('usr/bin/qmafw-dbus-wrapper', 'libtotem-plparser.so.17'))
    elif name == 'camera':
        roles.update(dict.fromkeys(extra.split()[:-1], 'camera-ui'))
        clients.update(Camera=apps.CLIENTS['Camera'],
                       CameraAdapter=('usr/bin/camera-ui', 'libfajita-camera.so'),
                       CameraPipeline=('usr/bin/camera-ui', 'libgstcamerabin2.so'),
                       CameraSource=('usr/bin/camera-ui', 'libgstapp.so'),
                       CameraEncoder=('usr/bin/camera-ui', 'libgstjpeg.so'),
                       CameraSink=('usr/bin/camera-ui', 'libgstmultifile.so'))
        capture = camera739.check_flow(text, flash=meta['hardware'].get('camera_flash', False))
    elif name == 'terminal':
        require(terminal, 'missing preinstalled Terminal')
        roles.update(dict.fromkeys(('terminal', 'output', 'resumed', 'fresh_shell'), 'meego-terminal'))
        clients.update(ui.KEYBOARD_CLIENTS, Terminal=(terminal_app.BINARY, 'libmeegotouchviews.so.0'),
                       TerminalInput=(terminal_app.BINARY, 'libminputcontext.so'))
    elif name == 'angrybirds':
        game_labels = extra.split()[1:-1]
        roles.update(dict.fromkeys(game_labels, game_probe.ROLE))
        clients.update(game_probe.CLIENTS)
    elif name == 'appgl':
        roles.update(APPGL_ROLES)
    elif name == 'maps_clean':
        roles.update(dict.fromkeys(('maps_account', 'maps_cancelled', 'maps_resume', 'maps_relaunch'), 'maps'))
    elif name == 'drive_clean':
        roles.update(dict.fromkeys(drive.CLEAN_SHOTS, 'drive-qml'))
    elif name == 'search':
        roles.update(SEARCH_ROLES)
        clients.update(SEARCH_CLIENTS)
    elif name == 'local_actions':
        require(ui.configured_replay(meta), 'local actions require the configured desktop')
        roles.update(card='contacts', opened='messaging-ui', updated='messaging-ui')
        clients.update(LOCAL_CLIENTS)
    elif name == 'history':
        for role, keys in HISTORY_ROLES.items():
            roles.update(dict.fromkeys(keys.split(), HISTORY_CLIENTS[role][0].split('/')[-1]))
        clients.update(HISTORY_CLIENTS)
    else:
        if 'lock' in checks or 'launch' in checks:
            roles.update(zero='calc', locked_again='calc', resumed='calc', raised='calc')
            clients.update(Calculator=apps.CLIENTS['Calculator'])
        if 'clock' in checks:
            roles.update(dict.fromkeys(CASES['clock'][1].split(), 'clock'))
            clients.update(Clock=apps.CLIENTS['Clock'], ClockViews=('usr/bin/clock', 'libmeegotouchviews.so.0'))
        if 'keyboard' in checks or name == 'feedback':
            roles.update(dict.fromkeys(CASES['keyboard'][1].split(), 'notes'))
            clients.update(ui.KEYBOARD_CLIENTS, ProbeNotes=apps.CLIENTS['DailyNotes'])
            pixels.check_shadow_sources(text, (('note', 523), ('text', 523)))
    owners = ui.client_owners(text, clients)
    if name == 'terminal':
        owners.extend(ui.client_owners(text, {'ReopenedTerminal': clients['Terminal']}))
        terminal_app.check_flow(text)
    if 'office' in checks:
        # Two separate viewer processes run the same program as the list.
        for title, library in VIEWER_CLIENTS.items():
            owners.extend(ui.client_owners(text, {
                title: ('usr/bin/office-tools', 'liboffice-tools-viewer.so'),
                'Office'+title.removesuffix('Viewer'): ('usr/bin/office-tools', library),
            }))
    launcher = ui.launcher.check_runtime(text, meta)
    if name == 'media':
        import pr13_layer
        import upstart
        activation = pr13_layer.gallery_dispatch(text, traced=meta.get('upstart') in upstart.FIFO_MODES)
    launches = launcher['launches']
    if meta.get('pr13_setup'):
        require((name in ('feedback', 'angrybirds') or ui.configured_replay(meta)) and meta['pr13_setup'] == 'configured',
                'unexpected first-use replay')
        # Separate the original standby queue from the user launch sequence.
        dispatch = (*ui.launcher.configured_start(meta), *dispatch)
        require(launcher['requests'] == len(dispatch), 'wrong first-use invoker count')
    if name == 'wallpaper':
        # DCP may boost an additional settings page in a separate process.
        require(launches and set(launches) == {ui.DCP}, 'unexpected Settings dispatch')
    elif name in ('density', 'raster'):
        expected = ['usr/bin/'+app for app in dispatch]
        require(launches in (expected, expected+[ui.DCP]), 'unexpected density dispatch')
    else:
        require(launches == [app if '/' in app else 'usr/bin/'+app for app in dispatch],
                'unexpected diagnostic dispatch')
    if name in probe_groups.GROUPS:
        # warm_raises() independently matches both Office viewer returns.
        raises = 2 if 'office' in checks else 0
        require(launcher['requests'] == len(dispatch) + raises, 'unexpected grouped invoker count')
    count = 2 if 'lock' in checks or name == 'search' else 1
    locks = ui.check_locks(text)
    require(locks == dict(opened=count, unlocked=count) and
            re.findall(r'^LOCK mode=locked delay=(.*)$', text, re.M) == ['30']*count and
            re.findall(r'^STANDBY visible=(.*)$', text, re.M) == ['1', '0']*count, 'wrong diagnostic lock sequence')
    ui.device_mode.check_keys(text, ('short',)*(count*2))
    locked = ('lock', 'cancel', 'locked_again')
    images = ui.replay_images(text, shots=shots, roles=roles, locked_shots=locked,
                              swipes=swipes, cancelled=int(cancel))
    frames, windows, tags = {}, {}, {}
    office_pages = {}
    home_rgb = None
    doubled = tuple(DENSITY) if name == 'density' else ()
    if name == 'raster':
        raster = check_raster(text, images, meta.get('retina', False))
        if meta.get('retina'):
            doubled = RASTER_SHOTS
    home = [k for k in shots if roles[k] == 'home' and k not in (*locked, *doubled, 'game_scrolled')]
    if name == 'terminal':
        home = ['home', 'unlocked', 'early', 'launcher', 'final_home']
    for key, window, lock, rgb in ui.verified_frames(session, images, doubled=doubled,
                                                    bilinear=meta.get('bilinear', False)):
        if name == 'cellular':
            connectivity.check_cellular_icon(key, rgb)
        if roles[key] != 'duicontrolpanel.launch' or name in ('density', 'raster'):
            # openContactCard creates a separate sheet in the same Contacts process.
            surface = 'card' if name == 'search' and key == 'card' else roles[key]
            if 'office' in checks and key in ('first_doc', 'second_doc'):
                surface = key
            if name == 'terminal' and key == 'fresh_shell':
                require(window != windows['home'], 'reopened Terminal shares Home window')
            elif name != 'drive_clean':
                require(windows.setdefault(surface, window) == window, 'replaced diagnostic window '+key)
            else:
                windows.setdefault(surface, window)
        if name == 'raster' and key == 'settings':
            initial = rgb
        if name == 'raster' and key == 'middle':
            raster['offset'] = scroll_offset(initial, rgb, 2 if doubled else 1)
        if key in doubled:
            frames[key] = dict(window=window, body=density_body(key, rgb))
            continue
        if name == 'angrybirds' and overlay and key == 'home':
            home_rgb = rgb
        if key == 'game_scrolled' and overlay:
            check_game_scroll(rgb, home_rgb, text, trimmed=bool(meta['pr13_layer'].get('excluded_games')))
        elif key == 'game_scrolled' or (name == 'terminal' and key in ('terminal_scrolled', 'minimized')):
            desk.check_scrolled(rgb, text, terminal=terminal)
        elif name == 'angrybirds' and key in game_labels:
            game_probe.check_frame(key, rgb, text)
        elif name == 'terminal' and key not in home and key != 'lock':
            if key == 'menu':
                desk.check_menu(key, rgb, game=game, terminal=True)
            else:
                terminal_app.check_frame(key, rgb)
        elif key in ('home', 'lock', 'locked_again'):
            desk.check_render(key, rgb, game=game, terminal=terminal, overlay=overlay)
        elif name == 'raster' and key in ('settings', 'settled'):
            ui.check_render('settings', rgb)
        elif name == 'wallpaper' or key == 'cancel' or (name == 'density' and key == 'settings'):
            ui.check_render(key, rgb)
        elif key in ('phone', 'messages') or ('phone' in checks and key == 'inbox'):
            desk.check_render('messages' if key == 'inbox' else key, rgb)
        elif 'video' in checks and key in video.VIDEO_SHOTS:
            video.check_frame(key, rgb)
        elif 'accounts' in checks and key in accounts.ACCOUNTS_SHOTS:
            accounts.check_frame(key, rgb)
        elif 'mail' in checks and key in mail.MAIL_SHOTS:
            mail.check_frame(key, rgb)
        elif key in SERVICES and key in checks:
            SERVICES[key].check_frame(key, rgb)
        elif name == 'appgl' and key in appgles.APPGL_SHOTS:
            appgles.check_frame(key, rgb)
        elif 'maps' in checks and key in maps.MAPS_SHOTS:
            maps.check_frame(key, rgb, when)
        elif name == 'maps_clean' and key == 'maps_account':
            maps.check_account(rgb)
        elif name == 'maps_clean' and key in maps.CLEAN_SHOTS[1:]:
            maps.check_locked(rgb, when)
        elif 'drive' in checks and key in drive.DRIVE_SHOTS:
            drive.check_frame(key, rgb)
        elif name == 'drive_clean' and key in drive.CLEAN_SHOTS:
            drive.check_account(rgb)
        elif 'office' in checks and key in OFFICE_ROLES:
            office_pages[key] = office.page_digest(key, rgb)
        elif 'feeds' in checks and key in FEED_ROLES:
            require(feed_body(key, rgb) == FEED_PAGES[key], 'wrong feed page '+key)
        elif name == 'search' and roles[key] == 'contacts' and key != 'card':
            desk.check_render(key, rgb)
        elif name == 'search' and (roles[key] == 'search' or key == 'card'):
            check_search_frame(key, rgb, when, game=game)
        elif key == 'compose':
            check_recipients(rgb)
        elif name == 'camera' and key not in home:
            # Check only the opaque stock controls. The scene is private
            # and can be dark, so don't pin any camera pixels in source.
            if key == 'camera_prompt':
                control = desk.crop(rgb, 64, 193, 411, 667)
                expected = '6d3ae576da896030363b867944c540a5b1e76aa9af0a6219067eafe44e09c841'
            else:
                # GConf's automatic defaults restore the real indicators and
                # move the same 467-pixel shutter glyph two columns left.
                indicators = desk.crop(rgb, 22, 23, 162, 60)
                white = bytes(min(pixel) > 160 for pixel in zip(indicators[::3], indicators[1::3], indicators[2::3]))
                require(sha(white) == '94a6bbf6e8df05f7f757db5bd61ddb6cdd9d2bde0df2283cf94e0d09437b600b',
                        'wrong Camera indicators '+key)
                control = desk.crop(rgb, 221, 778, 267, 815)
                expected = '526500851c102063e492a84cee5d5fd70f08d26147596106d94b661895d23f59'
            require(sha(bytes(g > 160 for g in control[1::3])) == expected, 'wrong Camera control '+key)
        elif name == 'media' and key not in home:
            import pr13_layer
            pr13_layer.check_frame(key, rgb)
        elif name == 'local_actions' and key == 'card':
            # Check the entire body with the owner records after the last frame.
            pass
        elif name in ('history', 'local_actions') and key not in home:
            check_history_frame(key, rgb)
        elif roles[key] == 'clock':
            check_clock(key, rgb, overlay=overlay)
        elif key not in home:
            apps.check_render('zero' if key in ('raised', 'resumed') else key, rgb, overlay=overlay)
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
    if name == 'camera':
        require(frames['viewfinder']['background'] != frames['viewfinder_again']['background'],
                'frozen Camera preview')
        result['capture'] = capture
    if name == 'media':
        result['media'] = pr13_layer.check_actions(text)
        if ui.configured_replay(meta):
            check_music_dispatch(text, result['media']['owners']['Music'])
        if activation:
            result['media']['gallery'] = activation
    if name in probe_groups.OFFLINE_ICD:
        result['connectivity'] = connectivity.check_runtime(text, name)
    if name == 'raster':
        result['raster'] = raster
        if doubled:
            for key, expected in RASTER_BODIES.items():
                require(frames[key]['body'] == expected, 'wrong live Qt rendering '+key)
        require(frames['settings']['body'] == frames['settled']['body'], 'Settings scroll did not return')
    if name == 'density':
        result['density'] = check_density_events(text, frames)
        for key, expected in DENSITY_BODIES.items():
            if key == 'dense_home' and terminal:
                expected = TERMINAL_DENSE_HOME
            elif key == 'dense_home' and not game:
                expected = LEGACY_DENSE_HOME
            require(frames[key]['body'] == expected, 'wrong double-resolution content '+key)
    if probe_groups.checks_phone_window(name):
        desk.check_phone(text, windows['call-history'], windows['home'], trace=phone_trace)
    for case in checks:
        if case in FLOWS:
            result[case] = FLOWS[case](text)
    if 'office' in checks:
        result['office'] = office.check_flow(text, office_pages, when)
    if name == 'angrybirds':
        result['angrybirds'] = game_probe.check_flow(text, frames, game_labels)
    if name == 'appgl':
        result['appgl'] = appgles.check_flow(text, pixels=meta.get('appgl_pixels', False),
                                             images=meta.get('appgl_images', False),
                                             uniforms=meta.get('appgl_uniforms', False),
                                             bindings=meta.get('appgl_bindings', False),
                                             protocol=meta.get('appgl_protocol', False),
                                             ownership=meta.get('appgl_ownership', False),
                                             compare='gles_reference' in meta)
    if name == 'maps_clean':
        result['maps'] = maps.check_clean_flow(text)
    if name == 'drive_clean':
        result['drive'] = drive.check_clean_flow(text, meta.get('drive_dispatch_markers'))
    if name == 'search':
        result['search'] = check_search(text)
    if name == 'history':
        result['history'] = check_history(text)
    if name == 'local_actions':
        result['local_actions'] = check_local_actions(text, frames['card']['body'])
    if 'clock' in checks:
        require(frames['alarm']['body'] == frames['save_released']['body'],
                'alarm sheet changed after moving off Save')
    if name in probe_groups.GROUPS:
        result['members'] = list(checks)
    if name == 'wallpaper':
        result['sheets'] = ui.check_wallpaper(text, frames, tags)
    return result
