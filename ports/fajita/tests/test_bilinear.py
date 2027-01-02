"""Exercise the Rust scaler, readback transport and separate host interpolation."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import bilinear
import build
import linux739
import receiver
import retail_ui
import toolchain


class Bilinear(unittest.TestCase):
    def test_full_size_serial_transfer(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = Path(temp)/'transfer'
            for extra in ([], ['-DPOWER_CHECK=1']):
                subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2',
                                '-DWITH_BILINEAR=1', *extra, SRC/'tests/capture_stream.c', '-o', exe], check=True)
                subprocess.run([exe], check=True)

    def test_filtered_readback(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            exe = root/'capture'
            scanout = toolchain.rust_library(root, 'scanout', target=None)
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2',
                            '-DWITH_BILINEAR=1', SRC/'tests/capture.c', scanout, '-lz', '-o', exe], check=True)
            limits = subprocess.check_output([exe], cwd=root, text=True).split()
            self.assertEqual(int(limits[1]), receiver.BILINEAR_BYTES_LIMIT)
            data = (root/'screen0').read_bytes()
            rid = 'HT6BEAF100010'
            reader = receiver.Capture(rid, root, bilinear=True)
            reader.add(f'---PNG {rid} 0 {len(data)}---\n'.encode())
            for offset in range(0, len(data), 1024):
                reader.add(data[offset:offset+1024])
            with self.assertRaises(ValueError):
                receiver.decode(data)
            source = bilinear.checked_source((root/'frame-00.png').read_bytes())
            self.assertEqual(source[:6], bytes([0, 0, 0, 71, 255, 37]))
            with self.assertRaisesRegex(ValueError, 'panel mismatch'):
                bilinear.checked_source((root/'screen1').read_bytes())
            corrupt = bytearray(data)
            corrupt[-18] ^= 1
            with self.assertRaisesRegex(ValueError, 'CRC'):
                receiver.decode(bytes(corrupt), bilinear=True)

    def test_desktop_default_and_comparison(self):
        for options in (dict(), dict(performance=True), dict(companion=True),
                        dict(resident=True), dict(wcn_739='station'), dict(power_check=True)):
            args = SimpleNamespace(mcompositor=Path('mesa'), **options)
            self.assertTrue(build.use_bilinear(args))
            args.bilinear = False
            self.assertFalse(build.use_bilinear(args))
        for options in (dict(mcompositor=None), dict(mcompositor=True, retina=True),
                        dict(mcompositor=True, probe='density')):
            args = SimpleNamespace(**options)
            self.assertFalse(build.use_bilinear(args))
            args.bilinear = True
            with self.assertRaisesRegex(ValueError, 'bilinear'):
                build.use_bilinear(args)

    def test_unsupported_variants(self):
        base = dict(bilinear=True, mode='ui-check', probe='raster', chinese=True,
                    kernel_release=linux739.RELEASE, hardware=dict(desktop=True, retail_ui=True, wifi=False))
        for change in (dict(bilinear=1), dict(bilinear=False), dict(retina=True),
                       dict(probe='density'), dict(kernel_release=linux739.LEGACY_RELEASE), dict(hardware={})):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'bilinear'):
                retail_ui.mode(base | change)

    def test_fixed_point_scaler_centres(self):
        # Both shader specializations, before clamping or discarding bits.
        for n, span in ((480, 1080), (854, 1922)):
            step = (((114*span - n*256) << 21) + span//2)//span
            for p in range(span):
                odd = 2*p + 1
                product = odd*step + (1 << 21)
                self.assertLess(product, 2**32)
                self.assertEqual(57*odd - (product >> 22), (odd*n*128 + span//2)//span)

    def test_damage_footprint(self):
        for y in range(1922):
            centre = (2*y+1)*854//3844
            for offset in (-2, 2):
                tap = bilinear.axis(y, 854, 1922)[0] + (offset > 0)
                if 0 <= tap < 854 and tap != centre:
                    self.assertEqual((2*(y+offset)+1)*854//3844, tap)
