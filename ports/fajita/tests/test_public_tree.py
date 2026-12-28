"""The public-tree batch reader must check the index, including binary content."""
import hashlib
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
        self.assertFalse(tree.allowed('adapters/graphics/gles/lib.a'))
        self.assertTrue(tree.allowed('adapters/graphics/egl/display.rs'))
        self.assertFalse(tree.allowed('adapters/graphics/egl/lib.a'))
        self.assertTrue(tree.allowed('adapters/input/contacts.rs'))
        self.assertTrue(tree.allowed('adapters/graphics/gbm_surface.h'))
        self.assertTrue(tree.allowed('adapters/graphics/gles-worker.c'))
        self.assertFalse(tree.allowed('adapters/graphics/other.h'))
        self.assertFalse(tree.allowed('adapters/graphics/gles-worker.o'))
        self.assertFalse(tree.allowed('ports/fajita/gles/display.rs'))
        self.assertTrue(tree.allowed('core/pr13/retail.py'))
        self.assertTrue(tree.allowed('tools/host/newc.py'))
        for path in ('adapters/input/other.rs', 'adapters/input/contacts.o', 'core/pr13/other.py',
                     'tools/host/other.py', 'tools/host/inputs.json', 'core/pr13/retail-rootfs.ext4'):
            self.assertFalse(tree.allowed(path), path)
        self.assertTrue(tree.allowed('ports/fajita/scanout/queue.rs'))
        self.assertFalse(tree.allowed('ports/fajita/scanout/lib.a'))
        blobs = {'NOTICE': b'', 'LICENSE': b'no newline',
                 'adapters/graphics/gles/lib.rs': b'// staged\n', 'ports/fajita/empty.c': b'',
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
        for title in ('LEGAL', 'STATUS', 'CONTRIBUTING', 'ROADMAP', 'SECURITY',
                      'CODE_OF_CONDUCT', 'CHANGELOG'):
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


class PublicSourceTests(unittest.TestCase):
    def setUp(self):
        self.files = dict.fromkeys(tree.LOCKS | {'LICENSE', 'NOTICE', 'README.md', 'README.zh-CN.md'}, b'')
        self.files['docs/mirrors.json'] = b'{}'

    def test_only_the_shared_mirror_list_belongs_in_the_tree(self):
        self.assertTrue(tree.allowed('docs/mirrors.json'))
        self.assertFalse(tree.allowed('downloads/mirrors.json'))
        self.assertFalse(tree.allowed('docs/local-mirrors.json'))
        del self.files['docs/mirrors.json']
        self.assertIn('required source missing: docs/mirrors.json', tree.check(self.files))

    def test_translated_shell_commands_keep_interpreter_and_build_flags(self):
        self.files['README.md'] = b'```sh\n# Build\npython3.12 -B build.py --offline\n```'
        chinese = '```sh\n# 构建\npython3.12 -B build.py --offline\n```'.encode()
        self.files['README.zh-CN.md'] = chinese
        self.assertEqual(tree.check(self.files), [])
        for broken in (chinese.replace(b' --offline', b''), chinese.replace(b'.12', b''), b''):
            self.files['README.zh-CN.md'] = broken
            self.assertIn('shell examples differ: README.md and README.zh-CN.md', tree.check(self.files))

    def test_only_named_github_files_and_shared_bilingual_forms(self):
        forms = {'.github/ISSUE_TEMPLATE/bug.yml', '.github/ISSUE_TEMPLATE/proposal.yml',
                 '.github/ISSUE_TEMPLATE/config.yml', '.github/PULL_REQUEST_TEMPLATE.md'}
        self.files.update(dict.fromkeys(forms, 'Report / 反馈'.encode()))
        self.files['.github/workflows/host.yml'] = b'name: Host'
        self.assertEqual(tree.check(self.files), [])
        for name in ('.github/workflows/other.yml', '.github/ISSUE_TEMPLATE/other.yml',
                     '.github/PULL_REQUEST_TEMPLATE.zh-CN.md', 'docs/local/report.md'):
            self.assertFalse(tree.allowed(name))
        for name in forms:
            with self.subTest(name=name):
                errors = tree.check(self.files | {name: b'Report'})
                self.assertIn('missing bilingual form text: ' + name, errors)
                errors = tree.check(self.files | {name: b'ghp_' + b'a' * 36})
                self.assertIn('possible personal path or credential: ' + name, errors)

    def test_pages_accepts_only_named_sources_and_requires_the_reviewed_photos(self):
        site = {'docs/index.html', 'docs/harmattan.css', 'docs/harmattan.js', 'docs/.nojekyll'}
        for name in site:
            self.assertTrue(tree.allowed(name))
        for other in ('docs/extra.html', 'docs/extra.js', 'docs/extra.css', 'docs/preview/.nojekyll',
                      'docs/index.png', 'docs/font.woff2', 'docs/photos/launcher.svg'):
            self.assertFalse(tree.allowed(other))
        self.files.update(dict.fromkeys(site, b''))
        missing = set(tree.PHOTOS) | {'docs/photos/README.md', 'docs/photos/README.zh-CN.md'}
        self.assertCountEqual(tree.check(self.files), ['required source missing: ' + p for p in missing])
        del self.files['docs/harmattan.js']
        self.assertIn('required source missing: docs/harmattan.js', tree.check(self.files))
        self.files['docs/harmattan.js'] = b'binary\x00data'
        self.assertIn('unexpected source path, size or binary data: docs/harmattan.js', tree.check(self.files))

    def test_camera_frames_require_the_reviewed_path_and_bytes(self):
        photo = 'docs/photos/launcher.jpg'
        self.assertTrue(tree.allowed(photo))
        for other in ('docs/photos/other.jpg', 'docs/photos/launcher.png', 'docs/photos/source.mp4',
                      'docs/launcher.jpg', 'ports/fajita/launcher.jpg', 'local/launcher.jpg'):
            self.assertFalse(tree.allowed(other))
        frame = b'\xff\xd8\x00synthetic\xff\xd9'
        with patch.object(tree, 'PHOTOS', {photo: hashlib.sha256(frame).hexdigest()}):
            self.files.update({photo: frame, 'docs/photos/README.md': b'![Home](launcher.jpg)',
                               'docs/photos/README.zh-CN.md': '![桌面](launcher.jpg)'.encode()})
            self.assertEqual(tree.check(self.files), [])
            for changed in (frame + b'x', frame[:-1], b'plain text'):
                self.assertIn('unreviewed photo: ' + photo, tree.check(self.files | {photo: changed}))
            del self.files['docs/photos/README.md']
            del self.files['docs/photos/README.zh-CN.md']
            self.assertIn('required source missing: docs/photos/README.md', tree.check(self.files))

    def test_export_rejects_unreviewed_photos(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(tree, 'ROOT', Path(folder)):
            photos = tree.ROOT / 'docs/photos'
            photos.mkdir(parents=True)
            (photos/'open-apps.jpg').write_bytes(b'changed')
            self.assertIn('unreviewed photo: docs/photos/open-apps.jpg', tree.check(dict(tree.selected(False))))
            (photos/'private.jpg').write_bytes(b'private')
            with self.assertRaisesRegex(ValueError, 'export entry'):
                dict(tree.selected(False))

    def test_local_and_translated_fragments_and_repeated_headings(self):
        self.files['README.md'] = (
            b'# First steps!\n[Start](#first-steps)\n[Translated](README.zh-CN.md#%E6%AD%A5%E9%AA%A4-1)\n'
            b'```md\n# Sample\n[Example](#not-a-real-link)\n```\n')
        self.files['README.zh-CN.md'] = '## 步骤\n## 步骤\n'.encode()
        self.assertEqual(tree.check(self.files), [])
        self.files['README.md'] += b'[Wrong](#sample)\n[Missing](README.zh-CN.md#missing)'
        errors = tree.check(self.files)
        self.assertEqual(len(errors), 2)
        self.assertTrue(all('broken section link' in e for e in errors))

    def test_unsafe_export_entries_are_rejected_before_reading(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(tree, 'ROOT', Path(folder)):
            readme = tree.ROOT / 'README.md'
            readme.write_bytes(b'public')
            self.assertEqual(dict(tree.selected(False)), {'README.md': b'public'})
            for name in ('artifacts', 'local', 'extracted', 'downloads', '__pycache__',
                         '.harmattan-tmp', '.harmattan-work-example', '.harmattan-images',
                         '.harmattan-cache', '.HARMATTAN-WORK-EXAMPLE'):
                directory = tree.ROOT / name
                directory.mkdir()
                with self.assertRaisesRegex(ValueError, 'private'):
                    dict(tree.selected(False))
                directory.rmdir()
            with patch.object(Path, 'read_bytes', side_effect=AssertionError):
                readme.write_bytes(b'x' * (tree.MAX_BYTES + 1))
                with self.assertRaisesRegex(ValueError, 'export entry'):
                    dict(tree.selected(False))
                readme.unlink()
                readme.symlink_to('absent')
                with self.assertRaisesRegex(ValueError, 'link'):
                    dict(tree.selected(False))
