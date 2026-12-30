"""Offline resident XZ codec and C decoder interoperability checks."""
import lzma
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))

import resident_xz

DECODER = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

typedef enum {
    LZMA_OK = 0,
    LZMA_STREAM_END = 1,
    LZMA_NO_CHECK = 2,
    LZMA_UNSUPPORTED_CHECK = 3,
    LZMA_GET_CHECK = 4,
    LZMA_MEM_ERROR = 5,
    LZMA_MEMLIMIT_ERROR = 6,
    LZMA_FORMAT_ERROR = 7,
    LZMA_OPTIONS_ERROR = 8,
    LZMA_DATA_ERROR = 9,
    LZMA_BUF_ERROR = 10,
    LZMA_PROG_ERROR = 11,
    LZMA_SEEK_NEEDED = 12,
} lzma_ret;
typedef struct lzma_allocator lzma_allocator;
extern lzma_ret lzma_stream_buffer_decode(uint64_t *memlimit, uint32_t flags,
                                          const lzma_allocator *allocator,
                                          const uint8_t *in, size_t *in_pos, size_t in_size,
                                          uint8_t *out, size_t *out_pos, size_t out_size);

static unsigned char *read_file(const char *path, size_t *size) {
    FILE *f = fopen(path, "rb");
    if (!f || fseek(f, 0, SEEK_END))
        return NULL;
    long end = ftell(f);
    if (end < 0 || fseek(f, 0, SEEK_SET))
        return NULL;
    unsigned char *buf = malloc(end ? (size_t)end : 1);
    if (!buf || fread(buf, 1, (size_t)end, f) != (size_t)end)
        return NULL;
    fclose(f);
    *size = (size_t)end;
    return buf;
}

int main(int argc, char **argv) {
    if (argc != 5)
        return 2;
    size_t in_size = 0;
    unsigned char *in = read_file(argv[1], &in_size);
    size_t out_size = (size_t)strtoull(argv[3], NULL, 10);
    uint64_t memlimit = (uint64_t)strtoull(argv[4], NULL, 10);
    unsigned char *out = malloc(out_size ? out_size : 1);
    if (!in || !out)
        return 3;
    size_t in_pos = 0, out_pos = 0;
    lzma_ret ret = lzma_stream_buffer_decode(&memlimit, 0, NULL, in, &in_pos, in_size,
                                             out, &out_pos, out_size);
    printf("%d %zu %zu %llu\n", (int)ret, in_pos, out_pos, (unsigned long long)memlimit);
    if (ret == LZMA_OK) {
        FILE *f = fopen(argv[2], "wb");
        if (!f || (out_pos && fwrite(out, 1, out_pos, f) != out_pos) || fclose(f))
            return 4;
    }
    free(in);
    free(out);
    return 0;
}
'''


def liblzma_options():
    """Return candidate link options for the host liblzma."""
    pkg = shutil.which('pkg-config')
    if pkg:
        result = subprocess.run([pkg, '--libs', 'liblzma'], capture_output=True, text=True)
        if result.returncode == 0 and result.stdout.strip():
            yield shlex.split(result.stdout)
    for prefix in ('/opt/homebrew/opt/xz', '/usr/local/opt/xz', '/opt/homebrew', '/usr/local'):
        if Path(prefix, 'lib').is_dir():
            yield [f'-L{prefix}/lib', f'-Wl,-rpath,{prefix}/lib', '-llzma']
    yield ['-llzma']


def build_decoder(tmp):
    source, binary = Path(tmp)/'decode.c', Path(tmp)/'decode'
    source.write_text(DECODER)
    compiler = os.getenv('CC', 'cc')
    errors = []
    for options in liblzma_options():
        result = subprocess.run([compiler, '-std=c11', '-Wall', '-Wextra', '-Werror',
                                 str(source), '-o', str(binary), *options],
                                capture_output=True, text=True)
        if result.returncode == 0:
            return binary
        errors.append(result.stderr)
    raise AssertionError('could not link host liblzma: '+'\n'.join(errors[-2:]))


class ResidentXZ(unittest.TestCase):
    @staticmethod
    def sample():
        block = bytes(range(256))*32 + b'resident WCN library fixture\n'*128
        return block*8

    def c_decode(self, tmp, wire, output_size=None, memlimit=16 << 20):
        binary = build_decoder(tmp)
        source, output = Path(tmp)/'wire.xz', Path(tmp)/'raw.bin'
        source.write_bytes(wire)
        if output.exists():
            output.unlink()
        size = len(resident_xz.decompress(wire, 64 << 20)) if output_size is None else output_size
        result = subprocess.run([binary, source, output, str(size), str(memlimit)],
                                capture_output=True, text=True, check=True)
        ret, in_pos, out_pos, updated_limit = map(int, result.stdout.split())
        data = output.read_bytes() if output.exists() else b''
        return ret, in_pos, out_pos, updated_limit, data

    def test_roundtrip_fixed_stream_and_c_decode(self):
        raw = self.sample()
        wire = resident_xz.compress(raw, len(raw))
        self.assertEqual(wire[:6], resident_xz.STREAM_MAGIC)
        self.assertEqual((wire[6], wire[7]), (0, resident_xz.CHECK_CRC32))
        self.assertEqual(resident_xz.decompress(wire, len(raw)), raw)
        self.assertEqual(resident_xz.decompress(wire, len(raw)+1024), raw)
        with tempfile.TemporaryDirectory() as tmp:
            ret, in_pos, out_pos, _, data = self.c_decode(tmp, wire)
            self.assertEqual((ret, in_pos, out_pos, data), (0, len(wire), len(raw), raw))

    def test_decompress_rejects_non_crc32_and_non_xz(self):
        raw = self.sample()[:4096]
        for check in (lzma.CHECK_NONE, lzma.CHECK_CRC64, lzma.CHECK_SHA256):
            wire = lzma.compress(raw, format=lzma.FORMAT_XZ, check=check)
            with self.assertRaisesRegex(ValueError, 'CRC32'):
                resident_xz.decompress(wire, len(raw))
        for wire in (b'', b'not xz data', b'\xfd7zXZ\x00', lzma.compress(raw, format=lzma.FORMAT_ALONE)):
            with self.assertRaises(ValueError):
                resident_xz.decompress(wire, len(raw))

    def test_decompress_rejects_trailing_truncated_corrupt_and_oversize(self):
        raw = self.sample()
        wire = resident_xz.compress(raw, len(raw))
        with self.assertRaisesRegex(ValueError, 'trailing'):
            resident_xz.decompress(wire+b'\0', len(raw))
        with self.assertRaisesRegex(ValueError, 'trailing'):
            resident_xz.decompress(wire+wire, len(raw))
        with self.assertRaisesRegex(ValueError, 'truncated'):
            resident_xz.decompress(wire[:-1], len(raw))
        corrupt = bytearray(wire)
        corrupt[-20] ^= 1
        with self.assertRaisesRegex(ValueError, 'invalid XZ stream'):
            resident_xz.decompress(bytes(corrupt), len(raw))
        with self.assertRaisesRegex(ValueError, 'exceeds limit'):
            resident_xz.decompress(wire, len(raw)-1)
        with tempfile.TemporaryDirectory() as tmp:
            ret, in_pos, _, _, _ = self.c_decode(tmp, wire+b'\0', output_size=len(raw))
            self.assertEqual(ret, 0)
            self.assertNotEqual(in_pos, len(wire)+1)
            ret, _, _, _, _ = self.c_decode(tmp, wire[:-1], output_size=len(raw))
            self.assertNotEqual(ret, 0)
            ret, _, _, _, _ = self.c_decode(tmp, bytes(corrupt), output_size=len(raw))
            self.assertNotEqual(ret, 0)
            ret, _, _, _, _ = self.c_decode(tmp, wire, output_size=len(raw)-1)
            self.assertEqual(ret, 10)

    def test_sixteen_mib_decoder_memory_limit(self):
        raw = self.sample()[:4096]
        wire = lzma.compress(raw, format=lzma.FORMAT_XZ, check=lzma.CHECK_CRC32,
                             filters=[{'id': lzma.FILTER_LZMA2, 'dict_size': 32 << 20}])
        with self.assertRaisesRegex(ValueError, '16 MiB memory limit'):
            resident_xz.decompress(wire, len(raw))
        with tempfile.TemporaryDirectory() as tmp:
            ret, _, _, _, _ = self.c_decode(tmp, wire, output_size=len(raw))
            self.assertEqual(ret, 6)

    def test_compress_and_decompress_argument_limits(self):
        raw = self.sample()[:2048]
        with self.assertRaisesRegex(ValueError, 'exceeds limit'):
            resident_xz.compress(raw, 1)
        for bad in (0, -1, True, '10'):
            with self.assertRaises(ValueError):
                resident_xz.compress(raw, bad)
            with self.assertRaises(ValueError):
                resident_xz.decompress(b'x', bad)
        with self.assertRaises(ValueError):
            resident_xz.compress('not bytes', 1024)
        with self.assertRaises(ValueError):
            resident_xz.decompress('not bytes', 1024)

    def test_resident_flag_wiring_is_scoped(self):
        toolchain = (SRC/'toolchain.py').read_text()
        self.assertIn("'xl/lib/liblzma.so.5' if '-DWCN739_RESIDENT=1' in flags else 'xl/lib/libz.so.1'",
                      toolchain)
        loader = (SRC/'load-pack.c').read_text()
        self.assertIn('lzma_stream_buffer_decode', loader)
        self.assertIn('in_pos != compressed || out_pos != total', loader)
        self.assertIn("if '-DWCN739_DAILY=1' in flags:", toolchain)
        self.assertIn('pack_lib = DAILY_DECODER', toolchain)
        self.assertEqual(loader.count('#ifdef WCN739_DAILY'), 2)
        for conditional in loader.split('#ifdef WCN739_DAILY')[1:]:
            daily, other = conditional.split('#elif defined(WCN739_RESIDENT)', 1)
            resident, default = other.split('#else', 1)
            self.assertIn('ZSTD_decompress', daily)
            self.assertNotIn('lzma_', daily)
            self.assertIn('lzma_stream_buffer_decode', resident)
            self.assertNotIn('ZSTD_', resident + default.split('#endif', 1)[0])
        self.assertIn('#include <zlib.h>', loader)


if __name__ == '__main__':
    unittest.main()
