# SPDX-License-Identifier: GPL-2.0-only
"""Read the locked PR1.3 library closure and build the existing ARM QtCore probe."""
import json
import re
import struct
import subprocess
from pathlib import Path

import check
from tools.host import host_work
from core.pr13 import retail
from tools.host.checks import file_sha, require, sha

BASE = check.HOST
START = BASE.parents[1]/'common/armel/start-armel-libc.S'
SMOKE = BASE/'qt-smoke.c'
PROBE = 'bin/qt-smoke'
LINKER = b'/lib/ld-linux.so.3\0'
INPUTS = (Path(__file__).resolve(), Path(__file__).with_suffix('.rs'), START, SMOKE)
# Resolved ext4 path, byte length, SHA-256. Keep the original bits in private
# build output only. The runtime names match the PR1.3 DT_NEEDED entries.
ORIGINALS = {
    'lib/ld-linux.so.3': ('/lib/ld-2.10.1.so', 131288,
        '1ec6a1c658280c27ef5f8cd1a7154f37418e76fe5cdac65d358b22cd413eeb82'),
    'lib/libQtCore.so.4': ('/usr/lib/libQtCore.so.4.7.4', 2683640,
        '0fc6e2823ec376813d3e1f23a430f05748c4ee6fa05629a6b5211ab18002a52a'),
    'lib/libc.so.6': ('/lib/libc-2.10.1.so', 1324116,
        '434c9ee9c201b0a3ae07ca6dbb85430719ed98f984fa75354f2210ce09dac5ae'),
    'lib/libdl.so.2': ('/lib/libdl-2.10.1.so', 19740,
        '46e89f3e896c176377ee1aca99ce27a33cc6dc3820ed6235403ed0fefe234149'),
    'lib/libgcc_s.so.1': ('/lib/libgcc_s.so.1', 44244,
        '28c37497348bd7d2c8f02ff844ff9c28ae503d0e0c9c4305f69a167ac06b7692'),
    'lib/libglib-2.0.so.0': ('/lib/libglib-2.0.so.0.2800.4', 951288,
        '4424cd79abc8e1fc1065aebc4ee15c777da1f5777f896cb81c5e95a1ac186c22'),
    'lib/libgthread-2.0.so.0': ('/usr/lib/libgthread-2.0.so.0.2800.4', 15056,
        '9309b20ffe436825138a0c502f0c3d1c31a584eb8c2fb0054176e229bccb2435'),
    'lib/libm.so.6': ('/lib/libm-2.10.1.so', 453944,
        '9f5ba205b8f3bc34ef26a607a8b5c04b6c666cffe43247bae2ec7620213a1d39'),
    'lib/libpcre.so.3': ('/lib/libpcre.so.3.12.1', 259904,
        '1b7f9175179bdfa450f1689e89befacc41bb38b69211c3458c7f60165f4e02a1'),
    'lib/libpthread.so.0': ('/lib/libpthread-2.10.1.so', 125379,
        '458d28aeef6237ff39804ec997f078688a2c5480a7ca2f02a1a75d1ca525eef7'),
    'lib/librt.so.1': ('/lib/librt-2.10.1.so', 32444,
        '2ea32f3600f62be534eda017c88a1e775a69be43e677e63a59544cce66eba2b9'),
    'lib/libstdc++.so.6': ('/usr/lib/libstdc++.so.6.0.12', 865436,
        'e3113943676e1ffbb3e20ca99228d0edde0251f2431fb74694b486928793ec7a'),
    'lib/libz.so.1': ('/usr/lib/libz.so.1.2.3.4', 115260,
        '62d228039275e0a99f82b369fb203dc585982df050b42e27e892548695dc04b5'),
    'usr/lib/gconv/UTF-16.so': ('/usr/lib/gconv/UTF-16.so', 21960,
        '1387a4e31e57e996ce2bc769f205744d7bc4d557449c7462f5969023687e7613'),
    'usr/lib/gconv/gconv-modules': ('/usr/lib/gconv/gconv-modules', 57557,
        '67d361b3c7654eae2ab36ef390f45008417a2d7122f600783943223f78a65ca3'),
    'usr/lib/gconv/gconv-modules.cache': ('/usr/lib/gconv/gconv-modules.cache', 26822,
        '9e0be3908362e722d64e524bc2353cfaef462b6fdf1b1c933f0d0f6eb0b72938'),
}
LIBRARIES = ('lib/libQtCore.so.4', 'lib/libpthread.so.0', 'lib/libc.so.6')


def original_digest():
    return json.loads((BASE/'inputs.json').read_bytes())['retail_rootfs']


def originals(rootfs):
    require(rootfs.is_file() and file_sha(rootfs) == original_digest(), 'unexpected PR1.3 rootfs')
    raw = retail.read_originals(rootfs, [(p, n) for p, n, _ in ORIGINALS.values()])
    result = dict(zip(ORIGINALS, raw, strict=True))
    check_originals(result)
    return result


def check_originals(files):
    for name, (_, count, digest) in ORIGINALS.items():
        data = files.get(name)
        require(data is not None and len(data) == count and sha(data) == digest,
                'wrong PR1.3 file '+name)


def build(work, llvm, env, rootfs):
    files = originals(rootfs)
    libs = []
    for name in LIBRARIES:
        path = work/Path(name).name
        path.write_bytes(files[name])
        libs.append(path)
    probe = work/'qt-smoke'
    host_work.checked([llvm/'clang', '-fuse-ld=lld', '-nostdlib', '-Wall', '-Wextra', '-Werror',
                       '-O2', '-fno-stack-protector', '-fno-pie', '--target=arm-linux-gnueabihf',
                       '-mcpu=cortex-a8', '-mfpu=neon', '-mfloat-abi=hard', '-ffreestanding',
                       '-fno-builtin', '-Wl,--build-id=none,-z,max-page-size=4096',
                       '-Wl,--hash-style=sysv,--allow-shlib-undefined',
                       '-Wl,-no-pie,--dynamic-linker=/lib/ld-linux.so.3',
                       START, SMOKE, *libs, '-o', probe], env=env)
    files[PROBE] = probe.read_bytes()
    check_probe(files[PROBE])
    for name, data in files.items():
        if name.startswith('usr/lib/gconv/gconv-modules'):
            continue
        text = subprocess.check_output([llvm/'llvm-readelf', '-d', '-'], input=data, env=env).decode()
        deps = set(re.findall(r'\(NEEDED\).*Shared library: \[([^\]]+)\]', text))
        require(all('lib/'+n in ORIGINALS for n in deps), 'missing original import for '+name)
        if name == PROBE:
            require({'lib/'+n for n in deps} == set(LIBRARIES), 'unexpected QtCore probe imports')
    return files


def check_probe(data, *, marker=b'HARMATTAN_QTCORE_OK', libraries=LIBRARIES):
    require(52 <= len(data) < 65536 and data[:7] == b'\x7fELF\x01\x01\x01'
            and struct.unpack_from('<HH', data, 16) == (2, 40), 'expected ARM32 executable')
    entry, base = struct.unpack_from('<II', data, 24)
    stride, count = struct.unpack_from('<HH', data, 42)
    require(stride == 32 and 1 <= count <= 32 and base + stride * count <= len(data),
            'bad ARM32 headers')
    links = []
    dynamic = entry_ok = False
    for index in range(count):
        kind, off, va, _, n, size, flags, align = struct.unpack_from('<8I', data, base + index*stride)
        require(off+n <= len(data), 'truncated ARM32 segment')
        if kind == 3:
            links.append(data[off:off+n])
        elif kind == 2:
            dynamic = True
        elif kind == 1:
            require(align == 4096 and n <= size and (off-va) % align == 0 and flags & 3 != 3,
                    'invalid ARM32 segment')
            entry_ok |= bool(flags & 1) and va <= entry < va+n
    require(links == [LINKER] and dynamic and entry_ok and marker in data
            and all(Path(name).name.encode()+b'\0' in data for name in libraries),
            'wrong PR1.3 loader, library names or probe')


def add(tree, files):
    require(files.keys() == ORIGINALS.keys() | {PROBE}, 'unexpected PR1.3 archive content')
    check_originals(files)
    check_probe(files[PROBE])
    for name, data in files.items():
        tree.file(name, data, 0o755 if name in (PROBE, 'lib/ld-linux.so.3', 'lib/libc.so.6') else 0o644)
    tree.directory('proc')
    tree.directory('tmp', 0o1777)
