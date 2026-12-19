import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build
import desktop
import launcher
import maps
import maps_globe as globe
import probes
from image import sha
import retail_ui


class MapsTests(unittest.TestCase):
    def test_maps_page_pin_and_flow(self):
        self.assertEqual(set(maps.PAGES), set(maps.MAPS_SHOTS))
        page = bytes(480*854*3)
        when = 1797582705
        with self.assertRaises(ValueError):
            maps.check_frame('maps', page, when)
        with self.assertRaises(ValueError):
            maps.check_frame('maps', page, None)
        text = ('[OK] PR1.3 maps sso rc=0\n'
                'PROCESS Maps /usr/bin/maps pid=41 QtGui=1 libQtDeclarative.so.4=1 emulation=0\n'
                'OWNER Maps pid=41 uid=1000 gid=1000\n'
                'WM maps=maps pid=41\n')
        self.assertEqual(maps.check_flow(text), dict(maps=41))
        for old, new in (
                ('[OK] PR1.3 maps sso rc=0\n', ''),
                ('[OK] PR1.3 maps sso rc=0\n', '[OK] PR1.3 maps sso rc=0\n[OK] PR1.3 maps sso rc=0\n'),
                ('OWNER Maps pid=41', 'OWNER Maps pid=42'),
                ('OWNER Maps pid=41 uid=1000 gid=1000\n', ''),
                ('PROCESS Maps /usr/bin/maps pid=41', 'PROCESS Maps /usr/bin/applauncherd.bin pid=41'),
                ('PROCESS Maps /usr/bin/maps pid=41', 'PROCESS Maps /usr/bin/maps pid=42'),
                ('WM maps=maps pid=41', 'WM maps=other pid=41'),
                ('WM maps=maps pid=41', 'WM maps=maps pid=52')):
            with self.subTest(change=old), self.assertRaises(ValueError):
                maps.check_flow(text.replace(old, new, 1))

    def test_clean_desktop_account_and_locked_flow(self):
        page = bytes(480*854*3)
        with self.assertRaises(ValueError):
            maps.check_account(page)
        with self.assertRaises(ValueError):
            maps.check_locked(page, 1797582869)
        text = ('OWNER Maps pid=41 uid=1000 gid=1000\n'
                'PROCESS Maps /usr/bin/maps pid=41 QtGui=1 libQtDeclarative.so.4=1 emulation=0\n'
                'WM maps=maps_account pid=41\nWM maps=maps_cancelled pid=41\n'
                'WM maps=maps_resume pid=41\nWM maps=maps_relaunch pid=41\n'
                'X_WINDOW 400032 maps/Maps xy=0,0 wh=854x480 depth=24 override=0 class=1\n'
                'X_WINDOW 1400011 oviplugin/Oviplugin xy=0,0 wh=854x480 depth=24 override=0 class=1\n')
        self.assertEqual(maps.check_clean_flow(text), dict(maps=41, account=True))
        for old, new in (('OWNER Maps pid=41 uid=1000 gid=1000\n', ''),
                         ('PROCESS Maps /usr/bin/maps pid=41',
                          'PROCESS Maps /usr/bin/applauncherd.bin pid=41'),
                         ('WM maps=maps_resume pid=41', 'WM maps=maps_resume pid=42'),
                         ('WM maps=maps_relaunch pid=41\n', ''),
                         ('X_WINDOW 1400011 oviplugin/Oviplugin', 'X_WINDOW 1400011 other/Other'),
                         ('X_WINDOW 400032 maps/Maps', 'X_WINDOW 400032 other/Other')):
            with self.subTest(change=old), self.assertRaises(ValueError):
                maps.check_clean_flow(text.replace(old, new, 1))
        self.assertEqual(probes.CASES['maps_clean'][3],
                         ('usr/bin/maps', 'usr/lib/AccountSetup/bin/oviplugin', 'usr/bin/maps', 'usr/bin/maps'))

    @staticmethod
    def _synthetic(when, factor):
        x0, y0, x1, y1 = maps.MAPS_GLOBE
        width, height = x1 - x0, y1 - y0
        mask = globe.reference_mask()
        rgb = bytearray(480 * 854 * 3)
        for y in range(36, 854):
            for x in range(480):
                if x0 <= x < x1 and y0 <= y < y1:
                    continue
                offset = (y * 480 + x) * 3
                rgb[offset:offset + 3] = bytes((x & 255, y & 255, (x ^ y) & 255))
        sun = globe.sun_at(when)
        for yy in range(height):
            for xx in range(width):
                if not mask[yy][xx]:
                    continue
                light = globe.lighting(xx, yy, sun) or globe.AMBIENT
                index = (yy // globe.GRID) * globe.GRID_COLS + xx // globe.GRID
                baseline = globe.LUMA_REF[index] or 80
                luma = baseline * light * factor
                cell = ((yy // 2) * (width // 2) + xx // 2) * 2
                red, green = globe.CHROMA_REF[cell], globe.CHROMA_REF[cell + 1]
                blue = max(0, 63 - red - green)
                total = red + green + blue or 1
                scale = luma * 3 / total
                values = [min(255, max(0, round(scale * channel)))
                          for channel in (red, green, blue)]
                if max(values) <= 16:
                    values = [16, 16, 17]
                offset = ((y0 + yy) * 480 + x0 + xx) * 3
                rgb[offset:offset + 3] = bytes(values)
        masked = bytearray(rgb[36 * 1440:])
        for y in range(y0, y1):
            offset = (y - 36) * 1440 + x0 * 3
            masked[offset:offset + (x1 - x0) * 3] = bytes((x1 - x0) * 3)
        return bytes(rgb), sha(bytes(masked))

    def test_strict_maps_lighting_texture_and_locked_overlay(self):
        when = 1797582705
        locked_when = 1797582869
        day, day_page = self._synthetic(when, 1.0)
        locked, locked_page = self._synthetic(locked_when, 0.5)
        with patch.dict(maps.PAGES, {'maps': day_page}):
            maps.check_frame('maps', day, when)
        with patch.object(maps, 'LOCKED_PAGE', locked_page):
            maps.check_locked(locked, locked_when)
        # Dark and bright locked/unlocked brightness substitutions fail.
        dark, _ = self._synthetic(when, 0.5)
        with patch.dict(maps.PAGES, {'maps': day_page}), self.assertRaises(ValueError):
            maps.check_frame('maps', dark, when)
        bright, _ = self._synthetic(locked_when, 1.0)
        with patch.object(maps, 'LOCKED_PAGE', locked_page), self.assertRaises(ValueError):
            maps.check_locked(bright, locked_when)
        # A normal page replaced with a locked dark globe fails too.
        x0, y0, x1, y1 = maps.MAPS_GLOBE
        mask = globe.reference_mask()
        width, height = x1 - x0, y1 - y0
        def mutate(frame, function):
            result = bytearray(frame)
            for yy in range(height):
                for xx in range(width):
                    if not mask[yy][xx]:
                        continue
                    offset = ((y0 + yy) * 480 + x0 + xx) * 3
                    pixel = bytes(frame[offset:offset + 3])
                    result[offset:offset + 3] = function(xx, yy, pixel)
            return bytes(result)
        inverted = mutate(day, lambda xx, yy, p: bytes(255 - c for c in p))
        swapped = mutate(day, lambda xx, yy, p: bytes((p[1], p[0], p[2])))
        def displaced(xx, yy, p):
            sx = min(width - 1, xx + 1)
            if not mask[yy][sx]:
                return p
            offset = ((y0 + yy) * 480 + x0 + sx) * 3
            source = day[offset:offset + 3]
            return source if max(source) > 16 else p
        shifted = mutate(day, displaced)
        wrong = mutate(day, lambda xx, yy, p: bytes((p[2], p[0], p[1])))
        for label, bad in (('inverted', inverted), ('channel', swapped),
                           ('displaced', shifted), ('wrong_texture', wrong),
                           ('locked_brightness', dark)):
            with self.subTest(label=label), patch.dict(maps.PAGES, {'maps': day_page}), \
                    self.assertRaises(ValueError):
                maps.check_frame('maps', bad, when)
        # Surface time dependence is required: wrong UTC breaks the model.
        with patch.dict(maps.PAGES, {'maps': day_page}), self.assertRaises(ValueError):
            maps.check_frame('maps', day, when - 6 * 3600)

    def test_local_maps_lighting_regions_rejected(self):
        when = 1797582705
        locked_when = 1797582869
        day, day_page = self._synthetic(when, 1.0)
        locked, locked_page = self._synthetic(locked_when, 0.5)
        x0, y0, x1, y1 = maps.MAPS_GLOBE
        cx, cy = (x1 - x0) // 2, (y1 - y0) // 2
        mask = globe.reference_mask()
        def region(frame, size, scale):
            result = bytearray(frame)
            for yy in range(cy - size // 2, cy + size // 2):
                for xx in range(cx - size // 2, cx + size // 2):
                    if not mask[yy][xx]:
                        continue
                    offset = ((y0 + yy) * 480 + x0 + xx) * 3
                    for channel in range(3):
                        result[offset + channel] = max(
                            0, min(255, round(result[offset + channel] * scale)))
            return bytes(result)
        for size in (32, 48, 64):
            half = region(day, size, 0.5)
            with self.subTest(kind='half', size=size), \
                    patch.dict(maps.PAGES, {'maps': day_page}), \
                    self.assertRaisesRegex(ValueError, 'localized PR1.3 Maps globe lighting anomaly'):
                maps.check_frame('maps', half, when)
            bright = region(locked, size, 2.0)
            with self.subTest(kind='bright', size=size), \
                    patch.object(maps, 'LOCKED_PAGE', locked_page), \
                    self.assertRaisesRegex(ValueError, 'localized PR1.3 Maps globe lighting anomaly'):
                maps.check_locked(bright, locked_when)
        # Whole-page substitutions and the original failure modes stay rejected.
        with patch.dict(maps.PAGES, {'maps': day_page}), self.assertRaises(ValueError):
            maps.check_frame('maps', region(day, 290, 0.5), when)
        with patch.object(maps, 'LOCKED_PAGE', locked_page), self.assertRaises(ValueError):
            maps.check_locked(region(locked, 290, 2.0), locked_when)

    def test_saturated_globe_regions_and_brightness_evidence(self):
        x0, y0, x1, y1 = maps.MAPS_GLOBE
        mask = globe.reference_mask()
        height, width = y1 - y0, x1 - x0
        whens = (1797582705, 1797604305)
        for when in whens:
            day, day_page = self._synthetic(when, 1.0)
            locked, locked_page = self._synthetic(when, 0.5)
            with patch.dict(maps.PAGES, {'maps': day_page}):
                maps.check_frame('maps', day, when)
            with patch.object(maps, 'LOCKED_PAGE', locked_page):
                maps.check_locked(locked, when)
            def saturate(frame, cx, cy, size, mode='normalize'):
                result = bytearray(frame)
                half = size // 2
                for yy in range(max(0, cy - half), min(height, cy + half)):
                    for xx in range(max(0, cx - half), min(width, cx + half)):
                        if not mask[yy][xx]:
                            continue
                        offset = ((y0 + yy) * 480 + x0 + xx) * 3
                        pixel = list(frame[offset:offset + 3])
                        maximum = max(pixel)
                        if maximum <= 16:
                            continue
                        if mode == 'partial' and (xx + yy) % 2:
                            continue
                        if mode == 'high' and maximum < 90:
                            continue
                        if mode == 'brighten':
                            values = [min(255, round(channel * 1.8)) for channel in pixel]
                        else:
                            target = 250 if mode == 'soft' else 255
                            values = [min(255, round(channel * target / maximum))
                                      for channel in pixel]
                        result[offset:offset + 3] = bytes(values)
                return bytes(result)
            for cx, cy, size in ((145, 145, 32), (105, 95, 48), (185, 190, 64),
                                 (100, 145, 16)):
                for mode in (('normalize',) if size != 32 else
                             ('normalize', 'soft', 'partial', 'high', 'brighten')):
                    bad = saturate(day, cx, cy, size, mode)
                    with self.subTest(utc=when, locked=False, pos=(cx, cy), size=size,
                                      mode=mode), patch.dict(maps.PAGES, {'maps': day_page}):
                        if mode in ('normalize', 'soft', 'partial', 'high'):
                            with self.assertRaisesRegex(ValueError, 'saturated PR1.3 Maps globe'):
                                maps.check_frame('maps', bad, when)
                        else:
                            with self.assertRaises(ValueError):
                                maps.check_frame('maps', bad, when)
            for cx, cy, size in ((145, 145, 32), (105, 95, 48)):
                bad = saturate(locked, cx, cy, size)
                with self.subTest(utc=when, locked=True, pos=(cx, cy), size=size), \
                        patch.object(maps, 'LOCKED_PAGE', locked_page), \
                        self.assertRaisesRegex(ValueError, 'saturated PR1.3 Maps globe'):
                    maps.check_locked(bad, when)

    def test_maps_inputs_and_boosted_launch(self):
        for name in ('usr/bin/maps', 'usr/lib/nokia-maps/resource.db',
                     'usr/lib/nokia-maps/initial.cdt', 'usr/lib/nokia-maps/mwconfig',
                     'usr/lib/nokia-maps/NokiaMapsThai.ttf'):
            self.assertIn(name, maps.FILES)
        for name in ('usr/lib/qt4/imports/MapsPlugin/libMapsPlugin.so',
                     'usr/lib/qt4/imports/noasso/libqmlplugin-noa.so',
                     'usr/lib/syncshareplugin/imports/libqtsyncshareplugin.so',
                     'usr/share/maps/qml/MapsMain.qml'):
            self.assertIn(name, maps.ASSETS)
        self.assertEqual(desktop.APPS['maps'], 'com.nokia.maps')
        self.assertIn('usr/share/applications/maps.desktop', launcher.ENTRIES)
        self.assertIn('usr/share/dbus-1/services/com.nokia.maps.service', launcher.ENTRIES)
        self.assertIn('usr/lib/applauncherd/libebooster.so', launcher.RUNTIME)
        self.assertEqual(launcher.RUNTIME['usr/lib/applauncherd/libebooster.so'],
                         '2c3935dd88da328ea353b0b7a8176ae64bb5d34d877e29ef7997523b80b16fc6')
        self.assertEqual(launcher.APPS[-1], 'usr/bin/maps')
        self.assertEqual(probes.MAPS_ROLES, {'maps': 'maps'})
        self.assertEqual(probes.CASES['maps'][3], ('maps',))
        self.assertEqual(retail_ui.CLASSES['maps'], 'maps/Maps')
        policy = build.session_bus(True, True, extended=True)
        for name in ('com.nokia.maps', 'com.ovi.maps'):
            self.assertEqual(policy.count(f'own="{name}"'.encode()), 1)
        self.assertNotIn(b'own="*"', policy)


if __name__ == '__main__':
    unittest.main()
