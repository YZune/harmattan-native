"""Private, synthetic MyDocs tests. Never opens a block device."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PORT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PORT))
import image
import layout
import resident


class MyDocs(unittest.TestCase):
    def test_first_install_reopen_and_invalid_existing_directories(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder)/'test'
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', PORT/'tests/mydocs.c',
                            '-o', exe], check=True)
            subprocess.run([exe], cwd=folder, check=True, timeout=5)

    def test_boot_tag(self):
        self.assertEqual(image.mydocs_tag(b'ordinary'), b'')
        tag = b'MYDOCS-A/HT60123456789\0'
        self.assertEqual(image.mydocs_tag(tag), b'HT60123456789')
        for malformed in (tag+tag, tag[:-1], tag.lower().replace(b'mydocs', b'MYDOCS').replace(b'-a/', b'-A/')):
            with self.assertRaisesRegex(ValueError, 'MyDocs'):
                image.mydocs_tag(malformed)

    def test_read_only_receipt(self):
        pin = 'a'*64
        row = 'MYDOCS ro=1 cp=68 sb=0 encrypted=0 exists=0 free_mib=5000 pin='+pin
        entry = layout.userdata_check(row, True)
        partitions = dict(userdata=dict(type='f2fs', bytes=118112366592))
        for exists in (True, False):
            policy = resident.storage_policy(dict(partitions=partitions, userdata_check=entry | dict(exists=exists)))
            self.assertEqual(policy, dict(pin=pin, create=not exists))
        for change in (dict(checkpoint=0), dict(checkpoint=0x54), dict(checkpoint=0x46),
                       dict(superblock=4), dict(encrypted=True), dict(pin='x'*64), dict(free_mib=24)):
            with self.assertRaises(ValueError):
                resident.storage_policy(dict(partitions=partitions, userdata_check=entry | change))
        for wrong in (dict(bytes=4096), dict(type='ext')):
            with self.assertRaises(ValueError):
                resident.storage_policy(dict(partitions=dict(userdata=partitions['userdata'] | wrong),
                                             userdata_check=entry))
        self.assertIsNone(layout.userdata_check('', False))
        for data, enabled in ((row, False), ('', True), (row+'\n'+row, True), (row+'x', True),
                              ('MYDOCS failed=3 errno=5', True), (row.replace('ro=1', 'ro=0'), True)):
            with self.assertRaises(ValueError):
                layout.userdata_check(data, enabled)
