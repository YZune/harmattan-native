"""Desktop assembly, readback identity and timing with no firmware or USB."""
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))

import build
import apps_replay as apps
import desktop
import desktop_replay as replay
import frame_time
import hardware
import receiver
import retail_ui as ui


class Desktop(unittest.TestCase):
    def test_native_home_uses_original_launch_timeout(self):
        from types import SimpleNamespace
        base = desktop.HOME_STYLE
        files = {base+'libmeegotouchhome.css': b'@import "custom.css";',
                 base+'libmeegotouchhome-default.css': b'launch-timeout: 5000;'}
        tree = SimpleNamespace(rows=files, resolve=lambda key: files.get(key, b''))
        desktop.check_home_style(tree, True)
        with self.assertRaises(ValueError):
            desktop.check_home_style(tree, False)
        files[base+'custom.css'] = desktop.CUSTOM_STYLE
        desktop.check_home_style(tree, False)
        with self.assertRaises(ValueError):
            desktop.check_home_style(tree, True)
        del files[base+'custom.css']
        files[base+'libmeegotouchhome-default.css'] = desktop.CUSTOM_STYLE
        with self.assertRaises(ValueError):
            desktop.check_home_style(tree, True)

    def test_separate_offline_replay(self):
        info = dict(bytes=123, seconds=150, wifi=False, retail_ui=True, desktop=True, sha256='2'*64)
        meta = dict(hardware=info, mode='ui-check', keyboard=True, organiser=True, system_ui=True,
                    ams641rw=True, chinese=True, desktop_check=True)
        self.assertTrue(ui.mode(meta))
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
        for path, record in desktop.LATE.items():
            if path in desktop.MUSIC_FILES:
                self.assertTrue(path.startswith(('lib/', 'usr/lib/gstreamer-0.10/')) or path in {
                    'usr/bin/music-suite', 'usr/bin/qmafw-dbus-wrapper',
                    'usr/lib/qmafw-plugin/libqmafw-gst-renderer-plugin.so',
                    'usr/share/qmafw/mafw-gst-renderer-plugin.conf'})
            else:
                self.assertTrue(path.startswith(('lib/', 'usr/share/userguide/contents/images/')))
            self.assertRegex(record['sha256'], r'^[0-9a-f]{64}$')
            self.assertGreater(record['size'], 0)

    def test_desktop_services_in_finished_capture(self):
        index = 'EXIT gallery-index=0\n'
        feed = 'EXIT events=0\n'
        done = index + 'EXIT settings-check=0\n' + feed
        ui.check_desktop_services(done)
        ui.check_desktop_services(done + 'EXIT media-service=0\n')
        for bad in (index, feed, feed + index, done + feed, done.replace('events=0', 'events=1'),
                    done + 'EXIT media-service=1\n', done + 'EXIT tracker-store=139\n'):
            with self.subTest(text=bad), self.assertRaises(ValueError):
                ui.check_desktop_services(bad)

    def test_original_shortcuts_keep_their_exec(self):
        for app, name in desktop.APPS.items():
            entry = ('[Desktop Entry]\nExec=/usr/bin/invoker --type=m /usr/bin/'+app+'\n').encode()
            service = ('X-Maemo-Service='+name+'\n').encode()
            self.assertEqual(desktop.launcher(entry+service, name), entry)
            for altered in (entry, entry+service*2, entry+service.upper()):
                with self.assertRaises(ValueError):
                    desktop.launcher(altered, name)

    def test_quick_launch_targets_are_real_offline_apps(self):
        self.assertEqual(desktop.SHORTCUTS, {
            'etc/xdg/meegotouchhome-nokia/applications/quicklaunchbar%d.desktop' % i:
                '/usr/share/applications/%s.desktop' % name
            for i, name in enumerate(('contacts', 'gallery', 'calc', 'notes'))
        })
        self.assertEqual(apps.ROLES['quick'], 'clock')

    def test_contact_form_requires_both_header_and_keyboard(self):
        canvas = bytearray(480*854*3)
        header = ui.sha(replay.crop(canvas, 0, 36, 460, 204))
        keys = ui.sha(replay.crop(canvas, 0, 542, 480, 762))
        with patch.dict(replay.REGIONS, form=((0, 36, 460, 204), header)), \
                patch.object(replay, 'LETTER_KEYS', {keys}):
            replay.check_render('form', canvas)
            for row in (50, 596):
                changed = canvas.copy()
                changed[row*1440] = 1
                with self.assertRaises(ValueError):
                    replay.check_render('form', changed)

    def test_menu_player_tracks_state_without_unmuting(self):
        blank = bytes(480*854*3)
        with patch.object(replay, 'check_menu') as levels:
            apps.check_render('muted', blank)
            self.assertEqual(levels.call_args.args[0], 'muted')
            playing = bytearray(blank)
            playing[400*1440] = 255
            with self.assertRaises(ValueError):
                apps.check_render('muted', playing)
            box, _ = apps.REGIONS['menu_playing']
            with patch.dict(apps.REGIONS, menu_playing=(box, ui.sha(replay.crop(playing, *box)))):
                apps.check_render('menu_playing', playing)
                self.assertEqual(levels.call_args.args[0], 'muted')
                with self.assertRaises(ValueError):
                    apps.check_render('menu_paused', playing)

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
        self.assertFalse(any(replay.crop(stable, 143, 60, 223, 140)))

    def test_only_a_valid_calendar_can_change_across_launcher_shots(self):
        first = bytes(480*854*3)
        later = bytearray(first)
        later[(60*480+143)*3] = 1
        clock = 'CLOCK source=host sample=1735660700 realtime=1735660700'
        names = ('home', 'again')
        days = list(ui.CALENDAR_DATES)
        for index, data in ((30, first), (0, later)):
            days[index] = ui.sha(replay.crop(data, 143, 60, 223, 140))
        with patch.object(ui, 'CALENDAR_DATES', days):
            expected = ui.body_digest('home', first, clock, names)
            self.assertEqual(ui.body_digest('again', later, clock, names), expected)
            self.assertNotEqual(ui.body_digest('app', later, '', names), expected)
            with self.assertRaises(ValueError):
                ui.body_digest('home', later, clock, names)
            later[(139*480+223)*3] = 2
            self.assertNotEqual(ui.body_digest('again', later, clock, names), expected)
            later[(139*480+222)*3] = 3
            with self.assertRaises(ValueError):
                ui.body_digest('again', later, clock, names)

    def test_gallery_index_is_local_and_exact(self):
        rows = {n for n in set(ui.LATE) | set(ui.PINS) if n.startswith('usr/share/backgrounds/')}
        data = desktop.media_index(rows)
        self.assertEqual(data.count(b'nmm:Photo'), 30)
        self.assertEqual(data.count(b'file:///home/user/MyDocs/Pictures/'), 60)
        self.assertIn(b'Blue%20lights.jpg', data)
        self.assertNotIn(b'http:', data)
        short = rows - {'usr/share/backgrounds/Blue lights.jpg'}
        for bad in (short, rows | {'usr/share/backgrounds/extra.jpg'},
                    short | {'usr/share/backgrounds/a".jpg'}, short | {'usr/share/backgrounds/a.png'}):
            with self.assertRaises(ValueError):
                desktop.media_index(bad)

    def test_sound_slider_requires_board_confirmation_and_restore(self):
        report = ('MAIN_VOLUME read=1\nMAIN_VOLUME set=2\n'
                  'UI_TEST image=22 label=tones front=duicontrolpanel.launch\nMAIN_VOLUME set=1\n')
        ui.check_sound_steps(report)
        ready = 'WM sound_slider=0 stable_ms=4051 tap_ms=4350\n'
        traced = report.replace('MAIN_VOLUME set=2', ready+'MAIN_VOLUME set=2')
        self.assertEqual(ui.check_sound_steps(traced, composited=True), 4350)
        for bad in (report, report+ready, ready+report, traced+ready, traced.replace('slider=0','slider=1'),
                    traced.replace('4350','6001'), traced.replace('4051','4200')):
            with self.assertRaises(ValueError):
                ui.check_sound_steps(bad, composited=True)
        for bad in (report.replace('set=2', 'set=3'), report.replace('tones', 'phone'),
                    report.split('MAIN_VOLUME set=1')[0], report+'MAIN_VOLUME set=1\n',
                    report.replace('MAIN_VOLUME set=2\n', '')+'MAIN_VOLUME set=2\n'):
            with self.assertRaises(ValueError):
                ui.check_sound_steps(bad)
        with patch.object(ui, 'sha', return_value=ui.TITLES['tones']):
            black = bytes(480*854*3)
            ui.check_render('tones', black)
            with self.assertRaisesRegex(ValueError, 'volume slider'):
                ui.check_render('tones', black, extended=True)

    def test_music_uses_the_same_five_tones_and_private_queues(self):
        data = '\n'.join(desktop.songs())
        self.assertEqual(data.count('nmm:MusicPiece'), 5)
        self.assertEqual(tuple(title+'.mp3' for title, _, _ in desktop.TRACKS), hardware.TONES)
        for i, (title, seconds, created) in enumerate(desktop.TRACKS, 1):
            row = data.splitlines()[i+1]
            self.assertEqual(row.count(f'file:///etc/tone{i}.mp3'), 2)
            self.assertIn(f'nie:contentCreated "{created}" ; nie:title "{title}"', row)
            self.assertIn(f'nfo:duration {seconds} ; nmm:trackNumber {i}', row)
        self.assertEqual(len(set(desktop.PLAYLISTS)), 16)
        for service in desktop.PLAYLISTS:
            self.assertRegex(service, r'^com\.nokia\.mafw\.playlist\.mafw[0-9a-f]{36}$')
            self.assertIn(service, desktop.SERVICES)
        self.assertNotIn(b'<allow own="*"', build.session_bus(True, True, extended=True))
        self.assertEqual(hardware.permissions('usr/share/qmafw/mafw-gst-renderer-plugin.conf'), 0o644)

    def test_music_requires_muted_nonzero_audio_and_visible_progress(self):
        report = ('MAIN_VOLUME read=1\nMAIN_VOLUME set=0\n'
                  'AUDIO muted=50176\nAUDIO muted=98304\nAUDIO muted=148480\n')
        positions = dict(playing=50, advanced=115, paused=144)
        self.assertEqual(apps.check_playback(report, positions), 148480)
        for change in (report.replace('set=0', 'set=1'), report+'MAIN_VOLUME set=3\n',
                       report.replace('50176', '50175'), report.replace('98304', '50176'),
                       report.replace('148480', '?'), report.split('AUDIO')[0]):
            with self.assertRaises(ValueError):
                apps.check_playback(change, positions)
        for change in (dict(playing=6), dict(advanced=50), dict(paused=112)):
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

    def test_replay_agrees_with_selected_windows(self):
        steps = (SRC/'desktop_check.h').read_text()
        snaps = re.findall(r'SNAP\(\d+, (\w+)\)', steps)
        self.assertEqual(snaps, replay.SHOTS)
        self.assertEqual(len(snaps), len(set(snaps)))
        self.assertLessEqual(len(snaps), receiver.FRAME_COUNT_LIMIT)
        self.assertEqual(set(snaps), set(replay.ROLES))
        self.assertEqual(set(replay.ROLES.values()), {'contacts', 'gallery', 'userguide', 'home', 'fajita-settings'})
        self.assertEqual(steps.count('LEAVE_UP('), 1)
        self.assertTrue(set(desktop.APPS) <= set(replay.ROLES.values()) | set(apps.ROLES.values()))
        self.assertTrue(set(replay.REGIONS) | set(replay.MENU) <= set(snaps))
        for box, digest in replay.REGIONS.values():
            self.assertRegex(digest, r'^[0-9a-f]{64}$')
            x, y, right, bottom = box
            self.assertTrue(0 <= x < right <= 480 and 0 <= y < bottom <= 854)
        for label in (*replay.REGIONS, *replay.MENU, 'switcher', 'after_switch', 'events', 'scrolled'):
            with self.subTest(label=label), self.assertRaises(ValueError):
                replay.check_render(label, bytes(480*854*3))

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
        steps = (SRC/'apps_check.h').read_text()
        snaps = re.findall(r'SNAP\(\d+, (\w+)\)', steps)
        self.assertEqual(snaps, apps.SHOTS)
        self.assertEqual(len(snaps), len(set(snaps)))
        self.assertLessEqual(len(snaps), receiver.FRAME_COUNT_LIMIT)
        self.assertEqual(set(snaps), set(apps.ROLES))
        self.assertEqual(set(apps.ROLES.values()), {
            'calc', 'clock', 'notes', 'organiser', 'gallery', 'fajita-settings', 'music-suite', 'home'})
        self.assertEqual(steps.count('LEAVE('), 7)
        self.assertEqual(steps.count('QUICK('), 1)
        self.assertEqual(steps.count('PLAY_PAUSE('), 2)
        self.assertEqual(steps.count('LEAVE_UP('), 2)
        for label in (*apps.REGIONS, 'switcher', 'candidates', 'committed', 'saved_zh', 'from_event', 'events',
                      'muted', 'playing', 'advanced', 'paused'):
            with self.subTest(label=label), self.assertRaises(ValueError):
                apps.check_render(label, bytes(480*854*3))

    def test_foreground_class_and_identity(self):
        text = ('UI_CHECK isolated=1\nX_WINDOW 23 gallery/Gallery xy=0,0 wh=480x854 depth=24\n'
                'FRONT gallery id=23\nUI_TEST image=0 label=grid front=gallery window=23 '
                'lock=0 phase=0 hash=01234567\nEND status=0 updates=99 touch=0 swipes=5 cancelled=0 errors=0\n')
        def parse(report):
            return ui.replay_images(report, shots=['grid'], roles=replay.ROLES, swipes=5, cancelled=0)
        self.assertEqual(parse(text), [('grid', '23', '0', '01234567')])
        for old, new in (('Gallery', 'Contacts'), ('front=gallery', 'front=contacts'),
                         ('window=23', 'window=24'), ('touch=0', 'touch=1'), ('grid', 'tools')):
            with self.assertRaises(ValueError):
                parse(text.replace(old, new))

    def test_reopened_book_requires_new_process_and_actual_close(self):
        text = ('PROCESS FirstBook /usr/bin/contacts pid=200 QtGui=1 libfajita-contacts.so=1 emulation=0\n'
                'OWNER FirstBook pid=200 uid=1000 gid=1000\nCLOSE request id=c0000e\n'
                'DISMISS contacts id=c0000e dy=690\nOWNER AddressBook pid=203 uid=1000 gid=1000\n')
        replay.check_relaunch(text, 'c0000e')
        for old, new in (('pid=203', 'pid=200'), ('FirstBook', 'AddressBook'),
                         ('dy=690', 'dy=0'), ('libfajita-contacts.so=1', 'libfajita-contacts.so=0'),
                         ('CLOSE request', 'RAISE'), ('id=c0000e', 'id=2000b')):
            with self.assertRaises(ValueError):
                replay.check_relaunch(text.replace(old, new), 'c0000e')

    def test_arm_clients_and_modules(self):
        programs = {}
        text = ''
        for name, (path, library) in replay.CLIENTS.items():
            pid = programs.setdefault(path, len(programs)+20)
            gui = int(path not in ('bin/screen-service', desktop.STORE))
            text += (f'PROCESS {name} /{path} pid={pid} QtGui={gui} {library}=1 emulation=0\n'
                     f'OWNER {name} pid={pid} uid=1000 gid=1000\n')
        self.assertEqual(ui.client_owners(text, replay.CLIENTS), list(replay.CLIENTS))
        for old, new in (('libfajita-contacts.so=1', 'libfajita-contacts.so=0'),
                         ('libtracker-data.so', 'other.so'), ('uid=1000', 'uid=0'),
                         ('emulation=0', 'emulation=1'), ('StatusVolume', 'Other')):
            with self.assertRaises(ValueError):
                ui.client_owners(text.replace(old, new), replay.CLIENTS)


class FrameTime(unittest.TestCase):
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

    def test_layer_counts(self):
        line = ('GPU layers=53 reused=47 captures=11 bypasses=2 fades=7 verified=7 samples=60 shm=9\n')
        hw = dict(turnip_frames=116, x_reads=150, shared_reads=88, volume_overlay_frames=18, cpu_fallback=False)
        result = frame_time.composition(line, hw)
        self.assertEqual(result['root_reads'], 90)
        self.assertEqual(result['shared_captures'], 9)
        self.assertTrue(result['translated_checked'] and result['fade_checked'])
        for a, b in (('layers=53', 'layers=62'), ('verified=7', 'verified=3'), ('fades=7', 'fades=19'),
                     ('reused=47', 'reused=54'), ('captures=11', 'captures=1'), ('shm=9', 'shm=12'),
                     ('samples=60', 'samples=63'), ('verified=7', 'verified=6'), ('GPU', 'skip')):
            with self.subTest(change=a), self.assertRaises(ValueError):
                frame_time.composition(line.replace(a, b), hw)
        with self.assertRaises(ValueError):
            frame_time.composition(line*2, hw)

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
