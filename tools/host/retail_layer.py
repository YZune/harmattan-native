"""Bounded, independently authenticated pages of a byte-exact, sparse PR1.3 image."""
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import zlib

from tools.host import host_work
from tools.host.checks import file_sha, require

PAGE = 4 << 20
SIZE = 4 << 30
MAX_PAGES = SIZE // PAGE
WIRE_LIMIT = 1280 << 20
HEADROOM_PAGES = 2  # 8 MiB headroom when aligning a trimmed ext4 to 4 MiB pages.
LENGTH = struct.Struct('<I')
RECORD = struct.Struct('<I32s32s')
ZERO = bytes(PAGE)
DEFAULT_EXCLUDED_GAMES = ('opt/realgolf2011', 'opt/gof2', 'opt/ea-mobile-nfsshift')


def find_e2fsprogs_tool(name: str) -> str:
    """Resolve an e2fsprogs binary without hardcoding a single host layout."""
    configured = os.environ.get('HARMATTAN_E2FSPROGS')
    if configured:
        candidate = Path(configured)/name
        require(candidate.is_file() and os.access(candidate, os.X_OK),
                f'missing e2fsprogs tool {candidate}')
        return str(candidate)
    if name == 'debugfs' and os.environ.get('HARMATTAN_DEBUGFS'):
        return os.environ['HARMATTAN_DEBUGFS']
    found = shutil.which(name)
    if found:
        return found
    for prefix in ('/opt/homebrew/opt/e2fsprogs/sbin', '/usr/local/opt/e2fsprogs/sbin'):
        candidate = Path(prefix)/name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    raise ValueError(f'missing e2fsprogs tool {name}; install e2fsprogs or set HARMATTAN_E2FSPROGS')


def pages(stream, count):
    for _ in range(count):
        data = stream.read(PAGE)
        require(len(data) == PAGE, 'short retail filesystem')
        yield data
    require(not stream.read(1), 'trailing retail filesystem data')


def _pack_stream(source: Path, target: Path, expected_sha256: str, size: int) -> dict:
    require(size > 0 and size % PAGE == 0 and 1 <= size // PAGE <= MAX_PAGES,
            'invalid retail image size')
    digest = sha256()
    transport = sha256()
    plan = bytearray()
    written = 0
    with host_work.session(target.parent) as work:
        pending = work/'layer'
        with source.open('rb') as original, pending.open('xb') as output:
            os.fchmod(output.fileno(), 0o600)
            for raw in pages(original, size // PAGE):
                digest.update(raw)
                wire = zlib.compress(raw, 3) if raw != ZERO else b''
                header = LENGTH.pack(len(wire))
                output.write(header)
                output.write(wire)
                transport.update(header)
                transport.update(wire)
                if wire:
                    written += PAGE
                plan += RECORD.pack(len(wire), sha256(wire).digest(), sha256(raw).digest())
                require(output.tell() <= WIRE_LIMIT, 'exceeds RAM layer budget')
            require(digest.hexdigest() == expected_sha256, 'wrong original filesystem digest')
            total = output.tell()
        os.link(pending, target)
    return dict(
        bytes=total,
        sha256=transport.hexdigest(),
        raw_bytes=size,
        page_count=size // PAGE,
        nonempty_page_bytes=written,
        page_bytes=PAGE,
        plan_sha256=sha256(plan).hexdigest(),
    )


def pack(source, target, pin, *, size=SIZE):
    """Only publish a new local file after checking the uncompressed source."""
    require(source.stat().st_size == size and size > 0 and size % PAGE == 0, 'invalid retail size')
    return _pack_stream(source, target, pin, size)


def _walk_ext4_subtree(debugfs: str, image: Path, root_rel: str):
    """Collect (files_to_unlink, dirs_bottom_up, file_count, file_bytes) via debugfs."""
    rel = root_rel.strip('/')
    check = subprocess.run([debugfs, '-R', f'stat "/{rel}"', str(image)],
                           capture_output=True, text=True, check=False)
    if check.returncode != 0 or 'File not found' in check.stderr or 'File not found' in check.stdout:
        return [], [], 0, 0
    files: list[str] = []
    dirs: list[str] = []
    file_bytes = 0
    stack = [('/' + rel, False)]
    while stack:
        current, visited = stack.pop()
        if visited:
            dirs.append(current)
            continue
        dirs_children = []
        listing = subprocess.run([debugfs, '-R', f'ls -p "{current}"', str(image)],
                                 capture_output=True, text=True, check=True)
        for line in listing.stdout.splitlines():
            parts = line.split('/')
            if len(parts) < 8 or parts[5] in ('.', '..', '') or parts[1] == '0':
                continue
            name = parts[5]
            mode = int(parts[2], 8)
            size = int(parts[6] or 0)
            child = f'{current}/{name}'
            if stat.S_ISDIR(mode):
                dirs_children.append(child)
            else:
                files.append(child)
                if stat.S_ISREG(mode):
                    file_bytes += size
        stack.append((current, True))
        for child in reversed(dirs_children):
            stack.append((child, False))
    return files, dirs, len(files), file_bytes


def _clone_file(source: Path, dest: Path):
    """Copy a large ext4 image into managed scratch (clonefile on macOS when available)."""
    try:
        subprocess.run(['cp', '-c', str(source), str(dest)], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    except (OSError, subprocess.CalledProcessError):
        pass
    shutil.copyfile(source, dest)


def _block_size(dumpe2fs: str, image: Path) -> int:
    out = subprocess.run([dumpe2fs, '-h', str(image)], capture_output=True, text=True, check=True)
    match = re.search(r'^Block size:\s+(\d+)$', out.stdout, re.M)
    require(match is not None, 'cannot determine ext4 block size')
    bsize = int(match[1])
    require(bsize > 0 and PAGE % bsize == 0, f'unsupported ext4 block size {bsize}')
    return bsize


def _block_count(dumpe2fs: str, image: Path) -> int:
    out = subprocess.run([dumpe2fs, '-h', str(image)], capture_output=True, text=True, check=True)
    match = re.search(r'^Block count:\s+(\d+)$', out.stdout, re.M)
    require(match is not None, 'cannot determine ext4 block count')
    return int(match[1])


def pack_trimmed(
    source: Path,
    target: Path,
    pin: str,
    *,
    exclude: tuple[str, ...] = DEFAULT_EXCLUDED_GAMES,
    headroom_pages: int = HEADROOM_PAGES,
) -> dict:
    """Prune optional directories directly on a cloned ext4, shrink, zero free blocks, and pack.

    Manipulates ext4 exclusively through e2fsprogs so all remaining original files,
    inodes, ownership, modes, symlinks, hardlinks, timestamps, and xattrs stay intact.
    """
    require(not target.exists(), f'refusing to overwrite existing layer {target}')
    require(headroom_pages >= 0, 'headroom_pages must be non-negative')
    require(file_sha(source) == pin, 'wrong original retail filesystem SHA-256')
    debugfs = find_e2fsprogs_tool('debugfs')
    e2fsck = find_e2fsprogs_tool('e2fsck')
    resize2fs = find_e2fsprogs_tool('resize2fs')
    e2image = find_e2fsprogs_tool('e2image')
    dumpe2fs = find_e2fsprogs_tool('dumpe2fs')

    excluded_games: list[str] = []
    excluded_files = 0
    excluded_bytes = 0
    with host_work.session(target.parent) as work:
        cloned = work/'trimmed.ext4'
        cleaned = work/'clean.ext4'
        _clone_file(source, cloned)
        os.chmod(cloned, 0o600)

        commands: list[str] = []
        for entry in exclude:
            rel = entry.strip('/')
            require(rel and '..' not in rel.split('/'), f'invalid exclude path {entry!r}')
            files, dirs, fcount, fbytes = _walk_ext4_subtree(debugfs, cloned, rel)
            if files or dirs:
                excluded_games.append(rel)
                excluded_files += fcount
                excluded_bytes += fbytes
                for path in files:
                    commands.append(f'unlink "{path}"\n')
                for path in dirs:
                    commands.append(f'rmdir "{path}"\n')

        if commands:
            proc = subprocess.run([debugfs, '-w', '-f', '-', str(cloned)],
                                  input=''.join(commands).encode('utf-8'),
                                  capture_output=True, check=False)
            require(proc.returncode == 0,
                    f'debugfs pruning failed: {proc.stderr.decode("utf-8", "replace")}')

        fsck = subprocess.run([e2fsck, '-f', '-y', str(cloned)],
                              capture_output=True, text=True, check=False)
        require(fsck.returncode in (0, 1),
                f'e2fsck failed (rc={fsck.returncode}): {fsck.stdout}\n{fsck.stderr}')

        shrink = subprocess.run([resize2fs, '-M', str(cloned)],
                                capture_output=True, text=True, check=False)
        require(shrink.returncode == 0,
                f'resize2fs -M failed: {shrink.stdout}\n{shrink.stderr}')

        bsize = _block_size(dumpe2fs, cloned)
        min_blocks = _block_count(dumpe2fs, cloned)
        blocks_per_page = PAGE // bsize
        page_count = ((min_blocks + blocks_per_page - 1) // blocks_per_page) + headroom_pages
        require(1 <= page_count <= MAX_PAGES, f'trimmed ext4 page count out of range: {page_count}')
        aligned_blocks = page_count * blocks_per_page
        aligned_bytes = page_count * PAGE

        grow = subprocess.run([resize2fs, str(cloned), str(aligned_blocks)],
                              capture_output=True, text=True, check=False)
        require(grow.returncode == 0,
                f'resize2fs align failed: {grow.stdout}\n{grow.stderr}')
        with cloned.open('r+b') as handle:
            handle.truncate(aligned_bytes)

        zeroed = subprocess.run([e2image, '-ra', str(cloned), str(cleaned)],
                                capture_output=True, text=True, check=False)
        require(zeroed.returncode == 0,
                f'e2image zero-fill failed: {zeroed.stdout}\n{zeroed.stderr}')
        with cleaned.open('r+b') as handle:
            handle.truncate(aligned_bytes)

        trimmed_digest = file_sha(cleaned)
        info = _pack_stream(cleaned, target, trimmed_digest, aligned_bytes)
        info['retail_sha256'] = pin
        info['trimmed_sha256'] = trimmed_digest
        info['excluded_games'] = sorted(excluded_games)
        info['excluded_files'] = excluded_files
        info['excluded_bytes'] = excluded_bytes
        return info


def inspect(stream, pin, *, size=SIZE, expected_raw_sha256=None):
    """Derive the loader plan exclusively from the pinned, decoded original."""
    require(size > 0 and size % PAGE == 0 and 1 <= size // PAGE <= MAX_PAGES, 'invalid layer size')
    expected = expected_raw_sha256 if expected_raw_sha256 is not None else pin
    plan = bytearray()
    digest, transport = sha256(), sha256()
    length = written = 0
    count = size // PAGE
    for _ in range(count):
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
    require(not stream.read(1) and digest.hexdigest() == expected, 'wrong retail layer identity')
    info = dict(bytes=length, sha256=transport.hexdigest(), retail_sha256=pin,
                raw_bytes=size, nonempty_page_bytes=written, page_bytes=PAGE,
                plan_sha256=sha256(plan).hexdigest())
    if expected_raw_sha256 is not None or count != MAX_PAGES:
        info['page_count'] = count
    if expected_raw_sha256 is not None:
        info['trimmed_sha256'] = expected_raw_sha256
    return bytes(plan), info
