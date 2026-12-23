"""Fixed single-stream XZ codec for resident WCN packages.

Compression uses the fixed host xz layout (CRC32, preset 4, 16 MiB blocks).
Decoding is strict: one XZ stream, CRC32, 16 MiB decoder memory, exact EOF,
no trailing bytes and a caller-supplied output limit.
"""
import lzma
import shutil
import subprocess

STREAM_MAGIC = b'\xfd7zXZ\x00'
CHECK_CRC32 = 1
MEMORY_LIMIT = 16 << 20
XZ_ARGS = ('--format=xz', '--threads=4', '--block-size=16MiB', '--check=crc32',
           '--lzma2=preset=4', '--stdout', '--quiet')


def _limit(limit):
    if type(limit) is not int or limit <= 0:
        raise ValueError('output limit must be a positive integer')
    return limit


def compress(raw, limit):
    """Compress raw into one fixed-layout XZ stream no larger than limit."""
    limit = _limit(limit)
    if not isinstance(raw, (bytes, bytearray, memoryview)):
        raise ValueError('raw input must be bytes')
    raw = bytes(raw)
    xz = shutil.which('xz')
    if not xz:
        raise ValueError('resident XZ compression requires the host xz command')
    try:
        result = subprocess.run([xz, *XZ_ARGS], input=raw, capture_output=True, check=False)
    except OSError as error:
        raise ValueError(f'could not run xz: {error}') from error
    if result.returncode:
        detail = result.stderr[:200].decode('utf-8', 'replace').strip()
        raise ValueError(f'xz compression failed ({result.returncode}): {detail}')
    wire = result.stdout
    if len(wire) < 12 or wire[:6] != STREAM_MAGIC or wire[6] != 0 or wire[7] != CHECK_CRC32:
        raise ValueError('xz did not produce a CRC32 XZ stream')
    if len(wire) > limit:
        raise ValueError(f'compressed XZ exceeds limit ({len(wire)} > {limit})')
    return wire


def decompress(wire, limit):
    """Decode one strict CRC32 XZ stream of at most limit bytes."""
    limit = _limit(limit)
    if not isinstance(wire, (bytes, bytearray, memoryview)):
        raise ValueError('wire input must be bytes')
    wire = bytes(wire)
    if len(wire) < 12 or wire[:6] != STREAM_MAGIC or wire[6] != 0:
        raise ValueError('invalid XZ stream header')
    if wire[7] != CHECK_CRC32:
        raise ValueError('XZ stream must use the CRC32 integrity check')
    decoder = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=MEMORY_LIMIT)
    try:
        raw = decoder.decompress(wire, max_length=limit + 1)
    except lzma.LZMAError as error:
        if 'Memory usage limit' in str(error):
            raise ValueError('XZ decoder exceeds the 16 MiB memory limit') from error
        raise ValueError(f'invalid XZ stream: {error}') from error
    if len(raw) > limit:
        raise ValueError(f'decompressed data exceeds limit ({len(raw)} > {limit})')
    if not decoder.eof:
        raise ValueError('truncated XZ stream')
    if decoder.unused_data:
        raise ValueError('trailing data after XZ stream')
    return raw
