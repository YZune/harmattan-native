# SPDX-License-Identifier: GPL-2.0-only
"""The single RAM supplement for Ace 3. All names, modes and sizes stay in boot.img."""
import json
import re
from pathlib import Path
import zlib

import desktop_files as originals
import gpu as fd740
import renderer
from adapters.graphics import bridge
from tools.host import host_work
import softpipe
import pr13
from tools.host.checks import require, sha
from tools.host.newc import valid_name

PLAN = 'etc/astonc.list'
PACK = 'desktop.z'
PROFILE = 'PR1.3-Home-Swipe-CPU'
GPU_PROFILE = 'PR1.3-Home-Swipe-FD740'
REPLAY = 'mtev-LEAVE-700ms-pages'
PORT = Path(__file__).resolve().parent
HELPER = 'bin/astonc-inflate'
UNZIP = ('libcrypto.so.0.9.8', 'libz.so.1', 'libgcc_s.so.1', 'libc.so.6')
INPUTS = tuple(PORT/name for name in (
    'desktop_files.py', 'desktop_pack.py', 'renderer.py', 'softpipe.py',
    'inflate.rs', 'supplement.rs', 'session.rs',
    'scene.rs', 'pages.rs', 'windows.rs', 'flip.rs', 'xroot.rs'))
SHARED = ('compositor.py',)
BASE = {originals.CRYPTO, HELPER, PLAN}
RAW_LIMIT = 128 << 20
WIRE_LIMIT = 48 << 20
# Canonical list of mode, SHA-256 and destination, extracted from the
# pinned PR1.3 ext4 by desktop_files.original_files.
ORIGINAL_SET = '83af1bc4bc7cbbd14b7ffc7be6f7a794854865285ee90d4723c1cec1959d0ae9'
BUILT = {
    'bin/astonc-inflate': '6af49d5b8abfccc45eaf20cdd0b26797c6158051ca013ec05a70673139be322a',
    'bin/gles-worker': '4941d833de0c970318563ee1a04421c4eda1f2004ff1d7acfa669fce152f49f1',
    'usr/lib/fajita-gl/libGLESv2.so': 'cc7f20c46fa3d0b2f1aca3d8ce0ebe3d1ff085c2d755ee394e9920460fd5fc54',
    'usr/lib/fajita-app-gl/libGLESv2.so': 'e29c050c139bad11f3e600eff563c8e558b1450868974ae4883e724496237a34',
    'usr/lib/libfajita-paint.so': '4f98b9c5fcf61ec3bc993459249c9afa4ee82f32fe55b9209a7201074bd77497',
    'usr/lib/libfajita-raster.so': '39b7136e1cdf74ab861a3d64760c05f8c42279d3fc8c736b19c75c9a583a35a9',
}
MODULES = (BUILT | {'xl/lib/'+k: d for k, d in softpipe.DRIVERS.items()}
           | {softpipe.runtime_path(k): d for k, d in softpipe.RUNTIME.items()})


def modules_for(gpu):
    if not gpu:
        return MODULES
    return (BUILT | {'bin/gles-worker': fd740.WORKER_SHA256}
            | {k: digest for k, (_, digest) in fd740.DRIVERS.items()}
            | {softpipe.runtime_path(k): d for k, d in softpipe.RUNTIME.items()})


def check_inputs(files, rootfs=None, *, gpu=False):
    modules = modules_for(gpu)
    selected = {k: v for k, v in files.items() if k not in modules}
    content = ''.join(f'{mode:o} {sha(blob)} {key}\n' for key, (blob, mode) in sorted(selected.items()))
    require(sha(content.encode('ascii')) == ORIGINAL_SET, 'wrong PR1.3 desktop files or permissions')
    for key, digest in (modules | originals.PINS).items():
        require(key in files and sha(files[key][0]) == digest, 'unexpected component '+key)
        if key in modules:
            require(files[key][1] == 0o755, 'unexpected module mode '+key)
    if rootfs is not None:
        require(selected == originals.original_files(rootfs), 'different PR1.3 desktop originals')


def safe(key):
    return (valid_name(key) and key.startswith(('bin/', 'etc/', 'lib/', 'usr/', 'xl/'))
            and re.fullmatch('[a-zA-Z0-9_./%+ -]{1,240}', key) is not None)


def table(files):
    entries = []
    for key, (data, mode) in sorted(files.items()):
        require(safe(key) and mode in (0o644, 0o755), 'unsafe desktop entry')
        entries.append(f'{mode:o} {len(data)} {key}\n')
    return ''.join(entries).encode('ascii')


def encode(files):
    raw = b''.join(v[0] for _, v in sorted(files.items()))
    require(0 < len(raw) <= RAW_LIMIT, 'wrong desktop size')
    wire = zlib.compress(raw, level=6)
    require(len(wire) <= WIRE_LIMIT, 'oversized desktop transfer')
    header = f'{len(wire)} {len(raw)} {sha(wire)} {sha(raw)}\n'.encode()
    return header+table(files), wire


def decode(plan, wire):
    header, sep, lines = plan.partition(b'\n')
    require(sep and 0 < len(plan) <= 512*1024 and 0 < len(wire) <= WIRE_LIMIT,
            'wrong desktop envelope')
    words = header.split(b' ')
    require(len(words) == 4 and words[0] == str(len(wire)).encode() and words[2] == sha(wire).encode(),
            'incorrect desktop transfer')
    size = int(words[1])
    require(0 < size <= RAW_LIMIT and str(size).encode() == words[1], 'desktop expansion limit')
    try:
        decoder = zlib.decompressobj()
        raw = decoder.decompress(wire, size+1)
    except zlib.error as exc:
        raise ValueError('invalid desktop compression') from exc
    require(len(raw) == size and decoder.eof and not decoder.unused_data and not decoder.unconsumed_tail
            and words[3] == sha(raw).encode(), 'wrong expanded desktop')
    files = {}
    at = 0
    for line in lines.decode('ascii').splitlines():
        mode, length, key = line.split(' ', 2)
        end = at + int(length)
        require(at <= end <= size and key not in files and key not in BASE, 'conflicting desktop record')
        files[key] = raw[at:end], int(mode, 8)
        at = end
    require(at == size and table(files) == lines, 'invalid desktop contents')
    return files


def build_loader(work, llvm, rustc, env, files):
    # The RAM transport belongs to the port. It needs only the original ABI and zlib.
    work.mkdir()
    for name in UNZIP:
        (work/name).write_bytes(files['lib/'+name])
    obj = work/'inflate.o'
    host_work.checked([rustc, '--edition=2024', '--crate-type=lib', '--emit=obj', '-Dwarnings',
                       '-Cpanic=abort', '-Copt-level=3', '--target='+bridge.EGL_TARGET,
                       '-Ctarget-cpu=cortex-a8', '-Crelocation-model=static',
                       PORT/'inflate.rs', '-o', obj], env=env)
    compiler, _, common = bridge.compiler_flags(llvm)
    result = work/'astonc-inflate'
    host_work.checked([compiler, *common, *bridge.ARM32,
                       '-Wl,--hash-style=sysv,-no-pie,--dynamic-linker=/lib/ld-linux.so.3',
                       pr13.START, obj, *(work/name for name in UNZIP), '-o', result], env=env)
    data = result.read_bytes()
    pr13.check_probe(data, marker=b'uncompress', libraries=UNZIP)
    return data


def build(work, obj, llvm, rustc, env, rootfs, inputs, headers, prefix, shared, *, gpu=False):
    files = originals.original_files(rootfs)
    libs = shared | {k: v[0] for k, v in files.items()}
    packages = json.loads((pr13.BASE/'inputs.json').read_bytes())['packages']
    modules = renderer.build(work/'renderer', llvm, rustc, env, inputs, headers, prefix, libs, packages, gpu=gpu)
    modules[HELPER] = build_loader(work/'loader', llvm, rustc, env, libs)
    require(not modules.keys() & files.keys(), 'duplicate desktop file')
    files.update({k: (v, 0o755) for k, v in modules.items()})
    check_inputs(files, gpu=gpu)
    initial = {k: files.pop(k)[0] for k in BASE-{PLAN}}
    initial[PLAN], wire = encode(files)
    (obj/PACK).write_bytes(wire)
    return initial, wire


def check(rows, wire, rootfs=None, *, gpu=False):
    require(BASE <= rows.keys(), 'missing desktop loader')
    files = decode(rows[PLAN].data, wire)
    require(not files.keys() & rows.keys(), 'desktop would overwrite a built-in file')
    initial = {k: rows[k].data for k in BASE}
    files.update({k: (initial[k], 0o755) for k in BASE-{PLAN}})
    check_inputs(files, rootfs, gpu=gpu)
    return initial


def add(tree, initial, tag):
    require(initial.keys() == BASE, 'unexpected desktop bootstrap')
    pr13.check_probe(initial[HELPER], marker=b'uncompress', libraries=UNZIP)
    for key, data in initial.items():
        tree.file(key, data, 0o644 if key == PLAN else 0o755)
    for key, data in originals.settings(tag).items():
        tree.file(key, data)
