# SPDX-License-Identifier: GPL-2.0-only
"""Check consecutive XRGB pages and KMS timestamps for the isolated replay."""
from dataclasses import dataclass
import re
import struct
from statistics import median

import desktop_report as desktop
from tools.host.checks import require

BLOCK = 480*4
FRAME = BLOCK*854
# At worst each word costs four data bytes plus one span header.
MAX_PACKED = (FRAME//4)*6
LIMIT = 96
CPU_LIMIT = 64


@dataclass(frozen=True)
class Page:
    index: int
    number: int
    at_us: int
    signature: str
    swap: int
    worker_us: int
    dx: int
    grid: int
    total: int
    moving: int
    repeated: int
    read_us: int
    setup_us: int
    paint_us: int
    flip_us: int
    inspect_us: int
    packed: int


def header(row, tag):
    prefix = f'ASTONC-PAGE {tag} '.encode('ascii')
    require(row.startswith(prefix) and row.endswith(b'\n') and len(row) <= 256, 'wrong replay header')
    values = row[len(prefix):-1].split(b' ')
    require(len(values) == 17 and re.fullmatch(b'[a-f0-9]{16}', values[3])
            and all(re.fullmatch(b'0|-?[1-9][0-9]{0,9}', s) for i, s in enumerate(values) if i != 3),
            'bad replay page')
    p = Page(*(v.decode('ascii') if i == 3 else int(v) for i, v in enumerate(values)))
    require(0 <= p.index < LIMIT and 0 < p.number and 0 < p.at_us < 120000000
            and 0 <= p.swap and 0 <= p.worker_us < 2**32 and abs(p.dx) <= 480000
            and p.moving in (0, 1) and p.repeated in (0, 1)
            and 0 <= p.packed <= MAX_PACKED and p.packed % 2 == 0 and (p.packed == 0) == bool(p.repeated)
            and all(0 <= t <= 60000000 for t in (p.read_us, p.setup_us, p.paint_us, p.flip_us, p.inspect_us)),
            'invalid replay timing')
    return p


def signature(frame):
    value = 0xcbf29ce484222325
    for byte in frame:
        value = ((value ^ byte)*0x100000001b3) & 0xffffffffffffffff
    return f'{value:016x}'


def grid(frame):
    value = 2166136261
    total = 0
    for y in range(42, 854, 23):
        for x in range(1, 480, 13):
            pixel, = struct.unpack_from('<I', frame, 4*(y+854*(479-x)))
            value = ((value ^ (pixel & 0xffffff)) * 16777619) & 0xffffffff
            total += (pixel & 255) + ((pixel >> 8) & 255) + ((pixel >> 16) & 255)
    return value, total


def decode(packed, previous):
    """Expand bounded literal, single-color and previous-page spans."""
    require(0 < len(packed) <= MAX_PACKED and len(packed) % 2 == 0, 'wrong encoded size')
    frame = bytearray()
    offset = 0
    while offset < len(packed):
        word, = struct.unpack_from('<H', packed, offset)
        offset += 2
        op, count = divmod(word, 16384)
        start = len(frame)
        stop = start + 4*count
        require(count and stop <= FRAME and op < 3, 'invalid XRGB span')
        if op == 2:
            require(previous is not None and len(previous) == FRAME, 'missing previous page')
            frame.extend(previous[start:stop])
        else:
            end = offset + (4 if op else 4*count)
            require(end <= len(packed), 'short XRGB span')
            frame.extend(packed[offset:end] * (count if op else 1))
            offset = end
    require(len(frame) == FRAME, 'wrong XRGB data size')
    return bytes(frame)


def read_page(stream, tag, page, previous):
    data = bytearray()
    for block, offset in enumerate(range(0, page.packed, BLOCK)):
        row = stream.readline(4096)
        prefix = f'ASTONC-X {tag} {page.index} {block} '.encode('ascii')
        payload = row[len(prefix):-1]
        require(row.startswith(prefix) and row.endswith(b'\n') and len(payload) == 2*min(BLOCK, page.packed-offset)
                and re.fullmatch(b'[0-9a-f]+', payload), 'incomplete XRGB block')
        data.extend(bytes.fromhex(payload.decode('ascii')))
    return decode(data, previous)


def pages(stream, tag):
    prev = data = None
    swap = 0
    for i in range(LIMIT):
        line = stream.readline(257)
        if not line:
            return
        p = header(line, tag)
        require(p.index == i and (not prev or (p.at_us > prev.at_us and p.number == prev.number+1)),
                'missing or unordered KMS page')
        if p.repeated:
            require(prev and prev.signature == p.signature, 'unknown repeated page')
        else:
            data = read_page(stream, tag, p, data)
            require(signature(data) == p.signature, 'different XRGB pixels')
        if p.swap:
            require(p.swap > swap and p.worker_us > 0 and grid(data) == (p.grid, p.total),
                    'original compositor grid differs')
            swap = p.swap
        else:
            require(not any((p.worker_us, p.dx, p.grid, p.total, p.moving)), 'orphan swap evidence')
        require(not p.moving or p.signature not in (desktop.CALC, desktop.HOME),
                'stationary endpoint counted as motion')
        yield p, data
        prev = p
    require(not stream.read(1), 'oversized replay')


def positions(seq):
    """Use distinct intermediate translations of the original application quad."""
    motion = []
    for p in seq:
        if p.moving and 0 < p.dx < 480000 and (not motion or p.dx != motion[-1].dx):
            motion.append(p)
    return motion


def timing(seq):
    """KMS intervals for a checked recording, independent of transfer time."""
    motion = positions(seq)
    gaps = [b.at_us-a.at_us for a, b in zip(motion, motion[1:])]
    require(gaps and min(gaps) > 0, 'no timed application movement')
    return (f'{len(seq)} active pages, {len(motion)} intermediate positions in {sum(gaps)/1000:.1f} ms. '
            f'Median gap {median(gaps)/1000:.1f} ms, longest {max(gaps)/1000:.1f} ms.')


def check(path, tag, stats, *, gpu=False):
    limit = LIMIT if gpu else CPU_LIMIT
    require(path.is_file() and not path.is_symlink()
            and path.stat().st_size <= limit*(256+((MAX_PACKED+BLOCK-1)//BLOCK)*4096)
            and stats['swipe'] == 2, 'expected isolated replay only')
    with path.open('rb') as stream:
        seq = [p for p, _ in pages(stream, tag)]
    require(4 <= len(seq) <= limit and seq[0].signature == desktop.CALC and seq[-1].signature == desktop.HOME
            and seq[-1].number <= stats['flips'] and all(p.swap <= stats['swaps'] for p in seq)
            and sum(bool(p.swap) for p in seq) <= stats['matches'], 'wrong replay endpoints')
    motion = positions(seq)
    require(len(motion) == stats['points'] >= 2 and min(p.dx for p in motion) == stats['min_dx']
            and max(p.dx for p in motion) == stats['max_dx']
            and motion[-1].at_us - motion[0].at_us == stats['elapsed_us']
            and max(b.at_us-a.at_us for a, b in zip(motion, motion[1:])) == stats['gap_us'],
            'different motion samples or active page times')
    return seq
