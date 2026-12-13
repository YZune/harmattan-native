"""No phone, disk or firmware is required for the slot audit tests."""
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
import layout


def disk(file, page, fault=0, n=128, reserve=True, slots=(1, 2), attributes=(63, 58)):
    size = 256 << 20
    last = size // page - 1
    blocks = (128 if reserve else n) * 128 // page
    entries = bytearray(n * 128)
    start, length = 128, (64 << 20) // page
    for i, attr in enumerate(attributes):
        off = start + (0 if fault == 9 else i) * length
        name = 'boot_' + ('a' if not i or fault == 10 else 'b' if fault != 11 else 'x')
        struct.pack_into('<16s16sQQQ72s', entries, 128 * slots[i], b'entry', bytes([i+1]),
                         off, off+length-1, attr << 48, name.encode('utf-16le'))
    file.truncate(size)
    for primary in (True, False):
        here, other, array = (1, last, 2) if primary else (last, 1, last-blocks)
        copy = entries[:]
        if not primary and fault in (6, 7):
            copy[130] ^= 1
        header = bytearray(struct.pack('<8sIIIIQQQQ16sQIII', b'EFI PART', 65536, 92, 0, 0,
            here, other, 4 if fault == 18 else 34, last-34, b'unit-test', 15 if fault == 5 else array, n, 128,
            zlib.crc32(entries if fault == 6 else copy)))
        struct.pack_into('<I', header, 16, zlib.crc32(header))
        if not primary and fault == 3:
            header[60] ^= 1
        file.seek(here * page)
        file.write(header)
        file.seek(array * page)
        file.write(copy)
    file.flush()


class BootGPT(unittest.TestCase):
    def test_offline_tables(self):
        with tempfile.TemporaryDirectory() as work:
            exe = Path(work)/'read'
            subprocess.run([os.getenv('CC', 'cc'), '-std=c11', '-Wall', '-Wextra', '-Werror',
                            SRC/'tests/boot_gpt.c', '-o', exe], check=True)
            with (Path(work)/'sample').open('wb') as f:
                for page in (512, 4096):
                    for fault in (0, 3, 5, 6, 7, 9, 10, 11, 18):
                        with self.subTest(page=page, fault=fault):
                            disk(f, page, fault)
                            subprocess.run([exe, f.name, str(page), str(fault)], check=True)
                    for reserve in (True, False):
                        disk(f, page, n=96, reserve=reserve)
                        subprocess.run([exe, f.name, str(page), '0'], check=True)

    def test_evidence(self):
        sample = ['slot=1 suffixes=1 aliases=0', 'gpt=0 page=4096 entries=128 a=63 b=58',
                  'boot_a format=0 page=4096', 'boot_b format=0 page=4096',
                  'vbmeta_a flags=3', 'vbmeta_b flags=3', 'dtbo_a zero_page=1', 'dtbo_b zero_page=1']
        sample += [f'pair={name}_a result=same' for name in layout.FIRMWARE]
        text = ''.join('BOOT_AUDIT '+row+'\n' for row in sample)
        report = layout.boot_audit(text, True)
        self.assertEqual(report['attributes'], {'a': 63, 'b': 58})
        self.assertEqual(report['slot'], 'a')
        self.assertEqual(report['firmware']['abl'], 'same')
        self.assertIs(layout.boot_audit(text.replace('gpt=0', 'gpt=7'), True)['gpt_error'], 7)
        for bad in (text*2, '', text.replace('a=63', 'a=256'), text.replace('xbl_a', 'abl_a'),
                    text.replace('page=4096', 'page=15'), text.replace('=same', '=invalid')):
            with self.assertRaises(ValueError):
                layout.boot_audit(bad, True)
        with self.assertRaises(ValueError):
            layout.boot_audit(text, False)
