"""A short capture must never be accepted as an ordinary replay."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import probes
import retail_ui


def manifest(probe):
    return dict(mode='ui-check', probe=probe, ams641rw=True, organiser=True, system_ui=True,
                keyboard=True, chinese=True, page_flip=True, card_cache=True, card_filter=True,
                card_worker=True, hardware=dict(bytes=42, sha256='1'*64, seconds=150, wifi=False,
                                                retail_ui=True, desktop=True, mcompositor=True))


class ProbeTests(unittest.TestCase):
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
        blank = bytes(854*1440)
        def changed(x, y):
            body = bytearray(blank)
            body[(y*480+x)*3] = 1
            return body
        self.assertEqual(probes.search_body('card', blank), probes.sha(blank))
        for x, y in ((2, 0), (32, 74), (52, 140), (479, 853)):
            self.assertNotEqual(probes.search_body('card', changed(x, y)), probes.sha(blank))
        for key in ('search', 'matches', 'resumed', 'person'):
            expected = probes.search_body(key, blank)
            x = probes.SEARCH_PAGES[key][0]
            for col in (x, x+1):
                self.assertEqual(probes.search_body(key, changed(col, 74)), expected)
            for col, row in ((x-1, 74), (x+2, 74), (x, 94), (42, 128), (198, 144), (70, 661)):
                self.assertNotEqual(probes.search_body(key, changed(col, row)), expected)
            self.assertEqual(probes.search_body(key, changed(45, 327)) == expected, key in ('search', 'resumed'))
            self.assertRaises(ValueError, probes.check_search_frame, key, blank)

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
        image[(460*960+348)*3] = 1
        self.assertEqual(body('dense_home', image), home)
        self.assertNotEqual(body('dense_settings', image), settings)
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
        for name, (last, shots, _, _) in probes.CASES.items():
            with self.subTest(name=name):
                script = subprocess.check_output(['cc', '-E', '-P', '-x', 'c', '-DPROBE_'+name.upper(),
                                                  SRC/'probe_steps.h'], text=True)
                images = re.findall(r'SNAP\(\d+, (\w+)\)|PAN, "(\w+)"', script)
                prelude = ['cancel', 'unlocked'] if name in ('lock', 'wallpaper') else ['unlocked']
                self.assertEqual([shot or pan for shot, pan in images], prelude+['early']+shots.split())
                self.assertTrue(script.rstrip().endswith(f'SNAP({last}, {shots.split()[-1]}),'))
                times = [int(s) for s in re.findall(r'[(\{](\d{4,6})[,)]', script)]
                self.assertEqual(times, sorted(set(times)))
                self.assertEqual(script.count('MAPS,'), 1)
                glides = ['lock', 'home'] + (['settings'] if name == 'raster' else [])
                self.assertEqual(re.findall(r'GLIDE, "(\w+)"', script), glides)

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
