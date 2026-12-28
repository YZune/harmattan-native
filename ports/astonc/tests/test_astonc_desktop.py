# SPDX-License-Identifier: GPL-2.0-only
"""No device, firmware, toolchain or image needed."""
from pathlib import Path
import sys
import unittest
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ram
import desktop_pack as pack
import desktop_report as report
from tools.host.checks import sha


class DesktopPackage(unittest.TestCase):
    def test_simulated_edge_never_shares_the_sensor(self):
        opts = dict(panel=True, fastboot=True, xorg=True, replay=True)
        enable, disable = ram.options(**opts)
        self.assertIn('INPUT_UINPUT', enable)
        self.assertIn('INPUT_TOUCHSCREEN', disable)
        self.assertIn('QCOM_GENI_SE', disable)
        with self.assertRaises(ValueError):
            ram.options(**opts, touch=True)
        for change in ({'home': False}, {'touch': True}, {'swipe': False}):
            with self.assertRaises(ValueError):
                ram.provenance(True, **opts, **(dict(home=True, swipe=True) | change))
        manifest = ram.provenance(True, **opts, home=True, swipe=True)
        self.assertNotIn('touch', manifest)
        self.assertNotIn('direct.rs', manifest['sources'])
        self.assertIn('edge.rs', manifest['sources'])
        self.assertEqual(manifest['edge_replay'], pack.REPLAY)

    def test_profile_requires_a_bounded_physical_session(self):
        demo = dict(retail=True, panel=True, fastboot=True, xorg=True, touch=True, home=True, swipe=True)
        self.assertEqual(ram.provenance(**demo)['desktop'], pack.PROFILE)
        for key in ('retail', 'panel', 'fastboot', 'xorg', 'touch', 'home'):
            with self.assertRaises(ValueError):
                ram.provenance(**(demo | {key: False}))
        for change in ({'refresh': True}, {'swipe': 1}):
            with self.assertRaises(ValueError):
                ram.provenance(**(demo | change))

    def test_fixed_files_only(self):
        files = {'usr/fonts/Nokia Pure.ttf': (b'font', 0o644), 'bin/test': (b'ELF', 0o755)}
        plan, body = pack.encode(files)
        self.assertEqual(pack.decode(plan, body), files)
        with self.assertRaises(ValueError):
            pack.check_inputs(files)
        for value in ('dev/zero', '/bin/x', 'etc/../usr', 'usr/x\ny', 'bin//a', 'etc/astonc.list'):
            with self.assertRaises(ValueError):
                pack.decode(plan.replace(b'bin/test', value.encode()), body)
        for empty in (body[:-1], body+b'x', body+b'\x00', b''):
            with self.assertRaises(ValueError):
                pack.decode(plan, empty)
        for bad in (plan.replace(b'755', b'6755'), plan.replace(b'644 4', b'644 5'),
                    plan.replace(b'755 3', b'755 03'), plan.replace(b' 7 ', b' 6 '),
                    plan.replace(b' 7 ', b' 134217729 '), plan[:-1]):
            with self.assertRaises(ValueError):
                pack.decode(bad, body)

    def test_authenticated_envelope_still_checks_expansion_and_table(self):
        for raw, encoded, size in ((b'a', zlib.compress(b'a')+b'junk', 1),
                                   (b'a', zlib.compress(b'a')[:-1], 1),
                                   (b'a', b'bad', 1), (b'a', zlib.compress(b'b'), 1),
                                   (b'a'*300, zlib.compress(b'a'*300), 1)):
            header = f'{len(encoded)} {size} {sha(encoded)} {sha(raw)}\n'
            with self.assertRaises(ValueError):
                pack.decode((header+'644 1 lib/a\n').encode(), encoded)

    def test_bound_request_and_rgb_rows(self):
        tag = 'a3'*8
        header = report.request(tag, b'x')
        link = report.Transfer(tag, b'x')
        row = f'ASTONC-RGB {tag} 0 '.encode()+b'ab'*1440
        for bad in (row, header+b'x', header.replace(tag.encode(), b'b4'*8),
                    header.replace(b' 1 ', b' 2 '), report.request(tag, b'y')):
            with self.assertRaises(ValueError):
                link.line(bad)
        self.assertTrue(link.line(header))
        self.assertFalse(link.line(header))
        self.assertFalse(link.line(row))
        self.assertEqual(link.rgb, b'\xab'*1440)
        for bad in (row, row[:-1], row.replace(b' 0 ', b' 2 '), header):
            with self.assertRaises(ValueError):
                link.line(bad)
        with self.assertRaises(ValueError):
            report.check_picture(link.rgb)
        with self.assertRaises(ValueError):
            report.check_picture(bytes(480*854*3))


class Observations(unittest.TestCase):
    def test_only_distinct_mapped_pages_with_a_real_release(self):
        ok = ('Z20.0.1 M58.57.60.68.56.50.55.51 F2209.17.14.11.895 '
              f'H{report.HOME}.{report.CALC}.{report.HOME}.{report.HOME} '
              'Q26.1.24.1.26 N3.35199.429423.7110953.5511424')
        self.assertEqual(report.fields(report.summary(ok)), ok.split())
        for code in ('45.1015', '45.1511', '49.1019'):
            failure = report.summary(ok.replace('Z20.0.', 'Z'+code+'.'))
            self.assertEqual((failure['stage'], failure['error']), tuple(map(int, code.split('.'))))
        for bad in (ok.replace('Z20', 'Z0'), ok.replace('Z20', 'Z49'), ok.replace('M58', 'M57'), ok.replace('M58', 'M0'),
                    ok.replace('Z20.0.1', 'Z20.0.2'),
                    ok.replace('17.14.11', '17.14.15'), ok.replace(report.CALC, report.HOME),
                    ok.replace(report.HOME, report.EMPTY, 1), ok.replace('N3', 'N1'),
                    ok.replace('.35199', '.429423'), ok.replace('.429423', '.480000'),
                    ok.replace('5511424', '7110954'), ok.replace('24.1.26', '24.0.26'),
                    ok.replace('24.1.26', '24.1.0'), ok.replace('Z20.0.1', 'Z20.0.0')):
            with self.assertRaises(ValueError, msg=bad):
                report.summary(bad)

    def test_failed_transfer_has_no_desktop(self):
        failure = ('Z1.12.0 M0.0.0.0.0.0.0.0 F0.0.0.0.0 H'+'.'.join([report.EMPTY]*4)
                   +' Q0.0.0.0.0 N0.0.0.0.0')
        self.assertEqual(report.summary(failure)['error'], 12)
        for bad in (failure.replace('M0', 'M10'), failure.replace('Z1.12', 'Z1.0'),
                    failure.replace('F0', 'F100'), failure.replace('Q0', 'Q999')):
            with self.assertRaises(ValueError):
                report.summary(bad)


class TimedCapture(unittest.TestCase):
    def test_time_only_distinct_intermediate_translations(self):
        import edge_report as edge
        from types import SimpleNamespace
        seq = [SimpleNamespace(dx=x, at_us=t*1000, moving=m) for x, t, m in (
            (0, 0, 0), (1, 12, 1), (1, 18, 1), (7, 28, 1), (9, 37, 0), (11, 60, 1), (480000, 98, 1))]
        self.assertEqual(edge.timing(seq), '7 active pages, 3 intermediate positions in 48.0 ms. '
                         'Median gap 24.0 ms, longest 32.0 ms.')
        with self.assertRaises(ValueError):
            edge.timing(seq[:3])

    def test_span_bounds_and_previous_page(self):
        import edge_report as edge
        from unittest.mock import patch
        with patch.object(edge, 'FRAME', 24):
            old = bytes(range(24))
            packed = bytes.fromhex('0100 01020304 0240 abbaccdd 0280 0100 aabbccdd')
            self.assertEqual(edge.decode(packed, old),
                             bytes.fromhex('01020304 abbaccdd abbaccdd 0c0d0e0f 10111213 aabbccdd'))
            with self.assertRaises(ValueError):
                edge.decode(packed, None)
            for bad in ('', '06', '0000', '0600', '0640 0a0b', '06c0', '0780', '0680 0100', '0580'):
                with self.assertRaises(ValueError):
                    edge.decode(bytes.fromhex(bad), old)

    def test_capture_is_bound_to_one_run_and_cannot_skip_a_page(self):
        import io
        import edge_report as edge
        from unittest.mock import patch
        tag = 'ab'*8
        pixel = bytes.fromhex('010203ff')
        frame = pixel*(854*480)
        value = edge.signature(frame)
        sample, total = edge.grid(frame)
        self.assertEqual(total, 37*36*6)
        prefix = f'ASTONC-PAGE {tag} '
        start = f'{prefix}0 6 6001 {value} 11 5200 0 {sample} {total} 0 0 500 20 300 50 100 192\n'
        second = f'{prefix}1 7 8031 {value} 12 7120 0 {sample} {total} 0 1 500 20 300 50 100 0\n'
        run = (0x4000 + 854*480//32).to_bytes(2, 'little') + pixel
        block = f'ASTONC-X {tag} 0 0 {(run*32).hex()}\n'
        self.assertEqual(list(edge.pages(io.BytesIO((start+block).encode()), tag))[0][1], frame)
        for bad in (block[0:-3]+'\n', block.replace('0 0 ', '0 1 '), block.replace(pixel.hex(), '11223344')):
            with self.assertRaises(ValueError):
                list(edge.pages(io.BytesIO((start+bad).encode()), tag))
        with patch.object(edge, 'read_page', return_value=frame):
            ok = list(edge.pages(io.BytesIO((start+second).encode()), tag))
            self.assertEqual([p.number for p, _ in ok], [6, 7])
            self.assertIs(ok[0][1], ok[1][1])
            for bad in (second.replace('1 7 8031', '1 8 8031'), second.replace('8031', '6001'),
                        second.replace('12 7120', '11 7120'), second.replace(value, '0'*16),
                        second.replace(str(total), '0'), second.replace('1 7 8031', '3 7 8031'),
                        second.replace(tag, '01'*8), second.replace('0 1 500', '1 2 500'),
                        second.replace('100 0', '100 6')):
                with self.assertRaises(ValueError):
                    list(edge.pages(io.BytesIO((start+bad).encode()), tag))
        with self.assertRaises(ValueError):
            list(edge.pages(io.BytesIO(start.encode()), tag))
        with self.assertRaises(ValueError):
            list(edge.pages(io.BytesIO(second.encode()), tag))
