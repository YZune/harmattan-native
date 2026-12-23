# SPDX-License-Identifier: GPL-2.0-or-later
"""Verify and extract original Nokia media for the native port.

Derived from harmattan-qemu scripts/prepare-guest.py (see NOTICE).
Verify each full input before using the fixed offsets in the input locks.
Nokia chunk/sparse format: ali1234's historical unlzo format description,
https://web.archive.org/web/20140805085933id_/http://al.robotfuzz.com/~al/maemo/unlzo
"""
import ctypes
import hashlib
import json
from pathlib import Path
import struct

ROOT = Path(__file__).resolve().parents[2]
MEDIA = json.loads((ROOT / 'docs/guest-media.json').read_text())
CHUNK = 4 * 1024**2


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def verify(path, identity):
    if not path.is_file() or path.stat().st_size != identity['bytes'] or sha(path) != identity['sha256']:
        raise ValueError(f'Wrong size or SHA-256 / 大小或摘要不匹配: {path.name}')


def range_chunks(source, offset, length):
    if offset < 0 or length < 0 or offset + length > source.seek(0, 2):
        raise ValueError('Source range is out of bounds')
    source.seek(offset)
    while length:
        data = source.read(min(CHUNK, length))
        if not data:
            raise ValueError('Truncated source')
        yield data
        length -= len(data)


def copy_range(source, target, offset, length):
    for data in range_chunks(source, offset, length):
        target.write(data)


def extract_slice(source, target, identity):
    with source.open('rb') as src, target.open('xb') as dst:
        copy_range(src, dst, identity['offset'], identity['bytes'])
    verify(target, identity)


def sparse_ranges(header, maximum=4 * 1024**3):
    if len(header) != 0x2000:
        raise ValueError('Truncated sparse header')
    result, previous_end = [], 0
    for pos in range(0x40, 0x2000, 8):
        start, blocks = struct.unpack_from('<II', header, pos)
        if not start and not blocks:
            continue
        end = (start + blocks) * 512
        if not blocks or start * 512 < previous_end or end > maximum:
            raise ValueError('Overlapping, empty or oversized sparse range')
        result.append((start * 512, blocks * 512))
        previous_end = end
    if not result:
        raise ValueError('Empty sparse map')
    return result


def nokia_chunks(src, length, library):
    lzo = ctypes.CDLL(str(library))
    decompress = lzo.lzo1x_decompress_safe
    decompress.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p,
                           ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p]
    decompress.restype = ctypes.c_int
    total = 0
    while length >= 20:
        header = src.read(20)
        if len(header) != 20:
            break
        length -= 20
        magic, reserved, compressed, packed, plain = struct.unpack('<5I', header)
        if magic != 0xb8c3b410 or reserved or compressed not in (0, 1):
            raise ValueError('Invalid Nokia chunk header')
        if not packed and not plain and not compressed:
            # The pinned payload has a 46-byte trailer after its terminator.
            if length > 511 or len(src.read(length)) != length:
                raise ValueError('Invalid chunk trailer')
            return
        if not 0 < packed <= 65536 or not 0 < plain <= 65536 or total + plain > 4 * 1024**3:
            raise ValueError('Unbounded Nokia chunk')
        if packed > length:
            raise ValueError('Truncated Nokia chunk')
        data = src.read(packed)
        if len(data) != packed:
            raise ValueError('Truncated Nokia chunk')
        length -= packed
        if compressed:
            output = ctypes.create_string_buffer(plain)
            size = ctypes.c_size_t(plain)
            if decompress(data, len(data), output, ctypes.byref(size), None) or size.value != plain:
                raise ValueError('LZO decompression failed or length changed')
            data = output.raw
        elif packed != plain:
            raise ValueError('Raw chunk length mismatch')
        total += plain
        yield data
    raise ValueError('Missing Nokia chunk terminator')


def write_sparse(chunks, dst):
    # Neither the map nor an extent is necessarily aligned to a Nokia chunk.
    header = bytearray()
    while len(header) < 0x2000:
        block = next(chunks, None)
        if not block:
            raise ValueError('Truncated sparse header')
        header.extend(block)
    pending = memoryview(header)[0x2000:]
    for offset, length in sparse_ranges(header[:0x2000]):
        dst.seek(offset)
        while length:
            if not pending:
                pending = memoryview(next(chunks, b''))
                if not pending:
                    raise ValueError('Sparse payload size mismatch')
            count = min(length, len(pending))
            dst.write(pending[:count])
            pending = pending[count:]
            length -= count
    if pending or next(chunks, None) is not None:
        raise ValueError('Sparse payload size mismatch')


def decompress_rootfs(payload, rootfs, library, *, region=None):
    """Check the firmware slice before decoding it directly into the sparse ext4."""
    with payload.open('rb') as src:
        if region is not None:
            start, length = region['offset'], region['bytes']
            digest = hashlib.sha256()
            for part in range_chunks(src, start, length):
                digest.update(part)
            if digest.hexdigest() != region['sha256']:
                raise ValueError('Wrong Nokia payload SHA-256')
            src.seek(start)
        else:
            length = payload.stat().st_size
        with rootfs.open('xb') as dst:
            write_sparse(nokia_chunks(src, length, library), dst)
    verify(rootfs, MEDIA['retail_rootfs'])
