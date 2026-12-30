"""Original PR1.3 WLAN settings, status-menu extension and system dialogs."""
import stat
from xml.etree import ElementTree as ET

from image import require, sha

DCP_FILES = frozenset({
    'usr/lib/duicontrolpanel/internet.desktop',
    'usr/lib/duicontrolpanel/applets/libinternetapplet.so',
})

# WLAN and Internet settings, dialogs and GConf UI payloads. Daily
# Bluetooth settings are pinned separately below.
# Ordinary originals are read from '/' + destination; see _NEW_LIBS and
# _SHARED_LIBS for SONAME aliases whose source path differs.
_NEW = {
    'usr/lib/duicontrolpanel/internet.desktop': (
        357, 'eed432a9f553878429fc87b4084fde62cc4122f775c8088c3ec467d02a0a586c'),
    'usr/lib/duicontrolpanel/applets/libinternetapplet.so': (
        98824, 'ff9087ea8eff2f60af83798693a74aaf4f758ca2244d7918be6f1655873c3e9f'),
    'usr/lib/conniaptype/libwlaniaptype.so': (
        97320, '695cdeb3720f469b17e60fa82f28d1151a3e01283114c02fd2b9dafaa9a63368'),
    'usr/bin/conndlgs': (
        65788, '8d57627a1230b5bd997ebaf93a820e0d5854ae9e029ae6496e187b918b174a9f'),
    'usr/lib/conndlgs/libusernamepassworddialogplugin.so': (
        18904, '8176e5d278b7d0c7130620e6dc68ea0cdd8627599b035273e7927632deecfd48'),
    'usr/lib/conndlgs/libweblogindialogplugin.so': (
        16568, 'f59a929b0608a33c92c5f1421935302c17771a03b4dcc2221f95df2fdee3cf83'),
    'usr/lib/conndlgs/libselectconnectiondialogplugin.so': (
        34024, '528388a20d50b25b3b056e9c8b2e574e1a0147e1c2e15332cd1a2033de4a388e'),
    'usr/lib/conndlgs/libinternetutilsdialogplugin.so': (
        18704, 'a84ed67cb3ccbe755f6d63950ce48c12304e838bcf8f0188bc9223ccfc47c144'),
    'usr/lib/conndlgs/libnotificationdialogplugin.so': (
        16084, 'ad522dabc9c11919c08cba39b3ff65bcbf1429c2272933acc0a54c56c9b6bfbb'),
    'usr/lib/conndlgs/liberrordialogplugin.so': (
        17480, '42a54bbaef2625e91376d771c504a71d61dfcf1cf5fe7ae282518d015a20b173'),
    'usr/lib/conndlgs/libwlanmschappasswordchangedialogplugin.so': (
        17536, 'b96ec2c6869611730b249af25afb43c31dd90c38080abb33b503be16e135034e'),
    'usr/lib/conndlgs/libwlaneapgtcresponsedialogplugin.so': (
        17564, 'bad1afc97ab3a634ee494f66582136f7044eeffd5255c2287afac2168844b2e8'),
    'etc/gconf/gconf.xml.defaults/schemas/system/osso/connectivity/ui/%gconf.xml': (
        0, 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'),
    'etc/gconf/gconf.xml.defaults/schemas/system/osso/connectivity/ui/wpaeap/%gconf.xml': (
        0, 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'),
    'etc/gconf/gconf.xml.defaults/schemas/system/osso/connectivity/ui/wpaeap/method/%gconf.xml': (
        0, 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'),
    'etc/gconf/gconf.xml.defaults/schemas/system/osso/connectivity/ui/wpaeap/method/EAP_GTC/%gconf.xml': (
        524, '0f03226fc4c16fd0631fbbb53a9edcc60c243c4dbaba11a85559ed488507ed8b'),
    'etc/gconf/gconf.xml.defaults/schemas/system/osso/connectivity/ui/wpaeap/method/EAP_MSCHAPV2/%gconf.xml': (
        535, 'db211b614874d46e6a64265ef6c1530f5e7a220315f40884e2be5347c8e9ac46'),
    'etc/gconf/gconf.xml.defaults/schemas/system/osso/connectivity/ui/wpaeap/method/EAP_PAP/%gconf.xml': (
        521, 'f2c232eafbf13c528273f85479887571925796699615400cce313a9b7a14d1cc'),
    'etc/gconf/gconf.xml.defaults/schemas/system/osso/connectivity/ui/wpaeap/method/MSCHAPV2/%gconf.xml': (
        523, '92dde5a0d015b9192b4ed72ce4b0e71baafffb5c77b7c5afbd920f7f5abe2929'),
    'etc/gconf/gconf.xml.defaults/schemas/system/osso/connectivity/ui/wpaeap/type/%gconf.xml': (
        0, 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'),
    'etc/gconf/gconf.xml.defaults/schemas/system/osso/connectivity/ui/wpaeap/type/01_TLS/%gconf.xml': (
        910, 'ff909c7445c19766a4ea59712f9a6aaf5ad8b180b4b98eb6ab63f3cc441ab1cc'),
    'etc/gconf/gconf.xml.defaults/schemas/system/osso/connectivity/ui/wpaeap/type/02_TTLS/%gconf.xml': (
        1058, 'a5a37ee1122da16e644005a69ecd0f3f3feeefbd89e9ad84cd27cc689d8ac665'),
    'etc/gconf/gconf.xml.defaults/schemas/system/osso/connectivity/ui/wpaeap/type/03_PEAP/%gconf.xml': (
        914, 'e90392dc711684106419230c91ec98733e6048ad911f4ff1d9df8c06318ff9b4'),
    # libicd_policy_nw_disconnect reads the PR1.3 reference count policy.
    'etc/gconf/gconf.xml.defaults/schemas/system/osso/connectivity/policy/policy_nw_disconnect/%gconf.xml': (
        513, '666a973324ac224ca54d362034702ad2f322cb671228ec81aa16915fe051993b'),
    'etc/gconf/gconf.xml.defaults/system/osso/connectivity/policy/policy_nw_disconnect/%gconf.xml': (
        174, '896e8272f2a58ed0a5bfffa11ea06925e66ff008d597418d1fa6b66484b67151'),
    'etc/gconf/gconf.xml.defaults/system/osso/connectivity/ui/%gconf.xml': (
        0, 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'),
    'etc/gconf/gconf.xml.defaults/system/osso/connectivity/ui/wpaeap/%gconf.xml': (
        0, 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'),
    'etc/gconf/gconf.xml.defaults/system/osso/connectivity/ui/wpaeap/method/%gconf.xml': (
        0, 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'),
    'etc/gconf/gconf.xml.defaults/system/osso/connectivity/ui/wpaeap/method/EAP_GTC/%gconf.xml': (
        285, 'dfdb7964f488e0ccf7a7596460993c51e477a33e72bc78c5d9458f617f3af6a3'),
    'etc/gconf/gconf.xml.defaults/system/osso/connectivity/ui/wpaeap/method/EAP_MSCHAPV2/%gconf.xml': (
        295, '34d7cbd54d568afb6632f9811328ad1356a2d788ba9863f37d672caaf4b421a0'),
    'etc/gconf/gconf.xml.defaults/system/osso/connectivity/ui/wpaeap/method/EAP_PAP/%gconf.xml': (
        285, 'e3936c2d46e6b359eff055e2507ec34ffe7074cce0b1e9f2e3def51430a30575'),
    'etc/gconf/gconf.xml.defaults/system/osso/connectivity/ui/wpaeap/method/MSCHAPV2/%gconf.xml': (
        287, 'da18c881d7f3c3e4fbb6972bc328d1a969f8ca97ee7eda1adc08c96bd1f5ba48'),
    'etc/gconf/gconf.xml.defaults/system/osso/connectivity/ui/wpaeap/type/%gconf.xml': (
        0, 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'),
    'etc/gconf/gconf.xml.defaults/system/osso/connectivity/ui/wpaeap/type/01_TLS/%gconf.xml': (
        396, 'b8e5dbbdc3a4d70a6939a563f678f8406d25b950ed3e241a7baf08a8f5039d14'),
    'etc/gconf/gconf.xml.defaults/system/osso/connectivity/ui/wpaeap/type/02_TTLS/%gconf.xml': (
        399, '9f4764e2e8daa8245c2b4e81e912c2b9ecea006988e196e06e8747aba1d7d964'),
    'etc/gconf/gconf.xml.defaults/system/osso/connectivity/ui/wpaeap/type/03_PEAP/%gconf.xml': (
        399, 'ee8ad173a5d76b6ef36173bc0b6fa530922246bf2dff056f72a9ceb67152e544'),
    'usr/share/themes/blanco/meegotouch/icons/icon-s-wlan-wep.png': (
        378, '7fe45ffbc70235618797683f349ba164fc54c2690646f5825ac071be9236bcd1'),
    'usr/share/themes/blanco/meegotouch/icons/icon-s-wlan-wpa.png': (
        386, 'e5f50ab6c4b4b25b33ea6347340bb5dbb2a21296675113ed79df8dd190243c47'),
}
GCONF_FILES = frozenset(
    name for name in _NEW if '/osso/connectivity/' in name)
_NEW_EXEC = {
    'usr/lib/duicontrolpanel/applets/libinternetapplet.so',
    'usr/lib/conniaptype/libwlaniaptype.so', 'usr/bin/conndlgs',
    *(p for p in _NEW if p.startswith('usr/lib/conndlgs/')),
}
# WLAN-specific SONAME aliases added by retail.link_dependencies. Disabled
# images must not contain them.
_NEW_LIBS = {
    'lib/libconwlandui.so.0': (
        '/usr/lib/libconwlandui.so.0.1.0', 380156,
        '7fbf6b0678bb4fca1b03ca9853fe4a984fadfedea198469050973b2de5cbf54b'),
    'lib/libdatacounterdialog.so.1': (
        '/usr/lib/libdatacounterdialog.so.1.0.0', 191808,
        '071b3e4233ada73720ab6b0ec1458c2ee19b13e0520d27eb76145b4cd13d056b'),
}
# Shared library already present on older interactive desktops. Verified as
# the original only when the WLAN settings stage is enabled.
_SHARED_LIBS = {
    'lib/libcontentaction.so.0': (
        '/usr/lib/libcontentaction.so.0.0.0', 230552,
        'b7713afd6a5c8062214628d132f93b3f38da215b677d6616d35df581e26d4184'),
}
# Shared status-menu extension and resources. Older images already contain
# some of these while the remaining icons, extension and translations are
# added by this stage, so disabled verification neither requires nor rejects
# them.
_SHARED_EXEC = {
    'usr/lib/meegotouch/applicationextensions/libstatusindicatormenu-internetconnection.so',
}
_SHARED = {
    'usr/lib/meegotouch/applicationextensions/libstatusindicatormenu-internetconnection.so': (
        33784, 'b5981a1c29d6dfbdf2b023965967ca105ad0e0f32ff212d277c7021bccc3b0ba'),
    'usr/share/meegotouch/applicationextensions/statusindicatormenu-internetconnection.desktop': (
        249, '619b778895b6be65eed5aae3d5904c3ba8018e1daed834fba76c293293cc2659'),
    'usr/share/meegotouch/notifications/eventtypes/x-nokia.internet.conf': (
        53, '8a7f20fdd75b36f82d325c08936264037c367a6f7b9ac82a4407ea7e775195b3'),
    'usr/share/themes/blanco/meegotouch/icons/icon-m-common-wlan.png': (
        1507, 'cf2687be0bf262c582e4cfd2b5ae8b7a7912f3bc7540dae282c40313e6e30198'),
    'usr/share/themes/blanco/meegotouch/icons/icon-m-common-wlan-strength1.png': (
        1430, '997fe85c3a12537104a09740420352f0c3a5d2609ccacec9c28efe3129d7c03f'),
    'usr/share/themes/blanco/meegotouch/icons/icon-m-common-wlan-strength2.png': (
        1401, '545666b0104ea46383bcadb3b7d3731bb2a9bb483b61bca07b70ac4aee0967ae'),
    'usr/share/themes/blanco/meegotouch/icons/icon-m-common-wlan-strength3.png': (
        1524, '23e7ebbbfb792f5988a9c99c26553d36f275868a2fcb376b4f71f2bde065d5e8'),
    'usr/share/themes/blanco/meegotouch/icons/icon-m-common-wlan-strength4.png': (
        1548, 'b65c8d5ac864578f9232ec3fc813d961104c93810e077182421deb2dc8972be3'),
    'usr/share/themes/blanco/meegotouch/icons/icon-m-common-wlan-strength5.png': (
        1507, 'cf2687be0bf262c582e4cfd2b5ae8b7a7912f3bc7540dae282c40313e6e30198'),
    'usr/share/themes/blanco/meegotouch/icons/icon-m-status-menu-no-internet-connection.png': (
        1692, '739f8bba445ab4b8e2ddc8c07e8fce2174e60a5a5e5ff0c825a001f4082dd42e'),
    'usr/share/themes/blanco/meegotouch/icons/icon-m-common-no-internet-connection.png': (
        1463, '2836102d4631a4496e9fb88f77755c48d5335f3844ed335d2154151973c566ea'),
    'usr/share/themes/blanco/meegotouch/icons/icon-m-status-menu-flight-mode.png': (
        1245, '44750b03eb337ad1f4f25fca69245e1843d05a4786fcc24e8e8c306b97c41c8f'),
    'usr/share/themes/blanco/meegotouch/icons/icon-s-description-inverse.png': (
        552, 'fefbb15f879e5d0a872203fe799acc2722bf8ca75b532cb84a4e7c0bb63fc08c'),
    'usr/share/themes/blanco/meegotouch/icons/icon-m-common-drilldown-arrow-inverse.png': (
        275, 'd4444cd785243a0f713bd0c1599ea1bd8d9521eeb46bedcd058efc8b3785bd1d'),
}
_LOCALE = {
    'en': (21165, '4d54052a9f1e5a2c03f55f5cc24fca2ee0e0023a5a9c6367cff7be43df72e526'),
    'en_US': (21225, '6c1ffd0b91d54305f8923b7aa2fed4bc167b820eaffa35d44e7fa266fb891404'),
    'zh': (14569, '5e6434277b3c0a32ea6c84c34979a07824d0de4933344095b8ee8464df42576a'),
}


# The Counters page is part of the Internet applet. Its labels
# use a separate catalog even without a cellular service.
_COUNTERS = {
    'en': (12363, '142b26b5c4e25fa599f2236874c16a746cfb1b7bcca74b2cec7c10ec4c58748c'),
    'en_US': (12405, 'a6e641b20d2722e5e2a0e21f4bbed0009acf7943afa75ad26258c80172f9e90b'),
    'zh': (8287, 'fa9f749ccf7b6a8cc3fc8b051cf6b8a15a2c346e0d16778bd8d15a451f8d6ada'),
}


def locales(chinese):
    for lang in ('en', 'en_US') + (('zh',) if chinese else ()):
        for name, catalog in (('connectivity', _LOCALE), ('cellular-adaptation', _COUNTERS)):
            yield 'usr/share/l10n/meegotouch/'+name+'_'+lang+'.qm', catalog[lang]


_ALLOWED_DIALOGS = frozenset(
    name for name in _NEW if name.startswith('usr/lib/conndlgs/'))
# The Bluetooth status menu opens this category. Its stock settings view
# calls BluetoothAdapter::setPowered -> RadioState::setEnabled (bit 8).
BLUETOOTH = {
    'usr/share/duicontrolpanel/categories/bluetooth.cpcategory': (
        126, '565916dd410536d5d559cbabc2449743d30b9b509cedd57dce516447c93ad65a'),
    'usr/lib/duicontrolpanel/bluetooth.desktop': (
        382, 'fddcadd659df1f324ff2fd80b79013b473706fabd5e667d8858a0c30118d40c7'),
    'usr/lib/duicontrolpanel/applets/libbluetoothapplet.so': (
        66764, 'd4251ec9e18d5d77dc3562254bad44d1782b8123770dcd61cdd040902c48118a'),
}

GPRS_IAP = 'usr/lib/conniaptype/libgprsiaptype.so'
_FORBIDDEN = (
    'usr/lib/conniaptype/libgprsiaptype.so',
    'usr/lib/duicontrolpanel/applets/libnetworkapplet.so',
    'usr/lib/duicontrolpanel/applets/libnfcapplet.so',
    'usr/lib/duicontrolpanel/network.desktop',
    'usr/lib/duicontrolpanel/nfc.desktop',
)
_FORBIDDEN_PREFIXES = (
    'usr/lib/libconcelldui.so', 'lib/libconcelldui.so',
    'usr/lib/libconnfcdui.so', 'lib/libconnfcdui.so',
)
# system bus additions needed by the original internet/WLAN dialogs. Names
# already granted by wcn_station.policy are not duplicated.
_SYSTEM_OWN = ('com.nokia.icd_ui',)
_SYSTEM_SEND = ('com.nokia.icd_ui', 'com.nokia.icd', 'com.nokia.icd2',
                'com.nokia.eap', 'com.nokia.wlancond')


def select(retail, chinese):
    """Select only the original internet/WLAN settings and dialog payloads."""
    for name in _NEW:
        retail.include('/'+name, name, executable=name in _NEW_EXEC)
    for name in _SHARED:
        retail.include('/'+name, name, executable=name in _SHARED_EXEC)
    for name, _ in locales(chinese):
        retail.include('/'+name)


def policy(rules):
    """Allow only the new system-bus dialog name and its needed sends."""
    def allow(**attrs):
        if not any(child.tag == 'allow' and child.attrib == attrs for child in rules):
            ET.SubElement(rules, 'allow', **attrs)
    for name in _SYSTEM_OWN:
        allow(own=name)
    for name in _SYSTEM_SEND:
        allow(send_destination=name)
    # Only MCE receives switch changes. The input adapter validates the
    # mask and checks the authority for the selected board profile.
    allow(send_type='method_call', send_destination='com.nokia.mce', send_path='/com/nokia/mce/request',
          send_interface='com.nokia.mce.request', send_member='req_radio_states_change')


def _check_file(tree, meta, name, source, size, digest, executable):
    item = tree.rows.get(name)
    mode = stat.S_IFREG | (0o755 if executable else 0o644)
    require(item is not None and item.mode == mode and len(tree.resolve(name)) == size and
            sha(tree.resolve(name)) == digest and
            (meta.get('sources') or {}).get(name) == dict(source=source, sha256=digest),
            'changed PR1.3 WLAN settings input '+name)


def verify(tree, meta, enabled):
    info = meta.get('hardware') or {}
    flag = info.get('wcn_settings', False)
    require(flag is False or flag is True, 'invalid WLAN settings mode')
    require(bool(enabled) == flag, 'WLAN settings flag mismatch')
    mobile = info.get('wcn739') in ('mobile', 'daily')
    enabled = enabled or mobile
    import wcn_station
    bluetooth = wcn_station.independent_radios(tree, meta)
    for name, (size, digest) in BLUETOOTH.items():
        if bluetooth:
            _check_file(tree, meta, name, '/'+name, size, digest, name.endswith('.so'))
        else:
            require(name not in tree.rows, 'unexpected Bluetooth settings input')
    sources = meta.get('sources') or {}
    rows = tree.rows
    dialogs = set()
    if meta.get('pr13_setup'):
        from core.pr13.first_use import LATE
        dialogs = (set(_NEW) | set(_NEW_LIBS)) & LATE.keys()
    forbidden_dirs = {
        'usr/lib/conniaptype': {'usr/lib/conniaptype/libwlaniaptype.so'} if enabled else set(),
        'usr/lib/conndlgs': set(_ALLOWED_DIALOGS) if enabled or dialogs else set(),
    }
    if mobile:
        _check_file(tree, meta, GPRS_IAP, '/'+GPRS_IAP, 40796,
                    '4cd191e505b700d2dd065bcbf02e70e01489ba31e741eef8b440148170b049d9', True)
        forbidden_dirs['usr/lib/conniaptype'].add(GPRS_IAP)
    for prefix, allowed in forbidden_dirs.items():
        actual = {p for p in rows if p.startswith(prefix+'/') and
                  not stat.S_ISDIR(rows[p].mode)}
        require(actual == allowed, 'unexpected WLAN dialog files in '+prefix)
    require(all(name not in rows for name in _FORBIDDEN if not mobile or name != GPRS_IAP) and
            not any(name.startswith(_FORBIDDEN_PREFIXES[2:] if mobile else _FORBIDDEN_PREFIXES) for name in rows),
            'unexpected cellular, NFC or USB UI')
    if not enabled:
        require(all(name not in rows and name not in sources
                    for name in (*_NEW, *_NEW_LIBS) if name not in dialogs),
                'WLAN settings files without wcn_settings')
        return
    for name, (size, digest) in _NEW.items():
        _check_file(tree, meta, name, '/'+name, size, digest, name in _NEW_EXEC)
    for name, (source, size, digest) in (*_NEW_LIBS.items(), *_SHARED_LIBS.items()):
        _check_file(tree, meta, name, source, size, digest, True)
    for name, (size, digest) in _SHARED.items():
        _check_file(tree, meta, name, '/'+name, size, digest, name in _SHARED_EXEC)
    for name, (size, digest) in locales(meta.get('chinese')):
        _check_file(tree, meta, name, '/'+name, size, digest, False)
    require(all(name in rows for name in (*DCP_FILES, 'usr/bin/conndlgs')),
            'missing original WLAN settings entry points')
