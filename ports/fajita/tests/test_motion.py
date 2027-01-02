"""Synthetic regressions for details invisible in two stationary frames."""
from pathlib import Path
import re
import subprocess
import tempfile
import sys
import unittest
from replay_script import script
from types import SimpleNamespace
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))

import apps_replay as apps
import build
import compositor
import desktop_replay as desktop
import launcher_grid
import linux739
import motion_replay as motion
import motion_report
import switcher_replay as switcher
import receiver
import retail_pixels as pixels
import retail_ui as ui
import verify

ROW = 480*3
SIZE = ROW*854


def translate(source, dx, top=36, end=854):
    moved = bytearray(SIZE)
    for row in range(top, end):
        start = ROW*row
        src = start + 3*max(0, -dx)
        dst = start + 3*max(0, dx)
        width = 3*(480-abs(dx))
        moved[dst:dst+width] = source[src:src+width]
    return moved


class LauncherBackdrop(unittest.TestCase):
    def setUp(self):
        # Remove shadow and zoom to exercise the exact button boundaries.
        left, top, width, height = launcher_grid.button_box('CALC')
        self.assertEqual((left, top, width, height), (13, 648, 112, 118))
        home = bytearray(SIZE)
        for y in range(36, 853):
            home[y*ROW:y*ROW+479*3] = bytes([200])*(479*3)
        self.home = home
        self.style = (1, 1, b'')
        self.box = left, top, width, height

    def check_feedback(self, level, *, overlay=False):
        # Check the whole button, including its edges and the row above.
        home, style = self.home, self.style
        left, top, width, height = launcher_grid.button_box('CALC', overlay=overlay)
        caption_y = launcher_grid.caption_top('CALC', overlay=overlay)
        caption = level == motion.CAPTION_ONLY
        moving = bytearray(home)
        start = caption_y if caption else top
        for y in range(start, top + height):
            begin = y*ROW+left*3
            moving[begin:begin+width*3] = bytes([150 if caption else 200 >> level])*(width*3)
        scroll = launcher_grid.BOTTOM_SCROLL if overlay else 0
        result = motion.backdrop(moving, home, 300000, style, level, scroll=scroll)
        self.assertEqual(result['button_opacity'], 1 if caption else 1/(1 << level))
        self.assertEqual(result['caption_opacity'], .75 if caption else 1/(1 << level))
        points = ((left+width//2, top-100), (left+width//2, top+44),
                  (left, top), (left, caption_y-1), (left, caption_y),
                  (left+width-1, top+height-1), (left+width, top+height-1))
        for x, y in points:
            damaged = moving.copy()
            damaged[y*ROW+x*3] = 0
            with self.subTest(level=level, x=x, y=y), self.assertRaises(ValueError):
                motion.backdrop(damaged, home, 300000, style, level, scroll=scroll)

    def test_retail_scrolled_button_including_caption(self):
        self.check_feedback(1, overlay=True)
        self.check_feedback(motion.CAPTION_ONLY, overlay=True)

    def test_full_and_caption_only(self):
        self.check_feedback(0)
        self.check_feedback(motion.CAPTION_ONLY)

    def test_half_and_quarter(self):
        self.check_feedback(1)
        self.check_feedback(2)

    def test_stale_layout(self):
        # Old Maps/early-row coordinates must now be rejected.
        stale = bytearray(self.home)
        for y in range(352, 470):
            stale[y*ROW+355*3:y*ROW+467*3] = bytes([100])*336
        with self.assertRaises(ValueError):
            motion.backdrop(stale, self.home, -300000, self.style, 1)


class Motion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.detail = bytes((x*89 + y*23) % 251 for y in range(854) for x in range(ROW))

    @staticmethod
    def bundle(tmp):
        path = Path(tmp)/'bundle'
        path.mkdir()
        for name in linux739.BUNDLE_FILES:
            (path/name).write_bytes(b'fixture '+name.encode())
        return path

    def test_reject_mixed_builds_before_creating_an_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            options = dict(linux_739=self.bundle(tmp), self_contained=None, hardware=True, retail_ui=True,
                           wifi=False, panel_usb=True, diagnostic_usb=None, mcompositor=Path('prefix'),
                           motion_check=True, chinese=True, session_seconds=150, organiser=True,
                           keyboard=True, system_ui=True, storage_survey=False, acoustic_check=False,
                           usb_network=False, rehearse_rom=False, standalone_b=None)
            cases = ((dict(mcompositor=None), '--mcompositor'),
                     (dict(performance=True), 'uninstrumented'),
                     (dict(threads=True), 'uninstrumented'),
                     (dict(resident=True), 'resident rehearsal'),
                     (dict(panel_usb=None), 'paired panel'),
                     (dict(usb_network=True), 'forbids radio'),
                     (dict(modem_check='host'), 'forbids radio'),
                     (dict(wifi_scan_check=True), 'forbids radio'),
                     (dict(standalone_b=1500000000), 'retired desktop target'),
                     (dict(session_seconds=301), 'UI replays require'))
            for index, (bad, reason) in enumerate(cases):
                out = Path(tmp)/f'out-{index}'
                with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, reason):
                    build.create(SimpleNamespace(**(options | bad | dict(out=out))))
                self.assertFalse(out.exists())

    def test_no_desktop_target_can_omit_the_original_manager(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle = self.bundle(tmp)
            defaults = dict(wifi=False, storage_survey=False, acoustic_check=False, usb_network=False,
                            hardware=True, panel_usb=True, rehearse_rom=False, linux_739=bundle)
            for mode in ({}, dict(desktop_check=True), dict(threads=True), dict(apps_check=True),
                         dict(resident=True, standalone_a=1500000000, panel_usb=None),
                         dict(resident=True, rehearse_rom=True)):
                with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, '--mcompositor'):
                    build.create(SimpleNamespace(**(defaults | mode)))

    def test_raster_updates_the_viewport_without_replacing_application_paint(self):
        driver = (b'_ZN13QGraphicsView9showEventEP10QShowEvent\0'
                  b'_ZN13QGraphicsView21setViewportUpdateModeENS_18ViewportUpdateModeE\0MWindow\0'
                  b'_ZN13QGraphicsView10paintEventEP11QPaintEvent\0_fajitaDeferredDamage\0'
                  b'_ZN8QPainter18setCompositionModeENS_15CompositionModeE\0'
                  b'_ZN8QPainter9drawImageERK6QRectFRK6QImageS2_6QFlagsIN2Qt19ImageConversionFlagEE')
        compositor.verify_raster(driver)
        for symbol in driver.split(b'\0'):
            with self.subTest(required=symbol), self.assertRaises(ValueError):
                compositor.verify_raster(driver.replace(symbol, b''))
        for symbol in (b'_ZN12MPlainWindow14drawBackgroundEP8QPainterRK6QRectF', b'libmeego-keyboard.so',
                       b'userguide', b'MImageWidget', b'video-thumbnail', b'QImage4load',
                       b'/tmp/boost-check', b'guide_probe', b'QPropertyAnimation'):
            with self.subTest(forbidden=symbol), self.assertRaises(ValueError):
                compositor.verify_raster(driver + b'\0' + symbol)

    def test_bridge_cannot_reintroduce_window_management(self):
        observer = b'WM observer=1 composite=%d.%d\0XCompositeQueryVersion\0WM_STATE'
        compositor.verify_observer(observer, {})
        for symbol in (b'XCompositeRedirectSubwindows', b'XCompositeRedirectWindow', b'XRaiseWindow',
                       b'_NET_ACTIVE_WINDOW', b'XSetInputFocus', b'XMoveResizeWindow', b'_NET_CLIENT_LIST_STACKING', b'GPU layers='):
            with self.subTest(symbol=symbol), self.assertRaises(ValueError):
                compositor.verify_observer(observer + b'\0' + symbol, {})
        for bridge, meta in ((b'', {}), (observer, {'gpu_layers': False})):
            with self.assertRaises(ValueError):
                compositor.verify_observer(bridge, meta)

    def test_manifest_requires_paired_original_renderer_and_card_pipeline(self):
        pack = dict(bytes=123, seconds=150, wifi=False, retail_ui=True, desktop=True,
                    sha256='2'*64, mcompositor=True)
        base = dict(hardware=pack, keyboard=True, organiser=True, system_ui=True, ams641rw=True,
                    chinese=True, page_flip=True, card_cache=True, card_filter=True,
                    card_worker=True)
        self.assertTrue(ui.mode(base | dict(mode='panel')))
        replay = base | dict(mode='ui-check', motion_check=True)
        self.assertTrue(ui.mode(replay))
        old = pack.copy()
        del old['mcompositor']
        for bad in (dict(hardware=old), dict(mode='panel'), dict(mode='standalone'), dict(performance=True),
                    dict(page_flip=1), dict(gpu_layers=False), dict(card_cache=False), dict(card_filter=False),
                    dict(card_worker=False), dict(motion_check=1), dict(apps_check=True),
                    dict(hardware=pack | dict(wifi=True)), dict(hardware=pack | dict(resident=True)),
                    dict(hardware=pack | dict(mcompositor=1)), dict(hardware=pack | dict(seconds=300))):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ui.mode(replay | bad)

    def test_checked_card_is_not_a_delivered_preview(self):
        meta = dict(hardware=dict(mcompositor=True), mode='ui-check', card_filter=True,
                    page_flip=True, motion_check=True)
        timing = dict(scanout=dict(synchronised=True), composition=dict(frames=71))
        report = dict(cards=dict(gpu=7, mismatch=0, checked=3), compositor=dict(renderer='FD630'))
        result = dict(hardware=dict(presentation=timing), retail_ui=report)
        ui.require_graphics(meta, result)
        for bad in (dict(compositor=None), dict(cards=dict(gpu=0, checked=4)), dict(cards=dict(gpu=7, mismatch=1))):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ui.require_graphics(meta, result | dict(retail_ui=report | bad))
        timing['scanout']['synchronised'] = False
        with self.assertRaises(ValueError):
            ui.require_graphics(meta, result)

    def test_bridge_diagnostics_reach_the_panel_report(self):
        # The USB report forwards only selected bridge records. Check new
        # replay evidence before building another one-use image.
        report = (SRC/'panel_report.h').read_text()
        prefixes = tuple(s for s, n in re.findall(r'!strncmp\(buf, "([^"]+)", (\d+)\)', report)
                         if len(s) == int(n))
        records = set(re.findall(r'!strcmp\(buf, "([^"\\]+)\\n"\)', report))
        for name in ('ui_check.h', 'damage.h', 'motion_sample.h', 'page_flip.h', 'scanout.h'):
            for marker in re.findall(r'\bprintf\("([^"\\]+)', (SRC/name).read_text()):
                with self.subTest(source=name, marker=marker):
                    self.assertTrue(marker in records or marker.startswith(prefixes))

    def test_script_and_readbacks_agree(self):
        source = script(SRC, 'motion_check.h')
        shots = [next(filter(None, match)) for match in re.findall(
            r'SNAP\(\d+, (\w+)\)|CLOSE_MENU\(\d+, (\w+),|(?:LAUNCH|PAN|PINCH), "(\w+)"', source)]
        self.assertEqual(shots, motion.SHOTS)
        self.assertEqual(len(shots), len(set(shots)))
        self.assertEqual(set(shots), set(motion.ROLES))
        self.assertEqual(len(shots), receiver.MOTION_FRAME_LIMIT)
        self.assertIsNone(build.context_provider(False, True))
        self.assertNotIn(b'Screen.TopEdge', build.context_provider(False))

    def test_both_directions_require_an_unscaled_full_height_application(self):
        for dx in (-212, 273):
            image = translate(self.detail, dx)
            motion.app_translation(image, self.detail, dx*1000)
            # Half-texel sampling between consecutive columns is legal.
            adjacent = translate(self.detail, dx+(1 if dx > 0 else -1))
            mixed = bytes((a+b)//2 for a, b in zip(image, adjacent, strict=True))
            motion.app_translation(mixed, self.detail, dx*1000+(500 if dx > 0 else -500))
            with self.assertRaisesRegex(ValueError, 'split'):
                motion.app_translation(mixed, self.detail, dx*1000)
            # Keep the same Y coordinate. Only the last scanline slips horizontally.
            image[-ROW:] = adjacent[-ROW:]
            with self.assertRaisesRegex(ValueError, 'split'):
                motion.app_translation(image, self.detail, dx*1000)
        correct = translate(self.detail, 212)
        shifted = bytearray(SIZE)
        shifted[72*ROW:] = correct[36*ROW:-36*ROW]
        for wrong, dx in ((shifted, 212), (self.detail, 212), (correct, -212),
                          (correct, 0), (bytes(SIZE), 212)):
            with self.assertRaises(ValueError):
                motion.app_translation(wrong, self.detail, dx*1000)
        with self.assertRaisesRegex(ValueError, 'detail'):
            motion.app_translation(bytes(SIZE), bytes(SIZE), 212000)

    def test_launcher_feedback_uses_the_same_swap_and_all_button_channels(self):
        samples = ('full=0 half=128 quarter=192 caption=64', 'full=128 half=0 quarter=64 caption=128',
                   'full=192 half=64 quarter=0 caption=192', 'full=64 half=128 quarter=192 caption=0')
        for state, peaks in enumerate(samples):
            record = f'WM button=31 {peaks}\n'
            self.assertEqual(motion.button_feedback(record, 31), state)
            old = record.split(' caption=')[0]
            if state == motion.CAPTION_ONLY:
                with self.assertRaises(ValueError):
                    motion.button_feedback(old, 31)
            else:
                self.assertEqual(motion.button_feedback(old, 31), state)
            for wrong in ('', record*2, record.replace('31', '32'), record+'WM button=bad\n',
                          record.replace('=0', '=1'), record.replace('=64', '=63'),
                          'WM button=31 full=0 half=0 quarter=0',
                          'WM button=31 full=1 half=2 quarter=3', 'WM button=31 full=192 half=64 quarter=1',
                          'WM button=31 full=0 half=256 quarter=192',
                          'WM button=31 full=65 half=128 quarter=192 caption=0'):
                with self.assertRaises(ValueError):
                    motion.button_feedback(wrong, 31)

    def test_caption_matches_qt_premultiplication_at_the_rounding_boundary(self):
        # The raw Home window reads 189 at 253. Nearest would yield 190.
        values = (0, 1, 2, 3, 4, 127, 128, 129, 252, 253, 254, 255)
        self.assertEqual([motion.caption_channel(c) for c in values],
                         [0, 1, 1, 2, 3, 95, 96, 97, 189, 189, 190, 191])

    def test_replay_grid_header_matches_shared_layout(self):
        self.assertEqual((SRC/'replay_grid.h').read_text(), launcher_grid.header())
        self.assertEqual(launcher_grid.tile('CALC'), (69, 692))
        self.assertEqual(launcher_grid.tile('MAPS_APP'), (69, 544))
        self.assertEqual(launcher_grid.tile('ANGRY_BIRDS_APP'), (183, 840))
        self.assertEqual(launcher_grid.tile('TERMINAL_APP'), (297, 840))
        with self.assertRaises(ValueError):
            launcher_grid.tile('POWER_APP')
        self.assertEqual(launcher_grid.tile('POWER_APP', overlay=True), (411, 1284))

    def test_retail_targets_and_motion_button_are_visible(self):
        for role, point in [('CONTACTS_APP', (183, 100)), ('GALLERY_APP', (183, 396)),
                            ('DCP_APP', (411, 692)), ('CALC', (69, 840)), ('NOTES', (411, 840)),
                            ('GUIDE_APP', (183, 988))]:
            self.assertEqual(launcher_grid.tile(role, overlay=True), point)
        self.assertEqual(launcher_grid.button_box('CALC', overlay=True), (13, 288, 112, 118))
        code = r"""
            #include "replay_grid.h"
            #define SWIPE(at, x, y, dx, dy) {at, x, y, dx, dy}
            #define OPEN(at, role, x, y) {at, x, y, 0, 0}
            int script[][5] = {
                OPEN_TILE(1, DCP_APP), OPEN_TILE(2, CALC), OPEN_TILE(3, NOTES),
                SHOW_LOWER_ROWS(4)
                OPEN(5, GUIDE_APP, TILE_X(GUIDE_APP), SCROLLED_Y(GUIDE_APP)),
                SHOW_UPPER_ROWS(6)
            };
            #ifdef PR13_OVERLAY
            _Static_assert(sizeof script / sizeof script[0] == 6, "missing vertical scroll");
            _Static_assert(TAP_Y(DCP_APP) == 692 && TAP_Y(CALC) == 816 && TAP_Y(NOTES) == 816,
                           "tap outside visible artwork");
            _Static_assert(SCROLLED_Y(GUIDE_APP) == 480 && BUTTON_Y(CALC) == 288, "wrong bottom clamp");
            #else
            _Static_assert(sizeof script / sizeof script[0] == 4, "changed historical actions");
            _Static_assert(TAP_Y(DCP_APP) == 544 && TAP_Y(CALC) == 692 && BUTTON_Y(CALC) == 648,
                           "changed historical grid");
            #endif
        """
        for flags in ([], ['-DPR13_OVERLAY']):
            subprocess.run(['cc', '-std=c11', '-fsyntax-only', '-x', 'c', *flags, '-'],
                           input=code, cwd=SRC, text=True, check=True)

    def test_observed_row_must_match_both_openings_and_the_correct_page(self):
        def check(text):
            return ui.launcher_scroll(text, 'CALC', 'calc', motion.SCROLLED_HOME)
        for offset in launcher_grid.SCROLLS:
            y = 840-offset
            row = f'WM tile=calc y={y}\n'
            text = 'UI_TEST image=1 label=closed front=home\n'+row
            text += 'UI_TEST image=2 label=calc_home front=home\n'+row
            self.assertEqual(check(text), offset)
            for changed in [text+row, text.replace(row, '', 1), text.replace('closed', 'home'),
                            text.replace(row, f'WM tile=calc y={y+1}\n'),
                            text.replace(row, f'WM tile=calc y={812-y}\n', 1)]:
                with self.assertRaisesRegex(ValueError, 'launcher icon'):
                    check(changed)
            guide = f'UI_TEST image=2 label=gallery_home front=home\nWM tile=userguide y={988-offset}\n'
            self.assertEqual(ui.launcher_scroll(guide, 'GUIDE_APP', 'userguide', ('gallery_home',)), offset)

    def test_scrolled_launcher_requires_original_row_icon_and_full_return(self):
        for offset in launcher_grid.SCROLLS:
            home = b'\xff'*SIZE
            lower = bytearray(home)
            for row, factor in enumerate(ui.TOP_SHADE, 36):
                lower[row*ROW:(row+1)*ROW] = bytes([factor])*ROW
            frames = dict(home=home, closed=lower, calc_home=lower)
            row = (b'\xff'*(470*3) + bytes(30))*148
            with patch.object(motion, 'CALC_ROW', ui.sha(row)), \
                    patch.object(motion, 'GUIDE_ICON', ui.sha(b'\xff'*(80*80*3))):
                motion.check_scrolled_launcher(frames, offset)
                for y, x, why in [(36, 0, 'original Home'), (889-offset, 69, 'Calculator row'),
                                  (988-offset, 183, 'Guide icon')]:
                    damaged = lower.copy()
                    damaged[y*ROW+x*3] ^= 1
                    with self.assertRaisesRegex(ValueError, why):
                        motion.check_scrolled_launcher(dict(home=home, closed=damaged, calc_home=damaged), offset)
                damaged = lower.copy()
                damaged[853*ROW] ^= 1
                with self.assertRaisesRegex(ValueError, 'restore'):
                    motion.check_scrolled_launcher(frames | dict(calc_home=damaged), offset)

    def test_only_the_desktop_shrinks_and_both_shadows_fade_outward(self):
        # Halfway in space. A uniform source maps to a 90% rectangle at
        # 65% light. Use a synthetic gradient, independent of the firmware.
        alpha = bytes(range(127, 0, -6))
        style = (0.8, 0.3, alpha)
        home = bytes([200])*SIZE
        ramp = b''.join(bytes([round(130*(1-a/255))])*3 for a in alpha)
        band = ramp + bytes([130])*3*(216-len(alpha))
        for side in (-1, 1):
            row = bytearray(ROW)
            row[24*3:240*3] = band[::-1]
            if side < 0:
                row.reverse()
            moving = bytearray(ROW*76) + row*735 + bytearray(ROW*43)
            result = motion.backdrop(moving, home, side*240000, style)
            self.assertEqual((result['home_scale'], result['home_light']), (0.9, 0.65))
            self.assertGreater(result['shadow_channels'], 300)
            for wrong in ((1, 0.3, alpha), (0.8, 1, alpha), (0.8, 0.3, alpha[::-1])):
                with self.assertRaises(ValueError):
                    motion.backdrop(moving, home, side*240000, wrong)
            with self.assertRaises(ValueError):
                motion.backdrop(bytes(SIZE), home, side*240000, style)
        for wrong in (b'', bytes(4096)):
            with self.assertRaises(ValueError):
                motion.swipe_style(wrong)

    def test_inflight_path_and_exact_sample(self):
        # The microsecond clock wraps in the middle of this animation.
        times = range(0, 289, 16)
        for direction in (-1, 1):
            points = [(12+i, (2**32 + (t-35)*1000) % 2**32,
                       direction*int(480000*(1-t/300)**5)) for i, t in enumerate(times)]
            points[-1] = (*points[-1][:2], 0)
            sample = (14, int(points[2][2]/1000))
            self.assertEqual(motion.trajectory(points, direction, sample)['to_subpixel_us'], 288000)
            for bad, sign, frame in ((points, -direction, sample), (points, direction, (19, 999)),
                                     (points[:-1], direction, sample),
                                     (points[:3] + points[4:], direction, sample),
                                     (points[:2] + points[3:4] + points[2:], direction, sample)):
                with self.assertRaises(ValueError):
                    motion.trajectory(bad, sign, frame)
            # A side entry with the same endpoints but constant speed also fails.
            linear = [(n, t, direction*(480000-(n-12)*24000)) for n, t, _ in points[:-1]]+[points[-1]]
            with self.assertRaisesRegex(ValueError, 'easing'):
                motion.trajectory(linear, direction, (14, direction*432))

    def test_native_splash_targets_and_handoff(self):
        log = ('BOOSTED MotionCalc /usr/bin/calc pid=40\nBOOSTED MotionClock /usr/bin/clock pid=50\n'
               'EGL splash=40 source=1x1 swap=200\nEGL splash_match=1 swap=210\n'
               'EGL splash_match=1 swap=210\nEGL splash_fade=31 state=2 swap=212\n'
               'EGL splash=50 source=854x480 swap=301\nEGL splash_match=1 swap=320\n'
               'EGL splash_match=1 swap=321\nEGL splash_fade=35 state=0 swap=323\n')
        windows = dict(calc='1f', clock='23')
        calc = motion.splash_handoffs(log, windows)['calc']
        for bad in (log.replace('1x1', '480x854'), log.replace('=40 source', '=50 source'),
                    log.replace('1 swap=210', '0 swap=210'), log.replace('fade=31', 'fade=35'),
                    log.replace('swap=212', 'swap=209'), log+log, log.replace('state=2', 'state=1')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                motion.splash_handoffs(bad, windows)
        points = [(202+i, i*16000, int(480000*(1-i*16/300)**5)) for i in range(11)]
        points.append((213, 170000, 0))
        motion.trajectory(points, 1, handoff=calc)
        for handoff in (None, dict(calc, state=0), dict(calc, swap=211), dict(calc, swap=213)):
            with self.assertRaises(ValueError):
                motion.trajectory(points, 1, handoff=handoff)
        # Fast boosted cold launch cut: >= 7 swaps, >= 5 positions, >= 85 ms.
        fast = [(207+i, i*16000, int(480000*(1-i*16/300)**5)) for i in range(6)]
        fast.append((213, 96000, 0))
        motion.trajectory(fast, 1, handoff=calc)
        with self.assertRaisesRegex(ValueError, 'incomplete Swipe trajectory'):
            motion.trajectory(fast, 1, handoff=None)
        # Reject < 7 swaps, < 5 distinct intermediate positions, or < 85 ms even with valid cut.
        too_few = [(208+i, i*16000, int(480000*(1-i*16/300)**5)) for i in range(5)]
        too_few.append((213, 86000, 0))
        with self.assertRaisesRegex(ValueError, 'incomplete Swipe trajectory'):
            motion.trajectory(too_few, 1, handoff=calc)
        sparse = list(fast)
        sparse[2] = (sparse[2][0], sparse[2][1], sparse[1][2])
        with self.assertRaisesRegex(ValueError, 'sparse'):
            motion.trajectory(sparse, 1, handoff=calc)
        too_fast = [(207+i, i*13000, int(480000*(1-i*13/300)**5)) for i in range(6)]
        too_fast.append((213, 84000, 0))
        with self.assertRaisesRegex(ValueError, 'stalled or instantaneous'):
            motion.trajectory(too_fast, 1, handoff=calc)
        frame = bytearray(SIZE)
        motion.black_splash(frame, 273091)
        for y in (0, 38, 853):
            frame[y*ROW+273*3] = 1
            with self.assertRaises(ValueError):
                motion.black_splash(frame, 273091)
            frame[y*ROW+273*3] = 0

    def test_retail_motion_requires_both_original_splashes_in_new_lower_manifests(self):
        import launcher
        import overlay_references as refs

        old = refs.pins(motion=True, desktop=False, lifecycle=False)
        new = refs.pins(motion=True, desktop=False)
        no_motion = refs.pins(motion=False, desktop=False)
        names = {launcher.SPLASH+app+'-splash.jpg' for app in ('calculator', 'clock')}
        self.assertTrue(names.isdisjoint(old) and names.isdisjoint(no_motion))
        self.assertEqual(new, old | {name: launcher.ENTRIES[name] for name in names})
        with self.assertRaisesRegex(ValueError, 'inventory'):
            refs.Read(dict.fromkeys(old), new, 1 << 30)

    def test_clock_tap_requires_the_same_settled_home_page_after_the_drag(self):
        before = ('UI_TEST image=0 label=home front=home window=ab lock=0 phase=0 hash=1234abcd\n'
                  'UI_TEST image=19 label=resumed_calc front=calc\n')
        after = 'UI_TEST image=20 label=clock front=clock\n'
        target = 'WM clock_target=411 y=248 page=77 stable_ms=250 wait_ms=600\n'
        steps = [dict(kind='step', seq=seq, step=num, action=action, window=0xab, us=time)
                 for num, (seq, action, time) in enumerate(((2, 12, 10), (3, 7, 20), (4, 3, 1000000),
                                                           (6, 6, 2300000), (7, 0, 6300000)), 30)]
        page = dict(kind='page', seq=5, update=77, us=2050000)
        trace = [dict(kind='image', seq=1, index=19), *steps[:3], page, *steps[3:],
                 dict(kind='image', seq=8, index=20)]
        text = before + target + after
        motion.check_clock_target(text, trace, required=True)
        motion.check_clock_target(before + after, None, required=False)
        with self.assertRaises(ValueError):
            motion.check_clock_target(text, trace, required=False)
        for wrong in (before + after, target + text, target + before + after, text.replace('411', '410'),
                      text.replace('248', '247'), text.replace('250', '249'), text.replace('600', '901'),
                      text.replace('600', '249'), text.replace('page=77', 'page=76')):
            with self.assertRaises(ValueError):
                motion.check_clock_target(wrong, trace, required=True)
        with patch.dict(steps[2], us=1600000), self.assertRaises(ValueError):
            motion.check_clock_target(text.replace('600', '900'), trace, required=True)
        with self.assertRaises(ValueError):
            motion.check_clock_target(text.replace('250', '500'), trace, required=True)
        for item, change in ((page, dict(us=2050001)), (steps[2], dict(us=1600001)),
                             (steps[3], dict(step=34)), (steps[3], dict(window=0xac)),
                             (steps[3], dict(action=3)), (steps[2], dict(seq=7))):
            with patch.dict(item, change), self.assertRaises(ValueError):
                motion.check_clock_target(text, trace, required=True)
        for missing in (page, steps[3], trace[0]):
            with self.assertRaises(ValueError):
                motion.check_clock_target(text, [e for e in trace if e != missing], required=True)

    def test_retail_clock_decoder_must_be_the_live_compositor_during_launch(self):
        program = '/usr/bin/mcompositor pid=71 QtGui=1 '
        plugins = '/usr/lib/qt4/plugins/imageformats/'
        def entry(role, module):
            return (f'PROCESS {role} {program}{module} emulation=0\n'
                    f'OWNER {role} pid=71 uid=1000 gid=1000\n')
        base = entry('Compositor', 'libmcompositor.so.1=1')
        before = 'UI_TEST image=19 label=resumed_calc front=calc \n'
        after = 'UI_TEST image=20 label=clock front=clock \n'
        am = entry('MotionAmJpeg', plugins+'libamjpegplugin.so=1')
        qt = entry('MotionQtJpeg', plugins+'libqjpeg.so=1')
        good = base+before+am+qt+after
        motion.check_splash_decoder(good)
        for bad in (good+qt, good+am, base+am+before+qt+after, base+before+qt+am+after,
                    base+before+am+after+qt, good.replace('image=20', 'image=19'),
                    good.replace('libqjpeg.so=1', 'libqjpeg.so=0'),
                    good.replace('libamjpegplugin.so=1', 'libamjpegplugin.so=0'),
                    good.replace(am, am.replace('pid=71', 'pid=72')),
                    good.replace(qt, qt.replace('pid=71', 'pid=72')),
                    good.replace(plugins, '/usr/lib/'), good.replace('uid=1000', 'uid=0')):
            with self.assertRaises(ValueError):
                motion.check_splash_decoder(bad)

    def test_native_splash_must_fade_into_the_application_on_active_pages(self):
        lines = []
        frames = {'zero': bytes([8])*SIZE, 'clock': bytes([227])*SIZE}
        handoffs = {}
        for name, app, kind, base, tag, initial, goal in (
                ('opening_calc', 'calc', 'path', 100, 2228549333, 0, 8*3996),
                ('clock', 'clock', 'flow', 200, 3411247788, 957723, 227*3996)):
            handoffs[app] = dict(start=base-22, swap=base-1, state=2)
            t = base*20000
            lines.append(f'WM {kind}={name} swap={base-18} us={t-300000} milli=480000')
            lines.append(f'WM {kind}={name} swap={base} us={t} milli=0')
            for i in range(17):
                key = tag if not i else base+i
                stamp = t+i*15625
                value = initial+(goal-initial)*i//16
                lines.append(f'WM fade={name} swap={base+i} us={stamp} milli=0 tag={key} sum={value}')
                if i:
                    lines.append(f'WM fade_page={base+i} us={stamp+34000} tag={key} sum={value} ok=1')
        log = '\n'.join(lines)
        result = motion.fade_trace(log, handoffs, frames)
        self.assertEqual(result['calc']['intermediates'], 15)
        self.assertEqual(result['clock']['duration_us'], 250000)
        retail = log.replace('tag=3411247788', 'tag=232771493')
        for i in range(17):
            old = 957723+(227*3996-957723)*i//16
            new = 957618+(227*3996-957618)*i//16
            retail = retail.replace(f'sum={old}', f'sum={new}')
        self.assertEqual(motion.fade_trace(retail, handoffs, frames, overlay=True), result)
        for bad, overlay in ((log, True), (retail, False),
                             (retail.replace('sum=957618', 'sum=957619'), True),
                             (retail.replace('tag=232771493', 'tag=232771492'), True)):
            with self.assertRaisesRegex(ValueError, 'initial splash clock'):
                motion.fade_trace(bad, handoffs, frames, overlay=overlay)
        for bad in (log.replace('tag=108 sum=15984', 'tag=108 sum=1018980'),
                    log.replace('tag=108 sum=15984', 'tag=108 sum=9000'),
                    log.replace('tag=3411247788', 'tag=2228549333'),
                    log.replace('ok=1', 'ok=0', 1), log.replace('swap=211', 'swap=210'),
                    log.replace('fade_page=207', 'fade_page=208'),
                    log.replace('milli=0 tag=110', 'milli=1 tag=110'),
                    log.replace('us=2159000 tag=108', 'us=2159000 tag=110'),
                    log.replace('us=2125000', 'us=2200000'),
                    log.replace('sum=31968', 'sum=16500'),
                    '\n'.join(line for line in lines if not line.startswith('WM fade_page=2')),
                    log+'\n'+lines[-1]):
            with self.subTest(line=bad[:32]), self.assertRaises(ValueError):
                motion.fade_trace(bad, handoffs, frames)
        with self.assertRaises(ValueError):
            motion.fade_trace(log, {**handoffs, 'calc': dict(start=110, swap=99)}, frames)
        # Fast opening_calc (<120 ms) overlaps synchronous image=15 capture:
        # accept matches[0] <= 4 (keeping >= max(11, len-4) consecutive pages),
        # reject 5; >=120 ms and clock keep matches[0] <= 2.
        def drop_pages(text, prefix, count):
            dropped = 0
            out = []
            for ln in text.splitlines():
                if ln.startswith(prefix) and dropped < count:
                    dropped += 1
                    continue
                out.append(ln)
            return '\n'.join(out)
        # Add a trailing settled page on calc so swap 16 is counted (matching real captures).
        fast_calc = log.replace('us=1700000 milli=480000', 'us=1902000 milli=480000')
        fast_calc = fast_calc.replace(
            'WM fade_page=116 us=2284000 tag=116 sum=31968 ok=1',
            'WM fade_page=116 us=2284000 tag=116 sum=31968 ok=1\n'
            'WM fade_page=117 us=2300000 tag=117 sum=31968 ok=1')
        # Fast opening_calc (<120 ms) allows matches[0] <= 4 ONLY when trace.bin
        # confirms image=15 finished overlapping fade start within +/-25 ms of swaps[matches[0]].
        # In fast_calc fixture: swaps[0] is at 2000000 us, swaps[3] at 2046875, swaps[4] at 2062500.
        motion.fade_trace(drop_pages(fast_calc, 'WM fade_page=1', 2), handoffs, frames,
                          capture_done_us=2045000)
        motion.fade_trace(drop_pages(fast_calc, 'WM fade_page=1', 3), handoffs, frames,
                          capture_done_us=2055000)
        with self.assertRaisesRegex(ValueError, 'insufficient intermediate'):
            motion.fade_trace(drop_pages(fast_calc, 'WM fade_page=1', 4), handoffs, frames,
                              capture_done_us=2070000)
        # Missing, non-overlapping, or stale capture_done_us MUST reject matches[0] == 3.
        for bad_us in (None, 1995000, 2010000):
            with self.subTest(bad_us=bad_us), self.assertRaisesRegex(ValueError, 'insufficient intermediate'):
                motion.fade_trace(drop_pages(fast_calc, 'WM fade_page=1', 2), handoffs, frames,
                                  capture_done_us=bad_us)
        slow_calc = log.replace('us=1700000 milli=480000', 'us=1850000 milli=480000')
        slow_calc = slow_calc.replace(
            'WM fade_page=116 us=2284000 tag=116 sum=31968 ok=1',
            'WM fade_page=116 us=2284000 tag=116 sum=31968 ok=1\n'
            'WM fade_page=117 us=2300000 tag=117 sum=31968 ok=1')
        with self.assertRaisesRegex(ValueError, 'insufficient intermediate'):
            motion.fade_trace(drop_pages(slow_calc, 'WM fade_page=1', 2), handoffs, frames,
                              capture_done_us=2045000)
        fast_clock = log.replace('us=3700000 milli=480000', 'us=3902000 milli=480000')
        fast_clock = fast_clock.replace(
            'WM fade_page=216 us=4284000 tag=216 sum=907092 ok=1',
            'WM fade_page=216 us=4284000 tag=216 sum=907092 ok=1\n'
            'WM fade_page=217 us=4300000 tag=217 sum=907092 ok=1')
        with self.assertRaisesRegex(ValueError, 'insufficient intermediate'):
            motion.fade_trace(drop_pages(fast_clock, 'WM fade_page=2', 2), handoffs, frames,
                              capture_done_us=4045000)
        with self.assertRaises(ValueError):
            motion.fade_trace(log, handoffs, dict(frames, zero=bytes([255])*SIZE))

    def test_distinguish_nearby_easing_curves_despite_render_jitter(self):
        # Each Qt tick is an integer millisecond. Rendering finishes later.
        # Matching the elapsed time alone cannot distinguish OutQuart from
        # OutQuint, even with all swaps present and the right end point.
        def render(power):
            return [(n, n*16000+(4500 if n else 0),
                     int(480000*(1-(16*n+(1 if n >= 6 else 0))/300)**power))
                    for n in range(18)] + [(18, 293000, 0)]

        for power in (4, 4.8, 5.2):
            with self.subTest(power=power), self.assertRaisesRegex(ValueError, 'easing'):
                motion.trajectory(render(power), 1)
        path = render(5)
        motion.trajectory(path, 1)
        n, t, x = path[5]
        path[5] = (n, t, x+1000)
        with self.assertRaisesRegex(ValueError, 'easing'):
            motion.trajectory(path, 1)

    def test_sparse_or_stalling_side_entrance_with_correct_curve(self):
        # Consecutive serial numbers and correct positions can mask the
        # animation clock jumping while the compositor was blocked.
        def render(skip=(), finish=288):
            times = [t for t in range(0, 288, 16) if t not in skip]
            points = [(1+i, t*1000, int(480000*(1-t/300)**5)) for i, t in enumerate(times)]
            return points+[(len(points)+1, finish*1000, 0)]

        motion.trajectory(render([48]), 1)
        for path in (render(range(48, 240, 16)), render([96, 112]), render([64, 128, 192]),
                     render(finish=350)):
            with self.subTest(path=path), self.assertRaises(ValueError):
                motion.trajectory(path, 1)

    def test_uninterrupted_entries_must_reach_active_pages_in_order(self):
        # Two independent launch intervals. The clock wraps. At 60 Hz a
        # pair of 16 ms Qt updates can legitimately share one scanout.
        def render(missed, *, feedback=False, first_read=3000):
            lines = []
            for i, app in enumerate(('clock', 'contacts')):
                base = 2**32-35000 + i*8000000
                n = 100+i*45
                end, tag = (base+2217, 500) if feedback else (base-41000, 42)
                lines.append(f'WM shown={app} flip={n} read={(base-45000) & 0xffffffff} '
                             f'us={end & 0xffffffff} tag={tag} ok=1')
                flip = n
                for j, t in enumerate(range(0, 289, 16)):
                    stamp = base + t*1000
                    x = int(480000*(1-t/300)**5) if j < 18 else 0
                    lines.append(f'WM flow={app} swap={n+j} us={stamp & 0xffffffff} milli={x} tag={500+j}')
                    if j not in missed:
                        flip += 1
                        read = stamp + (first_read if not j else 3000)
                        lines.append(f'WM shown={app} flip={flip} read={read & 0xffffffff} '
                                     f'us={(stamp+20000) & 0xffffffff} tag={500+j} ok=1')
            return '\n'.join(lines)

        log = render({10})
        capture = SimpleNamespace(flips={})
        good = motion.continuous_entries(log, capture)
        self.assertEqual(capture.flips['contacts'][0], (0, 480000, 20000))
        self.assertIsNone(capture.flips['clock'][10][-1])
        self.assertEqual(good['clock']['pages'], 18)
        self.assertEqual(good['contacts']['max_gap_us'], 32000)
        self.assertEqual(good['contacts']['max_lag_us'], 20000)
        self.assertEqual(motion.continuous_entries(render(set()))['contacts']['pages'], 19)
        # Launcher feedback and the first translated page can have the same
        # RGB grid. Flip 100 was read before the swap and completed after it.
        early = render({10}, feedback=True)
        self.assertEqual(motion.continuous_entries(early)['clock']['pages'], 18)
        # The last two distinct matrix positions can round to identical RGB.
        same = render(set()).replace('tag=518', 'tag=517')
        self.assertEqual(motion.continuous_entries(same)['contacts']['pages'], 19)
        for bad in ('', log+log, render({10}, feedback=True, first_read=-1),
                    render({10}, first_read=0), render({10}, first_read=20000),
                    log.replace('read=', 'read=99999999', 1), log.replace('read=', '', 1),
                    render({10, 12}), render({18}), log.replace('ok=1', 'ok=0', 1),
                    log.replace('tag=508 ok', 'tag=507 ok'),
                    log.replace('tag=512 ok', 'tag=612 ok'),
                    log.replace('tag=515 ok', 'tag=514 ok'),
                    log.replace('flip=108', 'flip=107'), log.replace('flip=108', 'flip=110'),
                    log.replace('us=81000 tag=506', 'us=161000 tag=506'),
                    log.replace('milli=480000', 'milli=-480000'),
                    log.replace('shown=clock', 'shown=contacts'),
                    '\n'.join(s for s in log.splitlines() if 'shown=contacts' not in s or 'tag=50' in s)):
            with self.subTest(bad=bad[:50]), self.assertRaises(ValueError):
                motion.continuous_entries(bad)

    def test_clock_coalesced_terminal_fade_handoff(self):
        def make_log(*, fade_delay=2935, fade_flip_offset=1, fade_page_tag=901,
                     fade_gap=32000, drop_contacts_terminal=False, dup_intermediate=True,
                     skip_15=True, drop_extra_unique=False, drop_first=False, drop_all_flips=False,
                     coalesce_clock=True):
            lines = []
            for i, app in enumerate(('clock', 'contacts')):
                base = 1000000 + i * 8000000
                n = 100 + i * 50
                lines.append(f'WM shown={app} flip={n} read={base-45000} us={base-41000} tag=42 ok=1')
                flip = n
                for j, t in enumerate(range(0, 289, 16)):
                    stamp = base + t * 1000
                    x = int(480000 * (1 - t / 300) ** 5) if j < 18 else 0
                    tag = 500 + (j - 1 if (app == 'clock' and dup_intermediate and j == 15) else j)
                    lines.append(f'WM flow={app} swap={n+j} us={stamp} milli={x} tag={tag}')
                    skip = ((app == 'clock' and drop_all_flips) or
                            (app == 'clock' and drop_first and j == 0) or
                            (app == 'clock' and coalesce_clock and j == 18) or
                            (app == 'clock' and skip_15 and not drop_first and j == 15) or
                            (app == 'clock' and drop_extra_unique and j == 10) or
                            (app == 'contacts' and drop_contacts_terminal and j == 18))
                    if not skip:
                        flip += 1
                        lines.append(f'WM shown={app} flip={flip} read={stamp+3000} us={stamp+20000} tag={tag} ok=1')
                if app == 'clock':
                    end_stamp = base + 18 * 16000
                    last_end = base + 17 * 16000 + 20000
                    fade_us = end_stamp + fade_delay
                    fade_end = last_end + fade_gap
                    lines.append(f'WM fade=clock swap={n+18} us={end_stamp} milli=0 tag=518 sum=957618')
                    lines.append(f'WM fade=clock swap={n+19} us={fade_us} milli=0 tag=901 sum=955275')
                    lines.append(f'WM fade_page={flip+fade_flip_offset} us={fade_end} tag={fade_page_tag} sum=955275 ok=1')
            return '\n'.join(lines)

        # Coalesced terminal Clock swap is diagnosed distinctly, never passed.
        with self.assertRaisesRegex(ValueError, '^terminal clock swap coalesced into crossfade$'):
            motion.continuous_entries(make_log())

        # Reviewer repro: missing swap 0 AND swap 18 with no duplicates must NOT
        # be mislabeled as coalesced terminal swap, and must fail strictly.
        with self.assertRaisesRegex(ValueError, '^missing, stalled or reordered active pages clock$'):
            motion.continuous_entries(make_log(dup_intermediate=False, skip_15=False, drop_first=True))

        # P3: no matched flips at all must raise ValueError, never IndexError.
        with self.assertRaisesRegex(ValueError, '^missing, stalled or reordered active pages clock$'):
            motion.continuous_entries(make_log(drop_all_flips=True))

        for label, kwargs in (
            ('contacts_missing_terminal', dict(coalesce_clock=False, drop_contacts_terminal=True)),
            ('late_fade_swap', dict(fade_delay=16667)),
            ('wrong_fade_flip_number', dict(fade_flip_offset=2)),
            ('wrong_fade_tag', dict(fade_page_tag=999)),
            ('wide_fade_gap', dict(fade_gap=42001)),
            ('non_dup_skipped', dict(dup_intermediate=False, skip_15=True)),
            ('extra_unique_skipped', dict(drop_extra_unique=True)),
        ):
            with self.subTest(case=label), self.assertRaisesRegex(
                ValueError, '^missing, stalled or reordered active pages (clock|contacts)$'
            ):
                motion.continuous_entries(make_log(**kwargs))

    def test_status_pixmap_follows_clock_rollover_and_app_coverage(self):
        old, new = bytearray(SIZE), bytearray(SIZE)
        for frame in (old, new):
            frame[:150] = frame[ROW:ROW+150] = bytes([255])*150
        for frame, level in ((old, 140), (new, 208)):
            frame[ROW-110:ROW] = frame[2*ROW-110:2*ROW] = bytes([level])*110
        motion.status_bar(new, old, new, battery=True, clock=True)
        with self.assertRaisesRegex(ValueError, 'stale'):
            motion.status_bar(old, new, new, battery=True, clock=True)
        with self.assertRaisesRegex(ValueError, 'ghost'):
            motion.status_bar(old, old, new, battery=True, clock=False)
        with self.assertRaisesRegex(ValueError, 'missing'):
            motion.status_bar(bytes(SIZE), old, new, battery=True, clock=True)

    def test_status_strip_during_and_after_menu_dismissal(self):
        old = bytearray(36*ROW)
        old[:150] = old[ROW:ROW+150] = bytes([255])*150
        old[ROW-110:ROW] = old[2*ROW-110:2*ROW] = bytes([143])*110
        new = old.copy()
        new[ROW-110:ROW] = new[2*ROW-110:2*ROW] = bytes([229])*110
        # Allow a minute rollover between opening the menu and closing.
        frames = {k: old if i <= 3 else new for i, k in enumerate(motion.SHOTS)}
        motion.menu_status(frames, charging=False)
        for group in motion.MENU_FRAMES:
            for label in group:
                for x in (30, 240, 462):
                    bad = frames[label].copy()
                    bad[35*ROW+x*3] = 32
                    with self.subTest(label=label, x=x), self.assertRaisesRegex(ValueError, label):
                        motion.menu_status(frames | {label: bad}, charging=False)

    def test_status_animation_requires_observed_charging(self):
        context = 'CONTEXT verified capacity=86 charging=0\n'
        sample = 'POWER bq27411-0 capacity=86 voltage_uV=4156000 current_uA=11000 temp_dC=245 status=Charging\n'
        self.assertFalse(motion.charging_observed(context))
        self.assertFalse(motion.charging_observed(sample+context))
        self.assertTrue(motion.charging_observed(context.replace('charging=0', 'charging=1')))
        self.assertTrue(motion.charging_observed(sample+context+sample))
        self.assertFalse(motion.charging_observed(sample+context+sample.replace('Charging', 'Discharging')))

    def test_charge_animation_is_confined_to_the_fill(self):
        def icon(n):
            result = bytearray(SIZE)
            for y in range(10, 20):
                result[y*ROW+15:y*ROW+21] = bytes([224])*6
                result[y*ROW+27:y*ROW+27+n*3] = bytes([224])*3*n
            return result

        full, partial = icon(19), icon(16)
        args = dict(battery=True, clock=False)
        motion.status_bar(full, partial, partial, charging=True, **args)
        with self.assertRaises(ValueError):
            motion.status_bar(full, partial, partial, **args)
        for x in (5, 18, 32):
            torn = full.copy()
            torn[14*ROW+3*x] ^= 255
            with self.assertRaises(ValueError):
                motion.status_bar(torn, partial, partial, charging=True, **args)

    def test_keyboard_shadow_keeps_both_end_caps_and_blends_the_background(self):
        row = pixels.keyboard_edge(bytes(range(256)), (255, 224, 0))
        self.assertEqual(len(row), 1440)
        self.assertEqual(row[0:3], bytes((255, 224, 0)))
        self.assertEqual(row[14*3:18*3:3], bytes((241, 240, 240, 239)))
        self.assertEqual(row[463*3:467*3:3], bytes((15, 15, 14, 13)))
        self.assertEqual(row[-3:], bytes(3))
        self.assertEqual(row[240*3:241*3], bytes((127, 112, 0)))
        with self.assertRaises(ValueError):
            pixels.keyboard_edge(bytes(255), (0, 0, 0))

    def test_keyboard_source_includes_all_13_rows_in_landscape(self):
        labels = (('layout_en', 523), ('layout_zh', 458))
        rows = ('X_WINDOW abc meego-im-uiserver/Meego-im-uiserver xy=0,0 wh=854x480 depth=32 override=0 class=1\n'
                'OWNER Keyboard pid=23 uid=1000 gid=1000\n'
                'WM key_shadow=layout_en top=523 crc=5483f9d1 window=abc pid=23\n'
                'WM key_shadow=layout_zh top=458 crc=5483f9d1 window=abc pid=23\n')
        pixels.check_shadow_sources(rows, labels)
        for bad in ('', rows+rows, rows.replace('458', '459'), rows.replace('5483f9d1', '5483f9d0'),
                    rows.replace('layout_en', 'layout_zh'), rows.replace('window=abc', 'window=def', 1),
                    rows.replace('pid=23', 'pid=24', 1), rows.replace('depth=32', 'depth=24'),
                    rows.replace('uid=1000', 'uid=0'), rows.replace('Meego-im-uiserver', 'Other')):
            with self.assertRaisesRegex(ValueError, 'Maliit'):
                pixels.check_shadow_sources(bad, labels)

    def test_contact_keyboard_checks_preview_after_typing_and_dark_edges(self):
        detail = bytearray(self.detail)
        detail[523*ROW:536*ROW] = pixels.keyboard_shadow((224, 225, 226))
        keys = desktop.sha(self.detail[537*ROW:])
        edge = desktop.sha(self.detail[536*ROW:537*ROW])
        for label in ('form', 'name'):
            with patch.object(desktop, 'check_region'), patch.object(pixels, 'CONTACT_EDGE', edge), \
                    patch.dict(desktop.COMPOSITED_KEYS, {label: keys}):
                desktop.check_render(label, detail)
                for x, y in ((0, 523), (479, 535), (120, 536), (120, 552), (470, 536),
                             (472, 553), (471, 611), (475, 627), (17, 829)):
                    bad = detail.copy()
                    bad[y*ROW+x*3] ^= 1
                    with self.assertRaisesRegex(ValueError, 'keycap'):
                        desktop.check_render(label, bad)

    def test_stale_ime_pixels_even_outside_the_glyph_crop(self):
        clean = bytearray(SIZE)
        clean[183*ROW:458*ROW] = bytes([255])*275*ROW
        clean[458*ROW:471*ROW] = pixels.pinyin_shadow()
        # Grayscale rows of the settled 65 px ribbon before the shape fix.
        shades = [41]*14 + [40]*11 + [39]*6 + [38]*5 + [37]*6 + [
            36, 35, 36, 35, 34, 34, 34, 33, 32, 32, 32, 32, 31, 30, 30, 29, 28, 27, 27, 28, 26, 26, 25]
        clean[471*ROW:536*ROW] = b''.join(bytes([v])*ROW for v in shades)
        self.assertEqual(apps.check_ime('layout_zh', clean), apps.check_ime('committed', clean))
        with self.assertRaisesRegex(ValueError, 'key preview'):
            apps.check_ime('candidates', clean)
        for x, y in ((401, 196), (479, 457), (120, 458), (0, 466), (456, 470), (457, 470),
                     (479, 471), (479, 506), (479, 535)):
            stale = clean.copy()
            stale[ROW*y+3*x] ^= 1
            with self.assertRaisesRegex(ValueError, 'stale'):
                apps.check_ime('committed', stale)
        clean[458*ROW:471*ROW] = bytes([255])*13*ROW
        with self.assertRaisesRegex(ValueError, 'clipped'):
            apps.check_ime('layout_zh', clean)

    def test_quick_launch_retains_the_dimmed_clock(self):
        clock = bytes([50, 145, 240])*(346*480)
        raised = bytes([20, 58, 96])*(346*480)
        apps.check_quick(clock, raised)
        for frame in (clock, raised[3:], raised[:-1]+b'\x00'):
            with self.assertRaises(ValueError):
                apps.check_quick(clock, frame)

    def test_launcher_scrollbar_mask_excludes_only_confirmed_columns(self):
        row = 480
        home = bytearray(200 for _ in range(480 * 854 * 3))
        moving = bytearray(len(home))
        edge = 100
        for y in range(36, 853):
            for x in range(row - edge, 479):
                offset = (y * 480 + x) * 3
                moving[offset:offset + 3] = b'\xc8\xc8\xc8'
        style = (1.0, 1.0, b'')
        motion.backdrop(moving, home, -100000, style)
        for x, value in ((470, 0), (475, 255), (478, 37)):
            changed = bytearray(moving)
            offset = (100 * 480 + x) * 3
            changed[offset:offset + 3] = bytes([value, value, value])
            # Scrollbar appears, disappears or changes opacity inside 470..479.
            motion.backdrop(bytes(changed), home, -100000, style)
        for x in (469, 468, 450):
            changed = bytearray(moving)
            offset = (100 * 480 + x) * 3
            changed[offset:offset + 3] = b'\x00\x00\x00'
            with self.subTest(x=x), self.assertRaises(ValueError):
                motion.backdrop(bytes(changed), home, -100000, style)

    def test_desktop_split_across_scanlines(self):
        for dx in (-123, 83):
            moving = translate(self.detail, dx)
            direction = 1 if dx > 0 else -1
            self.assertEqual(motion.pan_offset(self.detail, moving, direction), dx)
            shifted = translate(self.detail, dx+1)
            for y in (260, 502, 853):
                broken = moving.copy()
                broken[y*ROW:(y+1)*ROW] = shifted[y*ROW:(y+1)*ROW]
                with self.subTest(y=y), self.assertRaisesRegex(ValueError, 'split rows'):
                    motion.pan_offset(self.detail, broken, direction)

    def menu_sample(self, shift):
        menu = bytearray(self.detail[:382*ROW])
        menu[372*ROW+41*3:372*ROW+55*3] = bytes([46])*42
        return bytearray(menu[shift*ROW:])+bytearray(SIZE-(382-shift)*ROW)

    def test_disappearing_status_menu(self):
        source = self.menu_sample(0)
        for offset in (0, 3, 82, 142, 224, 280, 306, 312):
            frame = self.menu_sample(offset)
            self.assertEqual(motion.menu_offset(source, frame)[0], offset)
            frame[36*ROW+1439] ^= 128
            with self.assertRaisesRegex(ValueError, 'detached'):
                motion.menu_offset(source, frame)

    def test_menu_text_and_icon_cannot_move_separately(self):
        source = self.menu_sample(0)
        for row in (65, 106, 180, 272, 352, 372, 379):
            moving = self.menu_sample(16)
            y = row-16
            moving[y*ROW:(y+1)*ROW] = moving[(y+1)*ROW:(y+2)*ROW]
            with self.assertRaises(ValueError):
                motion.menu_offset(source, moving)

    def test_glyph_rounding_follows_the_same_tick_as_the_shadow(self):
        # 83 and 84 ms both round to five rows. At 83 only, all three
        # visible groups of volume labels land a row below the panel.
        source = self.menu_sample(0)
        straight = source[5*ROW:] + bytes(5*ROW)
        snapped = straight.copy()
        for first, last, x, width in ((52, 77, 6, 90), (86, 105, 10, 210), (132, 157, 6, 90)):
            for row in range(first, last):
                a = row*ROW+3*x
                b = a+3*width
                snapped[a:b] = straight[a-ROW:b-ROW]
        self.assertEqual(motion.menu_offset(source, snapped)[1], motion.menu_positions(5)[:1])
        self.assertEqual(motion.menu_offset(source, straight)[1], motion.menu_positions(5)[1:])
        for y in (60, 98, 144):
            broken = snapped.copy()
            broken[y*ROW:(y+1)*ROW] = straight[y*ROW:(y+1)*ROW]
            with self.assertRaisesRegex(ValueError, 'detached'):
                motion.menu_offset(source, broken)
        # At 171 ms the offline and Bluetooth labels both round up.
        late = source[175*ROW:] + bytes(175*ROW)
        for y in range(230-175, 372-175):
            a, b = y*ROW+96*3, y*ROW+275*3
            late[a:b] = late[a+ROW:b+ROW]
        self.assertEqual(motion.menu_offset(source, late)[0], 175)
        for x, y in ((38, 265), (100, 245), (102, 361)):
            bad = late.copy()
            bad[(y-175)*ROW+3*x] ^= 32
            with self.assertRaisesRegex(ValueError, 'detached'):
                motion.menu_offset(source, bad)

    def test_original_qt_pixmap_origins(self):
        # Separate offscreen draws of the two PR1.3 pixmaps. Their opaque
        # bounds start one row inside the 64 px destination rectangles.
        for ms, top, bottom in ((53, 229, 309), (65, 229, 309), (66, 229, 308),
                                (67, 228, 308), (73, 228, 308), (91, 223, 303),
                                (157, 116, 196), (171, 55, 135), (179, 11, 91)):
            travel = 197*(ms/175)**5 if ms <= 175 else 394-197*((350-ms)/175)**5
            with self.subTest(ms=ms):
                self.assertEqual(motion._icon_row(230, travel), top)
                self.assertEqual(motion._icon_row(310, travel), bottom)

    def test_connection_icon_and_shadow_must_use_the_same_tick(self):
        source = self.menu_sample(0)
        # The icon assets have a transparent border on a black panel.
        for y in (230, 293, 294):
            source[y*ROW+48:y*ROW+240] = bytes(192)
        both = source[2*ROW:] + bytes(2*ROW)
        for first, last, x, width in ((55, 80, 6, 90), (89, 108, 10, 210), (135, 160, 6, 90)):
            for y in range(first, last):
                a = y*ROW+x*3
                both[a:a+width*3] = source[a+ROW:a+ROW+width*3]
        upper = both.copy()
        for y in range(229, 293):
            a = y*ROW+48
            upper[a:a+192] = source[a+ROW:a+ROW+192]
        ticks = motion.menu_positions(2)
        self.assertEqual(motion.menu_offset(source, upper), (2, ticks[:1]))
        self.assertEqual(motion.menu_offset(source, both), (2, ticks[1:4]))
        for x, y in ((16, 230), (79, 291), (80, 252), (42, 330)):
            bad = upper.copy()
            bad[y*ROW+x*3+1] ^= 8
            with self.subTest(x=x, y=y), self.assertRaises(ValueError):
                motion.menu_offset(source, bad)
        split = upper.copy()
        split[258*ROW:259*ROW] = both[258*ROW:259*ROW]
        with self.assertRaises(ValueError):
            motion.menu_offset(source, split)

        # Both shadows are within the individual channel limit. The
        # closer one must be independent of the supplied foreground.
        home = bytes([255])*SIZE
        mask = bytes([220, 170, 110, 80, 45, 30, 11, 6, 2, 1, 0, 0])
        masks = bytes([200])*65536, mask
        for index, frame, other in ((0, upper, both), (1, both, upper)):
            shade = bytearray([77])*(SIZE-380*ROW)
            shade[:ROW] = bytes(ROW)
            for i, alpha in enumerate(mask[1:], 1):
                light = (255-alpha+(alpha-mask[i-1])*abs(ticks[index]))/255
                shade[i*ROW:(i+1)*ROW] = bytes([round(77*light)])*ROW
            for page in (frame, other):
                page[380*ROW:] = shade
            motion.menu_dimmer(home, frame, 2, masks, motion.menu_offset(source, frame)[1])
            with self.assertRaisesRegex(ValueError, 'detached from shadow'):
                motion.menu_dimmer(home, other, 2, masks, motion.menu_offset(source, other)[1])

    def test_native_dismissal_ticks(self):
        self.assertEqual(motion.menu_positions(0), (0.,))
        self.assertEqual(len(motion.menu_positions(5)), 3)
        for shift, ms in ((77, 145), (175, 171), (224, 180), (280, 193)):
            fraction, = motion.menu_positions(shift)
            side = min(ms, 350-ms)/175
            self.assertAlmostEqual(shift+fraction, 197*side**5 if ms < 175 else 394-197*side**5)
        for shift in (83, 145, 241, 308):
            with self.assertRaisesRegex(ValueError, 'original slide'):
                motion.menu_positions(shift)

    def test_shadow_uses_a_single_fraction_across_its_width_and_height(self):
        mask = bytes([226, 158, 106, 69, 42, 24, 13, 6, 2, 1, 0, 0])
        home = bytes([255])*SIZE
        edge = 102
        def shade(x, y):
            return .8
        for step, fraction in ((1, .26), (-1, .5)):
            moving = bytearray(SIZE)
            for i, value in enumerate(mask):
                other = mask[i+step] if i+step < len(mask) else 0
                alpha = value+(other-value)*fraction
                if i == 0 and step < 0:
                    alpha = 255
                moving[(edge+i)*ROW:(edge+i+1)*ROW] = bytes([round(.8*(255-alpha))])*ROW
            motion.menu_shadow(home, moving, edge, shade, mask, [step*fraction])
            with self.assertRaisesRegex(ValueError, 'shadow'):
                motion.menu_shadow(home, moving, edge, shade, mask, [0., -step*fraction])
            for pos in (edge*ROW+200, (edge+1)*ROW+500, (edge+11)*ROW):
                bad = moving.copy()
                bad[pos] += 12
                with self.assertRaises(ValueError):
                    motion.menu_shadow(home, bad, edge, shade, mask, [step*fraction])
            with self.assertRaises(ValueError):
                motion.menu_shadow(home, moving, edge, shade, mask[::-1], [step*fraction])

    def test_menu_dimmer_requires_one_opacity_and_original_shadow(self):
        masks = bytes([200])*65536, bytes([220, 170, 110, 80, 45, 30, 11, 6, 2, 1, 0, 0])
        # A constant source exposes a stale glyph even at the bottom.
        for offset in (0, 290):
            home = bytes([255])*SIZE
            edge = 382-offset
            ticks = motion.menu_positions(offset)
            target = 255-.893*(1-offset/394)*200
            shade = bytearray([round(target)])*SIZE
            for i, alpha in enumerate(masks[1]):
                shade[(edge+i)*ROW:(edge+i+1)*ROW] = bytes([round(target*(1-alpha/255))])*ROW
            motion.menu_dimmer(home, shade, offset, masks, ticks)
            for i in (edge*ROW, (edge+5)*ROW, (edge+40)*ROW+1439, SIZE-1):
                ghost = shade.copy()
                ghost[i] ^= 128
                with self.assertRaisesRegex(ValueError, 'left pixels'):
                    motion.menu_dimmer(home, ghost, offset, masks, ticks)
            with self.assertRaisesRegex(ValueError, 'detached'):
                motion.menu_dimmer(home, bytes([173])*SIZE, offset, masks, ticks)
            with self.assertRaisesRegex(ValueError, 'no visible'):
                motion.menu_dimmer(bytes(SIZE), shade, offset, masks, ticks)

    def test_dismissal_capture_must_match_the_source_and_the_active_page(self):
        shifted = [4, 117, 182, 270, 51]
        text = ''.join(f'WM menu={group[1]} edge={372-delta}\n'
                       for group, delta in zip(motion.MENU_FRAMES, shifted, strict=True))
        motion.menu_readbacks(text, shifted)
        for bad in (text.replace('edge=368', 'edge=367'), text+text, text.replace('menu_late', 'menu_tail'),
                    text.split('\n', 1)[1]):
            with self.assertRaisesRegex(ValueError, 'source and readback'):
                motion.menu_readbacks(bad, shifted)

    def test_repeated_menu_samples_must_cover_different_stages(self):
        def series(offsets):
            frames = {}
            for (a, b, c), step in zip(motion.MENU_FRAMES, offsets, strict=True):
                frames.update({a: self.menu_sample(0), b: self.menu_sample(step), c: self.detail})
            return frames
        good = [35, 126, 219, 287, 82]
        with patch.object(motion, 'menu_dimmer') as check:
            self.assertEqual(motion.menu_motion(series(good), None), good)
            self.assertEqual(check.call_count, 10)
            for bad in ([0, 91, 219, 300, 74], [126, 186, 142, 219, 142]):
                with self.assertRaisesRegex(ValueError, 'at least 100 px') as failed:
                    motion.menu_motion(series(bad), None)
                self.assertIn(str(bad), str(failed.exception))

    def test_button_filter_and_final_blend(self):
        # The locked 48 px RGBA icon uses all five PNG filters.
        line = bytes((87, 62, 33, 128))*48
        packed = bytearray()
        for y in range(48):
            op = y % 5
            packed.append(op)
            if op == 0:
                packed.extend(line)
            elif op in (2, 4):
                packed.extend(bytes(192))
            elif op == 1:
                packed.extend(line[:4]+bytes(188))
            else:
                packed.extend(bytes(v-v//2 for v in line[:4])+bytes(188))
        icon = pixels.unfilter(packed, 48, 48, 4)
        self.assertEqual(icon, line*48)
        with self.assertRaisesRegex(ValueError, 'Blanco'):
            motion.button_rgba(b'wrong.png')
        before = bytes((67, 94, 188))*48**2
        tile = bytes((56, 51, 62))*48**2
        motion.check_button(icon, before, tile)
        for i in (0, 57, len(tile)-1):
            wrong = bytearray(tile)
            wrong[i] += 4
            with self.assertRaisesRegex(ValueError, 'button'):
                motion.check_button(icon, before, wrong)
        solid = bytes((56, 51, 62, 255))*48**2
        motion.check_button(solid, before, tile)
        with self.assertRaisesRegex(ValueError, 'button'):
            motion.check_button(solid, before, bytes([57])+tile[1:])

    def test_pinch_uses_live_pairs_and_the_same_home_window(self):
        frames = {}
        lines = ['SLOTS count=10 selected=8 held=0']
        for i, name in enumerate(switcher.STEPS):
            body = bytes([i, 20, 30])*7
            frames[name] = bytes(36*ROW)+body
            contacts = 2*(i % 2)
            lines.append(f'WM switcher={name} window=32 contacts={contacts} body={verify.fnv32(body)}')
            if contacts:
                lines.append(f'WM pinch={name} pairs=21 released=1 ms=629 capture_ms=272')
        text = '\n'.join(lines)
        self.assertEqual(switcher.trace(text, '32', frames)['outward']['input_ms'], 629)
        for old, new in (('window=32', 'window=33'), ('contacts=2', 'contacts=1'),
                         ('pairs=21', 'pairs=20'), ('released=1', 'released=0'),
                         ('ms=629', 'ms=120'), ('ms=629', 'ms=1800'), ('capture_ms=272', 'capture_ms=0'),
                         ('held=0', 'held=1'), ('count=10', 'count=1'), (lines[0], lines[0]+'\n'+lines[0]),
                         (lines[3], ''), (lines[-1], lines[-1]+'\n'+lines[-1]), ('inward', 'outward')):
            with self.subTest(old=old), self.assertRaises(ValueError):
                switcher.trace(text.replace(old, new, 1), '32', frames)
        with self.assertRaisesRegex(ValueError, 'outward'):
            switcher.trace(text, '32', dict(frames, outward=frames['inward']))

    def test_pinch_commits_the_sampled_page_before_reversing(self):
        tags = dict(inward=14, outward=114)
        lines = []
        for k, name in enumerate(tags):
            for i, pair in enumerate((7, 8, 10, 10, 10, 11, 14, 16, 20)):
                lines.append(f'WM task_page={name} pair={pair} flip={50+100*k+i} '
                             f'us={1000000*k+25000*i} tag={10+100*k+i} ok=1')
        text = '\n'.join(lines)
        self.assertEqual(switcher.pages(text, tags)['outward']['pages'], 9)
        for old, new in (('ok=1', 'ok=0'), ('tag=14 ', 'tag=15 '), (lines[1]+'\n', ''),
                         ('pair=20 ', 'pair=24 '), ('pair=14 ', 'pair=7 '), ('us=25000', 'us=0'),
                         ('flip=150', 'flip=58'), ('outward', 'inward'), (lines[0], lines[0]+' extra')):
            with self.subTest(old=old), self.assertRaises(ValueError):
                switcher.pages(text.replace(old, new, 1), tags)
        with self.assertRaises(ValueError):
            switcher.pages('\n'.join(lines[:9]), tags)
        with self.assertRaisesRegex(ValueError, 'sample'):
            switcher.pages(text.replace('pair=10 ', 'pair=9 '), tags)
        with self.assertRaisesRegex(ValueError, 'movement'):
            switcher.pages(text.replace('tag=18 ', 'tag=14 '), tags)

    def test_overview_uses_the_actual_window_and_crops_the_status_bar(self):
        source = b'\xff'*(36*ROW)+bytes(SIZE-36*ROW)
        page = bytearray([20])*SIZE
        switcher.preview(page, source, 14, 36)
        with self.assertRaisesRegex(ValueError, 'overview card'):
            switcher.preview(page, source, 14, 0)
        for x, y in ((21, 60), (14, 67), (151, 287), (144, 294), (78, 176)):
            i = y*ROW+x*3
            page[i] += 1
            with self.subTest(x=x, y=y), self.assertRaisesRegex(ValueError, 'overview card'):
                switcher.preview(page, source, 14, 36)
            page[i] -= 1

        # The interpolation footprint just outside the Clock disc still
        # counts, even if a moving hand touches only one source pixel.
        channel = 178*ROW+208*3+1
        page[channel] += 1
        with self.assertRaisesRegex(ValueError, r'card at 171, pixel=\(208,178\) source=\(129,447\) '
                                                r'channel=G expected=20 actual=21'):
            switcher.preview(page, source, 171, 36)

    def test_pinch_rejects_even_a_single_card_from_the_other_font_layout(self):
        old = ['fdbc9c10a1e9920013325df28de3df0c7dbe67507acc150a070ac75e14488976',
               '6f827f5276f03afd209a481904982894e4495d48972aaeff54ea51291e704b14',
               '21755168093e77e52dcf72602157c669417475a84b21955e969524d2cf527b1f']
        new = ['941b3233965beede6f6eee72be0b85476ac8368ac96589cc11baebc950650177',
               '6e7d889a97a3afc4ed688828746fc2235d772f489d9327f70df392bd13989c28',
               'de8f20be564a5f714c0d6c0be8456db2cc58fb81def4d1a7391664844878221d']
        names = ('inward', 'overview', 'outward')
        for overlay, good, other in ((False, old, new), (True, new, old)):
            frames = dict(zip(names, good, strict=True))
            with patch.object(switcher, 'fixed_body', side_effect=lambda frame, *rect: frame):
                switcher.check_pinch_pixels(frames, overlay=overlay)
                for name, bad in zip(names, other, strict=True):
                    with self.assertRaisesRegex(ValueError, 'wrong Home pinch frame '+name):
                        switcher.check_pinch_pixels(frames | {name: bad}, overlay=overlay)

    def test_pinch_only_masks_the_clock_hands_between_runs(self):
        rgb = bytearray(self.detail)
        def digest():
            return switcher.fixed_body(rgb, 240, 132, 56)
        ref = digest()
        for x, y in ((184, 132), (240, 188), (240, 132), (420, 35)):
            rgb[y*ROW+x*3] ^= 1
            self.assertEqual(digest(), ref)
        for x, y in ((183, 132), (240, 189), (200, 172), (420, 36), (479, 853)):
            rgb[y*ROW+x*3] ^= 1
            self.assertNotEqual(digest(), ref)
            rgb[y*ROW+x*3] ^= 1

    @staticmethod
    def dim_card():
        editing = bytearray([54])*SIZE
        for row, value in enumerate((54, 54, 54, 54, 54, 53, 52, 51, 49, 46, 42, 36), 770):
            start = ROW*row+14*3
            editing[start:start+216*3] = bytes([value])*216*3
        return bytes(editing)

    def test_task_dimming_and_return(self):
        icon = bytes(48*48*4)
        normal = bytes([120])*SIZE
        editing = self.dim_card()
        with self.assertRaisesRegex(ValueError, 'button'):
            motion.card_edit(icon, normal, editing, editing, normal, normal)
        # Isolate the surrounding repaint tests from the firmware glyph.
        with patch.object(motion, 'sha') as digest:
            digest.return_value.__eq__.return_value = True
            motion.card_edit(icon, normal, editing, editing, normal, normal)
            for x, y in ((238, 76), (178, 143), (180, 652), (479, 76), (14, 774), (229, 781)):
                wrong = bytearray(editing)
                wrong[ROW*y+x*3] = 57
                with self.assertRaises(ValueError):
                    motion.card_edit(icon, normal, wrong, wrong, normal, normal)
                with self.assertRaises(ValueError):
                    motion.card_edit(icon, normal, editing, wrong, normal, normal)
            for done in (editing, normal[:-1]+b'\x00'):
                with self.assertRaisesRegex(ValueError, 'repaint'):
                    motion.card_edit(icon, normal, editing, editing, done, normal)

    def test_clock_hands_do_not_hide_the_task_button_edge(self):
        icon = bytes(48*48*4)
        normal, editing = bytes([120])*SIZE, self.dim_card()

        def altered(frame, x, y):
            result = bytearray(frame)
            result[(480*y+x)*3] += 3
            return result

        with patch.object(motion, 'sha') as digest:
            digest.return_value.__eq__.return_value = True
            # Real minute and second hands can move between the shots.
            motion.card_edit(icon, normal, editing, altered(editing, 433, 172),
                             altered(normal, 358, 90), normal)
            # A rectangle around the face also masks the bottom of the
            # Clock close button, its lower rim and the corner of the card.
            for x, y in ((451, 94), (430, 102), (449, 240)):
                for index in (2, 3):
                    args = [normal, editing, editing, normal, normal]
                    args[index] = altered(args[index], x, y)
                    with self.subTest(pixel=(x, y), index=index), self.assertRaises(ValueError):
                        motion.card_edit(icon, *args)

    def test_incomplete_renderer_diagnostics_must_fail_even_with_valid_startup(self):
        line = 'EGL status_refresh=1\n'
        summary = 'WM gl_log lines=96 skipped=0 complete=1\n'
        full = line*96 + summary
        compositor.check_log(full, True)
        long_session = full.replace('skipped=0', 'skipped=50')
        compositor.check_log(long_session, False)
        self.assertRaises(ValueError, compositor.check_log, long_session, True)
        for bad in (line*96, full+line, full+summary, summary+line*96, line*95+summary*2,
                    full.replace('complete=1', 'complete=0'),
                    full.replace('lines=96', 'lines=97') + line, full.replace(line, '', 1),
                    (line*95 + summary.replace('lines=96', 'lines=95')).replace('skipped=0', 'skipped=1')):
            for replay in (True, False):
                self.assertRaises(ValueError, compositor.check_log, bad, replay)

    def test_only_the_stock_swipe_process_can_supply_the_window_manager(self):
        report = ('GLES renderer=FD630 size=854x480 pixel=ok\nGLES linear=1 bgra=1\n'
                  'WM observer=1 composite=0.4\nEGL live_pixmap=1\n'
                  'EGL window_damage=1\nEGL shared_swap=1\nEGL backed_window=1\n'
                  'EGL surface=854x480 depth=32\nGLES texture_image=1\nEGL transfer=32\nEGL transfer=24\n'
                  'EGL projection=854x480 location=0\n'
                  'EGL bar_width=854\nEGL status_refresh=1\nWM start=30 renderer=29 hub=31\n'
                  'GLES swaps=100 draws=102 uploads=29 programs=6 errors=0\n')
        for role, pid, module in (('Compositor', 30, 'libmcompositor.so.1'),
                                  ('Swipe', 30, 'libnokiaswipeextension.so'),
                                  ('Graphics', 30, 'libGLESv2.so'),
                                  ('Freedreno', 29, 'libgallium-25.2.7.so'),
                                  ('AppGLHub', 31, 'ld-musl-aarch64.so.1')):
            program = (compositor.PROGRAM if role in ('Compositor', 'Swipe', 'Graphics') else
                       compositor.WORKER if role == 'Freedreno' else compositor.HUB)
            gui = int(role in ('Compositor', 'Swipe', 'Graphics'))
            report += (f'PROCESS {role} /{program} pid={pid} QtGui={gui} {module}=1 emulation=0\n'
                       f'OWNER {role} pid={pid} uid=1000 gid=1000\n')
        report += ('X pid=25 Home pid=31 bridge pid=28\nPANEL_INPUT setup=1\n'
                   'XORG release=10905000 screen=854x480 depth=24 xi=1\nXORG concurrent_scanout=1\n')
        for role, module in (('XServer', 'dummy_drv.so'), ('XInput', 'mtev.so'), ('XScreen', 'libfb.so'),
                             ('XExtensions', 'libextmod.so'), ('XRecord', 'librecord.so')):
            report += (f'PROCESS {role} /usr/bin/Xorg pid=25 QtGui=0 {module}=1 emulation=0\n'
                       f'OWNER {role} pid=25 uid=1000 gid=1000\n')
        def logged(text):
            text = re.sub(r'^WM gl_log .*\n', '', text, flags=re.M)
            count = sum(s.startswith(('GLES ', 'EGL ')) for s in text.splitlines())
            return text + f'WM gl_log lines={count} skipped=0 complete=1\n'

        panel = logged(report.replace('EGL transfer=24\n', '').replace('EGL window_damage=1\n', ''))
        report = logged(report)
        runtime = compositor.check_runtime(report, True)
        self.assertEqual(runtime['renderer'], 'FD630')
        self.assertEqual(runtime['pixmap_depths'], [24, 32])
        # The first worker's counters cannot satisfy the replacement's replay.
        initial = report.replace('swaps=100', 'swaps=3')
        following = logged(''.join(row+'\n' for row in report.splitlines()
                                   if row.startswith(('EGL ', 'GLES ', 'WM start='))))
        following = following.replace('WM start=30 renderer=29', 'WM start=34 renderer=33')
        both = initial+'REJOIN retired=29 idle=1\n'+following
        restarted = compositor.check_runtime(both, True, recovery=True)
        self.assertEqual(restarted['swaps_at_least'], 100)
        self.assertEqual(restarted['before_restart']['swaps_at_least'], 3)
        self.assertRaises(ValueError, compositor.check_runtime, both, True)
        for invalid in (both.replace('idle=1', 'idle=0'), both.replace('swaps=100', 'swaps=99'),
                        both.replace('swaps=3', 'swaps=1'), both.replace('complete=1', 'complete=0', 1),
                        both.replace('EGL transfer=24', 'EGL transfer=32', 1), both+following):
            with self.assertRaises(ValueError):
                compositor.check_runtime(invalid, True, recovery=True)
        self.assertEqual(compositor.check_runtime(panel, False)['pixmap_depths'], [32])
        closed = logged(report+'EGL retired=unmapped window=1234\nEGL retired=absent window=1234\n')
        self.assertEqual(compositor.check_runtime(closed, True), runtime)
        for bad in ('EGL invalid=201', 'EGL invalid=204', 'EGL retired=viewable window=1234', 'EGL retired=absent window=0',
                    'EGL retired=absent window=4294967296', 'EGL retired=unmapped window=-1',
                    'GLES failed=image_release'):
            with self.assertRaises(ValueError):
                compositor.check_runtime(logged(closed+bad+'\n'), True)
        for invalid in (panel.split('PROCESS ')[0], panel.replace('libnokiaswipeextension.so=1', 'missing=0'),
                        panel.replace('Swipe /'+compositor.PROGRAM+' pid=30', 'Swipe /'+compositor.PROGRAM+' pid=31')
                        .replace('OWNER Swipe pid=30', 'OWNER Swipe pid=31'),
                        panel.replace('XInput /usr/bin/Xorg pid=25', 'XInput /usr/bin/Xorg pid=23')
                        .replace('OWNER XInput pid=25', 'OWNER XInput pid=23'),
                        panel.replace('renderer=29', 'renderer=28'), panel.replace('hub=31', 'hub=30'), panel+'WM start=bad\n',
                        panel.replace('WM start=30 renderer=29 hub=31\n', ''), panel.replace('uid=1000', 'uid=0')):
            with self.assertRaises(ValueError):
                compositor.check_runtime(invalid, False)
        for key in ('mtev.so', 'dummy_drv.so', 'librecord.so', 'libextmod.so', 'libfb.so', 'X pid=25',
                    'release=10905000', 'xi=1', 'PANEL_INPUT setup=1', 'libnokiaswipeextension.so', 'errors=0', 'renderer=29',
                    'WM observer=1', 'live_pixmap=1', 'window_damage=1', 'shared_swap=1',
                    'texture_image=1', 'pid=30 uid=1000', 'backed_window=1',
                    'emulation=0', 'linear=1', 'concurrent_scanout=1', 'bar_width=854',
                    'transfer=24', 'transfer=32'):
            with self.assertRaises(ValueError):
                compositor.check_runtime(report.replace(key, 'wrong'), True)
        for extra in ('EGL concurrent_scanout=1', 'XORG concurrent_scanout=1', 'EGL invalid=201',
                      'EGL swipe_core=1', 'EXIT server=1', 'PANEL_INPUT setup=1', 'EGL shadow_rows=22', 'GLES error=1282 swap=96', 'EGL surface=480x854 depth=32',
                      'EGL transfer=24', 'EGL transfer=16', 'EGL window_damage=1', 'EGL shared_swap=1', 'EGL backed_window=1',
                      'GLES swaps=100 draws=103 uploads=30 programs=6 errors=0',
                      'GLES swaps=200 draws=92 uploads=30 programs=6 errors=0',
                      'GLES swaps=200 draws=120 uploads=30 programs=6 errors=1',
                      'EXIT gles-worker=1', 'EXIT app-gles-hub=0', 'APPGLES reject peer errno=1',
                      'APPGLES listen errno=98', 'APPGLES render fd missing errno=2',
                      'EGL disconnected=64', 'COMPOSITE frame=1',
                      'WM observer=1 composite=0.4'):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                compositor.check_runtime(logged(report+extra+'\n'), True)

    def test_motion_review_labels_every_captured_frame(self):
        self.assertEqual(set(motion_report.CAPTIONS), set(motion.SHOTS))
        for zh, en in motion_report.CAPTIONS.values():
            self.assertRegex(zh, r'[\u4e00-\u9fff]')
            self.assertRegex(en, r'[a-zA-Z]')
            self.assertNotIn('_', en)
        self.assertEqual(len(set(motion_report.CAPTIONS.values())), len(motion.SHOTS))

    def test_motion_review_uses_only_verified_images_and_metrics(self):
        with patch.object(motion, 'swipe_style', return_value=(0.8, 0.3, bytes(22))), \
                patch.object(motion, 'button_rgba', return_value=bytes(48*48*4)):
            capture = motion.Capture(b'test', b'icon', (bytes(65536), bytes(12)))
        with patch.object(verify, '_panel', return_value={}) as panel:
            verify.check_panel({}, None, motion=capture)
            self.assertIs(panel.call_args.kwargs['motion'], capture)
        capture.pngs = dict.fromkeys(motion.SHOTS, b'pixel')
        capture.paths = {'opening_calc': [(0, 480000, False), (33000, 273000, True)]}
        capture.drag = [(125000, 54000), (142000, 61000)]
        capture.flips = dict.fromkeys(('clock', 'contacts'), [(0, 480000, 23345), (16000, 364944, None)])
        capture.edges = [[(65554, 77555, 996)] for _ in motion.EDGE_STROKES]
        timing = dict(motion=dict(home=dict(submissions_per_second=59.5, p95_ms=18),
                                  lock=dict(p95_ms=21)),
                      queue=dict(home=dict(p95_ms=24), lock=dict(p95_ms=19)),
                      scanout=dict(flips=700, synchronised=True))
        result = dict(paired_return=dict(slots_unchanged=True), private='never export',
                      hardware=dict(presentation=timing), retail_ui=dict(
                          fades={k: dict(duration_us=249382, intermediates=15) for k in ('calc', 'clock')},
                          pinch={k: dict(input_ms=625, capture_ms=272, pages=12) for k in ('inward', 'outward')},
                          entrances={'opening_calc': dict(dx=273)}, pan_trace=dict(frames=185),
                          edges=[dict(checked=1, pages=35, direct=0) for _ in motion.EDGE_STROKES],
                          menu_px=[65, 120, 168, 182, 70], pan_px=[-121, 120]))
        with tempfile.TemporaryDirectory() as root:
            out = Path(root)/'review'
            motion_report.export(out, capture, result)
            page = (out/'index.html').read_text()
            self.assertIn("default-src 'none'", page)
            self.assertIn('再次唤起计算器', page)
            self.assertIn('Restore from card', page)
            self.assertIn('[33000,273000,true]', page)
            self.assertIn('[125000,54000]', page)
            self.assertIn('"ages":{"lock":19,"home":24}', page)
            self.assertIn('[0,480000,23345],[16000,364944,null]', page)
            self.assertIn('[65554,77555,996]', page)
            self.assertIn('"edgePages":210', page)
            self.assertIn('"duration_us":249382', page)
            self.assertEqual(page.count('cGl4ZWw='), len(motion.SHOTS))
            self.assertNotIn('never export', page)
            self.assertNotIn('@@data@@', page)
            with self.assertRaises(FileExistsError):
                motion_report.export(out, capture, result)
            with patch.dict(capture.flips, clock=[]), self.assertRaises(ValueError):
                motion_report.export(out, capture, result)
            with patch.dict(result['retail_ui'], pinch={}), self.assertRaises(ValueError):
                motion_report.export(out, capture, result)
            with patch.object(capture, 'edges', capture.edges[:-1]), self.assertRaises(ValueError):
                motion_report.export(out, capture, result)
            for key in ('slots_unchanged', 'synchronised', 'image'):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    if key == 'image':
                        capture.pngs.pop('zero')
                        motion_report.export(out, capture, result)
                    else:
                        source = result['paired_return'] if key == 'slots_unchanged' else timing['scanout']
                        with patch.dict(source, {key: False}):
                            motion_report.export(out, capture, result)

    def test_unlock_must_follow_the_first_drag(self):
        points = [f'WM drag={i} us={i*16000} milli={i*7000}' for i in range(8, 57)]
        capture = SimpleNamespace()
        drag = motion.unlock_drag('\n'.join(points), capture)
        self.assertEqual(capture.drag[0], (128000, 56000))
        self.assertEqual(drag, dict(first_us=128000, first_px=56, last_px=392, swaps=49))
        for bad in ([], points[8:], points[:-5], points[:24]+points[25:],
                    points[:30]+points[29:], ['WM drag=8 us=128000 milli=-56000']+points[1:],
                    points[:24]+['WM drag=32 us=512000 milli=177000']+points[25:]):
            with self.assertRaises(ValueError):
                motion.unlock_drag('\n'.join(bad))

    def test_first_page_of_every_edge_drag_belongs_to_the_application(self):
        windows = {'calc': '3a', 'clock': '3b', 'contacts': '3c'}
        frames = dict.fromkeys(('zero', 'resumed_calc', 'contacts', 'from_card'), self.detail)
        tag = motion.grid_tag(self.detail)
        lines = []
        for index, (app, dx, dy) in enumerate(motion.EDGE_STROKES):
            start = 100*(index+1)
            target = f'{app} id={windows[app]}'
            lines.append(f'WM edge={target} dx={dx} dy={dy} start={start} probes=500 tag={tag}')
            for n in range(7):
                t = 73000+n*18000
                lines.append(f'WM paint={start+n} us={t} tag={500+n}')
                lines.append(f'WM page={start+n+1} read={t+1000} us={t+16000} tag={500+n} cover=999 ok=1')
            lines.append(f'WM edge_end={start+38} pages=38 checked=7 redirect=1 release=1')
            if dy <= 0:
                lines.append(f'WM leave={target} mapped=1')
        report = '\n'.join(lines)
        result = motion.edge_traces(report, windows, frames)
        self.assertEqual([item['pages'] for item in result], [38]*6)
        self.assertEqual([item['first_us'] for item in result], [89000]*6)
        with self.assertRaisesRegex(ValueError, r'late calc .*page 1, flip 101 .*50001 us'):
            motion.edge_traces(report.replace('us=89000', 'us=124001', 1), windows, frames)
        with self.assertRaisesRegex(ValueError, r'disappeared .*page 1, flip 101 .*879 per mille'):
            motion.edge_traces(report.replace('cover=999', 'cover=879', 1), windows, frames)
        # Clock may tick in direct mode before redirection. Verify the
        # first page against the mapped app, then the first composed page
        # against the actual first swap without consuming it twice.
        direct = report.replace('WM paint=400 ', 'WM direct=31000 id=3b tag=500 exact=1\n'
                                'WM page=401 read=31000 us=45000 tag=500 cover=990 ok=1\nWM paint=400 ')
        direct = re.sub(r'WM page=40([1-7]) read=([^ ]+) us=(?!45000)',
                        lambda m: f'WM page={401+int(m[1])} read={m[2]} us=', direct)
        direct = direct.replace('edge_end=438 pages=38 checked=7', 'edge_end=438 pages=38 checked=8')
        self.assertEqual(motion.edge_traces(direct, windows, frames)[3]['direct'], 1)
        for before, after in (('exact=1', 'exact=0'), ('id=3b tag=500', 'id=3c tag=500'),
                              ('direct=31000', 'direct=32000'), ('tag=500 exact', 'tag=503 exact'),
                              ('paint=400 us=73000 tag=500', 'paint=400 us=73000 tag=504'),
                              ('paint=400 us=73000', 'paint=400 us=30000'),
                              ('page=401 read=31000 us=45000 tag=500', 'page=401 read=31000 us=45000 tag=0')):
            with self.assertRaises(ValueError):
                motion.edge_traces(direct.replace(before, after), windows, frames)
        # A single exposed Home frame was enough for a visible flash. Even
        # a matching GLES swap cannot legitimise the wrong window contents.
        for old, new in (('tag=500 cover=', 'tag=33 cover='), ('cover=999', 'cover=879'),
                         ('ok=1', 'ok=0'), ('page=101', 'page=102'), ('us=89000', 'us=70000'),
                         ('paint=101', 'paint=103'), ('id=3b', 'id=3c'), ('dy=178', 'dy=0'),
                         ('start=100', 'start=99'), ('checked=7', 'checked=6'),
                         ('redirect=1', 'redirect=0'), ('release=1', 'release=0'),
                         (f'start=300 probes=500 tag={tag}', 'start=300 probes=500 tag=1'),
                         ('probes=500', 'probes=0'), ('probes=500', 'probes=676'),
                         ('dy=178 start=200 probes=500', 'dy=178 start=200 probes=892'),
                         ('pages=38', 'pages=37'),
                         ('edge_end=138', 'edge_end=139'), ('tag=501 cover=', 'tag=500 cover=')):
            with self.subTest(old=old), self.assertRaises(ValueError):
                motion.edge_traces(report.replace(old, new, 1), windows, frames)
        for bad in ('', report + '\n' + report, lines[0], '\n'.join(lines[:-1]),
                    report.replace(lines[2], ''), report.replace(lines[1], ''),
                    report.replace('WM edge=calc id=3a dx=385', 'WM leave=calc id=3a mapped=1')):
            with self.assertRaises(ValueError):
                motion.edge_traces(bad, windows, frames)

    def test_page_flip_and_cadence_are_required(self):
        pan = dict(frames=183, span_us=3082000, submissions_per_second=59,
                   p95_ms=18, over_25ms=2)
        lock = dict(frames=49, span_us=823000, p95_ms=20, over_25ms=1)
        queues = dict(home=dict(live=183, p95_ms=24, block_us=12227),
                      lock=dict(live=49, p95_ms=17, block_us=2144))
        timing = dict(scanout=dict(synchronised=True, flips=820), checks=44,
                      motion=dict(home=pan, lock=lock), queue=queues)
        sample = 'WM pan frames=183 positions=121 left=-290 right=0 jump=18 splits=0 pages=183\n'
        replay = dict(frames=len(motion.SHOTS), pan_trace=motion.pan_trace(sample),
                      edges=[dict(last_flip=550), dict(last_flip=665, pages=36)],
                      pinch=dict(inward=dict(last_flip=576, pages=12), outward=dict(last_flip=594, pages=13)),
                      continuous={'contacts': dict(last_flip=510)})
        for name, flip in (('inward', 559), ('inward', 582), ('outward', 631)):
            with patch.dict(replay['pinch'][name], last_flip=flip), self.assertRaisesRegex(ValueError, 'switcher'):
                motion.check_timing(timing, replay)
        jitter = dict(frames=47, p95_ms=29, over_25ms=3)
        with self.assertRaisesRegex(ValueError, '47 frames, P95 29 ms, 3 intervals over 25 ms'):
            motion.check_timing(timing | dict(motion=dict(home=pan, lock=lock | jitter)), replay)
        for bad in ('', sample*2, sample.replace('splits=0', 'splits=1'),
                    sample.replace('positions=121', 'positions=1'), sample.replace('pages=183', 'pages=182'),
                    sample.replace('jump=18', 'jump=110'), sample.replace('-290', '-65')):
            with self.assertRaises(ValueError):
                motion.pan_trace(bad)
        motion.check_timing(timing, replay)
        # Perfectly regular flips can still be two or three frames behind.
        for name in queues:
            for change in (dict(live=0), dict(p95_ms=49), dict(block_us=200000)):
                with self.subTest(name=name, change=change), self.assertRaisesRegex(ValueError, 'backlog'):
                    motion.check_timing(timing | dict(queue=queues | {name: queues[name] | change}), replay)
        for change in (dict(frames=27), dict(p95_ms=66), dict(over_25ms=3)):
            with self.assertRaisesRegex(ValueError, 'lock drag'):
                motion.check_timing(timing | dict(motion=dict(home=pan, lock=lock | change)), replay)
        for overrides in (dict(scanout=dict(synchronised=False)), dict(checks=len(motion.SHOTS)-1),
                          dict(scanout=dict(synchronised=True, flips=509)),
                          dict(scanout=dict(synchronised=True, flips=664)),
                          dict(motion=dict(lock=lock, home=pan | dict(frames=182))),
                          dict(motion=dict(lock=lock, home=pan | dict(p95_ms=27))),
                          dict(motion=dict(lock=lock, home=pan | dict(submissions_per_second=31)))):
            with self.assertRaises(ValueError):
                motion.check_timing(timing | overrides, replay)
