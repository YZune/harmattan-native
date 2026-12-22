"""Small synthetic DTB and ELF module builders shared by offline unit tests."""
import gzip
import struct


def _padded(data, alignment):
    return data + bytes(-len(data) % alignment)


def build_fdt(root_props, root_children, *, version=17, last_comp=16,
              boot_cpu=0, mem_rsv=b'\0' * 16, strings_gap=0):
    """Serialize a valid FDT v17.

    root_props is a list of (name, bytes) pairs; children is a list of
    (name, {'props': [...], 'children': [...]}) pairs in insertion order.
    """
    strings = bytearray()
    offsets = {}

    def string_offset(name):
        if name not in offsets:
            offsets[name] = len(strings)
            strings.extend(name.encode('ascii') + b'\0')
        return offsets[name]

    body = bytearray()

    def emit_props(props):
        for name, value in props:
            if isinstance(value, str):
                value = value.encode('ascii')
            body.extend(struct.pack('>III', 3, len(value), string_offset(name)))
            body.extend(_padded(value, 4))

    def emit_node(name, spec):
        body.extend(struct.pack('>I', 1))
        raw = name.encode('ascii') + b'\0'
        body.extend(_padded(raw, 4))
        emit_props(spec.get('props', []))
        for child_name, child in spec.get('children', []):
            emit_node(child_name, child)
        emit_props(spec.get('post_props', []))
        body.extend(struct.pack('>I', 2))

    emit_node('', {'props': root_props, 'children': root_children})
    body.extend(struct.pack('>I', 9))
    rsv_start = 40
    struct_start = rsv_start + len(mem_rsv)
    strings_start = struct_start + len(body) + strings_gap
    total = strings_start + len(strings)
    header = struct.pack('>10I', 0xD00DFEED, total, struct_start, strings_start,
                         rsv_start, version, last_comp, boot_cpu, len(strings), len(body))
    return header + mem_rsv + bytes(body) + bytes(strings_gap) + bytes(strings)


def build_module(name, release, depends='', *, aliases=(), extra_entries=(),
                 decoy=b'name=decoy\0vermagic=9.99.9-decoy SMP\0depends=decoy\0',
                 raw_modinfo=None, omit_modinfo=False, e_machine=183,
                 ident_version=1, ehsize=64, shentsize=64, vermagic=None):
    """Build a minimal little-endian ELF64 module with a real .modinfo section."""
    if raw_modinfo is None:
        entries = [f'name={name}'.encode('ascii'),
                   f'vermagic={release if vermagic is None else vermagic} '
                   f'SMP preempt mod_unload aarch64'.encode('ascii'),
                   f'depends={depends}'.encode('ascii')]
        for alias in aliases:
            entries.append(f'alias={alias}'.encode('ascii'))
        for entry in extra_entries:
            entries.append(entry if isinstance(entry, bytes) else entry.encode('ascii'))
        raw_modinfo = b'\0'.join(entries) + b'\0'
    if omit_modinfo:
        shstrtab = b'\0.text\0.shstrtab\0'
    else:
        shstrtab = b'\0.text\0.modinfo\0.shstrtab\0'
    text_offset = 64
    modinfo_offset = _align4(text_offset + len(decoy))
    shstr_offset = _align4(modinfo_offset + len(raw_modinfo))
    shoff = _align8(shstr_offset + len(shstrtab))
    section_count = 3 if omit_modinfo else 4
    image = bytearray(shoff + section_count * 64)
    shstrndx = 2 if omit_modinfo else 3
    ident = bytes((0x7f, ord('E'), ord('L'), ord('F'), 2, 1, ident_version)) + bytes(9)
    image[0:64] = struct.pack(
        '<16sHHIQQQIHHHHHH', ident,
        1, e_machine, 1, 0, 0, shoff, 0, ehsize, 0, 0, shentsize, section_count, shstrndx)
    image[text_offset:text_offset + len(decoy)] = decoy
    if not omit_modinfo:
        image[modinfo_offset:modinfo_offset + len(raw_modinfo)] = raw_modinfo
    image[shstr_offset:shstr_offset + len(shstrtab)] = shstrtab
    if omit_modinfo:
        sections = [
            (0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
            (1, 1, 0, 0, text_offset, len(decoy), 0, 0, 1, 0),
            (7, 3, 0, 0, shstr_offset, len(shstrtab), 0, 0, 1, 0),
        ]
    else:
        sections = [
            (0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
            (1, 1, 0, 0, text_offset, len(decoy), 0, 0, 1, 0),
            (7, 1, 0, 0, modinfo_offset, len(raw_modinfo), 0, 0, 1, 0),
            (16, 3, 0, 0, shstr_offset, len(shstrtab), 0, 0, 1, 0),
        ]
    for index, fields in enumerate(sections):
        struct.pack_into('<IIQQQQIIQQ', image, shoff + index * 64, *fields)
    return bytes(image)


def _align4(value):
    return (value + 3) & ~3


def _align8(value):
    return (value + 7) & ~7


def kernel_image(config_bytes):
    raw = b'ARMd' + bytes(64) + b'IKCFG_ST' + gzip.compress(config_bytes, mtime=0) + b'IKCFG_ED'
    return raw
