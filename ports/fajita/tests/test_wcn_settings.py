"""Offline checks for the original PR1.3 WLAN settings and dialog set."""
import json
import os
from pathlib import Path
import stat
import sys
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import image
from shared import retail
import wcn_settings
import wcn_station


class _Tree:
    def __init__(self):
        self.rows = {}

    def resolve(self, name):
        return self.rows[name].data


class _Retail:
    def __init__(self):
        self.index = {}

    def include(self, source, target=None, executable=False):
        target = target or source[1:]
        value = (source, target, bool(executable))
        assert target not in self.index or self.index[target] == value
        self.index[target] = value


def _meta(chinese=False, enabled=True):
    return dict(hardware={'wcn_settings': enabled}, chinese=chinese,
                sources={})


def _blob(name, size):
    raw = name.encode()
    return raw + b'\0'*(size - len(raw)) if size >= len(raw) else raw[:size]


def _add(tree, meta, name, source, size, digest, executable, mapping=None):
    blob = _blob(name, size)
    tree.rows[name] = image.Entry(
        stat.S_IFREG | (0o755 if executable else 0o644), blob)
    meta['sources'][name] = dict(source=source, sha256=digest)
    if mapping is not None:
        mapping[blob.split(b'\0', 1)[0]] = digest


def _populate(tree, meta, chinese=False):
    mapping = {}
    for name, (size, digest) in wcn_settings._NEW.items():
        _add(tree, meta, name, '/'+name, size, digest,
             name in wcn_settings._NEW_EXEC, mapping)
    for name, (source, size, digest) in (
            *wcn_settings._NEW_LIBS.items(), *wcn_settings._SHARED_LIBS.items()):
        _add(tree, meta, name, source, size, digest, True, mapping)
    for name, (size, digest) in wcn_settings._SHARED.items():
        _add(tree, meta, name, '/'+name, size, digest,
             name in wcn_settings._SHARED_EXEC, mapping)
    for name, (size, digest) in wcn_settings.locales(chinese):
        _add(tree, meta, name, '/'+name, size, digest, False, mapping)
    return lambda d: mapping[d.split(b'\0', 1)[0]]


class WCNSettings(unittest.TestCase):
    def test_fixed_dcp_and_gconf_files_and_selection(self):
        self.assertEqual(wcn_settings.DCP_FILES, {
            'usr/lib/duicontrolpanel/internet.desktop',
            'usr/lib/duicontrolpanel/applets/libinternetapplet.so',
        })
        self.assertIsInstance(wcn_settings.GCONF_FILES, frozenset)
        self.assertTrue(wcn_settings.GCONF_FILES)
        self.assertEqual(wcn_settings.GCONF_FILES, {
            name for name in wcn_settings._NEW
            if '/osso/connectivity/' in name})
        self.assertTrue(all(not p.startswith('/')
                            for p in wcn_settings.DCP_FILES | wcn_settings.GCONF_FILES))
        # Packaging-only or replaced configuration is not part of the payload.
        for removed in (
                'etc/powervr.d/conndlgs.ini',
                'etc/dbus-1/system.d/icd_ui.conf',
                'etc/dbus-1/system.d/wlan_ui.conf',
                'usr/share/gconf/schemas/conn-dui-wlan.schemas',
                'etc/gconf/schemas/libicd-network-wlan.schemas'):
            self.assertNotIn(removed, wcn_settings._NEW)
        for chinese in (False, True):
            fake = _Retail()
            wcn_settings.select(fake, chinese)
            expected = list(wcn_settings._NEW) + list(wcn_settings._SHARED)
            for lang in ('en', 'en_US') + (('zh',) if chinese else ()):
                for catalog in ('connectivity', 'cellular-adaptation'):
                    expected.append('usr/share/l10n/meegotouch/'+catalog+'_'+lang+'.qm')
            self.assertEqual(list(fake.index), expected)
            for name in wcn_settings._NEW:
                self.assertEqual(fake.index[name],
                                 ('/'+name, name, name in wcn_settings._NEW_EXEC))
            for name in wcn_settings._SHARED:
                self.assertEqual(fake.index[name],
                                 ('/'+name, name, name in wcn_settings._SHARED_EXEC))
            locale = 'usr/share/l10n/meegotouch/connectivity_zh.qm'
            self.assertEqual(locale in fake.index, chinese)
            # Only WLAN/internet originals are selected directly; libraries
            # resolve through ELF dependencies.
            self.assertFalse(any(name.startswith('lib/') for name in fake.index))
            self.assertFalse(any('bluetooth' in p or 'nfc' in p or 'gprs' in p or
                                 'libconcelldui' in p for p in fake.index))

    def test_daily_bluetooth_applet_matches_each_board_policy(self):
        retail_obj = _Retail()
        wcn_station.select_mobile(retail_obj, daily=True, bluetooth=True)
        for name in wcn_settings.BLUETOOTH:
            self.assertEqual(retail_obj.index[name], ('/'+name, name, name.endswith('.so')))
        for marker in (b'/var/lib/mce/radio_states.online', b'/run/wlan-request'):
            tree, meta = _Tree(), _meta(False, False)
            meta['hardware']['wcn739'] = 'daily'
            tree.rows['init'] = image.Entry(stat.S_IFREG | 0o755, marker)
            lookup = _populate(tree, meta)
            name = wcn_settings.GPRS_IAP
            additions = {name: (40796, '4cd191e505b700d2dd065bcbf02e70e01489ba31e741eef8b440148170b049d9'),
                         **wcn_settings.BLUETOOTH}
            mapping = {}
            for name, (size, digest) in additions.items():
                _add(tree, meta, name, '/'+name, size, digest, name.endswith('.so'), mapping)
            def digest(blob):
                return mapping.get(blob.split(b'\0', 1)[0]) or lookup(blob)
            with patch.object(wcn_settings, 'sha', side_effect=digest):
                wcn_settings.verify(tree, meta, False)
                for name in wcn_settings.BLUETOOTH:
                    entry = tree.rows.pop(name)
                    with self.assertRaisesRegex(ValueError, 'changed PR1.3'):
                        wcn_settings.verify(tree, meta, False)
                    tree.rows[name] = entry
                meta['hardware']['wcn739'] = 'mobile'
                with self.assertRaisesRegex(ValueError, 'unexpected Bluetooth'):
                    wcn_settings.verify(tree, meta, False)

    def test_policy_only_adds_dialog_names_once(self):
        root = ET.Element('busconfig')
        policy_el = ET.SubElement(root, 'policy', context='default')
        wcn_settings.policy(policy_el)
        wcn_settings.policy(policy_el)
        rules = [el.attrib for el in policy_el.findall('allow')]
        self.assertIn(dict(own='com.nokia.icd_ui'), rules)
        for name in ('com.nokia.icd_ui', 'com.nokia.icd', 'com.nokia.icd2',
                     'com.nokia.eap', 'com.nokia.wlancond'):
            self.assertIn(dict(send_destination=name), rules)
        self.assertFalse(any(any(x in str(attrs) for x in ('bluetooth', 'nfc', 'cell', 'usb'))
                             for attrs in rules))
        # Must not duplicate what wcn_station.policy already granted.
        root2 = ET.Element('busconfig')
        p2 = ET.SubElement(root2, 'policy', context='default')
        wcn_station.policy(p2)
        before = len(p2.findall('allow'))
        wcn_settings.policy(p2)
        after = len(p2.findall('allow'))
        new = [el.attrib for el in p2.findall('allow')][before:]
        self.assertEqual(new, [dict(own='com.nokia.icd_ui'),
                               dict(send_destination='com.nokia.icd_ui'),
                               dict(send_type='method_call', send_destination='com.nokia.mce',
                                    send_path='/com/nokia/mce/request', send_interface='com.nokia.mce.request',
                                    send_member='req_radio_states_change')])
        self.assertEqual(after, before+3)
        self.assertLess(list(p2).index(p2.find('deny[@send_member="req_radio_states_change"]')),
                        list(p2).index(p2.find('allow[@send_member="req_radio_states_change"]')))

    def test_verify_enabled_and_disabled(self):
        for chinese in (False, True):
            tree, meta = _Tree(), _meta(chinese, True)
            lookup = _populate(tree, meta, chinese)
            with patch.object(wcn_settings, 'sha', side_effect=lookup):
                wcn_settings.verify(tree, meta, True)
            # Both flag semantics and tree/source/provenance mismatches fail.
            with patch.object(wcn_settings, 'sha', side_effect=lookup):
                with self.assertRaisesRegex(ValueError, 'flag mismatch'):
                    wcn_settings.verify(tree, meta, False)
                bad = _meta(chinese, True)
                bad['sources'] = dict(meta['sources'])
                name = sorted(wcn_settings.DCP_FILES)[0]
                bad['sources'].pop(name)
                with self.assertRaisesRegex(ValueError, 'changed PR1.3 WLAN settings input'):
                    wcn_settings.verify(tree, bad, True)
                tree.rows['usr/lib/duicontrolpanel/applets/libnetworkapplet.so'] = \
                    image.Entry(stat.S_IFREG | 0o755, b'x')
                with self.assertRaisesRegex(ValueError, 'unexpected'):
                    wcn_settings.verify(tree, meta, True)
                del tree.rows['usr/lib/duicontrolpanel/applets/libnetworkapplet.so']
                tree.rows['usr/bin/conndlgs'] = image.Entry(stat.S_IFREG | 0o644, b'x')
                with self.assertRaises(ValueError):
                    wcn_settings.verify(tree, meta, True)
                del tree.rows['usr/bin/conndlgs']
                # Shared lib/ aliases of cellular/NFC UI are rejected as well.
                tree.rows['lib/libconcelldui.so.0'] = image.Entry(stat.S_IFREG | 0o755, b'x')
                with self.assertRaisesRegex(ValueError, 'unexpected'):
                    wcn_settings.verify(tree, meta, True)
                del tree.rows['lib/libconcelldui.so.0']
                tree.rows['lib/libconnfcdui.so.0'] = image.Entry(stat.S_IFREG | 0o755, b'x')
                with self.assertRaisesRegex(ValueError, 'unexpected'):
                    wcn_settings.verify(tree, meta, True)

    def test_disabled_and_legacy_images_keep_old_appearance(self):
        # The old interactive desktop already ships libcontentaction plus
        # historical shared WLAN icons and notification metadata.
        tree, meta = _Tree(), _meta(False, False)
        # Old desktops can include shared icons and libcontentaction.
        for name in ('usr/share/meegotouch/notifications/eventtypes/x-nokia.internet.conf',
                     'usr/share/themes/blanco/meegotouch/icons/icon-m-common-wlan.png'):
            size, digest = wcn_settings._SHARED[name]
            _add(tree, meta, name, '/'+name, size, digest, False)
        for name, (source, size, digest) in wcn_settings._SHARED_LIBS.items():
            _add(tree, meta, name, source, size, digest, True)
        wcn_settings.verify(tree, meta, False)
        meta.pop('hardware')
        wcn_settings.verify(tree, meta, False)
        # A single WLAN-specific component requires the explicit flag.
        for name in ('usr/bin/conndlgs',
                     'usr/lib/duicontrolpanel/internet.desktop',
                     'usr/lib/duicontrolpanel/applets/libinternetapplet.so',
                     'usr/lib/conniaptype/libwlaniaptype.so',
                     'usr/lib/conndlgs/libweblogindialogplugin.so',
                     'lib/libconwlandui.so.0',
                     'lib/libdatacounterdialog.so.1',
                     sorted(wcn_settings.GCONF_FILES)[0],
                     'usr/share/themes/blanco/meegotouch/icons/icon-s-wlan-wpa.png'):
            with self.subTest(name=name):
                bad, bad_meta = _Tree(), _meta(False, False)
                bad.rows[name] = image.Entry(stat.S_IFREG | 0o644, b'x')
                bad_meta['sources'][name] = dict(source='/'+name, sha256='0'*64)
                with self.assertRaises(ValueError):
                    wcn_settings.verify(bad, bad_meta, False)

    def check_retail_radio_interfaces(self, original):
        # Confirm the actual clients, method names and SSC argument types.
        set_power = b'_ZN8Cellular13SystemControl8setPowerEb'
        set_enabled = b'_ZN6ConnUi10RadioState10setEnabledEb'
        routes = {
            '/usr/bin/call-ui': (set_power,),
            '/usr/lib/libcellular-qt.so.1': (set_power, b'RequestRadio', b'/com/nokia/ssc/modem'),
            '/usr/sbin/sscd': (b'com.nokia.SSC.Modem', b'req_radio_states_change'),
            '/usr/lib/duicontrolpanel/applets/libbluetoothapplet.so': (
                b'_ZN6ConnUi16BluetoothAdapter14defaultAdapterEv',),
            '/usr/lib/libconbtdui.so.0': (b'DefaultAdapter', b'_ZN6ConnUi16BluetoothAdapter10setPoweredEb', set_enabled),
            '/usr/lib/libconinetdui.so.0': (set_enabled,),
        }
        files = retail.read_originals(original.fs, [original.resolve(path)[1:] for path in routes])
        for (path, symbols), data in zip(routes.items(), files, strict=True):
            with self.subTest(path=path):
                for symbol in symbols:
                    self.assertTrue(symbol+b'\0' in data, symbol)
                if path == '/usr/sbin/sscd':
                    start = data.index(b'<method name="RequestRadio">')
                    xml = data[start:data.index(b'</method>', start)+len(b'</method>')]
                    self.assertEqual([a.attrib for a in ET.fromstring(xml)], [
                        dict(direction='in', name=name, type='b') for name in ('state', 'always')])

    def test_real_ext4_selection(self):
        rootfs = Path(os.environ.get('HARMATTAN_TEST_ROOTFS', ''))
        if not rootfs.is_file():
            self.skipTest('original PR1.3 ext4 is not available')
        debugfs = os.environ.get('HARMATTAN_DEBUGFS')
        if not debugfs or not Path(debugfs).is_file():
            self.skipTest('HARMATTAN_DEBUGFS is not available')
        lock = json.loads((SRC/'inputs.json').read_bytes())
        retail_obj = retail.Retail(rootfs, lock['retail_rootfs'])
        self.check_retail_radio_interfaces(retail_obj)
        wcn_settings.select(retail_obj, True)
        tree = image.Tree()
        retail_obj.install(tree)
        wcn_settings.verify(tree, _meta(True) | dict(sources=retail_obj.origins), True)
        for name, (size, _) in wcn_settings._NEW.items():
            path, _, length, executable = retail_obj.index[name]
            self.assertEqual((path, length, executable),
                             ('/'+name, size, name in wcn_settings._NEW_EXEC))
        for name, (source, size, _) in (
                *wcn_settings._NEW_LIBS.items(), *wcn_settings._SHARED_LIBS.items()):
            path, _, length = retail_obj.resolve(source)
            self.assertEqual((path, length), (source, size))
            self.assertEqual(retail_obj.lookup(source)[2], size)
        for name in wcn_settings.GCONF_FILES:
            lookup = retail_obj.lookup('/'+name)
            self.assertIsNotNone(lookup, name)
            self.assertEqual(lookup[2], wcn_settings._NEW[name][0])
        self.assertFalse(any(p.startswith(('usr/lib/conndlgs/libbluetooth',
                                          'usr/lib/conndlgs/libnfc',
                                          'usr/lib/conndlgs/libcell',
                                          'usr/lib/conniaptype/libgprs'))
                             for p in retail_obj.index))

        import wcn_ui
        from retail_pixels import decode

        rgb = bytearray(480*854*3)

        def place(suffix, size, x, y):
            path = 'usr/share/themes/blanco/meegotouch/icons/icon-'+suffix+'.png'
            data = decode(tree.resolve(path), retail_obj.origins[path]['sha256'], size, size, 4)
            for i in range(size*size):
                dst = 3*(480*(y+i//size)+x+i%size)
                for c in range(3):
                    rgb[dst+c] = (data[i*4+c]*data[i*4+3]+127)//255

        for row in (294, 374, 454):
            place('m-common-wlan-strength3', 64, 16, row-32)
            if row != 454:
                place('s-wlan-wpa', 32, 432, row-16)
        self.assertEqual(wcn_ui._networks(rgb, 294), 0)
        for row in (294, 374, 454):
            begin = 3*(480*row+96)
            rgb[begin:begin+60] = b'\xff'*60
        # Duplicate labels and the unlocked hidden-network entry must not count twice.
        self.assertEqual(wcn_ui._networks(rgb, 294), 1)
        rgb[3*(480*374+96)] = 0
        self.assertEqual(wcn_ui._networks(rgb, 294), 2)
        rgb[3*(480*374+448)] ^= 1
        self.assertEqual(wcn_ui._networks(rgb, 294), 1)

    def test_settings_replay_and_checked_screens_agree(self):
        import re
        import wcn_ui
        sequence = (SRC/'wcn_ui.h').read_text()
        shots = re.findall(r'\{\d+, SNAP, WLAN_(\w+), 0\}', sequence)
        self.assertEqual(tuple(s.lower() for s in shots), wcn_ui.SHOTS)
        self.assertEqual(len(set(shots)), len(shots))
        values = re.findall(r'\bWLAN_([A-Z_]+)\b', (SRC/'wcn_shots.h').read_text())
        self.assertEqual(values, shots+['SHOTS'])
        self.assertNotIn('read(port', (SRC/'wcn_replay.h').read_text())
        times = list(map(int, re.findall(r'\{(\d+), [A-Z]+,', sequence)))
        self.assertEqual(times, sorted(set(times)))

    def test_status_asset_matches_every_pixel(self):
        from retail_pixels import decode
        import wcn_ui
        path = Path(os.environ.get('HARMATTAN_TEST_ROOTFS', ''))
        if not path.is_file() or not os.environ.get('HARMATTAN_DEBUGFS'):
            self.skipTest('original PR1.3 ext4 is not available')
        lock = json.loads((SRC/'inputs.json').read_bytes())
        source = retail.Retail(path, lock['retail_rootfs'])
        for name in wcn_ui.ICONS:
            source.include('/usr/share/themes/blanco/meegotouch/icons/icon-s-status-'+name+'.png')
        tree = image.Tree()
        source.install(tree)
        for name, (digest, _) in wcn_ui.ICONS.items():
            p = 'usr/share/themes/blanco/meegotouch/icons/icon-s-status-'+name+'.png'
            data = decode(tree.resolve(p), digest, 20, 20, 4)
            rgb = bytearray(480*854*3)
            self.assertIsNone(wcn_ui.indicator(rgb))
            offset = 3*(5*480+63)
            for i in range(400):
                start = offset + 1440*(i//20)+3*(i%20)
                for c in range(3):
                    rgb[start+c] = (data[i*4+c]*data[i*4+3]+127)//255
            self.assertEqual(wcn_ui.indicator(rgb), (name, 63))
            rgb[offset+6] ^= 1
            self.assertIsNone(wcn_ui.indicator(rgb))

    def test_fresh_lease_needs_a_real_disconnect_and_owner(self):
        import re
        from wcn_ui import reconnect
        initial = ''.join(f'WCN_LINK state=lease ms={t}\n' for t in range(10000, 71000, 10000))
        fresh = ''.join(f'WCN_LINK state=lease ms={t}\n' for t in range(90000, 151000, 10000))
        text = ('\nWCN_STA target=2 band=5\n'+initial+'WCN_CHANGE left=1\nEXIT wcn-security=0\n'
                'EXIT wcn-reactivate=0\nWCN_LINK state=idle ms=80000\nWCN_CHANGE target=1 band=5\n'+fresh)

        def check(report):
            samples = re.findall(r'^WCN_LINK state=(\w+) ms=(\d+)$', report, re.M)
            return reconnect(report, samples)

        self.assertEqual(check(text)[1]['rejoined_ms'], 60000)
        for marker in ('WCN_CHANGE left=1', 'WCN_CHANGE target=1 band=5', 'EXIT wcn-reactivate=0',
                       'WCN_LINK state=idle ms=80000', 'WCN_LINK state=lease ms=10000',
                       'WCN_LINK state=lease ms=150000'):
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                check(text.replace(marker+'\n', ''))
        with self.assertRaises(ValueError):
            check(text+'WCN_CHANGE left=1\n')


if __name__ == '__main__':
    unittest.main()
