#!/usr/bin/env python3
"""Read .modinfo from ELF kernel modules and check dependencies in load order."""
from dataclasses import dataclass
import re
import struct

ELF_MAGIC = b'\x7fELF'
SHT_PROGBITS = 1
SHT_STRTAB = 3
SHT_NOBITS = 8
EM_AARCH64 = 183


@dataclass(frozen=True)
class Module:
    filename: str
    name: str
    vermagic: str
    depends: tuple
    aliases: tuple

    @property
    def release(self):
        parts = self.vermagic.split()
        return parts[0] if parts else ''


def _fail(message):
    raise ValueError(message)


def _section_name(strings, offset, where):
    if offset >= len(strings):
        _fail(f'{where}: section name offset {offset} out of bounds')
    end = strings.find(b'\0', offset)
    if end < 0:
        _fail(f'{where}: unterminated section name')
    try:
        return strings[offset:end].decode('ascii')
    except UnicodeDecodeError:
        _fail(f'{where}: non-ASCII section name')


def parse_modinfo(data, where='module'):
    """Return the .modinfo key/value map from an ELF64 little-endian AArch64 object."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        _fail(f'{where}: expected bytes')
    data = bytes(data)
    if len(data) < 64:
        _fail(f'{where}: truncated ELF header')
    if data[:4] != ELF_MAGIC:
        _fail(f'{where}: not an ELF file')
    if data[4] != 2 or data[5] != 1:
        _fail(f'{where}: expected little-endian ELF64 module')
    if data[6] != 1:
        _fail(f'{where}: unsupported ELF identification version {data[6]}')
    e_type, e_machine, e_version = struct.unpack_from('<HHI', data, 16)
    if e_version != 1:
        _fail(f'{where}: unsupported ELF version {e_version}')
    if e_type != 1:
        _fail(f'{where}: expected relocatable ELF object, e_type={e_type}')
    if e_machine != EM_AARCH64:
        _fail(f'{where}: expected AArch64 ELF object, e_machine={e_machine}')
    e_shoff, = struct.unpack_from('<Q', data, 40)
    e_ehsize, = struct.unpack_from('<H', data, 52)
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from('<HHH', data, 58)
    if e_ehsize != 64:
        _fail(f'{where}: invalid ELF header size {e_ehsize}')
    if e_shoff < e_ehsize or e_shnum == 0:
        _fail(f'{where}: missing ELF section table')
    if e_shentsize != 64:
        _fail(f'{where}: invalid section header size {e_shentsize}')
    if e_shoff + e_shentsize * e_shnum > len(data):
        _fail(f'{where}: ELF section table out of bounds')
    if e_shstrndx >= e_shnum:
        _fail(f'{where}: invalid section string table index {e_shstrndx}')

    def header(index):
        return struct.unpack_from(
            '<IIQQQQIIQQ', data, e_shoff + index * e_shentsize)

    _, shstr_type, _, _, shstr_off, shstr_size, _, _, _, _ = header(e_shstrndx)
    if shstr_type != SHT_STRTAB or shstr_off + shstr_size > len(data):
        _fail(f'{where}: invalid section string table')
    strings = data[shstr_off:shstr_off + shstr_size]
    if not strings or strings[-1] != 0:
        _fail(f'{where}: section string table is not NUL-terminated')
    matches = []
    for index in range(e_shnum):
        name_off, stype, _, _, sec_off, size, _, _, _, _ = header(index)
        section_name = _section_name(strings, name_off, f'{where} section {index}')
        if stype != SHT_NOBITS and size and sec_off + size > len(data):
            _fail(f'{where}: section {index} out of bounds')
        if section_name == '.modinfo':
            matches.append((index, stype, sec_off, size))
    if len(matches) != 1:
        _fail(f'{where}: expected one .modinfo section, found {len(matches)}')
    index, stype, sec_off, size = matches[0]
    if stype != SHT_PROGBITS or not size:
        _fail(f'{where}: invalid .modinfo section {index}')
    blob = data[sec_off:sec_off + size]
    if not blob.endswith(b'\0'):
        _fail(f'{where}: .modinfo is not NUL-terminated')
    entries = blob.split(b'\0')
    fields = {}
    for number, entry in enumerate(entries[:-1], 1):
        if not entry:
            _fail(f'{where}: empty entry {number} in .modinfo')
        if b'=' not in entry:
            _fail(f'{where}: malformed .modinfo entry {number}')
        key, value = entry.split(b'=', 1)
        if not key or not re.fullmatch(rb'[A-Za-z0-9_]+', key):
            _fail(f'{where}: invalid .modinfo key in entry {number}')
        key_text = key.decode('ascii')
        fields.setdefault(key_text, []).append(value.decode('latin-1'))
    if not fields:
        _fail(f'{where}: empty .modinfo section')
    return fields


def _one(fields, key, where):
    values = fields.get(key)
    if values is None or len(values) != 1:
        count = 0 if values is None else len(values)
        _fail(f'{where}: expected one {key}= entry in .modinfo, found {count}')
    return values[0]


def _normalize(value, where, what):
    normalized = value.replace('-', '_')
    if not re.fullmatch(r'[A-Za-z0-9_]+', normalized):
        _fail(f'{where}: invalid {what} {value!r}')
    return normalized


def validate(filename, data, release, *, match_filename=True):
    """Validate one real ELF module and its name, release and depends field."""
    where = filename
    fields = parse_modinfo(data, where)
    raw_name = _one(fields, 'name', where)
    if not raw_name:
        _fail(f'{where}: empty module name')
    name = _normalize(raw_name, where, 'module name')
    base = filename.rsplit('/', 1)[-1]
    if not base.endswith('.ko'):
        _fail(f'{where}: module filename must end in .ko')
    expected_name = _normalize(base[:-3], where, 'module filename')
    if match_filename and name != expected_name:
        _fail(f'{where}: .modinfo name {raw_name!r} does not match filename {base!r}')
    vermagic = _one(fields, 'vermagic', where)
    if not vermagic.startswith(release + ' '):
        parts = vermagic.split()
        actual = parts[0] if parts else '<empty>'
        _fail(f'{where}: kernel mismatch: vermagic {actual!r}, expected {release!r}')
    depends_text = _one(fields, 'depends', where)
    if depends_text == '':
        depends = ()
    else:
        parts = depends_text.split(',')
        depends_list = []
        for part in parts:
            dep = _normalize(part, where, 'dependency')
            if dep in depends_list:
                _fail(f'{where}: duplicate dependency {part!r} in .modinfo')
            depends_list.append(dep)
        depends = tuple(depends_list)
    return Module(filename, name, vermagic, depends, tuple(fields.get('alias', ())))


def check_order(items, release):
    """Validate an explicit load-order list and its .modinfo dependency graph."""
    return order_modules([(filename, validate(filename, data, release))
                          for filename, data in items])


def order_modules(checked):
    """Order already validated (filename, Module) pairs and check dependencies."""
    modules = []
    by_name = {}
    for filename, module in checked:
        if module.name in by_name:
            _fail(f'{filename}: duplicate module {module.name} '
                  f'(also {by_name[module.name].filename})')
        by_name[module.name] = module
        modules.append((filename, module))
    for filename, module in modules:
        for dep in module.depends:
            if dep not in by_name:
                _fail(f'{filename}: missing dependency {dep}')
    state = {}
    stack = []

    def visit(name):
        state[name] = 1
        stack.append(name)
        for dep in by_name[name].depends:
            if state.get(dep, 0) == 0:
                visit(dep)
            elif state.get(dep) == 1:
                cycle = stack[stack.index(dep):] + [dep]
                _fail('dependency cycle: ' + ' -> '.join(cycle))
        stack.pop()
        state[name] = 2

    for _, module in modules:
        if state.get(module.name, 0) == 0:
            visit(module.name)
    positions = {module.name: index for index, (_, module) in enumerate(modules)}
    for filename, module in modules:
        for dep in module.depends:
            if positions[dep] >= positions[module.name]:
                _fail(f'{filename}: dependency {dep} must precede {module.name} '
                      f'in load order')
    return [module for _, module in modules]
