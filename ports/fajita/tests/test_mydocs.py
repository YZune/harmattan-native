"""Private, synthetic MyDocs tests. Never opens a block device."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PORT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PORT))
import layout


class MyDocs(unittest.TestCase):
    def test_survey_checks_existing_directories_without_provisioning(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder)/'test'
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', PORT/'tests/mydocs.c',
                            '-o', exe], check=True)
            subprocess.run([exe], cwd=folder, check=True, timeout=5)

    def test_read_only_receipt(self):
        pin = 'a'*64
        row = 'MYDOCS ro=1 cp=68 sb=0 encrypted=0 exists=0 free_mib=5000 pin='+pin
        entry = layout.userdata_check(row, True)
        self.assertEqual((entry['pin'], entry['exists']), (pin, False))
        self.assertIsNone(layout.userdata_check('', False))
        for data, enabled in ((row, False), ('', True), (row+'\n'+row, True), (row+'x', True),
                              ('MYDOCS failed=3 errno=5', True), (row.replace('ro=1', 'ro=0'), True)):
            with self.assertRaises(ValueError):
                layout.userdata_check(data, enabled)
