"""Build and independently inspect the bounded boot image used on fajita."""
import gzip
import hashlib
import lzma
import re
import shutil
import struct
import subprocess
import tempfile
import zlib

from shared import host_resources
from tools.host.checks import file_sha, require, sha
from tools.host.newc import Entry, Tree, padded, unpack, valid_name

PAGE = 4096
LIMIT = 60500000
RAM_LIMIT = 256 * 1024 * 1024
CMDLINE = (b'console=ttyMSM0,115200 console=tty0 rdinit=/init ro quiet loglevel=3 '
           b'panic=10 consoleblank=0')
MAGIC = b'ANDROID!'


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


def boot_board(tree):
    """Only a data-enabled standalone init carries an installation identity."""
    if 'init' not in tree.rows:
        return bytes(16)
    tags = re.findall(rb'PR13-DATA-A/(HT6[A-F0-9]{10})\0', tree.resolve('init'))
    if not tags:
        return bytes(16)
    require(len(tags) == 1 and b'CLOCK source=seed' in tree.resolve('init'), 'unexpected persistence tag')
    return tags[0].ljust(16, b'\0')


def build(tree, vmlinuz, dtb, codec='gzip', *, parallel_xz=False, cache=None,
          kernel_image=None):
    check_dtb(dtb)
    raw = gzip.decompress(vmlinuz) if kernel_image is None else kernel_image
    require(raw[56:60] == b'ARMd', 'missing ARM64 kernel')
    k = vmlinuz + dtb
    require(len(k) + 0x8000 < 0x1000000, 'kernel overlaps initramfs')
    if cache:
        from build_cache import PRIVATE
        cpio, private = tree.pack_with_spans(PRIVATE)
    else:
        cpio = tree.pack()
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
                         0, 0, 0x100, PAGE, 0, 0, boot_board(tree), CMDLINE, boot_id(k, rd), b'')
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
    require(data[48:64] == boot_board(tree), 'unexpected board field')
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
