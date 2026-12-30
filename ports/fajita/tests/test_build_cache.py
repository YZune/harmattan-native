"""Incremental builds must still expand to precisely the current inputs."""
import gzip
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_cache
import compositor
import image
import toolchain


class TestCache(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = build_cache.Cache(self.root/'private')

    def test_directory(self):
        link = self.root/'link'
        link.symlink_to(self.cache.root)
        with self.assertRaises(ValueError):
            build_cache.Cache(link)
        self.cache.root.chmod(0o755)
        with self.assertRaises(ValueError):
            build_cache.Cache(self.cache.root)

    def test_quota_reuses_recent_objects_and_bypasses_oversize_writes(self):
        cache = build_cache.Cache(self.root/'small', limit=72)

        def get(key, data=b'1234'):
            return cache.get('compiler', key, 64, lambda: data)

        get(1)
        first, = cache.root.iterdir()
        get(2)
        second, = set(cache.root.iterdir())-{first}
        for path in (first, second):
            os.utime(path, (1, 1))
        self.assertEqual(get(1, b'other'), b'1234')
        get(3)
        self.assertTrue(first.exists())
        self.assertFalse(second.exists())
        self.assertEqual(get(4, b'x'*50), b'x'*50)
        self.assertEqual(sum(p.stat().st_size for p in cache.root.iterdir()), 72)
        self.assertEqual(cache.stats['evicted'], 1)

    def test_zero_budget_and_legacy_objects_are_never_evicted(self):
        disabled = build_cache.Cache(self.root/'off', limit=0)
        for data in (b'1', b'2'):
            self.assertEqual(disabled.get('compiler', 1, 64, lambda: data), data)
        self.assertFalse((self.root/'off').exists())
        self.cache.get('compiler', 1, 64, lambda: b'prior')
        entry, = self.cache.root.iterdir()
        old = entry.rename(entry.parent.parent/entry.name)
        updated = build_cache.Cache(self.root/'private', limit=1)
        self.assertEqual(updated.get('compiler', 1, 64, self.fail), b'prior')
        self.assertTrue(old.is_file())

    def test_large_hardware_bypasses_small_cache_without_displacing_xz_or_compiler(self):
        cache = build_cache.Cache(self.root/'tiny', limit=192)
        for kind in ('compiler', 'xz'):
            cache.get(kind, 1, 128, lambda: b'x'*40)
        for _ in range(2):
            self.assertEqual(cache.get('hardware', 2, 128, lambda: b'y'*97), b'y'*97)
        for kind in ('compiler', 'xz'):
            self.assertEqual(cache.get(kind, 1, 128, self.fail), b'x'*40)
        self.assertEqual(cache.stats['hardware_bypass'], 2)
        self.assertEqual(cache.stats['evicted'], 0)
        cache.get('hardware', 3, 128, lambda: b'y'*96)
        self.assertEqual(cache.get('hardware', 3, 128, self.fail), b'y'*96)

    def test_streaming_hardware_check_rejects_truncation_overrun_and_extra_members(self):
        raw = b'a'*(3 << 20) + os.urandom((1 << 20)+1)
        wire = gzip.compress(raw, mtime=0)
        build_cache.check_hardware(wire, raw)
        for altered, original in ((wire[:-1], raw), (wire, raw[:-1]), (wire, raw+b'z'),
                                  (wire+gzip.compress(b''), raw), (wire, b'b'+raw[1:])):
            with self.assertRaisesRegex(ValueError, 'cached hardware extension changed'):
                build_cache.check_hardware(altered, original)

    def test_corruption_or_other_links_block_eviction(self):
        self.cache.get('xz', 1, 64, lambda: b'first')
        entry, = self.cache.root.iterdir()
        copy = self.root/'other'
        os.link(entry, copy)
        with self.assertRaisesRegex(ValueError, 'unsafe'):
            build_cache.Cache(self.root/'private', limit=1)
        copy.unlink()
        entry.write_bytes(b'0'*37)
        with self.assertRaisesRegex(ValueError, 'changed'):
            build_cache.Cache(self.root/'private', limit=1)
        self.assertTrue(entry.exists())

    def test_eviction_during_recency_update_keeps_the_verified_read(self):
        self.cache.get('compiler', 1, 32, lambda: b'original')
        entry, = self.cache.root.iterdir()

        def evict(fd):
            self.assertTrue(os.path.samestat(os.fstat(fd), entry.stat()))
            entry.unlink()
            raise FileNotFoundError

        # A linked entry must still report metadata errors.
        with patch.object(os, 'utime', side_effect=FileNotFoundError), self.assertRaises(FileNotFoundError):
            self.cache.get('compiler', 1, 32, self.fail)
        with patch.object(os, 'utime', side_effect=evict):
            self.assertEqual(self.cache.get('compiler', 1, 32, self.fail), b'original')
        self.assertFalse(entry.exists())
        self.assertEqual(self.cache.get('compiler', 1, 32, lambda: b'rebuilt'), b'rebuilt')

    def test_concurrent_writers_respect_limit_and_keep_unrelated_files(self):
        base = self.root/'shared'
        caches = [build_cache.Cache(base, limit=128) for _ in range(3)]
        directory = caches[0].root
        keep = directory/'backup'
        keep.write_bytes(b'keep')
        pending = directory/('.pending-compiler-'+'b'*64)
        pending.write_bytes(b'partial')
        pending.chmod(0o600)

        def write(i):
            data = bytes([i % 5])*32
            self.assertEqual(caches[i % 3].get('compiler', i % 5, 32, lambda: data), data)

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(write, range(48)))
        self.assertFalse(pending.exists())
        self.assertEqual(keep.read_bytes(), b'keep')
        self.assertLessEqual(sum(p.stat().st_size for p in directory.iterdir() if p != keep), 128)

    def test_pack_receipt(self):
        raw = b'hardware'*800
        cold = self.cache.hardware(raw, 10000)
        self.assertEqual(cold, gzip.compress(raw, compresslevel=6, mtime=0))
        self.assertEqual(cold, self.cache.hardware(raw, 10000))
        changed = self.cache.hardware(raw+b'!', 10000)
        self.assertNotEqual(cold, changed)
        self.assertEqual(self.cache.stats, dict(hardware_hit=1, hardware_miss=2))
        files = list(self.cache.root.iterdir())
        files[0].write_bytes(files[1].read_bytes())
        with self.assertRaisesRegex(ValueError, 'corrupt'):
            for data in (raw, raw+b'!'):
                self.cache.hardware(data, 10000)

    def test_desktop_pack_cache_is_separate_and_checked(self):
        raw = b'animation'*500
        self.cache.hardware(raw, 10000)
        encoded = gzip.compress(raw, compresslevel=9, mtime=0)
        self.assertEqual(self.cache.hardware(raw, 10000, lambda data, limit: encoded), encoded)
        self.assertEqual(self.cache.hardware(raw, 10000, lambda *args: self.fail()), encoded)
        self.assertEqual(self.cache.stats, dict(hardware_hit=1, hardware_miss=2))
        with self.assertRaisesRegex(ValueError, 'cached hardware extension changed'):
            self.cache.hardware(raw+b'!', 10000, lambda data, limit: encoded)

    @unittest.skipUnless(shutil.which('xz'), 'xz required for optional parallel compression')
    def test_offsets_and_private_blocks(self):
        tree = image.Tree()
        for path in ['bin/xbridge', 'etc/live-auth', 'init', 'lib/shared', 'var/lib/dbus/machine-id', 'var/other']:
            tree.file(path, path.encode()*40)
        raw, spans = tree.pack_with_spans(build_cache.PRIVATE)
        self.assertEqual(raw, tree.pack())
        self.assertEqual(len(spans), 3)
        for start, end in spans:
            self.assertIn(raw[start+110:].split(b'\0', 1)[0].decode(), build_cache.PRIVATE)
        with patch.object(build_cache, 'BLOCK', 768):
            first = self.cache.ramdisk(raw, spans)
            self.assertEqual(raw, image.decompress_ramdisk(first, 'xz'))
            count = self.cache.stats['xz_miss']
            change = bytearray(raw)
            change[spans[0][1]-1] ^= 1
            fresh = self.cache.ramdisk(bytes(change), spans)
            self.assertNotEqual(first, fresh)
            self.assertEqual(image.decompress_ramdisk(fresh, 'xz'), change)
            self.assertEqual(self.cache.stats, dict(xz_hit=count, xz_miss=count))
            change[120] ^= 1
            modified = self.cache.ramdisk(bytes(change), spans)
            self.assertEqual(image.decompress_ramdisk(modified, 'xz'), change)
            self.assertEqual(self.cache.stats['xz_miss'], count+1)
        with self.assertRaises(ValueError):
            build_cache.join_blocks([first])
        with self.assertRaises(ValueError):
            build_cache.join_blocks([first[:-1]])

    @unittest.skipUnless(shutil.which('clang') and shutil.which('ld.lld'), 'requires Clang and LLD')
    def test_recompile_changed_header_and_flags(self):
        source = self.root/'example.c'
        source.write_text('#include "value.h"\nint value(void) { return VALUE+OFFSET; }\n')
        header = self.root/'value.h'
        header.write_text('#define VALUE 1\n')

        def run(n, offset=1):
            scratch = self.root/str(n)
            scratch.mkdir()
            out = scratch/'test.o'
            self.cache.compile(['clang', '--target=aarch64-linux-musl', '-c', source,
                                f'-DOFFSET={offset}', f'-DRUN_ID="individual-{n}"'], out, scratch)
            return out.read_bytes()
        first = run(1)
        self.assertEqual(first, run(2))
        header.write_text('#define VALUE 2\n')
        other = run(3)
        self.assertNotEqual(other, first)
        self.assertNotEqual(other, run(4, 2))
        self.assertEqual(self.cache.stats, dict(compiler_hit=1, compiler_miss=3))

    def test_reject_session_specific_output_before_publication(self):
        self.cache.tools = ['compiler', 'linker']
        out = self.root/'example.o'

        def compile_id(*_, **kwargs):
            out.write_bytes(b'\x7fELF-session-marker')

        for macro in ('RUN_ID', 'DEVICE_ID'):
            with patch.object(build_cache.subprocess, 'run', side_effect=compile_id):
                with self.assertRaisesRegex(ValueError, 'session-specific'):
                    self.cache.compile(['clang', f'-D{macro}="session-marker"'], out, self.root)
        self.assertFalse(list(self.cache.root.iterdir()))

    def test_library_cache_hit_needs_no_scratch_copy(self):
        self.cache.tools = ['compiler', 'linker']
        def link(index, payload, *, lazy):
            scratch = self.root/str(index)
            scratch.mkdir()
            out = scratch/'tool'
            lib = scratch/'libsame.so'
            if not lazy:
                lib.write_bytes(payload)
            arg = build_cache.Library(lib, payload) if lazy else lib
            def produce(args, **kwargs):
                self.assertEqual(args[2], str(lib))
                out.write_bytes(b'\x7fELF'+lib.read_bytes())
            with patch.object(build_cache.subprocess, 'run', side_effect=produce):
                self.cache.compile(['clang', '-nostdlib', arg], out, scratch)
            return out.read_bytes(), lib.exists()

        first, _ = link(1, b'old', lazy=False)
        self.assertEqual(link(2, b'old', lazy=True), (first, False))
        self.assertEqual(link(3, b'new', lazy=True), (b'\x7fELFnew', True))
        self.assertEqual(self.cache.stats, dict(compiler_hit=1, compiler_miss=2))

    def test_library_staging_distinguishes_architectures(self):
        path = self.root/'libsame.so'
        one, two = (build_cache.Library(path, data) for data in (b'arm32', b'arm64'))
        for lib in (one, two, one):
            self.assertEqual(build_cache.link_command(['clang', lib], write=True), ['clang', str(path)])
            self.assertEqual(path.read_bytes(), lib.data)
        with self.assertRaisesRegex(ValueError, 'different libraries'):
            build_cache.link_command(['clang', one, two], write=False)

    def test_warm_appgl_links_keep_both_gles_adapters(self):
        class ProbesBuilt(Exception):
            pass

        scratch = self.root/'scratch'
        scratch.mkdir()
        tree = image.Tree()
        seen = {}

        def cached_link(args, out, work):
            self.assertEqual(work, scratch)
            self.assertFalse(out.exists(), 'two links share a cache destination')
            if out.name == 'libGLESv2.so':
                self.assertIn(scratch/'libfajita_egl.a', args)
                self.assertIn('-Wl,--exclude-libs=libfajita_egl.a,--gc-sections', args)
                which = 'app' if '-DFAJITA_APP_GL=1' in args else 'compositor'
                seen[which] = out
            if out.name in ('appgl-test', 'egl-image-test'):
                adapter = seen['app' if out.name == 'appgl-test' else 'compositor']
                self.assertIn(adapter, args)
                if out.name == 'egl-image-test':
                    raise ProbesBuilt
            out.write_bytes(str(out.relative_to(work)).encode())

        with patch.object(self.cache, 'compile', side_effect=cached_link), \
                patch.object(toolchain.subprocess, 'check_output', return_value=str(scratch)), \
                patch.object(toolchain.bridge, 'inspect_worker') as inspect, \
                patch.object(toolchain, 'gles_library', return_value=scratch/'libfajita_gles.a'), \
                patch.object(toolchain, 'rust_library', return_value=scratch/'libfajita_egl.a') as egl, \
                patch.object(tree, 'resolve', return_value=b'lib'), \
                patch.object(toolchain.cross, 'builtins', return_value=Path(__file__)), self.assertRaises(ProbesBuilt):
            toolchain.build_tools(tree, scratch, ['-DWITH_MCOMPOSITOR=1', '-DPROBE_APPGL=1'],
                                  touch_sysroot=scratch, cache=self.cache)
        inspect.assert_called_once_with(b'linked/bin/gles-worker', toolchain.bridge.Renderer.FD630)
        egl.assert_called_once_with(scratch, 'egl', target=toolchain.EGL_TARGET)
        self.assertEqual(tree.resolve(compositor.ADAPTER), seen['compositor'].read_bytes())
        self.assertEqual(tree.resolve(compositor.APP_ADAPTER), seen['app'].read_bytes())

    def test_only_armv7_adapter_uses_the_cortex_a8_target(self):
        for name, target, expected in (('egl', toolchain.EGL_TARGET, True), ('egl', None, False),
                                       ('gles', toolchain.RUST_TARGET, False)):
            with self.subTest(name=name, target=target), patch.object(toolchain, 'rustc', return_value='rustc'), \
                    patch.object(toolchain.subprocess, 'run') as compile_rust:
                toolchain.rust_library(self.root, name, target=target)
                args = compile_rust.call_args.args[0]
                self.assertEqual('-Ctarget-cpu=cortex-a8' in args, expected)

    def test_gles_worker_cache_tracks_archive_contents_in_fresh_directories(self):
        self.cache.tools = ['compiler', 'linker']

        def link(index, contents):
            scratch = self.root/str(index)
            scratch.mkdir()
            archive = scratch/'libfajita_gles.a'
            archive.write_bytes(contents)
            out = scratch/'gles-worker'
            def produce(*args, **kwargs):
                out.write_bytes(b'\x7fELF'+archive.read_bytes())
            with patch.object(build_cache.subprocess, 'run', side_effect=produce):
                self.cache.compile(['clang', '-nostdlib', archive], out, scratch)
            return out.read_bytes()

        first = link(1, b'old')
        self.assertEqual(first, link(2, b'old'))
        self.assertNotEqual(first, link(3, b'new'))
        self.assertEqual(self.cache.stats, dict(compiler_hit=1, compiler_miss=2))

    def test_same_size_changed_input_and_replaced_entry(self):
        old, new = b'first', b'other'
        self.cache.hardware(old, 1000)
        path, = self.cache.root.iterdir()
        other = self.root/'substitution'
        path.rename(other)
        path.symlink_to(other)
        with self.assertRaises(OSError):
            self.cache.hardware(old, 1000)
        self.assertEqual(gzip.decompress(self.cache.hardware(new, 1000)), new)
