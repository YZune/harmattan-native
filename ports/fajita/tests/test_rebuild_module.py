"""Checks for the private, single-source Kbuild path. No kernel or USB."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import rebuild_module as reb
from image import sha


class Rebuild(unittest.TestCase):
    def test_reviewed_bytes(self):
        body = b'/* source */'
        reb.approved(body, sha(body))
        for invalid in (b'', body+b'\0', b'x'*65537):
            with self.assertRaises(ValueError):
                reb.approved(invalid, sha(invalid))
        with self.assertRaises(ValueError):
            reb.approved(body+b' ', sha(body))

    def test_no_implicit_edit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for key, source, digest in (('panel', None, None), ('cpu', root, None),
                                        ('helper', None, sha(b'other'))):
                with self.assertRaises(ValueError):
                    reb.rebuild(root, key, root/'result', source, digest)
            self.assertFalse((root/'result').exists())
            reb.private(root)
            root.chmod(0o755)
            with self.assertRaises(ValueError):
                reb.private(root)

    def test_module_interface(self):
        def inspect(info, names='cleanup_module T 8 4\nfoo U 0 0\n'):
            with patch.object(reb.subprocess, 'check_output', side_effect=[info, names]):
                return reb.interface(Path('trial'), Path('tools'), {})
        normal = 'name=fajita_trial\nvermagic=6.16.7-sdm845 SMP\n'
        self.assertEqual(inspect(normal), inspect(normal, 'foo U 0 0\ncleanup_module T 16 8\n'))
        self.assertNotEqual(inspect(normal), inspect(normal, 'another U 0 0\n'))
        for s in (normal.replace('trial', 'other'), normal.replace('6.16', '6.19')):
            with self.assertRaises(ValueError):
                inspect(s)
