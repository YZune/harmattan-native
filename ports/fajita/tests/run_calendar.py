#!/usr/bin/env python3
"""Offline rehearsal for a future Notes and Calendar store. No device or user data.

Two in-memory records model writes separated by durability barriers. The
only optional input is the exact factory ext4. This file is never packaged.
"""
import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import struct
import subprocess
import sys
import tempfile

PORT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PORT))
from image import file_sha, require

FACTORY_DB = '791ad65d1e20aa6307178a95b33e2014dd7049640c569f1ca2989475cf2f8753'
HEADER = struct.Struct('<8sQI32s')
PAGE = 4096
LIMIT = 16 * 1024**2


def seed(rootfs):
    if rootfs is None:
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('CREATE TABLE Components(ComponentId INTEGER PRIMARY KEY, Type TEXT, '
                       'Description TEXT, DateDeleted INTEGER)')
            return db.serialize()
    rootfs = rootfs.resolve(strict=True)
    pinned = json.loads((PORT/'inputs.json').read_bytes())['retail_rootfs']
    require(rootfs.is_file() and file_sha(rootfs) == pinned, 'need the exact PR1.3 factory ext4')
    with tempfile.TemporaryDirectory() as work:
        subprocess.run([os.environ.get('HARMATTAN_DEBUGFS', 'debugfs'), '-R',
                        'dump /etc/skel/.calendar/db seed', rootfs], cwd=work, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60)
        data = (Path(work)/'seed').read_bytes()
        require(sha256(data).hexdigest() == FACTORY_DB, 'wrong factory calendar seed')
        return data


def snapshot(db):
    # Use SQLite backup instead of copying the main file out of a live transaction.
    require(not db.in_transaction, 'pending write transaction')
    with closing(sqlite3.connect(':memory:')) as copy:
        db.backup(copy)
        return copy.serialize()


def contents(data):
    with closing(sqlite3.connect(':memory:')) as db:
        db.deserialize(data)
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA query_only=ON')
        require(db.execute('PRAGMA quick_check').fetchall() == [('ok',)], 'broken SQLite snapshot')
        return db.execute('SELECT Type,Description FROM Components WHERE DateDeleted=0 '
                          'ORDER BY ComponentId').fetchall()


def header(sequence, data):
    prefix = HEADER.pack(b'6TCAL001', sequence, len(data), bytes.fromhex(FACTORY_DB))
    return (prefix + sha256(prefix + data).digest()).ljust(PAGE, b'\0')


def recover(records):
    found = {}
    for index, record in enumerate(records):
        if len(record) < PAGE:
            continue
        _, seq, size, _ = HEADER.unpack_from(record)
        if not seq or seq % 2 != index or not 0 < size <= LIMIT or len(record) < PAGE + size:
            continue
        data = bytes(record[PAGE:PAGE+size])
        if record[:PAGE] != header(seq, data):
            continue
        try:
            found[seq] = contents(data)
        except (sqlite3.Error, ValueError):
            continue
    require(found, 'no complete record, keep the originals for recovery')
    seq = max(found)
    return seq, found[seq]


def checkpoint(records, seq, data):
    """Each yield models an interruption point. Invalidate the old marker first."""
    require(len(records) == 2 and 0 < len(data) <= LIMIT and seq > 0, 'invalid size or generation')
    dest = records[seq % 2]
    require(len(dest) >= PAGE + len(data), 'insufficient space')
    if any(any(buf[:PAGE]) for buf in records):
        require(seq == recover(records)[0] + 1, 'must retain latest valid record')
    else:
        require(seq == 1, 'missing previous generation')
    contents(data)
    dest[:PAGE] = bytes(PAGE)
    yield 'invalidate'
    half = len(data)//2
    dest[PAGE:PAGE+half] = data[:half]
    yield 'partial data'
    dest[PAGE+half:PAGE+len(data)] = data[half:]
    yield 'complete data'
    stamp = header(seq, data)
    dest[:HEADER.size] = stamp[:HEADER.size]
    yield 'partial marker'
    dest[:PAGE] = stamp
    yield 'commit'


def exercise(factory):
    require(not contents(factory), 'nonempty seed')
    notes = [('Journal', '合成备忘'), ('Event', 'Synthetic appointment')]
    operations = 'INSERT INTO Components(Type,Description,DateDeleted) VALUES (?,?,0)'
    with closing(sqlite3.connect(':memory:')) as db:
        db.deserialize(factory)
        db.execute(operations, notes[0])
        db.commit()
        one = snapshot(db)
        db.execute(operations, notes[1])
        try:
            snapshot(db)
        except ValueError:
            pass
        else:
            raise ValueError('accepted a pending write')
        db.commit()
        two = snapshot(db)
        db.execute('UPDATE Components SET DateDeleted=1 WHERE Type=?', ('Journal',))
        db.commit()
        three = snapshot(db)

    n = PAGE + max(map(len, (one, two, three)))
    records = [bytearray(n), bytearray(n)]
    list(checkpoint(records, 1, one))
    require(recover(records) == (1, notes[:1]), 'first snapshot')
    for seq, data, previous, expected in [(2, two, notes[:1], notes), (3, three, notes, notes[1:])]:
        for step in checkpoint(records, seq, data):
            want = (seq, expected) if step == 'commit' else (seq-1, previous)
            require(recover(records) == want, 'wrong state after '+step)
    for bad in (0, 8, 16, HEADER.size, PAGE-1, PAGE, PAGE+len(three)-1):
        records[1][bad] ^= 1
        require(recover(records) == (2, notes), 'corrupt record selected')
        records[1][bad] ^= 1
    before = [bytes(record) for record in records]
    for seq, data in ((4, bytes(n)), (3, two), (5, two)):
        try:
            list(checkpoint(records, seq, data))
        except ValueError:
            pass
        else:
            raise ValueError('accepted an invalid update')
        require(records == before, 'records changed on a rejected update')
    for record in records:
        record[0] ^= 1
    try:
        recover(records)
    except ValueError:
        return
    raise ValueError('invalid records must stop recovery')


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rootfs', type=Path, help='use only the locked, factory-empty seed')
    args = parser.parse_args()
    exercise(seed(args.rootfs))
    print('Verified simulated calendar recovery with', 'PR1.3 factory seed' if args.rootfs else 'synthetic schema')
