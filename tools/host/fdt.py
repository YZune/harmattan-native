#!/usr/bin/env python3
"""Validate and compare flattened device trees using only the standard library."""
import argparse
from dataclasses import dataclass, field
import json
from pathlib import Path
import struct

MAGIC = 0xD00DFEED
VERSION = 17
HEADER = struct.Struct('>10I')
FDT_BEGIN_NODE = 1
FDT_END_NODE = 2
FDT_PROP = 3
FDT_NOP = 4
FDT_END = 9

# These properties are defined as NUL-separated string lists.  Binary
# properties, including phandles and cells, intentionally remain opaque.
STRING_LIST_PROPERTIES = frozenset((
    'model', 'compatible', 'status', 'firmware-name', 'audio-routing',
    'pinctrl-names', 'clock-names', 'reg-names', 'interrupt-names',
    'qcom,smem-state-names', 'qcom,entry-name', 'qcom,gsi-loader',
))

DEFAULT_DIFF_PROPERTIES = (
    'compatible', 'status', 'firmware-name', 'model', 'qcom,board-id',
    'audio-routing', 'qcom,gsi-loader', 'qcom,wave-play-rate-us',
    'syna,clip-x-low', 'syna,clip-x-high', 'syna,clip-y-low', 'syna,clip-y-high',
    'touchscreen-size-x', 'touchscreen-size-y',
)
IGNORED_DIFF_PROPERTIES = frozenset(('phandle', 'linux,phandle'))


class FdtError(ValueError):
    """Error with the byte offset and node path of the malformed input."""


def _fail(message):
    raise FdtError(message)


def _overlaps(a_start, a_end, b_start, b_end):
    return a_start < b_end and b_start < a_end


def _string_list(value, where):
    if not value:
        _fail(f'{where}: empty string list')
    if not value.endswith(b'\0'):
        _fail(f'{where}: string list is not NUL-terminated')
    parts = value[:-1].split(b'\0')
    if any(not part for part in parts):
        _fail(f'{where}: empty entry in NUL string list')
    try:
        return tuple(part.decode('ascii') for part in parts)
    except UnicodeDecodeError as error:
        _fail(f'{where}: non-ASCII string list: {error}')


@dataclass
class Node:
    name: str
    path: str
    parent: 'Node | None' = None
    props: dict = field(default_factory=dict)
    children: dict = field(default_factory=dict)

    @property
    def status(self):
        if 'status' not in self.props:
            return None
        values = _string_list(self.props['status'], f'{self.path} property status')
        if len(values) != 1:
            _fail(f'{self.path} property status: expected one string')
        return values[0]

    @property
    def enabled(self):
        """Whether this node and every ancestor is enabled by DT status."""
        node = self
        while node is not None:
            if node.status not in (None, 'okay', 'ok'):
                return False
            node = node.parent
        return True

    def strings(self, prop):
        if prop not in self.props:
            _fail(f'{self.path}: missing property {prop}')
        return _string_list(self.props[prop], f'{self.path} property {prop}')

    def u32s(self, prop):
        if prop not in self.props:
            _fail(f'{self.path}: missing property {prop}')
        value = self.props[prop]
        if len(value) % 4:
            _fail(f'{self.path} property {prop}: length {len(value)} is not a multiple of 4')
        return struct.unpack('>' + 'I' * (len(value) // 4), value)


@dataclass
class Fdt:
    root: Node
    nodes: dict = field(default_factory=dict)

    def node(self, path):
        if path not in self.nodes:
            _fail(f'DTB: missing node {path}')
        return self.nodes[path]


def parse(data):
    """Validate an FDT v17 blob and return its node tree."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        _fail('DTB: expected bytes')
    data = bytes(data)
    if len(data) < HEADER.size:
        _fail(f'DTB: truncated header, {len(data)} bytes')
    fields = HEADER.unpack_from(data, 0)
    (magic, totalsize, off_struct, off_strings, off_rsv, version,
     last_comp, _boot_cpu, size_strings, size_struct) = fields
    if magic != MAGIC:
        _fail(f'DTB: bad magic 0x{magic:08x} at offset 0')
    if version != VERSION:
        _fail(f'DTB: unsupported FDT version {version} at offset 0x14, expected {VERSION}')
    if last_comp != 16:
        _fail(f'DTB: FDT v17 requires last compatible version 16, '
              f'got {last_comp} at offset 0x18')
    if totalsize != len(data):
        _fail(f'DTB: header totalsize {totalsize} differs from file size {len(data)}')
    if off_struct % 4:
        _fail(f'DTB: unaligned structure block at 0x{off_struct:x}')
    if off_rsv % 8:
        _fail(f'DTB: unaligned memory reservation block at 0x{off_rsv:x}')
    if size_struct % 4:
        _fail(f'DTB: structure block size {size_struct} is not 4-byte aligned')
    for label, start, size in (
            ('structure', off_struct, size_struct),
            ('strings', off_strings, size_strings)):
        if start < HEADER.size or start + size > totalsize:
            _fail(f'DTB: {label} block [{start:#x}, {start + size:#x}) outside file')
    if _overlaps(off_struct, off_struct + size_struct,
                 off_strings, off_strings + size_strings):
        _fail('DTB: structure and strings blocks overlap')
    if off_rsv < HEADER.size:
        _fail(f'DTB: memory reservation block starts inside header at 0x{off_rsv:x}')
    # Walk the reservation map until its (0, 0) terminator, refusing overlap
    # with the header or the other FDT blocks, physical overlap and overflow.
    pos = off_rsv
    reserved = []
    while True:
        if pos + 16 > totalsize:
            _fail(f'DTB: unterminated memory reservation block at 0x{pos:x}')
        for label, start, size in (
                ('structure', off_struct, size_struct),
                ('strings', off_strings, size_strings)):
            if _overlaps(pos, pos + 16, start, start + size):
                _fail(f'DTB: memory reservation entry at 0x{pos:x} overlaps {label} block')
        address, size = struct.unpack_from('>QQ', data, pos)
        pos += 16
        if address == 0 and size == 0:
            break
        if address + size > 1 << 64:
            _fail(f'DTB: memory reservation at address 0x{address:x} size 0x{size:x} '
                  f'overflows 64 bits')
        if size:
            for start, end in reserved:
                if _overlaps(address, address + size, start, end):
                    _fail(f'DTB: memory reservations 0x{start:x}..0x{end:x} and '
                          f'0x{address:x}..{address + size:x} overlap')
            reserved.append((address, address + size))
    if size_struct == 0:
        _fail('DTB: empty structure block')

    nodes = {}
    end = off_struct + size_struct
    pos = off_struct
    root = None
    stack = []
    finished = False
    while pos < end:
        if pos % 4:
            _fail(f'DTB: unaligned token at 0x{pos:x}')
        (token,) = struct.unpack_from('>I', data, pos)
        token_offset = pos
        pos += 4
        if token == FDT_NOP:
            continue
        if token == FDT_BEGIN_NODE:
            nul = data.find(b'\0', pos, end)
            if nul < 0:
                _fail(f'DTB: unterminated node name at 0x{token_offset:x}')
            raw_name = data[pos:nul]
            try:
                name = raw_name.decode('ascii')
            except UnicodeDecodeError:
                _fail(f'DTB: non-ASCII node name at 0x{token_offset:x}')
            next_pos = (nul + 4) & ~3
            if next_pos > end:
                _fail(f'DTB: node name padding exceeds structure block at 0x{token_offset:x}')
            if any(data[nul + 1:next_pos]):
                _fail(f'DTB: nonzero node name padding at 0x{nul + 1:x}')
            pos = next_pos
            if not stack:
                if root is not None:
                    _fail(f'DTB: duplicate root node at 0x{token_offset:x}')
                if name != '':
                    _fail(f'DTB: root node name must be empty, got {name!r} at 0x{token_offset:x}')
                root = Node('', '/')
                nodes['/'] = root
                stack.append([root, False])
                continue
            parent = stack[-1][0]
            if not name:
                _fail(f'DTB: empty node name under {parent.path} at 0x{token_offset:x}')
            if '/' in name or not all(0x20 <= byte < 0x7f for byte in raw_name):
                _fail(f'DTB: invalid node name {name!r} under {parent.path} at 0x{token_offset:x}')
            if name in parent.children:
                _fail(f'DTB: duplicate node {parent.path.rstrip("/")}/{name} at 0x{token_offset:x}')
            path = ('/' if parent.path == '/' else parent.path + '/') + name
            node = Node(name, path, parent=parent)
            parent.children[name] = node
            nodes[path] = node
            stack[-1][1] = True
            stack.append([node, False])
        elif token == FDT_END_NODE:
            if not stack:
                _fail(f'DTB: unexpected END_NODE at 0x{token_offset:x}')
            stack.pop()
        elif token == FDT_PROP:
            if not stack:
                _fail(f'DTB: property outside a node at 0x{token_offset:x}')
            node, children_started = stack[-1]
            if children_started:
                _fail(f'DTB: {node.path}: property after child node at 0x{token_offset:x}')
            if pos + 8 > end:
                _fail(f'DTB: truncated property header at 0x{token_offset:x}')
            length, nameoff = struct.unpack_from('>II', data, pos)
            pos += 8
            if nameoff >= size_strings:
                _fail(f'DTB: {node.path}: property name offset {nameoff} outside strings block '
                      f'at 0x{token_offset:x}')
            string_at = off_strings + nameoff
            string_end = data.find(b'\0', string_at, off_strings + size_strings)
            if string_end < 0:
                _fail(f'DTB: {node.path}: unterminated property name at strings offset '
                      f'{nameoff:#x}')
            raw_prop = data[string_at:string_end]
            if not raw_prop or not all(0x20 <= byte < 0x7f for byte in raw_prop):
                _fail(f'DTB: {node.path}: invalid property name at 0x{token_offset:x}')
            prop = raw_prop.decode('ascii')
            if prop in node.props:
                _fail(f'DTB: {node.path}: duplicate property {prop!r} at 0x{token_offset:x}')
            if length > end - pos:
                _fail(f'DTB: {node.path} property {prop!r}: length {length} exceeds '
                      f'structure block at 0x{token_offset:x}')
            value = data[pos:pos + length]
            next_pos = (pos + length + 3) & ~3
            if next_pos > end:
                _fail(f'DTB: {node.path} property {prop!r}: padding exceeds structure block '
                      f'at 0x{token_offset:x}')
            if any(data[pos + length:next_pos]):
                _fail(f'DTB: {node.path} property {prop!r}: nonzero value padding at '
                      f'0x{pos + length:x}')
            if prop in STRING_LIST_PROPERTIES:
                values = _string_list(value, f'{node.path} property {prop!r} '
                                             f'at 0x{token_offset:x}')
                if prop == 'status' and len(values) != 1:
                    _fail(f'DTB: {node.path} property status at 0x{token_offset:x}: '
                          'expected one string')
            node.props[prop] = value
            pos = next_pos
        elif token == FDT_END:
            if stack:
                _fail(f'DTB: unclosed node {stack[-1][0].path} before FDT_END at '
                      f'0x{token_offset:x}')
            if pos != end:
                _fail(f'DTB: trailing bytes after FDT_END at 0x{pos:x}')
            finished = True
            break
        else:
            where = stack[-1][0].path if stack else '/'
            _fail(f'DTB: unknown token 0x{token:x} at 0x{token_offset:x} in node {where}')
    if not finished:
        _fail('DTB: missing FDT_END token')
    if root is None:
        _fail('DTB: missing root node')
    return Fdt(root, nodes)


def string_list(value, where='property'):
    """Decode a strict NUL-separated string list."""
    return _string_list(value, where)


def _format_value(prop, value):
    if prop in STRING_LIST_PROPERTIES:
        try:
            return json.dumps(list(_string_list(value, prop)), ensure_ascii=False)
        except FdtError:
            pass
    if prop in ('syna,clip-x-low', 'syna,clip-x-high', 'syna,clip-y-low',
                'syna,clip-y-high', 'touchscreen-size-x', 'touchscreen-size-y',
                'qcom,wave-play-rate-us') and len(value) % 4 == 0:
        return str(list(struct.unpack('>' + 'I' * (len(value) // 4), value)))
    if prop == 'qcom,board-id' and len(value) == 16:
        return str(list(struct.unpack('>4I', value)))
    if value and value.endswith(b'\0'):
        try:
            return json.dumps(list(_string_list(value, prop)), ensure_ascii=False)
        except FdtError:
            pass
    return 'hex:' + value.hex()


def compare(left, right, properties=None):
    """Return sorted added, removed and changed key properties by node path."""
    left_tree = parse(left)
    right_tree = parse(right)
    props = tuple(dict.fromkeys(properties or DEFAULT_DIFF_PROPERTIES))
    props = tuple(prop for prop in props if prop not in IGNORED_DIFF_PROPERTIES)
    result = []
    for path in sorted(set(left_tree.nodes) | set(right_tree.nodes)):
        left_node = left_tree.nodes.get(path)
        right_node = right_tree.nodes.get(path)
        if left_node is None:
            tracked = {prop: _format_value(prop, right_node.props[prop])
                       for prop in props if prop in right_node.props}
            result.append(('added', path, tracked))
            continue
        if right_node is None:
            tracked = {prop: _format_value(prop, left_node.props[prop])
                       for prop in props if prop in left_node.props}
            result.append(('removed', path, tracked))
            continue
        changed = {}
        for prop in props:
            old = left_node.props.get(prop)
            new = right_node.props.get(prop)
            if old != new:
                changed[prop] = (_format_value(prop, old) if old is not None else '<absent>',
                                 _format_value(prop, new) if new is not None else '<absent>')
        if changed:
            result.append(('changed', path, changed))
    return result


def render(diff):
    lines = []
    for kind, path, values in diff:
        lines.append(f'{kind} {path}')
        if kind == 'changed':
            for prop in sorted(values):
                old, new = values[prop]
                lines.append(f'  {prop}: {old} -> {new}')
        else:
            for prop in sorted(values):
                lines.append(f'  {prop} = {values[prop]}')
    return '\n'.join(lines) if lines else 'no differences'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('paths', nargs='+', type=Path, metavar='DTB',
                        help='two DTB files, optionally preceded by "diff"')
    parser.add_argument('--property', action='append', dest='properties',
                        help='additional property to compare (repeatable)')
    args = parser.parse_args(argv)
    if len(args.paths) == 3 and args.paths[0] == Path('diff'):
        left, right = args.paths[1:]
    elif len(args.paths) == 2:
        left, right = args.paths
    else:
        parser.error('expected two DTB files (optionally with a leading "diff")')
    properties = list(DEFAULT_DIFF_PROPERTIES)
    if args.properties:
        properties.extend(args.properties)
    try:
        diff = compare(left.read_bytes(), right.read_bytes(), properties)
    except (OSError, FdtError) as error:
        parser.exit(2, f'fdt: {error}\n')
    print(render(diff))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
