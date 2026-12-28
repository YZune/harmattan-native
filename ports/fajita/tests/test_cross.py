"""Portable 6T toolchain checks with synthetic inputs."""
from pathlib import Path
import gzip
import hashlib
import io
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zlib
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))
from shared import cross


class CrossTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_darwin_header_pins_archive_and_member_and_extracts_only_one_file(self):
        source = self.root/cross.MUSL
        data = b'header'
        with tarfile.open(source, 'w:gz') as tar:
            for name in (cross.HEADER, '../not-used'):
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        with self.assertRaisesRegex(ValueError, 'musl'):
            cross.host_elf(self.root)
        with patch.object(cross, 'MUSL_SHA', hashlib.sha256(source.read_bytes()).hexdigest()):
            with self.assertRaisesRegex(ValueError, 'elf.h'):
                cross.host_elf(self.root)
            with patch.object(cross, 'ELF_SHA', hashlib.sha256(data).hexdigest()):
                self.assertEqual(cross.host_elf(self.root), data)
        self.assertEqual(list(self.root.iterdir()), [source])

    def test_runtime_requires_all_three_locked_objects(self):
        inputs = self.root/cross.RUNTIME
        inputs.write_bytes(b'wrong')
        destination = self.root/'rt'
        with self.assertRaisesRegex(ValueError, 'checksum'):
            cross.install_runtime(self.root, destination)
        self.assertFalse(destination.exists())
        with tarfile.open(inputs, 'w:gz') as tar:
            for name in cross.OBJECTS:
                info = tarfile.TarInfo(cross.RUNTIME_PATH + name)
                info.size = len(name)
                tar.addfile(info, io.BytesIO(name.encode()))
        def package(path, lock):
            self.assertEqual(path, inputs)
            self.assertEqual(lock, {'sha256': cross.RUNTIME_SHA})
            return tarfile.open(path)
        pins = {k: hashlib.sha256(k.encode()).hexdigest() for k in cross.OBJECTS}
        with patch.object(cross.apk, 'payload', package):
            with self.assertRaisesRegex(ValueError, 'compiler-rt'):
                cross.install_runtime(self.root, destination)
            self.assertFalse(destination.exists())
            with patch.object(cross, 'OBJECTS', pins):
                cross.install_runtime(self.root, destination)
                self.assertEqual({p.name for p in destination.iterdir()}, set(pins))
                with self.assertRaises(FileExistsError):
                    cross.install_runtime(self.root, destination)
                with patch.dict(os.environ, FAJITA_BUILTINS=str(destination/cross.BUILTINS)):
                    self.assertEqual(cross.builtins(), (destination/cross.BUILTINS).resolve())
                    (destination/cross.BUILTINS).write_bytes(b'bad')
                    with self.assertRaisesRegex(ValueError, 'FAJITA_BUILTINS'):
                        cross.builtins()

    def test_qtgui_changes_only_the_linkers_local_symbol_boundary(self):
        blob = b'original' + (3).to_bytes(4, 'little') + b'unchanged'
        with self.assertRaisesRegex(ValueError, 'QtGui'):
            cross.qtgui_link_input(blob)
        with patch.object(cross, 'QTGUI_SHA', hashlib.sha256(blob).hexdigest()), \
                patch.object(cross, 'QTGUI_SH_INFO', 8):
            fixed = cross.qtgui_link_input(blob)
            self.assertEqual(fixed, b'original' + (5).to_bytes(4, 'little') + b'unchanged')
            self.assertEqual(blob[8], 3)
            with self.assertRaisesRegex(ValueError, 'QtGui'):
                cross.qtgui_link_input(fixed)

    def test_kernel_gzip_is_independent_of_host_gzip_and_timestamps(self):
        command = [sys.executable, '-I', '-B', SRC.parents[1]/'tools/host/kgzip.py']
        source = (SRC/'kernel739/fajita.config').read_bytes()
        encoded = subprocess.check_output([*command, '-n', '-f', '-9'], input=source)
        self.assertEqual(gzip.decompress(encoded), source)
        self.assertEqual(encoded[:10].hex(), '1f8b0800000000000203')
        self.assertEqual(encoded, subprocess.check_output([*command, '-n', '-f', '-9'], input=source))
        bad = subprocess.run([*command, '-d'], input=encoded, capture_output=True)
        self.assertNotEqual(bad.returncode, 0)
        self.assertFalse(bad.stdout)

    def test_kernel_gzip_streams_bounded_reads_without_changing_the_pinned_bytes(self):
        from shared import kgzip
        class Source(io.BytesIO):
            def read(self, size=-1):
                if not 0 < size <= 1024**2:
                    raise AssertionError('unbounded read')
                return super().read(size)

        for data in (b'', bytes(range(256))*12289):
            expected = zlib.compress(data, level=9, wbits=31)
            out = io.BytesIO()
            kgzip.compress(Source(data), out)
            self.assertEqual(out.getvalue(), expected[:9] + b'\x03' + expected[10:])

    def test_upstream_identity_and_host_linker_selection(self):
        self.assertTrue(cross.match_compiler(cross.CLANG+'\nTarget: aarch64-linux-gnu'))
        self.assertFalse(cross.match_compiler(cross.CLANG+' extra'))
        self.assertFalse(cross.match_compiler(''))
        self.assertIn('-fuse-ld=/usr/bin/ld', ' '.join(cross.host_flags('Darwin', self.root, self.root)))
        self.assertNotIn('/usr/bin/ld', ' '.join(cross.host_flags('Linux', self.root, self.root)))
        with self.assertRaises(ValueError):
            cross.host_flags('unknown', self.root, self.root)
