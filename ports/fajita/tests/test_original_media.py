"""Exercise the standalone Nokia media reader with small synthetic inputs."""
import hashlib
import io
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))

import original_media as media
import toolchain


def identity(data):
    return {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


def chunk(data):
    return struct.pack('<5I', 0xb8c3b410, 0, 0, len(data), len(data)) + data


class OriginalMedia(unittest.TestCase):
    def test_native_inputs_and_helpers_are_self_contained(self):
        lock = json.loads((SRC / 'inputs.json').read_bytes())
        self.assertEqual(lock['retail_rootfs'], media.MEDIA['retail_rootfs']['sha256'])
        self.assertEqual(media.ROOT, SRC.parents[1])
        for name in ('keyboard-notes-read.c', 'start-armel-libc.S'):
            helper = (toolchain.HELPERS / name).resolve(strict=True)
            self.assertTrue(helper.is_relative_to(media.ROOT))
        for name, item in [('firmware', media.MEDIA['firmware']['rootfs_payload']),
                           ('sdk', lock['context_sdk']['component'])]:
            self.assertGreater(item['offset'], 0)
            self.assertLessEqual(item['offset'] + item['bytes'], media.MEDIA[name]['bytes'])

    def test_slice_bounds_and_verification(self):
        src = io.BytesIO(b'012345')
        dst = io.BytesIO()
        for offset, length in [(-1, 1), (1, -1), (4, 3)]:
            with self.assertRaises(ValueError):
                media.copy_range(src, dst, offset, length)
        self.assertEqual(dst.getvalue(), b'')
        with tempfile.TemporaryDirectory() as temp:
            source, target = Path(temp) / 'source', Path(temp) / 'target'
            source.write_bytes(src.getvalue())
            region = identity(b'123') | {'offset': 1}
            media.extract_slice(source, target, region)
            self.assertEqual(target.read_bytes(), b'123')
            with self.assertRaises(FileExistsError):
                media.extract_slice(source, target, region)
            with self.assertRaises(ValueError):
                media.verify(target, identity(b'abc'))
            link = Path(temp) / 'broken'
            link.symlink_to('absent')
            with self.assertRaises(FileExistsError):
                media.extract_slice(source, link, region)
            self.assertFalse(link.exists())

    def test_bad_sparse_maps(self):
        for header in (bytes(8191), bytes(8192)):
            with self.assertRaises(ValueError):
                media.sparse_ranges(header)
        for entries in ((0, 4, 3, 2), (0, 4, 4, 5), (2, 0, 0, 0)):
            header = bytearray(0x2000)
            struct.pack_into('<4I', header, 0x40, *entries)
            with self.assertRaises(ValueError):
                media.sparse_ranges(header, maximum=4096)

    def test_raw_chunks_restore_holes_and_verify_result(self):
        header = bytearray(0x2000)
        struct.pack_into('<4I', header, 0x40, 1, 1, 3, 1)
        expected = bytes(512) + b'a'*512 + bytes(512) + b'b'*512
        body = chunk(header) + chunk(b'a'*512) + chunk(b'b'*512)
        with tempfile.TemporaryDirectory() as temp, patch('original_media.ctypes.CDLL') as library, \
                patch.dict(media.MEDIA, retail_rootfs=identity(expected)):
            folder = Path(temp)
            for index, data in enumerate((body, body[:-1], body + chunk(b'x') + chunk(b''),
                                           body + chunk(b'') + bytes(512),
                                           body.replace(b'a'*512, b'x'*512) + chunk(b''))):
                source = folder / 'payload'
                source.write_bytes(data)
                with self.subTest(index=index), self.assertRaises(ValueError):
                    media.decompress_rootfs(source, folder/f'out{index}', 'test')
            source.write_bytes(body + chunk(b''))
            media.decompress_rootfs(source, folder/'out', 'test')
            self.assertEqual((folder/'out').read_bytes(), expected)
            library.return_value.lzo1x_decompress_safe.assert_not_called()

    def test_restore_from_bounded_firmware_slice_with_split_header_and_ranges(self):
        header = bytearray(0x2000)
        struct.pack_into('<4I', header, 0x40, 0, 1, 3, 1)
        payload = chunk(header[:51]) + chunk(header[51:] + b'x'*700) + chunk(b'y'*324) + chunk(b'') + b'tail'
        expected = b'x'*512 + bytes(1024) + b'x'*188 + b'y'*324
        with tempfile.TemporaryDirectory() as tmp, patch('original_media.ctypes.CDLL'), \
                patch.dict(media.MEDIA, retail_rootfs=identity(expected)):
            src, dst = Path(tmp)/'media', Path(tmp)/'out'
            src.write_bytes(b'before' + payload + b'z'*4096)
            region = dict(identity(payload), offset=6)
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                media.decompress_rootfs(src, dst, 'unused', region=region | {'sha256': '0'*64})
            self.assertFalse(dst.exists())
            media.decompress_rootfs(src, dst, 'unused', region=region)
            self.assertEqual(dst.read_bytes(), expected)
            self.assertEqual(set(Path(tmp).iterdir()), {src, dst})
            short = dict(identity(payload[:-6]), offset=6)
            with self.assertRaises(ValueError):
                media.decompress_rootfs(src, Path(tmp)/'truncated', 'unused', region=short)


if __name__ == '__main__':
    unittest.main()
