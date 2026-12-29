"""Bounded, independently authenticated pages of a byte-exact, sparse PR1.3 image."""
from hashlib import sha256
import os
import struct
import zlib

from tools.host import host_work
from tools.host.checks import require

PAGE = 4 << 20
SIZE = 4 << 30
WIRE_LIMIT = 1280 << 20
LENGTH = struct.Struct('<I')
RECORD = struct.Struct('<I32s32s')
ZERO = bytes(PAGE)


def pages(stream, count):
    for _ in range(count):
        data = stream.read(PAGE)
        require(len(data) == PAGE, 'short retail filesystem')
        yield data
    require(not stream.read(1), 'trailing retail filesystem data')


def pack(source, target, pin, *, size=SIZE):
    """Only publish a new local file after checking the uncompressed source."""
    require(source.stat().st_size == size and size > 0 and size % PAGE == 0, 'invalid retail size')
    digest = sha256()
    with host_work.session(target.parent) as work:
        pending = work/'layer'
        with source.open('rb') as original, pending.open('xb') as output:
            os.fchmod(output.fileno(), 0o600)
            for raw in pages(original, size // PAGE):
                digest.update(raw)
                wire = zlib.compress(raw, 3) if raw != ZERO else b''
                output.write(LENGTH.pack(len(wire)))
                output.write(wire)
            require(digest.hexdigest() == pin and output.tell() <= WIRE_LIMIT,
                    'wrong original filesystem or exceeds RAM layer budget')
        os.link(pending, target)


def inspect(stream, pin, *, size=SIZE):
    """Derive the loader plan exclusively from the pinned, decoded original."""
    require(size > 0 and size % PAGE == 0, 'invalid layer size')
    plan = bytearray()
    digest, transport = sha256(), sha256()
    length = written = 0
    for _ in range(size // PAGE):
        header = stream.read(LENGTH.size)
        require(len(header) == LENGTH.size, 'truncated layer header')
        n, = LENGTH.unpack(header)
        length += LENGTH.size + n
        require(n <= PAGE + 65536 and length <= WIRE_LIMIT, 'layer exceeds wire budget')
        wire = stream.read(n)
        require(len(wire) == n, 'truncated retail page')
        transport.update(header)
        transport.update(wire)
        if n:
            decoder = zlib.decompressobj()
            try:
                raw = decoder.decompress(wire, PAGE+1)
            except zlib.error as error:
                raise ValueError('bad retail compression') from error
            require(len(raw) == PAGE and decoder.eof and not decoder.unused_data and
                    not decoder.unconsumed_tail and raw != ZERO, 'invalid compressed retail page')
            written += PAGE
        else:
            raw = ZERO
        digest.update(raw)
        plan += RECORD.pack(n, sha256(wire).digest(), sha256(raw).digest())
    require(not stream.read(1) and digest.hexdigest() == pin, 'wrong retail layer identity')
    return bytes(plan), dict(bytes=length, sha256=transport.hexdigest(), retail_sha256=pin,
                             raw_bytes=size, nonempty_page_bytes=written, page_bytes=PAGE,
                             plan_sha256=sha256(plan).hexdigest())
