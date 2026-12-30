"""PR1.3 setup, desktop and final startup jobs and their original inputs."""

OPERATOR = 'xsession/operator-startup'
CHERRY = 'xsession/cherryui'
TUTORIAL = 'xsession/swipe-tutorial'
START_OPERATOR = 'xsession/ui-startup/start-operator'
START_CHERRY = 'xsession/ui-startup/start-cherry'
START_DESKTOP = 'xsession/ui-startup/start-desktop'
BASE = 'xsession/base-boot-done'
EXT_APPS = 'xsession/group-ext-apps'
INIT_DONE = 'xsession/init-done'
EARLY = 'sysconfig-early'
LATE = 'sysconfig-late'
APPS_DIR = 'etc/init/apps'

# The two branches of group-desktop's final wait, in seconds.
DESKTOP_WAIT = 1
FIRST_BOOT_WAIT = 5
FIRST_BOOT_EXTRA_MS = (FIRST_BOOT_WAIT - DESKTOP_WAIT) * 1000

JOBS = (OPERATOR, CHERRY, TUTORIAL, START_OPERATOR, START_CHERRY, START_DESKTOP, BASE,
        EXT_APPS, INIT_DONE, EARLY, LATE)
OPERATOR_PROGRAM = 'usr/bin/operator-startup'
CHERRY_NAMES = ('com.nokia.cherry', 'com.nokia.OviStartup')
TUTORIAL_NAME = 'com.nokia.swipe-tutorial'
CHERRY_STATE = 'var/lib/cherry/state'
TUTORIAL_DONE = 'var/mstartup/swipe-tutorial-done'

# This PR1.3 edition does not ship the optional operator binary.
# Preserve the job and its own executable check on every port.
INPUTS = {
    'etc/init/sysconfig-early.conf':
        ('/etc/init/sysconfig-early.conf', 598, '89b9f4e4e3172ce541d00947b7686f6f7c4028a5467f87aa3a80025f4f9be293'),
    'etc/init/sysconfig-late.conf':
        ('/etc/init/sysconfig-late.conf', 1418, 'c5244ed200ee06e815ed9b14a0d683aa65b4bb15883ac9077891c2b2e58d7f72'),
    'etc/init/xsession/group-ext-apps.conf':
        ('/etc/init/xsession/group-ext-apps.conf', 1011, 'c96bca38071880089585ff456ec478cea6c5b05271f43839e9e5b5214504665f'),
    'etc/init/xsession/init-done.conf':
        ('/etc/init/xsession/init-done.conf', 1551, '9b37b34b04752dc21effb84b59258fb97d805649ef7506b765a5488b68afb581'),
    'etc/init/xsession/base-boot-done.conf':
        ('/etc/init/xsession/base-boot-done.conf', 522, '24e389c9ccc77ecd59f4bb26d45b17cc3ae1f3e41a5434539888db6963a9a379'),
    'etc/init/xsession/cherryui.conf':
        ('/etc/init/xsession/cherryui.conf', 884, '054a44e8f783abb08c93af032e8c3a98435f9cc66915a532d2c18adcfb8d9384'),
    'etc/init/xsession/operator-startup.conf':
        ('/etc/init/xsession/operator-startup.conf', 397, 'e2d264844c2b536fdd303322ecf1ea8cba567a23d638b3ffc7572044d450917f'),
    'etc/init/xsession/swipe-tutorial.conf':
        ('/etc/init/xsession/swipe-tutorial.conf', 653, 'b3eef379e9caef075ead82d521194a79eb2c4805b76b7b475a24c75f94ecbad2'),
    'etc/init/xsession/ui-startup/start-cherry.conf':
        ('/etc/init/xsession/ui-startup/start-cherry.conf', 1648, 'f8bddcb3f6bb5555f7f3769cc41c7678b54d54cf0f0373cb4ecb4a08d50f52ec'),
    'etc/init/xsession/ui-startup/start-desktop.conf':
        ('/etc/init/xsession/ui-startup/start-desktop.conf', 1714, 'afd8d70a420661458326e8a7fe5d142a130c275f454b46b75cfdb9c9dceff97e'),
    'etc/init/xsession/ui-startup/start-operator.conf':
        ('/etc/init/xsession/ui-startup/start-operator.conf', 584, '8eff9ce5b59924111ec0c7db36705a086830a6e2db1f1afc8d98b636c9b69abd'),
    'etc/xdg/nokia/ovi-startup-settings.xml':
        ('/etc/xdg/nokia/ovi-startup-settings.xml', 281, '5f86e220e9be18e2cf94dd8254691fa68f2d86d9afdf0b448f83738b52c9fd70'),
    'lib/libphoneactivation.so.0':
        ('/usr/lib/libphoneactivation.so.0.0.1', 122000, '0f6a7cf99a84b8ec435b83df28b284b668ffe79c75da780da08acbb15c6c95d7'),
    'usr/bin/cherry':
        ('/usr/bin/cherry', 58, '5d7a5df35fced606eb959250af45ad5abb916f7223576698edb87036495334d0'),
    'usr/bin/cherry-checker':
        ('/usr/bin/cherry-checker', 10092, 'c5bb7e31f3c6252ccc57d863d78756f85ad6df918052572dac81b46f70c01d9a'),
    'usr/bin/ovi-startup':
        ('/usr/bin/ovi-startup', 958704, '71bd2530b65322cf6a125c99add7b5501e074335ef9ad5b6f8dca6c1ad659726'),
    'usr/bin/swipe-tutorial':
        ('/usr/bin/swipe-tutorial', 239728, '07f48c608609d4c54fe235f82d6c042f5152e678a5d9c0df47fd595c11416bc3'),
    'usr/share/l10n/meegotouch/ovistartup.qm':
        ('/usr/share/l10n/meegotouch/ovistartup.qm', 9292, 'bea1bcf736d3b142ee634231448c23034a1884847ba2f5d19eae50fd243bcbb6'),
    'usr/share/l10n/meegotouch/tutorial_en.qm':
        ('/usr/share/l10n/meegotouch/tutorial_en.qm', 3760, 'b5fc8d07886000ae3bab8ac98fb7702a79658b0a7b6387b40c936f4d8f12faed'),
    'usr/share/l10n/meegotouch/tutorial_zh.qm':
        ('/usr/share/l10n/meegotouch/tutorial_zh.qm', 2368, 'cda1a62b881f8d9a7c93569d3a0f50ec6992456a49c8c7b8a30be95caa3b22fd'),
    'usr/share/swipe-tutorial/AppsGrid.qml':
        ('/usr/share/swipe-tutorial/AppsGrid.qml', 5346, 'b399e29cd1dc3ee449d798f9955a4d4430f3b9884eacebe4161504d3b8797ea4'),
    'usr/share/swipe-tutorial/AppsGridOverlay.qml':
        ('/usr/share/swipe-tutorial/AppsGridOverlay.qml', 3480, '334ed7ff46aa75e48ac969a505a48b4909b877cd871edafd8887980d7d65bfe1'),
    'usr/share/swipe-tutorial/EndOverlay.qml':
        ('/usr/share/swipe-tutorial/EndOverlay.qml', 2387, '216b62a403b252c1c29253b5f4b860c8b19dc678a0c32a6514bc663236052916'),
    'usr/share/swipe-tutorial/Events.qml':
        ('/usr/share/swipe-tutorial/Events.qml', 3774, 'e037f05d4f61f6e3f637b6c843118359e9dbfb5c49fc50257a22f6004b6c0bdf'),
    'usr/share/swipe-tutorial/EventsOverlay.qml':
        ('/usr/share/swipe-tutorial/EventsOverlay.qml', 1430, '7c82b387bad46eda902f22f64e12370d28349c7c880f81cf2e3a1b27dab61a44'),
    'usr/share/swipe-tutorial/LockOverlay.qml':
        ('/usr/share/swipe-tutorial/LockOverlay.qml', 795, '87e792023f67a28909949e145bc5a533902991499e791b0ece018cd8a9d5b7ab'),
    'usr/share/swipe-tutorial/Main.qml':
        ('/usr/share/swipe-tutorial/Main.qml', 41323, 'a3e39922e87650dda4a84ee45e484f43cc0a0912d0119cf0a9f15ed95df08972'),
    'usr/share/swipe-tutorial/Phone.qml':
        ('/usr/share/swipe-tutorial/Phone.qml', 523, '6ef6c13bc0e0e3b206fb6fac834f7ebd13e5da193cfa688ad65404b6ae2f18dd'),
    'usr/share/swipe-tutorial/PhoneClosing.qml':
        ('/usr/share/swipe-tutorial/PhoneClosing.qml', 523, '5caaba56ece9f0a490de5946e10691c4745451b5bc6c609afe99335e957b48c5'),
    'usr/share/swipe-tutorial/PhoneClosingOverlay.qml':
        ('/usr/share/swipe-tutorial/PhoneClosingOverlay.qml', 1187, 'e61594795fd1441bcb16632149bd0513d59a111a656fc5f826f351d731975905'),
    'usr/share/swipe-tutorial/PhoneOverlay.qml':
        ('/usr/share/swipe-tutorial/PhoneOverlay.qml', 1761, 'e15914996ba9e8d4d47e0c96cd92dbc4c1cb13bea9bf37be96221672aec12c09'),
    'usr/share/swipe-tutorial/Recents.qml':
        ('/usr/share/swipe-tutorial/Recents.qml', 7144, '2a037e7f3d69626661b85a197410e42cdbcafb33877064498e2c0033c6824458'),
    'usr/share/swipe-tutorial/RecentsOpenPhone.qml':
        ('/usr/share/swipe-tutorial/RecentsOpenPhone.qml', 2377, '897408f43515a16c67cdf26de5afc66a7396bf53f773362249ae8a33df9ec3ac'),
    'usr/share/swipe-tutorial/RecentsOpenPhoneOverlay.qml':
        ('/usr/share/swipe-tutorial/RecentsOpenPhoneOverlay.qml', 2696, '2d957e2f482405ddf53bc66b0fd5d1949221100778412db628d725eeee48c999'),
    'usr/share/swipe-tutorial/RecentsOverlay.qml':
        ('/usr/share/swipe-tutorial/RecentsOverlay.qml', 1163, '2499b6ba7162e9e30b7ca3f53aea438b14b1e44720eb59b71c5fef5c121beda1'),
    'usr/share/swipe-tutorial/Tutorial.qml':
        ('/usr/share/swipe-tutorial/Tutorial.qml', 192, '317b7400a64a7b3348e1f8d6679fd36aa133b21283eea2547edc3cb3f609e64f'),
    'usr/share/swipe-tutorial/TutorialSboxPortrait.qml':
        ('/usr/share/swipe-tutorial/TutorialSboxPortrait.qml', 181, '83c30c7175620debee15cf3b9ca9f9a0052cc990e967c53f7c2b46b48c2af4cf'),
    'usr/share/swipe-tutorial/WelcomeView.qml':
        ('/usr/share/swipe-tutorial/WelcomeView.qml', 1263, '2e8655d76171ba1edba1a8e410e15e859488390190cb77bd80994a51701aeeec'),
    'usr/share/swipe-tutorial/components/Button.qml':
        ('/usr/share/swipe-tutorial/components/Button.qml', 1300, '860a3a4de806f579a1358a8ecc612c5c4559f2363f4781a5764f8f3e252a16c5'),
    'usr/share/swipe-tutorial/components/Closeable.qml':
        ('/usr/share/swipe-tutorial/components/Closeable.qml', 7069, 'd234891dd7ce155840d1b2a5f51357b5d0b31a7233930e02747fcf05949b192b'),
    'usr/share/swipe-tutorial/components/EventDetails.qml':
        ('/usr/share/swipe-tutorial/components/EventDetails.qml', 2790, '0ea67ea86459f4981635dd7402c9af5625c1ca90e004ecdd835838e334d4e290'),
    'usr/share/swipe-tutorial/components/EventsGroupHeader.qml':
        ('/usr/share/swipe-tutorial/components/EventsGroupHeader.qml', 1271, '3d0793397dfc22b1494d71f5951a3bf0a57fb07af1d2ec27a20df3d5b8aa2111'),
    'usr/share/swipe-tutorial/components/LockScreen.qml':
        ('/usr/share/swipe-tutorial/components/LockScreen.qml', 2237, 'c8fa4c83f3af1a1dd57ba622ae78a652957236bf797496bfd50d5b969fd43bc6'),
    'usr/share/swipe-tutorial/components/Overlay.qml':
        ('/usr/share/swipe-tutorial/components/Overlay.qml', 2116, '808ffb194e7ddfca17b361dcf37fa00a4459955c59a0c1e319f03ee48721aeda'),
    'usr/share/swipe-tutorial/components/Panable.qml':
        ('/usr/share/swipe-tutorial/components/Panable.qml', 2772, 'd379540fa2a2aeb95af3ba0d3515c06df37d2023ac1b5b7dca17171315fdf4b8'),
    'usr/share/swipe-tutorial/components/RefButton.qml':
        ('/usr/share/swipe-tutorial/components/RefButton.qml', 496, 'd9fc8b7660cada02e99b1eb66168137e2fbfb550fddb3fed038d8ac11de51144'),
    'usr/share/swipe-tutorial/components/Swipeable.qml':
        ('/usr/share/swipe-tutorial/components/Swipeable.qml', 10484, '71615b9ed04191368a97bedb17ce558c7700ec7ebd109c31c943db57722321b4'),
    'usr/share/swipe-tutorial/images/dropshadow.png':
        ('/usr/share/swipe-tutorial/images/dropshadow.png', 437, '28feace8e0230bb23f703baecc661a211dd89826b0cbd3bf59b92e099ee4c01d'),
    'usr/share/swipe-tutorial/images/meegotouch-tutorial-button-accent-normal.png':
        ('/usr/share/swipe-tutorial/images/meegotouch-tutorial-button-accent-normal.png', 4406, 'ae4e0a8637a6f7791925dbb1d370067997ca0f76148c5cdef2d3610803c95c82'),
    'usr/share/swipe-tutorial/images/meegotouch-tutorial-button-accent-pressed.png':
        ('/usr/share/swipe-tutorial/images/meegotouch-tutorial-button-accent-pressed.png', 5233, '68129dc063099f81257e59b400b3cec5772b210619d008ead93d1539a42260d1'),
    'usr/share/swipe-tutorial/images/meegotouch-tutorial-dimming-half.png':
        ('/usr/share/swipe-tutorial/images/meegotouch-tutorial-dimming-half.png', 5336, 'ce9d09351f716a0d4776e6d57fe0234afbd14f7d2f2a845cb648f7420e246d67'),
    'usr/share/swipe-tutorial/images/meegotouch-tutorial-dimming-launcher.png':
        ('/usr/share/swipe-tutorial/images/meegotouch-tutorial-dimming-launcher.png', 5576, '62419bd518820572c84c97b9fb4d0cf61e67fbc699d06b0ed97cd7cf87341a90'),
    'usr/share/swipe-tutorial/images/meegotouch-tutorial-portrait-background-events.png':
        ('/usr/share/swipe-tutorial/images/meegotouch-tutorial-portrait-background-events.png', 6532, '5070e488acb68e0ffcec65efa3234d110baf44d4c27a2ecff9a80bfc2c515e32'),
    'usr/share/swipe-tutorial/images/meegotouch-tutorial-portrait-background-phone.png':
        ('/usr/share/swipe-tutorial/images/meegotouch-tutorial-portrait-background-phone.png', 35243, '7ce8730a81900c21cdb2ca77acee63ee7c680ed0159559e9b86a40515ceddce9'),
    'usr/share/swipe-tutorial/images/meegotouch-tutorial-portrait-mini-calendar.png':
        ('/usr/share/swipe-tutorial/images/meegotouch-tutorial-portrait-mini-calendar.png', 26373, 'b3a39d2f7e5b14839742ef48cd10186d3e4b142ba7b9b19dd85e3a5e24e3a465'),
    'usr/share/swipe-tutorial/images/meegotouch-tutorial-portrait-mini-clock.png':
        ('/usr/share/swipe-tutorial/images/meegotouch-tutorial-portrait-mini-clock.png', 16584, '0b1d656492111ab571a185383bfe2fe95dbaa9645566bc8332c24d8709b7ec29'),
    'usr/share/swipe-tutorial/images/meegotouch-tutorial-portrait-mini-email.png':
        ('/usr/share/swipe-tutorial/images/meegotouch-tutorial-portrait-mini-email.png', 25122, 'f6367b5ba8b7dd82fb22a8bb55cafc09cc7247326c289280f501a04ce7805d3e'),
    'usr/share/swipe-tutorial/images/meegotouch-tutorial-portrait-mini-gallery-single-image.png':
        ('/usr/share/swipe-tutorial/images/meegotouch-tutorial-portrait-mini-gallery-single-image.png', 53354, '2ec87a5cd76a6e5dcfb76e1d710486ea838fc1f77531012969d8a9ba9994524d'),
    'usr/share/swipe-tutorial/images/meegotouch-tutorial-portrait-mini-maps.png':
        ('/usr/share/swipe-tutorial/images/meegotouch-tutorial-portrait-mini-maps.png', 37566, '08c047a4fa2348d431fdb9d7cf3d14dcec2b0441fae61d3a35a32807b71c1111'),
    'usr/share/swipe-tutorial/images/meegotouch-tutorial-portrait-mini-messaging-groupchat.png':
        ('/usr/share/swipe-tutorial/images/meegotouch-tutorial-portrait-mini-messaging-groupchat.png', 22887, '1ac6bfa7f6df9d8ea292b10c64f159ecb7111a4d6cf85d2ba6370b141181655a'),
    'usr/share/swipe-tutorial/images/meegotouch-tutorial-portrait-mini-phone.png':
        ('/usr/share/swipe-tutorial/images/meegotouch-tutorial-portrait-mini-phone.png', 14539, 'bbc1ad8f45b2fc9ff6d7210d81b7c461151e30a91ed6cd0352c268a27a47fee7'),
    'usr/share/swipe-tutorial/images/meegotouch-tutorial-portrait-mini-phonebook.png':
        ('/usr/share/swipe-tutorial/images/meegotouch-tutorial-portrait-mini-phonebook.png', 20267, '9f56d01ce64747da7b2b3e7ffb55d3e78b08c8976b17ac0eb31dd6947202897b'),
    'usr/share/swipe-tutorial/images/meegotouch-tutorial-portrait-mini-web.png':
        ('/usr/share/swipe-tutorial/images/meegotouch-tutorial-portrait-mini-web.png', 54498, '010a8239801d0d97ec58eb4db8aaf5f20304352357fe27ba2b5ac75d5c58949d'),
    'usr/share/swipe-tutorial/images/meegotouch-tutorial-userthumb.png':
        ('/usr/share/swipe-tutorial/images/meegotouch-tutorial-userthumb.png', 10073, 'ca97f1ead239ed3366fe6e1e47e468298349544b5c096bd42cd7b90f5f4c8b2f'),
    'usr/share/themes/base/meegotouch/ovi-startup/style/ovi-startup.css':
        ('/usr/share/themes/base/meegotouch/ovi-startup/style/ovi-startup.css', 5473, 'ad4949c33946bc1f324a0bcf8e1d9d50cc8464bd20817bc38b5bd9e25d3201a9'),
}
