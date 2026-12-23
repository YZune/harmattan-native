"""Build and independently inspect the bounded boot image used on fajita."""
from dataclasses import dataclass
import gzip
import hashlib
import lzma
import posixpath
import re
import shutil
import stat
import struct
import subprocess
import tempfile
import zlib

PAGE = 4096
LIMIT = 60500000
RAM_LIMIT = 256 * 1024 * 1024
CMDLINE = (b'console=ttyMSM0,115200 console=tty0 rdinit=/init ro quiet loglevel=3 '
           b'panic=10 consoleblank=0')
MAGIC = b'ANDROID!'
TRAILER = 'TRAILER!!!'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def file_sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def padded(data, n):
    return data + bytes(-len(data) % n)


@dataclass(frozen=True)
class Entry:
    mode: int
    data: bytes = b''
    major: int = 0
    minor: int = 0


def valid_name(name):
    return (bool(re.fullmatch(r'[a-zA-Z0-9_.+!%/@, ():~=\-]+', name))
            and all(part not in ('', '.', '..') for part in name.split('/'))
            and len(name) < 512 and name != TRAILER)


class Tree:
    def __init__(self):
        self.rows = {}

    def insert(self, name, item):
        require(valid_name(name), 'invalid path ' + name)
        if '/' in name:
            parent = name.rsplit('/', 1)[0]
            if parent not in self.rows:
                self.directory(parent)
            require(stat.S_ISDIR(self.rows[parent].mode), 'parent is not a directory ' + parent)
        require(name not in self.rows or self.rows[name] == item, 'conflicting entry ' + name)
        self.rows[name] = item

    def directory(self, name, mode=0o755):
        self.insert(name, Entry(stat.S_IFDIR | mode))

    def file(self, name, data, mode=0o644):
        self.insert(name, Entry(stat.S_IFREG | mode, data))

    def link(self, name, target, *, relative=False):
        require(target.startswith('/') and valid_name(target[1:]), 'bad link ' + target)
        if relative:
            require(valid_name(name), 'bad link name '+name)
            target = posixpath.relpath(target[1:], posixpath.dirname(name) or '.')
        self.insert(name, Entry(stat.S_IFLNK | 0o777, target.encode('ascii')))

    def target(self, name):
        # Resolve inside this archive only. A relative target must be
        # the canonical path between two valid entries in the tree.
        raw = self.rows[name].data.decode('ascii')
        if raw.startswith('/'):
            path = raw[1:]
        else:
            parent = posixpath.dirname(name) or '.'
            path = posixpath.normpath(posixpath.join(parent, raw))
            require(valid_name(path) and posixpath.relpath(path, parent) == raw, 'bad relative link '+name)
        require(valid_name(path), 'bad link '+name)
        return path

    def resolve(self, name):
        visited = set()
        while name in self.rows and stat.S_ISLNK(self.rows[name].mode):
            require(name not in visited, 'link cycle ' + name)
            visited.add(name)
            name = self.target(name)
        require(name in self.rows, 'unknown target ' + name)
        return self.rows[name].data

    def manifest(self):
        return {name: dict(mode=oct(e.mode), size=len(e.data), sha256=sha(e.data))
                for name, e in sorted(self.rows.items())}

    def pack(self, *, exclude=None):
        if exclude is not None:
            from build_cache import PRIVATE
        out = bytearray()
        entries = sorted(self.rows.items()) + [(TRAILER, Entry(0))]
        for ino, (name, e) in enumerate(entries, 1):
            if stat.S_ISLNK(e.mode):
                self.resolve(name)
            attrs = (ino, e.mode, 0, 0, 2 if stat.S_ISDIR(e.mode) else 1, 0, len(e.data),
                     0, 0, e.major, e.minor, len(name) + 1, 0)
            header = b'070701' + b''.join(b'%08x' % x for x in attrs)
            start = len(out)
            out += padded(header + name.encode('ascii') + b'\0', 4)
            out += padded(e.data, 4)
            if exclude is not None and name in PRIVATE:
                exclude.append((start, len(out)))
        return padded(bytes(out), 512)


def unpack(data):
    rows, i = {}, 0
    while True:
        require(data[i:i+6] == b'070701' and i + 110 <= len(data), 'bad newc header')
        fields = [int(data[j:j+8], 16) for j in range(i+6, i+110, 8)]
        mode, n, nl = fields[1], fields[6], fields[11]
        end = i + 110 + nl
        require(1 < nl <= 512 and end <= len(data) and data[end-1] == 0, 'bad filename')
        name = data[i+110:end-1].decode('ascii')
        i = (end+3) & ~3
        require(not any(data[end:i]) and i+n <= len(data), 'bad file length')
        require(fields[2:4] == [0, 0] and fields[5] == fields[7] == fields[8] == fields[12] == 0,
                'unexpected owner, time or device')
        payload = data[i:i+n]
        end = i+n
        i = (end+3) & ~3
        require(not any(data[end:i]), 'nonzero data padding')
        if name == TRAILER:
            require(not n and not mode and not any(data[i:]), 'bad trailer')
            return rows
        require(valid_name(name) and name not in rows, 'unsafe or duplicate ' + name)
        rows[name] = Entry(mode, payload, fields[9], fields[10])


def check_dtb(dtb):
    magic, size, offset, names = struct.unpack_from('>IIII', dtb)
    require(magic == 0xd00dfeed and size == len(dtb), 'bad DTB')
    props = {}
    while True:
        op, = struct.unpack_from('>I', dtb, offset)
        offset += 4
        if op == 1 and dtb[offset] == 0:
            offset += 4
        elif op == 3:
            count, key = struct.unpack_from('>II', dtb, offset)
            offset += 8
            name = dtb[names+key:dtb.index(0, names+key)].decode()
            props[name] = dtb[offset:offset+count]
            offset += (count + 3) & ~3
        elif op != 4:
            break
    require(props.get('model') == b'OnePlus 6T\0'
            and b'oneplus,fajita' in props.get('compatible', b'').split(b'\0')
            and props.get('qcom,board-id') == struct.pack('>4I', 8, 0, 18801, 41),
            'not a fajita DTB')


def change_property(dtb, prop, old, new):
    """Change just one pinned property. Do not reserialize the entire tree."""
    check_dtb(dtb)
    require(dtb.count(old) == 1, 'not a unique DTB value')
    p = dtb.index(old)
    op, size, key = struct.unpack_from('>III', dtb, p-12)
    header = list(struct.unpack_from('>10I', dtb))
    names = header[3]
    require(op == 3 and size == len(old) and dtb.startswith(prop+b'\0', names+key)
            and header[1] == names + header[8] and header[2]+header[9] == names
            and header[2] < p < names-len(old), 'unexpected DTB property')
    end = (p+len(old)+3) & ~3
    require(not any(dtb[p+len(old):end]), 'nonzero binding padding')
    replacement = new + bytes(-len(new) % 4)
    delta = len(replacement) - (end-p)
    for i in (1, 3, 9):  # totalsize, off_dt_strings and size_dt_struct
        header[i] += delta
    result = (struct.pack('>10I', *header) + dtb[40:p-8] + struct.pack('>I', len(new)) +
              dtb[p-4:p] + replacement + dtb[end:])
    check_dtb(result)
    return result


def boot_id(kernel, ramdisk):
    d = hashlib.sha1()
    for item in (kernel, ramdisk, b''):
        d.update(item)
        d.update(struct.pack('<I', len(item)))
    return d.digest()


def decompress_ramdisk(data, codec=None):
    if data.startswith(b'\x1f\x8b'):
        require(codec in (None, 'gzip'), 'ramdisk compression mismatch')
        stream = zlib.decompressobj(31)
        try:
            result = stream.decompress(data, RAM_LIMIT)
        except zlib.error as e:
            raise ValueError('invalid gzip stream') from e
        require(stream.eof and not stream.unused_data and not stream.unconsumed_tail,
                'wrong gzip stream length')
    elif data.startswith(b'\xfd7zXZ\x00'):
        require(codec in (None, 'xz'), 'ramdisk compression mismatch')
        stream = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=16*1024*1024)
        try:
            result = stream.decompress(data, max_length=RAM_LIMIT)
        except lzma.LZMAError as e:
            raise ValueError('invalid or oversized xz stream') from e
        require(stream.eof and not stream.unused_data and stream.check == lzma.CHECK_CRC32,
                'wrong xz stream length or integrity check')
    else:
        raise ValueError('unsupported initramfs compression')
    require(len(result) < RAM_LIMIT, 'oversized initramfs')
    return result


def parallel_ramdisk(cpio):
    """One XZ stream, with independent blocks for the build host's workers."""
    import host_resources
    xz = shutil.which('xz')
    require(xz, '--parallel-xz needs the xz command')
    # Keep the same filters, dictionary and integrity check as the default.
    # Ignore XZ_DEFAULTS/XZ_OPT, including any user-set output or codec flags.
    # A single xz thread selects a different encoder and changes the image.
    workers = max(2, host_resources.detect().jobs())
    return subprocess.run([xz, '--format=xz', f'--threads={workers}', '--block-size=24MiB',
                           '--no-adjust', '--check=crc32', '--arm', '--lzma2=preset=6',
                           '--stdout'], input=cpio, stdout=subprocess.PIPE, env={},
                          check=True, timeout=240).stdout


def mydocs_tag(init):
    """An installed image can identify its own header during the unmodified RAM trial."""
    marker = b'MYDOCS-A/'
    if marker not in init:
        return b''
    tags = re.findall(rb'MYDOCS-A/(HT6[A-F0-9]{10})\x00', init)
    require(len(tags) == init.count(marker) == 1, 'invalid MyDocs image tag')
    return tags[0]


def build(tree, vmlinuz, dtb, codec='gzip', *, parallel_xz=False, cache=None,
          kernel_image=None):
    check_dtb(dtb)
    raw = gzip.decompress(vmlinuz) if kernel_image is None else kernel_image
    require(raw[56:60] == b'ARMd', 'missing ARM64 kernel')
    k = vmlinuz + dtb
    require(len(k) + 0x8000 < 0x1000000, 'kernel overlaps initramfs')
    private = [] if cache else None
    cpio = tree.pack(exclude=private)
    require(len(cpio) < RAM_LIMIT, 'unexpected initramfs size')
    require(codec in ('gzip', 'xz'), 'unknown compression')
    require(not parallel_xz or codec == 'xz', '--parallel-xz requires an XZ image')
    if parallel_xz:
        rd = cache.ramdisk(cpio, private) if cache else parallel_ramdisk(cpio)
    elif codec == 'xz':
        # The pinned kernel has RD_XZ and XZ_DEC_ARM. Use CRC32 and the
        # 8 MiB dictionary of preset 6. Almost all executable code is ARM32.
        rd = lzma.compress(cpio, format=lzma.FORMAT_XZ, check=lzma.CHECK_CRC32,
                           filters=[{'id': lzma.FILTER_ARM},
                                    {'id': lzma.FILTER_LZMA2, 'preset': 6}])
    else:
        rd = gzip.compress(cpio, compresslevel=6, mtime=0)
    require(PAGE + len(padded(k, PAGE)) + len(padded(rd, PAGE)) <= LIMIT,
            f'image exceeds experiment size limit ({len(k)} kernel, {len(rd)} ramdisk)')
    header = struct.pack('<8s10I16s512s32s1024s', MAGIC, len(k), 0x8000, len(rd), 0x1000000,
                         0, 0, 0x100, PAGE, 0, 0, mydocs_tag(tree.resolve('init')), CMDLINE, boot_id(k, rd), b'')
    return b''.join(padded(b, PAGE) for b in (header, k, rd))


def verified_tree(data, kernel, codec=None):
    """Validate the envelope and return the exact archive that passed all checks."""
    require(PAGE < len(data) < LIMIT and not len(data) % PAGE, 'wrong image length')
    ks, ka, rs, ra, ss, sa, ta, pg, ver, osver = struct.unpack_from('<10I', data, 8)
    require((data[:8], ka, ra, ss, sa, ta, pg, ver, osver) ==
            (MAGIC, 32768, 0x1000000, 0, 0, 256, PAGE, 0, 0), 'incorrect boot header')
    require(data[64:576].rstrip(b'\0') == CMDLINE
            and not any(data[596:pg]), 'unexpected header fields')
    start = pg + ((ks+pg-1)//pg)*pg
    rd = data[start:start+rs]
    require(data[pg:pg+ks] == kernel and len(rd) == rs and not any(data[pg+ks:start])
            and not any(data[start+rs:]) and len(data)-start-rs < pg, 'kernel or padding changed')
    require(data[576:596] == boot_id(kernel, rd), 'stale boot id')
    cpio = decompress_ramdisk(rd, codec)
    tree = Tree()
    tree.rows = unpack(cpio)
    require(data[48:64] == mydocs_tag(tree.resolve('init')).ljust(16, b'\0'), 'unexpected board field')
    require(tree.pack() == cpio, 'non-canonical initramfs')
    # Give subprocess just one pipe. Multiplexing stdin with two output pipes
    # polls once per PIPE_BUF chunk (512 bytes on Darwin) for the whole archive.
    # Keep the archive in memory and spool only the small, private listings.
    with tempfile.TemporaryFile() as listing, tempfile.TemporaryFile() as errors:
        try:
            subprocess.run(['cpio', '-it'], input=cpio, stdout=listing, stderr=errors, check=True)
        except subprocess.CalledProcessError as error:
            errors.seek(0)
            error.stderr = errors.read()
            raise
        listing.seek(0)
        require(listing.read().decode().splitlines() == sorted(tree.rows), 'cpio listing differs')
    return tree


def verify(data, kernel, tree):
    require(verified_tree(data, kernel).rows == tree.rows, 'initramfs contents changed')
