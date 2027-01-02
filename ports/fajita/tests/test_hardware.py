"""No firmware, personal identifiers, partitions or USB devices used."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from paired_fixture import evidence_directory
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import hardware as hw
import layout
import image
import paired_boot
import receiver
import rom


class Hardware(unittest.TestCase):
    def test_only_supervised_chinese_daily_reserves_locked_files(self):
        from core.pr13 import retail
        import retail_ui
        normal = retail_ui.desktop_files(upstart_feedback=True)
        chinese = retail_ui.desktop_files(upstart_feedback=True, daily_zh=True)
        self.assertNotIn(retail.CHINESE_IME, normal)
        self.assertEqual(chinese, normal | {retail.CHINESE_IME: retail.CHINESE_IME_PIN})
        self.assertEqual(hw.DAILY_ZH_RAW - hw.MOBILE_RAW,
                         hw.CHINESE_FONT_SIZE + retail.CHINESE_IME_PIN["size"]
                         + sum(file["size"] for file in retail_ui.RESIDENT_LATE.values()))
        font = dict(size=hw.CHINESE_FONT_SIZE, sha256=hw.CHINESE_FONT_SHA256)
        assets = {hw.CHINESE_FONT: font}
        self.assertEqual(hw.raw_limit('daily', True, None, assets, True), hw.DAILY_ZH_RAW)
        self.assertEqual(hw.raw_limit('daily', True, None, assets, False), hw.MOBILE_RAW)
        self.assertEqual(hw.raw_limit('daily', True, None, {}, True), hw.MOBILE_RAW)
        self.assertEqual(hw.raw_limit('mobile', True, None, assets, True), hw.MOBILE_RAW)
        self.assertEqual(hw.raw_limit('station', True, None, assets, True), hw.DESKTOP_RAW)
        self.assertEqual(hw.raw_limit('station', True, None, assets, True, live_icd=True),
                         hw.DESKTOP_RAW + retail.CHINESE_IME_PIN['size'])
        self.assertEqual(hw.raw_limit('station', True, None, {}, True, live_icd=True), hw.DESKTOP_RAW)
        with self.assertRaises(ValueError):
            hw.raw_limit('station', True, None, {hw.CHINESE_FONT: {}}, True, live_icd=True)
        for change in (dict(size=1), dict(sha256='0'*64)):
            with self.assertRaises(ValueError):
                hw.raw_limit('daily', True, None, {hw.CHINESE_FONT: font | change}, True)

    def test_only_locked_notification_resources_extend_daily_decoding(self):
        from core.pr13 import audio
        def limit(stage, assets):
            return hw.raw_limit(stage, True, 'configured', assets, True)
        keys = ['usr/share/sounds/ui-tones/a.wav', 'usr/share/sounds/ring-tones/b.mp3']
        pins = {name: image.sha(name.encode()) for name in keys}
        with patch.object(audio, 'SOUNDS', pins), patch.object(audio, 'SOUND_BYTES', 14):
            assets = {n: dict(size=7, sha256=pins[n]) for n in pins}
            self.assertEqual(limit('daily', assets), limit('daily', {})+14)
            self.assertEqual(limit(None, assets), limit(None, {}))
            for invalid in ({keys[0]: assets[keys[0]]}, assets | {keys[0]: dict(size=8, sha256=pins[keys[0]])},
                            assets | {keys[1]: assets[keys[0]]}):
                with self.assertRaises(ValueError):
                    limit('daily', invalid)

    def test_daily_pack_is_one_size_bounded_zstandard_frame(self):
        raw = b'PR1.3' * 1024
        wire = hw.daily_pack(raw, len(raw))
        self.assertEqual(hw.daily_pack(wire, len(raw), decode=True), raw)
        for invalid in (wire + wire, wire[:-1], wire + b'x', b'not a frame', b''):
            with self.assertRaises(ValueError):
                hw.daily_pack(invalid, len(raw), decode=True)
        self.assertRaises(ValueError, hw.daily_pack, wire, len(raw)-1, decode=True)
        self.assertRaises(ValueError, hw.daily_pack, raw, 1)

    def test_system_assets_are_original_data_under_existing_directories(self):
        name = 'usr/share/fonts/nokia/Nokia Pure/test.ttf'
        tree = image.Tree()
        tree.file(name, b'font')
        tree.file('usr/share/themes/empty.css', b'')
        tree.file('usr/share/MProgressIndicator/themes/custom/nokia-logo.jpg', b'early')
        sources = {k: dict(sha256=image.sha(v.data), source='/'+k)
                   for k, v in tree.rows.items() if v.data or k.endswith('.css')}
        resources = hw.desktop_resources(tree, sources)
        self.assertEqual(resources, {name: dict(size=4, sha256=image.sha(b'font'))})
        self.assertEqual(hw.permissions(name), 0o644)
        self.assertTrue(hw.descriptor(b'wire', [(name, b'font')]).endswith(('644 4 /'+name+'\n').encode()))
        with self.assertRaises(ValueError):
            hw.check_resources(tree, resources, sources)
        tree.rows.pop(name)
        hw.check_resources(tree, resources, sources)
        for wrong in ('etc/passwd', 'usr/share/fonts/../test', 'usr/share/fonts/absent/file',
                      'usr/share/fonts/'+300*'a', 'usr/share/fonts/\nfile'):
            with self.assertRaises(ValueError):
                hw.check_resources(tree, {wrong: resources[name]}, {wrong: sources[name] | dict(source='/'+wrong)})
        for wrong in (dict(size=0), dict(size=True), dict(sha256='0'*64)):
            with self.assertRaises(ValueError):
                hw.check_resources(tree, {name: resources[name] | wrong}, sources)

    def test_only_setup_can_move_the_tutorial_images_to_the_resource_pack(self):
        tree = image.Tree()
        name = 'usr/share/swipe-tutorial/images/dropshadow.png'
        qml = 'usr/share/swipe-tutorial/Main.qml'
        for path in (name, qml):
            tree.file(path, b'data')
        sources = {k: dict(sha256=image.sha(b'data'), source='/'+k) for k in (name, qml)}
        self.assertEqual(hw.desktop_resources(tree, sources), {})
        resources = hw.desktop_resources(tree, sources, setup='tutorial')
        self.assertEqual(list(resources), [name])
        self.assertEqual(hw.permissions(name), 0o644)
        tree.rows.pop(name)
        with self.assertRaises(ValueError):
            hw.check_resources(tree, resources, sources)
        hw.check_resources(tree, resources, sources, setup='tutorial')

    def test_hardware_bridge_and_independent_shader(self):
        import verify
        prefix = (b'/xl/lib/libvulkan_freedreno.so\0GPU device=630 backend=turnip compare=exact\0'
                  b'GPU completed=\0GPU fallback step=\0XDamageSubtract\0')
        module = b'\x03\x02\x23\x07' + bytes(24)
        build = prefix + module + b'after'
        verify.check_scaler(build)
        verify.check_scaler(build, module)
        card = module[:-1]+b'c'
        verify.check_scaler(build+card, module, card)
        with self.assertRaises(ValueError):
            verify.check_scaler(build+card*2, module, card)
        for bridge in (prefix, module, build.replace(b'turnip', b'cpu'),
                       build.replace(b'XDamageSubtract', b''), build+module):
            with self.assertRaises(ValueError):
                verify.check_scaler(bridge, module)
        for changed in (module[:20], module[:-1], module[:-1]+b'x', bytes(28)):
            with self.assertRaises(ValueError):
                verify.check_scaler(build, changed)

    def test_input_lock_closure(self):
        lock = json.loads((SRC/'inputs.json').read_text())['hardware']
        self.assertEqual(set(hw.paths(True)) | set(hw.BASE_FILES),
                         set(lock['files']) | set(lock['lengths']))
        self.assertEqual(set(lock['modules']), {Path(k).name for k in lock['lengths']} | {'algif_hash.ko'})
        import sensors
        self.assertEqual(set(sensors.PACK), set(lock['sensors']) | set(sensors.DRIVERS))
        self.assertEqual(set(lock['packages']), {k+'.apk' for k in hw.files(True) | sensors.files()} |
                         {name+'.apk' for name in sensors.HEADERS} |
                         {name+'.apk' for name in hw.HEADERS + hw.WEB_HEADERS})
        plain = set(hw.paths(False))
        for name in ('bin/rmtfs', 'bin/wpa_supplicant', 'bin/netbox', 'modules/qcom_q6v5_mss.ko',
                     'modules/ipa.ko', hw.QUALCOMM+'ipa_fws.mbn',
                     'xl/lib/libcurl.so.4', 'xl/lib/ca-certificates.crt',
                     hw.QUALCOMM+'modem.mbn', hw.QUALCOMM+'wlanmdsp.mbn', 'modules/ath10k_snoc.ko'):
            self.assertIn(name, hw.paths(True))
            self.assertNotIn(name, plain)

    def sample(self, folder, wifi, usb_network=False, *, modem_check=None, scan_only=False, driver_only=False):
        tree = image.Tree()
        lock = dict(files={}, lengths={}, modules={})
        trial = scan_only or driver_only
        seconds = hw.SCAN_SECONDS if trial else hw.MODEM_SECONDS.get(modem_check, 120)
        for name in hw.paths(wifi, usb_network, modem_check, scan_only=trial) + list(hw.BASE_FILES):
            data = b'test:' + name.encode()
            tree.file(name, data)
            if name.endswith('.ko'):
                lock['lengths'][name] = len(data)
                lock['modules'][Path(name).name] = image.sha(data)
            else:
                lock['files'][name] = dict(size=len(data), sha256=image.sha(data))
        init = f'/bin/load-pack HARDWARE session={seconds} wifi={int(wifi)}\n'.encode()
        if modem_check:
            init += f'MODEM_TEST mode={modem_check}\n'.encode()
        if modem_check in hw.HOST_CHECKS:
            init += b'/run/host-power-once MODEM host_check=1\n'
        if trial:
            init += b'WIFI_TEST passive=1 guarded=1\n' if scan_only else b'WLAN_TEST driver=1\n'
            init += b'/run/host-power-once WLAN permit= RADIO_LOG ready=1\n'
        if usb_network:
            init += b'/functions/ecm.usb0 USB_NET mode=manual'
        tree.file('init', init)
        for group, names in hw.groups(wifi, modem_check).items():
            tree.file('etc/modules.'+group, ''.join('/modules/'+n+'.ko\n' for n in names).encode())
        tree.file('etc/pulse/fajita.pa', hw.PULSE)
        tree.file('etc/pulse/daemon.conf', hw.DAEMON)
        tree.file('etc/pulse/client.conf', hw.CLIENT)
        tree.file('bin/load-pack', b'stdin')
        service = b'/boot/modem_fs1 MODEM requested=manual MODEM deferred=1' if wifi else b'offline'
        if wifi or modem_check:
            service += b' /sys/class/rmtfs/qcom_rmtfs_mem1/phys_addr /net/rmnet_ipa0/flags'
        if wifi:
            service += b' MODEM services=1 recovery=disabled MODEM ready=1 ipa=1 wlfw=1'
        if trial:
            tree.directory('boot', 0o700)
            tree.file('usr/bin/fajita-settings',
                      b'Confirm scan Scan complete. %1 BSS' if scan_only else b'Confirm load')
            service += (b' /bin/rmtfs MODEM running=1 rmtfs=1 interface=1'
                        b' /boot/modem_fs2 /boot/modem_fsg /boot/modem_fsc /sys/class/block'
                        b' /config/usb_gadget/h/UDC RADIO_WINDOW ms= /run/host-power-once'
                        b' WLAN armed=button\nWLAN inserting= WLAN inserted= WLAN monitor down=1 '
                        b' /sys/class/net/wlan0/flags /sys/class/net/wlan0/phy80211'
                        b' /sys/bus/platform/drivers/ath10k_snoc/18800000.wifi')
        if scan_only:
            service += (b' WIFI scan=opening WIFI scan=up carrier=0 WIFI scan=ack WIFI scan=results'
                        b' /sys/class/net/wlan0/carrier'
                        b' WIFI scan=passive api=nl80211 WIFI scan=complete bss= WIFI monitor carrier=0 ms=')
        if modem_check in hw.POWER_CHECKS:
            tree.directory('boot', 0o700)
            host = modem_check in hw.HOST_CHECKS
            wlfw = modem_check == 'host-wlfw'
            settings = b'Paired host test' if host else b'Power on once'
            tree.file('usr/bin/fajita-settings', settings+(b' WLAN firmware only.' if wlfw else b''))
            service += b' /run/host-power-once MODEM requested=host' if host else b' MODEM requested=button'
            if host:
                service += b' /config/usb_gadget/h/UDC RADIO_WINDOW ms='
            service += (b' /boot/modem_fs1 /boot/modem_fs2 /boot/modem_fsg /boot/modem_fsc'
                        b' /bin/rmtfs /sys/class/block MODEM deferred=1'
                        b' MODEM services=1 recovery=disabled MODEM start_errno=0'
                        b' MODEM ready=1 ipa=1 link_down=1 MODEM monitor running=1 rmtfs=1 ipa=1 link_down=1 ms=')
            if wlfw:
                service = service.replace(b'link_down=1', b'link_down=1 wlfw=1')
        elif modem_check:
            tree.file('usr/bin/fajita-settings', b'Off')
            service += b' MODEM preflight memory=1'
        if usb_network:
            service += b'USB_NET requested=manual /run/usb-online /sys/class/net/usb0/carrier'
        tree.file('bin/hardware', service)
        if wifi and not trial:
            tree.file('etc/wpa.conf', hw.WPA)
        if (wifi and not trial) or usb_network:
            link = b'/run/wifi-state' if wifi else b'/run/usb-online'
            tree.file('bin/web-read', b'libcurl.so.4 libxml2.so.2 /xl/lib/ca-certificates.crt '+link)
        info = hw.pack(tree, folder, wifi, seconds, usb_network=usb_network, modem_check=modem_check,
                       scan_only=scan_only, driver_only=driver_only)
        return tree, lock, info

    def test_driver_only_image_needs_manual_controls_and_live_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            tree, pins, info = self.sample(out, True, driver_only=True)
            hw.verify(tree, out, info, pins)
            for name, markers in [('init', (b'WLAN_TEST driver=1', b'WLAN permit=', b'RADIO_LOG ready=1')),
                                  ('usr/bin/fajita-settings', (b'Confirm load',)),
                                  ('bin/hardware', (b'/run/host-power-once', b'/config/usb_gadget/h/UDC',
                                                    b'WLAN armed=button', b'/sys/class/net/wlan0/phy80211',
                                                    b'/sys/class/net/wlan0/flags', b'/boot/modem_fsc',
                                                    b'WLAN inserted=', b'WLAN monitor down=1'))]:
                original = tree.resolve(name)
                for key in markers:
                    tree.rows.pop(name)
                    tree.file(name, original.replace(key, b''))
                    with self.subTest(key=key), self.assertRaises(ValueError):
                        hw.verify(tree, out, info, pins)
                tree.rows.pop(name)
                tree.file(name, original)
            service = tree.resolve('bin/hardware')
            for extra in (b' WIFI scan=passive api=nl80211', b' /bin/netbox', b' /bin/wpa_supplicant'):
                tree.rows.pop('bin/hardware')
                tree.file('bin/hardware', service+extra)
                with self.assertRaises(ValueError):
                    hw.verify(tree, out, info, pins)

    def test_passive_scan_image_has_no_station_client(self):
        scan = set(hw.paths(True, scan_only=True))
        power = set(hw.paths(False, modem_check='power'))
        self.assertEqual(scan - power, {'modules/'+m+'.ko' for m in hw.WIFI} |
                         {hw.QUALCOMM+'wlanmdsp.mbn', hw.WCN+'board-2.bin.zst', hw.WCN+'firmware-5.bin.zst',
                          'lib/firmware/regulatory.db', 'lib/firmware/regulatory.db.p7s'})
        self.assertTrue(power < scan < set(hw.paths(True)))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            tree, pins, info = self.sample(out, True, scan_only=True)
            hw.verify(tree, out, info, pins)
            for key in ('wifi_scan_only', 'manual_wifi', 'modem_ipa', 'scan_recheck'):
                with self.assertRaises(ValueError):
                    hw.verify(tree, out, {k: v for k, v in info.items() if k != key}, pins)
            service = tree.resolve('bin/hardware')
            for key in (b'WIFI scan=opening', b'WIFI scan=ack', b'WIFI scan=results', b'WLAN inserted=',
                        b'WLAN monitor down=1', b'/sys/class/net/wlan0/carrier', b'/run/host-power-once'):
                tree.rows.pop('bin/hardware')
                tree.file('bin/hardware', service.replace(key, b''))
                with self.subTest(key=key), self.assertRaises(ValueError):
                    hw.verify(tree, out, info, pins)
            tree.rows.pop('bin/hardware')
            tree.file('bin/hardware', service)
            for name in ('bin/web-read', 'etc/wpa.conf', 'bin/wpa_supplicant', 'bin/netbox', 'boot/modem_fs1'):
                tree.file(name, b'plain')
                with self.subTest(name=name), self.assertRaises(ValueError):
                    hw.verify(tree, out, info, pins)
                del tree.rows[name]
            del tree.rows['usr/bin/fajita-settings']
            tree.file('usr/bin/fajita-settings', b'Confirm scan Scan complete. %1 BSS Wi-Fi password')
            with self.assertRaises(ValueError):
                hw.verify(tree, out, info, pins)

    def test_dedicated_modem_images_match_their_controls_and_payloads(self):
        for mode in hw.MODEM_SECONDS:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp)
                tree, pins, info = self.sample(out, False, modem_check=mode)
                hw.verify(tree, out, info, pins)
                for name in ('modules/ath10k_snoc.ko', hw.WCN+'board-2.bin.zst', 'etc/modules.wifi',
                             'bin/netbox', 'bin/web-read', 'bin/wpa_supplicant'):
                    tree.file(name, b'injected')
                    with self.subTest(name=name), self.assertRaises(ValueError):
                        hw.verify(tree, out, info, pins)
                    del tree.rows[name]
                service = tree.resolve('bin/hardware')
                powered = mode in hw.POWER_CHECKS
                for bad in (service+b' /bin/wpa_supplicant', service+b' MODEM requested=manual',
                            service.replace(b'/net/rmnet_ipa0/flags', b''),
                            service.replace(b'MODEM ready=', b'') if powered else service+b' /bin/rmtfs',
                            service.replace(b'/boot/modem_fsc', b'') if powered else service+b' /sys/class/block'):
                    tree.rows.pop('bin/hardware')
                    tree.file('bin/hardware', bad)
                    with self.assertRaises(ValueError):
                        hw.verify(tree, out, info, pins)
                tree.rows.pop('bin/hardware')
                tree.file('bin/hardware', service)
                tree.rows.pop('usr/bin/fajita-settings')
                tree.file('usr/bin/fajita-settings', b'Power on once' if not powered else
                          b'WLAN firmware only.' if mode == 'host-wlfw' else b'Off')
                with self.assertRaisesRegex(ValueError, 'confirmation'):
                    hw.verify(tree, out, info, pins)

    def test_usb_network_excludes_the_modem_and_requires_its_own_transfer_request(self):
        self.run_native('usb_network')
        self.run_native('lease', '-DWITH_USB_NET=1')
        self.run_native('events', '-DWITH_USB_NET=1')
        wired = set(hw.paths(False, True))
        self.assertTrue(set(hw.paths(False)) < wired < set(hw.paths(True)))
        self.assertTrue({'bin/netbox', 'xl/lib/libcurl.so.4', 'xl/lib/ca-certificates.crt'} <= wired)
        self.assertFalse(wired.intersection({'bin/wpa_supplicant', 'bin/rmtfs', hw.QUALCOMM+'mba.mbn',
            'modules/qcom_q6v5_mss.ko', 'modules/ath10k_snoc.ko', hw.QUALCOMM+'modem.mbn',
            'modules/ipa.ko', hw.QUALCOMM+'ipa_fws.mbn'}))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            tree, pins, info = self.sample(out, False, True)
            hw.verify(tree, out, info, pins)
            wire = hw.transfer_bytes(out, info)
            report = b'host\nHARDWARE session=120 wifi=0\nPACK ready\n'
            ecm = report + b'USB_NET mode=manual\n'
            sender = receiver.Sender(dict(mode='panel', hardware=info), wire, 1)
            self.assertTrue(sender.pending(ecm))
            for unexpected in (report, ecm + ecm, ecm + b'USB_NET mode=extra\n'):
                self.assertFalse(sender.pending(unexpected))
            regular = receiver.Sender(dict(mode='panel', hardware=info | dict(usb_network=False)), wire, 1)
            self.assertTrue(regular.pending(report))
            self.assertFalse(regular.pending(ecm))
            for change in (dict(wifi=True), dict(usb_network=1), dict(usb_network=False),
                           dict(storage_survey=True), dict(acoustic_check=True)):
                with self.assertRaises(ValueError):
                    hw.verify(tree, out, info | change, pins)
            for path in ('bin/hardware', 'bin/web-read', 'init'):
                entry = tree.rows.pop(path)
                tree.file(path, entry.data.replace(b'usb', b'bad'))
                with self.assertRaises(ValueError):
                    hw.verify(tree, out, info, pins)
                tree.rows[path] = entry

    def test_self_contained_file_lock_and_no_loader(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            tree, pins, _ = self.sample(folder, False)
            info = dict(embedded=True, seed=rom.MIN_SEED, seconds=120, wifi=False)
            for name in ('init', 'bin/load-pack', 'bin/hardware', hw.BOOT):
                tree.rows.pop(name)
            tree.file('init', f'CLOCK source=seed value={rom.MIN_SEED}\nROM embedded\n'
                      'HARDWARE session=120 wifi=0\n'.encode())
            tree.file('bin/hardware', b'/run/clock-set')
            for name in hw.paths(False):
                tree.file(name, b'test:' + name.encode(), hw.permissions(name))
            hw.verify(tree, folder, info, pins, standalone=True)
            with self.assertRaises(ValueError):
                hw.verify(tree, folder, info, pins, standalone=False)
            with self.assertRaisesRegex(ValueError, 'standalone'):
                hw.transfer_bytes(folder, info)
            with self.assertRaisesRegex(ValueError, 'standalone'):
                receiver.Sender(dict(mode='panel', hardware=info), b'test', 123)
            for change in (dict(embedded=1), dict(seed=rom.MAX_SEED), dict(seconds=121),
                           dict(storage_survey=True), dict(wifi=True), dict(rom={}), dict(acoustic_check=True)):
                with self.assertRaises(ValueError):
                    hw.verify(tree, folder, info | change, pins, standalone=True)
            for path in ('bin/load-pack', hw.BOOT, 'bin/rmtfs', 'modules/qcom_q6v5_mss.ko',
                         hw.QUALCOMM+'modem.mbn'):
                tree.file(path, b'unexpected')
                with self.assertRaises(ValueError):
                    hw.verify(tree, folder, info, pins, standalone=True)
                tree.rows.pop(path)
            for name in ('init', 'bin/hardware', 'modules/q6core.ko', hw.QUALCOMM+'adsp.mbn'):
                saved = tree.rows.pop(name)
                tree.file(name, saved.data + b'/sys/class/block', saved.mode)
                with self.assertRaises(ValueError):
                    hw.verify(tree, folder, info, pins, standalone=True)
                tree.rows[name] = saved
            path = 'modules/q6core.ko'
            old = tree.rows.pop(path)
            tree.file(path, old.data, 0o755)
            with self.assertRaisesRegex(ValueError, 'wrong embedded file'):
                hw.verify(tree, folder, info, pins, standalone=True)

    def test_self_contained_build_rejects_mixed_options_before_creating_output(self):
        import build
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            retired = dict(self_contained=rom.MIN_SEED, standalone_b=1500000000,
                           diagnostic_usb=True)
            for index, options in enumerate([retired] + [{name: value}
                                                         for name, value in retired.items()]):
                out = root/f'out-{index}'
                with self.subTest(options=options), \
                        self.assertRaisesRegex(ValueError, 'retired desktop target'):
                    build.create(SimpleNamespace(**options, out=out))
                self.assertFalse(out.exists())

    def test_unpack_verify_and_reject_substitutions(self):
        for wifi in (False, True):
            with self.subTest(wifi=wifi), tempfile.TemporaryDirectory() as out:
                folder = Path(out)
                tree, pins, info = self.sample(folder, wifi)
                hw.verify(tree, folder, info, pins)
                for change in (dict(bytes=1), dict(sha256='a'*64), dict(wifi=not wifi),
                               dict(seconds=True), dict(seconds=1801), dict(seconds=121)):
                    with self.assertRaises(ValueError):
                        hw.verify(tree, folder, info | change, pins)
                saved = tree.rows.pop(hw.BOOT)
                tree.file(hw.BOOT, saved.data.replace(b'/bin/', b'/dev/'), 0o600)
                with self.assertRaisesRegex(ValueError, 'plan'):
                    hw.verify(tree, folder, info, pins)
                tree.rows[hw.BOOT] = saved
                wire = hw.wire_bytes(folder, info)
                (folder/hw.NAME).write_bytes(wire+wire)
                with self.assertRaisesRegex(ValueError, 'stream'):
                    hw.verify(tree, folder, info | dict(bytes=len(wire)*2, sha256=image.sha(wire*2)), pins)
                (folder/hw.NAME).write_bytes(wire)
                pins['modules']['q6core.ko'] = 'a'*64
                with self.assertRaisesRegex(ValueError, 'q6core'):
                    hw.verify(tree, folder, info, pins)

    def test_board_check_reuses_verified_tree_and_records(self):
        import board
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            tree, pins, info = self.sample(folder, False)
            with patch.object(board, 'verify') as verify_board:
                hw.verify(tree, folder, info, pins,
                          board_check=dict(release='6.16.7-sdm845',
                                           dtb=b'dtb', image=b'image'))
            verify_board.assert_called_once()
            kwargs = verify_board.call_args.kwargs
            self.assertIs(kwargs['tree'], tree)
            self.assertIs(kwargs['info'], info)
            records = dict(kwargs['records'])
            self.assertIn(hw.QUALCOMM + 'adsp.mbn', records)
            self.assertIn('modules/qrtr.ko', records)
            self.assertIn('modules/snd-soc-sdm845.ko', records)

    def test_disconnection_is_not_completion(self):
        start = b'report\nPACK result=0\nEXIT settings-check=0\n'
        bridge = b'EXIT bridge=0\nVIEWER_EXIT=finished\n'
        end = b'END status=0 updates=125 touch=0 swipes=0 cancelled=0 errors=0\n'
        gpu = b'GPU completed=120 dispatch_ms=814 fallback=0\n'
        full = start + bridge + end + gpu
        self.assertEqual(receiver.hardware_ending(full), 'completed')
        self.assertEqual(receiver.hardware_ending(start+b'Early return: power key\n'), 'power key')
        info = dict(wifi=True, manual_wifi=True, modem_ipa=True)
        idle = start+b'MODEM deferred=1\n'
        for tail, status in ((bridge+end+gpu, 'completed'), (b'Early return: power key\n', 'power key')):
            self.assertEqual(receiver.hardware_ending(idle+tail, info=info), status)
            for line in (b'MODEM start_errno=5', b'MODEM running=0 rmtfs=1 interface=1',
                         b'MODEM failed=3 services=11', b'MODEM started=1'):
                with self.assertRaises(ValueError):
                    receiver.hardware_ending(idle+b'MODEM requested=manual\n'+line+b'\n'+tail, info=info)
        for bad in (start, start+bridge, full+end, start+b'Early return: power input error\n',
                    full.replace(b'bridge=0', b'bridge=134'), full.replace(b'errors=0', b'errors=1'),
                    full+b'Early return: power key\n', start+bridge+end, full+b'EXIT hardware=1\n',
                    start+b'EXIT bridge=134\nEarly return: power key\n',
                    start+b'GPU display_error=2\nEarly return: power key\n',
                    full+b'PACK result=5\n', full.replace(b'PACK result=0\n', b'')):
            with self.assertRaises(ValueError):
                receiver.hardware_ending(bad)

    def test_ipa_files_and_manual_start_must_agree(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            tree, pins, info = self.sample(folder, True)
            self.assertIs(info['modem_ipa'], True)
            self.assertEqual(tree.resolve('etc/modules.ipa'), b'/modules/ipa.ko\n')
            self.assertTrue(hw.IPA_FILES <= set(hw.paths(True)))
            legacy = {k: v for k, v in info.items() if k != 'modem_ipa'}
            for bad in (legacy, info | dict(modem_ipa=1), info | dict(modem_ipa=False)):
                with self.assertRaisesRegex(ValueError, 'IPA'):
                    hw.verify(tree, folder, bad, pins)
            for path in ('modules/ipa.ko', hw.QUALCOMM+'ipa_fws.mbn'):
                tree.file(path, b'out of place')
                with self.assertRaisesRegex(ValueError, 'IPA'):
                    hw.verify(tree, folder, info, pins)
                tree.rows.pop(path)
            pins['modules']['ipa.ko'] = 'a'*64
            with self.assertRaisesRegex(ValueError, 'ipa.ko'):
                hw.verify(tree, folder, info, pins)
            pins['files'][hw.QUALCOMM+'ipa_fws.mbn']['sha256'] = 'c'*64
            with self.assertRaisesRegex(ValueError, 'ipa_fws.mbn'):
                hw.verify(tree, folder, info, pins)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            tree, pins, info = self.sample(folder, False)
            with self.assertRaisesRegex(ValueError, 'IPA'):
                hw.verify(tree, folder, info | dict(modem_ipa=True), pins)
            for path in ('etc/modules.ipa', 'modules/ipa.ko', hw.QUALCOMM+'ipa_fws.mbn'):
                tree.file(path, b'unexpected')
                with self.assertRaisesRegex(ValueError, 'IPA'):
                    hw.verify(tree, folder, info, pins)
                tree.rows.pop(path)

    def test_ambiguous_interfaces_never_receive_the_payload(self):
        meta = dict(run_id='HT6111100000A', usb_id='HT6222200000B', mode='panel')
        with evidence_directory() as tmp, patch.object(receiver.subprocess, 'check_output', return_value=''), \
                patch.object(receiver, 'ports', return_value=['port1', 'port2']), \
                patch.object(receiver.os, 'open') as opened, self.assertRaisesRegex(ValueError, 'ambiguous USB'):
            receiver.listen(meta, Path(tmp), expected_utc=1700000000)
        opened.assert_not_called()

    def test_sender_only_after_verified_fresh_report(self):
        data = b'example bytes'
        meta = dict(mode='panel', hardware=dict(sha256=image.sha(data), bytes=len(data), wifi=True, seconds=120))
        for invalid, stamp in ((data, None), (data+b'x', 123)):
            with self.assertRaises(ValueError):
                receiver.Sender(meta, invalid, stamp)
        sender = receiver.Sender(meta, data, 123)
        ready = b'test\nHARDWARE session=120 wifi=1\nPACK ready\n'
        self.assertFalse(receiver.Sender(meta, None, 123).pending(ready))
        self.assertFalse(sender.pending(b'PACK ready\n'))
        self.assertFalse(sender.pending(ready.replace(b'wifi=1', b'wifi=0')))
        self.assertFalse(sender.pending(ready.replace(b'120', b'121')))
        self.assertFalse(sender.pending(ready*2))
        self.assertFalse(sender.pending(ready+b'PACK result=4\n'))
        self.assertFalse(sender.pending(ready+b'Early return: power guard\n'))
        output = bytearray()
        def short_write(fd, b):
            self.assertEqual(fd, 11)
            output.extend(b[:3])
            return len(b[:3])
        with patch.object(receiver.os, 'write', side_effect=short_write):
            while sender.pending(ready):
                sender.write(11)
        self.assertEqual(output, data)
        self.assertFalse(sender.pending(ready))

    def test_ui_pack_backpressure_does_not_starve_reports(self):
        import retail_ui
        payload = b'paired pack'
        info = dict(seconds=retail_ui.CHECK_SECONDS, wifi=False, sha256=image.sha(payload),
                    bytes=len(payload), retail_ui=True, desktop=True, mcompositor=True)
        meta = dict(run_id='HT6111100000A', usb_id='HT6222200000B', mode='ui-check', hardware=info,
                    page_flip=True, card_cache=True, card_filter=True, card_worker=True,
                    ams641rw=True, organiser=True, keyboard=True, system_ui=True, chinese=True)
        rid = meta['run_id'].encode()
        begin, end = b'---BEGIN '+rid+b'---\n', b'---END '+rid+b'---\n'
        ready = (b'HARMATTAN-RAM '+rid+b'\nCLOCK source=host sample=123 realtime=456\n'
                 + f'HARDWARE session={info["seconds"]} wifi=0\n'.encode()
                 + b'PACK ready\nUI_CHECK isolated=1\n')
        sampled = ready.ljust(5060, b'x') + b'\nDEVICES_SAMPLED\n'
        final = sampled + b'PACK result=0\nEarly return: power key\n'
        middle = begin + sampled + end
        for tail in (b'', begin+ready, b'---PNG '+rid+b' 0 100---\n'+bytes(20)):
            parts = iter([begin+ready+end, middle[:4096], middle[4096:]+begin, final+end+tail, b''])
            writes = iter([BlockingIOError(), 2, len(payload)-2])
            events = []
            def read(fd, length):
                events.append('read')
                return next(parts)
            def write(fd, data):
                events.append('write')
                count = next(writes)
                if isinstance(count, BlockingIOError):
                    raise count
                self.assertEqual(bytes(data), payload if count == 2 else payload[2:])
                return count
            with self.subTest(trailing=len(tail)), evidence_directory() as tmp, \
                    patch.object(receiver.subprocess, 'check_output', return_value=''), \
                    patch.object(receiver, 'ports', return_value=['test-port']), \
                    patch.object(receiver.tty, 'setraw'), patch.object(receiver.os, 'open', return_value=91), \
                    patch.object(receiver.os, 'close'), patch.object(receiver.os, 'read', side_effect=read), \
                    patch.object(receiver.os, 'write', side_effect=write), \
                    patch.object(receiver.select, 'select', side_effect=lambda r, w, x, t: (r, w, x)):
                def listen():
                    receiver.listen(meta, Path(tmp), expected_utc=123, wire=payload, host_mode='ui-check',
                                    progress=lambda line: None)
                if tail:
                    with self.assertRaisesRegex(receiver.CaptureError, 'partial record'):
                        listen()
                else:
                    listen()
                self.assertEqual((Path(tmp)/'report.txt').read_bytes(), final)
                self.assertEqual(events, ['read'] + ['write', 'read']*3 + ['read'])

    def test_pairing_requires_pack_and_calibration_policy(self):
        ab = dict(**{'current-slot': 'a'})
        for s in 'ab':
            ab.update({'slot-unbootable:'+s:'no', 'slot-successful:'+s:'yes', 'slot-retry-count:'+s:'7'})
        profile = dict(model='oneplus,fajita', serial_sha256='1'*64, image_sha256='2'*64,
                       panel_usb_id='HT6ABCDEF0123', hardware_sha256='3'*64, ab=ab)
        meta = dict(mode='panel', run_id='HT60000000000', usb_id=profile['panel_usb_id'], sha256='2'*64,
                    ams641rw=True, panel_state=True, display_cycle=False, display_recovery=True,
                    display_recommit=True, system_ui=True, heartbeat=True, compression='xz',
                    hardware=dict(sha256='3'*64, seconds=120, wifi=True, manual_wifi=True))
        good = profile | dict(wifi_calibration_readonly=True, manual_wifi=True)
        paired_boot.check_target(good, meta, panel=True)
        with tempfile.TemporaryDirectory() as tmp:
            phone = paired_boot.PairedPhone(good, Path(sys.executable))
            held = meta | dict(kernel_sha256=hw.CRASHDUMP_KERNEL)
            with patch.object(phone, '_command') as command, self.assertRaisesRegex(ValueError, 'CrashDump'):
                phone.boot_once(Path(tmp), held, panel_out=Path(tmp)/'unused')
            command.assert_not_called()
            self.assertFalse(phone.sent)
            self.assertFalse((Path(tmp)/'unused').exists())
        for bad in (profile, good | dict(manual_wifi=False), good | dict(hardware_sha256='4'*64), good | dict(wifi_calibration_readonly=1),
                    good | dict(wifi_calibration_readonly=False), good | dict(acoustic_check=True)):
            with self.assertRaises(ValueError):
                paired_boot.check_target(bad, meta, panel=True)

    def test_crashdump_platform_never_starts_or_sends_radio_payload(self):
        from types import SimpleNamespace
        import build
        import check_rom
        import linux739
        kernel = json.loads((SRC/'inputs.json').read_text())['vmlinuz']
        self.assertEqual(kernel, hw.CRASHDUMP_KERNEL)
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp)/'bundle'
            bundle.mkdir()
            for name in linux739.BUNDLE_FILES:
                (bundle/name).write_bytes(b'fixture '+name.encode())
            with self.assertRaisesRegex(ValueError, r'--ams641rw/--panel-state are retired'):
                build.create(SimpleNamespace(wifi=True, standalone_b=rom.MIN_SEED, self_contained=None,
                                             ams641rw=Path('ams.ko'), panel_state=Path('state.ko')))
            with self.assertRaisesRegex(ValueError, r'7\.3\.9 forbids radio'):
                build.create(SimpleNamespace(linux_739=bundle, wifi=True, hardware=True,
                                             panel_usb=True, mcompositor=Path('prefix')))
        bare = dict(kernel_sha256=kernel)
        self.assertFalse(hw.radio_hold(bare))
        self.assertFalse(hw.radio_hold(bare | dict(hardware=dict(wifi=False))))
        for duration in (120, 1800):
            meta = bare | dict(mode='panel', hardware=dict(wifi=True, manual_wifi=True, seconds=duration))
            if duration == 1800:
                meta['hardware']['modem_ipa'] = True
            self.assertTrue(hw.radio_hold(meta))
            with self.assertRaisesRegex(ValueError, 'CrashDump'):
                receiver.Sender(meta, b'unused', 1)
            with patch.object(check_rom.verify, 'check_build', return_value=meta), \
                    self.assertRaisesRegex(ValueError, 'CrashDump'):
                check_rom.compare(SimpleNamespace(candidate='test'))

    def test_storage_is_a_separate_bounded_opt_in(self):
        self.run_native('survey')
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            tree, pins, info = self.sample(folder, False)
            survey = info | dict(storage_survey=True)
            with self.assertRaisesRegex(ValueError, 'survey'):
                hw.verify(tree, folder, survey, pins)
            for path, data in [('bin/hardware', b'STORAGE name='), ('init', b'SURVEY signatures-only')]:
                previous = tree.rows.pop(path)
                tree.file(path, previous.data + data)
            hw.verify(tree, folder, survey, pins)
            with self.assertRaisesRegex(ValueError, 'survey'):
                hw.verify(tree, folder, info, pins)
        good = 'STORAGE name=boot_a bytes=4096 type=android\nSTORAGE count=1\n'
        self.assertEqual(layout.survey(good, True), {'boot_a': dict(bytes=4096, type='android')})
        resident = good.replace('boot_a', 'system_b').replace('android', 'harmattan')
        self.assertEqual(layout.survey(resident, True)['system_b']['type'], 'harmattan')
        with self.assertRaises(ValueError):
            layout.survey(resident.replace('system_b', 'system_a'), True)
        self.assertEqual(layout.survey('GPU reads=1\n', False), {})
        with self.assertRaisesRegex(ValueError, 'unexpected'):
            layout.survey(good, False)
        for bad in ('', good * 2, good.replace('=1\n', '=2\n'), good.replace('android', 'ext'),
                    good.replace('boot_a', 'fsg'), good.replace('4096', '4097'),
                    good.replace('android', 'android value=private')):
            with self.assertRaises(ValueError):
                layout.survey(bad, True)

    def test_local_civil_time(self):
        self.run_native('civil')

    def test_rom_slot_and_header(self):
        self.run_native('rom')
        self.run_native('rom', '-DSECOND_SYSTEM_BANK=1')

    def test_hardware_event_fragments(self):
        self.run_native('events')
        self.run_native('events', '-DPR13_LAYER_SECONDS=120')
        self.run_native('events', '-DPR13_LAYER_SECONDS=120', '-DPR13_OVERLAY=1')

    def test_completed_overlay_loader_is_drained_before_the_session_bus(self):
        prefix = 'PR13 request=1\nPACK result=0\n'
        mounted = 'PR13 loader_kib=42\nPR13 ext4=ro pages=300\n'
        checked = prefix+mounted+'PR13 overlay=1 pages=300\nqt-check\n'
        self.assertEqual(self.run_native('loader_events', '-DPR13_OVERLAY=1', capture=True),
                         checked+'bus-start\nSESSION_BUS=PASS\nhardware-start\n')
        self.assertEqual(self.run_native('loader_events', '-DPR13_OVERLAY=1', '-DTEST_QT_OK=0', capture=True),
                         checked+'SESSION_BUS=FAIL\n')
        self.assertEqual(self.run_native('loader_events', capture=True), prefix+'hardware-start\n'+mounted)

    def test_manual_station_and_lease_lifecycle(self):
        self.run_native('station')

    def test_dhcp_transactions(self):
        self.run_native('lease')

    def test_networks_lease_brightness(self):
        self.run_native('hardware')

    def test_tone_detection(self):
        self.run_native('acoustic')

    def test_speaker_startup_and_media_gain(self):
        self.run_native('speaker_mix')
        self.run_native('speaker_mix', '-DMUTE_STARTUP=1')

    def test_startup_mute_requires_a_matching_desktop_driver(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            tree, pins, info = self.sample(folder, False)
            with self.assertRaisesRegex(ValueError, 'startup sound'):
                hw.verify(tree, folder, info | dict(startup_muted=True), pins)
            service = tree.rows.pop('bin/hardware')
            tree.file('bin/hardware', service.data + b'AUDIO startup input_peak=')
            for change in ({}, dict(startup_muted=True)):
                with self.assertRaisesRegex(ValueError, 'startup sound'):
                    hw.verify(tree, folder, info | change, pins)

    def test_only_muted_startup_may_drain_silence(self):
        start = 'AUDIO startup input_peak=971\n'
        silent = 'AUDIO flow written=192000 hw=185280 app=192000 state=3 peak=0\n'
        drain = 'AUDIO pcm=2 rate=48000 frames=167936 drained=1\n'
        music = silent.replace('peak=0', 'peak=971')
        text = start + silent + drain
        self.assertTrue(hw.pcm_progress(text + music, True))
        self.assertTrue(hw.pcm_progress(music + drain, False))
        self.assertFalse(hw.pcm_progress(silent + drain, False))
        self.assertFalse(hw.pcm_progress(text + silent, True))
        self.assertFalse(hw.pcm_progress(text.replace('hw=185280', 'hw=0'), True))
        with self.assertRaises(ValueError):
            hw.pcm_progress(text, False)
        for bad in (silent + drain, start + music + drain, start + text, silent + start + drain,
                    start + drain + silent, text.replace('971', '0'), text.replace('971', '10241')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                hw.pcm_progress(bad, True)

    def test_sole_acoustic_opt_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            tree, pins, info = self.sample(out, False)
            mic = info | dict(acoustic_check=True)
            with self.assertRaisesRegex(ValueError, 'acoustic'):
                hw.verify(tree, out, mic, pins)
            tree.rows.pop('bin/hardware')
            tree.file('bin/hardware', b'AMIC MUX6 AUDIO acoustic=speaker MultiMedia4 Mixer SLIMBUS_1_TX')
            with self.assertRaisesRegex(ValueError, 'acoustic'):
                hw.verify(tree, out, info, pins)
            hw.verify(tree, out, mic, pins)

    def test_calibration_allowlist(self):
        self.run_native('calibration')

    def test_modem_start_and_faults_with_fake_devices(self):
        startup = self.run_native('modem', capture=True)
        report = ('MODEM deferred=1\nAUDIO pcm=2 rate=48000 frames=4096 drained=1\n'
                  'MODEM requested=manual\n') + startup
        self.assertFalse(hw.check_radio_start(report, ipa=True))
        self.assertEqual(startup.count('MODEM start_errno=0\n'), 1)
        self.assertEqual(startup.count('MODEM running=1 rmtfs=1 interface=1\n'), 2)

    def test_modem_only_requires_confirmation_and_continuous_monitoring(self):
        startup = self.run_native('modem', '-DWITH_MODEM_POWER=1', capture=True)
        report = ('header\nPACK ready\nMODEM_TEST mode=power\nPACK result=0\n'
                  'MODEM deferred=1\nAUDIO pcm=2 rate=48000 frames=4096 drained=1\n'
                  'MODEM requested=button\n') + startup
        self.assertEqual(hw.check_modem_report(report, 'power'), dict(
            modem_check='power', modem_powered=True, modem_observed_ms=30000))
        for bad in (report.replace('MODEM requested=button\n', ''),
                    report.replace('MODEM services=1 recovery=disabled\n', ''),
                    report.replace('ms=10000', 'ms=15001'), report.replace('rmtfs=1', 'rmtfs=0'),
                    report+'MODEM start_errno=0\n', report+'DRIVER group=wifi count=7 errno=0\n',
                    report+'MODEM failed=6\n', report.rsplit('MODEM monitor', 1)[0]):
            with self.assertRaises(ValueError):
                hw.check_modem_report(bad, 'power')

    def test_scan_driver_with_simulated_modem(self):
        flag = '-DWITH_WIFI_SCAN=1'
        startup = self.run_native('modem', flag, capture=True)
        self.assertEqual(startup.count('MODEM ready=1 ipa=1 wlfw=1\n'), 1)
        self.assertEqual(startup.count('DRIVER group=wifi count=7 errno=0\n'), 1)
        self.assertEqual(startup.count('WLAN monitor down=1 ms='), 4)
        events = ('WIFI scan=opening\nWIFI scan=up carrier=0\nWIFI scan=passive api=nl80211\n'
                  'WIFI scan=ack\nWIFI scan=results\nWIFI scan=complete bss=2\n' +
                  ''.join(f'WIFI monitor carrier=0 ms={i*10000}\n' for i in range(7)))
        if sys.platform.startswith('linux'):
            # Uses the Linux UAPI declarations, with all system calls mocked.
            self.assertEqual(self.run_native('scan', flag, capture=True).strip(), events.strip())
        prefix = ('header\nHARDWARE session=300 wifi=1\nPACK ready\nWIFI_TEST passive=1 guarded=1\nPACK result=0\n'
                  'RADIO_LOG ready=1\nMODEM deferred=1\nCONTROLS ready=1\nEXIT settings-check=0\n'
                  'EXIT music-check=0\nDSP running=1 card=1 control=1 pd=1 tftp=1\n'
                  'GPU device=630 backend=turnip compare=exact\nAUDIO pcm=2 rate=48000 frames=8192 drained=1\n'
                  'CONTACT count=1 ready=1\nWLAN armed=button\nWLAN permit=1\nMODEM requested=manual\n')
        report = prefix+startup+events
        result = hw.check_scan_report(report, guarded=True)
        self.assertEqual(result['scan_bss'], 2)
        self.assertEqual(result['driver_observed_ms'], 30000)
        self.assertEqual(result['scan_observed_ms'], 60000)
        ack, done = 'WIFI scan=ack\n', 'WIFI scan=results\n'
        self.assertEqual(hw.check_scan_report(report.replace(ack+done, done+ack), guarded=True), result)
        with self.assertRaises(ValueError):
            hw.check_scan_report(report)
        for marker in (' guarded=1', 'WLAN permit=1', 'WLAN inserted=7', 'WLAN monitor down=1 ms=30000',
                       'WIFI scan=opening', 'WIFI scan=up carrier=0', 'WIFI scan=passive api=nl80211',
                       ack, done, 'WIFI scan=complete bss=2', 'WIFI monitor carrier=0 ms=60000'):
            for repl in ('', marker+marker):
                with self.subTest(marker=marker, repl=repl), self.assertRaises(ValueError):
                    hw.check_scan_report(report.replace(marker, repl), guarded=True)
        for extra in ('WIFI scan=passive api=nl80211', 'WIFI association=completed', 'WIFI lease=ipv4',
                      'WIFI scan=complete bss=4', 'WIFI monitor carrier=1 ms=70000', 'WIFI failed=2',
                      'WIFI name=private', 'MODEM failed=5 services=63 ipa_link=1', 'RADIO_LOG lost=1',
                      'RADIO_LOG event=ath_error ms=90000', 'GPU fallback step=185'):
            with self.assertRaises(ValueError):
                hw.check_scan_report(report+extra+'\n', guarded=True)

    def test_modem_event_filter_keeps_failures_and_excludes_network_events(self):
        self.run_native('events', '-DWITH_MODEM_PREFLIGHT=1')
        self.run_native('events', '-DWITH_MODEM_POWER=1')
        self.run_native('events', '-DWITH_WIFI_SCAN=1')
        self.run_native('events', '-DWCN739_STATION=1', '-DWCN739_DIRECT=1', '-DWCN739_DRIVER=1',
                        '-DFAJITA_LINUX_739=1', '-DWITH_RETAIL_UI=1', '-DWITH_MCOMPOSITOR=1',
                        '-DWCN739_WEB=1', '-DUI_SECONDS=1800')

    def test_preflight_waits_for_audio_and_stops_on_a_stale_service(self):
        output = self.run_native('preflight', capture=True)
        text = ('header\nPACK ready\nMODEM_TEST mode=preflight\nPACK result=0\n'
                'AUDIO pcm=2 rate=48000 frames=8192 drained=1\n') + output
        prior, failure, detail = text.partition('MODEM failed=')
        self.assertEqual(detail, '4 services=15 listings=6\n')
        self.assertTrue(failure)
        self.assertEqual(hw.check_modem_report(prior, 'preflight')['modem_observed_ms'], 60000)
        with self.assertRaises(hw.ModemCheckError):
            hw.check_modem_report(text, 'preflight')

    def run_native(self, name, *flags, capture=False):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'test'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', *flags,
                            SRC/'tests'/(name+'.c'), '-o', exe, '-lm'], check=True)
            return subprocess.run([exe], cwd=tmp, check=True, text=True,
                                  stdout=subprocess.PIPE if capture else None).stdout

    def test_driver_reports_are_not_interchangeable(self):
        info = dict(seconds=120, wifi=True)
        text = """header
HARDWARE session=120 wifi=1
PACK ready
PACK result=0
GPU damage=1
GPU device=630 backend=turnip compare=exact
DRIVER events adsp=5 slim=1 tfa=1 ath=2 mss=5 crashes=0 load_errors=0
DSP running=1 card=1 control=1 pd=1 tftp=1
CONTROLS ready=1
EXIT settings-check=0
EXIT music-check=0
EXIT reader-check=0
AUDIO server=1 fifo=1
AUDIO arm32=0
AUDIO amplifier=1 firmware=1 active=1
AUDIO flow written=40960 hw=32768 app=40960 state=3 peak=971
AUDIO pcm=2 rate=48000 frames=22528 drained=1
AUDIO gaps=0 interrupted=0
[OK] ContextKit subscriber rc=0
MODEM calibration_ram=1 driver=1
MODEM running=1 rmtfs=1 interface=1
WIFI scan=complete networks=2
WIFI listed=1
GPU reads=38 skipped=345
GPU completed=19 dispatch_ms=127 fallback=0
"""
        result = hw.observations(text, info, 23)
        hw.require_active(result)
        for failure in ('DRIVER reset=0 auth=1 timeouts=0 fatal=0 board=0 qmi=0',
                        'AUDIO mp3=12', 'AUDIO amplifier=1 firmware=1 active=0',
                        'WIFI supplicant=0', 'DSP running=0 card=1 control=1 pd=1 tftp=1'):
            with self.subTest(failure=failure), self.assertRaises(ValueError):
                hw.require_active(hw.observations(text+failure+'\n', info, 23))
        self.assertEqual(result['turnip_frames'], 19)
        idle = '\n'.join(line for line in text.splitlines()
                         if not line.startswith(('MODEM ', 'WIFI ', 'EXIT reader-check=', '[OK] ContextKit')))
        idle = idle.replace('session=120', 'session=300').replace(
            'PACK ready', 'PACK ready\nWIFI_TEST passive=1 guarded=1')
        idle = idle.replace('ath=2 mss=5', 'ath=0 mss=1') + '\nRADIO_LOG ready=1\nMODEM deferred=1\n'
        idle += 'DRIVER events adsp=10 slim=3 tfa=2 ath=0 mss=1 crashes=0 load_errors=0\n'
        scan = dict(seconds=300, bytes=3, sha256='a'*64, wifi=True, wifi_scan_only=True,
                    manual_wifi=True, scan_recheck=True, modem_ipa=True)
        with self.assertRaises(ValueError):
            hw.observations(idle, scan, 23)
        inactive = hw.observations(idle, scan, 23, expired_scan=True)
        self.assertTrue(inactive['expired_scan'])
        with self.assertRaises(ValueError):
            hw.require_active(inactive)
        for marker in ('WLAN armed=button', 'WLAN permit=0', 'RADIO_LOG lost=1', 'RADIO_LOG event=mss ms=5',
                       'MODEM requested=manual', 'DRIVER group=modem count=2 errno=0', 'MODEM calibration_ram=1 driver=1',
                       'MODEM started=1', 'MODEM failed=5 services=63 ipa_link=1', 'WIFI scan=opening',
                       'WIFI association=completed', 'Early return: power key', 'DRIVER events crashes=1',
                       'DRIVER events adsp=10 slim=3 tfa=2 ath=0 mss=5 crashes=0 load_errors=0',
                       'DRIVER events adsp=10 slim=3 tfa=2 ath=1 mss=1 crashes=0 load_errors=0'):
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                hw.observations(idle+marker+'\n', scan, 23, expired_scan=True)
        fallback = text.replace('fallback=0', 'fallback=1')+'GPU fallback step=185'
        for code in (None, 2, -4):
            observation = hw.observations(fallback+('' if code is None else f' vk_result={code}')+'\n', info, 23)
            self.assertEqual(observation['gpu_fallback_step'], 185)
            self.assertEqual(observation.get('vk_result'), code)
            with self.assertRaises(ValueError):
                hw.require_active(observation)
        for invalid in ('0', 'text', '2 vk_result=-4'):
            with self.assertRaises(ValueError):
                hw.observations(fallback+f' vk_result={invalid}\n', info, 23)
        markers = ['requested=manual', 'dhcp=started', 'lease=ipv4']
        wired = info | dict(wifi=False, usb_network=True)
        base = '\n'.join(line for line in text.splitlines() if not line.startswith(('MODEM ', 'WIFI ')))
        base = base.replace('wifi=1', 'wifi=0').replace('PACK ready', 'PACK ready\nUSB_NET mode=manual')
        base += '\nUSB_NET ready=1\n'
        def observed(events):
            return hw.observations(base+''.join('USB_NET '+s+'\n' for s in events), wired, 23)
        hw.require_active(observed([]))
        with self.assertRaisesRegex(ValueError, 'USB connection'):
            hw.require_active(observed([]), connected=True)
        success = observed(markers+['stopped=manual']+markers)
        self.assertEqual((success['usb_requests'], success['usb_leases']), (2, 2))
        self.assertNotIn('wlan0', success)
        hw.require_active(success, connected=True)
        for wrong in [['lease=ipv4'], ['dhcp=started'], markers[:1], markers+markers,
                      markers+['stopped=error'], markers+['lease=ipv4'], ['address=private']]:
            with self.assertRaises(ValueError):
                hw.require_active(observed(wrong), connected=True)
        with self.assertRaisesRegex(ValueError, 'unpaired USB'):
            hw.observations(base, dict(seconds=120, wifi=False), 23)
        with self.assertRaisesRegex(ValueError, 'radio'):
            hw.observations(base+'MODEM requested=manual\n', wired, 23)
        self.assertFalse(result['associated'] or result['ipv4_lease'])
        self.assertEqual(result['pcm_active_frames'], 22528)
        self.assertEqual(result['x_skipped'], 345)
        telemetry = """GPU shm=1
GPU shared_reads=38
CONTROLS volume_keys=1
CONTROLS volume_steps=1
GPU volume_frames=4
"""
        shared = hw.observations(text+telemetry, info, 23)
        self.assertEqual(shared['shared_reads'], 38)
        self.assertEqual(shared['volume_overlay_frames'], 4)
        for bad in [('shm=1', 'shm=0'), ('reads=38', 'reads=39'), ('steps=1', 'steps=2'),
                    ('keys=1', 'keys=0'), ('frames=4', 'frames=24')]:
            with self.assertRaises(ValueError):
                hw.observations(text+telemetry.replace(*bad), info, 23)
        for before, after in [('listed=1', 'listed=0'), ('listed=1', 'listed=3'),
                              ('reads=38', 'reads=22'), ('damage=1', 'damage=0'),
                              ('app=40960', 'app=1024'), ('hw=32768', 'hw=0'),
                              ('state=3', 'state=2'), ('peak=971', 'peak=0'),
                              ('amplifier=1', 'amplifier=0'), ('gaps=0', 'gaps=-1'),
                              ('subscriber rc=0', 'subscriber rc=1'), ('reader-check=0', 'reader-check=1'),
                              ('PACK result=0', 'PACK result=1'), ('arm32=0', 'arm32=4'),
                              ('settings-check=0', 'settings-check=4'), ('fifo=1', 'fifo=0'),
                              ('drained=1', 'drained=0'), ('crashes=0', 'crashes=1'),
                              ('interface=1', 'interface=0'), ('fallback=0', 'fallback=1'),
                              ('completed=19', 'completed=24'), ('compare=exact', 'compare=failed')]:
            with self.subTest(after=after), self.assertRaises(ValueError):
                hw.require_active(hw.observations(text.replace(before, after), info, 23))
        with self.assertRaisesRegex(ValueError, 'radio'):
            hw.observations(text.replace('wifi=1', 'wifi=0'), info | dict(wifi=False), 23)
        with self.assertRaisesRegex(ValueError, 'lease'):
            hw.observations(text+'WIFI lease=ipv4\n', info, 23)
        with self.assertRaisesRegex(ValueError, 'manual'):
            hw.require_active(result, connected=True)
        requested = text+'WIFI association=requested\n'
        with self.assertRaisesRegex(ValueError, 'manual'):
            hw.observations(text+'WIFI association=completed\n', info, 23)
        with self.assertRaisesRegex(ValueError, 'lease'):
            hw.observations(requested+'WIFI lease=ipv4\nWIFI association=completed\n', info, 23)
        with self.assertRaisesRegex(ValueError, 'lease'):
            hw.observations(requested+'WIFI association=completed\nWIFI lease=stopped\nWIFI lease=ipv4\n',
                            info, 23)
        joined = hw.observations(requested+'WIFI association=completed\nWIFI lease=ipv4\n', info, 23)
        self.assertTrue(joined['associated'] and joined['ipv4_lease'])
        hw.require_active(joined, connected=True)

    def test_radio_start_is_manual_and_one_shot(self):
        self.run_native('radio')
        quiet = 'header\nMODEM deferred=1\nAUDIO pcm=2 rate=48000 frames=4096 drained=1\n'
        self.assertTrue(hw.check_radio_start(quiet))
        active = quiet + """MODEM requested=manual
DRIVER group=modem count=2 errno=0
MODEM calibration_ram=1 driver=1
MODEM start_errno=0
MODEM started=1
MODEM ready=1
DRIVER group=wifi count=7 errno=0
MODEM running=1 rmtfs=1 interface=1
WIFI supplicant=1 scan=started
"""
        self.assertFalse(hw.check_radio_start(active))
        self.assertFalse(hw.check_radio_start(active+'MODEM running=1 rmtfs=1 interface=1\n'))
        guard = 'DRIVER group=ipa count=1 errno=0\nMODEM services=1 recovery=disabled\n'
        new = active.replace('MODEM start_errno=', guard+'MODEM start_errno=').replace(
            'MODEM ready=1', 'MODEM ready=1 ipa=1 wlfw=1')
        self.assertTrue(hw.check_radio_start(quiet, ipa=True))
        self.assertFalse(hw.check_radio_start(new, ipa=True))
        with self.assertRaises(ValueError):
            hw.check_radio_start(new)
        for bad in (active, new.replace(guard, ''), new.replace(guard, guard*2),
                    new.replace('recovery=disabled', 'recovery=enabled'),
                    new.replace('ipa=1', 'ipa=0'), new.replace('wlfw=1', 'wlfw=0'),
                    new+'MODEM failed=5\n', new+'DRIVER group=ipa count=1 errno=0\n',
                    quiet+'DRIVER group=ipa count=1 errno=0\n'):
            with self.assertRaises(ValueError):
                hw.check_radio_start(bad, ipa=True)
        for line in ('MODEM calibration_ram=1 driver=1', 'MODEM ready=1', 'WIFI listed=3',
                     'WIFI supplicant=1 scan=started', 'MODEM running=1 rmtfs=1 interface=1'):
            with self.subTest(early=line), self.assertRaises(ValueError):
                hw.check_radio_start(active.replace('MODEM started=1\n', line+'\nMODEM started=1\n'))
        for bad in (active.replace('MODEM requested=manual\n', ''),
                    active.replace('MODEM ready=1\n', ''), active.replace('AUDIO pcm=2', 'AUDIO pcm=1'),
                    active + 'MODEM requested=manual\n', active + 'MODEM failed=3\n',
                    active + 'MODEM running=0 rmtfs=1 interface=1\n',
                    active + 'DRIVER group=wifi count=7 errno=0\n',
                    active.replace('MODEM start_errno=0\n', ''), active.replace('start_errno=0', 'start_errno=1'),
                    active.replace('drained=1', 'drained=0'),
                    quiet + 'DRIVER group=wifi count=7 errno=0\n', quiet + 'WIFI listed=3\n',
                    quiet + 'MODEM calibration_ram=1 driver=1\n'):
            with self.assertRaises(ValueError):
                hw.check_radio_start(bad)

    def test_daily_tfa98xx_module_param(self):
        harness = r"""
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#ifndef SYS_finit_module
#define SYS_finit_module 273
#endif
static int calls;
static char seen[2][64];
static FILE *fake_fopen(const char *path, const char *mode) {
    assert(!strcmp(path, "/etc/modules.audio") && !strcmp(mode, "re"));
    FILE *f = tmpfile();
    assert(f);
    fputs("/modules/snd-soc-sdm845.ko\n/modules/snd-soc-tfa98xx.ko\n", f);
    rewind(f);
    return f;
}
static int fake_open(const char *path, int flags) {
    assert(flags == (O_RDONLY | O_CLOEXEC | O_NOFOLLOW));
    assert(!strcmp(path, "/modules/snd-soc-sdm845.ko") ||
           !strcmp(path, "/modules/snd-soc-tfa98xx.ko"));
    return 42;
}
static int fake_close(int fd) {
    assert(fd == 42);
    return 0;
}
static int fake_dprintf(int fd, const char *fmt, ...) {
    assert(fd == 1);
    (void)fmt;
    return 0;
}
static long fake_syscall(long num, int fd, const char *params, int flags) {
    assert(num == SYS_finit_module && fd == 42 && flags == 0 && calls < 2);
    assert(strlen(params) < sizeof seen[calls]);
    strcpy(seen[calls++], params);
    return 0;
}
#define fopen fake_fopen
#define open fake_open
#define close fake_close
#define dprintf fake_dprintf
#define syscall fake_syscall
#include "module_loader.h"
#undef syscall
#undef dprintf
#undef close
#undef open
#undef fopen
int main(void) {
    assert(modules("audio") == 1 && calls == 2);
    assert(!strcmp(seen[0], ""));
#ifdef WCN739_DAILY
    assert(!strcmp(seen[1], "pcm_no_constraint=1"));
#else
    assert(!strcmp(seen[1], ""));
#endif
    return 0;
}
"""
        for flags in ([], ['-DWCN739_DAILY=1']):
            with self.subTest(flags=flags), tempfile.TemporaryDirectory() as tmp:
                cfile = Path(tmp) / 'loader_test.c'
                exe = Path(tmp) / 'loader_test'
                cfile.write_text(harness)
                subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                                '-I', str(SRC), *flags, str(cfile), '-o', str(exe)],
                               check=True)
                subprocess.run([str(exe)], check=True)

    def test_daily_volte_generation_rejects_mixed_capabilities(self):
        import pr13_layer
        base_service = (
            b'BASEBAND listing=1 causes=1 gw=1 activation=1 rf=1 online=1 data=1\n'
            b'IMSD published=1\nBASEBAND baseband_tick\n'
        )
        dial_tokens = (b'VOICE dial=sent\n', b'PHONE audio=speaker\n', b'pcm_no_constraint=1')
        tel_tokens = (b'PrivacyOverride\0', b'Terminated\0')
        ohm_path = pr13_layer.BOARD_DIR + '/' + pr13_layer.OHM_RESOURCE
        info = dict(
            wifi=True, seconds=1800, wcn739='daily',
            desktop=True, mcompositor=True,
        )
        def make_tree(present, with_ohm, client_tokens):
            t = image.Tree()
            t.file('init', (
                b'/bin/load-pack HARDWARE session=1800 wifi=1\n'
                b'WCN739 stage=daily\nMOBILE_DESK ready=1\n'
            ))
            t.file('bin/mobile', b'mobile')
            t.file('bin/telephony', b'CreateWith\0' + b''.join(client_tokens))
            t.file('etc/nsswitch.conf', b'passwd: files\ngroup: files\nhosts: files dns\n')
            t.file('bin/hardware', base_service + b''.join(present))
            if with_ohm:
                t.file(ohm_path, b'[resource]\ndefault = accept\n')
            return t
        cases = (
            ((dial_tokens[0],), False, ()),
            ((dial_tokens[0], dial_tokens[1]), True, tel_tokens),
            ((), True, tel_tokens),
            (dial_tokens, False, tel_tokens),
            ((), False, tel_tokens),
            (dial_tokens, True, ()),
            (dial_tokens, True, (tel_tokens[0],)),
        )
        with patch.object(hw.rom, 'verify'), patch.object(hw.wcn739, 'stage', return_value='daily'):
            for present, with_ohm, client_tokens in cases:
                with self.subTest(present=present, with_ohm=with_ohm, client_tokens=client_tokens):
                    t = make_tree(present, with_ohm, client_tokens)
                    with self.assertRaisesRegex(ValueError, 'mixed daily VoLTE generation'):
                        hw.verify(t, Path('.'), info, {}, board_check=dict(overlay=True), overlay=True)

    def test_radio_free_pack_and_sound_server(self):
        self.assertNotIn(b'tcp', hw.PULSE)
        self.assertNotIn(b'auth-anonymous=yes', hw.PULSE)
        self.assertNotIn(b'alsa-source', hw.PULSE)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            tree, pins, info = self.sample(folder, False)
            tree.file('etc/wpa.conf', b'')
            with self.assertRaisesRegex(ValueError, 'calibration'):
                hw.verify(tree, folder, info, pins)
            tree.rows.pop('etc/wpa.conf')
            tree.rows.pop('etc/pulse/fajita.pa')
            tree.file('etc/pulse/fajita.pa', b'load-module module-native-protocol-tcp')
            with self.assertRaisesRegex(ValueError, 'sound'):
                hw.verify(tree, folder, info, pins)
