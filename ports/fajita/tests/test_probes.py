"""A short capture must never be accepted as an ordinary replay."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import probes
import probe_groups
import linux739
import retail_ui


def manifest(probe):
    return dict(mode='ui-check', kernel_release=linux739.RELEASE, probe=probe, ams641rw=True, organiser=True, system_ui=True,
                keyboard=True, chinese=True, page_flip=True, card_cache=True, card_filter=True,
                card_worker=True, hardware=dict(bytes=42, sha256='1'*64, seconds=150, wifi=False,
                                                retail_ui=True, desktop=True, mcompositor=True))


class ProbeTests(unittest.TestCase):
    def test_game_launch_requires_the_unique_icon_at_the_layer_clamp(self):
        home = bytes(854*1440)
        report = 'UI_TEST image=4 label=game_scrolled front=home\n'
        icon = b'\x81\x70\x61'*80
        self.enterContext(patch.object(probes, 'GAME_ICON', retail_ui.sha(icon*80)))

        def paint(frame, y):
            for row in range(y-40, y+40):
                start = row*1440 + (411-40)*3
                frame[start:start+len(icon)] = icon

        for trimmed, y, other in ((False, 628, 776), (True, 776, 628)):
            frame = bytearray(home)
            paint(frame, y)
            tile = f'WM tile=angrybirdsfreemagic y={y}\n'
            probes.check_game_scroll(frame, home, report+tile, trimmed=trimmed)
            for bad in (report, tile+report, report+tile+tile, report+tile.replace(str(y), str(other))):
                with self.subTest(report=bad), self.assertRaises(ValueError):
                    probes.check_game_scroll(frame, home, bad, trimmed=trimmed)
            self.assertRaises(ValueError, probes.check_game_scroll, frame, home, report+tile, trimmed=not trimmed)
            for row in (36, y):
                damaged = frame.copy()
                damaged[row*1440+411*3] ^= 1
                with self.subTest(row=row), self.assertRaises(ValueError):
                    probes.check_game_scroll(damaged, home, report+tile, trimmed=trimmed)
            paint(frame, other)
            with self.assertRaisesRegex(ValueError, 'ambiguous'):
                probes.check_game_scroll(frame, home, report+tile, trimmed=trimmed)

    def test_music_booster_is_first_observed_on_the_song_and_reused(self):
        slot = retail_ui.launcher.ALL_APPS.index('usr/bin/music-suite')+1
        photo = 'MEDIA action=1\nWM media=next_photo pid=31\n'
        song = 'MEDIA action=2\n[OK] Media open rc=0\n'
        launch = f'BOOST app={slot} pid=41\n'
        frame = 'WM media=audio pid=41\n'
        playlist = 'MEDIA action=3\nWM media=list_first pid=41\n'
        text = photo+song+launch+frame+playlist
        probes.check_music_dispatch(text, '41')
        for bad in (photo+launch+song+frame, photo+song+frame+launch, text+launch,
                    text.replace(launch, ''), text.replace(launch, launch.replace('pid=41', 'pid=42')),
                    text.replace(frame, 'WM media=audio_again pid=41\n')):
            with self.subTest(report=bad), self.assertRaisesRegex(ValueError, 'Music dispatch'):
                probes.check_music_dispatch(bad, '41')

    def test_office_warm_launch_requires_a_verified_return_to_the_same_window(self):
        import office

        def page(key):
            return f'UI_TEST image=4 label={key} front=office-tools window=a02 lock=0\nWM office={key} pid=31\n'

        def raised(start, key, pid):
            return (f'UI_TEST image=6 label={start} front=home window=a01 lock=0\n'
                    f'BOOST invoker={pid} pid=47\nFRONT office-tools id=a02\n' + page(key))
        good = page('documents') + raised('pdf_home', 'first_list', 45) + raised('office_home', 'office_return', 48)
        self.assertEqual(office.warm_raises(good), {45, 48})
        for old, new in (('pid=31', 'pid=33'), ('id=a02', 'id=a03'), ('window=a02', 'window=a01'),
                         ('invoker=48', 'invoker=45'), ('BOOST invoker=45', 'BOOST app=16'),
                         ('FRONT office', 'BOOST app=16 pid=47\nFRONT office'), ('office_home', 'pdf_home')):
            with self.subTest(change=old), self.assertRaises(ValueError):
                office.warm_raises(good.replace(old, new, 1))

        from launcher import APPS, check_runtime
        entry = 'usr/bin/office-tools'
        code = APPS.index(entry)+1
        start = ('THEME pid=39 ready=1\nLAUNCHER pid=42 ready=1\n'
                 'PROCESS Theme /usr/bin/mthemedaemon pid=39 QtGui=1 libQtSvg.so.4=1 emulation=0\n'
                 'OWNER Theme pid=39 uid=1000 gid=1000\n'
                 'PROCESS Launcher /usr/bin/applauncherd.bin pid=42 QtGui=1 libapplauncherd.so=1 emulation=0\n'
                 'OWNER Launcher pid=42 uid=1000 gid=1000\n')
        front = f'BOOST invoker=40 pid=31\nBOOST app={code} pid=31\n'
        viewer = f'BOOST invoker=46 pid=47\nBOOST app={code} pid=47\n'
        first = f'BOOST invoker=41 pid=32\nBOOST app={code} pid=32\n'
        text = (start + front + page('documents') + first + raised('pdf_home', 'first_list', 45) +
                viewer + raised('office_home', 'office_return', 48).replace('pid=47', 'pid=49'))
        meta = manifest('office')
        result = check_runtime(text, meta)
        self.assertEqual(result['requests'], 5)
        self.assertEqual(result['launches'], [entry]*3)
        self.assertRaises(ValueError, check_runtime, text, manifest('feeds'))
        for bad in (text.replace('invoker=46', 'invoker=45'), text.replace('invoker=48', 'invoker=47'),
                    text.replace(viewer, 'BOOST invoker=46 pid=47\n'), text+'BOOST invoker=55 pid=50\n'):
            self.assertRaises(ValueError, check_runtime, bad, meta)

    def test_office_requires_two_different_full_pages_and_a_reordered_list(self):
        import office
        self.assertEqual(set(office.PAGES), set(probes.OFFICE_ROLES))
        self.assertEqual(office.PAGES['documents'], office.PAGES['first_list'])
        self.assertEqual(len(set(office.PAGES.values())), 4)
        blank = bytes(854*1440)
        for key in office.PAGES:
            digest = office.page_digest(key, blank)
            self.assertNotIn(digest, (*office.PAGES.values(), *office.YESTERDAY.values()))
            # Only the three lists exclude the live clock.
            changed = office.page_digest(key, b'!' + blank[1:])
            self.assertEqual(changed != digest, key.endswith('_doc'))
            self.assertNotEqual(office.page_digest(key, blank[:-1] + b'!'), digest)
            self.assertRaises(ValueError, office.page_digest, key, blank[:-1])
        self.assertRaises(ValueError, office.page_digest, 'missing', blank)

    def test_office_section_follows_the_session_clock_and_tracker_day(self):
        import office
        from datetime import datetime
        for stamp, previous in (('2026-12-31T15:59:59Z', False), ('2026-12-31T16:00:00Z', True),
                                ('2026-12-31T23:59:59Z', True), ('2027-01-01T00:00:00Z', False)):
            dt = datetime.fromisoformat(stamp)
            when = int(dt.timestamp())
            pages = office.PAGES | office.YESTERDAY if previous else office.PAGES
            with self.subTest(stamp=stamp):
                office.check_pages(pages, when, [[dt, dt]]*3)
                for key in office.PAGES:
                    other = office.PAGES[key] if previous else office.YESTERDAY.get(key)
                    if key.endswith('_doc'):
                        other = pages['documents']
                    self.assertRaises(ValueError, office.check_pages, pages | {key: other}, when, [[dt, dt]]*3)
                for invalid in (None, when+1, when-211):
                    self.assertRaises(ValueError, office.check_pages, pages, invalid, [[dt, dt]]*3)
        before = datetime.fromisoformat('2026-12-31T23:59:59Z')
        after = datetime.fromisoformat('2027-01-01T00:00:00Z')
        self.assertRaisesRegex(ValueError, 'mixed Office document dates', office.check_pages,
                               office.PAGES, int(before.timestamp()), [[before, after]]*3)
        self.assertRaisesRegex(ValueError, 'incomplete Office pages', office.check_pages,
                               office.YESTERDAY, int(before.timestamp()), [[before, before]]*3)

    def test_office_keeps_the_index_and_two_separate_viewers(self):
        import office
        from datetime import datetime
        when = int(datetime.fromisoformat('2026-12-17T09:32:00Z').timestamp())
        def query(phase, odt, pdf):
            return (f'[OK] PR1.3 Office {phase} rc=0\nResults:\n'
                    f'  51, Alpha.odt, application/vnd.oasis.opendocument.text, 2026-12-17T09:32:{odt}Z\n'
                    f'  52, Beta.pdf, application/pdf, 2026-12-17T09:32:{pdf}Z\n\n')
        def service(role, pid):
            return f'[OK] PR1.3 {role} owner rc=0\n{pid}\n\n'
        good = ''.join(f'OWNER {role} pid={pid} uid=1000 gid=1000\n'
                       for role, pid in zip(('Office', 'OfficeTracker', 'PdfViewer', 'OfficePdf',
                                             'WordsViewer', 'OfficeWords'), (21, 21, 22, 22, 23, 23)))
        good += ('WM office=documents pid=21\n' + service('Office', 21) + query('index', 10, 10) +
                 service('viewer', 22) + query('view', 10, 23) +
                 'WM office=first_doc pid=22\nWM office=first_list pid=21\n' +
                 service('viewer', 23) + query('view', 45, 23) +
                 'WM office=second_doc pid=23\nWM office=office_return pid=21\n')
        self.assertEqual(office.check_flow(good, office.PAGES, when)['recent'], ['Alpha.odt', 'Beta.pdf'])
        late = good.replace('T09:', 'T16:')
        self.assertRaises(ValueError, office.check_flow, late, office.PAGES, when+7*3600)
        self.assertEqual(office.check_flow(late, office.PAGES | office.YESTERDAY, when+7*3600)['viewers'], 2)
        for old, new in (('Office index', 'Office view'), ('OfficePdf pid=22', 'OfficePdf pid=23'),
                         ('\n22\n', '\n21\n'), ('  52,', '  51,'), ('application/pdf', 'text/plain'),
                         ('first_list pid=21', 'first_list pid=22'), ('second_doc pid=23', 'second_doc pid=21'),
                         ('rc=0', 'rc=2'), (':45Z', ':10Z'), (':23Z', ':10Z'),
                         ('  51, Alpha', '  49, Alpha'), ('\n\n', '\n  extra\n\n')):
            with self.subTest(change=old), self.assertRaises(ValueError):
                office.check_flow(good.replace(old, new, 1), office.PAGES, when)

    def test_office_samples_exist_only_in_the_office_replay(self):
        from types import SimpleNamespace
        from zipfile import ZipFile
        from io import BytesIO
        import office
        samples = office.samples()
        self.assertEqual(samples, office.samples())
        self.assertTrue(all(0 < len(data) < 4096 for data in samples.values()))
        with ZipFile(BytesIO(samples['etc/Alpha.odt'])) as doc:
            self.assertEqual(doc.read('mimetype'), b'application/vnd.oasis.opendocument.text')
            self.assertIn(b'Reading a document', doc.read('content.xml'))
        pdf = samples['etc/Beta.pdf']
        start = int(pdf.split(b'startxref\n')[1].splitlines()[0])
        self.assertEqual(pdf[start:start+4], b'xref')
        for i, line in enumerate(pdf[start:].splitlines()[3:8], 1):
            self.assertTrue(pdf[int(line[:10]):].startswith(f'{i} 0 obj'.encode()))
        for enabled in (False, True):
            files = {'init': b'', 'bin/xbridge': b''}
            if enabled:
                files.update(samples)
                files.update({'init': b'/etc/Alpha.odt /etc/Beta.pdf PR1.3 Office index '
                                      b'/home/user/MyDocs/Documents /run/office-view',
                              'bin/xbridge': b'WM office= /run/office-view'})
            tree = SimpleNamespace(rows=files, resolve=files.__getitem__)
            meta = dict(sources={}, probe='office' if enabled else 'search')
            office.verify(tree, meta, {})
            with self.assertRaises(ValueError):
                office.verify(tree, meta, samples)
            for name in samples:
                with self.subTest(name=name, enabled=enabled), self.assertRaises(ValueError):
                    files[name] = b'wrong'
                    office.verify(tree, meta, {})
                if enabled:
                    files[name] = samples[name]
                else:
                    del files[name]

    def test_feeds_excludes_only_clock_and_local_publication_times(self):
        self.assertEqual(set(probes.FEED_PAGES), set(probes.FEED_ROLES))
        self.assertEqual(probes.FEED_PAGES['channels'], probes.FEED_PAGES['feed_return'])
        self.assertEqual(len(set(probes.FEED_PAGES.values())), 5)
        page = bytearray(854*1440)
        for key in probes.FEED_PAGES:
            self.assertRegex(probes.FEED_PAGES[key], r'^[a-f0-9]{64}$')
            base = probes.feed_body(key, page)
            for x, y, ignore in ((251, 10, True), (26, 192, False), (46, 137, key == 'post'),
                                 (8, 224, False), (30, 222, key in ('articles', 'updated')),
                                 (450, 80, False), (453, 814, False)):
                index = (y*480+x)*3
                page[index] = 1
                self.assertEqual(probes.feed_body(key, page) == base, ignore)
                page[index] = 0
        self.assertRaises(ValueError, probes.feed_body, 'post', page[1:])
        self.assertRaises(ValueError, probes.feed_body, 'unknown', page)

    def test_feeds_requires_one_article_read_by_the_original_window(self):
        services = ('OWNER FeedReader pid=52 uid=1000 gid=1000\n'
                    'OWNER FeedEngine pid=19 uid=1000 gid=1000\n'
                    'OWNER TrackerStore pid=21 uid=1000 gid=1000\n')
        steps = dict(channels='[OK] PR1.3 feed prepare rc=0\nFEEDS stage=prepare reader=52 engine=19 '
                              'store=21 defaults=2 item=701 read=0\n',
                     updated='[OK] PR1.3 feed read rc=0\nFEEDS subscriptions=2,3,2 engine=19\nFEEDS stage=read reader=52 engine=19 '
                             'store=21 defaults=2 item=701 read=1\n')
        good = services + ''.join(f'WM feeds={shot} pid=52\n'+steps.get(shot, '') for shot in probes.FEED_ROLES)
        self.assertEqual(probes.check_feeds(good), dict(defaults=2, read=True, subscriptions=[2, 3, 2]))
        for old, new in [('read=0', 'read=1'), ('read=1', 'read=0'), ('engine=19', 'engine=3'),
                         ('subscriptions=2,3,2', 'subscriptions=2,3,3'),
                         ('reader=52', 'reader=3'), ('store=21', 'store=19'), ('defaults=2', 'defaults=3'),
                         ('[OK]', '[FAIL]'), ('read rc=0', 'read rc=9'), ('item=701', 'item=107'), ('post pid=52', 'post pid=35'),
                         ('feed_return pid=52', 'feed_return pid=53'), ('uid=1000', 'uid=0')]:
            self.assertRaises(ValueError, probes.check_feeds, good.replace(old, new, 1))
        for bad in ('', good*2, good+steps['updated'], steps['updated']+good.replace(steps['updated'], ''),
                    good.replace(steps['channels'], '')+steps['channels']):
            self.assertRaises(ValueError, probes.check_feeds, bad)

    def test_search_links_windows_and_index_to_the_saved_contact_and_application(self):
        ids = {'contacts': 55, 'search': 65, 'calc': 75}
        owners = ('OWNER Search pid=65 uid=1000 gid=1000\nOWNER AddressBook pid=55 uid=1000 gid=1000\n'
                  'OWNER Calculator pid=75 uid=1000 gid=1000\n')
        db = '[OK] PR1.3 search index rc=0\nINDEX source=10002 indexed=10002 saved=10039 contact=10039\n'
        wm = ''.join(f'WM search={key} pid={ids[role]}\n' for key, role in probes.SEARCH_ROLES.items())
        text = db+owners+wm
        self.assertTrue(probes.check_search(text)['contact'])
        for bad in (text+db, text+owners, text+wm, owners+wm, db+wm, db+owners,
                    text.replace('indexed=10002', 'indexed=1'), text.replace('contact=10039', 'contact=1'),
                    text.replace('10039', '10002'), text.replace('rc=0', 'rc=1'),
                    text.replace('matches pid=65', 'matches pid=55'), text.replace('five pid=75', 'five pid=65'),
                    text.replace('card pid=55', 'card pid=65')):
            self.assertRaises(ValueError, probes.check_search, bad)

    def test_search_covers_both_result_actions_and_all_search_views(self):
        _, shots, swipes, apps = probes.CASES['search']
        self.assertEqual(apps, ('contacts', 'search', 'calc'))
        self.assertEqual(swipes, 3)
        self.assertEqual(set(probes.SEARCH_PAGES),
                         {key for key, client in probes.SEARCH_ROLES.items() if client == 'search'} | {'card'})
        self.assertEqual([key for key in shots.split() if key in probes.SEARCH_ROLES], list(probes.SEARCH_ROLES))
        self.assertIn('saved contact_home locked_again awake search', shots)
        self.assertIn('matches zero five calc_home resumed person card final_home', shots)

    def test_search_pixels_keep_text_icons_and_selection(self):
        from unittest.mock import patch

        blank = bytes(854*1440)
        def changed(x, y):
            body = bytearray(blank)
            body[(y*480+x)*3] = 1
            return body

        def with_icon(frame, tile):
            body = bytearray(frame)
            top, bottom, left, right = probes.SEARCH_ICON
            width = (right-left)*3
            for row in range(top, bottom):
                start = (480*row+left)*3
                body[start:start+width] = tile[(row-top)*width:(row-top+1)*width]
            return body

        self.assertEqual(len(probes.SEARCH_CALENDAR_DATES), 31)
        self.assertEqual(len(set(probes.SEARCH_CALENDAR_DATES)), 31)
        for digest in probes.SEARCH_CALENDAR_DATES:
            self.assertRegex(digest, r'^[a-f0-9]{64}$')

        self.assertEqual(probes.search_body('card', blank), probes.sha(blank))
        for x, y in ((2, 0), (32, 74), (52, 140), (479, 853)):
            self.assertNotEqual(probes.search_body('card', changed(x, y)), probes.sha(blank))

        # 2026-12-19 12:00:00 CST (day 19) and 23:58:00 CST (midnight rollover to day 20).
        day19_utc = 1797652800
        rollover_utc = 1797695880
        icons = [bytes([d, (d*7) % 256, (d*13) % 256]) * (64*64) for d in range(1, 32)]
        icon_hashes = tuple(probes.sha(tile) for tile in icons)
        old_mask = (461, 497, 23, 73)
        enlarged = (460, 505, 20, 82)
        extra_990 = [(x, y) for y in range(*enlarged[:2]) for x in range(*enlarged[2:])
                     if not (old_mask[0] <= y < old_mask[1] and old_mask[2] <= x < old_mask[3])]
        self.assertEqual(len(extra_990), 990)

        for key in ('search', 'matches', 'resumed', 'person'):
            expected = probes.search_body(key, blank)
            x = probes.SEARCH_PAGES[key][0]
            for col in (x, x+1):
                self.assertEqual(probes.search_body(key, changed(col, 74)), expected)
            for col, row in ((x-1, 74), (x+2, 74), (x, 94), (42, 128), (198, 144), (70, 661)):
                self.assertNotEqual(probes.search_body(key, changed(col, row)), expected)
            for px, py in ((45, 487), (79, 475), (61, 502), (79, 505)):
                self.assertEqual(probes.search_body(key, changed(px, py)) == expected,
                                 key in ('search', 'resumed'))
            for px, py in ((45, 407), (82, 475), (79, 508), (15, 475), (80, 475)):
                self.assertNotEqual(probes.search_body(key, changed(px, py)), expected)
            self.assertRaises(ValueError, probes.check_search_frame, key, blank, day19_utc)

        for key in ('search', 'resumed'):
            good_tile = icons[18]
            good_frame = with_icon(blank, good_tile)
            pages = {**probes.SEARCH_PAGES, key: (32, probes.search_body(key, good_frame))}
            with patch.multiple(probes, SEARCH_PAGES=pages, SEARCH_CALENDAR_DATES=icon_hashes):
                # Positive: exact body and matching Shanghai date icon.
                probes.check_search_frame(key, good_frame, day19_utc)
                # Positive: midnight rollover accepts day 20 as well as day 19.
                probes.check_search_frame(key, with_icon(blank, icons[19]), rollover_utc)
                # Negative: missing or invalid capture timestamp.
                for bad_when in (None, True, 0, '1797652800'):
                    with self.subTest(key=key, bad_when=bad_when), self.assertRaises(ValueError):
                        probes.check_search_frame(key, good_frame, bad_when)
                # Negative: all 990 pixels from the formerly enlarged mask turned black.
                black_990 = good_frame.copy()
                for px, py in extra_990:
                    start = (py*480+px)*3
                    black_990[start:start+3] = bytes(3)
                with self.subTest(key=key, case='black_990'), self.assertRaises(ValueError):
                    probes.check_search_frame(key, black_990, day19_utc)
                # Negative: single-pixel error in stable region (including inside old mask).
                for px, py in ((20, 460), (81, 504), (79, 508), (15, 475), (200, 500)):
                    bad = good_frame.copy()
                    bad[(py*480+px)*3] ^= 1
                    with self.subTest(key=key, stable_px=(px, py)), self.assertRaises(ValueError):
                        probes.check_search_frame(key, bad, day19_utc)
                # Negative: missing icon / missing texture (#E0E1E2 background).
                with self.subTest(key=key, case='missing_icon'), self.assertRaises(ValueError):
                    probes.check_search_frame(key, with_icon(blank, bytes((0xe0, 0xe1, 0xe2))*(64*64)), day19_utc)
                # Negative: black edge block inside icon.
                edge = good_frame.copy()
                for py in range(444, 450):
                    start = (py*480+16)*3
                    edge[start:start+6*3] = bytes(6*3)
                with self.subTest(key=key, case='black_edge'), self.assertRaises(ValueError):
                    probes.check_search_frame(key, edge, day19_utc)
                # Negative: single-pixel page-curl shadow / icon corner anomaly inside icon.
                for px, py in ((74, 502), (79, 505)):
                    shadow = good_frame.copy()
                    shadow[(py*480+px)*3] ^= 1
                    with self.subTest(key=key, icon_px=(px, py)), self.assertRaises(ValueError):
                        probes.check_search_frame(key, shadow, day19_utc)
                # Negative: wrong date (day 20 icon at midday on day 19, or day 18).
                for wrong_day in (17, 19):
                    with self.subTest(key=key, wrong_day=wrong_day+1), self.assertRaises(ValueError):
                        probes.check_search_frame(key, with_icon(blank, icons[wrong_day]), day19_utc)
                # Negative: icon shifted by 1 pixel right.
                shifted = bytearray(blank)
                for py in range(444, 508):
                    src_start = (py*480+16)*3
                    dst_start = (py*480+17)*3
                    shifted[dst_start:dst_start+64*3] = good_frame[src_start:src_start+64*3]
                with self.subTest(key=key, case='shifted_icon'), self.assertRaises(ValueError):
                    probes.check_search_frame(key, shifted, day19_utc)

    def test_message_labels_exclude_only_the_caret_from_the_two_rows(self):
        from unittest.mock import patch

        frame = bytearray(854*1440)
        expected = probes.sha(bytes(1440*144 - 3*3*72))
        with patch.object(probes, 'RECIPIENTS', expected):
            frame[(143*480+136)*3] = 1
            probes.check_recipients(frame)
            for x, y in ((136, 80), (134, 143), (138, 143), (443, 143)):
                wrong = frame.copy()
                wrong[(y*480+x)*3] = 1
                with self.assertRaisesRegex(ValueError, 'recipient labels'):
                    probes.check_recipients(wrong)

    def test_clock_requires_distinct_pressed_and_restored_pixels(self):
        from unittest.mock import patch

        def page(x, y, width, height, color):
            rgb = bytearray(854*1440)
            for row in range(y, y+height):
                start = row*1440+x*3
                rgb[start:start+width*3] = color*width
            return rgb

        add = page(422, 569, 42, 43, b'add')
        normal = page(304, 51, 160, 42, b'one')
        pressed = page(304, 51, 160, 42, b'two')
        missing = page(304, 51, 160, 42, bytes.fromhex('ff4040'))
        with patch.multiple(probes, ADD_PRESSED=probes.sha(add[508*1440:]),
                            SAVE_NORMAL=probes.sha(normal[36*1440:108*1440]),
                            SAVE_PRESSED=probes.sha(pressed[36*1440:108*1440])):
            for key, expected, wrong in (('add_pressed', add, normal), ('alarm', normal, missing),
                                         ('save_pressed', pressed, normal), ('save_released', normal, pressed)):
                with self.subTest(key=key):
                    probes.check_clock(key, expected)
                    with self.assertRaises(ValueError):
                        probes.check_clock(key, wrong)

    def test_density_keeps_the_result_and_excludes_only_live_regions(self):
        image = bytearray(960*1708*3)
        body = probes.density_body
        home = body('dense_home', image)
        settings = body('dense_settings', image)
        calc = body('dense_calc', image)
        with self.assertRaisesRegex(ValueError, 'resolution'):
            body('dense_home', image[:480*854*3])
        image[(32*960+810)*3] = 1
        self.assertEqual(body('dense_home', image), home)
        self.assertEqual(body('dense_settings', image), settings)
        self.assertNotEqual(body('dense_calc', image), calc)
        for key in ('zero', 'five'):
            self.assertNotEqual(body(key, image), calc)
        image[(32*960+810)*3] = 0
        image[(460*960+600)*3] = 1
        self.assertEqual(body('dense_home', image), home)
        self.assertNotEqual(body('dense_settings', image), settings)
        image[(460*960+600)*3] = 0
        image[(460*960+348)*3] = 1
        self.assertNotEqual(body('dense_home', image), home)
        image[(460*960+348)*3] = 0
        image[(182*960+588)*3] = 1
        for name, expected in zip(probes.DENSITY, (home, calc, settings), strict=True):
            self.assertNotEqual(body(name, image), expected)

    def test_density_requires_the_same_view_and_both_controls(self):
        frames = {}
        text = ''
        for i, (label, (role, control)) in enumerate(probes.DENSITY.items(), 10):
            frames[label] = frames[control] = dict(window=str(i))
            text += (f'OWNER {role} pid={i+100} uid=1000 gid=1000\n'
                     f'WM density={label} window={i} pid={i+100} us=15000 matched=2\n'
                     'WM density_hold_us=900000\n')
        self.assertEqual(set(probes.check_density_events(text, frames)), set(probes.DENSITY))
        for bad in (text*2, text.replace('matched=2', 'matched=1'), text.replace('window=10', 'window=11'),
                    text.replace('pid=110 us=', 'pid=111 us='), text.replace('hold_us=900000', 'hold_us=0')):
            with self.assertRaisesRegex(ValueError, 'density'):
                probes.check_density_events(bad, frames)

    def test_retina_is_opt_in_and_excludes_still_replay(self):
        meta = manifest('raster') | dict(retina=True)
        self.assertTrue(retail_ui.mode(meta))
        panel = {**meta, 'mode': 'panel'}
        del panel['probe']
        self.assertTrue(retail_ui.mode(panel))
        for changes in (dict(probe='density'), dict(probe='launch'), dict(chinese=False),
                        dict(retina=1), dict(retina=False), dict(performance=True)):
            with self.assertRaises(ValueError):
                retail_ui.mode(meta | changes)
        with self.assertRaises(ValueError):
            retail_ui.mode(panel | dict(feedback_test=True))

    def test_raster_binds_window_owner_and_completed_flips(self):
        images = [('zero', '1a', None, None)]
        line = 'WM raster_scroll frames=91 doubled=91 span_us=3000000 p95_ms=40 over_25ms=30\n'
        log = ('OWNER CalcRaster pid=55 uid=1000 gid=1000\n'
               'WM render=zero active=1 id=1a pid=55 seq=2 n=19 dev=3 size=854x480 flags=15 runs=16\n'
               'WM retina frames=100 runs=500 diff=0 missed=0\n'+line)
        self.assertEqual(probes.check_raster(log, images, True)['fps'], 30.0)
        self.assertEqual(probes.check_raster(line.replace('doubled=91', 'doubled=0'), images, False)['doubled'], 0)
        for old, new in [('doubled=91', 'doubled=0'), ('doubled=91', 'doubled=92'), ('seq=2', 'seq=1'),
                         ('id=1a', 'id=1b'), ('active=1', 'active=0'), ('pid=55 seq', 'pid=54 seq'),
                         ('runs=16', 'runs=0'), ('span_us=3000000', 'span_us=10'), ('dev=3', 'dev=0')]:
            with self.assertRaises(ValueError):
                probes.check_raster(log.replace(old, new), images, True)
        with self.assertRaises(ValueError):
            probes.check_raster(log.replace('doubled=91', 'doubled=0'), images, False)

    def test_raster_requires_real_scroll_on_both_grids(self):
        for scale in (1, 2):
            stride = 1440*scale*scale
            image = b''.join(bytes([i % 251])*stride for i in range(854))
            with self.assertRaises(ValueError):
                probes.scroll_offset(image, image, scale)
            self.assertEqual(probes.scroll_offset(image, image[61*stride:]+bytes(61*stride), scale), 61)

    def test_raster_affinity_preserves_masks_and_detects_restore_errors(self):
        with tempfile.TemporaryDirectory() as work:
            binary = Path(work)/'cores'
            subprocess.run(['c++', '-std=c++98', '-Wall', '-Wextra', '-Werror',
                            SRC/'tests'/'retina_cores.cpp', '-o', binary], check=True)
            subprocess.run([binary], check=True)
            subprocess.run([binary, 'missing'], check=True)

    def test_settings_pixmap_watch_checks_registration_and_event_identity(self):
        with tempfile.TemporaryDirectory() as work:
            binary = Path(work)/'damage'
            subprocess.run(['c++', '-std=c++98', '-Wall', '-Wextra', '-Werror',
                            SRC/'tests'/'pixmap_damage.cpp', '-o', binary], check=True)
            subprocess.run([binary], check=True)

    def test_raster_rejects_missing_glyph_and_untouched_background(self):
        with tempfile.TemporaryDirectory() as work:
            binary = Path(work)/'check'
            subprocess.run(['c++', '-std=c++11', '-Wall', '-Werror', '-I', SRC, '-x', 'c++', '-',
                            '-o', binary], input=r"""
#include "retina_quality.h"
#include <cassert>
int main() {
    unsigned char bg[16] = {}, native[16] = {}, high[32] = {};
    native[8] = 120;
    assert(!matches_ink(bg, native, high, 1, 2, 8));
    high[16] = high[20] = 240;
    assert(matches_ink(bg, native, high, 1, 2, 8));
    assert(!matches_ink(bg, bg, high, 1, 2, 8));
    high[0] = high[4] = 240;
    assert(!matches_ink(bg, native, high, 1, 2, 8));

    unsigned char before[120] = {}, after[120] = {};
    int first, end;
    after[11] = 1; // outside the eight visible bytes
    assert(!ink_rows(before, after, 8, 10, 12, first, end));
    after[4*12+7] = 1;
    assert(ink_rows(before, after, 8, 10, 12, first, end) && first == 2 && end == 7);
    after[0] = after[9*12] = 1;
    assert(ink_rows(before, after, 8, 10, 12, first, end) && first == 0 && end == 10);
    assert(ink_rows(before, after, 8, 1, 12, first, end) && first == 0 && end == 1);

    // Straddle eight-pixel groups with a padded pitch. The strict
    // cutoff rejects error/ink == 3/4. A single extra sample crosses
    // the rounding boundary. Vary its channel and position in the row.
    for (int w = 1; w <= 33; ++w) {
        const int pitch = 144;
        unsigned char blank[pitch*2] = {}, low[pitch*2] = {}, doubled[33*32] = {};
        for (int x = 0; x < w; ++x) {
            int c = x % 3, pos = pitch + 4*x + c, top = 16*w + 8*x + c;
            low[pos] = 100;
            doubled[top] = 101;
            doubled[top-c+3] = 255; // unused alpha
            assert(!matches_ink(blank, low, doubled, w, 2, pitch));
            doubled[top+8*w+4] = 1;
            assert(matches_ink(blank, low, doubled, w, 2, pitch));
            low[pos] = doubled[top] = doubled[top+8*w+4] = 0;
        }
    }
}
""", text=True, check=True)
            subprocess.run([binary], check=True)

    def test_schedules(self):
        self.assertEqual(set(probes.CASES), set(retail_ui.PROBES))
        actions, inspections = {}, {}
        for name, (last, shots, _, _) in probes.CASES.items():
            with self.subTest(name=name):
                script = subprocess.check_output(['cc', '-E', '-P', '-x', 'c', *probe_groups.defines(name),
                                                  SRC/'probe_steps.h'], text=True)
                script = re.sub(r'\((\d+) \+ 1000 \+ (\d+) - 13200\)',
                                lambda m: str(int(m[1]) + 1000 + int(m[2]) - 13200), script)
                images = re.findall(r'SNAP\(\d+, (\w+)\)|PAN, "(\w+)"', script)
                cancel = name in ('lock', 'wallpaper', 'interaction', *probe_groups.OFFLINE_ICD)
                prelude = ['cancel', 'unlocked'] if cancel else ['unlocked']
                self.assertEqual([shot or pan for shot, pan in images], prelude+['early']+shots.split())
                self.assertTrue(script.rstrip().endswith(f'SNAP({last}, {shots.split()[-1]}),'))
                times = [int(s) for s in re.findall(r'[(\{](\d{4,6})[,)]', script)]
                self.assertEqual(times, sorted(set(times)))
                marks = re.findall(r'\{(\d+), MAPS, NULL, (\d+), 0, 0, 0\}', script)
                count = len(probe_groups.CHAINS.get(name, (name,)))
                self.assertEqual([int(m) for _, m in marks], list(range(count)))
                self.assertEqual(script.count('MAPS,'), len(marks))
                inspections[name] = [int(ms) for ms, _ in marks]
                glides = ['lock', 'home'] + (['settings'] if name == 'raster' else [])
                self.assertEqual(re.findall(r'GLIDE, "(\w+)"', script), glides)
                # Keep every input, coordinate and frame dwell after the shared prelude.
                actions[name] = [(int(ms), op+args) for op, ms, args in
                                 re.findall(r'(\w+\(|\{)(\d{4,6})([^})]*[})])', script)
                                 if int(ms) > 12900 and 'MAPS,' not in args]

        def relative(steps):
            return [(ms-steps[0][0], op) for ms, op in steps]

        def inbox_return(steps):
            start = next(i for i, (_, op) in enumerate(steps) if op.endswith(', opened)'))
            return relative(steps[start:start+3])

        local = actions['local_actions']
        self.assertEqual(inbox_return(local), inbox_return(actions['history']))
        self.assertEqual(sum(op.startswith(('PRESS(', 'OPEN')) for _, op in local), 1)

        for group, members in probe_groups.GROUPS.items():
            combined = actions[group]
            if group in probe_groups.CHAINS:
                offset, steps, checks = 0, [], []
                for case in members:
                    end = 'final_home' if case == members[-1] else probe_groups.home(case)
                    steps.extend((ms+offset, op.replace('final_home', end)) for ms, op in actions[case])
                    checks.extend(ms+offset for ms in inspections[case])
                    offset += probes.CASES[case][0] + 1000 - 13200
                self.assertEqual(inspections[group], checks)
                self.assertEqual(combined, steps)
                continue
            for case in members:
                end = case+'_home' if case in ('sync', 'share') else 'final_home'
                steps = [(ms, op.replace('final_home', end)) for ms, op in actions[case]]
                # Lock/resume occurs between the first Calculator image and
                # the swipe to Home. The warm raise follows the same swipe.
                parts = (steps[:2], steps[2:]) if case == 'launch' else (steps,)
                for part in parts:
                    self.assertTrue(part)
                    self.assertIn(relative(part), [relative(combined[i:i+len(part)])
                                                   for i in range(len(combined)-len(part)+1)], case)

    def test_phone_window_trace_covers_every_dialer_schedule(self):
        schedules = {name for name, case in probes.CASES.items() if 'phone' in case[1].split()}
        self.assertEqual(schedules, {'phone', 'history', 'communications', 'navigation_comms'})
        self.assertEqual({name for name in probes.CASES if probe_groups.checks_phone_window(name)}, schedules)
        self.assertFalse(probe_groups.checks_phone_window(None))

    def test_navigation_comms(self):
        name = 'navigation_comms'
        self.assertEqual(probe_groups.members(name), ('maps', 'drive', 'phone', 'mail'))
        last, labels, swipes, launches = probes.CASES[name]
        self.assertEqual((last, swipes), (137400, 7))
        self.assertEqual(launches, probes.CASES['navigation'][3] + probes.CASES['communications'][3])
        self.assertEqual(labels, probes.CASES['navigation'][1].replace('final_home', 'drive_home') +
                         ' ' + probes.CASES['communications'][1])
        events = ['UI_TEST label=maps_home front=home ', 'INSPECT next=drive', ' label=drive_terms ',
                  ' label=drive_home front=home ', ' label=compose ', 'INSPECT next=phone',
                  ' label=inbox ', ' label=phone_home front=home ', ' label=mail_accounts ',
                  'INSPECT next=mail', ' label=final_home ']
        text = '\n'.join(events)
        probes.check_follow(name, text)
        for event in events:
            with self.subTest(event=event), self.assertRaises(ValueError):
                probes.check_follow(name, text.replace(event, ''))
        for i in (1, 5, 9):
            for j in range(len(events)+1):
                if j in (i, i+1):
                    continue
                moved = events.copy()
                moved[i] = ''
                moved.insert(j, events[i])
                with self.subTest(i=i, j=j), self.assertRaises(ValueError):
                    probes.check_follow(name, '\n'.join(moved))

    def test_paired_clients_keep_independent_checks(self):
        pairs = {
            'navigation': ('maps', 'drive', 'maps_home', 'drive_terms'),
            'communications': ('phone', 'mail', 'mail_accounts', 'final_home'),
            'subscriptions': ('feeds', 'accounts', 'email_setup', 'email_return'),
            'library': ('office', 'video', 'videos', 'playing_a'),
        }
        self.assertEqual(set(probe_groups.PAIRS), pairs.keys())
        for group, (first, second, before, after) in pairs.items():
            with self.subTest(group=group):
                self.assertEqual(probe_groups.members(group), (first, second))
                self.assertIn(f'-DPROBE_FOLLOW="{second}"', probe_groups.defines(group))
                a, b = probes.CASES[first], probes.CASES[second]
                last, labels, swipes, launches = probes.CASES[group]
                self.assertLess(last+2000, retail_ui.CHECK_SECONDS*1000)
                self.assertEqual((swipes, launches), (a[2]+b[2], a[3]+b[3]))
                self.assertEqual(len(set(labels.split())), len(labels.split()))
                self.assertTrue(probes.CLIENTS[first][0].keys().isdisjoint(probes.CLIENTS[second][0]))
                self.assertTrue(probes.CLIENTS[first][1].keys().isdisjoint(probes.CLIENTS[second][1]))
                home = probe_groups.home(first)
                mark = f'INSPECT next={second}\n'
                head = f'UI_TEST image=1 label={home} front=home window=1\n'
                if home != before:
                    head += f'UI_TEST image=2 label={before} front=app window=2\n'
                tail = f'UI_TEST image=3 label={after} front=app window=3\n'
                probes.check_follow(group, head + mark + tail)
                for bad in (head+tail, head+mark*2+tail, mark+head+tail, head+tail+mark,
                            head+mark.replace(second, first)+tail, head.replace('front=home', 'front=app')+mark+tail):
                    with self.assertRaises(ValueError):
                        probes.check_follow(group, bad)
                for single in (first, second):
                    with self.assertRaises(ValueError):
                        probes.check_follow(single, head + mark + tail)
                for change in (dict(kernel_release='other'), dict(kernel_release=None)):
                    with self.assertRaises(ValueError):
                        retail_ui.mode(manifest(group) | change)

    def test_grouped_diagnostics_preserve_each_member(self):
        for group, members in [('services', ('sync', 'share', 'transfer')),
                               ('interaction', ('lock', 'launch', 'clock', 'keyboard'))]:
            with self.subTest(group=group):
                self.assertEqual(probe_groups.members(group), members)
                flags = probe_groups.defines(group)
                self.assertEqual(flags, [f'-DPROBE_NAME="{group}"',
                                         *(f'-DPROBE_{m.upper()}=1' for m in (group, *members))])
                last, labels, swipes, apps = probes.CASES[group]
                self.assertLess(last+2000, retail_ui.CHECK_SECONDS*1000)
                labels = labels.split()
                self.assertEqual(len(labels), len(set(labels)))
                self.assertEqual(apps, tuple(dict.fromkeys(
                    app for case in members for app in probes.CASES[case][3])))
                self.assertEqual(swipes, sum(m.endswith('_home') for m in labels))
                for case in members:
                    # A returned Home is the boundary before the next service.
                    end = case+'_home' if case in ('sync', 'share') else 'final_home'
                    indices = [labels.index(s if s != 'final_home' else end)
                               for s in probes.CASES[case][1].split()]
                    self.assertEqual(indices, sorted(indices))
                    self.assertEqual(probe_groups.members(case), (case,))
                    with self.assertRaises(ValueError):
                        probes.completion(manifest(case),
                            f'PROBE case={group} isolated=1\nUI_TEST image=2\n'
                            f'WM probe={group} ms={last+2000}\nEND status=0\n')
                for change in (dict(kernel_release='other'), dict(kernel_release=None),
                               dict(hardware=manifest(group)['hardware'] | dict(mcompositor=False))):
                    with self.assertRaises(ValueError):
                        retail_ui.mode(manifest(group) | change)

    def test_no_cross_mode_or_early_completion(self):
        for name, (last, *_) in probes.CASES.items():
            meta = manifest(name)
            ms = last+2000
            report = (f'PROBE case={name} isolated=1\nUI_TEST image=2\n'
                      f'WM probe={name} ms={ms}\nEND status=0\n')
            self.assertEqual(probes.completion(meta, report), ms)
            for bad in (report*2, report.replace(name, 'unknown'), report.replace(str(ms), str(ms-1)),
                        report.replace('isolated=1', 'isolated=0'), report.replace('WM probe=', 'WM missing='),
                        report.replace(str(ms), '150000'), report+'UI_TEST image=3\n'):
                with self.assertRaises(ValueError):
                    probes.completion(meta, bad)
            for changes in ({'mode': 'panel'}, {'mode': 'standalone'}, {'probe': None}, {'probe': 'unknown'},
                            {'motion_check': True}, {'power_check': True}, {'apps_check': True},
                            {'desktop_check': True}, {'performance': True}, {'hardware': {}},
                            {'hardware': dict(meta['hardware'], seconds=60)},
                            {'hardware': dict(meta['hardware'], wifi=True)}):
                with self.assertRaises(ValueError):
                    retail_ui.mode(meta | changes)
