"""Host-only tests. All downloads use an in-memory stand-in."""
import hashlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT/'scripts'))
import dependencies as dep


class Selection(unittest.TestCase):
    def setUp(self):
        checkout = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(dep.scratch, 'REGISTRY', checkout/'.harmattan-tmp'))

    def test_modes_use_the_live_lock_and_only_selected_hardware(self):
        def rows(mode):
            return {str(f.target): f for f in dep.plan(mode)}
        kernel = rows('kernel')
        self.assertTrue(all(k.startswith('kernel/') for k in kernel))
        offline, daily, resident = (rows(n) for n in ('offline', 'daily', 'resident'))
        self.assertLessEqual(kernel.keys(), offline.keys())
        package = 'meego-terminal_0.2.2+0m6_armel.deb'
        for profile in (offline, daily, resident, rows('wlancond')):
            terminal = profile['hw-cache/'+package]
            self.assertEqual(terminal.url, 'https://n9.mpw.sh/n9mirror/tools/'+package)
            self.assertEqual(terminal.digest, 'f3e2a984fee573a626541bfa8ff4da0706d8596bd53024c5ccdec99587ea556c')
        self.assertEqual(sum(k.startswith('packages/') for k in offline), 43)
        self.assertEqual(sum(k.startswith('hw-cache/') and k.endswith('.apk') for k in offline), 52)
        self.assertNotIn('packages/x11pkg/xvfb.apk', offline)
        self.assertNotIn('packages/kernel.apk', offline)
        self.assertEqual(set(resident) - set(offline), {'hw-cache/'+n+'.apk' for n in (
            'ca-certificates-bundle', 'wireless-regdb', 'rmtfs', 'linux-firmware-ath10k', 'xz-libs')})
        self.assertEqual(set(resident) - set(daily), {'hw-cache/xz-libs.apk'})
        self.assertEqual(set(daily) - set(resident), {'hw-cache/'+n+'.apk' for n in (
            'c-ares', 'curl-dev', 'libcrypto3', 'libcurl', 'libidn2', 'libpsl', 'libssl3', 'libunistring',
            'nghttp2-libs')})
        self.assertEqual(set(rows('wlancond')) - set(offline), {'hw-cache/wireless-regdb.apk'})
        self.assertEqual(len(dep.plan('resident')), len(resident))
        for f in resident.values():
            self.assertRegex(f.digest, '^[0-9a-f]{64}$')
            self.assertTrue(f.url.startswith('https://'))
            self.assertNotRegex(f.url.lower(), r'pr_legacy|qt_sdk|\.exe$|\.ext4$')
        self.assertEqual(len({f.url for f in kernel.values()}), len(kernel))

    def test_no_implicit_network_or_silent_output_reuse(self):
        with tempfile.TemporaryDirectory() as name, patch.object(dep, 'download') as download:
            root = Path(name)
            with self.assertRaisesRegex(ValueError, 'missing'):
                dep.prepare(dep.plan('kernel'), root/'out', root/'cache', environ={})
            download.assert_not_called()
            self.assertFalse((root/'out').exists())
            with self.assertRaisesRegex(ValueError, 'fresh'):
                dep.prepare([], root, None, environ={})

    def test_copy_download_deduplication_and_corrupt_cache(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            cache = root/'cache'
            digest = hashlib.sha256(b'correct').hexdigest()
            item = dep.Source('packages/one.apk', 'alpine/one.apk', digest, 'APK_SOURCE')
            other = dep.Source('hw-cache/one.apk', 'alpine/one.apk', digest, 'HW_SOURCE')
            with patch.object(dep, 'download', side_effect=lambda url: io.BytesIO(b'correct')) as download:
                dep.prepare([item, other], root/'one', cache, fetch=True, environ={})
                download.assert_called_once_with(item.url)
                (root/'one'/item.target).write_bytes(b'replaced')
                dep.prepare([item], root/'two', cache, environ={})
                self.assertEqual((root/'two'/item.target).read_bytes(), b'correct')
                (cache/digest).write_bytes(b'bad')
                with self.assertRaisesRegex(ValueError, 'SHA-256'):
                    dep.prepare([item], root/'three', cache, fetch=True, environ={})
                self.assertFalse((root/'three').exists())
                self.assertEqual(download.call_count, 1)

    def test_bad_download_and_first_local_match_never_replaced(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            f = dep.Source('packages/base.apk', 'alpine/one.apk', hashlib.sha256(b'ok').hexdigest(), 'APK_SOURCE')
            with patch.object(dep, 'download', return_value=io.BytesIO(b'bad')) as download:
                with self.assertRaisesRegex(ValueError, 'SHA-256'):
                    dep.prepare([f], root/'out', root/'cache', fetch=True, environ={})
                self.assertFalse((root/'out').exists())
                self.assertFalse(any((root/'cache').iterdir()))
                (root/'one.apk').write_bytes(b'ok')
                (root/'alpine').mkdir()
                (root/'alpine/one.apk').write_bytes(b'bad')
                with self.assertRaisesRegex(ValueError, 'SHA-256'):
                    dep.prepare([f], root/'out', root/'cache', fetch=True, environ={'APK_SOURCE': name})
                self.assertEqual(download.call_count, 1)
                self.assertEqual((root/'alpine/one.apk').read_bytes(), b'bad')

    def test_same_local_input_can_feed_multiple_roles_and_rebuild_offline(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root/'one.apk').write_bytes(b'ok')
            digest = hashlib.sha256(b'ok').hexdigest()
            rows = [dep.Source(folder+'/file.apk', 'alpine/one.apk', digest, 'APK_SOURCE')
                    for folder in ('packages', 'hw-cache')]
            cache = root/'cache'
            dep.prepare(rows, root/'one', cache, environ={'APK_SOURCE': name})
            dep.prepare(rows, root/'two', cache, environ={})
            for row in rows:
                self.assertEqual((root/'two'/row.target).read_bytes(), b'ok')
            self.assertEqual(len(list(cache.iterdir())), 1)

    def test_check_reads_final_paths_without_a_network_or_cache(self):
        with tempfile.TemporaryDirectory() as name, patch.object(dep, 'download') as download:
            root = Path(name)
            item = dep.Source('kernel/source', 'linux/source', hashlib.sha256(b'ok').hexdigest(), 'LINUX_INPUTS')
            with self.assertRaisesRegex(ValueError, 'missing kernel/source'):
                dep.check([item], root)
            (root/'kernel').mkdir()
            path = root/item.target
            path.write_bytes(b'bad')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                dep.check([item], root)
            path.write_bytes(b'ok')
            self.assertEqual(dep.check([item], root), 1)
            download.assert_not_called()

    def test_reject_non_public_origin_and_escape(self):
        for origin in ('http://evil/abc', 'alpine/../../abc', '/private/b', 'guest/file', 'alpine/file?x=1'):
            with self.subTest(origin=origin), self.assertRaises(ValueError):
                dep.Source('packages/a.apk', origin, '0'*64, 'APK_SOURCE').url
        with self.assertRaises(ValueError):
            dep.Source('../outside', 'alpine/a.apk', '0'*64, 'APK_SOURCE')
