"""Private, content-addressed build intermediates for the paired offline desktop."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import threading
import zlib

from shared import host_resources, host_work
from image import file_sha, require, sha, padded

BLOCK = 24 * 1024**2
# Split around the only records containing the phone/run identity. Never
# persist those blocks or allow a size change there to shift every other hit.
PRIVATE = ('init', 'var/lib/dbus/machine-id', 'etc/hot-time', 'etc/live-auth')


@dataclass(frozen=True)
class Library:
    """An explicit link input already present in the in-memory filesystem."""
    path: Path
    data: bytes


def link_command(command, *, write):
    """Preserve the original recipe and stage only libraries the linker will open."""
    args = []
    libraries = {}
    for arg in command:
        if isinstance(arg, Library):
            require(libraries.setdefault(arg.path, arg.data) == arg.data,
                    'different libraries at '+str(arg.path))
            arg = arg.path
        args.append(str(arg))
    if write:
        # Different architectures can use the same basename in successive links.
        for path, data in libraries.items():
            if not path.exists() or path.read_bytes() != data:
                path.write_bytes(data)
    return args


def checksum(data):
    return struct.pack('<I', zlib.crc32(data))


def join_blocks(streams):
    """Join single-block XZ streams by rebuilding only the index and footer.

    Linux consumes one stream. The entries are already encoded VLIs, and
    both lengths are positive so their final bytes cannot be zero padding.
    The usual image round trip checks every expanded byte before publication.
    """
    require(0 < len(streams) < 128, 'wrong number of cached XZ blocks')
    header = streams[0][:12]
    require(header[:8] == b'\xfd7zXZ\x00\x00\x01' and header[8:] == checksum(header[6:8]),
            'invalid XZ header')
    blocks = [header]
    index = bytearray((0, len(streams)))
    for data in streams:
        size = 4*(1+struct.unpack_from('<I', data[-8:])[0])
        require(data[:12] == header and data[-4:] == b'\x00\x01YZ' and
                data[-12:-8] == checksum(data[-8:-2]) and 8 <= size <= 28 and len(data) > 24+size,
                'invalid XZ block footer')
        entry = data[-12-size:-12]
        require(entry[:2] == b'\x00\x01' and entry[-4:] == checksum(entry[:-4]),
                'expected a single XZ block')
        index.extend(entry[2:-4].rstrip(b'\0'))
        blocks.append(data[12:-12-size])
    records = padded(bytes(index), 4)
    footer = struct.pack('<I', len(records)//4)+header[6:8]
    return b''.join([*blocks, records, checksum(records), checksum(footer), footer, b'YZ'])


OBJECT = re.compile(r'(compiler|hardware|xz)-([0-9a-f]{64})')


def seal(code, data):
    digest = hashlib.sha256(code.encode())
    digest.update(data)
    return digest.digest()


def check_hardware(wire, raw):
    """Check the entire gzip stream without allocating another desktop payload."""
    stream = zlib.decompressobj(31)
    chunk = 1 << 20
    encoded, expected = memoryview(wire), memoryview(raw)
    offset = 0
    for start in range(0, len(encoded), chunk):
        pending = encoded[start:start+chunk]
        while pending:
            block = stream.decompress(pending, chunk)
            require(not stream.unused_data and block == expected[offset:offset+len(block)],
                    'cached hardware extension changed')
            offset += len(block)
            pending = stream.unconsumed_tail
    require(stream.eof and offset == len(raw), 'cached hardware extension changed')


class Cache:
    def __init__(self, directory, *, limit=1 << 30):
        require(type(limit) is int and limit >= 0, 'invalid cache budget')
        self.limit = limit
        self.stats = Counter()
        self.lock = threading.Lock()
        self.tools = None
        if not limit:
            return
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        host_work.private(directory, directory=True)
        self.legacy = directory.resolve()
        # The pre-quota layout stays read-only. Never evict old builds,
        # downloads, captures, or arbitrary objects in the caller's directory.
        self.root = self.legacy/'.harmattan-cache'
        self.root.mkdir(mode=0o700, exist_ok=True)
        self.identity = host_work.private(self.root, directory=True)
        with self.writer():
            self.trim(0)

    @contextmanager
    def writer(self):
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            require(os.path.samestat(self.identity, os.fstat(fd)), 'replaced cache directory')
            yield
        finally:
            os.close(fd)

    def trim(self, incoming):
        # Readers hold an open fd, so unlinking an old object cannot truncate
        # an in-flight hit. Only this writer can be publishing a pending file.
        candidates = []
        total = incoming
        for path in self.root.iterdir():
            pending = path.name.startswith('.pending-')
            match = OBJECT.fullmatch(path.name.removeprefix('.pending-'))
            if not match:
                continue
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                continue
            if pending:
                if info.st_nlink == 1 or (info.st_nlink == 2 and
                        os.path.samestat(info, (self.root/match[0]).lstat())):
                    path.unlink()
                continue
            total += info.st_size
            candidates.append((info.st_mtime_ns, path, info, match[2]))
        for _, path, info, code in sorted(candidates):
            if total <= self.limit:
                break
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as stream:
                current = os.fstat(fd)
                require(os.path.samestat(info, current) and current.st_nlink == 1 and
                        current.st_size == info.st_size > 32, 'unsafe cache eviction')
                expected = stream.read(32)
                digest = hashlib.sha256(code.encode())
                for block in iter(lambda: stream.read(1 << 20), b''):
                    digest.update(block)
                require(expected == digest.digest() and os.path.samestat(current, path.lstat()),
                        'changed cache entry, refusing eviction')
                path.unlink()
                total -= info.st_size
                self.stats['evicted'] += 1
        require(total <= self.limit, 'cannot meet cache budget')

    def publish(self, name, code, data):
        size = len(data)+32
        if size > self.limit:
            return
        # A large single-use pack can evict every compiler and XZ object
        # and then itself be evicted by the next XZ chunk.
        if name.startswith('hardware-') and size*3 > self.limit*2:
            with self.lock:
                self.stats['hardware_bypass'] += 1
            return
        with self.writer():
            path = self.root/name
            if path.exists() or path.is_symlink():
                return
            self.trim(size)
            pending = self.root/('.pending-'+name)
            fd = os.open(pending, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            try:
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(seal(code, data))
                    stream.write(data)
                os.link(pending, path)
            finally:
                pending.unlink()

    def read(self, name, code, kind, limit):
        if not self.limit:
            return None
        for parent in (self.root, self.legacy):
            try:
                fd = os.open(parent/name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            except FileNotFoundError:
                continue
            with os.fdopen(fd, 'rb') as stream:
                info = os.fstat(fd)
                require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and
                        not info.st_mode & 0o077 and 32 < info.st_size <= limit+32,
                        'invalid '+kind+' cache entry')
                digest = stream.read(32)
                data = stream.read(info.st_size-32)
                require(len(data) == info.st_size-32 and not stream.read(1) and seal(code, data) == digest,
                        'corrupt '+kind+' cache entry')
                if parent == self.root and info.st_nlink == 1:
                    try:
                        os.utime(fd)
                    except FileNotFoundError:
                        # HFS+ may reject futimes after another writer evicts
                        # this open inode. Its bytes already passed the seal.
                        if os.fstat(fd).st_nlink:
                            raise
                return data

    def get(self, kind, key, limit, produce):
        require(kind in ('compiler', 'hardware', 'xz'), 'unknown cache type')
        code = sha(json.dumps(['fajita-cache-1', kind, key], sort_keys=True).encode())
        name = kind+'-'+code
        data = self.read(name, code, kind, limit)
        if data is None:
            data = produce()
            require(0 < len(data) <= limit, 'oversized '+kind+' cache entry')
            self.publish(name, code, data)
            outcome = 'miss'
        else:
            outcome = 'hit'
        with self.lock:
            self.stats[kind+'_'+outcome] += 1
        return data

    def hardware(self, raw, limit, compressor=None):
        key = ['libdeflate-11', sha(raw)] if compressor else ['gzip-6', zlib.ZLIB_RUNTIME_VERSION, sha(raw)]
        wire = self.get('hardware', key, limit, lambda: compressor(raw, limit) if compressor else
                        gzip.compress(raw, compresslevel=6, mtime=0))
        check_hardware(wire, raw)
        return wire

    def ramdisk(self, cpio, excluded):
        xz = shutil.which('xz')
        require(xz, '--parallel-xz needs the xz command')
        program = file_sha(Path(xz))
        args = ['--format=xz', '--threads=1', '--no-adjust', '--check=crc32', '--arm',
                '--lzma2=preset=6', '--stdout']

        def encode(task):
            start, end, private = task
            chunk = cpio[start:end]

            def run():
                return subprocess.run([xz, *args], input=chunk, stdout=subprocess.PIPE, env={},
                                      check=True, timeout=240).stdout
            if private:
                return run()
            return self.get('xz', [program, args, sha(chunk)], BLOCK+65536, run)

        tasks = []
        offset = 0
        for start, end in [*excluded, (len(cpio), len(cpio))]:
            require(offset <= start <= end <= len(cpio), 'invalid RAM cache boundaries')
            tasks.extend((i, min(i+BLOCK, start), False) for i in range(offset, start, BLOCK))
            if end > start:
                tasks.append((start, end, True))
            offset = end
        with ThreadPoolExecutor(max_workers=host_resources.detect().jobs()) as pool:
            return join_blocks(list(pool.map(encode, tasks)))

    def compile(self, command, out, scratch):
        """Cache only the local toolchain's explicit -nostdlib links and Qt objects.

        Reprocess all includes on every invocation. The link recipe has no library
        search paths. Hash each explicit library or CRT input before looking it up.
        """
        args = link_command(command, write=False)
        if self.tools is None:
            linker = subprocess.check_output([args[0], '-print-prog-name=ld.lld'], text=True).strip()
            paths = [shutil.which(tool) for tool in (args[0], linker)]
            require(all(paths), 'build cache needs the Clang and LLD executables')
            self.tools = [file_sha(Path(path)) for path in paths]
        inputs = []
        sources = []
        preprocessing = []
        recipe = []
        for item, arg in zip(command, args, strict=True):
            # The per-boot macros are passed to multiple programs but used
            # only by init. Any expansion still changes the preprocessed text.
            if not arg.startswith(('-DRUN_ID=', '-DDEVICE_ID=')):
                recipe.append(arg.replace(str(scratch), '$scratch'))
            if isinstance(item, Library):
                inputs.append(sha(item.data))
            elif arg.startswith('-') or not Path(arg).is_file() or arg == args[0]:
                preprocessing.append(arg)
            elif Path(arg).suffix in ('.S', '.c', '.cpp'):
                sources.append(arg)
                preprocessing.append(arg)
                inputs.append(file_sha(Path(arg)))
            else:
                inputs.append(file_sha(Path(arg)))
        if sources:
            expanded = subprocess.check_output([*preprocessing, '-E', '-P', '-Qunused-arguments'])
            inputs.append(sha(expanded))
        key = [self.tools, out.name, recipe, inputs]

        def validate(data):
            require(data.startswith(b'\x7fELF') and not any(
                arg.split('=', 1)[1].strip('"').encode() in data
                for arg in args if arg.startswith(('-DRUN_ID=', '-DDEVICE_ID='))),
                'bad or session-specific compiler output')
            return data

        def run():
            subprocess.run([*link_command(command, write=True), '-o', out], check=True)
            return validate(out.read_bytes())

        data = validate(self.get('compiler', key, 16*1024**2, run))
        if not out.exists():
            out.write_bytes(data)
        else:
            require(out.read_bytes() == data, 'inconsistent build output')
