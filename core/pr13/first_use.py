"""Original PR1.3 first-use and network application inputs, including ELF dependencies."""

from . import desktop_boot

ACTIVATION = 'usr/share/dbus-1/services/org.freedesktop.Telepathy.MissionControl5.service'
WIZARD = 'xsession/mstartup'
START = 'xsession/ui-startup/start-suw'
GROUP = 'xsession/group-nw-apps'
FEED = 'xsession/feedengine'
SESSION_NAMES = (
    *desktop_boot.CHERRY_NAMES, desktop_boot.TUTORIAL_NAME, 'com.nokia.mstartup', 'com.meego.msyncd', 'com.nokia.conndlgs.launch',
    'org.freedesktop.Telepathy.MissionControl5', 'org.freedesktop.Telepathy.AccountManager',
    'org.freedesktop.Telepathy.ChannelDispatcher', 'com.nokia.asdbus',
    'com.nokia.omb', 'com.ovi.mb.notifications',
)
APPLICATIONS = {
    'xsession/msyncd': '/usr/bin/msyncd',
    'xsession/conndlgs': '/usr/bin/conndlgs',
    'xsession/mission-control': '/usr/bin/mission-control',
    FEED: '/usr/bin/feedengine',
    'xsession/active-syncd': '/usr/sbin/as-daemon',
    'xsession/messageserver': '/usr/bin/messageserver',
    'xsession/applifed': '/usr/bin/applifed',
    'xsession/ombengine': '/usr/bin/ombengine',
}

# Destination -> (resolved original, size, SHA-256). Keep data in the initial
# archive and stream only executable files alongside the other desktop ELF.
INPUTS = {
    'etc/memnotify/default.mn':
        ('/etc/memnotify/default.mn', 175, '1591fa2454f8df7dd9d739c7ef600acddfd81698a178bf4c523e6c19f0c10b51'),
    'etc/memnotify/applifed.mn':
        ('/etc/memnotify/applifed.mn', 259, '8a000c517e177123d33c9308dc6c7ef7e32c896b8cc68539934a6c90884b9c86'),
    'etc/init/xsession/active-syncd.conf':
        ('/etc/init/xsession/active-syncd.conf', 329, '4a79146f9de6fc63c7384429e722e19497dbb0742365905fbef2187a024f7a06'),
    'etc/init/xsession/applifed.conf':
        ('/etc/init/xsession/applifed.conf', 268, '25b0c4a8c51722564c9ff46f7bb5cf1d4f5b4ce1414468db9f83f8531902d88c'),
    'etc/init/xsession/conndlgs.conf':
        ('/etc/init/xsession/conndlgs.conf', 305, 'be89c4580ec29e665d12f5fd0d721fefb8b6e5e8a5898cbab3c327d6267b1739'),
    'etc/init/xsession/messageserver.conf':
        ('/etc/init/xsession/messageserver.conf', 1073, '7b1c2076eb24495f4c599a6aadb995c533c3fffdccb1a6aabfc5a2943f9c526f'),
    'etc/init/xsession/mission-control.conf':
        ('/etc/init/xsession/mission-control.conf', 181, '9ec53e5322544a722180ea509bf6e942f611c6c7e0adf47d48da60780d7a509f'),
    'etc/init/xsession/mstartup.conf':
        ('/etc/init/xsession/mstartup.conf', 1430, '010c18fc411f7b87976b24909d35fbdd32fb51f08502bd389c218e5d7eded0fc'),
    'etc/init/xsession/msyncd.conf':
        ('/etc/init/xsession/msyncd.conf', 258, 'ebf9ff0b7981035af25caa7c0d41c8a405f317907f012ca117f92a9a78d0b30a'),
    'etc/init/xsession/ombengine.conf':
        ('/etc/init/xsession/ombengine.conf', 134, 'f6b73f4623543a1a17fffe607fffd28213a81bd2df290da0e4a27bf4140794f1'),
    'etc/init/xsession/ui-startup/start-suw.conf':
        ('/etc/init/xsession/ui-startup/start-suw.conf', 1513, '048c1f16cb6b7a9a613db7818d0754a95dab8f3bb4e5c03772a6178301a4e3ed'),
    'etc/meego-supported-languages/en':
        ('/etc/meego-supported-languages/en', 113, 'b59e8430f5b86ec8b702b250fdaeeaecd3d71f755a9284b6cc23f30509a8c158'),
    'etc/meego-supported-languages/en_US':
        ('/etc/meego-supported-languages/en_US', 116, '85628ba4dbb6318596d78300d1e6d2629e43ae7968b2e67ac3e69f5d5d362348'),
    'etc/meego-supported-languages/zh':
        ('/etc/meego-supported-languages/zh', 113, '13f694e156c7b0eb72ae3f553741ca051908b25cbfd33873ced7f6deac8480b2'),
    'etc/prestart/nokia.conf':
        ('/etc/prestart/nokia.conf', 1250, '97edab58fcb4934c9d430046a1925d34480a5d15319aa01b8b7030b2592fc0a4'),
    'etc/sync/ext-syncml-conf.xml':
        ('/etc/sync/ext-syncml-conf.xml', 1841, '00927dc34ba14d842b2ee03b52fad8756208abd3610e3c50c8492f1a4ad5767d'),
    'etc/sync/meego-syncml-conf.xml':
        ('/etc/sync/meego-syncml-conf.xml', 815, '893930e2b4a917038a5ee2770e957ea28f61e7fde0045a3085dcf453d15cf60b'),
    'etc/sync/meego-syncml-conf.xsd':
        ('/etc/sync/meego-syncml-conf.xsd', 5126, '799d641ee0e9bdba26ac1a627a42d94bae4304c3c715a007d44468e2153595da'),
    'lib/libasprotocol.so.0':
        ('/usr/lib/libasprotocol.so.0.0.0', 1040248, 'f30f49554b281260087054ac0c456e5643c935c7c7b8657746421d3e9f15f08c'),
    'lib/libconwlandui.so.0':
        ('/usr/lib/libconwlandui.so.0.1.0', 380156, '7fbf6b0678bb4fca1b03ca9853fe4a984fadfedea198469050973b2de5cbf54b'),
    'lib/libdatastorage.so.0':
        ('/usr/lib/libdatastorage.so.0.2.0', 50428, '8ef0bc5a88f70c0abc8a2317f39b322ec2b007dbbf5d29f23da36ecdcefe82f3'),
    'lib/libidnomb.so.1':
        ('/usr/lib/libidnomb.so.1.0.0', 23136, 'ecee220e48b8e4d5b2404fe291db8b3419432f886c2b9659fc553c3a83546f2e'),
    'lib/libipcclient.so.0':
        ('/usr/lib/libipcclient.so.0.2.0', 24080, '4d6b4b7cedc2d1182e1e32078012aca1f5e5b355b1e01cc6fe05a8becd25aabd'),
    'lib/libipcserver.so.0':
        ('/usr/lib/libipcserver.so.0.2.0', 40236, 'b608b13cf822816a71e036eb9ba5116a6d1c2d4cc3ace5eabfeaca6d05f42e1b'),
    'lib/libmcclient.so.6':
        ('/usr/lib/libmcclient.so.6.4.0', 121196, '0a7adddbb6fe1c4878cad34a0b4474a87ce44c33f24a280c9bc6be1ec9f39779'),
    'lib/libmission-control-plugins.so.0':
        ('/usr/lib/libmission-control-plugins.so.0.3.0', 35552, '437756bb970c0d4f569cf13c21fe58634769cdc320743f68b953303f76279c22'),
    'lib/libmissioncontrol-server-5.8.1+.so':
        ('/usr/lib/libmissioncontrol-server-5.8.1+.so', 392176, '42214d61b16f47a21a470efa932dc6defc3465d3922a2b4722245fbca5a648c1'),
    'lib/libpkimodule.so.0':
        ('/usr/lib/libpkimodule.so.0.2.0', 23068, 'b03570a48fa46787d1dd88627471afba09ea29de1328cc85e690ac38fddc24a5'),
    'lib/libqca.so.2':
        ('/usr/lib/libqca.so.2.0.2', 1041960, 'bccf31bbf4db035763d1427312ce72b816ee82e49810099caa40065dcbf1990a'),
    'lib/libtelepathy-glib.so.0':
        ('/usr/lib/libtelepathy-glib.so.0.56.4', 1486448, '4d1e600200501b0156a3b54d4933d6e7c72e8b63a0a7d915f9583e702b0febb4'),
    'lib/libwbxml2.so.0':
        ('/usr/lib/libwbxml2.so.0.0.18', 141224, '14f56035fdbcc5d51fd8ca84f409072cf958c3e12b93d2cd1e40b4b30df473af'),
    'lib/libxmppmessage.so.0':
        ('/usr/lib/libxmppmessage.so.0.2.0', 453348, '4419501c92371899e85baedb423347b327bc91d072dfd4440f9a9f9c47c03271'),
    'sbin/runlevel':
        ('/sbin/runlevel', 11188, '84f09dc0e1919a05abad8ca92630e3156e833b0e39af34569db0a2af45dcad4b'),
    'usr/bin/applifed':
        ('/usr/bin/applifed', 61, '5a105375bf7bb9c3460779616935bbd0c5d9c0b9df8c9db2edb168447d3b8d65'),
    'usr/bin/applifed.x':
        ('/usr/bin/applifed.x', 106524, '1270d4f84aec5c7b0b7807c54dd3ae29592af6acc1f2d7e1adbe32c140672d06'),
    'usr/bin/conndlgs':
        ('/usr/bin/conndlgs', 65788, '8d57627a1230b5bd997ebaf93a820e0d5854ae9e029ae6496e187b918b174a9f'),
    'usr/bin/mission-control':
        ('/usr/bin/mission-control', 12476, '36785d7d90f91d40e2195a79309260aea5d55d766ca0ca934286a6bffbc52f47'),
    'usr/bin/mstartup':
        ('/usr/bin/mstartup', 522552, '8a3b67921cb3e8f9454bbd7f11f19c3686416e609a3143f92b9aa5c4121db18f'),
    'usr/bin/mstartup-checker':
        ('/usr/bin/mstartup-checker', 7492, 'b08213e99ff22e2f4e11d5cde190afa653bcb85ece989f2c190c36afedaf60f3'),
    'usr/bin/msyncd':
        ('/usr/bin/msyncd', 745108, '5087a8d3e808e80832a4a1043cebdbf212292e8e4693b90fb9d7c21233424cc6'),
    'usr/bin/ombengine':
        ('/usr/bin/ombengine', 810316, 'eac2e6571b2113a7a5201a74d15bda16dab9e706b4bd5b098deff985b18eb52d'),
    'usr/bin/update-vkb-config':
        ('/usr/bin/update-vkb-config', 2092, '6ab6c139de95115e85272621c967fba3cfda6febf915507dbae1ec4ccff5dd4a'),
    'usr/lib/applauncherd/libqtbooster.so':
        ('/usr/lib/applauncherd/libqtbooster.so', 52596, '8bd37d068d5a0a6f85bca18a1d37a8630f39d412bcea83f6b5e40a87655590df'),
    'usr/lib/conndlgs/liberrordialogplugin.so':
        ('/usr/lib/conndlgs/liberrordialogplugin.so', 17480, '42a54bbaef2625e91376d771c504a71d61dfcf1cf5fe7ae282518d015a20b173'),
    'usr/lib/conndlgs/libinternetutilsdialogplugin.so':
        ('/usr/lib/conndlgs/libinternetutilsdialogplugin.so', 18704, 'a84ed67cb3ccbe755f6d63950ce48c12304e838bcf8f0188bc9223ccfc47c144'),
    'usr/lib/conndlgs/libnotificationdialogplugin.so':
        ('/usr/lib/conndlgs/libnotificationdialogplugin.so', 16084, 'ad522dabc9c11919c08cba39b3ff65bcbf1429c2272933acc0a54c56c9b6bfbb'),
    'usr/lib/conndlgs/libselectconnectiondialogplugin.so':
        ('/usr/lib/conndlgs/libselectconnectiondialogplugin.so', 34024, '528388a20d50b25b3b056e9c8b2e574e1a0147e1c2e15332cd1a2033de4a388e'),
    'usr/lib/conndlgs/libusernamepassworddialogplugin.so':
        ('/usr/lib/conndlgs/libusernamepassworddialogplugin.so', 18904, '8176e5d278b7d0c7130620e6dc68ea0cdd8627599b035273e7927632deecfd48'),
    'usr/lib/conndlgs/libweblogindialogplugin.so':
        ('/usr/lib/conndlgs/libweblogindialogplugin.so', 16568, 'f59a929b0608a33c92c5f1421935302c17771a03b4dcc2221f95df2fdee3cf83'),
    'usr/lib/conndlgs/libwlaneapgtcresponsedialogplugin.so':
        ('/usr/lib/conndlgs/libwlaneapgtcresponsedialogplugin.so', 17564, 'bad1afc97ab3a634ee494f66582136f7044eeffd5255c2287afac2168844b2e8'),
    'usr/lib/conndlgs/libwlanmschappasswordchangedialogplugin.so':
        ('/usr/lib/conndlgs/libwlanmschappasswordchangedialogplugin.so', 17536, 'b96ec2c6869611730b249af25afb43c31dd90c38080abb33b503be16e135034e'),
    'usr/lib/telepathy/mission-control-5':
        ('/usr/lib/telepathy/mission-control-5', 12564, '1133bee914b6bc2cd56378fc84b7892ff504798035faf29bde51061dac4e4184'),
    'usr/sbin/as-daemon':
        ('/usr/sbin/as-daemon', 2761728, '0d02b405b1432ef8059d567cd19e974c0fa91bb37fc72b7649507177775bb51f'),
    'usr/share/dbus-1/services/org.freedesktop.Telepathy.MissionControl5.service':
        ('/usr/share/dbus-1/services/org.freedesktop.Telepathy.MissionControl5.service', 105, 'eabe923ced4a48cc4dd8bd66d11a0daa3cb1071ec990533b6a8512768b83c7ff'),
    'usr/share/l10n/meegotouch/mstartup.qm':
        ('/usr/share/l10n/meegotouch/mstartup.qm', 1371, 'd9b35d76466f7f4203b588c700d3505dc579f557d95ba1100941c8daf21bdd61'),
    'usr/share/l10n/meegotouch/startup_en.qm':
        ('/usr/share/l10n/meegotouch/startup_en.qm', 20896, '42848e626fb9760a80cfe93bec333a690e2542a4ecf261b55ba72dd37355770c'),
    'usr/share/l10n/meegotouch/startup_zh.qm':
        ('/usr/share/l10n/meegotouch/startup_zh.qm', 12054, '77c8086cd07bcb0453b0f3c30cbdda434a4cdd85ae067e0f22a56ddf5f075526'),
    'usr/share/mstartup/mstartup-variant.conf':
        ('/usr/share/mstartup/mstartup-variant.conf', 125, '43b7c19aec14d63fe4d56abe44ddf8bb442ff9022edcd90ad81d6761286541b7'),
    'usr/share/mstartup/mstartup.conf':
        ('/usr/share/mstartup/mstartup.conf', 53, '1f3fb71a45c5060b339a40056bd857616cf599cd9f1a8dc260781def9b27e95e'),
    'usr/share/themes/base/meegotouch/mstartup/style/mstartup.css':
        ('/usr/share/themes/base/meegotouch/mstartup/style/mstartup.css', 4888, 'dd9a8af40093e5e1a1d50db2769c4220345476cb8aae0d4f50f3ac0ad8fc32d7'),
} | desktop_boot.INPUTS
LATE = {k: dict(size=size, sha256=h) for k, (_, size, h) in INPUTS.items()
        if not k.startswith(('etc/', 'usr/share/'))}
EXTRA_BYTES = sum(pin['size'] for pin in LATE.values())
