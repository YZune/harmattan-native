"""Build and inspect deterministic newc archives in memory."""
from dataclasses import dataclass
import posixpath
import re
import stat

from .checks import require, sha

TRAILER = 'TRAILER!!!'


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

    def pack(self):
        return self.pack_with_spans(())[0]

    def pack_with_spans(self, paths):
        """Return the archive and byte ranges for the requested records in archive order."""
        spans = []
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
            if name in paths:
                spans.append((start, len(out)))
        return padded(bytes(out), 512), spans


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
