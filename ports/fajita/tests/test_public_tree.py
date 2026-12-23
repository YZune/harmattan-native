"""The public-tree batch reader must check the index, including binary content."""
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[3]/'scripts/check-public-tree.py'
SPEC = importlib.util.spec_from_file_location('public_tree', SCRIPT)
tree = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tree)


class IndexTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.object(tree, 'ROOT', self.root))
        # A caller can run source checks with a temporary Git index.
        self.enterContext(patch.dict(os.environ, {k: v for k, v in os.environ.items()
                                                  if not k.startswith('GIT_')}, clear=True))
        self.git('init', '-q')

    def git(self, *args):
        subprocess.run(['git', *args], check=True, cwd=self.root)

    def add(self, name, data):
        file = self.root/name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
        self.git('add', '--', name)
        return file

    def test_staged_rust_source_and_exact_blob_boundaries(self):
        self.assertFalse(tree.allowed('ports/fajita/other/lib.rs'))
        self.assertFalse(tree.allowed('ports/fajita/gles/lib.a'))
        self.assertTrue(tree.allowed('ports/fajita/egl/display.rs'))
        self.assertFalse(tree.allowed('ports/fajita/egl/lib.a'))
        self.assertTrue(tree.allowed('ports/fajita/scanout/queue.rs'))
        self.assertFalse(tree.allowed('ports/fajita/scanout/lib.a'))
        blobs = {'NOTICE': b'', 'LICENSE': b'no newline',
                 'ports/fajita/gles/lib.rs': b'// staged\n', 'ports/fajita/empty.c': b'',
                 'ports/fajita/file with spaces.h': b'\x00\n\n'}
        for name, data in blobs.items():
            self.add(name, data).write_bytes(b'unstaged')
        files = dict(tree.selected(True))
        self.assertEqual(files, blobs)
        self.assertTrue(any('binary' in e for e in tree.check(files)))

    def test_reject_oversize_before_reading_the_blob(self):
        self.add('LICENSE', b'x' * (tree.MAX_BYTES + 1))
        with self.assertRaisesRegex(ValueError, 'size'):
            dict(tree.selected(True))

    def test_root_guides_require_pairs_and_exact_paths(self):
        for title in ('LEGAL', 'STATUS', 'CONTRIBUTING', 'ROADMAP', 'SECURITY'):
            for suffix in ('.md', '.zh-CN.md'):
                self.assertTrue(tree.allowed(title + suffix))
            self.assertFalse(tree.allowed(title + '.txt'))
            self.assertFalse(tree.allowed('local/' + title + '.md'))
            self.assertIn('missing translation: ' + title + '.zh-CN.md',
                          tree.check({title + '.md': b''}))
        self.assertFalse(tree.allowed('personal.md'))

    def test_reject_missing_id_wrong_stage_and_symlinks(self):
        for mode, stage, message in [('100644', '0', 'object'), ('100644', '1', 'stage'),
                                     ('120000', '0', 'mode')]:
            row = mode + ' ' + '0'*40 + ' ' + stage + '\tNOTICE\0'
            with self.subTest(mode=mode, stage=stage), self.assertRaisesRegex(ValueError, message):
                dict(tree.indexed_blobs(row.encode()))
