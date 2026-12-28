"""One-use, paired RAM readback of exactly two partitions and the boot GPT.
No user-selected partition names, no mount, no raw block device on the host.
"""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import select
import shutil
import struct
import subprocess
import termios
import time
import tty
import zlib

from shared import host_work
import receiver
from image import file_sha, require, sha
from rom import BOOT_CAPACITY, CAPACITY

PAGE = 4096
CHUNK = 32768
ENTRIES = 96
GPT = PAGE*2 + ENTRIES*128
SIZES = {'boot_a': BOOT_CAPACITY, 'system_b': CAPACITY}
INITIAL = {'current-slot': 'a'} | {k+':'+slot: value for slot in 'ab' for k, value in (
    ('slot-retry-count', '7'), ('slot-successful', 'no'), ('slot-unbootable', 'no'))}
RESIDENT = INITIAL | {'slot-successful:a': 'yes'}


def backup_attribute(ab):
    require(ab in (INITIAL, RESIDENT), 'unexpected backup slot state')
    return 127 if ab == RESIDENT else 63


def private_file(path, length):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size == length and
            not path.stat().st_mode & 0o077 and path.stat().st_nlink == 1, 'unsafe or incomplete '+path.name)
    return path


def preflight(build, meta, profile, out):
    host_work.durable(build, out)
    backup_attribute(profile['ab'])
    require(profile.get('rescue_copy') == meta['rescue_copy'] and
            file_sha(private_file(build/'one-use.key', 32)) == meta['rescue_copy'],
            'unexpected rescue profile or key')
    require(out and not out.exists() and not out.is_symlink() and out.parent.is_dir() and
            shutil.disk_usage(out.parent).free > sum(SIZES.values()) + (1 << 30), 'need new private rescue storage')


def boot_table(data, *, expected_a=63):
    """Validate two independent headers against the common entry table.
    Intentionally specific to the paired phone and its 96 x 128 layout.
    """
    require(len(data) == GPT, 'wrong GPT receipt length')
    entries = data[2*PAGE:]
    last, bounds = None, None
    for i in range(2):
        h = data[i*PAGE:(i+1)*PAGE]
        sig, revision, size, crc, reserved, here, other, low, high, guid, start, count, stride, checksum = \
            struct.unpack_from('<8sIIIIQQQQ16sQIII', h)
        if not i:
            last = other
            bounds = (low, high, guid)
        require(sig == b'EFI PART' and revision == 65536 and size == 92 and not reserved and
                crc == zlib.crc32(h[:16]+bytes(4)+h[20:92]) and checksum == zlib.crc32(entries) and
                count == ENTRIES and stride == 128 and (low, high, guid) == bounds and any(guid) and
                6 <= low < high < last-4 < (1 << 28) and
                (here, other) == ((last, 1) if i else (1, last)) and
                start in ((last-4, last-3) if i else (2,)), 'invalid GPT header, bounds or checksum')
    ranges = []
    slots = {}
    for i in range(ENTRIES):
        entry = entries[i*128:(i+1)*128]
        if entry[:16] == bytes(16):
            continue
        lo, hi = struct.unpack_from('<QQ', entry, 32)
        require(low <= lo <= hi <= high and all(hi < l or lo > r for l, r in ranges), 'overlapping GPT extents')
        ranges.append((lo, hi))
        for name, expected in (('boot_a', expected_a), ('boot_b', 58)):
            if entry[56:] == name.encode('utf-16le').ljust(72, b'\0'):
                require(name not in slots and (hi-lo+1)*PAGE == BOOT_CAPACITY and entry[54] == expected,
                        'wrong boot slot or attributes')
                slots[name] = i
    require(set(slots) == {'boot_a', 'boot_b'}, 'missing boot pair')
    return slots


def original_table_digest(data):
    """Compare an accepted A snapshot to its initial installation, in memory only."""
    slots = boot_table(data, expected_a=127)
    require(slots == {'boot_a': 10, 'boot_b': 38}, 'unexpected boot partition positions')
    original = bytearray(data)
    original[2*PAGE + slots['boot_a']*128 + 54] = 63
    checksum = zlib.crc32(original[2*PAGE:])
    for base in (0, PAGE):
        struct.pack_into('<I', original, base+88, checksum)
        struct.pack_into('<I', original, base+16, 0)
        struct.pack_into('<I', original, base+16, zlib.crc32(original[base:base+92]))
    boot_table(original)
    return sha(original)


@contextmanager
def connect(meta):
    """Wait for one specific paired ACM child. Never reconnect after I/O starts."""
    stop = time.monotonic() + 46
    while time.monotonic() < stop:
        tree = subprocess.check_output(['/usr/sbin/ioreg', '-p', 'IOService', '-r',
             '-c', 'IOUSBHostDevice', '-l', '-w0', '-d', '12'], text=True, errors='replace', timeout=5)
        candidates = set(receiver.ports(tree, meta['usb_id']))
        require(len(candidates) <= 1, 'ambiguous rescue port')
        if candidates:
            fd = os.open(candidates.pop(), os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
            try:
                tty.setraw(fd, termios.TCSANOW)
                yield fd
            finally:
                os.close(fd)
            return
        time.sleep(.35)
    raise TimeoutError('no paired rescue port')


class Channel:
    def __init__(self, fd, duration=1760, wait=10):
        self.fd = fd
        self.wait = wait
        self.stop = time.monotonic()+duration
        self.buf = bytearray()

    def receive(self, size):
        while len(self.buf) < size:
            remain = min(self.stop - time.monotonic(), self.wait)
            require(remain > 0 and select.select([self.fd], [], [], remain)[0],
                    f'rescue input stalled after {len(self.buf)} of {size} bytes')
            try:
                block = os.read(self.fd, CHUNK)
            except BlockingIOError:
                continue
            require(block, 'rescue stream ended early')
            self.buf.extend(block)
        b = bytes(self.buf[:size])
        del self.buf[:size]
        return b

    def send(self, data):
        view = memoryview(data)
        while view:
            remain = min(self.stop - time.monotonic(), 15)
            require(remain > 0 and select.select([], [self.fd], [], remain)[1], 'rescue output timeout')
            try:
                wrote = os.write(self.fd, view[:CHUNK])
            except BlockingIOError:
                continue
            require(wrote, 'rescue port closed')
            view = view[wrote:]

    def line(self):
        data = bytearray()
        while len(data) < 180:
            data.extend(self.receive(1))
            if data.endswith(b'\n'):
                return data[:-1].decode('ascii')
        raise ValueError('unrecognized rescue banner')


def read_payload(port, length):
    packets = []
    for pos in range(0, length, 480):
        packets.append(port.receive(min(length-pos, 480)))
        port.send(b'\3')
    return b''.join(packets)


def copy_image(port, path, size):
    require(size > 0 and size % CHUNK == 0, 'unaligned rescue copy')
    digest = hashlib.sha256()
    zero = bytes(CHUNK)
    ff = b'\xff'*CHUNK
    with path.open('xb') as out:
        for off in range(0, size, CHUNK):
            seq, flag, crc = struct.unpack('<III', port.receive(12))
            require(seq == off//CHUNK and flag in (0, 1, 2) and (flag == 1 or crc == 0),
                    f'invalid rescue frame at {off}')
            if not flag:
                out.seek(CHUNK, os.SEEK_CUR)
                digest.update(zero)
            elif flag == 2:
                out.write(ff)
                digest.update(ff)
            else:
                block = read_payload(port, CHUNK)
                require(zlib.crc32(block) == crc, f'bad rescue data at {off}')
                out.write(block)
                digest.update(block)
            port.send(struct.pack('<I', seq+1))
            if off and not off % (128 << 20):
                print(path.stem, off >> 20, 'MiB checked', flush=True)
        out.truncate(size)
        out.flush()
        os.fsync(out.fileno())
    require(digest.hexdigest().encode() == port.receive(64) and
            file_sha(private_file(path, size)) == digest.hexdigest(), 'incomplete or corrupt '+path.name)
    return digest.hexdigest()


def listen(build, meta, out, utc, ab):
    host_work.durable(build, out)
    key = private_file(build/'one-use.key', 32).read_bytes()
    require(sha(key) == meta['rescue_copy'], 'incorrect private rescue key')
    with connect(meta) as fd:
        port = Channel(fd)
        port.send(key)
        banner = re.fullmatch(r'RESCUE/4 '+re.escape(meta['run_id'])+r' (\d{10}) ([a-f0-9]{64})', port.line())
        require(banner and utc <= int(banner[1]) <= utc+60, 'incorrect rescue run or timestamp')
        table = read_payload(port, 2*PAGE)+read_payload(port, GPT-2*PAGE)
        require(sha(table) == banner[2], 'changed GPT stream')
        boot_table(table, expected_a=backup_attribute(ab))
        with (out/'boot.gpt').open('xb') as f:
            f.write(table)
            f.flush()
            os.fsync(f.fileno())
        port.send(b'\2')
        print('Verified redundant GPT and both slot flags', flush=True)
        digests = {'boot.gpt': sha(table)}
        for name, size in SIZES.items():
            digests[name+'.img'] = copy_image(port, out/(name+'.img'), size)
            print(name, 'readback verified at both ends', flush=True)
        require(port.line() == 'COPY COMPLETE' and not port.buf, 'copy did not complete')
        port.send(b'\1')
        with (out/'digests.json').open('x') as f:
            json.dump(dict(run_id=meta['run_id'], utc=utc, sha256=digests), f, indent=2)


def verify_backup(build, out, *, expected=None):
    """Check the local files independently after the paired return, or before recovery."""
    import paired_boot
    import verify
    import clock_image
    meta = verify.check_build(build)
    if expected is not None:
        import linux739
        require(linux739.same_kernel(meta, expected), 'rescue copy kernel differs from candidate')
    profile = json.loads((build/'profile.json').read_bytes())
    paired_boot.check_target(profile, meta, panel=True)
    request = json.loads((out/'request.json').read_bytes())
    back = json.loads((out/'return.json').read_bytes())
    receipt = json.loads((out/'digests.json').read_bytes())
    attr = backup_attribute(profile['ab'])
    require(meta.get('rescue_copy') and
            (build/'rescue-requested').read_text() == meta['sha256']+'\n' and
            meta['run_id'] == receipt['run_id'] == request['run_id'] and receipt['utc'] == request['host_utc'] and
            request['sha256'] == meta['sha256'] == back['image'] and request['before'] == back['before'] and
            1 <= back['elapsed'] <= 1865 and
            sha(clock_image.stamp((build/'boot.img').read_bytes(), receipt['utc'])) == request['boot_sha256'],
            'unmatched rescue backup and device return')
    for row in ('before', 'after'):
        paired_boot.validate_phone(profile, back[row])
    paths = {'boot.gpt': GPT} | {name+'.img': size for name, size in SIZES.items()}
    require(receipt['sha256'] == {name: file_sha(private_file(out/name, size)) for name, size in paths.items()},
            'rescue files changed')
    boot_table((out/'boot.gpt').read_bytes(), expected_a=attr)
    with (out/'boot_a.img').open('rb') as f:
        h = f.read(PAGE)
    with (out/'system_b.img').open('rb') as f:
        sig = f.read(PAGE)
    require(h[:8] == b'ANDROID!' and struct.unpack_from('<II', h, 36) == (PAGE, 0)
            and (sig.startswith(b'HARMATTAN-6T/1 system_b 2998927360 ') if attr == 127 else
                 sig[1080:1082] == b'\x53\xef'), 'wrong original boot or filesystem signature')
    return receipt['sha256']
