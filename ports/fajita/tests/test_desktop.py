"""Desktop assembly, readback identity and timing with no firmware or USB."""
from pathlib import Path
import re
import sys
import unittest
from replay_script import script
from unittest.mock import patch

def _keyboard_insert_display(text, when_ms, value):
    inserted = False
    number = 0
    out = []
    for line in text.splitlines():
        match = re.fullmatch(r'WM display_frame=\d+ ms=(\d+) display=([0-9a-f,]{20})', line)
        if match and not inserted and int(match.group(1)) > when_ms:
            out.append(f'WM display_frame={number} ms={when_ms} display={value}')
            number += 1
            inserted = True
        if match:
            out.append(f'WM display_frame={number} ms={match.group(1)} display={match.group(2)}')
            number += 1
        else:
            out.append(line)
    if not inserted:
        out.append(f'WM display_frame={number} ms={when_ms} display={value}')
    return '\n'.join(out) + '\n'


def _keyboard_drop_displays(text, dropped):
    number = 0
    out = []
    for line in text.splitlines():
        match = re.fullmatch(r'WM display_frame=(\d+) ms=\d+ display=[0-9a-f,]{20}', line)
        if match and int(match.group(1)) in dropped:
            continue
        if match:
            out.append(re.sub(r'^WM display_frame=\d+', f'WM display_frame={number}', line))
            number += 1
        else:
            out.append(line)
    return '\n'.join(out) + '\n'


SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))

import build
import apps_replay as apps
import launcher_grid
import desktop
import launcher
import probes
import message_bus
import desktop_replay as replay
import frame_time
import hardware
import receiver
import retail_pixels as pixels
import retail_ui as ui


class Desktop(unittest.TestCase):
    def test_player_samples_fractional_origin_after_premultiplication(self):
        pixel = bytes((255, 51, 5, 129))
        rows = bytes(160)+pixel+bytes(40*38*4-4)+bytes(160)
        expected = bytearray(84*62*3)
        for y in (8, 9):
            start = (84*y+22)*3
            expected[start:start+3] = bytes((64, 13, 1))
        self.assertEqual(pixels.player_control(rows, True), expected)
        self.assertNotEqual(pixels.player_control(rows, False), expected)
        with self.assertRaisesRegex(ValueError, 'bad player'):
            pixels.player_control(rows[:-1], True)
        with self.assertRaisesRegex(ValueError, 'PNG rows'):
            pixels.unfilter(bytes(193*48), 40, 40, 4)

    def test_guide_samples_from_native_origin_and_rejects_a_blank_tile(self):
        rgb = bytes(v for y in range(240) for x in range(427) for v in (x//256, x%256, y))
        for x, y, column in ((16, 112, 171), (256, 112, 170), (16, 250, 171)):
            tile = pixels.thumbnail(rgb, x, y)
            self.assertEqual(len(tile), 216*121*3)
            self.assertEqual(tile[86*3:87*3], bytes((0, column, 0)))
            self.assertEqual(tile[-3:], bytes((1, 170, 237)))
        with self.assertRaisesRegex(ValueError, 'source size'):
            pixels.thumbnail(rgb[1:], 16, 112)
        blank = bytes(480*854*3)
        # Even a mistaken full-page pin cannot legitimise missing art.
        with patch.dict(replay.REGIONS, guide=((0, 0, 480, 854), ui.sha(blank))):
            with self.assertRaisesRegex(ValueError, 'wrong guide tile'):
                replay.check_render('guide', blank)

    def test_decode_rgb_filters_and_reject_changes_before_parsing(self):
        self.assertEqual(pixels.unfilter(bytes((1, 60, 0, 254, 2, 12, 5)), 2, 1, 3),
                         bytes((60, 0, 254, 62, 12, 3)))
        with self.assertRaisesRegex(ValueError, 'filter'):
            pixels.unfilter(bytes((5, 0, 0, 0)), 1, 1, 3)
        with self.assertRaisesRegex(ValueError, 'changed'):
            pixels.decode(b'wrong', '0'*64, 427, 240, 3)

    def test_native_home_uses_original_launch_timeout(self):
        from types import SimpleNamespace
        base = desktop.HOME_STYLE
        files = {base+'libmeegotouchhome.css': b'@import "custom.css";',
                 base+'libmeegotouchhome-default.css': b'launch-timeout: 5000;'}
        tree = SimpleNamespace(rows=files, resolve=lambda key: files.get(key, b''))
        desktop.check_home_style(tree)
        files[base+'custom.css'] = b'LauncherButtonStyle { launch-timeout: 600; }'
        with self.assertRaises(ValueError):
            desktop.check_home_style(tree)
        del files[base+'custom.css']
        files[base+'libmeegotouchhome-default.css'] = b'launch-timeout: 600;'
        with self.assertRaises(ValueError):
            desktop.check_home_style(tree)

    def test_system_info_activation_drops_only_the_pinned_root_directive(self):
        self.assertIn(desktop.SYSINFO, desktop.PINS)
        self.assertIn(desktop.INFO_BUS, message_bus.SYSTEM_NAMES)
        self.assertNotIn(desktop.INFO_BUS, desktop.SERVICES)
        self.assertEqual('/'+desktop.INFO_SERVICE, desktop.INFO_SOURCE)
        self.assertEqual(desktop.MODEL_VALUE, b'/component/product-name=OnePlus 6T\n')
        sample = b'[D-BUS Service]\nName=test\nExec=/test\nUser=root\n'
        self.assertRaises(ValueError, desktop.info_service, sample)
        with patch.object(desktop, 'INFO_DIGEST', desktop.sha(sample)):
            self.assertEqual(desktop.info_service(sample), sample.removesuffix(b'User=root\n'))
            self.assertRaises(ValueError, desktop.info_service, sample.replace(b'/test', b'/other'))
        with patch.object(desktop, 'INFO_DIGEST', desktop.sha(b'User=other\n')):
            self.assertRaises(ValueError, desktop.info_service, b'User=other\n')

    def test_separate_offline_replay(self):
        info = dict(bytes=123, seconds=150, wifi=False, retail_ui=True, mcompositor=True, desktop=True, sha256='2'*64)
        meta = dict(page_flip=True, card_cache=True, card_filter=True, card_worker=True,
                    hardware=info, mode='ui-check', keyboard=True, organiser=True, system_ui=True,
                    ams641rw=True, chinese=True, desktop_check=True)
        self.assertTrue(ui.mode(meta))
        ram = meta | dict(kernel_release=ui.linux739.RELEASE)
        self.assertTrue(ui.mode(meta | dict(trace_version=1)))
        self.assertTrue(ui.mode(ram | dict(trace_version=1)))
        self.assertTrue(ui.mode(ram | dict(trace_version=2)))
        for bad in (meta | dict(trace_version=2), ram | dict(trace_version=True),
                    ram | dict(trace_version=3), ram | dict(trace_version=2, performance=True)):
            with self.subTest(trace=bad), self.assertRaises(ValueError):
                ui.mode(bad)
        self.assertEqual(hardware.launch_mode(meta), 'ui-check')
        daily = dict(meta)
        daily['apps_check'] = daily.pop('desktop_check')
        self.assertTrue(ui.mode(daily))
        self.assertEqual(hardware.launch_mode(daily), 'ui-check')
        for bad in (meta | dict(mode='panel'), meta | dict(chinese=False), meta | dict(desktop_check=1),
                    meta | dict(hardware=info | dict(wifi=True)), meta | dict(hardware=info | dict(seconds=1800)),
                    meta | dict(hardware=info | dict(desktop=0)), meta | dict(hardware={'desktop': True}),
                    meta | dict(hardware=info | dict(usb_network=True)), meta | dict(apps_check=True),
                    daily | dict(apps_check=1), daily | dict(mode='panel')):
            with self.subTest(meta=bad), self.assertRaises(ValueError):
                ui.mode(bad)
        for service in desktop.SERVICES:
            rule = f'<allow own="{service}"/>'.encode()
            self.assertNotIn(rule, build.session_bus(True, True))
            self.assertEqual(build.session_bus(True, True, extended=True).count(rule), 1)
        self.assertFalse(set(ui.LATE) & set(desktop.LATE))
        calendar = 'usr/share/themes/blanco/meegotouch/images/calendar/meegotouch-calendar-'
        backgrounds = {calendar+prefix+'monthgrid-background-portrait.png' for prefix in ('', 'datepicker-')}
        self.assertTrue(backgrounds <= desktop.LATE.keys())
        for path, record in desktop.LATE.items():
            if path in desktop.OFFICE_FILES:
                self.assertTrue(path.startswith(('lib/', 'usr/lib/kde4/', 'usr/lib/office-tools/viewer/')))
            elif path in desktop.QUICK_FILES:
                self.assertTrue(path.startswith(('lib/', 'usr/lib/gstreamer-0.10/', 'usr/lib/qt4/imports/Qt/labs/')) or path in {
                    'usr/bin/call-history', 'usr/bin/messaging-ui', 'usr/bin/camera-ui',
                    'usr/bin/grob', 'usr/bin/QtWebProcess'})
            elif path in desktop.MUSIC_FILES:
                self.assertTrue(path.startswith(('lib/', 'usr/lib/gstreamer-0.10/')) or path in {
                    'usr/bin/music-suite', 'usr/bin/qmafw-dbus-wrapper',
                    'usr/lib/qmafw-plugin/libqmafw-gst-renderer-plugin.so',
                    'usr/share/qmafw/mafw-gst-renderer-plugin.conf'})
            else:
                self.assertTrue(path.startswith(('lib/', 'usr/share/userguide/contents/images/')) or path in backgrounds)
            self.assertRegex(record['sha256'], r'^[0-9a-f]{64}$')
            self.assertGreater(record['size'], 0)

    def test_desktop_services_in_finished_capture(self):
        index = 'EXIT music-index=0\n'
        feed = 'EXIT events=0\n'
        policy = 'POLICY input=1 manager=1 context=1\n'
        done = policy + index
        ui.check_desktop_services(policy, fixtures=False)
        ui.check_desktop_services(done, fixtures=True)
        ui.check_desktop_services(done + 'EXIT media-service=0\n', fixtures=True)
        for bad in (done, policy + feed, done + feed):
            with self.subTest(text=bad), self.assertRaises(ValueError):
                ui.check_desktop_services(bad, fixtures=False)
        for bad in (policy, index, feed, feed + index, done + feed, done + 'EXIT ohmd=1\n',
                    done + 'GPU volume_frames=0\n', done + 'CONTROLS volume_steps=1\n',
                    done + 'CONTROLS volume_keys=1\n',
                    done.replace('manager=1', 'manager=0'), done + 'EXIT qmkeyd2=0\n', done.replace('index=0', 'index=1'),
                    done + 'EXIT gallery-index=0\n', done + 'EXIT tracker-miner-fs=0\n',
                    done + 'EXIT media-service=1\n', done + 'EXIT tracker-store=139\n'):
            with self.subTest(text=bad), self.assertRaises(ValueError):
                ui.check_desktop_services(bad, fixtures=True)

    def test_desktop_failure_identifies_the_original_service_and_status(self):
        policy = 'POLICY input=1 manager=1 context=1\nEXIT media-service=0\n'
        for name, status in (('tracker-store', 139), ('tracker-miner-fs', 0), ('media-service', 1)):
            with self.subTest(service=name), self.assertRaisesRegex(
                    ValueError, f'^{name} exited with status {status}$'):
                ui.check_desktop_services(policy + f'EXIT {name}={status}\n', fixtures=False)
        for status in ('', '00', '0 trailing text', 'untrusted'):
            with self.subTest(status=status), self.assertRaisesRegex(
                    ValueError, '^invalid media-service exit status$'):
                ui.check_desktop_services(policy + f'EXIT media-service={status}\n', fixtures=False)

    def test_desktop_clients_must_have_pinned_service_and_desktop_entries(self):
        services = {'office-tools': 'officetools', 'feedreader': 'FeedReader', 'search': 'maemo.meegotouch.ContentSearch', 'music-suite': 'musicsuite', 'camera-ui': 'maemo.CameraService',
                    'call-history': 'telephony.callhistory', 'video-suite': 'videosuite', 'accounts-ui': 'AccountsUI'}
        for app in desktop.APPS:
            desktop_name = {'accounts-ui': 'accountsui', 'fenix': 'mail'}.get(app, app)
            self.assertIn('usr/share/applications/'+desktop_name+'.desktop', launcher.ENTRIES)
            service = 'usr/share/dbus-1/services/com.nokia.'+services.get(app, app)+'.service'
            self.assertIn(service, launcher.ENTRIES)
            self.assertIn('usr/bin/'+('grob' if app == 'browser' else app), launcher.APPS)

    def test_desktop_driver_and_diagnostic_client_cannot_substitute_for_each_other(self):
        panel = 'PANEL controls=ready\n'
        settings = 'EXIT settings-check=0\n'
        self.assertEqual(hardware.control_reply(panel, desktop=True), dict(panel_controls=True))
        for bad in ('', panel*2, panel+'EXIT settings-check=2\n', panel+settings, settings,
                    panel.replace('ready', 'error')):
            with self.subTest(reply=bad), self.assertRaises(ValueError):
                hardware.control_reply(bad, desktop=True)
        self.assertEqual(hardware.control_reply(settings, desktop=False), dict(settings_check=True))
        self.assertFalse(hardware.control_reply('', desktop=False)['settings_check'])
        with self.assertRaises(ValueError):
            hardware.control_reply(panel+settings, desktop=False)

    def test_shortcut_order_and_translucent_edge_rounding(self):
        home = bytearray(480*854*3)
        bar = bytearray(len(home))
        for index, role in enumerate(launcher_grid.SHORTCUT_ROLES):
            x, y, width, height = launcher_grid.icon_box(role)
            for row in range(height):
                source = ((y+row)*480+x)*3
                dest = ((734+row)*480+20+120*index)*3
                home[source:source+width*3] = bytes([40+20*index])*width*3
                bar[dest:dest+width*3] = bytes([41+20*index])*width*3
        apps.check_shortcuts(home, bar)
        for x in (20, 140, 260, 380):
            changed = bar.copy()
            changed[(734*480+x)*3] += 1
            with self.assertRaises(ValueError):
                apps.check_shortcuts(home, changed)
        with self.assertRaises(ValueError):
            apps.check_shortcuts(home, bar[3:]+bytes(3))

    def test_quick_launch_targets_are_real_offline_apps(self):
        self.assertEqual(desktop.SHORTCUTS, {
            'etc/xdg/meegotouchhome-nokia/applications/quicklaunchbar%d.desktop' % i:
                '/usr/share/applications/%s.desktop' % name
            for i, name in enumerate(('call-history', 'messaging-ui', 'camera-ui', 'browser'))
        })
        self.assertEqual(apps.ROLES['quick'], 'clock')

    def test_keyboard_checks_the_original_clients_independently(self):
        settled = 'fe474747,fd0f0f0f,fa000000'
        black = 'ff000000,ff000000,ff000000'
        transparent = '00000000,00000000,00000000'
        old = 'b0b1b1,b0b1b1,f3f3f3'
        done = 'e0e1e2,e0e1e2,e0e1e2'
        early = '030303,1c1c1c,f3f3f3'
        mid = '474747,101010,050505'
        final = '484848,111111,040404'
        map_ms = 30270
        key_frames = [
            (30270, 'ff000000,ff000000,ff000000'),
            (30351, '00000000,00000000,00000000'),
            (30480, '00000000,02000000,00000000'),
            (30496, '00000000,ff282828,00000000'),
            (30513, '01000000,ff1c1c1c,00000000'),
            (30530, 'fa000000,ff1c1c1c,00000000'),
            (30829, settled),
        ]
        book_frames = [
            (30270, done), (30342, 'dcddde,dcddde,e2e3e3'),
            (30369, 'd8d9da,d8d9da,e3e4e5'), (30396, 'd2d3d4,d2d3d4,e5e6e7'),
            (30430, 'cccdce,cccdce,e8e8e9'), (30463, 'c8c8c9,c8c8c9,eaeaeb'),
            (30480, 'c1c2c2,c1c2c2,ececed'), (30513, 'bdbdbd,bdbdbd,eeeeef'),
            (30530, 'b9b9ba,b9b9ba,f0f0f1'), (30562, 'b3b3b4,b3b3b4,f2f2f2'),
            (30579, old), (31866, 'b3b3b4,b3b3b4,f1f2f2'),
            (31883, 'bbbbbc,bbbbbc,efeff0'), (31907, 'bebebf,bebebf,edeeee'),
            (31928, 'c3c3c4,c3c3c4,ebeced'), (31950, 'c7c8c8,c7c8c8,eaebeb'),
            (31973, 'cccccd,cccccd,e8e9ea'), (31996, 'cfd0d0,cfd0d0,e7e7e8'),
            (32016, 'd3d4d5,d3d4d5,e5e6e7'), (32036, 'd7d8d9,d7d8d9,e3e4e5'),
            (32056, 'dbdcdd,dbdcdd,e2e3e4'), (32075, 'dfe0e1,dfe0e1,e0e1e2'),
            (32094, done),
        ]
        display_frames = [
            (30270, done), (30351, 'dcddde,dcddde,e2e3e3'),
            (30380, 'd8d9da,d8d9da,e3e4e5'), (30430, 'd2d3d4,d2d3d4,e5e6e7'),
            (30463, 'cccdce,cccdce,e8e8e9'), (30480, 'c8c8c9,c8c8c9,eaeaeb'),
            (30496, 'c8c8c9,c6c6c7,eaeaeb'), (30513, 'c1c2c2,282828,ececed'),
            (30530, 'bcbcbc,1c1c1c,eeeeef'), (30546, '040404,1c1c1c,eeeeef'),
            (30562, '040404,1c1c1c,f0f0f1'), (30579, '040404,1c1c1c,f2f2f2'),
            (30596, early), (30843, mid),
            (31960, '484848,101010,050505'), (32002, '484848,111111,050505'),
            (32023, '484848,111111,040505'), (32042, final),
        ]
        sample_data = [
            (30818, 'fa000000,ff1c1c1c,00000000', old, early),
            (31302, settled, old, mid),
            (31523, settled, old, mid),
            (31740, settled, old, mid),
            (31907, settled, 'bebebf,bebebf,edeeee', mid),
            (32100, settled, done, final),
            (32415, settled, done, final),
            (35139, settled, done, final),
        ]
        def report(keys=key_frames, books=book_frames, displays=display_frames,
                   samples=sample_data, map_at=map_ms):
            lines = [f'WM key_map window=1000002 ms={map_at}']
            lines += [f'WM key_frame={i} ms={ms} keys={value}'
                      for i, (ms, value) in enumerate(keys)]
            lines += [f'WM key_paint ms={keys[2][0]} keys={keys[2][1]}']
            lines += [f'WM key_settled ms={keys[-1][0]} keys={keys[-1][1]}']
            lines += [f'WM book_frame={i} ms={ms} book={value}'
                      for i, (ms, value) in enumerate(books)]
            lines += [f'WM book_settled ms={books[-1][0]} book={books[-1][1]}']
            lines += [f'WM display_frame={i} ms={ms} display={value}'
                      for i, (ms, value) in enumerate(displays)]
            lines += [f'WM key_edge={i} ms={ms} keys={k} book={b} display={d}'
                      for i, (ms, k, b, d) in enumerate(samples, 1)]
            return '\n'.join(lines) + '\n'
        base = report()
        replay.check_keyboard_sources(base)
        # A different tick leaves the shadow over the first probe.
        # Preserve all eight fixed observations and the unmodified RGB
        # over the changing Contacts indicator.
        moving = '88141414,ff1c1c1c,00000000'
        alternate = key_frames[:-2] + [(30546, moving), key_frames[-1]]
        panels = display_frames[:9] + [
            (30546, 'b8b8b9,1c1c1c,f0f0f1'),
            (30562, '616161,1c1c1c,f0f0f1'),
            (30579, '5e5e5f,1c1c1c,f2f2f2'),
            (30596, '5d5d5d,1c1c1c,f3f3f3')] + display_frames[13:]
        still = panels[12][1]
        case = report(keys=alternate, displays=panels,
                      samples=[(30818, moving, old, still)] + sample_data[1:])
        with self.assertRaisesRegex(ValueError, 'missing original composited'):
            replay.check_keyboard_sources(case)
        # First nonzero shadow row at y=545. At 5/16 interpolation
        # the last ramp pixel at y=553 is 0x88141414. The keyboard
        # and the two remaining probes all translate by seven rows.
        gradient = ['01000000', '02000000', '05000000', '0a000000', '12000000',
                    '1d000000', '2b000000', '41000000', '88141414']
        def strip(col):
            result = []
            for y in range(33):
                if col == 1:
                    pixel, base, rgb = 'ff1c1c1c', 'b0b1b1', '1c1c1c'
                else:
                    r = y+(17 if col == 0 else 0)-25
                    pixel = '00000000' if r < 0 else gradient[r] if r < 9 else 'fa000000'
                    base = 'b0b1b1' if col == 0 else 'f3f3f3'
                    a, *channels = bytes.fromhex(pixel)
                    rgb = bytes((v*a + b*(255-a) + 127)//255
                                for b, v in zip(bytes.fromhex(base), channels)).hex()
                result.append(pixel+base+rgb)
            return result

        bands = [strip(i) for i in range(3)]
        def attachment(data):
            return ''.join(f'WM KS 12 30596 {i} {"".join(row)}\n' for i, row in enumerate(data))

        proof = attachment(bands)
        replay.check_keyboard_sources(case+proof)
        # When Contacts finishes fading after Maliit's penultimate slide
        # frame (key_ms < book_ms: stamp-key=63 > 50, stamp-book=17 <= 50),
        # the band passes when the slide frame composited within 50 ms.
        earlier_key = case.replace('key_frame=5 ms=30546', 'key_frame=5 ms=30533')
        replay.check_keyboard_sources(earlier_key+proof)
        # Conversely, when Contacts finishes before Maliit's penultimate slide
        # frame (book_ms < key_ms: stamp-book=66 > 50, stamp-key=17 <= 50),
        # the band lag is measured from Maliit (17 ms <= 50 ms), not Contacts.
        book_first = book_frames[:7] + [
            (30496, 'bdbdbd,bdbdbd,eeeeef'), (30513, 'b9b9ba,b9b9ba,f0f0f1'),
            (30520, 'b3b3b4,b3b3b4,f2f2f2'), (30530, old)] + book_frames[11:]
        key_later = key_frames[:-2] + [(30579, moving), key_frames[-1]]
        panels_later = display_frames[:8] + [
            (30530, 'b8b8b9,1c1c1c,f0f0f1'),
            (30546, 'afb0b0,1c1c1c,f3f3f3'),
            (30596, still)] + display_frames[13:]
        proof_later = ''.join(f'WM KS 10 30596 {i} {"".join(row)}\n'
                              for i, row in enumerate(bands))
        replay.check_keyboard_sources(
            report(keys=key_later, books=book_first, displays=panels_later,
                   samples=[(30818, moving, old, still)] + sample_data[1:]) + proof_later)
        # End-to-end 50 / 51 ms boundary for the first exact composite of
        # Maliit's penultimate slide frame (key_ms=30533, stamp=30596).
        # The frame at 30558 uses an interpolated Contacts background, so it
        # does not count as an exact composite.
        key_comp = key_frames[:-2] + [(30533, moving), key_frames[-1]]
        for comp_ms, should_pass in ((30583, True), (30584, False)):
            panels_comp = panels[:10] + [
                (30558, '606060,1c1c1c,f1f1f1'),
                (comp_ms, '5e5e5f,1c1c1c,f2f2f2'),
                (30596, still)] + panels[13:]
            comp_case = report(keys=key_comp, displays=panels_comp,
                               samples=[(30818, moving, old, still)] + sample_data[1:]) + proof
            with self.subTest(first_exact_composite_lag=comp_ms - 30533):
                if should_pass:
                    replay.check_keyboard_sources(comp_case)
                else:
                    with self.assertRaisesRegex(ValueError, 'late keyboard band'):
                        replay.check_keyboard_sources(comp_case)
        # End-to-end 50 / 51 ms boundary on band lag after max(key_ms, book_ms).
        lag_keys = [
            (30270, 'ff000000,ff000000,ff000000'),
            (30351, '00000000,00000000,00000000'),
            (30450, '00000000,02000000,00000000'),
            (30496, '00000000,ff282828,00000000'),
            (30513, '01000000,ff1c1c1c,00000000'),
            (30545, moving),
            (30615, settled),
        ]
        lag_books = book_frames[:9] + [
            (30538, 'b3b3b4,b3b3b4,f2f2f2'), (30545, old),
            (30605, 'b3b3b4,b3b3b4,f1f2f2')] + book_frames[12:]
        lag_samples = [
            (30818, settled, 'b3b3b4,b3b3b4,f1f2f2', mid),
            (31302, settled, 'b3b3b4,b3b3b4,f1f2f2', mid),
            (31523, settled, 'b3b3b4,b3b3b4,f1f2f2', mid),
            (31740, settled, 'b3b3b4,b3b3b4,f1f2f2', mid),
        ] + sample_data[4:]
        for stamp, should_pass in ((30595, True), (30596, False)):
            lag_panels = panels[:10] + [
                (30562, '5e5e5f,1c1c1c,f2f2f2'),
                (30580, '5e5e5f,1c1c1c,f1f2f2'),
                (stamp, still),
                (30618, mid)] + panels[14:]
            lag_proof = ''.join(f'WM KS 12 {stamp} {i} {"".join(row)}\n'
                                for i, row in enumerate(bands))
            lag_case = report(keys=lag_keys, books=lag_books, displays=lag_panels,
                              samples=lag_samples) + lag_proof
            with self.subTest(band_lag=stamp - 30545):
                if should_pass:
                    replay.check_keyboard_sources(lag_case)
                else:
                    with self.assertRaisesRegex(ValueError, 'late keyboard band'):
                        replay.check_keyboard_sources(lag_case)
        # An additional slide frame after the band timestamp means the band
        # does not reflect the last painted source.
        not_last_keys = key_frames[:-2] + [
            (30546, moving), (30610, 'ff474747,fd0f0f0f,fa000000'), (30630, settled)]
        not_last_panels = panels[:13] + [(30634, mid)] + panels[14:]
        not_last_case = report(keys=not_last_keys, displays=not_last_panels,
                               samples=[(30818, settled, old, mid)] + sample_data[1:])
        with self.assertRaisesRegex(ValueError, 'late keyboard band'):
            replay.check_keyboard_sources(not_last_case+proof)
        # Alpha 251 also produces 030303 on this background. A
        # different source at either end of the four rows must fail.
        for row in (20, 23):
            shifted = [band.copy() for band in bands]
            shifted[0][row] = 'fb000000b0b1b1030303'
            with self.assertRaisesRegex(ValueError, 'translated Maliit edge'):
                replay.check_keyboard_sources(case+attachment(shifted))
        for damaged in (proof+proof, attachment(bands[:2]), proof.replace('30596', '30597'),
                        proof.replace('KS 12', 'KS 11'), proof.replace(' 2 ', ' 1 '),
                        proof.replace('88141414', '8814141', 1)):
            with self.assertRaisesRegex(ValueError, 'keyboard band'):
                replay.check_keyboard_sources(case+damaged)
        for i, row, channel in ((0, 16, 1), (1, 16, 9), (2, 16, 15), (2, 25, 0),
                                (0, 11, 1), (2, 31, 1), (0, 20, 1), (0, 23, 16),
                                (1, 22, 9), (1, 22, 15), (2, 23, 15)):
            altered = [band.copy() for band in bands]
            raw = list(altered[i][row])
            raw[channel] = '0' if raw[channel] != '0' else '1'
            altered[i][row] = ''.join(raw)
            with self.subTest(strip=i, row=row, channel=channel), self.assertRaises(ValueError):
                replay.check_keyboard_sources(case+attachment(altered))
        # Emit the same observations in the order used by this fixture.
        # Keep the historical text checks, including all negative cases below.
        compact = base
        for kind, field, rows in (('B', 'book', book_frames), ('D', 'display', display_frames)):
            for i, (ms, rgb) in enumerate(rows):
                compact = compact.replace(f'WM {field}_frame={i} ms={ms} {field}={rgb}\n',
                                          f'WM K{kind} {i} {ms} {rgb}\n')
        for i, (ms, keys, book, display) in enumerate(sample_data, 1):
            compact = compact.replace(
                f'WM key_edge={i} ms={ms} keys={keys} book={book} display={display}\n',
                f'WM KE {i} {ms} {keys} {book} {display}\n')
        self.assertLess(len(compact), len(base))
        self.assertEqual(replay._keyboard_report(compact), base)
        diagnostic = 'WM KDIAG 448\n'
        self.assertEqual(replay._keyboard_report(diagnostic + compact), diagnostic + base)
        self.assertEqual(replay._keyboard_report(diagnostic + base), diagnostic + base)
        replay.check_keyboard_sources(compact)
        for damaged in (compact + 'WM display_frame=0 ms=30000 display=' + early + '\n',
                        compact + 'WM KB 1 30100 000000,000000\n',
                        compact + 'WM KE 9 35150\n',
                        compact.replace('WM KD 1 ', 'WM KD 2 ', 1),
                        compact.replace('WM KE 8 ', 'WM KE 7 ', 1),
                        compact.replace(f'WM KB 0 {book_frames[0][0]} ', 'WM KB 0 123 ', 1),
                        compact.replace(f'WM KE 8 {sample_data[-1][0]} {settled}',
                                        f'WM KE 8 {sample_data[-1][0]} {black}', 1)):
            self.assertNotEqual(compact, damaged)
            with self.assertRaises(ValueError):
                replay.check_keyboard_sources(damaged)
        # A 16 ms display sample can be missed between two recorded edges;
        # the surrounding source and background states must still explain
        # the whole held interval without a liveness witness.
        skipped_display = [item for item in display_frames if item[0] != 30530]
        replay.check_keyboard_sources(report(displays=skipped_display))
        # The early keyboard state can still show the previous Contacts
        # background (f2f2f2 was recorded at 30562 and is superseded within
        # the 25 ms bound at 30579); the source and background are valid.
        early_display = sorted(display_frames + [(30580, '030303,1c1c1c,f2f2f2')])
        replay.check_keyboard_sources(report(displays=early_display))
        # A fixed sample taken just before the display catches up to the
        # settled source is accepted when the next recorded display frame
        # shows that source over the sampled background.
        lag_keys = key_frames[:-1] + [(30815, settled)]
        lag_samples = list(sample_data)
        lag_samples[0] = (30818, settled, old, early)
        replay.check_keyboard_sources(report(keys=lag_keys, samples=lag_samples))
        # A forged intermediate frame must not hide behind a skipped display
        # interval: the display frame that showed the real source is left
        # unexplained by every remaining source and background state.
        forged_mid = list(key_frames)
        forged_mid[3] = (30496, '00000000,ff404040,00000000')
        with self.subTest(forged='intermediate'), self.assertRaises(ValueError):
            replay.check_keyboard_sources(report(keys=forged_mid))
        # Fixed samples may land on the original slide frame, on the settled
        # keyboard after the early composite, or on an intermediate fade.
        settled_sample = list(sample_data)
        settled_sample[0] = (30844, settled, old, mid)
        replay.check_keyboard_sources(report(samples=settled_sample))
        fade_sample = list(sample_data)
        fade_sample[4] = (31960, settled, 'c7c8c8,c7c8c8,eaebeb',
                          '484848,101010,050505')
        replay.check_keyboard_sources(report(samples=fade_sample))
        # Wrong keyboard window states at the first fixed sample.
        for bad_keys in (black, transparent, 'ff00ff00,ffff0000,ff0000ff',
                         'ef000000,ff1c1c1c,00000000'):
            bad_keys_report = base.replace(
                f'WM key_frame=5 ms=30530 keys=fa000000,ff1c1c1c,00000000\n',
                f'WM key_frame=5 ms=30530 keys={bad_keys}\n').replace(
                f'ms=30818 keys=fa000000,ff1c1c1c,00000000 ', f'ms=30818 keys={bad_keys} ')
            with self.subTest(sample_key=bad_keys), self.assertRaises(ValueError):
                replay.check_keyboard_sources(bad_keys_report)
        # Source animation frames must stay inside the original Maliit phase,
        # alpha progression, palette and compositing relationship.
        bad_keys = [
            key_frames[:2] + [(key_frames[2][0], settled)],
            key_frames[:-1] + [(map_ms + 200, settled)],
            key_frames[:-1] + [(map_ms + 1200, settled)],
            key_frames[:2] + [(map_ms + 500, key_frames[2][1])] + key_frames[3:],
            key_frames[:4] + [(30513, key_frames[4][1]),
                              (30520, key_frames[4][1])] + key_frames[5:],
            key_frames[:4] + [(30520, '00000000,011c1c1c,00000000')] + key_frames[5:],
            key_frames[:4] + [(30520, 'ff404040,ff404040,ff404040')] + key_frames[5:],
            key_frames[:4] + [(30520, 'ff808080,ff808080,ff808080')] + key_frames[5:],
            key_frames[:2] + [(30360, black)] + key_frames[2:],
        ]
        for index, keys in enumerate(bad_keys):
            with self.subTest(animation=index), self.assertRaises(ValueError):
                replay.check_keyboard_sources(report(keys=keys))
        # First fixed sample and its recorded key frame share the same forgery.
        for bad_keys in (black, transparent, 'ff00ff00,ffff0000,ff0000ff'):
            forged = list(key_frames)
            forged[5] = (forged[5][0], bad_keys)
            forged_samples = list(sample_data)
            forged_samples[0] = (forged_samples[0][0], bad_keys, old, early)
            with self.subTest(forged=bad_keys), self.assertRaises(ValueError):
                replay.check_keyboard_sources(report(keys=forged, samples=forged_samples))
        shifted = [(ms + 650, k, b, d) for ms, k, b, d in sample_data]
        mutated_samples = [
            [(ms, ('fe474748,fd0f0f0f,fa000000' if k == settled else k), b, d)
             for ms, k, b, d in sample_data],
            [(ms, k, ('e0e1e1,e0e1e2,e0e1e2' if b == done else b), d)
             for ms, k, b, d in sample_data],
            [(ms, k, b, ('484848,101010,040404' if d == final else d))
             for ms, k, b, d in sample_data],
            [(30818, 'fb000000,ff1c1c1c,0e000000', old, early)] + sample_data[1:],
            [(30818, settled, old, early)] + sample_data[1:],
            sample_data[:1] + [(31302, settled, old, early)] + sample_data[2:],
            sample_data[:5] + [(32100, settled, done, mid)] + sample_data[6:],
        ]
        bad_reports = [
            '', base + base,
            *[report(samples=values) for values in mutated_samples],
            report(samples=shifted), report(samples=sample_data[:-1]),
            report(samples=sample_data + [sample_data[-1]]),
            base.replace(f'WM key_map window=1000002 ms={map_ms}\n', ''),
            base.replace(f'WM key_map window=1000002 ms={map_ms}\n',
                         f'WM key_map window=1000002 ms={map_ms}\n'
                         f'WM key_map window=1000002 ms={map_ms + 1}\n'),
            base.replace(f'ms={map_ms}\n', 'ms=31090\n', 1),
            base.replace('WM key_frame=2 ms=30480 keys=00000000,02000000,00000000\n', ''),
            base.replace('WM key_paint ms=30480 keys=00000000,02000000,00000000\n', ''),
            base.replace(f'WM key_settled ms=30829 keys={settled}\n', ''),
            base.replace(f'WM book_settled ms=32094 book={done}\n', ''),
            base.replace('WM key_map window=1000002 ms=30270\n',
                         'WM key_map window=1000002 ms=30270\n'
                         'WM key_map window=1000002 ms=30271\n'),
            # Wrong slide duration and contact background completion time.
            report(keys=[key_frames[0], key_frames[1]] +
                         [(30585, key_frames[2][1]), (30590, key_frames[3][1]),
                          (30595, key_frames[4][1]), (30600, key_frames[5][1]),
                          (30610, settled)]),
            report(books=book_frames[:-1] + [(map_ms + 1400, done)]),
            # Composited edge regressions and wrong transitions.
            report(displays=[(30270, done), (30351, 'dcddde,dcddde,e2e3e3'),
                             (30596, early), (30843, final), (31960, mid)]),
            report(displays=[(30270, done), (30351, 'dcddde,dcddde,e2e3e3'),
                             (30596, early), (32042, final)]),
            report(displays=[(30270, done), (30351, 'dcddde,dcddde,e2e3e3'),
                             (30596, early), (30843, mid),
                             (31960, '484848,101010,050505'),
                             (32002, '484848,0f0f0f,050505'),
                             (32042, final)]),
            report(displays=[(30270, done), (30351, 'ff0000,1c1c1c,f3f3f3'),
                             (30596, early), (30843, mid),
                             (31960, '484848,101010,050505'),
                             (32042, final)]),
            report(displays=[(30270, done), (30351, 'dcddde,dcddde,e2e3e3'),
                             (30596, early), (30650, '999999,1c1c1c,808080'),
                             (30843, mid), (31960, '484848,101010,050505'),
                             (32042, final)]),
            report(displays=[(30270, done), (30596, early), (30843, mid),
                             (31960, '484848,101010,050505'), (32042, final)]),
            report(displays=[(30270, done), (30351, 'dcddde,dcddde,e2e3e3'),
                             (30596, early), (30843, mid),
                             (31960, '484848,101010,050505'),
                             (32042, final), (32100, mid)]),
            # Contacts background outside its original transition range.
            report(books=[book_frames[0], (30342, old),
                          (30579, 'ffff00,ffff00,ffff00'), (32094, done)]),
        ]
        for index, bad in enumerate(bad_reports):
            with self.subTest(case=index), self.assertRaises(ValueError):
                replay.check_keyboard_sources(bad)

    def test_contact_form_requires_both_header_and_keyboard(self):
        canvas = bytearray(480*854*3)
        canvas[523*1440:536*1440] = replay.pixels.keyboard_shadow((224, 225, 226))
        header = ui.sha(replay.crop(canvas, 0, 36, 460, 204))
        keys = ui.sha(canvas[537*1440:])
        with patch.dict(replay.REGIONS, form=((0, 36, 460, 204), header)), \
                patch.object(replay.pixels, 'CONTACT_EDGE', ui.sha(canvas[536*1440:537*1440])), \
                patch.dict(replay.COMPOSITED_KEYS, form=keys):
            replay.check_render('form', canvas)
            for row in (50, 523, 526, 535, 536, 537, 596):
                changed = canvas.copy()
                changed[row*1440] = 1
                with self.assertRaises(ValueError):
                    replay.check_render('form', changed)

    def test_status_rows_are_bound_to_the_session(self):
        flight = bytes(480*854*3)
        disconnected = bytearray(flight)
        disconnected[250*1440] = 1
        with patch.dict(replay.SLIDERS, menu=ui.sha(flight[36*1440:202*1440]),
                        muted=ui.sha(flight[36*1440:202*1440])), \
                patch.object(replay, 'CONNECTIONS', ui.sha(flight[202*1440:382*1440])), \
                patch.object(replay, 'DISCONNECTED', ui.sha(disconnected[202*1440:382*1440])), \
                patch.object(replay, 'SHADED_HOME', ui.sha(flight[382*1440:])):
            for check, label in ((replay.check_render, 'menu'), (apps.check_render, 'muted')):
                for configured, frame in ((True, disconnected), (False, flight)):
                    check(label, frame, configured=configured)
                    with self.assertRaisesRegex(ValueError, 'Bluetooth row'):
                        check(label, frame, configured=not configured)
                    for row in (201, 202, 260, 381, 382):
                        changed = bytearray(frame)
                        changed[row*1440] = 1
                        with self.assertRaises(ValueError):
                            check(label, changed, configured=configured)

    def test_no_extra_status_controls_or_detached_ringer(self):
        blank = bytes(480*854*3)
        with patch.dict(replay.SLIDERS, muted=ui.sha(blank[36*1440:202*1440])), \
                patch.object(replay, 'CONNECTIONS', ui.sha(blank[202*1440:382*1440])), \
                patch.object(replay, 'SHADED_HOME', ui.sha(blank[382*1440:])):
            apps.check_render('muted', blank)
            for y in (190, 260, 360, 420):
                changed = bytearray(blank)
                changed[y*1440] = 240
                with self.assertRaises(ValueError):
                    apps.check_render('muted', changed)
        with patch.dict(replay.RINGER, key_up=ui.sha(blank[:36*1440])):
            replay.check_ringer('key_up', blank, blank)
            for y in (3, 35, 36, 853):
                changed = bytearray(blank)
                changed[y*1440] = 3
                with self.assertRaises(ValueError):
                    replay.check_ringer('key_up', changed, blank)
            with self.assertRaises(ValueError):
                replay.check_ringer('key_down', blank, blank)

    def test_shanghai_calendar_and_rollover(self):
        self.assertEqual(len(ui.CALENDAR_DATES), 31)
        self.assertEqual(len(set(ui.CALENDAR_DATES)), 31)
        for digest in ui.CALENDAR_DATES:
            self.assertRegex(digest, r'^[0-9a-f]{64}$')
        # The end of 2024 in Shanghai is eight hours earlier in UTC.
        image = bytes(480*854*3)
        def sample(utc):
            return f'CLOCK source=host sample={utc} realtime={utc}\n'
        with patch.object(ui, 'sha', return_value=ui.CALENDAR_DATES[0]):
            ui.check_calendar(image, sample(1735660800))
            ui.check_calendar(image, sample(1735660780))
            ui.check_calendar(image, sample(1735660700), first=False)
            with self.assertRaises(ValueError):
                ui.check_calendar(image, sample(1735660589), first=False)
            for text in ('', sample(1735660700), sample(1735660800)*2, sample(1735747200)):
                with self.assertRaises(ValueError):
                    ui.check_calendar(image, text)
        with self.assertRaises(ValueError):
            ui.check_calendar(image, sample(1735660800))
        canvas = bytes([1])*len(image)
        stable = ui.without_calendar(canvas)
        self.assertEqual(len(stable), len(canvas))
        self.assertEqual(stable.count(0), 80*80*3)
        self.assertFalse(any(replay.crop(stable, 257, 208, 337, 288)))

    def test_only_a_valid_calendar_can_change_across_launcher_shots(self):
        first = bytes(480*854*3)
        later = bytearray(first)
        later[(208*480+257)*3] = 1
        clock = 'CLOCK source=host sample=1735660700 realtime=1735660700'
        names = ('home', 'again')
        days = list(ui.CALENDAR_DATES)
        for index, data in ((30, first), (0, later)):
            days[index] = ui.sha(replay.crop(data, 257, 208, 337, 288))
        with patch.object(ui, 'CALENDAR_DATES', days):
            expected = ui.body_digest('home', first, clock, names)
            self.assertEqual(ui.body_digest('again', later, clock, names), expected)
            self.assertNotEqual(ui.body_digest('app', later, '', names), expected)
            with self.assertRaises(ValueError):
                ui.body_digest('home', later, clock, names)
            later[(287*480+337)*3] = 2
            self.assertNotEqual(ui.body_digest('again', later, clock, names), expected)
            later[(287*480+336)*3] = 3
            with self.assertRaises(ValueError):
                ui.body_digest('again', later, clock, names)

    def test_replay_catalogue_is_limited_to_the_test_album(self):
        data = desktop.music_index()
        self.assertEqual(data.count(b'nmm:MusicPiece'), 5)
        self.assertNotIn(b'nmm:Photo', data)
        self.assertNotIn(b'MyDocs', data)
        self.assertNotIn(b'http:', data)
        self.assertIn(desktop.MINER, desktop.PINS)
        self.assertIn(desktop.EXTRACT, desktop.PINS)
        for service in ('Miner.Files', 'Extract'):
            name = 'org.freedesktop.Tracker1.'+service
            self.assertIn(name, desktop.SERVICES)
            self.assertIn('usr/share/dbus-1/services/'+name+'.service', desktop.TRACKER_DATA)

    def test_gallery_requires_real_files_and_extracted_metadata_in_date_order(self):
        names = ['Blue lights.jpg']+[f'Frame-{n}.jpg' for n in range(1, 30)]
        paths = ['usr/share/backgrounds/'+name for name in names]
        self.assertEqual(desktop.gallery_files(paths), set(names))
        for bad in (paths[1:], paths+['usr/share/backgrounds/extra.jpg'],
                    paths[1:]+['usr/share/backgrounds/../other.jpg']):
            self.assertRaises(ValueError, desktop.gallery_files, bad)
        boot = dict(mode='panel', sources=paths)
        replay = boot | dict(mode='ui-check')
        gallery = replay | dict(desktop_check=True)
        state = '[OK] PR1.3 Files rc=0\nIdle\n\n'
        count = '[OK] PR1.3 pictures rc=0\nResults:\n  30\n\n\n'
        photos = '[OK] PR1.3 photo metadata rc=0\nResults:\n'+''.join('  '+n+'\n' for n in names)+'\n\n'
        text = state+count+photos
        desktop.check_index('', boot)
        desktop.check_index(state.replace('Idle', 'Crawling'), replay)
        self.assertRaises(ValueError, desktop.check_index, state, boot)
        self.assertRaises(ValueError, desktop.check_index, text, replay)
        with patch.object(desktop, 'PHOTO_ORDER', desktop.sha(('\n'.join(names)+'\n').encode())):
            self.assertEqual(desktop.check_index(text, gallery), 30)
            for bad in (state, state+count, text+count, text+state, text+photos,
                        text.replace('Idle', 'Crawling'), text.replace('  30', '  29'),
                        text.replace('OK', 'FAIL'), text.replace('Frame-3.jpg', 'Frame-4.jpg'),
                        text.replace('  Frame-3.jpg\n', ''),
                        text.replace('  Frame-3.jpg\n  Frame-4.jpg', '  Frame-4.jpg\n  Frame-3.jpg')):
                self.assertRaises(ValueError, desktop.check_index, bad, gallery)

    def test_sound_slider_requires_board_confirmation_and_restore(self):
        report = ('MAIN_VOLUME read=1\nMAIN_VOLUME set=2\n'
                  'UI_TEST image=22 label=tones front=duicontrolpanel.launch\nMAIN_VOLUME set=1\n')
        ready = 'WM sound_slider=0 stable_ms=4051 tap_ms=4350\n'
        traced = report.replace('MAIN_VOLUME set=2', ready+'MAIN_VOLUME set=2')
        self.assertEqual(ui.check_sound_steps(traced), 4350)
        for bad in (report, report+ready, ready+report, traced+ready, traced.replace('slider=0','slider=1'),
                    traced.replace('4350','6001'), traced.replace('4051','4200')):
            with self.assertRaises(ValueError):
                ui.check_sound_steps(bad)
        for bad in (report.replace('set=2', 'set=3'), report.replace('tones', 'phone'),
                    report.split('MAIN_VOLUME set=1')[0], report+'MAIN_VOLUME set=1\n',
                    report.replace('MAIN_VOLUME set=2\n', '')+'MAIN_VOLUME set=2\n'):
            with self.assertRaises(ValueError):
                ui.check_sound_steps(bad)
        with patch.object(ui, 'sha', return_value=ui.TITLES['tones']):
            black = bytes(480*854*3)
            with self.assertRaisesRegex(ValueError, 'volume slider'):
                ui.check_render('tones', black)

    def test_music_uses_the_same_five_tones_and_private_queues(self):
        data = '\n'.join(desktop.songs())
        self.assertEqual(data.count('nmm:MusicPiece'), 5)
        self.assertEqual(tuple(title+'.mp3' for title, _, _ in desktop.TRACKS), hardware.TONES)
        for i, (title, seconds, created) in enumerate(desktop.TRACKS, 1):
            row = data.splitlines()[i+1]
            self.assertEqual(row.count(f'file:///etc/tone{i}.mp3'), 2)
            self.assertIn(f'nie:contentCreated "{created}" ; nie:title "{title}"', row)
            self.assertIn(f'nfo:duration {seconds} ; nmm:trackNumber {i}', row)
            original = hardware.TONES[i-1]
            uri = 'file:///usr/share/sounds/ring-tones/'+original.replace(' ', '%20')
            expected = row.replace(f'file:///etc/tone{i}.mp3', uri).replace(f'tone{i}.mp3', original)
            self.assertEqual(desktop.songs(overlay=True)[i+1], expected)
            self.assertIn(expected.encode(), desktop.music_index(overlay=True))
        self.assertEqual(len(set(desktop.PLAYLISTS)), 16)
        for service in desktop.PLAYLISTS:
            self.assertRegex(service, r'^com\.nokia\.mafw\.playlist\.mafw[0-9a-f]{36}$')
            self.assertIn(service, desktop.SERVICES)
        self.assertNotIn(b'<allow own="*"', build.session_bus(True, True, extended=True))
        self.assertEqual(hardware.permissions('usr/share/qmafw/mafw-gst-renderer-plugin.conf'), 0o644)

    def test_volume_bar_is_from_the_theme_and_keeps_the_player_intact(self):
        tile = bytearray([50, 50, 50, 255])*400
        for y in (0, 19):
            for x in (0, 19):
                i = (20*y+x)*4+3
                tile[i] = 64
                tile[i+(4 if not x else -4)] = tile[i+(80 if not y else -80)] = 239
        bar = pixels.muted_track(tile)
        self.assertEqual(pixels.sha(bar), pixels.MUTED)
        advanced = bytes(854*1440)
        playing = bar+advanced[len(bar):]
        apps.media_key(playing, advanced)
        for left, right in ((advanced, advanced), (playing, playing),
                            (playing, advanced[:500*1440]+b'\x04'+advanced[500*1440+1:])):
            with self.assertRaises(ValueError):
                apps.media_key(left, right)

    def test_music_checks_both_blanco_edges_and_rejects_the_missing_image(self):
        frame = bytearray(480*854*3)
        top = 724*1440+30*3
        bottom = 731*1440+30*3
        frame[top:top+90] = bytes.fromhex('a32e97')*30
        edge = bytes.fromhex('ac0d9d')
        frame[bottom:bottom+90] = edge+bytes.fromhex('c30ab2')*28+edge
        self.assertEqual(apps.progress(frame), 36)
        for y in (top, bottom):
            broken = frame.copy()
            broken[y+15:y+18] = b'\0'*3
            with self.assertRaisesRegex(ValueError, 'playback progress'):
                apps.progress(broken)
        for y in (top, bottom):
            frame[y-9:y+99] = bytes.fromhex('ff4040')*36
        with self.assertRaisesRegex(ValueError, 'playback progress'):
            apps.progress(frame)

    def test_interpolated_slider_requires_both_source_edges_and_full_readout(self):
        rgba = bytearray(24*10*4)
        for y, colour in ((1, pixels.TRACK_TOP), (7, bytes.fromhex('cc09ba')), (8, pixels.TRACK_CENTRE)):
            rgba[y*96:(y+1)*96] = (colour+b'\xff')*24
        self.assertEqual(pixels.player_edges(rgba, 120), pixels.TRACK_TOP*120+pixels.TRACK_CENTRE*120)
        for n, pin, overlay in ((96, 'FOUR_SECONDS', False), (143, 'SIX_SECONDS', False),
                                (143, 'RETAIL_SIX_SECONDS', True)):
            edges = pixels.player_edges(rgba, n)
            self.assertEqual(edges[:3*n], pixels.TRACK_TOP+bytes.fromhex('9a2d8f')*(n-2)+pixels.TRACK_TOP)
            self.assertEqual(edges[3*n:], pixels.TRACK_CENTRE+bytes.fromhex('c309b2')*(n-2)+pixels.TRACK_CENTRE)
            frame = bytearray(480*854*3)
            top, bottom = (y*1440+30*3 for y in (724, 731))
            frame[top:top+3*n], frame[bottom:bottom+3*n] = edges[:3*n], edges[3*n:]
            with patch.object(apps, pin, pixels.sha(frame[694*1440:784*1440])):
                self.assertRaises(ValueError, apps.progress, frame, overlay=overlay)
                with patch.dict(pixels.TRACK_EDGES, {n: pixels.sha(edges)}):
                    self.assertEqual(apps.progress(frame, overlay=overlay), n+6)
                    self.assertRaises(ValueError, apps.progress, frame, overlay=not overlay)
                    for point in (top+5, bottom+15, 728*1440+124*3, 752*1440+40*3, 752*1440+438*3):
                        broken = frame.copy()
                        broken[point] ^= 1
                        self.assertRaises(ValueError, apps.progress, broken, overlay=overlay)

    def test_redirected_slider_requires_both_original_window_and_exact_overlay_strip(self):
        frame = bytearray(480*854*3)
        top, bottom = (y*1440+30*3 for y in (724, 731))
        frame[top:top+150] = pixels.TRACK_TOP*50
        for offset in (45, 47, 49):
            frame[top+offset*3:top+offset*3+3] = bytes.fromhex('a22e96')
        frame[bottom:bottom+150] = pixels.TRACK_END*50
        edges = {50: pixels.sha(pixels.TRACK_TOP*50 + pixels.TRACK_END*50)}
        for pin, strip, overlay in (('TWO_SECONDS', '862af57e', False), ('RETAIL_TWO_SECONDS', '379ed819', True)):
            proof = f'WM player=playing id=2a00011 strip={strip} top=3289aa23 bottom=6a70211b\n'
            apps.check_redirected_track(proof, '2a00011', overlay=overlay)
            self.assertRaises(ValueError, apps.check_redirected_track, proof, '2a00011', overlay=not overlay)
            self.assertRaises(ValueError, apps.check_redirected_track, proof, '2a00011', 33, overlay=overlay)
            for bad in ('', proof*2, proof.replace('2a00011', '2b00011'), proof.replace(strip, '00000000'),
                        proof.replace('3289', '3280'), proof.replace('6a70', '6a71')):
                self.assertRaises(ValueError, apps.check_redirected_track, bad, '2a00011', overlay=overlay)
            with patch.object(apps, pin, pixels.sha(frame[694*1440:784*1440])):
                self.assertRaises(ValueError, apps.progress, frame, redirected=True, overlay=overlay)
                with patch.dict(pixels.TRACK_EDGES, edges):
                    self.assertEqual(apps.progress(frame, redirected=True, overlay=overlay), 56)
                    self.assertRaises(ValueError, apps.progress, frame, redirected=True, overlay=not overlay)
                    self.assertRaises(ValueError, apps.progress, frame, overlay=overlay)
                    for point in (top+135, bottom+57, 728*1440+80*3, 752*1440+40*3, 752*1440+438*3):
                        broken = frame.copy()
                        broken[point] ^= 1
                        self.assertRaises(ValueError, apps.progress, broken, redirected=True, overlay=overlay)

    def test_one_second_overlay_checks_the_full_strip_and_original_edges(self):
        frame = bytearray(480*854*3)
        top, bottom = (y*1440+30*3 for y in (724, 731))
        frame[top:top+81] = pixels.TRACK_TOP*27
        frame[bottom:bottom+81] = pixels.TRACK_END*27
        for pin, strip, overlay in (('ONE_SECOND', '67e25d9b', False), ('RETAIL_ONE_SECOND', 'c7ad04f8', True)):
            proof = f'WM player=playing id=2a00011 strip={strip} top=f78e2050 bottom=b4072e90\n'
            apps.check_redirected_track(proof, '2a00011', 33, overlay=overlay)
            self.assertRaises(ValueError, apps.check_redirected_track, proof, '2a00011', 33, overlay=not overlay)
            self.assertRaises(ValueError, apps.check_redirected_track, proof, '2a00011', 79, overlay=overlay)
            for bad in (proof*2, proof.replace('2a00', '2b00'), proof.replace('f78e', '078e'),
                        proof.replace('b407', '0407')):
                self.assertRaises(ValueError, apps.check_redirected_track, bad, '2a00011', 33, overlay=overlay)
            with patch.object(apps, pin, pixels.sha(frame[694*1440:784*1440])):
                self.assertRaises(ValueError, apps.progress, frame, redirected=True, overlay=overlay)
                with patch.dict(pixels.TRACK_EDGES, {27: pixels.sha(pixels.TRACK_TOP*27 + pixels.TRACK_END*27)}):
                    self.assertEqual(apps.progress(frame, redirected=True, overlay=overlay), 33)
                    self.assertRaises(ValueError, apps.progress, frame, redirected=True, overlay=not overlay)
                    broken = frame.copy()
                    broken[760*1440+21] ^= 1
                    self.assertRaises(ValueError, apps.progress, broken, redirected=True, overlay=overlay)

    def test_retail_player_requires_full_title_duration_button_and_progress(self):
        frame = bytearray(480*854*3)
        top, bottom = (y*1440+30*3 for y in (724, 731))
        pins = {'playing_name': ui.sha(bytes(480*145*3)), 'duration': ui.sha(bytes(78*39*3))}
        control = {pixels.PLAY: ui.sha(bytes(84*62*3))}
        with patch.dict(apps.RETAIL_PLAYER, pins), patch.dict(pixels.PLAYER, control):
            for n in (4, 30):
                frame[top:top+3*n] = pixels.TRACK_TOP*n
                frame[bottom:bottom+3*n] = pixels.TRACK_END+pixels.TRACK_CENTRE*(n-2)+pixels.TRACK_END
                self.assertEqual(apps.progress(frame), n+6)
                if n == 4:
                    self.assertRaises(ValueError, apps.check_render, 'paused', frame, overlay=True)
            self.assertEqual(apps.check_render('paused', frame, overlay=True), 36)
            self.assertRaises(ValueError, apps.check_render, 'paused', frame)
            self.assertRaises(ValueError, apps.check_render, 'resumed', frame, overlay=True)
            for x, y in ((105, 521), (440, 759), (211, 630)):
                broken = frame.copy()
                broken[y*1440+x*3] ^= 1
                self.assertRaises(ValueError, apps.check_render, 'paused', broken, overlay=True)

    def test_three_second_overlay_binds_exact_window_and_blanco_edges(self):
        proof = 'WM player=playing id=2a00011 strip=0f818455 top=3289aa23 bottom=c1b4cc40\n'
        apps.check_redirected_track(proof, '2a00011', 79)
        for position in (55, 56, 78, 80):
            self.assertRaises(ValueError, apps.check_redirected_track, proof, '2a00011', position)
        frame = bytearray(480*854*3)
        top, bottom = (y*1440+30*3 for y in (724, 731))
        frame[top:top+219] = pixels.TRACK_TOP*73
        for offset in (45, 47, 49, 51, 62, 64, 66):
            frame[top+offset*3:top+offset*3+3] = bytes.fromhex('a22e96')
        frame[bottom:bottom+219] = pixels.TRACK_END*73
        with patch.object(apps, 'THREE_SECONDS', pixels.sha(frame[694*1440:784*1440])):
            self.assertRaises(ValueError, apps.progress, frame, redirected=True)
            with patch.dict(pixels.TRACK_EDGES, {73: pixels.sha(pixels.TRACK_TOP*73 + pixels.TRACK_END*73)}):
                self.assertEqual(apps.progress(frame, redirected=True), 79)
                self.assertRaises(ValueError, apps.progress, frame, redirected=True, overlay=True)
                for offset in (top+186, bottom+195, 751*1440+55*3):
                    bad = frame.copy()
                    bad[offset] ^= 1
                    self.assertRaises(ValueError, apps.progress, bad, redirected=True)

    def test_configured_music_needs_renderer_stream_and_muted_output(self):
        rows = ('MAIN_VOLUME read=1\nMAIN_VOLUME set=0\n'
                'AUDIO silence=48128\nAUDIO silence=96256\nAUDIO silence=144384\n'
                'UI_TEST image=33 label=songs front=music-suite\n'
                'MUSIC stream=3 rate=44100 channels=2 frames=48128\n'
                'AUDIO silence=192512\nAUDIO silence=240640\nAUDIO silence=288768\n'
                'MUSIC stream=3 rate=44100 channels=2 frames=96256\n'
                'PROCESS Player /usr/bin/qmafw-dbus-wrapper pid=48 QtGui=1\n'
                '[OK] PR1.3 Music playback rc=0\n'
                'MUSIC stream=3 client=8 sink=0 rate=44100 channels=2 mute=0 volume=0\n'
                'MUSIC playback_pid=48\n'
                'MUSIC stream=3 rate=44100 channels=2 frames=144384\n'
                'UI_TEST image=38 label=repaused front=music-suite\n')
        positions = dict(playing=79, advanced=126, paused=149, resumed=218, repaused=241)
        self.assertEqual(apps.check_playback(rows, positions, configured=True), 144384)
        self.assertRaises(ValueError, apps.check_playback, rows, positions)
        for change in (('volume=0', 'volume=1'), ('playback_pid=48', 'playback_pid=50'),
                       ('stream=3 client', 'stream=7 client'), ('44100 channels=2 mute', '48000 channels=2 mute'),
                       ('frames=144384', 'frames=96256'), ('silence=144384', 'muted=144384'),
                       ('label=songs', 'label=paused'), ('silence=288768', 'silence=1'),
                       ('rc=0', 'rc=1'), ('silence=48128', 'silence=1'), ('set=0', 'set=1')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                apps.check_playback(rows.replace(*change), positions, configured=True)
        self.assertRaises(ValueError, apps.check_playback, rows+'AUDIO muted=48128\n', positions, configured=True)

    def test_music_requires_muted_nonzero_audio_and_visible_progress(self):
        report = ('MAIN_VOLUME read=1\nMAIN_VOLUME set=0\n'
                  'AUDIO muted=50176\nAUDIO muted=98304\nAUDIO muted=148480\n')
        positions = dict(playing=50, advanced=115, paused=144, resumed=177, repaused=183)
        self.assertEqual(apps.check_playback(report, positions), 148480)
        for change in (report.replace('set=0', 'set=1'), report+'MAIN_VOLUME set=3\n',
                       report.replace('50176', '50175'), report.replace('98304', '50176'),
                       report.replace('148480', '?'), report.split('AUDIO')[0]):
            with self.assertRaises(ValueError):
                apps.check_playback(change, positions)
        for change in (dict(playing=6), dict(advanced=50), dict(paused=112), dict(resumed=144), dict(repaused=176)):
            with self.assertRaises(ValueError):
                apps.check_playback(report, positions | change)

    def test_keyboard_layouts_match_the_keys_independently_of_the_caret(self):
        frame = bytes(480*854*3)
        for expected, wrong in (('layout_en', 'layout_zh'), ('layout_zh', 'layout_en')):
            with patch.object(apps, 'sha', return_value=apps.REGIONS[expected][1]) as digest:
                apps.check_render(expected, frame)
                digest.assert_called_once_with(frame[548*1440:])
                with self.assertRaisesRegex(ValueError, wrong):
                    apps.check_render(wrong, frame)

    def test_desktop_has_idle_time_for_the_full_preview_wait(self):
        steps = script(SRC, 'desktop_check.h')
        # Take only the gaps between a settled readback and its next
        # action. Even a 100 ms readback must leave 600 ms before input.
        slots = re.findall(r'IDLE_SNAP\((\d+), (\w+)\),\s*(?:\w+\(|\{)(\d+),?', steps)
        self.assertEqual(len(slots), len(re.findall(r'IDLE_SNAP\(\d+', steps)))
        self.assertIn('#define IDLE_SNAP(at, name) {at, IMAGE, #name, 600, 0, 0, 0}', steps)
        self.assertEqual([shot for _, shot, _ in slots],
                         'contact_reopened picture next favorite gallery_home guide chapter article '
                         'guide_home after_pan switcher after_switch events again'.split())
        for delay in range(0, 4501, 100):
            remaining = delay
            for start, _, end in slots:
                gap = int(end) - int(start) - 100
                saved = min(remaining, max(0, gap - 600))
                self.assertGreaterEqual(gap - saved, 600)
                remaining -= saved
            self.assertEqual(remaining, 0)
        self.assertIn('SHORT_KEY(134300), SHORT_KEY(136400), SNAP(137300, locked_again)', steps)

    def test_replay_agrees_with_selected_windows(self):
        steps = script(SRC, 'desktop_check.h')
        snaps = re.findall(r'SNAP\(\d+, (\w+)\)', steps)
        self.assertEqual(snaps, replay.SHOTS)
        self.assertEqual(len(snaps), len(set(snaps)))
        self.assertLessEqual(len(snaps), receiver.FRAME_COUNT_LIMIT)
        self.assertEqual(set(snaps), set(replay.ROLES))
        self.assertEqual(set(replay.ROLES.values()), {'contacts', 'gallery', 'userguide', 'home', 'call-history', 'messaging-ui'})
        self.assertEqual(steps.count('LEAVE_UP('), 1)
        self.assertEqual(steps.count('PHONE_APP)'), 3)
        self.assertTrue({('mail' if app == 'fenix' else 'grob' if app == 'browser' else app) for app in desktop.APPS}
                        <= set(replay.ROLES.values()) | set(apps.ROLES.values())
                        | set(probes.SEARCH_ROLES.values()) | set(probes.FEED_ROLES.values())
                        | set(probes.OFFICE_ROLES.values()) | set(probes.VIDEO_ROLES.values())
                        | set(probes.ACCOUNTS_ROLES.values()) | set(probes.MAIL_ROLES.values())
                        | set(probes.MAPS_ROLES.values()))
        self.assertTrue(set(replay.REGIONS) | set(replay.MENU) <= set(snaps))
        for box, digest in replay.REGIONS.values():
            self.assertRegex(digest, r'^[0-9a-f]{64}$')
            x, y, right, bottom = box
            self.assertTrue(0 <= x < right <= 480 and 0 <= y < bottom <= 854)
        for label in (*replay.REGIONS, *replay.MENU, 'switcher', 'after_switch', 'events', 'scrolled'):
            with self.subTest(label=label), self.assertRaises(ValueError):
                replay.check_render(label, bytes(480*854*3))

    def test_retail_camera_requires_the_stock_pipeline_in_the_camera_booster(self):
        text = 'UI_TEST image=35 label=advanced front=music-suite\nBOOSTED Camera /usr/bin/camera-ui pid=42\n'
        for role, lib in [('Camera', 'libqcamera.so'), ('CameraBin', 'libgstcamerabin2.so'),
                          ('CameraSink', 'libgstmultifile.so'), ('CameraAudio', 'libgstnokiaaacenc.so'),
                          ('CameraSource', 'libgstcamsrcbin.so'), ('CameraDevice', 'libgstsubdevcam2.so')]:
            path = lib if role == 'Camera' else '/usr/lib/gstreamer-0.10/'+lib
            text += (f'PROCESS {role} /usr/bin/applauncherd.bin pid=42 QtGui=1 {path}=1 emulation=0\n'
                     f'OWNER {role} pid=42 uid=1000 gid=1000\n')
        text += 'CAMERA pid=42 media_absent=1\nUI_TEST image=36 label=paused front=music-suite\n'
        apps.check_camera_pipeline(text)
        for bad in (text.replace('libgstmultifile.so=1', 'libgstmultifile.so=0'),
                    text.replace('libgstnokiaaacenc.so', 'libgstnokiaaacenc.so.bak'),
                    text.replace('CameraSource', 'AnotherSource'),
                    text.replace('media_absent=1', 'media_absent=0'),
                    text.replace('CAMERA pid=42', 'CAMERA pid=43'),
                    text.replace('pid=42', 'pid=43', 3),
                    text.replace('OWNER CameraAudio pid=42', 'OWNER CameraAudio pid=43'),
                    text.replace('UI_TEST image=36', 'UI_TEST image=37'),
                    text+'CAMERA pid=42 media_absent=1\n'):
            with self.assertRaises(ValueError):
                apps.check_camera_pipeline(bad)
        self.assertEqual(apps.REGIONS['camera'][0], (0, 0, 480, 854))

    def test_retail_apps_require_their_own_exact_pixels(self):
        self.assertEqual(set(apps.RETAIL_REGIONS),
                         {'zero', 'five', 'clock', 'note', 'text', 'stored', 'layout_en', 'layout_zh',
                          'camera', 'music', 'songs'})
        frame = bytes(480*854*3)
        for label, digest in apps.RETAIL_REGIONS.items():
            box, old = apps.REGIONS[label]
            x, y, right, bottom = box
            self.assertRegex(digest, r'^[0-9a-f]{64}$')
            self.assertNotEqual(digest, old)
            for overlay, actual in ((True, digest), (False, old)):
                with self.subTest(label=label, overlay=overlay):
                    with patch.object(apps, 'sha', side_effect=[actual, apps.COMPOSITED['alarmsclock']]) as sha:
                        apps.check_render(label, frame, overlay=overlay)
                        self.assertEqual(len(sha.call_args_list[0].args[0]), (bottom-y)*(right-x)*3)
                    with patch.object(apps, 'sha', return_value=actual), \
                            self.assertRaisesRegex(ValueError, 'wrong application content'):
                        apps.check_render(label, frame, overlay=not overlay)
            with patch.dict(apps.RETAIL_REGIONS, {label: ui.sha(replay.crop(frame, *box))}), \
                    patch.dict(apps.COMPOSITED, alarmsclock=ui.sha(frame[508*1440:])):
                apps.check_render(label, frame, overlay=True)
                changed = bytearray(frame)
                changed[1440*(bottom-1)+right*3-1] ^= 1
                with self.assertRaisesRegex(ValueError, 'wrong application content'):
                    apps.check_render(label, bytes(changed), overlay=True)
                if label == 'clock':
                    for key in ('clock', 'cancelled'):
                        probes.check_clock(key, frame, overlay=True)
                        with self.assertRaisesRegex(ValueError, 'wrong application content'):
                            probes.check_clock(key, frame)

    def test_retail_desktop_and_calculator_card_have_exclusive_references(self):
        self.assertEqual(set(replay.RETAIL_REGIONS), {
            'book_intro', 'name', 'saved', 'chapter', 'phone', 'faces', 'grid', 'picture', 'next', 'tools', 'favorite',
        })
        self.assertEqual(set(replay.RETAIL_KEYS), set(replay.COMPOSITED_KEYS))
        frame = bytes(854*1440)
        for label, digest in replay.RETAIL_REGIONS.items():
            box, old = replay.REGIONS[label]
            self.assertRegex(digest, r'^[0-9a-f]{64}$')
            self.assertNotEqual(digest, old)
            for overlay, actual in ((True, digest), (False, old)):
                with self.subTest(label=label, overlay=overlay), patch.object(replay, 'sha', return_value=actual):
                    replay.check_region(label, frame, overlay=overlay)
                    with self.assertRaisesRegex(ValueError, 'desktop content'):
                        replay.check_region(label, frame, overlay=not overlay)
        for label, digest in replay.RETAIL_KEYS.items():
            old = replay.COMPOSITED_KEYS[label]
            self.assertRegex(digest, r'^[0-9a-f]{64}$')
            self.assertNotEqual(digest, old)
            for overlay, actual in ((True, digest), (False, old)):
                with self.subTest(label=label, overlay=overlay), patch.object(replay, 'check_region'), \
                        patch.object(replay.pixels, 'keyboard_shadow', return_value=bytes(13*1440)), \
                        patch.object(replay, 'sha', side_effect=[replay.pixels.CONTACT_EDGE, actual]*2) as sha:
                    replay.check_render(label, frame, overlay=overlay)
                    self.assertEqual(len(sha.call_args_list[1].args[0]), 317*1440)
                    with self.assertRaisesRegex(ValueError, 'keyboard'):
                        replay.check_render(label, frame, overlay=not overlay)
        for overlay, actual in ((True, apps.RETAIL_SWITCHER), (False, apps.COMPOSITED['app_switcher'])):
            with patch.object(apps, 'sha', return_value=actual), \
                    patch.object(ui, 'bright_pixels', side_effect=[0, 25001, 25001, 25001]*2):
                apps.check_render('switcher', frame, overlay=overlay)
                with self.assertRaisesRegex(ValueError, 'cards'):
                    apps.check_render('switcher', frame, overlay=not overlay)
            with patch.object(apps, 'sha', return_value=actual), patch.object(ui, 'bright_pixels', return_value=0), \
                    self.assertRaisesRegex(ValueError, 'cards'):
                apps.check_render('switcher', frame, overlay=overlay)

    def test_retail_gallery_decoder_is_in_the_booster_and_first_photo(self):
        def booster(role, pid):
            return (f'BOOSTED {role} /usr/bin/gallery pid={pid}\n'
                    f'PROCESS {role} /usr/bin/applauncherd.bin pid={pid} QtGui=1 libgallerycore.so=1 emulation=0\n'
                    f'OWNER {role} pid={pid} uid=1000 gid=1000\n')

        text = 'UI_TEST image=21 label=picture front=gallery\n'+booster('GalleryDecoder', 42)
        for role, file in (('GalleryAmJpeg', 'libamjpegplugin.so=1'), ('GalleryQtJpeg', 'libqjpeg.so=0')):
            text += (f'PROCESS {role} /usr/bin/applauncherd.bin pid=42 QtGui=1 '
                     f'/usr/lib/qt4/plugins/imageformats/{file} emulation=0\n'
                     f'OWNER {role} pid=42 uid=1000 gid=1000\n')
        text += 'WM jpeg_window=gallery pid=42\nUI_TEST image=22 label=next front=gallery\n'+booster('Gallery', 42)
        replay.check_gallery_decoder(text)
        for old, new in (('libamjpegplugin.so=1', 'libamjpegplugin.so=0'), ('libqjpeg.so=0', 'libqjpeg.so=1'),
                         ('jpeg_window=gallery pid=42', 'jpeg_window=gallery pid=43'),
                         ('OWNER GalleryAmJpeg pid=42', 'OWNER GalleryAmJpeg pid=43'),
                         ('OWNER GalleryQtJpeg pid=42 uid=1000', 'OWNER GalleryQtJpeg pid=42 uid=0'),
                         ('label=picture', 'label=next'), (booster('Gallery', 42), booster('Gallery', 43)),
                         (booster('GalleryDecoder', 42), ''), ('emulation=0', 'emulation=1')):
            with self.subTest(old=old), self.assertRaises(ValueError):
                replay.check_gallery_decoder(text.replace(old, new))
        with self.assertRaises(ValueError):
            replay.check_gallery_decoder(text+'WM jpeg_window=gallery pid=42\n')

    def test_retail_gallery_toolbar_still_checks_the_entire_underlying_photo(self):
        frame = bytes(480*854*3)
        for label in ('tools', 'favorite'):
            with self.subTest(label=label), patch.dict(replay.RETAIL_REGIONS, {
                key: ui.sha(replay.crop(frame, *replay.REGIONS[key][0])) for key in ('next', label)
            }):
                replay.check_render(label, frame, overlay=True)
                for row in (80, 772, 773, 853):
                    damaged = bytearray(frame)
                    damaged[1440*row+1439] ^= 1
                    with self.assertRaisesRegex(ValueError, 'desktop content'):
                        replay.check_render(label, bytes(damaged), overlay=True)

    def test_full_launcher_and_shade_use_only_the_matching_reference(self):
        frame = b'\xff'*(36*1440) + bytes(818*1440)
        with patch.dict(ui.TITLES, home=ui.sha(bytes(60*468*3))), \
                patch.object(ui, 'RETAIL_HOME', ui.sha(frame[36*1440:])):
            for check in (ui.check_render, replay.check_render, apps.check_render):
                check('home', frame, overlay=True)
                for x, y in [(297, 544), (411, 544), (183, 692), (297, 692), (411, 692),
                             (69, 816), (411, 816)]:
                    changed = bytearray(frame)
                    changed[1440*y+x*3] ^= 1
                    with self.subTest(x=x, y=y), self.assertRaisesRegex(ValueError, 'retail launcher'):
                        check('home', bytes(changed), overlay=True)
            for game in (True, False):
                with self.assertRaisesRegex(ValueError, 'desktop content'):
                    replay.check_render('home', frame, game=game)
        with patch.dict(replay.SLIDERS, menu=ui.sha(frame[36*1440:202*1440])), \
                patch.object(replay, 'DISCONNECTED', ui.sha(frame[202*1440:382*1440])), \
                patch.object(replay, 'RETAIL_SHADED_HOME', ui.sha(frame[382*1440:])):
            replay.check_menu('menu', frame, configured=True, overlay=True)
            with self.assertRaisesRegex(ValueError, 'shade'):
                replay.check_menu('menu', frame, configured=True)
            for y, message in [(49, 'slider'), (275, 'connection'), (382, 'shade'), (853, 'shade')]:
                damaged = bytearray(frame)
                damaged[1440*y+1439] ^= 1
                with self.assertRaisesRegex(ValueError, message):
                    replay.check_menu('menu', bytes(damaged), configured=True, overlay=True)

    def test_full_repaint_references_include_the_edges_of_the_photo_and_guide(self):
        self.assertEqual(replay.REGIONS['guide'][0], (0, 38, 472, 451))
        self.assertEqual(replay.REGIONS['next'][0], (0, 80, 480, 773))
        for name in ('tools', 'favorite'):
            self.assertEqual(replay.REGIONS[name][0], (0, 773, 480, 854))
            pixels = bytes(480*854*3)
            with patch.object(replay, 'check_region') as check:
                replay.check_render(name, pixels)
            self.assertEqual([c.args[0] for c in check.call_args_list], [name, 'next'])
        self.assertNotEqual(replay.REGIONS['tools'][1], replay.REGIONS['favorite'][1])

    def test_switcher_checks_the_original_lower_row_sampling(self):
        pixels = bytearray(480*854*3)
        for top in (100, 500):
            for y in range(top, top + 240):
                start = (y*480+30)*3
                pixels[start:start+540] = b'\xff'*540
        pixels[(100*480+268)*3] = 1
        with self.assertRaisesRegex(ValueError, 'lower-row Contacts preview'):
            replay.check_render('switcher', bytes(pixels))

    def test_apps_replay_order_and_content(self):
        steps = script(SRC, 'apps_check.h')
        snaps = re.findall(r'SNAP\(\d+, (\w+)\)', steps)
        self.assertEqual(snaps, apps.SHOTS)
        self.assertEqual(len(snaps), len(set(snaps)))
        self.assertLessEqual(len(snaps), receiver.FRAME_COUNT_LIMIT)
        self.assertEqual(set(snaps), set(apps.ROLES))
        self.assertEqual(set(apps.ROLES.values()), {
            'calc', 'clock', 'notes', 'organiser', 'grob', 'camera-ui', 'music-suite', 'home'})
        self.assertEqual(steps.count('LEAVE('), 8)
        self.assertEqual(steps.count('QUICK('), 1)
        self.assertEqual(steps.count(', 242, 655)'), 3)
        self.assertEqual(steps.count('LEAVE_UP('), 2)
        self.assertRegex(steps, r'PRESS\(116300, 140, 686\), SNAP\(118700, songs\),\s+'
                                r'PRESS\(118900, 166, 586\)')
        self.assertEqual(apps.REGIONS['songs'][0], (0, 0, 480, 659))
        self.assertIn('{122000, VOLUME_KEY, NULL, KEY_VOLUMEDOWN, 1, 0, 0}', steps)
        self.assertIn('{122080, VOLUME_KEY, NULL, KEY_VOLUMEDOWN, 0, 0, 0}', steps)
        self.assertIn('SNAP(122450, playing), SNAP(125200, advanced)', steps)
        for label in (*apps.REGIONS, 'switcher', 'candidates', 'committed', 'saved_zh', 'events',
                      'muted', 'playing', 'advanced', 'paused', 'resumed', 'repaused'):
            with self.subTest(label=label), self.assertRaises(ValueError):
                apps.check_render(label, bytes(480*854*3))

    def test_foreground_class_and_identity(self):
        text = ('UI_CHECK isolated=1\nWM observer=1 composite=0.4\n'
                'X_WINDOW 23 gallery/Gallery xy=0,0 wh=854x480 depth=24\n'
                'FRONT gallery id=23\nUI_TEST image=0 label=grid front=gallery window=23 '
                'lock=0 phase=0 hash=01234567\nEND status=0 updates=99 touch=0 swipes=5 cancelled=0 errors=0\n')
        def parse(report):
            return ui.replay_images(report, shots=['grid'], roles=replay.ROLES, swipes=5, cancelled=0)
        self.assertEqual(parse(text), [('grid', '23', '0', '01234567')])
        for old, new in (('Gallery', 'Contacts'), ('front=gallery', 'front=contacts'),
                         ('window=23', 'window=24'), ('touch=0', 'touch=1'), ('grid', 'tools')):
            with self.assertRaises(ValueError):
                parse(text.replace(old, new))

    def test_reopened_book_requires_prestarted_process_and_actual_close(self):
        text = ('BOOSTED FirstBook /usr/bin/contacts pid=200\nPROCESS FirstBook /usr/bin/applauncherd.bin pid=200 QtGui=1 libqtcontacts_tracker.so=1 emulation=0\n'
                'OWNER FirstBook pid=200 uid=1000 gid=1000\n label=saved sample\n'
                'WM leave=contacts id=c0000e mapped=1\n label=contact_home sample\n label=contact_resume sample\n'
                'WM down=c0000e dy=690\nFRONT home id=2000b\nWM leave=contacts id=c0000e mapped=0\n'
                'WM book_unmap=c0000e\nFRONT contacts id=c0000e\nWM book_map=c0000e\n label=contact_reopened sample\n'
                'OWNER AddressBook pid=200 uid=1000 gid=1000\n')
        replay.check_relaunch(text, 'c0000e')
        # The compositor can raise Home before the closing window unmaps.
        replay.check_relaunch(text.replace('WM leave=contacts id=c0000e mapped=0',
                                           'WM leave=contacts id=c0000e mapped=1'), 'c0000e')
        for old, new in (('AddressBook pid=200', 'AddressBook pid=203'), ('FirstBook', 'AddressBook'),
                         ('dy=690', 'dy=0'), ('libqtcontacts_tracker.so=1', 'libqtcontacts_tracker.so=0'),
                         ('WM book_unmap=', 'WM destroyed='), ('WM book_map=', 'DUPLICATE'),
                         ('mapped=0', 'mapped=2'), ('mapped=1\n label=contact_home', 'mapped=0\n label=contact_home'),
                         ('FRONT home', 'FRONT gallery'), ('down=c0000e', 'down=2000b')):
            with self.assertRaises(ValueError):
                replay.check_relaunch(text.replace(old, new), 'c0000e')
        missing_unmap = text.replace('WM book_unmap=c0000e\n', '')
        with self.assertRaises(ValueError):
            replay.check_relaunch(missing_unmap, 'c0000e')

    def test_phone_requires_cold_start_resume_and_reopen_without_replacement(self):
        log = ('BOOST app=10 pid=338\nFRONT call-history id=1a\n'
               'UI_TEST image=37 label=phone front=call-history window=1a\n'
               'FRONT home id=12\nWM leave=call-history id=1a mapped=1\n'
               'FRONT call-history id=1a\nWM down=1a dy=690\n'
               'FRONT home id=12\nWM leave=call-history id=1a mapped=0\n'
               'FRONT call-history id=1a\nFRONT home id=12\nWM leave=call-history id=1a mapped=1\n'
               'FRONT messaging-ui id=24\nBOOSTED Phone /usr/bin/call-history pid=338\n'
               'CPU phone=338 core=4 threads=15\n')
        replay.check_phone(log, '1a', '12')
        pending = log.replace('mapped=0', 'mapped=1')
        for desktop in (False, True):
            launch = 7 if desktop else 6
            steps = [('map', 0), ('step', launch+1), ('step', launch), ('step', launch+1),
                     ('front', 0), ('unmap', 0), ('step', launch), ('map', 0), ('step', launch+1)]
            trace = [dict(seq=i, us=i*1000, kind=k, action=a, previous=26,
                          window=18 if k == 'front' or a == launch else 26)
                     for i, (k, a) in enumerate(steps)]
            for text in (log, pending):
                replay.check_phone(text, '1a', '12', trace=trace, desktop=desktop)
                for i, edits in ((5, dict(kind='destroy')), (5, dict(window=27)),
                                 (5, dict(seq=7)), (6, dict(action=2)), (6, dict(window=27)),
                                 (5, dict(us=6000)), (7, dict(window=27)),
                                 (7, dict(seq=5)), (3, dict(window=12))):
                    with self.subTest(i=i, edits=edits, desktop=desktop), self.assertRaises(ValueError):
                        replay.check_phone(text, '1a', '12', desktop=desktop,
                                           trace=[*trace[:i], trace[i] | edits, *trace[i+1:]])
            for edits in (dict(window=22), dict(previous=27), dict(us=5000), dict(seq=6)):
                with self.subTest(edits=edits), self.assertRaises(ValueError):
                    replay.check_phone(pending, '1a', '12', desktop=desktop,
                                       trace=[*trace[:4], trace[4] | edits, *trace[5:]])
            with self.assertRaises(ValueError):
                replay.check_phone(pending.replace('mapped=1', 'mapped=0', 1), '1a', '12',
                                   desktop=desktop, trace=trace)
        for before, after in (('mapped=0', 'mapped=1'), ('dy=690', 'dy=0'),
                              ('FRONT messaging-ui id=24\n', ''),
                              ('FRONT home id=12', 'FRONT home id=99'),
                              ('FRONT call-history id=1a\nWM down', 'FRONT call-history id=2a\nWM down'),
                              ('FRONT call-history id=1a\nFRONT home', 'FRONT home'),
                              ('BOOST app=10 pid=338', 'BOOST app=10 pid=301\nBOOST app=10 pid=338'),
                              ('call-history pid=338', 'call-history pid=301'),
                              ('CPU phone=338', 'CPU phone=301'), ('core=4', 'core=8'),
                              ('threads=15', 'threads=0'), ('CPU phone=', 'CPU missing='),
                              ('CPU phone=', 'CPU phone=338 core=4 threads=15\nCPU phone='),
                              ('FRONT messaging-ui id=24\nBOOSTED Phone /usr/bin/call-history pid=338',
                               'BOOSTED Phone /usr/bin/call-history pid=338\nFRONT messaging-ui id=24')):
            with self.subTest(before=before), self.assertRaises(ValueError):
                replay.check_phone(log.replace(before, after), '1a', '12')

    def test_renderer_must_use_the_pr13_media_policy(self):
        players = {key: apps.CLIENTS[key] for key in ('Player', 'PlayerPolicy')}
        text = ''.join(f'PROCESS {key} /{path} pid=48 QtGui=1 {lib}=1 emulation=0\n'
                       f'OWNER {key} pid=48 uid=1000 gid=1000\n' for key, (path, lib) in players.items())
        self.assertEqual(ui.client_owners(text, players), list(players))
        for bad in (text.replace('libqmafw-maemo-renderer-policy-plugin.so=1', 'other.so=1'),
                    text.replace('pid=48', 'pid=52', 2)):
            with self.assertRaises(ValueError):
                ui.client_owners(bad, players)

    def test_arm_clients_and_modules(self):
        programs = {}
        text = ''
        for name, (path, library) in replay.CLIENTS.items():
            pid = programs.setdefault(path, len(programs)+20)
            gui = int(path not in ('bin/screen-service', desktop.STORE) and not path.startswith('usr/sbin/'))
            if path in launcher.APPS:
                text += f'BOOSTED {name} /{path} pid={pid}\n'
                path = launcher.DAEMON
            text += (f'PROCESS {name} /{path} pid={pid} QtGui={gui} {library}=1 emulation=0\n'
                     f'OWNER {name} pid={pid} uid=1000 gid=1000\n')
        self.assertEqual(ui.client_owners(text, replay.CLIENTS), list(replay.CLIENTS))
        self.assertTrue(ui.KEYBOARD_CLIENTS.keys() <= apps.CLIENTS.keys() & replay.CLIENTS.keys())
        for old, new in (('libqtcontacts_tracker.so=1', 'libqtcontacts_tracker.so=0'),
                         ('libmeego-keyboard.so=1', 'libmeego-keyboard.so=0'),
                         ('libfajita-raster.so=1', 'libfajita-raster.so=0'),
                         ('libcommhistory.so.0=1', 'libcommhistory.so.0=0'),
                         ('BOOSTED MessageHistory', 'BOOSTED CallHistory'),
                         ('libtracker-data.so', 'other.so'), ('uid=1000', 'uid=0'),
                         ('emulation=0', 'emulation=1'), ('MenuMedia', 'Other'),
                         ('BOOSTED Guide', 'UNKNOWN'), ('/usr/bin/applauncherd.bin', '/usr/bin/gallery')):
            with self.assertRaises(ValueError):
                ui.client_owners(text.replace(old, new), replay.CLIENTS)


class FrameTime(unittest.TestCase):
    def test_screen_dma_requires_two_sources_and_completed_submissions(self):
        row = ('GPU dma published=80 declined=1 imports=4 reads=112 composite=60 raster=29 '
               'checked=3 errors=0 step=0 fences=89 copies=77 reason=3 backing=1 support=1 verified=3 reused=76\n')
        hw = dict(shared_reads=12, x_reads=124, shared_surface=True, turnip_frames=94)

        def check(text, enabled=True, replay=True):
            return frame_time.screen_sources(text, hw, 4, enabled=enabled, replay=replay)

        self.assertEqual(check(row)['fences'], 89)
        self.assertEqual(check(row)['reused'], 76)
        self.assertEqual(check(row.replace('reused=76', 'reused=0'), replay=False)['reused'], 0)
        self.assertEqual(check('', False), {})
        with self.assertRaisesRegex(ValueError, 'unexpected DMA'):
            check(row, False)
        for bad in ('', row*2, row[:-5], row+'GPU dma broken\n'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check(bad)
        for old, new in (('reads=112', 'reads=113'), ('imports=4', 'imports=0'),
                         ('fences=89', 'fences=88'), ('copies=77', 'copies=0'),
                         ('checked=3', 'checked=5'), ('support=1', 'support=0'),
                         ('checked=3', 'checked=0'), ('errors=0', 'errors=1'),
                         ('checked=3', 'checked=1'), ('verified=3', 'verified=1'),
                         ('verified=3', 'verified=2'), ('verified=3', 'verified=4'),
                         ('reused=76', 'reused=0'), ('reused=76', 'reused=82'),
                         ('backing=1', 'backing=0'), ('step=0', 'step=1'),
                         ('composite=60 raster=29', 'composite=89 raster=0')):
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                check(row.replace(old, new))

    def test_direct_scanout_matches_gpu_completions(self):
        kms = 'KMS flips=72 readbacks=4 restored=1\n'
        direct = 'GPU direct=70 targets=3\n'
        self.assertNotIn('direct_frames', frame_time.page_flips(kms, 72, 4))
        self.assertEqual(frame_time.page_flips(kms+direct, 72, 4, direct_frames=70)['direct_frames'], 70)
        for record, count in ((direct, None), ('', 70), (direct*2, 70), (direct, 71),
                              (direct.replace('=3', '=2'), 70), (direct.replace('70', '0'), 0),
                              (direct.replace('70', '73'), 73)):
            with self.subTest(record=record, count=count), self.assertRaisesRegex(ValueError, 'direct scanout'):
                frame_time.page_flips(kms+record, 72, 4, direct_frames=count)

    def setUp(self):
        self.total = 'GPU source_us=600 scale_us=1200 write_us=800 check_us=20 checks=4 written=90000000\n'
        self.motion = ('\nUI_CHECK isolated=1\nGPU encoder=lock vsync=22 window_us=400000\n'
                       'GPU motion=lock frames=21 span_us=333333 p95_ms=17 over_25ms=1 '
                       'source_us=30 scale_us=50 write_us=40 check_us=0\n'
                       'GPU motion=home frames=41 span_us=800000 p95_ms=32 over_25ms=5 '
                       'source_us=60 scale_us=90 write_us=70 check_us=0\n')
        self.report = self.motion + 'GPU partial_frames=59\n' + self.total

    def test_only_intervals_count(self):
        self.assertEqual(frame_time.observations('', 12, 11), {})
        self.assertNotIn('motion', frame_time.observations(self.total, 12, 11))
        timing = frame_time.observations(self.report, 69, 65)
        self.assertEqual(timing['partial_frames'], 59)
        self.assertEqual(timing['motion']['home']['submissions_per_second'], 50)
        self.assertEqual(timing['motion']['lock']['submissions_per_second'], 60)
        self.assertEqual(timing['motion']['lock']['encoder']['vsync'], 22)
        self.assertNotIn('encoder', timing['motion']['home'])

    def test_power_scroll_motions_are_ordered_and_strict(self):
        rows = ('GPU encoder=lock vsync=22 window_us=400000\n'
                'GPU motion=lock frames=21 span_us=333333 p95_ms=17 over_25ms=1 '
                'source_us=30 scale_us=50 write_us=40 check_us=0\n'
                'GPU encoder=scroll vsync=19 window_us=380000\n'
                'GPU motion=scroll frames=19 span_us=316666 p95_ms=17 over_25ms=0 '
                'source_us=30 scale_us=50 write_us=40 check_us=0\n'
                'GPU encoder=scroll_back vsync=18 window_us=360000\n'
                'GPU motion=scroll_back frames=18 span_us=300000 p95_ms=17 over_25ms=0 '
                'source_us=30 scale_us=50 write_us=40 check_us=0\n'
                'GPU encoder=home vsync=25 window_us=400000\n'
                'GPU motion=home frames=25 span_us=400000 p95_ms=17 over_25ms=0 '
                'source_us=30 scale_us=50 write_us=40 check_us=0\n')
        report = '\nUI_CHECK isolated=1\n' + rows + 'GPU partial_frames=83\n' + self.total
        timing = frame_time.observations(report, 100, 95)
        self.assertEqual(list(timing['motion']), ['lock', 'scroll', 'scroll_back', 'home'])
        for old, new in (('motion=scroll_back', 'motion=scroll'),
                         ('scroll_back vsync=18 window_us=360000', 'scroll_back vsync=18 window_us=299999'),
                         ('GPU motion=scroll frames=19 span_us=316666 p95_ms=17 over_25ms=0',
                          'GPU motion=scroll frames=19 span_us=316666 p95_ms=26 over_25ms=0')):
            with self.subTest(change=old), self.assertRaises(ValueError):
                frame_time.observations(report.replace(old, new, 1), 100, 95)
        missing = report.replace('GPU motion=scroll_back frames=18 span_us=300000 p95_ms=17 over_25ms=0 '
                                 'source_us=30 scale_us=50 write_us=40 check_us=0\n', '')
        with self.assertRaises(ValueError):
            frame_time.observations(missing, 100, 95)

    def test_completed_queue(self):
        timing = frame_time.observations(self.report, 69, 65)
        report = ('GPU queue=lock live=21 overlap=1 age_us=21000 p95_ms=2 wait_us=40 block_us=0\n'
                  'GPU queue=home live=41 overlap=3 age_us=40000 p95_ms=1 wait_us=80 block_us=0\n'
                  'GPU queue=all slots=2 peak=2 live=63 overlap=4 age_us=63000 max_us=2200 '
                  'wait_us=1050 block_us=300\n')
        stats = frame_time.queue_observations(report, timing, 65)
        self.assertEqual(stats['all']['mean_us'], 1000)
        for old, new in (('slots=2', 'slots=3'), ('overlap=3', 'overlap=42'), ('max_us=2200', 'max_us=999'),
                         ('wait_us=40', 'wait_us=51'), ('p95_ms=2', 'p95_ms=0'), ('peak=2', 'peak=0'),
                         ('live=21', 'live=22'), ('live=63', 'live=66'), ('age_us=63000', 'age_us=60000'),
                         ('queue=home', 'queue=lock'), ('queue=all', 'missing')):
            with self.subTest(change=old), self.assertRaises(ValueError):
                frame_time.queue_observations(report.replace(old, new), timing, 65)

    def test_reject_truncation_and_inconsistent_counters(self):
        for old, new in (('frames=21', 'frames=1'), ('frames=41', 'frames=62'),
                         ('span_us=333333', 'span_us=0'), ('window_us=400000', 'window_us=100'),
                         ('p95_ms=32', 'p95_ms=24'), ('over_25ms=1', 'over_25ms=2'),
                         ('source_us=30', 'source_us=550'), ('partial_frames=59', 'partial_frames=66'),
                         ('checks=4', 'checks=70'), ('written=90000000', 'written=20'),
                         ('motion=home', 'motion=lock'), ('UI_CHECK isolated=1', '')):
            with self.subTest(change=old), self.assertRaises(ValueError):
                frame_time.observations(self.report.replace(old, new), 69, 65)
        for bad in ('', self.report+self.total, self.motion, self.report+'GPU encoder=lock nope\n'):
            with self.assertRaises(ValueError):
                frame_time.observations(bad, 69, 65, required=True)

_V554_KEYBOARD_REPORT = """
WM key_map window=1000002 ms=30125
WM key_frame=0 ms=30125 keys=ff000000,ff000000,ff000000
WM book_frame=0 ms=30125 book=e0e1e2,e0e1e2,e0e1e2
WM display_frame=0 ms=30125 display=e0e1e2,e0e1e2,e0e1e2
WM book_frame=1 ms=30186 book=dddedf,dddedf,e1e2e3
WM display_frame=1 ms=30195 display=dddedf,dddedf,e1e2e3
WM key_frame=1 ms=30207 keys=00000000,00000000,00000000
WM book_frame=2 ms=30213 book=d9dadb,d9dadb,e3e4e5
WM display_frame=2 ms=30233 display=d9dadb,d9dadb,e3e4e5
WM book_frame=3 ms=30245 book=d3d4d5,d3d4d5,e5e6e7
WM display_frame=3 ms=30262 display=d3d4d5,d3d4d5,e5e6e7
WM book_frame=4 ms=30278 book=cececf,cececf,e7e8e9
WM display_frame=4 ms=30295 display=cececf,cececf,e7e8e9
WM book_frame=5 ms=30311 book=c8c9c9,c8c9c9,e9eaeb
WM book_frame=6 ms=30329 book=c3c4c5,c3c4c5,ebecec
WM display_frame=5 ms=30329 display=c8c9c9,c8c9c9,e9eaeb
WM display_frame=6 ms=30345 display=c3c4c5,c3c4c5,ebecec
WM key_frame=2 ms=30351 keys=00000000,ff2f2f2f,00000000
WM key_paint ms=30351 keys=00000000,ff2f2f2f,00000000
WM book_frame=7 ms=30353 book=bebebf,bebebf,edeeee
WM key_frame=3 ms=30362 keys=00000000,ff1c1c1c,00000000
WM display_frame=7 ms=30362 display=c3c4c5,2f2f2f,ebecec
WM book_frame=8 ms=30378 book=b8b9b9,b8b9b9,eff0f0
WM display_frame=8 ms=30378 display=bebebf,2f2f2f,edeeee
WM key_frame=4 ms=30395 keys=fa000000,ff1c1c1c,00000000
WM display_frame=9 ms=30395 display=bebebf,1c1c1c,edeeee
WM book_frame=9 ms=30411 book=b4b5b5,b4b5b5,f1f1f2
WM display_frame=10 ms=30411 display=040404,1c1c1c,eff0f0
WM book_frame=10 ms=30428 book=b0b1b1,b0b1b1,f3f3f3
WM display_frame=11 ms=30428 display=040404,1c1c1c,f1f1f2
WM display_frame=12 ms=30445 display=030303,1c1c1c,f3f3f3
WM key_frame=5 ms=30712 keys=fe474747,fd0f0f0f,fa000000
WM key_settled ms=30712 keys=fe474747,fd0f0f0f,fa000000
WM display_frame=13 ms=30717 display=474747,101010,050505
WM key_edge=1 ms=30813 keys=fe474747,fd0f0f0f,fa000000 book=b0b1b1,b0b1b1,f3f3f3 display=474747,101010,050505
WM key_edge=2 ms=31325 keys=fe474747,fd0f0f0f,fa000000 book=b0b1b1,b0b1b1,f3f3f3 display=474747,101010,050505
WM key_edge=3 ms=31548 keys=fe474747,fd0f0f0f,fa000000 book=b0b1b1,b0b1b1,f3f3f3 display=474747,101010,050505
WM book_frame=11 ms=31700 book=b3b3b4,b3b3b4,f1f2f2
WM key_edge=4 ms=31700 keys=fe474747,fd0f0f0f,fa000000 book=b3b3b4,b3b3b4,f1f2f2 display=474747,101010,050505
WM book_frame=12 ms=31719 book=b8b9b9,b8b9b9,eff0f0
WM book_frame=13 ms=31741 book=bdbebe,bdbebe,eeeeef
WM book_frame=14 ms=31764 book=c1c2c2,c1c2c2,ececed
WM book_frame=15 ms=31785 book=c5c6c7,c5c6c7,eaebec
WM display_frame=14 ms=31797 display=474748,101010,050505
WM book_frame=16 ms=31811 book=cbcccc,cbcccc,e8e9ea
WM display_frame=15 ms=31820 display=484848,101010,050505
WM book_frame=17 ms=31833 book=cfd0d0,cfd0d0,e7e7e8
WM display_frame=16 ms=31844 display=484848,111111,050505
WM book_frame=18 ms=31857 book=d4d5d5,d4d5d5,e5e6e7
WM display_frame=17 ms=31866 display=484848,111111,040505
WM book_frame=19 ms=31880 book=d9dada,d9dada,e3e4e5
WM display_frame=18 ms=31886 display=484848,111111,040404
WM book_frame=20 ms=31901 book=dcddde,dcddde,e2e3e3
WM key_edge=5 ms=31901 keys=fe474747,fd0f0f0f,fa000000 book=dcddde,dcddde,e2e3e3 display=484848,111111,040404
WM book_frame=21 ms=31921 book=e0e1e2,e0e1e2,e0e1e2
WM book_settled ms=31921 book=e0e1e2,e0e1e2,e0e1e2
WM key_edge=6 ms=32101 keys=fe474747,fd0f0f0f,fa000000 book=e0e1e2,e0e1e2,e0e1e2 display=484848,111111,040404
WM key_edge=7 ms=32469 keys=fe474747,fd0f0f0f,fa000000 book=e0e1e2,e0e1e2,e0e1e2 display=484848,111111,040404
WM key_shadow=form top=523 crc=5483f9d1 window=1000002 pid=298
WM key_edge=8 ms=35109 keys=fe474747,fd0f0f0f,fa000000 book=e0e1e2,e0e1e2,e0e1e2 display=484848,111111,040404
"""


_V574_KEYBOARD_REPORT = """
WM key_map window=1000002 ms=30150
WM key_frame=0 ms=30150 keys=ff000000,ff000000,ff000000
WM book_frame=0 ms=30150 book=e0e1e2,e0e1e2,e0e1e2
WM display_frame=0 ms=30150 display=000000,000000,000000
WM display_frame=1 ms=30166 display=e0e1e2,e0e1e2,e0e1e2
WM key_frame=1 ms=30221 keys=00000000,00000000,00000000
WM book_frame=1 ms=30241 book=dbdcdd,dbdcdd,e2e3e4
WM display_frame=2 ms=30253 display=dbdcdd,dbdcdd,e2e3e4
WM book_frame=2 ms=30274 book=d6d6d7,d6d6d7,e4e5e6
WM book_frame=3 ms=30307 book=d1d2d3,d1d2d3,e6e7e8
WM display_frame=3 ms=30307 display=d6d6d7,d6d6d7,e4e5e6
WM book_frame=4 ms=30324 book=cccccd,cccccd,e8e9e9
WM display_frame=4 ms=30324 display=d1d2d3,d1d2d3,e6e7e8
WM book_frame=5 ms=30357 book=c7c7c8,c7c7c8,eaeaeb
WM display_frame=5 ms=30357 display=cccccd,cccccd,e8e9e9
WM key_frame=2 ms=30374 keys=00000000,ff2b2b2b,00000000
WM key_paint ms=30374 keys=00000000,ff2b2b2b,00000000
WM book_frame=6 ms=30374 book=c1c2c2,c1c2c2,eceded
WM display_frame=6 ms=30374 display=c7c7c8,c7c7c8,eaeaeb
WM key_frame=3 ms=30390 keys=00000000,ff1c1c1c,00000000
WM book_frame=7 ms=30390 book=bebfbf,bebfbf,edeeef
WM display_frame=7 ms=30390 display=c7c7c8,2b2b2b,eaeaeb
WM key_frame=4 ms=30407 keys=fa000000,ff1c1c1c,00000000
WM book_frame=8 ms=30407 book=b9baba,b9baba,eff0f0
WM display_frame=8 ms=30407 display=c1c2c2,1c1c1c,eceded
WM book_frame=9 ms=30423 book=b6b6b6,b6b6b6,f0f1f1
WM display_frame=9 ms=30423 display=040404,1c1c1c,edeeef
WM book_frame=10 ms=30440 book=b3b3b4,b3b3b4,f2f2f2
WM display_frame=10 ms=30440 display=040404,1c1c1c,eff0f0
WM book_frame=11 ms=30457 book=b0b1b1,b0b1b1,f3f3f3
WM display_frame=11 ms=30457 display=040404,1c1c1c,f0f1f1
WM display_frame=12 ms=30474 display=040404,1c1c1c,f2f2f2
WM display_frame=13 ms=30490 display=030303,1c1c1c,f3f3f3
WM key_frame=5 ms=30712 keys=fe474747,fd0f0f0f,fa000000
WM key_settled ms=30712 keys=fe474747,fd0f0f0f,fa000000
WM display_frame=14 ms=30716 display=474747,101010,050505
WM key_edge=1 ms=30813 keys=fe474747,fd0f0f0f,fa000000 book=b0b1b1,b0b1b1,f3f3f3 display=474747,101010,050505
WM key_edge=2 ms=31327 keys=fe474747,fd0f0f0f,fa000000 book=b0b1b1,b0b1b1,f3f3f3 display=474747,101010,050505
WM key_edge=3 ms=31548 keys=fe474747,fd0f0f0f,fa000000 book=b0b1b1,b0b1b1,f3f3f3 display=474747,101010,050505
WM key_edge=4 ms=31716 keys=fe474747,fd0f0f0f,fa000000 book=b0b1b1,b0b1b1,f3f3f3 display=474747,101010,050505
WM book_frame=12 ms=31760 book=b3b3b4,b3b3b4,f1f2f2
WM book_frame=13 ms=31778 book=bababb,bababb,efeff0
WM book_frame=14 ms=31801 book=bfbfc0,bfbfc0,edeeee
WM book_frame=15 ms=31825 book=c3c4c5,c3c4c5,ebecec
WM book_frame=16 ms=31846 book=c8c8c9,c8c8c9,eaeaeb
WM display_frame=15 ms=31852 display=484848,101010,050505
WM book_frame=17 ms=31867 book=cccccd,cccccd,e8e9ea
WM book_frame=18 ms=31889 book=cfd0d0,cfd0d0,e7e7e8
WM display_frame=16 ms=31894 display=484848,111111,050505
WM book_frame=19 ms=31908 book=d3d4d5,d3d4d5,e5e6e7
WM key_edge=5 ms=31908 keys=fe474747,fd0f0f0f,fa000000 book=d3d4d5,d3d4d5,e5e6e7 display=484848,111111,050505
WM display_frame=17 ms=31913 display=484848,111111,040505
WM book_frame=20 ms=31925 book=d7d8d9,d7d8d9,e4e4e5
WM display_frame=18 ms=31933 display=484848,111111,040404
WM book_frame=21 ms=31945 book=dadbdb,dadbdb,e2e3e4
WM book_frame=22 ms=31964 book=dddedf,dddedf,e1e2e3
WM book_frame=23 ms=31983 book=e0e1e2,e0e1e2,e0e1e2
WM book_settled ms=31983 book=e0e1e2,e0e1e2,e0e1e2
WM key_edge=6 ms=32107 keys=fe474747,fd0f0f0f,fa000000 book=e0e1e2,e0e1e2,e0e1e2 display=484848,111111,040404
WM key_edge=7 ms=32451 keys=fe474747,fd0f0f0f,fa000000 book=e0e1e2,e0e1e2,e0e1e2 display=484848,111111,040404
WM key_shadow=form top=523 crc=5483f9d1 window=1000002 pid=294
WM key_edge=8 ms=35108 keys=fe474747,fd0f0f0f,fa000000 book=e0e1e2,e0e1e2,e0e1e2 display=484848,111111,040404
WM key_shadow=name top=523 crc=5483f9d1 window=1000002 pid=294
"""


class KeyboardCaptures(unittest.TestCase):
    def test_real_capture_early_background_composite(self):
        # v455 keyboard events: the early keyboard edge is displayed while
        # the Contacts edge is between the old and settled background states.
        capture = '''
WM key_map window=1000002 ms=30186
WM key_frame=0 ms=30186 keys=ff000000,ff000000,ff000000
WM book_frame=0 ms=30186 book=e0e1e2,e0e1e2,e0e1e2
WM display_frame=0 ms=30186 display=e0e1e2,e0e1e2,e0e1e2
WM book_frame=1 ms=30249 book=dbdcdd,dbdcdd,e2e3e4
WM display_frame=1 ms=30259 display=dbdcdd,dbdcdd,e2e3e4
WM key_frame=1 ms=30265 keys=00000000,00000000,00000000
WM book_frame=2 ms=30277 book=d7d8d9,d7d8d9,e3e4e5
WM display_frame=2 ms=30291 display=d7d8d9,d7d8d9,e3e4e5
WM book_frame=3 ms=30308 book=d1d2d2,d1d2d2,e6e6e7
WM display_frame=3 ms=30324 display=d1d2d2,d1d2d2,e6e6e7
WM book_frame=4 ms=30341 book=cdcece,cdcece,e7e8e9
WM book_frame=5 ms=30358 book=c8c8c9,c8c8c9,eaeaeb
WM display_frame=4 ms=30358 display=cdcece,cdcece,e7e8e9
WM key_frame=2 ms=30391 keys=00000000,fa000000,00000000
WM key_paint ms=30391 keys=00000000,fa000000,00000000
WM book_frame=6 ms=30391 book=c3c3c4,c3c3c4,ebeced
WM display_frame=5 ms=30391 display=c8c8c9,c8c8c9,eaeaeb
WM key_frame=3 ms=30408 keys=00000000,ff1e1e1e,00000000
WM book_frame=7 ms=30408 book=bebfbf,bebfbf,edeeef
WM display_frame=6 ms=30408 display=c3c3c4,c3c3c4,ebeced
WM key_frame=4 ms=30424 keys=88141414,ff1c1c1c,00000000
WM display_frame=7 ms=30424 display=c3c3c4,040404,ebeced
WM key_frame=5 ms=30441 keys=fb000000,ff1c1c1c,02000000
WM book_frame=8 ms=30441 book=b9baba,b9baba,eff0f0
WM display_frame=8 ms=30441 display=bebfbf,1e1e1e,edeeef
WM book_frame=9 ms=30457 book=b5b6b6,b5b6b6,f1f1f2
WM display_frame=9 ms=30457 display=616161,1c1c1c,eff0f0
WM book_frame=10 ms=30474 book=b0b1b1,b0b1b1,f3f3f3
WM display_frame=10 ms=30474 display=030303,1c1c1c,edeeee
WM display_frame=11 ms=30491 display=030303,1c1c1c,efeff0
WM display_frame=12 ms=30507 display=030303,1c1c1c,f1f1f1
WM key_frame=6 ms=30712 keys=fe474747,fd0f0f0f,fa000000
WM key_settled ms=30712 keys=fe474747,fd0f0f0f,fa000000
WM display_frame=13 ms=30725 display=474747,101010,050505
WM key_edge=1 ms=30807 keys=fe474747,fd0f0f0f,fa000000 book=b0b1b1,b0b1b1,f3f3f3 display=474747,101010,050505
WM key_edge=2 ms=31334 keys=fe474747,fd0f0f0f,fa000000 book=b0b1b1,b0b1b1,f3f3f3 display=474747,101010,050505
WM key_edge=3 ms=31554 keys=fe474747,fd0f0f0f,fa000000 book=b0b1b1,b0b1b1,f3f3f3 display=474747,101010,050505
WM key_edge=4 ms=31704 keys=fe474747,fd0f0f0f,fa000000 book=b0b1b1,b0b1b1,f3f3f3 display=474747,101010,050505
WM book_frame=11 ms=31753 book=b3b3b4,b3b3b4,f1f2f2
WM book_frame=12 ms=31771 book=b8b9b9,b8b9b9,eff0f0
WM book_frame=13 ms=31795 book=bdbebe,bdbebe,eeeeef
WM book_frame=14 ms=31819 book=c3c4c4,c3c4c4,ececed
WM book_frame=15 ms=31845 book=c7c8c8,c7c8c8,eaebeb
WM display_frame=14 ms=31854 display=484848,101010,050505
WM book_frame=16 ms=31869 book=cccccd,cccccd,e8e9ea
WM book_frame=17 ms=31892 book=d0d0d1,d0d0d1,e6e7e8
WM display_frame=15 ms=31898 display=484848,111111,050505
WM book_frame=18 ms=31911 book=d4d5d5,d4d5d5,e5e6e7
WM key_edge=5 ms=31911 keys=fe474747,fd0f0f0f,fa000000 book=d4d5d5,d4d5d5,e5e6e7 display=484848,111111,050505
WM display_frame=16 ms=31921 display=484848,111111,040505
WM book_frame=19 ms=31935 book=d8d9da,d8d9da,e3e4e5
WM display_frame=17 ms=31942 display=484848,111111,040404
WM book_frame=20 ms=31955 book=dcddde,dcddde,e2e3e3
WM book_frame=21 ms=31976 book=e0e1e2,e0e1e2,e0e1e2
WM book_settled ms=31976 book=e0e1e2,e0e1e2,e0e1e2
WM key_edge=6 ms=32109 keys=fe474747,fd0f0f0f,fa000000 book=e0e1e2,e0e1e2,e0e1e2 display=484848,111111,040404
WM key_edge=7 ms=32433 keys=fe474747,fd0f0f0f,fa000000 book=e0e1e2,e0e1e2,e0e1e2 display=484848,111111,040404
WM key_edge=8 ms=35170 keys=fe474747,fd0f0f0f,fa000000 book=e0e1e2,e0e1e2,e0e1e2 display=484848,111111,040404
'''
        replay.check_keyboard_sources(capture)
        # A 7.3.9 replay observed a one-level difference at an opaque edge.
        # Report the actual unmatched display, even after the next source tick.
        opaque = capture.replace('keys=88141414,', 'keys=ff404041,').replace(
            'display=616161,', 'display=404041,')
        replay.check_keyboard_sources(opaque)
        with self.assertRaisesRegex(ValueError, r'key_frame=4 .*keys=ff404041,ff1c1c1c,00000000 '
                                    r'display_frame=9 ms=30457 display=414142,1c1c1c,eff0f0'):
            replay.check_keyboard_sources(opaque.replace('display=404041,', 'display=414142,'))

    def _slide_capture(self):
        # Based on real v452-style timings with one genuine 17 ms skipped frame.
        return '''WM key_map window=1000002 ms=30200
WM key_frame=0 ms=30200 keys=ff000000,ff000000,ff000000
WM book_frame=0 ms=30200 book=e0e1e2,e0e1e2,e0e1e2
WM display_frame=0 ms=30200 display=e0e1e2,e0e1e2,e0e1e2
WM key_frame=1 ms=30360 keys=00000000,00000000,00000000
WM book_frame=1 ms=30450 book=b0b1b1,b0b1b1,f3f3f3
WM key_frame=2 ms=30469 keys=00000000,fa000000,00000000
WM key_paint ms=30469 keys=00000000,fa000000,00000000
WM display_frame=1 ms=30486 display=b0b1b1,030303,f3f3f3
WM key_frame=3 ms=30486 keys=00000000,ff222222,00000000
WM key_frame=4 ms=30503 keys=88141414,ff1c1c1c,00000000
WM display_frame=2 ms=30519 display=5d5d5d,1c1c1c,f3f3f3
WM key_frame=5 ms=30519 keys=fb000000,ff1c1c1c,02000000
WM display_frame=3 ms=30536 display=030303,1c1c1c,f1f1f1
WM key_frame=6 ms=30795 keys=fe474747,fd0f0f0f,fa000000
WM key_settled ms=30795 keys=fe474747,fd0f0f0f,fa000000
WM display_frame=4 ms=30812 display=474747,101010,050505
WM key_edge=1 ms=30815 keys=fe474747,fd0f0f0f,fa000000 book=b0b1b1,b0b1b1,f3f3f3 display=474747,101010,050505
WM key_edge=2 ms=31305 keys=fe474747,fd0f0f0f,fa000000 book=b0b1b1,b0b1b1,f3f3f3 display=474747,101010,050505
WM key_edge=3 ms=31505 keys=fe474747,fd0f0f0f,fa000000 book=b0b1b1,b0b1b1,f3f3f3 display=474747,101010,050505
WM key_edge=4 ms=31705 keys=fe474747,fd0f0f0f,fa000000 book=b0b1b1,b0b1b1,f3f3f3 display=474747,101010,050505
WM book_frame=2 ms=31850 book=e0e1e2,e0e1e2,e0e1e2
WM book_settled ms=31850 book=e0e1e2,e0e1e2,e0e1e2
WM display_frame=5 ms=31867 display=484848,111111,040404
WM key_edge=5 ms=31905 keys=fe474747,fd0f0f0f,fa000000 book=e0e1e2,e0e1e2,e0e1e2 display=484848,111111,040404
WM key_edge=6 ms=32105 keys=fe474747,fd0f0f0f,fa000000 book=e0e1e2,e0e1e2,e0e1e2 display=484848,111111,040404
WM key_edge=7 ms=32405 keys=fe474747,fd0f0f0f,fa000000 book=e0e1e2,e0e1e2,e0e1e2 display=484848,111111,040404
WM key_edge=8 ms=35105 keys=fe474747,fd0f0f0f,fa000000 book=e0e1e2,e0e1e2,e0e1e2 display=484848,111111,040404
'''

    def test_first_shadow_and_qt_finish_are_independent_of_fixed_pixels(self):
        short = (self._slide_capture().replace('30200', '30258').replace('30360', '30300')
                 .replace('30795', '30564').replace('30812', '30581'))
        with self.assertRaisesRegex(ValueError, 'slide duration'):
            replay.check_keyboard_sources(short)
        shadow = 'WM key_onset=1 origin=60000 argb=' + ''.join(
            f'{alpha:02x}000000' for alpha in (0, 0, 0, 1, 2, 5, 8, 15, 25, 38, 57, 83)) + 'ff404041\n'
        finished = 'IME_SLIDE 90253000 90622000 350 350 1 0\n'

        def observed(source):
            def clock(match):
                i, ms = map(int, match.groups())
                return (f'WM key_clock={i} loop={ms} begin_us={ms*1000} end_us={ms*1000+200}\n' +
                        (shadow if i == 1 else '') + match[0])
            return (re.sub(r'^WM key_frame=(\d+) ms=(\d+)', clock, source, flags=re.M) +
                    'WM key_reads=151 longest_us=5000 scenes=14 waits=12\n' + finished)

        trace = observed(short)
        self.assertEqual(replay.check_keyboard_sources(trace, slide=True),
                         dict(animation_us=369000, first_paint_us=42000, probes_us=211000,
                              settled_us=306000, finished_us=364000))
        # A client stall can deliver the final source after the signal.
        late = observed(short.replace('30564', '30627').replace('30581', '30644'))
        self.assertEqual(replay.check_keyboard_sources(late, slide=True)['settled_us'], 369000)
        with self.assertRaisesRegex(ValueError, 'unbound'):
            replay.check_keyboard_sources(trace)
        invalid = {
            'legacy': short,
            'extra strip': trace + shadow,
            'extra signal': trace + finished,
            'missing strip': trace.replace(shadow, ''),
            'missing signal': trace.replace(finished, ''),
            'partial signal': trace.replace(finished, 'IME_SLIDE incomplete\n'),
            'displaced strip': trace.replace(shadow, '') + shadow,
            'wrong frame': trace.replace('onset=1', 'onset=2'),
            'display border': trace.replace('ff404041', 'ff414142'),
            'wrong alpha': trace.replace('53000000', '52000000'),
            'unrelated clock': trace.replace('origin=60000', 'origin=30000'),
            'incomplete': trace.replace('350 350', '350 349'),
            'changed duration': trace.replace('350 350', '200 200'),
            'running': trace.replace('350 1 0', '350 1 2'),
            'looped': trace.replace('350 1 0', '350 2 0'),
            'too fast': trace.replace('90622000', '90560000'),
            'too slow': trace.replace('90622000', '90953001'),
            'unrelated start': trace.replace('90253000', '90103000'),
            '149 ms after first paint': observed(short.replace('30300', '30415')),
            '299 ms after map': observed(short.replace('30258', '30265')),
            'bad composite': trace.replace('030303,1c1c1c', '030304,1c1c1c'),
        }
        for case, wrong in invalid.items():
            with self.subTest(case=case), self.assertRaises(ValueError):
                replay.check_keyboard_sources(wrong, slide=True)

    def test_keyboard_skip_and_timing_bounds(self):
        base = self._slide_capture()
        replay.check_keyboard_sources(base)
        # 5th review counterexample: 259 ms opaque grey anomaly inserted before settle.
        for dur in (26, 34, 50, 100, 259, 500):
            bad_ms = 30795 - dur
            mutated = base.replace(
                'WM key_frame=6 ms=30795 keys=fe474747,fd0f0f0f,fa000000',
                f'WM key_frame=6 ms={bad_ms} keys=ff606060,ff606060,ff606060\n'
                'WM key_frame=7 ms=30795 keys=fe474747,fd0f0f0f,fa000000')
            with self.subTest(skip_duration=dur), self.assertRaises(ValueError):
                replay.check_keyboard_sources(mutated)
        # Two consecutive skipped source frames must fail.
        consec = base.replace(
            'WM key_frame=4 ms=30503 keys=88141414,ff1c1c1c,00000000',
            'WM key_frame=4 ms=30499 keys=00000000,ff303030,00000000\n'
            'WM key_frame=5 ms=30512 keys=88141414,ff1c1c1c,00000000').replace(
            'WM key_frame=5 ms=30519', 'WM key_frame=6 ms=30525').replace(
            'WM key_frame=6 ms=30795', 'WM key_frame=7 ms=30795')
        with self.subTest(case='consecutive_skips'), self.assertRaises(ValueError):
            replay.check_keyboard_sources(consec)
        # Excessive lag between source frame and its matching composite (> 50 ms).
        late_disp = base.replace(
            'WM display_frame=2 ms=30519 display=5d5d5d,1c1c1c,f3f3f3',
            'WM display_frame=2 ms=30560 display=5d5d5d,1c1c1c,f3f3f3')
        with self.subTest(case='excessive_lag'), self.assertRaises(ValueError):
            replay.check_keyboard_sources(late_disp)
        # Composite appearing before the source frame that supposedly produced it.
        early_comp = base.replace(
            'WM display_frame=1 ms=30486 display=b0b1b1,030303,f3f3f3',
            'WM display_frame=1 ms=30460 display=b0b1b1,030303,f3f3f3')
        with self.subTest(case='composite_before_source'), self.assertRaisesRegex(
                ValueError, 'key_frame=2 ms=30469 next_ms=30486 display_ms=30460,30519'):
            replay.check_keyboard_sources(early_comp)
        # Stale key frame (> 25 ms past supersede) cannot explain a later display frame.
        stale_key = base.replace(
            'WM display_frame=3 ms=30536 display=030303,1c1c1c,f1f1f1',
            'WM display_frame=3 ms=30536 display=030303,1c1c1c,f1f1f1\n'
            'WM display_frame=4 ms=30560 display=5d5d5d,1c1c1c,f3f3f3').replace(
            'WM display_frame=4 ms=30812', 'WM display_frame=5 ms=30812').replace(
            'WM display_frame=5 ms=31867', 'WM display_frame=6 ms=31867')
        with self.subTest(case='stale_key'), self.assertRaises(ValueError):
            replay.check_keyboard_sources(stale_key)
        # Arbitrary unexplainable grey early display frame (old e0..f4 loophole).
        bogus_early = base.replace(
            'WM display_frame=3 ms=30536 display=030303,1c1c1c,f1f1f1',
            'WM display_frame=3 ms=30536 display=030303,1c1c1c,e5e5e5\n'
            'WM display_frame=4 ms=30540 display=030303,1c1c1c,f1f1f1').replace(
            'WM display_frame=4 ms=30812', 'WM display_frame=5 ms=30812').replace(
            'WM display_frame=5 ms=31867', 'WM display_frame=6 ms=31867')
        with self.subTest(case='bogus_early_grey'), self.assertRaises(ValueError):
            replay.check_keyboard_sources(bogus_early)
        # Stale Contacts background in key_edge sample direct composite check.
        stale_book = base.replace(
            'WM key_edge=5 ms=31905 keys=fe474747,fd0f0f0f,fa000000 book=e0e1e2,e0e1e2,e0e1e2 display=484848,111111,040404',
            'WM key_edge=5 ms=31905 keys=fe474747,fd0f0f0f,fa000000 book=e0e1e2,e0e1e2,e0e1e2 display=474747,101010,050505')
        with self.subTest(case='stale_book_edge'), self.assertRaises(ValueError):
            replay.check_keyboard_sources(stale_book)
        # Stale Contacts background (> 25 ms past supersede) cannot explain a display frame.
        stale_book_disp = base.replace(
            'WM display_frame=5 ms=31867 display=484848,111111,040404',
            'WM display_frame=5 ms=31880 display=474747,101010,050505\n'
            'WM display_frame=6 ms=31895 display=484848,111111,040404')
        with self.subTest(case='stale_book_disp'), self.assertRaises(ValueError):
            replay.check_keyboard_sources(stale_book_disp)
        # Unmatched skipped source frame with no display sample before next_ms.
        no_disp_during_skip = base.replace(
            'WM key_frame=3 ms=30486 keys=00000000,ff222222,00000000',
            'WM key_frame=3 ms=30487 keys=00000000,ff222222,00000000')
        with self.subTest(case='no_display_during_skip'), self.assertRaises(ValueError):
            replay.check_keyboard_sources(no_disp_during_skip)
        # First painted frame (paint_ms) cannot be skipped even if duration <= 25 ms.
        skip_paint = base.replace(
            'WM display_frame=1 ms=30486 display=b0b1b1,030303,f3f3f3\n',
            '').replace('WM display_frame=2', 'WM display_frame=1').replace(
            'WM display_frame=3', 'WM display_frame=2').replace(
            'WM display_frame=4', 'WM display_frame=3').replace(
            'WM display_frame=5', 'WM display_frame=4')
        with self.subTest(case='skip_paint_frame'), self.assertRaises(ValueError):
            replay.check_keyboard_sources(skip_paint)
        # Skipped frame after a black source frame cannot pass.
        skip_after_black = base.replace(
            'WM key_frame=2 ms=30469 keys=00000000,fa000000,00000000',
            'WM key_frame=2 ms=30469 keys=ff000000,ff000000,ff000000').replace(
            'WM key_paint ms=30469 keys=00000000,fa000000,00000000',
            'WM key_paint ms=30486 keys=00000000,ff222222,00000000')
        with self.subTest(case='skip_after_black'), self.assertRaises(ValueError):
            replay.check_keyboard_sources(skip_after_black)
        # Regression: opaque grey frame placed inside the valid early phase with no composite.
        grey_259_full = base.replace(
            'WM key_frame=3 ms=30486 keys=00000000,ff222222,00000000',
            'WM key_frame=3 ms=30486 keys=ff606060,ff606060,ff606060').replace(
            'WM key_frame=4 ms=30503', 'WM key_frame=4 ms=30745')
        with self.subTest(case='grey_259_mid'), self.assertRaises(ValueError):
            replay.check_keyboard_sources(grey_259_full)

        # The 12 ms spacing bound still applies when a source frame has no
        # matching composite: 11 ms would make such a skip too dense.
        tight_skip = base.replace(
            'WM key_frame=3 ms=30486 keys=00000000,ff222222,00000000',
            'WM key_frame=3 ms=30480 keys=00000000,ff222222,00000000')
        with self.subTest(case='skip_too_close'), self.assertRaises(ValueError):
            replay.check_keyboard_sources(tight_skip)

    def test_keyboard_composite_provenance(self):
        """The composited keyboard needs a time-valid source derivation.

        An independent review forged the original v452 trace by changing
        only display_frame=12 and key_edge=1 to an in-range grey value: the
        abnormal composite lasted 203 ms and covered the first fixed sample.
        The value lies between the recorded early and mid states and no
        Maliit frame and Contacts background can compose it.
        """
        base = """
WM key_map window=1000002 ms=30253
WM key_frame=0 ms=30253 keys=ff000000,ff000000,ff000000
WM book_frame=0 ms=30253 book=e0e1e2,e0e1e2,e0e1e2
WM display_frame=0 ms=30253 display=e0e1e2,e0e1e2,e0e1e2
WM key_frame=1 ms=30325 keys=00000000,00000000,00000000
WM book_frame=1 ms=30352 book=dddedf,dddedf,e1e2e3
WM display_frame=1 ms=30364 display=dddedf,dddedf,e1e2e3
WM book_frame=2 ms=30381 book=d6d7d8,d6d7d8,e4e5e5
WM book_frame=3 ms=30403 book=d1d2d2,d1d2d2,e6e6e7
WM display_frame=2 ms=30403 display=d6d7d8,d6d7d8,e4e5e5
WM book_frame=4 ms=30436 book=cdcece,cdcece,e8e8e9
WM display_frame=3 ms=30436 display=d1d2d2,d1d2d2,e6e6e7
WM book_frame=5 ms=30453 book=c8c9c9,c8c9c9,e9eaeb
WM display_frame=4 ms=30453 display=cdcece,cdcece,e8e8e9
WM key_frame=2 ms=30470 keys=00000000,fa000000,00000000
WM key_paint ms=30470 keys=00000000,fa000000,00000000
WM key_frame=3 ms=30486 keys=00000000,ff222222,00000000
WM book_frame=6 ms=30486 book=c3c4c5,c3c4c5,ebecec
WM display_frame=5 ms=30486 display=c8c9c9,040404,e9eaeb
WM key_frame=4 ms=30503 keys=17000000,ff1c1c1c,00000000
WM book_frame=7 ms=30503 book=c0c0c1,c0c0c1,edeeee
WM display_frame=6 ms=30503 display=c3c4c5,040404,ebecec
WM key_frame=5 ms=30519 keys=fa000000,ff1c1c1c,00000000
WM display_frame=7 ms=30519 display=b1b2b3,1c1c1c,ebecec
WM book_frame=8 ms=30536 book=bbbbbb,bbbbbb,efeff0
WM display_frame=8 ms=30536 display=040404,1c1c1c,edeeee
WM book_frame=9 ms=30553 book=b6b6b7,b6b6b7,f1f1f1
WM display_frame=9 ms=30553 display=040404,1c1c1c,efeff0
WM book_frame=10 ms=30569 book=b1b1b1,b1b1b1,f2f3f3
WM display_frame=10 ms=30569 display=040404,1c1c1c,f1f1f1
WM display_frame=11 ms=30586 display=030303,1c1c1c,f2f3f3
WM book_frame=11 ms=30592 book=b0b1b1,b0b1b1,f3f3f3
WM display_frame=12 ms=30602 display=030303,1c1c1c,f3f3f3
WM key_frame=6 ms=30795 keys=fe474747,fd0f0f0f,fa000000
WM key_settled ms=30795 keys=fe474747,fd0f0f0f,fa000000
WM key_edge=1 ms=30800 keys=fe474747,fd0f0f0f,fa000000 book=b0b1b1,b0b1b1,f3f3f3 display=030303,1c1c1c,f3f3f3
WM display_frame=13 ms=30805 display=474747,101010,050505
WM key_edge=2 ms=31336 keys=fe474747,fd0f0f0f,fa000000 book=b0b1b1,b0b1b1,f3f3f3 display=474747,101010,050505
WM key_edge=3 ms=31557 keys=fe474747,fd0f0f0f,fa000000 book=b0b1b1,b0b1b1,f3f3f3 display=474747,101010,050505
WM key_edge=4 ms=31704 keys=fe474747,fd0f0f0f,fa000000 book=b0b1b1,b0b1b1,f3f3f3 display=474747,101010,050505
WM book_frame=12 ms=31863 book=b3b3b4,b3b3b4,f1f2f2
WM book_frame=13 ms=31881 book=b8b9b9,b8b9b9,eff0f0
WM book_frame=14 ms=31903 book=bdbdbd,bdbdbd,eeeeef
WM key_edge=5 ms=31903 keys=fe474747,fd0f0f0f,fa000000 book=bdbdbd,bdbdbd,eeeeef display=474747,101010,050505
WM book_frame=15 ms=31926 book=c1c2c2,c1c2c2,eceded
WM book_frame=16 ms=31947 book=c5c6c7,c5c6c7,eaebec
WM display_frame=14 ms=31957 display=474748,101010,050505
WM book_frame=17 ms=31970 book=cacbcc,cacbcc,e9e9ea
WM display_frame=15 ms=31976 display=484848,101010,050505
WM book_frame=18 ms=31990 book=cecfd0,cecfd0,e7e8e9
WM display_frame=16 ms=32002 display=484848,101111,050505
WM book_frame=19 ms=32014 book=d2d3d4,d2d3d4,e5e6e7
WM display_frame=17 ms=32019 display=484848,111111,040505
WM book_frame=20 ms=32033 book=d6d6d7,d6d6d7,e4e5e6
WM display_frame=18 ms=32040 display=484848,111111,040405
WM book_frame=21 ms=32053 book=dadbdc,dadbdc,e2e3e4
WM display_frame=19 ms=32058 display=484848,111111,040404
WM book_frame=22 ms=32072 book=dddedf,dddedf,e1e2e3
WM book_frame=23 ms=32093 book=e0e1e2,e0e1e2,e0e1e2
WM book_settled ms=32093 book=e0e1e2,e0e1e2,e0e1e2
WM key_edge=6 ms=32100 keys=fe474747,fd0f0f0f,fa000000 book=e0e1e2,e0e1e2,e0e1e2 display=484848,111111,040404
WM key_edge=7 ms=32405 keys=fe474747,fd0f0f0f,fa000000 book=e0e1e2,e0e1e2,e0e1e2 display=484848,111111,040404
WM key_shadow=form top=523 crc=5483f9d1 window=1000002 pid=295
WM key_edge=8 ms=35130 keys=fe474747,fd0f0f0f,fa000000 book=e0e1e2,e0e1e2,e0e1e2 display=484848,111111,040404
"""
        replay.check_keyboard_sources(base)
        early = replay._display_rgb('030303,1c1c1c,f2f3f3')
        mid = replay._display_rgb(replay.DISPLAY_MID)
        forged = '303030,151515,808080'
        forged_rgb = replay._display_rgb(forged)
        self.assertTrue(replay._display_between(forged_rgb, early, mid))
        keys = [replay._key_pixels(value) for value in re.findall(
            r'^WM key_frame=\d+ ms=\d+ keys=([0-9a-f,]{26})$', base, re.M)]
        books = [replay._rgb3(value) for value in re.findall(
            r'^WM book_frame=\d+ ms=\d+ book=([0-9a-f,]{20})$', base, re.M)]
        self.assertNotIn(forged_rgb, {replay._composite_key(key, book)
                                      for key in keys for book in books})

        # Reproduce the exact review counterexample: two records change.
        self.assertEqual(base.count('display=030303,1c1c1c,f3f3f3'), 2)
        forged_report = base.replace('display=030303,1c1c1c,f3f3f3',
                                     'display=' + forged)
        self.assertEqual(forged_report.count('display=' + forged), 2)
        with self.assertRaises(ValueError):
            replay.check_keyboard_sources(forged_report)

        displays = [(int(index), int(ms), value) for index, ms, value in re.findall(
            r'^WM display_frame=(\d+) ms=(\d+) display=([0-9a-f,]{20})$', base, re.M)]
        # Different starts and durations of the same unexplained picture.
        durations = set()
        for index in (5, 7, 9, 11, 12, 13):
            _, ms, value = displays[index]
            duration = displays[index + 1][1] - ms
            durations.add(duration)
            old = f'WM display_frame={index} ms={ms} display={value}'
            self.assertIn(old, base)
            changed = base.replace(old, f'WM display_frame={index} ms={ms} display={forged}')
            with self.subTest(start=ms, duration=duration), self.assertRaises(ValueError):
                replay.check_keyboard_sources(changed)
        self.assertIn(203, durations)

        # The abnormal state recovers 5..50 ms after the fixed sample.
        for delay in (5, 20, 35, 50):
            changed = forged_report.replace(
                'WM display_frame=13 ms=30805', f'WM display_frame=13 ms={30800 + delay}')
            with self.subTest(recover=delay), self.assertRaises(ValueError):
                replay.check_keyboard_sources(changed)

        # A complete anomaly between two fixed sample instants.
        for when in (31000, 32200):
            changed = _keyboard_insert_display(base, when, forged)
            with self.subTest(when=when), self.assertRaises(ValueError):
                replay.check_keyboard_sources(changed)

        # A recorded state is only valid within its bounded time window.
        for when, value in ((30590, '040404,1c1c1c,e0e1e2'),
                            (30830, '030303,1c1c1c,f3f3f3')):
            changed = _keyboard_insert_display(base, when, value)
            with self.subTest(stale=when), self.assertRaises(ValueError):
                replay.check_keyboard_sources(changed)
        future = base.replace('WM display_frame=13 ms=30805', 'WM display_frame=13 ms=30620')
        with self.subTest(stale='future'), self.assertRaises(ValueError):
            replay.check_keyboard_sources(future)

        # A normal source sequence with one extra wrong composited frame.
        changed = _keyboard_insert_display(base, 30560, forged)
        with self.subTest(case='inserted'), self.assertRaises(ValueError):
            replay.check_keyboard_sources(changed)

        # Wrong frames in the early, mid and mid-to-final fade phases.
        for old, new in (
                ('WM display_frame=11 ms=30586 display=030303,1c1c1c,f2f3f3',
                 'WM display_frame=11 ms=30586 display=303030,151515,808080'),
                ('WM display_frame=13 ms=30805 display=474747,101010,050505',
                 'WM display_frame=13 ms=30805 display=474747,101010,050506'),
                ('WM display_frame=15 ms=31976 display=484848,101010,050505',
                 'WM display_frame=15 ms=31976 display=484748,101110,050505')):
            self.assertIn(old, base)
            with self.subTest(phase=old), self.assertRaises(ValueError):
                replay.check_keyboard_sources(base.replace(old, new))

        # The substituted fade frame is between its neighbours and moves
        # monotonically, yet no time-valid source can composite to it.
        before = replay._display_rgb('474748,101010,050505')
        after = replay._display_rgb('484848,101111,050505')
        monotone = replay._display_rgb('484748,101110,050505')
        for pixel in range(3):
            for channel in range(3):
                self.assertLessEqual(before[pixel][channel], monotone[pixel][channel])
                self.assertLessEqual(monotone[pixel][channel], after[pixel][channel])
        self.assertTrue(replay._display_between(monotone, mid,
                                                replay._display_rgb(replay.DISPLAY_FINAL)))

        # One altered fixed sample display point, and one altered channel of
        # a recorded composited frame, are both rejected.
        sample = ('WM key_edge=4 ms=31704 keys=fe474747,fd0f0f0f,fa000000 '
                  'book=b0b1b1,b0b1b1,f3f3f3 display=474747,101010,050505')
        self.assertIn(sample, base)
        with self.subTest(case='sample'), self.assertRaises(ValueError):
            replay.check_keyboard_sources(base.replace(sample, sample[:-1] + '6'))
        with self.subTest(case='channel'), self.assertRaises(ValueError):
            replay.check_keyboard_sources(base.replace(
                'WM display_frame=13 ms=30805 display=474747,101010,050505',
                'WM display_frame=13 ms=30805 display=474747,101010,050506'))

        # Positive controls: the unchanged base holds the mid edge for over
        # a second while its sources stay valid, and the final edge to the
        # last fixed sample.  A real missed display tick and a real bounded
        # display catch-up remain accepted.
        self.assertGreaterEqual(31957 - 30805, 1000)
        self.assertGreaterEqual(35130 - 32058, 3000)
        replay.check_keyboard_sources(base)
        replay.check_keyboard_sources(_keyboard_drop_displays(base, {9}))
        replay.check_keyboard_sources(base.replace(
            'WM display_frame=13 ms=30805', 'WM display_frame=13 ms=30830'))

    def test_real_capture_short_animation_and_final_edge(self):
        """v554: the real 11 ms observation and a quantised final edge.

        A 60 Hz deadline is normally 16-17 ms, but an XDamage wake-up can run
        the sampling loop early.  The report records such a wake as
        book_frame=7 at 30353 between the source observations at 30351 and
        30362, so the single 11 ms interval is an observation interval with
        independent sampling evidence, not a faster animation.  Its fifth
        fixed sample shows the final composited value while the Contacts
        background is still fading: the sample's own source and recorded
        background compose exactly to that value.
        """
        base = _V554_KEYBOARD_REPORT
        replay.check_keyboard_sources(base)

        # The reported counterexample: key_frame=2 and key_paint moved to
        # 0, 1, 2 or 5 ms before key_frame=3.  The display composites stay
        # valid, so the timing itself must reject them.
        k2 = 'WM key_frame=2 ms=30351 keys=00000000,ff2f2f2f,00000000'
        p2 = 'WM key_paint ms=30351 keys=00000000,ff2f2f2f,00000000'
        self.assertIn(k2, base)
        self.assertIn(p2, base)
        for gap in (0, 1, 2, 5):
            when = 30362 - gap
            changed = base.replace(
                k2, f'WM key_frame=2 ms={when} keys=00000000,ff2f2f2f,00000000')
            changed = changed.replace(
                p2, f'WM key_paint ms={when} keys=00000000,ff2f2f2f,00000000')
            with self.subTest(short_gap=gap), self.assertRaises(ValueError):
                replay.check_keyboard_sources(changed)

        # Duplicate and reversed animation timestamps are not sampling
        # jitter: one inspection emits at most one source sample.
        k3 = 'WM key_frame=3 ms=30362 keys=00000000,ff1c1c1c,00000000'
        self.assertIn(k3, base)
        for when in (30351, 30340):
            changed = base.replace(
                k3, f'WM key_frame=3 ms={when} keys=00000000,ff1c1c1c,00000000')
            with self.subTest(when=when), self.assertRaises(ValueError):
                replay.check_keyboard_sources(changed)

        # Paint-to-settle is still 361 ms, but the local step is only 6 ms.
        # The unmodified base keeps the evidence-backed 11 ms observation.
        compressed = base.replace(
            k3, 'WM key_frame=3 ms=30357 keys=00000000,ff1c1c1c,00000000')
        with self.subTest(case='local_compression'), self.assertRaisesRegex(
                ValueError, 'ms=30351 next_ms=30357 gap=6 wake_ms=30353 repeated=False'):
            replay.check_keyboard_sources(compressed)

        # Two adjacent short intervals cannot be explained by one XDamage
        # wake-up; move the next animation step to 30373 as well.
        k4 = 'WM key_frame=4 ms=30395 keys=fa000000,ff1c1c1c,00000000'
        self.assertIn(k4, base)
        adjacent = base.replace(
            k4, 'WM key_frame=4 ms=30373 keys=fa000000,ff1c1c1c,00000000')
        with self.subTest(case='adjacent_short'), self.assertRaisesRegex(
                ValueError, 'ms=30362 next_ms=30373 gap=11 .*repeated=True'):
            replay.check_keyboard_sources(adjacent)

        # An early final composited value is not an alternative spelling of
        # the settled state.  Drop the later frames first so the numbering,
        # order and adjacent-frame uniqueness all stay valid; the final
        # value at 31820 has no source/background composite and must fail
        # that exact check (not a duplicate-frame check).
        early_final = _keyboard_drop_displays(base.replace(
            'WM display_frame=15 ms=31820 display=484848,101010,050505',
            'WM display_frame=15 ms=31820 display=484848,111111,040404'),
            {16, 17, 18})
        with self.subTest(case='early_final'), self.assertRaisesRegex(
                ValueError, 'no valid source'):
            replay.check_keyboard_sources(early_final)

        # Settling the Contacts background outside the original completion
        # window cannot be excused by an otherwise valid final picture.
        late_book = base.replace(
            'WM book_frame=21 ms=31921 book=e0e1e2,e0e1e2,e0e1e2',
            'WM book_frame=21 ms=32521 book=e0e1e2,e0e1e2,e0e1e2').replace(
            'WM book_settled ms=31921 book=e0e1e2,e0e1e2,e0e1e2',
            'WM book_settled ms=32521 book=e0e1e2,e0e1e2,e0e1e2')
        with self.subTest(case='late_background'), self.assertRaises(ValueError):
            replay.check_keyboard_sources(late_book)

        # P2: display_frame 12 changes one blue channel by one.  It is
        # derivable at 30445..30453 only, through the expiring interpolation
        # of the earlier Contacts state; the rest of its 272 ms hold has no
        # valid source or background.  Before the hold check it passed.
        sustained = base.replace(
            'WM display_frame=12 ms=30445 display=030303,1c1c1c,f3f3f3',
            'WM display_frame=12 ms=30445 display=030303,1c1c1c,f3f3f2')
        with self.subTest(case='sustained_one_channel'), \
                self.assertRaisesRegex(ValueError, 'no valid source'):
            replay.check_keyboard_sources(sustained)

        # Different starts and durations of the same expiring interpolation.
        for when in (30429, 30439, 30449):
            shifted = base.replace(
                'WM display_frame=12 ms=30445 display=030303,1c1c1c,f3f3f3',
                f'WM display_frame=12 ms={when} display=030303,1c1c1c,f3f3f2')
            with self.subTest(case='sustained_start', when=when), \
                    self.assertRaisesRegex(ValueError, 'no valid source'):
                replay.check_keyboard_sources(shifted)

        # P2 second form: inserting a reverted older-background composite at
        # 30452 also lapses 265 ms before the next display change.
        reverted = _keyboard_insert_display(base, 30452, '040404,1c1c1c,f1f1f2')
        with self.subTest(case='reverted_background'), \
                self.assertRaisesRegex(ValueError, 'no valid source'):
            replay.check_keyboard_sources(reverted)

    def test_keyboard_initial_display_hold(self):
        """v554: the initial display frame's entire hold needs a source.

        While the mapped Maliit window is still black its display may be
        only the Contacts background (as in v554) or the mapped black
        composite (as in v574).  That pre-visible mapping state cannot exempt
        the rest of the opening: after the first non-black state is
        time-valid the ordinary composite provenance applies to every
        millisecond, and the old background cannot outlive its supersede
        window.
        """
        base = _V554_KEYBOARD_REPORT
        replay.check_keyboard_sources(base)
        for count in range(1, 10):
            dropped = _keyboard_drop_displays(base, set(range(1, count + 1)))
            with self.subTest(deleted_initial_displays=count), \
                    self.assertRaisesRegex(ValueError, 'no valid source'):
                replay.check_keyboard_sources(dropped)
        # The first display change can be delayed to the next independent
        # Contacts observation without leaving an unsupported millisecond.
        # One millisecond later the recorded book_frame=2 observation is
        # inside the tail and rejects the hold.
        first = 'WM display_frame=1 ms=30195 display=dddedf,dddedf,e1e2e3'
        self.assertIn(first, base)
        for when, valid in ((30212, True), (30213, True),
                            (30214, False), (30220, False)):
            delayed = base.replace(
                first, f'WM display_frame=1 ms={when} display=dddedf,dddedf,e1e2e3')
            with self.subTest(delayed_first_display=when):
                if valid:
                    replay.check_keyboard_sources(delayed)
                else:
                    with self.assertRaisesRegex(ValueError, 'no valid source'):
                        replay.check_keyboard_sources(delayed)
        # The background has already darkened while the old initial display
        # stays: its source window expires before the next display change.
        changed_background = base.replace(
            'WM book_frame=1 ms=30186 book=dddedf,dddedf,e1e2e3',
            'WM book_frame=1 ms=30150 book=dddedf,dddedf,e1e2e3')
        with self.subTest(case='background_changed_initial_display_stays'), \
                self.assertRaisesRegex(ValueError, 'no valid source'):
            replay.check_keyboard_sources(changed_background)

    def test_keyboard_hold_sampling_gap_is_bounded(self):
        """The residual tail is one 60 Hz sampling gap, not a new grace.

        An unsupported tail after a source window expires can be an unseen
        sampling gap only when it is within one 60 Hz frame_deadline tick,
        contains no independent WM source observation, and the frame was
        explained for at least as long as the gap it leaves unexplained.
        """
        base = _V554_KEYBOARD_REPORT
        # The three reported counterexamples on the unchanged source data.
        with self.subTest(case='a_deleted_middle_frames'), \
                self.assertRaisesRegex(ValueError, 'no valid source'):
            replay.check_keyboard_sources(_keyboard_drop_displays(base, {4, 5}))
        backstep = base.replace(
            'WM display_frame=11 ms=30428 display=040404,1c1c1c,f1f1f2',
            'WM display_frame=11 ms=30419 display=b4b5b5,1c1c1c,f1f1f2').replace(
            'WM display_frame=12 ms=30445 display=030303,1c1c1c,f3f3f3',
            'WM display_frame=12 ms=30471 display=030303,1c1c1c,f3f3f3')
        with self.subTest(case='b_reverted_pixel'), \
                self.assertRaisesRegex(ValueError, 'no valid source'):
            replay.check_keyboard_sources(backstep)
        one_channel = base.replace(
            'WM display_frame=12 ms=30445 display=030303,1c1c1c,f3f3f3',
            'WM display_frame=12 ms=30445 display=030303,1c1c1c,f3f3f2')
        with self.subTest(case='c_fifty_millisecond_recovery'), \
                self.assertRaisesRegex(ValueError, 'no valid source'):
            replay.check_keyboard_sources(_keyboard_insert_display(
                one_channel, 30504, '030303,1c1c1c,f3f3f3'))

        # Different starts and durations.  The expiring interpolation ends
        # at 30454 for each start.  The longer makes the accepted tail reach
        # exactly one sampling tick; the other cases reach the same bound
        # through the required explained prefix.  The next millisecond on
        # each side fails with the same no-source reason.
        restore = '030303,1c1c1c,f3f3f3'
        for start, longest in ((30429, 30471), (30439, 30469),
                               (30449, 30459), (30445, 30463)):
            shifted = base.replace(
                'WM display_frame=12 ms=30445 display=030303,1c1c1c,f3f3f3',
                f'WM display_frame=12 ms={start} display=030303,1c1c1c,f3f3f2')
            with self.subTest(start=start, case='at_expiry'):
                replay.check_keyboard_sources(_keyboard_insert_display(
                    shifted, 30454, restore))
            with self.subTest(start=start, case='longest_gap'):
                replay.check_keyboard_sources(_keyboard_insert_display(
                    shifted, longest, restore))
            with self.subTest(start=start, case='one_ms_too_long'), \
                    self.assertRaisesRegex(ValueError, 'no valid source'):
                replay.check_keyboard_sources(_keyboard_insert_display(
                    shifted, longest + 1, restore))

        # Delaying display_frame=9 by one millisecond puts the recorded
        # key_frame=4 at 30395 strictly inside display_frame=8's tail.  Its
        # length is still within one tick, but the observation proves the
        # sampler ran while the stale picture was still displayed.
        watched = base.replace(
            'WM display_frame=9 ms=30395 display=bebebf,1c1c1c,edeeee',
            'WM display_frame=9 ms=30396 display=bebebf,1c1c1c,edeeee')
        with self.subTest(case='observation_inside_tail'), \
                self.assertRaisesRegex(ValueError, 'no valid source'):
            replay.check_keyboard_sources(watched)

        # A frame valid only at a source-window boundary cannot renew the
        # exemption it just used.  At 30387 display_frame=8 is valid for one
        # millisecond and its tail is seven; with only the one-tick bound
        # this passes, but its supported prefix no longer pays for the gap.
        boundary_only = base.replace(
            'WM display_frame=8 ms=30378 display=bebebf,2f2f2f,edeeee',
            'WM display_frame=8 ms=30387 display=bebebf,2f2f2f,edeeee')
        with self.subTest(case='renewed_at_boundary'), \
                self.assertRaisesRegex(ValueError, 'no valid source'):
            replay.check_keyboard_sources(boundary_only)
        # Two such boundary frames in sequence also do not accumulate an
        # exemption across frames: the first renewal is still rejected.
        accumulated = boundary_only.replace(
            'WM display_frame=9 ms=30395 display=bebebf,1c1c1c,edeeee',
            'WM display_frame=9 ms=30390 display=bebebf,1c1c1c,edeeee')
        with self.subTest(case='accumulated_boundary_renewal'), \
                self.assertRaisesRegex(ValueError, 'no valid source'):
            replay.check_keyboard_sources(accumulated)

        # A "recovery" that is itself a pixel backstep is not a recovery;
        # nor is a second backstep after an accepted short gap.
        for case, changed in (
                ('backstep_at_recovery', _keyboard_insert_display(
                    one_channel, 30454, '040404,1c1c1c,f1f1f2')),
                ('recovery_then_backstep', _keyboard_insert_display(
                    _keyboard_insert_display(one_channel, 30454, restore),
                    30463, '040404,1c1c1c,f1f1f2'))):
            with self.subTest(case=case), \
                    self.assertRaisesRegex(ValueError, 'no valid source'):
                replay.check_keyboard_sources(changed)

        # Ordinary missed display samples with no observation inside their
        # tails remain accepted.
        for dropped in (5, 6, 7, 8, 11, 15, 16, 17):
            with self.subTest(legal_missed_display=dropped):
                replay.check_keyboard_sources(
                    _keyboard_drop_displays(base, {dropped}))

    def test_real_capture_black_initial_mapping(self):
        """v574 opens on the opaque black mapped Maliit frame, then background.

        At the 30150 map the sample is the exact black composite of
        key_frame=0 with the Contacts background.  display_frame=1 at 30166
        is e0e1e2, before key_frame=1 records transparency at 30221.  The
        previous settled-first-frame assertion rejected this real capture.
        The opening may begin with that mapped black composite; it must
        reach the settled Contacts background before the early slide frame,
        and the bare-background mapping component applies to every opening
        hold until the first non-black state is time-valid.  Later holds
        keep the ordinary composite provenance.
        """
        replay.check_keyboard_sources(_V574_KEYBOARD_REPORT)
        self.assertIn(
            'WM display_frame=0 ms=30150 display=000000,000000,000000',
            _V574_KEYBOARD_REPORT)
        with self.subTest(case='missing_initial_settled_background'), \
                self.assertRaisesRegex(ValueError, 'wrong initial composited frame'):
            replay.check_keyboard_sources(
                _keyboard_drop_displays(_V574_KEYBOARD_REPORT, {1}))

        # The same opening shape derived from v554 is accepted: the black
        # mapped frame is followed by the bare settled background until the
        # first non-black source state becomes time-valid.
        black = _V554_KEYBOARD_REPORT.replace(
            'WM display_frame=0 ms=30125 display=e0e1e2,e0e1e2,e0e1e2',
            'WM display_frame=0 ms=30125 display=000000,000000,000000')
        replay.check_keyboard_sources(_keyboard_insert_display(
            black, 30166, 'e0e1e2,e0e1e2,e0e1e2'))
        with self.subTest(case='black_without_settled_background'), \
                self.assertRaisesRegex(ValueError, 'wrong initial composited frame'):
            replay.check_keyboard_sources(black)
        # A colour that no source window explains is still rejected by the
        # frame-0 hold check, not only by the opening-shape check.
        with self.subTest(case='unexplained_first_frame'), \
                self.assertRaisesRegex(ValueError, 'no valid source'):
            replay.check_keyboard_sources(_V574_KEYBOARD_REPORT.replace(
                'WM display_frame=0 ms=30150 display=000000,000000,000000',
                'WM display_frame=0 ms=30150 display=070707,070707,070707'))

    def test_events_overlay_rejects_broken_error_icon(self):
        def paint(rgb, x0, y0, x1, y1, color):
            for y in range(y0, y1):
                for x in range(x0, x1):
                    offset = (y*480 + x)*3
                    rgb[offset:offset+3] = color

        base = bytearray(480*854*3)
        paint(base, 20, 55, 100, 85, bytes((230, 230, 230)))  # date pixels
        # Without overlay=True, only date + empty bottom is checked.
        replay.check_render('events', base, overlay=False)
        # Overlay requires a bright weather widget with zero red error pixels.
        with self.assertRaisesRegex(ValueError, 'broken or missing Events weather widget'):
            replay.check_render('events', base, overlay=True)
        good = base.copy()
        paint(good, 360, 60, 420, 90, bytes((90, 90, 90)))
        replay.check_render('events', good, overlay=True)
        broken = good.copy()
        paint(broken, 380, 65, 395, 80, bytes((200, 30, 30)))
        with self.assertRaisesRegex(ValueError, 'broken or missing Events weather widget'):
            replay.check_render('events', broken, overlay=True)
