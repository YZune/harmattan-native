"""Host-only checks for the unmodified N9 package and 6T session plumbing."""
import io
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from image import Entry, Tree, sha
import terminal_app as app


class Terminal(unittest.TestCase):
    def setUp(self):
        self.cache = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.tree = Tree()
        self.tree.file('init', b'/dev/pts mode=0600')
        self.tree.file('bin/xbridge', b'meego-terminal')
        self.tree.file('etc/fonts/fonts.conf', app.FONT_RULE)
        self.tree.file('bin/busybox', b'busybox', 0o755)
        self.tree.link('bin/sh', '/bin/busybox')
        self.retail = Mock()
        self.retail.resolve.return_value = ('/bin/busybox', 12, 345)
        payload = io.BytesIO()
        pins = {}
        with tarfile.open(fileobj=payload, mode='w:gz') as archive:
            for name in app.PIN['files']:
                data = name.encode()
                item = tarfile.TarInfo('./'+name)
                item.size = len(data)
                archive.addfile(item, io.BytesIO(data))
                pins[name] = sha(data)
        self.ar = self.enterContext(patch.object(app.subprocess, 'check_output', return_value=payload.getvalue()))
        self.package = self.cache/app.PIN['package']
        self.package.write_bytes(b'archive')
        self.enterContext(patch.dict(app.PIN, files=pins, archive_sha256=sha(b'archive')))
        self.meta = dict(meego_terminal=sha(b'archive'), hardware=dict(desktop=True), sources={})
        for name in app.ORIGINALS:
            self.tree.file(name, name.encode())
            digest = sha(name.encode())
            self.meta['sources'][name] = dict(source='/'+name, sha256=digest)
        self.enterContext(patch.dict(app.ORIGINALS, {n: sha(n.encode()) for n in app.ORIGINALS}))

    def test_package_and_member_pins_are_independent(self):
        self.package.write_bytes(b'other version')
        with self.assertRaisesRegex(ValueError, 'package'):
            app.install(self.tree, self.retail, self.cache)
        self.ar.assert_not_called()
        self.package.write_bytes(b'archive')
        app.PIN['files'][app.BINARY] = sha(b'repacked')
        with self.assertRaisesRegex(ValueError, 'member'):
            app.install(self.tree, self.retail, self.cache)

    def test_payload_and_runtime_are_bound_to_desktop(self):
        app.install(self.tree, self.retail, self.cache)
        app.verify(self.tree, self.meta)
        for name in (*app.PIN['files'], *app.ORIGINALS, *app.COMMANDS,
                     'bin/sh', 'etc/fonts/fonts.conf', 'init', 'bin/xbridge'):
            entry = self.tree.rows[name]
            with self.subTest(file=name), patch.dict(self.tree.rows, {name: Entry(entry.mode, b'/bin/other')}), \
                    self.assertRaises(ValueError):
                app.verify(self.tree, self.meta)
        for change in [dict(meego_terminal=True), dict(hardware={}), dict(sources={})]:
            with self.assertRaises(ValueError):
                app.verify(self.tree, self.meta | change)
        with self.assertRaises(ValueError):
            app.verify(self.tree, {})

    def test_legacy_image_does_not_enable_probe(self):
        tree = Tree()
        tree.file('init', b'old')
        tree.file('bin/xbridge', b'old')
        app.verify(tree, {})
        with self.assertRaises(ValueError):
            app.verify(tree, dict(probe='terminal'))
        tree.file(app.BINARY, b'unannounced', 0o755)
        with self.assertRaises(ValueError):
            app.verify(tree, {})

    def test_launcher_preserves_every_other_pixel(self):
        for scroll, shaded, pin in [(0, False, 'TILE'), (64, False, 'SCROLLED'), (0, True, 'SHADED')]:
            page = bytearray(854*1440)
            offset = (776-scroll)*1440+240*3
            page[offset-1:offset+1] = b'xy'
            with patch.object(app, pin, sha(b'y'+bytes((78+scroll)*114*3-1))):
                masked = app.check_tile(page, scroll=scroll, shaded=shaded)
                self.assertEqual(masked, page[:offset]+b'\0'+page[offset+1:])
                page[offset] ^= 1
                with self.assertRaises(ValueError):
                    app.check_tile(page, scroll=scroll, shaded=shaded)

    def test_terminal_lifetime_and_process_ownership(self):
        rows = ['X pid=100 Home pid=101 bridge pid=102']
        for stage, pid, child, pts in [('terminal', 201, 202, 0), ('output', 201, 202, 0),
                                       ('resumed', 201, 202, 0), ('fresh_shell', 301, 302, 1)]:
            if stage == 'fresh_shell':
                rows.extend(['TERMINAL closed=201 shell=202 gone=1', 'WM terminal=closed pid=101'])
            rows.append(f'TERMINAL stage={stage} pid={pid} shell={child} pts={pts}')
            rows.append(f'WM terminal={stage} pid={pid}')
            if stage in ('terminal', 'fresh_shell'):
                prefix = 'Reopened' if stage == 'fresh_shell' else ''
                rows.extend(['[OK] PR1.3 Terminal owner rc=0', str(pid),
                             f'OWNER {prefix}Terminal pid={pid} uid=1000 gid=1000',
                             f'OWNER {prefix}Shell pid={child} uid=1000 gid=1000',
                             f'PROCESS {prefix}Shell /bin/busybox pid={child} QtGui=0 libc.so.6=1 emulation=0'])
        text = '\n'.join(rows)
        app.check_flow(text)
        for old, new in [('gone=1', 'gone=0'), ('301', '201'), ('uid=1000', 'uid=0'),
                         ('rc=0\n301', 'rc=0\n201'), ('resumed pid=201', 'resumed pid=301'),
                         ('pts=0', 'pts=2'), ('emulation=0', 'emulation=1')]:
            with self.subTest(old=old), self.assertRaises(ValueError):
                app.check_flow(text.replace(old, new, 1))

    def test_session_name_is_specific_to_retail_desktop(self):
        import build
        for retail, extended, enabled in [(True, True, True), (True, True, False),
                                           (True, False, True), (False, False, True)]:
            bus = build.session_bus(False, retail, extended=extended, terminal=enabled)
            self.assertEqual(app.BUS_NAME.encode() in bus, retail and extended and enabled)

    def test_reopen_requires_clean_prompt_and_resume_keeps_output(self):
        prompt, output = bytearray(854*1440), bytearray(854*1440)
        output[220*1440] = 1
        with patch.multiple(app, PROMPT=sha(prompt[36*1440:]), OUTPUT=sha(output[36*1440:])):
            for key in ('terminal', 'output', 'resumed', 'fresh_shell'):
                clean = key in ('terminal', 'fresh_shell')
                app.check_frame(key, prompt if clean else output)
                with self.assertRaises(ValueError):
                    app.check_frame(key, output if clean else prompt)
