"""PR1.3 app dispatch, including the shipped invoker, M booster and entry points."""
import re
import office
import probe_groups
from image import require, sha

APPS = tuple('usr/bin/'+name for name in ('calc', 'notes', 'clock', 'organiser', 'duicontrolpanel.launch',
                                         'contacts', 'gallery', 'music-suite', 'userguide',
                                         'call-history', 'messaging-ui', 'camera-ui', 'grob', 'search',
                                         'feedreader', 'office-tools', 'video-suite', 'accounts-ui', 'fenix', 'sync-ui', 'share-ui', 'maps'))
SETUP_APPS = tuple('usr/lib/AccountSetup/bin/'+name for name in (
    'caldavplugin', 'emailplugin', 'facebookplugin', 'flickrplugin', 'genericplugin', 'googleplugin',
    'mfeplugin', 'oviplugin', 'sipplugin', 'skypeplugin', 'twitterplugin', 'youtubeplugin'))
ALL_APPS = APPS + SETUP_APPS
# The first two invokers are network applications. The remaining entries
# follow nokia.conf after the board's camera exclusion.
CONFIGURED_START = ('conndlgs', 'applifed.x', 'call-history', 'fenix', 'contacts', 'organiser', 'grob')
LAST_STANDBY = 'BOOST app='+str(APPS.index('usr/bin/'+CONFIGURED_START[-1])+1)+' pid='
HISTORY_APPS = ('usr/bin/call-history', 'usr/bin/messaging-ui')
CONTACT_CLIENTS = ('usr/bin/contacts', *HISTORY_APPS)

THEME = 'usr/bin/mthemedaemon'
DAEMON = 'usr/bin/applauncherd.bin'
CALL_UI = 'usr/bin/call-ui'
ADAPTER = 'usr/lib/libfajita-session.so'
QT_LOCATION_SHA256 = 'c37dd05d75242e78f5992a4d6f0f12af3f9ffb82f6571b4d6812b1e9e6576ea1'
POSITION_FACTORY = b'_ZN10QtMobility22QGeoPositionInfoSource19createDefaultSourceEP7QObject'
RUNTIME = {
    THEME: 'c45f9fa270f6a289f872c701a7faf940249f5a364a49eaa9e96baf260f94e518',
    'etc/meegotouch/themedaemonpriorities.conf': 'ac03d9187b1573bf81d26b508f339d11538dc3865d0f5a227ee7b8a84a2737ce',
    'usr/bin/invoker': 'a2587793d60b8ff969562327646a7440f079a3bbc71394c0d0744ccbbe59bf69',
    'usr/bin/applauncherd.bin': '127d648d237376f0f53de8f5bbc750d262d21fb35abeafac9fcd842e665d3a87',
    'usr/bin/single-instance': '76315e6ada786b8a443263638641cd034272c3fe6c4c26a043cc2e59a0be32e6',
    'usr/lib/applauncherd/libapplauncherd.so': '813ebc6a55223344644faf8312b2b560a53fc6ad55ac86be700274167bf03e34',
    'usr/lib/applauncherd/libmbooster.so': 'd34e77a114edc90048da4eb56b5d5fb7871bc16d3e17d4cc03bd5403a0c489bd',
    'usr/lib/applauncherd/libebooster.so': '2c3935dd88da328ea353b0b7a8176ae64bb5d34d877e29ef7997523b80b16fc6',
}

SPLASH = 'usr/share/themes/blanco/meegotouch/images/splash/meegotouch-'
ENTRIES = {
    'usr/share/applications/nokia-drive-qml.desktop':
        '8bd6dcb186919edca60711b0b2c121612b1f815bb4d5c5e4be36120a9d922d60',
    'usr/share/applications/maps.desktop':
        '755e6047566129765300dc9e8a68e883da00271e7359abb2731105513590e110',
    'usr/share/dbus-1/services/com.nokia.maps.service':
        '48c7063e55f53ad2e5bcd6afac4d37e7ce3c0105bc11ea006d30e6cfe64daa36',
    'usr/share/applications/transfer-ui.desktop':
        '32791e7b9a87ddda226fe83ba1d26024fa26402394f9ef9419d7556c6b363a54',
    'usr/share/dbus-1/services/com.meego.transferui.service':
        '62a26ff0b1aa43baf6cc4381f622165d3326245faadd463a716c5ac1fcc89a40',
    'usr/share/applications/share-ui.desktop':
        '8964a811994f2f83cef5fb19f76a010e325b400eac6cf355492625dde94281a9',
    'usr/share/dbus-1/services/com.nokia.ShareUi.service':
        '9df2647ab3edf8f5c56e4f2ed64db99dd6126281a9179867eea0130c5f8d5576',
    'usr/share/applications/sync-ui.desktop':
        'e3535cfa76d222540e57cb7f13a51d650490fe04804b3f8208cd684e9b27cefe',
    'usr/share/dbus-1/services/com.nokia.syncui.service':
        '61741edd75020da7b7f021a0b63c5ee5dc7cdaf411015e7311b9f2b54f1c9174',
    'usr/share/applications/mail.desktop':
        'dde23268dde2db6aeb879a5a38348c2313d8814a4fd1d072132282efc8b2c3b3',
    'usr/share/dbus-1/services/com.nokia.fenix.service':
        'de2aa5b51eca586589d74de582175914358b797b0dc2d47e7546ea1b3567315c',
    'usr/share/applications/accountsui.desktop':
        '7c6c6e77cbd821dc5ba7e51d32d01d4c5e9d6a3ac985938b30c6d6377005d3b7',
    'usr/share/dbus-1/services/com.nokia.AccountsUI.service':
        '9ec91f05a7911987cdbac95a6a61d3f871f5feab61e46a4e90dfc9847e819320',
    'usr/share/themes/blanco/meegotouch/icons/icon-l-accounts.png':
        '1c946870599784d08ccdea95c0237244680442334cc0c53ab4da43875c121c70',
    'usr/share/themes/blanco/meegotouch/icons/icon-l-accounts-main-view.png':
        '77b2d663bcb6aa575429a3e6b1f778a62a56cf79e60ef5b3ad2cb4d38d31dda3',
    'usr/share/themes/blanco/meegotouch/images/splash/meegotouch-accounts-splash.jpg':
        'f977f66bc603d43f3e361b9ab58b0001e45dab4bebd1f74b1294b0bcab04cacb',
    'usr/share/applications/video-suite.desktop':
        'e0d7a2b73127f220fe4afcf40132cc86c9907cc48aadc9e84affc2ff8d2ba645',
    'usr/share/dbus-1/services/com.nokia.videosuite.service':
        '3f7ad6c45d1e8cc0bca5c4f370c7edff0d8d62c00931dc50503f09576e18c5eb',
    'usr/share/dbus-1/services/com.nokia.maemo.meegotouch.VideoSuiteService.service':
        'bd194d8dda0486483f5768bdd228826b4a7d6cc9e2325265f7bc5fdaee07a709',
    'usr/share/themes/blanco/meegotouch/icons/icon-l-videos-tv.png':
        '91d7ca05dd5e492497d2e366cfda327f4e8049ee7a351433111f6840b612e9aa',
    'usr/share/themes/blanco/meegotouch/icons/icon-l-videos-tv-main-view.png':
        'dc2412248f66f3e6d0b1058d4e1c7b5e9a030f0801ef595121957b09a2ce7eef',
    'usr/share/themes/blanco/meegotouch/images/splash/meegotouch-videos-splash.jpg':
        'f977f66bc603d43f3e361b9ab58b0001e45dab4bebd1f74b1294b0bcab04cacb',
    'usr/share/applications/office-tools-frontpage.desktop':
        'e49f27a0209c6dfd75c2c77bcdc7c920f1a7955fdefdd7ec257d32d723941000',
    'usr/share/applications/office-tools-quickviewer.desktop':
        '0bf258ee7c4f965d9fe7deaa7599ef6070276dc21d9dcc38043f8083d599e033',
    'usr/share/applications/office-tools.desktop':
        '79035db0d996fabe278361f67be93b155a2458103c0505a676a056fae3d89971',
    'usr/share/dbus-1/services/com.nokia.officetools.service':
        'd7fb8ad96634619ef4b15400b00ecc1fbf5037838dbc90475cb2c39e8aefbafb',
    'usr/share/themes/blanco/meegotouch/icons/icon-l-documents-main-view.png':
        '2a9a0bbbc804f43ffe433c02de9b975bcccf6a3d5f819df94a0e0b46c3a6fd55',
    'usr/share/themes/blanco/meegotouch/icons/icon-l-documents.png':
        '0a8fdfa6498a743505c5d86eddb4d5074a5efc542d50fa849b816b4a70592514',
    'usr/share/themes/blanco/meegotouch/images/splash/meegotouch-office-tools-splash-landscape.jpg':
        'd62b35cae29fdb5f8747d3562fc4e8b7fd86cb1a6880637c0ddd944123fdbb77',
    'usr/share/themes/blanco/meegotouch/images/splash/meegotouch-office-tools-splash.jpg':
        'e026d3e8be24b716ead45b2e40293c8d984c8b0aa198bbe6938c3bdad4e0bd03',
    'usr/share/applications/feedreader.desktop':
        '18ee233d752116c631fff974bbdca822662d56744bbfb957e3094a5faae2838c',
    'usr/share/dbus-1/services/com.nokia.FeedReader.service':
        '1a5725228bfcdb6fa89f941b64561992659f20be6c6edc63070be9701208c8a3',
    'usr/share/themes/blanco/meegotouch/icons/icon-l-rss-main-view.png':
        'e8c03dc00294764b5772784941778b91cddc62b5cb3ab98e1a3aee39d999625c',
    'usr/share/themes/blanco/meegotouch/icons/icon-l-rss.png':
        '8cb04ddc25f40b20f10b15ad88b5f527a0b207db78d5cabe5da04ab893b74bdd',
    'usr/share/themes/blanco/meegotouch/images/feeds-ui/meegotouch-empty-feeds-white-landscape.jpg':
        'd3a3c33bef25c80d482f25ef06efb02aac6c3aa0780d1502c4c0e67f9267df2b',
    'usr/share/themes/blanco/meegotouch/images/feeds-ui/meegotouch-empty-feeds-white-portrait.jpg':
        '4edeeb99ad6681bd15fec552b130233afc2e41fd90252926044c13401ff94622',
    'usr/share/themes/blanco/meegotouch/images/feeds-ui/meegotouch-feeds-header.png':
        '558b09d22bec2dbc949d4b35ec18d3407e9180cb4ad7c78d8c813bc3e902395f',
    'usr/share/themes/blanco/meegotouch/images/feeds-ui/meegotouch-feeds-splash-main.jpg':
        '726c93dcaf324d42845d3d02695740353baf592e8c6f22d189df108bfcc0c3e5',
    'usr/share/applications/search.desktop':
        '3d2412005850999fd45c272287b22f570703a9c638bfc747401f746022176138',
    'usr/share/dbus-1/services/com.nokia.maemo.meegotouch.ContentSearch.service':
        '8a944e07d72391a09a00a94bd58e52c7c86a81907077b8a02e2252d3889a91de',
    'usr/share/themes/blanco/meegotouch/icons/icon-l-search.png':
        '3e6a94619a5479e0e3fc32c127bfeaa198f6277a3c7b3db54eacc8b23a465cae',
    'usr/share/themes/blanco/meegotouch/icons/icon-l-search-main-view.png':
        'f43ede2514ed8b1f86e5eda05cedb8178a1175790ed56398f5161fab30a5a63d',
    'usr/share/themes/blanco/meegotouch/images/splash/meegotouch-search-splash.jpg':
        '707617c06b8ee116611379dc1861ae4ce1ae8850a541fd4647f5d73b5e7c2df9',
    'usr/share/applications/browser.desktop': '9a156983db860dbf940506ca826737674a8818b2a9aaf81efdd61854e9352d8c',
    'usr/share/applications/call-history.desktop': 'b3047c5990b8da21a44c1ed6a0089b3a7fdc18ba687bbe49575447b930477fe3',
    'usr/share/applications/camera-ui.desktop': 'dee8fdcd4f58bdeab3fcc2245ce02d42c3288de56f5b53e339a0da9ac80a550e',
    'usr/share/applications/messaging-ui.desktop': '33097aad671990336329f6a87cfd235475e69597c4bbcb4625ce8f08889f0c9b',
    'usr/share/dbus-1/services/com.nokia.browser.service': 'cf9fadde55be6fc5cf712c1c7a39a08467f7e69837b6ad86d6d82a6df1794ec5',
    'usr/share/dbus-1/services/com.nokia.maemo.CameraService.service': '927420ec3d133bc8dfc3830cd92a282c55e50501f733f3486ffc80ffe6901177',
    'usr/share/dbus-1/services/com.nokia.messaging-ui.service': 'a4dc09798641a5a6c5285771e6cc4981ef0ebf985d5cde45c93696d2e1dfca25',
    'usr/share/dbus-1/services/com.nokia.telephony.callhistory.service': 'b150564f38d56e60491dc571258ff6b1cbe6caefbbd6fd20098cb2e020a95d14',
    'usr/bin/calendar_update_icon.sh': 'd065831051e41b7d4ce11c434fb64218650a8363871e5bc61ea64ab3204da705',
    'etc/xdg/meegotouchhome-nokia/launcherbuttons.data': 'c1bc251d93d427bb637109397212440a6bdee7374e4954482ed615299c39938c',
    SPLASH + 'calculator-splash.jpg': 'f977f66bc603d43f3e361b9ab58b0001e45dab4bebd1f74b1294b0bcab04cacb',
    SPLASH + 'clock-splash.jpg': 'd98d00f58f6f39aaeaab42a98f9108eb2ebab72727cc29041dd2de7eaf3aa81d',
    SPLASH + 'gallery-open-splash.jpg': 'f977f66bc603d43f3e361b9ab58b0001e45dab4bebd1f74b1294b0bcab04cacb',
    SPLASH + 'gallery-splash-landscape.jpg': 'ba65010cba737329504f15ea42a5a1c885267735b6cff0146f9ffd4af226697f',
    SPLASH + 'gallery-splash.jpg': '68ec90e2eb710140bb9097993d5201a730fefe80c6e8a05e2923d7c46aaecf20',
    SPLASH + 'music-player-splash.jpg': '2d0808e446097aa07dc3d767fae5555cf625e3a5576e08650caa51f2898223a1',
    SPLASH + 'music-splash.jpg': 'd2a0a7ecf27be3a25c7294bf5717b75d79f8a7dc27a94248c8479e476e53a829',
    SPLASH + 'notes-splash-landscape.jpg': '7c786282b4b8b5ca331c03d95d4588a5e647c8bbde1a4e21dedee9e0d06210a5',
    SPLASH + 'notes-splash.jpg': 'c41edec47be35e37d93cb9587c17988ad01879fc0dc3840eead278926415fd8e',
    SPLASH + 'settings-splash.jpg': 'f977f66bc603d43f3e361b9ab58b0001e45dab4bebd1f74b1294b0bcab04cacb',
    'usr/share/applications/calc.desktop': 'eb42d91e295f33e1044c7879fac4e08a197e798271921f889a8c6497e9ba39ba',
    'usr/share/applications/notes.desktop': '33149de2b5bcd26c007491ebfef4f436006d36a6e84de02798e8695a34e68dde',
    'usr/share/applications/contacts.desktop': '9ae2974ce211924d656b5f530df06179bd91452d7741bee062dbd06374a634bc',
    'usr/share/applications/gallery.desktop': '8b52ec07dcb337907d36d9370f83df35e8f5f03b1c682a0a4fc7abdab15ff220',
    'usr/share/applications/clock.desktop': '9eadc349a2bd617074e0199d553e3991ec0054b54475bd9e85d3cdc39fd26e1e',
    'usr/share/applications/userguide.desktop': '3e9c9015e8a3ce202736b50bcbb80f5401cef31ab138c9cf08fbf6771798e3a9',
    'usr/share/applications/duicontrolpanel.desktop': 'c412db68b90f6d53e41ecf2ae61c7c79f5d48ad103a7fbbf9245a618fb95805d',
    'usr/share/applications/music-suite.desktop': 'fdc0c147edd2bdf35ee72d6c42400b51b37291e32c66f613c3edd41b5df6863f',
    'usr/share/applications/calendar.desktop': '9c9038cfc1600e8562bc9619cbc11c598f773bc05bdaf73f54ddf96d6607172f',
    'usr/share/dbus-1/services/com.nokia.calc.service': '8193bbc37f057dfc0fbe2f3faf32dcac79e417d81cf9528fc8e0b3598da12b3e',
    'usr/share/dbus-1/services/com.nokia.notes.service': 'e7b8035ef552878af0496bc3d25e2f1cfae291558147d8b16cd578c6649f4046',
    'usr/share/dbus-1/services/com.nokia.contacts.service': '6573a9548da453b0f67ce939218a52d3c2f3542faa68b8238aca17d3270e6b64',
    'usr/share/dbus-1/services/com.nokia.gallery.service': '070a0701a136ff0c99e8e597e97cadbd944bcb9e63a30d72691ecf281d541903',
    'usr/share/dbus-1/services/com.nokia.clock.service': 'be9b42cb95bd884ff6cb4032a197eb15d52ad0a21c702623e0e1685c39de5f6a',
    'usr/share/dbus-1/services/com.nokia.userguide.service': 'a21c659eabc4786dd76461fc8483163d482318d94c5324515b81f0674b62d113',
    'usr/share/dbus-1/services/com.nokia.dcpappletlauncher.service': '6841f1f1e7eaa7f566392e3676d015d5b791b62abfad7df22dd012b52007ed7e',
    'usr/share/dbus-1/services/com.nokia.duicontrolpanel.service': 'ab9a5cf71975ddfd1c7ecbb32ce35a34dd53336cea829105179f75cac1cb2d1f',
    'usr/share/dbus-1/services/com.nokia.musicsuite.service': 'c25336c25b8b41558ca94aa33785eb1f84aff0cfdcbfc000dae2c52077d4d043',
    'usr/share/dbus-1/services/com.nokia.calendar.service': 'eb28fd57698bb5792ba2d50deb1003ac4725f0210582233785e4a6b94876e682',
    'usr/share/dbus-1/services/com.nokia.musicsuitepublic.service': 'eac9c880479f5228b5141e764f3a98dce4ff80eae887a0a0d3bbb84b2ccd4906',
    'usr/share/dbus-1/services/com.nokia.maemo.meegotouch.Contacts.service': 'ebaba3e1be06cb8ab1b372231d687fff99cddd4a52cd3cb48138b4c4b75140a6',
    'usr/share/dbus-1/services/com.nokia.maemo.meegotouch.galleryinterface.service': '75da169743b3a7f2df6eb97922dbfde0b7a763ff875a4662e069eb6c89179153',
}


def no_position_device(tree):
    """Only the known PR1.3 backend with no positioningd or source plugin.

    The build still has both early and late files here. Leave Qt in charge
    if the backend changes or any provider might be available.
    """
    qt = 'lib/libQtLocation.so.1'
    if qt not in tree.rows or sha(tree.rows[qt].data) != QT_LOCATION_SHA256:
        return False
    for name, row in tree.rows.items():
        if name == qt:
            continue
        # Clients can reference the bus name even when no service owns it.
        service = name.endswith('.service') and (
            'com.nokia.positioningd' in name or b'com.nokia.positioningd' in row.data)
        if (service or name.rsplit('/', 1)[-1] == 'positioningd' or
                '/plugins/position/' in name or b'QGeoPositionInfoSourceFactory' in row.data):
            return False
    return True


def select(retail):
    for name in RUNTIME:
        retail.include('/'+name, executable=not name.endswith('.conf'))
    retail.include('/usr/bin/calendar_update_icon.sh')
    for name in ENTRIES:
        if name.endswith('.service') and name not in retail.index:
            retail.include('/'+name)


def verify(tree, meta):
    enabled = bool((meta.get('hardware') or {}).get('desktop'))
    import overlay_boot
    compact = overlay_boot.compact(meta)
    if compact:
        require((b'/usr/bin/call-ui\0' in tree.resolve(ADAPTER)) == standby_call(meta),
                'wrong CallUi launcher for this desktop')
    if not compact:
        # The base image also includes the stock invoker and /etc/meegotouch.
        common = {'usr/bin/invoker', 'etc/meegotouch/themedaemonpriorities.conf'}
        require(all((name in tree.rows) == enabled for name in (set(RUNTIME)-common) | {ADAPTER}),
                'unexpected launch service')
        require(common <= tree.rows.keys() and all(sha(tree.resolve(name)) == RUNTIME[name] for name in common),
                'wrong PR1.3 invoker or theme configuration')
        if not enabled:
            return
        for name, digest in (RUNTIME | ENTRIES).items():
            source = 'etc/calendar.desktop' if name.endswith('/calendar.desktop') else name
            require(sha(tree.resolve(name)) == digest and meta['sources'].get(source) ==
                    dict(source='/'+name, sha256=digest), 'wrong PR1.3 launcher input '+name)
    require(tree.rows['var/run/applauncherd.lock'].mode == 0o100600 and
            not tree.resolve('var/run/applauncherd.lock') and
            tree.rows['var/run/single-instance-locks'].mode == 0o040700 and
            b'/var/run/single-instance-locks' in tree.resolve('init') and
            b'/var/run/applauncherd.lock' in tree.resolve('init') and
            b'/usr/bin/applauncherd.bin' in tree.resolve('init') and
            b'/usr/bin/mthemedaemon' in tree.resolve('init') and
            b'/var/run/m.mthemedaemon' in tree.resolve('init') and
            b'-local-theme' not in tree.resolve('init') and
            b'applauncherd-launcher::access' in tree.resolve(ADAPTER) and
            (compact or (b'/tmp/boostm' in tree.resolve('usr/bin/invoker') and
            b'/tmp/booste' in tree.resolve('usr/bin/invoker') and
            b'_MEEGO_SPLASH_SCREEN' in tree.resolve('usr/lib/applauncherd/libmbooster.so') and
            b'_MEEGO_SPLASH_SCREEN' in tree.resolve('usr/lib/applauncherd/libebooster.so') and
            b'_MEEGO_SPLASH_SCREEN' in tree.resolve('lib/libmcompositor.so.1'))) and
            b'/tmp/raise.' not in tree.resolve('bin/xbridge') and
            b'_NET_ACTIVE_WINDOW' not in tree.resolve('bin/xbridge'),
            'missing PR1.3 dispatch or unexpected bridge activation')


def standby_call(meta):
    import overlay_boot
    import pr13_layer
    import upstart
    if not overlay_boot.compact(meta):
        return False
    if meta['pr13_overlay'].get('offline') is True:
        return True
    prestart = (meta.get('entries') or {}).get(f'{pr13_layer.BOARD_DIR}/{upstart.PRESTART}', {})
    return prestart.get('sha256') == pr13_layer.PRESTART_CALL_SHA256


def configured_start(meta):
    # applifed.x uses a priority heap. Restoring both priority-one entries
    # reproduces the original pop order for the four priority-two apps.
    if standby_call(meta):
        return (*CONFIGURED_START[:2], 'call-ui', CONFIGURED_START[2], 'messaging-ui', *CONFIGURED_START[3:])
    # Restoring com.nokia.Messaging lets applifed prestart Messaging at
    # priority 2. Earlier offline images only had com.nokia.messaging-ui.
    if meta.get('pr13_local_actions') is True or 'pr13_overlay' in meta:
        return (*CONFIGURED_START[:3], 'messaging-ui', *CONFIGURED_START[3:])
    return CONFIGURED_START


def check_standby_exits(text, launcher_pid, apps, *, core=False):
    # Switching out of boot mode retires unused boosters. Distinguish
    # those from a dispatched client dying and being replaced by applifed.
    home = text.find(' label=final_home front=home ')
    exits = list(re.finditer(r'^LAUNCH (reap|signal)=([1-9]\d*) peer=([1-9]\d*) code=(\d+)$', text, re.M))
    require((core or home >= 0) and exits and len(exits) == len(re.findall(r'^LAUNCH ', text, re.M)),
            'missing or malformed standby exit observation')
    reaped = set()
    for event in exits:
        kind, pid, peer, code = event.groups()
        require(peer == launcher_pid and pid not in ('1', peer) and pid not in reaped,
                'wrong launcher or repeated standby exit')
        reaped.add(pid)
        # Core replays deliberately close applications. Require the original
        # dispatch first. Local Actions keeps every client through final_home.
        if core and pid in apps:
            require(re.search(rf'^BOOST app=[1-9]\d* pid={pid}$', text[:event.start()], re.M),
                    'application exited before dispatch')
        require((kind, code) in (('reap', '0'), ('signal', '15')) and
                (core or pid not in apps or event.start() > home),
                'unexpected standby exit '+apps.get(pid, 'booster')+' '+kind+'='+code)


def check_runtime(text, meta):
    import retail_ui
    replay = meta['mode'] == 'ui-check'
    started = re.findall(r'^LAUNCHER pid=([1-9]\d*) ready=1$', text, re.M)
    require(len(started) == 1 and int(started[0]) > 1 and text.count('LAUNCHER pid=') == 1 and
            'EXIT applauncherd=' not in text, 'missing PR1.3 launcher or service exit')
    theme = re.findall(r'^THEME pid=([1-9]\d*) ready=1$', text, re.M)
    require(len(theme) == 1 and int(theme[0]) > 1 and theme != started and text.count('THEME pid=') == 1 and
            'EXIT mthemedaemon=' not in text, 'missing original theme service or service exit')
    retail_ui.client_owners(text, {'Launcher': (DAEMON, 'libapplauncherd.so'),
                                  'Theme': (THEME, 'libQtSvg.so.4')})
    require(f'OWNER Theme pid={theme[0]} uid=1000 gid=1000' in text.splitlines(),
            'wrong theme process')
    require(f'OWNER Launcher pid={started[0]} uid=1000 gid=1000' in text.splitlines(),
            'wrong launcher process')
    if not replay:
        require(not re.search(r'^(?:BOOST(?:ED)? |LAUNCHER event=|EGL splash)', text, re.M),
                'unexpected launcher diagnostics')
        return dict(service=DAEMON)
    raises = office.warm_raises(text) if 'office' in probe_groups.members(meta.get('probe')) else set()
    entries = ALL_APPS + (('usr/bin/conndlgs', 'usr/bin/applifed.x') if meta.get('pr13_setup') else ())
    if standby_call(meta):
        require(meta.get('pr13_setup') == 'configured', 'unexpected CallUi prestart')
        entries += (CALL_UI,)
    invokers, recipients = set(), set()
    peers, apps, metadata = {}, {}, {}
    for line in re.findall(r'^BOOST (.*)$', text, re.M):
        record = re.fullmatch(r'(invoker|app|owner|tracker)=([1-9]\d*) pid=([1-9]\d*)', line)
        require(record and int(record[3]) > 1 and record[3] not in (started[0], theme[0]), 'invalid booster request')
        code, pid = int(record[2]), record[3]
        if record[1] in ('owner', 'tracker'):
            require(apps.get(pid) in CONTACT_CLIENTS and
                    (code == 1 or (record[1] == 'tracker' and code == 2)), 'unverified session data owner')
            metadata.setdefault(pid, set()).add((record[1], code))
        elif record[1] == 'invoker':
            require(code > 1 and str(code) not in (pid, started[0], theme[0]) and
                    pid not in peers and code not in invokers, 'duplicate or invalid invoker')
            invokers.add(code)
            recipients.add(pid)
            if code not in raises:
                peers[pid] = code
        else:
            require(pid in peers and pid not in apps and code <= len(entries), 'unverified booster peer')
            apps[pid] = entries[code-1]
    require(peers.keys() == apps.keys() and raises <= invokers and
            recipients.isdisjoint(map(str, invokers)),
            'incomplete or conflicting booster dispatch')
    if meta.get('pr13_setup'):
        if 'pr13_overlay' in meta:
            import audit_pr13
            snapshots = audit_pr13.overlay_job_snapshots(text)
            require(len(snapshots) > 1 and snapshots[-2].phase == 'final', 'missing final retail jobs')
            final = snapshots[-2].jobs
        for path, name, role in (('conndlgs', 'conndlgs', 'Dialogs'), ('applifed.x', 'applifed', 'ApplicationLife')):
            workers = [pid for pid, entry in apps.items() if entry == 'usr/bin/'+path]
            require(len(workers) == 1 and
                    f'OWNER {role} pid={workers[0]} uid=1000 gid=1000' in text.splitlines(),
                    'wrong waiting invoker or booster '+role)
            invoker = peers[workers[0]]
            if 'pr13_overlay' in meta:
                require(final['xsession/'+name] == f'start/running, process {invoker}' and
                        f'OWNER Invoker pid={invoker} uid=1000 gid=1000' in text.splitlines(),
                        'wrong retail job invoker '+role)
            else:
                require(re.search(r'^SETUP nw-'+name+r'=\d+\.\d+ '+str(invoker)+' 0$', text, re.M),
                        'wrong waiting invoker or booster '+role)
    configured = tuple('usr/bin/'+app for app in configured_start(meta))
    launches = tuple(apps.values())
    # A standby crash can make applifed dispatch a replacement before the
    # rest of its queue. Report the original wait status before comparing order.
    if meta.get('pr13_overlay', {}).get('boot_files') == 1 and retail_ui.replay_case(meta) in retail_ui.CORE_REPLAYS:
        check_standby_exits(text, started[0], apps, core=True)
    if retail_ui.configured_replay(meta):
        require(launches[:len(configured)] == configured, 'wrong configured startup dispatch')
    if standby_call(meta):
        workers = [pid for pid, entry in apps.items() if entry == CALL_UI]
        retail_ui.client_owners(text, {'StandbyCall': (DAEMON, '/'+CALL_UI),
                                      'StandbyBooster': (DAEMON, '/usr/lib/applauncherd/libmbooster.so')})
        require(len(workers) == 1 and re.findall(r'^OWNER StandbyCall pid=(\d+) ', text, re.M) == workers,
                'wrong original CallUi dispatch or owner')
    if meta.get('probe') == 'local_actions':
        check_standby_exits(text, started[0], apps)
    if meta.get('motion_check'):
        # On the configured desktop Contacts already has its one booster.
        # Require the same PID on screen and only Calculator and Clock cold.
        expected = (configured + (APPS[0], APPS[2]) if retail_ui.configured_replay(meta)
                    else (APPS[0], APPS[2], APPS[5]))
        require(launches == expected, 'wrong cold launches or second launch on warm raise')
    else:
        require(not re.search(r'^(?:EGL splash|WM fade=)', text, re.M), 'unexpected splash diagnostics')
    for pid, app in apps.items():
        lookup = ((meta.get('probe') == 'history' and app in HISTORY_APPS) or
                  (meta.get('probe') == 'local_actions' and app == 'usr/bin/messaging-ui'))
        if app == 'usr/bin/contacts' or lookup or pid in metadata:
            require(metadata.get(pid) == {('owner', 1), ('tracker', 1), ('tracker', 2)},
                    'no verified PR1.3 Contacts store access for '+app)
    for event in re.findall(r'^BOOSTED (.*)$', text, re.M):
        row = re.fullmatch(r'(\w+) /(usr/bin/[-.\w]+|usr/lib/AccountSetup/bin/[-.\w]+) pid=(\d+)', event)
        require(row and apps.get(row[3]) == row[2], 'missing PR1.3 dispatch for mapped app')
    if meta.get('probe') in ('transfer', 'appgl', 'drive', 'terminal', 'angrybirds'):
        require(not invokers and not apps and not re.search(r'^BOOSTED ', text, re.M),
                'unexpected direct-launch invoker dispatch')
    elif meta.get('power_check') and meta.get('pr13_setup') == 'configured':
        # The configured desktop starts both network jobs and the selected
        # stock standby apps. The power menu itself must launch nothing.
        require(sorted(launches) == sorted(configured) and
                not re.search(r'^BOOSTED ', text, re.M), 'unexpected Power standby dispatch')
    else:
        require(bool(apps) != bool(meta.get('power_check')), 'unexpected replay launch count')
    return dict(service=DAEMON, requests=len(invokers), launches=list(apps.values()))
