#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Shared helpers for the 7.3.9 kernel bundle build. No USB or network."""


def host_headers(folder, elf):
    folder.mkdir()
    (folder/'elf.h').write_bytes(elf)
    endian = ['#pragma once', '#include <libkern/OSByteOrder.h>', '#include <machine/endian.h>']
    swap = ['#pragma once', '#include <stdint.h>']
    for n in (16, 32, 64):
        swap.append(f'#define bswap_{n}(x) __builtin_bswap{n}(x)')
        for short, long in (('le', 'Little'), ('be', 'Big')):
            endian.append(f'#define {short}{n}toh(x) OSSwap{long}ToHostInt{n}(x)')
            endian.append(f'#define hto{short}{n}(x) OSSwapHostTo{long}Int{n}(x)')
    (folder/'endian.h').write_text('\n'.join(endian)+'\n')
    (folder/'byteswap.h').write_text('\n'.join(swap)+'\n')
    # Only file2alias.o needs the Linux and Darwin uuid_t declarations separated.
    (folder/'darwin-uuid.h').write_text(''.join(f'#include <{name}.h>\n' for name in
        ('sys/types', 'uuid/uuid', 'unistd', 'stdlib', 'stdio', 'sys/stat', 'fcntl', 'sys/mman'))
        + '#define uuid_t linux_file2alias_uuid_t\n')


def environment(tools, work):
    return dict(PATH=f'{tools}:/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin',
                KBUILD_BUILD_USER='local', KBUILD_BUILD_HOST='fajita', LC_ALL='C',
                KBUILD_BUILD_TIMESTAMP='Sat Dec 12 08:00:00 UTC 2026',
                TMPDIR=str(work), MAKE_TMPDIR=str(work))


if __name__ == '__main__':
    raise SystemExit('build_panel.py: the legacy 6.16.7 panel build is retired; '
                     'use build_linux739.py for the 7.3.9 kernel bundle')
