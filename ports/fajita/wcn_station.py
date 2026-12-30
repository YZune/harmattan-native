"""PR1.3 Wi-Fi services shared by paired RAM and resident desktops."""
import re
import stat
from xml.etree import ElementTree as ET

import connectivity
from image import require, sha

RADIOS = 'etc/mce/mce-radio-states.ini'
ORIGINAL = RADIOS+'.original'
MODULE = 'usr/lib/mce/modules/libradiostates.so'
HOOK = 'etc/udhcpc/libicd_network_ipv4.script'
CLIENT = 'bin/wcn-connect'
SYSTEM = (*connectivity.SERVICES, 'com.nokia.eap', 'com.nokia.wlancond')
PINS = {
    'etc/mce/mce-radio-states.ini': ('/etc/mce/mce-radio-states.ini',
        '651e4d8817673866532c45bdf3ed8128af6ae6d06a2aa0efeed92717cb890ec7'),
    'lib/libconic.so.0': ('/usr/lib/libconic.so.0.0.0',
        '9c2033a7a7b947b37add6d10847ba6c84cd0c00c69946528ff33e0394107fcdd'),
    'sbin/udhcpc': ('/sbin/udhcpc',
        'ad0cb028de5abb3150c2fcbfb5b9e9316705daf0904a84e27d5e1dfa267797a0'),
    'usr/bin/dbus-send': ('/usr/bin/dbus-send',
        'd91a2cff6c0561cbd6051172276bc11f6e554061b7d4b3bd2112add54cb5a8f1'),
    'usr/bin/eapd.real': ('/usr/bin/eapd.real',
        '0e88e869b2a1f23c2911fd03fb8134dcc78acba16b7170079b39a6260cc11a3b'),
    'usr/lib/mce/modules/libradiostates.so': ('/usr/lib/mce/modules/libradiostates.so',
        'e45a266213fdb0824f42c3dd4b17f9f8ebc2f6ae5fbc74b90f227118c40438d0'),
}


MCE_SUBSCRIBER = 'usr/lib/contextkit/subscriber-plugins/mce-1.so'
MCE_ORIGINAL = 'lib/mce-1.so'
MCE_CONTEXT = {
    'usr/share/contextkit/providers/mce.context':
        '5a3dee3dc583fc814899400daac3b8779b636a84ff8c5309adb3f465e8e323f2',
    MCE_SUBSCRIBER:
        'e286c8c833bb8c6d2f46e2e4290cabc70202a3f9fadee6666fbdd1374f47f395',
}

WEB_PLUGINS = {
    'usr/lib/qt4/plugins/bearer/libqicdbearer.so':
        '3138af0dad3d1e57d26b2f9670c0826f9ce9fe02fad60234687d5283e884ceea',
}
DNS = 'lib/libnss_dns.so.2'
DNS_SOURCE = '/lib/libnss_dns-2.10.1.so'
DNS_DIGEST = '027cebc1722b383415caae41ddb19bcdbed68a1477851071fc5f339d01ce9069'


MOBILE = (RADIOS, MODULE, 'lib/libconic.so.0')


def select_mce(retail):
    for name in MCE_CONTEXT:
        module = name == MCE_SUBSCRIBER
        retail.include('/'+name, MCE_ORIGINAL if module else name, executable=module)


def select_mobile(retail, *, daily=False, bluetooth=False):
    import wcn_settings
    connectivity.select(retail, 'cellular')
    select_mce(retail)
    for name in (PINS if daily else MOBILE):
        retail.include(PINS[name][0], ORIGINAL if name == RADIOS and bluetooth else name, executable=name != RADIOS)
    retail.include(DNS_SOURCE, DNS, executable=True)
    for name in (*WEB_PLUGINS, wcn_settings.GPRS_IAP):
        retail.include('/'+name, executable=True)
    if daily and bluetooth:
        for name in wcn_settings.BLUETOOTH:
            retail.include('/'+name, executable=name.endswith('.so'))


def select(retail, *, web=False, settings=False):
    connectivity.select(retail)
    if settings:
        select_mce(retail)
    if web:
        retail.include(DNS_SOURCE, DNS, executable=True)
        for name in WEB_PLUGINS:
            retail.include('/'+name, executable=True)
    for name, (source, _) in PINS.items():
        retail.include(source, ORIGINAL if name == RADIOS else name, executable=name != RADIOS)


def select_offline_radios(retail):
    for name in (MODULE, RADIOS):
        retail.include(PINS[name][0], ORIGINAL if name == RADIOS else name, executable=name == MODULE)


def modem_radios(data):
    require(sha(data) == PINS[RADIOS][1] and data.count(b'RadioState=true') == 3 and
            all(key+b'RadioState=true' in data for key in (b'Master', b'Cellular', b'WLAN')),
            'wrong PR1.3 radio defaults')
    return data.replace(b'WLANRadioState=true', b'WLANRadioState=false')


def independent_radios(tree, meta):
    # Retained images predate the per-device requests and RAM state seed.
    if (meta.get('hardware') or {}).get('wcn739') != 'daily':
        return False
    init = tree.resolve('init')
    return b'/run/wlan-request' in init or b'/var/lib/mce/radio_states.online' in init


def legacy_daily_radios(data):
    modem_radios(data)  # checks the locked source and cellular/WLAN defaults
    return data.replace(b'BluetoothRadioState=false', b'BluetoothRadioState=true')


def bluetooth_radios(data):
    return modem_radios(data).replace(b'BluetoothRadioState=false', b'BluetoothRadioState=true')


def offline_radios(data):
    require(sha(data) == PINS[RADIOS][1], 'wrong MCE defaults')
    disabled = data.replace(b'=true', b'=false')
    require(disabled.count(b'RadioState=false') == 6, 'incomplete offline MCE radio settings')
    return disabled


def ram_radios(data):
    # Leave flight mode off without enabling any individual radio. Only the
    # replay exercises the original flight confirmation and SIM banner.
    return offline_radios(data).replace(b'MasterRadioState=false', b'MasterRadioState=true')


def radio_config(data, *, resident=False):
    require(sha(data) == PINS[RADIOS][1] and data.count(b'CellularRadioState=true') == 1,
            'changed original MCE defaults')
    if resident:
        require(data.count(b'WLANRadioState=true') == 1, 'wrong PR1.3 WLAN default')
        data = data.replace(b'WLANRadioState=true', b'WLANRadioState=false')
    return data.replace(b'CellularRadioState=true', b'CellularRadioState=false')


def install(tree, *, web=False, resident=False):
    if web:
        # The trusted bundle arrives in the separately checked hardware pack.
        tree.directory('etc/ssl/certs')
    tree.file(RADIOS, radio_config(tree.resolve(ORIGINAL), resident=resident))


def policy(rules):
    for name in SYSTEM:
        ET.SubElement(rules, 'allow', own=name)
        ET.SubElement(rules, 'allow', send_destination=name)
    ET.SubElement(rules, 'deny', send_type='method_call', send_path='/com/nokia/mce/request',
                  send_member='req_radio_states_change')


def verify(tree, meta, enabled, *, dbus_send=False, offline=False):
    import upstart
    info = meta.get('hardware') or {}
    mobile = info.get('wcn739') in ('mobile', 'daily')
    daily = info.get('wcn739') == 'daily'
    combined = upstart.daily_desktop(meta)
    local = combined and info.get('resident') is True
    current = combined and independent_radios(tree, meta)
    if combined:
        defaults = ram_radios if local or current else legacy_daily_radios
        require(tree.resolve(RADIOS) == defaults(tree.resolve(ORIGINAL)), 'wrong daily radio defaults')
        init = tree.resolve('init')
        require(all((b'/var/lib/mce/radio_states.'+suffix in init) == (current and not local)
                    for suffix in (b'online', b'offline')) and
                (b'/run/wlan-request' in init) == (current and local), 'wrong daily MCE boot request')
    for name, (source, digest) in PINS.items():
        selected = (enabled or daily or (mobile and name in MOBILE) or (dbus_send and name == 'usr/bin/dbus-send')
                    or (offline and name in (RADIOS, MODULE)))
        key = ORIGINAL if name == RADIOS and (not mobile or combined) else name
        require((key in tree.rows) == selected, 'wrong station component '+name)
        if selected:
            executable = name != RADIOS
            require(meta['sources'].get(key) == dict(source=source, sha256=digest) and
                    tree.rows[key].mode == stat.S_IFREG | (0o755 if executable else 0o644) and
                    sha(tree.resolve(key)) == digest, 'changed PR1.3 station input '+name)
    resident = enabled and info.get('resident') is True
    require((CLIENT in tree.rows) == (enabled and not resident) and (HOOK in tree.rows) == (enabled or daily) and (RADIOS in tree.rows) == (enabled or mobile or offline),
            'wrong WLAN radio or lease setup')
    if offline:
        defaults = (bluetooth_radios if meta.get('upstart') == upstart.BLUETOOTH_MODE else
                    modem_radios if meta.get('upstart') in upstart.MODEM_MODES else
                    ram_radios if upstart.offline_desktop(meta) else offline_radios)
        require(not (enabled or mobile or daily) and tree.resolve(RADIOS) == defaults(tree.resolve(ORIGINAL)),
                'unexpected MCE radio state')
    settings = info.get('wcn_settings', False)
    context = settings or mobile
    for name, digest in MCE_CONTEXT.items():
        module = name == MCE_SUBSCRIBER
        path = MCE_ORIGINAL if module else name
        require((path in tree.rows) == context and (not context or
                (meta['sources'].get(path) == dict(source='/'+name, sha256=digest) and
                 tree.rows[path].mode == stat.S_IFREG | (0o755 if module else 0o644) and
                 sha(tree.resolve(path)) == digest)), 'wrong PR1.3 MCE subscriber '+path)
    require((MCE_SUBSCRIBER in tree.rows) == context, 'unexpected MCE radio adapter')
    if mobile:
        mode = tree.resolve('usr/lib/libfajita-mode-input.so')
        from core.pr13.upstart import WLAN_JOB
        if local and current:
            require(b'/run/wcn-contact' in mode and b'/run/wcn-local' in mode and
                    b'/run/host-power-once' not in mode, 'wrong local MCE input')
        else:
            permit = b'/run/host-power-once' if WLAN_JOB in tree.rows else b'/run/mobile-online'
            require(permit in mode, 'missing paired MCE permit')
        require(all(key in mode for key in (b'req_radio_states_change', b'wcn_radio_init')),
                'missing cellular MCE mask check')
    if enabled:
        mode = tree.resolve('usr/lib/libfajita-mode-input.so')
        require(all((key in mode) == settings for key in (b'dbus_connection_add_filter', b'wcn_radio_init',
                                                          b'req_radio_states_change', b'/run/wcn-user')),
                'wrong MCE master/WLAN filter')
    if settings:
        require(b'/var/run/boot-desktop-visible' in tree.resolve('bin/xbridge') and
                b'/run/wcn-user' in tree.resolve('init') and b'/usr/bin/conndlgs' in tree.resolve('init'),
                'missing original connection dialog startup')
    if context:
        require(b"/var/lib/mce" in tree.resolve("init"), "missing MCE radio state directory")
        adapter = tree.resolve(MCE_SUBSCRIBER)
        require(tree.rows[MCE_SUBSCRIBER].mode == stat.S_IFREG | 0o755 and adapter[:6] == b'\x7fELF\x01\x01' and
                all(s in adapter for s in (b'mce-1.so\0', b'onWlanEnabledKeyChangedEj',
                                           b'onInternetEnabledKeyChangedEj', b'onOfflineModeChangedEj')) and
                b'pluginFactory' in tree.resolve(MCE_ORIGINAL), 'missing MCE radio callbacks')
    web = bool(info.get('wcn_web'))
    interactive = bool(info.get('wcn_interactive'))
    require(('bin/wcn-web' in tree.rows) == web and (DNS in tree.rows) == (web or interactive or resident or mobile),
            'wrong public transport')
    if interactive:
        init = tree.resolve('init')
        require(not web and info.get('wcn_target_check') and b'WCN_WEB ' not in init and
                all(k in init for k in (b'WCN_DESK ready=1', b'WCN_DESK touch=1', b'WCN_DESK target=1 band=',
                                         b'/run/wcn-connected')) and
                (b'/run/wcn-connected' in tree.resolve('bin/screen-service')) != bool(info.get('wcn_settings_check')), 'wrong interactive WLAN desktop')
    qt_check = web and b'/bin/wcn-qt' in tree.resolve('init')
    require(('bin/wcn-qt' in tree.rows) == qt_check, 'unexpected Qt TLS diagnostic')
    if qt_check:
        client = tree.resolve('bin/wcn-qt')
        require(tree.rows['bin/wcn-qt'].mode == stat.S_IFREG | 0o755 and client[:6] == b'\x7fELF\x01\x01'
                and all(symbol in client for symbol in (b'libQtNetwork.so.4', b'defaultCaCertificates',
                                                         b'setPeerVerifyMode', b'waitForEncrypted', b'sslErrors',
                                                         b'www.apple.com', b'example.com'))
                and b'ignoreSslErrors' not in client, 'wrong PR1.3 TLS diagnostic')
    # The first diagnostic image predated the native Qt bearer plugin.
    browser = mobile or resident or interactive or (web and b'libqicdbearer.so' in tree.resolve('init'))
    for path, digest in WEB_PLUGINS.items():
        require((path in tree.rows) == browser and (not browser or
                (meta['sources'].get(path) == dict(source='/'+path, sha256=digest)
                 and tree.rows[path].mode == stat.S_IFREG | 0o755 and sha(tree.resolve(path)) == digest)),
                'wrong original browser component '+path)
    if browser:
        require('etc/ssl/certs' in tree.rows and b'/etc/ssl/certs/ca-certificates.crt' in tree.resolve('init'),
                'missing browser CA bundle binding')
    if web:
        probe = tree.resolve('bin/wcn-web')
        require(tree.rows['bin/wcn-web'].mode == stat.S_IFREG | 0o755 and probe[:6] == b'\x7fELF\x02\x01'
                and all(item in probe for item in (b'libcurl.so.4', b'/xl/lib/ca-certificates.crt',
                                                    b'https://www.apple.com/library/test/success.html',
                                                    b'https://example.com/', b'curl_easy_perform', b'bind\0', b'ioctl\0')),
                'wrong HTTPS client')
        require(b'WCN_WEB ' in tree.resolve('init'), 'missing web diagnostic')
    if web or interactive or resident or mobile:
        require((enabled or mobile) and meta['sources'].get(DNS) == dict(source=DNS_SOURCE, sha256=DNS_DIGEST)
                and sha(tree.resolve(DNS)) == DNS_DIGEST and
                tree.resolve('etc/nsswitch.conf') == b'passwd: files\ngroup: files\nhosts: files dns\n'
                and (resident or mobile or b'req_display_blanking_pause' in tree.resolve('bin/screen-service')), 'wrong DNS or screen policy')
    if resident:
        init = tree.resolve('init')
        require(not (web or interactive or info.get('wcn_target_check')) and settings and
                b'W739IAP1' not in init and b'/bin/wcn-connect' not in init and
                b'/run/wcn-contact' in mode and b'/run/wcn-local' in mode and
                b'/run/wcn-contact' in tree.resolve('bin/xbridge') and
                not any(k in tree.rows for k in ('bin/wpa_supplicant', 'etc/wpa.conf', 'bin/netbox')),
                'wrong on-device PR1.3 WLAN input')
    elif enabled:
        client = tree.resolve(CLIENT)
        target = (meta.get('hardware') or {}).get('wcn_target_check', False)
        require((b'WCN_STA target=' in tree.resolve('init')) == target and
                all((token in client) == target for token in (b'nl_send_simple', b'genl_ctrl_resolve')),
                'wrong on-device nl80211 check')
        require(tree.rows[CLIENT].mode == stat.S_IFREG | 0o755 and client[:6] == b'\x7fELF\x01\x01'
                and all(token in client for token in (b'con_ic_connection_connect_by_id', b'conn_settings_set_byte_array',
                                                       b'WLAN_INFRA', b'EAP_wpa_preshared_passphrase'))
                and not any(k in tree.rows for k in ('bin/wpa_supplicant', 'etc/wpa.conf', 'bin/netbox')),
                'wrong PR1.3 station client')
    if enabled or daily:
        require((daily or tree.resolve(RADIOS) == radio_config(tree.resolve(ORIGINAL), resident=resident)) and
                tree.rows[HOOK].mode == stat.S_IFREG | 0o755 and
                all(k in tree.resolve(HOOK) for k in (b'/bin/busybox', b'/usr/bin/dbus-send',
                                                      b'/var/run/dhcp-params.conf')),
                'wrong radio defaults or lease adapter')


class StationInput:
    """One fixed-length frame, sent only to the paired, live PR1.3 clients."""
    def __init__(self, ssid, phrase):
        require(1 <= len(ssid) <= 32 and 8 <= len(phrase) <= 63 and
                all(32 <= b <= 126 for field in (ssid, phrase) for b in field),
                'expected a printable WLAN name and passphrase')
        self.frame = bytearray(106)
        self.frame[:8] = b'W739IAP1'
        self.frame[8:10] = bytes([len(ssid), len(phrase)])
        self.frame[10:10+len(ssid)] = ssid
        self.frame[42:42+len(phrase)] = phrase
        self.sent = 0
        self.closed = False

    def close(self):
        self.closed = True
        self.frame[:] = bytes(len(self.frame))

    def pending(self, record):
        if self.closed:
            return False
        previous = 0
        for event in (b'WCN739 stage=station', b'PACK result=0', b'MODEM awaiting=host', b'WLAN permit=1',
                      b'MODEM requested=host', b'WLAN inserted=7', b'WCN_DAEMON owner=1', b'WCN_DAEMON owner=2',
                      b'WCN_STA services=1', b'EXIT wcn-services=0', b'WCN_STA owners=1', b'WCN_STA input=1'):
            marker = b'\n'+event+b'\n'
            if record.count(marker) != 1 or (current := record.find(marker)) <= previous:
                return False
            previous = current
        # Recheck the accumulated report before every fragment, including
        # partial USB writes. The device also checks faults independently.
        return not re.search(
            rb'^(?:Early return:|CONTACT |GPU (?:fallback |display_error=)|WLAN (?:permit=0|armed=)|'
            rb'RADIO_LOG (?:lost=|event=(?:kernel|memory|remote|gpu|firmware|ath_error) )|'
            rb'DRIVER .*?\b(?:reset|auth|timeouts|fatal|crashes|load_errors|errno)=[^0]|'
            rb'MODEM (?:failed=|host_check=0|confirm=)|WCN_DAEMON failed=|WCN_STA (?:client|rejected)=|'
            rb'END |VIEWER_EXIT=|EXIT (?:hardware|bridge|wlancond|wcn-(?:icd|eap|client))=)', record, re.M)

    def write(self, fd):
        import os
        require(not self.closed, 'station input closed')
        n = os.write(fd, memoryview(self.frame)[self.sent:])
        require(n > 0, 'station input transfer stopped')
        self.sent += n
        if self.sent == len(self.frame):
            self.close()


def prompt():
    """No values in arguments, environment, build inputs or persistent profiles."""
    import getpass
    import os
    import warnings

    require(os.isatty(0), 'use a private terminal for the paired station')
    with warnings.catch_warnings():
        warnings.simplefilter('error', getpass.GetPassWarning)
        return StationInput(getpass.getpass('WLAN name (hidden) ').encode(),
                            getpass.getpass('WLAN passphrase (hidden) ').encode())


def web_results(text, seconds):
    """Transport success is independent of what the PR1.3 browser painted."""
    import wcn739

    require(seconds in wcn739.WEB_SECONDS and
            text.count('\nWCN_WEB ready=1\n') == 1 and
            text.index('\nWCN739 stage=station\n') < text.index('\nWCN_WEB ready=1\n') <
            text.index('\nPACK result=0\n'), 'unexpected public probe')
    rows = re.findall(r'^WCN_WEB https=(\d+) site=([12]) rc=(\d{1,3}) ms=(\d{1,5})$', text, re.M)
    count = 2 + (seconds - 240)//120
    require(len(rows) == count == text.count('\nWCN_WEB https=') and
            all(int(ix) == n and int(site) == 2-n % 2 and int(rc) <= 255 and 0 <= int(ms) <= 21000
                for n, (ix, site, rc, ms) in enumerate(rows, 1)), 'incomplete public HTTPS series')
    owners = re.findall(r'^WCN_WEB owners=(\d+)$', text, re.M)
    require(len(owners) == text.count('\nWCN_WEB owners=') and
            list(map(int, owners)) == list(range(1, 1+(seconds - 240)//300)) and
            re.findall(r'^EXIT web-owners=(.*)$', text, re.M) == ['0'] * len(owners),
            'missing live PR1.3 service owners')
    targets = re.findall(r'^WCN_WEB target=1 band=([25])$', text, re.M)
    require(len(targets) == (seconds - 240)//120 == text.count('\nWCN_WEB target='),
            'incomplete ongoing target verification')
    codes = [int(rc) for _, _, rc, _ in rows]
    successes = codes.count(0)
    # The fixed client returns 15 only *after* authenticated HTTP 200. Do
    # not count such a result as a verified document or discard a timeout.
    by_site = {}
    for i, name in enumerate(('www.apple.com', 'example.com')):
        series = codes[i::2]
        by_site[name] = dict(requests=len(series), verified=series.count(0),
                             unexpected_body=series.count(15), timeouts=series.count(32+28))
    return dict(https_requests=count, https_verified=successes, https_by_site=by_site,
                https_results=codes,
                https_ms=[int(ms) for _, _, _, ms in rows],
                internet_verified=bool(successes), internet_continuous=successes == count,
                extra_owner_checks=len(owners), extra_bands_ghz=['5' if t == '5' else '2.4' for t in targets])


def interactive_results(text, *, settings=False):
    """Contacts are allowed only after both connection witnesses."""
    rows = re.findall(r'^WCN_DESK (.*)$', text, re.M)
    targets = re.findall(r'^WCN_DESK target=1 band=([25])$', text, re.M)
    before, marker, after = text.partition('\nWCN_DESK touch=1\n')
    startup = ['ready=1']
    if settings:
        startup.append('dialogs=1')
        require('WCN_STA owners=1\n' in before and '\nWCN_DESK dialogs=1\nWCN_STA input=1\n' in before and
                before.index('\nWCN_STA owners=1\n') < before.index('\nWCN_DESK dialogs=1\n'),
                'original connection dialog did not finish startup')
    require(marker and rows == [*startup, 'touch=1', *('target=1 band='+band for band in targets)] and
            '\nWCN739 stage=station\nWCN_DESK ready=1\n' in before and
            before.index('\nWCN_DESK ready=1\n') < before.index('\nPACK result=0\n') and
            before.index('\nWCN_STA connected=1\n') < before.index('\nWCN_STA target=1 band=') and
            '\nWCN_LINK state=lease ms=' in before and '\nCONTACT ' not in before and
            '\nWCN_LINK state=lease ms=' in '\n'+after and
            (not targets or text.index('\nWCN_STA target=2 band=') < text.index('\nWCN_DESK target=')),
            'unexpected WLAN touch authorization or identity check')
    return dict(interactive=True, extra_bands_ghz=['5' if t == '5' else '2.4' for t in targets])


def _receipts(data, times):
    def receipts(pattern):
        for match in re.finditer(pattern, data, re.M):
            yield next(ms for ms, size in times if size >= match.end()), match
    return receipts


def _check_refresh(receipts, lease):
    refreshes = list(receipts(rb'^REFRESH phase=(first|settled) updates=\d+ content=[01]\n'))
    permits = list(receipts(rb'^WLAN permit=1\n'))
    require([m[1] for _, m in refreshes] == [b'first', b'settled'] and len(permits) == 1
            and refreshes[0][0] < refreshes[1][0] <= permits[0][0] < lease
            and refreshes[1][1].end() <= permits[0][1].start(), 'missing pre-power display refresh')


def interactive_timeline(data, times, leases, connected):
    receipts = _receipts(data, times)
    _check_refresh(receipts, leases[0])
    targets = list(receipts(rb'^WCN_STA target=1 band=[25]\n'))
    touch = list(receipts(rb'^WCN_DESK touch=1\n'))
    require(len(targets) == len(touch) == 1 and
            0 <= touch[0][0] - max(targets[0][0], leases[0]) <= 5000 and touch[0][0] < leases[-1],
            'missing live WLAN touch authorization')
    repeats = list(receipts(rb'^WCN_DESK target=1 band=[25]\n'))
    require(leases[-1] < connected + 120000*(len(repeats)+1) + 7000 and
            all(abs(when - connected - 120000*i) <= 7000 for i, (when, _) in enumerate(repeats, 1)),
            'missing ongoing interactive network identity checks')


def web_timeline(data, times, seconds, lease, connected):
    """A final report alone must never qualify for a sustained Internet test."""
    receipts = _receipts(data, times)
    _check_refresh(receipts, lease)
    responses = list(receipts(rb'^WCN_WEB https=(\d+) site=[12] rc=\d+ ms=(\d+)\n'))
    schedule = [0, 24000, *range(120000, (seconds-240)*1000+1, 120000)]
    require(len(responses) == len(schedule) and
            all(lease <= when and abs(when - lease - int(m[2]) - due) <= 5000
                for (when, m), due in zip(responses, schedule)),
            'missing real-time HTTPS receipts')
    for pattern, start, period in ((rb'^WCN_WEB target=1 band=[25]\n', connected, 120000),
                                   (rb'^WCN_WEB owners=\d+\n', lease, 300000)):
        events = list(receipts(pattern))
        require(len(events) == (seconds-240)*1000//period and
                all(abs(when - start - i*period) <= 7000 for i, (when, _) in enumerate(events, 1)),
                'incomplete live station checks')
    if b'\nWCN_WEB qt=' in data:
        qt = list(receipts(rb'^WCN_WEB qt=([012]) rc=\d+ ms=(\d+)\n'))
        require([m[1] for _, m in qt] == [b'0', b'1', b'2'] and
                all(abs(when - lease - int(m[2]) - due) <= 5000
                    for (when, m), due in zip(qt, (90000, 144000, 168000))),
                'missing live Qt TLS checks')
    opened = list(receipts(rb'^WCN_WEB open=([12])\n'))
    require([m[1] for _, m in opened] == [b'1', b'2'] and
            all(lease <= when and abs(when-lease-due) <= 5000
                for (when, _), due in zip(opened, (2500, 50500))), 'unexpected browser launches')
    checks = list(receipts(rb'^WCN_WEB page=([12]) browser=[01] engine=[01]\n'))
    require([m[1] for _, m in checks] == [b'1', b'2'] and
            all(14000 <= when - opening <= 21000 for (when, _), (opening, _) in zip(checks, opened)),
            'missing live browser observation')
    prior = None
    for when, match in receipts(rb'^WCN_WEB frame=([0-3]) bytes=\d+\n'):
        index = int(match[1])
        page = index // 2
        require(when >= opened[page][0]+10000 and (page or when < opened[1][0])
                and (not index % 2 or (prior is not None and when-prior >= 14000)),
                'browser frame outside its navigation window')
        prior = when


def standby_results(data, times):
    """Use verified USB prefixes. Measure only the final dim, locked interval up to the last lease."""
    start = result = None
    locked = dim = standby = leased = False
    offset = 0
    codes = []
    for ms, size in times:
        for line in data[offset:size].splitlines():
            sample = line.startswith(b'WCN_LINK state=lease ms=')
            leased |= sample
            if line.startswith(b'LIGHT target='):
                dim = line == b'LIGHT target=128 status=0'
            elif line.startswith(b'LOCK visible='):
                locked = line.startswith(b'LOCK visible=1 ')
                standby = False
            elif line.startswith(b'STANDBY visible='):
                standby = line == b'STANDBY visible=1'
            if not (leased and dim and locked and standby):
                start = None
            elif start is None:
                start = ms
                codes.clear()
            # Save the observation at the lease boundary. Normal teardown
            # restores the backlight after the last sample.
            if sample:
                result = None
                if start is not None and ms > start:
                    result = dict(observed_ms=ms-start, https_requests=len(codes), https_verified=codes.count(0))
            if start is None:
                continue
            probe = re.fullmatch(rb'WCN_WEB https=\d+ site=[12] rc=(\d+) ms=(\d+)', line)
            if probe and ms-int(probe[2]) > start:
                codes.append(int(probe[1]))
        offset = size
    return result


def qt_results(text, enabled):
    rows = re.findall(r'^WCN_WEB qt=([012]) rc=(\d{1,3}) ms=(\d{1,5})$', text, re.M)
    require([n for n, _, _ in rows] == (['0', '1', '2'] if enabled else []) and
            len(rows) == text.count('\nWCN_WEB qt=') and
            all(int(rc) <= 255 and int(ms) <= 16000 for _, rc, ms in rows),
            'wrong original Qt TLS observations')
    if not enabled:
        return {}
    count, apple, example = (int(rc) for _, rc, _ in rows)
    return dict(qt_ca_count=count if count <= 250 else None, qt_ca_status=count if count > 250 else 0,
                qt_tls_results=[apple, example], qt_tls_ms=[int(ms) for _, _, ms in rows[1:]])


def check_frames(session, text, *, qt_check=False, bilinear=False):
    """Report exactly the readbacks we got. Page content requires visual inspection."""
    import json
    from verify import reverse_rgb

    records = re.findall(r'^WCN_WEB frame=(\d+) bytes=(\d+)$', text, re.M)
    checksums = json.loads((session/'frames.json').read_bytes())
    require(len(records) == len(checksums) == text.count('\nWCN_WEB frame=') <= 4 and
            set(session.glob('*.png')) == {session/f'frame-{i:02}.png' for i in range(len(records))},
            'wrong browser capture set')
    for i, (index, size) in enumerate(records):
        blob = (session/f'frame-{i:02}.png').read_bytes()
        require(str(i) == index and int(size) == len(blob) and checksums.get(index) == sha(blob),
                'bad browser capture receipt')
        reverse_rgb(blob, bilinear=bilinear)
    apps = re.findall(r'^WCN_WEB page=([12]) browser=([01]) engine=([01])$', text, re.M)
    require([n for n, _, _ in apps] == ['1', '2'], 'missing browser process observation')
    # A PID can disappear before the mapping read. Keep that result separate
    # from the verified transport, without crediting an incomplete launch.
    def native_pid(part, role, exe, library):
        marker = (rf'^PROCESS {role} /usr/bin/{re.escape(exe)} pid=([1-9]\d*) QtGui=1 '
                  rf'{re.escape(library)}=1 emulation=0\nOWNER {role} pid=\1 uid=1000 gid=1000$')
        match = re.search(marker, part, re.M)
        if (match and int(match[1]) > 1 and part.count('\nPROCESS '+role+' ') == 1 and
                part.count('\nOWNER '+role+' ') == 1):
            return match[1]
        return None

    parts = text.split('\nWCN_WEB page=')[1:]
    require(len(parts) == 2, 'unexpected browser observations')
    modules = {'WebBearer': 'libqicdbearer.so', 'WebNetwork': 'libQtNetwork.so',
               'WebDNS': 'libnss_dns.so', 'WebTLS': 'libssl.so'}
    grob, engines, mapped = [], [], []
    for (_, app, child), part in zip(apps, parts):
        pid = native_pid(part, 'WebBrowser', 'applauncherd.bin', 'libQtWebKit2experimental.so')
        engine = native_pid(part, 'WebEngine', 'QtWebProcess', 'libQtWebKit')
        grob.append(app == '1' and pid is not None)
        engines.append(child == '1' and engine is not None and engine != pid)
        mapped.append([lib for role, lib in modules.items()
                       if engines[-1] and native_pid(part, role, 'QtWebProcess', lib) == engine])
    return dict(frames=len(records), **qt_results(text, qt_check), grob=grob,
                qt_web_process=engines, engine_modules=mapped)
