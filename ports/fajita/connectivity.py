"""Original PR1.3 connection manager in the isolated, radio-free 7.3.9 replay."""
import re
import stat
from xml.etree import ElementTree as ET

import linux739
import moduleinfo
import probe_groups
import wcn739
from image import require, sha

BOARD = 'bin/connectivity-board'
ICD = 'usr/sbin/icd2'
WLAN = 'usr/sbin/wlancond'
PROVIDER = 'usr/share/contextkit/providers/com.nokia.icd2.context'
SERVICES = ('com.nokia.icd', 'com.nokia.icd2', 'com.nokia.icd2.context', 'org.freedesktop.NetworkManager')
NETWORK = ('eap', 'wps', 'wlan', 'ipv4', 'nm')
POLICIES = ('merge', 'ask', 'any', 'change', 'add', 'always_online', 'one', 'restart', 'nw_disconnect')
# Built twice from the locked offline kernel config. No hardware driver or
# radio firmware is part of this load plan.
CONTROL = {
    'rfkill': ('net/rfkill/rfkill.ko', '5011c11c24e9c2bdc754e6f2b5a930f39f1c4edf169692eedf547adce1f2d5d7'),
    'cfg80211': ('net/wireless/cfg80211.ko', '8a32d833ea9a49f33681206eadda457c85a62a519aa0195a765f75ab67526829'),
}
LIBRARIES = {
    'lib/libicd_dbus.so.1': '/usr/lib/libicd_dbus.so.1.1.0',
    'lib/libicd_log.so.1': '/usr/lib/libicd_log.so.1.0.0',
    'lib/libnetfilter_log.so.1': '/usr/lib/libnetfilter_log.so.1.1.0',
    'lib/libnfnetlink.so.0': '/usr/lib/libnfnetlink.so.0.2.0',
    'lib/libnl.so.1': '/usr/lib/libnl.so.1.1',
}
# The two original GConf branches select WLAN_INFRA and its policy list.
# Include no saved access point, cellular plugin, daemon activation or DHCP script.
PINS = {
    'etc/gconf/gconf.xml.defaults/schemas/system/osso/connectivity/%gconf.xml': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
    'etc/gconf/gconf.xml.defaults/schemas/system/osso/connectivity/IAP/%gconf.xml': '59885088f3be98fef326e35d9044bbe914d60074859f04e0416e5c6d7f2557ff',
    'etc/gconf/gconf.xml.defaults/schemas/system/osso/connectivity/network_type/%gconf.xml': '4b53b36434da74201dc785979b23e2474e26055755bad67b83d05207e3ec71dc',
    'etc/gconf/gconf.xml.defaults/schemas/system/osso/connectivity/network_type/WLAN_INFRA/%gconf.xml': '41d097630276df89c14ced951dbf65b3c401461d8361a97142b3abf5a6dc50d0',
    'etc/gconf/gconf.xml.defaults/schemas/system/osso/connectivity/policy/%gconf.xml': '8fd8f0a694b298f0e0693cc63bca8563133d32b2c95b725ccb112f7800e78007',
    'etc/gconf/gconf.xml.defaults/system/osso/connectivity/%gconf.xml': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
    'etc/gconf/gconf.xml.defaults/system/osso/connectivity/IAP/%gconf.xml': 'b03b0f40fc67064bd9f9527b570f097c5ce3f12199dd2c78aa2b14cd5dd46136',
    'etc/gconf/gconf.xml.defaults/system/osso/connectivity/network_type/%gconf.xml': 'd6c2d4e1c518c2dafb8d10b77bd47cd75bfde18618d18b63509b26435a9beb94',
    'etc/gconf/gconf.xml.defaults/system/osso/connectivity/network_type/WLAN_INFRA/%gconf.xml': '240a1691022ceeab0623e2ab89a2fca745a682c0e23e5e8495f664979db3da33',
    'etc/gconf/gconf.xml.defaults/system/osso/connectivity/policy/%gconf.xml': 'bf9e60b152c3cc8b9dfea60e9aad64ab78f21e42c137f3b5e004838f236b2c9c',
    'lib/libicd_dbus.so.1': '4298dedb7fbb987fcfb3dd477af0d4d3d2439e25a4f169122928580a0152243a',
    'lib/libicd_log.so.1': '4588d4cbca602587d115f6c73b2e3532268847218d43f6dbf227dc26e8704c3a',
    'lib/libnetfilter_log.so.1': '343b3070338199fa56d4453b5449b0696fe88f4a130274ef5ac7a5fd69b7f6e1',
    'lib/libnfnetlink.so.0': '2613b2f90068da3a3fd89ce42a019e13b9906fe74b9c65375c42319f4efe71c3',
    'lib/libnl.so.1': '394f3cabe177c291a232213ce379423427b2ab9dc93b47edb425ef26842d1a64',
    'usr/lib/icd2/libicd_network_eap.so': 'b4d58a1ff2e881dad401ad674c9aea71f709521a8f04c2dc149e4069e440783c',
    'usr/lib/icd2/libicd_network_ipv4.so': 'c292b1b6501c6bb64e445cf736850ffbc4f21146256576c9974101e8c17367c6',
    'usr/lib/icd2/libicd_network_nm.so': '04a7b789c4f408c8505b6546c03514e1f0cfa55c425731cdc9711b3b24861a11',
    'usr/lib/icd2/libicd_network_wlan.so': '056566587c4da80b31be588c319ed0b583262b105464d1b7968134892b9191cf',
    'usr/lib/icd2/libicd_network_wps.so': '0b2166598e02748afc3761f418a62ded82b7353020b8282ff623351f914450f1',
    'usr/lib/icd2/libicd_policy_add.so': 'ae4d6a98af681a1af640e172f853b83be6c85c9becc0f7a50a88336758594f06',
    'usr/lib/icd2/libicd_policy_always_online.so': 'a2edc98954d90bbbb0ad92fdc64bc944df96b5bacabff7655ad2c9034be6ff34',
    'usr/lib/icd2/libicd_policy_any.so': '0977d7b29a44df76054c0715fef44dcea46dcb89fa48136308c4942ca89e4c33',
    'usr/lib/icd2/libicd_policy_ask.so': 'e23197fba0dfdd90b3e9d1c7a97e6fdf426a628c46b7e36dd0cad95f047fb280',
    'usr/lib/icd2/libicd_policy_change.so': '17a7e54825adb4865da15965a6665bc4f503a9d55203adf641bd2554800d7b1c',
    'usr/lib/icd2/libicd_policy_merge.so': 'fb3db29b114d03d8c144a8fff147ed77f4b7e1e0c8c520a47e5c215d9b930827',
    'usr/lib/icd2/libicd_policy_nw_disconnect.so': 'a7ba4966f9f639a55c601bad42f6933821286900cc867b3acc2c01ab74b8fe64',
    'usr/lib/icd2/libicd_policy_one.so': '9fc82f5dd2f0e9f5c33c61f65db4766e07eefe34e81e383d244309345fac8d82',
    'usr/lib/icd2/libicd_policy_restart.so': '43040519252a775448c78aa3b53a8bba919c327bc55c66a9a7ca4d1f3af1d5a4',
    ICD: '9a8b6bd17072a5547210750f7e31b75d4a7c18ecf90247d86e05d4150c703fbf',
    WLAN: '64b110245013e1de3d1688dd505ab19b1c1d015485cb59d2b0b60939dbf3986c',
    PROVIDER: 'dc09f0483e7902dcd4eab4e74032f978d6596ed4276cac4ef9faa7a9262e0e37',
}


CELL_PROVIDER = 'usr/share/contextkit/providers/com.nokia.csd.CSNet.context'
CELL_CLIENT = 'lib/libcellular-qt.so.1'
# PR1.3 Blanco source, composited pixels on the black launcher and the
# same crop on the original lock wallpaper. Exclude the battery and clock.
CELL_ICONS = {
    'network4': (20, '43d51691339a48ba3699b8fc27413112446c2eeb27f74c222e5bab6c82eaf499',
                 'dbc945fb25805009708896783288ef312978187b2f5b9b951c5f23eb83278636',
                 '571a88402cd4207788a27c56024f0ac949833217687c36b7eac9efe642ba5be5'),
    'no-simcard': (26, '06979d939befedc42c7e609dab880edf9384b5afad454375ad2c610a9a17decb',
                   '95ebbac918233a654acf9a4bfda4a297de2f4af9d7fb6404a58db46e3780822e',
                   '753fa4c7ba7a4615360347e910503258b689d2575e73f9a39ea087c612eea035'),
}
CELLULAR = {
    'usr/lib/icd2/libicd_network_gprs.so': 'a28f28f54fe56342033b0f68a96832ffb26233d0239275165e0524f349b5c230',
    'etc/gconf/gconf.xml.defaults/system/osso/connectivity/network_type/GPRS/%gconf.xml':
        '9c206b1d158e0a426c3542f03d74029ac7f86c2c32b1ef4216aa5e5917c1223c',
    'etc/gconf/gconf.xml.defaults/schemas/system/osso/connectivity/network_type/GPRS/%gconf.xml':
        '542886eedfd11390aa9a30a343e36f922843954b8be1a4ce5bcdb735b05a4c5f',
    CELL_PROVIDER: '6b8e7587ef9b39a4100b2940d2f40e69579424586f3098467794ed8c697f40c5',
}


def select(retail, probe=None):
    for name in (PINS | CELLULAR if probe == 'cellular' else PINS):
        # The ELF closure resolves original SONAME links in /usr/lib.
        if name not in LIBRARIES:
            retail.include('/'+name, executable=name.startswith(('usr/sbin/', 'usr/lib/')))


def network_inputs(cellular):
    # The retail WLAN plugin can load without a WLAN daemon. Its board
    # driver and libnl closure do not belong to the two Upstart jobs.
    pins = PINS | CELLULAR if cellular else PINS
    return {k: v for k, v in pins.items() if k not in
            (WLAN, 'lib/libnl.so.1', 'lib/libnfnetlink.so.0', 'lib/libnetfilter_log.so.1')}


def select_networks(retail, *, cellular):
    for name in network_inputs(cellular):
        if name not in LIBRARIES:
            retail.include('/'+name, executable=name.startswith(('usr/sbin/', 'usr/lib/')))


def install_control(tree, obj):
    for name, (relative, digest) in CONTROL.items():
        path = obj/relative
        require(path.is_file(), 'need the pinned 7.3.9 build output '+relative+' alongside bundle/')
        data = path.read_bytes()
        require(sha(data) == digest, 'wrong offline nl80211 module '+name)
        moduleinfo.validate(name+'.ko', data, linux739.RELEASE)
        tree.file(name+'.ko', data, 0o600)


def policy(rules, probe='connectivity'):
    if probe == 'wlancond':
        ET.SubElement(rules, 'allow', own='com.nokia.wlancond')
    for name in SERVICES:
        ET.SubElement(rules, 'allow', own=name)
    # The observer addresses the unique owner. Do not open scan, connection
    # or first-boot MCE radio requests, even in the empty network namespace.
    ET.SubElement(rules, 'allow', send_type='method_call', send_path='/com/nokia/icd2',
                  send_interface='com.nokia.icd2', send_member='state_req')
    ET.SubElement(rules, 'deny', send_type='method_call', send_path='/com/nokia/mce/request',
                  send_member='req_radio_states_change')


def cellular_policy(rules):
    # Apply after the normal CSNet denial. The two Properties methods may
    # read only the fixed fields on the adapter. No SIM PIN or data requests.
    for service in ('SIM', 'CSNet', 'GPRS', 'ContextProvider'):
        ET.SubElement(rules, 'allow', own='com.nokia.csd.'+service)
    for target, interface, member in (
            ('SIM', 'com.nokia.csd.SIM', 'GetSIMStatus'),
            ('SIM', 'com.nokia.csd.SIM.Identity', 'GetHPLMN'),
            *((name, 'org.freedesktop.DBus.Properties', method)
              for name in ('CSNet', 'GPRS') for method in ('Get', 'GetAll'))):
        ET.SubElement(rules, 'allow', send_type='method_call', send_destination='com.nokia.csd.'+target,
                      send_path='/com/nokia/csd/'+target.lower(), send_interface=interface, send_member=member)


def _verify_cellular_icons(tree, meta):
    from retail_pixels import decode
    for name, (width, source, black, _) in CELL_ICONS.items():
        path = 'usr/share/themes/blanco/meegotouch/icons/icon-s-status-'+name+'.png'
        require(meta['sources'].get(path) == dict(source='/'+path, sha256=source), 'wrong cellular icon')
        rgba = decode(tree.resolve(path), source, width, 20, 4)
        rgb = bytes((rgba[i+c]*rgba[i+3]+127)//255 for i in range(0, len(rgba), 4) for c in range(3))
        require(sha(rgb) == black, 'wrong cellular status reference')


def check_cellular_icon(label, rgb):
    if label in ('zero', 'resumed'):  # Calculator hides the status bar.
        return
    require(label in ('home', 'unlocked', 'early', 'lock', 'cancel', 'locked_again') and
            len(rgb) == 480*854*3, 'unexpected cellular frame')
    icon = 'no-simcard' if label == 'locked_again' else 'network4'
    width, _, black, wallpaper = CELL_ICONS[icon]
    expected = wallpaper if label in ('lock', 'cancel', 'locked_again') else black
    at = 3*(480*5+39)
    tile = b''.join(rgb[at+y*1440:at+y*1440+3*width] for y in range(20))
    require(sha(tile) == expected, 'wrong original cellular status icon '+label)


def verify(tree, meta):
    enabled = meta.get('probe') in probe_groups.OFFLINE_ICD
    cellular = meta.get('probe') == 'cellular'
    mobile = (meta.get('hardware') or {}).get('wcn739') in ('mobile', 'daily')
    pins = PINS | CELLULAR if cellular or mobile else PINS
    control = meta.get('probe') == 'wlancond'
    init = tree.resolve('init')
    stage = (meta.get('hardware') or {}).get('wcn739')
    driver = stage in wcn739.DRIVERS
    station = stage == 'station'
    import upstart
    networks = upstart.bluetooth_jobs(meta) and not mobile
    local = stage == 'daily' and wcn739.resident(meta['hardware'])
    if networks:
        pins = network_inputs(meta['upstart'] in upstart.EARLY_CELL)
    services = enabled or station or mobile or networks
    observer = tree.resolve('bin/bus-check')
    require(all((name in tree.rows) == services for name in (ICD, PROVIDER)) and
            (BOARD in tree.rows) == enabled and
            (WLAN in tree.rows) == (enabled or driver or mobile) and ('bin/wlancond-check' in tree.rows) == control and
            (b'/bin/connectivity-board' in init) == enabled and (b'/usr/sbin/icd2' in init) == (enabled or networks or station or stage == 'daily') and
            (b'/usr/sbin/wlancond' in init) == (driver or stage == 'daily') and
            (b'wcn-owner' in observer) == driver and
            (b'state_req\0' in observer) == (enabled or networks or local),
            'wrong connectivity diagnostic contents')
    live = meta.get('upstart') in upstart.EARLY_CELL
    if live:
        require(sha(tree.resolve(CELL_PROVIDER)) == CELLULAR[CELL_PROVIDER] and
                all(k in observer for k in (b'Cellular.SignalBars', b'libcellular-qt.so.1',
                                             b'libcontextsubscriber.so.0')), 'wrong live cellular client')
    require(('bin/cellular' in tree.rows) == cellular and (CELL_PROVIDER in tree.rows) == (cellular or mobile or live) and
            (b'/bin/cellular' in init) == cellular, 'wrong cellular replay contents')
    if cellular:
        require(not {'resident', 'rom', 'modem_check', 'usb_network', 'wcn739'}.intersection(meta['hardware'])
                and not {'power_check', 'live_session', 'hot_time', 'module_trials', 'performance'}.intersection(meta),
                'cellular requires an isolated offline RAM image')
        _verify_cellular_icons(tree, meta)
        adapter = tree.rows['bin/cellular']
        client = 'b5c92e92f0430597062044f9020a1bd23971191041f1867a16d7c059b57c911b'
        require(adapter.mode == stat.S_IFREG | 0o755 and adapter.data[:6] == b'\x7fELF\x01\x01'
                and adapter.data[18:20] == b'\x28\0'
                and all(name in adapter.data for name in (b'libcellular-qt.so.1', b'libcontextsubscriber.so.0',
                        b'libcontextprovider.so.0', b'GetSIMStatus', b'Cellular.SignalBars', b'CELL before '))
                and meta['sources'].get(CELL_CLIENT) == dict(source='/usr/lib/libcellular-qt.so.1.0.0', sha256=client)
                and sha(tree.resolve(CELL_CLIENT)) == client
                and not any(k.startswith(('usr/lib/csd/', 'usr/share/dbus-1/system-services/com.nokia.csd'))
                            or k in ('usr/sbin/csd', 'usr/bin/csd', 'usr/sbin/cmt-reset') for k in tree.rows),
                'wrong offline cellular adapter or client')
    for name, (_, digest) in CONTROL.items():
        item = tree.rows.get(name+'.ko')
        require((item is not None) == control and
                (not control or (item.mode == stat.S_IFREG | 0o600 and sha(item.data) == digest)) and
                (('/'+name+'.ko').encode() in init) == (control or (networks or local) and name == 'rfkill'), 'wrong nl80211 module '+name)
    files = {k for k, entry in tree.rows.items() if not stat.S_ISDIR(entry.mode)
             and (k.startswith('usr/lib/icd2/') or '/osso/connectivity/' in k)}
    expected = {k for k in pins if services and k.startswith(('usr/lib/icd2/', 'etc/gconf/'))}
    if mobile or (meta.get('hardware') or {}).get('wcn_settings'):
        import wcn_settings
        expected |= wcn_settings.GCONF_FILES
    require(files == expected, 'unexpected connectivity plugins or configuration')
    if control:
        checker = tree.rows['bin/wlancond-check']
        require(checker.mode == stat.S_IFREG | 0o755 and checker.data[:6] == b'\x7fELF\x02\x01'
                and b'/usr/sbin/wlancond' in checker.data, 'wrong offline wlancond observer')
    if driver:
        require(not enabled and meta['kernel_release'] == linux739.RELEASE and (
                meta['mode'] in ('ui-check', 'standalone', 'panel') if wcn739.resident(meta['hardware'])
                else meta['mode'] == 'panel')
                and not set(tree.rows).intersection(('bin/wpa_supplicant', 'etc/wpa.conf', 'bin/netbox',
                                                     'usr/sbin/eapd')) and ('sbin/udhcpc' in tree.rows) == station
                and all(s in init for s in (b'/var/run/wlancond.pid', b'WCN_DAEMON started=1',
                                            b'wcn-owner', b'WCN_DAEMON failed=1'))
                and b'com.nokia.wlancond' in observer, 'wrong physical listener policy')
    if not services and not driver:
        return
    inputs = (WLAN, 'lib/libnl.so.1', 'lib/libnfnetlink.so.0', 'lib/libnetfilter_log.so.1') if driver and not station else pins
    for name in inputs:
        item = tree.rows.get(name)
        source = dict(source=LIBRARIES.get(name, '/'+name), sha256=pins[name])
        executable = not name.startswith(('etc/', 'usr/share/'))
        require(item and item.mode == stat.S_IFREG | (0o755 if executable else 0o644)
                and meta['sources'].get(name) == source and sha(item.data) == pins[name],
                'changed connectivity input '+name)
    if mobile:
        client = tree.resolve('bin/mobile')
        from core.pr13.upstart import WLAN_JOB
        if WLAN_JOB in tree.rows:
            require(b'com.nokia.icd2' in client and not any(token in client for token in (
                b'libconic.so.0', b'con_ic_connection_connect_by_id', b'scan_req\0', b'disconnect_req\0',
                b'req_radio_states_change', b'/usr/sbin/icd2', b'/usr/bin/conndlgs')), 'active daily IAP client')
        else:
            require(b'libconic.so.0' in client and
                    (b'com.nokia.wlancond' if stage == 'daily' else b'/usr/sbin/icd2') in client,
                    'wrong diagnostic client')
        require(client[:6] == b'\x7fELF\x01\x01' and all(token in client for token in
                (b'com.nokia.csd.GPRS.Context', b'conn_settings_set_string'))
                and all(tree.target('etc/gprs/icd-gprs-'+action+'.sh') == 'bin/mobile' for action in ('up', 'down')),
                'wrong mobile adapter')
    if networks:
        require(not enabled and not driver and not mobile and
                not set(tree.rows).intersection((WLAN, 'sbin/udhcpc', 'usr/sbin/eapd', 'bin/wpa_supplicant',
                                                  'usr/share/dbus-1/services/com.nokia.icd2.context.service')) and
                all(k.encode() in observer for k in (*SERVICES, 'Internet.NetworkState', 'org.bluez.Manager')),
                'wrong network group activation or observer')
        return
    if driver or mobile:
        return
    require(meta['kernel_release'] == linux739.RELEASE and meta['mode'] == 'ui-check' and
            meta['hardware']['wifi'] is False and not set(tree.rows).intersection((
                'usr/share/dbus-1/services/com.nokia.icd2.context.service', 'usr/bin/wl1271-cal',
                'sbin/udhcpc', 'etc/udhcpc/libicd_network_ipv4.script', 'usr/sbin/eapd',
                'usr/share/contextkit/providers/fajita.context', 'etc/wpa.conf', 'bin/wpa_supplicant')),
            'connectivity requires a radio-free RAM diagnostic')
    require(all(token.encode() in observer for token in (*SERVICES, 'Internet.NetworkState', 'nl80211',
                                                        'com.nokia.wlancond', 'libcontextsubscriber.so.0')),
            'missing offline connectivity observer')
    board = tree.resolve(BOARD)
    require(tree.rows[BOARD].mode == stat.S_IFREG | 0o755 and board[:6] == b'\x7fELF\x02\x01'
            and (b'/bin/wlancond-check' in board) == control
            and all(marker in board for marker in (b'rmtfs-region@f5b00000', b'qcom,use-guard-pages',
                                                   b'wifi@18800000', b'BOARD mss=disabled',
                                                   b'/usr/sbin/wlancond', b'--version')),
            'missing offline 6T board check')


def check_runtime(text, probe='connectivity'):
    # All observations must refer to the same supervised child. Compare
    # complete records in order, including unexpected exits and extra rows.
    process = re.findall(r'^OWNER Connectivity pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
    require(len(process) == 1 and int(process[0]) > 1, 'missing connectivity process')
    pid = process[0]
    board = 'BOARD mss=disabled ipa=disabled wcn=disabled rmtfs=guarded drivers=0 net=lo'
    control = probe == 'wlancond'

    def sample(stage):
        return [f'[OK] PR1.3 ICD {stage} rc=0', f'ICD_NETLINK nlctrl=1 nl80211={int(control)}',
                *(f'ICD_BUS {name} pid={pid} other=0' for name in SERVICES),
                f'ICD {stage} active=0 wlancond=0 context=disconnected']

    expected = ['[OK] PR1.3 board before rc=0', 'ICD_VERSION wlancond=4.0.105+0m8', board]
    cellular = probe == 'cellular'
    network = NETWORK
    if cellular:
        owners = re.findall(r'^OWNER Cellular pid=([1-9]\d*) uid=1000 gid=1000$', text, re.M)
        require(len(owners) == 1 and int(owners[0]) > 1 and owners[0] != pid, 'missing cellular process')
        cell = owners[0]
        error = re.search(r'^CELL failed step=(\d{1,2}) code=(\d{1,3})$', text, re.M)
        if error:
            raise ValueError('cellular observer failed at step '+error[1]+' with code '+error[2])
        network = (*NETWORK, 'gprs')
        expected.extend(['[OK] PR1.3 cellular ready rc=0', f'CELL ready pid={cell} system=4 session=0',
                         '[OK] PR1.3 cellular before rc=0',
                         f'CELL GPRS GetAll pid={pid}',
                         f'CELL before pid={cell} states=19 sim=1/4/5/0 owner_change=1 stale=0 home=4 packet=0'])
    if control:
        expected.extend(['module /rfkill.ko loaded', 'module /cfg80211.ko loaded',
                         '[OK] PR1.3 wlancond rc=0', 'ICD_WLAN foreground=1 exit=1 blocked=no-interface'])
        board = board.replace('drivers=0', 'nl80211=1 phy=0')
    expected.extend([*sample('before'), f'ICD_NAMESPACE pid={pid} isolated=1'])
    modules = [('Connectivity', 'libconnsettings.so.0')]
    for group, names in [('network', network), ('policy', POLICIES)]:
        modules.extend((f'Icd_{group}_{n}', f'libicd_{group}_{n}.so') for n in names)
    for role, module in modules:
        expected.extend((f'PROCESS {role} /{ICD} pid={pid} QtGui=0 {module}=1 emulation=0',
                         f'OWNER {role} pid={pid} uid=1000 gid=1000'))
    if cellular:
        expected.extend([f'CELL_NAMESPACE pid={cell} isolated=1',
                         f'PROCESS Cellular /bin/cellular pid={cell} QtGui=0 libcontextprovider.so.0=1 emulation=0',
                         f'OWNER Cellular pid={cell} uid=1000 gid=1000',
                         '[OK] PR1.3 cellular after rc=0',
                         f'CELL after pid={cell} states=3 home=4 loss=0 absent=0 packet=0'])
    expected.extend([*sample('after'), '[OK] PR1.3 board after rc=0', board])
    prefixes = ('BOARD ', 'ICD ', 'ICD_', 'EXIT icd2=', 'OWNER Connectivity ', 'OWNER Icd_',
                'PROCESS Connectivity ', 'PROCESS Icd_', '[OK] PR1.3 board ', '[OK] PR1.3 ICD ',
                '[FAIL] PR1.3 board ', '[FAIL] PR1.3 ICD ', 'module /rfkill.', 'module /cfg80211.',
                '[OK] PR1.3 wlancond ', '[FAIL] PR1.3 wlancond ', 'CELL ', 'CELL_NAMESPACE ',
                'OWNER Cellular ', 'PROCESS Cellular ', 'EXIT cellular=',
                '[OK] PR1.3 cellular ', '[FAIL] PR1.3 cellular ')
    require([line for line in text.splitlines() if line.startswith(prefixes)] == expected,
            'unexpected or out-of-order connectivity evidence')
    require(0 < text.find('\nICD before ') < text.find('\nUI_TEST image=0 label=home ')
            < text.find('\nUI_TEST image=5 label=zero ') < text.find('\nICD_NAMESPACE ')
            < text.find('\nICD after ') < text.find('\n[OK] PR1.3 board after ')
            < text.find(f'\nWM probe={probe} '), 'missing connectivity samples across screen lock')
    result = dict(offline=True, active=0, context='disconnected', network_modules=len(network),
                  policy_modules=len(POLICIES), samples=2, nl80211=control,
                  wlancond='no-interface' if control else 'version-only')
    if cellular:
        require(text.index('\n[OK] PR1.3 board after ') < text.find('\nUI_TEST image=6 label=locked_again ')
                < text.index('\nWM probe=cellular '), 'missing lock after synthetic card removal')
        result['cellular'] = dict(synthetic=True, checkpoints=22, owner_changes=1, packet_data=False,
                                  icd_gprs_query=True)
    return result
